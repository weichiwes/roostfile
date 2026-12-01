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
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QObject, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QLabel, QWidget

import theme

FRAME_MS = 16
_reduced = False


def set_reduced(reduced: bool):
    global _reduced
    _reduced = bool(reduced)


def reduced() -> bool:
    return _reduced


def font(size, bold=False):
    f = QFont()
    f.setFamilies(theme.FONT_FAMILIES)
    f.setPixelSize(int(size))
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    return f


FIGURES_FILE = Path(__file__).resolve().parent / "assets" / "fonts" / "RoostfileFigures-Bold.ttf"  # Inter's digits, see THIRD_PARTY_NOTICES.md.
_figures_ready = None


def load_figures() -> bool:
    """Adds the bundled digit font once there is an application to add it to."""
    global _figures_ready
    if _figures_ready is None and QGuiApplication.instance() is not None:
        _figures_ready = FIGURES_FILE.is_file() and QFontDatabase.addApplicationFont(str(FIGURES_FILE)) >= 0
    return bool(_figures_ready)


def figures(size, bold=True):
    """Big numbers: all one width, and when bold, Inter's digits, so a countdown looks the same on every computer.
    The digit font holds nothing else, so letters and Chinese fall through to the app's own fonts."""
    f = font(size, bold)
    if bold and load_figures():
        f.setFamilies([theme.FIGURE_FAMILY, *theme.FONT_FAMILIES])
    try:
        f.setFeature(QFont.Tag("tnum"), 1)
    except Exception:
        pass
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


def stop(animation):
    """Stops an animation from tween(), which deletes itself once it has finished; a finished one is left alone."""
    if animation is None:
        return
    try:
        import shiboken6
        if not shiboken6.isValid(animation):
            return
    except ImportError:
        pass
    try:
        animation.stop()
    except RuntimeError:
        pass  # Already gone.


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


def draw_stamp(p: QPainter, center: QPointF, text: str, color=None, size=22.0, angle=-12.0, opacity=1.0, scale=1.0):
    """A round-cornered ink stamp with a double border, like a seal on a form. Red by default."""
    color = theme.fun(color) if color else theme.FUN_RED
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
                "color": QColor(random.choice(theme.FUN_COLORS)), "w": random.uniform(5, 9), "h": random.uniform(3, 5),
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
        shadow = QColor(theme.SHADOW)
        shadow.setAlpha(int((60 if theme.is_light() else 160) * fade))  # A soft lift on paper, a dark halo at night.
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


def stamp(widget: QWidget, text: str, at=None, color=None, size=22, angle=-12):
    """Thumps a stamp down at a point of the widget. Pages that keep the stamp draw it themselves with draw_stamp."""
    color = theme.fun(color) if color else theme.FUN_RED
    if _reduced or not widget.isVisible():
        return
    _overlay(widget).add(_StampEffect(_at(widget, at), text, color, size, angle))


def confetti(widget: QWidget, at=None, count=70, spread=420):
    if _reduced or not widget.isVisible():
        return
    _overlay(widget).add(_Confetti(_at(widget, at), count, spread))


def float_text(widget: QWidget, text: str, at=None, color=None, size=18):
    """A few words that pop up and drift away, such as "+1" or "2,847 characters changed"."""
    color = theme.fun(color) if color else theme.TEXT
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


# Interaction feedback --------------------------------------------------------
# Buttons squash when pressed and the main action glows under the pointer; a
# panel slides in, a page dissolves into the next, a toast confirms an action,
# and list items fade in one after another. None of it waits: the result is on
# screen and usable at once, the motion only plays over it.

from PySide6.QtCore import QEvent, QPoint, QRect, QSize
from PySide6.QtGui import QFontMetrics, QPixmap
from PySide6.QtWidgets import QApplication, QGraphicsEffect, QPushButton


try:  # Lets a deferred clean-up skip a widget that has been deleted meanwhile.
    from shiboken6 import isValid as _alive
except ImportError:  # pragma: no cover - shiboken ships with PySide6
    def _alive(obj):
        return obj is not None


