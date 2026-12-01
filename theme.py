"""Design tokens shared by the stylesheet and custom painting, in a dark and a light palette.

One warm neutral at a few strengths; colour belongs to file covers. Colour has four
meanings only: moss ACCENT for what is selected, to be clicked or done; orange SIGNAL
for "now"; WARNING for heads-up; DANGER for removal. See DESIGN.md.

The tokens are module attributes, and use() swaps them all at once. Code reads
them as ``theme.BG`` when it paints, never copies them at import, so a switch
reaches everything. Whatever caches a colour (a stylesheet, a rendered icon, a
cover) listens with on_change() and rebuilds. No Qt is imported here, so the
study kit's logic can use the colours too.
"""
from __future__ import annotations

# Values that do not change with the palette.
RADIUS = 14  # Cards and panels.
RADIUS_SMALL = 8  # Buttons, inputs, rows, menus, the search box.
RADIUS_FULL = 999  # Pills only (a tag, a count); buttons are never pills.
SPACE = 8  # The spacing unit: gaps and margins are multiples of it.
SPACE_HALF = 4
# The type scale: six sizes and one for display numbers. Two weights only, regular and bold,
# because Microsoft YaHei has no medium and fakes it.
FONT_CAPTION, FONT_META, FONT_BODY, FONT_TITLE, FONT_PAGE, FONT_HERO, FONT_DISPLAY = 12, 13, 14, 16, 20, 28, 88
FONT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Helvetica Neue", "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC"]
FIGURE_FAMILY = "Roostfile Figures"  # assets/fonts: the digits of Inter Display Bold, for big numbers.
MONO_FAMILIES = ["Cascadia Code", "Consolas", "SF Mono", "Menlo", "Noto Sans Mono"]
# Motion: three speeds for browsing and one for "you finished something". Pages use these, not
# their own numbers. Position and size may overshoot a little (OutBack); colour and opacity never do.
# fun.reduced() skips straight to the end whatever the speed.
MOTION_FAST = 120  # Hover, press, a tick in a checkbox.
MOTION_BASE = 180  # A page fading in, a segmented control or the sidebar pill sliding.
MOTION_SLOW = 280  # Deck to row and back, a panel opening, the stage bar moving on a stop.
MOTION_CELEBRATE = 1600  # The longest a celebration may run: a stamp, confetti, a number counting up.
# Density: "pointer" for a mouse, "touch" for a finger (a touch laptop, later an iPad).
# Controls grow from 36 to 44 and sidebar rows from 34 to 44; list rows are 44 either way.
DENSITIES = ("pointer", "touch")
SIZES = {
    "pointer": {"CONTROL_HEIGHT": 36, "CONTROL_SMALL": 28, "NAV_ROW": 34, "LIST_ROW": 44},
    "touch": {"CONTROL_HEIGHT": 44, "CONTROL_SMALL": 36, "NAV_ROW": 44, "LIST_ROW": 52},
}
DENSITY = "pointer"
CONTROL_HEIGHT, CONTROL_SMALL, NAV_ROW, LIST_ROW = 36, 28, 34, 44


def set_density(density) -> bool:
    """Switches the size tokens to "pointer" or "touch". Returns whether anything changed; the caller restyles."""
    global DENSITY
    density = density if density in SIZES else "pointer"
    if density == DENSITY:
        return False
    DENSITY = density
    globals().update(SIZES[density])
    return True


