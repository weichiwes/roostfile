"""Roo's props and celebrations: a headband, a banner, pom-poms and a hat, painted in code.

They are drawn over her painting rather than baked into new paintings, so every pose
gets them and they move with her: a head prop is anchored to the top of her head as
found in each painting's own pixels, then carried by the same lean, breath and nod
that bend the painting (Puppet.place). They use her palette: a warm brown outline of
the same weight as her line art, two-tone fills and soft shading, so at 72 pixels they
still read as part of her rather than a sticker on top.

The props stay hidden until a module asks for them (study_kit.ROO_PROPS). Reduced
motion draws them still. A celebration is a short-lived see-through window around her
that never takes focus or the mouse, and closes itself.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import random
import time

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

import fun
from i18n import t
import theme

PROPS = ("headband", "banner", "cheer", "hat")
CELEBRATION_SECONDS = 2.4

# Her colours, picked from the paintings, plus a few of the props' own. Props keep these in
# both themes: they belong to her, and she stands on the desktop, not on the app.
INK = QColor("#4B3A2F")  # Her outline.
LINE = 1.7  # Outline width in painting pixels (her line art is about this at 520 tall).
RED = QColor("#D9443A")
RED_DARK = QColor("#A92A24")
GOLD = QColor("#F0C45A")
GOLD_DARK = QColor("#B98A2A")
PAPER = QColor("#FBE7A6")
CLOTH = QColor("#2F3442")  # The mortarboard.
CLOTH_TOP = QColor("#454C5E")
WOOD = QColor("#8A5A3C")


@dataclass(frozen=True)
class Anchors:
    """Where props attach on one painting, in painting pixels."""
    top: float  # The top of her head.
    cx: float  # The middle of her head.
    width: float  # Her head's width at the forehead.
    forehead: float  # Where a headband sits: on her hair, above her glasses.
    hands_y: float  # The height of her sleeves, for pom-poms.
    left: float  # Her outline's left and right at that height.
    right: float
    ground: float  # Her feet.
    side: float  # Just right of her, where the banner stands.


def _alpha_rows(image: QImage):
    image = image.convertToFormat(QImage.Format_ARGB32)
    width, height = image.width(), image.height()
    data = bytes(image.constBits())[:width * height * 4]
    stride = width * 4
    def extent(y, threshold=120):
        row = data[y * stride:(y + 1) * stride][3::4]
        inside = [x for x, a in enumerate(row) if a > threshold]
        return (inside[0], inside[-1]) if len(inside) > 3 else None
    return width, height, extent


def anchors_for(image: QImage) -> Anchors:
    """Finds her head and sleeves from the painting's transparency, so props fit every pose."""
    width, height, extent = _alpha_rows(image)
    top = next((y for y in range(height) if extent(y)), 0)
    # Her head's width a little below the crown: the hair there is her skull, not her shoulders.
    probe = min(height - 1, top + round(height * .075))
    left, right = extent(probe) or (width * .25, width * .75)
    forehead = top + height * .07
    best = (0, height * .45, width * .1, width * .9)
    for y in range(round(height * .38), round(height * .62), 4):
        found = extent(y)
        if found and found[1] - found[0] > best[0]:
            best = (found[1] - found[0], y, found[0], found[1])
    bottom = next((y for y in range(height - 1, 0, -1) if extent(y, 60)), height)
    return Anchors(top=float(top), cx=(left + right) / 2, width=float(right - left), forehead=forehead,
                   hands_y=float(best[1]), left=float(best[2]), right=float(best[3]), ground=float(bottom), side=float(width) + 12)


def anchors_for_box(box: QRectF) -> Anchors:
    """A person's own picture has no head to find: props sit at its top centre."""
    w = box.width()
    return Anchors(top=box.top() + w * .02, cx=box.center().x(), width=w * .5, forehead=box.top() + w * .12,
                   hands_y=box.top() + box.height() * .55, left=box.left() + w * .08, right=box.right() - w * .08,
                   ground=box.bottom(), side=box.right() + w * .04)