class Motion(QGraphicsEffect):
    """Draws a widget scaled, shifted, faded or glowing, without touching its layout.

    It is attached only while something moves and removed when it settles, so a
    widget at rest is painted exactly as before.
    """

    GLOW = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scale = 1.0
        self.dx = 0.0
        self.dy = 0.0
        self.opacity = 1.0
        self.glow = 0.0
        self.glow_color = QColor(theme.ACCENT)
        self.radius = theme.RADIUS_SMALL
        self.animation = None

    def resting(self):
        return self.scale == 1.0 and not self.dx and not self.dy and self.opacity >= 1.0 and self.glow <= 0.0

    def boundingRectFor(self, rect):
        return QRectF(rect).adjusted(-self.GLOW - 2, -self.GLOW - 2, self.GLOW + 2, self.GLOW + 2)

    def draw(self, painter):
        if self.resting():
            self.drawSource(painter)
            return
        source = self.sourceBoundingRect(Qt.LogicalCoordinates)
        pixmap = self.sourcePixmap(Qt.LogicalCoordinates, None, QGraphicsEffect.NoPad)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        center = source.center()
        painter.translate(center.x() + self.dx, center.y() + self.dy)
        painter.scale(self.scale, self.scale)
        painter.translate(-center.x(), -center.y())
        if self.glow > 0:
            painter.setPen(Qt.NoPen)
            for ring in range(4):
                spread = (ring + 1) * self.GLOW / 4
                color = QColor(self.glow_color)
                color.setAlphaF(max(0.0, min(1.0, self.glow * (.16 - ring * .035))))
                painter.setBrush(color)
                painter.drawRoundedRect(source.adjusted(-spread, -spread, spread, spread), self.radius + spread, self.radius + spread)
        painter.setOpacity(painter.opacity() * max(0.0, min(1.0, self.opacity)))
        painter.drawPixmap(source.topLeft(), pixmap)
        painter.restore()


def motion(widget: QWidget):
    """The widget's Motion effect, attached if needed; None when it already has another effect."""
    effect = widget.graphicsEffect()
    if isinstance(effect, Motion):
        return effect
    if effect is not None:
        return None  # A page's own effect (a shadow, a fade) is left alone.
    effect = Motion(widget)
    widget.setGraphicsEffect(effect)
    return effect


def settle(widget: QWidget):
    """Removes the Motion effect once it is back at rest. Deferred, so it never runs inside its own animation."""
    def detach():
        if not _alive(widget):
            return
        effect = widget.graphicsEffect()
        if isinstance(effect, Motion) and effect.resting() and (effect.animation is None or effect.animation.state() != QVariantAnimation.Running):
            widget.setGraphicsEffect(None)
    QTimer.singleShot(0, detach)


def animate(widget: QWidget, duration_ms: int, values: dict, curve=QEasingCurve.OutCubic, on_done=None):
    """Moves the widget's Motion fields (scale, dx, dy, opacity, glow) to the given values, then settles."""
    effect = motion(widget)
    if effect is None:
        if on_done:
            on_done()
        return None
    stop(effect.animation)
    start = {name: getattr(effect, name) for name in values}
    if _reduced or duration_ms <= 0 or not widget.isVisible():
        for name, value in values.items():
            setattr(effect, name, value)
        effect.update()
        settle(widget)
        if on_done:
            on_done()
        return None
    animation = QVariantAnimation(effect)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setDuration(duration_ms)
    animation.setEasingCurve(curve)

    def step(x):
        x = float(x)
        for name, value in values.items():
            setattr(effect, name, start[name] + (value - start[name]) * x)
        effect.update()

    def finished():
        for name, value in values.items():
            setattr(effect, name, value)
        effect.update()
        settle(widget)
        if on_done:
            on_done()

    animation.valueChanged.connect(step)
    animation.finished.connect(finished)
    effect.animation = animation
    animation.start()
    return animation


