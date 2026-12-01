"""Checklists: the documents a review, an application or an exam asks for, as a stamp card.

Each list is a card of slots. A slot still waiting is the most visible thing on
the card: it offers the files it thinks fit, with the reason, and fills only when
the person picks one (or drops one on it). A filled slot steps back, with a green
tick and a small red stamp. When the last slot fills,
the card gets a gold one. Validity dates found in a file show how long it lasts,
and a file that runs out before the deadline says so. Copying and exporting hand
over copies; nothing here moves or changes a file.
"""
from __future__ import annotations

import datetime as dt
import html
import math
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QMimeData, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QDrag, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from shiboken6 import isValid
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCalendarWidget, QCheckBox, QComboBox, QDateEdit, QDialog, QFileDialog, QGridLayout,
    QHBoxLayout, QInputDialog, QLabel, QLayout, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton,
    QGraphicsOpacityEffect, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

import fun
import study_checklist as logic
from i18n import language, t
from study_kit import StudyPage
import theme

CELL_MIN = 250
ITEM_MIME = "application/x-roostfile-checklist-item"
CELL_GAP = 8
STAMP_SIZE = 11  # The "got it" stamp on a done slot: still there, no longer the loudest thing.
SHY = ("Still missing this one", "This slot is still empty", "Waiting to be found")
REASONS = {
    "name": "Name has \"{word}\"", "text": "Text mentions \"{word}\"", "ocr": "Words in the picture say \"{word}\"",
    "tags": "Tagged \"{word}\"", "path": "In a folder named \"{word}\"",
}
STROKES = {
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "copy": '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
    "export": '<path d="M12 15V3m0 0-4 4m4-4 4 4M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6"/>',
    "more": '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
    "open": '<path d="M14 3h7v7m0-7-11 11M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"/>',
    "x": '<path d="M6 6l12 12M18 6 6 18"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "layers": '<path d="m12 3 9 5-9 5-9-5Z"/><path d="m3 13 9 5 9-5"/>',
    "import": '<path d="M12 3v12m0 0-4-4m4 4 4-4M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6"/>',
    "up": '<path d="m6 15 6-6 6 6"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16Z"/><path d="m14 6 4 4"/>',
    "trash": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
}


# Anything that holds a colour past the moment it was made (a stylesheet, a rendered icon)
# is registered here and redone when the palette switches; see Page.apply_theme().
_themed = []


def palette():
    """The current colour tokens by name, for filling a stylesheet template."""
    return {key: getattr(theme, key) for key in theme.DARK}


def themed(widget, apply):
    """Runs apply(widget) now and after every switch of palette, for as long as the widget lives."""
    apply(widget)
    _themed.append((widget, apply))
    if len(_themed) > 400:
        _prune()
    return widget


def styled(widget, css):
    """A stylesheet written with {TOKEN} names (and {{ }} for braces), filled from the current palette."""
    return themed(widget, lambda target: target.setStyleSheet(css.format(**palette())))


def _alive(widget):
    try:
        return isValid(widget)
    except Exception:
        return False


def _prune():
    _themed[:] = [(widget, apply) for widget, apply in _themed if _alive(widget)]


def rethemed():
    """Redoes every registered stylesheet and icon in the current palette."""
    _prune()
    for widget, apply in list(_themed):
        try:
            apply(widget)
        except RuntimeError:
            pass  # Deleted between the check and the call.


def token(color):
    """The token name of a colour from the current palette, so it can be looked up again after a switch."""
    if not isinstance(color, str):
        return None
    wanted = color.upper()
    return next((key for key, value in palette().items() if str(value).upper() == wanted), None)


def discard(widget):
    """Takes a replaced widget off screen at once; Qt deletes it when the event loop next runs."""
    widget.hide()
    widget.deleteLater()


def make_icon(name, color=None, size=16):
    color = color or theme.TEXT_2
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="{color}"'
           f' stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">{STROKES[name]}</svg>')
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def push(text, callback=None, glyph=None, name="quiet", tip=""):
    widget = QPushButton(str(text).replace("&", "&&"))
    widget.setObjectName(name)
    widget.setCursor(Qt.PointingHandCursor)
    widget.setAutoDefault(False)  # In a dialog, Enter in a field must not press the first button it finds.
    if glyph:
        themed(widget, lambda target: target.setIcon(make_icon(glyph, theme.ON_ACCENT if name == "primary" else theme.TEXT_2, 16)))
        widget.setIconSize(QSize(16, 16))
    if tip:
        widget.setToolTip(tip)
    if callback:
        widget.clicked.connect(lambda *_: callback())
    return widget


def text_label(text, name="", size=None, color=None, wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)  # Names from files land here; rich text could fetch what they mention.
    if name:
        widget.setObjectName(name)
    if size or color:
        key = token(color or theme.TEXT)
        styled(widget, f"font-size:{size or 13}px; color:" + ("{" + key + "}" if key else str(color).replace("{", "")) + ";")
    widget.setWordWrap(wrap)
    return widget


def date_text(moment, today):
    if language() == "zh":
        if moment.year != today.year:
            return t("{year} Y {month} M {day} D", year=moment.year, month=moment.month, day=moment.day)
        return t("{month} M {day} D", month=moment.month, day=moment.day)
    return f"{moment:%b} {moment.day}" + (f", {moment.year}" if moment.year != today.year else "")


def is_exam(state):
    return bool(state.get("exam")) or state.get("template") == "course_pack"


def is_template_file(path):
    return str(path).lower().endswith(".json")


class ElidedLabel(QLabel):
    """One line that ends in an ellipsis rather than pushing its neighbours away."""

    def __init__(self, text="", size=13, color=None, mode=Qt.ElideMiddle):
        super().__init__()
        self.full = text
        self.mode = mode
        key = token(color or theme.TEXT)
        styled(self, f"font-size:{size}px; color:" + ("{" + key + "}" if key else str(color)) + ";")
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(40)
        self.setToolTip(text)
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        super().setText(self.fontMetrics().elidedText(self.full, self.mode, max(20, self.width())))


def ink(alpha):
    """The stamp red, thinned for a fill: on dark a glow, on paper a wash of ink."""
    color = QColor(theme.FUN_RED)
    color.setAlpha(alpha if not theme.is_light() else int(alpha * .7))
    return color


def shade(amount):
    """The shadow under a lifted card: deep on dark, a soft warm grey on paper."""
    color = QColor(theme.SHADOW)
    color.setAlphaF(min(1.0, theme.SHADOW_ALPHA * 1.1 * amount))
    return color


def card_fill():
    """The stamp card: a raised panel on dark, a sheet of white card on paper."""
    return theme.CARD if theme.is_light() else theme.RAISED


def todo_fill():
    """A slot still waiting for its file is the most visible thing on the card: lifted off it."""
    return theme.CARD if theme.is_light() else theme.RAISED_HOVER


def done_fill():
    """A slot that is done steps back: sunk a shade into the card, out of the way of what is left."""
    return theme.BG if theme.is_light() else theme.CARD


class Feel:
    """Hover and press for a painted widget: a lift that eases in and out, a small squash while pressed."""

    def __init__(self, widget):
        self.widget = widget
        self.lift = 0.0
        self.pressed = False
        self.motion = None
        widget.setAttribute(Qt.WA_Hover)

    def hover(self, on):
        start, end = self.lift, 1.0 if on else 0.0
        try:
            if self.motion is not None:
                self.motion.stop()
        except RuntimeError:
            pass  # It had already finished and gone.
        self.motion = fun.tween(self.widget, theme.MOTION_FAST, lambda x: self._set(start + (end - start) * x))

    def _set(self, value):
        self.lift = value
        self.widget.update()

    def press(self, on):
        self.pressed = on
        self.widget.update()

    def box(self, rect):
        """Where to paint the card: raised a little on hover, pressed in a little while held."""
        box = QRectF(rect)
        if self.pressed:
            box = box.adjusted(2, 2, -2, -2)
        return box.translated(0, -1.5 * self.lift)

    def shadow(self, p, box, radius):
        if self.lift <= .01 or self.pressed:
            return
        p.setPen(Qt.NoPen)
        p.setBrush(shade(self.lift))
        p.drawRoundedRect(box.translated(0, 3 * self.lift), radius, radius)

    def fill(self, color):
        """Lighter under the pointer on dark; on paper a touch deeper, since white cannot get lighter."""
        if theme.is_light():
            return QColor(color).darker(100 + int(3 * self.lift))
        return QColor(color).lighter(100 + int(9 * self.lift))


def fade_in(widgets, step=35, duration=220):
    """Widgets that have just appeared fade in one after another. Nothing waits for it."""
    if fun.reduced():
        return
    for index, widget in enumerate(widgets):
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)

        def start(widget=widget, effect=effect):
            try:
                fun.tween(widget, duration, effect.setOpacity, lambda: widget.setGraphicsEffect(None))
            except RuntimeError:
                pass  # Replaced by a refresh before its turn.

        QTimer.singleShot(index * step, start)


class InkLayer(QWidget):
    """A see-through sheet over a widget for ink that sits on top of its contents: stamps."""

    def __init__(self, parent, paint):
        super().__init__(parent)
        self.paint = paint
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        parent.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == event.Type.Resize:
            self.setGeometry(watched.rect())
            self.raise_()
        return False

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        self.paint(p)


# ---------------------------------------------------------------------------
# Small painted pieces

def paint_ring(p, center, radius, done, total, complete):
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 3))
    p.drawEllipse(center, radius, radius)
    if total and done:
        pen = QPen(QColor(theme.FUN_GOLD if complete else theme.FUN_RED), 3)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2), 90 * 16, -int(360 * 16 * done / total))
    p.setPen(QColor(theme.TEXT_2))
    p.setFont(fun.font(10))
    p.drawText(QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2), Qt.AlignCenter, f"{done}/{total}")


class SegmentBar(QWidget):
    """How far along the list is: one segment per item, filled green once that item has a file."""

    HEIGHT = 8
    GAP = 3

    def __init__(self):
        super().__init__()
        self.slots = []
        self.popping = {}
        self.faded = False
        self.setFixedHeight(self.HEIGHT + 4)
        self.setFixedWidth(200)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def set_slots(self, slots, width=200):
        """slots: (number, filled) per item, in the card's order."""
        self.slots = slots
        self.setFixedWidth(width)
        self.setToolTip(t("{done} of {total} ready", done=sum(1 for _, filled in slots if filled), total=len(slots)))
        self.update()

    def segment(self, index):
        count = max(1, len(self.slots))
        step = (self.width() + self.GAP) / count
        return QRectF(index * step, 2, max(2.0, step - self.GAP), self.HEIGHT)

    def center_of(self, index):
        return self.segment(index).center()

    def pop(self, index):
        def grow(x):
            self.popping[index] = x
            self.update()

        fun.tween(self, 420, grow, lambda: (self.popping.pop(index, None), self.update()))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.faded:
            p.setOpacity(.3)
        p.setPen(Qt.NoPen)
        track = QColor(theme.RAISED if theme.is_light() else theme.BG)
        for index, (_, filled) in enumerate(self.slots):
            box = self.segment(index)
            p.setBrush(track)
            p.drawRoundedRect(box, 3, 3)
            if filled:
                x = self.popping.get(index)
                part = QRectF(box)
                if x is not None:
                    part.setWidth(max(2.0, box.width() * min(1.0, x)))
                p.setBrush(QColor(theme.ACCENT))
                p.drawRoundedRect(part, 3, 3)


