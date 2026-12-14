"""Окно «Микшер SQ7»: управление пультом прямо из программы по протоколу SQ MIDI.

Работает одновременно с SQ MixPad и с поверхностью пульта: все они меняют один и тот же пульт.
Если пульт присылает изменения (например, двинули фейдер в MixPad), окно их показывает."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QSlider,
                               QSpinBox, QButtonGroup, QInputDialog, QMessageBox, QFrame, QLineEdit)

from .sq7 import SQ7Link
from .widgets import DECK_COLORS

L0 = SQ7Link.LEVEL_0DB
PAGES = [(1, 16), (17, 32), (33, 48)]


def level_text(v):
    if v is None:
        return "—"
    if v <= 0:
        return "−∞"
    if abs(v - L0) < 120:
        return "0 дБ"
    return ("+" if v > L0 else "") + f"{(v - L0) / L0 * 100:.0f}%"


class Strip(QFrame):
    def __init__(self, win, n):
        super().__init__()
        self.win, self.n = win, n
        self.setObjectName("strip")
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 6, 4, 6)
        v.setSpacing(4)
        self.name = QLabel()
        self.name.setAlignment(Qt.AlignCenter)
        self.name.setWordWrap(True)
        self.name.setFixedHeight(30)
        self.name.setToolTip("Двойной щелчок — переименовать")
        self.name.mouseDoubleClickEvent = lambda e: self.rename()
        self.val = QLabel("—")
        self.val.setAlignment(Qt.AlignCenter)
        self.val.setStyleSheet("color:#9AA3B2;font-size:11px;font-family:Consolas,monospace")
        self.fader = QSlider(Qt.Vertical)
        self.fader.setRange(0, 16383)
        self.fader.setPageStep(800)
        self.fader.setMinimumHeight(200)
        self.fader.setStyleSheet(
            "QSlider::groove:vertical{width:6px;background:#262B35;border-radius:3px}"
            "QSlider::handle:vertical{height:26px;margin:0 -9px;background:#D1D5DB;border-radius:4px}"
            "QSlider::sub-page:vertical{background:#262B35}QSlider::add-page:vertical{background:#5B8DEF;border-radius:3px}")
        self.fader.valueChanged.connect(self._moved)
        self.zero = QPushButton("0 дБ")
        self.zero.setToolTip("Поставить фейдер на 0 дБ")
        self.zero.setStyleSheet("padding:2px;font-size:11px")
        self.zero.clicked.connect(lambda: self.fader.setValue(L0))
        self.mute = QPushButton("MUTE")
        self.mute.setCheckable(True)
        self.mute.setStyleSheet("QPushButton{padding:4px;font-size:11px;font-weight:800}"
                                "QPushButton:checked{background:#DC2626;color:#FFFFFF;border:0}")
        self.mute.toggled.connect(self._muted)
        self.num = QLabel()
        self.num.setAlignment(Qt.AlignCenter)
        self.num.setStyleSheet("font-family:Consolas,monospace;font-size:11px;color:#9AA3B2")
        for w in (self.name, self.val):
            v.addWidget(w)
        v.addWidget(self.fader, 1, Qt.AlignHCenter)
        for w in (self.zero, self.mute, self.num):
            v.addWidget(w)
        self._quiet = False
        self.set_channel(n)

    def set_channel(self, n):
        self.n = n
        self._quiet = True
        st = self.win.state
        lvl = st.get((0x40, n - 1))
        self.fader.setValue(lvl if lvl is not None else 0)
        self.mute.setChecked(bool(st.get((0x00, n - 1))))
        self._quiet = False
        self.val.setText(level_text(lvl))
        self.num.setText(f"Ip {n}")
        self.name.setText(self.win.names.get(str(n), f"Канал {n}"))
        post = self.win.post_of(n)
        border = DECK_COLORS[post]["edge"] if post else "#262B35"
        self.setStyleSheet(f"#strip{{background:#161A21;border:1px solid {border};border-radius:8px}}")
        if post:
            self.name.setText(self.name.text() + f"\n{'1' if post == 'A' else '2'} пост")

    def _moved(self, v):
        self.val.setText(level_text(v))
        if not self._quiet:
            self.win.queue_level(self.n, v)

    def _muted(self, on):
        if not self._quiet:
            self.win.send_mute(self.n, on)

    def rename(self):
        name, ok = QInputDialog.getText(self, "Канал", f"Название канала Ip {self.n}:", QLineEdit.Normal,
                                        self.win.names.get(str(self.n), ""))
        if ok:
            if name.strip():
                self.win.names[str(self.n)] = name.strip()
            else:
                self.win.names.pop(str(self.n), None)
            self.win.save_names()
            self.set_channel(self.n)


class MixerWindow(QDialog):
    def __init__(self, main):
        super().__init__(main, Qt.Window)
        self.main = main
        self.cfg = main.cfg
        self.state = dict(getattr(main, "_sq_early", {}))   # (msb, lsb) -> значение
        self.names = dict(self.cfg.get("sq_names", {}))
        self.pending = {}
        self.setWindowTitle("Микшер SQ7")
        self.resize(1180, 560)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        self.status = QLabel()
        top.addWidget(self.status)
        top.addStretch(1)
        top.addWidget(QLabel("Сцена:"))
        self.scene = QSpinBox()
        self.scene.setRange(1, 300)
        self.scene.setValue(int(self.cfg.get("last_scene", 1)))
        top.addWidget(self.scene)
        b = QPushButton("Вызвать сцену")
        b.setStyleSheet("background:#1D3A8A;border-color:#3B5BDB")
        b.clicked.connect(self.recall)
        top.addWidget(b)
        v.addLayout(top)
        pages = QHBoxLayout()
        self.page_group = QButtonGroup(self)
        for k, (a, z) in enumerate(PAGES):
            pb = QPushButton(f"Входы {a}–{z}")
            pb.setCheckable(True)
            pb.setStyleSheet("QPushButton:checked{background:#E8EAED;color:#0E1014}")
            self.page_group.addButton(pb, k)
            pages.addWidget(pb)
        self.page_group.idClicked.connect(self.set_page)
        pages.addStretch(1)
        hint = QLabel("Фейдер — уровень канала в зал (LR) · двойной щелчок по названию — переименовать")
        hint.setStyleSheet("color:#9AA3B2;font-size:11px")
        pages.addWidget(hint)
        v.addLayout(pages)
        row = QHBoxLayout()
        grid = QGridLayout()
        grid.setSpacing(6)
        self.strips = [Strip(self, i + 1) for i in range(16)]
        for i, st in enumerate(self.strips):
            grid.addWidget(st, 0, i)
        row.addLayout(grid, 1)
        lr = QFrame()
        lr.setObjectName("lr")
        lr.setStyleSheet("#lr{background:#1A1530;border:1px solid #7C3AED;border-radius:8px}")
        lv = QVBoxLayout(lr)
        t = QLabel("LR\nзал")
        t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet("font-weight:800")
        lv.addWidget(t)
        lv.addStretch(1)
        self.lr_mute = QPushButton("MUTE\nLR")
        self.lr_mute.setCheckable(True)
        self.lr_mute.setMinimumHeight(60)
        self.lr_mute.setStyleSheet("QPushButton{font-weight:800}QPushButton:checked{background:#DC2626;color:#FFF;border:0}")
        self.lr_mute.clicked.connect(self.lr_clicked)
        lv.addWidget(self.lr_mute)
        row.addWidget(lr)
        v.addLayout(row, 1)
        note = QLabel("Работает вместе с SQ MixPad и поверхностью пульта: все меняют один и тот же пульт. "
                      "Положение фейдера становится известно, когда его двинут здесь или пульт пришлёт изменение — "
                      "до этого под названием стоит «—».")
        note.setWordWrap(True)
        note.setStyleSheet("color:#9AA3B2;font-size:11px")
        v.addWidget(note)
        self.flush_timer = QTimer(self)
        self.flush_timer.timeout.connect(self.flush)
        self.flush_timer.start(40)
        self.page_group.button(0).setChecked(True)
        self.set_page(0)
        self.update_status()

    # ---------- страницы и посты
    def post_of(self, n):
        for d in ("A", "B"):
            if int(self.cfg.get(f"sq_ch_{d}", 0) or 0) == n:
                return d
        return None

    def set_page(self, k):
        a, _ = PAGES[k]
        for i, st in enumerate(self.strips):
            st.set_channel(a + i)

    def save_names(self):
        self.cfg["sq_names"] = self.names
        self.cfg.save()

    # ---------- отправка
    def queue_level(self, n, v):
        self.pending[n] = v
        self.state[(0x40, n - 1)] = v

    def flush(self):
        if not self.pending:
            return
        items, self.pending = self.pending, {}
        for n, v in items.items():
            self.main.sq.set_level(0x40, n - 1, v)

    def send_mute(self, n, on):
        self.state[(0x00, n - 1)] = 1 if on else 0
        ok = self.main.sq.set_mute(0x00, n - 1, on)
        self.main.add_log(f"Пульт: Mute Ip{n} {'вкл' if on else 'выкл'}" + ("" if ok else " — нет связи"))

    def lr_clicked(self, on):
        if on and QMessageBox.question(self, "Mute LR", "Заглушить главный выход (зал)?") != QMessageBox.Yes:
            self.lr_mute.setChecked(False)
            return
        self.state[(0x00, 0x44)] = 1 if on else 0
        ok = self.main.sq.set_mute(0x00, 0x44, on)
        self.main.add_log(f"Пульт: Mute LR {'вкл' if on else 'выкл'}" + ("" if ok else " — нет связи"))

    def recall(self):
        n = self.scene.value()
        self.cfg["last_scene"] = n
        self.main.sq.recall_scene(n)

    # ---------- приём с пульта
    def on_param(self, msb, lsb, value):
        self.state[(msb, lsb)] = value
        if (msb, lsb) == (0x00, 0x44):
            self.lr_mute.blockSignals(True)
            self.lr_mute.setChecked(bool(value & 1))
            self.lr_mute.blockSignals(False)
            return
        for st in self.strips:
            if lsb == st.n - 1 and msb in (0x00, 0x40):
                st.set_channel(st.n)

    def update_status(self):
        p = self.main.sq.path
        ok = p in ("wifi", "lan", "usb")
        txt = {"wifi": "Wi-Fi", "lan": "кабель", "usb": "USB-MIDI"}.get(p, "нет связи")
        self.status.setText(f"Пульт SQ7: {txt}  ·  IP {self.cfg.get('sq_ip')}")
        self.status.setStyleSheet(f"font-weight:700;color:{'#86EFAC' if ok else '#FCA5A5'}")