class Feedback(QObject):
    """Every push button reacts: a quick squash when pressed, a soft glow over the main action.

    Hover and pressed colours come from the stylesheet; this adds the movement.
    A button sets the property "squash" to change how far it gives (nav rows
    give less), or 1.0 to opt out.
    """

    EVENTS = {QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonRelease, QEvent.Type.Enter, QEvent.Type.Leave}

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind not in self.EVENTS or not isinstance(watched, QPushButton) or _reduced:
            return False
        if not watched.isEnabled():
            return False
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            if event.button() == Qt.LeftButton:
                squash = watched.property("squash")
                squash = float(squash) if squash is not None else .95
                if squash < 1:
                    animate(watched, theme.MOTION_FAST // 2, {"scale": squash}, QEasingCurve.OutQuad)  # A press answers at once.
        elif kind == QEvent.Type.MouseButtonRelease:
            effect = watched.graphicsEffect()
            if isinstance(effect, Motion) and effect.scale != 1.0:
                animate(watched, theme.MOTION_BASE, {"scale": 1.0}, QEasingCurve.OutBack)
        elif watched.objectName() == "primary":
            animate(watched, theme.MOTION_FAST if kind == QEvent.Type.Enter else theme.MOTION_BASE, {"glow": 1.0 if kind == QEvent.Type.Enter else 0.0})
        elif kind == QEvent.Type.Leave:
            effect = watched.graphicsEffect()
            if isinstance(effect, Motion) and effect.scale != 1.0:
                animate(watched, theme.MOTION_FAST, {"scale": 1.0})
        return False


def install_feedback(app=None) -> Feedback:
    """Adds button feedback to the whole application, once."""
    app = app or QApplication.instance()
    found = app.findChild(Feedback, "funFeedback")
    if found is None:
        found = Feedback(app)
        found.setObjectName("funFeedback")
        app.installEventFilter(found)
    return found


def slide_in(widget: QWidget, dx=28, duration_ms=None):
    """A panel arrives from the side instead of popping: it is usable at once, only its picture moves."""
    effect = motion(widget)
    if effect is None or _reduced:
        if effect is not None:
            settle(widget)
        return None
    effect.dx, effect.opacity = float(dx), 0.0
    effect.update()
    return animate(widget, theme.MOTION_SLOW if duration_ms is None else duration_ms, {"dx": 0.0, "opacity": 1.0})


class _Snapshot(QWidget):
    """A picture of what was on screen, fading out over what replaced it. It never takes the mouse."""

    def __init__(self, host: QWidget, pixmap: QPixmap):
        super().__init__(host)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.pixmap = pixmap
        self.opacity = 1.0
        self.shift = 0.0
        self.setGeometry(host.rect())

    def paintEvent(self, event):
        p = QPainter(self)
        p.setOpacity(max(0.0, self.opacity))
        p.drawPixmap(QPointF(self.shift, 0), self.pixmap)


def crossfade(host: QWidget, pixmap: QPixmap, duration_ms=None, drift=-12):
    """Fades a snapshot of the old content away over the new, drifting a little. Instant with reduced motion."""
    for old in host.findChildren(_Snapshot, options=Qt.FindDirectChildrenOnly):
        old.deleteLater()
    duration_ms = theme.MOTION_BASE if duration_ms is None else duration_ms
    if _reduced or duration_ms <= 0 or pixmap.isNull() or not host.isVisible():
        return None
    shot = _Snapshot(host, pixmap)
    shot.show()
    shot.raise_()

    def step(x):
        shot.opacity = 1 - x
        shot.shift = drift * x
        shot.update()

    return tween(shot, duration_ms, step, shot.deleteLater, QEasingCurve.OutCubic)


class Toast(QWidget):
    """A small pill along the bottom that confirms what just happened, then slides away.

    It never takes the mouse or the keyboard. One per host: a new message
    replaces the one showing.
    """

    HEIGHT = 36
    MARGIN = 24
    MAX_WIDTH = 560

    def __init__(self, host: QWidget):
        super().__init__(host)
        self.setObjectName("funToast")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.text = ""
        self.check = True
        self.opacity = 1.0
        self.rise = 0.0
        self.animation = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.leave)
        host.installEventFilter(self)
        self.hide()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and self.isVisible():
            self.place()
        return False

    def sizeHint(self):
        return QSize(self.pill_width(), self.HEIGHT + 2 * Motion.GLOW)

    def pill_width(self):
        metrics = QFontMetrics(font(13))
        text = min(metrics.horizontalAdvance(self.text), self.MAX_WIDTH - 64)
        return int(text + (60 if self.check else 36))

    def place(self):
        host = self.parentWidget()
        width = self.pill_width() + 2 * Motion.GLOW
        height = self.HEIGHT + 2 * Motion.GLOW
        x = (host.width() - width) // 2
        y = host.height() - self.MARGIN - height + Motion.GLOW
        self.setGeometry(QRect(x, y, width, height))

    def present(self, text, seconds=2.6, check=True):
        was_showing = self.isVisible() and self.opacity > .5
        self.text, self.check = text, check
        self.place()
        self.show()
        self.raise_()
        stop(self.animation)
        self.animation = None
        if _reduced or was_showing:
            self.opacity, self.rise = 1.0, 0.0
            self.update()
        else:
            self.opacity, self.rise = 0.0, 14.0

            def step(x):
                self.opacity, self.rise = x, 14 * (1 - x)
                self.update()

            self.animation = tween(self, 200, step, curve=QEasingCurve.OutCubic)
        self.timer.start(int(max(.5, seconds) * 1000))

    def leave(self):
        self.timer.stop()
        if _reduced or not self.isVisible():
            self.hide()
            return

        def step(x):
            self.opacity, self.rise = 1 - x, -8 * x
            self.update()

        def gone():
            self.animation = None
            if self.opacity <= 0.01:
                self.hide()

        self.animation = tween(self, 260, step, gone, QEasingCurve.InCubic)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(max(0.0, min(1.0, self.opacity)))
        g = Motion.GLOW
        pill = QRectF(g, g + self.rise, self.width() - 2 * g, self.HEIGHT)
        p.setPen(Qt.NoPen)
        for ring in range(3):
            spread = (ring + 1) * 2.0
            shadow = QColor(theme.SHADOW)
            shadow.setAlphaF(theme.SHADOW_ALPHA * (.35 - ring * .1))
            p.setBrush(shadow)
            p.drawRoundedRect(pill.adjusted(-spread, -spread + 2, spread, spread + 2), self.HEIGHT / 2 + spread, self.HEIGHT / 2 + spread)
        p.setBrush(QColor(theme.RAISED_HOVER))
        p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1))
        p.drawRoundedRect(pill.adjusted(.5, .5, -.5, -.5), self.HEIGHT / 2, self.HEIGHT / 2)
        x = pill.left() + 16
        if self.check:
            dot = QRectF(x, pill.center().y() - 8, 16, 16)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawEllipse(dot)
            tick = QPainterPath()
            tick.moveTo(dot.left() + 4.4, dot.center().y() + .2)
            tick.lineTo(dot.left() + 7.0, dot.center().y() + 2.8)
            tick.lineTo(dot.right() - 4.0, dot.center().y() - 2.6)
            p.setPen(QPen(QColor(theme.BG), 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(tick)
            x += 24
        p.setFont(font(13))
        p.setPen(QColor(theme.TEXT))
        room = int(pill.right() - 16 - x)
        p.drawText(QRectF(x, pill.top(), room, pill.height()), Qt.AlignVCenter | Qt.AlignLeft,
                   p.fontMetrics().elidedText(self.text, Qt.ElideMiddle, room))


def toast(host: QWidget, text: str, seconds=2.6, check=True) -> Toast:
    """Shows a confirmation pill along the bottom of host. With reduced motion it simply appears and goes."""
    found = host.findChild(Toast, "funToast", Qt.FindDirectChildrenOnly)
    if found is None:
        found = Toast(host)
    found.present(text, seconds, check)
    return found


class Reveal(QObject):
    """Items of a list or grid fade in one after another, a few dozen ms apart.

    A painter asks alpha(position) for each item; the owner's update callback runs
    every frame until the last item is in. Items already on screen before can be
    passed as `known` and stay put.
    """

    def __init__(self, update, step_ms=26, fade_ms=200, most=24, parent=None):
        super().__init__(parent)
        self.update = update
        self.step_ms, self.fade_ms, self.most = step_ms, fade_ms, most
        self.born = None
        self.known = set()
        self.timer = QTimer(self)
        self.timer.setInterval(FRAME_MS)
        self.timer.timeout.connect(self._step)

    @property
    def running(self):
        return self.born is not None

    def start(self, known=()):
        self.known = set(known)
        if _reduced:
            self.stop()
            return
        self.born = time.monotonic()
        self.timer.start()

    def stop(self):
        self.born = None
        self.timer.stop()
        self.update()

    def alpha(self, position: int, key=None) -> float:
        if self.born is None or key in self.known:
            return 1.0
        elapsed = (time.monotonic() - self.born) * 1000 - min(position, self.most) * self.step_ms
        return max(0.0, min(1.0, elapsed / self.fade_ms))

    def _step(self):
        if _reduced or (time.monotonic() - self.born) * 1000 > self.most * self.step_ms + self.fade_ms:
            self.stop()
            return
        self.update()
