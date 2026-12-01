"""The module library: where a person picks which modules sit in their sidebar.

Modules are grouped by what people are doing (exams, applications, a thesis...).
A first question, "what are you preparing for?", picks out the modules that help
and offers to add them in one go, and once, to start the matching routes and
lists from their templates. Adding or removing is instant and can be undone:
removing only hides a module, its lists, routes and marks stay in the archive.

Each card shows a small painted picture of the module (a metro line, a stamp
card, a branch graph, a bookshelf, linked apps) that comes alive on hover. Adding
lifts the card and sends a little copy of it flying into the sidebar. Every
effect goes through fun.py and stops at its last frame with reduced motion.

The plain functions at the top (recommendations and template starts) need no
window, so they can be tested alone.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

import fun
import study_kit
from i18n import t
import theme

# ---------------------------------------------------------------------------
# Plain logic: what to recommend, and which templates a scenario starts.

# What each scenario can start, as (module, template) pairs: a route on the metro
# map from study_timeline, or a list from study_checklist.
STARTERS = {
    "cet": (("timeline", "cet"),),
    "kaoyan": (("timeline", "kaoyan"), ("checklist", "kaoyan_retest")),
    "civil": (("timeline", "guokao"), ("timeline", "shengkao"), ("checklist", "civil_review")),
    "job": (("timeline", "zhaopin"), ("checklist", "job_kit")),
    "thesis": (("timeline", "lunwen"), ("checklist", "degree")),
}
SCENARIO_KEYS = tuple(key for key, _ in study_kit.SCENARIOS)


def clean_scenarios(saved) -> list:
    """Saved scenario keys that still exist, each once, in the library's order."""
    wanted = set(saved) if isinstance(saved, (list, tuple, set, frozenset)) else set()
    return [key for key in SCENARIO_KEYS if key in wanted]


def recommend(scenarios, present) -> list:
    """Modules that help with these scenarios and are installed, in library order."""
    present = set(present)
    return [key for key in study_kit.recommended(scenarios) if key in present]


def starters(scenarios, modules=None) -> list:
    """(module, template) pairs the scenarios start, each once; only for the given modules when modules is set."""
    found = []
    for scenario in clean_scenarios(scenarios):
        for pair in STARTERS.get(scenario, ()):
            if (modules is None or pair[0] in modules) and pair not in found:
                found.append(pair)
    return found


def existing_starters(core) -> set:
    """(module, template) pairs that already have a route or a list, archived ones included."""
    have = set()
    import study_checklist
    import study_timeline
    study_timeline.ensure_schema(core)
    for route in study_timeline.routes(core) + study_timeline.routes(core, archived=True):
        for ref in (route.get("preset") or "", str(route.get("template") or "").removeprefix("builtin:")):
            if ref in study_timeline.BUILTINS:
                have.add(("timeline", ref))
    for entry in study_checklist.lists(core):
        if entry.get("template") in study_checklist.TEMPLATES:
            have.add(("checklist", entry["template"]))
    return have


def missing_starters(core, scenarios, modules) -> list:
    """The starters for these scenarios that do not exist yet."""
    wanted = starters(scenarios, modules)
    if not wanted:
        return []
    have = existing_starters(core)
    return [pair for pair in wanted if pair not in have]


def start_templates(core, scenarios, modules) -> list:
    """Starts each missing route and list for the scenarios, never a second copy. Returns the pairs made."""
    import study_checklist
    import study_timeline
    made = []
    for module, template in missing_starters(core, scenarios, modules):
        if module == "timeline":
            study_timeline.add_route(core, template)
        else:
            study_checklist.create_list(core, template)
        made.append((module, template))
    return made


def starter_title(pair) -> str:
    """The English name of what a starter makes, for t()."""
    module, template = pair
    if module == "timeline":
        import study_timeline
        return study_timeline.BUILTINS[template]["name"]
    import study_checklist
    return study_checklist.TEMPLATES[template]["title"]


def starter_label(pair) -> str:
    title = t(starter_title(pair))
    return t("the {name} route", name=title) if pair[0] == "timeline" else t("the {name} checklist", name=title)


def join_names(names) -> str:
    names = list(names)
    if not names:
        return ""
    text = names[0]
    for name in names[1:]:
        text = t("{first}, {second}", first=text, second=name)
    return text


# ---------------------------------------------------------------------------
# Drawing helpers

# Each module's colour, as a theme token so it follows a switch between light and dark.
COLOR_TOKENS = {"timeline": "FUN_SKY", "checklist": "FUN_RED", "versions": "FUN_VIOLET", "report": "FUN_GOLD", "connect": "ACCENT"}


def module_color(key) -> str:
    """A module's colour in the current palette."""
    return getattr(theme, COLOR_TOKENS.get(key, "FUN_PINK"))


def shadow(alpha) -> QColor:
    """The palette's shadow colour; light paper gets a much softer one."""
    color = QColor(theme.SHADOW)
    color.setAlphaF(max(0.0, min(1.0, alpha * theme.SHADOW_ALPHA / .45)))
    return color

STROKES = {
    "route": '<circle cx="5" cy="18" r="2"/><circle cx="19" cy="6" r="2"/><path d="M7 18h7a3 3 0 0 0 0-6h-4a3 3 0 0 1 0-6h7"/>',
    "check": '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="m8 9 2 2 4-4M8 16h8"/>',
    "branch": '<circle cx="6" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="9" r="2"/><path d="M6 7v10M18 11c0 4-6 3-11 6"/>',
    "chart": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    "link": '<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3.2-3.2a4.5 4.5 0 0 0-6.4-6.4L11.8 5.8"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3.2 3.2a4.5 4.5 0 0 0 6.4 6.4l1.4-1.4"/>',
    "book": '<path d="M3 4c4-1 7 0 9 2 2-2 5-3 9-2v15c-4-1-7 0-9 2-2-2-5-3-9-2ZM12 6v15"/>',
    "search": '<circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 4.5 4.5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "star": '<path d="m12 3 2.8 5.7 6.3.9-4.5 4.4 1.1 6.2-5.7-3-5.7 3 1.1-6.2L3.2 9.6l6.2-.9Z"/>',
    "sparkle": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
}
_pixmaps = {}


def glyph_pixmap(name, color=None, size=18, width=1.6):
    """A line icon as a crisp pixmap, cached by colour, so each palette gets its own."""
    color = color or theme.TEXT_2
    key = (name, color, size, width)
    if key not in _pixmaps:
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="{color}"'
               f' stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round">{STROKES.get(name, STROKES["book"])}</svg>')
        pixmap = QPixmap(size * 2, size * 2)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        QSvgRenderer(svg.encode()).render(painter)
        painter.end()
        pixmap.setDevicePixelRatio(2)
        _pixmaps[key] = pixmap
    return _pixmaps[key]


def tint(color, alpha):
    shade = QColor(color)
    shade.setAlphaF(max(0.0, min(1.0, alpha)))
    return shade


def mix(a, b, share):
    a, b = QColor(a), QColor(b)
    return QColor(round(a.red() + (b.red() - a.red()) * share), round(a.green() + (b.green() - a.green()) * share),
                  round(a.blue() + (b.blue() - a.blue()) * share))


def lerp(a, b, x):
    return a + (b - a) * x


def lerp_rect(a: QRectF, b: QRectF, x) -> QRectF:
    return QRectF(lerp(a.x(), b.x(), x), lerp(a.y(), b.y(), x), lerp(a.width(), b.width(), x), lerp(a.height(), b.height(), x))


NO_LINE_START = "\u3001\u3002\uff0c\uff1b\uff1a\uff01\uff1f\uff09\u300d\u300f\u201d,.;:!?)"


def wrapped(text, metrics: QFontMetrics, width, lines=2):
    """Text broken into at most so many lines, the last one ending in an ellipsis if it had to be cut."""
    out, rest = [], text
    while rest and len(out) < lines:
        if len(out) == lines - 1:
            out.append(metrics.elidedText(rest, Qt.ElideRight, int(width)))
            break
        cut = len(rest)
        while cut > 1 and metrics.horizontalAdvance(rest[:cut]) > width:
            cut -= 1
        space = rest.rfind(" ", 0, cut)
        if cut < len(rest) and space > cut // 2 and rest[:cut].isascii():
            cut = space + 1
        while 1 < cut < len(rest) and rest[cut] in NO_LINE_START:
            cut -= 1  # Punctuation never starts a line; take a character down with it.
        out.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return out


