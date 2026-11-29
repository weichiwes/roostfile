"""Connected apps: the folders other apps keep, Zotero, calendars, notes and AI assistants.

One card per app. A card says what was found and offers one thing to do: add the
folder, look at it, or copy the setup for an assistant. Finding runs in the
background and only looks at known places; nothing is read until a folder is added,
and nothing in another app is changed.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import QByteArray, QObject, QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap, QTextLayout
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

import fun
import study_connect as sc
from i18n import app_name, t
from study_kit import StudyPage
import theme

RADIUS = getattr(theme, "RADIUS", 12)


def token(name, fallback):
    """A colour of the shared card style, read at paint time so a theme switch shows at once."""
    return getattr(theme, name, None) or getattr(theme, fallback)


def heading_style():
    return f"color:{theme.TEXT}; font-size:16px; font-weight:400; background:transparent;"

COLUMN = 1080
CARD_H = 156
CARD_MIN_W = 236
GAP = 16
PAD = 16
STALE_SECONDS = 60

STROKES = {
    "chat": '<path d="M20.5 11.5a8 8 0 0 1-11.7 7.1L4 20l1.4-4.3A8 8 0 1 1 20.5 11.5Z"/><path d="M8.5 11.5h.01M12.5 11.5h.01M16.5 11.5h.01"/>',
    "cloud": '<path d="M7 18.5a4.5 4.5 0 0 1-.7-8.95 6 6 0 0 1 11.5 1.7 3.7 3.7 0 0 1-.3 7.25Z"/><path d="M12 10.5v5m-2.2-2.2L12 15.5l2.2-2.2"/>',
    "sync": '<path d="M19.5 9A8 8 0 0 0 5.2 7.4M4.5 4v4h4M4.5 15a8 8 0 0 0 14.3 1.6M19.5 20v-4h-4"/>',
    "book": '<path d="M3 4c4-1 7 0 9 2 2-2 5-3 9-2v15c-4-1-7 0-9 2-2-2-5-3-9-2ZM12 6v15"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4M8 14h2M12 14h2"/>',
    "note": '<path d="M6 3h9l4 4v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Z"/><path d="M15 3v4h4M8.5 12h7M8.5 16h5"/>',
    "spark": '<path d="M12 3c.7 4.7 2.3 6.3 7 7-4.7.7-6.3 2.3-7 7-.7-4.7-2.3-6.3-7-7 4.7-.7 6.3-2.3 7-7Z"/><path d="M19 16.5c.25 1.6.9 2.25 2.5 2.5-1.6.25-2.25.9-2.5 2.5-.25-1.6-.9-2.25-2.5-2.5 1.6-.25 2.25-.9 2.5-2.5Z"/>',
    "code": '<path d="m8 7-5 5 5 5m8-10 5 5-5 5"/>',
    "blocked": '<circle cx="12" cy="12" r="8.5"/><path d="m6 6 12 12"/>',
    "vault": '<path d="M12 2.8 20 7.5v9L12 21.2 4 16.5v-9Z"/><path d="M12 2.8v18.4M4 7.5l8 4.5 8-4.5"/>',
}
KIND_GLYPHS = {"chat": "chat", "cloud": "cloud", "sync": "sync", "research": "book", "notes": "vault"}
WIDE = {"zotero", "calendar", "notes"}  # Cards with more to say take two columns.
CODE_CLIENTS = {"cursor", "trae", "cline", "vscode", "codex"}

_pixmaps = {}


def glyph(name, color, size=18):
    key = (name, color, size)
    if key not in _pixmaps:
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="{color}"'
               f' stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">{STROKES[name]}</svg>')
        pix = QPixmap(size * 2, size * 2)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        QSvgRenderer(QByteArray(svg.encode())).render(painter)
        painter.end()
        pix.setDevicePixelRatio(2)
        _pixmaps[key] = pix
    return _pixmaps[key]


def mix(one, other, share):
    a, b = QColor(one), QColor(other)
    return QColor(round(a.red() + (b.red() - a.red()) * share), round(a.green() + (b.green() - a.green()) * share),
                  round(a.blue() + (b.blue() - a.blue()) * share), round(a.alpha() + (b.alpha() - a.alpha()) * share))


def with_alpha(color, alpha):
    color = QColor(color)
    color.setAlphaF(max(0.0, min(1.0, alpha)))
    return color


def wrapped(p, rect: QRectF, text, font, color, lines=2):
    """Text in a box, at most so many lines, the last one cut short with an ellipsis."""
    p.setFont(font)
    p.setPen(QColor(color))
    metrics = QFontMetrics(font)
    layout = QTextLayout(text, font)
    layout.beginLayout()
    y, used = rect.top(), 0
    while used < lines:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(rect.width())
        start, length = line.textStart(), line.textLength()
        piece = text[start:start + length]
        if used == lines - 1 and start + length < len(text):
            piece = metrics.elidedText(text[start:], Qt.ElideRight, int(rect.width()))
        p.drawText(QPointF(rect.left(), y + metrics.ascent()), piece.rstrip("\n"))
        y += metrics.lineSpacing()
        used += 1
    layout.endLayout()


def literal(text):
    return str(text).replace("&", "&&")


# ---------------------------------------------------------------- one card

class AppCard(QWidget):
    """A painted card: glyph, name, what was found, and one action. The whole card is the button."""

    def __init__(self, key, name, glyph_name, span=1, parent=None):
        super().__init__(parent)
        self.key = key
        self.span = span
        self.name = name
        self.glyph_name = glyph_name
        self.status = t("Looking for it...")
        self.detail = ""
        self.action = ""
        self.tone = "looking"  # looking, missing, found, added, info, client, blocked
        self.on_click = None
        self.hover = 0.0
        self.pressed = False
        self.squash = 0.0
        self.appear = 1.0
        self.check = 1.0  # How much of the check mark is drawn, once added.
        self.glow = 0.0
        self._hover_anim = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_Hover, True)
        self.setMinimumWidth(CARD_MIN_W)

    def set_content(self, status, detail="", action="", tone="found", on_click=None, tooltip=""):
        self.status, self.detail, self.action, self.tone, self.on_click = status, detail, action, tone, on_click
        self.setCursor(Qt.PointingHandCursor if on_click else Qt.ArrowCursor)
        self.setToolTip(tooltip)
        self.setAccessibleName(f"{self.name}. {status}. {action}")
        self.update()

    # Motion, all through fun so reduced motion shows the last frame at once.

    def _to_hover(self, target):
        try:
            if self._hover_anim is not None:
                self._hover_anim.stop()
        except RuntimeError:
            pass
        start = self.hover
        self._hover_anim = fun.tween(self, 140, lambda x: self._set("hover", start + (target - start) * x))

    def _set(self, name, value):
        setattr(self, name, value)
        self.update()

    def appear_in(self, delay_ms):
        if fun.reduced():
            self.appear = 1.0
            self.update()
            return
        self.appear = 0.0
        QTimer.singleShot(delay_ms, self, lambda: fun.tween(self, 320, lambda x: self._set("appear", fun.ease_out_cubic(x))))

    def celebrate(self):
        """The folder is in: the check draws itself in the tile and the card glows once."""
        self.check = 0.0
        fun.tween(self, 520, lambda x: self._set("check", fun.ease_out_cubic(x)))
        self.flash()

    def flash(self):
        fun.tween(self, 900, lambda x: self._set("glow", math.sin(x * math.pi)))

    def enterEvent(self, event):
        if self.on_click:
            self._to_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._to_hover(0.0)
        if self.pressed:
            self.pressed = False
            self._set("squash", 0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.on_click:
            self.pressed = True
            self._set("squash", 0.0 if fun.reduced() else 1.0)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.pressed:
            self.pressed = False
            fun.tween(self, 160, lambda x: self._set("squash", 1 - x))
            if self.rect().contains(event.position().toPoint()):
                self.trigger()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and self.on_click:
            self.trigger()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event):
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.update()
        super().focusOutEvent(event)

    def trigger(self):
        if self.on_click:
            self.on_click(self)

    def action_rect(self):
        if not self.action:
            return QRectF()
        metrics = QFontMetrics(fun.font(12))
        width = metrics.horizontalAdvance(self.action) + 24
        return QRectF(self.width() - PAD - width, self.height() - PAD - 26, width, 26)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setOpacity(self.appear)
        lift = -2.0 * self.hover + (1 - self.appear) * 10
        scale = 1 - .015 * self.squash
        p.translate(self.width() / 2, self.height() / 2 + lift)
        p.scale(scale, scale)
        p.translate(-self.width() / 2, -self.height() / 2)
        box = QRectF(1, 3, self.width() - 2, self.height() - 6)
        if self.hover > 0:  # A soft shadow that grows as the card lifts.
            p.setPen(Qt.NoPen)
            for step in range(4):
                # The light palette's shadow is a warm brown at a much lower strength; keep it just visible.
                strength = .07 if not theme.is_light() else .05
                p.setBrush(with_alpha(theme.SHADOW, strength * self.hover))
                p.drawRoundedRect(box.translated(0, 2 + step).adjusted(-step, 0, step, step), RADIUS + step, RADIUS + step)
        dim = self.tone in ("missing", "looking")
        fill = mix(token("CARD", "RAISED"), token("CARD_HOVER", "RAISED_HOVER"), self.hover)
        if self.pressed:
            fill = mix(fill, token("PRESSED", "BG"), .7)
        if self.glow > 0:
            fill = mix(fill, theme.ACCENT, .10 * self.glow)
        p.setBrush(fill)
        # On paper a white card needs a hairline to keep its edge; on dark the fill alone is enough.
        edge = token("FOCUS_RING", "HAIRLINE_STRONG") if self.hasFocus() else (theme.HAIRLINE if theme.is_light() else None)
        if self.glow > 0:
            edge = with_alpha(theme.ACCENT, .25 + .5 * self.glow)
        p.setPen(QPen(QColor(edge), 1) if edge is not None else Qt.NoPen)
        p.drawRoundedRect(box, RADIUS, RADIUS)

        added = self.tone == "added"
        tile = QRectF(box.left() + PAD, box.top() + PAD, 32, 32)
        p.setPen(Qt.NoPen)
        p.setBrush(with_alpha(theme.ACCENT, .16) if added else QColor(theme.BG))
        p.drawRoundedRect(tile, 9, 9)
        if added and self.check > 0:
            self.draw_check(p, tile, self.check)
        else:
            color = theme.TEXT_3 if dim or self.tone == "blocked" else theme.TEXT_2
            p.drawPixmap(tile.adjusted(7, 7, -7, -7).toRect(), glyph(self.glyph_name, color, 18))
        name_rect = QRectF(tile.right() + 12, tile.top(), box.width() - tile.width() - PAD * 2 - 12, tile.height())
        p.setFont(fun.font(15))
        p.setPen(QColor(theme.TEXT_2 if dim else theme.TEXT))
        p.drawText(name_rect, Qt.AlignVCenter | Qt.AlignLeft, QFontMetrics(fun.font(15)).elidedText(self.name, Qt.ElideRight, int(name_rect.width())))

        status_rect = QRectF(box.left() + PAD, tile.bottom() + 10, box.width() - PAD * 2, 54)
        lines = max(1, int((box.bottom() - PAD - 26 - 4 - status_rect.top()) // QFontMetrics(fun.font(12)).lineSpacing()))
        wrapped(p, status_rect, self.status, fun.font(12), theme.TEXT_3 if dim else theme.TEXT_2, min(3, lines))

        action = self.action_rect().translated(0, box.top() - 3) if self.action else QRectF()
        if self.detail:
            right = action.left() - 10 if self.action else box.right() - PAD
            detail_rect = QRectF(box.left() + PAD, box.bottom() - PAD - 26, max(10, right - box.left() - PAD), 26)
            p.setFont(fun.font(11))
            p.setPen(QColor(theme.TEXT_3))
            p.drawText(detail_rect, Qt.AlignVCenter | Qt.AlignLeft,
                       QFontMetrics(fun.font(11)).elidedText(self.detail, Qt.ElideLeft, int(detail_rect.width())))
        if self.action:
            strong = self.tone in ("found", "client")
            p.setFont(fun.font(12))
            if strong:
                p.setBrush(mix(with_alpha(theme.ACCENT, 0), theme.ACCENT, self.hover))
                p.setPen(QPen(QColor(theme.ACCENT), 1))
                text_color = mix(theme.ACCENT, theme.ON_ACCENT, self.hover)
            else:
                p.setBrush(with_alpha(theme.TEXT, .06 * self.hover))
                p.setPen(QPen(mix(theme.HAIRLINE_STRONG, theme.TEXT_3, self.hover), 1))
                text_color = mix(theme.TEXT_2, theme.TEXT, self.hover)
            p.drawRoundedRect(action, 13, 13)
            p.setPen(text_color)
            p.drawText(action, Qt.AlignCenter, self.action)

    @staticmethod
    def draw_check(p, tile, share):
        path = QPainterPath()
        path.moveTo(tile.left() + 9.5, tile.center().y() + .5)
        path.lineTo(tile.left() + 14, tile.center().y() + 5)
        path.lineTo(tile.right() - 8.5, tile.top() + 10.5)
        pen = QPen(QColor(theme.ACCENT), 2.2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        length = path.length()
        pen.setDashPattern([max(.01, length * share / 2.2), 999])
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)


class CardGrid(QWidget):
    """Cards in as many columns as fit, all the same width; a wide card takes two."""

    def __init__(self, card_h=CARD_H, parent=None):
        super().__init__(parent)
        self.card_h = card_h
        self.cards = []
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def add(self, card):
        card.setParent(self)
        self.cards.append(card)
        card.show()
        self.relayout()
        return card

    def columns(self, width):
        return max(1, min(4, (width + GAP) // (CARD_MIN_W + GAP)))

    def relayout(self):
        width = max(self.width(), CARD_MIN_W)
        columns = self.columns(width)
        card_w = (width - GAP * (columns - 1)) / columns
        row = column = 0
        for card in self.cards:
            span = min(card.span, columns)
            if column + span > columns:
                row, column = row + 1, 0
            card.setGeometry(round(column * (card_w + GAP)), row * (self.card_h + GAP), round(card_w * span + GAP * (span - 1)), self.card_h)
            column += span
        rows = row + 1 if self.cards else 0
        self.setFixedHeight(max(0, rows * (self.card_h + GAP) - GAP))

    def order(self, keys):
        """Puts the cards in this order (found apps first), keeping the rest after."""
        rank = {key: index for index, key in enumerate(keys)}
        self.cards.sort(key=lambda card: rank.get(card.key, len(rank)))
        self.relayout()

    def resizeEvent(self, event):
        self.relayout()
        super().resizeEvent(event)

    def reveal(self, start=0):
        for index, card in enumerate(self.cards):
            card.appear_in((start + index) * 35)
        return start + len(self.cards)


# ---------------------------------------------------------------- finding, off the interface thread

class _Signals(QObject):
    found = Signal(object)


def discover(host):
    """Everything the cards show: found folders and each Zotero library's count. Runs in a thread."""
    core = host.core
    if getattr(host, "demo", None) == "study":
        sources = core.sources()
        sample = Path(sources[0]["path"]) if sources else Path(core.data_dir)
        found = sc.find_folders(sc.build_demo_apps(sample.parent / f"{sample.name}-apps"))
        found += sc.chat_found(sc.roots(home=sample, appdata=sample / "AppData", localappdata=sample / "AppData", env={}, drives=[]))
    else:
        found = sc.find_folders()
    libraries = {}
    for item in found:
        if item.get("library") is not None:
            library = sc.read_library(item["library"])
            libraries[str(item["library"])] = library["items"] if library else None
    return {"found": found, "libraries": libraries, "at": time.monotonic()}


