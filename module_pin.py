"""The card pinned at the foot of the sidebar: a module's goal, always in sight, and Roo on call.

A turned-on module that defines sidebar_pin(core, now) can put a goal here (Kaoyan sprint
puts the school the person is aiming for, with the days to go). The card has two ways to
talk to Roo: "Cheer me on" asks the module's cheer() for a line with the person's own goal
in it, and "Tell Roo" opens a small panel of quick feelings and a line to type into, which
the module's talk() answers. Everything is worked out on this computer; nothing is sent.

Roo says the answer on the desktop when she is there, and the card shows it too, so it
works with her turned off.
"""
from __future__ import annotations

import importlib
import random
import traceback

from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QPixmap
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

import theme
from i18n import t

SAY_MS = 9000  # How long the card keeps Roo's answer.
PORTRAIT = 46  # Roo's height on the card.


def style():
    return f"""
QFrame#pinCard {{ background:{theme.CARD}; border:1px solid {theme.HAIRLINE}; border-radius:{theme.RADIUS}px; }}
QFrame#pinCard:hover {{ border-color:{theme.HAIRLINE_STRONG}; }}
QLabel#pinEyebrow {{ font-size:12px; color:{theme.TEXT_3}; }}
QLabel#pinBadge {{ font-size:12px; font-weight:bold; color:{theme.ACCENT}; background:{theme.SELECTED}; border-radius:9px; padding:1px 8px; }}
QLabel#pinTitle {{ font-size:15px; font-weight:bold; color:{theme.TEXT}; }}
QLabel#pinLine {{ font-size:12px; color:{theme.TEXT_3}; }}
QLabel#pinMotto {{ font-size:12px; color:{theme.TEXT_2}; }}
QLabel#pinSay {{ font-size:13px; color:{theme.TEXT}; background:{theme.RAISED}; border-radius:{theme.RADIUS_SMALL}px; padding:8px 10px; }}
QPushButton#pinCheer {{ background:{theme.ACCENT}; color:{theme.ON_ACCENT}; border:none; border-radius:{theme.RADIUS_SMALL}px; padding:5px 8px; font-size:13px; font-weight:bold; }}
QPushButton#pinCheer:hover {{ background:{theme.ACCENT_HOVER}; }}
QPushButton#pinCheer:pressed {{ background:{theme.ACCENT_PRESSED}; }}
QPushButton#pinTalk {{ background:{theme.RAISED}; color:{theme.TEXT}; border:none; border-radius:{theme.RADIUS_SMALL}px; padding:5px 8px; font-size:13px; }}
QPushButton#pinTalk:hover {{ background:{theme.RAISED_HOVER}; }}
QPushButton#pinRail {{ background:{theme.SELECTED}; border:none; border-radius:{theme.RADIUS_SMALL}px; }}
QPushButton#pinRail:hover {{ background:{theme.CARD_HOVER}; }}
QFrame#talkPanel {{ background:{theme.CARD}; border:1px solid {theme.HAIRLINE_STRONG}; border-radius:{theme.RADIUS}px; }}
QLabel#talkTitle {{ font-size:15px; font-weight:bold; color:{theme.TEXT}; }}
QPushButton#talkChip {{ background:{theme.RAISED}; color:{theme.TEXT}; border:none; border-radius:{theme.RADIUS_SMALL}px; padding:6px 10px; font-size:13px; text-align:left; }}
QPushButton#talkChip:hover {{ background:{theme.SELECTED}; color:{theme.ACCENT}; }}
QLineEdit#talkLine {{ background:{theme.CARD}; color:{theme.TEXT}; border:1px solid {theme.HAIRLINE_STRONG}; border-radius:{theme.RADIUS_SMALL}px; padding:6px 8px; font-size:13px; }}
QLineEdit#talkLine:focus {{ border-color:{theme.ACCENT}; }}
QLabel#talkSay {{ font-size:13px; color:{theme.TEXT}; background:{theme.RAISED}; border-radius:{theme.RADIUS_SMALL}px; padding:8px 10px; }}
"""