# --- The little pictures. phase runs 0..1 and loops while the card is hovered.

def paint_route(p, r, color, phase, live):
    y = r.center().y() + 8
    left, right = r.left() + 26, r.right() - 26
    xs = [lerp(left, right, share) for share in (0, .27, .52, .76, 1)]
    low, high = r.bottom() - 14, r.top() + 16
    other = QPainterPath(QPointF(r.left() + 14, low))
    other.lineTo(QPointF(xs[1] - 4, low))
    other.quadTo(QPointF(xs[2] - 10, low), QPointF(xs[2], y))
    other.quadTo(QPointF(xs[2] + 10, high), QPointF(xs[3] + 4, high))
    other.lineTo(QPointF(r.right() - 14, high))
    p.setPen(QPen(tint(theme.FUN_VIOLET, .5), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawPath(other)
    p.setPen(QPen(tint(theme.FUN_VIOLET, .7), 2))
    p.setBrush(QColor(theme.BG))
    for spot in (QPointF(lerp(r.left() + 14, xs[1], .5), low), QPointF(lerp(xs[3], r.right() - 14, .55), high)):
        p.drawEllipse(spot, 3.5, 3.5)
    p.setPen(QPen(QColor(color), 4, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(left, y), QPointF(right, y))
    now = 2
    for index, x in enumerate(xs):
        center = QPointF(x, y)
        if index < now:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(center, 5.5, 5.5)
        elif index == now:
            pulse = (math.sin(phase * math.tau) + 1) / 2 if live else .4
            p.setPen(Qt.NoPen)
            p.setBrush(tint(color, .25 * (1 - pulse) + .08))
            p.drawEllipse(center, 9 + pulse * 5, 9 + pulse * 5)
            p.setPen(QPen(QColor(color), 2.4))
            p.setBrush(QColor(theme.BG))
            p.drawEllipse(center, 6.5, 6.5)
        else:
            p.setPen(QPen(QColor(color), 2.2))
            p.setBrush(QColor(theme.BG))
            p.drawEllipse(center, 5, 5)
    # The train runs from the last stop passed to the next one, and round again.
    travel = phase if live else .55
    x = lerp(xs[1], xs[now], fun.ease_out_cubic(travel))
    train = QRectF(x - 13, y - 6, 26, 12)
    p.setPen(QPen(QColor(theme.BG), 1.5))
    p.setBrush(QColor(theme.TEXT))
    p.drawRoundedRect(train, 6, 6)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    for offset in (5, 11, 17):
        p.drawRoundedRect(QRectF(train.left() + offset, train.top() + 3.5, 4, 4), 1, 1)
    # The countdown to the next stop.
    pill = QRectF(xs[now] - 60, y - 34, 42, 18)
    p.setBrush(tint(color, .9))
    p.drawRoundedRect(pill, 9, 9)
    p.setPen(QColor(theme.BG))
    p.setFont(fun.font(11, bold=True))
    p.drawText(pill, Qt.AlignCenter, f"D-{12 - int(phase * 3) if live else 12}")


def paint_stamps(p, r, color, phase, live):
    width = min(r.width() - 48, 232)
    card = QRectF(r.center().x() - width / 2, r.top() + 12, width, r.height() - 22)
    p.save()
    p.translate(card.center())
    p.rotate(-3)
    p.translate(-card.center())
    p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1))
    p.setBrush(QColor(theme.CARD))
    p.drawRoundedRect(card, 8, 8)
    p.setPen(Qt.NoPen)
    p.setBrush(mix(theme.BG, color, .07))  # The picture's own ground shows through the punched notches.
    for x in (card.left(), card.right()):
        p.drawEllipse(QPointF(x, card.center().y()), 5, 5)
    columns, rows = 4, 2
    gap = 7
    cell_w = (card.width() - 24 - gap * (columns - 1)) / columns
    cell_h = (card.height() - 20 - gap * (rows - 1)) / rows
    filled = 5
    stamping = 5 + int(phase * 3) % 3 if live else -1
    for index in range(columns * rows):
        cell = QRectF(card.left() + 12 + (index % columns) * (cell_w + gap), card.top() + 10 + (index // columns) * (cell_h + gap), cell_w, cell_h)
        if index < filled or index == stamping:
            p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1))
            p.setBrush(QColor(theme.RAISED_HOVER))
            p.drawRoundedRect(cell, 5, 5)
            local = (phase * 3) % 1 if index == stamping else 1
            scale = 2 - fun.ease_out_back(min(1, local * 2.2), 2) if index == stamping else 1
            radius = min(cell_w, cell_h) * .3
            center = cell.center()
            p.save()
            p.translate(center)
            p.rotate(-14 + index * 7)
            p.scale(scale, scale)
            p.setOpacity(p.opacity() * min(1.0, local * 4))
            p.setPen(QPen(QColor(color), 1.6))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(0, 0), radius, radius)
            p.drawEllipse(QPointF(0, 0), radius - 3, radius - 3)
            p.setPen(QPen(QColor(color), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            check = QPainterPath(QPointF(-radius * .38, 0))
            check.lineTo(QPointF(-radius * .08, radius * .3))
            check.lineTo(QPointF(radius * .42, -radius * .3))
            p.drawPath(check)
            p.restore()
        else:
            pen = QPen(QColor(theme.HAIRLINE_STRONG), 1, Qt.CustomDashLine)
            pen.setDashPattern([3, 3])
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(cell, 5, 5)
    p.restore()


def paint_branches(p, r, color, phase, live):
    y = r.center().y() + 12
    xs = [lerp(r.left() + 30, r.right() - 34, share) for share in (0, .25, .5, .75, 1)]
    branch_y = r.top() + 22
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(tint(color, .55), 2.4, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(xs[0], y), QPointF(xs[-1], y))
    fork = QPainterPath(QPointF(xs[1], y))
    fork.cubicTo(QPointF(xs[1] + 30, y), QPointF(xs[1] + 14, branch_y), QPointF(xs[2], branch_y))
    fork.lineTo(QPointF(xs[3], branch_y))
    p.drawPath(fork)
    nodes = [(QPointF(x, y), f"v{index + 1}") for index, x in enumerate(xs[:-1])]
    nodes += [(QPointF(xs[2], branch_y), "v2a"), (QPointF(xs[3], branch_y), "v2b")]
    lit = int(phase * len(nodes)) if live else -1
    p.setFont(fun.font(10))
    for index, (center, name) in enumerate(nodes):
        glow = index == lit
        p.setPen(QPen(QColor(color), 2))
        p.setBrush(QColor(color) if glow else QColor(theme.BG))
        p.drawEllipse(center, 6.5 if glow else 5, 6.5 if glow else 5)
        p.setPen(QColor(theme.TEXT_2 if glow else theme.TEXT_3))
        below = center.y() > r.center().y()
        p.drawText(QRectF(center.x() - 20, center.y() + (8 if below else -22), 40, 14), Qt.AlignCenter, name)
    # The one that went out: a gold ring and a little flag.
    final = QPointF(xs[-1], y)
    p.setPen(QPen(QColor(theme.FUN_GOLD), 2.2))
    p.setBrush(tint(theme.FUN_GOLD, .25))
    p.drawEllipse(final, 8, 8)
    p.setPen(QPen(QColor(theme.FUN_GOLD), 1.6, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(final + QPointF(0, -8), final + QPointF(0, -26))
    flag = QPainterPath(final + QPointF(0, -26))
    flag.lineTo(final + QPointF(14, -22))
    flag.lineTo(final + QPointF(0, -18))
    flag.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.FUN_GOLD))
    p.drawPath(flag)


def paint_shelf(p, r, color, phase, live):
    floor = r.bottom() - 16
    p.setPen(QPen(tint(theme.TEXT_3, .8), 2, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(r.left() + 22, floor + 1), QPointF(r.right() - 22, floor + 1))
    palette = (theme.FUN_SKY, theme.FUN_GOLD, theme.FUN_RED, theme.FUN_VIOLET, theme.ACCENT, theme.FUN_PINK)
    widths = (13, 9, 15, 11, 10, 14, 12, 9, 16, 11, 13, 10, 12, 14)
    heights = (.62, .78, .7, .86, .58, .74, .9, .66, .8, .7, .6, .84, .72, .76)
    x = r.left() + 28
    dusty = 4
    pulled = 7
    p.setPen(Qt.NoPen)
    for index, (w, h) in enumerate(zip(widths, heights)):
        if x + w > r.right() - 26:
            break
        height = (floor - r.top() - 14) * h
        lift = math.sin(phase * math.pi) * 12 if live and index == pulled else 0
        book = QRectF(x, floor - height - lift, w, height)
        if index == dusty:
            p.setBrush(mix(theme.TEXT_3, theme.BG, .45))
            p.drawRoundedRect(book, 2, 2)
            p.setBrush(tint(theme.TEXT_2, .55))
            for dot in range(5):
                p.drawEllipse(QPointF(book.left() + 2 + (dot * 7) % (w - 3), book.top() + 3 + (dot * 11) % 16), 1, 1)
        else:
            shade = mix(palette[index % len(palette)], theme.BG, .25 + (index % 3) * .12)
            p.setBrush(shade)
            p.drawRoundedRect(book, 2, 2)
            p.setBrush(tint(theme.BG, .35))
            p.drawRect(QRectF(book.left(), book.top() + 6, w, 2))
        x += w + 3
    # A small number in the corner, the way a year-in-review starts.
    p.setPen(QColor(color))
    p.setFont(fun.font(20))
    p.drawText(QRectF(r.right() - 120, r.top() + 8, 96, 26), Qt.AlignRight | Qt.AlignVCenter, "1,284")


_APP_GLYPHS = ("chat", "cloud", "calendar", "note", "spark")


def _app_glyph(p, kind, box: QRectF):
    c = box.center()
    s = box.width() * .26
    p.setBrush(Qt.NoBrush)
    if kind == "chat":
        p.drawEllipse(QRectF(c.x() - s * 1.1, c.y() - s * .8, s * 1.5, s * 1.2))
        p.drawEllipse(QRectF(c.x() - s * .2, c.y() - s * .3, s * 1.3, s * 1.05))
    elif kind == "cloud":
        path = QPainterPath(QPointF(c.x() - s * 1.1, c.y() + s * .6))
        path.arcTo(QRectF(c.x() - s * 1.3, c.y() - s * .2, s * .9, s * .8), 270, -180)
        path.arcTo(QRectF(c.x() - s * .7, c.y() - s * .9, s * 1.3, s * 1.2), 180, -160)
        path.arcTo(QRectF(c.x() + s * .3, c.y() - s * .2, s * .9, s * .8), 90, -180)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "calendar":
        p.drawRoundedRect(QRectF(c.x() - s, c.y() - s * .8, s * 2, s * 1.7), 2, 2)
        p.drawLine(QPointF(c.x() - s, c.y() - s * .25), QPointF(c.x() + s, c.y() - s * .25))
    elif kind == "note":
        for row in range(3):
            p.drawLine(QPointF(c.x() - s * .9, c.y() - s * .6 + row * s * .6), QPointF(c.x() + s * (.9 if row < 2 else .3), c.y() - s * .6 + row * s * .6))
    else:
        for angle in range(0, 360, 90):
            vector = QPointF(math.cos(math.radians(angle)), math.sin(math.radians(angle)))
            p.drawLine(c + vector * s * .35, c + vector * s)


def paint_apps(p, r, color, phase, live):
    hub = QRectF(0, 0, 38, 38)
    hub.moveCenter(QPointF(r.center().x(), r.center().y() + 4))
    colors = (theme.ACCENT, theme.FUN_SKY, theme.FUN_RED, theme.FUN_GOLD, theme.FUN_VIOLET)
    spread = min(r.width() / 2 - 40, 150)
    spots = [QPointF(r.center().x() + math.cos(math.radians(a)) * spread, r.center().y() + 4 + math.sin(math.radians(a)) * 30)
             for a in (180, 220, 270, 320, 0)]
    for index, spot in enumerate(spots):
        pen = QPen(tint(colors[index], .45), 1.4, Qt.CustomDashLine)
        pen.setDashPattern([3, 3])
        p.setPen(pen)
        p.drawLine(hub.center(), spot)
        if live:
            share = (phase + index * .2) % 1
            dot = hub.center() + (spot - hub.center()) * share
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(colors[index]))
            p.drawEllipse(dot, 2.6, 2.6)
    for index, spot in enumerate(spots):
        box = QRectF(0, 0, 28, 28)
        box.moveCenter(spot)
        p.setPen(Qt.NoPen)
        p.setBrush(mix(colors[index], theme.BG, .72))
        p.drawRoundedRect(box, 8, 8)
        p.setPen(QPen(QColor(colors[index]), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        _app_glyph(p, _APP_GLYPHS[index], box)
    p.setPen(QPen(QColor(color), 1.6))
    p.setBrush(QColor(theme.RAISED_HOVER))
    p.drawRoundedRect(hub, 11, 11)
    p.drawPixmap(QRectF(hub.center().x() - 10, hub.center().y() - 10, 20, 20).toRect(), glyph_pixmap("book", color, 20))


def paint_any(p, r, color, phase, live, glyph="book"):
    size = 44
    p.drawPixmap(QRect(int(r.center().x() - size / 2), int(r.center().y() - size / 2), size, size), glyph_pixmap(glyph, tint(color, .8).name(), size))


PICTURES = {"timeline": paint_route, "checklist": paint_stamps, "versions": paint_branches, "report": paint_shelf, "connect": paint_apps}


# ---------------------------------------------------------------------------
# Widgets

class FlowLayout(QLayout):
    """Widgets in lines that wrap like words: for the scenario chips."""

    def __init__(self, parent=None, spacing=8):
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
            if entry.widget() is not None and entry.widget().isHidden():
                continue
            hint = entry.sizeHint()
            if x + hint.width() > rect.right() + 1 and line > 0:
                x, y, line = rect.x(), y + line + gap, 0
            if not measure:
                entry.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + gap
            line = max(line, hint.height())
        return y + line - rect.y()


class Springy:
    """A value that eases toward a target through fun.tween, for hover and press."""

    def __init__(self, owner, value=0.0):
        self.owner, self.value, self.animation = owner, value, None

    def go(self, target, ms=160):
        fun.stop(self.animation)
        self.animation = None
        start = self.value

        def step(x):
            self.value = lerp(start, target, fun.ease_out_cubic(x))
            self.owner.update()

        self.animation = fun.tween(self.owner, ms, step)


class ScenarioChip(QWidget):
    """One answer to "I'm preparing for…": a pill that toggles, with hover and press."""

    toggled = Signal(str, bool)

    def __init__(self, key, title, big=False):
        super().__init__()
        self.key, self.title, self.big = key, title, big
        self.checked = False
        self.pressed = False
        self.hover = Springy(self)
        self.pop = 1.0
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(title)
        self.set_big(big)

    def set_big(self, big):
        self.big = big
        metrics = QFontMetrics(fun.font(14 if big else 13))
        self.setFixedSize(metrics.horizontalAdvance(self.title) + (52 if big else 44), 38 if big else 32)
        self.update()

    def set_checked(self, checked, animate=False):
        if checked == self.checked:
            return
        self.checked = checked
        if animate:
            fun.tween(self, 320, lambda x: (setattr(self, "pop", .86 + .14 * fun.ease_out_back(x, 3)), self.update()))
        self.update()

    def flip(self):
        self.set_checked(not self.checked, animate=True)
        self.toggled.emit(self.key, self.checked)

    def enterEvent(self, event):
        self.hover.go(1)

    def leaveEvent(self, event):
        self.hover.go(0)
        self.pressed = False

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pressed = True
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.pressed:
            self.pressed = False
            if self.rect().contains(event.position().toPoint()):
                self.flip()
            self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.flip()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        scale = self.pop * (.95 if self.pressed else 1)
        p.translate(box.center())
        p.scale(scale, scale)
        p.translate(-box.center())
        hover = self.hover.value
        radius = box.height() / 2
        if self.checked:
            p.setPen(Qt.NoPen)
            p.setBrush(mix(theme.ACCENT, theme.ACCENT_HOVER, hover) if not self.pressed else QColor(theme.ACCENT_PRESSED))
            p.drawRoundedRect(box, radius, radius)
            ink = QColor(theme.ON_ACCENT)
        else:
            p.setPen(QPen(mix(theme.HAIRLINE_STRONG, theme.TEXT_3, hover), 1))
            p.setBrush(mix(theme.RAISED, theme.RAISED_HOVER, hover) if not self.pressed else QColor(theme.HAIRLINE))
            p.drawRoundedRect(box, radius, radius)
            ink = mix(theme.TEXT_2, theme.TEXT, hover)
        if self.hasFocus() and self.focusPolicy() != Qt.NoFocus and self.window().isActiveWindow():
            p.setPen(QPen(tint(theme.ACCENT, .8), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(-1, -1, 1, 1), radius + 1, radius + 1)
        p.setFont(fun.font(14 if self.big else 13))
        p.setPen(ink)
        text = box.adjusted(14, 0, -14, 0)
        if self.checked:
            mark = QPainterPath(QPointF(text.left() + 1, box.center().y()))
            mark.lineTo(QPointF(text.left() + 4.5, box.center().y() + 3.5))
            mark.lineTo(QPointF(text.left() + 11, box.center().y() - 3.5))
            p.setPen(QPen(ink, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(mark)
            p.setPen(ink)
            p.drawText(text.adjusted(16, 0, 0, 0), Qt.AlignCenter, self.title)
        else:
            p.drawText(text, Qt.AlignCenter, self.title)


CARD_H = 260
CARD_MIN_W = 290
PICTURE_H = 100


class ModuleCard(QWidget):
    """One module in the library: a picture of it, what it is, who it is for, and one toggle."""

    toggle_requested = Signal(object)
    open_requested = Signal(str)
    focused = Signal(object)

    def __init__(self, key, info):
        super().__init__()
        self.key, self.info = key, info
        self.title = t(info["title"])
        self.summary = t(info["summary"])
        self.enabled = False
        self.recommended = False
        self.picked = set()
        self.hover = Springy(self)
        self.toggle_hover = False
        self.pressed = None  # "toggle" or "card" while the mouse is down.
        self.appear = 1.0
        self.lift = 0.0  # The jump when it is added.
        self.dip = 0.0  # The squash when it is removed.
        self.check_pop = 1.0
        self.ticker = fun.Ticker(self)
        self.setFixedHeight(CARD_H)
        self.setMinimumWidth(CARD_MIN_W)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self._describe()

    # State ------------------------------------------------------------------

    @property
    def color(self):
        return module_color(self.key)

    def set_state(self, enabled, recommended, picked):
        changed = (enabled, recommended, set(picked)) != (self.enabled, self.recommended, self.picked)
        self.enabled, self.recommended, self.picked = enabled, recommended, set(picked)
        if changed:
            self._describe()
            self.update()

    def _describe(self):
        state = t("Added") if self.enabled else t("Not added")
        self.setAccessibleName(f"{self.title}, {state}")
        self.setAccessibleDescription(self.summary)
        self.setToolTip(t("Open {title}", title=self.title) if self.enabled else "")

    def matches(self, words):
        haystack = " ".join((self.title, self.summary, self.info["title"], self.info["summary"])).casefold()
        return all(word in haystack for word in words)

    # Geometry -----------------------------------------------------------------

    def box(self):
        return QRectF(self.rect()).adjusted(1, 8, -1, -2)

    def picture_rect(self):
        box = self.box()
        return QRectF(box.left() + 8, box.top() + 8, box.width() - 16, PICTURE_H)

    def tile_rect(self):
        box = self.box()
        return QRectF(box.left() + 16, box.top() + 8 + PICTURE_H + 16, 36, 36)

    def toggle_text(self):
        if not self.enabled:
            return t("Add")
        return t("Remove") if self.toggle_hover else t("Added")

    def toggle_rect(self):
        metrics = QFontMetrics(fun.font(13))
        width = max(metrics.horizontalAdvance(text) for text in (t("Add"), t("Added"), t("Remove"))) + 46
        tile = self.tile_rect()
        return QRectF(self.box().right() - 16 - width, tile.center().y() - 16, width, 32)

    def toggle_center(self):
        return self.toggle_rect().center()

    # Motion -----------------------------------------------------------------

    def fade_in(self, delay_ms):
        if fun.reduced():
            self.appear = 1.0
            self.update()
            return
        self.appear = 0.0
        self.update()

        def go():
            fun.tween(self, 320, lambda x: (setattr(self, "appear", x), self.update()), curve=QEasingCurve.OutCubic)

        QTimer.singleShot(delay_ms, self, go)  # Tied to the card: a card rebuilt away meanwhile is not touched.

    def play_add(self):
        def step(x):
            self.lift = math.sin(x * math.pi) * (1 - x * .3)
            self.check_pop = fun.ease_out_back(min(1.0, x * 1.6), 3)
            self.update()

        fun.tween(self, 560, step, lambda: (setattr(self, "lift", 0.0), self.update()))

    def play_remove(self):
        def step(x):
            self.dip = math.sin(x * math.pi)
            self.update()

        fun.tween(self, 340, step, lambda: (setattr(self, "dip", 0.0), self.update()))

    # Events -----------------------------------------------------------------

    def enterEvent(self, event):
        self.hover.go(1)
        self.ticker.started = time.monotonic()
        self.ticker.start()

    def leaveEvent(self, event):
        self.hover.go(0)
        self.ticker.stop()
        self.toggle_hover = False
        self.pressed = None
        self.update()

    def hideEvent(self, event):
        self.ticker.stop()
        super().hideEvent(event)

    def mouseMoveEvent(self, event):
        over = self.toggle_rect().contains(event.position())
        if over != self.toggle_hover:
            self.toggle_hover = over
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pressed = "toggle" if self.toggle_rect().contains(event.position()) else "card"
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.pressed is None:
            return
        where, self.pressed = self.pressed, None
        self.update()
        if not self.rect().contains(event.position().toPoint()):
            return
        if where == "toggle" and self.toggle_rect().contains(event.position()):
            self.toggle_requested.emit(self)
        elif where == "card" and self.enabled:
            self.open_requested.emit(self.key)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.toggle_requested.emit(self)
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focused.emit(self)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()

    # Painting -----------------------------------------------------------------

    def paintEvent(self, event):
        if fun.reduced():
            self.appear = 1.0
        if self.appear <= 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        hover = self.hover.value
        rise = hover * 3 + self.lift * 7 - self.dip * 3 - (1 - self.appear) * -14
        p.setOpacity(self.appear)
        box = self.box()
        p.translate(0, -rise)
        squash = (.985 if self.pressed == "card" else 1) * (1 - .025 * self.dip)
        if squash != 1:
            p.translate(box.center())
            p.scale(squash, squash)
            p.translate(-box.center())
        # Shadow, only while it is up off the page.
        height = max(0.0, hover * 3 + self.lift * 7)
        if height > .1:
            p.setPen(Qt.NoPen)
            for spread, alpha in ((2, .22), (5, .12), (9, .06)):
                p.setBrush(shadow(alpha * min(1.0, height / 3)))
                p.drawRoundedRect(box.adjusted(-spread / 2, spread + height / 2, spread / 2, spread + height / 2), 14, 14)
        p.setPen(Qt.NoPen)
        p.setBrush(mix(theme.CARD, theme.CARD_HOVER, hover))
        p.drawRoundedRect(box, 12, 12)
        if theme.is_light() and not self.recommended:
            p.setPen(QPen(QColor(theme.HAIRLINE), 1))  # White on paper needs an edge.
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 12, 12)
        if self.recommended:
            p.setPen(QPen(tint(theme.ACCENT, .75 + .25 * hover), 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(.7, .7, -.7, -.7), 12, 12)
        if self.hasFocus() and self.window().isActiveWindow():
            p.setPen(QPen(QColor(theme.ACCENT), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(-3, -3, 3, 3), 14, 14)
        self._paint_picture(p, hover)
        self._paint_head(p, hover)
        self._paint_body(p)

    def _paint_picture(self, p, hover):
        area = self.picture_rect()
        clip = QPainterPath()
        clip.addRoundedRect(area, 9, 9)
        p.save()
        p.setClipPath(clip)
        p.fillRect(area, mix(theme.BG, self.color, .06 + .03 * hover))
        live = self.ticker.timer.isActive()
        phase = (self.ticker.seconds * .45) % 1 if live else 0.0
        painter = PICTURES.get(self.key)
        if painter is not None:
            painter(p, area, self.color, phase, live)
        else:
            paint_any(p, area, self.color, phase, live, self.info.get("glyph", "book"))
        p.restore()
        if self.recommended:
            p.setFont(fun.font(11))
            label = t("Recommended")
            width = p.fontMetrics().horizontalAdvance(label) + 16
            pill = QRectF(area.right() - width - 8, area.top() + 8, width, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(pill, 10, 10)
            p.setPen(QColor(theme.ON_ACCENT))
            p.drawText(pill, Qt.AlignCenter, label)

    def _paint_head(self, p, hover):
        tile = self.tile_rect()
        p.setPen(Qt.NoPen)
        p.setBrush(tint(self.color, .16 + .06 * hover))
        p.drawRoundedRect(tile, 10, 10)
        p.drawPixmap(QRectF(tile.center().x() - 10, tile.center().y() - 10, 20, 20).toRect(),
                     glyph_pixmap(self.info.get("glyph", "book"), self.color, 20))
        toggle = self.toggle_rect()
        left = tile.right() + 12
        room = toggle.left() - 10 - left
        p.setFont(fun.font(15))
        p.setPen(QColor(theme.TEXT))
        if self.enabled:
            p.drawText(QRectF(left, tile.top() - 1, room, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(self.title, Qt.ElideRight, int(room)))
            p.setFont(fun.font(12))
            p.setPen(QColor(theme.ACCENT))
            p.drawText(QRectF(left, tile.top() + 19, room, 18), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(t("In your sidebar"), Qt.ElideRight, int(room)))
        else:
            p.drawText(QRectF(left, tile.top(), room, tile.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(self.title, Qt.ElideRight, int(room)))
        self._paint_toggle(p, toggle)

    def _paint_toggle(self, p, toggle):
        pressed = self.pressed == "toggle"
        if pressed:
            p.save()
            p.translate(toggle.center())
            p.scale(.94, .94)
            p.translate(-toggle.center())
        radius = toggle.height() / 2
        text = self.toggle_text()
        if not self.enabled:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT_PRESSED) if pressed else QColor(theme.ACCENT_HOVER) if self.toggle_hover else QColor(theme.ACCENT))
            p.drawRoundedRect(toggle, radius, radius)
            ink = QColor(theme.ON_ACCENT)
            mark = "plus"
        elif self.toggle_hover:
            p.setPen(QPen(tint(theme.FUN_RED, .7), 1))
            p.setBrush(tint(theme.FUN_RED, .22 if pressed else .12))
            p.drawRoundedRect(toggle.adjusted(.5, .5, -.5, -.5), radius, radius)
            ink = QColor(theme.FUN_RED)
            mark = None
        else:
            p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(toggle.adjusted(.5, .5, -.5, -.5), radius, radius)
            ink = QColor(theme.TEXT_2)
            mark = "check"
        p.setFont(fun.font(13))
        width = p.fontMetrics().horizontalAdvance(text)
        icon = 14 if mark else 0
        start = toggle.center().x() - (width + icon + (6 if mark else 0)) / 2
        y = toggle.center().y()
        if mark == "plus":
            p.setPen(QPen(ink, 1.8, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(start + 7, y - 5), QPointF(start + 7, y + 5))
            p.drawLine(QPointF(start + 2, y), QPointF(start + 12, y))
        text_left = start + icon + 6 if mark == "plus" else start
        p.setPen(ink)
        p.drawText(QRectF(text_left, toggle.top(), width + 2, toggle.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
        if mark == "check":
            # The check sits after the word, as in "Added ✓", and pops when it arrives.
            p.save()
            center = QPointF(text_left + width + 10, y)
            p.translate(center)
            p.scale(self.check_pop, self.check_pop)
            path = QPainterPath(QPointF(-4.5, 0))
            path.lineTo(QPointF(-1.2, 3.4))
            path.lineTo(QPointF(4.8, -3.6))
            p.setPen(QPen(QColor(theme.ACCENT), 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
            p.restore()
        if pressed:
            p.restore()

    def _paint_body(self, p):
        box = self.box()
        tile = self.tile_rect()
        text = QRectF(box.left() + 16, tile.bottom() + 12, box.width() - 32, 40)
        p.setFont(fun.font(13))
        p.setPen(QColor(theme.TEXT_2))
        metrics = p.fontMetrics()
        for index, line in enumerate(wrapped(self.summary, metrics, text.width(), 2)):
            p.drawText(QRectF(text.left(), text.top() + index * 20, text.width(), 20), Qt.AlignLeft | Qt.AlignVCenter, line)
        row = QRectF(box.left() + 16, box.bottom() - 16 - 22, box.width() - 32, 22)
        if self.enabled and self.toggle_hover:
            p.setFont(fun.font(12))
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(row, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(
                t("Removing only hides it from the sidebar. Its data stays."), Qt.ElideRight, int(row.width())))
            return
        scenarios = [key for key in SCENARIO_KEYS if key in self.info.get("scenarios", ())]
        p.setFont(fun.font(12))
        if not scenarios:
            p.setPen(QColor(theme.TEXT_3))
            p.drawText(row, Qt.AlignLeft | Qt.AlignVCenter, t("Useful any term"))
            return
        names = dict(study_kit.SCENARIOS)
        x = row.left()
        metrics = p.fontMetrics()
        for index, key in enumerate(scenarios):
            label = t(names[key])
            width = metrics.horizontalAdvance(label) + 16
            left = len(scenarios) - index - 1
            more = f"+{left}"
            more_width = metrics.horizontalAdvance(more) + 16 if left else 0
            if x + width + (more_width + 6 if left else 0) > row.right():
                chip = QRectF(x, row.top(), metrics.horizontalAdvance(f"+{left + 1}") + 16, row.height())
                p.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(chip, 11, 11)
                p.setPen(QColor(theme.TEXT_3))
                p.drawText(chip, Qt.AlignCenter, f"+{left + 1}")
                break
            chip = QRectF(x, row.top(), width, row.height())
            on = key in self.picked
            p.setPen(QPen(tint(theme.ACCENT, .7), 1) if on else Qt.NoPen)
            p.setBrush(tint(theme.ACCENT, .14) if on else QColor(theme.HAIRLINE))
            p.drawRoundedRect(chip.adjusted(.5, .5, -.5, -.5), 11, 11)
            p.setPen(QColor(theme.ACCENT if on else theme.TEXT_2))
            p.drawText(chip, Qt.AlignCenter, label)
            x += width + 6


class Flyer(QWidget):
    """A small copy of a card that flies between the library and the sidebar, over the whole window."""

    def __init__(self, window, start, end, key, glyph, title, inward=True):
        super().__init__(window)
        self.setObjectName("libraryFlyer")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.start, self.end = start, end  # Callables giving a QRectF in window coordinates.
        self.key, self.glyph, self.title, self.inward = key, glyph, title, inward
        self.progress = 0.0
        self.setGeometry(window.rect())
        self.show()
        self.raise_()

    @property
    def color(self):
        return module_color(self.key)

    def run(self, ms):
        def done():
            self.hide()
            self.deleteLater()

        fun.tween(self, ms, self._step, done)

    def _step(self, x):
        self.progress = x
        self.update()

    def paintEvent(self, event):
        x = self.progress
        start, end = self.start(), self.end()
        if self.inward:
            # Shrinks to a sidebar row first, so it reads as "this is going in there".
            small = QRectF(0, 0, min(start.width(), 210), 40)
            small.moveCenter(start.center())
            shrink = min(1.0, x / .25)
            source = lerp_rect(start, small, fun.ease_out_cubic(shrink))
            travel = max(0.0, (x - .2) / .8)
            eased = 1 - (1 - travel) ** 3 if travel < 1 else 1.0
            rect = lerp_rect(source, end, eased)
            arc = math.sin(travel * math.pi) * 60
            rect.translate(0, -arc)
            opacity = 1.0 if x < .82 else max(0.0, 1 - (x - .82) / .18)
        else:
            small = QRectF(0, 0, min(end.width(), 210), 40)
            small.moveCenter(end.center())
            eased = fun.ease_out_cubic(x)
            rect = lerp_rect(start, small, eased)
            rect.translate(0, -math.sin(x * math.pi) * 40)
            opacity = .95 * (1 - x ** 2)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(opacity)
        p.setPen(Qt.NoPen)
        p.setBrush(shadow(.35))
        p.drawRoundedRect(rect.translated(0, 6), 10, 10)
        p.setBrush(QColor(theme.CARD if theme.is_light() else theme.RAISED_HOVER))
        p.setPen(QPen(tint(self.color, .8), 1.2))
        p.drawRoundedRect(rect, 10, 10)
        tile = QRectF(rect.left() + 8, rect.center().y() - 12, 24, 24)
        if rect.height() < 30:
            tile = QRectF(rect.left() + 6, rect.center().y() - 9, 18, 18)
        p.setPen(Qt.NoPen)
        p.setBrush(tint(self.color, .22))
        p.drawRoundedRect(tile, 7, 7)
        icon = QRectF(0, 0, tile.width() * .7, tile.width() * .7)
        icon.moveCenter(tile.center())
        p.drawPixmap(icon.toRect(), glyph_pixmap(self.glyph, self.color, 18))
        room = rect.right() - tile.right() - 16
        if room > 24:
            p.setFont(fun.font(13))
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(tile.right() + 8, rect.top(), room, rect.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(self.title, Qt.ElideRight, int(room)))
        if self.inward and x > .78:
            # A ring where it lands.
            ring = (x - .78) / .22
            p.setOpacity(1 - ring)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(self.color), 2))
            center = QPointF(end.left() + 18, end.center().y())
            p.drawEllipse(center, 8 + ring * 26, 8 + ring * 26)


class UndoBar(QFrame):
    """"Removed … Its data stays. Undo", for a few seconds after a removal."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setObjectName("libraryUndo")
        self.setAttribute(Qt.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 6, 8, 6)
        layout.setSpacing(8)
        self.text = QLabel()
        self.text.setTextFormat(Qt.PlainText)
        layout.addWidget(self.text)
        self.undo = QPushButton(t("Undo"))
        self.undo.setObjectName("undo")
        self.undo.setCursor(Qt.PointingHandCursor)
        self.undo.clicked.connect(self._undo)
        layout.addWidget(self.undo)
        self.action = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.dismiss)
        self.apply_theme()
        self.hide()

    def apply_theme(self):
        fill = theme.CARD if theme.is_light() else theme.RAISED_HOVER
        self.setStyleSheet(f"QFrame#libraryUndo {{ background:{fill}; border:1px solid {theme.HAIRLINE_STRONG}; border-radius:12px; }}"
                           f"QPushButton#undo {{ border:none; color:{theme.ACCENT}; padding:6px 10px; border-radius:8px; }}"
                           f"QPushButton#undo:hover {{ background:{theme.RAISED}; }}"
                           f"QPushButton#undo:pressed {{ background:{theme.HAIRLINE}; }}")
        self.text.setStyleSheet(f"color:{theme.TEXT}; font-size:13px;")

    def offer(self, text, action, seconds=6):
        self.text.setText(text)
        self.action = action
        self.adjustSize()
        self.show()
        self.raise_()
        self.place(1.0 if fun.reduced() else 0.0)
        fun.tween(self, 220, self.place)
        self.timer.start(seconds * 1000)

    def place(self, x=1.0):
        page = self.page
        width = min(self.sizeHint().width(), page.width() - 32)
        self.resize(width, self.sizeHint().height())
        bottom = page.height() - 24
        self.move(int((page.width() - width) / 2), int(bottom - self.height() * fun.ease_out_cubic(x) + (1 - x) * 8))

    def dismiss(self):
        self.timer.stop()
        self.action = None
        self.hide()

    def _undo(self):
        action = self.action
        self.dismiss()
        if action:
            action()


class GroupSection(QWidget):
    """One purpose (exams, applications...) with its cards in a grid."""

    def __init__(self, key, title, glyph):
        super().__init__()
        self.key, self.glyph = key, glyph
        self.cards = []
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.mark = mark = QLabel()
        mark.setFixedSize(18, 18)
        head.addWidget(mark)
        self.title = QLabel(t(title))
        head.addWidget(self.title)
        self.count = QLabel()
        head.addSpacing(4)
        head.addWidget(self.count)
        head.addStretch()
        column.addLayout(head)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(8)
        self.grid.setContentsMargins(0, 0, 0, 0)
        column.addLayout(self.grid)
        self.columns = 0
        self.apply_theme()

    def apply_theme(self):
        self.mark.setPixmap(glyph_pixmap(self.glyph, theme.TEXT_3, 16))
        self.title.setStyleSheet(f"font-size:15px; color:{theme.TEXT};")
        self.count.setStyleSheet(f"font-size:12px; color:{theme.TEXT_3};")

    def arrange(self, columns, force=False):
        shown = [card for card in self.cards if getattr(card, "_wanted", True)]
        if columns == self.columns and not force:
            return
        self.columns = columns
        while self.grid.count():
            self.grid.takeAt(0)
        for index, card in enumerate(shown):
            self.grid.addWidget(card, index // columns, index % columns)
        for column in range(3):
            self.grid.setColumnStretch(column, 1 if column < columns else 0)
        for card in self.cards:
            card.setVisible(getattr(card, "_wanted", True))
        self.setVisible(bool(shown))


class LibraryPage(QWidget):
    """The module library page. Talks to the window only through study_kit.Host."""

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.setObjectName("content")
        classes = getattr(host, "study_classes", None)
        if isinstance(classes, dict):
            self.present = [key for key in study_kit.MODULES if key in classes]
        else:
            self.present = [key for key, _ in study_kit.available_pages()]
        self.scenarios = clean_scenarios(host.setting("scenarios", []))
        self.enabled = set()
        self.shown_once = False
        self.columns = 0
        self.offer_pairs = []
        self.offer_scenarios = []
        self._styles = []
        self.note_tone = "plain"
        self._build()
        self.refresh()

    # Building -----------------------------------------------------------------

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll)
        body = QWidget()
        body.setObjectName("content")
        self.body = body
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 8, 20, 96)
        column.setSpacing(0)

        # The welcome, for someone whose sidebar has no modules yet.
        self.welcome = QWidget()
        welcome = QVBoxLayout(self.welcome)
        welcome.setContentsMargins(0, 8, 0, 24)
        welcome.setSpacing(8)
        self.headline = QLabel(t("Make the sidebar yours"))
        self._style(self.headline, lambda: f"font-size:26px; color:{theme.TEXT};")
        welcome.addWidget(self.headline)
        self.lede = QLabel(t("Nobody needs every tool. Tell us what you are preparing for and we will pick the modules that help. Add or remove any of them later; removing only hides a module, its data stays."))
        self.lede.setWordWrap(True)
        self._style(self.lede, lambda: f"font-size:14px; color:{theme.TEXT_2};")
        welcome.addWidget(self.lede)
        column.addWidget(self.welcome)

        # "I'm preparing for…", and the search box.
        ask = QHBoxLayout()
        ask.setSpacing(8)
        self.question = QLabel(t("I'm preparing for…"))
        self._style(self.question, lambda: f"font-size:15px; color:{theme.TEXT};")
        ask.addWidget(self.question)
        self.multi = QLabel(t("Pick any"))
        self._style(self.multi, lambda: f"font-size:12px; color:{theme.TEXT_3};")
        ask.addWidget(self.multi, 0, Qt.AlignVCenter)
        ask.addStretch()
        self.search = QLineEdit()
        self.search.setObjectName("librarySearch")
        self.search.setPlaceholderText(t("Search modules"))
        self.search.setAccessibleName(t("Search modules"))
        self.search.setClearButtonEnabled(True)
        self.search_icon = self.search.addAction(QIcon(), QLineEdit.LeadingPosition)
        self.search.setFixedWidth(240)
        self.search.textChanged.connect(self.apply_filter)
        ask.addWidget(self.search)
        column.addLayout(ask)
        column.addSpacing(12)

        chips = QWidget()
        self.chip_flow = FlowLayout(chips, 8)
        self.chips = {}
        names = dict(study_kit.SCENARIOS)
        for key in SCENARIO_KEYS:
            chip = ScenarioChip(key, t(names[key]))
            chip.set_checked(key in self.scenarios)
            chip.toggled.connect(self.pick_scenario)
            self.chip_flow.addWidget(chip)
            self.chips[key] = chip
        column.addWidget(chips)
        column.addSpacing(16)

        # The one primary action once something is picked.
        self.advice = QWidget()
        advice = QHBoxLayout(self.advice)
        advice.setContentsMargins(0, 0, 0, 0)
        advice.setSpacing(12)
        self.add_all = QPushButton()
        self.add_all.setObjectName("primary")
        self.add_all.setCursor(Qt.PointingHandCursor)
        self._style(self.add_all, lambda: f"QPushButton#primary {{ border-radius:8px; padding:8px 16px; font-size:14px; }}"
                                          f"QPushButton#primary:pressed {{ background:{theme.ACCENT_PRESSED}; padding-top:9px; padding-bottom:7px; }}")
        self.add_all.clicked.connect(self.add_recommended)
        advice.addWidget(self.add_all)
        self.advice_note = QLabel()
        advice.addWidget(self.advice_note)
        advice.addStretch()
        column.addWidget(self.advice)
        column.addSpacing(16)

        # The once-only offer to start the matching templates.
        self.offer = QFrame()
        self.offer.setObjectName("libraryOffer")
        self.offer.setAttribute(Qt.WA_StyledBackground, True)
        self._style(self.offer, lambda: f"QFrame#libraryOffer {{ background:{theme.RAISED}; border-radius:12px; }}")
        offer = QHBoxLayout(self.offer)
        offer.setContentsMargins(16, 12, 12, 12)
        offer.setSpacing(12)
        self.spark = spark = QLabel()
        offer.addWidget(spark, 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.offer_text = QLabel()
        self.offer_text.setWordWrap(True)
        self.offer_text.setTextFormat(Qt.PlainText)
        self._style(self.offer_text, lambda: f"font-size:14px; color:{theme.TEXT};")
        words.addWidget(self.offer_text)
        self.offer_note = QLabel(t("Made from the templates, with this cycle's dates where known. Change them any time."))
        self.offer_note.setWordWrap(True)
        self._style(self.offer_note, lambda: f"font-size:12px; color:{theme.TEXT_3};")
        words.addWidget(self.offer_note)
        offer.addLayout(words, 1)
        self.offer_yes = QPushButton(t("Set them up"))
        self.offer_yes.setObjectName("primary")
        self.offer_yes.setCursor(Qt.PointingHandCursor)
        self.offer_yes.clicked.connect(self.accept_offer)
        offer.addWidget(self.offer_yes, 0, Qt.AlignVCenter)
        self.offer_no = QPushButton(t("No thanks"))
        self.offer_no.setObjectName("quiet")
        self.offer_no.setCursor(Qt.PointingHandCursor)
        self.offer_no.clicked.connect(self.decline_offer)
        offer.addWidget(self.offer_no, 0, Qt.AlignVCenter)
        self.offer.hide()
        column.addWidget(self.offer)
        column.addSpacing(16)

        # The groups.
        self.cards = []
        self.sections = []
        for key, title, glyph in study_kit.GROUPS:
            keys = [module for module in self.present if key in study_kit.MODULES[module]["groups"]]
            if not keys:
                continue
            section = GroupSection(key, title, glyph)
            for module in keys:
                card = ModuleCard(module, study_kit.MODULES[module])
                card.toggle_requested.connect(self.toggle_card)
                card.open_requested.connect(self.open_module)
                card.focused.connect(lambda c: self.scroll.ensureWidgetVisible(c, 24, 48))
                section.cards.append(card)
                self.cards.append(card)
            self.sections.append(section)
            column.addWidget(section)
            column.addSpacing(32)
        self.nothing = QLabel()
        self._style(self.nothing, lambda: f"font-size:14px; color:{theme.TEXT_3};")
        self.nothing.hide()
        column.addWidget(self.nothing)
        if not self.cards:
            self.nothing.setText(t("No modules are installed."))
            self.nothing.show()
        column.addStretch()
        self.scroll.setWidget(body)
        self.scroll.viewport().installEventFilter(self)
        self.undo_bar = UndoBar(self)
        self.apply_theme()

    def _style(self, widget, make):
        """A stylesheet built from the palette, set now and again after each switch."""
        self._styles.append((widget, make))
        widget.setStyleSheet(make())

    def apply_theme(self):
        """Puts the current palette on what was built once: stylesheets and rendered icons. Painting follows by itself."""
        for widget, make in self._styles:
            widget.setStyleSheet(make())
        self.search_icon.setIcon(QIcon(glyph_pixmap("search", theme.TEXT_3, 16)))
        self.add_all.setIcon(QIcon(glyph_pixmap("plus", theme.ON_ACCENT, 16, 2)))
        self.spark.setPixmap(glyph_pixmap("sparkle", theme.FUN_GOLD, 20))
        self._tone_note(self.note_tone)
        for section in self.sections:
            section.apply_theme()
        self.undo_bar.apply_theme()
        for widget in (self, *self.cards, *self.chips.values()):
            widget.update()

    def _tone_note(self, tone):
        """The line beside the main button: plain, or moss once something is done."""
        self.note_tone = tone
        self.advice_note.setStyleSheet(f"font-size:13px; color:{theme.ACCENT if tone == 'done' else theme.TEXT_2};")

    def _tab_order(self):
        chain = [*self.chips.values(), self.search, self.add_all, self.offer_yes, self.offer_no, *self.cards]
        for first, second in zip(chain, chain[1:]):
            QWidget.setTabOrder(first, second)

    # Host contract --------------------------------------------------------------

    def refresh(self):
        self.enabled = set(self.host.enabled_modules())
        new_user = not (self.enabled & set(self.present))
        self.welcome.setVisible(new_user)
        for chip in self.chips.values():
            chip.set_big(new_user)
        self.multi.setVisible(new_user or not self.scenarios)
        self._sync()

    def caption(self) -> str:
        return t("{added} of {total} modules added", added=len(self.enabled & set(self.present)), total=len(self.present))

    @property
    def new_user(self):
        return self.welcome.isVisibleTo(self)

    # State ------------------------------------------------------------------

    def recommended(self):
        return recommend(self.scenarios, self.present)

    def _sync(self):
        recommended = set(self.recommended())
        for card in self.cards:
            card.set_state(card.key in self.enabled, card.key in recommended, self.scenarios)
        for section in self.sections:
            keys = {card.key for card in section.cards}
            section.count.setText(t("{added} of {total} added", added=len(keys & self.enabled), total=len(keys)))
        waiting = [key for key in self.recommended() if key not in self.enabled]
        self.advice.setVisible(bool(self.scenarios))
        self.add_all.setVisible(bool(waiting))
        if waiting:
            self.add_all.setText(t("Add the recommended module") if len(waiting) == 1
                                 else t("Add the {count} recommended modules", count=len(waiting)))
            titles = [t(study_kit.MODULES[key]["title"]) for key in waiting]
            self.advice_note.setText(join_names(titles))
            self._tone_note("plain")
        elif self.scenarios:
            self.advice_note.setText(t("Everything recommended is in your sidebar ✓"))
            self._tone_note("done")
        if self.isVisible():
            self.host.set_page_caption(self.caption())

    def pick_scenario(self, key, on):
        picked = set(self.scenarios)
        picked.add(key) if on else picked.discard(key)
        self.scenarios = clean_scenarios(picked)
        self.host.save_setting("scenarios", list(self.scenarios))
        self.multi.setVisible(self.new_user or not self.scenarios)
        self._sync()
        if on:
            self._pulse_recommended()
            if not [name for name in self.recommended() if name not in self.enabled]:
                self.maybe_offer()  # Its modules are all in already; the templates may still be wanted.

    def _pulse_recommended(self):
        """Recommended cards nod once, so the eye finds them."""
        for index, card in enumerate(card for card in self.cards if card.recommended and card.isVisible()):
            QTimer.singleShot(index * 50, card, lambda c=card: fun.tween(
                c, 380, lambda x, c=c: (setattr(c, "lift", math.sin(x * math.pi) * .5), c.update()),
                lambda c=c: (setattr(c, "lift", 0.0), c.update())))

    # Toggling ----------------------------------------------------------------

    def cards_for(self, key):
        return [card for card in self.cards if card.key == key]

    def toggle_card(self, card):
        if card.key in self.enabled:
            self.remove_module(card.key, card)
        else:
            self.add_module(card.key, card)

    def add_module(self, key, card=None, quiet=False):
        if key in self.enabled or key not in self.present:
            return
        self.host.set_module_enabled(key, True)
        self.enabled = set(self.host.enabled_modules())
        self._sync()
        card = card or self._visible_card(key)
        if card is not None:
            self.animate_add(card)
        if not quiet:
            title = t(study_kit.MODULES[key]["title"])
            self.host.show_status(t("Added {title} to your sidebar", title=title), 4)
        self.undo_bar.dismiss()

    def animate_add(self, card):
        if fun.reduced() or not card.isVisible():
            return
        card.play_add()

        def launch():  # After the sidebar has laid out its new row.
            if card.isVisible():
                fun.float_text(card, "+1", at=card.toggle_center() - QPointF(0, 14), color=theme.ACCENT, size=18)
                self._fly(card, inward=True)

        QTimer.singleShot(0, launch)

    def remove_module(self, key, card=None):
        if key not in self.enabled:
            return
        order = list(self.host.enabled_modules())
        start = self._sidebar_rect(key)
        self.host.set_module_enabled(key, False)
        self.enabled = set(self.host.enabled_modules())
        self._sync()
        card = card or self._visible_card(key)
        if card is not None and not fun.reduced() and card.isVisible():
            card.play_remove()
            self._fly(card, inward=False, start=start)
        title = t(study_kit.MODULES[key]["title"])
        text = t("Removed {title} from the sidebar. Its data stays.", title=title)
        self.undo_bar.offer(text, lambda: self.restore(key, order))

    def restore(self, key, order):
        """Undo a removal: the module comes back where it was in the sidebar."""
        self.add_module(key, quiet=True)
        current = list(self.host.enabled_modules())
        wanted = [name for name in order if name in current]
        if current != wanted and key in wanted:
            for name in wanted[wanted.index(key) + 1:]:
                self.host.set_module_enabled(name, False)
                self.host.set_module_enabled(name, True)
        self.enabled = set(self.host.enabled_modules())
        self.host.show_status(t("{title} is back.", title=t(study_kit.MODULES[key]["title"])), 4)

    def open_module(self, key):
        self.host.open_module(key)

    def _visible_card(self, key):
        return next((card for card in self.cards_for(key) if card.isVisible()), None)

    # The flight to and from the sidebar ----------------------------------------------

    def _sidebar_rect(self, key):
        window = self.window()
        rows = getattr(self.host, "nav_buttons", None) or {}
        for widget in (rows.get(f"study:{key}"), getattr(self.host, "module_heading", None), rows.get("library")):
            if widget is not None and widget.isVisible() and widget.window() is window and widget.width() > 0:
                return QRectF(QRect(widget.mapTo(window, QPoint(0, 0)), widget.size()))
        return QRectF(16, window.height() * .4, 180, 34)

    def _card_rect(self, card):
        window = self.window()
        return QRectF(QRect(card.mapTo(window, QPoint(0, 0)), card.size())).adjusted(1, 8, -1, -2)

    def _fly(self, card, inward=True, start=None):
        if fun.reduced() or not card.isVisible():
            return
        window = self.window()
        info = study_kit.MODULES[card.key]
        if inward:
            source = self._card_rect(card)
            flyer = Flyer(window, lambda: source, lambda: self._sidebar_rect(card.key), card.key, info.get("glyph", "book"), card.title)
            flyer.run(720)
        else:
            origin = start if start is not None else self._sidebar_rect(card.key)
            flyer = Flyer(window, lambda: origin, lambda: self._card_rect(card), card.key, info.get("glyph", "book"), card.title, inward=False)
            flyer.run(420)

    # Scenarios -----------------------------------------------------------------

    def add_recommended(self):
        waiting = [key for key in self.recommended() if key not in self.enabled]
        if not waiting:
            return
        for key in waiting:
            self.host.set_module_enabled(key, True)
        self.enabled = set(self.host.enabled_modules())
        self._sync()
        for index, key in enumerate(waiting):
            card = self._visible_card(key)
            if card is not None:
                QTimer.singleShot(index * 140, card, lambda c=card: self.animate_add(c))
        self.host.show_status(t("Added {count} modules to your sidebar", count=len(waiting)), 5)
        self.undo_bar.dismiss()
        self.maybe_offer()

    def maybe_offer(self):
        """Once per scenario: offer to start its routes and lists too."""
        offered = set(self.host.setting("library_offered", []) or [])
        fresh = [key for key in self.scenarios if key not in offered and key in STARTERS]
        if not fresh:
            return False
        if self.offer.isVisibleTo(self):  # Still open from an earlier pick: offer both together.
            fresh = clean_scenarios(set(fresh) | set(self.offer_scenarios))
        try:
            missing = missing_starters(self.host.core, fresh, self.enabled)
        except Exception:  # A module mid-update must not break the library.
            return False
        self.host.save_setting("library_offered", sorted(offered | set(fresh)))
        if not missing:
            return False
        self.offer_scenarios, self.offer_pairs = fresh, missing
        self.offer_text.setText(t("Also start {names}?", names=join_names(starter_label(pair) for pair in missing)))
        self.offer.show()
        self.offer_yes.setEnabled(True)
        return True

    def accept_offer(self):
        try:
            made = start_templates(self.host.core, self.offer_scenarios, self.enabled)
        except Exception as error:  # Shown, not raised: the modules were added either way.
            self.host.show_status(str(error), 6)
            made = []
        self.offer.hide()
        if made:
            text = t("Started {names}.", names=join_names(starter_label(pair) for pair in made))
            fun.float_text(self.add_all if self.add_all.isVisible() else self.advice, "✓", color=theme.ACCENT, size=22)
            self.host.roo_say(text, "happy", 4)
        else:
            text = t("You already have these, so nothing new was made.")
        self.host.show_status(text, 6)
        self.advice_note.setText(text)
        self._tone_note("done")
        self.advice.show()
        self.offer_pairs = []
        return made

    def decline_offer(self):
        self.offer.hide()
        self.offer_pairs = []

    # Search and layout -----------------------------------------------------------

    def apply_filter(self, text=None):
        words = (self.search.text() if text is None else text).casefold().split()
        for card in self.cards:
            card._wanted = card.matches(words)
        for section in self.sections:
            section.arrange(max(1, self.columns), force=True)
        hits = sum(card._wanted for card in self.cards)
        if self.cards:
            self.nothing.setText(t("No module matches \"{query}\".", query=self.search.text().strip()))
            self.nothing.setVisible(not hits)

    def visible_cards(self):
        return [card for card in self.cards if getattr(card, "_wanted", True)]

    def _columns_for(self, width):
        return max(1, min(3, (width + 16) // (CARD_MIN_W + 16 + 40)))

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == event.Type.Resize:
            self._relayout()
            self._fit_lede()
        return False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.undo_bar.isVisible():
            self.undo_bar.place()

    def _fit_lede(self):
        """A wrapped label only knows its height once its width is fixed."""
        width = max(240, min(640, self.scroll.viewport().width() - 40))
        if self.lede.width() != width:
            self.lede.setFixedWidth(width)
            self.lede.setFixedHeight(self.lede.heightForWidth(width))

    def showEvent(self, event):
        super().showEvent(event)
        if not self.columns:
            self._relayout()
        self._fit_lede()
        if not self.shown_once:
            self.shown_once = True
            self._tab_order()
            for index, card in enumerate(self.visible_cards()):
                card.fade_in(60 + index * 45)

    def _relayout(self):
        columns = self._columns_for(self.scroll.viewport().width() - 20)
        if columns != self.columns:
            self.columns = columns
            for section in self.sections:
                section.arrange(columns, force=True)

    def hideEvent(self, event):
        self.undo_bar.dismiss()
        super().hideEvent(event)