# Each palette names every colour token. TEXT_3 keeps at least 4.5:1 on BG, CARD and
# CARD_HOVER in both; tests/test_theme.py checks the contrast.
DARK = {
    "BG": "#141412",
    "RAISED": "#272723",
    "RAISED_HOVER": "#31312C",
    "SELECTED": "#233028",
    "HAIRLINE": "#2F2F2A",
    "HAIRLINE_STRONG": "#77766C",
    "TEXT": "#F0EDE5",
    "TEXT_2": "#B8B5AC",
    "TEXT_3": "#9C9A91",
    "ACCENT": "#A8D5B5",
    "ON_ACCENT": "#12241A",
    "ACCENT_HOVER": "#BFE3C9",  # The main action under the pointer.
    "WARNING": "#D9B98A",
    # Cards and surfaces. One card style everywhere: CARD fill, RADIUS corners, a
    # hairline only where two cards would otherwise run together.
    "CARD": "#1D1D1A",
    "CARD_HOVER": "#242420",
    "PRESSED": "#191916",  # Briefly, under a pressed row or button.
    "NAV_HOVER": "#1A1A17",
    "FOCUS_RING": "#7FA98B",  # Moss at reduced strength: keyboard focus, the focused search box.
    "SHADOW": "#000000",  # Painted with SHADOW_ALPHA under lifted cards and pills.
    "SELECTION": "#3E5543",  # Selected text in fields.
    "ACCENT_PRESSED": "#95C4A3",  # The main action while pressed.
    "MARK_BG": "#2F4436",  # Behind a matched word in a preview or table.
    # The study kit's playful layer: stamps, confetti and progress. These belong to
    # moments of progress (a list complete, an exam passed), never to browsing chrome.
    # New in the 2026-12 redesign (docs/design/ui-redesign-plan.md).
    "SUNKEN": "#0E0E0C",  # The sidebar: a step below the page, so the content comes first.
    "SIGNAL": "#F2A65A",  # Orange text for "now": the current stage, the days to go. At most two on a screen.
    "SIGNAL_SOLID": "#F2A65A",  # The current stage's dot, the button for today's first thing.
    "ON_SIGNAL": "#2A1705",
    "SIGNAL_SOFT": "#3A2A18",  # Behind today's first thing, and the days-to-go pill.
    "DANGER": "#EE7A70",  # Removing something, or something truly expired.
    "FUN_RED": "#E5675E",
    "FUN_GOLD": "#E9C46A",
    "FUN_SKY": "#8EC5E8",
    "FUN_PINK": "#F2A7C3",
    "FUN_VIOLET": "#B9A3F0",
}
LIGHT = {
    "BG": "#F7F4EC",  # Warm paper.
    "RAISED": "#EEEAE0",
    "RAISED_HOVER": "#E5E0D4",
    "SELECTED": "#DDE9DF",
    "HAIRLINE": "#E3DED2",
    "HAIRLINE_STRONG": "#878275",
    "TEXT": "#1C1D19",
    "TEXT_2": "#4A4943",
    "TEXT_3": "#605F58",
    "ACCENT": "#2F6B46",  # Moss, deep enough to read as text and to carry white type.
    "ON_ACCENT": "#FFFFFF",
    "ACCENT_HOVER": "#285C3C",
    "WARNING": "#7D5513",
    "CARD": "#FFFEFA",
    "CARD_HOVER": "#F4F1E8",
    "PRESSED": "#E9E5DA",
    "NAV_HOVER": "#E9E5DA",
    "FOCUS_RING": "#4F8A61",
    "SHADOW": "#4A4232",
    "SELECTION": "#BFD6C4",
    "ACCENT_PRESSED": "#214D32",
    "MARK_BG": "#D2E4D5",
    "SUNKEN": "#F0ECE2",
    "SIGNAL": "#A8410C",
    "SIGNAL_SOLID": "#C2500F",
    "ON_SIGNAL": "#FFFFFF",
    "SIGNAL_SOFT": "#FBE8D6",
    "DANGER": "#B23A31",
    # The same playful hues, deepened so stamps and lines hold up on paper.
    "FUN_RED": "#B23A31",
    "FUN_GOLD": "#86600F",
    "FUN_SKY": "#23679A",
    "FUN_PINK": "#A23D6B",
    "FUN_VIOLET": "#6D53C4",
}
SHADOW_ALPHAS = {"dark": 0.45, "light": 0.16}
PALETTES = {"dark": DARK, "light": LIGHT}
CHOICES = ("system", "light", "dark")  # What a person can pick in Settings.
FUN_KEYS = ("FUN_RED", "FUN_GOLD", "FUN_SKY", "FUN_PINK", "FUN_VIOLET")

name = "dark"
_listeners = []


def _apply(palette_name):
    global name, SHADOW_ALPHA, FUN_COLORS
    palette = PALETTES[palette_name]
    globals().update(palette)
    name = palette_name
    SHADOW_ALPHA = SHADOW_ALPHAS[palette_name]
    FUN_COLORS = (palette["ACCENT"], *(palette[key] for key in ("FUN_GOLD", "FUN_RED", "FUN_SKY", "FUN_PINK", "FUN_VIOLET")))


_apply("dark")


def use(palette_name) -> bool:
    """Switches every token to "dark" or "light" and tells the listeners. Returns whether anything changed."""
    palette_name = palette_name if palette_name in PALETTES else "dark"
    if palette_name == name:
        return False
    _apply(palette_name)
    for callback in list(_listeners):
        callback(palette_name)
    return True


def on_change(callback):
    """Calls callback(palette name) after each switch. Returns a function that stops it."""
    _listeners.append(callback)
    return lambda: _listeners.remove(callback) if callback in _listeners else None


def is_light() -> bool:
    return name == "light"


def system_palette() -> str:
    """"light" or "dark", as the operating system is set; dark when it cannot say."""
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication
        hints = QGuiApplication.styleHints() if QGuiApplication.instance() else None
        if hints is not None and hints.colorScheme() == Qt.ColorScheme.Light:
            return "light"
    except Exception:  # No Qt, or one too old to know.
        pass
    return "dark"


def resolve(choice) -> str:
    """The palette for a Settings choice: "light", "dark", or "system" (the default)."""
    return choice if choice in PALETTES else system_palette()


def fun(color) -> str:
    """A playful colour in the current palette, given its value in either one.

    Routes and marks store the colour they were given; this keeps a saved dark-palette
    colour readable on paper and the other way round. Anything else is returned as is.
    """
    text = str(color or "").upper()
    for key in FUN_KEYS + ("ACCENT",):
        if text in (DARK[key].upper(), LIGHT[key].upper()):
            return globals()[key]
    return color


def luminance(color) -> float:
    value = str(color).lstrip("#")
    channels = [int(value[index:index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(one, other) -> float:
    high, low = sorted((luminance(one), luminance(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)