def _pen(width=LINE):
    return QPen(INK, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def _bold(size):
    f = fun.font(size, bold=True)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def _fit(text, size, room):
    """The largest bold font up to `size` that fits `room` pixels."""
    f = _bold(size)
    advance = QFontMetricsF(f).horizontalAdvance(text)
    if advance > room and advance > 0:
        f = _bold(max(4.0, size * room / advance))
    return f


def _vertical(text):
    """Chinese runs top to bottom on a banner; other text is turned on its side."""
    return all('㐀' <= ch <= '鿿' for ch in text.replace(" ", ""))


# The props --------------------------------------------------------------------

def paint_headband(p, a: Anchors, clock, still):
    w = a.width * 1.02
    thick = a.width * .16
    half = w / 2
    sag = a.width * .09  # It follows the round of her head.
    p.save()
    p.translate(a.cx, a.forehead)
    band = QPainterPath()
    band.moveTo(-half, sag)
    band.quadTo(0, -sag, half, sag)
    band.lineTo(half - 1, sag + thick)
    band.quadTo(0, -sag + thick * 1.05, -half + 1, sag + thick)
    band.closeSubpath()
    # Tails from a knot at her right temple, fluttering.
    flutter = 0.0 if still else math.sin(clock * 5.2)
    knot = QPointF(half - thick * .3, sag + thick * .55)
    for spread, length in ((-.35, 1.0), (.45, .82)):
        tail = QPainterPath()
        reach = a.width * .34 * length
        end = knot + QPointF(reach, reach * (.25 + spread) + flutter * 3 * length)
        mid = knot + QPointF(reach * .5, reach * spread * .4 - flutter * 4 * length)
        tail.moveTo(knot + QPointF(0, -thick * .22))
        tail.quadTo(mid + QPointF(0, -thick * .25), end)
        tail.quadTo(mid + QPointF(0, thick * .3), knot + QPointF(0, thick * .22))
        tail.closeSubpath()
        p.setPen(_pen())
        p.setBrush(RED_DARK)
        p.drawPath(tail)
    shade = QLinearGradient(0, -sag, 0, sag + thick)
    shade.setColorAt(0, RED.lighter(112))
    shade.setColorAt(1, RED_DARK)
    p.setBrush(shade)
    p.drawPath(band)
    p.setBrush(RED)
    p.drawEllipse(knot, thick * .32, thick * .3)
    text = t("Win!")
    p.setPen(QColor("#FFF6E8"))
    p.setFont(_fit(text, thick * .82, w * .5))
    p.drawText(QRectF(-w * .3, -sag * .15, w * .6, thick), Qt.AlignCenter, text)
    p.restore()


def paint_hat(p, a: Anchors, clock, still, drop=0.0):
    """A mortarboard with a gold tassel and a small red badge, sitting on her crown. `drop` lifts it, 0 to 1."""
    w = a.width
    p.save()
    p.translate(a.cx, a.top + w * .17 - drop * w * 1.4)
    # The cap: a dome over her crown.
    cap = QRectF(-w * .4, -w * .1, w * .8, w * .3)
    shade = QLinearGradient(0, cap.top(), 0, cap.bottom())
    shade.setColorAt(0, CLOTH_TOP)
    shade.setColorAt(1, CLOTH)
    p.setPen(_pen())
    p.setBrush(shade)
    p.drawRoundedRect(cap, w * .12, w * .12)
    # The board, seen from a little above.
    half, depth, lift = w * .58, w * .15, w * .1
    board = QPainterPath()
    board.moveTo(-half, -lift)
    board.lineTo(0, -lift - depth)
    board.lineTo(half, -lift)
    board.lineTo(0, -lift + depth)
    board.closeSubpath()
    edge = QPainterPath()
    edge.moveTo(-half, -lift)
    edge.lineTo(0, -lift + depth)
    edge.lineTo(half, -lift)
    edge.lineTo(half, -lift + w * .045)
    edge.lineTo(0, -lift + depth + w * .045)
    edge.lineTo(-half, -lift + w * .045)
    edge.closeSubpath()
    p.setBrush(CLOTH)
    p.drawPath(edge)
    top = QLinearGradient(-half, -lift - depth, half, -lift + depth)
    top.setColorAt(0, CLOTH_TOP.lighter(118))
    top.setColorAt(1, CLOTH)
    p.setBrush(top)
    p.drawPath(board)
    # The tassel: a cord from the button over the right corner, swinging a little.
    swing = 0.0 if still else math.sin(clock * 2.4) * 2.5
    button = QPointF(0, -lift)
    corner = QPointF(half * .82, -lift + depth * .2)
    hang = corner + QPointF(swing * .4, w * .3)
    cord = QPainterPath(button)
    cord.quadTo(QPointF(half * .5, -lift - depth * .2), corner)
    cord.quadTo(corner + QPointF(swing, w * .14), hang)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(GOLD_DARK, w * .035, Qt.SolidLine, Qt.RoundCap))
    p.drawPath(cord)
    p.setPen(QPen(GOLD, w * .02, Qt.SolidLine, Qt.RoundCap))
    p.drawPath(cord)
    fringe = QPainterPath()
    fringe.moveTo(hang + QPointF(-w * .035, 0))
    fringe.lineTo(hang + QPointF(w * .035, 0))
    fringe.lineTo(hang + QPointF(w * .055 + swing * .2, w * .13))
    fringe.lineTo(hang + QPointF(-w * .055 + swing * .2, w * .13))
    fringe.closeSubpath()
    p.setPen(_pen(LINE * .8))
    p.setBrush(GOLD)
    p.drawPath(fringe)
    p.setBrush(GOLD)
    p.drawEllipse(button, w * .03, w * .022)
    # The badge on the front of the cap.
    text = t("Landed")
    badge = QRectF(-w * .2, -w * .02, w * .4, w * .17)
    p.setPen(_pen(LINE * .8))
    p.setBrush(RED)
    p.drawRoundedRect(badge, w * .05, w * .05)
    p.setPen(QColor("#FFE7A3"))
    p.setFont(_fit(text, badge.height() * .78, badge.width() * .86))
    p.drawText(badge, Qt.AlignCenter, text)
    p.restore()


