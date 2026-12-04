"""The module library: recommendations, template starts, and the page in the window."""
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".vendor"), str(ROOT)]

import module_library as library
import study_kit
from core import ArchiveCore

CJK = re.compile(r"[㐀-鿿]")


def demo_copy(target):
    """The study demo's archive, copied so tests never change the shared one, with no routes or lists yet."""
    from PySide6.QtWidgets import QApplication
    import study_checklist
    from study_demo import prepare_study_demo, study_demo_dir
    QApplication.instance() or QApplication([])
    source = prepare_study_demo(ROOT, "zh")
    folder = study_demo_dir(Path(target), "zh")
    folder.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(source / "archive.sqlite3")) as live, sqlite3.connect(str(folder / "archive.sqlite3")) as copy:
        live.backup(copy)
        for (table,) in copy.execute("SELECT name FROM sqlite_master WHERE type='table'"
                                     " AND (name LIKE 'study_checklist_%' OR name LIKE 'study_timeline_%')").fetchall():
            copy.execute(f"DROP TABLE {table}")
    study_checklist._ready.discard(str(folder / "archive.sqlite3"))
    return folder


def counts(core):
    import study_checklist
    import study_timeline
    study_timeline.ensure_schema(core)
    routes = [route["preset"] for route in study_timeline.routes(core)]
    lists = [entry["template"] for entry in study_checklist.lists(core)]
    return routes, lists


class LogicTests(unittest.TestCase):
    """No window needed."""

    def test_scenarios_are_cleaned_and_kept_in_library_order(self):
        self.assertEqual(library.clean_scenarios(["thesis", "cet", "nope", "cet"]), ["cet", "thesis"])
        self.assertEqual(library.clean_scenarios({"job"}), ["job"])
        self.assertEqual(library.clean_scenarios("cet"), [])
        self.assertEqual(library.clean_scenarios(None), [])

    def test_recommendations_follow_the_scenarios_and_skip_missing_modules(self):
        present = list(study_kit.MODULES)
        self.assertEqual(library.recommend(["cet"], present), ["timeline"])
        self.assertEqual(library.recommend(["kaoyan"], present), ["timeline", "checklist", "versions", "kaoyan"])
        self.assertEqual(library.recommend(["thesis"], present), ["timeline", "checklist", "versions", "connect"])
        self.assertEqual(library.recommend(["thesis"], ["timeline", "versions"]), ["timeline", "versions"])
        self.assertEqual(library.recommend([], present), [])

    def test_starters_are_listed_once_and_only_for_modules_that_are_on(self):
        self.assertEqual(library.starters(["kaoyan"]), [("timeline", "kaoyan"), ("checklist", "kaoyan_retest")])
        self.assertEqual(library.starters(["civil"]),
                         [("timeline", "guokao"), ("timeline", "shengkao"), ("checklist", "civil_review")])
        self.assertEqual(library.starters(["job", "thesis"], {"timeline"}), [("timeline", "zhaopin"), ("timeline", "lunwen")])
        self.assertEqual(library.starters(["finals"]), [])
        # Every starter names a real template.
        import study_checklist
        import study_timeline
        for pairs in library.STARTERS.values():
            for module, template in pairs:
                self.assertIn(template, study_timeline.BUILTINS if module == "timeline" else study_checklist.TEMPLATES)

    def test_wording_is_complete_and_the_code_has_no_chinese(self):
        from tests.test_i18n import translated_strings
        import i18n
        for text in translated_strings("module_library.py"):
            self.assertIn(text, i18n.ZH, text)
        for number, line in enumerate((ROOT / "module_library.py").read_text(encoding="utf-8").splitlines(), 1):
            self.assertIsNone(CJK.search(line), f"line {number}: {line}")


