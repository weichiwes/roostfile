"""Kaoyan sprint: timetable, countdown, the bag, shelves, scores, landing, Roo, and the page."""
from datetime import date, datetime
from pathlib import Path
import random
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import ArchiveCore
import study_kaoyan as logic
import study_timeline
import study_checklist
from words_kaoyan import WORDS

TODAY = date(2026, 11, 30)


def demo_folder():
    """The study demo's archive, made once."""
    import desktop_app as ui
    from study_demo import prepare_study_demo, study_demo_dir
    ui.QApplication.instance() or ui.QApplication([])
    prepare_study_demo(ui.BASE, "zh")
    return study_demo_dir(ui.BASE, "zh")


class Archive(unittest.TestCase):
    """A throwaway archive (or a copy of the study demo) with today pinned."""

    demo = False

    def setUp(self):
        logic.TODAY = TODAY
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        if self.demo:
            shutil.copytree(demo_folder(), self.folder / "archive")
        self.core = ArchiveCore(self.folder / "archive")
        self.addCleanup(self.core.close)
        logic.ensure_schema(self.core)

    def tearDown(self):
        logic.TODAY = None


class TimetableTests(Archive):
    def test_the_class_of_2027_timetable(self):
        setup = logic.settings(self.core)
        self.assertEqual((setup["day1"], setup["day2"], setup["cycle"]), ("2026-12-19", "2026-12-20", "Class of 2027"))
        days = logic.timetable(setup)
        self.assertEqual([day["date"] for day in days], [date(2026, 12, 19), date(2026, 12, 20)])
        sessions = [(s["slot"], s["subject"], f"{s['start']:%m-%d %H:%M}", f"{s['end']:%H:%M}") for day in days for s in day["sessions"]]
        self.assertEqual(sessions, [("politics", "Politics", "12-19 08:30", "11:30"), ("foreign", "English I", "12-19 14:00", "17:00"),
                                    ("course1", "Mathematics I", "12-20 08:30", "11:30"), ("course2", "408 Computer science", "12-20 14:00", "17:00")])
        setup = logic.save_settings(self.core, subjects={"foreign": "English II", "course1": "Own subject one", "course2": "信号与系统"},
                                    day3=True, day3_subject="建筑设计", day3_hours=6)
        days = logic.timetable(setup)
        self.assertEqual(len(days), 3)
        third = days[2]["sessions"][0]
        self.assertEqual((third["subject"], f"{third['start']:%m-%d %H:%M}", f"{third['end']:%H:%M}"), ("建筑设计", "12-21 08:30", "14:30"))
        self.assertEqual(days[1]["sessions"][1]["subject"], "信号与系统")
        # Another cycle: the second day follows the first.
        setup = logic.save_settings(self.core, day1="2027-12-25", day2="2027-12-01", cycle="2028 届")
        self.assertEqual([day.isoformat() for day in logic.exam_days(setup)], ["2027-12-25", "2027-12-26", "2027-12-27"])

    def test_countdown_edges(self):
        setup = logic.settings(self.core)

        def at(moment):
            where = logic.phase(setup, moment)
            return where["phase"], where["days"], (where["session"] or {}).get("slot"), where["state"], where["seconds"]

        self.assertEqual(at(date(2026, 11, 30))[:2], ("before", 19))
        self.assertEqual(at(date(2026, 12, 18))[:2], ("eve", 1))
        self.assertEqual(at(datetime(2026, 12, 19, 7, 0)), ("exam", 0, "politics", "next", 5400))
        self.assertEqual(at(datetime(2026, 12, 19, 9, 0)), ("exam", 0, "politics", "now", 9000))
        self.assertEqual(at(datetime(2026, 12, 19, 12, 0)), ("exam", 0, "foreign", "next", 7200))
        self.assertEqual(at(datetime(2026, 12, 19, 17, 30))[2:4], ("course1", "next"))  # Tomorrow morning.
        self.assertEqual(at(datetime(2026, 12, 20, 16, 59, 30)), ("exam", -1, "course2", "now", 30))
        self.assertEqual(at(datetime(2026, 12, 20, 17, 0))[0], "after")
        self.assertEqual(at(date(2027, 1, 5))[0], "after")
        setup = logic.save_settings(self.core, day3=True)
        self.assertEqual(logic.phase(setup, datetime(2026, 12, 20, 18, 0))["session"]["slot"], "course3")
        logic.land(self.core)
        self.assertEqual(logic.phase(logic.settings(self.core), datetime(2026, 12, 19, 9, 0))["phase"], "landed")


