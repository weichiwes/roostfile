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

from PySide6.QtCore import QDate, QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QRadioButton, QScrollArea, QSizePolicy,
    QGridLayout, QToolTip, QVBoxLayout, QWidget,
)

import fun
import study_timeline as logic
from i18n import app_name, t
from study_kit import StudyPage
import theme

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
FUZZY = {"early": "Early {month}", "mid": "Mid {month}", "late": "Late {month}"}
DARK_PAPER, DARK_INK, DARK_MUTED = "#F3EFE4", "#1C1B18", "#6E6B62"


def paper() -> QColor:
    """The tear-off calendar's page: cream card stock on dark, a white card on paper."""
    return QColor(DARK_PAPER if not theme.is_light() else theme.CARD)


def ink() -> QColor:
    """Type printed on the calendar, and on a route's coloured badge."""
    return QColor(DARK_INK if not theme.is_light() else theme.TEXT)


def muted_ink() -> QColor:
    return QColor(DARK_MUTED if not theme.is_light() else theme.TEXT_3)


def on_color() -> QColor:
    """Text on a filled route colour: dark ink on dark's pastel lines, white on light's deep ones."""
    return QColor(DARK_INK if not theme.is_light() else theme.CARD)

LEFT_PAD = 64.0  # Where the first column sits.
RIGHT_PAD = 120.0  # Room for the terminus and the add button.
TOP = 38.0
ROW_H = 126.0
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
    color = QColor(theme.fun(route["color"]) or theme.ACCENT)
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
            accent = QColor(theme.FUN_RED)
        # Pages underneath, for a stack that has some thickness.
        p.setPen(Qt.NoPen)
        for depth in (2, 1):
            shade = paper().darker(100 + depth * (14 if not theme.is_light() else 6))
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
        p.setBrush(accent if self.next else QColor(theme.HAIRLINE_STRONG))
        p.drawPath(path.simplified())
        p.setBrush(QColor(theme.BG))
        for x in (head.left() + 26, head.right() - 26):
            p.drawEllipse(QPointF(x, head.top() + 8), 3.2, 3.2)
        p.setFont(fun.font(12, bold=True))
        p.setPen(on_color())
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
            p.setPen(QColor(theme.TEXT_3))
            p.drawText(QRectF(x, 12, text_w, 18), Qt.AlignLeft | Qt.AlignVCenter, t("Next stop"))
            p.setFont(fun.font(19))
            p.setPen(QColor(theme.TEXT))
            title = f"{route_name(route)} · {station_name(station)}"
            p.drawText(QRectF(x, 32, text_w, 28), Qt.AlignLeft | Qt.AlignVCenter, elide(title, p.font(), text_w))
            p.setFont(fun.font(13))
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(QRectF(x, 62, text_w, 20), Qt.AlignLeft | Qt.AlignVCenter, elide(full_date(station), p.font(), text_w))
            p.setPen(accent)
            p.drawText(QRectF(x, 84, text_w, 20), Qt.AlignLeft | Qt.AlignVCenter, elide(days_text(station, self.on), p.font(), text_w))
            if station.get("sources"):
                p.setFont(fun.font(12))
                p.setPen(QColor(theme.TEXT_3))
                source = t("From {file}", file=station["sources"][0]["name"])
                p.drawText(QRectF(x, 106, text_w, 18), Qt.AlignLeft | Qt.AlignVCenter, elide(source, p.font(), text_w))
        else:
            p.setFont(fun.font(16))
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(x, 30, text_w, 26), Qt.AlignLeft | Qt.AlignVCenter, t("No countdown yet"))
            p.setFont(fun.font(13))
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(QRectF(x, 60, text_w, 40), Qt.AlignLeft | Qt.TextWordWrap,
                       t("Add a route, or fill in a date, and the next stop shows up here."))
        if list_w:
            lx = right - list_w
            p.setPen(QPen(QColor(theme.HAIRLINE), 1))
            p.drawLine(QPointF(lx - 12, 14), QPointF(lx - 12, 120))
            p.setFont(fun.font(12))
            p.setPen(QColor(theme.TEXT_3))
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
                p.setPen(QColor(theme.TEXT_2))
                p.drawText(QRectF(lx + 20, y, list_w - 24 - when_w, 18), Qt.AlignLeft | Qt.AlignVCenter,
                           elide(f"{route_name(other)} · {station_name(stop)}", p.font(), list_w - 26 - when_w))
                p.setPen(color_of(other))
                p.drawText(QRectF(lx, y, list_w, 18), Qt.AlignRight | Qt.AlignVCenter, when)

    def _page(self, p, rect, value, empty, ongoing, torn=False):
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(paper())
        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)
        path.addRoundedRect(rect, 8, 8)
        path.addRect(QRectF(rect.left(), rect.top(), rect.width(), 10))
        p.drawPath(path.simplified())
        if theme.is_light():  # A white card on paper needs its edge.
            p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path.simplified())
            p.setPen(Qt.NoPen)
        if torn:  # A ragged top edge where the page came off the binding.
            p.setBrush(QColor(theme.BG))
            for i in range(int(rect.width() // 8)):
                p.drawEllipse(QPointF(rect.left() + 4 + i * 8, rect.top() - 1), 2.2, 2.2)
        p.setPen(ink())
        if empty:
            p.setFont(fun.font(40))
            p.drawText(rect.adjusted(0, -8, 0, 0), Qt.AlignCenter, "–")
        elif value == 0 and not ongoing:
            p.setFont(fun.font(30, bold=True))
            p.drawText(rect.adjusted(0, -6, 0, 0), Qt.AlignCenter, t("Today"))
            p.setFont(fun.font(11))
            p.setPen(muted_ink())
            p.drawText(rect.adjusted(0, 0, 0, -8), Qt.AlignHCenter | Qt.AlignBottom, t("Go for it"))
        else:
            size = 56 if value < 100 else 42 if value < 1000 else 32
            p.setFont(fun.font(size, bold=True))
            p.drawText(rect.adjusted(0, -10, 0, 0), Qt.AlignCenter, str(value))
            p.setFont(fun.font(12))
            p.setPen(muted_ink())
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
        self.pressed = None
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
        p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1, Qt.DashLine))
        p.drawLine(QPointF(tx, TOP - 6), QPointF(tx, bottom))
        p.setFont(fun.font(12))
        tag = f"{t('Today')} {self.on.month}.{self.on.day}"
        tw = QFontMetrics(p.font()).horizontalAdvance(tag) + 16
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.RAISED))
        p.drawRoundedRect(QRectF(tx - tw / 2, TOP - 30, tw, 20), 10, 10)
        p.setPen(QColor(theme.TEXT_2))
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
            p.setPen(QColor(theme.TEXT_3))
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
        p.setPen(on_color() if route.get("next") is None else color)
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
        p.setPen(on_color())
        p.drawText(badge, Qt.AlignCenter, name)
        self.hits.append((badge.adjusted(-4, -4, 4, 4), "route", route, None))
        stop = route.get("next_dated") or route.get("next")
        p.setFont(fun.font(12))
        text_x = badge.right() + 10
        if route.get("cycle"):
            cycle = t(route["cycle"])
            cycle_w = QFontMetrics(p.font()).horizontalAdvance(cycle)
            p.setPen(QColor(theme.TEXT_3))
            p.drawText(QRectF(text_x, badge.top(), cycle_w + 4, 24), Qt.AlignLeft | Qt.AlignVCenter, cycle)
            text_x += cycle_w + 14
        if stop is not None:
            words = t("Next: {station}", station=station_name(stop))
            when = days_text(stop, self.on) if stop["date_start"] else t("Date to be announced")
            metrics = QFontMetrics(p.font())
            words_w = metrics.horizontalAdvance(words)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.BG))
            p.drawRoundedRect(QRectF(text_x - 6, badge.top() + 2, words_w + metrics.horizontalAdvance(when) + 22, 20), 4, 4)
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(QRectF(text_x, badge.top(), 400, 24), Qt.AlignLeft | Qt.AlignVCenter, words)
            p.setPen(color)
            p.drawText(QRectF(text_x + words_w + 10, badge.top(), 300, 24), Qt.AlignLeft | Qt.AlignVCenter, when)
            text_x += words_w + 10 + metrics.horizontalAdvance(when)
        elif stations:
            p.setPen(color)
            p.drawText(QRectF(text_x, badge.top(), 300, 24), Qt.AlignLeft | Qt.AlignVCenter, t("Made it!"))
            text_x += QFontMetrics(p.font()).horizontalAdvance(t("Made it!"))
        if logic.needs_new_cycle(route, self.on):
            offer = t("Start the next cycle")
            chip = QRectF(text_x + 14, badge.top() + 1, QFontMetrics(p.font()).horizontalAdvance(offer) + 34, 22)
            p.setPen(QPen(QColor(theme.ACCENT), 1.2, Qt.DashLine))
            p.setBrush(QColor(theme.BG))
            p.drawRoundedRect(chip, 11, 11)
            p.setPen(QColor(theme.ACCENT))
            p.drawText(chip, Qt.AlignCenter, f"{offer} \u2192")
            self.hits.append((chip, "newcycle", route, None))

    def _plus(self, p, rect, color):
        p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1.2, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(rect)
        p.setPen(QPen(QColor(theme.TEXT_2), 1.6, Qt.SolidLine, Qt.RoundCap))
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
            p.setPen(QPen(QColor(theme.TEXT), 2.2))
            p.setBrush(QColor(theme.BG))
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
            if self.hover == station["id"]:
                r += 2  # Grows under the pointer...
            if self.pressed == station["id"]:
                p.scale(1.15, .78)  # ...and squashes when pressed.
            if state == "done":
                p.setPen(QPen(color_of(route, .55), 3))
                p.setBrush(color_of(route, .55))
                p.drawEllipse(QPointF(0, 0), r, r)
                p.setPen(QPen(QColor(theme.BG), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                tick = QPainterPath(QPointF(-4, 0))
                tick.lineTo(-1, 3)
                tick.lineTo(4.5, -3.5)
                p.setBrush(Qt.NoBrush)
                p.drawPath(tick)
            elif station.get("draft") and not dim:
                p.setPen(QPen(QColor(theme.WARNING), 2.4, Qt.DashLine))
                p.setBrush(QColor(theme.BG))
                p.drawEllipse(QPointF(0, 0), r, r)
            elif state == "tbd":
                p.setPen(QPen(QColor(theme.TEXT_3), 2, Qt.DashLine))
                p.setBrush(QColor(theme.BG))
                p.drawEllipse(QPointF(0, 0), r, r)
            else:
                p.setPen(QPen(color_of(route, .45) if dim else (QColor(theme.TEXT) if interchange else color), 3.2))
                p.setBrush(QColor(theme.BG) if not is_next else QColor(theme.TEXT) if not theme.is_light() else color)
                p.drawEllipse(QPointF(0, 0), r, r)
            if self.hover == station["id"]:
                glow = QColor(color)
                glow.setAlphaF(.22)
                p.setPen(Qt.NoPen)
                p.setBrush(glow)
                p.drawEllipse(QPointF(0, 0), r + 7, r + 7)
            if self.selected == station["id"]:
                p.setPen(QPen(QColor(theme.ACCENT), 1.6))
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
                    p.setBrush(QColor(theme.BG))
                    p.drawRoundedRect(QRectF(x - wide / 2, rect.top(), wide, rect.height()), 4, 4)
                p.setOpacity(faded)
            p.setFont(name_font)
            p.setPen(QColor(theme.TEXT) if state != "tbd" else QColor(theme.TEXT_2))
            p.drawText(box, Qt.AlignHCenter | Qt.AlignVCenter, name)
            p.setFont(fun.font(12))
            p.setPen(QColor(theme.WARNING) if station.get("draft") else color if is_next else QColor(theme.TEXT_3))
            p.drawText(under, Qt.AlignHCenter | Qt.AlignVCenter, when)
            extra = t("to confirm") if station.get("draft") else t(station["hint"]) if state == "tbd" and station.get("hint") else ""
            if extra:
                p.setFont(fun.font(11))
                p.setPen(QColor(theme.WARNING) if station.get("draft") else QColor(theme.TEXT_3))
                p.drawText(under.translated(0, 15), Qt.AlignHCenter | Qt.AlignVCenter, elide(extra, p.font(), label_w + 12))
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
        p.setPen(QPen(QColor(theme.BG), 1.5))
        p.setBrush(QColor(theme.TEXT if not theme.is_light() else theme.TEXT_2))
        p.drawRoundedRect(body, 5, 5)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRect(QRectF(-15, 2, 30, 3))
        p.setBrush(QColor(theme.BG))
        for wx in (-10, -3, 4):
            p.drawRoundedRect(QRectF(wx, -5, 5, 5), 1, 1)
        p.setBrush(QColor(theme.TEXT_2) if theme.is_light() else ink())
        p.drawEllipse(QPointF(-8, 8), 2.4, 2.4)
        p.drawEllipse(QPointF(8, 8), 2.4, 2.4)
        p.setPen(QPen(QColor(theme.TEXT_2), 1.2))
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
            self.selected = self.pressed = station["id"]
            self.update()
            self.page.station_clicked(route, station)
        elif kind == "add":
            self.page.edit_station(route, None)
        elif kind == "route":
            self.page.route_menu(route, event.globalPosition().toPoint())
        elif kind == "newcycle":
            self.page.new_cycle(route)

    def mouseReleaseEvent(self, event):
        if self.pressed is not None:
            self.pressed = None
            self.update()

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
        p.fillRect(self.rect(), QColor(theme.BG))
        p.setFont(fun.font(26))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(24, 18, self.width() - 48, 36), Qt.AlignLeft | Qt.AlignVCenter, t("My exam routes"))
        p.setFont(fun.font(13))
        p.setPen(QColor(theme.TEXT_3))
        p.drawText(QRectF(24, 18, self.width() - 48, 36), Qt.AlignRight | Qt.AlignVCenter, long_date(self.countdown.on))
        p.save()
        p.translate(24, 64)
        self.countdown.paint(p, self.width() - 48, final=True)
        p.restore()
        p.setPen(QPen(QColor(theme.HAIRLINE), 1))
        p.drawLine(QPointF(24, 206), QPointF(self.width() - 24, 206))
        p.save()
        p.translate(24, 212)
        hits, left = list(self.metro.hits), self.metro.view_left
        self.metro.view_left = 0.0
        self.metro.paint_map(p, self.width() - 48, 0.0, 1.0, poster=True)
        self.metro.hits, self.metro.view_left = hits, left
        p.restore()
        p.setFont(fun.font(11))
        p.setPen(QColor(theme.TEXT_3))
        p.drawText(QRectF(24, self.height() - 26, self.width() - 48, 18), Qt.AlignRight | Qt.AlignVCenter, app_name())


# ---------------------------------------------------------------- suggestions

class Elided(QLabel):
    """One line of plain text that ends in an ellipsis when there is no room; then the whole text is the tooltip."""

    def __init__(self, text="", name=""):
        super().__init__()
        self.setTextFormat(Qt.PlainText)
        if name:
            self.setObjectName(name)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.full = ""
        self.setText(text)

    def setText(self, text):
        self.full = text
        self._elide()

    def _elide(self):
        shown = self.fontMetrics().elidedText(self.full, Qt.ElideRight, max(10, self.width()))
        if shown != self.text():
            super().setText(shown)
        self.setToolTip(self.full if shown != self.full else "")

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.full) + 2, super().sizeHint().height())

    def minimumSizeHint(self):
        return QSize(10, super().minimumSizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.StyleChange):
            self._elide()


