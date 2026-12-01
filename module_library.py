"""The module library: where a person picks which modules sit in their sidebar.

Modules are grouped by what people are doing (exams, applications, a thesis...).
A first question, "what are you preparing for?", picks out the modules that help
and offers to add them in one go, and once, to start the matching routes and
lists from their templates. Adding or removing is instant and can be undone:
removing only hides a module, its lists, routes and marks stay in the archive.

Each card opens with a line sketch of the module's real page, all drawn the same
way (a stage line, a stamp card, versions on a line, bars, app tiles with a lock),
that comes alive on hover. The "I'm preparing for…" answers are small secondary
buttons; the scenario pills on the cards are tags and cannot be clicked. Adding
lifts the card and sends a little copy of it flying into the sidebar. Every
effect goes through fun.py, takes its length from theme.MOTION_*, and stops at
its last frame with reduced motion.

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


# --- The header pictures. Every card gets the same kind of drawing: a small line
# sketch of the module's real page, on the same recessed panel, with the same 2px
# round-capped stroke and the same roles for colour: moss for what is done or
# connected, orange for "now", HAIRLINE_STRONG for structure, TEXT_3 for words.
# phase runs 0..1 and loops while the card is hovered; live is False when still.

ART_W = 300  # The widest a drawing gets; it stays centred in a wider card.
ART_PAD_X, ART_PAD_Y = 16, 12  # The same inner padding for every drawing.
STROKE = 2.0


def art_pen(color, width=STROKE, dashed=False):
    pen = QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    if dashed:
        pen.setStyle(Qt.CustomDashLine)
        pen.setDashPattern([2, 2.5])
    return pen


def art_rect(panel: QRectF) -> QRectF:
    """Where a drawing goes inside its panel: padded, and no wider than ART_W."""
    inner = panel.adjusted(ART_PAD_X, ART_PAD_Y, -ART_PAD_X, -ART_PAD_Y)
    if inner.width() > ART_W:
        inner = QRectF(inner.center().x() - ART_W / 2, inner.top(), ART_W, inner.height())
    return inner


def words_line(p, x, y, width, color=None, alpha=.55):
    """A line of text in a sketch: a short rounded bar."""
    p.setPen(art_pen(tint(color or theme.TEXT_3, alpha), 4))
    p.drawLine(QPointF(x + 2, y), QPointF(x + max(2.0, width - 2), y))


def mini_card(p, rect: QRectF, radius=6, outline=None):
    """A card of the real page, shrunk: card fill and a soft outline."""
    p.setPen(art_pen(outline or tint(theme.HAIRLINE_STRONG, .45)))
    p.setBrush(QColor(theme.CARD))
    p.drawRoundedRect(rect, radius, radius)


def stop_dot(p, center, kind, pulse=0.0):
    """A station on a line: "done" (moss), "now" (orange with a halo) or "next" (hollow)."""
    if kind == "now":
        p.setPen(Qt.NoPen)
        p.setBrush(tint(theme.SIGNAL_SOLID, .22 + .12 * (1 - pulse)))
        halo = 8.5 + 2.5 * pulse
        p.drawEllipse(center, halo, halo)
        p.setBrush(QColor(theme.SIGNAL_SOLID))
        p.drawEllipse(center, 5, 5)
    elif kind == "done":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.ACCENT))
        p.drawEllipse(center, 4.5, 4.5)
    else:
        p.setPen(art_pen(theme.HAIRLINE_STRONG))
        p.setBrush(QColor(theme.CARD))
        p.drawEllipse(center, 4, 4)


def check_mark(p, center: QPointF, size, color, width=STROKE):
    path = QPainterPath(center + QPointF(-size * .45, 0))
    path.lineTo(center + QPointF(-size * .1, size * .35))
    path.lineTo(center + QPointF(size * .5, -size * .35))
    p.setPen(art_pen(color, width))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)


def big_number(p, r: QRectF, text, unit, size=30) -> float:
    """A page's big number at the drawing's left, its unit small after it, as on the page. Returns where it ends."""
    p.setFont(fun.font(size, bold=True))
    p.setPen(QColor(theme.TEXT))
    metrics = p.fontMetrics()
    width = metrics.horizontalAdvance(text)
    box = QRectF(r.left(), r.top(), width + 4, r.height())
    p.drawText(box, Qt.AlignLeft | Qt.AlignVCenter, text)
    baseline = r.center().y() + (metrics.ascent() - metrics.descent()) / 2
    p.setFont(fun.font(12))
    p.setPen(QColor(theme.TEXT_3))
    unit_w = p.fontMetrics().horizontalAdvance(unit)
    p.drawText(QPointF(r.left() + width + 4, baseline), unit)
    return r.left() + width + 4 + unit_w + 14


def _pulse(phase, live):
    return (math.sin(phase * math.tau) + 1) / 2 if live else 0.0


def paint_route(p, r, phase, live):
    """The route map: a line of stations, moss up to today's orange stop, a dashed second route above."""
    y = r.top() + 34
    xs = [lerp(r.left() + 8, r.right() - 8, share) for share in (0, .25, .5, .75, 1)]
    now = 2
    # The countdown pill over today's stop, and the second route running off it.
    p.setFont(fun.font(10, bold=True))
    label = t("{days} days", days=12)
    pill_w = p.fontMetrics().horizontalAdvance(label) + 12
    pill = QRectF(xs[now] - pill_w / 2, y - 31, pill_w, 16)
    p.setPen(art_pen(theme.HAIRLINE_STRONG, dashed=True))
    p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(pill.right() + 4, pill.center().y()), QPointF(r.right() - 8, pill.center().y()))
    for share in (.55, .95):
        stop_dot(p, QPointF(lerp(pill.right() + 4, r.right() - 8, share), pill.center().y()), "next")
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.SIGNAL_SOLID))
    p.drawRoundedRect(pill, 8, 8)
    p.setPen(QColor(theme.ON_SIGNAL))
    p.drawText(pill, Qt.AlignCenter, label)
    # The line itself.
    p.setPen(art_pen(theme.HAIRLINE_STRONG))
    p.drawLine(QPointF(xs[now], y), QPointF(xs[-1], y))
    p.setPen(art_pen(theme.ACCENT, 3))
    p.drawLine(QPointF(xs[0], y), QPointF(xs[now], y))
    for index, x in enumerate(xs):
        stop_dot(p, QPointF(x, y), "done" if index < now else "now" if index == now else "next", _pulse(phase, live))
        words_line(p, x - 9, y + 15, 18, theme.SIGNAL if index == now else None, .8 if index == now else .55)


