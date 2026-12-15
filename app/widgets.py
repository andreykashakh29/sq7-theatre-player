"""Виджеты интерфейса: волна дорожки, панель деки, плейлист, большой отсчёт."""
import math
import time

import numpy as np
from PySide6.QtCore import Qt, Signal, QPointF, QRectF, QRect
from PySide6.QtGui import (QColor, QPainter, QPainterPath, QPen, QFont, QPolygonF, QLinearGradient, QRadialGradient,
                           QRegion, QBrush)
from PySide6.QtWidgets import (QWidget, QFrame, QLabel, QPushButton, QSlider, QHBoxLayout, QVBoxLayout,
                               QProgressBar, QTreeWidget, QTabBar, QTreeWidgetItem, QAbstractItemView, QHeaderView,
                               QSizePolicy)

from . import anim
from .theme import mix, close_button_qss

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
        self.v0, self.v1 = 0.0, 1.0
        self.marks = []
        self.fade_in = 0.0
        self.fade_out = 0.0
        self.loop = False
        self._cache = None
        self._grow = 1.0              # 0…1 — волна «вырастает» из нулевой линии при загрузке трека
        self._hover_x = None          # линия под мышью со временем
        self.setMouseTracking(True)
        self.setMinimumHeight(110)
        self.setCursor(Qt.CrossCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_track(self, peaks, rms, dur, in_s, out_s, title):
        self.peaks, self.rms, self.dur = peaks, rms, max(0.001, float(dur))
        self.in_s, self.out_s, self.title = in_s, out_s, title
        self.v0, self.v1 = 0.0, self.dur          # видимая часть (зум колёсиком)
        self._cache = None
        self._grow = 0.0
        anim.value_anim(self, 0.0, 1.0, self._set_grow, ms=420, name="_grow_anim")
        self.update()

    def _set_grow(self, v):
        self._grow = float(v)
        self.update()

    def clear(self):
        self.peaks = None
        self.title = ""
        self.update()

    def set_in_out(self, in_s, out_s):
        self.in_s, self.out_s = in_s, out_s
        self.update()

    def set_marks(self, marks):
        self.marks = list(marks or [])
        self.update()

    def set_fades(self, fade_in, fade_out, loop=False):
        self.fade_in, self.fade_out, self.loop = fade_in, fade_out, loop
        self.update()

    def set_pos(self, pos):
        if abs(pos - self.pos) > 1e-3:
            self.pos = pos
            span = self.v1 - self.v0
            if self.peaks is not None and span < self.dur - 1e-6 and not (self.v0 <= pos <= self.v1):
                self._set_view(pos - span * 0.1, pos + span * 0.9)   # при зуме экран едет за курсором
            self.update()

    def zoomed(self):
        return self.peaks is not None and (self.v1 - self.v0) < self.dur - 1e-6

    def _set_view(self, a, b):
        span = max(0.5, min(self.dur, b - a))
        a = max(0.0, min(self.dur - span, a))
        self.v0, self.v1 = a, a + span
        self._cache = None
        self.update()

    def _sec_at(self, x):
        return self.v0 + (x - 4) / max(1, self.width() - 8) * (self.v1 - self.v0)

    def wheelEvent(self, e):
        """Колёсико — приблизить/отдалить вокруг курсора мыши; Shift+колёсико — сдвинуть."""
        if self.peaks is None:
            return
        d = e.angleDelta().y() or e.angleDelta().x()
        span = self.v1 - self.v0
        if e.modifiers() & Qt.ShiftModifier:
            shift = -span * 0.15 * (1 if d > 0 else -1)
            self._set_view(self.v0 + shift, self.v1 + shift)
        else:
            c = self._sec_at(e.position().x())
            k = 0.8 if d > 0 else 1.25
            self._set_view(c - (c - self.v0) * k, c + (self.v1 - c) * k)
        e.accept()

    def mouseDoubleClickEvent(self, e):
        if self.peaks is not None:
            self._set_view(0.0, self.dur)

    def mouseMoveEvent(self, e):
        x = e.position().x()
        if self.peaks is not None:
            old = self._hover_x
            self._hover_x = x
            for xx in (old, x):
                if xx is not None:
                    self.update(QRect(int(xx) - 2, 0, 74, self.height()))

    def leaveEvent(self, e):
        if self._hover_x is not None:
            x, self._hover_x = self._hover_x, None
            self.update(QRect(int(x) - 2, 0, 74, self.height()))

    def resizeEvent(self, e):
        self._cache = None
        super().resizeEvent(e)

    def _x(self, sec):
        return 4 + (self.width() - 8) * (sec - self.v0) / max(1e-6, self.v1 - self.v0)

    def _polys(self, top, h):
        """Многоугольники пиков и RMS для каждого канала, по пикселю на точку."""
        w = max(2, self.width() - 8)
        n = len(self.peaks)
        i0 = int(self.v0 / self.dur * n)
        i1 = max(i0 + 1, int(np.ceil(self.v1 / self.dur * n)))
        edges = np.linspace(i0, min(n, i1), w + 1).astype(int)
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
        p.fillRect(r, QColor("#0B0D12"))
        if self.peaks is None:
            box = QRectF(2, 2, r.width() - 4, r.height() - 4)
            p.setPen(QPen(QColor("#232A36"), 1, Qt.DashLine))
            p.setBrush(QColor("#0F1218"))
            p.drawRoundedRect(box, 10, 10)
            p.setPen(self.c["zero"])
            p.drawLine(QPointF(14, r.height() / 2), QPointF(r.width() - 14, r.height() / 2))
            p.setPen(QColor("#6B7385"))
            p.drawText(r, Qt.AlignCenter, "Пусто — выберите трек и нажмите Enter")
            return
        clip = QRectF(2, 2, r.width() - 4, r.height() - 4)
        path = QPainterPath()
        path.addRoundedRect(clip, 10, 10)
        bg = QLinearGradient(0, 0, 0, r.height())
        bg.setColorAt(0, self.c["clip"].lighter(125))
        bg.setColorAt(1, self.c["clip"])
        p.fillPath(path, bg)
        edge = QColor(self.c["edge"])
        edge.setAlpha(150)
        p.setPen(QPen(edge, 1))
        p.drawPath(path)
        p.setClipPath(path)
        head_h = 18
        p.setPen(self.c["edge"])
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(12, 2, r.width() - 24, head_h), Qt.AlignVCenter | Qt.AlignLeft, self.title)
        p.drawText(QRectF(12, 2, r.width() - 24, head_h), Qt.AlignVCenter | Qt.AlignRight,
                   f"IN {fmt(self.in_s)} · OUT {fmt(self.out_s)}")
        ruler_h = 14
        top, h = head_h + 2, r.height() - head_h - 6 - ruler_h
        if self._cache is None or self._cache[0] != (r.width(), r.height(), self.v0, self.v1):
            self._cache = ((r.width(), r.height(), self.v0, self.v1), self._polys(top, h))
        p.setPen(Qt.NoPen)
        peak_g = QLinearGradient(0, top, 0, top + h)
        pk, tip = QColor(self.c["peak"]), QColor(self.c["peak"]).lighter(118)
        for k in (0.0, 0.5, 1.0):          # края полос светлее, у нулевой линии — насыщеннее
            peak_g.setColorAt(k, tip)
        for k in (0.25, 0.75):
            peak_g.setColorAt(k, pk)
        g = self._grow
        for cy, peak, rms in self._cache[1]:
            p.save()
            if g < 0.999:
                p.translate(0, cy)
                p.scale(1, max(0.02, g))
                p.translate(0, -cy)
            p.setBrush(QBrush(peak_g))
            p.drawPolygon(peak)
            p.setBrush(self.c["rms"])
            p.drawPolygon(rms)
            p.restore()
            p.setPen(QPen(self.c["zero"], 1))
            p.drawLine(QPointF(4, cy), QPointF(r.width() - 4, cy))
            p.setPen(Qt.NoPen)
        # затемнение: непроигранное, до IN и после OUT
        xp, xi, xo = self._x(self.pos), self._x(self.in_s), self._x(self.out_s)
        p.fillRect(QRectF(xp, top, r.width() - xp, h), QColor(11, 13, 18, 120))
        p.fillRect(QRectF(0, top, xi, h), QColor(0, 0, 0, 160))
        p.fillRect(QRectF(xo, top, r.width() - xo, h), QColor(0, 0, 0, 160))
        # мягкий отсвет уже сыгранной части
        played = QLinearGradient(max(0.0, xp - 120), 0, xp, 0)
        hl = QColor(self.c["edge"])
        hl.setAlpha(0)
        played.setColorAt(0, hl)
        hl.setAlpha(40)
        played.setColorAt(1, hl)
        p.fillRect(QRectF(max(0.0, xp - 120), top, min(120.0, xp), h), played)
        # нарастание и затухание — наклонные линии, петля — значок
        if self.fade_in > 0:
            p.setPen(QPen(QColor(250, 204, 21, 200), 1.5, Qt.DashLine))
            p.drawLine(QPointF(xi, top + h), QPointF(self._x(self.in_s + self.fade_in), top))
        if self.fade_out > 0 and not self.loop:
            p.setPen(QPen(QColor(248, 113, 113, 200), 1.5, Qt.DashLine))
            p.drawLine(QPointF(self._x(max(self.in_s, self.out_s - self.fade_out)), top), QPointF(xo, top + h))
        if self.loop:
            p.setPen(QColor("#FACC15"))
            p.drawText(QRectF(xo - 70, top + 2, 64, 16), Qt.AlignRight, "⟲ петля")
        for m in self.marks:                       # метки: жёлтая линия и флажок с названием
            xm = self._x(m["t"])
            if -2 <= xm <= r.width() + 2:
                p.setPen(QPen(QColor("#FACC15"), 1.5, Qt.DashLine if not m.get("pause") else Qt.SolidLine))
                p.drawLine(QPointF(xm, top), QPointF(xm, top + h))
                p.setPen(QColor("#FACC15"))
                p.drawText(QPointF(xm + 3, top + 12), ("⏸ " if m.get("pause") else "⚑ ") + m.get("text", ""))
        p.setPen(QPen(QColor("#4ADE80"), 2))
        p.drawLine(QPointF(xi, top), QPointF(xi, top + h))
        p.setPen(QPen(QColor("#F87171"), 2))
        p.drawLine(QPointF(xo, top), QPointF(xo, top + h))
        # шкала времени под волной
        span = self.v1 - self.v0
        step = next((x for x in (0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600) if span / x <= 12), 1200)
        f.setBold(False)
        f.setPointSizeF(7.5)
        p.setFont(f)
        yb = top + h
        t = math.floor(self.v0 / step) * step
        while t <= self.v1 + 1e-6:
            x = self._x(t)
            p.setPen(QPen(QColor("#3A4356"), 1))
            p.drawLine(QPointF(x, yb), QPointF(x, yb + 4))
            p.setPen(QColor("#7C8596"))
            if 0 <= x < r.width() - 30:
                p.drawText(QPointF(x + 3, yb + 12), fmt(t, step < 1))
            t += step
        if self.zoomed():
            p.setPen(QColor("#93C5FD"))
            p.drawText(QRectF(r.width() - 260, yb - 16, 250, 14), Qt.AlignRight,
                       f"зум ×{self.dur / span:.1f} · двойной щелчок — весь трек")
        # линия под мышью со временем
        if self._hover_x is not None and 4 <= self._hover_x <= r.width() - 4:
            hx = self._hover_x
            p.setPen(QPen(QColor(255, 255, 255, 70), 1, Qt.DotLine))
            p.drawLine(QPointF(hx, top), QPointF(hx, top + h))
            txt = fmt(min(self.dur, max(0.0, self._sec_at(hx))), True)
            tw = p.fontMetrics().horizontalAdvance(txt) + 10
            bx = QRectF(min(hx + 4, r.width() - tw - 4), top + h - 18, tw, 15)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(20, 24, 33, 220))
            p.drawRoundedRect(bx, 4, 4)
            p.setPen(QColor("#E8EAED"))
            p.drawText(bx, Qt.AlignCenter, txt)
        # курсор воспроизведения со свечением и треугольником сверху
        p.setClipping(False)
        gl = QColor(self.c["edge"])
        for wdt, al in ((9, 28), (5, 60)):
            gl.setAlpha(al)
            p.setPen(QPen(gl, wdt))
            p.drawLine(QPointF(xp, top), QPointF(xp, top + h))
        p.setPen(QPen(QColor("#FFFFFF"), 2))
        p.drawLine(QPointF(xp, 2), QPointF(xp, r.height() - 2))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawPolygon(QPolygonF([QPointF(xp - 5, 2), QPointF(xp + 5, 2), QPointF(xp, 8)]))

    def mousePressEvent(self, e):
        if self.peaks is None or e.button() != Qt.LeftButton:
            return
        sec = min(self.dur, max(0.0, self._sec_at(e.position().x())))
        mods = e.modifiers()
        if mods & Qt.ControlModifier and mods & Qt.ShiftModifier:
            self.outRequested.emit(sec)
        elif mods & Qt.ControlModifier:
            self.inRequested.emit(sec)
        else:
            self.seekRequested.emit(sec)