class StartTests(unittest.TestCase):
    """Starting routes and lists from templates, on a copy of the study demo."""

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.folder = demo_copy(cls.scratch.name)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def setUp(self):
        import study_checklist
        import study_timeline
        self.core = ArchiveCore(self.folder)
        study_timeline.ensure_schema(self.core)
        study_checklist.ensure_schema(self.core)
        with self.core._write_lock, self.core._connect() as db:
            db.execute("DELETE FROM study_timeline_routes")
            db.execute("DELETE FROM study_checklist_lists")

    def test_a_scenario_starts_its_templates_once(self):
        both = {"timeline", "checklist"}
        made = library.start_templates(self.core, ["kaoyan"], both)
        self.assertEqual(made, [("timeline", "kaoyan"), ("checklist", "kaoyan_retest")])
        self.assertEqual(counts(self.core), (["kaoyan"], ["kaoyan_retest"]))
        self.assertEqual(library.start_templates(self.core, ["kaoyan"], both), [])
        self.assertEqual(counts(self.core), (["kaoyan"], ["kaoyan_retest"]))

    def test_existing_routes_and_lists_are_not_made_again(self):
        import study_checklist
        import study_timeline
        study_timeline.add_route(self.core, "guokao")
        study_checklist.create_list(self.core, "civil_review")
        archived = study_timeline.add_route(self.core, "lunwen")
        study_timeline.set_archived(self.core, archived)
        self.assertEqual(library.missing_starters(self.core, ["civil", "thesis"], {"timeline", "checklist"}),
                         [("timeline", "shengkao"), ("checklist", "degree")])
        made = library.start_templates(self.core, ["civil", "thesis"], {"timeline", "checklist"})
        self.assertEqual(made, [("timeline", "shengkao"), ("checklist", "degree")])
        routes, lists = counts(self.core)
        self.assertEqual(sorted(routes), ["guokao", "shengkao"])
        self.assertEqual(sorted(lists), ["civil_review", "degree"])

    def test_only_modules_that_are_on_get_templates(self):
        self.assertEqual(library.start_templates(self.core, ["job"], {"timeline"}), [("timeline", "zhaopin")])
        self.assertEqual(counts(self.core), (["zhaopin"], []))

    def test_names_of_what_was_made(self):
        from i18n import set_language
        set_language("zh")
        self.addCleanup(set_language, "en")
        self.assertEqual(library.join_names(library.starter_label(pair) for pair in library.starters(["kaoyan"])),
                         "「考研」线路、「考研复试/调剂」清单")


