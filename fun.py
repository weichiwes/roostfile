"""Motion for the study kit: stamps, confetti, floating words, counting numbers.

Everything here is decoration on top of a result that is already on screen, so
nothing waits for it. Reduce motion turns every effect into its final frame, and
effects never take the mouse or the keyboard. Pages call these helpers rather than
running timers of their own, so one switch governs them all.
"""
from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QEasingCurve, QObject, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QLabel, QWidget

from theme import FONT_FAMILIES, FUN_COLORS, FUN_RED, TEXT

FRAME_MS = 16
_reduced = False


def set_reduced(reduced: bool):
    global _reduced
    _reduced = bool(reduced)


def reduced() -> bool:
    return _reduced


def font(size, bold=False):
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPixelSize(int(size))
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    return f


def ease_out_back(x: float, overshoot=1.70158) -> float:
    """Past the end and back: what makes a stamp feel pressed down."""
    x -= 1
    return 1 + (overshoot + 1) * x ** 3 + overshoot * x ** 2


def ease_out_cubic(x: float) -> float:
    return 1 - (1 - x) ** 3


def tween(owner: QObject, duration_ms: int, on_value, on_done=None, curve=QEasingCurve.Linear):
    """Calls on_value with 0..1 over the duration. With reduced motion, only with 1."""
    if _reduced or duration_ms <= 0:
        on_value(1.0)
        if on_done:
            on_done()
        return None
    animation = QVariantAnimation(owner)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setDuration(duration_ms)
    animation.setEasingCurve(curve)
    animation.valueChanged.connect(lambda value: on_value(float(value)))
    if on_done:
        animation.finished.connect(on_done)
    animation.start(QVariantAnimation.DeleteWhenStopped)
    return animation


class Ticker(QObject):
    """A shared clock for looping motion such as a pulsing station. Stops while hidden or reduced."""

    tick = Signal(float)

    def __init__(self, widget: QWidget):
        super().__init__(widget)
        self.widget = widget
        self.started = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._step)

    @property
    def seconds(self) -> float:
        return 0.0 if _reduced else time.monotonic() - self.started

    def start(self):
        if not _reduced:
            self.timer.start()

    def stop(self):
        self.timer.stop()

    def _step(self):
        if _reduced or not self.widget.isVisible():
            self.timer.stop()
            return
        self.tick.emit(self.seconds)
        self.widget.update()


def draw_stamp(p: QPainter, center: QPointF, text: str, color=FUN_RED, size=22.0, angle=-12.0, opacity=1.0, scale=1.0):
    """A round-cornered ink stamp with a double border, like a seal on a form."""
    if opacity <= 0 or scale <= 0:
        return
    p.save()
    p.translate(center)
    p.rotate(angle)
    p.scale(scale, scale)
    p.setOpacity(p.opacity() * opacity)
    f = font(size, bold=True)
    p.setFont(f)
    width = p.fontMetrics().horizontalAdvance(text) + size * 1.4
    height = size * 2.0
    box = QRectF(-width / 2, -height / 2, width, height)
    ink = QColor(color)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(ink, max(2.0, size / 8)))
    p.drawRoundedRect(box, size * .35, size * .35)
    p.setPen(QPen(ink, max(1.0, size / 16)))
    p.drawRoundedRect(box.adjusted(size * .22, size * .22, -size * .22, -size * .22), size * .25, size * .25)
    p.setPen(ink)
    p.drawText(box, Qt.AlignCenter, text)
    p.restore()


class _Effect:
    def __init__(self, duration):
        self.born = time.monotonic()
        self.duration = duration

    @property
    def age(self):
        return (time.monotonic() - self.born) / self.duration

    def paint(self, p):  # pragma: no cover - overridden
        raise NotImplementedError


class _StampEffect(_Effect):
    def __init__(self, center, text, color, size, angle):
        super().__init__(.9)
        self.center, self.text, self.color, self.size, self.angle = center, text, color, size, angle

    def paint(self, p):
        x = min(1.0, self.age / .45)
        scale = 2.4 - 1.4 * ease_out_back(x, 2.2)
        fade = 1.0 if self.age < .7 else max(0.0, 1 - (self.age - .7) / .3)
        jolt = math.sin(min(1.0, self.age * 4) * math.pi * 3) * (1 - min(1.0, self.age * 4)) * 3
        draw_stamp(p, self.center + QPointF(jolt, 0), self.text, self.color, self.size, self.angle, fade * min(1.0, x * 3), scale)


class _Confetti(_Effect):
    def __init__(self, origin, count, spread):
        super().__init__(1.6)
        self.pieces = []
        for _ in range(count):
            angle = random.uniform(-math.pi * .95, -math.pi * .05)
            speed = random.uniform(.45, 1.0) * spread
            self.pieces.append({
                "v": QPointF(math.cos(angle) * speed, math.sin(angle) * speed),
                "spin": random.uniform(-720, 720), "turn": random.uniform(0, 360),
                "color": QColor(random.choice(FUN_COLORS)), "w": random.uniform(5, 9), "h": random.uniform(3, 5),
                "round": random.random() < .3,
            })
        self.origin = origin

    def paint(self, p):
        seconds = self.age * self.duration
        fade = 1.0 if self.age < .65 else max(0.0, 1 - (self.age - .65) / .35)
        p.setPen(Qt.NoPen)
        for piece in self.pieces:
            v = piece["v"]
            at = self.origin + QPointF(v.x() * seconds * .9, v.y() * seconds + 520 * seconds * seconds)
            p.save()
            p.translate(at)
            p.rotate(piece["turn"] + piece["spin"] * seconds)
            color = QColor(piece["color"])
            color.setAlphaF(fade)
            p.setBrush(color)
            if piece["round"]:
                p.drawEllipse(QRectF(-3, -3, 6, 6))
            else:
                p.drawRect(QRectF(-piece["w"] / 2, -piece["h"] / 2, piece["w"], piece["h"]))
            p.restore()