class ExpiryTag(QWidget):
    """A small pill: how long a file stays valid. Amber when it needs a look; it wobbles once to be seen."""

    def __init__(self, text, level):
        super().__init__()
        self.text, self.level, self.angle = text, level, 0.0
        self.setFont(fun.font(12))
        self.full_width = self.fontMetrics().horizontalAdvance(text) + 38
        self.setFixedHeight(34)  # Room to tilt.
        self.setMinimumWidth(90)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setToolTip(text)

    def sizeHint(self):
        return QSize(self.full_width, 34)

    def wobble(self):
        def turn(x):
            self.angle = math.sin(x * math.pi * 5) * 4.5 * (1 - x)
            self.update()

        fun.tween(self, 720, turn, lambda: (setattr(self, "angle", 0.0), self.update()))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2)
        p.rotate(self.angle)
        color = QColor({"bad": theme.FUN_RED, "warn": theme.WARNING}.get(self.level, theme.TEXT_3))
        box = QRectF(-self.width() / 2 + 4, -10, self.width() - 8, 20)
        fill = QColor(color)
        fill.setAlpha(34 if self.level != "ok" else 0)
        p.setBrush(fill)
        p.setPen(QPen(color, 1))
        p.drawRoundedRect(box, 10, 10)
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(box.left() + 10, 0), 2.6, 2.6)
        p.setPen(color if self.level != "ok" else QColor(theme.TEXT_2))
        p.setFont(fun.font(12))
        room = box.adjusted(18, 0, -6, 0)
        p.drawText(room, Qt.AlignVCenter | Qt.AlignLeft, p.fontMetrics().elidedText(self.text, Qt.ElideRight, int(room.width())))


# ---------------------------------------------------------------------------
# One slot

def hoverable(widget, name):
    """A row that lights up under the pointer and darkens while pressed."""
    widget.setObjectName(name)
    widget.setAttribute(Qt.WA_StyledBackground, True)
    widget.setAttribute(Qt.WA_Hover, True)
    styled(widget, f"QWidget#{name} {{{{ border-radius:8px; }}}}" + f"QWidget#{name}:hover {{{{ background:{{RAISED}}; }}}}")


class SuggestionRow(QWidget):
    def __init__(self, cell, entry):
        super().__init__()
        self.cell, self.entry = cell, entry
        row = entry["row"]
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        words = QVBoxLayout()
        words.setSpacing(1)
        self.name = ElidedLabel(row["name"], 13, theme.TEXT_2)
        reason = entry["reason"]
        why = html.escape(t(REASONS[reason["where"]], word="\x00")).replace("\x00", f'<span style="color:{theme.ACCENT}">{html.escape(reason["word"])}</span>')
        if entry.get("copies"):
            why += " · " + html.escape(t("+{count} identical copies", count=entry["copies"]))
        self.why = QLabel(why)
        self.why.setTextFormat(Qt.RichText)
        styled(self.why, "font-size:12px; color:{TEXT_3};")
        self.why.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.why.setWordWrap(True)
        words.addWidget(self.name)
        words.addWidget(self.why)
        layout.addLayout(words, 1)
        self.use = push(t("Use this"), lambda: cell.page.assign(cell.item["id"], row["id"]), name="button")
        self.use.setStyleSheet("padding:4px 10px; font-size:12px;")
        layout.addWidget(self.use, 0, Qt.AlignVCenter)
        self.dismiss = push("", lambda: cell.page.dismiss(cell.item["id"], row["id"]), glyph="x", tip=t("Not this one"))
        self.dismiss.setFixedSize(26, 26)
        self.dismiss.setStyleSheet("padding:0;")
        layout.addWidget(self.dismiss, 0, Qt.AlignVCenter)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(row.get("relative_path", row["name"]))
        hoverable(self, "suggestion")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.cell.page.host.select_file(self.entry["row"]["id"])
        super().mousePressEvent(event)