class SmoothBar(QWidget):
    """Полоска прогресса трека: градиент цвета поста и светящийся кончик."""

    def __init__(self, color, parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.v = 0.0
        self.setFixedHeight(6)

    def setRange(self, a, b):
        self._max = b

    def setValue(self, x):
        v = max(0.0, min(1.0, x / getattr(self, "_max", 1000)))
        if abs(v - self.v) > 1e-4:
            self.v = v
            self.update()

    def setTextVisible(self, on):
        pass

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0B0D12"))
        p.drawRoundedRect(r, 3, 3)
        w = r.width() * self.v
        if w < 1:
            return
        g = QLinearGradient(0, 0, w, 0)
        c0 = QColor(self.color)
        c0.setAlpha(110)
        g.setColorAt(0, c0)
        g.setColorAt(1, self.color.lighter(120))
        p.setBrush(g)
        p.drawRoundedRect(QRectF(0, 0, w, r.height()), 3, 3)
        tip = QRadialGradient(QPointF(w, r.height() / 2), 6)
        c1 = QColor("#FFFFFF")
        c1.setAlpha(200)
        tip.setColorAt(0, c1)
        c1.setAlpha(0)
        tip.setColorAt(1, c1)
        p.setBrush(tip)
        p.drawEllipse(QPointF(w, r.height() / 2), 6, 6)


class LevelMeter(QWidget):
    """Индикатор уровня: зелёный → жёлтый → красный, плавный спад и метка пика."""

    def __init__(self, parent=None, height=5):
        super().__init__(parent)
        self.v = 0.0
        self.hold = 0.0
        self.hold_t = 0.0
        self._max = 100
        self._t = time.monotonic()
        self.setFixedHeight(height)

    def setRange(self, a, b):
        self._max = max(1, b)

    def setTextVisible(self, on):
        pass

    def setValue(self, x):
        now = time.monotonic()
        dt, self._t = now - self._t, now
        target = max(0.0, min(1.0, x / self._max))
        if target >= self.v:
            v = target                                    # вверх — мгновенно
        else:
            v = max(target, self.v - dt * 1.6)            # вниз — плавно
        if target >= self.hold:
            self.hold, self.hold_t = target, now
        elif now - self.hold_t > 1.0:
            self.hold = max(v, self.hold - dt * 0.8)
        if abs(v - self.v) > 0.002 or self.hold > 0:
            self.v = v
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect())
        rad = r.height() / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0B0D12"))
        p.drawRoundedRect(r, rad, rad)
        g = QLinearGradient(0, 0, r.width(), 0)
        g.setColorAt(0.0, QColor("#16A34A"))
        g.setColorAt(0.62, QColor("#4ADE80"))
        g.setColorAt(0.8, QColor("#FACC15"))
        g.setColorAt(1.0, QColor("#EF4444"))
        if self.v > 0.003:
            p.setBrush(g)
            p.drawRoundedRect(QRectF(0, 0, r.width() * self.v, r.height()), rad, rad)
        if self.hold > 0.01:
            x = r.width() * self.hold
            p.setBrush(QColor("#FFFFFF") if self.hold < 0.95 else QColor("#EF4444"))
            p.drawRect(QRectF(max(0.0, x - 2), 0, 2, r.height()))


