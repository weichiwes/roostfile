"""Design tokens shared by the stylesheet and custom painting.

One warm neutral at a few strengths; colour belongs to file covers. ACCENT only
marks what the user selected or matched. See DESIGN.md.
"""

BG = "#0B0C0A"
RAISED = "#171815"
RAISED_HOVER = "#1F201C"
SELECTED = "#1C231D"
HAIRLINE = "#2A2B27"
HAIRLINE_STRONG = "#44453F"
TEXT = "#F0EDE5"
TEXT_2 = "#A9A7A0"
TEXT_3 = "#85837D"
ACCENT = "#C2E0C9"
ON_ACCENT = "#1C2A20"
WARNING = "#D9B98A"
ACCENT_HOVER = "#D5EBDC"  # The main action under the pointer.

# Cards and surfaces. One card style everywhere: CARD fill, RADIUS corners, a
# hairline only where two cards would otherwise run together. TEXT_3 keeps
# at least 4.5:1 on CARD and CARD_HOVER.
CARD = "#141512"
CARD_HOVER = "#1A1B17"
PRESSED = "#10110E"  # Briefly, under a pressed row or button: a little darker than hover.
NAV_HOVER = "#151613"
FOCUS_RING = "#6B8C73"  # Moss at reduced strength: keyboard focus, the focused search box. 5:1 on BG.
SHADOW = "#000000"  # Painted with SHADOW_ALPHA under lifted cards and pills.
SHADOW_ALPHA = 0.45
RADIUS = 12  # Cards, panels, the search box.
RADIUS_SMALL = 8  # Buttons, rows, chips, menus.
SPACE = 8  # The spacing unit: gaps and margins are multiples of it.

FONT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Helvetica Neue", "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC"]
MONO_FAMILIES = ["Cascadia Code", "Consolas", "SF Mono", "Menlo", "Noto Sans Mono"]

# The study kit's playful layer: stamps, confetti and progress. These belong to
# moments of progress (a list complete, an exam passed), never to browsing chrome.
FUN_RED = "#E5675E"
FUN_GOLD = "#E9C46A"
FUN_SKY = "#8EC5E8"
FUN_PINK = "#F2A7C3"
FUN_VIOLET = "#B9A3F0"
FUN_COLORS = (ACCENT, FUN_GOLD, FUN_RED, FUN_SKY, FUN_PINK, FUN_VIOLET)
