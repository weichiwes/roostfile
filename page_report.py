"""Year in files: a term or a year told as a story of big cards, plus a duplicates check-up.

The numbers come from study_report. Cards count up and grow in as they scroll into
view, badges flip in, and the shelf shows every file as a book: opened ones lit,
the rest gathering dust. The same story can be saved as one tall picture for
sharing, and by default that picture carries numbers and badges only, no names.
Nothing here changes a file: duplicates are shown, never deleted.
"""
from __future__ import annotations

from datetime import datetime
import math
from pathlib import Path
import random

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QRadialGradient, QLinearGradient
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

import fun
from i18n import app_name, t
import study_report as sr
from study_kit import StudyPage
import theme

COLUMN = 760  # The story's widest; it starts under the page title.
HERO_NUMBER, NUMBER = 72, 56  # The hero's figure is the screen's one display number; the other cards' are a step down.
SHEET_W = 540  # The shared picture's width before it is doubled, so it reads like a phone screenshot.
SHEET_SCALE = 2
STAGGER = .12
CHAT_LEAD = .25  # Above this share, the sources card leads with WeChat/QQ.

# Colours are kept as token names and looked up when painted, so a switch to the light palette reaches them.
TYPE_TOKENS = {"PDFs": "FUN_RED", "Documents": "FUN_SKY", "Slides": "FUN_GOLD", "Spreadsheets": "ACCENT", "Images": "FUN_PINK",
               "Audio & video": "FUN_VIOLET", "Archives": "WARNING", "Other": "TEXT_3"}
BADGE_TOKENS = {"gold": "FUN_GOLD", "violet": "FUN_VIOLET", "red": "FUN_RED", "sky": "FUN_SKY", "accent": "ACCENT", "pink": "FUN_PINK"}


def type_color(name):
    return getattr(theme, TYPE_TOKENS.get(name, "TEXT_3"))


def badge_color(name):
    return getattr(theme, BADGE_TOKENS.get(name, "FUN_GOLD"))


def tone(dark, light):
    """A colour that has no token: one value for each palette."""
    return light if theme.is_light() else dark


def caption_color(color):
    """Captions sit a little lighter than their accent on dark; on paper the deep accent already reads, so it stays."""
    return QColor(color) if theme.is_light() else QColor(color).lighter(115)


def sheet_surface():
    """The picture's card fill: raised grey on dark, white card stock on paper."""
    return theme.CARD if theme.is_light() else theme.RAISED
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def type_label(name):
    return {"PDFs": t("PDFs"), "Documents": t("Documents"), "Slides": t("Slides"), "Spreadsheets": t("Spreadsheets"),
            "Images": t("Images"), "Audio & video": t("Audio & video"), "Archives": t("Archives"), "Other": t("Other")}.get(name, name)


def period_label(period):
    return {"term": t("This term"), "year": t("This year"), "all": t("All time")}[period]


def source_label(name):
    return t("From WeChat/QQ") if name == sr.CHAT_SOURCE else (t("Top of the folder") if name == "." else name)


def day_text(moment):
    return t("{month}/{day}", month=moment.month, day=moment.day)


def took_in(period):
    return {"term": t("This term, you took in"), "year": t("This year, you took in"), "all": t("So far, you took in")}[period]


def range_text(report):
    start, end = datetime.fromtimestamp(report["start"]), datetime.fromtimestamp(report["now"])
    return f"{start.year}.{start.month}.{start.day} - {end.year}.{end.month}.{end.day}"


def badge_text(badge, named=False):
    values = dict(badge["values"])
    template = badge["reason_named"] if named else badge["reason"]
    return t(badge["title"]), t(template, **values)


def _alpha(color, alpha):
    color = QColor(color)
    color.setAlphaF(max(0.0, min(1.0, alpha)))
    return color


def _mix(color, other, share):
    one, two = QColor(color), QColor(other)
    return QColor(int(one.red() + (two.red() - one.red()) * share), int(one.green() + (two.green() - one.green()) * share),
                  int(one.blue() + (two.blue() - one.blue()) * share))


def _local(progress, index, count, stagger=STAGGER):
    """One item's own 0..1 inside a staggered group animation."""
    span = 1 + stagger * max(0, count - 1)
    return max(0.0, min(1.0, progress * span - stagger * index))


# ---- Painting shared by the window and the picture -------------------------------------------------------


def paint_card_back(p, rect, accent, radius=16, quiet=False):
    """A story card. The shared picture keeps its louder glow and hairline; in the window
    (quiet) it is the house card, a faint wash of colour in one corner and no border,
    so the numbers carry the colour."""
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.save()
    p.setClipPath(path)
    p.fillPath(path, QColor(theme.CARD if quiet else sheet_surface()))
    reach = min(rect.width(), 520) * .8 if quiet else max(rect.width(), rect.height()) * .75
    glow = QRadialGradient(QPointF(rect.right() - rect.width() * .08, rect.top() - 10), reach)
    # On paper a glow is a faint wash of ink, softer than light on dark.
    strength = (.055 if quiet else .10) if theme.is_light() else (.085 if quiet else .20)
    glow.setColorAt(0, _alpha(accent, strength))
    glow.setColorAt(.55, _alpha(accent, strength / 4))
    glow.setColorAt(1, _alpha(accent, 0))
    p.fillPath(path, glow)
    p.restore()
    if not quiet:
        p.setPen(QPen(QColor(theme.HAIRLINE), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)


def paint_bars(p, rect, items, progress, row_h=30.0, label_w=104.0, note_w=128.0, size=13, mono=False):
    """Rows of label, a bar that grows, and a note. items: label, share (0..1), color, note.

    mono is the window's quiet chart: every bar ACCENT, the longest solid and the rest at 60%.
    The shared picture keeps a colour per kind."""
    p.save()
    top = max((item["share"] for item in items), default=0)
    for index, item in enumerate(items):
        local = fun.ease_out_cubic(_local(progress, index, len(items)))
        top = rect.top() + index * row_h
        p.setFont(fun.font(size))
        p.setPen(QColor(theme.TEXT_2))
        metrics = QFontMetrics(p.font())
        p.drawText(QRectF(rect.left(), top, label_w - 10, row_h), Qt.AlignLeft | Qt.AlignVCenter,
                   metrics.elidedText(item["label"], Qt.ElideMiddle, int(label_w - 12)))
        track = QRectF(rect.left() + label_w, top + row_h / 2 - 5, rect.width() - label_w - note_w, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(_alpha(theme.TEXT, .06))
        p.drawRoundedRect(track, 5, 5)
        width = max(10.0, track.width() * item["share"]) * local
        if width > 0:
            if mono:
                p.setBrush(QColor(theme.ACCENT) if item["share"] >= top else _alpha(theme.ACCENT, .6))
            else:
                fill = QLinearGradient(track.left(), 0, track.left() + width, 0)
                fill.setColorAt(0, _alpha(item["color"], .55))
                fill.setColorAt(1, QColor(item["color"]))
                p.setBrush(fill)
            p.drawRoundedRect(QRectF(track.left(), track.top(), width, track.height()), 5, 5)
        p.setPen(_alpha(theme.TEXT, local))
        p.setFont(fun.font(size))
        p.drawText(QRectF(track.right() + 10, top, note_w - 10, row_h), Qt.AlignRight | Qt.AlignVCenter, item["note"])
    p.restore()


def paint_hours(p, rect, hours, progress, size=12):
    """Saves per hour of the day; midnight to 5 a.m. glows."""
    p.save()
    peak = max(hours) or 1
    chart = QRectF(rect.left(), rect.top() + 22, rect.width(), rect.height() - 42)
    slot = chart.width() / 24
    night = QRectF(chart.left() - 3, rect.top(), slot * 5 + 2, rect.height() - 16)
    p.setPen(Qt.NoPen)
    p.setBrush(_alpha(theme.FUN_VIOLET, tone(.08, .07)))
    p.drawRoundedRect(night, 8, 8)
    # A crescent over the small hours.
    moon = QPointF(night.left() + 14, rect.top() + 11)
    crescent = QPainterPath()
    crescent.addEllipse(moon, 6, 6)
    bite = QPainterPath()
    bite.addEllipse(moon + QPointF(3, -2.5), 5.5, 5.5)
    p.setBrush(QColor(theme.FUN_VIOLET))
    p.drawPath(crescent.subtracted(bite))
    p.setFont(fun.font(size))
    p.setPen(QColor(theme.FUN_VIOLET))
    p.drawText(QRectF(moon.x() + 10, rect.top(), night.width(), 22), Qt.AlignLeft | Qt.AlignVCenter, t("Small hours"))
    for hour, count in enumerate(hours):
        local = fun.ease_out_cubic(_local(progress, hour, 24, .03))
        height = max(6.0, chart.height() * count / peak) * local if count else 2.0  # A single save still shows.
        bar = QRectF(chart.left() + hour * slot + 2, chart.bottom() - height, slot - 4, height)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.FUN_VIOLET) if hour in sr.LATE_HOURS and count else QColor(theme.HAIRLINE_STRONG) if count else _alpha(theme.TEXT, .08))
        p.drawRoundedRect(bar, 2, 2)
    p.setFont(fun.font(size - 1))
    p.setPen(QColor(theme.TEXT_3))
    for hour in (0, 6, 12, 18, 23):
        p.drawText(QRectF(chart.left() + hour * slot - 10, chart.bottom() + 4, slot + 20, 16), Qt.AlignHCenter | Qt.AlignTop, str(hour))
    p.restore()