POST_NAME = {"A": "1 пост", "B": "2 пост"}
POST_SHORT = {"A": "П1", "B": "П2"}


class DeckWidget(QFrame):
    """Пост: крупный обратный отсчёт, прогресс, Mute/Solo/громкость и волна дорожки."""
    muteToggled = Signal(bool)
    soloToggled = Signal(bool)
    gainChanged = Signal(float)
    ejectClicked = Signal()
    fileDropped = Signal(str)

    def __init__(self, deck, parent=None):
        super().__init__(parent)
        self.deck = deck
        self.show_elapsed = False
        self.setAcceptDrops(True)
        c = self.c = DECK_COLORS[deck]
        self.setObjectName("deck")
        self.setStyleSheet("#deck{background:transparent;border:0}")
        self.glow = 0.0          # 0…1 — подсветка поста, пока он играет (плавно)
        self._breath = 0.0
        self._playing = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 9, 3)
        lay.setSpacing(0)
        left = QFrame()
        left.setFixedWidth(270)
        left.setObjectName("dl")
        left.setStyleSheet(f"#dl{{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {c['head']},stop:1 #12161E);"
                           f"border-left:4px solid {c['edge']};border-right:1px solid #232A36;"
                           f"border-top-left-radius:12px;border-bottom-left-radius:12px}}")
        v = QVBoxLayout(left)
        v.setContentsMargins(12, 8, 10, 8)
        v.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        badge = QLabel(POST_NAME[deck].upper())
        badge.setStyleSheet(f"background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {c['rms']},stop:1 {c['edge']});"
                            f"color:#0B0D12;font-weight:800;font-size:11px;border-radius:7px;padding:2px 8px")
        self.title = QLabel("пусто")
        self.title.setStyleSheet("font-weight:700;font-size:13px")
        self.title.setMinimumWidth(40)
        self.eject = QPushButton("×")
        self.eject.setFixedSize(26, 26)
        self.eject.setStyleSheet("QPushButton{padding:0;font-size:16px;border-radius:13px;background:#1A1F29}"
                                 "QPushButton:hover{background:#3A1E25;border-color:#EF4444;color:#FCA5A5}")
        self.eject.setToolTip("Выгрузить трек с поста")
        self.eject.clicked.connect(self.ejectClicked)
        top.addWidget(badge)
        top.addWidget(self.title, 1)
        top.addWidget(self.eject)
        v.addLayout(top)
        tr = QHBoxLayout()
        self.remain = QLabel("0:00")
        self.remain.setStyleSheet("font-family:'Cascadia Mono',Consolas,monospace;font-size:30px;font-weight:700")
        self.state = QLabel("нет трека")
        self.state.setStyleSheet("color:#9AA3B2;font-size:11px")
        self.state.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.remain.setToolTip("Щелчок — переключить: осталось / прошло")
        self.remain.setCursor(Qt.PointingHandCursor)
        self.remain.mousePressEvent = lambda e: (setattr(self, "show_elapsed", not self.show_elapsed),
                                                 setattr(self, "_last", None))
        tr.addWidget(self.remain)
        tr.addWidget(self.state, 1)
        v.addLayout(tr)
        self.progress = SmoothBar(c["edge"])
        self.progress.setRange(0, 1000)
        v.addWidget(self.progress)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.mute = QPushButton("Mute")
        self.solo = QPushButton("Solo")
        for b in (self.mute, self.solo):
            b.setCheckable(True)
            b.setFixedSize(58, 26)
            b.setStyleSheet("QPushButton{padding:0;border-radius:8px} QPushButton:checked{background:%s;color:#1A1205;border:0}"
                            % ("qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #FBBF24,stop:1 #D97706)" if b is self.mute
                               else "qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #FDE047,stop:1 #CA8A04)"))
            row.addWidget(b)
        self.mute.toggled.connect(self.muteToggled)
        self.solo.toggled.connect(self.soloToggled)
        self.gain = QSlider(Qt.Horizontal)
        self.gain.setRange(0, 100)
        self.gain.setValue(80)
        self.gain.setToolTip("Громкость поста")
        self.gain.setStyleSheet(f"QSlider::sub-page:horizontal{{background:{c['edge']};border-radius:2px}}"
                                f"QSlider::handle:horizontal:hover{{border-color:{c['edge']}}}")
        self.gain_lbl = QLabel("80")
        self.gain_lbl.setFixedWidth(22)
        self.gain_lbl.setStyleSheet("color:#9AA3B2;font-size:11px")
        self.gain.valueChanged.connect(lambda x: (self.gain_lbl.setText(str(x)), self.gainChanged.emit(x / 100)))
        row.addWidget(self.gain, 1)
        row.addWidget(self.gain_lbl)
        v.addLayout(row)
        self.meter = LevelMeter(height=5)
        self.meter.setToolTip("Уровень поста")
        v.addWidget(self.meter)
        self.route = QLabel("")
        self.route.setStyleSheet("color:#8B93A3;font-size:10px;font-family:Consolas,monospace")
        v.addWidget(self.route)
        v.addStretch(1)
        lay.addWidget(left)
        self.wave = WaveformView(deck)
        w = QVBoxLayout()
        w.setContentsMargins(6, 6, 0, 6)
        w.addWidget(self.wave)
        lay.addLayout(w, 1)
        self.setMinimumHeight(150)
        self._last = None
        self._pulse_q = None

    # ---- подсветка играющего поста
    def _set_glow(self, v):
        self.glow = float(v)
        self._repaint_ring()

    def _set_breath(self, v):
        self._breath = float(v)
        self._repaint_ring()

    def _repaint_ring(self):
        r = self.rect()
        self.update(QRegion(r).subtracted(QRegion(r.adjusted(4, 4, -10, -4))))

    def _playing_changed(self, on):
        self._playing = on
        anim.value_anim(self, self.glow, 1.0 if on else 0.0, self._set_glow, ms=380 if on else 600, name="_glow_anim")
        if on and anim.ENABLED:
            anim.pulse(self, self._set_breath, ms=2400, name="_breath_anim")
        else:
            a = getattr(self, "_breath_anim", None)
            if a is not None:
                a.stop()
            self._breath = 0.0

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        edge = QColor(self.c["edge"])
        k = self.glow * (0.75 + 0.25 * self._breath)
        if k > 0.01:                                   # мягкое свечение вокруг карточки
            for i, a in enumerate((18, 34, 60)):
                c = QColor(edge)
                c.setAlpha(int(a * k))
                p.setPen(QPen(c, 1.0))
                p.setBrush(Qt.NoBrush)
                d = 3 - i
                p.drawRoundedRect(r.adjusted(-d, -d, d, d), 13 + d, 13 + d)
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, QColor("#151A23"))
        g.setColorAt(1, QColor("#10141B"))
        p.setBrush(g)
        p.setPen(QPen(mix("#232A36", edge, 0.85 * k), 1.2))
        p.drawRoundedRect(r, 12, 12)

    def set_editable(self, on):
        self.eject.setVisible(on)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if urls:
            e.acceptProposedAction()
            self.fileDropped.emit(urls[0])

    def update_view(self, loaded, playing, pos, out, in_s, name, fading, peak):
        """Обновить время, прогресс и состояние (вызывается часто — меняем только изменившееся)."""
        if playing != self._playing:
            self._playing_changed(playing)
        if not loaded:
            key = ("empty",)
            if key != self._last:
                self.remain.setText("0:00")
                self.remain.setStyleSheet("font-family:'Cascadia Mono',Consolas,monospace;font-size:30px;font-weight:700;color:#3A4150")
                self.state.setText("нет трека")
                self.progress.setValue(0)
                self.title.setText("пусто")
            self._last = key
            self.meter.setValue(0)
            return
        left = max(0.0, out - pos)
        done = pos >= out - 0.01
        red = playing and left < 30
        if fading:
            st = "затухание…"
        elif playing:
            st = "играет"
        elif done:
            st = "сыгран"
        else:
            st = "пауза"
        color = "#EF4444" if red else (self.c["edge"] if playing else "#E8EAED" if not done else "#6B7385")
        if playing and left < 10 and anim.ENABLED:     # последние 10 секунд — время мягко «дышит»
            q = int((math.sin(time.monotonic() * 2 * math.pi * 1.2) + 1) * 3)
            color = mix("#EF4444", "#FFD1D1", q / 6).name()
        key = (int(left), int(pos), st, color, name, self.show_elapsed)
        if key != self._last:
            self.remain.setText(fmt(pos) if self.show_elapsed else "−" + fmt(left))
            self.remain.setStyleSheet(f"font-family:'Cascadia Mono',Consolas,monospace;font-size:30px;font-weight:700;color:{color}")
            self.state.setText(f"{st}\n{fmt(pos)} / {fmt(out)}")
            fm = self.title.fontMetrics()
            self.title.setText(fm.elidedText(name, Qt.ElideRight, max(40, self.title.width())))
            self.title.setToolTip(name)
            self._last = key
        span = max(0.001, out - in_s)
        self.progress.setValue(int(1000 * min(1.0, max(0.0, (pos - in_s) / span))))
        self.meter.setValue(int(min(1.0, peak) * 100))


