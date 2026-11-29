"""Exam routes: every exam season as a line on a metro map, with a countdown on top.

Each route is a thick coloured line; its stations are the steps with their dates.
Passed stations dim, the next one pulses, and a small train sits between the
last station passed and the next, placed by date. Stations on the same day on
different routes become an interchange. Dates found in the person's own files
wait in a side panel as suggestions; nothing is added until they click.
"""
from __future__ import annotations

import math
import re
from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QToolTip, QVBoxLayout, QWidget,
)

import fun
import study_timeline as logic
from i18n import app_name, t
from study_kit import StudyPage
from theme import ACCENT, BG, FUN_RED, HAIRLINE, HAIRLINE_STRONG, RAISED, TEXT, TEXT_2, TEXT_3

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
FUZZY = {"early": "Early {month}", "mid": "Mid {month}", "late": "Late {month}"}
PAPER = QColor("#F3EFE4")
INK = QColor("#1C1B18")

LEFT_PAD = 64.0  # Where the first column sits.
RIGHT_PAD = 120.0  # Room for the terminus and the add button.
TOP = 38.0
ROW_H = 118.0
LINE_AT = 72.0  # The line's height inside its row; the route's badge sits above the names.
COL_MIN, COL_MAX = 80.0, 150.0
PASSED_COL = 66.0  # Columns holding only passed stations are narrower, so the road ahead gets the room.
LINE_W = 8.0
RADIUS = 8.0
DRAW_IN_MS = 1200
TEAR_MS = 1300


# ---------------------------------------------------------------- wording

def _date(value):
    return date.fromisoformat(value) if value else None


def long_date(day: date) -> str:
    return t("{month}/{day}/{year}", year=day.year, month=day.month, day=day.day)


def month_day(day: date) -> str:
    return t("{month}/{day}", month=day.month, day=day.day)


def fuzzy_text(station) -> str:
    day = _date(station["date_start"])
    return t(FUZZY[station["fuzzy"]], month=t(MONTHS[day.month - 1]))


def short_date(station, this_year) -> str:
    """Compact, for the map: 11.29, 10.15-24, 12.28-1.10, 2027.3.14."""
    start, end = _date(station["date_start"]), _date(station["date_end"] or station["date_start"])
    if start is None:
        return t("TBA")
    year = f"{start.year}." if start.year != this_year else ""
    if station.get("fuzzy") in FUZZY:
        return (f"{start.year} " if year else "") + fuzzy_text(station)
    text = f"{year}{start.month}.{start.day}"
    if end != start:
        text += f"–{end.day}" if (end.year, end.month) == (start.year, start.month) else f"–{end.month}.{end.day}"
    return text


def full_date(station) -> str:
    """For the countdown and tooltips: the long date, weekday and time."""
    start, end = _date(station["date_start"]), _date(station["date_end"] or station["date_start"])
    if start is None:
        return t("To be announced")
    if station.get("fuzzy") in FUZZY:
        return t("{year} {when}", year=start.year, when=fuzzy_text(station))
    text = f"{long_date(start)} {t(WEEKDAYS[start.weekday()])}"
    if station.get("time"):
        text += f" {station['time']}"
    if end != start:
        text += f" – {month_day(end) if end.year == start.year else long_date(end)}"
        if station.get("end_time"):
            text += f" {station['end_time']}"
    elif station.get("end_time"):
        text += f"–{station['end_time']}"
    return text


def days_text(station, on) -> str:
    start, end = _date(station["date_start"]), _date(station["date_end"] or station["date_start"])
    if start is None:
        return t("Date to be announced")
    if start < on <= end:
        left = (end - on).days
        return t("Under way, ends today") if left == 0 else t("Under way, {days} days left", days=left)
    days = (start - on).days
    if days == 0:
        return t("Today")
    if days == 1:
        return t("Tomorrow")
    if days < 0:
        return t("{days} days ago", days=-days)
    return t("In {days} days", days=days)


def route_name(route) -> str:
    return t(route["name"])


def station_name(station) -> str:
    return t(station["name"])


def color_of(route, alpha=1.0) -> QColor:
    color = QColor(route["color"] or ACCENT)
    color.setAlphaF(alpha)
    return color


def elide(text, font, width):
    return QFontMetrics(font).elidedText(text, Qt.ElideRight, int(max(10, width)))


# ---------------------------------------------------------------- the tear-off calendar