class _FloatText(_Effect):
    def __init__(self, origin, text, color, size):
        super().__init__(1.4)
        self.origin, self.text, self.color, self.size = origin, text, color, size

    def paint(self, p):
        rise = ease_out_cubic(min(1.0, self.age)) * 46
        fade = 1.0 if self.age < .55 else max(0.0, 1 - (self.age - .55) / .45)
        pop = ease_out_back(min(1.0, self.age / .25), 3) if self.age < .25 else 1.0
        p.save()
        p.translate(self.origin + QPointF(0, -rise))
        p.scale(pop, pop)
        p.setFont(font(self.size, bold=True))
        color = QColor(self.color)
        color.setAlphaF(fade)
        rect = QRectF(-300, -self.size, 600, self.size * 2)
        shadow = QColor(0, 0, 0, int(160 * fade))
        p.setPen(shadow)
        p.drawText(rect.translated(1.5, 1.5), Qt.AlignCenter, self.text)
        p.setPen(color)
        p.drawText(rect, Qt.AlignCenter, self.text)
        p.restore()


class Overlay(QWidget):
    """A see-through layer over a widget that paints passing effects, then hides itself."""

    def __init__(self, host: QWidget):
        super().__init__(host)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.effects = []
        self.timer = QTimer(self)
        self.timer.setInterval(FRAME_MS)
        self.timer.timeout.connect(self._step)
        host.installEventFilter(self)
        self.setGeometry(host.rect())
        self.hide()

    def eventFilter(self, watched, event):
        if event.type() == event.Type.Resize:
            self.setGeometry(watched.rect())
        return False

    def add(self, effect):
        self.effects.append(effect)
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.timer.start()

    def _step(self):
        self.effects = [effect for effect in self.effects if effect.age < 1]
        if not self.effects:
            self.timer.stop()
            self.hide()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        for effect in self.effects:
            effect.paint(p)


def _overlay(widget: QWidget) -> Overlay:
    top = widget.window() if widget.window() is not None else widget
    found = top.findChild(Overlay, "funOverlay", Qt.FindDirectChildrenOnly)
    if found is None:
        found = Overlay(top)
        found.setObjectName("funOverlay")
    return found


def _at(widget: QWidget, point) -> QPointF:
    """A point in widget coordinates, moved onto the window's overlay."""
    point = point if point is not None else QPointF(widget.width() / 2, widget.height() / 2)
    mapped = widget.mapTo(widget.window(), QPointF(point).toPoint())
    return QPointF(mapped)


def stamp(widget: QWidget, text: str, at=None, color=FUN_RED, size=22, angle=-12):
    """Thumps a stamp down at a point of the widget. Pages that keep the stamp draw it themselves with draw_stamp."""
    if _reduced or not widget.isVisible():
        return
    _overlay(widget).add(_StampEffect(_at(widget, at), text, color, size, angle))


def confetti(widget: QWidget, at=None, count=70, spread=420):
    if _reduced or not widget.isVisible():
        return
    _overlay(widget).add(_Confetti(_at(widget, at), count, spread))


def float_text(widget: QWidget, text: str, at=None, color=TEXT, size=18):
    """A few words that pop up and drift away, such as "+1" or "2,847 characters changed"."""
    if _reduced or not widget.isVisible():
        return
    _overlay(widget).add(_FloatText(_at(widget, at), text, color, size))


def shake(widget: QWidget, strength=6, duration_ms=360):
    """A no: the widget shivers sideways and settles where it was."""
    if _reduced or not widget.isVisible():
        return
    home = widget.pos()

    def move(x):
        widget.move(home.x() + int(math.sin(x * math.pi * 6) * strength * (1 - x)), home.y())

    tween(widget, duration_ms, move, lambda: widget.move(home))


def count_up(label: QLabel, target: float, text=lambda value: f"{value:,.0f}", duration_ms=900):
    """Counts a label up to its number, the way a year-in-review does."""
    tween(label, duration_ms, lambda x: label.setText(text(target * x)), curve=QEasingCurve.OutCubic)


def wobble_path(rect: QRectF, seconds: float, amount=2.0) -> QPainterPath:
    """A rectangle whose edges breathe a little, for hand-drawn looking frames."""
    path = QPainterPath()
    steps = 24
    corners = [rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft()]
    for side in range(4):
        start, end = corners[side], corners[(side + 1) % 4]
        for step in range(steps):
            share = step / steps
            point = start + (end - start) * share
            wiggle = math.sin(share * math.pi * 3 + seconds * 2 + side) * amount
            normal = QPointF(-(end - start).y(), (end - start).x())
            length = math.hypot(normal.x(), normal.y()) or 1
            point += normal * (wiggle / length)
            path.moveTo(point) if side == 0 and step == 0 else path.lineTo(point)
    path.closeSubpath()
    return path


def save_png(widget: QWidget, path) -> bool:
    """Saves a widget as a picture, for sharing a report or a route map."""
    return widget.grab().save(str(path), "PNG")