PARTS = {"early": "Early", "mid": "Mid", "late": "Late"}


class DateBlock(QWidget):
    """A little tear-off calendar leaf: the month on an orange band, the day below. Grey once it has passed."""

    def __init__(self, offer, on):
        super().__init__()
        self.setFixedSize(46, 50)
        start = _date(offer["start"])
        self.past = _date(offer["end"]) < on
        self.band = t(MONTHS[start.month - 1]) if start.year == on.year else f"{start.year}.{start.month}"
        self.day = t(PARTS[offer["fuzzy"]]) if offer.get("fuzzy") in PARTS else str(start.day)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        rect = QRectF(self.rect())
        shape = QPainterPath()
        shape.addRoundedRect(rect, 8, 8)
        p.setClipPath(shape)
        p.fillRect(rect, QColor(theme.RAISED))
        band = QRectF(0, 0, rect.width(), 18)
        p.fillRect(band, QColor(theme.HAIRLINE_STRONG if self.past else theme.SIGNAL_SOLID))
        p.setPen(QColor(theme.TEXT_2 if self.past else theme.ON_SIGNAL))
        p.setFont(fun.font(11, True))
        p.drawText(band, Qt.AlignCenter, elide(self.band, p.font(), rect.width() - 4))
        p.setPen(QColor(theme.TEXT_2 if self.past else theme.TEXT))
        p.setFont(fun.font(18 if len(self.day) <= 2 else 13, True))
        p.drawText(QRectF(0, 18, rect.width(), rect.height() - 18), Qt.AlignCenter, elide(self.day, p.font(), rect.width() - 4))


GENERIC_KINDS = ("custom", "deadline", "expiry")


def offer_title(offer):
    """What the date is, in a few words: the line and the step ("Postgraduate exam" + "Preliminary exam"), else the document's own words."""
    kind = offer["kind"]
    if offer.get("route_name") and kind in logic.KIND_NAMES and kind not in GENERIC_KINDS:
        return t("{route} {station}", route=t(offer["route_name"]), station=t(logic.KIND_NAMES[kind]))
    return offer.get("label") or t(logic.KIND_NAMES.get(kind, "Exam"))


def offer_action(offer, has_routes):
    """The add button's words. Only "update" changes a date already on the map, so only it says so."""
    route = t(offer["route_name"]) if offer["route_name"] else ""
    if offer["mode"] == "update":
        return t("Use this date")  # The card's title already names the line and the step.
    if offer["mode"] in ("fill", "add", "new"):
        return t("Add to {route} line", route=route)
    return t("Add to a line") if has_routes else t("Add to {route} line", route=t("My dates"))


class SuggestionCard(QFrame):
    """A found date: its calendar leaf, what it is, where it came from, and Add / Dismiss."""

    def __init__(self, page, offer, on):
        super().__init__()
        self.page, self.offer = page, offer
        self.setObjectName("tlCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(t("Click to show the file, double-click to open it"))
        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 12, 10, 10)
        outer.setSpacing(10)
        outer.addWidget(DateBlock(offer, on), 0, Qt.AlignTop)
        layout = QVBoxLayout()
        layout.setSpacing(2)
        outer.addLayout(layout, 1)
        past = _date(offer["end"]) < on
        found = _label(offer_title(offer), "tlFound")
        found.setWordWrap(True)
        found.setProperty("past", past)
        layout.addWidget(found)
        layout.addWidget(Elided(t("From {file}", file=Path(offer["file_name"]).stem), "caption"))
        notes = [full_date({"date_start": offer["start"], "date_end": offer["end"], "time": offer.get("time", ""),
                            "end_time": offer.get("end_time", ""), "fuzzy": offer.get("fuzzy", "")})]
        if offer.get("year_guessed"):
            notes.append(t("year guessed"))
        if past:
            notes.append(t("already passed"))
        info = _label(" · ".join(notes), "caption")
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(4)
        text = offer_action(offer, bool(page.routes))
        add = QPushButton()
        add.setObjectName("tlAdd")
        add.setCursor(Qt.PointingHandCursor)
        add.ensurePolished()
        shown = add.fontMetrics().elidedText(text, Qt.ElideRight, 100)  # The side panel is narrow; "Dismiss" stays beside it.
        add.setText(shown.replace("&", "&&"))
        if offer["mode"] == "update":
            text = t("Update {route} · {station}", route=t(offer["route_name"]), station=t(offer["station_name"]))
        add.setToolTip(offer["sentence"] if shown == text else f"{text}\n{offer['sentence']}")
        add.clicked.connect(lambda: page.accept_offer(offer, add))
        row.addWidget(add)
        skip = QPushButton(t("Dismiss"))
        skip.setObjectName("quiet")
        skip.setCursor(Qt.PointingHandCursor)
        skip.clicked.connect(lambda: page.dismiss_offer(offer))
        row.addWidget(skip)
        row.addStretch()
        layout.addLayout(row)
        self.add_button, self.skip_button = add, skip

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.page.host.select_file(self.offer["file_id"])

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.page.host.open_file(self.offer["file_id"])