class PlaylistTree(QTreeWidget):
    filesDropped = Signal(list)
    orderChanged = Signal(list)       # новый порядок uid
    deleteRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(6)
        self.setHeaderLabels(["№", "Пост", "Название", "Опции", "Статус", "Длит."])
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
        self.setStyleSheet("QTabBar::tab{background:#171C26;border:1px solid #2A3242;border-radius:10px;"
                           "padding:6px 15px;margin-right:5px;color:#AEB6C4;font-weight:600}"
                           "QTabBar::tab:hover{background:#1F2633;color:#E8EAED;border-color:#3B4559}"
                           "QTabBar::tab:selected{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #7C97FF,"
                           "stop:1 #5571E8);color:#FFFFFF;border-color:#6E8BFF}" + close_button_qss())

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
        self.setStyleSheet("QWidget{background:qradialgradient(cx:0.5,cy:0.45,radius:0.9,stop:0 #141824,stop:1 #05060A);"
                           "color:#E8EAED} QLabel{background:transparent}")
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
    if lbl.text() == text and getattr(lbl, "_chip_state", None) == state:
        return
    changed = getattr(lbl, "_chip_state", None) not in (None, state)
    lbl._chip_state = state
    lbl.setText(text)
    c = QColor(bd)
    lbl.setStyleSheet(f"color:{fg};border:1px solid {bd};border-radius:11px;padding:3px 11px;font-size:12px;"
                      f"font-weight:600;background:rgba({c.red()},{c.green()},{c.blue()},46)")
    if changed:
        anim.fade_in(lbl, 260)
    f = lbl.font()
    f.setPixelSize(12)
    from PySide6.QtGui import QFontMetrics
    lbl.setMinimumWidth(QFontMetrics(f).horizontalAdvance(text) + 30)


