"""Звуковой движок: две деки, сведение в каналы USB пульта, загрузка и анализ файлов."""
import ctypes
import hashlib
import os
import sys
import queue
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np
import soundfile as sf

from .config import cache_dir

try:
    import sounddevice as sd
except Exception as e:  # нет PortAudio — программа работает без звука
    sd = None
    SD_ERROR = str(e)
else:
    SD_ERROR = ""

try:
    import soxr  # качественный ресемплинг, если установлен
except Exception:
    soxr = None

try:
    import pyloudnorm  # точное измерение LUFS, если установлен
except Exception:
    pyloudnorm = None

PEAK_BUCKETS = 2000


# ------------------------------------------------------------------ слежение за устройствами Windows
def windows_audio_signature():
    """Список устройств вывода и устройство по умолчанию из Windows (WinMM).
    Меняется, когда подключают/отключают Bluetooth, AUX, USB или меняют выход по умолчанию.
    Вызов очень быстрый, поэтому его можно опрашивать раз в секунду."""
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes

        class CAPS(ctypes.Structure):
            _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                        ("szPname", wintypes.WCHAR * 32), ("dwFormats", wintypes.DWORD),
                        ("wChannels", wintypes.WORD), ("wReserved1", wintypes.WORD), ("dwSupport", wintypes.DWORD)]
        w = ctypes.windll.winmm
        names = []
        for i in range(w.waveOutGetNumDevs()):
            c = CAPS()
            if w.waveOutGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c)) == 0:
                names.append(c.szPname)
        pref = wintypes.DWORD(0xFFFFFFFF)
        flags = wintypes.DWORD(0)
        w.waveOutMessage.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        w.waveOutMessage(ctypes.c_void_p(0xFFFFFFFF), 0x2015, ctypes.byref(pref), ctypes.byref(flags))
        return tuple(names), int(pref.value)
    except Exception:
        return None


# ------------------------------------------------------------------ файлы
def read_audio(path, sr):
    """Читает файл в float32 стерео с частотой sr."""
    data, fsr = sf.read(path, dtype="float32", always_2d=True)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    if fsr != sr and len(data):
        if soxr is not None:
            data = soxr.resample(data, fsr, sr).astype(np.float32)
        else:
            n = int(round(len(data) * sr / fsr))
            x_old = np.arange(len(data), dtype=np.float64)
            x_new = np.linspace(0, len(data) - 1, n)
            data = np.stack([np.interp(x_new, x_old, data[:, c]) for c in range(2)], axis=1).astype(np.float32)
    return np.ascontiguousarray(data)


def _cache_file(path):
    st = os.stat(path)
    key = f"{os.path.abspath(path)}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8")
    return cache_dir() / (hashlib.sha1(key).hexdigest() + ".npz")


def analyze(path, target_lufs=-16.0):
    """Пики для волны, длительность, тишина в начале/конце, коэффициент громкости.
    Результат кэшируется на диске, повторный анализ мгновенный."""
    cf = _cache_file(path)
    if cf.exists():
        z = np.load(cf)
        return {k: z[k] for k in z.files}
    data, sr = sf.read(path, dtype="float32", always_2d=True)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    data = data[:, :2]
    n = len(data)
    dur = n / sr if sr else 0.0
    # пики и RMS по корзинам
    buckets = max(1, min(PEAK_BUCKETS, n))
    edges = np.linspace(0, n, buckets + 1).astype(np.int64)
    peaks = np.zeros((buckets, 2), np.float32)
    rms = np.zeros((buckets, 2), np.float32)
    a = np.abs(data)
    for i in range(buckets):
        s, e = edges[i], max(edges[i] + 1, edges[i + 1])
        seg = a[s:e]
        if len(seg):
            peaks[i] = seg.max(axis=0)
            rms[i] = np.sqrt((data[s:e] ** 2).mean(axis=0))
    # тишина (порог −50 dBFS)
    thr = 10 ** (-50 / 20)
    loud = np.where(a.max(axis=1) > thr)[0]
    sil_in = float(loud[0] / sr) if len(loud) else 0.0
    sil_out = float((loud[-1] + 1) / sr) if len(loud) else dur
    # громкость
    gain = 1.0
    try:
        if pyloudnorm is not None and n > sr // 2:
            lufs = pyloudnorm.Meter(sr).integrated_loudness(data)
        else:
            r = float(np.sqrt((data[loud[0]:loud[-1] + 1] ** 2).mean())) if len(loud) else 0.0
            lufs = 20 * np.log10(r) - 0.7 if r > 0 else -70.0  # грубая оценка
        if np.isfinite(lufs) and lufs > -70:
            gain = 10 ** ((target_lufs - lufs) / 20)
        peak = float(a.max()) if n else 1.0
        if peak > 0:
            gain = min(gain, 0.98 / peak, 4.0)   # без перегруза и не больше +12 дБ
    except Exception:
        gain = 1.0
    res = {"peaks": peaks, "rms": rms, "dur": np.float64(dur), "sil_in": np.float64(sil_in),
           "sil_out": np.float64(sil_out), "gain": np.float64(gain)}
    try:
        np.savez(cf, **res)
    except Exception:
        pass
    return res


