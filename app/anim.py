"""Плавные анимации интерфейса: появление, выезд панелей, мягкая подсветка кнопок.

Все анимации короткие (150–400 мс) и выключаются одной галочкой «Вид → Плавные анимации»,
чтобы на слабом ПК в рубке ничего не мешало звуку."""
from PySide6.QtCore import (QObject, QEvent, QEasingCurve, QPropertyAnimation, QVariantAnimation,
                            QParallelAnimationGroup, QAbstractAnimation)
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGraphicsOpacityEffect, QGraphicsDropShadowEffect, QPushButton

ENABLED = True          # меняется из главного окна (настройка "animations")


def set_enabled(on):
    global ENABLED
    ENABLED = bool(on)


def _keep(widget, anim, name):
    """Держим ссылку на анимацию, чтобы её не убрал сборщик мусора, и останавливаем прошлую."""
    old = getattr(widget, name, None)
    if old is not None and old.state() == QAbstractAnimation.Running:
        old.stop()
    setattr(widget, name, anim)


def fade_in(widget, ms=180):
    """Плавное появление (прозрачность 0 → 1). По окончании эффект снимается — лишней нагрузки нет."""
    if not ENABLED or widget is None or not widget.isVisible():
        return
    eff = QGraphicsOpacityEffect(widget)
    eff.setOpacity(0.0)
    widget.setGraphicsEffect(eff)
    a = QPropertyAnimation(eff, b"opacity", widget)
    a.setDuration(ms)
    a.setStartValue(0.0)
    a.setEndValue(1.0)
    a.setEasingCurve(QEasingCurve.OutCubic)
    a.finished.connect(lambda: widget.setGraphicsEffect(None))
    _keep(widget, a, "_fade_anim")
    a.start()


def slide_visible(widget, on, ms=220):
    """Показать или спрятать панель с плавным выездом по высоте."""
    if not ENABLED:
        widget.setMaximumHeight(16777215)
        widget.setVisible(on)
        return
    if on == widget.isVisible() and getattr(widget, "_slide_target", on) == on:
        return
    widget._slide_target = on
    if on:
        widget.setMaximumHeight(0)
        widget.setVisible(True)
        end = max(1, widget.sizeHint().height())
        start = 0
    else:
        start = widget.height()
        end = 0
    a = QPropertyAnimation(widget, b"maximumHeight", widget)
    a.setDuration(ms)
    a.setStartValue(start)
    a.setEndValue(end)
    a.setEasingCurve(QEasingCurve.OutCubic if on else QEasingCurve.InCubic)

    def done():
        if widget._slide_target:
            widget.setMaximumHeight(16777215)
        else:
            widget.setVisible(False)
            widget.setMaximumHeight(16777215)
    a.finished.connect(done)
    _keep(widget, a, "_slide_anim")
    a.start()


def color_anim(owner, start, end, on_value, ms=320, name="_color_anim"):
    """Плавный переход цвета: on_value(QColor) вызывается на каждом кадре."""
    start, end = QColor(start), QColor(end)
    if not ENABLED or start == end:
        on_value(end)
        return
    on_value(start)
    a = QVariantAnimation(owner)
    a.setDuration(ms)
    a.setStartValue(start)
    a.setEndValue(end)
    a.setEasingCurve(QEasingCurve.InOutCubic)
    a.valueChanged.connect(on_value)
    a.finished.connect(lambda: on_value(end))
    _keep(owner, a, name)
    a.start()


def value_anim(owner, start, end, on_value, ms=300, curve=QEasingCurve.OutCubic, name="_value_anim"):
    """Плавное изменение числа (0…1 и т. п.)."""
    if not ENABLED or abs(float(start) - float(end)) < 1e-6:
        on_value(end)
        return None
    a = QVariantAnimation(owner)
    a.setDuration(ms)
    a.setStartValue(float(start))
    a.setEndValue(float(end))
    a.setEasingCurve(curve)
    a.valueChanged.connect(on_value)
    a.finished.connect(lambda: on_value(end))
    _keep(owner, a, name)
    a.start()
    return a


class HoverGlow(QObject):
    """Мягкое свечение кнопки при наведении мыши. Цвет — акцент кнопки."""

    def __init__(self, button, color, radius=22):
        super().__init__(button)
        self.b = button
        self.color = QColor(color)
        self.radius = radius
        self.eff = None
        button.installEventFilter(self)

    def eventFilter(self, obj, e):
        t = e.type()
        if t == QEvent.Enter and obj.isEnabled():
            self._go(True)
        elif t in (QEvent.Leave, QEvent.Hide):
            self._go(False)
        return False

    def _go(self, on):
        if not ENABLED:
            if self.eff is not None:
                self.b.setGraphicsEffect(None)
                self.eff = None
            return
        if on and self.eff is None:
            self.eff = QGraphicsDropShadowEffect(self.b)
            self.eff.setOffset(0, 0)
            self.eff.setColor(self.color)
            self.eff.setBlurRadius(0)
            self.b.setGraphicsEffect(self.eff)
        if self.eff is None:
            return
        eff = self.eff
        a = QPropertyAnimation(eff, b"blurRadius", self)
        a.setDuration(200 if on else 260)
        a.setStartValue(eff.blurRadius())
        a.setEndValue(self.radius if on else 0)
        a.setEasingCurve(QEasingCurve.OutCubic)
        if not on:
            def drop():
                if self.eff is eff:
                    self.b.setGraphicsEffect(None)
                    self.eff = None
            a.finished.connect(drop)
        _keep(self, a, "_anim")
        a.start()


def glow(button: QPushButton, color, radius=22):
    return HoverGlow(button, color, radius)


def pulse(owner, on_value, ms=1600, name="_pulse"):
    """Бесконечное «дыхание» 0 → 1 → 0 (для мигающих предупреждений)."""
    a = QVariantAnimation(owner)
    a.setDuration(ms)
    a.setStartValue(0.0)
    a.setKeyValueAt(0.5, 1.0)
    a.setEndValue(0.0)
    a.setLoopCount(-1)
    a.setEasingCurve(QEasingCurve.InOutSine)
    a.valueChanged.connect(on_value)
    _keep(owner, a, name)
    a.start()
    return a


def group(*anims):
    g = QParallelAnimationGroup()
    for a in anims:
        g.addAnimation(a)
    return g