def paint_trail(p, rect, files, progress, accent, row_h=30.0):
    """The saves of one document, oldest at the top, the newest marked."""
    p.save()
    count = len(files)
    for index, (name, when) in enumerate(files):
        local = _local(progress, index, count, .18)
        if local <= 0:
            continue
        top = rect.top() + index * row_h
        dot = QPointF(rect.left() + 8, top + row_h / 2)
        if index:
            p.setPen(QPen(_alpha(accent, .45 * local), 2))
            p.drawLine(QPointF(dot.x(), top - row_h / 2 + 7), QPointF(dot.x(), dot.y() - 7))
        last = index == count - 1
        pop = fun.ease_out_back(local, 2.4)
        p.setPen(QPen(QColor(accent), 2))
        p.setBrush(QColor(accent) if last else QColor(theme.CARD))
        p.drawEllipse(dot, 5 * pop, 5 * pop)
        p.setOpacity(local)
        p.setFont(fun.font(14))
        p.setPen(QColor(theme.TEXT if last else theme.TEXT_2))
        metrics = QFontMetrics(p.font())
        name_w = rect.width() - 150
        p.drawText(QRectF(rect.left() + 24, top, name_w, row_h), Qt.AlignLeft | Qt.AlignVCenter, metrics.elidedText(name, Qt.ElideMiddle, int(name_w)))
        p.setFont(fun.font(12))
        p.setPen(QColor(accent if last else theme.TEXT_3))
        p.drawText(QRectF(rect.right() - 120, top, 120, row_h), Qt.AlignRight | Qt.AlignVCenter, t("Latest version") + "  " + when if last else when)
        p.setOpacity(1)
    p.restore()


SPINE_MIN, SPINE_MAX, SPINE_GAP = 9.0, 17.0, 3.0
SHELF_ROW = 118.0
SHELF_ROWS = 3


def shelf_layout(width, books):
    """Each book's spine on up to three shelves: width and height grow with the file's size."""
    if not books:
        return [], 0.0
    logs = [math.log10(max(1, book["size"])) for book in books]
    low, high = min(logs), max(logs)
    spread = (high - low) or 1
    shares = [(value - low) / spread if high > low else .5 for value in logs]
    natural = sum(SPINE_MIN + (SPINE_MAX - SPINE_MIN) * share + SPINE_GAP for share in shares)
    # Slimmer spines rather than a nearly empty extra shelf.
    rows = next((count for count in range(1, SHELF_ROWS + 1) if width * count / natural >= .7), SHELF_ROWS)
    squeeze = min(1.0, width * rows / natural * .995)
    placed, x, row = [], 0.0, 0
    for book, share in zip(books, shares):
        spine = (SPINE_MIN + (SPINE_MAX - SPINE_MIN) * share) * squeeze
        if x + spine > width:
            row += 1
            x = 0.0
            if row >= SHELF_ROWS:
                break
        height = (SHELF_ROW - 22) * (.48 + .52 * share)
        placed.append((QRectF(x, row * SHELF_ROW + SHELF_ROW - 8 - height, spine, height), book))
        x += spine + SPINE_GAP * squeeze
    return placed, (row + 1) * SHELF_ROW


def shelf_height(width, books):
    return shelf_layout(width, books)[1]


def dust_specks(books, count=18):
    """Where dust drifts: over a few of the books nobody opened."""
    dim = [index for index, book in enumerate(books) if not book["opened"]]
    chance = random.Random(len(books) * 31 + len(dim))
    picked = chance.sample(dim, min(count, len(dim)))
    return [{"book": index, "phase": chance.random(), "speed": chance.uniform(.18, .32), "drift": chance.uniform(-7, 7),
             "size": chance.uniform(1.2, 2.4)} for index in picked]


def paint_shelf(p, rect, books, progress, seconds, specks):
    placed, height = shelf_layout(rect.width(), books)
    p.save()
    p.translate(rect.topLeft())
    rows = int(height / SHELF_ROW)
    # Light from the books that were opened, behind everything.
    for spine, book in placed:
        if book["opened"]:
            local = _local(progress, placed.index((spine, book)), len(placed), .012)
            glow = QRadialGradient(spine.center(), 46)
            glow.setColorAt(0, _alpha(theme.FUN_GOLD, tone(.30, .20) * local))
            glow.setColorAt(1, _alpha(theme.FUN_GOLD, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(spine.center(), 46, 46)
    for row in range(rows):
        plank = QRectF(-6, row * SHELF_ROW + SHELF_ROW - 8, rect.width() + 12, 7)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(tone("#2E2A22", "#CDBB9B")))  # Wood: dark walnut, or light oak on paper.
        p.drawRoundedRect(plank, 2, 2)
        p.setBrush(QColor(tone("#3B352B", "#E2D5BC")))
        p.drawRect(QRectF(plank.left(), plank.top(), plank.width(), 2))
    for index, (spine, book) in enumerate(placed):
        local = _local(progress, index, len(placed), .012)
        if local <= 0:
            continue
        drop = (1 - fun.ease_out_back(min(1.0, local), 1.6)) * 26
        box = spine.translated(0, -drop)
        p.setOpacity(min(1.0, local * 2))
        color = QColor(type_color(book["type"]))
        if book["opened"]:
            body = QLinearGradient(box.left(), 0, box.right(), 0)
            body.setColorAt(0, _mix(color, tone("#FFFFFF", "#FFF6E0"), tone(.18, .22)))
            body.setColorAt(1, color)
            p.setBrush(body)
        else:
            # Unopened: faded into the shelf on dark, sun-bleached on paper.
            p.setBrush(_mix(color, theme.BG, tone(.72, .70)))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(box, 2, 2)
        band = _mix(color, theme.BG, .45) if book["opened"] else _mix(color, theme.BG, .82)
        p.setBrush(band)
        p.drawRect(QRectF(box.left(), box.top() + 8, box.width(), 3))
        p.drawRect(QRectF(box.left(), box.bottom() - 12, box.width(), 3))
        if not book["opened"]:
            p.setBrush(_alpha(tone(theme.TEXT_2, "#9C9384"), tone(.35, .55)))  # A layer of dust on top.
            p.drawRect(QRectF(box.left(), box.top(), box.width(), 1.5))
        p.setOpacity(1)
    if progress >= 1:
        p.setPen(Qt.NoPen)
        for speck in specks:
            if speck["book"] >= len(placed):
                continue
            spine = placed[speck["book"]][0]
            cycle = (seconds * speck["speed"] + speck["phase"]) % 1.0
            x = spine.center().x() + math.sin((cycle + speck["phase"]) * math.tau) * speck["drift"]
            y = spine.top() - 4 - cycle * 34
            p.setBrush(_alpha(tone(theme.TEXT_2, "#8F8676"), tone(.55, .65) * math.sin(cycle * math.pi)))
            p.drawEllipse(QPointF(x, y), speck["size"], speck["size"])
    p.restore()


BADGE_H = 92.0


def paint_badge(p, rect, title, reason, color, local, size=16, hover=0.0, base=None):
    """One badge: a tilted seal with the title's first character, the title and why. local 0..1 flips it in; hover lifts it."""
    if local <= 0:
        return
    base = base or sheet_surface()
    p.save()
    if hover > 0:
        rect = rect.translated(0, -2 * hover)
        p.setPen(Qt.NoPen)
        for ring in range(3):
            spread = (ring + 1) * 2.0
            p.setBrush(_alpha(theme.SHADOW, theme.SHADOW_ALPHA * hover * (.3 - ring * .08)))
            p.drawRoundedRect(rect.adjusted(-spread, -spread + 3, spread, spread + 3), theme.RADIUS + spread, theme.RADIUS + spread)
    flip = fun.ease_out_back(min(1.0, local), 2.0)
    p.translate(rect.center())
    p.scale(max(.001, flip), 1.0 if local >= 1 else .92 + .08 * flip)
    p.translate(-rect.center())
    p.setOpacity(min(1.0, local * 1.8))
    box = rect.adjusted(.5, .5, -.5, -.5)
    p.setPen(QPen(_alpha(color, .45 + .4 * hover), 1))
    p.setBrush(_mix(base, color, .07 + .05 * hover))
    p.drawRoundedRect(box, theme.RADIUS, theme.RADIUS)
    seal = QPointF(box.left() + 40, box.center().y())
    p.save()
    p.translate(seal)
    p.rotate(-10)
    p.setBrush(_alpha(color, .14))
    p.setPen(QPen(QColor(color), 2))
    p.drawEllipse(QPointF(0, 0), 25, 25)
    p.setPen(QPen(_alpha(color, .6), 1))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(0, 0), 20, 20)
    p.setFont(fun.font(22))
    p.setPen(QColor(color))
    p.drawText(QRectF(-20, -20, 40, 40), Qt.AlignCenter, title[:1].upper())
    p.restore()
    text_left = box.left() + 78
    p.setFont(fun.font(size))
    p.setPen(QColor(theme.TEXT))
    metrics = QFontMetrics(p.font())
    p.drawText(QRectF(text_left, box.top() + 14, box.right() - text_left - 12, 24), Qt.AlignLeft | Qt.AlignVCenter,
               metrics.elidedText(title, Qt.ElideRight, int(box.right() - text_left - 12)))
    p.setFont(fun.font(size - 4))
    p.setPen(QColor(theme.TEXT_2))
    p.drawText(QRectF(text_left, box.top() + 40, box.right() - text_left - 12, box.height() - 46), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, reason)
    p.restore()


