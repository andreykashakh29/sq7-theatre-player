"""Настройки программы и пути к служебным папкам."""
import json
import os
from pathlib import Path

APP_NAME = "SQ7 Theatre Player"
VERSION = "1.0"


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    p = Path(base) / "SQ7Player"
    p.mkdir(parents=True, exist_ok=True)
    return p


def cache_dir() -> Path:
    p = data_dir() / "cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


DEFAULTS = {
    # Звук
    "audio_device": "",            # имя устройства вывода ("" — по умолчанию)
    "backup_device": "",           # резервное устройство (встроенная карта ПК)
    "use_asio": True,              # пробовать драйвер ASIO пульта
    "samplerate": 48000,
    "blocksize": 512,
    # Маршрут каналов USB (номера с 1): спектакль и репетиция
    "route_show": {"A": [1, 2], "B": [3, 4]},
    "route_reh": {"A": [5, 6], "B": [5, 6]},
    "fade_out_sec": 2.0,
    "normalize": True,
    "target_lufs": -16.0,
    "auto_trim_silence": True,
    "auto_advance": False,
    "sampler_post": "A",
    "crossfade_sec": 3.0,
    "sq_mute_sync": False,
    "sq_ch_A": 0,
    "sq_ch_B": 0,
    "show_start": "",
    "preload_count": 6,
    # Пульт SQ7
    "sq_ip": "192.168.1.50",
    "sq_port": 51325,
    "local_ip_wifi": "",           # IP-адрес Wi-Fi адаптера ПК ("" — любой)
    "local_ip_lan": "",            # IP-адрес сетевой карты (кабель)
    "prefer": "wifi",              # wifi | lan
    "midi_channel": 1,
    "scene_reh": 0,                # сцена SQ7 для репетиции (0 — не вызывать)
    "scene_show": 0,               # сцена SQ7 для спектакля (0 — не вызывать)
    "usb_midi_fallback": True,
    # Audacity
    "audacity_exe": r"C:\Program Files\Audacity\Audacity.exe",
    # Прочее
    "pin": "1234",
    "remote_enabled": True,
    "remote_port": 8080,
    "remote_pin": "4821",
    "last_show": "",
    "animations": True,            # плавные анимации и подсветка (Вид → Плавные анимации)
}


class Config(dict):
    path = None

    @classmethod
    def load(cls):
        cfg = cls(json.loads(json.dumps(DEFAULTS)))
        cfg.path = data_dir() / "config.json"
        if cfg.path.exists():
            try:
                cfg.update(json.loads(cfg.path.read_text(encoding="utf-8")))
            except Exception:
                pass
        return cfg

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