class AudioCache:
    """Держит в памяти несколько загруженных треков (текущие и следующие)."""

    def __init__(self, sr, size=6):
        self.sr, self.size = sr, size
        self._d = OrderedDict()
        self._lock = threading.Lock()

    def get(self, path):
        key = (path, os.path.getmtime(path))
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)
                return self._d[key]
        data = read_audio(path, self.sr)
        with self._lock:
            self._d[key] = data
            while len(self._d) > self.size:
                self._d.popitem(last=False)
        return data

    def has(self, path):
        try:
            key = (path, os.path.getmtime(path))
        except OSError:
            return False
        with self._lock:
            return key in self._d

    def drop(self, path):
        with self._lock:
            for k in [k for k in self._d if k[0] == path]:
                del self._d[k]

    def preload(self, paths):
        def work():
            for p in paths:
                try:
                    if not self.has(p):
                        self.get(p)
                except Exception:
                    pass
        threading.Thread(target=work, daemon=True).start()


# ------------------------------------------------------------------ деки
class Deck:
    def __init__(self, name, sr):
        self.name, self.sr = name, sr
        self.data = None
        self.uid = None
        self.pos = 0
        self.in_f = 0
        self.out_f = 0
        self.playing = False
        self.pausing = False
        self.gain = 0.8
        self.norm = 1.0
        self.mute = False
        self.solo = False
        self.fade_sec = 2.0
        self.peak = 0.0
        self.ended = False
        self._cur = 0.0
        self.fs_total = 0          # плавное затухание по команде (кадров всего / осталось)
        self.fs_left = 0
        self.fi_total = 0          # плавное нарастание при старте трека
        self.fi_left = 0
        self.loop = False          # зациклить между IN и OUT
        self.pause_marks = []      # кадры, где трек сам встаёт на паузу (автопауза в метке)
        self.mark_hit = False

    # все методы ниже вызываются под замком движка
    def load(self, data, uid, in_s, out_s, norm, fade_sec, loop=False):
        self.data, self.uid, self.norm, self.fade_sec, self.loop = data, uid, norm, fade_sec, loop
        n = len(data)
        self.in_f = int(max(0, min(n, in_s * self.sr)))
        self.out_f = int(max(self.in_f, min(n, out_s * self.sr if out_s > 0 else n)))
        self.pos = self.in_f
        self.playing = self.pausing = False
        self._cur = 0.0
        self.fs_total = self.fs_left = self.fi_total = self.fi_left = 0

    def set_in_out(self, in_s, out_s):
        if self.data is None:
            return
        n = len(self.data)
        self.in_f = int(max(0, min(n, in_s * self.sr)))
        self.out_f = int(max(self.in_f, min(n, out_s * self.sr)))

    def render(self, n, any_solo):
        if self.data is None or not self.playing:
            self.peak = 0.0
            return None
        audible = (not self.mute) and (not any_solo or self.solo)
        target = self.gain * self.norm if (audible and not self.pausing) else 0.0
        out = np.zeros((n, 2), np.float32)
        if self.loop and self.out_f > self.in_f:
            filled = 0                       # петля: после OUT сразу снова с IN, без затухания
            while filled < n:
                if self.pos >= self.out_f or self.pos < self.in_f:
                    self.pos = self.in_f
                take = min(n - filled, self.out_f - self.pos)
                out[filled:filled + take] = self.data[self.pos:self.pos + take]
                filled += take
                self.pos += take
            cnt = n
        else:
            end = min(self.pos + n, self.out_f)
            stop_here = next((m for m in self.pause_marks if self.pos < m <= end), None)
            if stop_here is not None:
                end = stop_here
            cnt = max(0, end - self.pos)
            if cnt and stop_here is not None:      # короткое затухание 10 мс у метки, без щелчка
                k = min(cnt, int(0.01 * self.sr))
                out[:cnt] = self.data[self.pos:end]
                out[cnt - k:cnt] *= np.linspace(1, 0, k, dtype=np.float32)[:, None]
            if cnt and stop_here is None:
                out[:cnt] = self.data[self.pos:end]
                fade = int(min(self.fade_sec * self.sr, max(1, (self.out_f - self.in_f) // 4)))
                if fade > 0 and end > self.out_f - fade:
                    idx = np.arange(self.pos, end)
                    g = np.clip((self.out_f - idx) / fade, 0.0, 1.0).astype(np.float32)
                    out[:cnt] *= g[:, None]
            self.pos = end
            if stop_here is not None:
                self.playing = self.pausing = False
                self._cur = 0.0
                self.mark_hit = True
        if target != self._cur:
            out *= np.linspace(self._cur, target, n, dtype=np.float32)[:, None]
        else:
            out *= target
        self._cur = target
        if self.fi_total > 0:                # нарастание (fade in)
            a = 1 - self.fi_left / self.fi_total
            self.fi_left = max(0, self.fi_left - n)
            b = 1 - self.fi_left / self.fi_total
            out *= np.linspace(a, b, n, dtype=np.float32)[:, None]
            if self.fi_left == 0:
                self.fi_total = 0
        if self.fs_total > 0:                # затухание по клавише F / кнопке
            a = self.fs_left / self.fs_total
            self.fs_left = max(0, self.fs_left - n)
            b = self.fs_left / self.fs_total
            out *= np.linspace(a, b, n, dtype=np.float32)[:, None]
            if self.fs_left == 0:
                self.fs_total = 0
                self.playing = self.pausing = False
                self._cur = 0.0
        self.peak = float(np.abs(out).max()) if cnt else 0.0
        if self.mark_hit:
            return out
        if self.pausing and target == 0.0:
            self.playing = self.pausing = False
        if not self.loop and self.pos >= self.out_f:
            self.playing = self.pausing = False
            self._cur = 0.0
            self.ended = True
        return out


class OneShot:
    """Короткий звук сэмплера: играет поверх постов до конца, затем исчезает."""

    def __init__(self, data, gain, deck, pad):
        self.data, self.gain, self.deck, self.pad, self.pos = data, gain, deck, pad, 0


class Engine:
    """Один поток вывода на многоканальное устройство (USB SQ7). Дека A и B
    сводятся в выбранные пары каналов; маршрут меняется на лету."""

    def __init__(self, sr=48000, blocksize=512):
        self.sr, self.blocksize = sr, blocksize
        self.decks = {"A": Deck("A", sr), "B": Deck("B", sr)}
        self.route = {"A": (0, 1), "B": (2, 3)}
        self.lock = threading.Lock()
        self.events = queue.Queue()
        self.shots = []
        self.master = 1.0
        self.out_peak = 0.0
        self.rec_q = None          # запись выхода: очередь блоков стерео-микса
        self.stream = None
        self.channels = 0
        self.device_name = ""
        self.error = SD_ERROR
        self.want_running = False

    # ---------- устройства
    @staticmethod
    def list_devices():
        if sd is None:
            return []
        out = []
        apis = sd.query_hostapis()
        for i, d in enumerate(sd.query_devices()):
            if d["max_output_channels"] > 0:
                out.append({"index": i, "name": d["name"], "api": apis[d["hostapi"]]["name"],
                            "channels": d["max_output_channels"],
                            "label": f'{d["name"]} [{apis[d["hostapi"]]["name"]}] · {d["max_output_channels"]} кан.'})
        return out

    @staticmethod
    def rescan():
        """Перечитать список устройств (PortAudio видит новые устройства только после этого)."""
        if sd is None:
            return
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            pass

    @staticmethod
    def is_sq(name):
        import re
        n = name.upper()
        return bool(re.search(r"\bSQ\b|SQ-|ALLEN|A&H", n))

    def pick_auto(self):
        """Авто: пульт SQ по USB, если подключён; иначе выход Windows по умолчанию
        (Bluetooth, AUX, USB-карта или динамики ноутбука). Возвращает (устройство, это_SQ)."""
        devs = self.list_devices()
        sq = [d for d in devs if self.is_sq(d["name"])]
        if sq:
            order = {"ASIO": 0, "Windows WASAPI": 1, "Windows DirectSound": 2, "MME": 3}
            sq.sort(key=lambda d: (order.get(d["api"], 5), -d["channels"]))
            return sq[0], True
        try:
            for api in sd.query_hostapis():
                if api["name"] == "Windows DirectSound" and api["default_output_device"] >= 0:
                    i = api["default_output_device"]
                    return next((d for d in devs if d["index"] == i), None), False
            i = sd.default.device[1]
            if i is None or i < 0:
                i = sd.query_devices(kind="output")["index"]
            return next((d for d in devs if d["index"] == i), None), False
        except Exception:
            return (devs[0] if devs else None), False

    def open_device(self, dev, need_channels):
        """Открыть конкретное устройство (словарь из list_devices или None — по умолчанию)."""
        self.close()
        if sd is None:
            self.error = "Библиотека звука недоступна: " + SD_ERROR
            return False
        try:
            maxch = dev["channels"] if dev else sd.query_devices(kind="output")["max_output_channels"]
            ch = max(2, min(need_channels, maxch))
            self.stream = sd.OutputStream(device=dev["index"] if dev else None, samplerate=self.sr,
                                          channels=ch, dtype="float32", blocksize=self.blocksize,
                                          latency="low", callback=self._callback)
            self.stream.start()
            self.channels = ch
            self.device_name = dev["name"] if dev else "Устройство по умолчанию"
            self.error = ""
            self.want_running = True
            return True
        except Exception as e:
            self.stream = None
            self.error = str(e)
            return False

    def _find_device(self, label):
        if not label:
            return None
        for d in self.list_devices():
            if d["label"] == label or d["name"] == label:
                return d
        return None

    def open(self, label="", need_channels=4):
        self.close()
        if sd is None:
            self.error = "Библиотека звука недоступна: " + SD_ERROR
            return False
        try:
            dev = self._find_device(label)
            maxch = dev["channels"] if dev else sd.query_devices(kind="output")["max_output_channels"]
            ch = max(2, min(need_channels, maxch))
            self.stream = sd.OutputStream(device=dev["index"] if dev else None, samplerate=self.sr,
                                          channels=ch, dtype="float32", blocksize=self.blocksize,
                                          latency="low", callback=self._callback)
            self.stream.start()
            self.channels = ch
            self.device_name = dev["label"] if dev else "Устройство по умолчанию"
            self.error = ""
            self.want_running = True
            return True
        except Exception as e:
            self.stream = None
            self.error = str(e)
            return False

    def close(self):
        self.want_running = False
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
        self.stream = None

    def is_alive(self):
        return self.stream is not None and self.stream.active

    def set_route(self, route):
        """route: {'A': [1, 2], 'B': [3, 4]} — номера каналов с 1."""
        with self.lock:
            for k, (l, r) in route.items():
                self.route[k] = (int(l) - 1, int(r) - 1)

    def needed_channels(self, *routes):
        m = 2
        for route in routes:
            for l, r in route.values():
                m = max(m, int(l), int(r))
        return m

    def _callback(self, outdata, frames, t, status):
        outdata.fill(0)
        rec = np.zeros((frames, 2), np.float32) if self.rec_q is not None else None
        with self.lock:
            any_solo = any(d.solo for d in self.decks.values())
            for d in self.decks.values():
                buf = d.render(frames, any_solo)
                if buf is None:
                    continue
                if rec is not None:
                    rec += buf
                l, r = self.route[d.name]
                if l < self.channels:
                    outdata[:, l] += buf[:, 0]
                if r < self.channels:
                    outdata[:, r] += buf[:, 1]
                if d.ended:
                    d.ended = False
                    self.events.put(("ended", d.name, d.uid))
                if d.mark_hit:
                    d.mark_hit = False
                    self.events.put(("mark", d.name, d.uid))
            self._mix_shots(outdata, frames, rec)
        if self.master != 1.0:
            outdata *= self.master
        np.clip(outdata, -1.0, 1.0, out=outdata)
        self.out_peak = float(np.abs(outdata).max()) if frames else 0.0
        if rec is not None:
            self.rec_q.put(np.clip(rec * self.master, -1, 1))

    def _mix_shots(self, outdata, frames, rec=None):
        keep = []
        for sh in self.shots:
            chunk = sh.data[sh.pos:sh.pos + frames]
            k = len(chunk)
            if k and rec is not None:
                rec[:k] += chunk * sh.gain
            if k and outdata is not None:
                l, r = self.route[sh.deck]
                if l < self.channels:
                    outdata[:k, l] += chunk[:, 0] * sh.gain
                if r < self.channels:
                    outdata[:k, r] += chunk[:, 1] * sh.gain
            sh.pos += frames
            if sh.pos < len(sh.data):
                keep.append(sh)
        self.shots = keep

    def start_recording(self, path):
        """Записывать то, что звучит (оба поста и сэмплер, стерео) в WAV."""
        q = queue.Queue()
        f = sf.SoundFile(str(path), "w", samplerate=self.sr, channels=2, subtype="PCM_24")

        def writer():
            while True:
                blk = q.get()
                if blk is None:
                    break
                f.write(blk)
            f.close()
        self._rec_thread = threading.Thread(target=writer, daemon=True)
        self._rec_thread.start()
        self.rec_q = q

    def stop_recording(self):
        q, self.rec_q = self.rec_q, None
        if q is not None:
            q.put(None)
            self._rec_thread.join(timeout=3)

    def play_shot(self, data, gain, deck="A", pad=None):
        with self.lock:
            self.shots = [s for s in self.shots if s.pad != pad or pad is None]   # повтор пэда — заново
            self.shots.append(OneShot(data, gain, deck, pad))

    def stop_shots(self):
        with self.lock:
            self.shots = []

    def active_pads(self):
        return {s.pad for s in self.shots}

    def tick_without_device(self, seconds):
        """Если звуковой карты нет — двигаем деки «вхолостую», чтобы интерфейс работал."""
        if self.is_alive():
            return
        n = int(self.sr * seconds)
        with self.lock:
            any_solo = any(d.solo for d in self.decks.values())
            for d in self.decks.values():
                if d.render(n, any_solo) is not None:
                    if d.ended:
                        d.ended = False
                        self.events.put(("ended", d.name, d.uid))
                    if d.mark_hit:
                        d.mark_hit = False
                        self.events.put(("mark", d.name, d.uid))
            self._mix_shots(None, n)

    # ---------- команды дек (из потока интерфейса)
    def load(self, deck, data, uid, in_s, out_s, norm, fade_sec, loop=False, pauses=()):
        with self.lock:
            self.decks[deck].load(data, uid, in_s, out_s, norm, fade_sec, loop)
            self.decks[deck].pause_marks = sorted(int(t * self.sr) for t in pauses)

    def set_pauses(self, deck, pauses):
        with self.lock:
            self.decks[deck].pause_marks = sorted(int(t * self.sr) for t in pauses)

    def play(self, deck, from_s=None, fade_in=0.0):
        with self.lock:
            d = self.decks[deck]
            if d.data is None:
                return
            if from_s is not None:
                d.pos = int(max(0, min(len(d.data) - 1, from_s * self.sr)))
            if d.pos >= d.out_f:
                d.pos = d.in_f
            d.playing, d.pausing, d._cur = True, False, 0.0
            d.fs_total = d.fs_left = 0
            d.fi_total = d.fi_left = int(fade_in * self.sr) if fade_in > 0 else 0

    def fade_out(self, deck, seconds):
        """Плавно увести пост в тишину и остановить (позиция сохраняется)."""
        with self.lock:
            d = self.decks[deck]
            if d.playing and not d.pausing and d.fs_total == 0:
                d.fs_total = d.fs_left = max(1, int(seconds * self.sr))
                return True
        return False

    def pause(self, deck):
        with self.lock:
            d = self.decks[deck]
            if d.playing:
                d.pausing = True

    def toggle(self, deck):
        with self.lock:
            d = self.decks[deck]
            if d.data is None:
                return None
            if d.playing and not d.pausing:
                d.pausing = True
                d.fs_total = d.fs_left = 0
                return "pause"
        self.play(deck)
        return "play"

    def stop(self, deck, rewind=False):
        with self.lock:
            d = self.decks[deck]
            d.playing = d.pausing = False
            d._cur = 0.0
            d.fs_total = d.fs_left = 0
            if rewind:
                d.pos = d.in_f

    def eject(self, deck):
        with self.lock:
            d = self.decks[deck]
            d.data, d.uid, d.playing = None, None, False

    def seek(self, deck, sec, play=True):
        with self.lock:
            d = self.decks[deck]
            if d.data is None:
                return
            d.pos = int(max(0, min(len(d.data) - 1, sec * self.sr)))
            if play:
                d.playing, d.pausing, d._cur = True, False, 0.0
                d.fs_total = d.fs_left = 0

    def set_param(self, deck, **kw):
        with self.lock:
            d = self.decks[deck]
            for k, v in kw.items():
                setattr(d, k, v)
            if "in_s" in kw or "out_s" in kw:
                pass

    def set_in_out(self, deck, in_s, out_s):
        with self.lock:
            self.decks[deck].set_in_out(in_s, out_s)

    def snapshot(self, deck):
        d = self.decks[deck]
        return {"uid": d.uid, "pos": d.pos / self.sr, "playing": d.playing and not d.pausing,
                "fading": d.fs_total > 0, "loop": d.loop,
                "loaded": d.data is not None, "out": d.out_f / self.sr, "in": d.in_f / self.sr,
                "peak": d.peak, "dur": (len(d.data) / self.sr) if d.data is not None else 0.0}