class BringTests(Archive):
    def test_the_bag(self):
        rows = logic.items(self.core)
        self.assertEqual([row["label"] for row in rows], list(logic.BRING))
        self.assertTrue(all(label in WORDS for label in logic.BRING))
        logic.tick(self.core, rows[0]["id"])
        logic.tick(self.core, rows[1]["id"])
        self.assertEqual(sum(row["checked"] for row in logic.items(self.core)), 2)
        extra = logic.add_item(self.core, "眼镜")
        self.assertIsNone(logic.add_item(self.core, "   "))
        logic.rename_item(self.core, rows[2]["id"], "HB 铅笔（考点要求）")
        logic.remove_item(self.core, rows[3]["id"])
        labels = [row["label"] for row in logic.items(self.core)]
        self.assertIn("眼镜", labels)
        self.assertIn("HB 铅笔（考点要求）", labels)
        self.assertNotIn(logic.BRING[3], labels)
        logic.reset_items(self.core)  # Day two: everything unpacked again, nothing lost.
        self.assertTrue(all(not row["checked"] for row in logic.items(self.core)))
        logic.restore_items(self.core)
        self.assertIn(logic.BRING[3], [row["label"] for row in logic.items(self.core)])
        self.assertEqual(extra, next(row["id"] for row in logic.items(self.core) if row["label"] == "眼镜"))
        logic.ensure_schema(self.core)  # Not seeded twice.
        self.assertEqual(len(logic.items(self.core)), len(logic.BRING) + 2)


class ShelfTests(Archive):
    demo = True

    def test_shelves_on_the_study_demo(self):
        found = {shelf["key"]: shelf for shelf in logic.shelves(self.core)}
        politics = found["politics"]["groups"]
        self.assertEqual(politics[0]["keyword"], "肖四")
        names = [(item["name"], item["older"]) for item in politics[0]["files"]]
        self.assertEqual(names[0], ("肖四_2027版.pdf", False))  # The newest edition first...
        self.assertIn(("肖四_2026版.pdf", True), names)  # ...older ones marked...
        self.assertIn(("肖四(1).pdf", True), names)  # ...even a copy whose year is only in its text.
        self.assertTrue(politics[0]["files"][0]["newest"])
        cs = [item["name"] for group in found["cs408"]["groups"] for item in group["files"]]
        self.assertEqual(cs, ["王道操作系统讲义_扫描版.pdf"])
        english = [item["name"] for group in found["english"]["groups"] for item in group["files"]]
        self.assertFalse(any("六级" in name for name in english))  # CET papers are not kaoyan English.
        self.assertEqual(found["own"]["groups"], [])
        setup = logic.save_settings(self.core, own_keywords=["复试分数线"])
        own = logic.shelves(self.core, setup)[-1]
        self.assertEqual([item["name"] for group in own["groups"] for item in group["files"]], ["历年复试分数线.csv"])

    def test_score_table_from_the_archive(self):
        from core import read_table
        tables = logic.score_tables(self.core)
        self.assertEqual([row["name"] for row in tables], ["历年复试分数线.csv"])
        lines = logic.table_lines(read_table(tables[0]["path"], ".csv"))
        self.assertEqual(lines[0], {"school": "北京某大学", "major": "计算机技术", "year": 2026, "value": 338})