def badge_rows(count, columns=2):
    return (count + columns - 1) // columns


def badge_tiles(rect, count, columns=2, gap=12.0):
    width = (rect.width() - gap * (columns - 1)) / columns
    return [QRectF(rect.left() + (index % columns) * (width + gap), rect.top() + (index // columns) * (BADGE_H + gap), width, BADGE_H)
            for index in range(count)]


def paint_badges(p, rect, items, progress, columns=2, gap=12.0, size=16, hovers=None, base=None):
    """items: (title, reason, color). They flip in one after another."""
    for index, ((title, reason, color), tile) in enumerate(zip(items, badge_tiles(rect, len(items), columns, gap))):
        hover = hovers.get(index, 0.0) if hovers else 0.0
        paint_badge(p, tile, title, reason, QColor(color), _local(progress, index, len(items), .35), size, hover, base)


class Badges(QWidget):
    """The badge grid in the window: tiles flip in, then lift under the pointer; a click bounces one."""

    GAP = float(theme.SPACE)

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.items = items
        self.progress = 0.0
        self.hovers = {}
        self.hovered = None
        self.bounce = {}
        self.setMouseTracking(True)
        self.setFixedHeight(int(badge_rows(len(items)) * (BADGE_H + self.GAP) - self.GAP + 4))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def play(self):
        fun.tween(self, 1500, self.set_progress)

    def finish(self):
        self.set_progress(1.0)

    def set_progress(self, value):
        self.progress = value
        self.update()

    def tiles(self):
        return badge_tiles(QRectF(self.rect()).adjusted(0, 3, 0, 0), len(self.items), 2, self.GAP)

    def tile_at(self, point):
        return next((index for index, tile in enumerate(self.tiles()) if tile.contains(QPointF(point))), None)

    def hover_to(self, index, target):
        start = self.hovers.get(index, 0.0)

        def step(x):
            self.hovers[index] = start + (target - start) * x
            self.update()

        fun.tween(self, theme.MOTION_FAST, step, curve=QEasingCurve.OutCubic)

    def mouseMoveEvent(self, event):
        index = self.tile_at(event.position())
        if index != self.hovered:
            if self.hovered is not None:
                self.hover_to(self.hovered, 0.0)
            if index is not None:
                self.hover_to(index, 1.0)
            self.hovered = index
            self.setCursor(Qt.PointingHandCursor if index is not None else Qt.ArrowCursor)

    def leaveEvent(self, event):
        if self.hovered is not None:
            self.hover_to(self.hovered, 0.0)
        self.hovered = None
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        index = self.tile_at(event.position())
        if index is None or event.button() != Qt.LeftButton:
            return

        def step(x):
            self.bounce[index] = x
            self.update()

        fun.tween(self, 520, step)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        for index, ((title, reason, color), tile) in enumerate(zip(self.items, self.tiles())):
            local = _local(self.progress, index, len(self.items), .35)
            if index in self.bounce and self.bounce[index] < 1:
                local = .55 + .45 * self.bounce[index]  # Flips again from part way, so it bounces in place.
            paint_badge(p, tile, title, reason, QColor(color), local, 16, self.hovers.get(index, 0.0), theme.CARD)


# ---- Window widgets ---------------------------------------------------------------------------------------


class Painted(QWidget):
    """A drawing that plays from 0 to 1 once, then holds its last frame."""

    def __init__(self, height, draw, duration=1100, parent=None):
        super().__init__(parent)
        self.draw = draw
        self.progress = 0.0
        self.duration = duration
        self.setFixedHeight(int(height))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.finished = []

    def play(self):
        fun.tween(self, self.duration, self.set_progress, self.done)

    def finish(self):
        self.set_progress(1.0)
        self.done()

    def done(self):
        for callback in self.finished:
            callback()

    def set_progress(self, value):
        self.progress = value
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        self.draw(p, QRectF(self.rect()), self.progress)


class Shelf(Painted):
    """The bookshelf. Once the books are in, dust drifts over the unopened ones, gently, until the page is hidden."""

    def __init__(self, books, parent=None):
        self.books = books
        self.specks = dust_specks(books)
        super().__init__(SHELF_ROW, self.draw_shelf, 1400, parent)
        self.ticker = fun.Ticker(self)
        self.finished.append(self.ticker.start)

    def resizeEvent(self, event):
        self.setFixedHeight(int(max(SHELF_ROW, shelf_height(self.width(), self.books))))
        super().resizeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.progress >= 1:
            self.ticker.start()

    def draw_shelf(self, p, rect, progress):
        paint_shelf(p, rect, self.books, progress, self.ticker.seconds, self.specks)


class Card(QFrame):
    """A story card: a kicker, a big number that counts up, a drawing, a funny caption."""

    def __init__(self, accent, name="", parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.setObjectName(name or "reportCard")
        self.revealed = False
        self.counters = []
        self.drawings = []
        self.on_reveal = []
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(3 * theme.SPACE, 3 * theme.SPACE, 3 * theme.SPACE, 3 * theme.SPACE)
        self.layout_.setSpacing(theme.SPACE)

    def text(self, text, size=14, color=None, wrap=True, selectable=False):
        label = QLabel(text)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(wrap)
        label.setStyleSheet(f"color:{QColor(color or theme.TEXT_2).name()}; font-size:{size}px; background:transparent;")
        if selectable:
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.layout_.addWidget(label)
        return label

    def kicker(self, text):
        return self.text(text, 14, theme.TEXT_2)

    def big(self, target, format_value, unit="", size=NUMBER):
        """The card's figure: bold, in the text colour, with figures of one width so counting up does not wobble."""
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE)
        number = QLabel(format_value(0 if not fun.reduced() else target))
        figure = fun.font(size, bold=True)
        try:
            from PySide6.QtGui import QFont
            figure.setFeature(QFont.Tag("tnum"), 1)
        except Exception:
            pass
        number.setFont(figure)
        number.setStyleSheet(f"color:{QColor(theme.TEXT).name()}; font-size:{size}px; font-weight:bold; background:transparent;")
        row.addWidget(number, 0, Qt.AlignBottom)
        if unit:
            tail = QLabel(unit)
            tail.setTextFormat(Qt.PlainText)
            tail.setStyleSheet(f"color:{theme.TEXT_2}; font-size:{theme.FONT_PAGE}px; background:transparent; padding-bottom:{size // 6}px;")
            row.addWidget(tail, 0, Qt.AlignBottom)
        row.addStretch(1)
        self.layout_.addLayout(row)
        self.counters.append((number, target, format_value))
        return number

    def caption(self, text):
        self.layout_.addSpacing(theme.SPACE)
        label = self.text(t("“{words}”", words=text), 15, caption_color(self.accent))
        return label

    def drawing(self, widget):
        self.layout_.addSpacing(theme.SPACE)
        self.layout_.addWidget(widget)
        self.drawings.append(widget)
        return widget

    def reveal(self, instant=False):
        """Counts up and plays the drawings; instant shows the last frame, as after a theme switch."""
        if self.revealed:
            return
        self.revealed = True
        for label, target, format_value in self.counters:
            if instant:
                label.setText(format_value(target))
            else:
                fun.count_up(label, target, format_value, 1000)
        for widget in self.drawings:
            widget.finish() if instant else widget.play()
        if not instant:
            for callback in self.on_reveal:
                callback()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_card_back(p, QRectF(self.rect()), self.accent, theme.RADIUS, quiet=True)


class Link(QLabel):
    """Text that shortens itself in the middle when the row is narrow."""

    def __init__(self, text, color=None, size=14):
        super().__init__(text)
        self.full = text
        self.setTextFormat(Qt.PlainText)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setStyleSheet(f"color:{color or theme.TEXT}; font-size:{size}px; background:transparent;")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(60)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self.full, Qt.ElideMiddle, max(20, self.width())))


