"""Version trees: every save of one document, drawn as a branch graph.

The rail lists families found across folders (study_versions does the finding).
Opening one draws its branches in, newest at the top; each card is a version
hanging from the earlier version it most resembles, and carries its own
"compare with parent" and "open" buttons. Selecting two shows what
changed. A version can be marked as the copy sent for review, submitted or
current, and the mark keeps the file's SHA-256, so a later change is noticed.
"""
from __future__ import annotations

import datetime as dt
import html
import math
import threading
import time

from PySide6.QtCore import QEasingCurve, QObject, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPushButton, QScrollArea, QSplitter, QStyle, QStyledItemDelegate, QTextEdit,
    QVBoxLayout, QWidget,
)

import fun
import study_versions as sv
from i18n import t
from study_kit import StudyPage
import theme

CARD_W, CARD_H = 560.0, 98.0  # The widest a card gets; it narrows with the window.
CARD_MIN = 300.0  # Narrower than this, the tree goes compact.
COMPACT_CARD_W = 216.0
BUTTONS_MIN = 360.0  # A card this wide has room for its compare and open buttons.
ROW_H = 134.0
DOT_GAP = 16.0  # From the last lane to the cards.
LANE_GAP = 22.0  # Lanes are thin columns, like a git graph, so every card starts at one left edge.
PAD_X, PAD_TOP, PAD_BOTTOM = 40.0, 28.0, 40.0
RIGHT_ROOM = 24.0
TAG_ROOM = 150.0  # Beside a circled card, for its hand-written tag.
BUTTON_H = 24.0
ROW_RADIUS = 10  # Rail rows, from the list-row spec.
LANE_TOKENS = ("ACCENT", "FUN_SKY", "FUN_PINK", "FUN_VIOLET", "FUN_GOLD")  # Read at paint time, so a theme switch shows at once.


def rgba(color, alpha):
    found = QColor(color)
    return f"rgba({found.red()},{found.green()},{found.blue()},{alpha:.2f})"


REASONS = {
    "same_name": "Same name  \u00b7  {share}% the same text",
    "version_marker": "Same name but the version mark  \u00b7  {share}% the same text",
    "tag": "Same name without the tag  \u00b7  {share}% the same text",
    "digits": "Name differs only in numbers  \u00b7  {share}% the same text",
    "text": "Different name  \u00b7  {share}% the same text",
}


def reason_text(version):
    """Why a version is in its family, in words a person can check."""
    if version.parent is None and not version.why:
        return t("The earliest save in this family")
    kind, similarity = version.why or ("text", version.similarity)
    if kind == "identical":
        return t("Identical copy")
    if kind == "manual":
        return t("You added it to this family")
    if kind in ("same_name", "version_marker") and similarity <= 0:
        return t("Same name in the same folder")
    return t(REASONS.get(kind, REASONS["text"]), share=round(similarity * 100))


def ink_on(fill):
    """Whichever of the text and the page colour reads better on a filled badge."""
    return max((theme.TEXT, theme.BG, theme.CARD), key=lambda ink: theme.contrast(ink, fill))
INTRO_MS = 1600
EDGE_GROW = .24  # Seconds a branch takes to reach its card.
CARD_POP = .3
CIRCLE_SECONDS = .55
MARK_NAMES = {"review": "Review copy", "submitted": "Submitted copy", "current": "Current copy"}
CIRCLED = "review"  # Only the copy sent for review gets the hand-drawn circle.


def mark_display(label):
    """A mark's words: a built-in in the interface language, or what the person typed."""
    return sv.mark_text(label, {key: t(text) for key, text in MARK_NAMES.items()})


def color_dot(color, size=12):
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(size * .2, size * .2, size * .6, size * .6))
    p.end()
    return QIcon(pixmap)


def _font(size, bold=False):
    f = QFont()
    f.setFamilies(theme.FONT_FAMILIES)
    f.setPixelSize(int(size))
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return f


def _date(value):
    try:
        return dt.datetime.fromtimestamp(float(value)).strftime("%Y.%m.%d")
    except (TypeError, ValueError, OSError):
        return ""


def _number(value):
    return f"{int(value):,}"


def _ease(x):
    return fun.ease_out_cubic(max(0.0, min(1.0, x)))


def partial_path(path: QPainterPath, share: float, steps=48) -> QPainterPath:
    """The first share of a path by length, for lines that draw themselves."""
    if share >= 1:
        return path
    result = QPainterPath()
    if share <= 0:
        return result
    length = path.length()
    count = max(2, int(steps * share) + 2)
    for index in range(count):
        at = path.pointAtPercent(path.percentAtLength(length * share * index / (count - 1)))
        result.moveTo(at) if index == 0 else result.lineTo(at)
    return result


def marker_loop(path: QPainterPath, center: QPointF, tilt: float) -> QPainterPath:
    """A wobbly frame with its corners worn round and a slight tilt, like a loop drawn in marker."""
    points = [QPointF(path.elementAt(index).x, path.elementAt(index).y) for index in range(path.elementCount())]
    points = points[::6]  # Fewer, longer strokes round off further.
    for _ in range(4):  # Chaikin corner cutting.
        cut = []
        for index, point in enumerate(points):
            after = points[(index + 1) % len(points)]
            cut.append(point * .75 + after * .25)
            cut.append(point * .25 + after * .75)
        points = cut
    angle = math.radians(tilt)
    cos, sin = math.cos(angle), math.sin(angle)
    result = QPainterPath()
    for index, point in enumerate(points):
        x, y = point.x() - center.x(), point.y() - center.y()
        turned = QPointF(center.x() + x * cos - y * sin, center.y() + x * sin + y * cos)
        result.moveTo(turned) if index == 0 else result.lineTo(turned)
    result.closeSubpath()
    return result


