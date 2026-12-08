"""The two palettes, switching between them, and the window following a switch at once."""
from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".vendor"), str(ROOT)]
import theme


class PaletteTests(unittest.TestCase):
    def tearDown(self):
        theme.use("dark")

    def test_both_palettes_name_the_same_tokens(self):
        self.assertEqual(set(theme.DARK), set(theme.LIGHT))

    def test_text_and_colour_stay_readable_on_every_surface(self):
        for name, palette in theme.PALETTES.items():
            for colour in ("TEXT", "TEXT_2", "TEXT_3", "ACCENT", "WARNING", "SIGNAL", "DANGER", *theme.FUN_KEYS):
                for surface in ("BG", "CARD", "CARD_HOVER", "RAISED", "SUNKEN"):
                    with self.subTest(palette=name, colour=colour, surface=surface):
                        self.assertGreaterEqual(theme.contrast(palette[colour], palette[surface]), 4.5)
            self.assertGreaterEqual(theme.contrast(palette["ON_ACCENT"], palette["ACCENT"]), 4.5)
            self.assertGreaterEqual(theme.contrast(palette["FOCUS_RING"], palette["BG"]), 3.0)  # A control's outline.
            self.assertGreaterEqual(theme.contrast(palette["ON_SIGNAL"], palette["SIGNAL_SOLID"]), 4.5)
            self.assertGreaterEqual(theme.contrast(palette["SIGNAL"], palette["SIGNAL_SOFT"]), 4.5)  # The days-left pill.
            self.assertGreaterEqual(theme.contrast(palette["ACCENT"], palette["SELECTED"]), 4.5)  # A moss chip.
            for surface in ("BG", "CARD"):  # An input's edge has to be seen to be an input (WCAG 1.4.11).
                self.assertGreaterEqual(theme.contrast(palette["HAIRLINE_STRONG"], palette[surface]), 3.0)
            # Surfaces step up from the sidebar to the page to a card; in dark a control steps up once more.
            order = ("SUNKEN", "BG", "CARD", "RAISED") if name == "dark" else ("SUNKEN", "BG", "CARD")
            lums = [theme.luminance(palette[key]) for key in order]
            self.assertEqual(lums, sorted(lums))
            self.assertEqual(len(set(lums)), len(lums))

    def test_switching_swaps_every_token_and_tells_listeners(self):
        heard = []
        stop = theme.on_change(heard.append)
        self.addCleanup(stop)
        self.assertTrue(theme.use("light"))
        self.assertEqual((theme.name, theme.BG, theme.FUN_RED), ("light", theme.LIGHT["BG"], theme.LIGHT["FUN_RED"]))
        self.assertEqual(theme.FUN_COLORS[0], theme.LIGHT["ACCENT"])
        self.assertFalse(theme.use("light"))  # No change, no news.
        theme.use("dark")
        self.assertEqual(heard, ["light", "dark"])
        stop()
        theme.use("light")
        self.assertEqual(heard, ["light", "dark"])

    def test_a_saved_playful_colour_follows_the_palette(self):
        stored = theme.DARK["FUN_SKY"]  # As a route was saved.
        theme.use("light")
        self.assertEqual(theme.fun(stored), theme.LIGHT["FUN_SKY"])
        self.assertEqual(theme.fun(theme.LIGHT["FUN_SKY"].lower()), theme.LIGHT["FUN_SKY"])
        self.assertEqual(theme.fun("#123456"), "#123456")  # Someone's own colour stays theirs.
        theme.use("dark")
        self.assertEqual(theme.fun(stored), stored)

    def test_density_and_motion_tokens(self):
        self.addCleanup(theme.set_density, "pointer")
        self.assertEqual((theme.DENSITY, theme.CONTROL_HEIGHT, theme.NAV_ROW), ("pointer", 36, 34))
        self.assertTrue(theme.set_density("touch"))
        self.assertEqual((theme.CONTROL_HEIGHT, theme.CONTROL_SMALL, theme.NAV_ROW), (44, 36, 44))
        self.assertFalse(theme.set_density("touch"))
        self.assertTrue(theme.set_density("anything else"))  # Unknown means a mouse.
        self.assertEqual(theme.DENSITY, "pointer")
        self.assertLess(theme.MOTION_FAST, theme.MOTION_BASE)
        self.assertLess(theme.MOTION_BASE, theme.MOTION_SLOW)
        self.assertLessEqual(theme.MOTION_CELEBRATE, 1600)

    def test_the_digit_font_is_small_and_named_apart(self):
        font = ROOT / "assets" / "fonts" / "RoostfileFigures-Bold.ttf"
        self.assertLess(font.stat().st_size, 100_000)
        self.assertTrue((ROOT / "assets" / "fonts" / "OFL.txt").is_file())  # The license travels with it.
        self.assertIn(b"R\x00o\x00o\x00s\x00t\x00f\x00i\x00l\x00e\x00 \x00F\x00i\x00g\x00u\x00r\x00e\x00s", font.read_bytes())
        self.assertIn("RoostfileFigures-Bold.ttf", (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8"))

    def test_choices(self):
        self.assertEqual(theme.resolve("light"), "light")
        self.assertEqual(theme.resolve("dark"), "dark")
        with patch.object(theme, "system_palette", return_value="light"):
            self.assertEqual(theme.resolve("system"), "light")
            self.assertEqual(theme.resolve("anything else"), "light")


@unittest.skipUnless(__import__("importlib").util.find_spec("PySide6"), "needs Qt")
class FigureFontTests(unittest.TestCase):
    def test_big_numbers_use_the_digit_font_and_fall_back_for_the_rest(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtGui import QFontDatabase, QFontInfo
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        import fun
        self.assertTrue(fun.load_figures())
        self.assertIn(theme.FIGURE_FAMILY, QFontDatabase.families())
        big = fun.figures(88)
        self.assertEqual(big.families()[0], theme.FIGURE_FAMILY)
        self.assertEqual(QFontInfo(big).family(), theme.FIGURE_FAMILY)
        self.assertEqual(big.families()[1:], theme.FONT_FAMILIES)  # Letters and Chinese go on to these.
        self.assertNotIn(theme.FIGURE_FAMILY, fun.figures(13, bold=False).families())  # It only has a bold face.


@unittest.skipUnless(__import__("importlib").util.find_spec("PySide6"), "needs Qt")
class LiveSwitchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import desktop_app as ui
        from demo import prepare_demo
        cls.ui = ui
        cls.app = ui.QApplication.instance() or ui.QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(ui.STYLE)
        prepare_demo(ui.BASE, "en")

    def setUp(self):
        self.window = self.ui.ArchiveWindow(demo=True, language_override="en")
        self.window.setAttribute(self.ui.Qt.WA_DontShowOnScreen, True)
        self.window.show()
        saved = dict(self.window.config)
        self.addCleanup(self.restore, saved)
        # The demo's saved state may hold any appearance from an earlier run; start from dark.
        self.window.set_appearance("dark")

    def restore(self, saved):
        self.window.config.clear()
        self.window.config.update(saved)
        self.window.save_config()
        theme.use("dark")
        self.window.close()
        self.app.setStyleSheet(self.ui.build_style())

    def test_a_choice_in_settings_switches_everything_at_once(self):
        icon_before = self.window.brand_mark.pixmap().toImage()
        self.window.set_appearance("light")
        self.assertEqual(self.window.config["appearance"], "light")
        self.assertEqual(theme.name, "light")
        self.assertIn(theme.LIGHT["BG"], self.app.styleSheet())
        self.assertNotIn(theme.DARK["BG"], self.app.styleSheet())
        self.assertNotEqual(self.window.brand_mark.pixmap().toImage(), icon_before)  # Rendered icons are redone.
        self.window.set_appearance("dark")
        self.assertIn(theme.DARK["BG"], self.app.styleSheet())
        self.assertEqual(self.window.brand_mark.pixmap().toImage(), icon_before)

    def test_following_the_system(self):
        with patch.object(theme, "system_palette", return_value="light"):
            self.window.set_appearance("system")
            self.assertEqual(theme.name, "light")
        with patch.object(theme, "system_palette", return_value="dark"):
            self.window.system_scheme_changed()
            self.assertEqual(theme.name, "dark")
            self.window.set_appearance("light")
            with patch.object(theme, "system_palette", return_value="dark"):
                self.window.system_scheme_changed()  # A fixed choice ignores the system.
            self.assertEqual(theme.name, "light")

    def test_the_stylesheet_has_no_colour_of_its_own(self):
        import re
        self.assertEqual(re.findall(r"#[0-9A-Fa-f]{6}\b", self.ui._QSS), [])
        self.assertEqual(re.findall(r"@[A-Za-z]+", self.ui.build_style()), [])


if __name__ == "__main__":
    unittest.main()