# ---------------------------------------------------------------- the empty state: which exam?

# The six things students prepare for, each drawn from the built-in templates. A group with
# several (civil service) uses the one whose dates were found in the person's files, else the first.
CHOICES = (
    ("Postgraduate exam", ("kaoyan",), ("Registration", "Preliminary exam", "Second round")),
    ("CET-4/6", ("cet",), ("Registration", "Speaking test", "Written exam")),
    ("Civil service and public jobs", ("guokao", "shengkao", "xuandiao", "shiye"), ("Registration", "Written exam", "Interview")),
    ("Midterms and finals", ("qimo",), ("Review week", "Exam", "Holiday begins")),
    ("Job hunting", ("zhaopin",), ("Online application", "Interview", "Offer")),
    ("Thesis", ("lunwen",), ("Proposal", "Similarity check", "Defense")),
)


def found_note(offers):
    """The line under a choice whose dates were already found ("Found the Preliminary exam date")."""
    first = offers[0]
    if len(offers) > 1:
        return t("Found {count} of its dates in your files", count=len(offers))
    kind = first["kind"]
    step = t(logic.KIND_NAMES[kind]) if kind in logic.KIND_NAMES and kind not in GENERIC_KINDS else first.get("label", "")
    return t("Found the {station} date in your files", station=step)


class Stripe(QWidget):
    """The thin line across the top of a choice: the route's own colour, with two stations on it."""

    def __init__(self, color):
        super().__init__()
        self.color = color
        self.setFixedHeight(10)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color = color_of({"color": self.color})
        y = self.height() / 2
        p.setPen(QPen(color, 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(2, y), QPointF(self.width() - 2, y))
        p.setPen(QPen(color, 1.6))
        p.setBrush(QColor(theme.CARD))
        for share in (.34, .68):
            p.drawEllipse(QPointF(self.width() * share, y), 3.6, 3.6)


class Tick(QWidget):
    """A round mark that fills in when its choice is picked."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setFixedSize(20, 20)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        circle = QRectF(1.5, 1.5, 17, 17)
        if self.owner.isChecked():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawEllipse(circle)
            p.setPen(QPen(QColor(theme.ON_ACCENT), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            path = QPainterPath(QPointF(6, 10.2))
            path.lineTo(8.8, 13)
            path.lineTo(14, 7.4)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        else:
            p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(circle)


class RouteChoice(QPushButton):
    """One answer to "which exam?": a card with the route's colour on top. Picking it does not add anything yet."""

    def __init__(self, key, title, tpl, steps, found):
        super().__init__()
        self.key, self.tpl, self.found = key, tpl, found
        self.setObjectName("tlChoice")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAutoDefault(False)
        self.setAccessibleName(title)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 12, 12)
        layout.setSpacing(6)
        self.stripe = Stripe(tpl["color"])
        layout.addWidget(self.stripe)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.name = Elided(title, "tlChoiceName")
        head.addWidget(self.name, 1)
        self.tick = Tick(self)
        head.addWidget(self.tick)
        layout.addLayout(head)
        self.note = Elided(found_note(found) if found else steps, "tlChoiceFound" if found else "caption")
        layout.addWidget(self.note)
        for child in (self.name, self.note):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.toggled.connect(lambda _on: self.tick.update())

    def sizeHint(self):
        return self.layout().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize()


class RouteSketch(QWidget):
    """A small picture of the chosen line as it would look today: passed stops filled, the next one orange."""

    def __init__(self):
        super().__init__()
        self.tpl, self.on = None, date.today()
        self.setFixedSize(440, 80)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def set_template(self, tpl, on):
        self.tpl, self.on = tpl, on
        self.update()

    def stops(self):
        """Up to five of the template's stations, always including the next dated one. ([names], next index, days)."""
        stations = list(self.tpl["stations"]) if self.tpl else []
        if not stations:
            return [], None, None
        ahead = next((i for i, s in enumerate(stations) if s.get("start") and _date(s["start"]) >= self.on), None)
        count = min(5, len(stations))
        picked = sorted({round(i * (len(stations) - 1) / max(1, count - 1)) for i in range(count)})
        if ahead is not None and ahead not in picked:
            nearest = min(picked, key=lambda i: (abs(i - ahead), i))
            picked = sorted(set(picked) - {nearest} | {ahead})
        names = [t(stations[i]["name"]) for i in picked]
        if ahead is None:
            return names, None, None
        return names, picked.index(ahead), (_date(stations[ahead]["start"]) - self.on).days

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        names, ahead, days = self.stops()
        color = color_of({"color": self.tpl["color"]}) if self.tpl else QColor(theme.ACCENT)
        y, high = 48.0, 18.0
        left, right = 36.0, self.width() - 36.0
        count = max(len(names), 2)
        step = (right - left) / (count - 1)
        xs = [left + i * step for i in range(len(names))] or [left, right]
        # A faint second line branching off the next stop: there is room for more routes.
        branch = xs[ahead] if ahead is not None else xs[min(1, len(xs) - 1)]
        faint = QColor(theme.TEXT_3)
        p.setPen(QPen(faint, 2, Qt.DotLine, Qt.RoundCap))
        p.drawLine(QPointF(branch - 30, y), QPointF(branch + 6, high))
        p.drawLine(QPointF(branch + 6, high), QPointF(right + 10, high))
        p.setBrush(QColor(theme.BG))
        p.setPen(QPen(faint, 1.6))
        for share in (.45, .8):
            p.drawEllipse(QPointF(branch + 6 + (right - branch) * share, high), 4.5, 4.5)
        p.setPen(QPen(color, 5, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(left - 16, y), QPointF(right + 12, y))
        p.setFont(fun.font(12))
        for i, x in enumerate(xs[:len(names)]):
            passed = ahead is not None and i < ahead
            if i == ahead:
                glow = QColor(theme.SIGNAL_SOLID)
                glow.setAlphaF(.22)
                p.setPen(Qt.NoPen)
                p.setBrush(glow)
                p.drawEllipse(QPointF(x, y), 13, 13)
                p.setBrush(QColor(theme.SIGNAL_SOLID))
                p.setPen(QPen(QColor(theme.BG), 2))
                p.drawEllipse(QPointF(x, y), 7.5, 7.5)
            else:
                p.setBrush(color if passed else QColor(theme.BG))
                p.setPen(QPen(color, 2.4))
                p.drawEllipse(QPointF(x, y), 6.5, 6.5)
            p.setPen(QColor(theme.TEXT if i == ahead else theme.TEXT_3))
            p.drawText(QRectF(x - step / 2 + 2, y + 13, step - 4, 18), Qt.AlignHCenter | Qt.AlignTop,
                       elide(names[i], p.font(), step - 6))
        if ahead is not None and days is not None:
            text = t("Today") if days == 0 else t("{days} days", days=days)
            p.setFont(fun.font(12, True))
            width = QFontMetrics(p.font()).horizontalAdvance(text) + 18
            pill = QRectF(xs[ahead] - width / 2, y - 38, width, 22)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SIGNAL_SOLID))
            p.drawRoundedRect(pill, 11, 11)
            p.setPen(QColor(theme.ON_SIGNAL))
            p.drawText(pill, Qt.AlignCenter, text)


def _label(text, name=""):
    result = QLabel(text)
    result.setTextFormat(Qt.PlainText)
    if name:
        result.setObjectName(name)
    return result