def gap_text(seconds):
    days = int(max(0.0, seconds) // 86400)
    if days < 1:
        return t("same day")
    return t("+{count} days", count=days) if days > 1 else t("+1 day")


def edition_text(version):
    if not version.edition:
        return ""
    kind, number = version.edition
    return t("{year} edition", year=number) if kind == "year" else t("Edition {number}", number=number)


class _Results(QObject):
    ready = Signal(int, object, object)


class TreeCanvas(QWidget):
    """One family, painted: lanes, branches, cards, marks and stamps."""

    picked = Signal(int, bool)  # file id, adds a second selection
    opened = Signal(int)
    dragged = Signal(int)
    menu = Signal(int, object)
    split_asked = Signal(int)  # "Not the same document" on the selected card
    compare_asked = Signal(int)  # "Compare with parent" on a card
    add_asked = Signal()  # the dashed slot under the tree
    dropped = Signal(list)  # local paths dropped on the tree

    def __init__(self, parent=None):
        super().__init__(parent)
        self.family = None
        self.marks = {}
        self.selected = None
        self.second = None
        self.hover = None
        self.clock = 1.0 * INTRO_MS / 1000  # Seconds into the intro; past the end means drawn.
        self.circle_from = {}  # file id -> intro second its circle starts drawing
        self.circle_share = {}  # file id -> share drawn, for a mark made after the intro
        self.final_numbers = {}  # file id -> which "final" this one was, when there were several
        self.press = None
        self.compact = False
        self.card_width = CARD_W
        self.newest_first = True  # The current version on top, where it is seen first.
        self.leaving = {}  # file id -> 0..1, a card split off sliding out
        self.arriving = {}  # file id -> 0..1, a card just added settling in
        self.drop_hover = False
        self.add_hover = False
        self.button_hover = None  # (file id, "open" / "compare" / "split") under the pointer
        self.setAcceptDrops(True)
        self.lift = {}  # file id -> 0..1, how far a card has risen under the pointer
        self.squash = {}  # file id -> scale while pressed
        self._moves = {}
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setMinimumSize(400, 300)
        self._animation = None

    # Layout ---------------------------------------------------------------

    # Cards line up on one left edge after the lanes, as wide as the view allows up to
    # CARD_W. A narrow window gets a compact tree: slimmer cards, the tag above the card.

    @property
    def card_w(self):
        return self.card_width

    @property
    def pad_x(self):
        return PAD_X

    def rail_w(self):
        """From the canvas edge to where every card starts: the lanes and the gap after them."""
        lanes = self.family.lanes if self.family else 1
        return PAD_X + (lanes - 1) * LANE_GAP + DOT_GAP

    def fit(self, available):
        """Picks the card width for the visible width, and the compact tree when even CARD_MIN would not fit."""
        compact, width = False, CARD_W
        if self.family:
            room = available - self.rail_w() - RIGHT_ROOM
            beside = room - (TAG_ROOM - RIGHT_ROOM if self.circled() else 0)
            if beside >= CARD_MIN:
                width = min(CARD_W, beside)
            else:
                compact, width = True, max(COMPACT_CARD_W, min(CARD_W, room))
        width = float(int(width))
        if (compact, width) != (self.compact, self.card_width):
            self.compact, self.card_width = compact, width
            self.update()
        self.setMinimumSize(self.content_size())

    def content_size(self):
        if not self.family:
            return QSize(400, 300)
        height = PAD_TOP + (len(self.family.versions) + 1) * ROW_H - (ROW_H - CARD_H) + PAD_BOTTOM  # One row for the add slot.
        reach = TAG_ROOM if self.circled() and not self.compact else RIGHT_ROOM
        return QSize(int(self.rail_w() + self.card_w + reach), int(height))

    def slot(self, version):
        """Which row from the top a version sits in: newest first, unless newest_first is off."""
        return len(self.family.versions) - 1 - version.row if self.newest_first else version.row

    def display_ids(self):
        return [version.id for version in sorted(self.family.versions, key=self.slot)] if self.family else []

    def newest(self):
        """The version that gets the "Newest" pill: the last one saved, skipping a retired edition or a byte-for-byte
        repeat, since a fresh copy of last year's book is not the current version."""
        if not self.family or not self.family.versions:
            return None
        current = [version for version in self.family.versions if not version.old and version.copy_of is None]
        return (current or self.family.versions)[-1]

    def dot(self, version) -> QPointF:
        return QPointF(PAD_X + version.lane * LANE_GAP, PAD_TOP + self.slot(version) * ROW_H + CARD_H / 2)

    def card(self, version) -> QRectF:
        at = self.dot(version)
        return QRectF(self.rail_w(), at.y() - CARD_H / 2, self.card_w, CARD_H)

    def edge(self, version) -> QPainterPath:
        """From the parent's dot to this one's; a branch bends into its lane right after the parent."""
        parent = self.family.version(version.parent)
        start, end = self.dot(parent), self.dot(version)
        path = QPainterPath(start)
        if abs(start.x() - end.x()) < 1:
            path.lineTo(end)
            return path
        d = 1 if end.y() > start.y() else -1
        bend = start.y() + d * ROW_H / 2
        path.lineTo(start.x(), bend - 16 * d)
        path.cubicTo(QPointF(start.x(), bend + 2 * d), QPointF(end.x(), bend - 2 * d), QPointF(end.x(), bend + 16 * d))
        path.lineTo(end)
        return path

    def gap_rect(self, version):
        """The pill with the days since the parent, on the line in the gap between this card and the next toward its parent."""
        parent = self.family.version(version.parent)
        at, before = self.dot(version), self.dot(parent)
        d = 1 if at.y() > before.y() else -1
        text = gap_text(version.mtime - parent.mtime)
        width = QFontMetrics(_font(12)).horizontalAdvance(text) + 14
        return QRectF(at.x() - width / 2, at.y() - d * ROW_H / 2 - 10, width, 20), text

    def add_rect(self):
        """The dashed slot under the last version: click to add a file, or drop one on it."""
        y = PAD_TOP + len(self.family.versions) * ROW_H + CARD_H / 2
        return QRectF(self.rail_w(), y - 26, self.card_w, 52)

    def card_buttons(self, version, with_split=None):
        """The small buttons along a card's bottom right, rightmost first: open, compare with parent, and on
        the selected card "Not the same document". Narrow cards keep only the last."""
        rect = self.card(version)
        metrics = QFontMetrics(_font(12))
        wanted = []
        if self.card_w >= BUTTONS_MIN:
            wanted.append(("open", t("Open version")))
            if version.parent is not None:
                wanted.append(("compare", t("Compare with parent")))
        if with_split if with_split is not None else (version.id == self.selected and len(self.family.versions) > 1):
            wanted.append(("split", t("Not the same document")))
        found, right = {}, rect.right() - 12
        for key, text in wanted:
            width = metrics.horizontalAdvance(text) + 20
            found[key] = (QRectF(right - width, rect.bottom() - 10 - BUTTON_H, width, BUTTON_H), text)
            right -= width + 6
        return found

    def split_rect(self, version):
        return self.card_buttons(version, with_split=True)["split"][0]

    def button_at(self, point):
        """(file id, which button) under a point, once the tree is drawn."""
        if not self.family or self.clock < self.drawn_by():
            return None
        for version in self.family.versions:
            if not self.card(version).contains(point):
                continue
            for key, (rect, _) in self.card_buttons(version).items():
                if rect.adjusted(-2, -2, 2, 2).contains(point):
                    return version.id, key
        return None

    def leave(self, file_id, done):
        """A card split off slides out of the tree, then done() rebuilds the family."""
        self.leaving[file_id] = 0.0

        def step(x):
            self.leaving[file_id] = x
            self.update()

        fun.tween(self, theme.MOTION_SLOW, step, done, QEasingCurve.InCubic)

    def arrive(self, file_id):
        """A card just added drops into its place with a gold ring."""
        self.arriving[file_id] = 0.0

        def step(x):
            self.arriving[file_id] = x
            self.update()

        fun.tween(self, 650, step, lambda: self.arriving.pop(file_id, None))
        version = self.family.version(file_id) if self.family else None
        if version is not None:
            rect = self.card(version)
            fun.float_text(self, t("Joined the family"), QPointF(rect.center().x(), rect.top() - 6), theme.FUN_GOLD, 17)

    def version_at(self, point):
        if not self.family:
            return None
        for version in self.family.versions:
            if self.card(version).adjusted(-DOT_GAP - 6, -4, 4, 4).contains(point):
                return version
        return None

    # Timing ---------------------------------------------------------------

    def appear_at(self, version):
        """The intro second a version's card lands."""
        count = len(self.family.versions)
        span = min(.8, .16 * count)
        return .05 + (span * version.row / max(1, count - 1) if count > 1 else 0)

    def drawn_by(self):
        if not self.family or not self.family.versions:
            return 0.0
        return self.appear_at(self.family.versions[-1]) + CARD_POP

    def circled(self):
        return [file_id for file_id, record in self.marks.items() if record.get("label") == CIRCLED]

    def set_family(self, family, marks, animate=True):
        self.family = family
        self.marks = marks or {}
        self.selected = self.second = self.hover = None
        self.lift, self.squash = {}, {}
        self.leaving = {}
        viewport = self.parentWidget()
        self.fit(viewport.width() if viewport is not None else self.width())
        finals = [version.id for version in family.versions if version.final] if family else []
        self.final_numbers = {file_id: number for number, file_id in enumerate(finals, 1)} if len(finals) > 1 else {}
        self.circle_share = {}
        self.circle_from = {}
        for file_id in self.circled():
            version = family.version(file_id) if family else None
            if version:
                self.circle_from[file_id] = max(self.appear_at(version) + CARD_POP, self.drawn_by() - .15)
        self.play(animate)

    def play(self, animate=True, start=0.0):
        end = INTRO_MS / 1000
        fun.stop(self._animation)
        self._animation = None
        if not animate or fun.reduced():
            self.clock = end + 10
            self.update()
            return
        self.clock = start

        def step(x):
            self.clock = start + (end - start) * x
            self.update()

        def done():
            self._animation = None
            self.clock = end + 10
            self.update()

        self._animation = fun.tween(self, int((end - start) * 1000), step, done)

    def draw_circle(self, file_id):
        """A new mark: its circle draws itself around the card now, on its own clock."""
        self.circle_from.pop(file_id, None)
        self.circle_share[file_id] = 0.0
        total = CIRCLE_SECONDS + .15

        def step(x):
            self.circle_share[file_id] = x * total / CIRCLE_SECONDS
            self.update()

        fun.tween(self, int(total * 1000), step)

    # Painting -------------------------------------------------------------

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.fillRect(self.rect(), QColor(theme.BG))
        if not self.family:
            return
        for version in self.family.versions:
            if version.parent is not None:
                self.paint_edge(p, version)
        for version in self.family.versions:
            self.paint_dot(p, version)
        for version in self.family.versions:
            self.paint_card(p, version)
        for version in self.family.versions:
            if version.id in self.circled():
                self.paint_circle(p, version)
        if self.clock >= self.drawn_by():
            self.paint_add_slot(p)

    def paint_add_slot(self, p):
        rect = self.add_rect()
        live = self.drop_hover or self.add_hover
        ink = QColor(theme.ACCENT if live else theme.TEXT_3)
        pen = QPen(ink, 1.2, Qt.CustomDashLine)
        pen.setDashPattern([4, 3])
        p.setPen(pen)
        p.setBrush(QColor(theme.CARD) if live else Qt.NoBrush)
        p.drawRoundedRect(rect, theme.RADIUS, theme.RADIUS)
        p.setFont(_font(12))
        text = t("Drop it here: the same document") if self.drop_hover else t("+ Add a file that is the same document")
        p.drawText(rect.adjusted(12, 0, -12, 0), Qt.AlignCenter, QFontMetrics(p.font()).elidedText(text, Qt.ElideRight, int(rect.width() - 24)))

    def lane_color(self, version):
        return QColor(getattr(theme, LANE_TOKENS[version.lane % len(LANE_TOKENS)]))

    def paint_edge(self, p, version):
        land = self.appear_at(version)
        share = _ease((self.clock - (land - EDGE_GROW)) / EDGE_GROW)
        if share <= 0:
            return
        color = self.lane_color(version)
        pen = QPen(color, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        if version.copy_of is not None:
            color = QColor(theme.FUN_GOLD)
            color.setAlphaF(.8)
            pen = QPen(color, 1.6, Qt.CustomDashLine, Qt.RoundCap, Qt.RoundJoin)
            pen.setDashPattern([3, 3])
        gone = self.leaving.get(version.id, 0.0)
        p.setOpacity(1 - gone)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(partial_path(self.edge(version), share))
        p.setOpacity(1.0)
        if share > .6:  # The days since the parent, in a small neutral pill on the line.
            box, text = self.gap_rect(version)
            p.setOpacity(min(1.0, (share - .6) / .4) * (1 - gone))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.RAISED))
            p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
            p.setFont(_font(12))
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(box, Qt.AlignCenter, text)
            p.setOpacity(1.0)

    def paint_dot(self, p, version):
        grow = _ease((self.clock - self.appear_at(version)) / .18)
        if grow <= 0:
            return
        at = self.dot(version)
        color = self.lane_color(version) if version.copy_of is None else QColor(theme.FUN_GOLD)
        reach = self.card(version).left() - 2
        if version.lane < self.family.lanes - 1:  # A dot in an inner lane: a faint tie across the other lanes to its card.
            tie = QColor(color)
            tie.setAlphaF(.45 * min(1.0, grow) * (1 - self.leaving.get(version.id, 0.0)))
            p.setPen(QPen(tie, 1.2))
            p.drawLine(QPointF(at.x() + 7, at.y()), QPointF(reach, at.y()))
        radius = 5.5 * fun.ease_out_back(min(1.0, grow), 2.4) if grow < 1 else 5.5
        p.setPen(QPen(QColor(theme.BG), 3))
        p.setBrush(color)
        p.drawEllipse(at, radius, radius)
        if version.id in (self.selected, self.second):
            p.setPen(QPen(color, 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(at, 9.5, 9.5)

    def paint_card(self, p, version):
        age = (self.clock - self.appear_at(version)) / CARD_POP
        if age <= 0:
            return
        pop = fun.ease_out_back(min(1.0, age), 1.6) if age < 1 else 1.0
        rect = self.card(version)
        lift = self.lift.get(version.id, 0.0)
        gone = self.leaving.get(version.id, 0.0)
        come = self.arriving.get(version.id)
        scale = (.6 + .4 * pop) * self.squash.get(version.id, 1.0)
        if come is not None:
            scale *= 1 + .18 * (1 - fun.ease_out_back(come, 2.0))
        p.save()
        p.translate(rect.left() + 90 * gone, rect.center().y() - 3 * lift)
        p.scale(scale, scale)
        p.translate(-rect.left(), -rect.center().y())
        p.setOpacity(min(1.0, age * 2.5) * (1 - gone) * (min(1.0, come * 3) if come is not None else 1.0))
        if come is not None and come < 1:
            ring = QColor(theme.FUN_GOLD)
            ring.setAlphaF(.7 * (1 - come))
            p.setPen(QPen(ring, 3))
            p.setBrush(Qt.NoBrush)
            grow = 4 + 10 * come
            p.drawRoundedRect(rect.adjusted(-grow, -grow, grow, grow), theme.RADIUS + grow, theme.RADIUS + grow)
        selected = version.id == self.selected
        second = version.id == self.second
        if lift > 0:  # A soft shadow under a lifted card, and a glow in its branch's colour.
            p.setPen(Qt.NoPen)
            for spread, share in ((10, .10), (6, .18), (3, .30)):
                shade = QColor(theme.SHADOW)
                shade.setAlphaF(theme.SHADOW_ALPHA * share * lift)
                p.setBrush(shade)
                p.drawRoundedRect(rect.adjusted(-spread / 2, spread / 3 + 2, spread / 2, spread), theme.RADIUS + spread / 2, theme.RADIUS + spread / 2)
            glow = self.lane_color(version) if version.copy_of is None else QColor(theme.FUN_GOLD)
            glow.setAlphaF((.2 if theme.is_light() else .32) * lift)  # Softer on paper.
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(glow, 3))
            p.drawRoundedRect(rect.adjusted(-1.5, -1.5, 1.5, 1.5), theme.RADIUS + 1.5, theme.RADIUS + 1.5)
        fill = QColor(theme.SELECTED if selected or second else theme.CARD)
        if not (selected or second) and lift > 0:
            hover = QColor(theme.CARD_HOVER)
            fill = QColor.fromRgbF(fill.redF() + (hover.redF() - fill.redF()) * lift, fill.greenF() + (hover.greenF() - fill.greenF()) * lift,
                                   fill.blueF() + (hover.blueF() - fill.blueF()) * lift)
        if self.squash.get(version.id, 1.0) < .99:
            fill = QColor(theme.PRESSED) if not (selected or second) else fill
        p.setPen(QPen(QColor(theme.ACCENT if selected else theme.FUN_SKY), 2) if selected or second else Qt.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(rect, theme.RADIUS, theme.RADIUS)
        base = p.opacity()
        dim = .5 if version.old and not selected else 1.0
        p.setOpacity(base * dim)
        inner = rect.adjusted(14, 10, -14, -10)
        record = self.marks.get(version.id)
        # Pills along the top right, rightmost last: "Newest" (green), then a mark (in its colour) or which final it was (neutral).
        chips = []
        if self.newest() is version and len(self.family.versions) > 1:
            soft = getattr(theme, "ACCENT_SOFT", theme.SELECTED)
            chips.append((t("Newest"), QColor(soft), QColor(theme.ACCENT), QColor(soft) == fill))
        if record:
            ink = QColor(theme.WARNING if record.get("state") in ("changed", "missing") else sv.mark_color(record["label"]))
            chips.append((mark_display(record["label"]), None, ink, True))
        elif version.id in self.final_numbers:
            chips.append((t("Final no. {count}", count=self.final_numbers[version.id]), QColor(theme.RAISED), QColor(theme.TEXT_2), False))
        chip_w = 0.0
        p.setFont(_font(12))
        metrics = QFontMetrics(p.font())
        right = inner.right()
        for text, back, ink, outline in reversed(chips):
            text = metrics.elidedText(text, Qt.ElideRight, 118)
            width = metrics.horizontalAdvance(text) + 16
            chip_rect = QRectF(right - width, inner.top() - 1, width, 20)
            p.setPen(QPen(ink, 1) if outline else Qt.NoPen)
            p.setBrush(back if back is not None else Qt.NoBrush)
            p.drawRoundedRect(chip_rect, 10, 10)
            p.setPen(ink)
            p.drawText(chip_rect, Qt.AlignCenter, text)
            right -= width + 6
            chip_w += width + 6
        if chip_w:
            chip_w += 2
        p.setFont(_font(14))
        p.setPen(QColor(theme.TEXT))
        name_rect = QRectF(inner.left(), inner.top() - 2, inner.width() - chip_w, 20)
        p.drawText(name_rect, Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(p.font()).elidedText(version.name, Qt.ElideMiddle, int(name_rect.width())))
        p.setFont(_font(12))
        p.setPen(QColor(theme.TEXT_3))
        folder = version.folder or t("Top folder")
        room = inner.width() - (96 if version.old else 0)  # The stamp sits over the right side.
        folder_rect = QRectF(inner.left(), inner.top() + 19, room, 18)
        p.drawText(folder_rect, Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(p.font()).elidedText(folder, Qt.ElideMiddle, int(folder_rect.width())))
        facts = [_date(version.mtime)]
        if version.edition and version.copy_of is None:
            facts.append(edition_text(version))
        if version.copy_of is not None:
            facts.append(t("Identical copy"))
        elif version.parent is None:
            facts.append(t("Starting point"))
        elif version.changed is not None:
            facts.append(t("Changed {count} characters", count=_number(version.changed)))
        line = "  ·  ".join(fact for fact in facts if fact)
        warn = record and record.get("state") in ("changed", "missing")
        p.setPen(QColor(theme.WARNING if warn else theme.TEXT_2))
        if warn:
            line = t("Changed since marked") if record["state"] == "changed" else t("Missing since marked")
        facts_rect = QRectF(inner.left(), inner.top() + 37, room, 18)
        p.drawText(facts_rect, Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(p.font()).elidedText(line, Qt.ElideRight, int(facts_rect.width())))
        # Why it is here, so a person can judge; beside it the card's own buttons.
        buttons = self.card_buttons(version) if self.clock >= self.drawn_by() else {}
        why_room = inner.width()
        if buttons:
            why_room = min(why_room, min(rect.left() for rect, _ in buttons.values()) - 8 - inner.left())
        p.setFont(_font(12))
        manual = version.why and version.why[0] == "manual"
        p.setPen(QColor(theme.ACCENT if manual else theme.TEXT_3))
        why_rect = QRectF(inner.left(), inner.top() + 56, why_room, 18)
        p.drawText(why_rect, Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(p.font()).elidedText(reason_text(version), Qt.ElideRight, int(why_rect.width())))
        p.setOpacity(base)  # Buttons stay readable on a retired card.
        for key, (button, text) in buttons.items():
            hover = self.button_hover == (version.id, key)
            danger = key == "split" and hover
            p.setPen(QPen(QColor(theme.FUN_RED if danger else theme.HAIRLINE_STRONG), 1))
            p.setBrush(QColor(theme.RAISED if hover and not danger else theme.CARD))
            p.drawRoundedRect(button, theme.RADIUS_SMALL, theme.RADIUS_SMALL)
            p.setPen(QColor(theme.FUN_RED if danger else theme.TEXT))
            p.drawText(button, Qt.AlignCenter, text)
        p.restore()
        stamp_age = (self.clock - self.appear_at(version) - .18) / .38
        if version.old and stamp_age > 0:
            x = min(1.0, stamp_age)
            scale = 1.9 - .9 * fun.ease_out_back(x, 2.0)
            fun.draw_stamp(p, QPointF(rect.right() - 62, rect.top() + 46), t("Retired"), theme.TEXT_3, 15, -14, min(1.0, x * 2.5) * .95, scale)
        if version.copies > 1 and version.copy_of is None and age > .4:
            self.paint_badge(p, rect, t("You saved this {count} times", count=version.copies), min(1.0, (age - .4) * 2))

    def paint_badge(self, p, rect, text, share):
        p.save()
        p.setFont(_font(11, bold=True))
        width = QFontMetrics(p.font()).horizontalAdvance(text) + 18
        center = QPointF(rect.right() - width / 2 + 10, rect.top() - 2)
        p.translate(center)
        p.rotate(5)
        scale = fun.ease_out_back(share, 2.6) if share < 1 else 1.0
        p.scale(scale, scale)
        box = QRectF(-width / 2, -10, width, 20)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.FUN_GOLD))
        p.drawRoundedRect(box, 10, 10)
        p.setPen(QColor(ink_on(theme.FUN_GOLD)))
        p.drawText(box, Qt.AlignCenter, text)
        p.restore()

    def circle_path(self, version, seed, grow=0.0):
        rect = self.card(version).adjusted(-10 - grow, -9 - grow, 10 + grow, 9 + grow)
        return marker_loop(fun.wobble_path(rect, seed, 2.8), rect.center(), -1.2 + seed % 1.5)

    def paint_circle(self, p, version):
        if version.id in self.circle_share:
            share = self.circle_share[version.id]
        else:
            share = (self.clock - self.circle_from.get(version.id, 0.0)) / CIRCLE_SECONDS
        if share <= 0:
            return
        record = self.marks.get(version.id, {})
        warn = record.get("state") in ("changed", "missing")
        ink = QColor(theme.WARNING if warn else theme.FUN_RED)
        seed = version.id * .37
        loop = self.circle_path(version, seed)
        # Drawn like a marker: once round, then a little past the start on a second, looser pass.
        first = _ease(share / .85)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(ink, 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(partial_path(loop, first, 96))
        if share > .8:
            overshoot = self.circle_path(version, seed + 1.3, 2.5)
            faded = QColor(ink)
            faded.setAlphaF(.75)
            p.setPen(QPen(faded, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(partial_path(overshoot, min(.14, (share - .8) * .7), 24))
        if share > .7:
            tag_share = min(1.0, (share - .7) / .3)
            rect = self.card(version)
            p.save()
            p.setFont(_font(15, bold=True))
            text = t("Changed after marking") if warn else t("The real final")
            width = QFontMetrics(p.font()).horizontalAdvance(text)
            if self.compact:  # Above the card's right corner, inside the narrow view.
                p.translate(rect.right() - width + 6, rect.top() - 22)
                p.rotate(-4)
            else:
                p.translate(rect.right() + 18, rect.top() - 4)
                p.rotate(-8)
            scale = fun.ease_out_back(tag_share, 2.2) if tag_share < 1 else 1.0
            p.scale(scale, scale)
            shadow = QColor(theme.SHADOW)
            shadow.setAlphaF(.12 if theme.is_light() else .6)  # Ink on paper barely casts one.
            p.setPen(shadow)
            p.drawText(QRectF(1.5, -9, width + 4, 24), Qt.AlignLeft | Qt.AlignVCenter, text)
            p.setPen(ink)
            p.drawText(QRectF(0, -10.5, width + 4, 24), Qt.AlignLeft | Qt.AlignVCenter, text)
            if not self.compact:
                arrow = QPainterPath(QPointF(-4, 6))
                arrow.quadTo(QPointF(-12, 16), QPointF(-22, 14))
                p.setPen(QPen(ink, 1.8, Qt.SolidLine, Qt.RoundCap))
                p.drawPath(arrow)
                p.drawLine(QPointF(-22, 14), QPointF(-16, 9))
                p.drawLine(QPointF(-22, 14), QPointF(-15, 18))
            p.restore()

    # Feedback -------------------------------------------------------------

    def _move(self, store, file_id, target, ms, curve=QEasingCurve.OutCubic):
        """Eases one card's lift or squash toward a value; reduced motion jumps there."""
        key = (id(store), file_id)
        running = self._moves.pop(key, None)
        fun.stop(running)
        start = store.get(file_id, 1.0 if store is self.squash else 0.0)

        def step(x):
            store[file_id] = start + (target - start) * x
            self.update()

        self._moves[key] = fun.tween(self, ms, step, lambda: self._moves.pop(key, None), curve)

    def set_hover(self, file_id):
        if file_id == self.hover:
            return
        if self.hover is not None:
            self._move(self.lift, self.hover, 0.0, 180)
        self.hover = file_id
        if file_id is not None:
            self._move(self.lift, file_id, 1.0, 140)

    # Input ----------------------------------------------------------------

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.family:
            hit = self.button_at(event.position())
            if hit:
                file_id, key = hit
                {"split": self.split_asked, "compare": self.compare_asked, "open": self.opened}[key].emit(file_id)
                return
            if self.clock >= self.drawn_by() and self.add_rect().contains(event.position()):
                self.add_asked.emit()
                return
        version = self.version_at(event.position())
        if event.button() == Qt.LeftButton and version:
            self.press = (event.position(), version.id)
            self._move(self.squash, version.id, .97, 70, QEasingCurve.OutQuad)
            self.picked.emit(version.id, bool(event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier | Qt.MetaModifier)))
        elif event.button() == Qt.RightButton and version:
            self.picked.emit(version.id, False)
            self.menu.emit(version.id, event.globalPosition().toPoint())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.press and event.buttons() & Qt.LeftButton:
            if (event.position() - self.press[0]).manhattanLength() >= QApplication.startDragDistance():
                file_id = self.press[1]
                self.press = None
                self.dragged.emit(file_id)
            return
        point = event.position()
        button = self.button_at(point)
        add_hover = bool(self.family) and self.add_rect().contains(point)
        if (button, add_hover) != (self.button_hover, self.add_hover):
            self.button_hover, self.add_hover = button, add_hover
            self.update()
        version = self.version_at(point)
        hover = version.id if version else None
        self.setCursor(Qt.PointingHandCursor if version or add_hover else Qt.ArrowCursor)
        if hover != self.hover:
            self.set_hover(hover)
            self.setToolTip(f"{version.name}\n{version.path}\n{reason_text(version)}" if version else "")

    def mouseReleaseEvent(self, event):
        self.press = None
        for file_id, scale in list(self.squash.items()):
            if scale != 1.0:
                self._move(self.squash, file_id, 1.0, 220, QEasingCurve.OutBack)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.button_at(event.position()):  # A quick second click on a card button is not a double-click on the card.
            return
        version = self.version_at(event.position())
        if version:
            self.opened.emit(version.id)

    def leaveEvent(self, event):
        self.set_hover(None)
        if self.button_hover or self.add_hover:
            self.button_hover, self.add_hover = None, False
            self.update()

    @staticmethod
    def local_paths(mime):
        return [url.toLocalFile() for url in mime.urls() if url.isLocalFile()] if mime.hasUrls() else []

    def dragEnterEvent(self, event):
        if self.family and self.local_paths(event.mimeData()):
            event.acceptProposedAction()
            self.drop_hover = True
            self.update()

    def dragMoveEvent(self, event):
        if self.drop_hover:
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.drop_hover = False
        self.update()

    def dropEvent(self, event):
        paths = self.local_paths(event.mimeData())
        self.drop_hover = False
        self.update()
        if paths:
            event.acceptProposedAction()
            self.dropped.emit(paths)

    def keyPressEvent(self, event):
        if not self.family:
            return super().keyPressEvent(event)
        ids = self.display_ids()  # Down goes down the screen, to older versions.
        if event.key() in (Qt.Key_Down, Qt.Key_Up):
            index = ids.index(self.selected) if self.selected in ids else -1
            index = min(len(ids) - 1, index + 1) if event.key() == Qt.Key_Down else max(0, index - 1)
            self.picked.emit(ids[index], False)
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.selected:
            self.opened.emit(self.selected)
        else:
            super().keyPressEvent(event)


class FamilyDelegate(QStyledItemDelegate):
    """A family in the rail: its name, how many versions in how many folders, and a count.

    Rows fade in one after another when the list fills. A list row: at least 44 high,
    radius 10, CARD_HOVER under the pointer and SELECTED when chosen, no bar.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.reveal = fun.Reveal(lambda: parent.viewport().update(), parent=self)

    def sizeHint(self, option, index):
        return QSize(220, 60)

    def paint(self, p, option, index):
        family = index.data(Qt.UserRole)
        if family is None:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        shown = self.reveal.alpha(index.row(), family.key)
        p.setOpacity(shown)
        p.translate(0, 6 * (1 - shown))
        rect = QRectF(option.rect).adjusted(0, 2, 0, -2)
        selected = bool(option.state & QStyle.State_Selected)
        if selected or option.state & QStyle.State_MouseOver:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SELECTED if selected else theme.CARD_HOVER))
            p.drawRoundedRect(rect, ROW_RADIUS, ROW_RADIUS)
        inner = rect.adjusted(theme.SPACE + 4, theme.SPACE, -theme.SPACE - 4, -theme.SPACE)
        count = str(len(family.versions))
        p.setFont(_font(12))
        count_w = QFontMetrics(p.font()).horizontalAdvance(count) + 4
        badge = QRectF(inner.right() - count_w, inner.top(), count_w, 20)
        p.setPen(QColor(theme.TEXT if selected else theme.TEXT_3))
        p.drawText(badge, Qt.AlignRight | Qt.AlignVCenter, count)
        p.setFont(_font(theme.FONT_BODY, bold=selected))
        p.setPen(QColor(theme.TEXT))
        title_rect = QRectF(inner.left(), inner.top(), inner.width() - count_w - 8, 20)
        p.drawText(title_rect, Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(p.font()).elidedText(family.title, Qt.ElideRight, int(title_rect.width())))
        p.setFont(_font(12))
        notes = [t("{folders} folders", folders=family.folders) if family.folders > 1 else t("One folder")]
        if family.copies:
            notes.append(t("{count} identical", count=family.copies))
        if any(version.old for version in family.versions):
            notes.append(t("Has an old edition"))
        p.setPen(QColor(theme.TEXT_2 if selected else theme.TEXT_3))  # TEXT_3 is too faint on the pill in light.
        meta = QRectF(inner.left(), inner.top() + 22, inner.width(), 18)
        p.drawText(meta, Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(p.font()).elidedText("  ·  ".join(notes), Qt.ElideRight, int(meta.width())))
        p.restore()


class DiffPanel(QFrame):
    """Two versions side by side in time: paragraphs removed in red, added in green."""

    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("versionsDiff")
        column = QVBoxLayout(self)
        column.setContentsMargins(theme.SPACE * 3, theme.SPACE * 2, theme.SPACE * 3, theme.SPACE * 2)
        column.setSpacing(theme.SPACE)
        row = QHBoxLayout()
        self.heading = QLabel()
        self.heading.setTextFormat(Qt.PlainText)
        self.heading.setObjectName("detailTitle")
        self.heading.setMinimumWidth(10)
        row.addWidget(self.heading, 1)
        close = QPushButton(t("Close comparison"))
        close.setObjectName("quiet")
        close.setCursor(Qt.PointingHandCursor)
        close.clicked.connect(self.closed.emit)
        row.addWidget(close)
        column.addLayout(row)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setObjectName("caption")
        column.addWidget(self.summary)
        self.text = QTextEdit()
        self.text.setReadOnly(True)
        self.text.setFrameShape(QFrame.NoFrame)
        column.addWidget(self.text, 1)
        self.result = None
        self.apply_theme()

    def apply_theme(self):
        """Stylesheets and the rendered comparison hold colours, so they are redone on a switch."""
        self.setStyleSheet(f"QFrame#versionsDiff {{ border-top:1px solid {theme.HAIRLINE}; background:{theme.BG}; }}")
        if self.result is not None:
            self.text.setHtml(self.render(self.result))

    def show_diff(self, old, new, old_text, new_text):
        self.result = sv.diff(old_text, new_text)
        summary = self.result["summary"]
        self.heading.setText(t("{old} to {new}", old=old.name, new=new.name))
        self.summary.setText(t("{added} paragraphs added  ·  {removed} removed  ·  {chars} characters changed",
                               added=summary["added"], removed=summary["removed"], chars=_number(summary["chars"])))
        self.text.setHtml(self.render(self.result))

    @staticmethod
    def render(result):
        if not result["entries"]:
            return f'<p style="color:{theme.TEXT_3}">{html.escape(t("No text to compare"))}</p>'
        # Green and red from the palette: pale washes on paper, glowing ones on dark.
        light = theme.is_light()
        colors = {"added": (rgba(theme.ACCENT, .14 if light else .16), rgba(theme.ACCENT, .30 if light else .38), theme.ACCENT, "+"),
                  "removed": (rgba(theme.FUN_RED, .08 if light else .13), rgba(theme.FUN_RED, .22 if light else .40), theme.FUN_RED, "\u2212")}
        parts, waiting = [], 0

        def flush():
            if waiting:
                parts.append(f'<p style="color:{theme.TEXT_3}; margin:6px 0 6px 18px; font-size:12px">'
                             f'{html.escape(t("{count} paragraphs unchanged", count=waiting))}</p>')

        for entry in result["entries"]:
            if entry["kind"] == "same":
                waiting += 1
                continue
            flush()
            waiting = 0
            soft, strong, ink, sign = colors[entry["kind"]]
            if entry.get("segments"):
                body = "".join(f'<span style="background:{strong}; color:{theme.TEXT}">{html.escape(text)}</span>' if changed else html.escape(text)
                               for text, changed in entry["segments"])
            else:
                body = html.escape(entry["text"])
            parts.append(f'<table width="100%" cellspacing="0" cellpadding="6" style="margin:2px 0; background:{soft}">'
                         f'<tr><td width="18" style="color:{ink}">{sign}</td><td style="color:{theme.TEXT_2}">{body}</td></tr></table>')
        flush()
        return "".join(parts)


class AddDialog(QDialog):
    """Finds a document by name or words, to say it belongs to this family."""

    def __init__(self, core, members, title, parent=None):
        super().__init__(parent)
        self.core, self.members, self.chosen = core, members, None
        self.setWindowTitle(t("Same document as {family}", family=title))
        self.setMinimumSize(460, 380)
        column = QVBoxLayout(self)
        column.setContentsMargins(theme.SPACE * 2, theme.SPACE * 2, theme.SPACE * 2, theme.SPACE * 2)
        column.setSpacing(theme.SPACE)
        hint = QLabel(t("Search for the file that is another version of this document. It joins this family, whatever its name."))
        hint.setTextFormat(Qt.PlainText)
        hint.setWordWrap(True)
        hint.setObjectName("caption")
        column.addWidget(hint)
        self.query = QLineEdit()
        self.query.setPlaceholderText(t("Name or words in it"))
        self.query.textChanged.connect(self.search)
        column.addWidget(self.query)
        self.results = QListWidget()
        self.results.itemDoubleClicked.connect(lambda item: self.pick(item))
        column.addWidget(self.results, 1)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton(t("Cancel"))
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.add = QPushButton(t("Same document"))
        self.add.setObjectName("primary")
        self.add.clicked.connect(lambda: self.pick(self.results.currentItem()))
        row.addWidget(self.add)
        column.addLayout(row)
        self.search("")

    def search(self, text):
        self.results.clear()
        page = self.core.search_page(text.strip(), limit=60, relevance=bool(text.strip()))
        for found in page["rows"]:
            if found["id"] in self.members or str(found["ext"]).lower() not in sv.VERSIONED_EXTS:
                continue
            item = QListWidgetItem(f"{found['name']}    {sv._folder(found['relative_path']) or t('Top folder')}")
            item.setData(Qt.UserRole, found["id"])
            self.results.addItem(item)
        if self.results.count():
            self.results.setCurrentRow(0)

    def pick(self, item):
        if item is not None:
            self.chosen = item.data(Qt.UserRole)
            self.accept()


class Page(StudyPage):
    key = "versions"
    title = "Version trees"
    glyph = "branch"

    def __init__(self, host, parent=None):
        super().__init__(host, parent)
        self.found = []
        self.shown = []
        self.marks = {}
        self.family = None
        self.keep_ids = None  # After a correction: reopen the family holding these files, quietly.
        self.arriving = None  # A file just added, to settle in when the families come back.
        self.order = "versions"
        self.generation = 0
        self.loading = False
        self.results = _Results(self)
        self.results.ready.connect(self.loaded)
        try:
            sv.ensure_schema(host.core)
        except Exception:  # A read-only archive still shows its families.
            pass
        self.build()

    # Building -------------------------------------------------------------

    def build(self):
        shell = QHBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        rail = QFrame()
        rail.setObjectName("versionsRail")
        rail.setFixedWidth(256)
        self.rail = rail
        column = QVBoxLayout(rail)
        column.setContentsMargins(0, 0, theme.SPACE * 2, theme.SPACE)
        column.setSpacing(theme.SPACE)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(t("Filter families"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self.apply_filter)
        column.addWidget(self.filter)
        switch = QFrame()
        switch.setObjectName("viewSwitch")
        switch_row = QHBoxLayout(switch)
        switch_row.setContentsMargins(2, 2, 2, 2)
        switch_row.setSpacing(2)
        self.sort_buttons = {}
        for order, text in (("versions", t("Most versions")), ("recent", t("Latest saved"))):
            choice = QPushButton(text)
            choice.setObjectName("view")
            choice.setCheckable(True)
            choice.setChecked(order == self.order)
            choice.setCursor(Qt.PointingHandCursor)
            choice.clicked.connect(lambda checked=False, order=order: self.set_order(order))
            switch_row.addWidget(choice, 1)
            self.sort_buttons[order] = choice
        column.addWidget(switch)
        self.list = QListWidget()
        self.list.setObjectName("versionsList")
        self.list.setStyleSheet("QListWidget#versionsList { background:transparent; border:none; outline:none; }")
        self.delegate = FamilyDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        self.list.setSpacing(0)
        self.list.setCursor(Qt.PointingHandCursor)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self.pick_family)
        column.addWidget(self.list, 1)
        shell.addWidget(rail)

        main = QWidget()
        body = QVBoxLayout(main)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        header = QVBoxLayout()
        header.setContentsMargins(theme.SPACE * 3, 0, 0, 0)
        header.setSpacing(theme.SPACE // 2)
        titles = header
        self.heading = QLabel()
        self.heading.setTextFormat(Qt.PlainText)
        self.heading.setObjectName("detailTitle")
        self.heading.setMinimumWidth(10)
        titles.addWidget(self.heading)
        facts = QHBoxLayout()
        facts.setSpacing(theme.SPACE * 2)
        self.meta = QLabel()
        self.meta.setTextFormat(Qt.PlainText)
        self.meta.setObjectName("caption")
        facts.addWidget(self.meta)
        self.finals = QLabel()
        self.finals.setTextFormat(Qt.PlainText)
        facts.addWidget(self.finals)
        self.warning = QLabel()
        self.warning.setTextFormat(Qt.PlainText)
        self.warning.setObjectName("warning")
        facts.addWidget(self.warning)
        facts.addStretch()
        titles.addLayout(facts)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, theme.SPACE, 0, 0)
        actions.setSpacing(theme.SPACE)
        # The page's one solid button; marking is secondary and the export quiet.
        self.compare_button = self.action(t("Compare with parent"), lambda: self.compare_with_parent(), "primary")
        self.mark_button = self.action(t("Mark as"), self.show_mark_menu)
        self.export_button = self.action(t("Export timeline"), self.export_timeline, "quiet")
        for widget in (self.compare_button, self.mark_button, self.export_button):
            actions.addWidget(widget)
        actions.addStretch()
        header.addLayout(actions)
        body.addLayout(header)
        body.addSpacing(theme.SPACE)

        self.split = QSplitter(Qt.Vertical)
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.canvas = TreeCanvas()
        self.canvas.picked.connect(self.pick_version)
        self.canvas.opened.connect(self.host.open_file)
        self.canvas.dragged.connect(self.host.drag_file)
        self.canvas.menu.connect(self.host.show_file_menu)
        self.canvas.split_asked.connect(self.split_version)
        self.canvas.compare_asked.connect(self.compare_with_parent)
        self.canvas.add_asked.connect(self.ask_add)
        self.canvas.dropped.connect(self.join_paths)
        self.scroll.setWidget(self.canvas)
        self.scroll.viewport().installEventFilter(self)
        self.split.addWidget(self.scroll)
        self.diff = DiffPanel()
        self.diff.closed.connect(self.close_diff)
        self.diff.hide()
        self.split.addWidget(self.diff)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        body.addWidget(self.split, 1)
        self.empty = QLabel()
        self.empty.setTextFormat(Qt.PlainText)
        self.empty.setObjectName("hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        body.addWidget(self.empty, 1)
        self.empty.hide()
        shell.addWidget(main, 1)
        self.update_actions()
        self.apply_theme()

    def action(self, text, callback, kind=None):
        widget = QPushButton(text)
        if kind:
            widget.setObjectName(kind)
        widget.setCursor(Qt.PointingHandCursor)
        widget.setFocusPolicy(Qt.TabFocus)
        widget.clicked.connect(callback)
        return widget

    # Data -----------------------------------------------------------------

    def refresh(self):
        """Families come from a worker; the cache makes a revisit instant."""
        self.generation += 1
        generation = self.generation
        self.loading = True
        if not self.found:
            self.show_empty(t("Lining up versions…"))
        core = self.host.core

        def work():
            try:
                found = sv.families(core)
                states = sv.mark_states(core)
            except Exception as error:  # Shown as an empty page rather than a crash.
                found, states = [], {"error": str(error)}
            self.results.ready.emit(generation, found, states)

        threading.Thread(target=work, name="study-versions", daemon=True).start()

    def loaded(self, generation, found, states):
        if generation != self.generation:
            return
        self.loading = False
        same = [family.ids for family in found] == [family.ids for family in self.found]
        self.found = found
        self.marks = {key: value for key, value in states.items() if key != "error"}
        keep = self.family.key if self.family else None
        if self.keep_ids:
            holding = max(found, key=lambda family: len(set(family.ids) & self.keep_ids), default=None)
            keep = holding.key if holding and set(holding.ids) & self.keep_ids else keep
            self.keep_ids = None
            self.fill_list(keep, animate=False, quiet=True)
        else:
            self.fill_list(keep, animate=not same)
        if self.arriving is not None and self.family and self.family.version(self.arriving):
            self.pick_version(self.arriving, False)
            self.canvas.arrive(self.arriving)
        self.arriving = None
        self.host.set_page_caption(self.caption())
        changed = [record for record in self.marks.values() if record.get("state") == "changed"]
        if changed:
            self.host.show_status(t("A marked version was changed after it was marked."), 6)

    def wait_loaded(self, seconds=10.0):
        """Spins the event loop until the families arrive. For tests and scripted screenshots."""
        deadline = time.monotonic() + seconds
        while self.loading and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(.01)
        QApplication.processEvents()
        return not self.loading

    def show_family(self, title, animate=True):
        """Opens the first family with this title, as if it was clicked in the rail."""
        for row, family in enumerate(self.shown):
            if family.title == title:
                self.list.blockSignals(True)
                self.list.setCurrentRow(row)
                self.list.blockSignals(False)
                self.open_family(family, animate)
                return family
        return None

    def version_named(self, name):
        return next((version for version in self.family.versions if version.name == name), None) if self.family else None

    def caption(self):
        if not self.found:
            return ""
        return t("{count} families  ·  {files} versions", count=len(self.found), files=sum(len(family.versions) for family in self.found))

    def set_order(self, order):
        self.order = order
        for key, choice in self.sort_buttons.items():
            choice.setChecked(key == order)
        self.fill_list(self.family.key if self.family else None, animate=False)

    def apply_filter(self, *args):
        self.fill_list(self.family.key if self.family else None, animate=False)

    def fill_list(self, keep=None, animate=True, quiet=False):
        before = {family.key for family in self.shown}
        self.shown = sv.filter_families(sv.sort_families(self.found, self.order), self.filter.text())
        self.list.blockSignals(True)
        self.list.clear()
        for family in self.shown:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, family)
            item.setToolTip(family.title)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.delegate.reveal.start(known=before)  # Only rows that were not there before fade in.
        if not self.found:
            self.show_empty(t("No versions to line up yet. When one document is saved under several names, in any folders, its versions line up here.")
                            if not self.loading else t("Lining up versions…"))
            return
        if not self.shown:
            self.family = None
            self.show_empty(t("No family matches this filter."))
            return
        index = next((number for number, family in enumerate(self.shown) if family.key == keep), 0)
        keep_open = self.family is not None and (self.shown[index].key == self.family.key or quiet) and not animate
        self.list.blockSignals(True)
        self.list.setCurrentRow(index)
        self.list.blockSignals(False)
        if keep_open:
            self.family = self.shown[index]
            selected, second = self.canvas.selected, self.canvas.second
            self.canvas.set_family(self.family, self.family_marks(), animate=False)
            self.canvas.selected = selected if self.family.version(selected) else None
            self.canvas.second = second if self.family.version(second) else None
            self.show_family_facts()
        else:
            self.open_family(self.shown[index], animate)

    def pick_family(self, row):
        if 0 <= row < len(self.shown):
            self.open_family(self.shown[row], True)

    def family_marks(self):
        if not self.family:
            return {}
        return {file_id: record for file_id, record in self.marks.items() if self.family.version(file_id)}

    def open_family(self, family, animate=True):
        self.family = family
        self.empty.hide()
        self.split.show()
        self.close_diff()
        self.canvas.set_family(family, self.family_marks(), animate)
        self.scroll.verticalScrollBar().setValue(0)
        self.show_family_facts()

    def show_family_facts(self):
        family = self.family
        self.heading.setText(family.title)
        folders = family.folders
        self.meta.setText(t("{count} versions in {folders} folders", count=len(family.versions), folders=folders) if folders > 1
                          else t("{count} versions in one folder", count=len(family.versions)))
        self.finals.setText(t("Final-draft evolutions: {count}", count=family.finals) if family.finals else "")
        self.finals.setVisible(bool(family.finals))
        changed = [record for record in self.family_marks().values() if record.get("state") in ("changed", "missing")]
        self.warning.setText(t("A marked version changed after it was marked") if changed else "")
        self.warning.setVisible(bool(changed))
        self.update_actions()

    def show_empty(self, text):
        self.family = None
        self.empty.setText(text)
        self.empty.show()
        self.split.hide()
        self.heading.setText("")
        self.meta.setText("")
        self.finals.hide()
        self.warning.hide()
        self.update_actions()

    def compare_target(self):
        """The version the header's compare button means: the selected one, else the newest."""
        if not self.family:
            return None
        return self.family.version(self.canvas.selected) if self.canvas.selected else self.canvas.newest()

    def update_actions(self):
        version = self.family.version(self.canvas.selected) if self.family and self.canvas.selected else None
        self.mark_button.setEnabled(version is not None)
        target = self.compare_target()
        self.compare_button.setEnabled(bool(target and target.parent is not None))
        self.compare_button.setToolTip(t("Compare {name} with the version before it", name=target.name) if target and target.parent is not None else "")
        self.export_button.setEnabled(self.family is not None)

    # Versions -------------------------------------------------------------

    def pick_version(self, file_id, add):
        if not self.family:
            return
        version = self.family.version(file_id)
        if version is None:
            return
        if add and self.canvas.selected and self.canvas.selected != file_id:
            self.canvas.second = file_id
            self.canvas.update()
            self.show_diff()
            return
        repeat = self.canvas.selected == file_id
        self.canvas.selected, self.canvas.second = file_id, None
        self.canvas.update()
        self.diff.hide()
        self.update_actions()
        self.host.select_file(file_id)
        if not repeat:
            self.celebrate(version)

    # Corrections -----------------------------------------------------------

    def split_version(self, file_id):
        """Not the same document: the card slides out, and the file is kept out of families from now on."""
        if not self.family or not self.family.version(file_id):
            return
        version = self.family.version(file_id)
        sv.split(self.host.core, file_id)
        self.keep_ids = set(self.family.ids) - {file_id}
        self.close_diff()
        self.canvas.leave(file_id, self.refresh)
        self.toast(t("{name} is now on its own. It will not be grouped again.", name=version.name), 4)

    def join_file(self, file_id):
        """Same document as this family: the file joins this family and settles into the tree."""
        if not self.family:
            return False
        if self.family.version(file_id):
            self.toast(t("Already in this family"), 2.6, check=False)
            return False
        row = self.host.core.get_file(file_id)
        if not row or row["ext"].lower() not in sv.VERSIONED_EXTS:
            self.toast(t("Only documents can join a version family."), 3, check=False)
            return False
        sv.join(self.host.core, file_id, self.family.versions[0].id)
        self.keep_ids = set(self.family.ids) | {file_id}
        self.arriving = file_id
        self.refresh()
        self.toast(t("{name} joined {family}.", name=row["name"], family=self.family.title), 3)
        return True

    def join_paths(self, paths):
        known = [file_id for file_id in (sv.file_id_for_path(self.host.core, path) for path in paths) if file_id]
        if not known:
            self.toast(t("That file is not in the archive yet."), 3, check=False)
            return
        for file_id in known[:1]:  # One at a time, so each arrival is seen.
            self.join_file(file_id)

    def ask_add(self):
        if not self.family:
            return None
        dialog = AddDialog(self.host.core, set(self.family.ids), self.family.title, self)
        if dialog.exec() and dialog.chosen:
            return self.join_file(dialog.chosen)
        return None

    def celebrate(self, version):
        rect = self.canvas.card(version)
        at = QPointF(rect.center().x(), rect.top() - 6)
        if version.copy_of is not None:
            fun.float_text(self.canvas, t("Identical, byte for byte"), at, theme.FUN_GOLD, 16)
        elif version.changed:
            fun.float_text(self.canvas, t("Changed {count} characters again", count=_number(version.changed)), at, theme.FUN_GOLD, 18)

    def select_versions(self, first, second=None):
        """Selects one version, or two to compare. For tests and scripted screenshots too."""
        self.pick_version(first, False)
        if second is not None:
            self.pick_version(second, True)

    def compare_with_parent(self, file_id=None):
        """One version against the one before it: a card's own button, or the header's for the selected or newest."""
        version = self.compare_target() if file_id is None else (self.family.version(file_id) if self.family else None)
        if not version or version.parent is None:
            return
        if self.canvas.selected != version.id:
            self.pick_version(version.id, False)
        self.canvas.second = version.parent
        self.canvas.update()
        self.show_diff()

    def show_diff(self):
        one, other = self.family.version(self.canvas.selected), self.family.version(self.canvas.second)
        if not one or not other:
            return
        old, new = sorted((one, other), key=lambda version: (version.mtime, version.id))
        texts = self.host.core.bodies([old.id, new.id])
        self.diff.show_diff(old, new, texts.get(old.id, ""), texts.get(new.id, ""))
        self.diff.show()
        height = max(240, self.split.height() // 2)
        self.split.setSizes([self.split.height() - height, height])
        version = self.family.version(self.canvas.second)
        rect = self.canvas.card(version)
        self.scroll.ensureVisible(int(rect.center().x()), int(rect.center().y()), 40, 60)

    def close_diff(self):
        self.diff.hide()
        if self.canvas.second is not None:
            self.canvas.second = None
            self.canvas.update()

    # Marks ----------------------------------------------------------------

    def show_mark_menu(self):
        menu = QMenu(self)
        file_id = self.canvas.selected
        current = self.marks.get(file_id, {}).get("label")
        saved = sv.mark_names(self.host.core)
        for label in (*sv.LABELS, *(sv.CUSTOM + name for name in saved)):
            choice = menu.addAction(color_dot(sv.mark_color(label)), mark_display(label))
            choice.setCheckable(True)
            choice.setChecked(label == current)
            choice.triggered.connect(lambda checked=False, label=label: self.mark_version(file_id, label))
        menu.addSeparator()
        menu.addAction(t("New mark\u2026")).triggered.connect(lambda: self.ask_mark_name(file_id))
        if saved:
            forget = menu.addMenu(t("Forget a saved mark name"))
            for name in saved:
                forget.addAction(name).triggered.connect(lambda checked=False, name=name: self.forget_mark_name(name))
        if current:
            menu.addAction(t("Remove mark")).triggered.connect(lambda: self.unmark_version(file_id))
        menu.exec(self.mark_button.mapToGlobal(self.mark_button.rect().bottomLeft()))

    def ask_mark_name(self, file_id):
        name, ok = QInputDialog.getText(self, t("New mark"), t("Name this mark, for example a blind review copy or one per company."))
        return self.mark_custom(file_id, name) if ok else None

    def mark_custom(self, file_id, name):
        """Marks with a name the person typed. Typing a built-in's wording picks that built-in."""
        name = sv.clean_mark_name(name)
        if not name:
            return None
        builtin = next((label for label, text in MARK_NAMES.items() if t(text).casefold() == name.casefold()), None)
        return self.mark_version(file_id, builtin or sv.custom_label(name))

    def forget_mark_name(self, name):
        sv.forget_mark_name(self.host.core, name)
        self.toast(t("{name} is no longer offered. Versions already marked keep it.", name=name), 4)

    def mark_version(self, file_id, label):
        if not self.family or not self.family.version(file_id):
            return None
        try:
            record = sv.mark(self.host.core, file_id, label, self.family.ids)
        except (OSError, ValueError):
            self.toast(t("Could not read this file to mark it."), 4, check=False)
            return None
        record["state"] = "same"
        label = record["label"]
        for other in self.family.ids:
            if other != file_id and self.marks.get(other, {}).get("label") == label:
                self.marks.pop(other)
        self.marks[file_id] = record
        self.canvas.marks = self.family_marks()
        self.canvas.circle_from = {key: value for key, value in self.canvas.circle_from.items() if key in self.canvas.marks}
        self.canvas.fit(self.scroll.viewport().width())
        if label == CIRCLED:
            self.canvas.draw_circle(file_id)
        else:
            self.canvas.update()
            rect = self.canvas.card(self.family.version(file_id))
            fun.stamp(self.canvas, mark_display(label), QPointF(rect.right() - 54, rect.center().y() + 6), sv.mark_color(label), 16, -10)
        self.show_family_facts()
        when = dt.datetime.fromtimestamp(record["marked_at"]).strftime("%Y-%m-%d %H:%M")
        self.toast(t("Marked as {label}. SHA-256 {digest} kept, {time}.", label=mark_display(label), digest=record["sha256"][:12] + "…", time=when), 5)
        self.host.roo_say(t("Fingerprint saved. If this file changes, you will know."), "happy", 4)
        return record

    def unmark_version(self, file_id):
        sv.unmark(self.host.core, file_id)
        self.marks.pop(file_id, None)
        self.canvas.marks = self.family_marks()
        self.canvas.update()
        self.show_family_facts()
        self.toast(t("Mark removed"), 2.6)

    # Export ---------------------------------------------------------------

    def export_timeline(self):
        if not self.family:
            return None
        folder = QFileDialog.getExistingDirectory(self, t("Choose a folder for the timeline"))
        return self.export_to(folder) if folder else None

    def export_to(self, folder):
        headers = [t(text) for text in sv.HEADERS]
        names = {label: t(MARK_NAMES[label]) for label in sv.LABELS}
        filename = t("{title} version timeline {date}.csv", title=self.family.title, date=dt.date.today().isoformat())
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            path = sv.export_timeline(self.family, folder, filename, headers, self.family_marks(), names)
        except OSError as error:
            self.toast(t("Could not save the timeline: {error}", error=error.strerror or str(error)), 5, check=False)
            return None
        finally:
            QApplication.restoreOverrideCursor()
        self.toast(t("Timeline saved to {path}", path=str(path)), 5)
        return path

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == event.Type.Resize:
            self.canvas.fit(event.size().width())
        return super().eventFilter(watched, event)

    def apply_theme(self):
        """Called by the window after a light or dark switch: redoes what was coloured once at build time."""
        self.finals.setStyleSheet(f"color:{theme.TEXT_2}; font-size:{theme.FONT_CAPTION}px;")  # A joke, said quietly.
        self.scroll.setStyleSheet(
            f"QScrollBar:horizontal {{ background:transparent; height:6px; margin:0; }}"
            f"QScrollBar::handle:horizontal {{ background:{theme.HAIRLINE_STRONG}; border-radius:3px; min-width:28px; }}"
            "QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal { width:0; }"
            "QScrollBar::add-page:horizontal,QScrollBar::sub-page:horizontal { background:transparent; }")
        self.diff.apply_theme()
        self.canvas.update()
        self.list.viewport().update()

    def toast(self, text, seconds=2.6, check=True):
        """A confirmation pill along the bottom of the window."""
        fun.toast(self.window(), text, seconds, check)

    def resizeEvent(self, event):
        # Narrow windows give the tree the room: a slimmer rail.
        self.rail.setFixedWidth(256 if self.width() >= 980 else 196)
        super().resizeEvent(event)

    def hideEvent(self, event):
        if self.canvas._animation is not None:
            self.canvas.play(False)
        super().hideEvent(event)