# ---------------------------------------------------------------- the page

def app_title(key):
    return t(sc.APPS[key][0])


SECTIONS = (
    ("chat", "Chat apps", ("wechat", "qq")),
    ("cloud", "Cloud drives and sync", ("baidu", "quark", "aliyun", "123pan", "onedrive", "icloud", "dropbox", "nutstore")),
    ("research", "Papers", ("zotero",)),
    ("notes", "Calendars and notes", ("calendar", "notes", "obsidian")),
)


def client_hint(key):
    return {
        "claude": t("Supports local MCP. Settings > Developer > Edit Config, paste, then restart Claude."),
        "cherry": t("Supports local MCP. Settings > MCP servers > Add > Import from JSON."),
        "chatbox": t("Supports local MCP in the desktop app. Fill in its MCP settings page with this command."),
        "cursor": t("Supports local MCP. Settings > MCP > Add, or paste into mcp.json."),
        "trae": t("Supports local MCP. In its MCP settings, add a server manually and paste."),
        "cline": t("Supports local MCP. MCP Servers > Configure, then paste into the file."),
        "vscode": t("Supports local MCP in agent mode. Paste into .vscode/mcp.json."),
        "lmstudio": t("Supports local MCP from version 0.3.17. Program > Install > Edit mcp.json."),
        "codex": t("Supports local MCP. Add these lines to config.toml."),
    }[key]