class Countdown(QWidget):
    """The next station across every route, on a desk calendar that tears pages off when shown."""

    CARD = QRectF(2, 6, 112, 120)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(132)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.next = None  # (route, station, days)
        self.others = []
        self.on = logic.today()
        self.tear = 1.0
        self.pages = [0]
        self.animation = None

    def sizeHint(self):
        return QSize(600, 132)

    def set_state(self, found, route_list, on):
        self.next, self.on = found, on
        self.others = [route for route in route_list if route.get("next")][:4]
        self.update()

    def value(self):
        if not self.next:
            return None
        route, station, days = self.next
        start = _date(station["date_start"])
        end = _date(station["date_end"] or station["date_start"])
        if start < self.on <= end:
            return (end - self.on).days
        return days

    def flip(self):
        """Tears a few pages off down to today's number. The final page at once with reduced motion."""
        value = self.value()
        if value is None:
            self.tear, self.pages = 1.0, [0]
            self.update()
            return
        extra = min(5, max(3, value // 7 + 3))
        self.pages = [value + extra - i for i in range(extra + 1)]
        self.tear = 0.0

        def step(x):
            self.tear = x
            self.update()

        self.animation = fun.tween(self, TEAR_MS, step, curve=QEasingCurve.Linear)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        self.paint(p, self.width())

    def paint(self, p, width, final=False):
        card = self.CARD
        value = self.value()
        ongoing = False
        if self.next:
            route, station, days = self.next
            ongoing = _date(station["date_start"]) < self.on
            accent = color_of(route)
        else:
            route = station = None
            accent = QColor(FUN_RED)
        # Pages underneath, for a stack that has some thickness.
        p.setPen(Qt.NoPen)
        for depth in (2, 1):
            shade = QColor(PAPER).darker(100 + depth * 14)
            p.setBrush(shade)
            p.drawRoundedRect(card.adjusted(depth * 2, depth * 3, depth * 2, depth * 3), 8, 8)
        body = QRectF(card.left(), card.top() + 26, card.width(), card.height() - 26)
        tear = 1.0 if final else self.tear
        pages = self.pages if len(self.pages) > 1 and not final else [value if value is not None else 0]
        count = len(pages) - 1
        position = tear * count
        index = min(count, int(position))
        share = position - index if index < count else 0.0
        under = pages[min(count, index + 1)] if share > 0 else pages[index]
        self._page(p, body, under, value is None, ongoing)
        if share > 0:
            p.save()
            ease = fun.ease_out_cubic(share)
            p.translate(body.topLeft() + QPointF(ease * 18, ease * 46))
            p.rotate(-ease * 28)
            p.setOpacity(max(0.0, 1 - ease * 1.1))
            self._page(p, QRectF(0, 0, body.width(), body.height()), pages[index], False, ongoing, torn=True)
            p.restore()
        # The binding, which stays when pages tear off.
        head = QRectF(card.left(), card.top(), card.width(), 30)
        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)
        path.addRoundedRect(head, 8, 8)
        path.addRect(QRectF(head.left(), head.top() + 14, head.width(), head.height() - 14))
        p.setPen(Qt.NoPen)
        p.setBrush(accent if self.next else QColor(HAIRLINE_STRONG))
        p.drawPath(path.simplified())
        p.setBrush(QColor(BG))
        for x in (head.left() + 26, head.right() - 26):
            p.drawEllipse(QPointF(x, head.top() + 8), 3.2, 3.2)
        p.setFont(fun.font(12, bold=True))
        p.setPen(QColor(INK))
        header = t("Ends in") if ongoing else t("Days to go")
        if value == 0 and not ongoing:
            header = month_day(self.on)
        p.drawText(head.adjusted(0, 12, 0, 0), Qt.AlignHCenter | Qt.AlignVCenter, header if self.next else t("No date yet"))
        # Words beside the calendar.
        x = card.right() + 22
        right = width - 8
        others = [r for r in self.others if not self.next or r["id"] != self.next[0]["id"]]
        list_w = 250 if others and width > 760 else 0
        text_w = right - x - list_w - (24 if list_w else 0)
        if self.next:
            p.setFont(fun.font(12))
            p.setPen(QColor(TEXT_3))
            p.drawText(QRectF(x, 12, text_w, 18), Qt.AlignLeft | Qt.AlignVCenter, t("Next stop"))
            p.setFont(fun.font(19))
            p.setPen(QColor(TEXT))
            title = f"{route_name(route)} · {station_name(station)}"
            p.drawText(QRectF(x, 32, text_w, 28), Qt.AlignLeft | Qt.AlignVCenter, elide(title, p.font(), text_w))
            p.setFont(fun.font(13))
            p.setPen(QColor(TEXT_2))
            p.drawText(QRectF(x, 62, text_w, 20), Qt.AlignLeft | Qt.AlignVCenter, elide(full_date(station), p.font(), text_w))
            p.setPen(accent)
            p.drawText(QRectF(x, 84, text_w, 20), Qt.AlignLeft | Qt.AlignVCenter, elide(days_text(station, self.on), p.font(), text_w))
            if station.get("sources"):
                p.setFont(fun.font(12))
                p.setPen(QColor(TEXT_3))
                source = t("From {file}", file=station["sources"][0]["name"])
                p.drawText(QRectF(x, 106, text_w, 18), Qt.AlignLeft | Qt.AlignVCenter, elide(source, p.font(), text_w))
        else:
            p.setFont(fun.font(16))
            p.setPen(QColor(TEXT))
            p.drawText(QRectF(x, 30, text_w, 26), Qt.AlignLeft | Qt.AlignVCenter, t("No countdown yet"))
            p.setFont(fun.font(13))
            p.setPen(QColor(TEXT_2))
            p.drawText(QRectF(x, 60, text_w, 40), Qt.AlignLeft | Qt.TextWordWrap,
                       t("Add a route, or fill in a date, and the next stop shows up here."))
        if list_w:
            lx = right - list_w
            p.setPen(QPen(QColor(HAIRLINE), 1))
            p.drawLine(QPointF(lx - 12, 14), QPointF(lx - 12, 120))
            p.setFont(fun.font(12))
            p.setPen(QColor(TEXT_3))
            p.drawText(QRectF(lx, 10, list_w, 18), Qt.AlignLeft | Qt.AlignVCenter, t("Each route"))
            for row, other in enumerate(others[:4]):
                y = 32 + row * 23
                p.setPen(Qt.NoPen)
                p.setBrush(color_of(other))
                p.drawRoundedRect(QRectF(lx, y + 5, 12, 8), 4, 4)
                stop = other["next_dated"] or other["next"]
                when = days_text(stop, self.on) if stop["date_start"] else t("TBA")
                p.setFont(fun.font(12))
                fm = QFontMetrics(p.font())
                when_w = fm.horizontalAdvance(when) + 4
                p.setPen(QColor(TEXT_2))
                p.drawText(QRectF(lx + 20, y, list_w - 24 - when_w, 18), Qt.AlignLeft | Qt.AlignVCenter,
                           elide(f"{route_name(other)} · {station_name(stop)}", p.font(), list_w - 26 - when_w))
                p.setPen(color_of(other))
                p.drawText(QRectF(lx, y, list_w, 18), Qt.AlignRight | Qt.AlignVCenter, when)

    def _page(self, p, rect, value, empty, ongoing, torn=False):
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(PAPER)
        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)
        path.addRoundedRect(rect, 8, 8)
        path.addRect(QRectF(rect.left(), rect.top(), rect.width(), 10))
        p.drawPath(path.simplified())
        if torn:  # A ragged top edge where the page came off the binding.
            p.setBrush(QColor(BG))
            for i in range(int(rect.width() // 8)):
                p.drawEllipse(QPointF(rect.left() + 4 + i * 8, rect.top() - 1), 2.2, 2.2)
        p.setPen(INK)
        if empty:
            p.setFont(fun.font(40))
            p.drawText(rect.adjusted(0, -8, 0, 0), Qt.AlignCenter, "–")
        elif value == 0 and not ongoing:
            p.setFont(fun.font(30, bold=True))
            p.drawText(rect.adjusted(0, -6, 0, 0), Qt.AlignCenter, t("Today"))
            p.setFont(fun.font(11))
            p.setPen(QColor("#6E6B62"))
            p.drawText(rect.adjusted(0, 0, 0, -8), Qt.AlignHCenter | Qt.AlignBottom, t("Go for it"))
        else:
            size = 56 if value < 100 else 42 if value < 1000 else 32
            p.setFont(fun.font(size, bold=True))
            p.drawText(rect.adjusted(0, -10, 0, 0), Qt.AlignCenter, str(value))
            p.setFont(fun.font(12))
            p.setPen(QColor("#6E6B62"))
            p.drawText(rect.adjusted(0, 0, 0, -8), Qt.AlignHCenter | Qt.AlignBottom, t("days"))
        p.restore()


# ---------------------------------------------------------------- the metro map

class MetroMap(QWidget):
    """The routes, drawn as lines with stations. The page handles what clicks mean."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setMouseTracking(True)
        self.routes = []
        self.columns, self.count, self.today_col = {}, 0, -.5
        self.on = logic.today()
        self.global_next = None
        self.col_w = COL_MIN
        self.xs = []
        self.view_left = 0.0
        self.drawn = 1.0
        self.hits = []  # (rect, kind, route, station)
        self.hover = None
        self.selected = None
        self.ticker = fun.Ticker(self)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_routes(self, route_list, on, global_next, width):
        self.routes, self.on = route_list, on
        self.global_next = global_next[1]["id"] if global_next else None
        self.columns, self.count, self.today_col = logic.layout_columns(route_list, on)
        passed = set(range(self.count))
        for route in route_list:
            for station in route["stations"]:
                if station["state"] not in logic.PASSED:
                    passed.discard(self.columns[station["id"]])
        ahead = max(1, self.count - len(passed))
        room = width - LEFT_PAD - RIGHT_PAD - PASSED_COL * len(passed)
        self.col_w = max(COL_MIN, min(COL_MAX, room / ahead))
        self.xs, x = [], LEFT_PAD
        for column in range(self.count):
            self.xs.append(x)
            x += PASSED_COL if column in passed and column + 1 in passed | {self.count} else self.col_w
        self.setFixedSize(self.map_size(width))
        self.update()

    def map_size(self, width):
        needed = (self.xs[-1] if self.xs else LEFT_PAD) + RIGHT_PAD
        rows = max(1, len(self.routes))
        return QSize(int(max(width, needed)), int(TOP + rows * ROW_H + 8))

    def x_of(self, column):
        if not self.xs:
            return LEFT_PAD
        if column <= 0:
            return self.xs[0] + column * PASSED_COL
        if column >= len(self.xs) - 1:
            return self.xs[-1] + (column - len(self.xs) + 1) * self.col_w
        low = int(column)
        share = column - low
        return self.xs[low] + (self.xs[low + 1] - self.xs[low]) * share

    def gap_after(self, column):
        if column + 1 < len(self.xs):
            return self.xs[column + 1] - self.xs[column]
        return self.col_w

    def line_y(self, row):
        return TOP + row * ROW_H + LINE_AT

    def draw_in(self):
        self.drawn = 0.0

        def step(x):
            self.drawn = x
            self.update()

        fun.tween(self, DRAW_IN_MS, step, curve=QEasingCurve.InOutCubic)

    # Painting -------------------------------------------------------

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        self.paint_map(p, self.width(), self.ticker.seconds, self.drawn)

    def paint_map(self, p, width, seconds=0.0, drawn=1.0, poster=False):
        self.hits = []
        if not self.routes:
            return
        reach = drawn * (width + 40) if drawn < 1 else 1e9
        bottom = TOP + len(self.routes) * ROW_H - 18
        # Today, as a dashed line through every route.
        tx = self.x_of(self.today_col)
        p.setPen(QPen(QColor(HAIRLINE_STRONG), 1, Qt.DashLine))
        p.drawLine(QPointF(tx, TOP - 6), QPointF(tx, bottom))
        p.setFont(fun.font(12))
        tag = f"{t('Today')} {self.on.month}.{self.on.day}"
        tw = QFontMetrics(p.font()).horizontalAdvance(tag) + 16
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(RAISED))
        p.drawRoundedRect(QRectF(tx - tw / 2, TOP - 30, tw, 20), 10, 10)
        p.setPen(QColor(TEXT_2))
        p.drawText(QRectF(tx - tw / 2, TOP - 30, tw, 20), Qt.AlignCenter, tag)
        interchanges = self._interchanges()
        for row, route in enumerate(self.routes):
            self._paint_route(p, row, route, seconds, reach, interchanges)
        self._paint_interchanges(p, interchanges, reach)
        for row, route in enumerate(self.routes):
            self._paint_stations(p, row, route, seconds, reach, interchanges, poster)
        for row, route in enumerate(self.routes):
            self._paint_header(p, row, route)

    def _interchanges(self):
        """Columns where stations on different routes share a date: {column: [(row, station)]}."""
        found = {}
        for row, route in enumerate(self.routes):
            for station in route["stations"]:
                if station["date_start"]:
                    found.setdefault((self.columns[station["id"]], station["date_start"]), []).append((row, station))
        return {key[0]: value for key, value in found.items() if len({row for row, _ in value}) > 1}

    def _station_x(self, station):
        return self.x_of(self.columns.get(station["id"], 0))

    def _train_x(self, route):
        stations = route["stations"]
        start, end, share = route["train"]
        left = self._station_x(stations[start]) if start >= 0 else self._station_x(stations[0]) - 48
        right = self._station_x(stations[end]) if end < len(stations) else self._station_x(stations[-1]) + 48
        if right - left < 48:
            return (left + right) / 2
        return max(left + 24, min(right - 24, left + (right - left) * share))

    def _paint_route(self, p, row, route, seconds, reach, interchanges):
        y = self.line_y(row)
        stations = route["stations"]
        color = color_of(route)
        if not stations:
            p.setPen(QPen(color_of(route, .5), LINE_W, Qt.DashLine, Qt.RoundCap))
            x0 = self.x_of(0) - 20
            p.drawLine(QPointF(x0, y), QPointF(min(reach, x0 + 160), y))
            plus = QRectF(x0 + 172, y - 12, 24, 24)
            self._plus(p, plus, color)
            p.setFont(fun.font(12))
            p.setPen(QColor(TEXT_3))
            p.drawText(QRectF(plus.right() + 8, y - 10, 200, 20), Qt.AlignLeft | Qt.AlignVCenter, t("Add a station"))
            self.hits.append((plus.adjusted(-4, -4, 210, 4), "add", route, None))
            return
        train = self._train_x(route)
        x0 = min(self._station_x(stations[0]) - 26, train - 22)
        x1 = max(self._station_x(stations[-1]) + 26, train + 22)
        p.save()
        p.setClipRect(QRectF(0, y - 40, reach, 80))
        p.setPen(QPen(color_of(route, .32), LINE_W, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(x0, y), QPointF(max(x0, min(train, x1)), y))
        p.setPen(QPen(color, LINE_W, Qt.SolidLine, Qt.RoundCap))
        if train < x1:
            p.drawLine(QPointF(max(x0, train), y), QPointF(x1, y))
        # The terminus: where this route ends, and where to add another station.
        p.setFont(fun.font(12, bold=True))
        flag = QRectF(x1 + 8, y - 11, QFontMetrics(p.font()).horizontalAdvance(t("Ashore")) + 16, 22)
        p.setPen(Qt.NoPen)
        p.setBrush(color if route.get("next") is None else color_of(route, .18))
        p.drawRoundedRect(flag, 11, 11)
        p.setFont(fun.font(12, bold=True))
        p.setPen(INK if route.get("next") is None else color)
        p.drawText(flag, Qt.AlignCenter, t("Ashore"))
        plus = QRectF(flag.right() + 12, y - 11, 22, 22)
        self._plus(p, plus, color)
        self.hits.append((plus.adjusted(-3, -3, 3, 3), "add", route, None))
        p.restore()

    def _paint_header(self, p, row, route):
        y = self.line_y(row)
        stations = route["stations"]
        color = color_of(route)
        # The route's badge and next stop, above its line; they stay in view while the map scrolls.
        left = self.view_left + 16
        p.setFont(fun.font(13, bold=True))
        name = elide(route_name(route), p.font(), 160)
        badge_w = QFontMetrics(p.font()).horizontalAdvance(name) + 20
        badge = QRectF(left, y - LINE_AT + 6, badge_w, 24)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(badge, 6, 6)
        p.setPen(INK)
        p.drawText(badge, Qt.AlignCenter, name)
        self.hits.append((badge.adjusted(-4, -4, 4, 4), "route", route, None))
        stop = route.get("next_dated") or route.get("next")
        p.setFont(fun.font(12))
        text_x = badge.right() + 12
        if stop is not None:
            words = t("Next: {station}", station=station_name(stop))
            when = days_text(stop, self.on) if stop["date_start"] else t("Date to be announced")
            metrics = QFontMetrics(p.font())
            words_w = metrics.horizontalAdvance(words)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(BG))
            p.drawRoundedRect(QRectF(text_x - 6, badge.top() + 2, words_w + metrics.horizontalAdvance(when) + 22, 20), 4, 4)
            p.setPen(QColor(TEXT_2))
            p.drawText(QRectF(text_x, badge.top(), 400, 24), Qt.AlignLeft | Qt.AlignVCenter, words)
            p.setPen(color)
            p.drawText(QRectF(text_x + words_w + 10, badge.top(), 300, 24), Qt.AlignLeft | Qt.AlignVCenter, when)
        elif stations:
            p.setPen(color)
            p.drawText(QRectF(text_x, badge.top(), 300, 24), Qt.AlignLeft | Qt.AlignVCenter, t("Made it!"))

    def _plus(self, p, rect, color):
        p.setPen(QPen(QColor(HAIRLINE_STRONG), 1.2, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(rect)
        p.setPen(QPen(QColor(TEXT_2), 1.6, Qt.SolidLine, Qt.RoundCap))
        c = rect.center()
        p.drawLine(QPointF(c.x() - 5, c.y()), QPointF(c.x() + 5, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - 5), QPointF(c.x(), c.y() + 5))

    def _paint_interchanges(self, p, interchanges, reach):
        for column, members in interchanges.items():
            x = self.x_of(column)
            if x > reach:
                continue
            rows = sorted(row for row, _ in members)
            top, low = self.line_y(rows[0]) - 12, self.line_y(rows[-1]) + 12
            p.setPen(QPen(QColor(TEXT), 2.2))
            p.setBrush(QColor(BG))
            p.drawRoundedRect(QRectF(x - 12, top, 24, low - top), 12, 12)

    def _paint_stations(self, p, row, route, seconds, reach, interchanges, poster):
        y = self.line_y(row)
        color = color_of(route)
        for station in route["stations"]:
            x = self._station_x(station)
            if x - 10 > reach:
                continue
            grow = min(1.0, (reach - x + 10) / 70) if reach < 1e8 else 1.0
            pop = fun.ease_out_back(grow, 2.4) if grow < 1 else 1.0
            state = station["state"]
            column = self.columns[station["id"]]
            interchange = column in interchanges and any(s["id"] == station["id"] for _, s in interchanges[column])
            dim = state in logic.PASSED
            is_next = route.get("next") is not None and station["id"] == route["next"]["id"] and state != "tbd"
            centre = QPointF(x, y)
            if (is_next or station["id"] == self.global_next) and not poster:
                phase = (seconds * .7) % 1.0
                halo = QColor(color)
                halo.setAlphaF((1 - phase) * (.55 if station["id"] == self.global_next else .35))
                p.setPen(Qt.NoPen)
                p.setBrush(halo)
                p.drawEllipse(centre, RADIUS + 3 + phase * 13, RADIUS + 3 + phase * 13)
            p.save()
            p.translate(centre)
            p.scale(pop, pop)
            r = RADIUS + (1.5 if interchange or is_next else 0)
            if state == "done":
                p.setPen(QPen(color_of(route, .55), 3))
                p.setBrush(color_of(route, .55))
                p.drawEllipse(QPointF(0, 0), r, r)
                p.setPen(QPen(QColor(BG), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                tick = QPainterPath(QPointF(-4, 0))
                tick.lineTo(-1, 3)
                tick.lineTo(4.5, -3.5)
                p.setBrush(Qt.NoBrush)
                p.drawPath(tick)
            elif state == "tbd":
                p.setPen(QPen(QColor(TEXT_3), 2, Qt.DashLine))
                p.setBrush(QColor(BG))
                p.drawEllipse(QPointF(0, 0), r, r)
            else:
                p.setPen(QPen(color_of(route, .45) if dim else (QColor(TEXT) if interchange else color), 3.2))
                p.setBrush(QColor(BG) if not is_next else QColor(TEXT))
                p.drawEllipse(QPointF(0, 0), r, r)
            if self.selected == station["id"] or self.hover == station["id"]:
                p.setPen(QPen(QColor(ACCENT), 1.6))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(0, 0), r + 5, r + 5)
            p.restore()
            # Name above, date below. At an interchange they sit on a patch of background, so the connector passes behind.
            p.setOpacity(min(1.0, grow * 1.4) * (.5 if dim else 1.0))
            name_font = fun.font(13, bold=is_next)
            label_w = max(PASSED_COL, min(self.gap_after(column), self.col_w)) - 8
            name = elide(station_name(station), name_font, label_w + 12)
            when = short_date(station, self.on.year)
            box = QRectF(x - label_w / 2 - 10, y - 34, label_w + 20, 18)
            under = box.translated(0, 50)
            if interchange:
                faded = p.opacity()
                p.setOpacity(min(1.0, grow * 1.4))
                for text, font, rect in ((name, name_font, box), (when, fun.font(12), under)):
                    wide = QFontMetrics(font).horizontalAdvance(text) + 8
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(BG))
                    p.drawRoundedRect(QRectF(x - wide / 2, rect.top(), wide, rect.height()), 4, 4)
                p.setOpacity(faded)
            p.setFont(name_font)
            p.setPen(QColor(TEXT) if state != "tbd" else QColor(TEXT_2))
            p.drawText(box, Qt.AlignHCenter | Qt.AlignVCenter, name)
            p.setFont(fun.font(12))
            p.setPen(color if is_next else QColor(TEXT_3))
            p.drawText(under, Qt.AlignHCenter | Qt.AlignVCenter, when)
            p.setOpacity(1.0)
            self.hits.append((QRectF(x - 16, y - 36, 32, 72), "station", route, station))
        if route["stations"] and self._train_x(route) < reach:
            self._paint_train(p, QPointF(self._train_x(route), y), color, seconds)

    def _paint_train(self, p, at, color, seconds):
        """A small tram riding the line, bobbing a little while it waits."""
        bob = math.sin(seconds * 5) * 1.0
        p.save()
        p.translate(at + QPointF(0, bob))
        body = QRectF(-15, -8, 30, 15)
        p.setPen(QPen(QColor(BG), 1.5))
        p.setBrush(QColor(TEXT))
        p.drawRoundedRect(body, 5, 5)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRect(QRectF(-15, 2, 30, 3))
        p.setBrush(QColor(BG))
        for wx in (-10, -3, 4):
            p.drawRoundedRect(QRectF(wx, -5, 5, 5), 1, 1)
        p.setBrush(QColor(INK))
        p.drawEllipse(QPointF(-8, 8), 2.4, 2.4)
        p.drawEllipse(QPointF(8, 8), 2.4, 2.4)
        p.setPen(QPen(QColor(TEXT_2), 1.2))
        p.drawLine(QPointF(0, -8), QPointF(-4, -13))
        p.restore()

    # Pointer ---------------------------------------------------------

    def hit(self, point):
        for rect, kind, route, station in reversed(self.hits):
            if rect.contains(QPointF(point)):
                return kind, route, station
        return None, None, None

    def mouseMoveEvent(self, event):
        kind, route, station = self.hit(event.position())
        hover = station["id"] if station else None
        self.setCursor(Qt.PointingHandCursor if kind else Qt.ArrowCursor)
        if hover != self.hover:
            self.hover = hover
            self.update()

    def leaveEvent(self, event):
        self.hover = None
        self.update()

    def mousePressEvent(self, event):
        kind, route, station = self.hit(event.position())
        if event.button() == Qt.RightButton:
            if kind == "station":
                self.page.station_menu(route, station, event.globalPosition().toPoint())
            elif kind in ("route", "add"):
                self.page.route_menu(route, event.globalPosition().toPoint())
            else:
                row = int((event.position().y() - TOP + 10) // ROW_H)
                if 0 <= row < len(self.routes):
                    self.page.route_menu(self.routes[row], event.globalPosition().toPoint())
            return
        if event.button() != Qt.LeftButton:
            return
        if kind == "station":
            self.selected = station["id"]
            self.update()
            self.page.station_clicked(route, station)
        elif kind == "add":
            self.page.edit_station(route, None)
        elif kind == "route":
            self.page.route_menu(route, event.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, event):
        kind, route, station = self.hit(event.position())
        if kind == "station" and event.button() == Qt.LeftButton:
            self.page.station_double_clicked(route, station)

    def event(self, event):
        if event.type() == event.Type.ToolTip:
            kind, route, station = self.hit(event.position() if hasattr(event, "position") else QPointF(event.pos()))
            if station:
                lines = [f"{route_name(route)} · {station_name(station)}", full_date(station)]
                if station["date_start"]:
                    lines.append(days_text(station, self.on))
                for extra in (station.get("note"), station.get("hint")):
                    if extra:
                        lines.append(t(extra))
                for source in station["sources"][:2]:
                    lines.append(t("From {file}", file=source["name"]))
                QToolTip.showText(event.globalPos(), "\n".join(lines), self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)


class Poster(QWidget):
    """What the export saves: a title, the countdown and the whole map, for sharing."""

    def __init__(self, countdown, metro):
        super().__init__()
        self.countdown, self.metro = countdown, metro
        size = metro.map_size(metro.width())
        self.resize(max(900, size.width() + 48), size.height() + 230)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.fillRect(self.rect(), QColor(BG))
        p.setFont(fun.font(26))
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(24, 18, self.width() - 48, 36), Qt.AlignLeft | Qt.AlignVCenter, t("My exam routes"))
        p.setFont(fun.font(13))
        p.setPen(QColor(TEXT_3))
        p.drawText(QRectF(24, 18, self.width() - 48, 36), Qt.AlignRight | Qt.AlignVCenter, long_date(self.countdown.on))
        p.save()
        p.translate(24, 64)
        self.countdown.paint(p, self.width() - 48, final=True)
        p.restore()
        p.setPen(QPen(QColor(HAIRLINE), 1))
        p.drawLine(QPointF(24, 206), QPointF(self.width() - 24, 206))
        p.save()
        p.translate(24, 212)
        hits, left = list(self.metro.hits), self.metro.view_left
        self.metro.view_left = 0.0
        self.metro.paint_map(p, self.width() - 48, 0.0, 1.0, poster=True)
        self.metro.hits, self.metro.view_left = hits, left
        p.restore()
        p.setFont(fun.font(11))
        p.setPen(QColor(TEXT_3))
        p.drawText(QRectF(24, self.height() - 26, self.width() - 48, 18), Qt.AlignRight | Qt.AlignVCenter, app_name())


# ---------------------------------------------------------------- suggestions

class SuggestionCard(QFrame):
    def __init__(self, page, offer, on):
        super().__init__()
        self.page, self.offer = page, offer
        self.setObjectName("tlCard")
        self.setCursor(Qt.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(5)
        source = _label(t("Found in {file}:", file=Path(offer["file_name"]).stem), "caption")
        source.setWordWrap(True)
        layout.addWidget(source)
        found = _label(f"{offer['label']} {offer['written']}".strip(), "tlFound")
        found.setWordWrap(True)
        layout.addWidget(found)
        start = _date(offer["start"])
        meta = full_date({"date_start": offer["start"], "date_end": offer["end"], "time": offer.get("time", ""),
                          "end_time": offer.get("end_time", ""), "fuzzy": offer.get("fuzzy", "")})
        notes = [meta]
        if offer.get("year_guessed"):
            notes.append(t("year guessed"))
        if _date(offer["end"]) < on:
            notes.append(t("already passed"))
        info = _label(" · ".join(notes), "caption")
        info.setWordWrap(True)
        layout.addWidget(info)
        row = QHBoxLayout()
        row.setSpacing(6)
        route = t(offer["route_name"]) if offer["route_name"] else ""
        if offer["mode"] == "fill":
            text = t("Fill in {route} · {station}", route=route, station=t(offer["station_name"]))
        elif offer["mode"] == "update":
            text = t("Update {route} · {station}", route=route, station=t(offer["station_name"]))
        elif offer["mode"] == "add":
            text = t("Add to {route} line", route=route)
        elif offer["mode"] == "new":
            text = t("Start a {route} line", route=route)
        else:
            text = t("Add to a line")
        add = QPushButton(text)
        add.setObjectName("tlAdd")
        add.setCursor(Qt.PointingHandCursor)
        add.setToolTip(offer["sentence"])
        add.clicked.connect(lambda: page.accept_offer(offer, add))
        row.addWidget(add, 1)
        skip = QPushButton(t("Dismiss"))
        skip.setObjectName("quiet")
        skip.setCursor(Qt.PointingHandCursor)
        skip.clicked.connect(lambda: page.dismiss_offer(offer))
        row.addWidget(skip)
        layout.addLayout(row)
        if start is not None and _date(offer["end"]) < on:
            for widget in (found,):
                widget.setProperty("past", True)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.page.host.select_file(self.offer["file_id"])

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.page.host.open_file(self.offer["file_id"])


def _label(text, name=""):
    result = QLabel(text)
    result.setTextFormat(Qt.PlainText)
    if name:
        result.setObjectName(name)
    return result


STYLE = f"""
QFrame#tlSide {{ background:{BG}; border:none; border-left:1px solid {HAIRLINE}; }}
QFrame#tlCard {{ background:transparent; border:1px solid {HAIRLINE}; border-radius:8px; }}
QFrame#tlCard:hover {{ border-color:{HAIRLINE_STRONG}; background:{RAISED}; }}
QLabel#tlFound {{ font-size:14px; color:{TEXT}; }}
QLabel#tlFound[past="true"] {{ color:{TEXT_2}; }}
QLabel#tlEmpty {{ font-size:13px; color:{TEXT_2}; }}
QPushButton#tlAdd {{ border:1px solid {HAIRLINE_STRONG}; color:{ACCENT}; padding:5px 9px; text-align:left; }}
QPushButton#tlChip {{ border:1px dashed {HAIRLINE_STRONG}; border-radius:14px; padding:5px 12px; color:{TEXT_2}; }}
QPushButton#tlChip:hover {{ color:{TEXT}; border-style:solid; }}
QDateEdit {{ background:{RAISED}; border:1px solid {HAIRLINE}; border-radius:6px; padding:5px 8px; }}
"""


# ---------------------------------------------------------------- editing a station

class StationDialog(QDialog):
    def __init__(self, parent, route, station, on):
        super().__init__(parent)
        self.setWindowTitle(t("Edit station") if station else t("New station"))
        self.setStyleSheet(STYLE)
        self.deleted = False
        form = QFormLayout(self)
        form.setContentsMargins(20, 18, 20, 14)
        form.setSpacing(10)
        self.name = QLineEdit(station_name(station) if station else "")
        self.name.setPlaceholderText(t("Such as Written exam"))
        form.addRow(t("Station name"), self.name)
        self.tba = QCheckBox(t("Date to be announced"))
        start = _date(station["date_start"]) if station else None
        end = _date(station["date_end"]) if station else None
        self.tba.setChecked(bool(station) and start is None)
        form.addRow("", self.tba)
        self.start = QDateEdit(QDate(*(start or on).timetuple()[:3]))
        self.start.setCalendarPopup(True)
        self.start.setDisplayFormat("yyyy-MM-dd")
        form.addRow(t("Date"), self.start)
        self.ranged = QCheckBox(t("Runs over several days"))
        self.ranged.setChecked(bool(start and end and end != start))
        form.addRow("", self.ranged)
        self.end = QDateEdit(QDate(*(end or start or on).timetuple()[:3]))
        self.end.setCalendarPopup(True)
        self.end.setDisplayFormat("yyyy-MM-dd")
        form.addRow(t("Until"), self.end)
        self.time = QLineEdit(station.get("time", "") if station else "")
        self.time.setPlaceholderText("9:00")
        form.addRow(t("Time"), self.time)
        self.note = QLineEdit(t(station["note"]) if station and station.get("note") else "")
        form.addRow(t("Note"), self.note)
        buttons = QDialogButtonBox()
        buttons.addButton(t("Save"), QDialogButtonBox.AcceptRole).setObjectName("primary")
        buttons.addButton(t("Cancel"), QDialogButtonBox.RejectRole)
        if station:
            remove = buttons.addButton(t("Delete station"), QDialogButtonBox.DestructiveRole)
            remove.clicked.connect(self.delete)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.tba.toggled.connect(self.sync)
        self.ranged.toggled.connect(self.sync)
        self.sync()
        self.resize(380, self.sizeHint().height())

    def sync(self):
        dated = not self.tba.isChecked()
        self.start.setEnabled(dated)
        self.ranged.setEnabled(dated)
        self.end.setEnabled(dated and self.ranged.isChecked())
        self.time.setEnabled(dated)

    def delete(self):
        self.deleted = True
        self.accept()

    def values(self):
        if self.tba.isChecked():
            start = end = ""
        else:
            start = self.start.date().toString("yyyy-MM-dd")
            end = self.end.date().toString("yyyy-MM-dd") if self.ranged.isChecked() else start
        at = self.time.text().strip()
        at = at if re.fullmatch(r"\d{1,2}:\d{2}", at) else ""
        return {"name": self.name.text().strip(), "date_start": start, "date_end": end, "time": at, "note": self.note.text().strip()}


# ---------------------------------------------------------------- the page

class Page(StudyPage):
    key = "timeline"
    title = "Exam routes"
    glyph = "route"

    def __init__(self, host, parent=None):
        super().__init__(host, parent)
        logic.ensure_schema(host.core)
        self.setStyleSheet(STYLE)
        self.routes = []
        self.offers = []
        self.found = []
        self.cache = {}
        self.on = logic.today()
        self.shown_once = False
        self.side_open = True
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 16, 6)
        top.setSpacing(12)
        self.countdown = Countdown()
        top.addWidget(self.countdown, 1)
        tools = QVBoxLayout()
        tools.setSpacing(6)
        self.add_button = QPushButton(t("Add route"))
        self.add_button.setObjectName("primary")
        self.add_button.setCursor(Qt.PointingHandCursor)
        self.add_button.clicked.connect(self.show_add_menu)
        tools.addWidget(self.add_button)
        self.export_button = QPushButton(t("Save as picture"))
        self.export_button.setCursor(Qt.PointingHandCursor)
        self.export_button.clicked.connect(self.export_png)
        tools.addWidget(self.export_button)
        self.side_button = QPushButton("")
        self.side_button.setObjectName("quiet")
        self.side_button.setCursor(Qt.PointingHandCursor)
        self.side_button.clicked.connect(self.toggle_side)
        tools.addWidget(self.side_button)
        tools.addStretch()
        top.addLayout(tools)
        outer.addLayout(top)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background:{HAIRLINE};")
        outer.addWidget(line)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(False)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setStyleSheet("QScrollBar:horizontal { background:transparent; height:6px; }"
                                  f"QScrollBar::handle:horizontal {{ background:{HAIRLINE_STRONG}; border-radius:3px; min-width:28px; }}"
                                  "QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal { width:0; }")
        holder = QWidget()
        holder.setObjectName("content")
        self.map = MetroMap(self)
        self.empty = self._empty_state()
        stack = QVBoxLayout(holder)
        stack.setContentsMargins(0, 8, 0, 0)
        stack.addWidget(self.map)
        stack.addWidget(self.empty)
        stack.addStretch()
        self.scroll.setWidget(holder)
        self.holder = holder
        self.scroll.horizontalScrollBar().valueChanged.connect(self._scrolled)
        body.addWidget(self.scroll, 1)
        self.side = QFrame()
        self.side.setObjectName("tlSide")
        self.side.setFixedWidth(292)
        side = QVBoxLayout(self.side)
        side.setContentsMargins(14, 12, 6, 8)
        side.setSpacing(8)
        self.side_title = _label("", "section")
        side.addWidget(self.side_title)
        self.side_scroll = QScrollArea()
        self.side_scroll.setWidgetResizable(True)
        self.side_scroll.setFrameShape(QFrame.NoFrame)
        self.side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.cards = QWidget()
        self.cards.setObjectName("content")
        self.cards_layout = QVBoxLayout(self.cards)
        self.cards_layout.setContentsMargins(0, 0, 8, 0)
        self.cards_layout.setSpacing(8)
        self.side_scroll.setWidget(self.cards)
        side.addWidget(self.side_scroll, 1)
        body.addWidget(self.side)
        outer.addLayout(body, 1)
        self.scan_timer = QTimer(self)
        self.scan_timer.setSingleShot(True)
        self.scan_timer.timeout.connect(self.scan)

    def _empty_state(self):
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(24, 40, 24, 24)
        layout.setSpacing(12)
        title = _label(t("Draw your route ashore"), "title")
        layout.addWidget(title)
        hint = _label(t("Pick the exams and applications you are going for. Each becomes a line with its usual stations; "
                        "dates found in your files show up on the right."), "tlEmpty")
        hint.setWordWrap(True)
        hint.setFixedWidth(480)
        layout.addWidget(hint)
        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.chip_rows = QVBoxLayout()
        row = None
        for index, key in enumerate(logic.PRESET_ORDER):
            if index % 5 == 0:
                row = QHBoxLayout()
                row.setSpacing(8)
                self.chip_rows.addLayout(row)
            chip = QPushButton(t(logic.PRESETS[key]["name"]))
            chip.setObjectName("tlChip")
            chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(lambda _=False, preset=key: self.add_route(preset))
            row.addWidget(chip)
        for layout_row in (self.chip_rows.itemAt(i).layout() for i in range(self.chip_rows.count())):
            layout_row.addStretch()
        chips.addLayout(self.chip_rows)
        layout.addLayout(chips)
        return box

    # Data -----------------------------------------------------------

    def refresh(self):
        self.on = logic.today()
        self.routes = logic.annotate(logic.routes(self.host.core), self.on)
        found = logic.next_stop(self.routes, self.on)
        self.countdown.set_state(found, self.routes, self.on)
        self.map.setVisible(bool(self.routes))
        self.empty.setVisible(not self.routes)
        self.export_button.setEnabled(bool(self.routes))
        self.map.set_routes(self.routes, self.on, found, max(400, self.scroll.viewport().width()))
        self.holder.adjustSize()
        self.offers = logic.suggestions(self.host.core, self.routes, self.found, self.on) if self.found else []
        self.show_offers()
        if self.isVisible():
            self.scan_timer.start(0)
            self.maybe_cheer()

    def scan(self):
        """Reads dates from the archive's text once per change; cached per file between refreshes."""
        found = logic.library_dates(self.host.core, self.cache)
        if found != self.found:
            self.found = found
            self.offers = logic.suggestions(self.host.core, self.routes, self.found, self.on)
            self.show_offers()

    def show_offers(self):
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        count = len(self.offers)
        self.side_title.setText(t("Dates found in your files") if count else t("Dates found in your files"))
        for offer in self.offers[:40]:
            self.cards_layout.addWidget(SuggestionCard(self, offer, self.on))
        if not count:
            quiet = _label(t("No new dates in your files. Notices, admission letters and offer screenshots with dates show up here."), "caption")
            quiet.setWordWrap(True)
            self.cards_layout.addWidget(quiet)
        self.cards_layout.addStretch()
        self.side_button.setText(t("Hide found dates") if self.side_open else t("Found dates ({count})", count=count))
        self.side.setVisible(self.side_open)

    def caption(self):
        if not self.routes:
            return ""
        found = logic.next_stop(self.routes, self.on)
        count = len(self.routes)
        lines = t("1 route") if count == 1 else t("{count} routes", count=count)
        if not found:
            return lines
        days = found[2]
        return t("{routes}, next stop today", routes=lines) if days == 0 else t("{routes}, next stop in {days} days", routes=lines, days=days)

    def after_change(self):
        self.refresh()
        self.host.set_page_caption(self.caption())

    # Showing --------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        self.map.ticker.start()
        QTimer.singleShot(0, self._opened)

    def _opened(self):
        if not self.isVisible():
            return
        self.map.set_routes(self.routes, self.on, logic.next_stop(self.routes, self.on), max(400, self.scroll.viewport().width()))
        self.holder.adjustSize()
        if not self.shown_once and self.routes:
            self.shown_once = True
            self.scroll_to_today()
            self.map.draw_in()
        self.countdown.flip()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.routes:
            self.map.set_routes(self.routes, self.on, logic.next_stop(self.routes, self.on), max(400, self.scroll.viewport().width()))
            self.holder.adjustSize()

    def _scrolled(self, value):
        self.map.view_left = float(value)
        self.map.update()

    def scroll_to_today(self):
        """Today sits about a third of the way in, so the road ahead is what shows."""
        bar = self.scroll.horizontalScrollBar()
        bar.setValue(int(max(0, self.map.x_of(self.map.today_col) - self.scroll.viewport().width() * .4)))

    def maybe_cheer(self):
        due = logic.cheer_due(self.host.core, self.routes, self.on)
        if due:
            route, station = due
            logic.mark_cheered(self.host.core, self.on)
            self.host.roo_say(t("{route} {station} is today. Deep breath, you have got this!",
                                route=route_name(route), station=station_name(station)), "happy", 5)

    def toggle_side(self):
        self.side_open = not self.side_open
        self.show_offers()
        QTimer.singleShot(0, self._relayout)

    def _relayout(self):
        if self.routes:
            self.map.set_routes(self.routes, self.on, logic.next_stop(self.routes, self.on), max(400, self.scroll.viewport().width()))
            self.holder.adjustSize()

    # Routes ---------------------------------------------------------

    def show_add_menu(self):
        menu = QMenu(self)
        for key in logic.PRESET_ORDER:
            action = menu.addAction(t(logic.PRESETS[key]["name"]))
            action.triggered.connect(lambda _=False, preset=key: self.add_route(preset))
        menu.addSeparator()
        menu.addAction(t("Blank route...")).triggered.connect(lambda: self.add_route("blank"))
        menu.exec(self.add_button.mapToGlobal(self.add_button.rect().bottomLeft()))

    def add_route(self, preset):
        name = None
        if preset == "blank":
            name, accepted = QInputDialog.getText(self, t("New route"), t("Route name"))
            if not accepted or not name.strip():
                return
        route_id = logic.add_route(self.host.core, preset, name)
        self.shown_once = False
        self.after_change()
        if self.isVisible():
            self.shown_once = True
            self.map.draw_in()
            self.countdown.flip()
        added = next((r for r in self.routes if r["id"] == route_id), None)
        if added:
            self.host.show_status(t("Added the {route} line", route=route_name(added)), 4)
        return route_id

    def route_menu(self, route, position):
        menu = QMenu(self)
        menu.addAction(t("Add station...")).triggered.connect(lambda: self.edit_station(route, None))
        menu.addAction(t("Rename route...")).triggered.connect(lambda: self.rename_route(route))
        index = next(i for i, r in enumerate(self.routes) if r["id"] == route["id"])
        if index > 0:
            menu.addAction(t("Move up")).triggered.connect(lambda: self._move(route, -1))
        if index < len(self.routes) - 1:
            menu.addAction(t("Move down")).triggered.connect(lambda: self._move(route, 1))
        menu.addSeparator()
        menu.addAction(t("Delete route...")).triggered.connect(lambda: self.delete_route(route))
        menu.exec(position)

    def _move(self, route, step):
        logic.move_route(self.host.core, route["id"], step)
        self.after_change()

    def rename_route(self, route):
        name, accepted = QInputDialog.getText(self, t("Rename route"), t("Route name"), text=route_name(route))
        if accepted and name.strip():
            logic.rename_route(self.host.core, route["id"], name)
            self.after_change()

    def delete_route(self, route):
        answer = QMessageBox.question(self, t("Delete route"), t("Delete the {route} line and its stations? Your files are not touched.", route=route_name(route)))
        if answer == QMessageBox.Yes:
            logic.delete_route(self.host.core, route["id"])
            self.after_change()

    # Stations -------------------------------------------------------

    def station_clicked(self, route, station):
        if station["sources"]:
            self.host.select_file(station["sources"][0]["file_id"])
        self.host.show_status(f"{route_name(route)} · {station_name(station)} · {full_date(station)}", 4)

    def station_double_clicked(self, route, station):
        if station["sources"]:
            self.host.open_file(station["sources"][0]["file_id"])
        else:
            self.edit_station(route, station)

    def station_menu(self, route, station, position):
        menu = QMenu(self)
        if station["done"]:
            menu.addAction(t("Not there yet")).triggered.connect(lambda: self.tick(route, station, False))
        else:
            menu.addAction(t("Arrived")).triggered.connect(lambda: self.tick(route, station, True))
        menu.addAction(t("Edit station...")).triggered.connect(lambda: self.edit_station(route, station))
        if station["sources"]:
            file_id = station["sources"][0]["file_id"]
            menu.addAction(t("Open source file")).triggered.connect(lambda: self.host.open_file(file_id))
            menu.addAction(t("Show source file")).triggered.connect(lambda: self.host.reveal_file(file_id))
        menu.addSeparator()
        menu.addAction(t("Delete station")).triggered.connect(lambda: self.delete_station(station))
        menu.exec(position)

    def tick(self, route, station, done=True):
        logic.set_done(self.host.core, station["id"], done)
        at = self.station_point(station)
        self.after_change()
        if done:
            fun.stamp(self.map, t("Arrived"), at=at, color=FUN_RED, size=18)
            if all(s["done"] or s["state"] in logic.PASSED for r in self.routes if r["id"] == route["id"] for s in r["stations"]):
                fun.confetti(self.map, at=at)
                self.host.roo_say(t("Ashore! The whole {route} line is done.", route=route_name(route)), "happy", 5)

    def station_point(self, station):
        for rect, kind, _, hit in self.map.hits:
            if kind == "station" and hit["id"] == station["id"]:
                return rect.center()
        return None

    def edit_station(self, route, station):
        dialog = StationDialog(self, route, station, self.on)
        if dialog.exec() != QDialog.Accepted:
            return
        if dialog.deleted:
            self.delete_station(station)
            return
        values = dialog.values()
        if station is None:
            logic.add_station(self.host.core, route["id"], values["name"] or t("New station"), "custom",
                              values["date_start"], values["date_end"], values["time"], note=values["note"])
        else:
            if values["name"] == station_name(station):
                values["name"] = station["name"]  # Keep the preset's own name, so it follows the language.
            if values["note"] == t(station["note"] or ""):
                values["note"] = station["note"]
            logic.update_station(self.host.core, station["id"], **values)
        self.after_change()

    def delete_station(self, station):
        logic.delete_station(self.host.core, station["id"])
        self.after_change()

    # Suggestions ----------------------------------------------------

    def accept_offer(self, offer, button=None):
        if offer["mode"] == "choose":
            if not self.routes:
                route_id = None
            else:
                menu = QMenu(self)
                chosen = {}
                for route in self.routes:
                    chosen[menu.addAction(route_name(route))] = route["id"]
                picked = menu.exec(button.mapToGlobal(button.rect().bottomLeft()) if button else self.cursor().pos())
                if picked is None:
                    return
                route_id = chosen[picked]
            if route_id is None:
                route_id = logic.add_route(self.host.core, "blank", t("My dates"))
            station_id = logic.accept(self.host.core, offer, route_id)
        else:
            station_id = logic.accept(self.host.core, offer)
        self.after_change()
        point = self.station_point({"id": station_id})
        if point is not None:
            fun.float_text(self.map, t("On the map"), at=point + QPointF(0, -40), color=ACCENT, size=15)
            self.map.selected = station_id
        self.host.show_status(t("Added {date} to the map", date=offer["written"]), 4)

    def dismiss_offer(self, offer):
        logic.dismiss(self.host.core, offer["file_id"], offer["signature"])
        self.offers = [o for o in self.offers if o is not offer]
        self.show_offers()

    # Export ---------------------------------------------------------

    def export_png(self):
        folder = QFileDialog.getExistingDirectory(self, t("Choose a folder for the picture"))
        if not folder:
            return
        path = self.export_to(folder)
        if path:
            self.host.show_status(t("Saved {name}", name=path.name), 6)
        else:
            self.host.show_status(t("Could not save the picture."), 6)

    def export_to(self, folder):
        """Saves the route map as a new PNG in the folder and returns its path; never overwrites a file."""
        base = f"{t('Exam routes map')} {self.on.isoformat()}"
        path = Path(folder) / f"{base}.png"
        number = 2
        while path.exists():
            path = Path(folder) / f"{base} ({number}).png"
            number += 1
        poster = Poster(self.countdown, self.map)
        return path if fun.save_png(poster, path) else None
