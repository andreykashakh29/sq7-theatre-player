"""SQ7 Theatre Player — запуск программы.

Параметр --selftest <файл>: открыть окно, прогнать базовые проверки и записать
результат в файл (используется при сборке на GitHub, чтобы проверить готовый exe)."""
import os
import sys
import traceback

SELFTEST = "--selftest" in sys.argv
if SELFTEST:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.config import Config, data_dir  # noqa: E402

cfg = Config.load()
if cfg.get("use_asio", True):
    os.environ.setdefault("SD_ENABLE_ASIO", "1")   # sounddevice загрузит PortAudio с поддержкой ASIO

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
from app.mainwindow import MainWindow                    # noqa: E402


def excepthook(et, ev, tb):
    text = "".join(traceback.format_exception(et, ev, tb))
    try:
        (data_dir() / "errors.log").open("a", encoding="utf-8").write(text + "\n")
    except Exception:
        pass
    sys.__excepthook__(et, ev, tb)  # программа не падает: ошибка пишется в errors.log


def selftest(app, out_path):
    """Проверки без звуковой карты: окно, импорт папки с тестовыми треками, запуск, пауза."""
    import tempfile
    import time
    import numpy as np
    import soundfile as sf
    lines = []
    ok = True
    try:
        from app.audio import Engine, sd, SD_ERROR
        lines.append(f"sounddevice: {'OK' if sd else 'нет — ' + SD_ERROR}")
        if sd:
            lines.append(f"устройств вывода: {len(Engine.list_devices())}")
        cfg["remote_enabled"] = False
        cfg["sq_ip"] = "127.0.0.1"
        w = MainWindow(cfg)
        w.show()
        d = tempfile.mkdtemp(prefix="sq7test_")
        sr = 48000
        for name in ("10 Поклоны.wav", "2 Увертюра.wav", "1 Вход.mp3"):
            t = np.arange(sr * 2) / sr
            y = (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
            try:
                sf.write(os.path.join(d, name), np.stack([y, y], 1), sr)
            except Exception as e:
                lines.append(f"запись {name}: {e}")
        w.add_folder_playlists([d])
        end = time.time() + 3
        while time.time() < end:
            app.processEvents()
            time.sleep(0.02)
        names = [t.name for t in w.show_.tracks]
        lines.append(f"плейлист: {names}")
        expected = [n for n in ("Вход", "Увертюра", "Поклоны") if n in names]
        ok &= len(names) >= 2 and names == expected        # порядок по номерам: 1, 2, 10
        w.start(0)
        app.processEvents()
        w.pause_toggle()
        lines.append("пуск/пауза: OK")
        w.stop_all()
        w.close()
    except Exception:
        ok = False
        lines.append(traceback.format_exc())
    lines.append("RESULT: " + ("OK" if ok else "FAIL"))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return 0 if ok else 1


def main():
    sys.excepthook = excepthook
    app = QApplication(sys.argv)
    app.setApplicationName("SQ7 Theatre Player")
    from PySide6.QtCore import QTranslator, QLibraryInfo, QLocale
    tr = QTranslator(app)        # русские надписи на стандартных кнопках (Да/Нет/Отмена)
    if tr.load(QLocale("ru"), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(tr)
    if SELFTEST:
        i = sys.argv.index("--selftest")
        out = sys.argv[i + 1] if len(sys.argv) > i + 1 else "selftest.txt"
        sys.exit(selftest(app, out))
    try:
        w = MainWindow(cfg)
    except Exception:
        QMessageBox.critical(None, "Ошибка запуска", traceback.format_exc())
        raise
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
