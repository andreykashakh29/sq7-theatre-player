"""Связь с пультом Allen & Heath SQ7: MIDI по TCP/IP (порт 51325) с резервом.

Порядок подключения: предпочтительный адаптер (Wi-Fi или кабель) → второй адаптер →
USB-MIDI (если установлен mido + python-rtmidi). Обрыв ловится TCP keep-alive
примерно за 1–2 секунды, после чего сразу пробуется следующий путь.
Звук идёт по USB отдельно, поэтому обрыв сети музыку не останавливает."""
import socket
import threading
import time

try:
    import mido
except Exception:
    mido = None


class SQ7Link:
    def __init__(self, cfg, on_status=None, on_log=None, on_param=None):
        self.cfg = cfg
        self.on_status = on_status or (lambda *a: None)
        self.on_log = on_log or (lambda *a: None)
        self.on_param = on_param or (lambda *a: None)   # (msb, lsb, value14) — изменения с пульта
        self._nrpn = {"msb": None, "lsb": None, "vc": 0}
        self.sock = None
        self.usb_port = None
        self.path = "нет связи"        # wifi | lan | usb | нет связи
        self.force = None               # принудительно 'wifi' / 'lan'
        self._stop = False
        self._lock = threading.Lock()
        self._kick = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self._stop = True
        self._kick.set()
        self._close()

    def reconnect(self, force=None):
        self.force = force
        self._close()
        self._kick.set()

    # ---------- подключение
    def _order(self):
        first = self.force or self.cfg.get("prefer", "wifi")
        return [first, "lan" if first == "wifi" else "wifi"]

    def _try_tcp(self, kind):
        local = self.cfg.get("local_ip_wifi" if kind == "wifi" else "local_ip_lan", "")
        if kind == "lan" and not local and not self.cfg.get("local_ip_wifi"):
            return None  # без адресов адаптеров оба пути одинаковы — второй не пробуем
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.8)
        try:
            if local:
                s.bind((local, 0))
            s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            if hasattr(socket, "SIO_KEEPALIVE_VALS"):      # Windows: проверка каждые 0,5 с
                s.ioctl(socket.SIO_KEEPALIVE_VALS, (1, 1000, 500))
            s.connect((self.cfg["sq_ip"], int(self.cfg["sq_port"])))
            s.settimeout(0.5)
            return s
        except Exception:
            s.close()
            return None

    def _try_usb(self):
        if not (mido and self.cfg.get("usb_midi_fallback")):
            return None
        try:
            for name in mido.get_output_names():
                if "SQ" in name.upper():
                    return mido.open_output(name)
        except Exception:
            return None
        return None

    def _close(self):
        with self._lock:
            if self.sock:
                try:
                    self.sock.close()
                except Exception:
                    pass
            self.sock = None
            if self.usb_port:
                try:
                    self.usb_port.close()
                except Exception:
                    pass
            self.usb_port = None

    def _set_path(self, p):
        if p != self.path:
            old, self.path = self.path, p
            self.on_status(p)
            if old != "нет связи" and p != "нет связи":
                self.on_log(f"Пульт: связь переведена {self._ru(old)} → {self._ru(p)}")
            elif p == "нет связи":
                self.on_log("Пульт: связь потеряна, ищу резервный путь…")
            else:
                self.on_log(f"Пульт: подключено ({self._ru(p)})")

    @staticmethod
    def _ru(p):
        return {"wifi": "Wi-Fi", "lan": "кабель", "usb": "USB-MIDI"}.get(p, p)

    def _run(self):
        while not self._stop:
            if self.sock is None and self.usb_port is None:
                got = None
                for kind in self._order():
                    s = self._try_tcp(kind)
                    if s:
                        with self._lock:
                            self.sock = s
                        got = kind
                        break
                if not got:
                    port = self._try_usb()
                    if port:
                        with self._lock:
                            self.usb_port = port
                        got = "usb"
                self._set_path(got or "нет связи")
                if not got:
                    self._kick.wait(1.0)
                    self._kick.clear()
                    continue
            # проверка живости сокета
            if self.sock is not None:
                try:
                    data = self.sock.recv(1024)
                    if data == b"":
                        raise ConnectionError("closed")
                    self._parse(data)
                except socket.timeout:
                    pass
                except Exception:
                    self._close()
                    self._set_path("нет связи")
                    continue
            else:
                self._kick.wait(0.5)
                self._kick.clear()

    # ---------- отправка
    def send(self, data: bytes):
        with self._lock:
            try:
                if self.sock:
                    self.sock.sendall(data)
                    return True
                if self.usb_port and mido:
                    p = mido.Parser()
                    p.feed(data)
                    for msg in p:
                        self.usb_port.send(msg)
                    return True
            except Exception:
                pass
        self._close()
        self._kick.set()
        return False

    def recall_scene(self, number):
        """Вызов сцены SQ (1–300): Bank Select (CC0) + Program Change на MIDI-канале пульта.
        Проверьте по документу «SQ MIDI Protocol» для своей прошивки."""
        if not number:
            return False
        ch = (int(self.cfg.get("midi_channel", 1)) - 1) & 0x0F
        n = int(number) - 1
        bank, prog = n // 128, n % 128
        ok = self.send(bytes([0xB0 | ch, 0x00, bank, 0xC0 | ch, prog]))
        self.on_log(f"MIDI → SQ7: сцена {number}" + ("" if ok else " (не отправлено, нет связи)"))
        return ok

    def mute_input(self, number, on):
        """Mute входного канала Ip1–Ip48 на пульте (NRPN по протоколу SQ MIDI:
        MSB 00, LSB = номер−1, Data Entry 00 / 01)."""
        if not number:
            return False
        ch = (int(self.cfg.get("midi_channel", 1)) - 1) & 0x0F
        lsb = (int(number) - 1) & 0x7F
        b = 0xB0 | ch
        ok = self.send(bytes([b, 0x63, 0x00, b, 0x62, lsb, b, 0x06, 0x00, b, 0x26, 0x01 if on else 0x00]))
        self.on_log(f"MIDI → SQ7: Mute Ip{number} {'вкл' if on else 'выкл'}" + ("" if ok else " (нет связи)"))
        return ok

    # ---------- микшер: NRPN по протоколу SQ MIDI
    # Адреса (MSB, LSB): Mute входа Ip N = (0x00, N−1); Mute LR = (0x00, 0x44);
    # уровень входа Ip N в LR = (0x40, N−1). Значение 14 бит: 0 — фейдер внизу,
    # 15196 (0x76 0x5C) — 0 дБ в линейной шкале фейдера, 16383 — фейдер вверху.
    LEVEL_0DB = (0x76 << 7) | 0x5C

    def _nrpn_bytes(self, msb, lsb, vc, vf):
        ch = (int(self.cfg.get("midi_channel", 1)) - 1) & 0x0F
        b = 0xB0 | ch
        return bytes([b, 0x63, msb & 0x7F, b, 0x62, lsb & 0x7F, b, 0x06, vc & 0x7F, b, 0x26, vf & 0x7F])

    def set_mute(self, msb, lsb, on):
        return self.send(self._nrpn_bytes(msb, lsb, 0, 1 if on else 0))

    def set_level(self, msb, lsb, value14):
        v = max(0, min(16383, int(value14)))
        return self.send(self._nrpn_bytes(msb, lsb, v >> 7, v & 0x7F))

    def _parse(self, data):
        """Разбор входящих NRPN с пульта (CC 99/98/6/38), чтобы окно микшера видело изменения
        с поверхности пульта или из SQ MixPad."""
        st = self._nrpn
        i = 0
        run = None
        while i < len(data):
            b = data[i]
            if b & 0x80:
                run = b
                i += 1
                continue
            if run is None or (run & 0xF0) != 0xB0 or i + 1 >= len(data):
                i += 1
                continue
            cc, val = data[i], data[i + 1]
            i += 2
            if cc == 0x63:
                st["msb"] = val
            elif cc == 0x62:
                st["lsb"] = val
            elif cc == 0x06:
                st["vc"] = val
            elif cc == 0x26 and st["msb"] is not None and st["lsb"] is not None:
                try:
                    self.on_param(st["msb"], st["lsb"], (st["vc"] << 7) | val)
                except Exception:
                    pass