def paint_kaoyan(p, r, phase, live):
    """The sprint page: the big days-to-go number and the five-stage bar, today's stage in orange."""
    left = big_number(p, r, "18", t("days"), 32)
    y = r.center().y() - 4
    xs = [lerp(left + 6, r.right() - 6, share) for share in (0, .25, .5, .75, 1)]
    p.setPen(art_pen(theme.HAIRLINE_STRONG))
    p.drawLine(QPointF(xs[0], y), QPointF(xs[-1], y))
    for index, x in enumerate(xs):
        stop_dot(p, QPointF(x, y), "now" if index == 0 else "next", _pulse(phase, live))
        words_line(p, x - 9, y + 16, 18, theme.SIGNAL if index == 0 else None, .8 if index == 0 else .55)


def paint_stamps(p, r, phase, live):
    """The stamp card: a title, stamps collected so far, and the slot still missing one."""
    width = min(r.width(), 220)
    card = QRectF(r.center().x() - width / 2, r.top(), width, r.height())
    mini_card(p, card, 8)
    words_line(p, card.left() + 10, card.top() + 11, 56)
    for index in range(4):
        center = QPointF(card.right() - 12 - (3 - index) * 12, card.top() + 11)
        if index < 3:
            p.setPen(art_pen(theme.ACCENT, 1.6))
            p.setBrush(Qt.NoBrush)
        else:
            p.setPen(art_pen(theme.HAIRLINE_STRONG, 1.6, dashed=True))
            p.setBrush(Qt.NoBrush)
        p.drawEllipse(center, 4, 4)
    p.setPen(art_pen(tint(theme.HAIRLINE_STRONG, .6), 1.5, dashed=True))
    p.drawLine(QPointF(card.left() + 8, card.top() + 21), QPointF(card.right() - 8, card.top() + 21))
    gap = 6
    slot_w = (card.width() - 16 - gap * 2) / 3
    stamping = (phase * 2) % 1 if live else -1.0
    for index in range(3):
        slot = QRectF(card.left() + 8 + index * (slot_w + gap), card.top() + 27, slot_w, card.height() - 33)
        filled = index < 2 or stamping >= 0
        if index < 2:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.RAISED))
            p.drawRoundedRect(slot, 4, 4)
        else:
            p.setPen(art_pen(theme.HAIRLINE_STRONG, 1.5, dashed=True))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(slot, 4, 4)
        words_line(p, slot.left() + 6, slot.center().y(), slot_w * .38)
        if filled:
            scale = 1.0 if index < 2 else 2 - fun.ease_out_back(min(1.0, stamping * 2.5), 2)
            if index == 2:
                p.save()
                p.setOpacity(p.opacity() * min(1.0, stamping * 5))
            center = QPointF(slot.right() - 12, slot.center().y())
            p.save()
            p.translate(center)
            p.scale(scale, scale)
            p.setPen(art_pen(theme.ACCENT))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(0, 0), 7, 7)
            check_mark(p, QPointF(0, 0), 7, theme.ACCENT, 1.6)
            p.restore()
            if index == 2:
                p.restore()