def paint_banner(p, a: Anchors, clock, still):
    """A small banner on a pole, standing just to her right."""
    height = a.ground - a.hands_y * .62
    x = a.side
    cloth_w = a.width * .26
    top = a.ground - height
    p.save()
    p.setPen(_pen())
    p.setBrush(WOOD)
    p.drawRoundedRect(QRectF(x - 2.2, top - 4, 4.4, height + 4), 2, 2)
    p.drawRoundedRect(QRectF(x - 3, top - 2, cloth_w + 9, 4.4), 2, 2)
    p.setBrush(GOLD)
    p.drawEllipse(QPointF(x, top - 6), 3.6, 3.6)
    sway = 0.0 if still else math.sin(clock * 2.1) * 2.2
    cloth_h = height * .56
    left, right = x + 4, x + 4 + cloth_w
    cloth = QPainterPath(QPointF(left, top + 2))
    cloth.lineTo(right, top + 2)
    cloth.lineTo(right + sway, top + cloth_h)
    cloth.lineTo((left + right) / 2 + sway, top + cloth_h - cloth_w * .3)  # A swallowtail.
    cloth.lineTo(left + sway, top + cloth_h)
    cloth.closeSubpath()
    shade = QLinearGradient(left, 0, right, 0)
    shade.setColorAt(0, RED)
    shade.setColorAt(1, RED_DARK)
    p.setBrush(shade)
    p.drawPath(cloth)
    p.setPen(QPen(GOLD, 1.2))
    p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(left + 3, top + 6), QPointF(left + 3 + sway * .7, top + cloth_h - 8))
    p.drawLine(QPointF(right - 3, top + 6), QPointF(right - 3 + sway * .7, top + cloth_h - 8))
    text = t("Good luck to every candidate")
    p.setPen(QColor("#FFE7A3"))
    room = QRectF(left + 4, top + 8, cloth_w - 8, cloth_h - cloth_w * .3 - 12)
    if _vertical(text):
        chars = [ch for ch in text if ch.strip()]
        size = min(room.width() * .95, room.height() / max(1, len(chars)) * .95)
        p.setFont(_bold(size))
        step = room.height() / max(1, len(chars))
        for index, ch in enumerate(chars):
            shift = sway * (index + .5) / len(chars)
            p.drawText(QRectF(room.left() + shift, room.top() + index * step, room.width(), step), Qt.AlignCenter, ch)
    else:
        p.translate(room.center())
        p.rotate(90)
        p.setFont(_fit(text, room.width() * .8, room.height()))
        p.drawText(QRectF(-room.height() / 2, -room.width() / 2, room.height(), room.width()), Qt.AlignCenter, text)
    p.restore()