class PageTests(unittest.TestCase):
    """The library inside the real window, on a copy of the study demo."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import desktop_app as ui
        cls.ui = ui
        cls.app = ui.QApplication.instance() or ui.QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(ui.STYLE)

    def setUp(self):
        import fun
        scratch = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        demo_copy(self.base)
        base_patch = patch.object(self.ui, "BASE", self.base)
        base_patch.start()
        self.addCleanup(base_patch.stop)
        self.addCleanup(fun.set_reduced, False)
        fun.set_reduced(False)

    def open(self, modules=None, size=(1440, 900), reduced=False):
        self.window = self.ui.ArchiveWindow(demo="study", language_override="zh")
        self.addCleanup(self.close_window)
        if modules is not None:
            self.window.save_setting("modules", modules)
        if reduced:
            self.window.set_reduced_motion(True)
        self.window.setAttribute(self.ui.Qt.WA_DontShowOnScreen, True)
        self.window.resize(*size)
        self.window.show()
        self.app.processEvents()
        self.window.roo_say = MagicMock()
        self.window.select_place("library")
        self.app.processEvents()
        self.page = self.window.library
        self.assertIsInstance(self.page, library.LibraryPage)
        return self.page

    def close_window(self):
        from i18n import set_language
        from PySide6.QtCore import QCoreApplication, QEvent
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()
        set_language("en")

    def wait(self, ms):
        from PySide6.QtTest import QTest
        QTest.qWait(ms)

    def card(self, key):
        return next(card for card in self.page.cards if card.key == key and card.isVisible())

    def click_toggle(self, card):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.mouseClick(card, Qt.LeftButton, Qt.NoModifier, card.toggle_rect().center().toPoint())
        self.app.processEvents()

    def flyers(self):
        return self.window.findChildren(library.Flyer)

    def test_cards_are_grouped_and_shared_modules_stay_in_sync(self):
        page = self.open()
        present = [key for key in study_kit.MODULES if key in self.window.study_classes]
        self.assertEqual(page.present, present)
        for section in page.sections:
            expected = [key for key in present if section.key in study_kit.MODULES[key]["groups"]]
            self.assertEqual([card.key for card in section.cards], expected)
        shared = [card for card in page.cards if card.key == "checklist"]
        self.assertGreater(len(shared), 1, "listed under every group it belongs to")
        self.assertTrue(all(card.enabled for card in shared), "the study demo shows every module")
        self.assertEqual(self.window.result_count.text(), f"已添加 {len(present)} / {len(present)} 个模块")
        self.click_toggle(shared[0])
        self.assertFalse(any(card.enabled for card in shared))
        self.assertIn(page.columns, (1, 2, 3))

    def test_missing_page_files_are_not_listed(self):
        with patch.object(study_kit, "MODULES", {**study_kit.MODULES, "ghost": {
                "title": "Ghost", "summary": "Not here", "glyph": "star", "groups": ("exam",), "scenarios": ("cet",)}}):
            page = self.open()
            self.assertNotIn("ghost", [card.key for card in page.cards])
            self.assertNotIn("ghost", library.recommend(["cet"], page.present))

    def test_removing_hides_the_row_keeps_the_data_and_can_be_undone(self):
        import study_checklist
        page = self.open()
        core = self.window.core
        list_id = study_checklist.create_list(core, "job_kit")
        order = self.window.enabled_modules()
        self.assertIn("study:checklist", self.window.nav_buttons)
        card = self.card("checklist")
        self.click_toggle(card)
        self.assertNotIn("checklist", self.window.enabled_modules())
        self.assertNotIn("study:checklist", self.window.nav_buttons)
        self.assertEqual(self.window.config["modules"], [key for key in order if key != "checklist"])
        self.assertIn(list_id, [entry["id"] for entry in study_checklist.lists(core)], "its data stays")
        self.assertTrue(page.undo_bar.isVisible())
        self.assertIn("数据会保留", page.undo_bar.text.text())
        self.assertEqual(self.window.result_count.text(), f"已添加 {len(order) - 1} / {len(order)} 个模块")
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.mouseClick(page.undo_bar.undo, Qt.LeftButton)
        self.app.processEvents()
        self.assertEqual(self.window.enabled_modules(), order, "back where it was")
        self.assertIn("study:checklist", self.window.nav_buttons)
        self.assertFalse(page.undo_bar.isVisible())
        # Add again by the toggle: the row comes back, the list is still there.
        self.click_toggle(card)
        self.click_toggle(card)
        self.assertIn("study:checklist", self.window.nav_buttons)
        self.assertEqual(study_checklist.get_list(core, list_id)["id"], list_id)

    def test_adding_flies_a_card_to_the_sidebar(self):
        page = self.open(modules=[])
        card = self.card("versions")
        self.click_toggle(card)
        self.assertIn("study:versions", self.window.nav_buttons)
        self.assertTrue(card.enabled)
        self.wait(120)
        self.assertEqual(len(self.flyers()), 1)
        self.assertGreater(card.lift, 0)
        self.wait(1000)
        self.assertEqual([flyer for flyer in self.flyers() if flyer.isVisible()], [])
        self.assertEqual(card.lift, 0)

    def test_new_user_sees_the_welcome_and_scenarios_first(self):
        page = self.open(modules=[])
        self.assertEqual(self.window.enabled_modules(), [])
        self.assertTrue(page.new_user)
        self.assertTrue(page.welcome.isVisible())
        self.assertEqual(page.headline.text(), "把侧栏搭成你自己的")
        chip = page.chips["cet"]
        self.assertTrue(chip.big)
        first_card = page.cards[0]
        self.assertLess(chip.mapTo(page, chip.rect().topLeft()).y(), first_card.mapTo(page, first_card.rect().topLeft()).y())
        self.assertFalse(any(card.enabled for card in page.cards))
        self.assertEqual(self.window.result_count.text(), f"已添加 0 / {len(page.present)} 个模块")
        self.assertFalse(page.advice.isVisible(), "nothing to add before a scenario is picked")

    def test_a_scenario_recommends_adds_and_starts_templates_once(self):
        import study_checklist
        import study_timeline
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        page = self.open(modules=[])
        QTest.mouseClick(page.chips["kaoyan"], Qt.LeftButton)
        self.app.processEvents()
        self.assertEqual(self.window.config["scenarios"], ["kaoyan"])
        recommended = library.recommend(["kaoyan"], page.present)
        self.assertEqual({card.key for card in page.cards if card.recommended}, set(recommended))
        self.assertTrue(page.add_all.isVisible())
        self.assertEqual(page.add_all.text(), f"添加推荐的 {len(recommended)} 个模块")
        QTest.mouseClick(page.add_all, Qt.LeftButton)
        self.app.processEvents()
        self.assertEqual(self.window.enabled_modules(), recommended)
        self.assertFalse(page.add_all.isVisible())
        self.assertTrue(page.offer.isVisible())
        self.assertIn("「考研」线路", page.offer_text.text())
        QTest.mouseClick(page.offer_yes, Qt.LeftButton)
        self.app.processEvents()
        core = self.window.core
        self.assertEqual([route["preset"] for route in study_timeline.routes(core)], ["kaoyan"])
        self.assertEqual([entry["template"] for entry in study_checklist.lists(core)], ["kaoyan_retest"])
        self.assertIn("已建好", page.advice_note.text())
        # The offer comes once: removing and adding again offers nothing, and nothing doubles.
        for key in recommended:
            self.window.set_module_enabled(key, False)
        page.refresh()
        page.add_recommended()
        self.assertFalse(page.offer.isVisible())
        self.assertEqual(library.start_templates(core, ["kaoyan"], set(recommended)), [])
        self.assertEqual(len(study_timeline.routes(core)), 1)
        self.assertEqual(len(study_checklist.lists(core)), 1)
        # A fresh window remembers the scenario.
        self.assertEqual(library.clean_scenarios(self.window.setting("scenarios")), ["kaoyan"])

    def test_a_scenario_whose_modules_are_in_still_offers_its_templates(self):
        import study_timeline
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        page = self.open()  # The study demo has every module on.
        QTest.mouseClick(page.chips["cet"], Qt.LeftButton)
        self.app.processEvents()
        self.assertFalse(page.add_all.isVisible())
        self.assertIn("推荐的模块都已在侧栏", page.advice_note.text())
        self.assertTrue(page.offer.isVisible())
        QTest.mouseClick(page.offer_no, Qt.LeftButton)
        self.app.processEvents()
        self.assertFalse(page.offer.isVisible())
        self.assertEqual(study_timeline.routes(self.window.core), [], "declining makes nothing")
        QTest.mouseClick(page.chips["cet"], Qt.LeftButton)
        QTest.mouseClick(page.chips["cet"], Qt.LeftButton)
        self.app.processEvents()
        self.assertFalse(page.offer.isVisible(), "offered once")

    def test_reduced_motion_toggles_without_effects(self):
        page = self.open(modules=[], reduced=True)
        card = self.card("timeline")
        self.click_toggle(card)
        self.assertTrue(card.enabled)
        self.assertEqual(self.flyers(), [])
        self.assertEqual((card.lift, card.appear), (0.0, 1.0))
        self.click_toggle(card)
        self.assertFalse(card.enabled)
        self.assertEqual(self.flyers(), [])
        self.assertEqual(card.dip, 0.0)
        self.assertTrue(page.undo_bar.isVisible())

    def test_search_filters_by_title_and_summary(self):
        page = self.open(size=(1100, 700))
        page.search.setText("族谱")
        self.app.processEvents()
        shown = {card.key for card in page.cards if card.isVisible()}
        self.assertEqual(shown, {"versions"})
        page.search.setText("地铁")  # From the summary of the routes module.
        self.app.processEvents()
        self.assertEqual({card.key for card in page.cards if card.isVisible()}, {"timeline"})
        self.assertFalse(page.nothing.isVisible())
        page.search.setText("zzz")
        self.app.processEvents()
        self.assertEqual([card for card in page.cards if card.isVisible()], [])
        self.assertTrue(page.nothing.isVisible())
        self.assertFalse(any(section.isVisible() for section in page.sections))
        page.search.clear()
        self.app.processEvents()
        self.assertEqual(sum(card.isVisible() for card in page.cards), len(page.cards))

    def test_keyboard_moves_through_cards_and_toggles(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        page = self.open(modules=[])
        first, second = page.cards[0], page.cards[1]
        self.assertEqual(first.focusPolicy(), Qt.StrongFocus)
        QTest.keyClick(first, Qt.Key_Space)
        self.app.processEvents()
        self.assertTrue(first.enabled)
        self.assertIs(first.nextInFocusChain(), second, "Tab goes from card to card")
        QTest.keyClick(second, Qt.Key_Return)
        self.app.processEvents()
        self.assertTrue(second.enabled)
        QTest.keyClick(page.chips["cet"], Qt.Key_Space)
        self.app.processEvents()
        self.assertIn("cet", page.scenarios)

    def test_switching_to_light_and_back_restyles_what_was_built_once(self):
        import theme
        page = self.open(modules=[])
        saved = self.window.config.get("appearance")
        self.addCleanup(theme.use, "dark")
        self.addCleanup(lambda: self.window.save_setting("appearance", saved) if saved else self.window.config.pop("appearance", None))
        card = self.card("timeline")
        self.assertIn(theme.DARK["TEXT"], page.headline.styleSheet())
        self.assertIn(theme.DARK["RAISED_HOVER"], page.undo_bar.styleSheet())
        self.assertIn(theme.DARK["PRESSED"], page.add_all.styleSheet())
        self.assertEqual(card.color, theme.DARK["FUN_SKY"])
        self.window.set_appearance("light")
        self.app.processEvents()
        self.assertEqual(theme.name, "light")
        self.assertIn(theme.LIGHT["TEXT"], page.headline.styleSheet())
        self.assertIn(theme.LIGHT["TEXT_3"], page.sections[0].count.styleSheet())
        self.assertIn(theme.LIGHT["CARD"], page.undo_bar.styleSheet())
        self.assertIn(theme.LIGHT["PRESSED"], page.add_all.styleSheet())
        self.assertIn(theme.LIGHT["TEXT_2"], page.advice_note.styleSheet())
        self.assertEqual(card.color, theme.LIGHT["FUN_SKY"])
        self.assertEqual(library.module_color("checklist"), theme.LIGHT["FUN_RED"])
        page.toggle_card(card)
        self.wait(80)
        flyers = self.flyers()
        self.assertTrue(flyers)
        self.assertEqual(flyers[0].color, theme.LIGHT["FUN_SKY"])
        grabbed = card.grab().toImage()
        self.assertGreater(grabbed.pixelColor(card.width() // 2, card.height() - 6).lightness(), 200, "a paper card, not a dark one")
        self.window.set_appearance("dark")
        self.app.processEvents()
        self.assertIn(theme.DARK["TEXT"], page.headline.styleSheet())
        self.assertIn(theme.DARK["RAISED_HOVER"], page.undo_bar.styleSheet())
        self.assertEqual(card.color, theme.DARK["FUN_SKY"])

    def test_icons_are_drawn_in_the_current_palette(self):
        import theme
        self.addCleanup(theme.use, "dark")
        dark = library.glyph_pixmap("route").toImage()
        theme.use("light")
        light = library.glyph_pixmap("route").toImage()
        self.assertNotEqual(dark, light, "the default colour is read when drawing, not at import")

    def test_columns_follow_the_width(self):
        page = self.open(size=(1100, 700))
        self.assertEqual(page.columns, 3, "three across from the smallest window")
        self.window.resize(1440, 900)
        self.app.processEvents()
        self.assertEqual(page.columns, 3)
        self.assertEqual(page._columns_for(700), 2)
        self.assertEqual(page._columns_for(400), 1)

    def test_the_first_screen_shows_six_cards(self):
        page = self.open(size=(1280, 800))
        self.wait(50)
        viewport = page.scroll.viewport()
        whole = [card for card in page.cards if card.isVisible()
                 and viewport.rect().contains(card.mapTo(viewport, card.rect().topLeft()))
                 and viewport.rect().contains(card.mapTo(viewport, card.rect().bottomRight()))]
        self.assertGreaterEqual(len(whole), 6)

    def test_filters_are_buttons_tags_are_pills_and_nothing_is_solid(self):
        from PySide6.QtWidgets import QPushButton
        page = self.open(modules=["timeline"])
        page.pick_scenario("kaoyan", True)
        self.app.processEvents()
        self.assertEqual([b for b in page.findChildren(QPushButton) if b.objectName() in ("primary", "signal")], [],
                         "no solid button on this page")
        chip = page.chips["cet"]
        self.assertEqual(chip.focusPolicy(), library.Qt.StrongFocus)
        self.assertLessEqual(chip.height(), 36)
        added, waiting = self.card("timeline"), self.card("versions")
        self.assertTrue(added.enabled)
        self.assertFalse(waiting.enabled)
        pill, button = added.toggle_rect(), waiting.toggle_rect()
        self.assertLess(pill.height(), button.height(), "added is a slim pill, not a button")
        self.assertEqual(added.toggle_text(), "已添加")
        self.assertEqual(waiting.toggle_text(), "添加")

    def test_every_module_has_a_header_drawing_in_both_palettes(self):
        import theme
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QPainter
        self.addCleanup(theme.use, theme.name)
        self.assertEqual(set(library.PICTURES), set(study_kit.MODULES))
        for palette in ("light", "dark"):
            theme.use(palette)
            for key, painter in library.PICTURES.items():
                for live, phase in ((False, 0.0), (True, .3), (True, .8)):
                    with self.subTest(palette=palette, module=key, live=live, phase=phase):
                        image = QImage(300, 80, QImage.Format_ARGB32)
                        image.fill(0)
                        p = QPainter(image)
                        p.setRenderHint(QPainter.Antialiasing)
                        painter(p, library.art_rect(QRectF(0, 0, 300, 80)), phase, live)
                        p.end()
                        inked = sum(image.pixelColor(x, y).alpha() > 0 for x in range(0, 300, 4) for y in range(0, 80, 4))
                        self.assertGreater(inked, 40)

    def test_motion_comes_from_the_theme(self):
        import theme
        self.assertLessEqual(library.fly_in_ms(), theme.MOTION_CELEBRATE)
        with patch.object(theme, "MOTION_SLOW", 100):
            self.assertEqual(library.fly_out_ms(), 150)


if __name__ == "__main__":
    unittest.main()
