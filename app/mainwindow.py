"""Главное окно SQ7 Theatre Player."""
import csv
import json
import math
import queue
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QObject, Signal, QEvent, QFileSystemWatcher
from PySide6.QtGui import QAction, QKeySequence, QColor
from PySide6.QtWidgets import (QMainWindow, QCheckBox, QMenu, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
                               QTabWidget, QSplitter, QPlainTextEdit, QDoubleSpinBox, QSpinBox, QFileDialog,
                               QMessageBox, QInputDialog, QLineEdit, QTreeWidgetItem, QFormLayout, QApplication,
                               QAbstractSpinBox, QComboBox, QTextEdit, QButtonGroup, QGridLayout)

from . import audacity as aud
from .audio import Engine, AudioCache, analyze, windows_audio_signature
from .config import APP_NAME, VERSION, data_dir
from .model import Show, AUDIO_EXT
from .remote import RemoteServer
from .settings_dialog import SettingsDialog
from .sq7 import SQ7Link
from .extras import ExtrasMixin, ExtrasMixin2, ExtrasMixin3, ExtrasMixin4
from . import anim
from .theme import full_style, btn_style, glow_color, mix
from .widgets import (DeckWidget, PlaylistTree, PlaylistTabs, BigCountdown, chip, set_chip, fmt, DECK_COLORS,
                      POST_NAME, POST_SHORT, HelpDialog, app_icon)




class Bridge(QObject):
    sqStatus = Signal(str)
    log = Signal(str)
    sqParam = Signal(int, int, int)