def style():
    """The page's own stylesheet, in the palette in use. Rebuilt on every theme switch."""
    return f"""
QFrame#tlSide {{ background:{theme.BG}; border:none; }}
QFrame#tlCard {{ background:{theme.CARD}; border:1px solid {theme.HAIRLINE}; border-radius:{theme.RADIUS}px; }}
QFrame#tlCard:hover {{ background:{theme.CARD_HOVER}; border-color:{theme.HAIRLINE_STRONG}; }}
QLabel#tlFound {{ font-size:14px; font-weight:bold; color:{theme.TEXT}; }}
QLabel#tlFound[past="true"] {{ color:{theme.TEXT_2}; }}
QLabel#tlSideTitle {{ font-size:16px; font-weight:bold; color:{theme.TEXT}; }}
QLabel#tlEmpty {{ font-size:14px; color:{theme.TEXT_2}; }}
QLabel#tlHero {{ font-size:28px; font-weight:bold; color:{theme.TEXT}; }}
QFrame#tlEmptyFrame {{ background:transparent; border:1px dashed {theme.HAIRLINE_STRONG}; border-radius:{theme.RADIUS}px; }}
QPushButton#tlAdd {{ background:{theme.CARD}; border:1px solid {theme.HAIRLINE_STRONG}; border-radius:8px; color:{theme.TEXT}; padding:4px 10px; }}
QPushButton#tlAdd:hover {{ background:{theme.CARD_HOVER}; border-color:{theme.TEXT_3}; }}
QPushButton#tlAdd:pressed {{ background:{theme.PRESSED}; padding:5px 10px 3px 10px; }}
QFrame#tlCard QPushButton#quiet {{ padding:4px 8px; }}
QPushButton#tlChoice {{ background:{theme.CARD}; border:1px solid {theme.HAIRLINE}; border-radius:12px; padding:0; text-align:left; }}
QPushButton#tlChoice:hover {{ background:{theme.CARD_HOVER}; border-color:{theme.HAIRLINE_STRONG}; }}
QPushButton#tlChoice:checked {{ background:{theme.SELECTED}; border:2px solid {theme.ACCENT}; }}
QPushButton#tlChoice:focus {{ border-color:{theme.FOCUS_RING}; }}
QPushButton#tlChoice:checked:focus {{ border-color:{theme.ACCENT}; }}
QLabel#tlChoiceName {{ font-size:14px; font-weight:bold; color:{theme.TEXT}; background:transparent; }}
QLabel#tlChoiceFound {{ font-size:12px; font-weight:bold; color:{theme.ACCENT}; background:transparent; }}
QPushButton#tlChoice QLabel#caption {{ background:transparent; }}
QPushButton#quiet:pressed, QPushButton#primary:pressed {{ padding-top:8px; padding-bottom:6px; }}
QMenu::item:disabled {{ color:{theme.TEXT_3}; font-size:12px; padding-top:0px; }}
QListWidget#tlStations {{ border:1px solid {theme.HAIRLINE}; border-radius:8px; padding:4px; }}
QListWidget#tlStations::item {{ padding:6px 8px; border-radius:5px; color:{theme.TEXT}; }}
QListWidget#tlStations::item:selected {{ background:{theme.RAISED}; color:{theme.TEXT}; }}
"""


# ---------------------------------------------------------------- editing stations and templates

def follow_theme(dialog):
    """A dialog the window cannot reach restyles itself on a theme switch while it is open.

    It stops listening when it closes or goes away, and a hidden one only refreshes its
    stylesheet (it is rebuilt in full when shown), so a stale dialog never touches the archive.
    """
    def changed(_name):
        try:
            from shiboken6 import isValid
            if not isValid(dialog):
                stop()
                return
            if dialog.isVisible():
                dialog.apply_theme()
            else:
                dialog.setStyleSheet(style())
        except Exception:  # A restyle must never break the switch for everything else.
            stop()

    stop = theme.on_change(changed)
    dialog.finished.connect(lambda _result: stop())
    dialog.destroyed.connect(lambda *_: stop())
    return stop


DATE_MODES = ("tba", "day", "range", "fuzzy")
DATE_MODE_NAMES = {"tba": "To be announced", "day": "One day", "range": "Several days", "fuzzy": "Part of a month"}
FUZZY_NAMES = {"early": "Early in the month", "mid": "Middle of the month", "late": "Late in the month"}


def kept(text, original):
    """What the person typed, or the stored source text when they left the translated wording alone."""
    text = text.strip()
    return original if original and text == t(original) else text


def item_of(station):
    """A route station in the template's shape (start/end instead of date_start/date_end)."""
    return {"name": station["name"], "kind": station["kind"], "start": station["date_start"], "end": station["date_end"],
            "time": station["time"], "end_time": station["end_time"], "fuzzy": station["fuzzy"], "note": station["note"],
            "hint": station["hint"], "draft": station.get("draft", 0)}


def as_station(item):
    """A template station in the route's shape, for the date helpers."""
    return {"date_start": item["start"], "date_end": item["end"], "time": item.get("time", ""), "end_time": item.get("end_time", ""),
            "fuzzy": item.get("fuzzy", ""), "name": item["name"]}


def last_cycle_hint(station):
    """"Last cycle: Mar 14", kept on a station when a new cycle begins."""
    start, end = _date(station["date_start"]), _date(station["date_end"] or station["date_start"])
    if station.get("fuzzy") in FUZZY:
        when = fuzzy_text(station)
    elif end and end != start:
        when = f"{month_day(start)} – {month_day(end)}"
    else:
        when = month_day(start)
    return t("Last cycle: {date}", date=when)


def _date_edit(day, month_only=False):
    edit = QDateEdit(QDate(day.year, day.month, day.day))
    edit.setCalendarPopup(True)
    edit.setDisplayFormat("yyyy-MM" if month_only else "yyyy-MM-dd")
    return edit


class StationDialog(QDialog):
    """Every field of a station: name, kind, a day, a range or part of a month, times, a note and a hint."""

    def __init__(self, parent, item, on, deletable=False):
        super().__init__(parent)
        self.setWindowTitle(t("Edit station") if item else t("New station"))
        self.setStyleSheet(style())
        self.stop_following = follow_theme(self)
        self.original = item or {}
        self.deleted = False
        start, end = _date((item or {}).get("start")), _date((item or {}).get("end"))
        form = self.form = QFormLayout(self)
        form.setContentsMargins(20, 18, 20, 14)
        form.setSpacing(10)
        if item and item.get("draft"):
            note = _label(t("This date was moved on from last cycle and still needs checking. Saving confirms it."), "warning")
            note.setWordWrap(True)
            form.addRow(note)
        self.name = QLineEdit(t(item["name"]) if item else "")
        self.name.setPlaceholderText(t("Such as Written exam"))
        form.addRow(t("Station name"), self.name)
        self.kind = QComboBox()
        for kind, name in logic.KIND_NAMES.items():
            self.kind.addItem(t(name), kind)
        self.kind.setCurrentIndex(max(0, self.kind.findData((item or {}).get("kind", "custom"))))
        self.kind.setToolTip(t("The kind helps match dates found in your files to this station."))
        form.addRow(t("Kind"), self.kind)
        self.mode = QComboBox()
        for mode in DATE_MODES:
            self.mode.addItem(t(DATE_MODE_NAMES[mode]), mode)
        mode = "tba" if not start else "fuzzy" if (item or {}).get("fuzzy") in FUZZY else "range" if end and end != start else "day"
        if item is None:
            mode = "day"
        self.mode.setCurrentIndex(DATE_MODES.index(mode))
        form.addRow(t("Date"), self.mode)
        self.start = _date_edit(start or on)
        form.addRow(t("On"), self.start)
        self.end = _date_edit(end or start or on)
        form.addRow(t("Until"), self.end)
        self.month = _date_edit(start or on, month_only=True)
        form.addRow(t("Month"), self.month)
        self.part = QComboBox()
        for part in logic.FUZZY_PARTS:
            self.part.addItem(t(FUZZY_NAMES[part]), part)
        self.part.setCurrentIndex(max(0, self.part.findData((item or {}).get("fuzzy") or "mid")))
        form.addRow(t("Part"), self.part)
        times = QHBoxLayout()
        self.time = QLineEdit((item or {}).get("time", ""))
        self.time.setPlaceholderText("9:00")
        self.end_time = QLineEdit((item or {}).get("end_time", ""))
        self.end_time.setPlaceholderText("11:00")
        times.addWidget(self.time)
        times.addWidget(_label("–"))
        times.addWidget(self.end_time)
        self.times = QWidget()
        self.times.setLayout(times)
        times.setContentsMargins(0, 0, 0, 0)
        form.addRow(t("Time (optional)"), self.times)
        self.note = QLineEdit(t(item["note"]) if item and item.get("note") else "")
        self.note.setPlaceholderText(t("Such as Bring two ID photos"))
        form.addRow(t("Note"), self.note)
        self.hint = QLineEdit(t(item["hint"]) if item and item.get("hint") else "")
        self.hint.setPlaceholderText(t("Such as Last cycle: Mar 14"))
        form.addRow(t("Hint"), self.hint)
        self.problem = _label("", "warning")
        form.addRow(self.problem)
        buttons = QDialogButtonBox()
        buttons.addButton(t("Save"), QDialogButtonBox.AcceptRole).setObjectName("primary")
        buttons.addButton(t("Cancel"), QDialogButtonBox.RejectRole)
        if deletable:
            remove = buttons.addButton(t("Delete station"), QDialogButtonBox.DestructiveRole)
            remove.clicked.connect(self.delete)
        buttons.accepted.connect(self.check)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.mode.currentIndexChanged.connect(self.sync)
        self.sync()
        self.resize(420, self.sizeHint().height())

    def apply_theme(self):
        self.setStyleSheet(style())

    def sync(self):
        mode = self.mode.currentData()
        for widget, shown in ((self.start, mode in ("day", "range")), (self.end, mode == "range"),
                              (self.month, mode == "fuzzy"), (self.part, mode == "fuzzy"), (self.times, mode in ("day", "range"))):
            self.form.setRowVisible(widget, shown)
        self.problem.hide()
        self.adjustSize()

    def check(self):
        for edit in (self.time, self.end_time):
            if edit.isVisible() and edit.text().strip() and not logic._clock(edit.text()):
                self.problem.setText(t("Times look like 9:00 or 14:30."))
                self.problem.show()
                return
        if self.mode.currentData() == "range" and self.end.date() < self.start.date():
            self.problem.setText(t("The last day comes before the first."))
            self.problem.show()
            return
        self.accept()

    def delete(self):
        self.deleted = True
        self.accept()

    def values(self):
        """The station in the template's shape."""
        mode = self.mode.currentData()
        start = end = at = until = fuzzy = ""
        if mode in ("day", "range"):
            start = self.start.date().toString("yyyy-MM-dd")
            end = self.end.date().toString("yyyy-MM-dd") if mode == "range" else start
            at, until = logic._clock(self.time.text()), logic._clock(self.end_time.text())
        elif mode == "fuzzy":
            fuzzy = self.part.currentData()
            low, high = logic.fuzzy_range(self.month.date().year(), self.month.date().month(), fuzzy)
            start, end = low.isoformat(), high.isoformat()
        kind = self.kind.currentData()
        name = kept(self.name.text(), self.original.get("name", "")) or logic.KIND_NAMES[kind]
        return {"name": name, "kind": kind, "start": start, "end": end, "time": at, "end_time": until, "fuzzy": fuzzy,
                "note": kept(self.note.text(), self.original.get("note", "")),
                "hint": kept(self.hint.text(), self.original.get("hint", ""))}