class FileChip(QWidget):
    """A file filling a slot: its cover, name and place. Click to see it, double-click to open, drag it out."""

    def __init__(self, cell, row):
        super().__init__()
        self.cell, self.row = cell, row
        self.press = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.cover = QLabel()
        self.cover.setFixedSize(30, 40)
        layout.addWidget(self.cover, 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.name = ElidedLabel(row["name"], 13, theme.TEXT)
        folder = str(Path(row.get("relative_path", "")).parent)
        when = dt.date.fromtimestamp(row.get("mtime") or 0)
        meta = " · ".join(part for part in (date_text(when, cell.page.today()), (folder if folder != "." else "")) if part)
        self.meta = ElidedLabel(meta, 12, theme.TEXT_3, Qt.ElideRight)
        words.addWidget(self.name)
        words.addWidget(self.meta)
        actions = QHBoxLayout()
        actions.setSpacing(2)
        actions.setContentsMargins(0, 2, 0, 0)
        # Only opening sits on the chip; showing it in its folder and taking it out live in the slot's "…".
        self.open = push(t("Open file"), lambda: cell.page.host.open_file(row["id"]), name="quiet")
        self.open.setStyleSheet("font-size:12px; padding:2px 8px;")
        actions.addWidget(self.open)
        actions.addStretch(1)
        words.addLayout(actions)
        layout.addLayout(words, 1)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(row.get("relative_path", row["name"]))
        hoverable(self, "fileChip")
        self.load_cover()

    def load_cover(self):
        covers = getattr(self.cell.page.host, "covers", None)
        pixmap = covers.cover(self.row, 60, 80) if covers is not None else None
        if pixmap is not None and not pixmap.isNull():
            scaled = pixmap.scaled(60, 80, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(2)
            self.cover.setPixmap(scaled)
            self.cover.setStyleSheet("border:1px solid {HAIRLINE}; border-radius:3px;".format(**palette()))
        else:  # Covers arrive more than once, so this is redone by load_cover rather than registered.
            self.cover.setStyleSheet("background:{RAISED_HOVER}; border:1px solid {HAIRLINE}; border-radius:3px;".format(**palette()))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.press = event.position().toPoint()
            self.cell.page.host.select_file(self.row["id"])
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.press is not None and (event.position().toPoint() - self.press).manhattanLength() >= QApplication.startDragDistance():
            self.press = None
            self.cell.page.host.drag_file(self.row["id"])  # A copy, for a chat, an upload form or another slot.

    def mouseReleaseEvent(self, event):
        self.press = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.cell.page.host.open_file(self.row["id"])

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.addAction(t("Open"), lambda: self.cell.page.host.open_file(self.row["id"]))
        menu.addAction(t("Show in folder"), lambda: self.cell.page.host.reveal_file(self.row["id"]))
        menu.addSeparator()
        menu.addAction(t("Remove from this item"), lambda: self.cell.page.unassign(self.cell.item["id"], self.row["id"]))
        menu.exec(event.globalPos())
        menu.deleteLater()


class ItemCell(QWidget):
    """One slot of the card: lifted and asking while empty; once a file is in, it steps back with a tick and a small stamp."""

    def __init__(self, page, item):
        super().__init__()
        self.page = page
        self.item = item
        self.stamp_shown = bool(item["files"])
        self.drop_hover = False
        self.tags = []
        self.setAcceptDrops(True)
        self.setMinimumWidth(CELL_MIN - 20)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 13, 12, 14)
        outer.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addSpacing(32)
        self.title = text_label("", size=14, color=theme.TEXT, wrap=True)
        head.addWidget(self.title, 1)
        self.more = push("", self.show_menu, glyph="more", tip=t("More"))
        self.more.setFixedSize(26, 24)
        self.more.setStyleSheet("padding:0;")
        head.addWidget(self.more, 0, Qt.AlignTop)
        outer.addLayout(head)
        self.note = text_label("", size=12, color=theme.TEXT_3, wrap=True)
        self.note.setContentsMargins(32, 0, 0, 0)
        outer.addWidget(self.note)
        self.press = None
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        outer.addLayout(self.body)
        outer.addStretch(1)
        self.ink = InkLayer(self, self.paint_ink)
        self.feel = Feel(self)

    def enterEvent(self, event):
        self.feel.hover(True)

    def leaveEvent(self, event):
        self.feel.hover(False)

    @property
    def angle(self):
        return -16 + (self.item["id"] * 37) % 9

    def stamp_center(self):
        """Beside the first file, where the slot keeps room for it."""
        chips = [chip for chip in self.findChildren(FileChip) if not chip.isHidden()] if self.item["files"] else []
        chip = chips[0] if chips else None  # Not one that was just replaced and waits to be deleted.
        y = chip.geometry().center().y() if chip is not None and chip.height() > 0 else 64
        return QPointF(self.width() - 46, y)

    def set_item(self, item, suggestions, notes):
        self.item = item
        self.title.setText(self.page.label_of(item))
        note = logic.display_note(item, t)
        self.note.setText(note)
        self.note.setVisible(bool(note))
        while self.body.count():
            entry = self.body.takeAt(0)
            if entry.widget():
                discard(entry.widget())
            elif entry.layout():
                self._clear(entry.layout())
        self.tags = []
        if item["files"]:
            for index, row in enumerate(item["files"]):
                chip = FileChip(self, row)
                if index == 0:
                    chip.layout().setContentsMargins(0, 0, 70, 0)  # Room for the stamp.
                self.body.addWidget(chip)
                for kind, value in notes.get(row["id"], []):
                    if kind == "tag":
                        text, level, wobble = value
                        holder = QHBoxLayout()
                        holder.setContentsMargins(36, 0, 0, 0)
                        tag = ExpiryTag(text, level)
                        holder.addWidget(tag)
                        holder.addStretch(1)
                        self.body.addLayout(holder)
                        self.tags.append(tag)
                        if wobble:
                            QTimer.singleShot(520, tag.wobble)
                    else:
                        note = text_label(value, "warning", wrap=True)
                        note.setContentsMargins(40, 0, 0, 0)
                        self.body.addWidget(note)
            self.setMinimumHeight(0)
        else:
            self.body.addWidget(text_label(t(SHY[item["id"] % len(SHY)]), size=12, color=theme.TEXT_3))
            for entry in suggestions:
                self.body.addWidget(SuggestionRow(self, entry))
            foot = QHBoxLayout()
            foot.setSpacing(6)
            self.find = push(t("Find in the archive…"), lambda: self.page.pick_for(self.item["id"]), glyph="search", name="button")
            self.find.setStyleSheet("font-size:12px; padding:4px 10px;")
            foot.addWidget(self.find)
            foot.addWidget(text_label(t("or drop a file here"), size=12, color=theme.TEXT_3))
            foot.addStretch(1)
            self.body.addLayout(foot)
        self.update()

    def _clear(self, layout):
        while layout.count():
            entry = layout.takeAt(0)
            if entry.widget():
                discard(entry.widget())
            elif entry.layout():
                self._clear(entry.layout())

    def thump(self):
        """The stamp lands: an overlay thumps it down, then the slot keeps it drawn."""
        self.stamp_shown = False
        self.ink.update()
        QTimer.singleShot(16, self._thump_now)  # After the card has laid itself out again.

    def _thump_now(self):
        QApplication.sendPostedEvents(None, QEvent.LayoutRequest)  # Wrapped labels settle first, so the stamp lands where it stays.
        fun.stamp(self, t("GOT IT"), at=self.stamp_center(), size=STAMP_SIZE, angle=self.angle)
        fun.tween(self, 420, lambda x: None, self._keep_stamp)

    def _keep_stamp(self):
        self.stamp_shown = True
        self.ink.update()

    def build_menu(self):
        menu = QMenu(self)
        menu.addAction(t("Edit item…"), lambda: self.page.edit_item(self.item["id"]))
        menu.addAction(t("Add another file…") if self.item["files"] else t("Find in the archive…"), lambda: self.page.pick_for(self.item["id"]))
        files = self.item["files"]
        if files:
            menu.addSeparator()
            for row in files:
                # One file: its actions right here. More: one submenu per file, under its name.
                target = menu if len(files) == 1 else menu.addMenu(menu.fontMetrics().elidedText(row["name"], Qt.ElideMiddle, 260))
                target.addAction(t("Show in folder"), lambda row=row: self.page.host.reveal_file(row["id"]))
                target.addAction(t("Remove from this item"), lambda row=row: self.page.unassign(self.item["id"], row["id"]))
        menu.addSeparator()
        index = self.item["number"] - 1
        up = menu.addAction(t("Move up"), lambda: self.page.move_item(self.item["id"], index - 1))
        up.setEnabled(index > 0)
        down = menu.addAction(t("Move down"), lambda: self.page.move_item(self.item["id"], index + 1))
        down.setEnabled(index < len(self.page.state["items"]) - 1 if self.page.state else False)
        menu.addSeparator()
        menu.addAction(t("Remove item"), lambda: self.page.remove_item(self.item["id"]))
        return menu

    def show_menu(self):
        menu = self.build_menu()
        menu.exec(self.more.mapToGlobal(QPoint(0, self.more.height())))
        menu.deleteLater()

    def contextMenuEvent(self, event):
        self.show_menu()

    # Dragging a slot by its heading moves it within the list.

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.feel.press(True)
            if event.position().y() < 44:
                self.press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.press is None or (event.position().toPoint() - self.press).manhattanLength() < QApplication.startDragDistance():
            return
        self.press = None
        self.feel.press(False)
        mime = QMimeData()
        mime.setData(ITEM_MIME, QByteArray(str(self.item["id"]).encode()))
        drag = QDrag(self)
        drag.setMimeData(mime)
        picture = self.grab()
        drag.setPixmap(picture.scaledToWidth(max(1, picture.width() // 2), Qt.SmoothTransformation))
        drag.setHotSpot(QPoint(16, 12))
        drag.exec(Qt.MoveAction)

    def mouseReleaseEvent(self, event):
        self.press = None
        self.feel.press(False)
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if mime.hasFormat(ITEM_MIME) or mime.hasUrls():
            self.drop_hover = True
            self.update()
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.drop_hover = False
        self.update()

    def dropEvent(self, event):
        self.drop_hover = False
        self.update()
        mime = event.mimeData()
        if mime.hasFormat(ITEM_MIME):
            event.acceptProposedAction()
            moved = int(bytes(mime.data(ITEM_MIME)).decode() or 0)
            if moved and moved != self.item["id"]:
                QTimer.singleShot(0, lambda: self.page.move_item(moved, self.item["number"] - 1))
            return
        paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
        if paths and all(is_template_file(path) for path in paths):
            event.acceptProposedAction()
            QTimer.singleShot(0, lambda: self.page.import_templates(paths))
        elif paths:
            event.acceptProposedAction()
            self.page.drop_on(self.item["id"], paths)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = self.feel.box(QRectF(self.rect()).adjusted(1, 3, -1, -3))
        filled = bool(self.item["files"])
        if filled:  # Done: sunk into the card, no edge; it only answers a hover by a shade.
            p.setBrush(self.feel.fill(done_fill()))
            p.setPen(QPen(QColor(theme.ACCENT), 1.5) if self.drop_hover else Qt.NoPen)
        else:  # Still to find: a solid card with a firm edge, lifted a little more under the pointer.
            self.feel.shadow(p, box, 10)
            edge = QColor(theme.ACCENT if self.drop_hover else theme.TEXT_3 if self.feel.lift > .5 else theme.HAIRLINE_STRONG)
            if not self.drop_hover and self.feel.lift <= .5:
                edge.setAlphaF(.75)
            p.setBrush(QColor(theme.SELECTED) if self.drop_hover else self.feel.fill(todo_fill()))
            p.setPen(QPen(edge, 1.5 if self.drop_hover else 1))
        p.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 10, 10)
        center = QPointF(29, 25)
        if filled:  # A green tick where the number was; the number is still on the export names.
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawEllipse(center, 11, 11)
            pen = QPen(QColor(theme.ON_ACCENT), 2)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            tick = QPainterPath(QPointF(center.x() - 5, center.y() + .5))
            tick.lineTo(center.x() - 1.5, center.y() + 4)
            tick.lineTo(center.x() + 5, center.y() - 3.5)
            p.drawPath(tick)
            return
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1.2))
        p.drawEllipse(center, 11, 11)
        p.setPen(QColor(theme.TEXT_2))
        p.setFont(fun.font(11))
        p.drawText(QRectF(center.x() - 12, center.y() - 12, 24, 24), Qt.AlignCenter, f"{self.item['number']:02d}")

    def paint_ink(self, p):
        if self.item["files"] and self.stamp_shown:
            fun.draw_stamp(p, self.stamp_center(), t("GOT IT"), theme.FUN_RED, STAMP_SIZE, self.angle, .6)


# ---------------------------------------------------------------------------
# The card

class HintBar(QWidget):
    """A one-row note on the card: a coloured pill names what kind of thing it is, the sentence says what to do.
    Only the pill carries the colour; the row itself stays neutral."""

    def __init__(self, category, sentence, level="warn"):
        super().__init__()
        self.level = level
        self.setObjectName("hintBar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 12, 8)
        layout.setSpacing(10)
        self.pill = text_label(category)
        self.pill.setFixedHeight(24)
        layout.addWidget(self.pill, 0, Qt.AlignTop)
        self.sentence = text_label(sentence, size=13, color=theme.TEXT, wrap=True)
        self.sentence.setMinimumHeight(24)
        layout.addWidget(self.sentence, 1)
        themed(self, HintBar.restyle)

    def restyle(self):
        color = QColor(theme.DANGER if self.level == "bad" else theme.WARNING)
        soft = f"rgba({color.red()},{color.green()},{color.blue()},{.14 if theme.is_light() else .18})"
        ground = theme.CARD if theme.is_light() else theme.RAISED_HOVER
        self.setStyleSheet(f"QWidget#hintBar {{ background:{ground}; border:1px solid {theme.HAIRLINE}; border-radius:10px; }}")
        self.pill.setStyleSheet(f"background:{soft}; color:{color.name()}; border-radius:12px; padding:0 10px; font-size:12px;")

    def text(self):
        return f"{self.pill.text()} {self.sentence.text()}"


class StampCard(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.state = None
        self.cells = {}
        self.columns = 0
        self.gold_shown = False
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 24)
        outer.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(16)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        self.kicker = text_label("", size=12, color=theme.TEXT_3)
        styled(self.kicker, "font-size:12px; color:{TEXT_3}; letter-spacing:1px;")
        self.title = text_label("", "title", wrap=True)
        self.title.setStyleSheet("font-size:22px; font-weight:400;")
        heading.addWidget(self.kicker)
        heading.addWidget(self.title)
        top.addLayout(heading, 1)
        # How far along: one bar with a segment per item, and the count beside it. The numbers stay on the slots.
        meter = QHBoxLayout()
        meter.setSpacing(10)
        self.slots = SegmentBar()
        meter.addWidget(self.slots, 0, Qt.AlignVCenter)
        self.progress = text_label("", size=13, color=theme.TEXT_2)
        meter.addWidget(self.progress, 0, Qt.AlignVCenter)
        top.addLayout(meter)
        outer.addLayout(top)

        line = QHBoxLayout()
        line.setSpacing(8)
        self.deadline = push("", page.edit_deadline, glyph="calendar")
        self.deadline.setStyleSheet("padding:4px 8px 4px 4px;")
        line.addWidget(self.deadline)
        line.addStretch(1)
        outer.addLayout(line)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.copy = push("", page.copy_ready, glyph="copy", name="primary")  # The page's one primary action.
        actions.addWidget(self.copy)
        self.export = push(t("Export copies…"), page.export, glyph="export", name="button")
        actions.addWidget(self.export)
        actions.addStretch(1)
        self.add = push(t("Add item"), page.add_item, glyph="plus")
        actions.addWidget(self.add)
        self.more = push("", self.show_menu, glyph="more", tip=t("More"))
        self.more.setFixedWidth(34)
        actions.addWidget(self.more)
        outer.addLayout(actions)

        self.tear = QWidget()
        self.tear.setFixedHeight(22)
        outer.addWidget(self.tear)
        self.warning = QWidget()  # Hint bars about files that run out, one per kind.
        self.hints = []
        hints = QVBoxLayout(self.warning)
        hints.setContentsMargins(0, 0, 0, 4)
        hints.setSpacing(6)
        outer.addWidget(self.warning)
        self.grid_holder = QWidget()
        self.grid = QGridLayout(self.grid_holder)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(CELL_GAP)
        outer.addWidget(self.grid_holder)
        self.empty_items = QWidget()
        empty = QVBoxLayout(self.empty_items)
        empty.setContentsMargins(0, 10, 0, 10)
        empty.addWidget(text_label(t("No items yet"), "hint"), 0, Qt.AlignHCenter)
        empty.addWidget(push(t("Add the first item"), page.add_item, glyph="plus", name="button"), 0, Qt.AlignHCenter)
        outer.addWidget(self.empty_items)
        self.ink = InkLayer(self, self.paint_ink)

    # Layout

    def columns_for(self, width):
        inner = width - 48
        return max(1, min(3, (inner + CELL_GAP) // (CELL_MIN + CELL_GAP)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.state and self.columns_for(self.width()) != self.columns:
            self.place_cells()
        self.slots.set_slots(self.slots.slots, self.bar_width())
        narrow = self.width() < 640
        if narrow != getattr(self, "narrow", None):
            self.narrow = narrow
            self.export.setText("" if narrow else t("Export copies…"))
            self.export.setToolTip(t("Export copies…") if narrow else "")
            self.add.setText("" if narrow else t("Add item"))
            self.add.setToolTip(t("Add item") if narrow else "")

    def bar_width(self):
        count = len(self.slots.slots)
        return int(max(96, min(240 if self.width() >= 640 else 140, count * 28)))

    def place_cells(self):
        self.columns = self.columns_for(self.width())
        while self.grid.count():
            self.grid.takeAt(0)
        for column in range(3):
            self.grid.setColumnStretch(column, 1 if column < self.columns else 0)
        for index, item in enumerate(self.state["items"]):
            if item["id"] in self.cells:  # A resize can arrive while new cells are still being made.
                self.grid.addWidget(self.cells[item["id"]], index // self.columns, index % self.columns)

    # Content

    def set_state(self, state, suggestions, notes):
        self.state = state
        today = self.page.today()
        self.kicker.setText(t("Stamp card No. {number}", number=f"{state['id']:03d}"))
        self.title.setText(logic.display_title(state, t))
        done, total = state["done"], state["total"]
        self.slots.slots = [(item["number"], bool(item["files"])) for item in state["items"]]
        self.slots.set_slots(self.slots.slots, self.bar_width())
        self.slots.setVisible(bool(total))
        self.progress.setText(t("{done} of {total} ready", done=done, total=total))
        self.progress.setToolTip(t("All in") if total and done == total else t("{count} to go", count=total - done))
        self.deadline.setText(self.page.deadline_text(state, today))
        ready = len(logic.ready_rows(state))
        self.copy.setText(t("Copy {count} ready files", count=ready))
        self.copy.setEnabled(bool(ready))
        self.export.setEnabled(bool(ready))
        self.set_hints(self.page.warning_hints(state))
        alive = {item["id"] for item in state["items"]}
        for item_id in list(self.cells):
            if item_id not in alive:
                discard(self.cells.pop(item_id))
        changed = False
        fresh = []
        for item in state["items"]:
            cell = self.cells.get(item["id"])
            if cell is None:
                cell = self.cells[item["id"]] = ItemCell(self.page, item)
                changed = True
                fresh.append(cell)
            cell.set_item(item, suggestions.get(item["id"], []), notes)
        order = [item["id"] for item in state["items"]]
        if changed or order != getattr(self, "_order", None) or self.columns_for(self.width()) != self.columns:
            self._order = order
            self.place_cells()
        self.grid_holder.setVisible(bool(order))
        self.empty_items.setVisible(not order)
        if fresh and self.isVisible():
            fade_in(fresh)
        self.set_gold(bool(total) and done == total)
        self.update()

    def set_hints(self, hints):
        """hints: (category, sentence, level) per bar."""
        for bar in self.hints:
            discard(bar)
        self.hints = [HintBar(category, sentence, level) for category, sentence, level in hints]
        for bar in self.hints:
            self.warning.layout().addWidget(bar)
            bar.show()
        self.warning.setVisible(bool(self.hints))

    def set_gold(self, shown):
        self.gold_shown = shown
        self.slots.faded = shown  # The gold stamp takes the slots' place.
        self.slots.update()
        self.ink.update()

    def gold_center(self):
        center = self.slots.geometry().center()
        return QPointF(min(center.x(), self.width() - 132), center.y() + 6)

    def show_menu(self):
        state = self.state
        menu = QMenu(self)
        menu.addAction(t("Rename list…"), self.page.rename_list)
        menu.addAction(t("Set exam date…") if is_exam(state) else t("Set deadline…"), self.page.edit_deadline)
        menu.addAction(t("Save as template…"), self.page.save_list_as_template)
        menu.addSeparator()
        menu.addAction(t("Copy as Markdown"), self.page.copy_markdown)
        menu.addAction(t("Export Markdown…"), self.page.export_markdown)
        menu.addSeparator()
        menu.addAction(t("Delete list…"), self.page.delete_list)
        menu.exec(self.more.mapToGlobal(QPoint(0, self.more.height())))
        menu.deleteLater()

    # Painting

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        tear_y = self.tear.geometry().center().y()
        shape = QPainterPath()
        shape.addRoundedRect(box, 12, 12)
        for x in (box.left(), box.right()):
            notch = QPainterPath()
            notch.addEllipse(QPointF(x, tear_y), 10, 10)
            shape = shape.subtracted(notch)
        if theme.is_light():  # White card on paper: a soft shadow and a hairline give it an edge.
            p.setPen(Qt.NoPen)
            p.setBrush(shade(.7))
            p.drawPath(shape.translated(0, 2))
            p.setPen(QPen(QColor(theme.HAIRLINE), 1))
        else:
            p.setPen(Qt.NoPen)
        p.setBrush(QColor(card_fill()))
        p.drawPath(shape)
        pen = QPen(QColor(theme.HAIRLINE_STRONG), 1.2)
        pen.setStyle(Qt.CustomDashLine)
        pen.setDashPattern([3, 4])
        p.setPen(pen)
        p.drawLine(QPointF(box.left() + 16, tear_y), QPointF(box.right() - 16, tear_y))

    def paint_ink(self, p):
        if self.gold_shown:
            fun.draw_stamp(p, self.gold_center(), t("ALL SET"), theme.FUN_GOLD, 28, -9, .95)


# ---------------------------------------------------------------------------
# The rail of lists, and the start screen

class RailCard(QWidget):
    def __init__(self, page, summary):
        super().__init__()
        self.page = page
        self.summary = summary
        self.selected = False
        self.hover = False
        self.setFixedHeight(64)
        self.setCursor(Qt.PointingHandCursor)
        self.feel = Feel(self)

    def enterEvent(self, event):
        self.hover = True
        self.feel.hover(True)

    def leaveEvent(self, event):
        self.hover = False
        self.feel.hover(False)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.feel.press(True)

    def mouseReleaseEvent(self, event):
        if self.feel.pressed:
            self.feel.press(False)
            if self.rect().contains(event.position().toPoint()):
                self.page.select_list(self.summary["id"])

    def contextMenuEvent(self, event):
        self.page.select_list(self.summary["id"])
        self.page.card.show_menu()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = self.feel.box(QRectF(self.rect()).adjusted(0, 2, 0, -2))
        if self.selected or self.feel.lift > .01:
            p.setPen(Qt.NoPen)
            color = QColor(theme.RAISED_HOVER if self.selected else theme.RAISED)
            if not self.selected:
                color.setAlphaF(self.feel.lift)
            p.setBrush(color)
            p.drawRoundedRect(box, 10, 10)
        done, total = self.summary["done"], self.summary["total"]
        complete = bool(total) and done == total
        title = logic.display_title(self.summary, t)
        status = t("All in") if complete else t("{count} to go", count=total - done)
        if self.page.compact:
            self.setToolTip(f"{title}\n{status}")
            paint_ring(p, QPointF(box.center().x(), box.center().y()), 15, done, total, complete)
            return
        self.setToolTip("")
        paint_ring(p, QPointF(26, box.center().y()), 15, done, total, complete)
        p.setFont(fun.font(13))
        p.setPen(QColor(theme.TEXT if self.selected else theme.TEXT_2))
        width = self.width() - 60
        p.drawText(QRectF(52, 12, width, 20), Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(title, Qt.ElideRight, width))
        p.setFont(fun.font(12))
        p.setPen(QColor(theme.FUN_GOLD if complete else theme.TEXT_3))
        p.drawText(QRectF(52, 33, width, 18), Qt.AlignLeft | Qt.AlignVCenter, status)
        days = logic.days_until(self.summary.get("deadline"), self.page.today())
        if days is not None:
            offset = p.fontMetrics().horizontalAdvance(status + " ")
            text = t("{days} days left", days=days) if days > 0 else t("Due today") if days == 0 else t("Past due")
            p.setPen(QColor(theme.WARNING if 0 <= days <= 7 and not complete else theme.TEXT_3))
            p.drawText(QRectF(52 + offset, 33, width - offset, 18), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText("· " + text, Qt.ElideRight, int(width - offset)))


class TemplateTile(QWidget):
    def __init__(self, page, template):
        super().__init__()
        self.page, self.template = page, template
        self.hover = False
        self.setFixedHeight(128)
        self.setMinimumWidth(220)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(template_blurb(template))
        self.feel = Feel(self)

    def enterEvent(self, event):
        self.hover = True
        self.feel.hover(True)

    def leaveEvent(self, event):
        self.hover = False
        self.feel.hover(False)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.feel.press(True)

    def mouseReleaseEvent(self, event):
        if self.feel.pressed:
            self.feel.press(False)
            if self.rect().contains(event.position().toPoint()):
                self.page.new_list(self.template["ref"])

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.addAction(t("Edit template…"), lambda: self.page.edit_template(self.template["ref"]))
        menu.addAction(t("Export…"), lambda: self.page.export_template(self.template["ref"]))
        menu.exec(event.globalPos())
        menu.deleteLater()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        template = self.template
        box = self.feel.box(QRectF(self.rect()).adjusted(1, 3, -1, -3))
        if self.feel.lift > .01:
            self.feel.shadow(p, box, 12)
            fill = self.feel.fill(theme.CARD if theme.is_light() else theme.RAISED)
            fill.setAlphaF(min(1.0, self.feel.lift * 1.2))
            p.setBrush(fill)
        else:
            p.setBrush(Qt.NoBrush)
        pen = QPen(QColor(theme.HAIRLINE_STRONG), 1.2)
        pen.setStyle(Qt.CustomDashLine)
        pen.setDashPattern([5, 4])
        p.setPen(pen if self.feel.lift < .5 else Qt.NoPen)
        p.drawRoundedRect(box, 12, 12)
        count = len(template["items"])
        x = box.left() + 18
        badge = t("Mine") if not template.get("builtin") else t("Edited") if template.get("overridden") else ""
        room = box.width() - 36 - (fun_width(badge) + 10 if badge else 0)
        for index in range(min(count, 9, max(1, int(room // 19))) or 1):
            center = QPointF(x + index * 19 + 7, box.top() + 24)
            dash = QPen(QColor(theme.HAIRLINE_STRONG), 1.1)
            dash.setStyle(Qt.CustomDashLine)
            dash.setDashPattern([2, 2])
            p.setPen(dash)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(center, 7, 7)
            if not count:
                p.setPen(QPen(QColor(theme.TEXT_3), 1.2))
                p.drawLine(center + QPointF(-3, 0), center + QPointF(3, 0))
                p.drawLine(center + QPointF(0, -3), center + QPointF(0, 3))
        if badge:
            p.setFont(fun.font(11))
            width = p.fontMetrics().horizontalAdvance(badge) + 14
            pill = QRectF(box.right() - width - 14, box.top() + 15, width, 18)
            p.setPen(QPen(QColor(theme.ACCENT), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(pill, 9, 9)
            p.drawText(pill, Qt.AlignCenter, badge)
        elif self.hover and count:
            fun.draw_stamp(p, QPointF(box.right() - 44, box.top() + 30), t("GOT IT"), theme.FUN_RED, 11, -14, .85)
        p.setPen(QColor(theme.TEXT))
        p.setFont(fun.font(15))
        width = int(box.width() - 36)
        p.drawText(QRectF(x, box.top() + 44, width, 24), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(logic.template_title(template, t), Qt.ElideRight, width))
        p.setPen(QColor(theme.TEXT_3))
        p.setFont(fun.font(12))
        p.drawText(QRectF(x, box.top() + 70, width, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(template_blurb(template), Qt.ElideRight, width))
        if count:
            p.drawText(QRectF(x, box.bottom() - 24, width, 18), Qt.AlignLeft | Qt.AlignVCenter, template_meta(template))


def fun_width(text, size=11):
    """How wide a badge is, before there is a painter to ask."""
    from PySide6.QtGui import QFontMetrics
    return QFontMetrics(fun.font(size)).horizontalAdvance(text) + 14


def template_blurb(template):
    if template.get("note"):
        return template["note"]
    return t(template["blurb"]) if template.get("blurb") else ""


def template_meta(template):
    parts = [t("{count} items", count=len(template["items"]))]
    if template.get("year"):
        parts.insert(0, template["year"])
    return " · ".join(parts)


class HeroCard(QWidget):
    """A small tilted stamp card, to show what a list will look like before there is one."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(380, 170)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2)
        p.rotate(-3)
        box = QRectF(-170, -66, 340, 132)
        tear = box.top() + 40
        shape = QPainterPath()
        shape.addRoundedRect(box, 12, 12)
        for x in (box.left(), box.right()):
            notch = QPainterPath()
            notch.addEllipse(QPointF(x, tear), 8, 8)
            shape = shape.subtracted(notch)
        p.setBrush(QColor(card_fill()))
        p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1))
        p.drawPath(shape)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.HAIRLINE_STRONG))
        p.drawRoundedRect(QRectF(box.left() + 18, box.top() + 14, 86, 7), 3, 3)
        p.setBrush(QColor(theme.HAIRLINE))
        p.drawRoundedRect(QRectF(box.left() + 18, box.top() + 26, 54, 5), 2, 2)
        dash = QPen(QColor(theme.HAIRLINE_STRONG), 1)
        dash.setStyle(Qt.CustomDashLine)
        dash.setDashPattern([3, 3])
        p.setPen(dash)
        p.drawLine(QPointF(box.left() + 14, tear), QPointF(box.right() - 14, tear))
        for index in range(4):
            center = QPointF(box.right() - 22 - (3 - index) * 20, box.top() + 20)
            if index < 3:
                p.setPen(QPen(QColor(theme.FUN_RED), 1.3))
                p.setBrush(ink(40))
            else:
                p.setPen(dash)
                p.setBrush(Qt.NoBrush)
            p.drawEllipse(center, 7, 7)
        for index in range(3):
            cell = QRectF(box.left() + 16 + index * 104, tear + 14, 96, 64)
            if index < 2:
                p.setPen(QPen(QColor(theme.HAIRLINE), 1))
                p.setBrush(QColor(theme.RAISED))
            else:
                p.setPen(dash)
                p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(cell, 7, 7)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.HAIRLINE_STRONG if index < 2 else theme.HAIRLINE))
            p.drawRoundedRect(QRectF(cell.left() + 10, cell.top() + 12, 48, 5), 2, 2)
            if index < 2:
                p.setBrush(QColor(theme.RAISED_HOVER))
                p.drawRoundedRect(QRectF(cell.left() + 10, cell.top() + 26, 18, 24), 2, 2)
                fun.draw_stamp(p, QPointF(cell.right() - 30, cell.top() + 40), t("GOT IT"), theme.FUN_RED, 10, -14 + index * 5, .9)
            else:
                p.setPen(QColor(theme.TEXT_3))
                p.setFont(fun.font(11))
                p.drawText(cell.adjusted(10, 22, -6, -6), Qt.AlignLeft | Qt.AlignVCenter, t(SHY[0]))


class StartView(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 16, 0, 24)
        outer.setSpacing(10)
        outer.addStretch(1)
        outer.addWidget(HeroCard(), 0, Qt.AlignHCenter)
        outer.addSpacing(8)
        heading = text_label(t("Collect your documents on one card"), "title")
        heading.setAlignment(Qt.AlignHCenter)
        outer.addWidget(heading)
        hint = text_label(t("Pick a template. Likely files are suggested from your archive, and nothing is filled until you choose it."), "hint", wrap=True)
        hint.setAlignment(Qt.AlignHCenter)
        outer.addWidget(hint)
        outer.addSpacing(18)
        row = QHBoxLayout()
        row.addStretch(1)
        self.holder = QWidget()
        self.holder.setMaximumWidth(860)
        self.grid = QGridLayout(self.holder)
        self.grid.setSpacing(8)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.tiles = []
        row.addWidget(self.holder, 6)
        row.addStretch(1)
        outer.addLayout(row)
        links = QHBoxLayout()
        links.addStretch(1)
        links.addWidget(push(t("Templates…"), page.manage_templates, glyph="layers"))
        links.addWidget(push(t("Import a template…"), page.import_templates, glyph="import"))
        links.addStretch(1)
        outer.addSpacing(6)
        outer.addLayout(links)
        outer.addStretch(2)
        self.columns = 0

    def set_templates(self, templates):
        """The person's own templates first, then the shipped ones that are not hidden."""
        for tile in self.tiles:
            discard(tile)
        self.tiles = [TemplateTile(self.page, template) for template in templates]
        self.columns = 0
        self.place(3 if self.width() >= 760 or not self.width() else 2)
        if self.isVisible():
            fade_in(self.tiles)

    def place(self, columns):
        if columns == self.columns:
            return
        self.columns = columns
        while self.grid.count():
            self.grid.takeAt(0)
        for index, tile in enumerate(self.tiles):
            self.grid.addWidget(tile, index // columns, index % columns)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place(3 if self.width() >= 760 else 2)


# ---------------------------------------------------------------------------
# Dialogs

class DateDialog(QDialog):
    def __init__(self, parent, title, current):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.choice = None
        self.cleared = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        styled(self.calendar, "QCalendarWidget QWidget {{ alternate-background-color:{RAISED}; }}QCalendarWidget QAbstractItemView {{ background:{BG}; selection-background-color:{ACCENT}; selection-color:{ON_ACCENT}; color:{TEXT}; }}QCalendarWidget QToolButton {{ color:{TEXT}; background:transparent; border:none; padding:4px 8px; }}QCalendarWidget #qt_calendar_navigationbar {{ background:{RAISED}; }}")
        if current:
            self.calendar.setSelectedDate(current)
        layout.addWidget(self.calendar)
        buttons = QHBoxLayout()
        buttons.addWidget(push(t("No date"), self.clear))
        buttons.addStretch(1)
        buttons.addWidget(push(t("Cancel"), self.reject, name="button"))
        buttons.addWidget(push(t("Set date"), self.accept, name="primary"))
        layout.addLayout(buttons)

    def clear(self):
        self.cleared = True
        self.accept()

    def value(self):
        if self.cleared:
            return None
        chosen = self.calendar.selectedDate()
        return dt.date(chosen.year(), chosen.month(), chosen.day())


class ExportDialog(QDialog):
    """Before the copies go out: what their names should start with. The folder is picked next."""

    def __init__(self, parent, state):
        super().__init__(parent)
        self.state = state
        self.setWindowTitle(t("Export copies"))
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        count = len(logic.ready_rows(state))
        layout.addWidget(text_label(t("Copies of the {count} ready files go into a folder you pick. The originals stay where they are.", count=count),
                                    size=13, color=theme.TEXT_2, wrap=True))
        layout.addSpacing(4)
        layout.addWidget(text_label(t("Name prefix (optional)"), size=13, color=theme.TEXT))
        self.field = QLineEdit(state.get("prefix", ""))
        self.field.setPlaceholderText(t("For example, your name"))
        self.field.setToolTip(t("Exported names start with this, such as your name."))
        self.field.textChanged.connect(self.show_example)
        layout.addWidget(self.field)
        self.example = text_label("", size=12, color=theme.TEXT_3, wrap=True)
        layout.addWidget(self.example)
        layout.addSpacing(6)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(push(t("Cancel"), self.reject, name="button"))
        self.go = push(t("Choose a folder and export…"), self.accept, name="primary")
        buttons.addWidget(self.go)
        layout.addLayout(buttons)
        self.show_example()
        self.field.setFocus()

    def prefix(self):
        return self.field.text().strip()

    def show_example(self, *_):
        names = logic.export_names(self.state, t, self.prefix())
        self.example.setText(t("Names look like {name}", name=names[0][1]) if names else "")


class FlowLayout(QLayout):
    """Lays widgets out in lines, wrapping like words: for keyword chips."""

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self.entries = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self.entries.append(item)

    def count(self):
        return len(self.entries)

    def itemAt(self, index):
        return self.entries[index] if 0 <= index < len(self.entries) else None

    def takeAt(self, index):
        return self.entries.pop(index) if 0 <= index < len(self.entries) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for entry in self.entries:
            size = size.expandedTo(entry.minimumSize())
        return size

    def _arrange(self, rect, measure):
        x, y, line = rect.x(), rect.y(), 0
        gap = self.spacing()
        for entry in self.entries:
            hint = entry.sizeHint()
            if x + hint.width() > rect.right() + 1 and line > 0:
                x, y, line = rect.x(), y + line + gap, 0
            if not measure:
                entry.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + gap
            line = max(line, hint.height())
        return y + line - rect.y()


class Chip(QWidget):
    def __init__(self, editor, word):
        super().__init__()
        self.word = word
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 2, 3, 2)
        layout.setSpacing(2)
        layout.addWidget(text_label(word, size=12, color=theme.TEXT_2))
        drop = push("", lambda: editor.remove(word), glyph="x", tip=t("Remove"))
        drop.setFixedSize(20, 20)
        drop.setIconSize(QSize(12, 12))
        drop.setStyleSheet("padding:0; border:none;")
        layout.addWidget(drop)
        self.setObjectName("keywordChip")
        self.setAttribute(Qt.WA_StyledBackground, True)
        styled(self, "QWidget#keywordChip {{ border:1px solid {HAIRLINE_STRONG}; border-radius:12px; background:{RAISED}; }}")


class ChipEditor(QWidget):
    """Keywords as chips: type a word and press Enter (or a comma) to add it, x to take it away."""

    def __init__(self, words):
        super().__init__()
        self.list = list(words)
        self.flow = FlowLayout(self)
        self.entry = QLineEdit()
        self.entry.setPlaceholderText(t("Add a keyword"))
        self.entry.setFixedWidth(150)
        self.entry.returnPressed.connect(self.take_entry)
        self.entry.textEdited.connect(self._split)
        self.build()

    def build(self):
        while self.flow.count():
            entry = self.flow.takeAt(0)
            if entry.widget() and entry.widget() is not self.entry:
                discard(entry.widget())
        for word in self.list:
            self.flow.addWidget(Chip(self, word))
        self.flow.addWidget(self.entry)
        self.updateGeometry()

    def _split(self, text):
        if text and text[-1] in ",，、;；":
            self.entry.setText(text[:-1])
            self.take_entry()

    def take_entry(self):
        word = self.entry.text().strip()
        self.entry.clear()
        if word and word.casefold() not in {other.casefold() for other in self.list} and len(self.list) < logic.LIMITS["keywords"]:
            self.list.append(word[:logic.LIMITS["keyword"]])
            self.build()

    def remove(self, word):
        if word in self.list:
            self.list.remove(word)
            self.build()

    def words(self):
        self.take_entry()
        return list(self.list)


def shown_label(entry):
    """What an item is called on screen: shipped labels are translated, a person's own are kept as typed."""
    custom = entry.get("custom", entry.get("label_custom"))
    return entry["label"] if custom else t(entry["label"])


def shown_note(entry):
    custom = entry.get("custom", entry.get("label_custom"))
    note = entry.get("note") or ""
    return note if custom or not note else t(note)


class ItemEditor(QDialog):
    """Everything about one item: its name, the requirement, what to look for, and what to check."""

    def __init__(self, parent, entry):
        super().__init__(parent)
        self.entry = dict(entry)
        self.setWindowTitle(t("Edit item"))
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 16)
        layout.setSpacing(8)
        layout.addWidget(text_label(t("Item name"), "caption"))
        self.label = QLineEdit(shown_label(entry))
        self.label.setMaxLength(logic.LIMITS["label"])
        layout.addWidget(self.label)
        layout.addSpacing(4)
        layout.addWidget(text_label(t("Requirement"), "caption"))
        self.note = QLineEdit(shown_note(entry))
        self.note.setMaxLength(logic.LIMITS["note"])
        self.note.setPlaceholderText(t("Such as: issued in the last 3 months, 2 copies, JPG under 200 KB on blue"))
        layout.addWidget(self.note)
        layout.addSpacing(4)
        layout.addWidget(text_label(t("Keywords to look for in names and text"), "caption"))
        self.keywords = ChipEditor(entry.get("keywords", []))
        layout.addWidget(self.keywords)
        layout.addSpacing(4)
        self.validity = QCheckBox(t("Check the validity date"))
        self.validity.setChecked(bool(entry.get("check_validity", True)))
        layout.addWidget(self.validity)
        self.stamp = QCheckBox(t("Check for a stamp"))
        self.stamp.setChecked(bool(entry.get("check_stamp")))
        layout.addWidget(self.stamp)
        layout.addStretch(1)
        layout.addSpacing(8)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(push(t("Cancel"), self.reject, name="button"))
        self.save = push(t("Save"), self.accept, name="primary")
        buttons.addWidget(self.save)
        layout.addLayout(buttons)
        self.label.textChanged.connect(lambda text: self.save.setEnabled(bool(text.strip())))

    def value(self):
        """The edited item. A shipped label and note left as they were stay shipped, so they follow the language."""
        label, note = self.label.text().strip(), self.note.text().strip()
        was_custom = bool(self.entry.get("custom", self.entry.get("label_custom")))
        unchanged = not was_custom and label == shown_label(self.entry) and note == shown_note(self.entry)
        return {"label": self.entry["label"] if unchanged else label,
                "note": (self.entry.get("note") or "") if unchanged else note,
                "custom": not unchanged, "keywords": self.keywords.words(),
                "check_validity": self.validity.isChecked(), "check_stamp": self.stamp.isChecked(),
                "patterns": self.entry.get("patterns", [])}


class TemplateEditor(QDialog):
    """A template's name, year, note, deadline and items, in order."""

    def __init__(self, parent, template):
        super().__init__(parent)
        self.template = dict(template)
        self.items = [dict(entry) for entry in template.get("items", [])]
        self.setWindowTitle(t("Edit template"))
        self.setMinimumSize(620, 600)
        styled(self, "QDateEdit, QSpinBox {{ background:{RAISED}; color:{TEXT}; border:1px solid {HAIRLINE}; border-radius:6px; padding:4px 8px; }}QDateEdit::drop-down, QSpinBox::up-button, QSpinBox::down-button {{ border:none; width:16px; }}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 16)
        layout.setSpacing(8)
        top = QGridLayout()
        top.setHorizontalSpacing(10)
        top.setVerticalSpacing(6)
        top.addWidget(text_label(t("Template name"), "caption"), 0, 0)
        top.addWidget(text_label(t("Year"), "caption"), 0, 1)
        self.name = QLineEdit(logic.template_title(template, t))
        self.name.setMaxLength(logic.LIMITS["name"])
        top.addWidget(self.name, 1, 0)
        self.year = QLineEdit(template.get("year", ""))
        self.year.setMaxLength(logic.LIMITS["year"])
        self.year.setPlaceholderText("2027")
        self.year.setFixedWidth(110)
        top.addWidget(self.year, 1, 1)
        top.setColumnStretch(0, 1)
        layout.addLayout(top)
        layout.addWidget(text_label(t("Note"), "caption"))
        self.note = QLineEdit(template.get("note", ""))
        self.note.setMaxLength(logic.LIMITS["note"])
        self.note.setPlaceholderText(t("Such as where the requirements come from"))
        layout.addWidget(self.note)
        when = QHBoxLayout()
        when.setSpacing(8)
        when.addWidget(text_label(t("Deadline"), "caption"))
        self.mode = QComboBox()
        self.mode.addItems([t("No date"), t("A fixed date"), t("Days after the list is made")])
        when.addWidget(self.mode)
        self.date = QDateEdit()
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("yyyy-MM-dd")
        fixed = logic._date(template.get("deadline"))
        self.date.setDate(fixed or dt.date.today() + dt.timedelta(days=30))
        when.addWidget(self.date)
        self.days = QSpinBox()
        self.days.setRange(0, 3650)
        self.days.setValue(int(template.get("deadline_days") or 14))
        self.days.setSuffix(t(" days"))
        when.addWidget(self.days)
        when.addStretch(1)
        layout.addLayout(when)
        self.mode.currentIndexChanged.connect(self._mode)
        self.mode.setCurrentIndex(1 if fixed else 2 if template.get("deadline_days") is not None else 0)
        self._mode()
        self.course = QCheckBox(t("Ask for a course name when a list is made"))
        self.course.setChecked(bool(template.get("asks_course")))
        layout.addWidget(self.course)
        layout.addSpacing(6)
        head = QHBoxLayout()
        head.addWidget(text_label(t("Items"), size=14, color=theme.TEXT))
        head.addStretch(1)
        head.addWidget(text_label(t("Drag to reorder"), "caption"))
        layout.addLayout(head)
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setDefaultDropAction(Qt.MoveAction)
        styled(self.list, "QListWidget {{ border:1px solid {HAIRLINE}; border-radius:8px; padding:4px; }}QListWidget::item {{ padding:7px 6px; border-bottom:1px solid {HAIRLINE}; }}QListWidget::item:selected {{ background:{RAISED_HOVER}; color:{TEXT}; }}")
        self.list.itemDoubleClicked.connect(lambda *_: self.edit_selected())
        self.list.model().rowsMoved.connect(lambda *_: self._take_order())
        layout.addWidget(self.list, 1)
        tools = QHBoxLayout()
        tools.setSpacing(4)
        tools.addWidget(push(t("Add item"), self.add, glyph="plus"))
        tools.addWidget(push(t("Edit"), self.edit_selected, glyph="edit"))
        tools.addWidget(push("", lambda: self.shift(-1), glyph="up", tip=t("Move up")))
        tools.addWidget(push("", lambda: self.shift(1), glyph="down", tip=t("Move down")))
        tools.addStretch(1)
        tools.addWidget(push(t("Remove"), self.remove, glyph="trash"))
        layout.addLayout(tools)
        layout.addWidget(text_label(t("Lists already made from this template stay as they are."), "caption"))
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(push(t("Cancel"), self.reject, name="button"))
        self.save = push(t("Save template"), self.accept, name="primary")
        buttons.addWidget(self.save)
        layout.addLayout(buttons)
        self.name.textChanged.connect(lambda text: self.save.setEnabled(bool(text.strip())))
        self.fill()

    def _mode(self, *_):
        self.date.setVisible(self.mode.currentIndex() == 1)
        self.days.setVisible(self.mode.currentIndex() == 2)

    def fill(self, select=None):
        self.list.clear()
        for number, entry in enumerate(self.items, 1):
            checks = [t("validity") if entry.get("check_validity", True) else "", t("stamp") if entry.get("check_stamp") else ""]
            second = " · ".join(part for part in (shown_note(entry), *checks) if part)
            row = QListWidgetItem(f"{number:02d}   {shown_label(entry)}" + (f"\n       {second}" if second else ""))
            row.setData(Qt.UserRole, id(entry))
            self.list.addItem(row)
        if select is not None and self.items:
            self.list.setCurrentRow(max(0, min(select, len(self.items) - 1)))

    def _take_order(self):
        by_id = {id(entry): entry for entry in self.items}
        self.items = [by_id[self.list.item(row).data(Qt.UserRole)] for row in range(self.list.count())]
        QTimer.singleShot(0, lambda: self.fill(self.list.currentRow()))

    def add(self):
        if len(self.items) >= logic.LIMITS["items"]:
            return
        dialog = ItemEditor(self, {"label": "", "note": "", "custom": True, "keywords": [], "check_validity": True, "check_stamp": False})
        if dialog.exec() and dialog.label.text().strip():
            entry = dialog.value()
            entry["keywords"] = entry["keywords"] or logic.label_keywords(entry["label"])
            self.items.append(entry)
            self.fill(len(self.items) - 1)

    def edit_selected(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.items):
            dialog = ItemEditor(self, self.items[row])
            if dialog.exec():
                self.items[row] = dialog.value()
                self.fill(row)

    def shift(self, step):
        row = self.list.currentRow()
        target = row + step
        if 0 <= row < len(self.items) and 0 <= target < len(self.items):
            self.items[row], self.items[target] = self.items[target], self.items[row]
            self.fill(target)

    def remove(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.items):
            del self.items[row]
            self.fill(row)

    def value(self):
        template = dict(self.template)
        name = self.name.text().strip()
        if template.get("builtin") and not template.get("name_custom") and name == logic.template_title(self.template, t):
            template["name_custom"] = False
        else:
            template["name"], template["name_custom"] = name, True
        template["year"] = self.year.text().strip()
        template["note"] = self.note.text().strip()
        mode = self.mode.currentIndex()
        chosen = self.date.date()
        template["deadline"] = dt.date(chosen.year(), chosen.month(), chosen.day()).isoformat() if mode == 1 else ""
        template["deadline_days"] = self.days.value() if mode == 2 else None
        template["asks_course"] = self.course.isChecked()
        template["items"] = self.items
        return template


class TemplateRow(QWidget):
    def __init__(self, manager, template):
        super().__init__()
        self.template = template
        page = manager.page
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(6)
        words = QVBoxLayout()
        words.setSpacing(2)
        title = ElidedLabel(logic.template_title(template, t), 14, theme.TEXT_3 if template.get("hidden") else theme.TEXT, Qt.ElideRight)
        words.addWidget(title)
        state = t("Mine") if not template.get("builtin") else t("Hidden") if template.get("hidden") else \
            t("Shipped, edited") if template.get("overridden") else t("Shipped")
        words.addWidget(ElidedLabel(" · ".join(part for part in (state, template_meta(template), template.get("note", "")) if part),
                                    12, theme.TEXT_3, Qt.ElideRight))
        layout.addLayout(words, 1)
        ref = template["ref"]
        layout.addWidget(push(t("Edit"), lambda: manager.run(page.edit_template, ref), glyph="edit"))
        layout.addWidget(push(t("Export…"), lambda: page.export_template(ref), glyph="export"))
        if template.get("builtin"):
            if template.get("overridden"):
                layout.addWidget(push(t("Restore default"), lambda: manager.run(page.restore_template, ref)))
            layout.addWidget(push(t("Show") if template.get("hidden") else t("Hide"),
                                  lambda: manager.run(page.hide_template, ref, not template.get("hidden"))))
        else:
            layout.addWidget(push(t("Delete…"), lambda: manager.run(page.delete_template, ref), glyph="trash"))


class TemplateManager(QDialog):
    """Every template in one place: shipped ones to edit, hide or restore; one's own to edit, share or delete."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setWindowTitle(t("Templates"))
        self.setMinimumSize(720, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 16)
        layout.setSpacing(10)
        head = QHBoxLayout()
        heading = text_label(t("Templates"), "title")
        head.addWidget(heading)
        head.addStretch(1)
        head.addWidget(push(t("New template"), lambda: self.run(page.new_template), glyph="plus", name="button"))
        head.addWidget(push(t("Import…"), lambda: self.run(page.import_templates), glyph="import", name="button"))
        layout.addLayout(head)
        layout.addWidget(text_label(t("Requirements change each year and by place. Edit any template, or share one as a file."), "hint", wrap=True))
        self.rows_holder = QWidget()
        self.rows_holder.setObjectName("holder")
        self.rows = QVBoxLayout(self.rows_holder)
        self.rows.setContentsMargins(0, 0, 8, 0)
        self.rows.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.rows_holder)
        layout.addWidget(scroll, 1)
        foot = QHBoxLayout()
        foot.addWidget(text_label(t("Drop a .checklist.json file here to import it."), "caption"))
        foot.addStretch(1)
        foot.addWidget(push(t("Done"), self.accept, name="primary"))
        layout.addLayout(foot)
        self.setAcceptDrops(True)
        self.fill()

    def fill(self):
        while self.rows.count():
            entry = self.rows.takeAt(0)
            if entry.widget():
                discard(entry.widget())
        own = [entry for entry in logic.templates(self.page.core) if not entry.get("builtin")]
        shipped = [entry for entry in logic.templates(self.page.core) if entry.get("builtin")]
        for heading, group in ((t("My templates"), own), (t("Shipped templates"), shipped)):
            if not group:
                continue
            label = text_label(heading, "section")
            label.setContentsMargins(4, 12, 0, 4)
            self.rows.addWidget(label)
            for template in group:
                self.rows.addWidget(TemplateRow(self, template))
                line = QWidget()
                line.setFixedHeight(1)
                styled(line, "background:{HAIRLINE};")
                self.rows.addWidget(line)
        self.rows.addStretch(1)

    def run(self, action, *args):
        """Runs a page action from here, then shows the list as it now is."""
        result = action(*args, parent=self)
        self.fill()
        return result

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(is_template_file(url.toLocalFile()) for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if is_template_file(url.toLocalFile())]
        if paths:
            event.acceptProposedAction()
            QTimer.singleShot(0, lambda: self.run(self.page.import_templates, paths))


class PickDialog(QDialog):
    """Search the archive for a file to put in a slot."""

    def __init__(self, parent, core, item_label, query):
        super().__init__(parent)
        self.core = core
        self.setWindowTitle(t("Pick a file for {item}", item=item_label))
        self.setMinimumSize(520, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        self.search = QLineEdit(query)
        self.search.setPlaceholderText(t("Search names and words in files"))
        layout.addWidget(self.search)
        self.results = QListWidget()
        styled(self.results, "QListWidget::item {{ padding:6px 4px; border-bottom:1px solid {HAIRLINE}; }}QListWidget::item:selected {{ background:{RAISED_HOVER}; color:{TEXT}; }}")
        layout.addWidget(self.results, 1)
        self.none = text_label(t("No files match."), "caption")
        layout.addWidget(self.none)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(push(t("Cancel"), self.reject, name="button"))
        self.ok = push(t("Use the selected file"), self.accept, name="primary")
        buttons.addWidget(self.ok)
        layout.addLayout(buttons)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(140)
        self.timer.timeout.connect(self.run)
        self.search.textChanged.connect(lambda *_: self.timer.start())
        self.search.returnPressed.connect(self.accept)
        self.results.itemDoubleClicked.connect(lambda *_: self.accept())
        self.run()

    def run(self):
        self.results.clear()
        rows = self.core.search_page(query=self.search.text(), limit=80)["rows"]
        for row in rows:
            folder = str(Path(row.get("relative_path", "")).parent)
            entry = QListWidgetItem(f"{row['name']}\n{folder if folder != '.' else ''}".strip())
            entry.setData(Qt.UserRole, row["id"])
            entry.setToolTip(row.get("relative_path", ""))
            self.results.addItem(entry)
        if rows:
            self.results.setCurrentRow(0)
        self.none.setVisible(not rows)
        self.ok.setEnabled(bool(rows))

    def value(self):
        entry = self.results.currentItem()
        return entry.data(Qt.UserRole) if entry else None


# ---------------------------------------------------------------------------
# The page

class Page(StudyPage):
    key = "checklist"
    title = "Checklists"
    glyph = "check"

    def __init__(self, host, parent=None):
        super().__init__(host, parent)
        self.current_id = None
        self.state = None
        self.summaries = []
        self.wobbled = set()
        self.cache = {}
        self.cache_key = None
        self.fixed_today = None  # Tests and screenshots pin the date.
        self.manager = None
        self.editor = None
        self.export_dialog = None
        self.setAcceptDrops(True)  # A template file dropped anywhere on the page is imported.
        self.compact = False  # A narrow page shows the lists as rings only.
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(0)

        self.rail = QWidget()
        self.rail.setFixedWidth(214)
        rail = QVBoxLayout(self.rail)
        rail.setContentsMargins(0, 0, 14, 0)
        rail.setSpacing(4)
        self.new_button = push(t("New checklist"), self.show_new_menu, glyph="plus")
        self.new_button.setStyleSheet("text-align:left; padding:7px 9px;")
        rail.addWidget(self.new_button)
        self.templates_button = push(t("Templates…"), self.manage_templates, glyph="layers")
        self.templates_button.setStyleSheet("text-align:left; padding:7px 9px;")
        rail.addWidget(self.templates_button)
        rail.addSpacing(6)
        self.rail_list = QVBoxLayout()
        self.rail_list.setSpacing(2)
        rail.addLayout(self.rail_list)
        rail.addStretch(1)
        self.rail_scroll = QScrollArea()
        self.rail_scroll.setWidgetResizable(True)
        self.rail_scroll.setWidget(self.rail)
        self.rail_scroll.setFixedWidth(226)
        self.rail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rail.setObjectName("holder")
        layout.addWidget(self.rail_scroll)

        self.stack = QStackedWidget()
        self.start = StartView(self)
        self.start.setObjectName("holder")
        # On a short window the templates scroll rather than squeeze into each other.
        self.start_scroll = QScrollArea()
        self.start_scroll.setWidgetResizable(True)
        self.start_scroll.setWidget(self.start)
        self.start_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.stack.addWidget(self.start_scroll)
        self.card = StampCard(self)
        holder = QWidget()
        holder.setObjectName("holder")
        column = QVBoxLayout(holder)
        column.setContentsMargins(4, 0, 18, 24)
        column.addWidget(self.card)
        column.addStretch(1)
        self.card_scroll = QScrollArea()
        self.card_scroll.setWidgetResizable(True)
        self.card_scroll.setWidget(holder)
        self.card_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.stack.addWidget(self.card_scroll)
        layout.addWidget(self.stack, 1)
        self.rail_cards = []
        covers = getattr(host, "covers", None)
        if covers is not None and hasattr(covers, "ready"):
            covers.ready.connect(self.update_covers)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 820
        if compact != self.compact:
            self.compact = compact
            self.rail.setFixedWidth(52 if compact else 214)
            self.rail_scroll.setFixedWidth(64 if compact else 226)
            self.new_button.setText("" if compact else t("New checklist"))
            self.new_button.setToolTip(t("New checklist") if compact else "")
            self.templates_button.setText("" if compact else t("Templates…"))
            self.templates_button.setToolTip(t("Templates…") if compact else "")
            for card in self.rail_cards:
                card.update()

    # Helpers

    @property
    def core(self):
        return self.host.core

    def today(self):
        return self.fixed_today or dt.date.today()

    def label_of(self, item):
        return logic.display_label(item, t)

    def deadline_text(self, state, today):
        deadline = logic._date(state.get("deadline"))
        exam = is_exam(state)
        if not deadline:
            return t("Set the exam date") if exam else t("Set a deadline")
        days = (deadline - today).days
        when = date_text(deadline, today)
        if days > 0:
            return t("Exam {date} · {days} days left" if exam else "Deadline {date} · {days} days left", date=when, days=days)
        return t(("Exam {date} · today" if exam else "Deadline {date} · today") if days == 0 else
                 ("Exam {date} · passed" if exam else "Deadline {date} · passed"), date=when)

    def expiry_notes(self, state):
        """For each filled file: its validity tag and any other note, worked out once per refresh."""
        today = self.today()
        ids = [row["id"] for item in state["items"] for row in item["files"]]
        bodies = self.core.bodies(ids) if ids else {}
        notes, warnings = {}, {"expired": [], "before_deadline": []}
        for item in state["items"]:
            for row in item["files"]:
                body = bodies.get(row["id"], "")
                found = notes.setdefault(row["id"], [])
                status = logic.expiry_status(logic.parse_expiry(body), today, state.get("deadline")) if item.get("check_validity", 1) else None
                if status:
                    when = date_text(status["date"], today)
                    if status["state"] == "expired":
                        text, level = t("Expired {days} days ago", days=-status["days"]), "bad"
                    elif status["state"] == "before_deadline":
                        phrase = "Expires {date}, {days} days before the exam" if is_exam(state) else "Expires {date}, {days} days before the deadline"
                        text, level = t(phrase, date=when, days=status["margin"]), "warn"
                    elif status["days"] == 0:
                        text, level = t("Expires today"), "warn"
                    else:
                        text, level = t("Valid until {date} · {days} days left", date=when, days=status["days"]), "warn" if status["state"] == "soon" else "ok"
                    key = (item["id"], row["id"], status["state"])
                    wobble = level != "ok" and key not in self.wobbled
                    if wobble:
                        self.wobbled.add(key)
                    found.append(("tag", (text, level, wobble)))
                    if status["state"] in warnings:
                        warnings[status["state"]].append(self.label_of(item))  # What to do about it is said once, in the card's hint bar.
                if logic.needs_missing(item, row, body):
                    found.append(("note", t("No stamp mentioned. Check this copy has one.")))
                if row.get("missing"):
                    found.append(("note", t("Not where it was. Pick it again or connect its disk.")))
        self.warnings = warnings
        return notes

    def warning_hints(self, state):
        """The card's hint bars: which files run out before the date, and which already have. (category, sentence, level)"""
        hints = []
        warnings = getattr(self, "warnings", {})
        join = t(", ").join
        if warnings.get("before_deadline"):
            hints.append((t("Runs out before the exam") if is_exam(state) else t("Runs out before the deadline"),
                          t("{items}: get a fresh copy before you hand it in.", items=join(dict.fromkeys(warnings["before_deadline"]))), "warn"))
        if warnings.get("expired"):
            hints.append((t("Already expired"),
                          t("{items}: swap in one that is still valid.", items=join(dict.fromkeys(warnings["expired"]))), "bad"))
        return hints

    def suggestions(self, state):
        stats = self.core.stats()
        key = (stats["total"], stats["last_scan"], stats["size"])
        if key != self.cache_key:
            self.cache, self.cache_key = {}, key
        used = {row["id"] for item in state["items"] for row in item["files"]}
        found = {}
        for item in state["items"]:
            if not item["files"]:
                found[item["id"]] = logic.suggest(self.core, item, course=state.get("course", ""), exclude=used, cache=self.cache)
        return found

    # StudyPage

    def refresh(self):
        logic.ensure_schema(self.core)
        self.summaries = logic.lists(self.core)
        ids = [summary["id"] for summary in self.summaries]
        if self.current_id not in ids:
            self.current_id = ids[-1] if ids else None
        self.build_rail()
        if self.current_id is None:
            self.state = None
            self.start.set_templates(logic.templates(self.core, include_hidden=False))
            self.stack.setCurrentWidget(self.start_scroll)
            self.rail_scroll.setVisible(False)
        else:
            self.rail_scroll.setVisible(True)
            self.stack.setCurrentWidget(self.card_scroll)
            self.load()
        self.host.set_page_caption(self.caption())

    def apply_theme(self):
        """After the palette switches: redo the stylesheets and icons that hold colours, then the card's contents."""
        rethemed()
        if self.state:
            self.load()  # Suggestion reasons and file covers are made with the colours in them.
        elif self.stack.currentWidget() is self.start_scroll:
            self.start.set_templates(logic.templates(self.core, include_hidden=False))
        for widget in (self, *self.findChildren(QWidget)):
            widget.update()

    def caption(self):
        if not self.state:
            return ""
        return t("{done} of {total} ready", done=self.state["done"], total=self.state["total"])

    def load(self):
        self.state = logic.get_list(self.core, self.current_id)
        if self.state is None:
            return
        notes = self.expiry_notes(self.state)
        self.card.set_state(self.state, self.suggestions(self.state), notes)

    def build_rail(self):
        while self.rail_list.count():
            entry = self.rail_list.takeAt(0)
            if entry.widget():
                discard(entry.widget())
        self.rail_cards = []
        for summary in self.summaries:
            card = RailCard(self, summary)
            card.selected = summary["id"] == self.current_id
            self.rail_list.addWidget(card)
            self.rail_cards.append(card)

    def update_rail(self):
        self.summaries = logic.lists(self.core)
        by_id = {summary["id"]: summary for summary in self.summaries}
        for card in self.rail_cards:
            card.summary = by_id.get(card.summary["id"], card.summary)
            card.selected = card.summary["id"] == self.current_id
            card.update()

    def update_covers(self):
        if not self.isVisible():
            return
        for cell in self.card.cells.values():
            for chip in cell.findChildren(FileChip):
                if not chip.isHidden():
                    chip.load_cover()

    def after_change(self):
        self.load()
        self.update_rail()
        self.host.set_page_caption(self.caption())

    # Lists

    def show_new_menu(self):
        menu = QMenu(self)
        shown = logic.templates(self.core, include_hidden=False)
        for index, template in enumerate(shown):
            if index and template.get("builtin") and not shown[index - 1].get("builtin"):
                menu.addSeparator()
            menu.addAction(logic.template_title(template, t), lambda ref=template["ref"]: self.new_list(ref))
        menu.addSeparator()
        menu.addAction(t("Templates…"), self.manage_templates)
        menu.addAction(t("Import a template…"), self.import_templates)
        menu.exec(self.new_button.mapToGlobal(QPoint(0, self.new_button.height())))
        menu.deleteLater()

    def new_list(self, template, course=None):
        """A list copied from a template. A template that asks for a course asks for it here."""
        spec = logic.get_template(self.core, template)
        if spec is None:
            return None
        title = None
        if spec.get("asks_course"):
            if course is None:
                course, ok = QInputDialog.getText(self, logic.template_title(spec, t), t("Which course is this pack for?"))
                if not ok:
                    return None
            course = (course or "").strip()
            if course:
                title = (t("{course} review pack", course=course) if spec.get("builtin") == "course_pack" and not spec.get("name_custom")
                         else t("{name} · {course}", name=logic.template_title(spec, t), course=course))
        self.current_id = logic.create_list(self.core, spec["ref"], title=title, course=course or "", today=self.today())
        self.refresh()
        return self.current_id

    # Templates

    def manage_templates(self):
        self.manager = TemplateManager(self)
        self.manager.exec()
        self.manager = None
        self.refresh()

    def _target(self, parent):
        return parent or getattr(self, "manager", None) or self

    def edit_template(self, ref=None, parent=None, template=None):
        """Opens the editor; saving a shipped template keeps it as the person's own version."""
        template = template or logic.get_template(self.core, ref)
        if template is None:
            return None
        dialog = TemplateEditor(self._target(parent), template)
        self.editor = dialog
        try:
            if not dialog.exec():
                return None
            saved = logic.save_template(self.core, dialog.value())
        finally:
            self.editor = None
        self.cheer(parent, t("Template saved"))
        self.refresh()
        return saved

    def new_template(self, parent=None):
        blank = {"ref": None, "builtin": None, "id": None, "name": logic.unique_name(self.core, t("My template"), t), "name_custom": True,
                 "year": str(self.today().year), "note": "", "asks_course": False, "deadline": "", "deadline_days": None, "items": []}
        return self.edit_template(parent=parent, template=blank)

    def save_list_as_template(self, parent=None):
        if not self.state:
            return None
        ref = logic.template_from_list(self.core, self.current_id, t)
        self.cheer(parent, t("Template saved"))
        if ref:
            self.edit_template(ref, parent)
        return ref

    def restore_template(self, key, parent=None):
        logic.restore_default(self.core, key)
        self.refresh()

    def hide_template(self, key, hidden=True, parent=None):
        logic.set_hidden(self.core, key, hidden)
        self.refresh()

    def delete_template(self, ref, parent=None):
        template = logic.get_template(self.core, ref)
        if template is None or template.get("builtin"):
            return False
        answer = QMessageBox.question(self._target(parent), t("Delete this template?"),
                                      t("{name} goes away. Lists made from it stay as they are.", name=logic.template_title(template, t)))
        if answer != QMessageBox.Yes:
            return False
        logic.delete_template(self.core, ref)
        self.refresh()
        return True

    def export_template(self, ref, folder=None, parent=None):
        template = logic.get_template(self.core, ref)
        if template is None:
            return None
        folder = folder or QFileDialog.getExistingDirectory(self._target(parent), t("Choose a folder for the template"))
        if not folder:
            return None
        try:
            path = logic.export_template(template, folder, t, self.today())
        except OSError as error:
            QMessageBox.warning(self._target(parent), t("Could not save the template"), str(error))
            return None
        self.host.show_status(t("Template saved as {name}", name=path.name), 6)
        return path

    def import_templates(self, paths=None, parent=None):
        """Templates from files: each is checked first, and a bad one changes nothing and says why."""
        if not paths:
            chosen, _ = QFileDialog.getOpenFileNames(self._target(parent), t("Import a template"), "", t("Checklist templates (*.json)"))
            paths = chosen
        added = []
        for path in paths or []:
            try:
                added.append(logic.import_template(self.core, path, t))
            except logic.TemplateError as error:
                QMessageBox.warning(self._target(parent), t("Could not import {file}", file=Path(path).name), t(error.message, **error.values))
        if added:
            self.cheer(parent, t("Template saved"))
            self.host.show_status(t("{count} templates imported", count=len(added)), 5)
            self.refresh()
        return added

    def cheer(self, parent, text):
        """A gold stamp where the person is looking; it never waits for anything."""
        target = self._target(parent)
        if target is self:
            target = self.start if self.stack.currentWidget() is self.start_scroll else self.card
        fun.stamp(target, text, color=theme.FUN_GOLD, size=18, angle=-8)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(is_template_file(url.toLocalFile()) for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if is_template_file(url.toLocalFile())]
        if paths:
            event.acceptProposedAction()
            QTimer.singleShot(0, lambda: self.import_templates(paths))

    def select_list(self, list_id):
        if list_id == self.current_id:
            return
        self.current_id = list_id
        for card in self.rail_cards:
            card.selected = card.summary["id"] == list_id
            card.update()
        self.load()
        self.card_scroll.verticalScrollBar().setValue(0)
        self.host.set_page_caption(self.caption())

    def rename_list(self):
        if not self.state:
            return
        text, ok = QInputDialog.getText(self, t("Rename list"), t("List name"), text=logic.display_title(self.state, t))
        if ok and text.strip():
            logic.rename_list(self.core, self.current_id, text)
            self.after_change()

    def edit_deadline(self):
        if not self.state:
            return
        current = logic._date(self.state.get("deadline"))
        dialog = DateDialog(self, t("Exam date") if is_exam(self.state) else t("Deadline"), current)
        if dialog.exec():
            self.set_deadline(dialog.value())

    def set_deadline(self, moment):
        logic.set_deadline(self.core, self.current_id, moment)
        self.after_change()

    def set_prefix(self, text):
        if self.state and text.strip() != self.state.get("prefix", ""):
            logic.set_prefix(self.core, self.current_id, text)
            self.state["prefix"] = text.strip()

    def delete_list(self):
        if not self.state:
            return
        answer = QMessageBox.question(self, t("Delete this list?"), t("The list goes away. Your files stay where they are."))
        if answer == QMessageBox.Yes:
            logic.delete_list(self.core, self.current_id)
            self.current_id = None
            self.refresh()

    # Items

    def add_item(self):
        if not self.state:
            return
        text, ok = QInputDialog.getText(self, t("Add an item"), t("What do you need to hand in?"))
        if ok and text.strip():
            logic.add_item(self.core, self.current_id, text)
            self.after_change()

    def rename_item(self, item_id):
        item = self.item(item_id)
        if not item:
            return
        text, ok = QInputDialog.getText(self, t("Rename item"), t("Item name"), text=self.label_of(item))
        if ok and text.strip():
            logic.rename_item(self.core, item_id, text)
            self.after_change()

    def edit_item(self, item_id):
        item = self.item(item_id)
        if not item:
            return None
        dialog = ItemEditor(self, item)
        self.editor = dialog
        try:
            if not dialog.exec():
                return None
            value = dialog.value()
        finally:
            self.editor = None
        logic.update_item(self.core, item_id, value["label"], value["note"], value["keywords"],
                          value["check_validity"], value["check_stamp"], value["custom"])
        self.after_change()
        return value

    def move_item(self, item_id, index):
        logic.move_item(self.core, item_id, index)
        self.after_change()

    def remove_item(self, item_id):
        logic.remove_item(self.core, item_id)
        self.after_change()

    def item(self, item_id):
        return next((item for item in (self.state or {}).get("items", []) if item["id"] == item_id), None)

    # Filling

    def assign(self, item_id, file_id):
        """Only ever from a click or a drop: nothing fills on its own."""
        if not self.state:
            return False
        was_complete = self.state["total"] and self.state["done"] == self.state["total"]
        was_filled = bool((self.item(item_id) or {}).get("files"))
        if not logic.assign_item(self.core, item_id, file_id):
            return False
        self.after_change()
        cell = self.card.cells.get(item_id)
        if cell and not was_filled:
            cell.thump()
            index = next((i for i, item in enumerate(self.state["items"]) if item["id"] == item_id), None)
            if index is not None:
                self.card.slots.pop(index)
        complete = self.state["total"] and self.state["done"] == self.state["total"]
        if complete and not was_complete:
            self.celebrate()
        elif not was_filled and self.state["total"] - self.state["done"] > 0:
            fun.float_text(self.card.slots, t("{count} to go", count=self.state["total"] - self.state["done"]),
                           at=QPointF(self.card.slots.width() / 2, self.card.slots.height() + 6), color=theme.FUN_RED, size=14)
        return True

    def celebrate(self):
        """The last slot: confetti, a gold stamp over the card, and a word from Roo."""
        logic.set_completed(self.core, self.current_id, True)
        self.card.set_gold(False)
        self.host.roo_say(t("All in! Off you go."), "happy", 4)

        def burst():
            if not self.state or not self.state["total"] or self.state["done"] != self.state["total"]:
                return
            at = self.card.gold_center()
            self.card.slots.faded = True
            self.card.slots.update()
            fun.confetti(self.card, at=at, count=110, spread=480)
            fun.confetti(self.card, at=QPointF(self.card.width() / 2, self.card.tear.geometry().center().y()), count=90, spread=520)
            fun.stamp(self.card, t("ALL SET"), at=at, color=theme.FUN_GOLD, size=28, angle=-9)
            fun.tween(self.card, 420, lambda x: None, land)

        def land():
            self.card.set_gold(bool(self.state) and bool(self.state["total"]) and self.state["done"] == self.state["total"])

        if fun.reduced():
            land()
        else:
            QTimer.singleShot(360, burst)

    def unassign(self, item_id, file_id):
        logic.unassign(self.core, item_id, file_id)
        if self.state and self.state["done"] == self.state["total"]:
            logic.set_completed(self.core, self.current_id, False)
        self.after_change()

    def dismiss(self, item_id, file_id):
        logic.dismiss(self.core, item_id, file_id)
        self.after_change()

    def drop_on(self, item_id, paths):
        ids = logic.file_ids_for_paths(self.core, paths)
        if not ids:
            self.host.show_status(t("That file is not in the archive yet. Add its folder first."), 5)
            return
        for file_id in ids:
            self.assign(item_id, file_id)

    def pick_for(self, item_id):
        item = self.item(item_id)
        if not item:
            return
        query = item["keywords"][0] if item.get("keywords") else self.label_of(item)
        if self.state.get("course"):
            query = self.state["course"]
        dialog = PickDialog(self, self.core, self.label_of(item), query)
        if dialog.exec() and dialog.value():
            self.assign(item_id, dialog.value())

    # Handing in

    def copy_ready(self):
        rows = logic.ready_rows(self.state) if self.state else []
        if not rows:
            self.host.show_status(t("Nothing is ready to copy yet."), 4)
            return False
        copied = self.host.copy_rows(rows)
        if copied:
            fun.float_text(self.card.copy, t("Copied"), at=QPointF(self.card.copy.width() / 2, 0), color=theme.ACCENT, size=14)
        return copied

    def export(self, folder=None, prefix=None):
        """Copies of the ready files into a folder. From the button, a dialog asks for the name prefix first,
        since that only matters now; tests and scripts pass the folder (and prefix) straight in."""
        if not self.state:
            return None
        if not logic.ready_rows(self.state):
            self.host.show_status(t("Nothing is ready to copy yet."), 4)
            return None
        if folder is None:
            self.export_dialog = ExportDialog(self, self.state)
            try:
                if not self.export_dialog.exec():
                    return None
                prefix = self.export_dialog.prefix()
            finally:
                self.export_dialog.deleteLater()
                self.export_dialog = None
            self.set_prefix(prefix)
            folder = QFileDialog.getExistingDirectory(self, t("Choose a folder for the copies"))
            if not folder:
                return None
        elif prefix is not None:
            self.set_prefix(prefix)
        try:
            written, skipped = logic.export_list(self.state, folder, t, self.state.get("prefix", ""))
        except OSError as error:
            QMessageBox.warning(self, t("Could not save the copies"), str(error))
            return None
        message = t("{count} copies saved in {folder}", count=len(written), folder=folder)
        if skipped:
            message += " " + t("{count} files could not be read and were left out.", count=len(skipped))
        self.host.show_status(message, 6)
        self.confirm(t("Saved"))
        return written

    # Note apps

    def copy_markdown(self):
        """The list as a task list, ready to paste into Notion, Obsidian, Feishu or Yuque."""
        if not self.state:
            return ""
        text = logic.markdown(self.state, t, self.today())
        QApplication.clipboard().setText(text)
        self.host.show_status(t("Markdown copied. Paste it into Notion, Obsidian, Feishu or Yuque."), 5)
        self.confirm(t("Copied"))
        return text

    def export_markdown(self, folder=None):
        if not self.state:
            return None
        folder = folder or QFileDialog.getExistingDirectory(self, t("Choose a folder for the Markdown file"))
        if not folder:
            return None
        try:
            path = logic.export_markdown(self.state, folder, t, self.today())
        except OSError as error:
            QMessageBox.warning(self, t("Could not save the Markdown file"), str(error))
            return None
        self.host.show_status(t("Saved {name}", name=path.name), 6)
        self.confirm(t("Saved"))
        return path

    def confirm(self, text):
        """A word floating up from the card's actions: the thing just happened."""
        button = self.card.more
        fun.float_text(button, text, at=QPointF(button.width() / 2, 0), color=theme.ACCENT, size=14)

    # For screenshots and tests: what a person would click.

    def use_suggestion(self, item_index, choice=0):
        item = self.state["items"][item_index]
        options = self.suggestions(self.state).get(item["id"], [])
        if len(options) > choice:
            return self.assign(item["id"], options[choice]["row"]["id"])
        return False
