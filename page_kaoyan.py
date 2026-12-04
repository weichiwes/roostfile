"""Kaoyan sprint: the season in five stages, and only what the current one needs.

A bar on top shows the stages a student goes through: the sprint, the exam days,
waiting for scores, the retest and transfers, and the offer. The page stops at the
one that matches the date and shows only its sections; the others can be looked at
with a click. The top card counts down with flip digits; on exam days it shows the
session under way or next, live.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, QEasingCurve, QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

import fun
import study_kaoyan as logic
import theme
from i18n import app_name, t
from study_kit import StudyPage

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
SECTIONS = (("todo", "Before the exam"), ("timetable", "Timetable"), ("bring", "What to bring"), ("shelf", "Revision shelf"),
            ("scores", "Scores"), ("after", "Retest and transfer"), ("landing", "Ashore"))
CARD_W, CARD_H = 900, 1600  # The share card, tall like a phone screen.


def month_day(day):
    return t("{month}/{day}", month=day.month, day=day.day)


def long_date(day):
    return t("{month}/{day}/{year}", year=day.year, month=day.month, day=day.day)


def hms(seconds):
    """Hours and minutes, rounded up: a clock that does not tick seconds at someone in an exam."""
    minutes = -(-max(0, int(seconds)) // 60)
    return f"{minutes // 60:d}:{minutes % 60:02d}"


def _label(text="", name=""):
    result = QLabel(text)
    result.setTextFormat(Qt.PlainText)
    if name:
        result.setObjectName(name)
    return result


def _button(text, callback=None, name=""):
    result = QPushButton(text)
    result.setCursor(Qt.PointingHandCursor)
    if name:
        result.setObjectName(name)
    if callback:
        result.clicked.connect(callback)
    return result


def style():
    """The page's stylesheet in the palette in use; rebuilt on every theme switch."""
    return f"""
QFrame#kyCard {{ background:{theme.CARD}; border:1px solid {theme.HAIRLINE}; border-radius:{theme.RADIUS}px; }}
QFrame#kySession {{ background:{theme.RAISED}; border:none; border-radius:{theme.RADIUS_SMALL}px; }}
QFrame#kySession[now="true"] {{ background:{theme.SELECTED}; border:1px solid {theme.ACCENT}; }}
QLabel#kyBig {{ font-size:20px; font-weight:bold; color:{theme.TEXT}; }}
QLabel#kyTitle {{ font-size:16px; font-weight:bold; color:{theme.TEXT}; }}
QLabel#kyText {{ font-size:14px; color:{theme.TEXT_2}; }}
QLabel#kyNote {{ font-size:13px; color:{theme.TEXT_3}; }}
QLabel#kySignal {{ font-size:13px; font-weight:bold; color:{theme.SIGNAL}; }}
QLabel#kyAccent {{ font-size:13px; color:{theme.ACCENT}; }}
QLabel#kyWarn {{ font-size:13px; color:{theme.WARNING}; }}
QLabel#kyTime {{ font-size:13px; color:{theme.ACCENT}; }}
QPushButton#kyTab {{ background:transparent; border:1px solid transparent; border-radius:{theme.RADIUS_SMALL}px; padding:7px 14px; color:{theme.TEXT_2}; }}
QPushButton#kyTab:hover {{ background:{theme.RAISED}; color:{theme.TEXT}; }}
QPushButton#kyTab:checked {{ background:{theme.CARD}; border-color:{theme.HAIRLINE}; color:{theme.TEXT}; font-weight:bold; }}
QPushButton#kyTab:pressed {{ background:{theme.PRESSED}; padding-top:7px; padding-bottom:5px; }}
QPushButton#kySoft {{ background:{theme.CARD}; border:1px solid {theme.HAIRLINE}; border-radius:{theme.RADIUS_SMALL}px; padding:7px 14px; color:{theme.TEXT}; }}
QPushButton#kySoft:hover {{ background:{theme.CARD_HOVER}; border-color:{theme.HAIRLINE_STRONG}; }}
QPushButton#kySoft:pressed {{ background:{theme.PRESSED}; padding-top:7px; padding-bottom:5px; }}
QPushButton#kySoft:disabled {{ color:{theme.TEXT_3}; }}
QPushButton#quiet:pressed, QPushButton#primary:pressed {{ padding-top:8px; padding-bottom:6px; }}
QListWidget#kyShelf {{ background:transparent; border:none; outline:none; }}
QListWidget#kyShelf::item {{ padding:6px 6px; border-radius:6px; color:{theme.TEXT}; }}
QListWidget#kyShelf::item:hover {{ background:{theme.CARD_HOVER}; }}
QListWidget#kyShelf::item:selected {{ background:{theme.SELECTED}; color:{theme.TEXT}; }}
QSpinBox, QDateEdit {{ background:{theme.RAISED}; border:1px solid {theme.HAIRLINE}; border-radius:6px; padding:4px 6px; color:{theme.TEXT}; }}
QFrame#kyTodo {{ background:{theme.CARD}; border:none; border-radius:{theme.RADIUS_SMALL}px; }}
QFrame#kyTodo[state="late"] {{ border:1px solid {theme.WARNING}; }}
QFrame#kyTodo[state="done"] {{ background:transparent; }}
QFrame#kyTodo[first="true"] {{ background:{theme.SIGNAL_SOFT}; border:none; }}
QPushButton#kyQuiet {{ background:transparent; border:1px solid transparent; border-radius:{theme.RADIUS_SMALL}px; padding:6px 10px; color:{theme.TEXT_2}; text-align:right; }}
QPushButton#kyQuiet:hover {{ background:{theme.RAISED}; color:{theme.TEXT}; }}
QPushButton#kyQuiet:pressed {{ background:{theme.PRESSED}; }}
QPushButton#kyDo {{ background:{theme.SIGNAL_SOLID}; color:{theme.ON_SIGNAL}; border:1px solid transparent; border-radius:{theme.RADIUS_SMALL}px; padding:6px 14px; font-weight:bold; }}
QPushButton#kyDo:hover {{ background:{theme.SIGNAL}; }}
QLabel#kyCount {{ background:{theme.RAISED}; color:{theme.TEXT_2}; border-radius:11px; padding:2px 10px; font-size:12px; font-weight:bold; }}
QLabel#kyCountAll {{ background:{theme.SELECTED}; color:{theme.ACCENT}; border-radius:11px; padding:2px 10px; font-size:12px; font-weight:bold; }}
QFrame#kyPeek {{ background:{theme.RAISED}; border:none; border-radius:{theme.RADIUS_SMALL}px; }}
QLabel#kyDone {{ font-size:14px; color:{theme.TEXT_3}; text-decoration:line-through; }}
QComboBox#kyPick {{ background:{theme.RAISED}; border:1px solid {theme.HAIRLINE}; border-radius:6px; padding:4px 8px; color:{theme.TEXT}; min-width:120px; }}
"""


def _card():
    frame = QFrame()
    frame.setObjectName("kyCard")
    return frame


# ---------------------------------------------------------------- the stage bar

