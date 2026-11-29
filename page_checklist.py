"""Checklists: the documents a review, an application or an exam asks for, as a stamp card.

Each list is a card of slots. An empty slot is a dashed outline that offers the
files it thinks fit, with the reason, and fills only when the person picks one
(or drops one on it). A filled slot gets a red stamp. When the last slot fills,
the card gets a gold one. Validity dates found in a file show how long it lasts,
and a file that runs out before the deadline says so. Copying and exporting hand
over copies; nothing here moves or changes a file.
"""
from __future__ import annotations

import datetime as dt
import html
import math
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QCalendarWidget, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QStackedWidget,
    QVBoxLayout, QWidget,
)

import fun
import study_checklist as logic
from i18n import language, t
from study_kit import StudyPage
from theme import (
    ACCENT, BG, FUN_GOLD, FUN_RED, HAIRLINE, HAIRLINE_STRONG, RAISED, RAISED_HOVER, SELECTED, TEXT, TEXT_2, TEXT_3, WARNING,
)

CARD_FILL = "#121310"  # A shade above the page, so the card's punched notches show.
CELL_MIN = 250
CELL_GAP = 12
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
}


def make_icon(name, color=TEXT_2, size=16):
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
    if glyph:
        widget.setIcon(make_icon(glyph, "#1C2A20" if name == "primary" else TEXT_2, 16))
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
        widget.setStyleSheet(f"font-size:{size or 13}px; color:{color or TEXT};")
    widget.setWordWrap(wrap)
    return widget


def date_text(moment, today):
    if language() == "zh":
        if moment.year != today.year:
            return t("{year} Y {month} M {day} D", year=moment.year, month=moment.month, day=moment.day)
        return t("{month} M {day} D", month=moment.month, day=moment.day)
    return f"{moment:%b} {moment.day}" + (f", {moment.year}" if moment.year != today.year else "")


def is_exam(state):
    return state.get("template") == "course_pack"


class ElidedLabel(QLabel):
    """One line that ends in an ellipsis rather than pushing its neighbours away."""

    def __init__(self, text="", size=13, color=TEXT, mode=Qt.ElideMiddle):
        super().__init__()
        self.full = text
        self.mode = mode
        self.setStyleSheet(f"font-size:{size}px; color:{color};")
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
    p.setPen(QPen(QColor(HAIRLINE_STRONG), 3))
    p.drawEllipse(center, radius, radius)
    if total and done:
        pen = QPen(QColor(FUN_GOLD if complete else FUN_RED), 3)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2), 90 * 16, -int(360 * 16 * done / total))
    p.setPen(QColor(TEXT_2))
    p.setFont(fun.font(10))
    p.drawText(QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2), Qt.AlignCenter, f"{done}/{total}")