class ScoreTests(Archive):
    def test_scores_and_gaps(self):
        summary = logic.score_summary(logic.settings(self.core))
        self.assertIsNone(summary["total"])
        setup = logic.save_settings(self.core, scores={"politics": 62, "foreign": 38, "course1": 101, "course2": 160},
                                    target={"retest_total": 338, "national_total": 273, "national_100": 41, "national_150": 62})
        summary = logic.score_summary(setup)
        self.assertEqual(summary["total"], 62 + 38 + 101 + 150)  # Capped at full marks.
        self.assertEqual(summary["full_total"], 500)
        gaps = {row["slot"]: row["gap"] for row in summary["rows"]}
        self.assertEqual(gaps, {"politics": 21, "foreign": -3, "course1": 39, "course2": 88})
        self.assertEqual((summary["retest_gap"], summary["national_gap"]), (13, 78))
        setup = logic.save_settings(self.core, scores={"course2": 70})
        self.assertEqual(logic.score_summary(setup)["retest_gap"], -67)
        table = [["院校", "专业", "2024", "2025", "2026"], ["某大学", "法学", "350", "345", "-"], ["某大学", "金融", "360", "355", "352"]]
        self.assertEqual(logic.table_lines(table), [{"school": "某大学", "major": "金融", "year": 2026, "value": 352}])
        self.assertEqual(logic.table_lines([["专业", "复试线"], ["计算机", "330"]]), [{"school": "", "major": "计算机", "year": None, "value": 330}])
        self.assertEqual(logic.table_lines([["a", "b"]]), [])