class StageBar(QWidget):
    """Five stops in a row: done ones ticked in moss, the current one in orange with "now", the one being looked at underlined."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.current = "sprint"
        self.viewing = "sprint"
        self.hints = {}
        self.hover = -1
        self.travel = None  # (index it leaves, 0..1) while the orange stop moves on to a new stage.
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(70)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_state(self, current, viewing, hints=None):
        self.current, self.viewing = current, viewing
        self.hints = hints or {}
        self.update()

    def keys(self):
        return [key for key, _ in logic.STAGES]

    def advance(self, from_key):
        """The orange stop slides along the road from the stage left behind to the new one, once."""
        keys = self.keys()
        if from_key not in keys or keys.index(from_key) >= keys.index(self.current) or fun.reduced():
            return False
        start = keys.index(from_key)

        def step(x):
            self.travel = (start, x)
            self.update()

        def done():
            self.travel = None
            self.update()

        self.travel = (start, 0.0)
        fun.tween(self, theme.MOTION_SLOW * 2, step, done, QEasingCurve.OutCubic)  # Two stops' worth: it is a journey.
        return True

    def centers(self):
        count = len(logic.STAGES)
        step = self.width() / count
        return [step * (index + .5) for index in range(count)]

    def index_at(self, x):
        step = self.width() / len(logic.STAGES)
        return max(0, min(len(logic.STAGES) - 1, int(x // step)))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        keys = self.keys()
        now = keys.index(self.current)
        xs = self.centers()
        step = self.width() / len(xs)
        y = 16
        # While moving on, the dot is somewhere between the stop it left and the new one.
        dot = xs[now] if self.travel is None else xs[self.travel[0]] + (xs[now] - xs[self.travel[0]]) * self.travel[1]
        for index in range(len(xs) - 1):  # The road between the stops: walked in moss.
            left, right = xs[index] + 11, xs[index + 1] - 11
            p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 2))
            p.drawLine(QPointF(left, y), QPointF(right, y))
            walked = min(right, dot) if index < now else left
            if walked > left:
                p.setPen(QPen(QColor(theme.ACCENT), 2))
                p.drawLine(QPointF(left, y), QPointF(walked, y))
        for index, (key, title) in enumerate(logic.STAGES):
            x = xs[index]
            if self.travel is not None and index <= now and x > dot + 1:
                # Not reached yet on the way: still an open stop.
                p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 2))
                p.setBrush(QColor(theme.CARD))
                p.drawEllipse(QPointF(x, y), 8, 8)
            elif index < now:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.ACCENT))
                p.drawEllipse(QPointF(x, y), 8, 8)
                p.setPen(QPen(QColor(theme.ON_ACCENT), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPolyline([QPointF(x - 3.6, y), QPointF(x - 1, y + 2.6), QPointF(x + 3.8, y - 2.8)])
            elif index == now:
                self.draw_now(p, dot, y)
            else:
                p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 2))
                p.setBrush(QColor(theme.CARD))
                p.drawEllipse(QPointF(x, y), 8, 8)
            label = fun.font(theme.FONT_BODY, bold=key in (self.current, self.viewing))
            p.setFont(label)
            p.setPen(QColor(theme.TEXT if key in (self.viewing, self.current) or index == self.hover else theme.TEXT_2))
            p.drawText(QRectF(x - step / 2, y + 16, step, 20), Qt.AlignHCenter | Qt.AlignTop, t(title))
            hint = self.hints.get(key, "")
            if hint:
                p.setFont(fun.font(theme.FONT_CAPTION, bold=index == now))
                p.setPen(QColor(theme.SIGNAL if index == now else theme.TEXT_3))
                p.drawText(QRectF(x - step / 2, y + 37, step, 16), Qt.AlignHCenter | Qt.AlignTop,
                           QFontMetrics(p.font()).elidedText(hint, Qt.ElideRight, int(step) - 8))
            if key == self.viewing and key != self.current:
                width = QFontMetrics(label).horizontalAdvance(t(title))
                p.setPen(QPen(QColor(theme.ACCENT), 2, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(x - width / 2, y + 36), QPointF(x + width / 2, y + 36))
        p.end()

    def draw_now(self, p, x, y):
        halo = QColor(theme.SIGNAL_SOLID)
        halo.setAlphaF(.22)
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(x, y), 14, 14)
        p.setBrush(QColor(theme.SIGNAL_SOLID))
        p.drawEllipse(QPointF(x, y), 9, 9)
        p.setBrush(QColor(theme.ON_SIGNAL))
        p.drawEllipse(QPointF(x, y), 3.5, 3.5)

    def mouseMoveEvent(self, event):
        index = self.index_at(event.position().x())
        if index != self.hover:
            self.hover = index
            self.update()

    def leaveEvent(self, event):
        self.hover = -1
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.page.view_stage(self.keys()[self.index_at(event.position().x())])


# ---------------------------------------------------------------- the big number

class BigNumber(QWidget):
    """The days to go as one large figure with its unit beside it. On opening, the figure rises into place.

    Not a split-flap any more: the redesign keeps one flat, calm number (no seconds ticking, no red).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text, self.old = "", ""
        self.progress = 1.0
        self.unit = ""
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._fit()

    def size_for(self):
        return theme.FONT_DISPLAY if len(self.text) <= 3 else 56

    def number_font(self):
        return fun.figures(self.size_for())  # Figures of one width, so a new day does not shift the line.

    def set_text(self, text, unit="", flip=False):
        text = str(text)
        if flip and text != self.text and not fun.reduced():
            self.old, self.text, self.progress = self.text, text, 0.0

            def step(x):
                self.progress = x
                self.update()

            fun.tween(self, theme.MOTION_SLOW, step, curve=QEasingCurve.OutCubic)
        else:
            self.text, self.progress = text, 1.0
        self.unit = unit
        self._fit()
        self.update()

    def _fit(self):
        if self.text == "✓":
            self.setFixedSize(96, 96)
            return
        number = QFontMetrics(self.number_font()).horizontalAdvance(self.text or "0")
        unit = QFontMetrics(fun.font(theme.FONT_TITLE, bold=True)).horizontalAdvance(self.unit) + 10 if self.unit else 0
        self.setFixedSize(max(96, number + unit + 4), max(96, int(self.size_for() * 1.12)))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        if self.text == "✓":  # Ashore: a big tick on a soft accent card.
            path = QPainterPath()
            path.addRoundedRect(QRectF(4, 4, 88, 88), 16, 16)
            p.fillPath(path, QColor(theme.SELECTED))
            p.setPen(QPen(QColor(theme.ACCENT), 8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            tick = QPainterPath(QPointF(26, 50))
            tick.lineTo(42, 66)
            tick.lineTo(70, 32)
            p.drawPath(tick)
            return
        big = self.number_font()
        metrics = QFontMetrics(big)
        baseline = self.height() - metrics.descent() - 4
        rise = (1 - self.progress) * 18
        p.setFont(big)
        if self.progress < 1 and self.old:
            color = QColor(theme.TEXT)
            color.setAlphaF(max(0.0, 1 - self.progress * 2))
            p.setPen(color)
            p.drawText(QPointF(0, baseline - self.progress * 18), self.old)
        color = QColor(theme.TEXT)
        color.setAlphaF(min(1.0, .15 + self.progress))
        p.setPen(color)
        p.drawText(QPointF(0, baseline + rise), self.text)
        if self.unit:
            p.setFont(fun.font(theme.FONT_TITLE, bold=True))
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(QPointF(metrics.horizontalAdvance(self.text) + 10, baseline), self.unit)


FlipCounter = BigNumber  # The old name, for anything that still says it.


REGISTRATION = (10, 10)  # Online registration opens around 10 October; the line starts there.


class SubjectEdit(QLineEdit):
    """A subject box's text. Typed into as usual; when it does not fit and is not being edited,
    it keeps the start, where the subject code is, and ends in an ellipsis. The full name is the tooltip."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.textChanged.connect(self.setToolTip)

    def overflowing(self):
        return self.fontMetrics().horizontalAdvance(self.text()) > self.text_room().width()

    def text_room(self):
        margins = self.textMargins()
        return self.contentsRect().adjusted(margins.left() + 2, margins.top(), -margins.right() - 2, -margins.bottom())

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.setCursorPosition(0)

    def paintEvent(self, event):
        if self.hasFocus() or not self.overflowing():
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(QColor(theme.TEXT))
        room = self.text_room()
        p.drawText(room, Qt.AlignLeft | Qt.AlignVCenter, self.fontMetrics().elidedText(self.text(), Qt.ElideRight, room.width()))
        p.end()


class PickerGrid(QObject):
    """Lays the four subject boxes in one row when each fits its longest name, otherwise two by two."""

    def __init__(self, card, grid, notes, combos, rest):
        super().__init__(card)
        self.card, self.grid, self.notes, self.combos, self.rest = card, grid, notes, combos, rest
        self.columns = 0
        card.installEventFilter(self)
        self.lay(4)

    def needed(self):
        """The width one row of four takes: the columns share the width evenly, so each must hold the longest name of all,
        whether listed or typed in."""
        margins = self.grid.contentsMargins()
        widest = max(combo.fontMetrics().horizontalAdvance(text) for combo in self.combos
                     for text in [combo.currentText(), *(combo.itemText(i) for i in range(combo.count()))])
        return 4 * (widest + 48) + 3 * self.grid.horizontalSpacing() + margins.left() + margins.right()

    def refit(self):
        self.lay(4 if self.card.width() >= self.needed() else 2)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize:
            self.refit()
        return False

    def lay(self, columns):
        if columns == self.columns:
            return
        self.columns = columns
        for widget in [*self.notes, *self.combos] + [w for w, _ in self.rest]:
            self.grid.removeWidget(widget)
        for index, (note, combo) in enumerate(zip(self.notes, self.combos)):
            row, column = divmod(index, columns)
            self.grid.addWidget(note, row * 2, column * (4 // columns), 1, 4 // columns)
            self.grid.addWidget(combo, row * 2 + 1, column * (4 // columns), 1, 4 // columns)
        last = 2 * ((len(self.combos) + columns - 1) // columns)
        for widget, (column, span) in self.rest:
            self.grid.addWidget(widget, last, column, 1, span)
        for column in range(4):
            self.grid.setColumnStretch(column, 1)


class MarkLine(QWidget):
    """A thin line under the big number that answers "where am I": from registration to the exam, or a score among the lines.

    set_span: the walked part runs moss to orange and ends in an orange dot, with a word at each end.
    set_marks: a score as a dot on a scale, with the lines it is measured against as ticks named underneath.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.share = 0.0
        self.ends = ("", "")
        self.marks = []
        self.setFixedHeight(38)
        self.setMinimumWidth(160)
        self.setMaximumWidth(460)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_span(self, share, start, end):
        self.share = max(0.0, min(1.0, share))
        self.ends, self.marks = (start, end), []
        self.update()

    def set_marks(self, share, marks):
        """marks: [(share 0..1, words)], drawn as ticks; share is where the score sits."""
        self.share = max(0.0, min(1.0, share))
        self.ends, self.marks = ("", ""), [(max(0.0, min(1.0, at)), words) for at, words in marks]
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        left, right, y = 6.0, self.width() - 6.0, 10.0
        span = right - left
        track = QPainterPath()
        track.addRoundedRect(QRectF(left, y - 3, span, 6), 3, 3)
        p.fillPath(track, QColor(theme.RAISED))
        reach = left + span * self.share
        walked = QPainterPath()
        walked.addRoundedRect(QRectF(left, y - 3, max(6.0, reach - left), 6), 3, 3)
        from PySide6.QtGui import QLinearGradient
        paint = QLinearGradient(left, 0, max(left + 1, reach), 0)
        paint.setColorAt(0, QColor(theme.ACCENT))
        paint.setColorAt(1, QColor(theme.SIGNAL_SOLID) if not self.marks else QColor(theme.ACCENT))
        p.fillPath(walked, paint)
        p.setFont(fun.font(theme.FONT_CAPTION))
        metrics = p.fontMetrics()
        baseline = y + 12 + metrics.ascent()
        p.setPen(QColor(theme.TEXT_3))
        if self.ends[0]:
            p.drawText(QPointF(left, baseline), self.ends[0])
        if self.ends[1]:
            p.drawText(QPointF(right - metrics.horizontalAdvance(self.ends[1]), baseline), self.ends[1])
        placed = []
        for at, words in self.marks:
            x = left + span * at
            p.setPen(QPen(QColor(theme.TEXT_2), 1.5))
            p.drawLine(QPointF(x, y - 7), QPointF(x, y + 7))
            width = metrics.horizontalAdvance(words)
            start = max(0.0, min(self.width() - width, x - width / 2))
            row = 0 if all(start > end + 6 or start + width + 6 < begin for begin, end, line in placed if line == 0) else 1
            placed.append((start, start + width, row))
            p.setPen(QColor(theme.TEXT_3))
            p.drawText(QPointF(start, baseline + row * (metrics.height() - 2)), words)
        p.setPen(Qt.NoPen)
        halo = QColor(theme.SIGNAL_SOFT)
        p.setBrush(halo)
        p.drawEllipse(QPointF(reach, y), 8, 8)
        p.setBrush(QColor(theme.SIGNAL_SOLID))
        p.drawEllipse(QPointF(reach, y), 4.5, 4.5)


# ---------------------------------------------------------------- the bag

class BringList(QWidget):
    """Things to bring, as rows to tick. Ticking one stamps it packed."""

    ROW = 40

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.rows = []
        self.hover = -1
        self.pressed = -1
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def set_rows(self, rows):
        self.rows = rows
        self.setMinimumHeight(len(rows) * self.ROW + 4)
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        return QSize(420, len(self.rows) * self.ROW + 4)

    def row_at(self, y):
        index = int(y // self.ROW)
        return index if 0 <= index < len(self.rows) else -1

    def row_rect(self, index):
        return QRectF(0, index * self.ROW + 2, self.width(), self.ROW - 4)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for index, row in enumerate(self.rows):
            rect = self.row_rect(index)
            if index == self.pressed:
                p.fillRect(rect, QColor(theme.PRESSED))
            elif index == self.hover:
                path = QPainterPath()
                path.addRoundedRect(rect, 8, 8)
                p.fillPath(path, QColor(theme.CARD_HOVER))
            box = QRectF(rect.left() + 10, rect.center().y() - 9, 18, 18)
            if row["checked"]:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.ACCENT))
                p.drawRoundedRect(box, 5, 5)
                p.setPen(QPen(QColor(theme.ON_ACCENT), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                tick = QPainterPath(QPointF(box.left() + 4, box.center().y()))
                tick.lineTo(box.left() + 8, box.bottom() - 5)
                tick.lineTo(box.right() - 4, box.top() + 5)
                p.setBrush(Qt.NoBrush)
                p.drawPath(tick)
            else:
                p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1.6))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(box, 5, 5)
            p.setFont(fun.font(14))
            p.setPen(QColor(theme.TEXT_3 if row["checked"] else theme.TEXT))
            text = t(row["label"])
            p.drawText(QRectF(box.right() + 12, rect.top(), rect.width() - 60, rect.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(p.font()).elidedText(text, Qt.ElideRight, int(rect.width() - 70)))

    def mouseMoveEvent(self, event):
        index = self.row_at(event.position().y())
        if index != self.hover:
            self.hover = index
            self.update()

    def leaveEvent(self, event):
        self.hover = -1
        self.update()

    def mousePressEvent(self, event):
        index = self.row_at(event.position().y())
        if index < 0:
            return
        if event.button() == Qt.RightButton:
            self.page.item_menu(self.rows[index], event.globalPosition().toPoint())
            return
        self.pressed = index
        self.update()

    def mouseReleaseEvent(self, event):
        index, self.pressed = self.pressed, -1
        self.update()
        if index >= 0 and event.button() == Qt.LeftButton and index == self.row_at(event.position().y()):
            self.page.toggle_item(self.rows[index], self.row_rect(index).center())

    def mouseDoubleClickEvent(self, event):
        index = self.row_at(event.position().y())
        if index >= 0:
            self.page.rename_item(self.rows[index])


# ---------------------------------------------------------------- the shelf

class ShelfList(QListWidget):
    """Files on one subject's shelf. Click shows a file, double-click opens it, drag takes a copy out."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setObjectName("kyShelf")
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWordWrap(True)  # Columns are narrow: long names and the empty hint wrap instead of losing their end.
        self.itemClicked.connect(lambda item: page.host.select_file(item.data(Qt.UserRole)))
        self.itemDoubleClicked.connect(lambda item: page.host.open_file(item.data(Qt.UserRole)))

    def startDrag(self, actions):
        item = self.currentItem()
        if item is not None and hasattr(self.page.host, "drag_file"):
            self.page.host.drag_file(item.data(Qt.UserRole))


# ---------------------------------------------------------------- the share card

# The card is painted on a phone-sized canvas of CARD_W / SHARE_SCALE logical pixels, so the
# app's type scale (12/13/14/16/20/28/88) and 8px grid apply as they are.
SHARE_SCALE = 2
SHARE_MARGIN = 32
# Its own colours, never the app's: a shared card looks the same whoever saved it. Warm cream
# paper with an orange accent by default; "dark" is the same card at night, for those who choose it.
SHARE_PALETTES = {
    "light": {"BG": "#F6EEDF", "CARD": "#FFFAF1", "TEXT": "#2B2118", "TEXT_2": "#6E5E4B", "TEXT_3": "#94836E",
              "HAIRLINE": "#E6D8C0", "ORANGE": "#E0662A", "ORANGE_INK": "#B4501C", "MOSS": "#2F6B46", "ON_DOT": "#FFFFFF"},
    "dark": {"BG": "#1E1912", "CARD": "#29221A", "TEXT": "#F6EEDF", "TEXT_2": "#CDBFA9", "TEXT_3": "#9C8D78",
             "HAIRLINE": "#3A3126", "ORANGE": "#F08A4B", "ORANGE_INK": "#F4A270", "MOSS": "#A8D5B5", "ON_DOT": "#1E1912"},
}
SHARE_CONFETTI = ("#E5675E", "#E9C46A", "#8EC5E8", "#F2A7C3", "#B9A3F0")  # Bright on either paper.


def share_font(size, bold=False):
    """The card's type: the app's font, figures of one width so dates and numbers sit evenly."""
    return fun.figures(size, bold)


def paint_share_stages(p, rect, colors):
    """The five stops of the season, every one ticked, the last one the orange "now"."""
    p.save()
    stops = logic.STAGES
    slot = rect.width() / len(stops)
    dot_y = rect.top() + 24
    p.setPen(QPen(QColor(colors["MOSS"]), 2, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(rect.left() + slot / 2, dot_y), QPointF(rect.right() - slot / 2, dot_y))
    for index, (_, title) in enumerate(stops):
        center = QPointF(rect.left() + slot * (index + .5), dot_y)
        last = index == len(stops) - 1
        p.setPen(Qt.NoPen)
        if last:
            halo = QColor(colors["ORANGE"])
            halo.setAlphaF(.22)
            p.setBrush(halo)
            p.drawEllipse(center, 13, 13)
        p.setBrush(QColor(colors["ORANGE"] if last else colors["MOSS"]))
        p.drawEllipse(center, 8, 8)
        tick = QPainterPath()
        tick.moveTo(center + QPointF(-3.5, 0))
        tick.lineTo(center + QPointF(-1, 2.5))
        tick.lineTo(center + QPointF(3.5, -2.5))
        p.setPen(QPen(QColor(colors["ON_DOT"]), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(tick)
        p.setFont(share_font(12, bold=last))
        p.setPen(QColor(colors["ORANGE_INK"] if last else colors["TEXT_2"]))
        label = QRectF(center.x() - slot / 2, dot_y + 16, slot, 16)
        p.drawText(label, Qt.AlignHCenter | Qt.AlignTop, p.fontMetrics().elidedText(t(title), Qt.ElideRight, int(slot - 4)))
    p.restore()


def render_share_card(portrait, day, school="", major="", line="", palette_name="light"):
    """The ashore card: Roo with her hat, the big word, the school and major if shown, the date,
    the five stops all ticked, and an optional line the person typed. Nothing else, never a file."""
    colors = SHARE_PALETTES.get(palette_name, SHARE_PALETTES["light"])
    width, height, margin = CARD_W / SHARE_SCALE, CARD_H / SHARE_SCALE, SHARE_MARGIN
    image = QImage(CARD_W, CARD_H, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor(colors["BG"]))
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.scale(SHARE_SCALE, SHARE_SCALE)
    # A low orange sun behind Roo, and confetti at the edges, fixed so the card is the same every time.
    sun = QColor(colors["ORANGE"])
    sun.setAlphaF(.13)
    p.setPen(Qt.NoPen)
    p.setBrush(sun)
    p.drawEllipse(QPointF(width / 2, 200), 136, 136)
    from random import Random
    scatter = Random(7)
    for index in range(28):
        reach = scatter.uniform(0, 88)
        x = margin + reach if index % 2 == 0 else width - margin - reach
        y = 32 + scatter.uniform(0, 288)
        color = QColor(SHARE_CONFETTI[index % 5])
        color.setAlphaF(.75)
        p.save()
        p.translate(x, y)
        p.rotate(scatter.uniform(-60, 60))
        p.setBrush(color)
        p.drawRoundedRect(QRectF(-5, -2.5, 10, 5), 1.5, 1.5)
        p.restore()
    roo_bottom = 340
    if portrait is not None and not portrait.isNull():
        scaled = portrait.scaledToHeight(int(300 * SHARE_SCALE), Qt.SmoothTransformation)
        size = QSize(scaled.width() // SHARE_SCALE, scaled.height() // SHARE_SCALE)
        p.drawImage(QRectF((width - size.width()) / 2, roo_bottom - size.height(), size.width(), size.height()), scaled)
    else:  # Without Roo's picture, a mortarboard stands in.
        p.setBrush(QColor(colors["TEXT"]))
        cap = QPainterPath()
        cx, cy = width / 2, 200
        cap.moveTo(cx - 96, cy)
        cap.lineTo(cx, cy - 44)
        cap.lineTo(cx + 96, cy)
        cap.lineTo(cx, cy + 44)
        cap.closeSubpath()
        p.drawPath(cap)
        p.drawRoundedRect(QRectF(cx - 56, cy + 16, 112, 56), 16, 16)
        p.setPen(QPen(QColor(colors["ORANGE"]), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(cx + 76, cy + 4), QPointF(cx + 76, cy + 76))
    # The words, as one block centred between Roo and the stops.
    text_w = width - margin * 2
    word = QFontMetrics(share_font(88, True))
    school_m, major_m, date_m, line_m = (QFontMetrics(share_font(size, bold)) for size, bold in ((20, True), (16, False), (14, False), (16, False)))
    flags = Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap
    quote = t("“{words}”", words=line) if line else ""
    quote_h = line_m.boundingRect(0, 0, int(text_w), 1000, flags, quote).height() if quote else 0
    block = (word.height() + (8 + school_m.height() if school else 0) + (4 + major_m.height() if major else 0)
             + 16 + date_m.height() + 12 + (16 + quote_h if quote else 0))
    stops_top = height - 152
    y = roo_bottom + max(0, (stops_top - roo_bottom - block) / 2)
    p.setFont(share_font(88, True))
    p.setPen(QColor(colors["ORANGE"]))
    p.drawText(QRectF(0, y, width, word.height()), Qt.AlignCenter, t("Ashore"))
    fun.draw_stamp(p, QPointF(width - margin - 36, y + word.height() * .66), t("Ashore"), QColor(colors["ORANGE_INK"]), 13, -14, .9)
    y += word.height()
    if school:
        p.setFont(share_font(20, True))
        p.setPen(QColor(colors["TEXT"]))
        p.drawText(QRectF(margin, y + 8, text_w, school_m.height()), Qt.AlignCenter, school_m.elidedText(school, Qt.ElideRight, int(text_w)))
        y += 8 + school_m.height()
    if major:
        p.setFont(share_font(16))
        p.setPen(QColor(colors["TEXT_2"]))
        p.drawText(QRectF(margin, y + 4, text_w, major_m.height()), Qt.AlignCenter, major_m.elidedText(major, Qt.ElideRight, int(text_w)))
        y += 4 + major_m.height()
    when = long_date(day)
    pill_w = date_m.horizontalAdvance(when) + 32
    pill = QRectF((width - pill_w) / 2, y + 16, pill_w, date_m.height() + 12)
    p.setPen(QPen(QColor(colors["HAIRLINE"]), 1))
    p.setBrush(QColor(colors["CARD"]))
    p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
    p.setFont(share_font(14))
    p.setPen(QColor(colors["TEXT_2"]))
    p.drawText(pill, Qt.AlignCenter, when)
    y = pill.bottom()
    if quote:
        p.setFont(share_font(16))
        p.setPen(QColor(colors["TEXT"]))
        p.drawText(QRectF(margin, y + 16, text_w, quote_h + 2), flags, quote)
    # The five stops on a card, then the app's name as a small signature.
    strip = QRectF(margin, stops_top + 24, text_w, 64)
    p.setPen(QPen(QColor(colors["HAIRLINE"]), 1))
    p.setBrush(QColor(colors["CARD"]))
    p.drawRoundedRect(strip, theme.RADIUS, theme.RADIUS)
    paint_share_stages(p, strip.adjusted(8, 0, -8, 0), colors)
    p.setFont(share_font(13, True))
    name = app_name()
    name_w = p.fontMetrics().horizontalAdvance(name)
    left = (width - name_w - 14) / 2
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(colors["ORANGE"]))
    p.drawRoundedRect(QRectF(left, height - 40 + 5, 8, 8), 2, 2)
    p.setPen(QColor(colors["TEXT_3"]))
    p.drawText(QRectF(left + 14, height - 40, name_w + 4, 18), Qt.AlignLeft | Qt.AlignVCenter, name)
    p.end()
    return image


# ---------------------------------------------------------------- dialogs

class DatesDialog(QDialog):
    def __init__(self, parent, setup):
        super().__init__(parent)
        self.setWindowTitle(t("Exam dates"))
        self.setStyleSheet(style())
        form = QFormLayout(self)
        form.setContentsMargins(20, 18, 20, 14)
        form.setSpacing(10)
        first = logic.exam_days(setup)[0]
        self.first = QDateEdit(QDate(first.year, first.month, first.day))
        self.first.setCalendarPopup(True)
        self.first.setDisplayFormat("yyyy-MM-dd")
        form.addRow(t("First exam day"), self.first)
        self.cycle = QLineEdit(t(setup.get("cycle") or ""))
        self.cycle.setPlaceholderText(t("Such as Class of 2028"))
        form.addRow(t("Cycle"), self.cycle)
        self.has_score_day = QCheckBox(t("I know when scores come out"))
        score_day = logic._day(setup.get("score_day"))
        self.has_score_day.setChecked(bool(score_day))
        form.addRow("", self.has_score_day)
        fallback = score_day or date(first.year + 1, 2, 24)
        self.score_day = QDateEdit(QDate(fallback.year, fallback.month, fallback.day))
        self.score_day.setCalendarPopup(True)
        self.score_day.setDisplayFormat("yyyy-MM-dd")
        form.addRow(t("Scores out on"), self.score_day)
        note = _label(t("The second day follows the first. The class of 2027 sits on Dec 19 and 20, 2026."), "kyNote")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox()
        buttons.addButton(t("Save"), QDialogButtonBox.AcceptRole).setObjectName("primary")
        buttons.addButton(t("Cancel"), QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class GoalDialog(QDialog):
    """The school to aim for, pinned to the sidebar: school, major, a score and a line of one's own."""

    def __init__(self, parent, setup):
        super().__init__(parent)
        self.setWindowTitle(t("My goal"))
        self.setStyleSheet(style())
        form = QFormLayout(self)
        form.setContentsMargins(20, 18, 20, 14)
        form.setSpacing(10)
        found = logic.goal(setup) or {}
        target = setup.get("target") or {}
        self.school = QLineEdit(found.get("school") or "")
        self.school.setMaxLength(40)
        self.school.setPlaceholderText(t("Such as Peking University"))
        form.addRow(t("Goal school"), self.school)
        self.major = QLineEdit(found.get("major") or target.get("major") or "")
        self.major.setMaxLength(40)
        form.addRow(t("Major"), self.major)
        self.score = QSpinBox()
        self.score.setRange(0, 500)
        self.score.setSpecialValueText("–")
        self.score.setValue(found.get("score") or 0)
        form.addRow(t("Target score"), self.score)
        self.motto = QLineEdit(found.get("motto") or "")
        self.motto.setMaxLength(30)
        self.motto.setPlaceholderText(t("Such as One go, ashore"))
        form.addRow(t("Motto"), self.motto)
        self.pinned = QCheckBox(t("Pin it to the sidebar, so I see it every day"))
        self.pinned.setChecked(found.get("pinned", True) if found else True)
        form.addRow("", self.pinned)
        note = _label(t("It stays on this computer, like everything else here. Roo uses it to cheer you on."), "kyNote")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox()
        self.save = buttons.addButton(t("Save"), QDialogButtonBox.AcceptRole)
        self.save.setObjectName("primary")
        buttons.addButton(t("Cancel"), QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.school.textChanged.connect(lambda text: self.save.setEnabled(bool(text.strip())))
        self.save.setEnabled(bool(self.school.text().strip()))
        form.addRow(buttons)


# ---------------------------------------------------------------- the page

class Page(StudyPage):
    key = "kaoyan"
    title = "Kaoyan sprint"
    glyph = "trophy"

    def __init__(self, host, parent=None):
        super().__init__(host, parent)
        logic.ensure_schema(host.core)
        self.setup = logic.settings(host.core)
        self.shelf_cache = None
        self.portrait_cache = None
        self.pinned = None
        self.sections = {}
        self.todo_rows = []
        self.viewing = None  # A stage looked at on purpose; None follows the date.
        self.setStyleSheet(style())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 16, 8)
        outer.setSpacing(8)
        outer.addWidget(self._hero())
        self.stages = StageBar(self)
        stage_card = _card()
        inside = QVBoxLayout(stage_card)
        inside.setContentsMargins(12, 12, 12, 6)
        inside.addWidget(self.stages)
        outer.addWidget(stage_card)
        self.peek = QFrame()
        self.peek.setObjectName("kyPeek")
        peek = QHBoxLayout(self.peek)
        peek.setContentsMargins(12, 6, 6, 6)
        self.peek_text = _label("", "kyText")
        self.peek_text.setWordWrap(True)
        peek.addWidget(self.peek_text, 1)
        peek.addWidget(_button(t("Back to now"), lambda: self.view_stage(None), "kySoft"))
        self.peek.hide()
        outer.addWidget(self.peek)
        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tabs = {}
        for index, (key, title) in enumerate(SECTIONS):
            tab = _button(t(title), name="kyTab")
            tab.setCheckable(True)
            self.tab_group.addButton(tab, index)
            tabs.addWidget(tab)
            self.tabs[key] = tab
        tabs.addStretch()
        outer.addLayout(tabs)
        self.stack = QStackedWidget()
        for key, _ in SECTIONS:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            body = QWidget()
            body.setObjectName("content")
            getattr(self, f"_build_{key}")(body)
            scroll.setWidget(body)
            self.sections[key] = scroll
            self.stack.addWidget(scroll)
        outer.addWidget(self.stack, 1)
        self.tab_group.idClicked.connect(self.show_section)
        self.tabs["todo"].setChecked(True)
        self.clock = QTimer(self)
        self.clock.setInterval(15000)  # Minutes are enough; the figure has no seconds.
        self.clock.timeout.connect(self.tick_clock)

    # The top card -----------------------------------------------------

    def _hero(self):
        card = _card()
        row = QHBoxLayout(card)
        row.setContentsMargins(24, 16, 16, 16)
        row.setSpacing(24)
        self.counter = BigNumber()
        row.addWidget(self.counter, 0, Qt.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(4)
        self.hero_kicker = _label("", "kyNote")
        self.hero_title = _label("", "kyBig")
        self.hero_line = _label("", "kyText")
        self.hero_note = _label(t("Times and rooms as on your admission ticket."), "kySignal")
        for widget in (self.hero_kicker, self.hero_title, self.hero_line, self.hero_note):
            widget.setWordWrap(True)
            words.addWidget(widget)
        words.addSpacing(4)
        self.hero_line_mark = MarkLine()
        words.addWidget(self.hero_line_mark)
        words.addStretch()
        row.addLayout(words, 1)
        tools = QVBoxLayout()
        tools.setSpacing(2)
        # One stage-changing action stands out; the settings are quiet links.
        self.scores_button = _button(t("Scores are out"), self.toggle_scores_out, "kySoft")
        tools.addWidget(self.scores_button)
        tools.addWidget(_button(t("Exam dates..."), self.edit_dates, "kyQuiet"))
        self.route_button = _button(t("Add to Exam routes"), self.add_to_routes, "kyQuiet")
        tools.addWidget(self.route_button)
        self.goal_button = _button(t("Pin my goal school..."), self.edit_goal, "kyQuiet")
        tools.addWidget(self.goal_button)
        tools.addStretch()
        row.addLayout(tools)
        return card

    def update_hero(self, flip=False):
        where = logic.phase(self.setup, self.now())
        days = logic.exam_days(self.setup)
        dates = f"{long_date(days[0])} – {month_day(days[-1])}"
        cycle = t(self.setup["cycle"]) if self.setup.get("cycle") else ""
        self.hero_kicker.setText(t("Until the preliminary exam") if where["phase"] in ("before", "eve") else
                                 " · ".join(part for part in (t("Preliminary exam"), cycle) if part))
        if where["phase"] == "exam" and where["session"]:
            session = where["session"]
            subject = t(session["subject"])
            if where["state"] == "now":
                self.hero_title.setText(t("Now: {subject}", subject=subject))
                self.hero_line.setText(t("Ends at {time}. Steady, you can do this.", time=session["end"].strftime("%H:%M")))
                unit = t("left in this paper")
            else:
                self.hero_title.setText(t("Next: {subject}", subject=subject))
                self.hero_line.setText(t("Starts at {time} on {day}.", time=session["start"].strftime("%H:%M"), day=month_day(session["start"].date())))
                unit = t("until it starts")
            self.counter.set_text(hms(where["seconds"]), unit, flip)
            self.clock.start()
        else:
            self.clock.stop()
            if where["phase"] == "landed":
                landed = self.setup["landed"]
                self.hero_title.setText(t("You made it ashore!"))
                self.hero_line.setText(t("Landed on {day}. Roo is wearing the hat.", day=long_date(logic._day(landed["date"]))))
                self.counter.set_text("✓", t("Ashore"), False)
            elif where["phase"] == "after":
                out_on, known = logic.scores_day(self.setup)
                summary = logic.score_summary(self.setup)
                total = summary["total"]
                left = max(0, (out_on - self.now().date()).days)
                if logic.stage(self.setup, self.now()) == "waiting":
                    self.hero_title.setText(t("The exam is over. Well done!"))
                    if total is not None:
                        # With an estimate in, the estimate is the number; the wait becomes a line.
                        self.counter.set_text(str(total), t("estimated"), flip)
                        self.hero_line.setText(t("Scores out on {day}, in {days} days.", day=long_date(out_on), days=left) if known else
                                               t("Scores come out in about {days} days, usually late February.", days=left))
                    else:
                        self.hero_line.setText(t("Scores out on {day}.", day=long_date(out_on)) if known else
                                               t("Scores usually come out in late February; each province announces its own day."))
                        self.counter.set_text(str(left), t("days to scores") if known else t("days, roughly"), flip)
                else:
                    gap = summary["retest_gap"]
                    if gap is not None:
                        self.hero_title.setText(t("{gap} above last year's retest line", gap=gap) if gap >= 0 else
                                                t("{gap} below last year's retest line", gap=-gap))
                    else:
                        self.hero_title.setText(t("Scores are out. Next: the lines and the retest."))
                    self.hero_line.setText(t("The national line usually comes in March; then retests, and transfers open."))
                    self.counter.set_text(str(total) if total is not None else "–", t("total score"), flip)
            else:
                self.hero_title.setText(t("Tomorrow is the exam. Sleep well.") if where["phase"] == "eve" else dates)
                first = logic.timetable(self.setup)[0]["sessions"][0]
                self.hero_line.setText(t("First paper {time} · {subject}", time=first["start"].strftime("%H:%M"), subject=t(first["subject"])))
                self.counter.set_text(str(max(0, where["days"])), t("days to go"), flip)
                nxt = next((row for row in logic.todo(self.setup, self.now()) if row["state"] in ("late", "now")), None)
                if nxt:
                    self.hero_note.setText(t("Next up: {thing}", thing=t(nxt["title"])))
        self.update_mark_line(where)
        if where["phase"] not in ("before", "eve"):
            self.hero_note.setText(t("Times and rooms as on your admission ticket."))
        self.hero_note.setVisible(where["phase"] in ("before", "eve", "exam"))
        current = logic.stage(self.setup, self.now())
        self.scores_button.setVisible(current == "waiting" or (current == "retest" and bool(self.setup.get("scores_out"))
                                                               and self.now().date() < logic.scores_day(self.setup)[0]))
        self.scores_button.setText(t("Scores are out") if current == "waiting" else t("Not out yet"))
        self.update_route_button()
        self.goal_button.setText(t("Edit my goal...") if logic.goal(self.setup) else t("Pin my goal school..."))
        self.update_stages()

    def update_mark_line(self, where):
        """Before the exam: how far from registration to the first paper. After: the total among the lines."""
        mark = self.hero_line_mark
        if where["phase"] in ("before", "eve"):
            first = logic.exam_days(self.setup)[0]
            start = date(first.year, REGISTRATION[0], REGISTRATION[1])
            whole = max(1, (first - start).days)
            mark.set_span(((self.now().date() - start).days) / whole, t("Registered in October"), t("Preliminary exam"))
            mark.show()
            return
        summary = logic.score_summary(self.setup)
        total = summary["total"]
        lines = [(value, words) for value, words in ((summary["national_total"], t("National line {score}", score=summary["national_total"])),
                                                      (summary["retest_total"], t("Last year's retest line {score}", score=summary["retest_total"])))
                 if value is not None]
        if where["phase"] != "after" or total is None or not lines:
            mark.hide()
            return
        values = [total] + [value for value, _ in lines]
        low, high = min(values) - 40, max(values) + 30
        mark.set_marks((total - low) / (high - low), [((value - low) / (high - low), words) for value, words in lines])
        mark.show()

    def tick_clock(self):
        if not self.isVisible():
            self.clock.stop()
            return
        self.update_hero()

    def now(self):
        """Now; tests pin a moment with self.pinned, or a day with study_kaoyan.TODAY."""
        if self.pinned is not None:
            return self.pinned
        if logic.TODAY:
            return datetime.combine(logic.TODAY, datetime.now().time())
        return datetime.now()

    def update_route_button(self):
        on = "timeline" in self.enabled()
        self.route_button.setText(t("Add to Exam routes") if on else t("Add Exam routes with this exam"))

    def enabled(self):
        try:
            return list(self.host.enabled_modules())
        except Exception:
            return []

    # Sections -----------------------------------------------------------

    def stage_now(self):
        return logic.stage(self.setup, self.now())

    def view_stage(self, key):
        """Looks at another stage's sections; None, or the current stage, goes back to following the date."""
        self.viewing = None if key in (None, self.stage_now()) else key
        self.update_stages(pick=True)

    def stage_hints(self, current):
        """The line under each stop: "now" for the current one, roughly when for the others."""
        where = logic.phase(self.setup, self.now())
        days = logic.exam_days(self.setup)
        out_on, known = logic.scores_day(self.setup)
        hints = {"exam": t("{start} – {end}", start=month_day(days[0]), end=month_day(days[-1])),
                 "waiting": month_day(out_on) if known else t("About late February"),
                 "retest": t("March to April"), "landed": t("Lights up with the offer")}
        if current == "sprint" and where["days"] > 0:
            hints["sprint"] = t("Now · {days} days to go", days=where["days"])
        else:
            hints[current] = t("Now")
        return hints

    def update_stages(self, pick=False):
        current = self.stage_now()
        shown = self.viewing or current
        self.stages.set_state(current, shown, self.stage_hints(current))
        self.note_stage(current)
        keys = [key for key, _ in logic.STAGES]
        if self.viewing:
            title = t(dict(logic.STAGES)[shown])
            self.peek_text.setText(t("You are looking ahead at {stage}; it is not needed yet.", stage=title)
                                   if keys.index(shown) > keys.index(current) else t("{stage} is behind you. Here it is again, just in case.", stage=title))
        self.peek.setVisible(bool(self.viewing))
        wanted = logic.STAGE_SECTIONS[shown]
        self.timetable_picks.setVisible(shown != "exam")
        for key, tab in self.tabs.items():
            tab.setVisible(key in wanted)
        if pick or SECTIONS[self.stack.currentIndex()][0] not in wanted:
            self.select_section(wanted[0])

    def note_stage(self, current):
        """The first time the page is seen in a new stage, the stage bar shows the move; after that it just is."""
        seen = self.setup.get("stage_seen")
        if seen == current or not self.isVisible():
            return
        self.setup = logic.save_settings(self.host.core, stage_seen=current)
        if seen:
            self.stages.advance(seen)

    def show_section(self, index):
        key = SECTIONS[index][0]
        self.stack.setCurrentIndex(index)
        if key == "todo":
            self.fill_todo()
        if key == "shelf":
            self.fill_shelf()
        if key == "landing":
            self.fill_landing()

    def select_section(self, key):
        self.tabs[key].setChecked(True)
        self.show_section([k for k, _ in SECTIONS].index(key))

    def _section(self, body, title, note=""):
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 8, 0, 8)
        column.setSpacing(8)
        if note:
            text = _label(note, "kyNote")
            text.setWordWrap(True)
            column.addWidget(text)
        return column

    # Before the exam

    def _build_todo(self, body):
        column = self._section(body, "Before the exam")
        head = QHBoxLayout()
        head.setSpacing(10)
        self.todo_count = _label("", "kyCount")
        head.addWidget(self.todo_count, 0, Qt.AlignVCenter)
        self.todo_head = _label("", "kyNote")
        self.todo_head.setWordWrap(True)
        head.addWidget(self.todo_head, 1)
        column.addLayout(head)
        self.todo_box = QVBoxLayout()
        self.todo_box.setSpacing(6)
        column.addLayout(self.todo_box)
        column.addStretch()

    def fill_todo(self):
        while self.todo_box.count():
            widget = self.todo_box.takeAt(0).widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.todo_rows = logic.todo(self.setup, self.now())
        done = sum(row["state"] == "done" for row in self.todo_rows)
        open_now = [row for row in self.todo_rows if row["state"] in ("late", "now")]
        everything = done == len(self.todo_rows)
        self.todo_count.setObjectName("kyCountAll" if everything else "kyCount")
        self.todo_count.setStyleSheet(self.todo_count.styleSheet())  # A new name needs a fresh look.
        self.todo_count.setText(t("{done} / {total} done", done=done, total=len(self.todo_rows)))
        self.todo_head.setText(t("All done. Now just keep to your rhythm.") if everything else
                               t("What students usually forget in the last weeks. Tick them off; the next one shows on top."))
        first = open_now[0]["key"] if open_now else None
        self.todo_first = first
        for row in self.todo_rows:
            frame = QFrame()
            frame.setObjectName("kyTodo")
            frame.setProperty("state", row["state"])
            frame.setProperty("first", row["key"] == first)
            line = QHBoxLayout(frame)
            line.setContentsMargins(12, 10, 12, 10)
            line.setSpacing(12)
            box = QCheckBox()
            box.setChecked(row["state"] == "done")
            box.setCursor(Qt.PointingHandCursor)
            box.toggled.connect(lambda on, key=row["key"]: self.tick_todo(key, on))
            line.addWidget(box, 0, Qt.AlignTop)
            words = QVBoxLayout()
            words.setSpacing(2)
            words.addWidget(_label(t(row["title"]), "kyDone" if row["state"] == "done" else "kyTitle"))
            if row["state"] != "done":
                text = _label(t(row["words"]), "kyNote")
                text.setWordWrap(True)
                words.addWidget(text)
            line.addLayout(words, 1)
            when = _label(self.todo_when(row), "kyWarn" if row["state"] == "late" else "kyAccent" if row["state"] == "now" else "kyNote")
            line.addWidget(when, 0, Qt.AlignTop)
            if row["key"] == "bag" and row["state"] != "done":
                line.addWidget(_button(t("Open the list"), lambda: self.select_section("bring"), "kySoft"), 0, Qt.AlignTop)
            if row["key"] == first:
                # Today's first thing: the one solid orange button on the page.
                line.addWidget(_button(t("Done it"), lambda checked=False, key=row["key"]: self.tick_todo(key, True), "kyDo"), 0, Qt.AlignTop)
            self.todo_box.addWidget(frame)

    def todo_when(self, row):
        on = self.now().date()
        if row["state"] == "done":
            return t("Done")
        if row["state"] == "later":
            return t("From {day}", day=month_day(row["opens"]))
        if row["state"] == "late":
            return t("Was due {day}", day=month_day(row["due"]))
        if row["due"] == on:
            return t("Today")
        return t("By {day}", day=month_day(row["due"]))

    def tick_todo(self, key, on):
        self.setup = logic.tick_todo(self.host.core, key, on)
        QTimer.singleShot(0, self, self.fill_todo)  # Not while its own checkbox is still in the signal.
        self.update_hero()

    def toggle_scores_out(self):
        waiting = self.stage_now() == "waiting"
        self.setup = logic.save_settings(self.host.core, scores_out=waiting)
        self.viewing = None
        self.refresh()
        if waiting:
            self.select_section("scores")

    # Timetable

    def _build_timetable(self, body):
        column = self._section(body, "Timetable")
        picks = self.timetable_picks = _card()  # Hidden on exam days: no one picks subjects then.
        grid = QGridLayout(picks)
        grid.setContentsMargins(16, 12, 16, 12)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        self.pickers = {}
        notes = []
        for slot, title in logic.SLOTS:
            notes.append(_label(t(title), "kyNote"))
            combo = QComboBox()
            combo.setObjectName("kyPick")
            combo.setEditable(True)
            combo.setLineEdit(SubjectEdit(combo))
            for choice in logic.CHOICES[slot]:
                combo.addItem(t(choice), choice)
            combo.setInsertPolicy(QComboBox.NoInsert)
            combo.setMinimumContentsLength(6)
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            combo.view().setMinimumWidth(combo.view().sizeHintForColumn(0) + 24)  # The list shows every name whole.
            combo.activated.connect(lambda _=0, s=slot: self.pick_subject(s))
            combo.lineEdit().editingFinished.connect(lambda s=slot: self.pick_subject(s))
            self.pickers[slot] = combo
        self.day3 = QCheckBox(t("A third day for a subject longer than three hours"))
        self.day3.toggled.connect(self.toggle_day3)
        self.day3_subject = QLineEdit()
        self.day3_subject.setPlaceholderText(t("Such as Architectural design (6 hours)"))
        self.day3_subject.editingFinished.connect(self.save_day3)
        self.picker_grid = PickerGrid(picks, grid, notes, list(self.pickers.values()), ((self.day3, (0, 2)), (self.day3_subject, (2, 2))))
        column.addWidget(picks)
        self.days_row = QHBoxLayout()
        self.days_row.setSpacing(8)
        column.addLayout(self.days_row)
        note = _label(t("Times and rooms as on your admission ticket. Some subjects use a third day; your school's notice decides."), "kyNote")
        note.setWordWrap(True)
        column.addWidget(note)
        column.addStretch()

    def fill_timetable(self):
        for slot, combo in self.pickers.items():
            value = self.setup["subjects"].get(slot, "")
            index = combo.findData(value)
            if index >= 0:
                combo.setCurrentIndex(index)
            else:
                combo.setEditText(value)
            combo.lineEdit().setCursorPosition(0)  # Show where the name starts, the subject code.
        self.picker_grid.refit()
        self.day3.blockSignals(True)
        self.day3.setChecked(bool(self.setup.get("day3")))
        self.day3.blockSignals(False)
        self.day3_subject.setText(self.setup.get("day3_subject") or "")
        self.day3_subject.setEnabled(bool(self.setup.get("day3")))
        while self.days_row.count():
            widget = self.days_row.takeAt(0).widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        where = logic.phase(self.setup, self.now())
        current = where["session"]["slot"] if where.get("session") else None
        for day in logic.timetable(self.setup):
            card = _card()
            box = QVBoxLayout(card)
            box.setContentsMargins(16, 12, 16, 12)
            box.setSpacing(8)
            box.addWidget(_label(f"{month_day(day['date'])} {t(WEEKDAYS[day['date'].weekday()])}", "kyTitle"))
            for session in day["sessions"]:
                tile = QFrame()
                tile.setObjectName("kySession")
                tile.setProperty("now", session["slot"] == current)
                inner = QVBoxLayout(tile)
                inner.setContentsMargins(12, 8, 12, 8)
                inner.setSpacing(2)
                inner.addWidget(_label(f"{session['start']:%H:%M}–{session['end']:%H:%M}", "kyTime"))
                inner.addWidget(_label(t(session["title"]), "kyNote"))
                inner.addWidget(_label(t(session["subject"]), "kyTitle"))
                box.addWidget(tile)
            box.addStretch()
            self.days_row.addWidget(card, 1)

    def pick_subject(self, slot):
        combo = self.pickers[slot]
        text = combo.currentText().strip()
        index = combo.findText(text)
        value = combo.itemData(index) if index >= 0 else text
        if value and value != self.setup["subjects"].get(slot):
            self.setup = logic.save_settings(self.host.core, subjects={slot: value})
            self.shelf_cache = None
            self.fill_timetable()

    def toggle_day3(self, on):
        self.setup = logic.save_settings(self.host.core, day3=bool(on))
        self.fill_timetable()
        self.update_hero()

    def save_day3(self):
        self.setup = logic.save_settings(self.host.core, day3_subject=self.day3_subject.text().strip()[:40])
        self.fill_timetable()

    # Bring

    def _build_bring(self, body):
        column = self._section(body, "What to bring", t("Rules differ by exam site; check your admission ticket and the site's notice."))
        card = _card()
        inner = QVBoxLayout(card)
        inner.setContentsMargins(12, 12, 12, 12)
        inner.setSpacing(8)
        top = QHBoxLayout()
        self.bring_count = _label("", "kyTitle")
        top.addWidget(self.bring_count)
        top.addStretch()
        top.addWidget(_button(t("Reset for day two"), self.reset_items, "kySoft"))
        inner.addLayout(top)
        self.bring = BringList(self)
        inner.addWidget(self.bring)
        add = QHBoxLayout()
        self.new_item = QLineEdit()
        self.new_item.setPlaceholderText(t("Add something, such as Glasses"))
        self.new_item.returnPressed.connect(self.add_item)
        add.addWidget(self.new_item, 1)
        add.addWidget(_button(t("Add"), self.add_item, "kySoft"))
        inner.addLayout(add)
        hint = _label(t("Double-click to rename, right-click to remove."), "kyNote")
        inner.addWidget(hint)
        column.addWidget(card)
        column.addStretch()

    def fill_bring(self):
        rows = logic.items(self.host.core)
        self.bring.set_rows(rows)
        done = sum(1 for row in rows if row["checked"])
        self.bring_count.setText(t("{done} of {total} packed", done=done, total=len(rows)))

    def toggle_item(self, row, at=None):
        logic.tick(self.host.core, row["id"], not row["checked"])
        self.fill_bring()
        if not row["checked"]:
            fun.stamp(self.bring, t("Packed"), at=at, size=16)
            rows = logic.items(self.host.core)
            if rows and all(item["checked"] for item in rows):
                fun.confetti(self.bring)

    def add_item(self):
        if logic.add_item(self.host.core, self.new_item.text()):
            self.new_item.clear()
            self.fill_bring()

    def rename_item(self, row):
        text, accepted = QInputDialog.getText(self, t("Rename"), t("Item"), text=t(row["label"]))
        if accepted and text.strip() and text.strip() != t(row["label"]):
            logic.rename_item(self.host.core, row["id"], text)
            self.fill_bring()

    def item_menu(self, row, position):
        menu = QMenu(self)
        menu.addAction(t("Rename...")).triggered.connect(lambda: self.rename_item(row))
        menu.addAction(t("Remove")).triggered.connect(lambda: (logic.remove_item(self.host.core, row["id"]), self.fill_bring()))
        menu.addSeparator()
        menu.addAction(t("Bring back the usual items")).triggered.connect(lambda: (logic.restore_items(self.host.core), self.fill_bring()))
        menu.exec(position)

    def reset_items(self):
        logic.reset_items(self.host.core)
        self.fill_bring()
        fun.float_text(self.bring, t("Ready for day two"), color=theme.ACCENT, size=16)

    # Shelf

    def _build_shelf(self, body):
        column = self._section(body, "Revision shelf", t("Books and papers from your archive, by subject. The newest edition comes first; older ones are greyed out."))
        own = QHBoxLayout()
        own.addWidget(_label(t("Own subject keywords"), "kyNote"))
        self.own_words = QLineEdit()
        self.own_words.setPlaceholderText(t("Such as 860, Signals and systems, Zheng Junli"))
        self.own_words.editingFinished.connect(self.save_own_words)
        own.addWidget(self.own_words, 1)
        column.addLayout(own)
        self.shelf_row = QHBoxLayout()
        self.shelf_row.setSpacing(8)
        column.addLayout(self.shelf_row, 1)

    def fill_shelf(self):
        self.own_words.setText(", ".join(self.setup.get("own_keywords") or []))
        if self.shelf_cache is None:
            self.shelf_cache = logic.shelves(self.host.core, self.setup)
        while self.shelf_row.count():
            widget = self.shelf_row.takeAt(0).widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.shelf_lists = {}
        for shelf in self.shelf_cache:
            if shelf["key"] == "own" and not shelf["keywords"]:
                continue
            card = _card()
            card.setMinimumWidth(170)
            box = QVBoxLayout(card)
            box.setContentsMargins(12, 12, 12, 8)
            box.setSpacing(4)
            count = sum(len(group["files"]) for group in shelf["groups"])
            box.addWidget(_label(t(shelf["title"]), "kyTitle"))
            box.addWidget(_label(t("{count} files", count=count) if count != 1 else t("{count} file", count=count), "kyNote"))
            listing = ShelfList(self)
            for group in shelf["groups"]:
                for item in group["files"]:
                    suffix = ""
                    if item["edition"]:
                        suffix = t("older") if item["older"] else t("newest") if item["newest"] else ""
                    entry = QListWidgetItem(item["name"] + (f"  · {suffix}" if suffix else ""))
                    entry.setData(Qt.UserRole, item["id"])
                    entry.setToolTip(f"{group['keyword']} · {item.get('relative_path') or item['name']}")
                    if item["older"]:
                        entry.setForeground(QColor(theme.TEXT_3))
                    listing.addItem(entry)
            if not count:
                empty = QListWidgetItem(t("Nothing yet. Add a folder with your books."))
                empty.setFlags(Qt.NoItemFlags)
                listing.addItem(empty)
            box.addWidget(listing, 1)
            self.shelf_lists[shelf["key"]] = listing
            self.shelf_row.addWidget(card, 1)

    def save_own_words(self):
        words = [word.strip() for word in self.own_words.text().replace("，", ",").split(",") if word.strip()][:12]
        if words != (self.setup.get("own_keywords") or []):
            self.setup = logic.save_settings(self.host.core, own_keywords=words)
            self.shelf_cache = None
            self.fill_shelf()

    # Scores

    def _build_scores(self, body):
        column = self._section(body, "Scores", t("Your estimate, then your real scores. Lines from last year are only a guide; they move every year."))
        row = QHBoxLayout()
        row.setSpacing(8)
        mine = _card()
        grid = QGridLayout(mine)
        grid.setContentsMargins(16, 12, 16, 12)
        grid.setVerticalSpacing(8)
        self.score_boxes, self.score_gaps, self.score_names = {}, {}, {}
        for index, (slot, title) in enumerate(logic.SLOTS):
            name = _label("", "kyText")
            self.score_names[slot] = name
            grid.addWidget(name, index, 0)
            spin = QSpinBox()
            spin.setMaximumWidth(120)
            spin.setRange(-1, 150)
            spin.setSpecialValueText("–")
            spin.valueChanged.connect(lambda value, s=slot: self.save_score(s, value))
            grid.addWidget(spin, index, 1)
            gap = _label("", "kyNote")
            grid.addWidget(gap, index, 2)
            self.score_boxes[slot], self.score_gaps[slot] = spin, gap
        self.score_total = _label("", "kyBig")
        grid.addWidget(self.score_total, len(logic.SLOTS), 0, 1, 3)
        row.addWidget(mine, 1)
        lines = _card()
        form = QFormLayout(lines)
        form.setContentsMargins(16, 12, 16, 12)
        form.setSpacing(8)
        self.target_school = QLineEdit()
        self.target_major = QLineEdit()
        self.target_school.editingFinished.connect(self.save_target)
        self.target_major.editingFinished.connect(self.save_target)
        form.addRow(t("Target school"), self.target_school)
        form.addRow(t("Major"), self.target_major)
        self.line_boxes = {}
        for key, title in (("retest_total", "Last year's retest line"), ("national_total", "National line, total"),
                           ("national_100", "National line, 100-point papers"), ("national_150", "National line, 150-point papers")):
            spin = QSpinBox()
            spin.setMaximumWidth(120)
            spin.setRange(-1, 500)
            spin.setSpecialValueText("–")
            spin.valueChanged.connect(lambda value, k=key: self.save_line(k, value))
            form.addRow(t(title), spin)
            self.line_boxes[key] = spin
        self.table_button = _button(t("Pick a line from a table in your files..."), self.pick_table_line, "kySoft")
        form.addRow(self.table_button)
        self.line_source = _label("", "kyNote")
        self.line_source.setWordWrap(True)
        form.addRow(self.line_source)
        row.addWidget(lines, 1)
        column.addLayout(row)
        self.score_words = _label("", "kyText")
        self.score_words.setWordWrap(True)
        column.addWidget(self.score_words)
        column.addStretch()

    def fill_scores(self):
        summary = logic.score_summary(self.setup)
        for row in summary["rows"]:
            spin = self.score_boxes[row["slot"]]
            spin.blockSignals(True)
            spin.setMaximum(row["full"])
            spin.setValue(-1 if row["score"] is None else row["score"])
            spin.blockSignals(False)
            self.score_names[row["slot"]].setText(f"{t(row['subject'])} / {row['full']}")
            gap = row["gap"]
            self.score_gaps[row["slot"]].setText("" if gap is None else t("{points} over the line", points=gap) if gap >= 0
                                                 else t("{points} short of the line", points=-gap))
        total = summary["total"]
        self.score_total.setText(t("Total {total} / {full}", total=total, full=summary["full_total"]) if total is not None else t("Total: not yet"))
        target = self.setup.get("target") or {}
        for widget, key in ((self.target_school, "school"), (self.target_major, "major")):
            if not widget.hasFocus():
                widget.setText(target.get(key) or "")
        for key, spin in self.line_boxes.items():
            spin.blockSignals(True)
            spin.setValue(-1 if target.get(key) in (None, "") else int(target[key]))
            spin.blockSignals(False)
        self.line_source.setText(t("From {file}", file=target["source"]) if target.get("source") else "")
        self.score_words.setText(self.score_message(summary))

    def score_message(self, summary):
        if summary["total"] is None:
            return t("Type an estimate after the exam; it only stays here.")
        words = []
        gap = summary["retest_gap"]
        if gap is not None:
            words.append(t("{points} above last year's retest line. Nicely done.", points=gap) if gap >= 0
                         else t("{points} below last year's retest line. Lines change every year, and transfers are a real path.", points=-gap))
        gap = summary["national_gap"]
        if gap is not None:
            words.append(t("{points} above the national line.", points=gap) if gap >= 0
                         else t("{points} below the national line this time. Whatever comes next, this work still counts.", points=-gap))
        short = [row for row in summary["rows"] if row["gap"] is not None and row["gap"] < 0]
        if short:
            words.append(t("Single-paper lines to watch: {subjects}.", subjects=", ".join(t(row["subject"]) for row in short)))
        return " ".join(words) or t("Add last year's lines to see where you stand.")

    def save_score(self, slot, value):
        self.setup = logic.save_settings(self.host.core, scores={slot: None if value < 0 else value})
        self.fill_scores()

    def save_line(self, key, value):
        self.setup = logic.save_settings(self.host.core, target={key: None if value < 0 else value})
        self.fill_scores()

    def save_target(self):
        self.setup = logic.save_settings(self.host.core, target={"school": self.target_school.text().strip()[:60],
                                                                 "major": self.target_major.text().strip()[:60]})
        self.fill_scores()
        self.goal_changed()

    def goal_changed(self):
        """The goal and the score lines share the school, so the pinned card follows either."""
        self.goal_button.setText(t("Edit my goal...") if logic.goal(self.setup) else t("Pin my goal school..."))
        self.roo("refresh_pin")

    def edit_goal(self, dialog=None):
        dialog = dialog or GoalDialog(self, self.setup)
        if dialog.exec() != QDialog.Accepted:
            return None
        return self.save_goal(dialog.school.text(), dialog.major.text(), dialog.score.value(), dialog.motto.text(), dialog.pinned.isChecked())

    def save_goal(self, school, major="", score=None, motto="", pinned=True):
        self.setup = logic.save_goal(self.host.core, school, major, score, motto, pinned)
        self.fill_scores()
        self.goal_changed()
        if logic.goal(self.setup) and pinned:
            self.host.show_status(t("Pinned to the sidebar."), 5)
            fun.float_text(self.goal_button, t("Pinned"), color=theme.ACCENT, size=15)
        return self.setup

    def table_options(self):
        """(file, line) pairs from score tables in the archive."""
        from core import read_table
        options = []
        for row in logic.score_tables(self.host.core):
            path = row.get("archive_path") or row.get("path")
            if path:
                options += [(row, line) for line in logic.table_lines(read_table(path, str(row.get("ext", "")).lower()))[:20]]
        return options

    def pick_table_line(self):
        options = self.table_options()
        menu = QMenu(self)
        if not options:
            menu.addAction(t("No score tables found in your files.")).setEnabled(False)
        for row, line in options:
            label = " · ".join(str(part) for part in (line["school"], line["major"], line["year"], line["value"]) if part)
            menu.addAction(label).triggered.connect(lambda _=False, r=row, l=line: self.use_table_line(r, l))
        menu.exec(self.table_button.mapToGlobal(self.table_button.rect().bottomLeft()))

    def use_table_line(self, row, line):
        self.setup = logic.save_settings(self.host.core, target={
            "school": line["school"] or self.setup["target"].get("school", ""), "major": line["major"] or self.setup["target"].get("major", ""),
            "retest_total": line["value"], "source": row["name"]})
        self.fill_scores()
        fun.float_text(self.table_button, t("Line filled in"), color=theme.ACCENT, size=15)

    # Landing

    def _build_landing(self, body):
        column = self._section(body, "Ashore")
        self.land_card = _card()
        inner = QVBoxLayout(self.land_card)
        inner.setContentsMargins(16, 16, 16, 16)
        inner.setSpacing(8)
        self.land_title = _label("", "kyBig")
        inner.addWidget(self.land_title)
        self.land_text = _label("", "kyText")
        self.land_text.setWordWrap(True)
        inner.addWidget(self.land_text)
        self.land_form = QWidget()
        form = QFormLayout(self.land_form)
        form.setContentsMargins(0, 0, 0, 0)
        self.land_school = QLineEdit()
        self.land_school.setPlaceholderText(t("Optional"))
        self.land_major = QLineEdit()
        self.land_major.setPlaceholderText(t("Optional"))
        form.addRow(t("School"), self.land_school)
        form.addRow(t("Major"), self.land_major)
        inner.addWidget(self.land_form)
        buttons = QHBoxLayout()
        self.land_button = _button(t("I made it ashore"), self.land, "primary")
        self.unland_button = _button(t("Remove the ashore mark"), self.unland, "quiet")
        buttons.addWidget(self.land_button)
        buttons.addWidget(self.unland_button)
        buttons.addStretch()
        inner.addLayout(buttons)
        column.addWidget(self.land_card)
        self.share_card = _card()
        share = QHBoxLayout(self.share_card)
        share.setContentsMargins(16, 16, 16, 16)
        share.setSpacing(16)
        self.preview = QLabel()
        self.preview.setFixedSize(180, 320)
        share.addWidget(self.preview)
        options = QVBoxLayout()
        options.setSpacing(8)
        options.addWidget(_label(t("Share card"), "kyTitle"))
        explain = _label(t("Only what you choose goes on it: the word, Roo with her hat, your school, the date, and a line of your own if you like."), "kyNote")
        explain.setWordWrap(True)
        options.addWidget(explain)
        self.share_school_on = QCheckBox(t("Show my school and major"))
        self.share_school_on.setChecked(True)
        self.share_school_on.toggled.connect(self.update_preview)
        options.addWidget(self.share_school_on)
        self.share_line_on = QCheckBox(t("Add a line of my own"))
        self.share_line = QLineEdit()
        self.share_line.setPlaceholderText(t("Such as See you in spring"))
        self.share_line_on.toggled.connect(self.update_preview)
        self.share_line.textChanged.connect(self.update_preview)
        options.addWidget(self.share_line_on)
        options.addWidget(self.share_line)
        self.share_palette = QComboBox()
        self.share_palette.setObjectName("kyPick")
        for key, title in (("light", "Light"), ("dark", "Dark")):  # Never "like the app": a shared card looks the same for everyone.
            self.share_palette.addItem(t(title), key)
        self.share_palette.currentIndexChanged.connect(self.update_preview)
        options.addWidget(self.share_palette)
        self.share_button = _button(t("Save share card..."), lambda: self.save_share_card(), "primary")
        options.addWidget(self.share_button)
        options.addStretch()
        share.addLayout(options, 1)
        column.addWidget(self.share_card)
        column.addStretch()

    def fill_landing(self):
        landed = self.setup.get("landed")
        self.land_form.setVisible(not landed)
        self.land_button.setVisible(not landed)
        self.unland_button.setVisible(bool(landed))
        self.share_card.setVisible(bool(landed))
        if landed:
            self.land_title.setText(t("You made it ashore!"))
            where = " · ".join(part for part in (landed.get("school"), landed.get("major")) if part)
            self.land_text.setText(t("Marked on {day}.", day=long_date(logic._day(landed["date"]))) + (f" {where}" if where else ""))
            self.update_preview()
        else:
            self.land_title.setText(t("Got your offer?"))
            self.land_text.setText(t("Once the school lists you for admission, mark it here. Roo puts on her hat, and a share card unlocks."))

    def portrait(self):
        if self.portrait_cache is None:
            maker = getattr(self.host, "roo_portrait", None)
            try:
                self.portrait_cache = maker(620, ["hat"]) if maker else None
            except Exception:
                self.portrait_cache = None
        return self.portrait_cache

    def card_image(self):
        landed = self.setup.get("landed") or {}
        shown = self.share_school_on.isChecked()
        line = self.share_line.text().strip()[:40] if self.share_line_on.isChecked() else ""
        return render_share_card(self.portrait(), logic._day(landed.get("date")) or logic.today(),
                                 (landed.get("school") or "").strip() if shown else "", (landed.get("major") or "").strip() if shown else "",
                                 line, self.share_palette.currentData())

    def update_preview(self, *_):
        if not self.setup.get("landed"):
            return
        image = self.card_image()
        self.preview.setPixmap(QPixmap.fromImage(image.scaled(180, 320, Qt.KeepAspectRatio, Qt.SmoothTransformation)))

    def land(self):
        logic.land(self.host.core, self.land_school.text(), self.land_major.text(), logic.today())
        self.setup = logic.settings(self.host.core)
        self.fill_landing()
        self.update_hero()
        self.roo("roo_celebrate", "landed")
        self.roo("roo_refresh")
        fun.confetti(self, count=110)
        fun.stamp(self.land_card, t("Ashore"), size=26)
        self.host.show_status(t("Congratulations! The share card is ready."), 6)

    def unland(self):
        if QMessageBox.question(self, t("Remove the ashore mark"), t("Remove the ashore mark? Roo takes off her hat. You can mark it again later.")) != QMessageBox.Yes:
            return
        self.do_unland()

    def do_unland(self):
        logic.unland(self.host.core)
        self.setup = logic.settings(self.host.core)
        self.fill_landing()
        self.update_hero()
        self.roo("roo_refresh")

    def save_share_card(self, folder=None):
        folder = folder or QFileDialog.getExistingDirectory(self, t("Choose a folder for the share card"))
        if not folder:
            return None
        base = f"{t('Ashore')} {logic.today().isoformat()}"
        path = Path(folder) / f"{base}.png"
        number = 2
        while path.exists():
            path = Path(folder) / f"{base} ({number}).png"
            number += 1
        if not self.card_image().save(str(path), "PNG"):
            self.host.show_status(t("Could not save the picture."), 6)
            return None
        fun.stamp(self.share_card, t("Saved"), size=22)
        self.host.show_status(t("Saved {name}", name=path.name), 6)
        return path

    def roo(self, name, *args):
        call = getattr(self.host, name, None)
        if call:
            try:
                call(*args)
            except Exception:
                pass

    # After

    def _build_after(self, body):
        column = self._section(body, "After the exam")
        for key, title, words, label, action in (
            ("checklist", "Retest and transfer checklist", "Documents a retest or a transfer usually asks for, on a stamp card.", "Start the checklist", self.start_checklist),
            ("stations", "Scores, retest and transfer on your route", "Adds the stations after the exam to the kaoyan line in Exam routes.", "Add the stations", self.add_after_stations),
        ):
            card = _card()
            inner = QHBoxLayout(card)
            inner.setContentsMargins(16, 12, 16, 12)
            words_box = QVBoxLayout()
            words_box.addWidget(_label(t(title), "kyTitle"))
            text = _label(t(words), "kyNote")
            text.setWordWrap(True)
            words_box.addWidget(text)
            status = _label("", "kyAccent")
            words_box.addWidget(status)
            inner.addLayout(words_box, 1)
            button = _button(t(label), action, "kySoft")
            inner.addWidget(button, 0, Qt.AlignVCenter)
            setattr(self, f"after_{key}_status", status)
            setattr(self, f"after_{key}_button", button)
            column.addWidget(card)
        column.addStretch()

    def fill_after(self):
        import study_checklist
        made = any(entry["template"] == logic.RETEST_TEMPLATE for entry in study_checklist.lists(self.host.core))
        self.after_checklist_status.setText(t("Already started") if made else "")
        self.after_checklist_button.setText(t("Open the checklist") if made else t("Start the checklist"))

    def _turn_on(self, key):
        if key not in self.enabled():
            setter = getattr(self.host, "set_module_enabled", None)
            if setter:
                setter(key, True)

    def start_checklist(self):
        self._turn_on("checklist")
        list_id, created = logic.start_retest_checklist(self.host.core)
        self.fill_after()
        self.host.show_status(t("Started the retest and transfer checklist.") if created else t("The checklist is already there."), 5)
        if created:
            fun.float_text(self.after_checklist_button, t("Started"), color=theme.ACCENT, size=15)
        else:
            opener = getattr(self.host, "open_module", None)
            if opener:
                opener("checklist")
        return list_id, created

    def add_after_stations(self):
        self._turn_on("timeline")
        added = logic.add_after_stations(self.host.core, self.setup)
        self.after_stations_status.setText(t("{count} stations added", count=added) if added else t("Already on your route"))
        return added

    # Routes and dates -----------------------------------------------------

    def add_to_routes(self):
        self._turn_on("timeline")
        route_id, created = logic.add_to_routes(self.host.core, self.setup)
        self.update_route_button()
        self.host.show_status(t("Added the exam to Exam routes.") if created else t("Exam routes already has it; the dates are in step."), 5)
        fun.float_text(self.route_button, t("On the map"), color=theme.ACCENT, size=15)
        return route_id, created

    def edit_dates(self):
        dialog = DatesDialog(self, self.setup)
        if dialog.exec() != QDialog.Accepted:
            return
        first = dialog.first.date().toPython()
        cycle = dialog.cycle.text().strip()
        if cycle == t(self.setup.get("cycle") or ""):
            cycle = self.setup.get("cycle") or ""
        self.setup = logic.save_settings(self.host.core, day1=first.isoformat(), day2=(first + timedelta(days=1)).isoformat(), cycle=cycle[:40],
                                         score_day=dialog.score_day.date().toPython().isoformat() if dialog.has_score_day.isChecked() else "")
        self.refresh()
        self.roo("roo_refresh")

    # Page ---------------------------------------------------------------

    def refresh(self):
        self.setup = logic.settings(self.host.core)
        self.update_hero()
        self.fill_todo()
        self.fill_timetable()
        self.fill_bring()
        self.fill_scores()
        self.fill_after()
        if self.stack.currentWidget() is self.sections["shelf"]:
            self.shelf_cache = None
            self.fill_shelf()
        if self.stack.currentWidget() is self.sections["landing"]:
            self.fill_landing()
        if self.isVisible():
            self.host.set_page_caption(self.caption())

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self, lambda: self.update_hero(flip=True))

    def caption(self):
        where = logic.phase(self.setup, self.now())
        if where["phase"] in ("before", "eve"):  # The days are on the big number; the caption says which exam.
            days = logic.exam_days(self.setup)
            cycle = t(self.setup["cycle"]) if self.setup.get("cycle") else ""
            exam = t("Preliminary {start} – {end}", start=month_day(days[0]), end=month_day(days[-1]))
            return " · ".join(part for part in (cycle, exam) if part)
        if where["phase"] == "landed":
            return t("Ashore")
        if where["phase"] == "exam":
            return t("Exam days")
        if where["phase"] == "after":
            return t("The exam is over")
        return t("{days} days to go", days=where["days"])

    def apply_theme(self):
        self.setStyleSheet(style())
        self.portrait_cache = None
        if self.stack.currentWidget() is self.sections["shelf"]:
            self.fill_shelf()
        self.fill_timetable()
        self.update_preview()
        for widget in (self.counter, self.bring):
            widget.update()