class SlotsBar(QWidget):
    """A row of stamp slots, one per item, that ink over as items fill."""

    def __init__(self):
        super().__init__()
        self.slots = []
        self.size_px = 26
        self.popping = {}
        self.faded = False
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def set_slots(self, slots, size_px=26):
        self.slots = slots
        self.size_px = size_px
        per_row = 10
        rows = max(1, math.ceil(len(slots) / per_row))
        columns = min(len(slots), per_row) or 1
        self.setFixedSize(QSize(int(columns * (size_px + 6)), int(rows * (size_px + 6))))
        self.update()

    def center_of(self, index):
        step = self.size_px + 6
        return QPointF((index % 10) * step + step / 2, (index // 10) * step + step / 2)

    def pop(self, index):
        def grow(x):
            self.popping[index] = x
            self.update()

        fun.tween(self, 520, grow, lambda: (self.popping.pop(index, None), self.update()))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.faded:
            p.setOpacity(.18)
        radius = self.size_px / 2 - 1.5
        for index, (number, filled) in enumerate(self.slots):
            center = self.center_of(index)
            p.save()
            p.translate(center)
            if filled:
                x = self.popping.get(index)
                scale = 1.0 if x is None else 1 + .55 * math.sin(math.pi * min(1.0, x)) * (1 - x * .4)
                p.rotate(-14 + (number * 37) % 11)
                p.scale(scale, scale)
                ink = QColor(FUN_RED)
                p.setBrush(QColor(229, 103, 94, 38))
                p.setPen(QPen(ink, 1.8))
                p.drawEllipse(QPointF(0, 0), radius, radius)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(ink, 1))
                p.drawEllipse(QPointF(0, 0), radius - 3, radius - 3)
                p.setPen(ink)
            else:
                pen = QPen(QColor(HAIRLINE_STRONG), 1.4)
                pen.setStyle(Qt.CustomDashLine)
                pen.setDashPattern([2.5, 2.5])
                p.setBrush(Qt.NoBrush)
                p.setPen(pen)
                p.drawEllipse(QPointF(0, 0), radius, radius)
                p.setPen(QColor(TEXT_3))
            p.setFont(fun.font(max(9, self.size_px * .38), bold=filled))
            p.drawText(QRectF(-radius, -radius, radius * 2, radius * 2), Qt.AlignCenter, f"{number:02d}")
            p.restore()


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
        color = QColor({"bad": FUN_RED, "warn": WARNING}.get(self.level, TEXT_3))
        box = QRectF(-self.width() / 2 + 4, -10, self.width() - 8, 20)
        fill = QColor(color)
        fill.setAlpha(34 if self.level != "ok" else 0)
        p.setBrush(fill)
        p.setPen(QPen(color, 1))
        p.drawRoundedRect(box, 10, 10)
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(box.left() + 10, 0), 2.6, 2.6)
        p.setPen(color if self.level != "ok" else QColor(TEXT_2))
        p.setFont(fun.font(12))
        room = box.adjusted(18, 0, -6, 0)
        p.drawText(room, Qt.AlignVCenter | Qt.AlignLeft, p.fontMetrics().elidedText(self.text, Qt.ElideRight, int(room.width())))