def app_icon():
    """Значок программы: два «поста» — розовый и зелёный круг."""
    from PySide6.QtGui import QIcon, QPixmap, QBrush
    from pathlib import Path
    import sys
    for base in (Path(getattr(sys, "_MEIPASS", "")), Path(__file__).resolve().parent.parent):
        p = base / "assets" / "icon.png"
        if p.exists():
            return QIcon(str(p))
    pm = QPixmap(256, 256)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#161A21"))
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 56, 56)
    for cx, col in ((98, "#F06595"), (158, "#34D399")):
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(col), 22))
        p.drawEllipse(QPointF(cx, 128), 52, 52)
    p.end()
    return QIcon(pm)


def _help_dialog_class():
    from PySide6.QtWidgets import QDialog, QDialogButtonBox

    class _Help(QDialog):
        ROWS = [
            ("↑ / ↓", "выбрать трек в плейлисте"),
            ("Enter", "запустить выбранный трек (на закреплённом посту или на свободном)"),
            ("Пробел", "пауза / продолжить с того же места"),
            ("F", "плавно увести играющий пост в тишину"),
            ("Shift + F", "плавно увести оба поста"),
            ("Esc", "стоп всё (мгновенно), включая сэмплер"),
            ("Ctrl + 1 … Ctrl + 0", "звуки сэмплера (пэды 1–10)"),
            ("1 / 2", "закрепить трек за 1-м / 2-м постом, повторно — снять"),
            ("0", "снять закрепление"),
            ("F11", "большой отсчёт на весь экран"),
            ("P", "предпрослушка выбранного трека в наушниках"),
            ("F9", "микшер пульта SQ7: фейдеры, Mute, сцены"),
            ("[ / ]", "поставить IN / OUT выбранного трека в текущее место (репетиция)"),
            ("M", "поставить метку в текущем месте трека (галочка — автопауза)"),
            ("Ctrl + F12", "окно суфлёра на второй экран"),
            ("Ctrl + Shift + N", "ночной режим (красный, приглушённый)"),
            ("Колёсико над волной", "приблизить; Shift+колёсико — сдвинуть; двойной щелчок — весь трек"),
            ("Ctrl + G", "перейти к треку по номеру"),
            ("Ctrl + T", "проверка перед спектаклем"),
            ("X", "кроссфейд: выбранный трек нарастает, играющее затихает"),
            ("Щелчок по времени поста", "переключить: осталось / прошло"),
            ("Файл на пост", "перетащить файл прямо на 1 или 2 пост"),
            ("Home / End", "к первому / последнему треку"),
            ("PageUp / PageDown", "на 10 треков вверх / вниз"),
            ("Ctrl + ← / →", "предыдущий / следующий плейлист"),
            ("Ctrl + K", "поиск по плейлисту"),
            ("Ctrl + D / Ctrl + Z", "дублировать трек / вернуть удалённый"),
            ("Ctrl + S / Ctrl + O", "сохранить / открыть спектакль"),
            ("Ctrl + P", "печать партитуры спектакля"),
            ("Правая кнопка по треку", "меню: пост, цвет, Audacity, папка, найти файл"),
            ("Delete", "убрать трек из плейлиста (репетиция)"),
            ("Клик по волне", "играть с этого места"),
            ("Ctrl + клик", "поставить IN (начало)"),
            ("Ctrl + Shift + клик", "поставить OUT (конец, с затуханием)"),
            ("Колёсико над вкладками", "переключить плейлист"),
            ("Двойной клик по вкладке", "переименовать плейлист"),
            ("Перетаскивание папки", "новый плейлист, треки по номерам в названии"),
        ]

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Клавиши и приёмы")
            self.resize(560, 520)
            v = QVBoxLayout(self)
            html = "<table cellspacing='0' cellpadding='6' width='100%'>" + "".join(
                f"<tr><td style='color:#FCD34D;font-weight:700;white-space:nowrap'>{k}</td>"
                f"<td style='color:#E8EAED'>{t}</td></tr>" for k, t in self.ROWS) + "</table>"
            lbl = QLabel(html)
            lbl.setTextFormat(Qt.RichText)
            lbl.setWordWrap(True)
            v.addWidget(lbl)
            bb = QDialogButtonBox(QDialogButtonBox.Close)
            bb.button(QDialogButtonBox.Close).setText("Закрыть")
            bb.rejected.connect(self.reject)
            bb.accepted.connect(self.accept)
            v.addWidget(bb)
    return _Help


HelpDialog = _help_dialog_class()