class DupRow(QFrame):
    """One copy in the duplicates panel: lights up under the pointer, darkens while pressed, and a click shows the file."""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("dupRow")
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("pressed", False)
        self.setStyleSheet(f"QFrame#dupRow {{ background:transparent; border-radius:{theme.RADIUS_SMALL}px; }}"
                           f" QFrame#dupRow:hover {{ background:{theme.CARD_HOVER}; }}"
                           f' QFrame#dupRow[pressed="true"] {{ background:{theme.PRESSED}; }}')

    def _press(self, down):
        self.setProperty("pressed", down)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press(True)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.property("pressed"):
            self._press(False)
            if self.rect().contains(event.position().toPoint()):
                self.clicked.emit()


def stagger_in(widgets, step_ms=45):
    """Fades a list in, one item after another. Reduced motion leaves them as they are."""
    if fun.reduced():
        return
    for index, widget in enumerate(widgets):
        fun.animate(widget, 0, {"opacity": 0.0, "dy": float(theme.SPACE)})
        QTimer.singleShot(index * step_ms, widget, lambda widget=widget: fun.animate(widget, 240, {"opacity": 1.0, "dy": 0.0}))


def _quiet(text, callback):
    b = QPushButton(text)
    b.setObjectName("quiet")
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(callback)
    return b


# ---- The shared picture -----------------------------------------------------------------------------------

# The picture has its own paper, never the app's palette: whoever saves it, friends see the same
# warm cream sheet with an orange accent. The playful FUN_* colours stay (the deep ones that read on paper).
PAPER = {**theme.LIGHT, "BG": "#F6EEDF", "CARD": "#FFFAF1", "RAISED": "#F1E6D2", "HAIRLINE": "#E6D8C0",
         "HAIRLINE_STRONG": "#A8977F", "TEXT": "#2B2118", "TEXT_2": "#5E5040", "TEXT_3": "#7A6B58"}
PAPER_ORANGE, PAPER_ORANGE_INK = "#E0662A", "#B4501C"  # The hero figure; the same orange deep enough for small type.
CONFETTI = ("#E5675E", "#E9C46A", "#8EC5E8", "#F2A7C3", "#B9A3F0")


class _Paper:
    """Paints with the picture's own palette: every theme token is the paper one inside, and put back after.

    Painting is synchronous, so nothing else on screen is drawn meanwhile."""

    KEEP = ("name", "SHADOW_ALPHA", "FUN_COLORS")

    def __enter__(self):
        self.saved = {key: getattr(theme, key) for key in (*PAPER, *self.KEEP) if hasattr(theme, key)}
        for key, value in PAPER.items():
            setattr(theme, key, value)
        theme.name = "light"
        theme.SHADOW_ALPHA = theme.SHADOW_ALPHAS["light"]
        theme.FUN_COLORS = (PAPER["ACCENT"], *(PAPER[key] for key in ("FUN_GOLD", "FUN_RED", "FUN_SKY", "FUN_PINK", "FUN_VIOLET")))
        return self

    def __exit__(self, *exc):
        for key, value in self.saved.items():
            setattr(theme, key, value)
        return False


def figure_font(size, bold=True):
    """Display figures: bold, and all one width (tnum) so numbers line up."""
    result = fun.font(size, bold)
    try:
        from PySide6.QtGui import QFont
        result.setFeature(QFont.Tag("tnum"), 1)
    except Exception:
        pass
    return result