class LandingAndRooTests(Archive):
    def test_landing_and_undo(self):
        record = logic.land(self.core, " 北京某大学 ", "计算机技术", date(2027, 4, 2))
        self.assertEqual(record, {"date": "2027-04-02", "school": "北京某大学", "major": "计算机技术"})
        state = logic.roo_state(self.core, date(2027, 4, 2))
        self.assertEqual((state["props"], state["say_key"], state["mood"]), (["hat"], "kaoyan-landed-2027-04-02", "excited"))
        self.assertIn(logic.roo_click_line(self.core, date(2027, 4, 3), random.Random(1)), logic.LINES["landed"])
        logic.unland(self.core)
        self.assertIsNone(logic.settings(self.core)["landed"])
        self.assertNotIn("hat", logic.roo_state(self.core, date(2027, 4, 3))["props"])

    def test_the_season_in_stages(self):
        setup = logic.settings(self.core)
        stage = lambda moment, now=setup: logic.stage(now, moment)
        self.assertEqual(stage(datetime(2026, 11, 30, 9)), "sprint")
        self.assertEqual(stage(datetime(2026, 12, 18, 21)), "sprint")  # The eve still needs the to-do list and the bag.
        self.assertEqual(stage(datetime(2026, 12, 19, 7)), "exam")
        self.assertEqual(stage(datetime(2026, 12, 20, 16, 59)), "exam")
        self.assertEqual(stage(datetime(2026, 12, 20, 17)), "waiting")
        self.assertEqual(logic.scores_day(setup), (date(2027, 2, 25), False))
        self.assertEqual(stage(datetime(2027, 2, 24, 23)), "waiting")
        self.assertEqual(stage(datetime(2027, 2, 25, 8)), "retest")  # The guess passes: scores are surely out by then.
        setup = logic.save_settings(self.core, score_day="2027-02-20")
        self.assertEqual(logic.scores_day(setup), (date(2027, 2, 20), True))
        self.assertEqual(stage(datetime(2027, 2, 20, 8), setup), "retest")
        setup = logic.save_settings(self.core, score_day="", scores_out=True)
        self.assertEqual(stage(datetime(2027, 1, 5), setup), "retest")  # "Scores are out", said by the person.
        setup = logic.save_settings(self.core, scores_out=False)
        logic.land(self.core, on=date(2027, 4, 2))
        self.assertEqual(stage(datetime(2027, 4, 2), logic.settings(self.core)), "landed")
        # The offer is a retest-stage thing: nothing before it mentions landing.
        for key in ("sprint", "exam", "waiting"):
            self.assertNotIn("landing", logic.STAGE_SECTIONS[key])
        self.assertEqual([key for key, _ in logic.STAGES], list(logic.STAGE_SECTIONS))

    def test_what_to_do_before_the_exam(self):
        setup = logic.settings(self.core)
        rows = logic.todo(setup, date(2026, 11, 30))
        states = {row["key"]: row["state"] for row in rows}
        self.assertEqual(states, {"ticket": "later", "site": "now", "clock": "later", "visit": "later", "bag": "later"})
        self.assertEqual(rows[0]["key"], "site")  # What can be done now comes first.
        self.assertEqual([row["key"] for row in rows if row["state"] == "later"], ["clock", "ticket", "visit", "bag"])
        self.assertEqual(next(row for row in rows if row["key"] == "ticket")["opens"], date(2026, 12, 10))
        rows = logic.todo(setup, date(2026, 12, 18))
        states = {row["key"]: row["state"] for row in rows}
        self.assertEqual((states["ticket"], states["visit"], states["site"]), ("now", "now", "late"))
        self.assertEqual(rows[0]["key"], "site")  # Late goes on top.
        setup = logic.tick_todo(self.core, "site")
        setup = logic.tick_todo(self.core, "ticket")
        rows = logic.todo(setup, date(2026, 12, 18))
        self.assertEqual({row["key"] for row in rows[-2:]}, {"ticket", "site"})  # Done goes to the bottom.
        self.assertEqual({row["state"] for row in rows[-2:]}, {"done"})
        setup = logic.tick_todo(self.core, "site", False)
        self.assertEqual(logic.settings(self.core)["todo_done"], ["ticket"])
        for key, title, words, _, _ in logic.TODO:
            self.assertIn(title, WORDS)
            self.assertIn(words, WORDS)

    def test_roo_across_the_season(self):
        def state(moment):
            found = logic.roo_state(self.core, moment)
            self.assertIn(found["say"], WORDS)
            return found["props"], found["say_key"], found["say"]

        self.assertEqual(state(date(2026, 10, 1))[:2], ([], "kaoyan-daily-2026-10-01"))
        self.assertEqual(state(date(2026, 11, 19)), (["headband"], "kaoyan-countdown-30-2026-12-19", logic.LINES["countdown"][30]))
        self.assertEqual(state(date(2026, 12, 9))[2], logic.LINES["countdown"][10])
        self.assertEqual(state(date(2026, 12, 16))[2], logic.LINES["countdown"][3])
        props, key, say = state(date(2026, 12, 17))
        self.assertEqual((props, key), (["headband"], "kaoyan-daily-2026-12-17"))
        props, key, say = state(date(2026, 12, 18))
        self.assertEqual((props, key), (["headband", "banner"], "kaoyan-eve-2026-12-18"))
        self.assertIn(say, logic.LINES["eve"])
        self.assertEqual(state(date(2026, 12, 19))[:2], (["headband", "banner", "cheer"], "kaoyan-exam-2026-12-19"))
        self.assertEqual(state(datetime(2026, 12, 19, 9, 0)), (["headband", "banner", "cheer"], "kaoyan-exam-politics-2026-12-19",
                                                               logic.LINES["session"]["politics"]))
        self.assertEqual(state(datetime(2026, 12, 20, 15, 0))[1:], ("kaoyan-exam-course2-2026-12-20", logic.LINES["session"]["course2"]))
        self.assertEqual(state(datetime(2026, 12, 20, 18, 0))[0], ["headband", "banner", "cheer"])  # Still the exam day.
        self.assertEqual(state(date(2026, 12, 21))[:2], ([], "kaoyan-after-2026-12-19"))
        logic.save_settings(self.core, score_day="2027-02-24")
        self.assertEqual(state(date(2027, 2, 24))[1], "kaoyan-score-2027-02-24")
        # Clicking her: lines for the moment; never teasing on the eve or exam days.
        rng = random.Random(3)
        for _ in range(20):
            self.assertIn(logic.roo_click_line(self.core, date(2026, 12, 18), rng), logic.LINES["eve"])
            line = logic.roo_click_line(self.core, datetime(2026, 12, 19, 9, 0), rng)
            self.assertIn(line, list(logic.LINES["exam"]) + list(logic.LINES["session"].values()))
            self.assertIn(logic.roo_click_line(self.core, date(2026, 11, 30), rng), logic.LINES["daily"])
            self.assertIn(logic.roo_click_line(self.core, date(2027, 1, 2), rng), logic.LINES["after"])

    def test_lines_are_many_and_translated(self):
        lines = logic.all_lines()
        self.assertGreaterEqual(len(lines), 30)
        for line in lines:
            self.assertIn(line, WORDS)
        for banned in ("must", "必须", "排名", "超过别人"):
            self.assertFalse(any(banned in line or banned in WORDS[line] for line in lines), banned)