def _pompom(p, center, radius, turn):
    """A fluffy pom-pom on a short handle: many thin strands, red with a few gold, round overall."""
    p.save()
    p.translate(center)
    p.rotate(turn)
    p.setPen(_pen(LINE * .8))
    p.setBrush(GOLD_DARK)
    p.drawRoundedRect(QRectF(-radius * .14, radius * .5, radius * .28, radius * .8), 2, 2)  # The handle.
    p.setBrush(RED_DARK)
    p.drawEllipse(QPointF(0, 0), radius * .72, radius * .7)  # The core; strands fringe out past it.
    strands = 30
    edge = QColor(INK)
    edge.setAlpha(150)
    for index in range(strands):
        angle = index * 360 / strands + (index % 3) * 5
        length = radius * (.86 + .14 * ((index * 7) % 5) / 4)
        p.save()
        p.rotate(angle)
        p.setPen(QPen(edge, .6))
        p.setBrush(GOLD if index % 4 == 0 else (RED.lighter(118) if index % 2 else RED))
        strand = QPainterPath(QPointF(-radius * .16, -radius * .15))
        strand.quadTo(QPointF(-radius * .15, -length * .85), QPointF(0, -length))
        strand.quadTo(QPointF(radius * .15, -length * .85), QPointF(radius * .16, -radius * .15))
        strand.closeSubpath()
        p.drawPath(strand)
        p.restore()
    p.setPen(Qt.NoPen)
    glow = QRadialGradient(QPointF(-radius * .25, -radius * .3), radius * .75)
    glow.setColorAt(0, QColor(255, 255, 255, 110))
    glow.setColorAt(1, QColor(255, 255, 255, 0))
    p.setBrush(glow)
    p.drawEllipse(QPointF(0, 0), radius * .8, radius * .8)
    p.restore()


def paint_cheer(p, a: Anchors, clock, still, bouncing):
    radius = a.width * .2
    for side, phase in ((-1, 0.0), (1, math.pi / 2)):
        hop = 0.0 if still or not bouncing else abs(math.sin(clock * 7.5 + phase)) * radius * .55
        x = (a.left + radius * .35) if side < 0 else (a.right - radius * .35)
        turn = 0.0 if still or not bouncing else math.sin(clock * 7.5 + phase) * 12 * side
        _pompom(p, QPointF(x, a.hands_y - hop), radius, turn)


def paint(p, a: Anchors, props, clock=0.0, still=False, bouncing=False, place=None, tilt=0.0, hat_drop=0.0):
    """Paints the props in painting coordinates. `place` maps a point the way her pose bends it."""
    props = set(props)
    if not props:
        return
    place = place or (lambda x, y: QPointF(x, y))
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    if "banner" in props:
        paint_banner(p, a, clock, still)
    if "cheer" in props:
        at = place(a.cx, a.hands_y)
        p.save()
        p.translate(at.x() - a.cx, at.y() - a.hands_y)
        paint_cheer(p, a, clock, still, bouncing)
        p.restore()
    for name, y in (("headband", a.forehead), ("hat", a.top)):
        if name not in props:
            continue
        at = place(a.cx, y)
        p.save()
        p.translate(at)
        p.rotate(tilt)
        p.translate(-a.cx, -y)
        paint_headband(p, a, clock, still) if name == "headband" else paint_hat(p, a, clock, still, hat_drop)
        p.restore()
    p.restore()