def _label(text, name):
    result = QLabel(text)
    result.setTextFormat(Qt.PlainText)
    result.setObjectName(name)
    return result


def _button(text, name, callback):
    result = QPushButton(text)
    result.setObjectName(name)
    result.setCursor(Qt.PointingHandCursor)
    result.clicked.connect(callback)
    return result


class TalkPanel(QFrame):
    """Quick feelings to tap, a line to type, and Roo's answer underneath."""

    def __init__(self, card):
        super().__init__(card, Qt.Popup)
        self.card = card
        self.setObjectName("talkPanel")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(300)
        column = QVBoxLayout(self)
        column.setContentsMargins(14, 12, 14, 14)
        column.setSpacing(8)
        column.addWidget(_label(t("Tell Roo how today went"), "talkTitle"))
        grid = QGridLayout()
        grid.setSpacing(6)
        self.chips = {}
        module = card.module()
        for index, (topic, words) in enumerate(getattr(module, "TALK_CHIPS", ())):
            chip = _button(t(words), "talkChip", lambda _=False, k=topic, w=words: self.answer(t(w), k))
            grid.addWidget(chip, index // 2, index % 2)
            self.chips[topic] = chip
        column.addLayout(grid)
        self.line = QLineEdit()
        self.line.setObjectName("talkLine")
        self.line.setPlaceholderText(t("Or type a sentence, then Enter"))
        self.line.setMaxLength(120)
        self.line.returnPressed.connect(lambda: self.answer(self.line.text()))
        column.addWidget(self.line)
        self.say = _label("", "talkSay")
        self.say.setWordWrap(True)
        self.say.hide()
        column.addWidget(self.say)
        self.setStyleSheet(style())

    def answer(self, text, topic=None):
        if not text.strip() and topic is None:
            return None
        reply = self.card.talk(text, topic)
        if reply:
            self.say.setText(reply)
            self.say.show()
            self.line.clear()
            self.adjustSize()
        return reply

    def open_at(self, anchor):
        self.adjustSize()
        screen = anchor.screen().availableGeometry() if anchor.screen() else None
        spot = anchor.mapToGlobal(QPoint(anchor.width() + 8, anchor.height() - self.height()))
        if screen is not None:
            spot.setX(min(spot.x(), screen.right() - self.width() - 8))
            spot.setY(max(screen.top() + 8, min(spot.y(), screen.bottom() - self.height() - 8)))
        self.move(spot)
        self.show()
        self.line.setFocus()


class PinCard(QWidget):
    """The pinned goal at the foot of the sidebar. Hidden while no module has one to show."""

    def __init__(self, host, make_icon=None, parent=None):
        super().__init__(parent)
        self.host = host
        self.make_icon = make_icon
        self.pin = None
        self.rail = False
        self.last_line = None
        self.panel = None
        self.portrait_key = None
        self.rng = random.Random()
        self.now = None  # Tests pin a moment here.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 4)
        outer.setSpacing(0)
        self.card = QFrame()
        self.card.setObjectName("pinCard")
        self.card.setCursor(Qt.PointingHandCursor)
        self.card.setContextMenuPolicy(Qt.CustomContextMenu)
        self.card.customContextMenuRequested.connect(lambda position: self.menu().exec(self.card.mapToGlobal(position)))
        self.card.mousePressEvent = self._card_pressed
        column = QVBoxLayout(self.card)
        column.setContentsMargins(12, 10, 12, 12)
        column.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.eyebrow = _label(t("My goal"), "pinEyebrow")
        top.addWidget(self.eyebrow)
        top.addStretch()
        self.badge = _label("", "pinBadge")
        top.addWidget(self.badge)
        column.addLayout(top)
        middle = QHBoxLayout()
        middle.setSpacing(8)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.title = _label("", "pinTitle")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        words.addWidget(self.title)
        self.line = _label("", "pinLine")
        self.line.setWordWrap(True)  # Major and score may take two lines; both matter, so neither is cut.
        words.addWidget(self.line)
        self.motto = _label("", "pinMotto")
        self.motto.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        words.addWidget(self.motto)
        middle.addLayout(words, 1)
        self.roo = QLabel()
        self.roo.setFixedHeight(PORTRAIT)
        self.roo.setAlignment(Qt.AlignRight | Qt.AlignBottom)
        middle.addWidget(self.roo, 0, Qt.AlignBottom)
        column.addLayout(middle)
        column.addSpacing(4)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.cheer_button = _button(t("Cheer me on"), "pinCheer", self.cheer)
        self.talk_button = _button(t("Tell Roo"), "pinTalk", self.open_talk)
        for button in (self.cheer_button, self.talk_button):
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            buttons.addWidget(button)
        column.addLayout(buttons)
        self.say = _label("", "pinSay")
        self.say.setWordWrap(True)
        self.say.hide()
        column.addWidget(self.say)
        outer.addWidget(self.card)
        self.rail_button = QPushButton()
        self.rail_button.setObjectName("pinRail")
        self.rail_button.setCursor(Qt.PointingHandCursor)
        self.rail_button.setFixedSize(32, 32)  # The rail's rows are 32 wide.
        self.rail_button.setIconSize(QSize(18, 18))
        self.rail_button.clicked.connect(self.cheer)
        self.rail_button.hide()
        outer.addWidget(self.rail_button, 0, Qt.AlignHCenter)
        self.say_timer = QTimer(self)
        self.say_timer.setSingleShot(True)
        self.say_timer.timeout.connect(self.say.hide)
        self.apply_theme()
        self.hide()

    # What to show --------------------------------------------------------

    def moment(self):
        """None lets the module use its own today (which tests can pin); a test may pin a moment here instead."""
        return self.now

    def module(self):
        if not self.pin:
            return None
        try:
            return importlib.import_module(f"study_{self.pin['key']}")
        except Exception:
            traceback.print_exc()
            return None

    def refresh(self):
        """Asks the turned-on modules for a goal to pin; the first one that has one wins."""
        self.pin = None
        enabled = []
        try:
            enabled = list(self.host.enabled_modules())
        except Exception:
            pass
        for key in enabled:
            try:
                ask = getattr(importlib.import_module(f"study_{key}"), "sidebar_pin", None)
                found = ask(self.host.core, self.moment()) if callable(ask) else None
            except Exception:
                traceback.print_exc()
                continue
            if found:
                self.pin = dict(found, key=found.get("key") or key)
                break
        self.setVisible(bool(self.pin))
        if not self.pin:
            if self.panel is not None:
                self.panel.hide()
            return None
        words, values = self.pin["badge"]
        self.badge.setText(t(words, **values))
        self.badge.setVisible(bool(self.badge.text()))
        self.full_title = self.pin["title"]
        self.parts = [t(words, **values) for words, values in self.pin.get("parts") or []]
        self.full_line = " · ".join(self.parts)
        self.full_motto = f"「{self.pin['motto']}」" if self.pin.get("motto") else ""
        self.line.setVisible(bool(self.full_line))
        self.motto.setVisible(bool(self.full_motto))
        self._elide()
        tip = " · ".join(part for part in (self.full_title, self.full_line, self.badge.text()) if part)
        self.card.setToolTip(tip)
        self.rail_button.setToolTip(f"{t('My goal')}: {tip}")
        self.rail_button.setAccessibleName(t("Cheer me on"))
        self.draw_roo()
        self.set_rail(self.rail)
        return self.pin

    def _elide(self):
        if not self.pin:
            return
        width = max(60, self.title.width() or 120)
        # One line when it fits; otherwise each part on its own line, so a score never breaks in two.
        fits = QFontMetrics(self.line.font()).horizontalAdvance(self.full_line) <= width
        self.line.setText(self.full_line if fits else "\n".join(self.parts))
        for widget, text in ((self.title, self.full_title), (self.motto, self.full_motto)):
            widget.setText(QFontMetrics(widget.font()).elidedText(text, Qt.ElideRight, width))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self._elide)

    def draw_roo(self):
        """Roo, small, in what she is wearing today. Redrawn only when that changes."""
        props = set(getattr(self.host, "roo_offered", set()) or set())
        if (getattr(self.host, "config", None) or {}).get("roo_hat_off"):
            props.discard("hat")  # She took it off on the desktop, so here too.
        props = sorted(props)
        key = (tuple(props), theme.name)
        if key == self.portrait_key:
            return
        self.portrait_key = key
        maker = getattr(self.host, "roo_portrait", None)
        try:
            image = maker(PORTRAIT * 2, props) if maker else None
        except Exception:
            traceback.print_exc()
            image = None
        if image is None or image.isNull():
            self.roo.clear()
            self.roo.hide()
            return
        picture = QPixmap.fromImage(image).scaledToHeight(PORTRAIT, Qt.SmoothTransformation)
        self.roo.setPixmap(picture)
        self.roo.setFixedWidth(picture.width())
        self.roo.show()

    def set_rail(self, rail):
        """In the icon rail the card is one button: a click is a cheer, the goal is in its tooltip."""
        self.rail = bool(rail)
        self.card.setVisible(not self.rail)
        self.rail_button.setVisible(self.rail)

    def apply_theme(self):
        self.setStyleSheet(style())
        if self.make_icon:
            self.rail_button.setIcon(self.make_icon("trophy", theme.ACCENT, 18))
        self.portrait_key = None
        if self.pin:
            self.draw_roo()
        if self.panel is not None:
            self.panel.setStyleSheet(style())

    # Talking to Roo -------------------------------------------------------

    def show_line(self, text, mood):
        """Roo says it on the desktop if she is there, and the card shows it either way."""
        say = getattr(self.host, "roo_say", None)
        if say:
            try:
                say(text, mood, 6)
            except Exception:
                traceback.print_exc()
        if not self.rail:
            self.say.setText(text)
            self.say.show()
            self.say_timer.start(SAY_MS)

    def cheer(self):
        module = self.module()
        ask = getattr(module, "cheer", None)
        if not callable(ask):
            return None
        line, values, mood = ask(self.host.core, self.moment(), self.rng, self.last_line)
        self.last_line = line
        text = t(line, **values)
        self.show_line(text, mood)
        celebrate = getattr(self.host, "roo_celebrate", None)
        if celebrate:
            try:
                celebrate("cheer")
            except Exception:
                traceback.print_exc()
        return text

    def talk(self, text, topic=None):
        module = self.module()
        ask = getattr(module, "talk", None)
        if not callable(ask):
            return None
        topic, line, values, mood = ask(self.host.core, text, self.moment(), self.rng, topic)
        reply = t(line, **values)
        say = getattr(self.host, "roo_say", None)
        if say:
            try:
                say(reply, mood, 7)
            except Exception:
                traceback.print_exc()
        self.last_topic = topic
        return reply

    def open_talk(self):
        if self.panel is None:
            self.panel = TalkPanel(self)
        self.panel.open_at(self.card)
        return self.panel

    # The card itself -------------------------------------------------------

    def _card_pressed(self, event):
        if event.button() == Qt.LeftButton and self.pin:
            opener = getattr(self.host, "open_module", None)
            if opener:
                opener(self.pin["key"])
        QFrame.mousePressEvent(self.card, event)

    def menu(self):
        menu = QMenu(self)
        if self.pin:
            key = self.pin["key"]
            menu.addAction(t("Edit my goal..."), lambda: self.edit(key))
            menu.addAction(t("Unpin from the sidebar"), lambda: self.unpin(key))
        return menu

    def edit(self, key):
        opener = getattr(self.host, "open_module", None)
        if opener:
            opener(key)
        try:
            page = self.host.study_pages[key]
        except Exception:
            page = None
        editor = getattr(page, "edit_goal", None)
        if editor:
            QTimer.singleShot(0, self, editor)

    def unpin(self, key):
        try:
            module = importlib.import_module(f"study_{key}")
            module.pin_goal(self.host.core, False)
        except Exception:
            traceback.print_exc()
            return
        self.refresh()
        status = getattr(self.host, "show_status", None)
        if status:
            status(t("Taken off the sidebar. Pin it again under Kaoyan sprint."), 6)