# ---------------------------------------------------------------------------
# One slot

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
        self.name = ElidedLabel(row["name"], 13, TEXT_2)
        reason = entry["reason"]
        why = html.escape(t(REASONS[reason["where"]], word="\x00")).replace("\x00", f'<span style="color:{ACCENT}">{html.escape(reason["word"])}</span>')
        if entry.get("copies"):
            why += " · " + html.escape(t("+{count} identical copies", count=entry["copies"]))
        self.why = QLabel(why)
        self.why.setTextFormat(Qt.RichText)
        self.why.setStyleSheet(f"font-size:12px; color:{TEXT_3};")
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
        self.name = ElidedLabel(row["name"], 13, TEXT)
        folder = str(Path(row.get("relative_path", "")).parent)
        when = dt.date.fromtimestamp(row.get("mtime") or 0)
        meta = " · ".join(part for part in (date_text(when, cell.page.today()), (folder if folder != "." else "")) if part)
        self.meta = ElidedLabel(meta, 12, TEXT_3, Qt.ElideRight)
        words.addWidget(self.name)
        words.addWidget(self.meta)
        actions = QHBoxLayout()
        actions.setSpacing(2)
        actions.setContentsMargins(0, 2, 0, 0)
        for glyph, tip, callback in (
            ("open", t("Open"), lambda: cell.page.host.open_file(row["id"])),
            ("folder", t("Show in folder"), lambda: cell.page.host.reveal_file(row["id"])),
            ("x", t("Remove from this item"), lambda: cell.page.unassign(cell.item["id"], row["id"])),
        ):
            action = push("", callback, glyph=glyph, tip=tip)
            action.setFixedSize(26, 24)
            action.setStyleSheet("padding:0;")
            actions.addWidget(action)
        actions.addStretch(1)
        words.addLayout(actions)
        layout.addLayout(words, 1)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(row.get("relative_path", row["name"]))
        self.load_cover()

    def load_cover(self):
        covers = getattr(self.cell.page.host, "covers", None)
        pixmap = covers.cover(self.row, 60, 80) if covers is not None else None
        if pixmap is not None and not pixmap.isNull():
            scaled = pixmap.scaled(60, 80, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(2)
            self.cover.setPixmap(scaled)
            self.cover.setStyleSheet(f"border:1px solid {HAIRLINE}; border-radius:3px;")
        else:
            self.cover.setStyleSheet(f"background:{RAISED_HOVER}; border:1px solid {HAIRLINE}; border-radius:3px;")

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
    """One slot of the card: dashed and shy while empty, stamped once a file is in."""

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
        self.title = text_label("", size=14, color=TEXT, wrap=True)
        head.addWidget(self.title, 1)
        self.more = push("", self.show_menu, glyph="more", tip=t("More"))
        self.more.setFixedSize(26, 24)
        self.more.setStyleSheet("padding:0;")
        head.addWidget(self.more, 0, Qt.AlignTop)
        outer.addLayout(head)
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        outer.addLayout(self.body)
        outer.addStretch(1)
        self.ink = InkLayer(self, self.paint_ink)

    @property
    def angle(self):
        return -16 + (self.item["id"] * 37) % 9

    def stamp_center(self):
        """Beside the first file, where the slot keeps room for it."""
        chip = next(iter(self.findChildren(FileChip)), None) if self.item["files"] else None
        y = chip.geometry().center().y() if chip is not None and chip.height() > 0 else 64
        return QPointF(self.width() - 62, y)

    def set_item(self, item, suggestions, notes):
        self.item = item
        self.title.setText(self.page.label_of(item))
        while self.body.count():
            entry = self.body.takeAt(0)
            if entry.widget():
                entry.widget().deleteLater()
            elif entry.layout():
                self._clear(entry.layout())
        self.tags = []
        if item["files"]:
            for index, row in enumerate(item["files"]):
                chip = FileChip(self, row)
                if index == 0:
                    chip.layout().setContentsMargins(0, 0, 96, 0)  # Room for the stamp.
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
            self.body.addWidget(text_label(t(SHY[item["id"] % len(SHY)]), size=12, color=TEXT_3))
            for entry in suggestions:
                self.body.addWidget(SuggestionRow(self, entry))
            foot = QHBoxLayout()
            foot.setSpacing(6)
            find = push(t("Find in the archive…"), lambda: self.page.pick_for(self.item["id"]), glyph="search")
            find.setStyleSheet("font-size:12px; padding:4px 6px;")
            foot.addWidget(find)
            foot.addWidget(text_label(t("or drop a file here"), size=12, color=TEXT_3))
            foot.addStretch(1)
            self.body.addLayout(foot)
        self.update()

    def _clear(self, layout):
        while layout.count():
            entry = layout.takeAt(0)
            if entry.widget():
                entry.widget().deleteLater()
            elif entry.layout():
                self._clear(entry.layout())

    def thump(self):
        """The stamp lands: an overlay thumps it down, then the slot keeps it drawn."""
        self.stamp_shown = False
        self.ink.update()
        QTimer.singleShot(16, self._thump_now)  # After the card has laid itself out again.

    def _thump_now(self):
        QApplication.sendPostedEvents(None, QEvent.LayoutRequest)  # Wrapped labels settle first, so the stamp lands where it stays.
        fun.stamp(self, t("GOT IT"), at=self.stamp_center(), size=15, angle=self.angle)
        fun.tween(self, 420, lambda x: None, self._keep_stamp)

    def _keep_stamp(self):
        self.stamp_shown = True
        self.ink.update()

    def show_menu(self):
        menu = QMenu(self)
        menu.addAction(t("Rename item…"), lambda: self.page.rename_item(self.item["id"]))
        menu.addAction(t("Add another file…") if self.item["files"] else t("Find in the archive…"), lambda: self.page.pick_for(self.item["id"]))
        menu.addSeparator()
        menu.addAction(t("Remove item"), lambda: self.page.remove_item(self.item["id"]))
        menu.exec(self.more.mapToGlobal(QPoint(0, self.more.height())))
        menu.deleteLater()

    def contextMenuEvent(self, event):
        self.show_menu()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            self.drop_hover = True
            self.update()
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.drop_hover = False
        self.update()

    def dropEvent(self, event):
        self.drop_hover = False
        self.update()
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.page.drop_on(self.item["id"], paths)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        filled = bool(self.item["files"])
        if filled:
            p.setBrush(QColor(RAISED))
            p.setPen(QPen(QColor(ACCENT if self.drop_hover else HAIRLINE), 1))
        else:
            pen = QPen(QColor(ACCENT if self.drop_hover else HAIRLINE_STRONG), 1.2)
            pen.setStyle(Qt.CustomDashLine)
            pen.setDashPattern([5, 4])
            p.setBrush(QColor(SELECTED) if self.drop_hover else Qt.NoBrush)
            p.setPen(pen)
        p.drawRoundedRect(box, 10, 10)
        center = QPointF(29, 25)
        if filled:
            p.setBrush(QColor(229, 103, 94, 40))
            p.setPen(QPen(QColor(FUN_RED), 1.4))
        else:
            pen = QPen(QColor(HAIRLINE_STRONG), 1.2)
            pen.setStyle(Qt.CustomDashLine)
            pen.setDashPattern([2, 2])
            p.setBrush(Qt.NoBrush)
            p.setPen(pen)
        p.drawEllipse(center, 12, 12)
        p.setPen(QColor(FUN_RED if filled else TEXT_3))
        p.setFont(fun.font(11, bold=filled))
        p.drawText(QRectF(center.x() - 12, center.y() - 12, 24, 24), Qt.AlignCenter, f"{self.item['number']:02d}")

    def paint_ink(self, p):
        if self.item["files"] and self.stamp_shown:
            fun.draw_stamp(p, self.stamp_center(), t("GOT IT"), FUN_RED, 15, self.angle, .9)


# ---------------------------------------------------------------------------
# The card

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
        outer.setContentsMargins(28, 22, 28, 26)
        outer.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(16)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        self.kicker = text_label("", size=12, color=TEXT_3)
        self.kicker.setStyleSheet(f"font-size:12px; color:{TEXT_3}; letter-spacing:1px;")
        self.title = text_label("", "title", wrap=True)
        self.title.setStyleSheet("font-size:22px; font-weight:400;")
        heading.addWidget(self.kicker)
        heading.addWidget(self.title)
        top.addLayout(heading, 1)
        self.slots = SlotsBar()
        top.addWidget(self.slots, 0, Qt.AlignTop | Qt.AlignRight)
        outer.addLayout(top)

        line = QHBoxLayout()
        line.setSpacing(12)
        self.deadline = push("", page.edit_deadline, glyph="calendar")
        self.deadline.setStyleSheet("padding:4px 8px 4px 4px;")
        line.addWidget(self.deadline)
        self.progress = text_label("", "hint")
        line.addWidget(self.progress)
        line.addStretch(1)
        outer.addLayout(line)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.copy = push("", page.copy_ready, glyph="copy", name="primary")
        actions.addWidget(self.copy)
        self.export = push(t("Export copies…"), page.export, glyph="export", name="button")
        actions.addWidget(self.export)
        self.prefix = QLineEdit()
        self.prefix.setPlaceholderText(t("Name prefix (optional)"))
        self.prefix.setToolTip(t("Exported names start with this, such as your name."))
        self.prefix.setFixedWidth(170)
        self.prefix.editingFinished.connect(lambda: page.set_prefix(self.prefix.text()))
        actions.addWidget(self.prefix)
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
        self.warning = text_label("", "warning", wrap=True)
        self.warning.setStyleSheet(f"color:{WARNING}; font-size:13px;")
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
        inner = width - 56
        return max(1, min(3, (inner + CELL_GAP) // (CELL_MIN + CELL_GAP)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.state and self.columns_for(self.width()) != self.columns:
            self.place_cells()
        self.slots.set_slots(self.slots.slots, 22 if self.width() < 640 else 26)
        narrow = self.width() < 640
        if narrow != getattr(self, "narrow", None):
            self.narrow = narrow
            self.export.setText("" if narrow else t("Export copies…"))
            self.export.setToolTip(t("Export copies…") if narrow else "")
            self.add.setText("" if narrow else t("Add item"))
            self.add.setToolTip(t("Add item") if narrow else "")
            self.prefix.setFixedWidth(140 if narrow else 170)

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
        self.slots.set_slots([(item["number"], bool(item["files"])) for item in state["items"]], 22 if self.width() < 640 else 26)
        self.progress.setText(t("{done} of {total} collected · all in", done=done, total=total) if total and done == total
                              else t("{done} of {total} collected · {count} to go", done=done, total=total, count=total - done))
        self.deadline.setText(self.page.deadline_text(state, today))
        ready = len(logic.ready_rows(state))
        self.copy.setText(t("Copy {count} ready files", count=ready))
        self.copy.setEnabled(bool(ready))
        self.export.setEnabled(bool(ready))
        if not self.prefix.hasFocus():
            self.prefix.setText(state.get("prefix", ""))
        self.warning.setText(self.page.warning_text(state, today))
        self.warning.setVisible(bool(self.warning.text()))
        alive = {item["id"] for item in state["items"]}
        for item_id in list(self.cells):
            if item_id not in alive:
                self.cells.pop(item_id).deleteLater()
        changed = False
        for item in state["items"]:
            cell = self.cells.get(item["id"])
            if cell is None:
                cell = self.cells[item["id"]] = ItemCell(self.page, item)
                changed = True
            cell.set_item(item, suggestions.get(item["id"], []), notes)
        order = [item["id"] for item in state["items"]]
        if changed or order != getattr(self, "_order", None) or self.columns_for(self.width()) != self.columns:
            self._order = order
            self.place_cells()
        self.grid_holder.setVisible(bool(order))
        self.empty_items.setVisible(not order)
        self.set_gold(bool(total) and done == total)
        self.update()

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
        shape.addRoundedRect(box, 16, 16)
        for x in (box.left(), box.right()):
            notch = QPainterPath()
            notch.addEllipse(QPointF(x, tear_y), 11, 11)
            shape = shape.subtracted(notch)
        p.setBrush(QColor(CARD_FILL))
        p.setPen(QPen(QColor(HAIRLINE), 1))
        p.drawPath(shape)
        pen = QPen(QColor(HAIRLINE_STRONG), 1.2)
        pen.setStyle(Qt.CustomDashLine)
        pen.setDashPattern([3, 4])
        p.setPen(pen)
        p.drawLine(QPointF(box.left() + 18, tear_y), QPointF(box.right() - 18, tear_y))

    def paint_ink(self, p):
        if self.gold_shown:
            fun.draw_stamp(p, self.gold_center(), t("ALL SET"), FUN_GOLD, 28, -9, .95)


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
        self.setAttribute(Qt.WA_Hover)

    def enterEvent(self, event):
        self.hover = True
        self.update()

    def leaveEvent(self, event):
        self.hover = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.page.select_list(self.summary["id"])

    def contextMenuEvent(self, event):
        self.page.select_list(self.summary["id"])
        self.page.card.show_menu()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(0, 1, 0, -1)
        if self.selected or self.hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(RAISED_HOVER if self.selected else RAISED))
            p.drawRoundedRect(box, 8, 8)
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
        p.setPen(QColor(TEXT if self.selected else TEXT_2))
        width = self.width() - 60
        p.drawText(QRectF(52, 12, width, 20), Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(title, Qt.ElideRight, width))
        p.setFont(fun.font(12))
        p.setPen(QColor(FUN_GOLD if complete else TEXT_3))
        p.drawText(QRectF(52, 33, width, 18), Qt.AlignLeft | Qt.AlignVCenter, status)
        days = logic.days_until(self.summary.get("deadline"), self.page.today())
        if days is not None:
            offset = p.fontMetrics().horizontalAdvance(status + " ")
            text = t("{days} days left", days=days) if days > 0 else t("Due today") if days == 0 else t("Past due")
            p.setPen(QColor(WARNING if 0 <= days <= 7 and not complete else TEXT_3))
            p.drawText(QRectF(52 + offset, 33, width - offset, 18), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText("· " + text, Qt.ElideRight, int(width - offset)))


class TemplateTile(QWidget):
    def __init__(self, page, key):
        super().__init__()
        self.page, self.key = page, key
        self.hover = False
        self.setFixedHeight(128)
        self.setMinimumWidth(220)
        self.setCursor(Qt.PointingHandCursor)
        spec = logic.TEMPLATES[key]
        self.setToolTip(t(spec["blurb"]))

    def enterEvent(self, event):
        self.hover = True
        self.update()

    def leaveEvent(self, event):
        self.hover = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.page.new_list(self.key)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        spec = logic.TEMPLATES[self.key]
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        pen = QPen(QColor(TEXT_3 if self.hover else HAIRLINE_STRONG), 1.2)
        if not self.hover:
            pen.setStyle(Qt.CustomDashLine)
            pen.setDashPattern([5, 4])
        p.setPen(pen)
        p.setBrush(QColor(RAISED) if self.hover else Qt.NoBrush)
        p.drawRoundedRect(box, 12, 12)
        count = len(spec["items"])
        x = box.left() + 18
        for index in range(min(count, 9) or 1):
            center = QPointF(x + index * 19 + 7, box.top() + 24)
            dash = QPen(QColor(HAIRLINE_STRONG), 1.1)
            dash.setStyle(Qt.CustomDashLine)
            dash.setDashPattern([2, 2])
            p.setPen(dash)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(center, 7, 7)
            if not count:
                p.setPen(QPen(QColor(TEXT_3), 1.2))
                p.drawLine(center + QPointF(-3, 0), center + QPointF(3, 0))
                p.drawLine(center + QPointF(0, -3), center + QPointF(0, 3))
        if self.hover and count:
            fun.draw_stamp(p, QPointF(box.right() - 44, box.top() + 30), t("GOT IT"), FUN_RED, 11, -14, .85)
        p.setPen(QColor(TEXT))
        p.setFont(fun.font(15))
        p.drawText(QRectF(x, box.top() + 44, box.width() - 36, 24), Qt.AlignLeft | Qt.AlignVCenter, t(logic.template_name(self.key)))
        p.setPen(QColor(TEXT_3))
        p.setFont(fun.font(12))
        p.drawText(QRectF(x, box.top() + 70, box.width() - 36, 34), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, t(spec["blurb"]))
        if count:
            p.drawText(QRectF(x, box.bottom() - 24, box.width() - 36, 18), Qt.AlignLeft | Qt.AlignVCenter, t("{count} items", count=count))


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
        p.setBrush(QColor(CARD_FILL))
        p.setPen(QPen(QColor(HAIRLINE_STRONG), 1))
        p.drawPath(shape)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(HAIRLINE_STRONG))
        p.drawRoundedRect(QRectF(box.left() + 18, box.top() + 14, 86, 7), 3, 3)
        p.setBrush(QColor(HAIRLINE))
        p.drawRoundedRect(QRectF(box.left() + 18, box.top() + 26, 54, 5), 2, 2)
        dash = QPen(QColor(HAIRLINE_STRONG), 1)
        dash.setStyle(Qt.CustomDashLine)
        dash.setDashPattern([3, 3])
        p.setPen(dash)
        p.drawLine(QPointF(box.left() + 14, tear), QPointF(box.right() - 14, tear))
        for index in range(4):
            center = QPointF(box.right() - 22 - (3 - index) * 20, box.top() + 20)
            if index < 3:
                p.setPen(QPen(QColor(FUN_RED), 1.3))
                p.setBrush(QColor(229, 103, 94, 40))
            else:
                p.setPen(dash)
                p.setBrush(Qt.NoBrush)
            p.drawEllipse(center, 7, 7)
        for index in range(3):
            cell = QRectF(box.left() + 16 + index * 104, tear + 14, 96, 64)
            if index < 2:
                p.setPen(QPen(QColor(HAIRLINE), 1))
                p.setBrush(QColor(RAISED))
            else:
                p.setPen(dash)
                p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(cell, 7, 7)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(HAIRLINE_STRONG if index < 2 else HAIRLINE))
            p.drawRoundedRect(QRectF(cell.left() + 10, cell.top() + 12, 48, 5), 2, 2)
            if index < 2:
                p.setBrush(QColor(RAISED_HOVER))
                p.drawRoundedRect(QRectF(cell.left() + 10, cell.top() + 26, 18, 24), 2, 2)
                fun.draw_stamp(p, QPointF(cell.right() - 30, cell.top() + 40), t("GOT IT"), FUN_RED, 10, -14 + index * 5, .9)
            else:
                p.setPen(QColor(TEXT_3))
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
        self.grid.setSpacing(12)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.tiles = [TemplateTile(page, key) for key in logic.TEMPLATE_ORDER]
        row.addWidget(self.holder, 6)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)
        self.columns = 0
        self.place(3)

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
        self.calendar.setStyleSheet(
            f"QCalendarWidget QWidget {{ alternate-background-color:{RAISED}; }}"
            f"QCalendarWidget QAbstractItemView {{ background:{BG}; selection-background-color:{ACCENT}; selection-color:#1C2A20; color:{TEXT}; }}"
            f"QCalendarWidget QToolButton {{ color:{TEXT}; background:transparent; border:none; padding:4px 8px; }}"
            f"QCalendarWidget #qt_calendar_navigationbar {{ background:{RAISED}; }}")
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
        self.results.setStyleSheet(f"QListWidget::item {{ padding:6px 4px; border-bottom:1px solid {HAIRLINE}; }}"
                                   f"QListWidget::item:selected {{ background:{RAISED_HOVER}; color:{TEXT}; }}")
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
                status = logic.expiry_status(logic.parse_expiry(body), today, state.get("deadline"))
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
                        warnings[status["state"]].append(self.label_of(item))
                        if status["state"] == "before_deadline":
                            found.append(("note", t("Get a fresh copy before you hand it in.")))
                if logic.needs_missing(item, row, body):
                    found.append(("note", t("No stamp mentioned. Check this copy has one.")))
                if row.get("missing"):
                    found.append(("note", t("Not where it was. Pick it again or connect its disk.")))
        self.warnings = warnings
        return notes

    def warning_text(self, state, today):
        lines = []
        warnings = getattr(self, "warnings", {})
        if warnings.get("before_deadline"):
            lines.append(t("Runs out before the deadline: {items}", items=t(", ").join(dict.fromkeys(warnings["before_deadline"]))))
        if warnings.get("expired"):
            lines.append(t("Already expired: {items}", items=t(", ").join(dict.fromkeys(warnings["expired"]))))
        return "\n".join(lines)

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
            self.stack.setCurrentWidget(self.start_scroll)
            self.rail_scroll.setVisible(False)
        else:
            self.rail_scroll.setVisible(True)
            self.stack.setCurrentWidget(self.card_scroll)
            self.load()
        self.host.set_page_caption(self.caption())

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
                entry.widget().deleteLater()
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
                chip.load_cover()

    def after_change(self):
        self.load()
        self.update_rail()
        self.host.set_page_caption(self.caption())

    # Lists

    def show_new_menu(self):
        menu = QMenu(self)
        for key in logic.TEMPLATE_ORDER:
            menu.addAction(t(logic.template_name(key)), lambda key=key: self.new_list(key))
        menu.exec(self.new_button.mapToGlobal(QPoint(0, self.new_button.height())))
        menu.deleteLater()

    def new_list(self, template, course=None):
        title = None
        if logic.TEMPLATES[template].get("asks_course"):
            if course is None:
                course, ok = QInputDialog.getText(self, t("Course review pack"), t("Which course is this pack for?"))
                if not ok:
                    return None
            course = (course or "").strip()
            title = t("{course} review pack", course=course) if course else None
        self.current_id = logic.create_list(self.core, template, title=title, course=course or "")
        self.refresh()
        return self.current_id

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
        if not logic.assign(self.core, item_id, file_id):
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
                           at=QPointF(self.card.slots.width() / 2, self.card.slots.height() + 6), color=FUN_RED, size=14)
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
            fun.stamp(self.card, t("ALL SET"), at=at, color=FUN_GOLD, size=28, angle=-9)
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
        return self.host.copy_rows(rows)

    def export(self, folder=None):
        if not self.state:
            return None
        if not logic.ready_rows(self.state):
            self.host.show_status(t("Nothing is ready to copy yet."), 4)
            return None
        folder = folder or QFileDialog.getExistingDirectory(self, t("Choose a folder for the copies"))
        if not folder:
            return None
        self.set_prefix(self.card.prefix.text())
        try:
            written, skipped = logic.export_list(self.state, folder, t, self.state.get("prefix", ""))
        except OSError as error:
            QMessageBox.warning(self, t("Could not save the copies"), str(error))
            return None
        message = t("{count} copies saved in {folder}", count=len(written), folder=folder)
        if skipped:
            message += " " + t("{count} files could not be read and were left out.", count=len(skipped))
        self.host.show_status(message, 6)
        return written

    # For screenshots and tests: what a person would click.

    def use_suggestion(self, item_index, choice=0):
        item = self.state["items"][item_index]
        options = self.suggestions(self.state).get(item["id"], [])
        if len(options) > choice:
            return self.assign(item["id"], options[choice]["row"]["id"])
        return False