def portrait(height, props=(), puppet=None) -> QImage:
    """Roo standing still with these props, on a transparent background, `height` pixels tall."""
    from character import Pose, Puppet
    puppet = puppet or Puppet()
    # Room for the hat above her and the banner and pom-poms at her sides.
    above, side = puppet.height * .1, puppet.width * .32
    total_h = puppet.height + above
    scale = height / total_h
    image = QImage(max(1, round((puppet.width + 2 * side) * scale)), max(1, round(height)), QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(image.width() / 2, image.height())
    puppet.draw(p, puppet.height * scale, Pose(), 1.0, props=props, still=True)
    p.end()
    return image


# Celebrations --------------------------------------------------------------------

class _Burst:
    def __init__(self, center, born, color, count=22, reach=70):
        self.center, self.born, self.color = center, born, QColor(color)
        self.sparks = [(random.uniform(0, math.tau), random.uniform(.55, 1.0) * reach) for _ in range(count)]


class Celebration(QWidget):
    """A see-through window around Roo for a moment: a golden scroll and fireworks, or a quick 加油.

    It never takes focus or the mouse, plays for under 2.5 seconds and closes itself.
    With reduced motion it shows its final picture briefly instead.
    """

    def __init__(self, around: QRect, kind="landed", on_landing=None):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setFocusPolicy(Qt.NoFocus)
        self.kind = kind
        self.on_landing = on_landing
        self.landed = False
        self.still = fun.reduced()
        side = around.height()
        width = round(side * (2.6 if kind == "landed" else 1.6))
        height = round(side * (2.3 if kind == "landed" else 1.35))
        self.setGeometry(QRect(around.center().x() - width // 2, around.bottom() - height, width, height))
        self.roo = QRectF(around.translated(-self.x(), -self.y()))
        self.started = time.monotonic()
        self.duration = CELEBRATION_SECONDS if kind == "landed" else 1.3
        colors = ("#F0C45A", "#E5675E", "#8EC5E8", "#F2A7C3", "#C2E0C9")
        top = self.roo.top()
        self.bursts = [] if kind != "landed" else [
            _Burst(QPointF(self.roo.center().x() + dx * side, top - side * dy), at, colors[index % len(colors)], count=30, reach=side * .38)
            for index, (dx, dy, at) in enumerate(((-.62, .45, .2), (.68, .62, .55), (.05, .95, .9), (-.35, .82, 1.25), (.5, .2, 1.45)))]
        self.timer = QTimer(self)
        self.timer.setInterval(fun.FRAME_MS)
        self.timer.timeout.connect(self.step)
        QTimer.singleShot(round(self.duration * 1000), self, self.close)

    def start(self):
        self.show()
        if self.still:
            self.land()
        else:
            self.timer.start()
            QTimer.singleShot(150, self, lambda: fun.confetti(self, QPointF(self.width() / 2, self.roo.top() + self.roo.height() * .2),
                                                         count=60 if self.kind == "landed" else 24, spread=self.roo.height() * 2.4))
        self.update()
        return self

    @property
    def age(self):
        return self.duration if self.still else time.monotonic() - self.started

    def land(self):
        if not self.landed:
            self.landed = True
            if self.on_landing:
                self.on_landing()

    def step(self):
        if self.kind == "landed" and self.age > self.duration - .6:
            self.land()
        self.update()

    def closeEvent(self, event):
        self.timer.stop()
        self.land()
        super().closeEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        if self.kind == "landed":
            self.paint_fireworks(p)
            self.paint_scroll(p)
        else:
            self.paint_cheer(p)

    def paint_scroll(self, p):
        """A golden scroll unrolling to her left, reading 金榜题名."""
        side = self.roo.height()
        open_share = 1.0 if self.still else fun.ease_out_cubic(min(1.0, self.age / .7))
        width = side * .3
        full = side * .86
        left = max(4.0, self.roo.left() - width * 1.25)
        top = self.roo.top() + side * .08
        length = full * open_share
        paper = QRectF(left, top, width, length)
        p.setPen(_pen(1.4))
        shade = QLinearGradient(paper.left(), 0, paper.right(), 0)
        shade.setColorAt(0, PAPER.darker(104))
        shade.setColorAt(.5, PAPER)
        shade.setColorAt(1, PAPER.darker(108))
        p.setBrush(shade)
        p.drawRect(paper)
        p.setPen(QPen(GOLD_DARK, 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(paper.adjusted(4, 4, -4, -4))
        text = t("Top of the list")
        p.setPen(RED_DARK)
        p.save()
        p.setClipRect(paper)
        room = QRectF(left + 6, top + 10, width - 12, full - 20)
        if _vertical(text):
            chars = [ch for ch in text if ch.strip()]
            step = room.height() / max(1, len(chars))
            p.setFont(_bold(min(room.width() * .9, step * .82)))
            for index, ch in enumerate(chars):
                p.drawText(QRectF(room.left(), room.top() + index * step, room.width(), step), Qt.AlignCenter, ch)
        else:
            p.translate(room.center())
            p.rotate(90)
            p.setFont(_fit(text, room.width() * .7, room.height()))
            p.drawText(QRectF(-room.height() / 2, -room.width() / 2, room.height(), room.width()), Qt.AlignCenter, text)
        p.restore()
        for y in (top, top + length):  # The rods.
            p.setPen(_pen(1.4))
            p.setBrush(RED_DARK)
            p.drawRoundedRect(QRectF(left - 5, y - 4, width + 10, 8), 4, 4)
            p.setBrush(GOLD)
            p.drawEllipse(QPointF(left - 6, y), 4, 4)
            p.drawEllipse(QPointF(left + width + 6, y), 4, 4)

    def paint_fireworks(self, p):
        for burst in self.bursts:
            age = self.duration - .9 if self.still else self.age - burst.born
            if age < 0 or age > 1.3:
                continue
            share = fun.ease_out_cubic(min(1.0, age / .7))
            fade = 1.0 if self.still else max(0.0, 1 - max(0.0, age - .65) / .65)
            color = QColor(burst.color)
            for angle, reach in burst.sparks:
                at = burst.center + QPointF(math.cos(angle) * reach * share, math.sin(angle) * reach * share + 18 * age * age)
                tail = burst.center + QPointF(math.cos(angle) * reach * share * .7, math.sin(angle) * reach * share * .7 + 18 * age * age)
                color.setAlphaF(fade)
                p.setPen(QPen(color, 2.2, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(tail, at)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 250, 230, round(200 * fade)))
                p.drawEllipse(at, 1.6, 1.6)

    def paint_cheer(self, p):
        """A small 加油 that pops up over her head."""
        age = self.duration * .5 if self.still else self.age
        pop = 1.0 if self.still else fun.ease_out_back(min(1.0, age / .3), 2.4)
        fade = 1.0 if self.still else max(0.0, 1 - max(0.0, age - .8) / .5)
        side = self.roo.height()
        center = QPointF(self.roo.center().x(), self.roo.top() + side * .02 - side * .12 * min(1.0, age / .6))
        p.save()
        p.translate(center)
        p.scale(pop, pop)
        p.setOpacity(fade)
        for index in range(10):  # Rays.
            angle = index * math.tau / 10
            p.setPen(QPen(GOLD, 2.4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(math.cos(angle), math.sin(angle)) * side * .17, QPointF(math.cos(angle), math.sin(angle)) * side * .23)
        text = t("You've got this!")
        p.setFont(_fit(text, side * .16, side * .9))
        path = QPainterPath()
        metrics = QFontMetricsF(p.font())
        path.addText(QPointF(-metrics.horizontalAdvance(text) / 2, metrics.ascent() / 2 - metrics.descent() / 2), p.font(), text)
        p.setPen(QPen(QColor("#FFF6E8"), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.setPen(QPen(INK, 1.2))
        p.setBrush(RED)
        p.drawPath(path)
        p.restore()