class Page(StudyPage):
    key = "connect"
    title = "Connected apps"
    glyph = "link"

    def __init__(self, host, parent=None):
        super().__init__(host, parent)
        self.result = None
        self.looking = False
        self.just_added = set()
        self.cards = {}
        self.headings = []
        self.signals = _Signals(self)
        self.signals.found.connect(self.take)
        self.revealed = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(self.scroll)
        holder = QWidget()
        holder.setObjectName("content")
        center = QHBoxLayout(holder)
        center.setContentsMargins(24, 8, 24, 40)
        center.addStretch(1)
        self.column = QWidget()
        self.column.setMaximumWidth(COLUMN)
        self.column.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.story = QVBoxLayout(self.column)
        self.story.setContentsMargins(0, 0, 0, 0)
        self.story.setSpacing(8)
        center.addWidget(self.column, 100)
        center.addStretch(1)
        self.scroll.setWidget(holder)

        top = QHBoxLayout()
        top.setSpacing(8)
        intro = QLabel(t("Only reads the folders you add, and never changes other apps' data."))
        intro.setObjectName("hint")
        intro.setWordWrap(True)
        top.addWidget(intro, 1)
        self.again = QPushButton(t("Look again"))
        self.again.setObjectName("quiet")
        self.again.setCursor(Qt.PointingHandCursor)
        self.again.clicked.connect(lambda: self.look(force=True))
        top.addWidget(self.again)
        self.story.addLayout(top)

        self.grids = {}
        for section, title, keys in SECTIONS:
            grid = self.section(title, card_h=148)
            self.grids[section] = grid
            for key in keys:
                if key == "calendar":
                    name, glyph_name = t("Calendars"), "calendar"
                elif key == "notes":
                    name, glyph_name = t("Note apps"), "note"
                else:
                    name, glyph_name = app_title(key), KIND_GLYPHS[sc.APPS[key][1]]
                self.cards[key] = grid.add(AppCard(key, name, glyph_name, span=2 if key in WIDE else 1))
        self.build_assistants()
        self.story.addStretch(1)
        self.fill_static()

    def section(self, title, note="", card_h=136):
        self.story.addSpacing(24)
        heading = QLabel(t(title))
        heading.setStyleSheet(heading_style())
        self.headings.append(heading)
        self.story.addWidget(heading)
        if note:
            line = QLabel(note)
            line.setObjectName("caption")
            line.setWordWrap(True)
            self.story.addWidget(line)
        self.story.addSpacing(4)
        grid = CardGrid(card_h)
        self.story.addWidget(grid)
        return grid

    # AI assistants -----------------------------------------------------

    def build_assistants(self):
        self.story.addSpacing(24)
        heading = QLabel(t("Connect an AI assistant"))
        heading.setStyleSheet(heading_style())
        self.headings.append(heading)
        self.story.addWidget(heading)
        note = QLabel(t("An assistant that supports local MCP can search your archive, see upcoming deadlines and checklists, "
                        "find the newest draft and name Zotero PDFs. Changing anything needs the second switch."))
        note.setObjectName("caption")
        note.setWordWrap(True)
        self.story.addWidget(note)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.setContentsMargins(0, 4, 0, 4)
        self.read_pill = QLabel()
        self.write_pill = QLabel()
        for pill in (self.read_pill, self.write_pill):
            row.addWidget(pill)
        self.switch_hint = QLabel()
        self.switch_hint.setObjectName("caption")
        row.addWidget(self.switch_hint, 1)
        self.settings_button = QPushButton(t("Open settings"))
        self.settings_button.setCursor(Qt.PointingHandCursor)
        self.settings_button.clicked.connect(self.open_settings)
        self.settings_button.setVisible(callable(getattr(self.host, "show_settings", None)))
        row.addWidget(self.settings_button)
        self.story.addLayout(row)
        self.story.addSpacing(4)
        grid = CardGrid(148)
        self.grids["ai"] = grid
        self.story.addWidget(grid)
        for item in sc.CLIENTS:
            card = grid.add(AppCard(item["key"], item["name"], "code" if item["key"] in CODE_CLIENTS else "spark"))
            self.cards["client:" + item["key"]] = card
        self.cards["client:none"] = grid.add(AppCard("none", t("Doubao, DeepSeek, Kimi, Yuanbao"), "blocked", span=2))

    def server(self):
        """The command desktop_app's setup uses, so every client starts the same server."""
        setup = getattr(self.host, "mcp_setup", None)
        if callable(setup):
            try:
                found = sc.server_from_setup(setup())
            except Exception:
                found = None
            if found:
                return found
        return sc.default_server(self.host.core.data_dir)

    def fill_switches(self):
        reading = self.host.setting("mcp", False) is True
        writing = reading and self.host.setting("mcp_write", False) is True
        for pill, on, text in ((self.read_pill, reading, t("Reading: on") if reading else t("Reading: off")),
                               (self.write_pill, writing, t("Changes: on") if writing else t("Changes: off"))):
            pill.setText(text)
            color = theme.ACCENT if on else theme.TEXT_3
            pill.setStyleSheet(f"color:{color}; border:1px solid {theme.HAIRLINE_STRONG if on else theme.HAIRLINE}; border-radius:12px;"
                               f" padding:3px 10px; font-size:12px; background:transparent;")
        self.switch_hint.setText("" if reading else t("Turn on reading in Settings first, or assistants get only a refusal."))

    def open_settings(self):
        show = getattr(self.host, "show_settings", None)
        if callable(show):
            show()
            self.fill_switches()

    def copy_setup(self, key, card):
        text = sc.config_text(key, self.server())
        QApplication.clipboard().setText(text)
        fun.float_text(card, t("Copied"), QPointF(card.action_rect().center().x(), card.action_rect().top()), color=theme.ACCENT, size=15)
        self.host.show_status(t("Setup for {app} copied. Paste it where the card says.", app=card.name), 6)
        if self.host.setting("mcp", False) is not True:
            self.host.roo_say(t("Copied. Remember to turn on reading in Settings."), "happy", 4)

    def show_cherry(self, card):
        target = self.cards["client:cherry"]
        self.scroll.ensureWidgetVisible(target, 40, 80)
        target.flash()

    def fill_static(self):
        """Cards that do not depend on what is on this computer."""
        self.cards["calendar"].set_content(
            t("Save a route as an .ics file from the routes page's Export menu. Outlook, Google, Apple, Feishu and DingTalk calendars can import it."),
            "", t("Open routes"), "info", lambda card: self.host.open_module("timeline"))
        self.cards["notes"].set_content(
            t("Checklists and routes export as Markdown. Notion, Obsidian, Feishu Docs and Yuque can paste or import it."),
            "", t("Open checklists"), "info", lambda card: self.host.open_module("checklist"))
        for item in sc.CLIENTS:
            card = self.cards["client:" + item["key"]]
            command = item["format"] == "command"
            card.set_content(client_hint(item["key"]), sc.where(item), t("Copy command") if command else t("Copy setup"), "client",
                             lambda card, key=item["key"]: self.copy_setup(key, card),
                             tooltip=t("Copies the setup for {app}.", app=item["name"]))
        self.cards["client:none"].set_content(
            t("As far as we know, these apps cannot start a local MCP server. Use their models in Cherry Studio or Chatbox instead, and connect {name} there.",
              name=app_name()), "", t("Show Cherry Studio"), "blocked", self.show_cherry)

    # Folders -----------------------------------------------------------

    def look(self, force=False):
        if self.looking:
            return
        if not force and self.result and time.monotonic() - self.result["at"] < STALE_SECONDS:
            self.fill()
            return
        self.looking = True
        self.again.setEnabled(False)

        def work():
            try:
                result = discover(self.host)
            except Exception:  # A strange folder must not leave the page waiting for ever.
                result = {"found": [], "libraries": {}, "at": time.monotonic()}
            try:
                self.signals.found.emit(result)
            except RuntimeError:
                pass  # The page has gone.

        threading.Thread(target=work, daemon=True, name="connect-find").start()

    def take(self, result):
        self.looking = False
        self.again.setEnabled(True)
        fresh = self.result is not None
        self.result = result
        self.fill()
        if fresh:
            fun.float_text(self.again, t("Looked again"), color=theme.TEXT_2, size=13)

    def states(self):
        sources = self.host.core.sources()
        found = sc.annotate([dict(item) for item in (self.result or {}).get("found", [])], sources)
        for item in found:
            if sc.path_key(item["path"]) in self.just_added:
                item["state"], item["in_archive"] = "added", True
        return found

    def fill(self):
        found = self.states()
        grouped = sc.by_app(found)
        for key in sc.APPS:
            self.fill_app(key, grouped.get(key, []))
        for section, _, keys in SECTIONS:  # What was found comes first; the order is otherwise fixed.
            self.grids[section].order(sorted(keys, key=lambda key: key not in grouped))
        self.fill_switches()
        self.host.set_page_caption(self.caption())

    def fill_app(self, key, items):
        card = self.cards[key]
        if key == "zotero":
            return self.fill_zotero(card, items)
        if not items:
            card.set_content(t("Not installed, or not found"), "", t("Choose folder"), "missing", lambda card, key=key: self.choose(key, card))
            return
        added = sum(item["in_archive"] for item in items)
        if not added:
            status = t("1 folder found, not added yet") if len(items) == 1 else t("{found} folders found, not added yet", found=len(items))
        elif len(items) == 1:
            status = t("Found its folder · added")
        else:
            status = t("{found} folders found · {added} added", found=len(items), added=added)
        pending = [item for item in items if not item["in_archive"] and item["state"] != "contains"]
        detail = str(pending[0]["path"] if pending else items[0]["path"])
        if pending:
            card.set_content(status, detail, t("Add it"), "found", lambda card, items=items: self.add_menu(items, card),
                             tooltip="\n".join(str(item["path"]) for item in items))
        else:
            card.set_content(status, detail, t("View"), "added", lambda card, items=items: self.view(items, card),
                             tooltip="\n".join(str(item["path"]) for item in items))

    def fill_zotero(self, card, items):
        storage = [item for item in items if item.get("role") == "storage"]
        if not items:
            card.set_content(t("Not installed, or not found"), "", t("Choose folder"), "missing", lambda card: self.choose("zotero", card))
            return
        libraries = (self.result or {}).get("libraries", {})
        main = storage[0] if storage else items[0]
        count = libraries.get(str(main.get("library")))
        added = main["in_archive"]
        if count is None:
            status = t("Zotero folder found. Its library could not be read, but the PDFs can still be added.")
        elif added:
            status = t("Zotero library: {count} items, storage folder added. Assistants can tell which paper a PDF is.", count=count)
        else:
            status = t("Zotero library: {count} items, storage folder not added yet. Once it is, assistants can tell which paper a PDF is.", count=count)
        pending = [item for item in items if not item["in_archive"] and item["state"] != "contains"]
        tooltip = "\n".join(str(item["path"]) for item in items)
        if pending:
            card.set_content(status, str(pending[0]["path"]), t("Add it"), "found", lambda card: self.add_menu(items, card), tooltip)
        else:
            card.set_content(status, str(main["path"]), t("View"), "added", lambda card: self.view(items, card), tooltip)

    # Actions -----------------------------------------------------------

    def add_menu(self, items, card):
        pending = [item for item in items if not item["in_archive"] and item["state"] != "contains"]
        if len(pending) == 1 and len(items) == 1:
            self.add(pending[0], card)
            return
        menu = QMenu(self)
        for item in items:
            action = menu.addAction(literal(str(item["path"])))
            if item["in_archive"] or item["state"] == "contains":
                action.setCheckable(True)
                action.setChecked(item["in_archive"])
                action.setEnabled(False)
            else:
                action.triggered.connect(lambda _=False, item=item: self.add(item, card))
        if len(pending) > 1:
            menu.addSeparator()
            menu.addAction(t("Add all"), lambda: [self.add(item, card, quiet=index > 0) for index, item in enumerate(pending)])
        menu.popup(card.mapToGlobal(card.action_rect().bottomLeft().toPoint()))

    def add(self, item, card, quiet=False):
        if not self.host.add_folder(str(item["path"])):
            fun.shake(card)
            return
        self.just_added.add(sc.path_key(item["path"]))
        self.fill()
        if not quiet:
            card.celebrate()
            fun.stamp(card, t("In the archive"), QPointF(card.width() - 78, 44), color=theme.ACCENT, size=16, angle=-8)
            self.host.show_status(t("{app} added. Its files are being read now.", app=card.name), 6)
            self.host.roo_say(t("{app} is in. I'll read it in the background.", app=card.name), "happy", 4)

    def choose(self, key, card):
        chosen = QFileDialog.getExistingDirectory(self, t("Choose the folder {app} uses", app=card.name), str(Path.home()))
        if chosen:
            item = {"key": key, "app": sc.APPS[key][0], "kind": sc.APPS[key][1], "path": Path(chosen), "state": "new", "in_archive": False}
            if self.host.add_folder(chosen):
                self.just_added.add(sc.path_key(chosen))
                if self.result is not None:
                    self.result["found"].append(item)
                self.fill()
                card.celebrate()
                fun.stamp(card, t("In the archive"), QPointF(card.width() - 78, 44), color=theme.ACCENT, size=16, angle=-8)
            else:
                fun.shake(card)

    def view(self, items, card):
        if len(items) == 1:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(items[0]["path"])))
            return
        menu = QMenu(self)
        for item in items:
            menu.addAction(literal(str(item["path"])), lambda path=item["path"]: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))
        menu.popup(card.mapToGlobal(card.action_rect().bottomLeft().toPoint()))

    # Page --------------------------------------------------------------

    def refresh(self):
        self.fill_switches()
        if not self.revealed:
            self.revealed = True
            start = 0
            for grid in self.grids.values():
                start = grid.reveal(start)
        if self.result is not None:
            self.fill()
        self.look()

    def apply_theme(self):
        """The window switched palettes: restyle what was styled once, then repaint the cards."""
        _pixmaps.clear()  # Icons are cached per colour; the old palette's are not needed any more.
        for heading in self.headings:
            heading.setStyleSheet(heading_style())
        self.fill_switches()
        for card in self.cards.values():
            card.update()

    def caption(self):
        if not self.result:
            return ""
        found = self.states()
        added = sum(item["in_archive"] for item in found)
        return t("{found} found · {added} added", found=len(found), added=added)