class MainWindow(ExtrasMixin, ExtrasMixin2, ExtrasMixin3, ExtrasMixin4, QMainWindow):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        anim.set_enabled(cfg.get("animations", True))
        self.setWindowTitle(f"{APP_NAME} — {VERSION}")
        self.resize(1440, 960)
        self.setStyleSheet(full_style())
        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)   # папку можно бросить в любое место окна
        self.show_ = Show()
        sr = int(cfg.get("samplerate", 48000))
        self.engine = Engine(sr, int(cfg.get("blocksize", 512)))
        self.cache = AudioCache(sr, int(cfg.get("preload_count", 6)))
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.analysis = {}            # uid -> результат анализа
        self.analysis_q = queue.Queue()
        self.mode = "reh"
        self.show_started = None      # секундомер спектакля
        self.active = "A"
        self.cursor = 0
        self.pending = None           # (uid, время запуска, имя предыдущего)
        self.log_lines = []
        self.on_backup = False
        self.stereo = False
        self.audio_sig = windows_audio_signature()
        self.next_audio_check = 0.0
        self.last_tick = time.monotonic()
        self.big = None
        self.bridge = Bridge()
        self.bridge.sqStatus.connect(self._sq_status)
        self.bridge.log.connect(self.add_log)
        self.watcher = QFileSystemWatcher()
        self.watcher.fileChanged.connect(self._file_changed)
        self.audacity = aud.AudacityBridge(lambda: self.cfg.get("audacity_exe"), self.add_log)

        self._build_ui()
        self._build_extras()
        self._build_extras2()
        self._build_extras3()
        self._build_extras4()
        self._open_audio()
        self.sq = SQ7Link(cfg, on_status=self.bridge.sqStatus.emit, on_log=self.bridge.log.emit,
                          on_param=self.bridge.sqParam.emit)
        self.mixer = None
        self.bridge.sqParam.connect(self._sq_param)
        self.sq.start()
        self.remote = None
        if cfg.get("remote_enabled"):
            self.remote = RemoteServer(cfg.get("remote_port", 8080), cfg.get("remote_pin", "4821"))
            if not self.remote.start():
                self.add_log("Пульт с телефона: порт занят, не запущен")
                self.remote = None
        self.set_mode("reh", ask_pin=False, quiet=True)
        self._restore_session()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(40)
        self.autosave_timer = QTimer(self)
        self.autosave_timer.timeout.connect(self._autosave)
        self.autosave_timer.start(5000)
        QApplication.instance().installEventFilter(self)

    # ================================================================== интерфейс
    def _card(self):
        f = QFrame()
        f.setObjectName("card")
        return f

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(12, 12, 12, 8)
        v.setSpacing(10)

        # ---- верхняя панель
        self.topbar = self._card()
        h = QHBoxLayout(self.topbar)
        h.setContentsMargins(12, 8, 12, 8)
        t = QLabel("<span style='color:#F06595'>●</span><span style='color:#34D399'>●</span> "
                   f"<b>{APP_NAME}</b>")
        t.setStyleSheet("font-size:15px;background:transparent;letter-spacing:0.3px")
        h.addWidget(t)
        self.btn_reh = QPushButton("Репетиция")
        self.btn_show = QPushButton("Спектакль")
        grp = QButtonGroup(self)
        for b in (self.btn_reh, self.btn_show):
            b.setCheckable(True)
            b.setMinimumHeight(38)
            grp.addButton(b)
            h.addWidget(b)
        self.btn_reh.clicked.connect(lambda: self.set_mode("reh"))
        self.btn_show.clicked.connect(lambda: self.set_mode("show"))
        self.btn_pause = QPushButton("⏯  Пауза / пуск")
        self.btn_pause.setStyleSheet(btn_style("play"))
        self.btn_pause.clicked.connect(self.pause_toggle)
        self.btn_fade = QPushButton("◢  Затухание (F)")
        self.btn_fade.setStyleSheet(btn_style("fade"))
        self.btn_fade.clicked.connect(self.fade_active)
        self.btn_stop = QPushButton("■  Стоп всё")
        self.btn_stop.setStyleSheet(btn_style("stop"))
        self.btn_stop.clicked.connect(self.stop_all)
        for b, kind in ((self.btn_pause, "play"), (self.btn_fade, "fade"), (self.btn_stop, "stop")):
            b.setMinimumHeight(38)
            b.setFocusPolicy(Qt.NoFocus)
            anim.glow(b, glow_color(kind))
            h.addWidget(b)
        anim.glow(self.btn_reh, glow_color("reh"))
        anim.glow(self.btn_show, glow_color("show"))
        self.btn_reh.setStyleSheet(btn_style("reh", True))
        self.btn_show.setStyleSheet(btn_style("show", True))
        clk = QVBoxLayout()
        clk.setSpacing(0)
        self.clock = QLabel("0:00")
        self.clock.setStyleSheet("font-family:'Cascadia Mono',Consolas,monospace;font-size:24px;font-weight:700;background:transparent")
        self._clock_style = None
        self.clock_sub = QLabel("нет активного трека")
        self.clock_sub.setStyleSheet("color:#9AA3B2;font-size:11px;background:transparent")
        clk.addWidget(self.clock)
        clk.addWidget(self.clock_sub)
        h.addLayout(clk)
        self.show_timer = QLabel("")
        self.show_timer.setToolTip("Сколько идёт спектакль (с первого запуска в режиме «Спектакль»)")
        self.show_timer.setStyleSheet("color:#9AA3B2;font-family:Consolas,monospace;font-size:13px;background:transparent")
        h.addWidget(self.show_timer)
        b = QPushButton("⛶ Отсчёт")
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(self.open_big)
        h.addWidget(b)
        h.addStretch(1)
        self._topbar_layout = h
        self.sq_lbl = chip("Пульт: поиск…", "info")
        h.addWidget(self.sq_lbl)
        b = QPushButton("🎚 Пульт")
        b.setToolTip("Микшер SQ7: фейдеры, Mute, сцены (F9)")
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(self.open_mixer)
        h.addWidget(b)
        b = QPushButton("Настройки")
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(self.open_settings)
        h.addWidget(b)
        v.addWidget(self.topbar)

        # ---- плашки
        self.reh_banner = QLabel()
        self.reh_banner.setWordWrap(True)
        self.reh_banner.setStyleSheet("background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #241A45,stop:1 #15121F);"
                                      "border:1px solid #6D3FE0;border-radius:12px;padding:8px 14px;color:#DDD6FE")
        v.addWidget(self.reh_banner)
        self.restore_bar = self._card()
        self.restore_bar.setStyleSheet("#card{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #0F2A3A,stop:1 #111821);"
                                       "border-color:#38BDF8}")
        rh = QHBoxLayout(self.restore_bar)
        self.restore_lbl = QLabel()
        self.restore_lbl.setWordWrap(True)
        self.restore_lbl.setStyleSheet("background:transparent")
        rb = QPushButton("Продолжить с этого места")
        rb.setStyleSheet(btn_style("play"))
        rb.clicked.connect(lambda: (anim.slide_visible(self.restore_bar, False), self.engine.play(self.active)))
        rc = QPushButton("Закрыть")
        rc.clicked.connect(lambda: anim.slide_visible(self.restore_bar, False))
        rh.addWidget(self.restore_lbl, 1)
        rh.addWidget(rb)
        rh.addWidget(rc)
        self.restore_bar.hide()
        v.addWidget(self.restore_bar)

        # ---- посты (деки) и низ — в вертикальном разделителе, высоту можно менять мышью
        vsplit = QSplitter(Qt.Vertical)
        vsplit.setChildrenCollapsible(False)
        decks_box = QWidget()
        dv = QVBoxLayout(decks_box)
        dv.setContentsMargins(0, 0, 0, 0)
        dv.setSpacing(8)
        self.decks = {}
        for d in ("A", "B"):
            w = DeckWidget(d)
            w.muteToggled.connect(lambda on, d=d: (self.engine.set_param(d, mute=on), self.sync_mute(d, on),
                                                   self.add_log(f"{POST_NAME[d]}: Mute {'вкл' if on else 'выкл'}")))
            w.fileDropped.connect(lambda path, d=d: self.drop_on_deck(d, path))
            w.soloToggled.connect(lambda on, d=d: self.engine.set_param(d, solo=on))
            w.gainChanged.connect(lambda g, d=d: self.engine.set_param(d, gain=g))
            w.ejectClicked.connect(lambda d=d: self.eject(d))
            w.wave.seekRequested.connect(lambda s, d=d: self.seek(d, s))
            w.wave.inRequested.connect(lambda s, d=d: self.set_point_from_wave(d, "in", s))
            w.wave.outRequested.connect(lambda s, d=d: self.set_point_from_wave(d, "out", s))
            for b in (w.mute, w.solo, w.eject):
                b.setFocusPolicy(Qt.NoFocus)
            w.gain.setFocusPolicy(Qt.NoFocus)
            self.decks[d] = w
            dv.addWidget(w, 1)
        vsplit.addWidget(decks_box)

        # ---- низ: плейлист + вкладки
        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.note_lbl = QLabel()
        self.note_lbl.setWordWrap(True)
        self.note_lbl.setStyleSheet("background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #33270C,stop:1 #1A1610);"
                                    "border:1px solid #A16207;border-left:4px solid #F59E0B;border-radius:12px;"
                                    "padding:6px 12px;color:#FEF3C7;font-size:17px;font-weight:700")
        lv.addWidget(self.note_lbl)
        self.pl_tabs = PlaylistTabs()
        self.pl_tabs.currentChanged.connect(self._switch_playlist)
        self.pl_tabs.tabMoved.connect(self._tabs_moved)
        self.pl_tabs.tabCloseRequested.connect(self._close_playlist)
        self.pl_tabs.renameRequested.connect(self._rename_playlist)
        lv.addWidget(self.pl_tabs)
        self._left_layout = lv
        self.tree = PlaylistTree()
        self.tree.currentItemChanged.connect(self._tree_current)
        self.tree.itemDoubleClicked.connect(lambda it, c: self.start(self.tree.indexOfTopLevelItem(it)))
        self.tree.filesDropped.connect(self._drop_paths)
        self.tree.orderChanged.connect(self._reorder)
        lv.addWidget(self.tree, 1)
        hint = QLabel("↑ ↓ выбор · Enter пуск · Пробел пауза · F затухание · Esc стоп всё · 1 / 2 пост · "
                      "<b>F1 — все клавиши</b>")
        hint.setStyleSheet("color:#9AA3B2;font-size:11px")
        hint.setWordWrap(True)
        lv.addWidget(hint)
        split.addWidget(left)
        self.tabs = QTabWidget()
        self._build_tabs()
        self.tabs.currentChanged.connect(lambda i: anim.fade_in(self.tabs.widget(i), 170))
        split.addWidget(self.tabs)
        split.setSizes([900, 520])
        vsplit.addWidget(split)
        vsplit.setStretchFactor(0, 2)
        vsplit.setStretchFactor(1, 3)
        vsplit.setSizes([360, 480])
        v.addWidget(vsplit, 1)

        # ---- строка состояния
        st = QHBoxLayout()
        self.chip_mode = chip("", "reh")
        self.chip_norm = chip("Выравнивание громкости: вкл")
        self.chip_mem = chip("В памяти: —", "info")
        self.chip_save = chip("Автосохранение: —")
        self.chip_audio = chip("Звук: —")
        for c in (self.chip_mode, self.chip_norm, self.chip_mem, self.chip_save, self.chip_audio):
            st.addWidget(c)
        st.addStretch(1)
        v.addLayout(st)

        act = QAction(self)
        act.setShortcut(QKeySequence("F11"))
        act.triggered.connect(self.open_big)
        self.addAction(act)

    def _build_tabs(self):
        # Импорт
        t = QWidget()
        v = QVBoxLayout(t)
        drop = QLabel("Перетащите папку или файлы прямо на плейлист.\n"
                      "Треки встают по номеру в начале названия: «1», «02», «10» → 1, 2, 10.\n"
                      "Файлы без номера идут в конец по алфавиту.")
        drop.setStyleSheet("border:2px dashed #3B4559;border-radius:14px;padding:18px;color:#AEB6C4;"
                           "background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #161B25,stop:1 #12161E)")
        drop.setWordWrap(True)
        v.addWidget(drop)
        g = QGridLayout()
        b1 = QPushButton("Заменить плейлист папкой…")
        b1.clicked.connect(lambda: self._pick_folder(replace=True))
        b2 = QPushButton("Папка → новый плейлист…")
        b2.clicked.connect(lambda: self._pick_folder(replace=False))
        b3 = QPushButton("Добавить файлы…")
        b3.clicked.connect(self._pick_files)
        b4 = QPushButton("Убрать выбранный трек (Delete)")
        b4.clicked.connect(self.delete_current)
        for i, b in enumerate((b1, b2, b3, b4)):
            g.addWidget(b, i // 2, i % 2)
        v.addLayout(g)
        v.addStretch(1)
        self.tab_import = t
        self.tabs.addTab(t, "Импорт")

        # Трек
        t = QWidget()
        tv = QVBoxLayout(t)
        f = QFormLayout()
        f.setVerticalSpacing(10)
        tv.addLayout(f)
        tv.addStretch(1)
        self.tr_name = QLabel("—")
        self.tr_name.setStyleSheet("font-weight:700")
        f.addRow(self.tr_name)
        self.tr_note = QPlainTextEdit()
        self.tr_note.setFixedHeight(64)
        self.tr_note.setPlaceholderText("Подсказка: например, «Ждать реплику…»")
        self.tr_note.textChanged.connect(self._note_changed)
        f.addRow("Заметка:", self.tr_note)
        self.tr_in, self.tr_out = QDoubleSpinBox(), QDoubleSpinBox()
        for s in (self.tr_in, self.tr_out):
            s.setDecimals(1)
            s.setRange(0, 36000)
            s.setSuffix(" с")
            s.setSingleStep(0.5)
        self.tr_in.valueChanged.connect(lambda x: self._set_point("in", x))
        self.tr_out.valueChanged.connect(lambda x: self._set_point("out", x))
        r1, r2 = QHBoxLayout(), QHBoxLayout()
        bi = QPushButton("= текущая позиция")
        bi.clicked.connect(lambda: self._point_from_pos("in"))
        bo = QPushButton("= текущая позиция")
        bo.clicked.connect(lambda: self._point_from_pos("out"))
        r1.addWidget(self.tr_in, 1)
        r1.addWidget(bi)
        r2.addWidget(self.tr_out, 1)
        r2.addWidget(bo)
        f.addRow("IN (вход):", r1)
        f.addRow("OUT (выход):", r2)
        self.tr_chain = QSpinBox()
        self.tr_chain.setRange(0, 999)
        self.tr_chain.setSpecialValueText("ничего")
        self.tr_chain.valueChanged.connect(self._chain_changed)
        self.tr_delay = QDoubleSpinBox()
        self.tr_delay.setRange(0, 600)
        self.tr_delay.setSuffix(" с")
        self.tr_delay.valueChanged.connect(self._chain_changed)
        r3 = QHBoxLayout()
        r3.addWidget(QLabel("трек №"))
        r3.addWidget(self.tr_chain)
        r3.addWidget(QLabel("через"))
        r3.addWidget(self.tr_delay)
        r3.addStretch(1)
        f.addRow("После окончания запустить:", r3)
        self.tr_fadein = QDoubleSpinBox()
        self.tr_fadein.setRange(0, 60)
        self.tr_fadein.setSingleStep(0.5)
        self.tr_fadein.setSuffix(" с")
        self.tr_fadein.setSpecialValueText("сразу")
        self.tr_fadein.valueChanged.connect(lambda x: self._set_opt("fade_in", x))
        self.tr_level = QDoubleSpinBox()
        self.tr_level.setRange(-30, 12)
        self.tr_level.setSingleStep(1)
        self.tr_level.setSuffix(" дБ")
        self.tr_level.valueChanged.connect(lambda x: self._set_opt("level_db", x))
        r4 = QHBoxLayout()
        r4.addWidget(QLabel("нарастание"))
        r4.addWidget(self.tr_fadein)
        r4.addWidget(QLabel("уровень"))
        r4.addWidget(self.tr_level)
        r4.addStretch(1)
        f.addRow("Старт:", r4)
        self.tr_loop = QCheckBox("Зациклить (фон) — играет по кругу IN → OUT, увести клавишей F")
        self.tr_loop.toggled.connect(lambda on: self._set_opt("loop", on))
        self.tr_fadeoth = QCheckBox("При запуске плавно увести другой пост")
        self.tr_fadeoth.toggled.connect(lambda on: self._set_opt("fade_others", on))
        f.addRow(self.tr_loop)
        f.addRow(self.tr_fadeoth)
        self.tr_info = QLabel("")
        self.tr_info.setStyleSheet("color:#9AA3B2;font-size:12px")
        self.tr_info.setWordWrap(True)
        f.addRow(self.tr_info)
        self.track_edit_widgets = [self.tr_note, self.tr_in, self.tr_out, self.tr_chain, self.tr_delay, bi, bo,
                                   self.tr_fadein, self.tr_level, self.tr_loop, self.tr_fadeoth]
        self.tabs.addTab(t, "Трек")

        # Сэмплер
        t = QWidget()
        sv = QVBoxLayout(t)
        top = QHBoxLayout()
        top.addWidget(QLabel("Быстрые звуки поверх постов. Звучат через:"))
        self.pad_post = QComboBox()
        self.pad_post.addItems(["1 пост", "2 пост"])
        self.pad_post.setCurrentIndex(1 if self.cfg.get("sampler_post", "A") == "B" else 0)
        self.pad_post.currentIndexChanged.connect(lambda i: (self.cfg.__setitem__("sampler_post", "AB"[i]), self.cfg.save()))
        top.addWidget(self.pad_post)
        top.addStretch(1)
        sv.addLayout(top)
        g = QGridLayout()
        g.setSpacing(8)
        self.pad_btns = []
        for k in range(12):
            b = QPushButton()
            b.setMinimumHeight(64)
            b.setFocusPolicy(Qt.NoFocus)
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.clicked.connect(lambda _=False, k=k: self.pad_click(k))
            b.customContextMenuRequested.connect(lambda pos, k=k: self.pad_menu(k))
            g.addWidget(b, k // 4, k % 4)
            self.pad_btns.append(b)
        sv.addLayout(g)
        hint = QLabel("Клик или Ctrl+1 … Ctrl+0 — звук (повторный клик — заново). Пустой пэд в репетиции — "
                      "назначить файл; правая кнопка — заменить или очистить. Esc останавливает и сэмплер.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#9AA3B2;font-size:12px")
        sv.addWidget(hint)
        sv.addStretch(1)
        self.tab_pads = t
        self.tabs.addTab(t, "Сэмплер")

        # Audacity
        t = QWidget()
        v = QVBoxLayout(t)
        self.aud_status = QLabel("Audacity: не проверено")
        self.aud_file = QLabel("—")
        self.aud_file.setWordWrap(True)
        self.aud_file.setStyleSheet("font-family:Consolas,monospace;font-size:11px;color:#9AA3B2")
        v.addWidget(self.aud_status)
        v.addWidget(self.aud_file)
        g = QGridLayout()
        btns = [("Открыть в Audacity", self.aud_open), ("Забрать изменения", self.aud_take),
                ("Обрезать файл по IN/OUT", self.aud_trim), ("Удлинить: повтор финала +20 с", self.aud_extend),
                ("Вернуть прежнюю версию", self.aud_undo), ("Перечитать файл", lambda: self.reload_track(self.cursor))]
        for i, (txt, fn) in enumerate(btns):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            g.addWidget(b, i // 2, i % 2)
        v.addLayout(g)
        info = QLabel("Программа управляет Audacity через модуль mod-script-pipe "
                      "(Audacity → Правка → Параметры → Модули → mod-script-pipe: Включено, затем перезапуск). "
                      "Если модуль выключен, файл просто откроется в Audacity: после «Файл → Экспорт» поверх "
                      "того же файла программа сама перечитает трек. Старые версии лежат в папке «_версии».")
        info.setWordWrap(True)
        info.setStyleSheet("color:#9AA3B2;font-size:12px")
        v.addWidget(info)
        v.addStretch(1)
        self.tab_aud = t
        self.tabs.addTab(t, "Audacity")

        # Журнал
        t = QWidget()
        v = QVBoxLayout(t)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet("font-family:Consolas,monospace;font-size:12px")
        v.addWidget(self.log_view)
        b = QPushButton("Сохранить журнал (CSV)…")
        b.clicked.connect(self.save_log)
        v.addWidget(b)
        self.tabs.addTab(t, "Журнал")

        # Система
        t = QWidget()
        v = QVBoxLayout(t)
        g = QGridLayout()
        sys_btns = [("Открыть спектакль…", self.open_show), ("Сохранить спектакль", self.save_show),
                    ("Сохранить как…", lambda: self.save_show(as_new=True)), ("Экспорт спектакля в папку…", self.export_show),
                    ("Связь с пультом: кабель", lambda: self.sq.reconnect("lan")),
                    ("Связь с пультом: Wi-Fi", lambda: self.sq.reconnect("wifi")),
                    ("Звук: резервное устройство", lambda: self._switch_backup("тест")),
                    ("Звук: основное устройство", self._open_audio)]
        for i, (txt, fn) in enumerate(sys_btns):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            g.addWidget(b, i // 2, i % 2)
        v.addLayout(g)
        self.remote_lbl = QLabel("")
        self.remote_lbl.setWordWrap(True)
        self.remote_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.remote_lbl)
        v.addStretch(1)
        self.tab_sys = t
        self.tabs.addTab(t, "Система")
        self.tabs.setCurrentIndex(0)

    # ================================================================== звук
    def _route(self):
        return self.cfg["route_reh"] if self.mode == "reh" else self.cfg["route_show"]

    def _apply_route(self):
        if self.stereo or self.on_backup:
            self.engine.set_route({"A": [1, 2], "B": [1, 2]})
        else:
            self.engine.set_route(self._route())
        if hasattr(self, "decks"):
            self._update_routes()

    def _open_audio(self, why=""):
        """Открыть звук. «Авто» (по умолчанию): пульт SQ по USB, а если его нет —
        выход Windows по умолчанию (Bluetooth, AUX, USB, динамики ноутбука)."""
        need = self.engine.needed_channels(self.cfg["route_show"], self.cfg["route_reh"])
        label = self.cfg.get("audio_device", "")
        self.on_backup = False
        if not label:
            self.engine.rescan()
            dev, is_sq = self.engine.pick_auto()
            ok = self.engine.open_device(dev, need if is_sq else 2)
            if not ok and is_sq:      # пульт не открылся (например, ASIO занят) — пробуем другие его драйверы
                for d in [d for d in self.engine.list_devices() if self.engine.is_sq(d["name"]) and d is not dev]:
                    if self.engine.open_device(d, need):
                        ok = True
                        break
            if not ok:
                is_sq = False
                ok = self.engine.open_device(None, 2)
            self.stereo = (not is_sq) or self.engine.channels < need
        else:
            ok = self.engine.open(label, need)
            if not ok:
                ok = self.engine.open_device(None, 2)
            self.stereo = self.engine.channels < need
        self._apply_route()
        if ok:
            self._last_audio_err = None
            kind = "пульт SQ7" if not self.stereo else "стерео"
            set_chip(self.chip_audio, f"Звук: {self.engine.device_name} · {kind}" + (" · авто" if not label else ""), True)
            self.add_log(f"Звук → {self.engine.device_name} ({kind}, {self.engine.channels} кан.)" + (f" — {why}" if why else ""))
        else:
            set_chip(self.chip_audio, "Звук: нет устройства вывода", "bad")
            if getattr(self, "_last_audio_err", None) != self.engine.error:
                self.add_log("Звук: не удалось открыть устройство — " + self.engine.error)
            self._last_audio_err = self.engine.error
        return ok

    def _switch_backup(self, why=""):
        self.on_backup = True
        ok = self.engine.open(self.cfg.get("backup_device", ""), 2) or self.engine.open_device(None, 2)
        self._apply_route()
        msg = "Звук переведён на резервное устройство" + (f" ({why})" if why else "")
        self.add_log(msg + ("" if ok else " — НЕ УДАЛОСЬ: " + self.engine.error))
        set_chip(self.chip_audio, f"Звук: резерв — {self.engine.device_name}" if ok else "Звука нет!", False if ok else "bad")

    def _check_audio(self, now):
        """Раз в секунду: не подключили/отключили ли устройство, жив ли поток."""
        if now < self.next_audio_check:
            return
        self.next_audio_check = now + 1.0
        auto = not self.cfg.get("audio_device", "")
        sig = windows_audio_signature()
        changed = sig is not None and sig != self.audio_sig
        self.audio_sig = sig
        dead = self.engine.want_running and not self.engine.is_alive()
        no_stream = self.engine.stream is None
        if auto and (changed or dead or no_stream):
            self._open_audio("подключено или отключено устройство" if changed else "устройство пропало" if dead else "повторная попытка")
            if self.engine.stream is None:
                self.next_audio_check = now + 3.0
        elif not auto and dead and not self.on_backup:
            self._switch_backup("основное устройство пропало")

    # ================================================================== режимы
    def set_mode(self, mode, ask_pin=True, quiet=False):
        if mode == "reh" and self.mode == "show" and ask_pin:
            pin, ok = QInputDialog.getText(self, "PIN", "Выход из «Спектакля» в «Репетицию».\nВведите PIN:", QLineEdit.Password)
            if not ok or pin != str(self.cfg.get("pin", "1234")):
                self.btn_show.setChecked(True)
                if ok:
                    QMessageBox.warning(self, "PIN", "Неверный PIN")
                return
        if mode == "show" and self.mode != "show":
            self.show_started = None
        self.mode = mode
        reh = mode == "reh"
        self.btn_reh.setChecked(reh)
        self.btn_show.setChecked(not reh)
        target = "#7C3AED" if reh else "#DC2626"
        anim.color_anim(self, getattr(self, "_accent", target), target, self._paint_accent, ms=420, name="_accent_anim")
        self._apply_route()
        self._update_banner()
        if quiet:
            self.reh_banner.setVisible(reh)
        else:
            anim.slide_visible(self.reh_banner, reh)
        for tab in (self.tab_import, self.tab_aud, self.tab_sys):
            self.tabs.setTabVisible(self.tabs.indexOf(tab), reh)
        for w in self.track_edit_widgets:
            w.setEnabled(reh)
        self.tree.set_editable(reh)
        if hasattr(self, "pl_tabs"):
            self.refresh_tabs()
        for d in self.decks.values():
            d.set_editable(reh)
        set_chip(self.chip_mode, "Репетиция: звук в AUX, зал выключен" if reh else "Спектакль: звук в зал, правка заблокирована",
                 "reh" if reh else "show")
        self._update_routes()
        scene = self.cfg.get("scene_reh" if reh else "scene_show", 0)
        if scene and hasattr(self, "sq"):
            self.sq.recall_scene(scene)
        if not quiet:
            self.add_log("Режим: " + ("Репетиция" if reh else "Спектакль"))

    def _paint_accent(self, c):
        """Рамка верхней панели плавно перетекает в цвет режима."""
        self._accent = c.name()
        glow = QColor(c)
        glow.setAlpha(60)
        self.topbar.setStyleSheet(
            "#card{border:1px solid %s;background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(%d,%d,%d,40),"
            "stop:0.5 #171C26,stop:1 #12161E)}" % (c.name(), glow.red(), glow.green(), glow.blue()))

    def _update_banner(self):
        r = self.cfg["route_reh"]
        if self.stereo or self.on_backup:
            self.reh_banner.setText(f"<b>Репетиция.</b> Пульт SQ7 по USB не найден — оба поста звучат в стерео "
                                    f"на «{self.engine.device_name or 'нет устройства'}». При подключении пульта, "
                                    f"Bluetooth, AUX или USB выход переключится сам.")
        else:
            self.reh_banner.setText(f"<b>Репетиция.</b> Оба поста выводятся в каналы USB {r['A'][0]}–{r['A'][1]} / "
                                    f"{r['B'][0]}–{r['B'][1]}, которые на SQ7 пропатчены в AUX. В зал (LR) звук не идёт.")

    def _update_routes(self):
        if hasattr(self, "reh_banner"):
            self._update_banner()
        r = self._route()
        for d, w in self.decks.items():
            if self.on_backup or self.stereo:
                w.route.setText(f"Стерео → {self.engine.device_name or 'нет звука'}")
            else:
                l, rr = r[d]
                w.route.setText(f"USB {l}–{rr} → SQ7" + (" → AUX" if self.mode == "reh" else " → зал"))

    # ================================================================== плейлист
    def _start_analysis(self, items):
        for t in items:
            self.watcher.addPath(t.path)
            self.pool.submit(self._analyze_job, t.uid, t.path)

    def import_files(self, paths, replace=False):
        """Файлы — в текущий плейлист (replace — заменить его содержимое)."""
        if self.mode != "reh":
            return
        if replace:
            for d in ("A", "B"):
                if self.show_.index_of(self.engine.decks[d].uid) >= 0:
                    self.eject(d, quiet=True)
        items = self.show_.add_files(paths, replace=replace)
        if replace and len(paths) == 1 and Path(paths[0]).is_dir():
            self.show_.pl.name = Path(paths[0]).name
        self._start_analysis(items)
        if replace:
            self.cursor = 0
        self.refresh_playlist()
        self.add_log(("Плейлист заменён: " if replace else "Добавлено: ") + f"{len(items)} треков, по номерам в названии")

    def add_folder_playlists(self, folders):
        """Каждая папка — отдельный плейлист (вкладка), как в AIMP."""
        made = 0
        for f in folders:
            items = self.show_.new_playlist(Path(f).name, [f])
            if items:
                self.show_.pl.cursor = 0
                self._start_analysis(items)
                made += 1
                self.add_log(f"Новый плейлист «{Path(f).name}»: {len(items)} треков по номерам")
        self.cursor = 0
        self.refresh_playlist()
        return made

    # ---------- вкладки плейлистов
    def refresh_tabs(self):
        self.pl_tabs.blockSignals(True)
        while self.pl_tabs.count():
            self.pl_tabs.removeTab(0)
        for p in self.show_.playlists:
            self.pl_tabs.addTab(f"{p.name}  ({len(p.tracks)})")
        self.pl_tabs.setCurrentIndex(self.show_.current)
        self.pl_tabs.setTabsClosable(self.mode == "reh" and len(self.show_.playlists) > 1)
        self.pl_tabs.setMovable(self.mode == "reh")
        self.pl_tabs.blockSignals(False)

    def _switch_playlist(self, k):
        anim.fade_in(self.tree.viewport(), 160)
        if k < 0 or k >= len(self.show_.playlists) or k == self.show_.current:
            return
        self.show_.pl.cursor = self.cursor
        self.show_.current = k
        self.cursor = self.show_.pl.cursor
        self.refresh_playlist()

    def _tabs_moved(self, frm, to):
        pls = self.show_.playlists
        cur = pls[self.show_.current]
        pls.insert(to, pls.pop(frm))
        self.show_.current = pls.index(cur)

    def _close_playlist(self, k):
        if self.mode != "reh" or len(self.show_.playlists) < 2:
            return
        p = self.show_.playlists[k]
        if QMessageBox.question(self, "Плейлист", f"Убрать плейлист «{p.name}» из спектакля? Файлы на диске останутся.") != QMessageBox.Yes:
            return
        uids = {t.uid for t in p.tracks}
        for d in ("A", "B"):
            if self.engine.decks[d].uid in uids:
                self.eject(d, quiet=True)
        self.show_.pl.cursor = self.cursor
        cur = self.show_.pl
        self.show_.playlists.pop(k)
        self.show_.current = self.show_.playlists.index(cur) if cur in self.show_.playlists else min(k, len(self.show_.playlists) - 1)
        self.cursor = self.show_.pl.cursor
        self.add_log(f"Плейлист «{p.name}» убран")
        self.refresh_playlist()

    def _rename_playlist(self, k):
        if self.mode != "reh":
            return
        p = self.show_.playlists[k]
        name, ok = QInputDialog.getText(self, "Плейлист", "Название плейлиста:", QLineEdit.Normal, p.name)
        if ok and name.strip():
            p.name = name.strip()
            self.refresh_tabs()

    def _analyze_job(self, uid, path):
        try:
            res = analyze(path, float(self.cfg.get("target_lufs", -16)))
            self.analysis_q.put((uid, res, None))
        except Exception as e:
            self.analysis_q.put((uid, None, str(e)))

    def _apply_analysis(self, uid, res, err):
        t = self.show_.by_uid(uid)
        if not t:
            return
        if err:
            self.add_log(f"Не удалось прочитать «{t.name}»: {err}")
            return
        self.analysis[uid] = res
        dur = float(res["dur"])
        t.dur = dur
        if not t.analyzed or not t.user_in_out:
            if self.cfg.get("auto_trim_silence", True) and not t.user_in_out:
                t.in_s, t.out_s = float(res["sil_in"]), float(res["sil_out"])
            elif not t.analyzed:
                t.in_s, t.out_s = 0.0, dur
        t.out_s = min(t.out_s, dur) if t.out_s > 0 else dur
        t.in_s = min(t.in_s, max(0.0, t.out_s - 0.1))
        t.norm_gain = float(res["gain"]) if self.cfg.get("normalize", True) else 1.0
        t.analyzed = True
        for d, w in self.decks.items():
            if self.engine.decks[d].uid == uid:
                w.wave.set_track(res["peaks"], res["rms"], dur, t.in_s, t.out_s, t.name)
        self._refresh_row(self.show_.index_of(uid))
        if self.show_.index_of(uid) == self.cursor:
            self._load_track_tab()

    def refresh_playlist(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        for i, t in enumerate(self.show_.tracks):
            it = QTreeWidgetItem(["", "", "", "", "", ""])
            it.setData(0, Qt.UserRole, t.uid)
            it.setFlags(it.flags() & ~Qt.ItemIsDropEnabled)
            self.tree.addTopLevelItem(it)
            self._refresh_row(i, it)
        self.cursor = max(0, min(self.cursor, len(self.show_.tracks) - 1))
        if self.show_.tracks:
            self.tree.setCurrentItem(self.tree.topLevelItem(self.cursor))
        self.tree.blockSignals(False)
        if hasattr(self, "search"):
            self._apply_filter()
        self.refresh_tabs()
        self._load_track_tab()
        self._preload_next()

    def _refresh_row(self, i, it=None):
        if i < 0 or i >= len(self.show_.tracks):
            return
        it = it or self.tree.topLevelItem(i)
        if it is None:
            return
        t = self.show_.tracks[i]
        it.setText(0, str(i + 1))
        it.setText(1, {"A": "П1", "B": "П2"}.get(t.post, ""))
        if t.post:
            it.setForeground(1, QColor(DECK_COLORS[t.post]["edge"]))
        it.setText(2, t.name + (f"  · v{t.ver}" if t.ver > 1 else ""))
        ci = self.show_.index_of(t.chain_to) if t.chain_to else -1
        opts = []
        if t.loop:
            opts.append("⟲ петля")
        if t.fade_in > 0:
            opts.append(f"↗ {t.fade_in:g} с")
        if t.fade_others:
            opts.append("↘ уводит другой")
        if t.level_db:
            opts.append(f"{t.level_db:+g} дБ")
        if t.marks:
            np_ = sum(1 for m in t.marks if m.get("pause"))
            opts.append(f"⚑ {len(t.marks)}" + (f" (⏸{np_})" if np_ else ""))
        if t.scene:
            opts.append(f"🎛 сц.{t.scene}")
        if ci >= 0:
            opts.append(f"↪ {ci + 1} через {t.chain_delay:g} с")
        it.setText(3, "  ".join(opts))
        self._decorate_row(t, it)
        it.setText(5, fmt(t.length) if t.analyzed else "…")
        it.setToolTip(2, t.path)

    def _status_text(self, t):
        if self.pending and self.pending[0] == t.uid:
            return f"СТАРТ ЧЕРЕЗ {max(0, int(self.pending[1] - time.monotonic()) + 1)} С", "#A5B4FC"
        for d in ("A", "B"):
            s = self.engine.snapshot(d)
            if s["uid"] == t.uid and s["loaded"]:
                if s["pos"] < s["out"] - 0.01:
                    return ("ИГРАЕТ · " if s["playing"] else "ПАУЗА · ") + POST_SHORT[d], DECK_COLORS[d]["edge"]
                return "СЫГРАН", "#6B7385"
        return "", "#6B7385"

    def _tree_current(self, cur, prev):
        if cur is None:
            return
        self.cursor = self.tree.indexOfTopLevelItem(cur)
        self._load_track_tab()
        self._preload_next()

    def set_cursor(self, i):
        if not self.show_.tracks:
            return
        self.cursor = max(0, min(len(self.show_.tracks) - 1, i))
        it = self.tree.topLevelItem(self.cursor)
        self.tree.setCurrentItem(it)
        if it is not None:
            self.tree.scrollToItem(it)

    def _reorder(self, uids):
        order = {u: k for k, u in enumerate(uids)}
        cur_uid = self.show_.tracks[self.cursor].uid if self.show_.tracks else None
        self.show_.tracks.sort(key=lambda t: order.get(t.uid, 10 ** 6))
        self.cursor = max(0, self.show_.index_of(cur_uid))
        self.refresh_playlist()

    def delete_current(self):
        if self.mode != "reh" or not self.show_.tracks:
            return
        t = self.show_.tracks[self.cursor]
        for d in ("A", "B"):
            if self.engine.decks[d].uid == t.uid:
                self.eject(d, quiet=True)
        self.push_undo(t, self.cursor, self.show_.pl)
        self.show_.tracks.pop(self.cursor)
        for x in self.show_.tracks:
            if x.chain_to == t.uid:
                x.chain_to = None
        self.add_log(f"Убран из плейлиста: «{t.name}»")
        self.refresh_playlist()

    def _preload_next(self):
        tr = self.show_.tracks
        if tr:
            paths = [t.path for t in tr[self.cursor:self.cursor + 2]]
            self.cache.preload(paths)
            nm = tr[self.cursor].name
            set_chip(self.chip_mem, f"В памяти: «{nm if len(nm) <= 28 else nm[:27] + '…'}»", "info")

    def _pick_folder(self, replace):
        p = QFileDialog.getExistingDirectory(self, "Папка спектакля")
        if p:
            if replace:
                self.import_files([p], replace=True)
            else:
                self.add_folder_playlists([p])

    def _pick_files(self):
        ext = " ".join("*" + e for e in sorted(AUDIO_EXT))
        ps, _ = QFileDialog.getOpenFileNames(self, "Треки", "", f"Аудио ({ext})")
        if ps:
            self.import_files(ps, replace=False)

    # ================================================================== воспроизведение
    def _ensure_analysis(self, t):
        if t.uid not in self.analysis:
            res = analyze(t.path, float(self.cfg.get("target_lufs", -16)))
            self._apply_analysis(t.uid, res, None)
        return self.analysis[t.uid]

    def _free_deck(self):
        a, b = self.engine.snapshot("A"), self.engine.snapshot("B")
        if not a["playing"]:
            return "A"
        if not b["playing"]:
            return "B"
        return "B" if self.active == "A" else "A"

    def _load_into(self, deck, t, pos=None, play=True):
        res = self._ensure_analysis(t)
        data = self.cache.get(t.path)
        self.engine.load(deck, data, t.uid, t.in_s, t.out_s, self._track_gain(t),
                         float(self.cfg.get("fade_out_sec", 2.0)), t.loop,
                         [m["t"] for m in t.marks if m.get("pause")])
        self.decks[deck].wave.set_track(res["peaks"], res["rms"], t.dur, t.in_s, t.out_s, t.name)
        self.decks[deck].wave.set_fades(t.fade_in, float(self.cfg.get("fade_out_sec", 2.0)), t.loop)
        self.decks[deck].wave.set_marks(t.marks)
        if play:
            self.engine.play(deck, pos, fade_in=t.fade_in if pos is None else 0.0)
        elif pos is not None:
            self.engine.seek(deck, pos, play=False)

    @staticmethod
    def _track_gain(t):
        return t.norm_gain * (10 ** (t.level_db / 20))

    def start(self, i, from_s=None):
        if i < 0 or i >= len(self.show_.tracks):
            return
        if from_s is None and not self.go_guard():
            return
        self.start_track(self.show_.tracks[i], from_s, label=f"{i + 1}. ")
        if self.cfg.get("auto_advance"):
            self.set_cursor(i + 1)

    def start_track(self, t, from_s=None, label=""):
        """Запуск трека: на закреплённом посту (1 → A, 2 → B), иначе на свободной деке."""
        deck = t.post if t.post in ("A", "B") else self._free_deck()
        if t.fade_others:                      # «увести другой пост» при запуске (как в Multiplay/QLab)
            other = "B" if deck == "A" else "A"
            if self.engine.fade_out(other, float(self.cfg.get("fade_out_sec", 2.0)) or 2.0):
                self.add_log(f"{POST_NAME[other]}: уводится при запуске «{t.name}»")
        if self.mode == "show" and self.show_started is None:
            self.show_started = time.monotonic()
        if t.scene:
            self.sq.recall_scene(t.scene)
        try:
            self._load_into(deck, t, from_s)
        except Exception as e:
            self.add_log(f"Ошибка запуска «{t.name}»: {e}")
            return
        self.active = deck
        if self.pending and self.pending[0] == t.uid:
            self.pending = None
        post = {"A": "1-й пост", "B": "2-й пост"}[deck]
        self.add_log(f"Пуск: {label}«{t.name}» → {post}" + (" (закреплён)" if t.post else ""))
        self.restore_bar.hide()

    def pause_toggle(self):
        tr = self.show_.tracks
        target = None
        if tr:
            uid = tr[self.cursor].uid
            for d in ("A", "B"):
                s = self.engine.snapshot(d)
                if s["uid"] == uid and s["loaded"] and s["pos"] < s["out"] - 0.01:
                    target = d
        target = target or self.active
        r = self.engine.toggle(target)
        if r:
            self.active = target
            s = self.engine.snapshot(target)
            self.add_log(f"{POST_NAME[target]}: {'пауза' if r == 'pause' else 'продолжить'} на {fmt(s['pos'])}")
        self.restore_bar.hide()

    def assign_post(self, post):
        t = self._cur_track()
        if not t:
            return
        if self.mode != "reh":
            self.add_log("Назначать посты можно в режиме «Репетиция»")
            return
        t.post = None if (post is None or t.post == post) else post   # повторное нажатие снимает метку
        self._refresh_row(self.cursor)
        names = {"A": "1-м постом", "B": "2-м постом"}
        self.add_log(f"«{t.name}» закреплён за {names[t.post]}" if t.post else f"«{t.name}»: пост не закреплён (свободная дека)")
        self._load_track_tab()

    # ---------- сэмплер
    def refresh_pads(self):
        active = self.engine.active_pads()
        for k, b in enumerate(self.pad_btns):
            pd = self.show_.pads[k]
            key = f"Ctrl+{(k + 1) % 10}" if k < 10 else f"пэд {k + 1}"
            name = pd["name"] if pd else ("+ назначить" if self.mode == "reh" else "—")
            txt = f"{key}\n{name}"
            if b.text() != txt:
                b.setText(txt)
            on = k in active
            style = ("background:#3A2A0F;border:1px solid #F5A524;color:#FFFFFF" if on else
                     "background:#1E232C" if pd else "background:#12151B;color:#6B7385;border:1px dashed #3A4150")
            if b.property("st") != style:
                b.setStyleSheet(style)
                b.setProperty("st", style)

    def pad_click(self, k):
        pd = self.show_.pads[k]
        if not pd:
            if self.mode == "reh":
                self._assign_pad(k)
            return
        try:
            data = self.cache.get(pd["path"])
        except Exception as e:
            self.add_log(f"Сэмплер: не удалось открыть «{pd['name']}»: {e}")
            return
        gain = 0.8 * 10 ** (float(pd.get("gain_db", 0)) / 20)
        self.engine.play_shot(data, gain, self.cfg.get("sampler_post", "A"), pad=k)
        self.add_log(f"Сэмплер: {pd['name']}")

    def _assign_pad(self, k):
        ext = " ".join("*" + e for e in sorted(AUDIO_EXT))
        p, _ = QFileDialog.getOpenFileName(self, f"Звук для пэда {k + 1}", "", f"Аудио ({ext})")
        if p:
            from .model import parse_name
            self.show_.pads[k] = {"path": p, "name": parse_name(p)[1], "gain_db": 0.0}
            self.cache.preload([p])
            self.refresh_pads()
            self.add_log(f"Сэмплер: пэд {k + 1} — «{self.show_.pads[k]['name']}»")

    def pad_menu(self, k):
        if self.mode != "reh":
            return
        m = QMenu(self)
        a1 = m.addAction("Назначить файл…")
        a2 = m.addAction("Очистить") if self.show_.pads[k] else None
        r = m.exec(self.pad_btns[k].mapToGlobal(self.pad_btns[k].rect().center()))
        if r is a1:
            self._assign_pad(k)
        elif a2 is not None and r is a2:
            self.show_.pads[k] = None
            self.refresh_pads()

    def fade_all(self):
        sec = float(self.cfg.get("fade_out_sec", 2.0)) or 2.0
        for d in ("A", "B"):
            if self.engine.fade_out(d, sec):
                self.add_log(f"{POST_NAME[d]}: затухание {sec:g} с (всё)")

    def fade_active(self):
        """F: плавно увести играющий пост (выбранный трек, иначе активный пост; если играют оба — оба)."""
        sec = float(self.cfg.get("fade_out_sec", 2.0)) or 2.0
        tr = self._cur_track()
        targets = [d for d in ("A", "B") if self.engine.snapshot(d)["playing"]
                   and tr is not None and self.engine.snapshot(d)["uid"] == tr.uid]
        if not targets:
            targets = [d for d in ("A", "B") if self.engine.snapshot(d)["playing"]]
        for d in targets:
            if self.engine.fade_out(d, sec):
                self.add_log(f"{POST_NAME[d]}: затухание {sec:g} с")

    def stop_all(self):
        self.engine.stop_shots()
        if self.pfl is not None:
            self.pfl.close()
            self.pfl, self.pfl_uid = None, None
        for d in ("A", "B"):
            self.engine.stop(d)
        self.pending = None
        self.add_log("Стоп всё")

    def eject(self, d, quiet=False):
        self.engine.eject(d)
        self.decks[d].wave.clear()
        if not quiet:
            self.add_log(f"{POST_NAME[d]}: трек выгружен")

    def seek(self, d, sec):
        if self.mode == "show" and self.cfg.get("show_seek_lock"):
            self.add_log("Перемотка кликом выключена в режиме «Спектакль» (меню «Воспроизведение»)")
            return
        self.engine.seek(d, sec, play=True)
        self.active = d
        self.add_log(f"{POST_NAME[d]}: играть с {fmt(sec)}")

    # ================================================================== вкладка «Трек»
    def _cur_track(self):
        tr = self.show_.tracks
        return tr[self.cursor] if tr and 0 <= self.cursor < len(tr) else None

    def _load_track_tab(self):
        t = self._cur_track()
        ws = [self.tr_note, self.tr_in, self.tr_out, self.tr_chain, self.tr_delay,
              self.tr_fadein, self.tr_level, self.tr_loop, self.tr_fadeoth]
        for w in ws:
            w.blockSignals(True)
        if t:
            post = {"A": "  ·  1-й пост", "B": "  ·  2-й пост"}.get(t.post, "  ·  пост: любой свободный")
            self.tr_name.setText(f"{self.cursor + 1}. {t.name}  ·  v{t.ver}  ·  {fmt(t.dur)}{post}")
            if self.tr_note.toPlainText() != t.note:
                self.tr_note.setPlainText(t.note)
            self.tr_in.setValue(t.in_s)
            self.tr_out.setValue(t.out_s)
            ci = self.show_.index_of(t.chain_to) if t.chain_to else -1
            self.tr_chain.setMaximum(len(self.show_.tracks))
            self.tr_chain.setValue(ci + 1 if ci >= 0 else 0)
            self.tr_delay.setValue(t.chain_delay)
            self.tr_fadein.setValue(t.fade_in)
            self.tr_level.setValue(t.level_db)
            self.tr_loop.setChecked(t.loop)
            self.tr_fadeoth.setChecked(t.fade_others)
            if hasattr(self, "mark_list"):
                self._fill_marks(t)
            g = t.norm_gain
            db = 20 * math.log10(g) if g > 0 else 0
            self.tr_info.setText(f"Сделано автоматически: громкость {db:+.1f} дБ, IN/OUT по краям тишины. Файл: {t.path}")
            self._show_note(t)
            self.aud_file.setText(f"{t.path}  ·  версия v{t.ver}")
        else:
            self.tr_name.setText("—")
            self.note_lbl.setText("Плейлист пуст — откройте вкладку «Импорт» или перетащите папку на плейлист")
        for w in ws:
            w.blockSignals(False)

    def _show_note(self, t):
        head = f"<span style='font-size:11px;color:#FCD34D'>ПОДСКАЗКА · ТРЕК {self.cursor + 1} «{t.name}»</span><br>"
        if t.note.strip():
            self.note_lbl.setText(head + t.note.replace("\n", "<br>"))
        else:
            self.note_lbl.setText(head + "<span style='font-size:12px;font-weight:400;color:#A8936A'>"
                                  "Заметки нет — её можно добавить во вкладке «Трек»</span>")

    def _note_changed(self):
        t = self._cur_track()
        if t:
            t.note = self.tr_note.toPlainText()
            self._show_note(t)

    def _apply_in_out(self, t):
        for d, w in self.decks.items():
            if self.engine.decks[d].uid == t.uid:
                self.engine.set_in_out(d, t.in_s, t.out_s)
                w.wave.set_in_out(t.in_s, t.out_s)
        self._refresh_row(self.show_.index_of(t.uid))

    def _set_point(self, which, x):
        t = self._cur_track()
        if not t or self.mode != "reh":
            return
        if which == "in":
            t.in_s = min(x, max(0.0, t.out_s - 0.1))
        else:
            t.out_s = max(min(x, t.dur or x), t.in_s + 0.1)
        t.user_in_out = True
        self._apply_in_out(t)

    def _point_from_pos(self, which):
        t = self._cur_track()
        if not t:
            return
        for d in ("A", "B"):
            s = self.engine.snapshot(d)
            if s["uid"] == t.uid:
                (self.tr_in if which == "in" else self.tr_out).setValue(s["pos"])
                return
        self.add_log("Трек не загружен на деку — сначала запустите его")

    def set_point_from_wave(self, d, which, sec):
        if self.mode != "reh":
            return
        t = self.show_.by_uid(self.engine.decks[d].uid)
        if not t:
            return
        if which == "in":
            t.in_s = min(sec, max(0.0, t.out_s - 0.1))
        else:
            t.out_s = max(sec, t.in_s + 0.1)
        t.user_in_out = True
        self._apply_in_out(t)
        if t is self._cur_track():
            self._load_track_tab()
        self.add_log(f"«{t.name}»: {'IN' if which == 'in' else 'OUT'} = {fmt(sec, True)}")

    def _set_opt(self, key, value):
        t = self._cur_track()
        if not t or self.mode != "reh":
            return
        setattr(t, key, value)
        for d in ("A", "B"):                     # применить к уже загруженному треку
            if self.engine.decks[d].uid == t.uid:
                if key == "level_db":
                    self.engine.set_param(d, norm=self._track_gain(t))
                elif key == "loop":
                    self.engine.set_param(d, loop=value)
                self.decks[d].wave.set_fades(t.fade_in, float(self.cfg.get("fade_out_sec", 2.0)), t.loop)
        self._refresh_row(self.cursor)

    def _chain_changed(self):
        t = self._cur_track()
        if not t or self.mode != "reh":
            return
        n = self.tr_chain.value()
        tgt = self.show_.tracks[n - 1] if 0 < n <= len(self.show_.tracks) else None
        t.chain_to = tgt.uid if tgt and tgt.uid != t.uid else None
        t.chain_delay = self.tr_delay.value()
        self._refresh_row(self.cursor)

    # ================================================================== Audacity
    def aud_open(self):
        t = self._cur_track()
        if not t:
            return
        try:
            how = self.audacity.open_file(t.path)
            self.aud_status.setText("Audacity: трек открыт" + (" (через mod-script-pipe)" if how == "pipe" else
                                    " — после правки сделайте «Файл → Экспорт» поверх этого же файла"))
            self.add_log(f"Audacity ← «{t.name}»")
        except Exception as e:
            QMessageBox.warning(self, "Audacity", str(e))

    def aud_take(self):
        t = self._cur_track()
        if not t:
            return
        if not self.audacity.available():
            QMessageBox.information(self, "Audacity", "Канал mod-script-pipe недоступен. Сохраните трек в Audacity "
                                    "через «Файл → Экспорт» поверх того же файла — программа перечитает его сама.")
            return
        try:
            self.watcher.removePath(t.path)
            self.audacity.take_back(t.path)
            self.reload_track(self.cursor, msg="Audacity → изменения забраны")
        except Exception as e:
            QMessageBox.warning(self, "Audacity", str(e))
        finally:
            self.watcher.addPath(t.path)

    def _file_edit(self, fn, msg):
        t = self._cur_track()
        if not t:
            return
        try:
            self.watcher.removePath(t.path)
            fn(t)
            t.user_in_out = False
            self.reload_track(self.cursor, msg=msg)
        except Exception as e:
            QMessageBox.warning(self, "Правка файла", str(e))
        finally:
            self.watcher.addPath(t.path)

    def aud_trim(self):
        self._file_edit(lambda t: aud.trim_file(t.path, t.in_s, t.out_s), "Файл обрезан по IN/OUT")

    def aud_extend(self):
        self._file_edit(lambda t: aud.extend_file(t.path, t.out_s, 20.0), "Удлинён на 20 с (повтор финала)")

    def aud_undo(self):
        t = self._cur_track()
        if not t:
            return
        self.watcher.removePath(t.path)
        if aud.restore_previous(t.path):
            t.ver = max(1, t.ver - 2)
            t.user_in_out = False
            self.reload_track(self.cursor, msg="Возвращена прежняя версия")
        else:
            QMessageBox.information(self, "Версии", "Прежних версий нет")
        self.watcher.addPath(t.path)

    def _file_changed(self, path):
        for t in self.show_.all_tracks():
            if t.path == path:
                QTimer.singleShot(700, lambda t=t: self.reload_obj(t, msg="Файл изменён снаружи (Audacity)"))
        self.watcher.addPath(path)

    def reload_track(self, i, msg="Файл перечитан"):
        if 0 <= i < len(self.show_.tracks):
            self.reload_obj(self.show_.tracks[i], msg)

    def reload_obj(self, t, msg="Файл перечитан"):
        self.cache.drop(t.path)
        self.analysis.pop(t.uid, None)
        t.ver += 1
        t.analyzed = False
        try:
            res = analyze(t.path, float(self.cfg.get("target_lufs", -16)))
        except Exception as e:
            self.add_log(f"Не удалось перечитать «{t.name}»: {e}")
            return
        self._apply_analysis(t.uid, res, None)
        for d in ("A", "B"):
            s = self.engine.snapshot(d)
            if s["uid"] == t.uid:
                self._load_into(d, t, pos=min(s["pos"], t.out_s), play=s["playing"])
        self._refresh_row(self.show_.index_of(t.uid))
        self._load_track_tab()
        self.add_log(f"{msg}: «{t.name}» v{t.ver}, {fmt(t.dur)}")

    # ================================================================== спектакль: файлы
    def open_show(self):
        p, _ = QFileDialog.getOpenFileName(self, "Открыть спектакль", "", "Спектакль (*.sq7show)")
        if p:
            self._load_show(p)

    def _load_show(self, p):
        self.show_.load(p)
        for d in ("A", "B"):
            self.eject(d, quiet=True)
        self.analysis.clear()
        for t in self.show_.all_tracks():
            if Path(t.path).exists():
                self.watcher.addPath(t.path)
                self.pool.submit(self._analyze_job, t.uid, t.path)
            else:
                self.add_log(f"Нет файла: {t.path}")
        self.cursor = self.show_.pl.cursor
        self.refresh_playlist()
        self.cfg["last_show"] = p
        self.cfg.save()
        self.cache.preload([pd["path"] for pd in self.show_.pads if pd and Path(pd["path"]).exists()])
        self.remember_recent(p)
        self.daily_backup(p)
        self._check_missing()
        self.refresh_pads()
        self.add_log(f"Открыт спектакль: {Path(p).name}")

    def save_show(self, as_new=False):
        p = self.show_.path
        if as_new or not p:
            p, _ = QFileDialog.getSaveFileName(self, "Сохранить спектакль", "Спектакль.sq7show", "Спектакль (*.sq7show)")
            if not p:
                return
        self.show_.save(p)
        self.cfg["last_show"] = p
        self.remember_recent(p)
        self.cfg.save()
        self.setWindowTitle(f"{APP_NAME} — {Path(p).stem}")
        self.add_log(f"Спектакль сохранён: {Path(p).name}")

    def export_show(self):
        d = QFileDialog.getExistingDirectory(self, "Куда сохранить папку спектакля")
        if not d:
            return
        dst = Path(d) / f"Спектакль_{datetime.now():%Y-%m-%d}"
        dst.mkdir(exist_ok=True)
        from .model import Playlist
        exp = Show()
        exp.playlists = []
        n = 0
        for pl in self.show_.playlists:
            sub = dst / (pl.name.replace("/", "_").replace("\\", "_") or "Плейлист")
            sub.mkdir(exist_ok=True)
            items = []
            for t in pl.tracks:
                target = sub / Path(t.path).name
                if not target.exists():
                    shutil.copy2(t.path, target)
                items.append(type(t)(**{**t.__dict__, "path": str(target)}))
                n += 1
            exp.playlists.append(Playlist(pl.name, items))
        exp.current = self.show_.current
        pdir = dst / "_сэмплер"
        for k, pd in enumerate(self.show_.pads):
            if pd and Path(pd["path"]).exists():
                pdir.mkdir(exist_ok=True)
                target = pdir / Path(pd["path"]).name
                if not target.exists():
                    shutil.copy2(pd["path"], target)
                exp.pads[k] = {**pd, "path": str(target)}
        exp.save(dst / "Спектакль.sq7show")
        self.add_log(f"Экспорт: {dst} ({len(exp.playlists)} плейлистов, {n} треков, заметки и посты)")

    # ================================================================== автосохранение и восстановление
    def _session_path(self):
        return data_dir() / "session.json"

    def _autosave(self):
        try:
            if not self.show_.path:
                self.show_.save(data_dir() / "autosave.sq7show")
            else:
                self.show_.save(self.show_.path)
            self.show_.pl.cursor = self.cursor
            state = {"show": self.show_.path, "cursor": self.cursor, "playlist": self.show_.current, "mode": self.mode, "active": self.active,
                     "decks": {d: {"uid": self.engine.decks[d].uid, "pos": self.engine.snapshot(d)["pos"],
                                   "playing": self.engine.snapshot(d)["playing"]} for d in ("A", "B")},
                     "time": datetime.now().isoformat(timespec="seconds")}
            self._session_path().write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            set_chip(self.chip_save, f"Автосохранение: {datetime.now():%H:%M:%S}")
        except Exception as e:
            set_chip(self.chip_save, "Автосохранение: ошибка", False)
            self.add_log(f"Автосохранение не удалось: {e}")

    def _restore_session(self):
        sp = self._session_path()
        try:
            st = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else None
        except Exception:
            st = None
        show_path = (st or {}).get("show") or self.cfg.get("last_show")
        if not show_path or not Path(show_path).exists():
            self.refresh_playlist()
            self.add_log("Новый спектакль: загрузите треки во вкладке «Импорт»")
            return
        self._load_show(show_path)
        if not st:
            return
        k = int(st.get("playlist", self.show_.current))
        if 0 <= k < len(self.show_.playlists) and k != self.show_.current:
            self._switch_playlist(k)
        self.cursor = int(st.get("cursor", self.cursor))
        self.set_cursor(self.cursor)
        if st.get("mode") == "show":
            self.set_mode("show", quiet=True)
        was_playing = []
        for d, ds in (st.get("decks") or {}).items():
            t = self.show_.by_uid(ds.get("uid"))
            if t and Path(t.path).exists():
                try:
                    self._load_into(d, t, pos=ds.get("pos", 0), play=False)
                    if ds.get("playing"):
                        was_playing.append(f"{POST_NAME[d]} — «{t.name}» на {fmt(ds.get('pos', 0))}")
                except Exception:
                    pass
        self.active = st.get("active", "A")
        if was_playing:
            self.restore_lbl.setText("Программа была закрыта во время воспроизведения и восстановила сессию: "
                                     + "; ".join(was_playing) + ". Пробел или кнопка — продолжить.")
            self.restore_bar.show()
            self.add_log("Сессия восстановлена после аварийного закрытия")

    # ================================================================== журнал, отсчёт, настройки
    def add_log(self, msg):
        t = datetime.now().strftime("%H:%M:%S")
        self.log_lines.append((datetime.now().strftime("%Y-%m-%d"), t, msg))
        if hasattr(self, "log_view"):
            self.log_view.appendPlainText(f"{t}  {msg}")

    def save_log(self):
        p, _ = QFileDialog.getSaveFileName(self, "Журнал", f"Журнал_{datetime.now():%Y-%m-%d}.csv", "CSV (*.csv)")
        if p:
            with open(p, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(["Дата", "Время", "Событие"])
                w.writerows(self.log_lines)
            self.add_log(f"Журнал сохранён: {Path(p).name}")

    def open_big(self):
        if self.big is None:
            self.big = BigCountdown()
        self.big.showFullScreen()

    def open_settings(self):
        dlg = SettingsDialog(self.cfg, self.engine.list_devices(), self)
        if dlg.exec():
            dlg.apply()
            self.sq.reconnect()
            self._open_audio()
            self.set_mode(self.mode, ask_pin=False, quiet=True)
            self.add_log("Настройки сохранены")

    def open_mixer(self):
        from .mixer import MixerWindow
        if self.mixer is None:
            self.mixer = MixerWindow(self)
        self.mixer.update_status()
        self.mixer.show()
        self.mixer.raise_()
        self.mixer.activateWindow()

    def _sq_param(self, msb, lsb, value):
        if self.mixer is not None:
            self.mixer.on_param(msb, lsb, value)
        else:
            # запомнить, чтобы окно сразу показало актуальное
            self._sq_early = getattr(self, "_sq_early", {})
            self._sq_early[(msb, lsb)] = value

    def _sq_status(self, path):
        if getattr(self, "mixer", None) is not None:
            self.mixer.update_status()
        names = {"wifi": ("Пульт SQ7: Wi-Fi", True), "lan": ("Пульт SQ7: кабель", True),
                 "usb": ("Пульт SQ7: USB-MIDI", False), "нет связи": ("Пульт SQ7: нет связи", "bad")}
        text, st = names.get(path, (path, "info"))
        set_chip(self.sq_lbl, text, st)

    # ================================================================== клавиши
    # ---------- перетаскивание папок и файлов в любое место окна
    @staticmethod
    def _local_paths(md):
        return [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []

    def dragEnterEvent(self, e):
        if self._local_paths(e.mimeData()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if self._local_paths(e.mimeData()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = self._local_paths(e.mimeData())
        if not paths:
            return
        e.acceptProposedAction()
        self._drop_paths(paths)

    def _drop_paths(self, paths):
        if self.mode != "reh":
            QMessageBox.information(self, "Спектакль", "В режиме «Спектакль» плейлист менять нельзя. "
                                    "Перейдите в «Репетицию».")
            return
        from .model import sorted_audio_files
        if not sorted_audio_files(paths):
            QMessageBox.warning(self, "Импорт", "В перетащенной папке нет аудиофайлов "
                                "(wav, mp3, flac, ogg, aif, m4a).")
            return
        folders = [p for p in paths if Path(p).is_dir()]
        files = [p for p in paths if not Path(p).is_dir()]
        if folders:
            self.add_folder_playlists(folders)
        if files:
            self.import_files(files, replace=False)

    def eventFilter(self, obj, e):
        if e.type() != QEvent.KeyPress or QApplication.activeWindow() not in (self, self.big):
            return False
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox, QComboBox)) and e.key() != Qt.Key_Escape:
            return False
        k = e.key()
        # клавиша F работает и в русской раскладке (там она «А»)
        is_f = k == Qt.Key_F or e.nativeVirtualKey() == 0x46 or e.text().lower() in ("f", "а")
        if e.isAutoRepeat() and k in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            return True
        if k == Qt.Key_Down:
            self.set_cursor(self.cursor + 1)
        elif k == Qt.Key_Up:
            self.set_cursor(self.cursor - 1)
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self.start(self.cursor)
        elif k == Qt.Key_Space:
            self.pause_toggle()
        elif is_f and e.modifiers() & Qt.ShiftModifier:
            self.fade_all()
        elif is_f and not (e.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            self.fade_active()
        elif Qt.Key_0 <= k <= Qt.Key_9 and e.modifiers() & Qt.ControlModifier:
            self.pad_click((k - Qt.Key_1) % 10)
        elif k == Qt.Key_F1:
            HelpDialog(self).exec()
        elif k == Qt.Key_Escape:
            if isinstance(fw, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox, QComboBox)):
                self.tree.setFocus()
                return True
            if self.big and self.big.isActiveWindow():
                self.big.close()
                return True
            self.stop_all()
        elif k in (Qt.Key_1, Qt.Key_2) and not (e.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            self.assign_post("A" if k == Qt.Key_1 else "B")
        elif k == Qt.Key_0 and not (e.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            self.assign_post(None)
        elif k == Qt.Key_Delete and self.mode == "reh" and fw is self.tree:
            self.delete_current()
        elif (k == Qt.Key_M or e.nativeVirtualKey() == 0x4D) and not (e.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            self.add_mark_here()
        elif k == Qt.Key_BracketLeft or e.nativeVirtualKey() == 0xDB:
            self.set_point_here("in")
        elif k == Qt.Key_BracketRight or e.nativeVirtualKey() == 0xDD:
            self.set_point_here("out")
        elif (k == Qt.Key_X or e.nativeVirtualKey() == 0x58) and not (e.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            self.crossfade()
        elif self._extra_key(e, k, fw):
            pass
        else:
            return False
        return True

    # ================================================================== такт интерфейса
    def _tick(self):
        now = time.monotonic()
        dt, self.last_tick = now - self.last_tick, now
        self.engine.tick_without_device(dt)
        # сбой звука → резервное устройство
        self._check_audio(now)
        # анализ файлов
        while not self.analysis_q.empty():
            self._apply_analysis(*self.analysis_q.get())
        # события движка
        while not self.engine.events.empty():
            ev, d, uid = self.engine.events.get()
            t = self.show_.by_uid(uid)
            if t and ev == "mark":
                s_ = self.engine.snapshot(d)
                m_ = next((m for m in t.marks if abs(m["t"] - s_["pos"]) < 0.05), None)
                self.add_log(f"{POST_NAME[d]}: автопауза у метки «{m_['text'] if m_ else ''}» — пробел продолжит")
                continue
            if t:
                self.add_log(f"{POST_NAME[d]}: «{t.name}» закончился")
                if t.chain_to and self.show_.by_uid(t.chain_to):
                    self.pending = (t.chain_to, now + t.chain_delay, t.name)
        if self.pending and now >= self.pending[1]:
            uid, _, frm = self.pending
            self.pending = None
            t2 = self.show_.by_uid(uid)
            if t2:
                self.add_log(f"Цепочка: после «{frm}»")
                self.start_track(t2)
        # пульт с телефона
        if self.remote:
            while not self.remote.commands.empty():
                c = self.remote.commands.get()
                self.add_log(f"Телефон: {c}")
                {"go": lambda: self.start(self.cursor), "pause": self.pause_toggle, "stop": self.stop_all,
                 "fade": self.fade_active}[c]()
        # деки
        for d, w in self.decks.items():
            s = self.engine.snapshot(d)
            w.wave.set_pos(s["pos"])
            tr = self.show_.by_uid(s["uid"]) if s["loaded"] else None
            fading = s["fading"] or (s["playing"] and s["pos"] >= s["out"] - float(self.cfg.get("fade_out_sec", 2)))
            w.update_view(s["loaded"], s["playing"], s["pos"], s["out"], s["in"], tr.name if tr else "",
                          fading, s["peak"])
        # часы
        s = self.engine.snapshot(self.active)
        t = self.show_.by_uid(s["uid"])
        red = False
        if t and s["loaded"]:
            left = s["out"] - s["pos"]
            red = s["playing"] and left < 30
            clock = "−" + fmt(left)
            sub = f"до конца · {POST_NAME[self.active]} · {t.name}"
        else:
            clock, sub = "0:00", "нет активного трека"
        self.clock.setText(clock)
        col = "#EF4444" if red else "#E8EAED"
        if red and t and s["loaded"] and s["out"] - s["pos"] < 10 and anim.ENABLED:
            q = int((math.sin(now * 2 * math.pi * 1.2) + 1) * 3)
            col = mix("#EF4444", "#FFD1D1", q / 6).name()
        if col != self._clock_style:
            self._clock_style = col
            self.clock.setStyleSheet("font-family:'Cascadia Mono',Consolas,monospace;font-size:24px;font-weight:700;"
                                     "background:transparent;color:" + col)
        self.clock_sub.setText(sub)
        cur = self._cur_track()
        nxt = (f"Дальше: {self.cursor + 1}. {cur.name}" + (f" — {cur.note}" if cur.note.strip() else "")) if cur else ""
        other = "B" if self.active == "A" else "A"
        so = self.engine.snapshot(other)
        to = self.show_.by_uid(so["uid"]) if so["loaded"] and so["playing"] else None
        if to:
            nxt = f"{POST_NAME[other]}: {to.name}  −{fmt(so['out'] - so['pos'])}\n" + nxt
        if self.big and self.big.isVisible():
            self.big.update_view(sub, clock, red, nxt)
        if self.remote:
            posts = []
            for d in ("A", "B"):
                sd = self.engine.snapshot(d)
                td = self.show_.by_uid(sd["uid"]) if sd["loaded"] else None
                if td and sd["playing"]:
                    posts.append(f"{POST_NAME[d]}: {td.name} −{fmt(sd['out'] - sd['pos'])}")
            self.remote.state = {"posts": " · ".join(posts) or "посты свободны",
                                 "mode": "Репетиция" if self.mode == "reh" else "Спектакль",
                                 "next": f"{self.cursor + 1}. {cur.name}" if cur else "—",
                                 "clock": clock, "red": red, "note": cur.note if cur else ""}
            if not self.remote_lbl.text():
                self.remote_lbl.setText(f"Пульт с телефона: откройте http://<адрес ПК>:{self.remote.port} · PIN {self.remote.pin}")
        # статусы в плейлисте (раз в 200 мс)
        if int(now * 5) != int((now - dt) * 5):
            self.refresh_pads()
            self._extras_tick(now)
            if self.show_started is not None:
                el = int(now - self.show_started)
                self.show_timer.setText(f"спектакль {el // 3600}:{el // 60 % 60:02d}:{el % 60:02d}")
            elif self.show_timer.text() and not self.cfg.get("show_start"):
                self.show_timer.setText("")
            self._extras2_tick(now)
            if hasattr(self, "show_notes"):
                self._sync_show_notes()
            if hasattr(self, "night"):
                self._extras4_tick(now)
            for i, tr in enumerate(self.show_.tracks):
                it = self.tree.topLevelItem(i)
                if it is None:
                    continue
                txt, col = self._status_text(tr)
                if it.text(4) != txt:
                    it.setText(4, txt)
                    it.setForeground(4, QColor(col))
                    if Path(tr.path).exists():
                        it.setForeground(2, QColor("#6B7385" if txt == "СЫГРАН" else "#E8EAED"))
                    bg = QColor(col)
                    bg.setAlpha(38 if txt.startswith("ИГРАЕТ") else 18 if txt.startswith("ПАУЗА") else 0)
                    for c in range(self.tree.columnCount()):
                        it.setBackground(c, bg)

    # ================================================================== закрытие
    def closeEvent(self, e):
        playing = any(self.engine.snapshot(d)["playing"] for d in ("A", "B"))
        if playing and QMessageBox.question(self, "Выход", "Идёт воспроизведение. Закрыть программу?") != QMessageBox.Yes:
            e.ignore()
            return
        self._autosave()
        try:
            st = json.loads(self._session_path().read_text(encoding="utf-8"))
            for d in st.get("decks", {}).values():
                d["playing"] = False          # штатное закрытие — плашку восстановления не показываем
            self._session_path().write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        self.engine.stop_recording()
        self.engine.close()
        self.sq.stop()
        if self.remote:
            self.remote.stop()
        self.pool.shutdown(wait=False)
        e.accept()
