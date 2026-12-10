"""Связка с Audacity и быстрые правки файлов.

Audacity управляется через встроенный модуль mod-script-pipe (именованные каналы
Windows \\\\.\\pipe\\ToSrvPipe и FromSrvPipe). Включается один раз:
Audacity → Правка → Параметры → Модули → mod-script-pipe = Включено, перезапуск.
Если канал недоступен, файл просто открывается в Audacity, а программа следит
за файлом и перечитывает его после сохранения/экспорта."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

if sys.platform == "win32":
    TO_PIPE = r"\\.\pipe\ToSrvPipe"
    FROM_PIPE = r"\\.\pipe\FromSrvPipe"
    EOL = "\r\n\0"
else:
    uid = os.getuid() if hasattr(os, "getuid") else 0
    TO_PIPE = f"/tmp/audacity_script_pipe.to.{uid}"
    FROM_PIPE = f"/tmp/audacity_script_pipe.from.{uid}"
    EOL = "\n"


class AudacityPipe:
    def __init__(self):
        self.to = self.frm = None

    def connect(self):
        if self.to:
            return True
        try:
            self.to = open(TO_PIPE, "w", encoding="utf-8")
            self.frm = open(FROM_PIPE, "r", encoding="utf-8")
            return True
        except Exception:
            self.to = self.frm = None
            return False

    def close(self):
        for f in (self.to, self.frm):
            try:
                f and f.close()
            except Exception:
                pass
        self.to = self.frm = None

    def cmd(self, command):
        if not self.connect():
            raise ConnectionError("Audacity не отвечает (mod-script-pipe выключен или Audacity закрыта)")
        try:
            self.to.write(command + EOL)
            self.to.flush()
            lines = []
            while True:
                line = self.frm.readline()
                if line == "":
                    raise ConnectionError("канал закрыт")
                if line == "\n" and lines:
                    break
                lines.append(line.rstrip("\n"))
            return "\n".join(lines)
        except Exception:
            self.close()
            raise


def _q(path):
    return '"' + str(path).replace('"', "") + '"'


class AudacityBridge:
    def __init__(self, exe_getter, log):
        self.pipe = AudacityPipe()
        self.exe_getter = exe_getter
        self.log = log
        self.open_path = None

    def available(self):
        return self.pipe.connect()

    def open_file(self, path):
        """Загружает трек в Audacity. Возвращает 'pipe' или 'launch'."""
        self.open_path = path
        if self.pipe.connect():
            try:
                self.pipe.cmd("SelectAll:")
                self.pipe.cmd("RemoveTracks:")
            except Exception:
                pass
            self.pipe.cmd(f"Import2: Filename={_q(path)}")
            self.pipe.cmd("ZoomNormal:")
            return "pipe"
        exe = self.exe_getter()
        if exe and Path(exe).exists():
            subprocess.Popen([exe, str(path)])
        elif sys.platform == "win32":
            os.startfile(str(path))  # noqa — откроется программой по умолчанию
        else:
            raise FileNotFoundError("Audacity не найдена — укажите путь в настройках")
        return "launch"

    def take_back(self, path):
        """Экспортирует текущий проект Audacity обратно в файл трека (старая версия — в «_версии»)."""
        backup_version(path)
        self.pipe.cmd("SelectAll:")
        fmt = Path(path).suffix.lower()
        self.pipe.cmd(f"Export2: Filename={_q(path)} NumChannels=2")
        return fmt


def versions_dir(path):
    d = Path(path).parent / "_версии"
    d.mkdir(exist_ok=True)
    return d


def backup_version(path):
    p = Path(path)
    d = versions_dir(p)
    n = 1
    while (d / f"{p.stem}_v{n}{p.suffix}").exists():
        n += 1
    dst = d / f"{p.stem}_v{n}{p.suffix}"
    shutil.copy2(p, dst)
    return dst


def last_version(path):
    p = Path(path)
    d = versions_dir(p)
    vs = sorted(d.glob(f"{p.stem}_v*{p.suffix}"),
                key=lambda x: int(x.stem.rsplit("_v", 1)[-1]) if x.stem.rsplit("_v", 1)[-1].isdigit() else 0)
    return vs[-1] if vs else None


def restore_previous(path):
    """Возвращает прошлую версию файла. Текущая сохраняется как «_отменено»."""
    prev = last_version(path)
    if not prev:
        return False
    p = Path(path)
    shutil.copy2(p, versions_dir(p) / f"{p.stem}_отменено{p.suffix}")
    shutil.copy2(prev, p)
    prev.unlink()
    return True


def _write_like(path, data, sr):
    info = sf.info(str(path))
    try:
        sf.write(str(path), data, sr, subtype=info.subtype, format=info.format)
    except Exception:
        sf.write(str(path), data, sr)


def trim_file(path, in_s, out_s):
    """Обрезает файл по IN/OUT (с резервной копией)."""
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    a, b = int(in_s * sr), int(out_s * sr)
    backup_version(path)
    _write_like(path, data[a:b], sr)


def extend_file(path, out_s, add_sec=20.0, xfade=0.5):
    """Удлиняет трек: повторяет последние add_sec секунд до OUT с плавной склейкой."""
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    out_f = min(len(data), int(out_s * sr))
    seg_len = min(int(add_sec * sr), out_f)
    x = min(int(xfade * sr), seg_len // 2)
    seg = data[out_f - seg_len:out_f].copy()
    head = data[:out_f].copy()
    if x > 0:
        ramp = np.linspace(0, 1, x, dtype=np.float32)[:, None]
        head[-x:] = head[-x:] * (1 - ramp) + seg[:x] * ramp
        seg = seg[x:]
    backup_version(path)
    _write_like(path, np.concatenate([head, seg, data[out_f:]]), sr)