class OtherModuleTests(Archive):
    def test_routes_and_checklist_without_duplicates(self):
        route_id, created = logic.add_to_routes(self.core)
        self.assertTrue(created)
        again, created = logic.add_to_routes(self.core)
        self.assertEqual((again, created), (route_id, False))
        kaoyan = [r for r in study_timeline.routes(self.core) if r["preset"] == "kaoyan"]
        self.assertEqual(len(kaoyan), 1)
        prelim = next(s for s in kaoyan[0]["stations"] if s["kind"] == "prelim")
        self.assertEqual((prelim["date_start"], prelim["date_end"]), ("2026-12-19", "2026-12-20"))
        setup = logic.save_settings(self.core, day1="2027-12-25")
        logic.add_to_routes(self.core, setup)
        prelim = next(s for s in study_timeline.routes(self.core)[0]["stations"] if s["kind"] == "prelim")
        self.assertEqual((prelim["date_start"], prelim["date_end"]), ("2027-12-25", "2027-12-26"))
        self.assertEqual(logic.add_after_stations(self.core, setup), 0)  # The kaoyan route already has them.
        scores = next(s for s in study_timeline.routes(self.core)[0]["stations"] if s["kind"] == "scores")
        study_timeline.delete_station(self.core, scores["id"])
        self.assertEqual(logic.add_after_stations(self.core, setup), 1)
        self.assertEqual(logic.add_after_stations(self.core, setup), 0)
        self.assertEqual(len(study_timeline.routes(self.core)), 1)
        list_id, created = logic.start_retest_checklist(self.core)
        self.assertTrue(created)
        self.assertEqual(logic.start_retest_checklist(self.core), (list_id, False))
        self.assertEqual(sum(1 for entry in study_checklist.lists(self.core) if entry["template"] == "kaoyan_retest"), 1)