class ShareSheet:
    """The whole report as one tall poster for a phone: the period, one big number, then a card per
    chapter of the story under a numbered header, signed by Roo at the bottom. Without names it
    shows numbers and badges only.

    Each block draws itself from a top edge and says where it ended, so the picture is measured
    once on a scratch image and then painted for real.
    """

    MARGIN = 24.0  # Paper to card.
    PAD = 24.0  # Card to content.
    GAP = 16.0  # Between cards.
    HEAD = 40.0  # A card's numbered header and the space under it.

    def __init__(self, report, names=False, portrait=None):
        self.report = report
        self.names = names
        self.portrait = portrait
        with _Paper():
            self.blocks = self.build()
            scratch = QImage(4, 4, QImage.Format_ARGB32)
            p = QPainter(scratch)
            self.hero_h = self.hero(p, self.left, 0.0, self.inner_w)
            self.heights = [paint(p, 0.0, 0.0, self.inner_w) for _, _, paint in self.blocks]
            p.end()
        self.cards_top = 160 + self.hero_h + 40
        self.footer_top = self.cards_top + sum(self.PAD + self.HEAD + height + self.PAD + self.GAP for height in self.heights) + 16
        self.logical_h = self.footer_top + 112

    @property
    def left(self):
        return self.MARGIN + self.PAD

    @property
    def inner_w(self):
        return SHEET_W - self.left * 2

    def size(self):
        return int(SHEET_W * SHEET_SCALE), int(math.ceil(self.logical_h * SHEET_SCALE))

    def build(self):
        """(title, accent token, painter) for each chapter, in reading order."""
        r = self.report
        blocks = []
        if r["types"]:
            blocks.append((t("What kinds of files"), "FUN_RED", self.kinds))
        blocks += [(t("Where they came from"), "ACCENT", self.sources), (t("Saved between midnight and 5 a.m."), "FUN_VIOLET", self.night)]
        if r["busiest"]:
            blocks.append((t("Your busiest day"), "FUN_SKY", self.busiest))
        blocks += [(t("The file you saved the most"), "FUN_RED", self.family), (t("Your shelf"), "FUN_GOLD", self.shelf),
                   (t("Duplicate check-up"), "FUN_SKY", self.duplicates)]
        if r["badges"]:
            blocks.append((t("Your titles this time"), "FUN_PINK", self.badges))
        return blocks

    # Drawing helpers: each takes a top edge and returns the next one.

    def text(self, p, x, y, width, text, size=14, color=None, gap=8.0, bold=False):
        p.setFont(fun.font(size, bold))
        p.setPen(QColor(color or theme.TEXT_2))
        flags = Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap
        box = p.fontMetrics().boundingRect(0, 0, int(width), 10_000, flags, text)
        p.drawText(QRectF(x, y, width, box.height() + 2), flags, text)
        return y + box.height() + gap

    def number(self, p, x, y, width, number, unit, color, size=theme.FONT_HERO):
        """A section's figure at 28, or the hero's at 88, with its unit sitting on the same baseline."""
        p.setFont(figure_font(size))
        p.setPen(QColor(color))
        metrics = p.fontMetrics()
        number_w = metrics.horizontalAdvance(number)
        p.drawText(QRectF(x, y, number_w + 4, metrics.height()), Qt.AlignLeft | Qt.AlignVCenter, number)
        if unit:
            unit_font = fun.font(20 if size > 40 else 14, bold=size > 40)
            p.setFont(unit_font)
            p.setPen(QColor(theme.TEXT if size > 40 else theme.TEXT_2))
            unit_m = p.fontMetrics()
            baseline = y + (metrics.height() + metrics.ascent() - metrics.descent()) / 2
            p.drawText(QRectF(x + number_w + 8, baseline - unit_m.ascent(), width - number_w - 8, unit_m.height()),
                       Qt.AlignLeft | Qt.AlignTop, unit)
        return y + metrics.height()

    def caption(self, p, x, y, width, text, color):
        """The chapter's last word: a hairline, then the line in quotes in the chapter's colour."""
        y += 8
        p.setPen(QPen(QColor(theme.HAIRLINE), 1))
        p.drawLine(QPointF(x, y), QPointF(x + width, y))
        return self.text(p, x, y + 16, width, t("“{words}”", words=text), 14, QColor(color), 0)

    # The hero, straight on the paper: the picture's one big number.

    def hero(self, p, x, y, width):
        r = self.report
        y = self.text(p, x, y, width, took_in(r["period"]), 16, theme.TEXT_2, 0)
        y = self.number(p, x - 4, y, width, f"{r['count']:,}", t("new files"), PAPER_ORANGE, theme.FONT_DISPLAY)
        y = self.text(p, x, y, width, t("{size} in all", size=sr.size_text(r["size"])), 14, theme.TEXT_2, 16)
        return self.text(p, x, y, width, t("“{words}”", words=hero_caption(r)), 16, theme.TEXT, 0, bold=True)

    # Chapters

    def kinds(self, p, x, y, width):
        r = self.report
        types = r["types"][:6]
        lead = types[0]
        y = self.number(p, x, y, width, f"{round(lead['count'] / max(1, r['count']) * 100)}%", type_label(lead["type"]), theme.FUN_RED)
        y += 8
        top = max((item["count"] for item in types), default=1)
        items = [{"label": type_label(item["type"]), "share": item["count"] / top, "color": type_color(item["type"]),
                  "note": t("{count} files", count=item["count"])} for item in types]
        paint_bars(p, QRectF(x, y, width, len(items) * 32), items, 1.0, 32, 80, 64, 14)
        return y + len(items) * 32

    def sources(self, p, x, y, width):
        r = self.report
        if r["chat_share"] >= CHAT_LEAD:
            y = self.number(p, x, y, width, f"{round(r['chat_share'] * 100)}%", t("from WeChat/QQ"), theme.ACCENT)
            y = self.text(p, x, y + 4, width, t("The rest came from {count} folders", count=r["folder_count"]))
        else:
            y = self.number(p, x, y, width, f"{r['folder_count']:,}", t("folders in all"), theme.ACCENT)
            if r["chat_count"]:
                y = self.text(p, x, y + 4, width, t("{percent}% of them from WeChat/QQ", percent=round(r["chat_share"] * 100)))
        if self.names:
            items = source_items(r)[:4]
            paint_bars(p, QRectF(x, y, width, len(items) * 32), items, 1.0, 32, 120, 64, 14)
            y += len(items) * 32
        return self.caption(p, x, y, width, sources_caption(r, self.names), theme.ACCENT)

    def night(self, p, x, y, width):
        r = self.report
        y = self.number(p, x, y, width, f"{r['late_count']:,}", t("saves"), theme.FUN_VIOLET)
        y = self.text(p, x, y + 4, width, latest_line(r, self.names), 14, theme.TEXT_2, 16)
        paint_hours(p, QRectF(x, y, width, 104), r["hours"], 1.0, 13)
        return self.caption(p, x, y + 104, width, night_caption(r), theme.FUN_VIOLET)

    def busiest(self, p, x, y, width):
        r = self.report
        busy = r["busiest"]
        y = self.number(p, x, y, width, day_text(datetime.fromisoformat(busy["date"])), "", theme.FUN_SKY)
        y = self.text(p, x, y + 4, width, t("{weekday}, {count} files saved", weekday=t(WEEKDAYS[busy["weekday"]]), count=busy["count"]))
        return self.caption(p, x, y, width, busiest_caption(r), theme.FUN_SKY)

    def family(self, p, x, y, width):
        r = self.report
        family = r["family"]
        y = self.number(p, x, y, width, str(family["count"] if family else 0), t("versions saved"), theme.FUN_RED)
        if family and self.names:
            y = self.text(p, x, y + 4, width, family["name"], 14, theme.TEXT)
        return self.caption(p, x, y, width, family_caption(r), theme.FUN_RED)

    def shelf(self, p, x, y, width):
        r = self.report
        y = self.text(p, x, y, width, hoard_line(r, r["opened_size_share"] * 100), 28, theme.FUN_GOLD, 4, bold=True)
        y = self.text(p, x, y, width, t("{opened} of {count} files opened", opened=r["opened_count"], count=r["count"]), 14, theme.TEXT_2, 16)
        books = r["shelf"]
        height = shelf_height(width, books)
        paint_shelf(p, QRectF(x, y, width, height), books, 1.0, 1.3, dust_specks(books))
        y += height + 8
        y = self.legend(p, x, y, width, r["types"][:6])
        return self.caption(p, x, y, width, shelf_caption(r), theme.FUN_GOLD)

    def legend(self, p, x, y, width, types):
        p.setFont(fun.font(13))
        left = x
        for item in types:
            name = type_label(item["type"])
            advance = p.fontMetrics().horizontalAdvance(name) + 32
            if left + advance > x + width:
                left, y = x, y + 24
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(type_color(item["type"])))
            p.drawRoundedRect(QRectF(left, y + 7, 8, 8), 2, 2)
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(QRectF(left + 14, y, advance, 22), Qt.AlignLeft | Qt.AlignVCenter, name)
            left += advance
        return y + 24

    def duplicates(self, p, x, y, width):
        r = self.report
        y = self.number(p, x, y, width, sr.size_text(r["duplicate_wasted"]), t("could be freed"), theme.FUN_SKY)
        y = self.text(p, x, y + 4, width, t("Duplicate sets: {groups}, extra copies: {extra}", groups=len(r["duplicates"]), extra=r["duplicate_extra"]))
        if self.names:
            for group in r["duplicates"][:3]:
                y = self.text(p, x, y, width, f"{group['name']}  ·  {t('{count} copies', count=len(group['copies']))}", 13, theme.TEXT_3, 4)
        return self.caption(p, x, y, width, duplicates_caption(r), theme.FUN_SKY)

    def badges(self, p, x, y, width):
        r = self.report
        items = [(*badge_text(badge, self.names), badge_color(badge["color"])) for badge in r["badges"]]
        paint_badges(p, QRectF(x, y, width, 0), items, 1.0, size=16)
        return y + badge_rows(len(items)) * (BADGE_H + 12) - 12

    # The page

    def paint_header(self, p):
        left = self.left
        # Confetti over the top corner, fixed so every picture is the same.
        p.setPen(Qt.NoPen)
        scatter = random.Random(11)
        for index in range(22):
            x = SHEET_W - self.MARGIN - 8 - scatter.uniform(0, 184)
            y = 24 + scatter.uniform(0, 120)
            color = QColor(CONFETTI[index % 5])
            color.setAlphaF(.8)
            p.save()
            p.translate(x, y)
            p.rotate(scatter.uniform(-60, 60))
            p.setBrush(color)
            p.drawRoundedRect(QRectF(-5, -2.5, 10, 5), 1.5, 1.5)
            p.restore()
        sun = QRadialGradient(QPointF(SHEET_W - 24, 260), 200)
        sun.setColorAt(0, _alpha(PAPER_ORANGE, .20))
        sun.setColorAt(.7, _alpha(PAPER_ORANGE, .06))
        sun.setColorAt(1, _alpha(PAPER_ORANGE, 0))
        p.setBrush(sun)
        p.drawEllipse(QPointF(SHEET_W - 24, 260), 200, 200)
        p.setFont(fun.font(13, bold=True))
        p.setPen(QColor(PAPER_ORANGE_INK))
        p.drawText(QRectF(left, 40, SHEET_W, 20), Qt.AlignLeft | Qt.AlignVCenter, t("Year in files"))
        p.setFont(fun.font(28, bold=True))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(left, 64, SHEET_W, 40), Qt.AlignLeft | Qt.AlignVCenter, period_label(self.report["period"]))
        p.setFont(figure_font(13, bold=False))
        p.setPen(QColor(theme.TEXT_3))
        p.drawText(QRectF(left, 108, SHEET_W, 20), Qt.AlignLeft | Qt.AlignVCenter, range_text(self.report))

    def paint_card(self, p, rect, number, title, accent):
        path = QPainterPath()
        path.addRoundedRect(rect, theme.RADIUS, theme.RADIUS)
        p.fillPath(path, QColor(theme.CARD))
        p.setPen(QPen(QColor(theme.HAIRLINE), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        x, y = rect.left() + self.PAD, rect.top() + self.PAD
        p.setFont(figure_font(13))
        p.setPen(QColor(accent))
        tag = f"{number:02d}"
        tag_w = p.fontMetrics().horizontalAdvance(tag)
        p.drawText(QRectF(x, y, tag_w + 2, 24), Qt.AlignLeft | Qt.AlignVCenter, tag)
        p.setPen(Qt.NoPen)
        p.setBrush(_alpha(accent, .5))
        p.drawRoundedRect(QRectF(x + tag_w + 8, y + 11, 16, 2), 1, 1)
        p.setFont(fun.font(16, bold=True))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(x + tag_w + 32, y, self.inner_w - tag_w - 32, 24), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(title, Qt.ElideRight, int(self.inner_w - tag_w - 32)))

    def paint_footer(self, p, y):
        left = self.left
        p.setPen(QPen(QColor(theme.HAIRLINE), 1))
        p.drawLine(QPointF(left, y), QPointF(SHEET_W - left, y))
        y += 24
        p.setFont(fun.font(13, bold=True))
        label = t("Made with {app}", app=app_name())
        label_w = p.fontMetrics().horizontalAdvance(label)
        roo_w = 0.0
        if self.portrait is not None and not self.portrait.isNull():
            roo_w = self.portrait.width() / self.portrait.height() * 48
        x = (SHEET_W - roo_w - (8 if roo_w else 0) - label_w) / 2
        if roo_w:
            p.drawImage(QRectF(x, y, roo_w, 48), self.portrait)
            x += roo_w + 8
        p.setPen(QColor(theme.TEXT_3))
        p.drawText(QRectF(x, y, label_w + 4, 48), Qt.AlignLeft | Qt.AlignVCenter, label)

    def image(self):
        width, height = self.size()
        image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
        with _Paper():
            image.fill(QColor(theme.BG))
            p = QPainter(image)
            p.setRenderHint(QPainter.Antialiasing)
            p.setRenderHint(QPainter.TextAntialiasing)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.scale(SHEET_SCALE, SHEET_SCALE)
            self.paint_header(p)
            self.hero(p, self.left, 160.0, self.inner_w)
            y = self.cards_top
            for number, ((title, token, paint), content) in enumerate(zip(self.blocks, self.heights), 1):
                card = QRectF(self.MARGIN, y, SHEET_W - self.MARGIN * 2, self.PAD + self.HEAD + content + self.PAD)
                accent = QColor(getattr(theme, token))
                self.paint_card(p, card, number, title, accent)
                paint(p, self.left, y + self.PAD + self.HEAD, self.inner_w)
                y = card.bottom() + self.GAP
            self.paint_footer(p, self.footer_top)
            p.end()
        return image


# ---- Captions: the same in the window and in the picture --------------------------------------------------


def hero_caption(r):
    days = max(1.0, (r["now"] - r["start"]) / 86400)
    per_day = r["count"] / days
    if per_day >= 1:
        return t("{count} new files a day. Your disk works harder than you do.", count=f"{per_day:.0f}")
    if r["count"]:
        return t("One new file every {days} days. Peaceful.", days=f"{days / r['count']:.0f}")
    return t("Nothing new yet. The calm before the exams.")


def source_items(r):
    sources = r["sources"]
    top = max((item["count"] for item in sources), default=1)
    return [{"label": source_label(item["source"]), "share": item["count"] / top, "color": theme.ACCENT if item["chat"] else theme.FUN_SKY,
             "note": t("{count} files", count=item["count"])} for item in sources]


def sources_caption(r, names=True):
    if r["chat_share"] >= .3:
        return t("{percent}% from WeChat/QQ. The group chat is your second cloud drive.", percent=round(r["chat_share"] * 100))
    top = next((item["source"] for item in r["sources"] if not item["chat"]), None)
    if names and top and top != ".":
        return t("{folder} is where it all happens.", folder=top)
    return t("Spread over {count} folders, a bit here and a bit there.", count=r["folder_count"])


def latest_line(r, names=True):
    latest = r["late_latest"]
    if not latest:
        return t("Not a single save after midnight.")
    if names:
        return t("Latest: {time} a.m., {name}", time=latest["time"], name=latest["row"]["name"])
    return t("Latest: {time} a.m.", time=latest["time"])


def night_caption(r):
    if r["late_count"]:
        return t("At {hour} a.m., you are more punctual than an alarm clock.", hour=r["late_hour"] if r["late_hour"] else 0)
    return t("Not one save after midnight. Enviable sleep.")


def busiest_caption(r):
    busy = r["busiest"]
    count = busy["count"] if busy else 0
    if count >= 10:
        return t("Chasing a deadline, or moving house for your disk?")
    if count >= 3:
        return t("Full speed that day.")
    return t("Even your busiest day kept a steady pace.")


def family_caption(r):
    family = r["family"]
    if family and family["count"] >= sr.FINALS_MIN_VERSIONS:
        return t("After the final comes the final final, and then your advisor's edits.")
    if family:
        return t("Saved {count} times, each one a little better.", count=family["count"])
    return t("No file saved twice. First draft, final draft.")


def hoard_line(r, percent):
    return t("Hoarded {size}, read {percent}%", size=sr.size_text(r["size"]), percent=f"{percent:.0f}")


def shelf_caption(r):
    share = r["opened_size_share"]
    if share < .1:
        return t("The dust on this shelf is thicker than your revision notes.")
    if share < .5:
        return t("The opened books glow. The rest are waiting for you.")
    return t("Most of these have been opened. You really read them.")


def duplicates_caption(r):
    if r["duplicate_extra"] >= 3:
        return t("Downloaded the same paper again and again, in case it ran away?")
    if r["duplicate_extra"]:
        return t("A copy or two, nothing serious.")
    return t("No copies at all. Neat.")


class ExportDialog(QDialog):
    """Before the long picture is saved: whether file names go in it. Off unless chosen; the page remembers the last choice."""

    def __init__(self, names=False, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("Save as a long picture"))
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(3 * theme.SPACE, 3 * theme.SPACE, 3 * theme.SPACE, 3 * theme.SPACE)
        layout.setSpacing(theme.SPACE)
        title = QLabel(t("Save as a long picture"))
        title.setStyleSheet(f"font-size:{theme.FONT_TITLE}px; font-weight:bold; color:{theme.TEXT};")
        layout.addWidget(title)
        note = QLabel(t("One tall picture of this report, sized for a phone, to share with friends."))
        note.setWordWrap(True)
        note.setStyleSheet(f"font-size:{theme.FONT_META}px; color:{theme.TEXT_2};")
        layout.addWidget(note)
        layout.addSpacing(theme.SPACE)
        self.names_box = QCheckBox(t("Show file names in the picture"))
        self.names_box.setChecked(bool(names))
        layout.addWidget(self.names_box)
        hint = QLabel(t("Off by default: the picture shows numbers and badges only."))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"font-size:{theme.FONT_CAPTION}px; color:{theme.TEXT_3}; padding-left:26px;")
        layout.addWidget(hint)
        layout.addSpacing(2 * theme.SPACE)
        buttons = QHBoxLayout()
        buttons.setSpacing(theme.SPACE)
        buttons.addStretch(1)
        self.cancel_button = QPushButton(t("Cancel"))
        self.cancel_button.setCursor(Qt.PointingHandCursor)
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_button)
        self.export_button = QPushButton(t("Choose a folder and save"))
        self.export_button.setObjectName("primary")
        self.export_button.setCursor(Qt.PointingHandCursor)
        self.export_button.setDefault(True)
        self.export_button.clicked.connect(self.accept)
        buttons.addWidget(self.export_button)
        layout.addLayout(buttons)
        self.setMinimumWidth(400)