class TemplateDialog(QDialog):
    """Edits a template: its name, cycle, colour, source note and stations, in order."""

    def __init__(self, parent, tpl, on):
        super().__init__(parent)
        self.tpl = dict(tpl, stations=[dict(s) for s in tpl["stations"]])
        self.on = on
        self.restored = False
        self.setWindowTitle(t("Edit template"))
        self.setStyleSheet(style())
        self.stop_following = follow_theme(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 14)
        layout.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(10)
        self.name = QLineEdit(t(tpl["name"]))
        form.addRow(t("Template name"), self.name)
        self.year = QLineEdit(t(tpl["year"]) if tpl.get("year") else "")
        self.year.setPlaceholderText(t("Such as Class of 2028"))
        form.addRow(t("Cycle"), self.year)
        self.note = QLineEdit(t(tpl["note"]) if tpl.get("note") else "")
        self.note.setPlaceholderText(t("Such as where the dates come from"))
        form.addRow(t("Source"), self.note)
        swatches = QHBoxLayout()
        swatches.setSpacing(6)
        self.color = tpl.get("color") or logic.COLORS[0]
        self.swatches = []
        for color in logic.COLORS:
            swatch = QPushButton("")
            swatch.setCheckable(True)
            swatch.setFixedSize(24, 24)
            swatch.setCursor(Qt.PointingHandCursor)
            swatch.setProperty("color", color)
            swatch.setChecked(theme.fun(color).lower() == theme.fun(self.color).lower())
            swatch.clicked.connect(lambda _=False, chosen=color: self.pick_color(chosen))
            swatches.addWidget(swatch)
            self.swatches.append(swatch)
        swatches.addStretch()
        form.addRow(t("Colour"), swatches)
        self.paint_swatches()
        layout.addLayout(form)
        layout.addWidget(_label(t("Stations"), "section"))
        self.list = QListWidget()
        self.list.setObjectName("tlStations")
        self.list.setMinimumHeight(220)
        self.list.itemDoubleClicked.connect(lambda _: self.edit())
        layout.addWidget(self.list, 1)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        for text, action in (("Add station...", self.add), ("Edit...", self.edit), ("Move up", lambda: self.move(-1)),
                             ("Move down", lambda: self.move(1)), ("Remove", self.remove)):
            tool = QPushButton(t(text))
            tool.setCursor(Qt.PointingHandCursor)
            tool.clicked.connect(action)
            tools.addWidget(tool)
        tools.addStretch()
        layout.addLayout(tools)
        layout.addWidget(_label(t("Changing a template does not change routes already made from it."), "caption"))
        buttons = QDialogButtonBox()
        buttons.addButton(t("Save"), QDialogButtonBox.AcceptRole).setObjectName("primary")
        buttons.addButton(t("Cancel"), QDialogButtonBox.RejectRole)
        if tpl.get("builtin") and tpl.get("overridden"):
            restore = buttons.addButton(t("Restore default"), QDialogButtonBox.ResetRole)
            restore.clicked.connect(self.restore)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.fill()
        self.resize(520, 600)

    def paint_swatches(self):
        for swatch in self.swatches:
            swatch.setStyleSheet(f"QPushButton {{ background:{theme.fun(swatch.property('color'))}; border:2px solid {theme.BG}; border-radius:12px; }}"
                                 f"QPushButton:checked {{ border:2px solid {theme.TEXT}; }}")

    def apply_theme(self):
        self.setStyleSheet(style())
        self.paint_swatches()

    def pick_color(self, color):
        self.color = color
        for swatch in self.swatches:
            swatch.setChecked(theme.fun(swatch.property("color")) == theme.fun(color))

    def fill(self, select=None):
        self.list.clear()
        for item in self.tpl["stations"]:
            when = short_date(as_station(item), self.on.year) if item["start"] else t("TBA")
            row = QListWidgetItem(f"{t(item['name'])}    {when}")
            row.setToolTip(" · ".join(t(text) for text in (item.get("note"), item.get("hint")) if text))
            self.list.addItem(row)
        if select is not None and 0 <= select < self.list.count():
            self.list.setCurrentRow(select)

    def add(self):
        dialog = StationDialog(self, None, self.on)
        if dialog.exec() == QDialog.Accepted:
            at = self.list.currentRow() + 1 if self.list.currentRow() >= 0 else len(self.tpl["stations"])
            self.tpl["stations"].insert(at, dialog.values())
            self.fill(at)

    def edit(self):
        index = self.list.currentRow()
        if index < 0:
            return
        dialog = StationDialog(self, self.tpl["stations"][index], self.on, deletable=True)
        if dialog.exec() == QDialog.Accepted:
            if dialog.deleted:
                del self.tpl["stations"][index]
            else:
                self.tpl["stations"][index] = dialog.values()
            self.fill(index)

    def move(self, step):
        index = self.list.currentRow()
        other = index + step
        if index < 0 or not 0 <= other < len(self.tpl["stations"]):
            return
        stations = self.tpl["stations"]
        stations[index], stations[other] = stations[other], stations[index]
        self.fill(other)

    def remove(self):
        index = self.list.currentRow()
        if index >= 0:
            del self.tpl["stations"][index]
            self.fill(min(index, len(self.tpl["stations"]) - 1))

    def restore(self):
        self.restored = True
        self.accept()

    def result_template(self):
        tpl = dict(self.tpl)
        tpl["name"] = kept(self.name.text(), self.tpl["name"]) or self.tpl["name"]
        tpl["year"] = kept(self.year.text(), self.tpl.get("year", ""))
        tpl["note"] = kept(self.note.text(), self.tpl.get("note", ""))
        tpl["color"] = self.color
        return tpl