def paint_versions(p, r, phase, live):
    """The version tree: drafts as cards on a vertical line, newest on top, the next one running off the bottom."""
    width = min(r.width(), 230)
    left = r.center().x() - width / 2
    line_x = left + 6
    p.setPen(art_pen(theme.ACCENT))
    p.drawLine(QPointF(line_x, r.top() - ART_PAD_Y), QPointF(line_x, r.bottom() + ART_PAD_Y))
    p.setFont(fun.font(10, bold=True))
    for index in range(3):
        card = QRectF(left + 20, r.top() + index * 30, width - 20, 24)
        p.save()
        p.setOpacity(p.opacity() * (1, .85, .7)[index])
        mini_card(p, card)
        words_line(p, card.left() + 10, card.center().y(), (86, 70, 78)[index], theme.TEXT_2 if index == 0 else None)
        if index == 0:
            tag = QRectF(card.right() - 34, card.center().y() - 6, 26, 12)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SELECTED))
            p.drawRoundedRect(tag, 6, 6)
            words_line(p, tag.left() + 6, tag.center().y(), 14, theme.ACCENT, .9)
        p.restore()
        center = QPointF(line_x, card.center().y())
        if index == 0:
            glow = _pulse(phase, live)
            p.setPen(Qt.NoPen)
            p.setBrush(tint(theme.ACCENT, .18 + .14 * glow))
            p.drawEllipse(center, 7.5 + 2 * glow, 7.5 + 2 * glow)
        p.setPen(art_pen(theme.CARD))
        p.setBrush(QColor(theme.ACCENT))
        p.drawEllipse(center, 4.5, 4.5)


def paint_report(p, r, phase, live):
    """The year in files: the big count and one-colour bars by kind."""
    left = big_number(p, r, "31", t("files"), 30)
    shares = (1.0, .36, .22, .12)
    gap = r.height() / len(shares)
    label_w = 18
    for index, share in enumerate(shares):
        y = r.top() + gap * (index + .5)
        words_line(p, left, y, label_w)
        start, end = left + label_w + 8, r.right() - 4
        p.setPen(art_pen(theme.HAIRLINE, 6))
        p.drawLine(QPointF(start, y), QPointF(end, y))
        breathe = .94 + .06 * math.sin((phase - index * .12) * math.tau) if live else 1.0
        p.setPen(art_pen(tint(theme.ACCENT, 1.0 if index == 0 else .6), 6))
        p.drawLine(QPointF(start, y), QPointF(start + max(6.0, (end - start) * share * breathe), y))


_APP_GLYPHS = ("chat", "cloud", "note", "calendar", "spark")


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


def draw_lock(p, center: QPointF, color):
    p.setPen(art_pen(color, 1.6))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(center.x() - 4.5, center.y() - 1, 9, 7), 1.5, 1.5)
    shackle = QPainterPath(QPointF(center.x() - 2.8, center.y() - 1))
    shackle.arcTo(QRectF(center.x() - 2.8, center.y() - 6.5, 5.6, 7), 180, -180)
    p.drawPath(shackle)