class PageTests(unittest.TestCase):
    """The page in the real window, on a copy of the study demo."""

    @classmethod
    def setUpClass(cls):
        import desktop_app as ui
        cls.ui = ui
        cls.source = demo_folder()
        cls.app = ui.QApplication.instance()
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(ui.STYLE)

    def setUp(self):
        import fun
        import theme
        self.fun, self.theme = fun, theme
        logic.TODAY = TODAY
        scratch = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        copy = self.scratch / "study"
        shutil.copytree(self.source, copy)
        patcher = patch.object(self.ui, "study_demo_dir", lambda base, language: copy)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window = self.ui.ArchiveWindow(demo="study", language_override="zh")
        self.window.setAttribute(self.ui.Qt.WA_DontShowOnScreen, True)
        self.window.resize(1100, 700)
        self.window.show()
        self.app.processEvents()
        with self.window.core._write_lock, self.window.core._connect() as db:
            db.execute("DELETE FROM study_kaoyan_meta WHERE key='settings'")
            db.execute("UPDATE study_kaoyan_items SET checked=0")
        self.window.roo_celebrate = MagicMock()
        self.window.roo_refresh = MagicMock()
        from PySide6.QtGui import QColor, QImage
        portrait = QImage(300, 620, QImage.Format_ARGB32_Premultiplied)
        portrait.fill(QColor("#3C6A49"))
        self.window.roo_portrait = MagicMock(return_value=portrait)
        from i18n import set_language
        self.addCleanup(set_language, "en")
        self.addCleanup(theme.use, "dark")
        self.window.select_place("study:kaoyan")
        self.settle()
        self.page = self.window.study_pages["kaoyan"]

    def tearDown(self):
        logic.TODAY = None
        self.fun.set_reduced(False)
        self.window.close()
        self.app.processEvents()

    def settle(self, rounds=20):
        for _ in range(rounds):
            self.app.processEvents()

    def test_sections_countdown_and_bag(self):
        page = self.page
        self.assertTrue(page.isVisible())
        self.assertIn("19", page.hero_title.text())
        self.assertEqual(page.counter.text, "19")
        self.assertEqual(page.caption(), "还有 19 天")
        page.pinned = datetime(2026, 12, 19, 9, 40)
        page.refresh()
        self.assertIn("政治", page.hero_title.text())
        self.assertEqual(page.counter.text, "01:50:00")
        self.assertTrue(page.clock.isActive())
        page.pinned = None
        page.refresh()
        self.assertFalse(page.clock.isActive())
        # Each section opens without trouble.
        for key, _ in __import__("page_kaoyan").SECTIONS:
            page.select_section(key)
            self.settle(4)
            self.assertIs(page.stack.currentWidget(), page.sections[key])
        page.select_section("bring")
        row = page.bring.rows[0]
        page.toggle_item(row, page.bring.row_rect(0).center())
        self.assertTrue(logic.items(self.window.core)[0]["checked"])
        self.assertIn("1", page.bring_count.text())
        page.reset_items()
        self.assertEqual(sum(r["checked"] for r in logic.items(self.window.core)), 0)
        page.select_section("shelf")
        self.assertIn("politics", page.shelf_lists)
        listing = page.shelf_lists["politics"]
        self.assertTrue(listing.item(0).text().startswith("肖四_2027版.pdf"))
        with patch.object(self.window, "select_file") as select:
            listing.itemClicked.emit(listing.item(0))
        select.assert_called_once()
        # The flip lands on its final digits at once with reduced motion.
        self.fun.set_reduced(True)
        page.counter.set_text("18", "", flip=True)
        self.assertEqual((page.counter.text, page.counter.progress), ("18", 1.0))

    def test_the_page_shows_only_the_stage_at_hand(self):
        page = self.page
        visible = lambda: [key for key, tab in page.tabs.items() if not tab.isHidden()]
        self.assertEqual(page.stages.current, "sprint")
        self.assertEqual(visible(), ["todo", "timetable", "bring", "shelf"])
        self.assertIs(page.stack.currentWidget(), page.sections["todo"])
        self.assertTrue(page.scores_button.isHidden())
        self.assertIn("确认考点和路线", page.hero_note.text())
        # The to-do list ticks, and the next thing moves up.
        first = page.todo_rows[0]["key"]
        page.tick_todo(first, True)
        self.settle()
        self.assertIn(first, logic.settings(self.window.core)["todo_done"])
        self.assertEqual(page.todo_rows[-1]["key"], first)
        # A look ahead, and back.
        page.view_stage("retest")
        self.assertEqual(visible(), ["scores", "after", "landing"])
        self.assertFalse(page.peek.isHidden())
        self.assertIn("现在还用不上", page.peek_text.text())
        page.view_stage(None)
        self.assertTrue(page.peek.isHidden())
        self.assertEqual(visible(), ["todo", "timetable", "bring", "shelf"])
        # Exam day: the timetable without the subject pickers, and the bag.
        page.pinned = datetime(2026, 12, 19, 9, 40)
        page.refresh()
        self.assertEqual(visible(), ["timetable", "bring"])
        self.assertTrue(page.timetable_picks.isHidden())
        # After the exam: waiting, until the person says scores are out.
        page.pinned = datetime(2027, 1, 5, 10)
        page.refresh()
        self.assertEqual((page.stages.current, visible()), ("waiting", ["scores", "after"]))
        self.assertFalse(page.scores_button.isHidden())
        page.toggle_scores_out()
        self.assertEqual((page.stages.current, visible()), ("retest", ["scores", "after", "landing"]))
        self.assertIs(page.stack.currentWidget(), page.sections["scores"])
        self.assertEqual(page.scores_button.text(), "其实还没出分")
        page.toggle_scores_out()
        self.assertEqual(page.stages.current, "waiting")
        page.pinned = None
        page.refresh()

    def test_routes_checklist_and_scores(self):
        page = self.page
        self.window.set_module_enabled("timeline", True)
        page.add_to_routes()
        page.add_to_routes()
        self.assertEqual(len([r for r in study_timeline.routes(self.window.core) if r["preset"] == "kaoyan"]), 1)
        page.start_checklist()
        page.start_checklist()
        self.assertEqual(sum(1 for entry in study_checklist.lists(self.window.core) if entry["template"] == "kaoyan_retest"), 1)
        page.select_section("scores")
        page.score_boxes["politics"].setValue(70)
        page.line_boxes["national_100"].setValue(41)
        self.assertEqual(logic.settings(self.window.core)["scores"]["politics"], 70)
        self.assertEqual(page.score_gaps["politics"].text(), "高出单科线 29 分")
        options = page.table_options()
        self.assertEqual(options[0][1]["value"], 338)
        page.use_table_line(*options[0])
        self.assertEqual(page.line_boxes["retest_total"].value(), 338)
        self.assertEqual(page.target_school.text(), "北京某大学")

    def test_landing_share_card_and_theme(self):
        page = self.page
        page.select_section("landing")
        self.assertFalse(page.share_card.isVisible())
        page.land_school.setText("北京某大学")
        page.land()
        self.settle()
        self.window.roo_celebrate.assert_called_with("landed")
        self.window.roo_refresh.assert_called()
        self.assertEqual(logic.settings(self.window.core)["landed"]["school"], "北京某大学")
        self.assertTrue(page.share_card.isVisible())
        self.window.roo_portrait.assert_called_with(620, ["hat"])
        page.share_line_on.setChecked(True)
        first = page.save_share_card(str(self.scratch))
        second = page.save_share_card(str(self.scratch))
        self.assertNotEqual(first, second)
        from PySide6.QtGui import QImage
        image = QImage(str(first))
        self.assertEqual((image.width(), image.height()), (900, 1600))
        self.assertEqual(image.pixelColor(450, 500).name().upper(), "#3C6A49")  # Roo's (stub) picture is on it.
        self.assertEqual(image.pixelColor(10, 10).name().upper(), self.theme.BG.upper())
        page.share_palette.setCurrentIndex(page.share_palette.findData("light"))
        self.assertEqual(page.card_image().pixelColor(10, 10).name().upper(), self.theme.LIGHT["BG"].upper())
        self.assertEqual(page.counter.text, "✓")
        # The theme switches without rebuilding the page.
        self.theme.use("dark")
        page.apply_theme()
        self.assertIn(self.theme.DARK["CARD"], page.styleSheet())
        self.theme.use("light")
        page.apply_theme()
        self.assertIn(self.theme.LIGHT["CARD"], page.styleSheet())
        self.assertNotIn(self.theme.DARK["CARD"], page.styleSheet())
        self.theme.use("dark")
        page.apply_theme()
        # Undo.
        page.do_unland()
        self.assertIsNone(logic.settings(self.window.core)["landed"])
        self.assertFalse(page.share_card.isVisible())
        self.assertEqual(page.counter.text, "19")


if __name__ == "__main__":
    unittest.main()