# ---- The page ---------------------------------------------------------------------------------------------


class Page(StudyPage):
    key = "report"
    title = "Year in files"
    glyph = "chart"

    def __init__(self, host, parent=None):
        super().__init__(host, parent)
        self.period = "term"
        self.rows = []
        self.report = None
        self.signature = None
        self.cards = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.verticalScrollBar().valueChanged.connect(self.check_reveal)
        outer.addWidget(self.scroll)
        holder = QWidget()
        holder.setObjectName("content")
        center = QHBoxLayout(holder)
        # No left margin: the story starts under the page title, which the window already indents.
        center.setContentsMargins(0, theme.SPACE, 3 * theme.SPACE, 5 * theme.SPACE)
        self.column = QWidget()
        self.column.setMaximumWidth(COLUMN)
        self.column.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.story = QVBoxLayout(self.column)
        self.story.setContentsMargins(0, 0, 0, 0)
        self.story.setSpacing(2 * theme.SPACE)
        center.addWidget(self.column, 100)
        center.addStretch(1)
        self.scroll.setWidget(holder)
        self.story.addLayout(self.build_header())
        self.show_names = False  # The export dialog's choice, kept while the app is open.
        self.body = QVBoxLayout()
        self.body.setSpacing(2 * theme.SPACE)
        self.story.addLayout(self.body)
        self.story.addStretch(1)

    def build_header(self):
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE)
        switch = QFrame()
        switch.setObjectName("viewSwitch")  # The window's segmented control: one batch of files, another way of looking.
        segments = QHBoxLayout(switch)
        segments.setContentsMargins(3, 3, 3, 3)
        segments.setSpacing(2)
        self.period_switch = switch
        self.period_buttons = QButtonGroup(self)
        for period in sr.PERIODS:
            b = QPushButton(period_label(period))
            b.setObjectName("view")
            b.setCheckable(True)
            b.setChecked(period == self.period)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, period=period: self.set_period(period))
            self.period_buttons.addButton(b)
            segments.addWidget(b)
        row.addWidget(switch)
        row.addStretch(1)
        self.save_button = QPushButton(t("Save as a long picture…"))
        self.save_button.setObjectName("primary")
        self.save_button.setCursor(Qt.PointingHandCursor)
        self.save_button.clicked.connect(self.open_export)
        row.addWidget(self.save_button)
        return row

    # Data

    def set_period(self, period):
        if period == self.period:
            return
        self.period = period
        self.signature = None
        self.refresh()

    def refresh(self):
        self.rows = sr.load_rows(self.host.core)
        signature = (self.period, len(self.rows), sum(row["mtime"] for row in self.rows), sum(1 for row in self.rows if row["last_used"]))
        if signature == self.signature and self.report is not None:
            QTimer.singleShot(0, self, self.check_reveal)
            return
        self.signature = signature
        self.report = sr.build_report(self.rows, self.period)
        self.rebuild()
        self.host.set_page_caption(self.caption())

    def caption(self):
        if not self.report:
            return ""
        return t("{period}: {count} files", period=period_label(self.period), count=self.report["count"])

    # Story

    def clear(self):
        while self.body.count():
            item = self.body.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.cards = {}

    def add(self, name, card):
        self.cards[name] = card
        self.body.addWidget(card)
        card.show()  # Now rather than on the next turn of the event loop, so it can be laid out and measured at once.
        return card

    def rebuild(self, keep=None):
        """Builds the story. keep: cards already seen, which come back at their last frame, where the view was."""
        self.clear()
        r = self.report
        self.save_button.setEnabled(bool(r["count"]))
        if not r["count"]:
            card = self.add("empty", Card(theme.TEXT_3))
            card.kicker(range_text(r))
            card.text(t("No new files in this period yet."), 19, theme.TEXT)
            card.text(t("Try All time to see everything in the archive."), 14, theme.TEXT_2)
            if r["duplicates"]:
                self.add_duplicates(r)
            QTimer.singleShot(0, self, self.check_reveal)
            return
        self.add_hero(r)
        self.add_sources(r)
        self.add_night(r)
        self.add_busiest(r)
        self.add_family(r)
        self.add_shelf(r)
        if r["badges"]:
            self.add_badges(r)
        self.add_duplicates(r)
        if keep is None:
            self.scroll.verticalScrollBar().setValue(0)
        else:
            # Before anything else runs (settling the layout can run a queued reveal check), so seen cards never replay.
            for name in keep:
                if name in self.cards:
                    self.cards[name].reveal(instant=True)
            self.settle_layout()
        QTimer.singleShot(0, self, self.check_reveal)

    def apply_theme(self):
        """After a switch between light and dark: the same story at once in the new palette, no replay, same place."""
        if self.report is None:
            return
        bar = self.scroll.verticalScrollBar()
        where = bar.value()
        seen = {name for name, card in self.cards.items() if card.revealed}
        self.setUpdatesEnabled(False)
        try:
            self.rebuild(keep=seen)
            self.settle_layout()
            bar.setValue(where)
        finally:
            self.setUpdatesEnabled(True)
        if bar.value() != where:  # The scroll range catches up a moment later.
            QTimer.singleShot(0, self, lambda: bar.setValue(where))

    def add_hero(self, r):
        card = self.add("hero", Card(theme.FUN_GOLD))
        card.kicker(range_text(r))
        card.text(took_in(r["period"]), 19, theme.TEXT)
        card.big(r["count"], lambda value: f"{value:,.0f}", t("new files"), HERO_NUMBER)
        card.text(t("{size} in all", size=sr.size_text(r["size"])), 15, theme.TEXT)
        top = max((item["count"] for item in r["types"]), default=1)
        items = [{"label": type_label(item["type"]), "share": item["count"] / top, "color": type_color(item["type"]),
                  "note": f"{t('{count} files', count=item['count'])} · {sr.size_text(item['size'])}"} for item in r["types"]]
        card.drawing(Painted(len(items) * 30, lambda p, rect, progress: paint_bars(p, rect, items, progress, mono=True)))
        card.caption(hero_caption(r))

    def add_sources(self, r):
        card = self.add("sources", Card(theme.ACCENT))
        card.kicker(t("Where they came from"))
        if r["chat_share"] >= CHAT_LEAD:
            card.big(r["chat_share"] * 100, lambda value: f"{value:.0f}%", t("from WeChat/QQ"))
        else:
            card.big(r["folder_count"], lambda value: f"{value:,.0f}", t("folders in all"))
            if r["chat_count"]:
                card.text(t("{percent}% of them from WeChat/QQ", percent=round(r["chat_share"] * 100)), 15, theme.TEXT)
        items = source_items(r)[:5]
        card.drawing(Painted(len(items) * 30, lambda p, rect, progress: paint_bars(p, rect, items, progress, label_w=150, mono=True)))
        card.caption(sources_caption(r))

    def add_night(self, r):
        card = self.add("night", Card(theme.FUN_VIOLET))
        card.kicker(t("Saved between midnight and 5 a.m."))
        card.big(r["late_count"], lambda value: f"{value:,.0f}", t("saves"))
        card.text(latest_line(r), 14, theme.TEXT_2)
        card.drawing(Painted(124, lambda p, rect, progress: paint_hours(p, rect, r["hours"], progress)))
        card.caption(night_caption(r))

    def add_busiest(self, r):
        busy = r["busiest"]
        card = self.add("busiest", Card(theme.FUN_SKY))
        card.kicker(t("Your busiest day"))
        moment = datetime.fromisoformat(busy["date"])
        card.text(day_text(moment), theme.FONT_HERO, theme.TEXT)
        card.big(busy["count"], lambda value: f"{value:,.0f}", t("files, on a {weekday}", weekday=t(WEEKDAYS[busy["weekday"]])))
        card.caption(busiest_caption(r))

    def add_family(self, r):
        family = r["family"]
        card = self.add("family", Card(theme.FUN_RED))
        card.kicker(t("The file you saved the most"))
        card.big(family["count"] if family else 0, lambda value: f"{value:,.0f}", t("versions saved"))
        if family:
            shown = family["files"][-6:]
            if len(family["files"]) > len(shown):
                card.text(t("{count} earlier versions not shown", count=len(family["files"]) - len(shown)), 13, theme.TEXT_3)
            files = [(row["name"], day_text(datetime.fromtimestamp(sr.saved_at(row)))) for row in shown]
            card.drawing(Painted(len(files) * 30, lambda p, rect, progress: paint_trail(p, rect, files, progress, QColor(theme.FUN_RED)), 1300))
        card.caption(family_caption(r))

    def add_shelf(self, r):
        card = self.add("shelf", Card(theme.FUN_GOLD))
        card.kicker(t("Your shelf: every file is a book, the opened ones are lit"))
        percent = r["opened_size_share"] * 100
        headline = card.text(hoard_line(r, 0 if not fun.reduced() else percent), theme.FONT_HERO, theme.TEXT)
        card.counters.append((headline, percent, lambda value: hoard_line(r, value)))
        biggest = r["biggest"]
        card.text(t("{opened} of {count} files opened · biggest: {name}, {size}", opened=r["opened_count"], count=r["count"],
                    name=biggest["name"], size=sr.size_text(biggest["size"])), 13, theme.TEXT_2)
        self.shelf = card.drawing(Shelf(r["shelf"]))
        legend = QHBoxLayout()
        legend.setSpacing(2 * theme.SPACE)
        for item in r["types"][:6]:
            chip = QLabel(f"■ {type_label(item['type'])}")
            chip.setStyleSheet(f"color:{type_color(item['type'])}; font-size:12px; background:transparent;")
            legend.addWidget(chip)
        legend.addStretch(1)
        card.layout_.addLayout(legend)
        card.caption(shelf_caption(r))

    def add_badges(self, r):
        card = self.add("badges", Card(theme.FUN_PINK))
        card.kicker(t("Your titles this time"))
        items = [(*badge_text(badge, True), badge_color(badge["color"])) for badge in r["badges"]]
        self.badges = card.drawing(Badges(items))

    def add_duplicates(self, r):
        card = self.add("duplicates", Card(theme.FUN_SKY))
        card.kicker(t("Duplicate check-up"))
        card.big(r["duplicate_wasted"], sr.size_text, t("could be freed"))
        card.text(t("Duplicate sets: {groups}, extra copies: {extra}", groups=len(r["duplicates"]), extra=r["duplicate_extra"]), 15, theme.TEXT)
        if r["duplicates"]:
            card.text(t("Nothing is deleted here. Once you have checked, you can delete the extra copies yourself."), 13, theme.TEXT_3)
        card.caption(duplicates_caption(r))
        shown = r["duplicates"][:20]
        boxes = [self.duplicate_group(group) for group in shown]
        for box in boxes:
            card.layout_.addSpacing(theme.SPACE)
            card.layout_.addWidget(box)
        card.on_reveal.append(lambda: stagger_in(boxes))
        if len(r["duplicates"]) > len(shown):
            card.text(t("{count} more sets not listed", count=len(r["duplicates"]) - len(shown)), 13, theme.TEXT_3)

    def duplicate_group(self, group):
        box = QFrame()
        box.setObjectName("dupGroup")
        box.setStyleSheet("QFrame#dupGroup { background:transparent; }")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, theme.SPACE, 0, 0)
        layout.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(theme.SPACE, 0, theme.SPACE, theme.SPACE // 2)
        name = QLabel(group["name"])
        name.setTextFormat(Qt.PlainText)
        name.setStyleSheet(f"color:{theme.TEXT}; font-size:14px; background:transparent;")
        head.addWidget(name, 1)
        how = t("Same content") if group["by"] == "hash" else t("Same size, similar name")
        note = QLabel(f"{how} · {t('{count} copies', count=len(group['copies']))} · {t('{size} extra', size=sr.size_text(group['wasted']))}")
        note.setStyleSheet(f"color:{theme.FUN_SKY}; font-size:12px; background:transparent;")
        head.addWidget(note)
        layout.addLayout(head)
        for index, row in enumerate(group["copies"]):
            frame = DupRow()
            frame.setToolTip(row["path"])
            frame.clicked.connect(lambda file_id=row["id"]: self.host.select_file(file_id))
            line = QHBoxLayout(frame)
            line.setContentsMargins(theme.SPACE, theme.SPACE // 2, theme.SPACE // 2, theme.SPACE // 2)
            line.setSpacing(theme.SPACE)
            folder = sr.folder_of(row) or t("Top of the folder")
            where = Link(folder if row["name"] == group["name"] else f"{folder}  \u00b7  {row['name']}", theme.TEXT_2, 13)
            line.addWidget(where, 1)
            if sr.is_chat_path(row["relative_path"]):
                chat = QLabel(t("From WeChat/QQ"))
                chat.setStyleSheet(f"color:{theme.ACCENT}; font-size:11px; border:1px solid {theme.HAIRLINE_STRONG}; border-radius:{theme.RADIUS_SMALL // 2 + 2}px; padding:0px 6px; background:transparent;")
                chat.setFixedHeight(2 * theme.SPACE + 4)
                line.addWidget(chat)
            when = datetime.fromtimestamp(sr.saved_at(row)).strftime("%Y-%m-%d")
            stamp = QLabel(f"{t('Earliest copy')} · {when}" if index == 0 else when)
            stamp.setStyleSheet(f"color:{theme.ACCENT if index == 0 else theme.TEXT_3}; font-size:12px; background:transparent;")
            line.addWidget(stamp)
            line.addWidget(_quiet(t("Show in folder"), lambda _=False, file_id=row["id"]: self.host.reveal_file(file_id)))
            line.addWidget(_quiet(t("Copy path"), lambda _=False, path=row["path"]: self.copy_path(path)))
            layout.addWidget(frame)
        return box

    def copy_path(self, path):
        QApplication.clipboard().setText(path)
        fun.toast(self, t("Path copied"), 2.0)

    # Motion

    def check_reveal(self, *args):
        if not self.isVisible():
            return
        if not self.settle_layout():
            # Cards that were just added start squeezed into one screen and would all read as visible; look again once laid out.
            QTimer.singleShot(30, self, self.check_reveal)
            return
        viewport = self.scroll.viewport()
        for card in self.cards.values():
            if card.revealed:
                continue
            top = card.mapTo(viewport, QPoint(0, 0)).y()
            if top < viewport.height() - 60 and top + card.height() > 0:
                card.reveal()

    def settle_layout(self):
        """Lays new cards out now. Until the scroll area grows, they sit squeezed into one screen. True once in place."""
        QApplication.sendPostedEvents()  # The pending layout requests: the cards take their places and the scroll area grows.
        for card in self.cards.values():
            need = card.heightForWidth(card.width())
            if need < 0 or card.height() < max(need, card.minimumSizeHint().height()) - 2:
                return False
        return True

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self, self.check_reveal)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self.check_reveal)

    def scroll_to(self, name):
        """Brings a card to the top of the view, for screenshots and links."""
        card = self.cards.get(name)
        if card:
            self.settle_layout()
            self.scroll.verticalScrollBar().setValue(card.mapTo(self.scroll.widget(), QPoint(0, 0)).y() - 8)
            self.check_reveal()

    # Sharing

    def open_export(self):
        """The export dialog: whether names go in the picture is decided here, at export time. Returns the dialog."""
        if not self.report:
            return None
        dialog = ExportDialog(self.show_names, self)
        dialog.accepted.connect(lambda: self.export_chosen(dialog.names_box.isChecked()))
        dialog.open()
        return dialog

    def export_chosen(self, names):
        self.show_names = names
        self.save_picture()

    def save_picture(self):
        if not self.report:
            return
        folder = QFileDialog.getExistingDirectory(self, t("Choose where to save the picture"))
        if folder:
            self.export_to(folder)

    def roo_signature(self):
        """Roo, small, to sign the picture at the bottom; None when the window cannot draw her."""
        maker = getattr(self.host, "roo_portrait", None)
        try:
            return maker(96 * SHEET_SCALE) if maker else None
        except Exception:
            return None

    def export_to(self, folder, names=None):
        """Saves the report as one tall picture in a folder the person chose. Returns the path, or None."""
        names = self.show_names if names is None else names
        sheet = ShareSheet(self.report, names, self.roo_signature())
        stem = f"{t('Year in files')}-{period_label(self.period)}-{datetime.fromtimestamp(self.report['now']).strftime('%Y-%m-%d')}"
        path = Path(folder) / f"{stem}.png"
        number = 2
        while path.exists():
            path = Path(folder) / f"{stem} ({number}).png"
            number += 1
        saved = sheet.image().save(str(path), "PNG")
        if not saved:
            fun.toast(self, t("Could not save the picture there."), 4, check=False)
            return None
        fun.toast(self, t("Saved {name} in {folder}", name=path.name, folder=str(folder)), 4)
        fun.stamp(self.save_button, t("Picture saved"), size=16)  # Red ink, in either palette.
        self.host.roo_say(t("Ready to share!"), "happy", 3)
        return path