def paint_apps(p, r, phase, live):
    """Connected apps: the read-only note with its lock, and a row of app tiles, the first one connected."""
    count = 5
    tile, gap = 26.0, 12.0
    width = min(r.width(), max(tile * count + gap * (count - 1), 200))
    left = r.center().x() - width / 2
    note = QRectF(left, r.top(), width, 18)
    mini_card(p, note, 6)
    draw_lock(p, QPointF(note.left() + 12, note.center().y()), theme.ACCENT)
    words_line(p, note.left() + 24, note.center().y(), width * .55)
    row = tile * count + gap * (count - 1)
    x = r.center().x() - row / 2
    joining = int(phase * count * 1.5) % (count + 2) if live else 0
    for index in range(count):
        box = QRectF(x + index * (tile + gap), r.bottom() - tile, tile, tile)
        connected = index == 0 or (live and 0 < index <= joining - 1)
        if connected:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SELECTED))
            p.drawRoundedRect(box, 7, 7)
            p.setPen(art_pen(theme.ACCENT))
        else:
            mini_card(p, box, 7)
            p.setPen(art_pen(theme.TEXT_3, 1.6))
        if index == 0:
            check_mark(p, box.center(), 11, theme.ACCENT)
        else:
            _app_glyph(p, _APP_GLYPHS[index - 1], box)


def paint_any(p, r, phase, live, glyph="book"):
    size = 40
    p.drawPixmap(QRect(int(r.center().x() - size / 2), int(r.center().y() - size / 2), size, size), glyph_pixmap(glyph, theme.TEXT_3, size, 2))


PICTURES = {"timeline": paint_route, "checklist": paint_stamps, "versions": paint_versions, "report": paint_report,
            "connect": paint_apps, "kaoyan": paint_kaoyan}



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

    def go(self, target, ms=None):
        ms = theme.MOTION_FAST if ms is None else ms
        fun.stop(self.animation)
        self.animation = None
        start = self.value

        def step(x):
            self.value = lerp(start, target, fun.ease_out_cubic(x))
            self.owner.update()

        self.animation = fun.tween(self.owner, ms, step)


