"""Roo's props, celebrations and the hidden cheering a turned-on module can ask for."""
from pathlib import Path
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desktop_app as ui
import character
import roo_props
from assistant import clear_spot
from demo import prepare_demo
from i18n import set_language, t
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest

HEADROOM = 80
PAINTINGS = ("idle", "greet", "busy", "busy-look", "busy-tuck", "done", "found", "read", "tea", "nap", "lifted")


def fake_module(name, state=None, line=None):
    """A study_<key> module that cheers through Roo, standing in for the real kaoyan one."""
    module = types.ModuleType(f"study_{name}")
    module.asked = []
    module.clicked = []
    if state is not None:
        def roo_state(core, today):
            module.asked.append(today)
            return dict(state)
        module.roo_state = roo_state
    if line is not None:
        def roo_click_line(core, today):
            module.clicked.append(today)
            return line
        module.roo_click_line = roo_click_line
    sys.modules[module.__name__] = module
    return module


def painted_box(image):
    """The bounding box of everything not transparent, or None."""
    xs, ys = [], []
    for y in range(image.height()):
        for x in range(image.width()):
            if image.pixelColor(x, y).alpha() > 40:
                xs.append(x)
                ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


class PropTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ui.QApplication.instance() or ui.QApplication([])
        cls.puppet = character.Puppet()

    def prop_alone(self, key, prop):
        """The prop painted on its own, in the painting's own pixels."""
        image = QImage(self.puppet.width + 80, self.puppet.height // 2, QImage.Format_ARGB32)
        image.fill(0)
        p = QPainter(image)
        p.translate(0, HEADROOM)  # The hat reaches above the painting.
        roo_props.paint(p, self.puppet.anchors(key), [prop], still=True)
        p.end()
        box = painted_box(image)
        return box[0], box[1] - HEADROOM, box[2], box[3] - HEADROOM

    def head(self, key):
        """Her head as the painting's own pixels show it: the top, and its width just below the crown."""
        image = self.puppet.paintings[key].convertToFormat(QImage.Format_ARGB32)
        rows = [[x for x in range(image.width()) if image.pixelColor(x, y).alpha() > 120] for y in range(image.height() // 3)]
        top = next(y for y, row in enumerate(rows) if len(row) > 3)
        row = rows[top + 40]
        return top, row[0], row[-1]

    def test_head_props_are_anchored_inside_each_paintings_head(self):
        for key in PAINTINGS:
            with self.subTest(painting=key):
                top, left, right = self.head(key)
                anchors = self.puppet.anchors(key)
                self.assertAlmostEqual(anchors.top, top, delta=2)
                self.assertTrue(left < anchors.cx < right)
                band = self.prop_alone(key, "headband")
                band_middle = (band[0] + band[2]) / 2
                self.assertTrue(left - 10 < band[0] and band_middle < right, band)  # Across her head, tails off to one side.
                self.assertTrue(top < band[1] < top + 80, band)  # On her forehead, not floating above her.
                hat = self.prop_alone(key, "hat")
                hat_middle = (hat[0] + hat[2]) / 2
                self.assertTrue(left < hat_middle < right + 15, hat)
                self.assertGreater(hat[3], top + 15)  # It reaches down onto her head...
                self.assertLess(hat[1], top)  # ...and the board sits above it.

    def test_props_move_with_her_pose(self):
        still = character.Pose(key="idle", before="idle")
        leaning = character.Pose(key="idle", before="idle", sway=.01, nod=.006)
        here = self.puppet.place(still, 107, 40)
        there = self.puppet.place(leaning, 107, 40)
        self.assertGreater(there.x(), here.x())  # The sway carries her head, and the hat with it.
        self.assertGreater(there.y(), here.y())  # So does a nod.

    def render(self, props, clock, still):
        image = QImage(300, 400, QImage.Format_ARGB32)
        image.fill(0)
        p = QPainter(image)
        p.translate(150, 390)
        pose = character.Pose(key="idle", before="idle", clock=clock)
        self.puppet.draw(p, 340, pose, 1.0, props, still, bouncing=True)
        p.end()
        return image

    def test_reduced_motion_draws_the_props_still(self):
        props = ("headband", "cheer", "banner", "hat")
        self.assertEqual(self.render(props, 0.3, True), self.render(props, 2.1, True))
        self.assertNotEqual(self.render(props, 0.3, False), self.render(props, 2.1, False))
        self.assertNotEqual(self.render(props, 0.3, True), self.render((), 0.3, True))

    def test_a_portrait_is_transparent_and_wears_the_hat(self):
        bare = roo_props.portrait(300, (), self.puppet)
        hatted = roo_props.portrait(300, ("hat",), self.puppet)
        self.assertEqual(hatted.height(), 300)
        self.assertEqual(hatted.pixelColor(2, 2).alpha(), 0)
        self.assertEqual(hatted.pixelColor(hatted.width() - 3, hatted.height() // 2).alpha(), 0)
        cloth = roo_props.CLOTH
        dark = sum(1 for y in range(0, 60) for x in range(hatted.width())
                   if hatted.pixelColor(x, y).alpha() > 200 and abs(hatted.pixelColor(x, y).blue() - cloth.blue()) < 40
                   and hatted.pixelColor(x, y).red() < 90)
        self.assertGreater(dark, 150)
        self.assertNotEqual(bare, hatted)


class ClearSpotTests(unittest.TestCase):
    """Where Roo stands so she covers no button: her own spot if it is clear, else the nearest clear one on the screen."""

    area = QRect(0, 0, 1920, 1040)
    home = QRect(1812, 847, 84, 169)  # 24 from the corner, as place_assistant puts her.

    def test_a_clear_spot_is_kept(self):
        self.assertEqual(clear_spot(self.home, [QRect(100, 100, 50, 30)], self.area), self.home.topLeft())

    def test_she_steps_up_past_a_button_in_the_corner(self):
        button = QRect(1780, 960, 120, 36)
        spot = clear_spot(self.home, [button], self.area)
        moved = QRect(spot, self.home.size())
        self.assertFalse(moved.intersects(button.adjusted(-12, -12, 12, 12)))
        self.assertTrue(self.area.contains(moved))
        self.assertEqual(spot.x(), self.home.x())  # Straight up: the corner leaves no room to the right.
        self.assertEqual(moved.bottom(), button.top() - 12 - 1)  # Just far enough.

    def test_two_rows_one_above_the_other_are_both_passed(self):
        rows = [QRect(1600, 1000, 300, 30), QRect(1600, 970, 300, 20)]
        moved = QRect(clear_spot(self.home, rows, self.area), self.home.size())
        self.assertFalse(any(moved.intersects(row) for row in rows))
        self.assertTrue(self.area.contains(moved))

    def test_she_stays_on_the_screen_and_stays_put_when_nothing_is_clear(self):
        self.assertTrue(self.area.contains(QRect(clear_spot(QRect(1900, 1000, 84, 169), [], self.area), self.home.size())))
        self.assertEqual(clear_spot(self.home, [self.area], self.area), self.home.topLeft())


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ui.QApplication.instance() or ui.QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(ui.STYLE)
        prepare_demo(ui.BASE, "zh")

    def setUp(self):
        scratch = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(scratch.cleanup)
        settings = Path(scratch.name) / "ui-state.json"
        settings.write_text('{"greeted": true}', encoding="utf-8")
        window_class = type("RooWindow", (ui.ArchiveWindow,), {"load_config": lambda window: (setattr(window, "config_file", settings), ui.ArchiveWindow.load_config(window))[1]})
        self.window = window_class(demo=True, language_override="zh")  # Its own settings: other runs share the demo's.
        self.addCleanup(self.discard)
        self.window.setAttribute(ui.Qt.WA_DontShowOnScreen, True)
        self.window.show()
        self.assistant = ui.Assistant(Path(scratch.name) / "assistant")
        self.assistant.setAttribute(ui.Qt.WA_DontShowOnScreen, True)
        self.assistant.show()
        self.window.assistant = self.assistant
        self.window.quick = MagicMock()
        self.enabled = []
        patcher = patch.object(self.window, "enabled_modules", side_effect=lambda: list(self.enabled))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.spoken = []
        speaker = patch.object(self.assistant, "say", side_effect=lambda text, seconds=5: self.spoken.append(text))
        speaker.start()
        self.addCleanup(speaker.stop)
        for name in ("study_cheery", "study_quiet", "study_other"):
            self.addCleanup(sys.modules.pop, name, None)

    def discard(self):
        for key in ("roo_said", "roo_hat_off"):
            self.window.config.pop(key, None)
        self.window.save_config()
        self.assistant.close()
        self.assistant.deleteLater()
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        set_language("en")

    def test_with_no_cheering_module_nothing_changes(self):
        self.enabled = ["timeline"]
        self.window.roo_refresh()
        self.assertEqual(self.assistant.props, ())
        self.assertEqual(self.spoken, [])
        self.window.roo_clicked()
        self.window.quick.toggle.assert_called_once()
        menu = self.window.assistant_menu()
        self.assertNotIn(t("Take off the landing hat"), [action.text() for action in menu.actions()])

    def test_only_turned_on_modules_are_asked_and_a_line_is_said_once(self):
        cheery = fake_module("cheery", {"props": ["headband", "banner", "nonsense"], "say": "Good luck to every candidate",
                                        "say_key": "eve-2026", "mood": "excited"})
        other = fake_module("other", {"props": ["hat"], "say": "Landed", "say_key": "x", "mood": "happy"})
        self.enabled = ["cheery"]
        self.window.roo_refresh()
        self.assertEqual(len(cheery.asked), 1)
        self.assertEqual(other.asked, [])
        self.assertEqual(self.assistant.props, ("headband", "banner"))
        self.assertEqual(self.spoken, [t("Good luck to every candidate")])
        self.assertEqual(self.assistant.mood, "excited")
        self.assertIn("eve-2026", self.window.load_config()["roo_said"])
        self.window.roo_refresh()
        self.assertEqual(len(self.spoken), 1)  # The same key is not said twice.
        self.enabled = []
        self.window.roo_refresh()
        self.assertEqual(self.assistant.props, ())

    def test_a_broken_module_is_skipped(self):
        broken = fake_module("quiet")
        broken.roo_state = lambda core, today: 1 / 0
        fake_module("cheery", {"props": ["cheer"], "say": None, "say_key": "", "mood": "idle"})
        self.enabled = ["quiet", "cheery"]
        with patch("traceback.print_exc"):
            self.window.roo_refresh()
        self.assertEqual(self.assistant.props, ("cheer",))

    def test_quiet_with_reduced_motion_but_the_props_stay(self):
        fake_module("cheery", {"props": ["hat"], "say": "Landed", "say_key": "landed", "mood": "happy"})
        self.enabled = ["cheery"]
        self.window.reduced_motion = True
        self.assistant.reduced_motion = True
        self.window.roo_refresh()
        self.assertEqual(self.spoken, [])
        self.assertEqual(self.assistant.props, ("hat",))
        self.assertNotIn("landed", self.window.config.get("roo_said", {}))  # Said later, when she can.

    def test_click_lines_come_at_most_every_twenty_seconds(self):
        cheery = fake_module("cheery", line="You've got this!")
        self.enabled = ["cheery"]
        self.window.roo_clicked()
        self.assertEqual(self.spoken, [t("You've got this!")])
        self.window.quick.toggle.assert_not_called()
        self.window.roo_clicked()
        self.assertEqual(len(self.spoken), 1)
        self.window.quick.toggle.assert_called_once()  # Within 20 seconds a click opens search as before.
        self.window.roo_last_line -= ui.ROO_CLICK_GAP + 1
        self.window.roo_clicked()
        self.assertEqual(len(self.spoken), 2)
        self.assertEqual(len(cheery.clicked), 2)

    def test_the_hat_can_be_taken_off_from_her_menu(self):
        fake_module("cheery", {"props": ["hat", "cheer"], "say": None, "say_key": "", "mood": "idle"})
        self.enabled = ["cheery"]
        self.window.roo_refresh()
        self.assertIn("hat", self.assistant.props)
        menu = self.window.assistant_menu()
        off = next(action for action in menu.actions() if action.text() == t("Take off the landing hat"))
        off.trigger()
        self.assertTrue(self.window.load_config()["roo_hat_off"])
        self.assertEqual(self.assistant.props, ("cheer",))
        menu = self.window.assistant_menu()
        next(action for action in menu.actions() if action.text() == t("Put on the landing hat")).trigger()
        self.assertIn("hat", self.assistant.props)

    def test_a_celebration_plays_around_her_and_closes(self):
        self.window.roo_celebrate("landed")
        celebration = self.assistant.celebration
        self.assertIsNotNone(celebration)
        self.assertTrue(celebration.isVisible())
        self.assertTrue(celebration.testAttribute(ui.Qt.WA_TransparentForMouseEvents))
        self.assertTrue(celebration.geometry().contains(self.assistant.geometry().center()))
        QTest.qWait(round(roo_props.CELEBRATION_SECONDS * 1000) + 400)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertIsNone(self.assistant.celebration)
        self.assertIn("hat", self.assistant.shown_props())  # It ends with the hat on her head.
        self.window.roo_celebrate("cheer")
        self.assertIn("cheer", self.assistant.shown_props())
        self.assistant.celebration.close()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertIsNone(self.assistant.celebration)

    def test_no_celebration_while_away(self):
        self.window.away_until = time.time() + 60
        self.window.roo_celebrate("landed")
        self.assertIsNone(self.assistant.celebration)

    def test_a_portrait_comes_from_the_window(self):
        image = self.window.roo_portrait(240, ["hat", "unknown"])
        self.assertEqual(image.height(), 240)
        self.assertEqual(image.pixelColor(1, 1).alpha(), 0)


if __name__ == "__main__":
    unittest.main()