class TemplateManager(QDialog):
    """Every route template in one place: use, edit, export, hide or restore a built-in, delete one's own."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setWindowTitle(t("Route templates"))
        self.setStyleSheet(style())
        self.stop_following = follow_theme(self)
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(_label(t("Route templates"), "title"))
        top.addStretch()
        for text, action, name in (("Import...", page.choose_import, ""), ("New template", page.new_template, "primary")):
            tool = QPushButton(t(text))
            tool.setCursor(Qt.PointingHandCursor)
            if name:
                tool.setObjectName(name)
            tool.clicked.connect(action)
            top.addWidget(tool)
        layout.addLayout(top)
        hint = _label(t("Built-in templates can be edited and restored. Drop a .json file here to import one."), "caption")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        layout.addWidget(self.scroll, 1)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.button(QDialogButtonBox.Close).setText(t("Close window"))
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.rows = {}
        self.fill()
        self.resize(720, 620)

    def fill(self):
        holder = QWidget()
        holder.setObjectName("content")
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(8)
        self.rows = {}
        found = logic.templates(self.page.host.core)
        own = [tpl for tpl in found if not tpl["builtin"]]
        column.addWidget(_label(t("Your templates") if own else t("Your templates: none yet"), "section"))
        for tpl in own:
            column.addWidget(self._row(tpl))
        column.addSpacing(6)
        column.addWidget(_label(t("Built-in"), "section"))
        for tpl in found:
            if tpl["builtin"]:
                column.addWidget(self._row(tpl))
        column.addStretch()
        self.scroll.setWidget(holder)

    def _row(self, tpl):
        row = QFrame()
        row.setObjectName("tlCard")
        line = QHBoxLayout(row)
        line.setContentsMargins(12, 8, 10, 8)
        line.setSpacing(8)
        swatch = QLabel()
        swatch.setFixedSize(12, 28)
        swatch.setStyleSheet(f"background:{theme.fun(tpl['color']) or theme.ACCENT}; border-radius:4px;")
        line.addWidget(swatch)
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(_label(t(tpl["name"]), "tlFound"))
        facts = [t(tpl["year"])] if tpl.get("year") else []
        facts.append(t("1 station") if len(tpl["stations"]) == 1 else t("{count} stations", count=len(tpl["stations"])))
        if tpl["builtin"]:
            facts.append(t("Hidden") if tpl["hidden"] else t("Edited") if tpl["overridden"] else t("As shipped"))
        words.addWidget(_label(" · ".join(facts), "caption"))
        line.addLayout(words, 1)
        actions = [("Start a route", lambda: self.page.use_template(tpl, self)), ("Edit", lambda: self.page.edit_template(tpl, self)),
                   ("Export", lambda: self.page.export_template(tpl))]
        if tpl["builtin"]:
            if tpl["overridden"]:
                actions.append(("Restore default", lambda: self.page.restore_template(tpl, self)))
            actions.append(("Show" if tpl["hidden"] else "Hide", lambda: self.page.toggle_hidden(tpl, self)))
        else:
            actions.append(("Delete", lambda: self.page.delete_template(tpl, self)))
        for text, action in actions:
            tool = QPushButton(t(text))
            tool.setObjectName("quiet" if text != "Start a route" else "tlAdd")
            tool.setCursor(Qt.PointingHandCursor)
            tool.clicked.connect(action)
            line.addWidget(tool)
        self.rows[tpl["id"]] = row
        return row

    def apply_theme(self):
        self.setStyleSheet(style())
        self.fill()

    def closeEvent(self, event):
        self.stop_following()
        super().closeEvent(event)

    def dragEnterEvent(self, event):
        self.page.dragEnterEvent(event)

    def dropEvent(self, event):
        self.page.dropEvent(event)


class NewCycleDialog(QDialog):
    """Next year's round of a route: same stations, dates cleared or moved on a year as a draft."""

    def __init__(self, parent, route):
        super().__init__(parent)
        self.setWindowTitle(t("Start the next cycle"))
        self.setStyleSheet(style())
        self.stop_following = follow_theme(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 14)
        layout.setSpacing(10)
        layout.addWidget(_label(t("Start the next {route} cycle", route=route_name(route)), "detailTitle"))
        explain = _label(t("A new route with the same stations. Last cycle's dates stay on each station as a hint."), "hint")
        explain.setWordWrap(True)
        layout.addWidget(explain)
        form = QFormLayout()
        self.cycle = QLineEdit(logic.bump_year(t(route["cycle"])) if route.get("cycle") else "")
        self.cycle.setPlaceholderText(t("Such as Class of 2028"))
        form.addRow(t("Cycle"), self.cycle)
        layout.addLayout(form)
        self.empty = QRadioButton(t("Leave the dates empty, to fill in when the notice is out"))
        self.shift = QRadioButton(t("Move every date on by one year as a draft, marked to confirm"))
        self.empty.setChecked(True)
        layout.addWidget(self.empty)
        layout.addWidget(self.shift)
        self.archive = QCheckBox(t("Archive the old route (hidden, not deleted)"))
        self.archive.setChecked(True)
        layout.addWidget(self.archive)
        buttons = QDialogButtonBox()
        buttons.addButton(t("Start"), QDialogButtonBox.AcceptRole).setObjectName("primary")
        buttons.addButton(t("Cancel"), QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(460, self.sizeHint().height())

    def apply_theme(self):
        self.setStyleSheet(style())


# ---------------------------------------------------------------- the page

class Page(StudyPage):
    key = "timeline"
    title = "Exam routes"
    glyph = "route"

    def __init__(self, host, parent=None):
        super().__init__(host, parent)
        logic.ensure_schema(host.core)
        self.setStyleSheet(style())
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
        top.addStretch()  # Takes the room only while the countdown is hidden, so the buttons stay on the right.
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.side_button = QPushButton("")
        self.side_button.setObjectName("quiet")
        self.side_button.setCursor(Qt.PointingHandCursor)
        self.side_button.clicked.connect(self.toggle_side)
        tools.addWidget(self.side_button)
        self.add_button = QPushButton(t("Add route"))
        self.add_button.setObjectName("primary")  # With routes on the map, the page's one main action.
        self.add_button.setCursor(Qt.PointingHandCursor)
        self.add_button.clicked.connect(self.show_add_menu)
        tools.addWidget(self.add_button)
        self.more_button = QPushButton("\u22ef")
        self.more_button.setCursor(Qt.PointingHandCursor)
        self.more_button.setToolTip(t("Templates and export"))
        self.more_button.setAccessibleName(t("More"))
        self.more_button.clicked.connect(self.show_more_menu)
        tools.addWidget(self.more_button)
        self.import_button = QPushButton(t("Import a template"))
        self.import_button.setObjectName("quiet")  # The only thing up here while the map is empty.
        self.import_button.setCursor(Qt.PointingHandCursor)
        self.import_button.clicked.connect(self.choose_import)
        tools.addWidget(self.import_button)
        column = QVBoxLayout()
        column.addLayout(tools)
        column.addStretch()
        top.addLayout(column)
        outer.addLayout(top)
        outer.addSpacing(8)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(False)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.style_scroll()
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
        side.setContentsMargins(16, 8, 8, 8)
        side.setSpacing(2)
        self.side_title = _label("", "tlSideTitle")
        side.addWidget(self.side_title)
        self.side_note = _label(t("Nothing goes on a route until you press Add."), "caption")
        self.side_note.setWordWrap(True)
        side.addWidget(self.side_note)
        side.addSpacing(8)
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
        self.setAcceptDrops(True)
        self.manager = None
        self.seen_offers = set()
        self.scroll.installEventFilter(self)  # Any change in the room there is (side panel, countdown, window) re-fits.

    def eventFilter(self, watched, event):
        if watched is self.scroll and event.type() == QEvent.Resize:
            self.fit()
        return super().eventFilter(watched, event)

    def _empty_state(self):
        """No routes yet: "which exam?", six answers to pick from, and one button that draws the line."""
        box = QWidget()
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 0, 16, 16)
        frame = QFrame()
        frame.setObjectName("tlEmptyFrame")
        outer.addWidget(frame)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(0)
        layout.addStretch(1)
        self.sketch = RouteSketch()
        layout.addWidget(self.sketch, 0, Qt.AlignHCenter)
        layout.addSpacing(10)
        title = _label(t("Which exam are you preparing for?"), "tlHero")  # A question, so the next step is obvious.
        layout.addWidget(title, 0, Qt.AlignHCenter)
        layout.addSpacing(8)
        hint = _label(t("Pick one to draw a line with its usual stations. Dates can be changed later."), "tlEmpty")
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignHCenter)
        self.empty_hint = hint  # Sized to the room there is in fit(): a wrapped label cannot work out its own height.
        layout.addWidget(hint, 0, Qt.AlignHCenter)
        layout.addSpacing(18)
        self.choice_box = QWidget()
        self.choice_grid = QGridLayout(self.choice_box)
        self.choice_grid.setContentsMargins(0, 0, 0, 0)
        self.choice_grid.setSpacing(12)
        layout.addWidget(self.choice_box, 0, Qt.AlignHCenter)
        self.choice_group = QButtonGroup(box)
        self.choice_group.setExclusive(True)
        self.choices = []
        self.picked = None  # The choice the person clicked; until then the one with found dates is preselected.
        self.choice_columns = 0
        layout.addSpacing(24)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        self.draw_button = QPushButton(t("Draw the line"))
        self.draw_button.setObjectName("primary")  # The page's one main action while it is empty.
        self.draw_button.setCursor(Qt.PointingHandCursor)
        self.draw_button.setAutoDefault(False)
        self.draw_button.clicked.connect(self.draw_choice)
        buttons.addWidget(self.draw_button)
        self.blank_button = QPushButton(t("Start from a blank route"))
        self.blank_button.setObjectName("quiet")
        self.blank_button.setCursor(Qt.PointingHandCursor)
        self.blank_button.setAutoDefault(False)
        self.blank_button.clicked.connect(lambda: self.add_route("blank"))
        buttons.addWidget(self.blank_button)
        buttons.addStretch()
        layout.addLayout(buttons)
        layout.addStretch(1)
        self.empty_frame = frame
        return box

    def style_scroll(self):
        self.scroll.setStyleSheet("QScrollBar:horizontal { background:transparent; height:6px; }"
                                  f"QScrollBar::handle:horizontal {{ background:{theme.HAIRLINE_STRONG}; border-radius:3px; min-width:28px; }}"
                                  "QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal { width:0; }")

    def apply_theme(self):
        """Called by the window after a theme switch: everything that copied a colour is rebuilt."""
        self.setStyleSheet(style())
        self.style_scroll()
        self.show_offers()  # Cards are rebuilt in the new palette (without the fade-in).
        for widget in self.empty.findChildren(QWidget):
            widget.update()  # The painted parts read the palette when they paint.
        self.fit()
        self.map.update()
        self.countdown.update()

    def choice_list(self):
        """(key, title, template, steps, found offers) for each answer to "which exam?", in order.

        The six built-in answers come first, then the person's own templates. A built-in the
        person hid is skipped; a group falls back to the next of its templates they kept.
        """
        found = logic.templates(self.host.core, include_hidden=False)
        shown = {tpl["builtin"]: tpl for tpl in found if tpl["builtin"]}
        upcoming = [offer for offer in self.offers if offer["end"] >= self.on.isoformat()]
        result = []
        for title, keys, steps in CHOICES:
            usable = [key for key in keys if key in shown]
            if not usable:
                continue
            dated = {key: [offer for offer in upcoming if offer.get("preset") == key] for key in usable}
            key = next((key for key in usable if dated[key]), usable[0])
            result.append((title, t(title), shown[key], " · ".join(t(step) for step in steps), dated[key]))
        for tpl in found:
            if not tpl["builtin"]:
                count = len(tpl["stations"])
                steps = t("1 station") if count == 1 else t("{count} stations", count=count)
                result.append((tpl["id"], t(tpl["name"]), tpl, steps, []))
        return result

    def fill_options(self):
        """Rebuilds the answers. The person's pick survives; otherwise the first one with found dates is picked."""
        for choice in self.choices:
            self.choice_group.removeButton(choice)
            choice.hide()
            choice.setParent(None)
            choice.deleteLater()
        self.choices = []
        for key, title, tpl, steps, dated in self.choice_list():
            choice = RouteChoice(key, title, tpl, steps, dated)
            choice.toggled.connect(lambda on, chosen=choice: on and self._chosen(chosen))
            choice.clicked.connect(lambda _=False, chosen=choice: setattr(self, "picked", chosen.key))
            self.choice_group.addButton(choice)
            self.choices.append(choice)
        self.choice_columns = 0  # Placed in fit(), for the width there is.
        pick = (next((c for c in self.choices if c.key == self.picked), None)
                or next((c for c in self.choices if c.found), None)
                or (self.choices[0] if self.choices else None))
        if pick is not None:
            pick.setChecked(True)
            self._chosen(pick)
        self.draw_button.setVisible(pick is not None)

    def _chosen(self, choice):
        self.draw_button.setText(t("Draw the {route} line", route=t(choice.tpl["name"])).replace("&", "&&"))
        self.sketch.set_template(choice.tpl, self.on)

    def draw_choice(self):
        """Adds the picked answer's route, with its usual stations. Found dates still wait for "Add"."""
        choice = self.choice_group.checkedButton()
        if choice is None:
            return None
        return self.add_route(choice.tpl)

    # Data -----------------------------------------------------------

    def refresh(self):
        self.on = logic.today()
        self.routes = logic.annotate(logic.routes(self.host.core), self.on)
        found = logic.next_stop(self.routes, self.on)
        self.countdown.set_state(found, self.routes, self.on)
        filled = bool(self.routes)
        self.map.setVisible(filled)
        self.empty.setVisible(not filled)
        # Empty, the page asks one question: no countdown art, no export, only a quiet "import" up top.
        for widget in (self.countdown, self.add_button, self.more_button):
            widget.setVisible(filled)
        self.import_button.setVisible(not filled)
        self.offers = logic.suggestions(self.host.core, self.routes, self.found, self.on) if self.found else []
        if not filled:
            self.fill_options()
        self.show_offers()
        self.fit(found)
        if self.isVisible():
            self.scan_timer.start(0)
            self.maybe_cheer()

    def scan(self):
        """Reads dates from the archive's text once per change; cached per file between refreshes."""
        found = logic.library_dates(self.host.core, self.cache)
        if found != self.found:
            self.found = found
            self.offers = logic.suggestions(self.host.core, self.routes, self.found, self.on)
            if not self.routes:
                self.fill_options()  # The answers whose dates were found get marked (and one picked).
            self.show_offers()
            self.fit()

    def show_offers(self):
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        count = len(self.offers)
        if count:
            self.side_title.setText(t("1 date found in your files") if count == 1 else t("{count} dates found in your files", count=count))
        else:
            self.side_title.setText(t("Dates found in your files"))
        self.side_note.setVisible(bool(count))
        fresh = 0
        for offer in self.offers[:40]:
            card = SuggestionCard(self, offer, self.on)
            self.cards_layout.addWidget(card)
            key = (offer["file_id"], offer["signature"])
            if key not in self.seen_offers:
                self.seen_offers.add(key)
                self.fade_in(card, fresh * 45)
                fresh += 1
        if not count:
            quiet = _label(t("No new dates in your files. Notices, admission letters and offer screenshots with dates show up here."), "caption")
            quiet.setWordWrap(True)
            self.cards_layout.addWidget(quiet)
        self.cards_layout.addStretch()
        self.side_button.setText(t("Hide found dates") if self.side_open else t("Found dates ({count})", count=count))
        self.side_button.setVisible(bool(self.routes))
        self.side.setVisible(self.side_open or not self.routes)  # Empty, the found dates are half the answer: always shown.

    def fade_in(self, widget, delay):
        """New cards drift in one after another; with reduced motion they are simply there."""
        if fun.reduced() or not self.isVisible():
            return
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)

        def start():
            try:
                fun.tween(widget, theme.MOTION_SLOW, effect.setOpacity, lambda: widget.setGraphicsEffect(None), curve=QEasingCurve.OutCubic)
            except RuntimeError:  # The card was replaced before its turn.
                pass

        QTimer.singleShot(delay, widget, start)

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
        self.fit()
        if not self.shown_once and self.routes:
            self.shown_once = True
            self.scroll_to_today()
            self.map.draw_in()
        self.countdown.flip()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self, found=None):
        """The map, or the empty state, laid out for the room the scroll area has now."""
        if self.routes:
            room = self.scroll.viewport().width()
            self.map.set_routes(self.routes, self.on, found if found is not None else logic.next_stop(self.routes, self.on), max(400, room))
        else:
            full, high = self.scroll.width(), self.scroll.height()
            self.sketch.setVisible(True)
            natural = self._fit_empty(full)
            if natural > high - 8:
                self.sketch.setVisible(False)  # A short window keeps the question and the answers, not the picture.
                natural = self._fit_empty(full)
            room = full
            if natural > high - 8:  # Still taller: leave room for the scroll bar that will appear.
                room = full - self.scroll.verticalScrollBar().sizeHint().width()
                natural = self._fit_empty(room)
            self.empty.setFixedSize(room, max(high - 8, natural))
        self.holder.adjustSize()

    def _fit_empty(self, room):
        """Sizes the empty state's parts for a width and returns the height it needs."""
        inner = max(200, room - 16 - 42)  # The box's right margin, the frame's padding and border.
        columns = 3 if inner >= 3 * 146 + 24 else 2 if inner >= 2 * 140 + 12 else 1
        width = int(min(196, (inner - 12 * (columns - 1)) / columns))
        if columns != self.choice_columns:
            for index, choice in enumerate(self.choices):
                self.choice_grid.addWidget(choice, index // columns, index % columns)
            self.choice_columns = columns
        self.empty.ensurePolished()  # Fonts and padding come from the stylesheet: measure with them.
        for choice in self.choices:
            choice.setFixedSize(width, choice.sizeHint().height())
            choice.show()  # At once: a child added to a shown page appears only later, and is left out of the size until then.
        self.sketch.setFixedWidth(int(min(440, inner)))
        hint = min(560, inner)
        self.empty_hint.setFixedWidth(hint)
        self.empty_hint.setMinimumHeight(0)  # A label's height for a width never goes below its current minimum.
        self.empty_hint.setMaximumHeight(16777215)
        self.empty_hint.setFixedHeight(self.empty_hint.heightForWidth(hint))
        for widget in (self.choice_box, self.empty_frame, self.empty):
            widget.layout().invalidate()
            widget.updateGeometry()  # Cached sizes would still count the picture after it was hidden.
        return self.empty.layout().sizeHint().height()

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
        self.fit()

    # Routes ---------------------------------------------------------

    def show_add_menu(self):
        menu = QMenu(self)
        found = logic.templates(self.host.core, include_hidden=False)
        for group in ([tpl for tpl in found if not tpl["builtin"]], [tpl for tpl in found if tpl["builtin"]]):
            for tpl in group:
                label = t(tpl["name"]) + (f"  \u00b7  {t(tpl['year'])}" if tpl.get("year") else "")
                menu.addAction(label).triggered.connect(lambda _=False, chosen=tpl: self.add_route(chosen))
            if group:
                menu.addSeparator()
        menu.addAction(t("Blank route...")).triggered.connect(lambda: self.add_route("blank"))
        menu.addAction(t("Templates...")).triggered.connect(self.open_templates)
        archived = logic.routes(self.host.core, archived=True)
        if archived:
            shelf = menu.addMenu(t("Archived routes ({count})", count=len(archived)))
            for route in archived:
                label = route_name(route) + (f"  \u00b7  {t(route['cycle'])}" if route.get("cycle") else "")
                shelf.addAction(label).triggered.connect(lambda _=False, chosen=route: self.unarchive(chosen))
        menu.exec(self.add_button.mapToGlobal(self.add_button.rect().bottomLeft()))

    def add_route(self, source):
        """Starts a route from a template (a copy: editing the template later leaves it alone)."""
        name = None
        if source == "blank":
            name, accepted = QInputDialog.getText(self, t("New route"), t("Route name"))
            if not accepted or not name.strip():
                return
        if isinstance(source, dict):
            source = dict(source, name=t(source["name"]) if not source["builtin"] else source["name"])
        route_id = logic.add_route(self.host.core, source, name)
        self.shown_once = False
        self.after_change()
        if self.isVisible():
            self.shown_once = True
            self.scroll_to_today()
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
        menu.addAction(t("Start the next cycle...")).triggered.connect(lambda: self.new_cycle(route))
        menu.addAction(t("Save as template...")).triggered.connect(lambda: self.save_route_as_template(route))
        menu.addAction(t("Add this route to a calendar...")).triggered.connect(lambda: self.export_ics([route]))
        menu.addAction(t("Archive route")).triggered.connect(lambda: self.archive(route))
        menu.addSeparator()
        menu.addAction(t("Delete route...")).triggered.connect(lambda: self.delete_route(route))
        menu.exec(position)

    def new_cycle(self, route, dialog=None):
        """Next year's round: same stations, last cycle's dates kept as hints, optionally moved on a year as a draft."""
        dialog = dialog or NewCycleDialog(self, route)
        if dialog.exec() != QDialog.Accepted:
            return None
        route_id = logic.start_new_cycle(self.host.core, route["id"], shift=dialog.shift.isChecked(),
                                         archive=dialog.archive.isChecked(), hint_text=last_cycle_hint, cycle=dialog.cycle.text().strip())
        self.shown_once = False
        self.after_change()
        if self.isVisible():
            self.shown_once = True
            self.scroll_to_today()
            self.map.draw_in()
        self.host.show_status(t("The next {route} cycle has begun", route=route_name(route)), 5)
        fun.float_text(self.map, t("New cycle, new start"), color=theme.ACCENT, size=17)
        return route_id

    def archive(self, route):
        logic.set_archived(self.host.core, route["id"], True)
        self.after_change()
        self.host.show_status(t("Archived {route}. Bring it back from Add route.", route=route_name(route)), 6)

    def unarchive(self, route):
        logic.set_archived(self.host.core, route["id"], False)
        self.after_change()

    def save_route_as_template(self, route, keep_dates=None):
        if keep_dates is None:
            box = QMessageBox(self)
            box.setWindowTitle(t("Save as template"))
            box.setText(t("Keep this route's dates in the template?"))
            box.setInformativeText(t("Dates change every year, so they can also be kept only as hints, such as Last cycle: Mar 14."))
            keep = box.addButton(t("Keep the dates"), QMessageBox.AcceptRole)
            hints = box.addButton(t("Only as hints"), QMessageBox.AcceptRole)
            box.addButton(t("Cancel"), QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() not in (keep, hints):
                return None
            keep_dates = box.clickedButton() is keep
        tpl = logic.route_as_template(route, keep_dates, last_cycle_hint)
        tpl["name"] = route_name(route)
        tpl["year"] = t(tpl["year"]) if tpl.get("year") else ""
        template_id = logic.save_template(self.host.core, tpl, self.taken_names())
        self.template_saved()
        return template_id

    # Templates ------------------------------------------------------

    def taken_names(self):
        """Names a new template must not repeat: the built-ins as they read in this language."""
        return {t(tpl["name"]) for tpl in logic.templates(self.host.core) if tpl["builtin"]}

    def template_saved(self, where=None):
        where = where or self
        fun.stamp(where, t("Template saved"), color=theme.FUN_RED, size=20)
        self.host.show_status(t("Template saved"), 4)
        if self.manager is not None:
            self.manager.fill()
        self.after_change()

    def open_templates(self):
        self.manager = TemplateManager(self)
        try:
            self.manager.exec()
        finally:
            self.manager = None
        self.after_change()

    def use_template(self, tpl, dialog=None):
        if dialog is not None:
            dialog.accept()
        return self.add_route(tpl)

    def new_template(self):
        blank = {"id": "", "builtin": "", "preset": "blank", "name": t("New template"), "color": logic.COLORS[0],
                 "year": "", "note": "", "made": "", "stations": [], "overridden": False}
        return self.edit_template(blank, self.manager)

    def edit_template(self, tpl, parent=None):
        dialog = TemplateDialog(parent or self, tpl, self.on)
        if dialog.exec() != QDialog.Accepted:
            return None
        if dialog.restored:
            return self.restore_template(tpl, parent, ask=False)
        result = dialog.result_template()
        template_id = logic.save_template(self.host.core, result, self.taken_names() if not result["builtin"] else ())
        self.template_saved(parent)
        return template_id

    def restore_template(self, tpl, parent=None, ask=True):
        if ask and QMessageBox.question(parent or self, t("Restore default"),
                                        t("Put {name} back as shipped? Your changes to it are lost.", name=t(tpl["name"]))) != QMessageBox.Yes:
            return None
        logic.restore_default(self.host.core, tpl["builtin"])
        if self.manager is not None:
            self.manager.fill()
        self.after_change()
        return tpl["id"]

    def toggle_hidden(self, tpl, parent=None):
        logic.set_hidden(self.host.core, tpl["builtin"], not tpl["hidden"])
        if self.manager is not None:
            self.manager.fill()
        self.after_change()

    def delete_template(self, tpl, parent=None):
        if QMessageBox.question(parent or self, t("Delete template"),
                                t("Delete the template {name}? Routes made from it stay.", name=t(tpl["name"]))) != QMessageBox.Yes:
            return
        logic.delete_template(self.host.core, tpl["id"])
        if self.manager is not None:
            self.manager.fill()
        self.after_change()

    def export_template(self, tpl, folder=None):
        folder = folder or QFileDialog.getExistingDirectory(self.manager or self, t("Choose a folder for the template"))
        if not folder:
            return None
        try:
            path = logic.export_template(tpl, folder, t)
        except OSError:
            self.host.show_status(t("Could not save the template."), 6)
            return None
        self.host.show_status(t("Saved {name}", name=path.name), 6)
        return path

    def choose_import(self):
        path, _ = QFileDialog.getOpenFileName(self.manager or self, t("Import a route template"), "", t("Route templates (*.json)"))
        if path:
            self.import_file(path)

    def import_file(self, path):
        """Adds a template from a .json file. A bad file is explained and changes nothing. Returns the new id or None."""
        try:
            raw = Path(path).read_bytes()[:logic.FILE_CAP + 1]
            template_id = logic.import_template(self.host.core, raw, self.taken_names())
        except logic.TemplateError as error:
            QMessageBox.warning(self.manager or self, t("Import a route template"),
                                t("{file} was not imported.", file=Path(path).name) + "\n" + t(str(error)))
            return None
        except OSError:
            QMessageBox.warning(self.manager or self, t("Import a route template"), t("{file} could not be read.", file=Path(path).name))
            return None
        tpl = logic.template(self.host.core, template_id)
        self.template_saved(self.manager)
        self.host.show_status(t("Imported the template {name}", name=tpl["name"]), 5)
        return template_id

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(url.toLocalFile().lower().endswith(".json") for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.toLocalFile().lower().endswith(".json"):
                self.import_file(url.toLocalFile())
        event.acceptProposedAction()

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
        if station.get("draft"):
            menu.addAction(t("Confirm this date")).triggered.connect(lambda: self.confirm(station))
        index = next(i for i, s in enumerate(route["stations"]) if s["id"] == station["id"])
        left = menu.addAction(t("Move left"))
        left.setEnabled(logic.can_move_station(route["stations"], index, -1))
        left.triggered.connect(lambda: self.move_station(station, -1))
        right = menu.addAction(t("Move right"))
        right.setEnabled(logic.can_move_station(route["stations"], index, 1))
        right.triggered.connect(lambda: self.move_station(station, 1))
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
            fun.stamp(self.map, t("Arrived"), at=at, color=theme.FUN_RED, size=18)
            if all(s["done"] or s["state"] in logic.PASSED for r in self.routes if r["id"] == route["id"] for s in r["stations"]):
                fun.confetti(self.map, at=at)
                self.host.roo_say(t("Ashore! The whole {route} line is done.", route=route_name(route)), "happy", 5)

    def station_point(self, station):
        for rect, kind, _, hit in self.map.hits:
            if kind == "station" and hit["id"] == station["id"]:
                return rect.center()
        return None

    def edit_station(self, route, station):
        dialog = StationDialog(self, item_of(station) if station else None, self.on, deletable=station is not None)
        if dialog.exec() != QDialog.Accepted:
            return
        if dialog.deleted:
            self.delete_station(station)
            return
        self.save_station(route, station, dialog.values())

    def save_station(self, route, station, values):
        if station is None:
            logic.add_station(self.host.core, route["id"], values["name"] or t("New station"), values["kind"], values["start"],
                              values["end"], values["time"], values["end_time"], values["fuzzy"], values["note"], hint=values["hint"])
        else:
            logic.update_station(self.host.core, station["id"], name=values["name"], kind=values["kind"], date_start=values["start"],
                                 date_end=values["end"], time=values["time"], end_time=values["end_time"], fuzzy=values["fuzzy"],
                                 note=values["note"], hint=values["hint"], draft=0)
        self.after_change()

    def confirm(self, station):
        logic.update_station(self.host.core, station["id"], draft=0)
        self.after_change()

    def move_station(self, station, step):
        if logic.move_station(self.host.core, station["id"], step):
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
            fun.float_text(self.map, t("On the map"), at=point + QPointF(0, -40), color=theme.ACCENT, size=15)
            self.map.selected = station_id
        self.host.show_status(t("Added {date} to the map", date=offer["written"]), 4)

    def dismiss_offer(self, offer):
        logic.dismiss(self.host.core, offer["file_id"], offer["signature"])
        self.offers = [o for o in self.offers if o is not offer]
        self.show_offers()

    # Export ---------------------------------------------------------

    def more_menu(self):
        """What the "..." button holds: the template shelf, importing one, and every way to export."""
        menu = QMenu(self)
        menu.addAction(t("Templates...")).triggered.connect(self.open_templates)
        menu.addAction(t("Import a template\u2026")).triggered.connect(self.choose_import)
        menu.addSeparator()
        self._export_actions(menu)
        return menu

    def show_more_menu(self):
        self.more_menu().exec(self.more_button.mapToGlobal(self.more_button.rect().bottomLeft()))

    def export_menu(self):
        menu = QMenu(self)
        self._export_actions(menu)
        return menu

    def _export_actions(self, menu):
        menu.addAction(t("Save as picture...")).triggered.connect(self.export_png)
        menu.addSeparator()
        menu.addAction(t("Add to a calendar (.ics)...")).triggered.connect(lambda: self.export_ics())
        hint = menu.addAction(t("Outlook, Google, Apple Calendar, Feishu, DingTalk"))
        hint.setEnabled(False)
        menu.addSeparator()
        menu.addAction(t("Copy as Markdown")).triggered.connect(self.copy_markdown)
        menu.addAction(t("Save as Markdown...")).triggered.connect(lambda: self.export_markdown())
        hint = menu.addAction(t("Notion, Obsidian, Feishu Docs, Yuque"))
        hint.setEnabled(False)

    def export_ics(self, route_list=None, folder=None):
        """Writes the routes (or one) as a calendar file. Returns (path, events, skipped) or None."""
        route_list = route_list or self.routes
        folder = folder or QFileDialog.getExistingDirectory(self, t("Choose a folder for the calendar file"))
        if not folder:
            return None
        base = route_name(route_list[0]) if len(route_list) == 1 and route_list is not self.routes else t("Exam routes map")
        try:
            path, count, skipped = logic.export_ics(route_list, folder, f"{base} {self.on.isoformat()}", t, t("Exam routes map"))
        except OSError:
            self.host.show_status(t("Could not save the calendar file."), 6)
            return None
        message = t("Saved {name} with {count} events.", name=path.name, count=count)
        if skipped:
            message += " " + t("{count} stations without an exact date were left out.", count=skipped)
        self.host.show_status(message, 8)
        fun.float_text(self.more_button, t("Calendar ready"), color=theme.ACCENT, size=15)
        return path, count, skipped

    def markdown(self):
        return logic.to_markdown(logic.routes(self.host.core), self.on, t, t("Exam routes map"))

    def copy_markdown(self):
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(self.markdown())
        self.host.show_status(t("Copied the route map as Markdown. Paste it into Notion, Obsidian, Feishu or Yuque."), 6)
        fun.float_text(self.more_button, t("Copied"), color=theme.ACCENT, size=15)

    def export_markdown(self, folder=None):
        folder = folder or QFileDialog.getExistingDirectory(self, t("Choose a folder for the Markdown file"))
        if not folder:
            return None
        try:
            path = logic.export_markdown(logic.routes(self.host.core), folder, f"{t('Exam routes map')} {self.on.isoformat()}",
                                         self.on, t, t("Exam routes map"))
        except OSError:
            self.host.show_status(t("Could not save the Markdown file."), 6)
            return None
        self.host.show_status(t("Saved {name}", name=path.name), 6)
        fun.float_text(self.more_button, t("Saved"), color=theme.ACCENT, size=15)
        return path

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