class ScenarioChip(QWidget):
    """One answer to "I'm preparing for…": a small secondary button that toggles a filter.

    Square-cornered like every button, so it never looks like the scenario pills on
    the cards below, which are tags and cannot be clicked."""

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
        # Room for the check a picked one shows, so picking never changes its size.
        self.setFixedSize(metrics.horizontalAdvance(self.title) + (50 if big else 44), 36 if big else 30)
        self.update()

    def set_checked(self, checked, animate=False):
        if checked == self.checked:
            return
        self.checked = checked
        if animate:
            fun.tween(self, theme.MOTION_SLOW, lambda x: (setattr(self, "pop", .9 + .1 * fun.ease_out_back(x, 3)), self.update()))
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
        radius = theme.RADIUS_SMALL
        if self.checked:
            p.setPen(QPen(tint(theme.ACCENT, .75 + .25 * hover), 1))
            p.setBrush(QColor(theme.SELECTED))
            p.drawRoundedRect(box, radius, radius)
            ink = QColor(theme.ACCENT)
        else:
            p.setPen(QPen(mix(theme.HAIRLINE, theme.HAIRLINE_STRONG, hover), 1))
            p.setBrush(QColor(theme.PRESSED) if self.pressed else mix(theme.CARD, theme.CARD_HOVER, hover))
            p.drawRoundedRect(box, radius, radius)
            ink = mix(theme.TEXT_2, theme.TEXT, hover)
        if self.hasFocus() and self.focusPolicy() != Qt.NoFocus and self.window().isActiveWindow():
            p.setPen(QPen(QColor(theme.FOCUS_RING), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(-1, -1, 1, 1), radius + 1, radius + 1)
        p.setFont(fun.font(14 if self.big else 13))
        if self.checked:
            width = p.fontMetrics().horizontalAdvance(self.title) + 16
            left = box.center().x() - width / 2
            check_mark(p, QPointF(left + 5, box.center().y()), 10, ink, 1.8)
            p.setPen(ink)
            p.drawText(QRectF(left + 16, box.top(), width, box.height()), Qt.AlignLeft | Qt.AlignVCenter, self.title)
        else:
            p.setPen(ink)
            p.drawText(box, Qt.AlignCenter, self.title)


CARD_H = 226  # Two rows of three fit the first screen at 1280x800.
CARD_MIN_W = 240
PICTURE_H = 76
TAG_H = 20


def fly_in_ms():  # Card to sidebar: long enough to follow, well inside a celebration.
    return min(theme.MOTION_CELEBRATE, round(2.5 * theme.MOTION_SLOW))


def fly_out_ms():
    return round(1.5 * theme.MOTION_SLOW)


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
        return QRectF(box.left() + 16, box.top() + 8 + PICTURE_H + 12, 32, 32)

    def toggle_text(self):
        if not self.enabled:
            return t("Add")
        return t("Remove") if self.toggle_hover else t("Added")

    def toggle_rect(self):
        """Not added: a secondary "+ Add" button. Added: a green "Added ✓" pill, the same width."""
        tile = self.tile_rect()
        if self.enabled:
            metrics = QFontMetrics(fun.font(12))
            width = max(metrics.horizontalAdvance(t("Added")) + 14, metrics.horizontalAdvance(t("Remove"))) + 24
            return QRectF(self.box().right() - 16 - width, tile.center().y() - 12, width, 24)
        metrics = QFontMetrics(fun.font(13))
        width = metrics.horizontalAdvance(t("Add")) + 14 + 6 + 24
        return QRectF(self.box().right() - 16 - width, tile.center().y() - 15, width, 30)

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
            fun.tween(self, theme.MOTION_SLOW, lambda x: (setattr(self, "appear", x), self.update()), curve=QEasingCurve.OutCubic)

        QTimer.singleShot(delay_ms, self, go)  # Tied to the card: a card rebuilt away meanwhile is not touched.

    def play_add(self):
        def step(x):
            self.lift = math.sin(x * math.pi) * (1 - x * .3)
            self.check_pop = fun.ease_out_back(min(1.0, x * 1.6), 3)
            self.update()

        fun.tween(self, 2 * theme.MOTION_SLOW, step, lambda: (setattr(self, "lift", 0.0), self.update()))

    def play_remove(self):
        def step(x):
            self.dip = math.sin(x * math.pi)
            self.update()

        fun.tween(self, theme.MOTION_SLOW, step, lambda: (setattr(self, "dip", 0.0), self.update()))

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
        radius = theme.RADIUS
        p.setPen(Qt.NoPen)
        p.setBrush(mix(theme.CARD, theme.CARD_HOVER, hover))
        p.drawRoundedRect(box, radius, radius)
        if theme.is_light() and not self.recommended:
            p.setPen(QPen(QColor(theme.HAIRLINE), 1))  # White on paper needs an edge.
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), radius, radius)
        if self.recommended:
            p.setPen(QPen(tint(theme.ACCENT, .75 + .25 * hover), 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(.7, .7, -.7, -.7), radius, radius)
        if self.hasFocus() and self.window().isActiveWindow():
            p.setPen(QPen(QColor(theme.FOCUS_RING), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(-3, -3, 3, 3), radius + 2, radius + 2)
        self._paint_picture(p, hover)
        self._paint_head(p, hover)
        self._paint_body(p)

    def _paint_picture(self, p, hover):
        """The header drawing, on the same recessed panel for every module."""
        area = self.picture_rect()
        clip = QPainterPath()
        clip.addRoundedRect(area, 10, 10)
        p.save()
        p.setClipPath(clip)
        p.fillRect(area, mix(theme.BG, theme.SUNKEN, .35 + .3 * hover))
        live = self.ticker.timer.isActive()
        phase = (self.ticker.seconds * .45) % 1 if live else 0.0
        painter = PICTURES.get(self.key)
        r = art_rect(area)
        if painter is not None:
            painter(p, r, phase, live)
        else:
            paint_any(p, r, phase, live, self.info.get("glyph", "book"))
        p.restore()

    def _paint_head(self, p, hover):
        tile = self.tile_rect()
        p.setPen(Qt.NoPen)
        p.setBrush(tint(self.color, .16 + .06 * hover))
        p.drawRoundedRect(tile, 9, 9)
        p.drawPixmap(QRectF(tile.center().x() - 9, tile.center().y() - 9, 18, 18).toRect(),
                     glyph_pixmap(self.info.get("glyph", "book"), self.color, 18))
        toggle = self.toggle_rect()
        left = tile.right() + 10
        room = toggle.left() - 8 - left
        p.setFont(fun.font(15))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(left, tile.top(), room, tile.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.title, Qt.ElideRight, int(room)))
        self._paint_toggle(p, toggle)

    def _paint_toggle(self, p, toggle):
        pressed = self.pressed == "toggle"
        if pressed:
            p.save()
            p.translate(toggle.center())
            p.scale(.95, .95)
            p.translate(-toggle.center())
        text = self.toggle_text()
        y = toggle.center().y()
        if not self.enabled:
            # A secondary button: card fill, an outline, square-ish corners.
            p.setPen(QPen(QColor(theme.HAIRLINE_STRONG if self.toggle_hover else theme.HAIRLINE), 1))
            p.setBrush(QColor(theme.PRESSED if pressed else theme.CARD_HOVER if self.toggle_hover else theme.CARD))
            p.drawRoundedRect(toggle.adjusted(.5, .5, -.5, -.5), theme.RADIUS_SMALL, theme.RADIUS_SMALL)
            p.setFont(fun.font(13))
            width = p.fontMetrics().horizontalAdvance(text)
            start = toggle.center().x() - (width + 14 + 6) / 2
            p.setPen(art_pen(theme.TEXT_2, 1.6))
            p.drawLine(QPointF(start + 7, y - 5), QPointF(start + 7, y + 5))
            p.drawLine(QPointF(start + 2, y), QPointF(start + 12, y))
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(start + 20, toggle.top(), width + 2, toggle.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
        else:
            radius = toggle.height() / 2
            p.setFont(fun.font(12))
            width = p.fontMetrics().horizontalAdvance(text)
            if self.toggle_hover:
                # Under the pointer the pill offers the way back out.
                p.setPen(QPen(tint(theme.DANGER, .7), 1))
                p.setBrush(tint(theme.DANGER, .2 if pressed else .1))
                p.drawRoundedRect(toggle.adjusted(.5, .5, -.5, -.5), radius, radius)
                p.setPen(QColor(theme.DANGER))
                p.drawText(toggle, Qt.AlignCenter, text)
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.SELECTED))
                p.drawRoundedRect(toggle, radius, radius)
                start = toggle.center().x() - (width + 14) / 2
                p.setPen(QColor(theme.ACCENT))
                p.drawText(QRectF(start, toggle.top(), width + 2, toggle.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
                # The check after the word, as in "Added ✓", pops when it arrives.
                p.save()
                p.translate(QPointF(start + width + 9, y))
                p.scale(self.check_pop, self.check_pop)
                check_mark(p, QPointF(0, 0), 9, theme.ACCENT, 1.7)
                p.restore()
        if pressed:
            p.restore()

    def _paint_body(self, p):
        box = self.box()
        tile = self.tile_rect()
        text = QRectF(box.left() + 16, tile.bottom() + 8, box.width() - 32, 38)
        p.setFont(fun.font(13))
        p.setPen(QColor(theme.TEXT_2))
        metrics = p.fontMetrics()
        for index, line in enumerate(wrapped(self.summary, metrics, text.width(), 2)):
            p.drawText(QRectF(text.left(), text.top() + index * 19, text.width(), 19), Qt.AlignLeft | Qt.AlignVCenter, line)
        row = QRectF(box.left() + 16, box.bottom() - 12 - TAG_H, box.width() - 32, TAG_H)
        if self.enabled and self.toggle_hover:
            p.setFont(fun.font(12))
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(row, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(
                t("Removing only hides it from the sidebar. Its data stays."), Qt.ElideRight, int(row.width())))
            return
        p.setFont(fun.font(12))
        metrics = p.fontMetrics()
        if self.recommended:
            # "Recommended" sits at the end of the tag row: moss words with a spark, not a tag.
            label = t("Recommended")
            width = metrics.horizontalAdvance(label) + 18
            spot = QRectF(row.right() - width, row.top(), width, row.height())
            p.drawPixmap(QRectF(spot.left(), spot.center().y() - 7, 14, 14).toRect(), glyph_pixmap("sparkle", theme.ACCENT, 14, 2))
            p.setPen(QColor(theme.ACCENT))
            p.drawText(spot.adjusted(18, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, label)
            row.setRight(spot.left() - 8)
        scenarios = [key for key in SCENARIO_KEYS if key in self.info.get("scenarios", ())]
        if not scenarios:
            p.setPen(QColor(theme.TEXT_3))
            p.drawText(row, Qt.AlignLeft | Qt.AlignVCenter, t("Useful any term"))
            return
        names = dict(study_kit.SCENARIOS)
        x = row.left()
        for index, key in enumerate(scenarios):
            # Tags, not buttons: pills with no outline that never react to the pointer.
            label = t(names[key])
            width = metrics.horizontalAdvance(label) + 16
            left = len(scenarios) - index - 1
            more_width = metrics.horizontalAdvance(f"+{left}") + 16 if left else 0
            if x + width + (more_width + 6 if left else 0) > row.right():
                chip = QRectF(x, row.top(), metrics.horizontalAdvance(f"+{left + 1}") + 16, row.height())
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.RAISED))
                p.drawRoundedRect(chip, row.height() / 2, row.height() / 2)
                p.setPen(QColor(theme.TEXT_3))
                p.drawText(chip, Qt.AlignCenter, f"+{left + 1}")
                break
            chip = QRectF(x, row.top(), width, row.height())
            on = key in self.picked
            p.setPen(QPen(tint(theme.ACCENT, .8), 1) if on else Qt.NoPen)
            p.setBrush(QColor(theme.RAISED))
            p.drawRoundedRect(chip.adjusted(.5, .5, -.5, -.5) if on else chip, row.height() / 2, row.height() / 2)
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
        fun.tween(self, theme.MOTION_BASE, self.place)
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
        column.setContentsMargins(0, 4, 0, 0)
        column.setSpacing(8)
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
        column.setSpacing(16)  # Only between what is shown: a hidden row leaves no gap behind.

        # The welcome, for someone whose sidebar has no modules yet.
        self.welcome = QWidget()
        welcome = QVBoxLayout(self.welcome)
        welcome.setContentsMargins(0, 8, 0, 8)
        welcome.setSpacing(8)
        self.headline = QLabel(t("Make the sidebar yours"))
        self._style(self.headline, lambda: f"font-size:26px; color:{theme.TEXT};")
        welcome.addWidget(self.headline)
        self.lede = QLabel(t("Nobody needs every tool. Tell us what you are preparing for and we will pick the modules that help. Add or remove any of them later; removing only hides a module, its data stays."))
        self.lede.setWordWrap(True)
        self._style(self.lede, lambda: f"font-size:14px; color:{theme.TEXT_2};")
        welcome.addWidget(self.lede)
        column.addWidget(self.welcome)

        # "I'm preparing for…", and the search box, with the filters under them.
        asking = QVBoxLayout()
        asking.setSpacing(10)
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
        asking.addLayout(ask)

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
        asking.addWidget(chips)
        column.addLayout(asking)

        # What to do once something is picked. A secondary button: this page has no solid one.
        self.advice = QWidget()
        advice = QHBoxLayout(self.advice)
        advice.setContentsMargins(0, 0, 0, 0)
        advice.setSpacing(12)
        self.add_all = QPushButton()
        self.add_all.setObjectName("libraryAdd")
        self.add_all.setCursor(Qt.PointingHandCursor)
        self._style(self.add_all, lambda: f"QPushButton#libraryAdd {{ font-size:14px; padding:7px 14px; border-color:{theme.HAIRLINE_STRONG}; }}"
                                          f"QPushButton#libraryAdd:hover {{ background:{theme.CARD_HOVER}; }}"
                                          f"QPushButton#libraryAdd:pressed {{ background:{theme.PRESSED}; }}")
        self.add_all.clicked.connect(self.add_recommended)
        advice.addWidget(self.add_all)
        self.advice_note = QLabel()
        advice.addWidget(self.advice_note)
        advice.addStretch()
        column.addWidget(self.advice)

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
        self.add_all.setIcon(QIcon(glyph_pixmap("plus", theme.TEXT_2, 16, 2)))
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
                c, theme.MOTION_SLOW, lambda x, c=c: (setattr(c, "lift", math.sin(x * math.pi) * .5), c.update()),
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

        QTimer.singleShot(0, card, launch)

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
            flyer.run(fly_in_ms())
        else:
            origin = start if start is not None else self._sidebar_rect(card.key)
            flyer = Flyer(window, lambda: origin, lambda: self._card_rect(card), card.key, info.get("glyph", "book"), card.title, inward=False)
            flyer.run(fly_out_ms())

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

    @staticmethod
    def _columns_for(width):
        """Three across from the window's smallest width with the sidebar open (about 800 px here), two below."""
        return 3 if width >= 3 * CARD_MIN_W + 2 * 16 + 28 else 2 if width >= 2 * CARD_MIN_W + 16 else 1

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
