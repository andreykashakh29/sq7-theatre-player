"""Виджеты интерфейса: волна дорожки, панель деки, плейлист, большой отсчёт."""
import numpy as np
from PySide6.QtCore import Qt, Signal, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QFont, QPolygonF
from PySide6.QtWidgets import (QWidget, QFrame, QLabel, QPushButton, QSlider, QHBoxLayout, QVBoxLayout,
                               QProgressBar, QTreeWidget, QTabBar, QTreeWidgetItem, QAbstractItemView, QHeaderView,
                               QSizePolicy)

DECK_COLORS = {
    "A": {"edge": "#F06595", "clip": "#24121B", "peak": "#E64980", "rms": "#FCC2D7", "zero": "#5C2A3F", "head": "#1D161B"},
    "B": {"edge": "#34D399", "clip": "#0F2119", "peak": "#12B886", "rms": "#B2F2D8", "zero": "#1E4D3B", "head": "#141C19"},
}


def fmt(sec, tenths=False):
    sec = max(0.0, float(sec))
    m, s = int(sec // 60), sec % 60
    return f"{m}:{s:04.1f}" if tenths else f"{m}:{int(s):02d}"


class WaveformView(QWidget):
    """Плавная векторная волна в стиле Audacity: L и R, пики и средний уровень,
    IN/OUT, курсор воспроизведения. Клик — играть с этого места.
    Ctrl+клик — поставить IN, Ctrl+Shift+клик — поставить OUT."""
    seekRequested = Signal(float)
    inRequested = Signal(float)
    outRequested = Signal(float)

    def __init__(self, deck, parent=None):
        super().__init__(parent)
        self.c = {k: QColor(v) for k, v in DECK_COLORS[deck].items()}
        self.peaks = self.rms = None
        self.dur = 0.0
        self.in_s = self.out_s = 0.0
        self.pos = 0.0
        self.title = ""
        self._cache = None
        self.setMinimumHeight(130)
        self.setCursor(Qt.CrossCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_track(self, peaks, rms, dur, in_s, out_s, title):
        self.peaks, self.rms, self.dur = peaks, rms, max(0.001, float(dur))
        self.in_s, self.out_s, self.title = in_s, out_s, title
        self._cache = None
        self.update()

    def clear(self):
        self.peaks = None
        self.title = ""
        self.update()

    def set_in_out(self, in_s, out_s):
        self.in_s, self.out_s = in_s, out_s
        self.update()

    def set_pos(self, pos):
        if abs(pos - self.pos) > 1e-3:
            self.pos = pos
            self.update()

    def resizeEvent(self, e):
        self._cache = None
        super().resizeEvent(e)

    def _x(self, sec):
        return 4 + (self.width() - 8) * min(1.0, max(0.0, sec / self.dur))

    def _polys(self, top, h):
        """Многоугольники пиков и RMS для каждого канала, по пикселю на точку."""
        w = max(2, self.width() - 8)
        n = len(self.peaks)
        edges = np.linspace(0, n, w + 1).astype(int)
        edges[-1] = n
        starts = np.minimum(edges[:-1], n - 1)
        pk = np.maximum.reduceat(self.peaks, starts, axis=0)
        rm = np.maximum.reduceat(self.rms, starts, axis=0)
        xs = 4 + np.arange(w) * ((self.width() - 8) / max(1, w - 1))
        out = []
        band = h / 2
        for ch in range(2):
            cy = top + band * ch + band / 2
            amp = band / 2 - 2
            res = []
            for arr in (pk[:, ch], rm[:, ch]):
                a = np.clip(arr, 0, 1) * amp
                upper = [QPointF(float(x), float(cy - v)) for x, v in zip(xs, a)]
                lower = [QPointF(float(x), float(cy + v)) for x, v in zip(xs[::-1], a[::-1])]
                res.append(QPolygonF(upper + lower))
            out.append((cy, res[0], res[1]))
        return out

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self.rect()
        p.fillRect(r, QColor("#0E1014"))
        if self.peaks is None:
            p.setPen(QColor("#6B7385"))
            p.drawText(r, Qt.AlignCenter, "Пусто — выберите трек и нажмите Enter")
            return
        clip = QRectF(2, 2, r.width() - 4, r.height() - 4)
        path = QPainterPath()
        path.addRoundedRect(clip, 8, 8)
        p.fillPath(path, self.c["clip"])
        p.setPen(QPen(self.c["edge"], 1))
        p.drawPath(path)
        head_h = 18
        p.setPen(self.c["edge"])
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(10, 2, r.width() - 20, head_h), Qt.AlignVCenter | Qt.AlignLeft, self.title)
        p.drawText(QRectF(10, 2, r.width() - 20, head_h), Qt.AlignVCenter | Qt.AlignRight,
                   f"IN {fmt(self.in_s)} · OUT {fmt(self.out_s)}")
        top, h = head_h + 2, r.height() - head_h - 6
        if self._cache is None or self._cache[0] != (r.width(), r.height()):
            self._cache = ((r.width(), r.height()), self._polys(top, h))
        p.setPen(Qt.NoPen)
        for cy, peak, rms in self._cache[1]:
            p.setBrush(self.c["peak"])
            p.drawPolygon(peak)
            p.setBrush(self.c["rms"])
            p.drawPolygon(rms)
            p.setPen(QPen(self.c["zero"], 1))
            p.drawLine(QPointF(4, cy), QPointF(r.width() - 4, cy))
            p.setPen(Qt.NoPen)
        # затемнение: непроигранное, до IN и после OUT
        xp, xi, xo = self._x(self.pos), self._x(self.in_s), self._x(self.out_s)
        p.fillRect(QRectF(xp, top, r.width() - xp, h), QColor(14, 16, 20, 110))
        p.fillRect(QRectF(0, top, xi, h), QColor(0, 0, 0, 150))
        p.fillRect(QRectF(xo, top, r.width() - xo, h), QColor(0, 0, 0, 150))
        p.setPen(QPen(QColor("#4ADE80"), 2))
        p.drawLine(QPointF(xi, top), QPointF(xi, top + h))
        p.setPen(QPen(QColor("#F87171"), 2))
        p.drawLine(QPointF(xo, top), QPointF(xo, top + h))
        p.setPen(QPen(QColor("#FFFFFF"), 2))
        p.drawLine(QPointF(xp, 0), QPointF(xp, r.height()))

    def mousePressEvent(self, e):
        if self.peaks is None or e.button() != Qt.LeftButton:
            return
        sec = (e.position().x() - 4) / max(1, self.width() - 8) * self.dur
        sec = min(self.dur, max(0.0, sec))
        mods = e.modifiers()
        if mods & Qt.ControlModifier and mods & Qt.ShiftModifier:
            self.outRequested.emit(sec)
        elif mods & Qt.ControlModifier:
            self.inRequested.emit(sec)
        else:
            self.seekRequested.emit(sec)


class DeckWidget(QFrame):
    muteToggled = Signal(bool)
    soloToggled = Signal(bool)
    gainChanged = Signal(float)
    ejectClicked = Signal()

    def __init__(self, deck, parent=None):
        super().__init__(parent)
        self.deck = deck
        c = DECK_COLORS[deck]
        self.setObjectName("deck")
        self.setStyleSheet(f"#deck{{background:#12151B;border:1px solid #262B35;border-radius:10px}}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(0)
        left = QFrame()
        left.setFixedWidth(240)
        left.setObjectName("dl")
        left.setStyleSheet(f"#dl{{background:{c['head']};border-left:4px solid {c['edge']};border-right:1px solid #262B35;"
                           f"border-top-left-radius:10px;border-bottom-left-radius:10px}}")
        v = QVBoxLayout(left)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(6)
        top = QHBoxLayout()
        self.title = QLabel(f"{deck} · пусто")
        self.title.setStyleSheet("font-weight:700;font-size:13px")
        self.eject = QPushButton("×")
        self.eject.setFixedSize(28, 28)
        self.eject.setStyleSheet("padding:0;font-size:16px")
        self.eject.setToolTip("Выгрузить трек с деки")
        self.eject.clicked.connect(self.ejectClicked)
        top.addWidget(self.title, 1)
        top.addWidget(self.eject)
        v.addLayout(top)
        self.state = QLabel("нет трека")
        self.state.setStyleSheet("color:#9AA3B2;font-size:11px")
        v.addWidget(self.state)
        row = QHBoxLayout()
        self.mute = QPushButton("Mute")
        self.solo = QPushButton("Solo")
        for b in (self.mute, self.solo):
            b.setCheckable(True)
            b.setFixedHeight(28)
            row.addWidget(b)
        self.mute.setStyleSheet("QPushButton:checked{background:#F59E0B;color:#1A1205}")
        self.solo.setStyleSheet("QPushButton:checked{background:#FACC15;color:#1A1205}")
        self.mute.toggled.connect(self.muteToggled)
        self.solo.toggled.connect(self.soloToggled)
        v.addLayout(row)
        g = QHBoxLayout()
        g.addWidget(QLabel("Гр."))
        self.gain = QSlider(Qt.Horizontal)
        self.gain.setRange(0, 100)
        self.gain.setValue(80)
        self.gain_lbl = QLabel("80")
        self.gain_lbl.setFixedWidth(26)
        self.gain.valueChanged.connect(lambda x: (self.gain_lbl.setText(str(x)), self.gainChanged.emit(x / 100)))
        g.addWidget(self.gain, 1)
        g.addWidget(self.gain_lbl)
        v.addLayout(g)
        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(6)
        self.meter.setStyleSheet("QProgressBar{background:#0E1014;border:0;border-radius:3px}"
                                 "QProgressBar::chunk{background:#22C55E;border-radius:3px}")
        v.addWidget(self.meter)
        self.route = QLabel("")
        self.route.setStyleSheet("color:#9AA3B2;font-size:10px;font-family:Consolas,monospace")
        v.addWidget(self.route)
        v.addStretch(1)
        lay.addWidget(left)
        self.wave = WaveformView(deck)
        w = QVBoxLayout()
        w.setContentsMargins(6, 6, 0, 6)
        w.addWidget(self.wave)
        lay.addLayout(w, 1)
        self.setMinimumHeight(160)

    def set_editable(self, on):
        self.eject.setVisible(on)


class PlaylistTree(QTreeWidget):
    filesDropped = Signal(list)
    orderChanged = Signal(list)       # новый порядок uid
    deleteRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(6)
        self.setHeaderLabels(["№", "Пост", "Название", "Цепочка", "Статус", "Длит."])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(False)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setAcceptDrops(True)
        self.editable = True
        h = self.header()
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.Stretch)
        for i in (3, 4, 5):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        self.setStyleSheet("QTreeWidget{font-size:14px} QTreeWidget::item{height:34px}")

    def set_editable(self, on):
        self.editable = on
        self.setDragDropMode(QAbstractItemView.InternalMove if on else QAbstractItemView.NoDragDrop)
        self.setAcceptDrops(on)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and self.editable:
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls() and self.editable:
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            if self.editable:
                self.filesDropped.emit([u.toLocalFile() for u in e.mimeData().urls()])
            e.acceptProposedAction()
            return
        super().dropEvent(e)
        self.orderChanged.emit([self.topLevelItem(i).data(0, Qt.UserRole) for i in range(self.topLevelItemCount())])


class PlaylistTabs(QTabBar):
    """Вкладки плейлистов. Колёсико мыши над вкладками — переключение плейлистов (как в AIMP)."""
    renameRequested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setExpanding(False)
        self.setMovable(True)
        self.setDocumentMode(True)
        self.setUsesScrollButtons(True)
        self.setElideMode(Qt.ElideRight)
        self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet("QTabBar::tab{background:#1E232C;border:1px solid #3A4150;border-radius:8px;"
                           "padding:6px 14px;margin-right:4px;color:#C3C9D4;font-weight:600}"
                           "QTabBar::tab:selected{background:#5B8DEF;color:#FFFFFF;border-color:#5B8DEF}")

    def wheelEvent(self, e):
        if self.count() < 2:
            return
        step = -1 if e.angleDelta().y() > 0 else 1
        self.setCurrentIndex((self.currentIndex() + step) % self.count())
        e.accept()

    def mouseDoubleClickEvent(self, e):
        i = self.tabAt(e.position().toPoint())
        if i >= 0:
            self.renameRequested.emit(i)


class BigCountdown(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Window)
        self.setWindowTitle("Большой отсчёт")
        self.setStyleSheet("background:#07080B;color:#E8EAED")
        v = QVBoxLayout(self)
        v.setAlignment(Qt.AlignCenter)
        self.label = QLabel("")
        self.label.setStyleSheet("font-size:28px;color:#9AA3B2")
        self.clock = QLabel("0:00")
        self.clock.setStyleSheet("font-size:220px;font-weight:700;font-family:Consolas,monospace")
        self.next = QLabel("")
        self.next.setWordWrap(True)
        self.next.setStyleSheet("font-size:30px;color:#FEF3C7")
        hint = QLabel("Esc — закрыть")
        hint.setStyleSheet("color:#6B7385;font-size:14px")
        for w in (self.label, self.clock, self.next, hint):
            w.setAlignment(Qt.AlignCenter)
            v.addWidget(w)

    def update_view(self, label, clock, red, nxt):
        self.label.setText(label)
        self.clock.setText(clock)
        self.clock.setStyleSheet("font-size:220px;font-weight:700;font-family:Consolas,monospace;color:%s"
                                 % ("#EF4444" if red else "#E8EAED"))
        self.next.setText(nxt)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(e)


def chip(text, ok=True):
    lbl = QLabel(text)
    set_chip(lbl, text, ok)
    return lbl


def set_chip(lbl, text, state=True):
    colors = {True: ("#86EFAC", "#166534"), False: ("#FCD34D", "#A16207"), "info": ("#93C5FD", "#1E40AF"),
              "reh": ("#C4B5FD", "#6D28D9"), "show": ("#FCA5A5", "#B91C1C"), "bad": ("#FCA5A5", "#B91C1C")}
    fg, bd = colors.get(state, colors[True])
    lbl.setText(text)
    lbl.setStyleSheet(f"color:{fg};border:1px solid {bd};border-radius:10px;padding:2px 10px;font-size:12px")
