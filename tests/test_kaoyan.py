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


class GoalTests(Archive):
    def test_the_goal_shares_the_school_with_the_lines(self):
        self.assertIsNone(logic.goal(logic.settings(self.core)))
        self.assertIsNone(logic.sidebar_pin(self.core, datetime(2026, 11, 30, 9)))
        setup = logic.save_goal(self.core, " 北京某大学 ", "计算机技术", 380, "一战上岸")
        self.assertEqual(logic.goal(setup), {"school": "北京某大学", "major": "计算机技术", "score": 380, "motto": "一战上岸", "pinned": True})
        self.assertEqual(setup["target"]["school"], "北京某大学")  # The score lines see the same school.
        pin = logic.sidebar_pin(self.core, datetime(2026, 11, 30, 9))
        self.assertEqual((pin["key"], pin["title"], pin["motto"], pin["stage"]), ("kaoyan", "北京某大学", "一战上岸", "sprint"))
        self.assertEqual(pin["badge"], ("{days} days to go", {"days": 19}))
        self.assertEqual(pin["parts"], [("{major}", {"major": "计算机技术"}), ("Target {score}", {"score": 380})])
        self.assertEqual(logic.sidebar_pin(self.core, datetime(2026, 12, 18, 9))["badge"], ("Tomorrow", {}))
        self.assertEqual(logic.sidebar_pin(self.core, datetime(2026, 12, 19, 9))["badge"], ("Exam days", {}))
        self.assertEqual(logic.sidebar_pin(self.core, datetime(2027, 1, 5))["badge"], ("Waiting for scores", {}))
        logic.pin_goal(self.core, False)
        self.assertIsNone(logic.sidebar_pin(self.core, datetime(2026, 11, 30, 9)))
        self.assertFalse(logic.goal(logic.settings(self.core))["pinned"])
        setup = logic.save_goal(self.core, "北京某大学", score=0)
        self.assertIsNone(logic.goal(setup)["score"])
        self.assertEqual(logic.sidebar_pin(self.core, datetime(2026, 11, 30, 9))["parts"], [])
        setup = logic.save_goal(self.core, "  ")  # No school: nothing to pin.
        self.assertIsNone(logic.goal(setup))
        self.assertFalse(setup["goal_pinned"])

    def test_cheers_name_only_what_was_filled_in(self):
        moment = datetime(2026, 11, 30, 9)
        for seed in range(30):  # No goal yet: only lines that need no school, never an empty {school}.
            line, values, mood = logic.cheer(self.core, moment, random.Random(seed))
            self.assertNotIn("{school}", line)
            self.assertNotIn("{", line.format(**values))
        logic.save_goal(self.core, "北京某大学")
        seen = set()
        for seed in range(60):
            line, values, mood = logic.cheer(self.core, moment, random.Random(seed))
            self.assertIn(line, logic.CHEERS["sprint"])
            self.assertNotIn("{score}", line)
            self.assertNotIn("{motto}", line)
            self.assertNotIn("{major}", line)
            self.assertEqual(mood, "excited")
            seen.add(line)
            text = line.format(**values)
            self.assertNotIn("{", text)
        self.assertGreaterEqual(len(seen), 4)
        logic.save_goal(self.core, "北京某大学", "计算机技术", 380, "一战上岸")
        lines = {logic.cheer(self.core, moment, random.Random(seed))[0] for seed in range(200)}
        self.assertEqual(lines, set(logic.CHEERS["sprint"]))
        first = logic.cheer(self.core, moment, random.Random(3))[0]
        for seed in range(30):  # Never the same line twice in a row.
            self.assertNotEqual(logic.cheer(self.core, moment, random.Random(seed), last=first)[0], first)
        line, values, mood = logic.cheer(self.core, datetime(2026, 12, 19, 9), random.Random(1))
        self.assertIn(line, logic.CHEERS["exam"])
        self.assertEqual(mood, "happy")
        self.assertIn(logic.cheer(self.core, datetime(2027, 1, 5), random.Random(1))[0], logic.CHEERS["waiting"])

    def test_telling_roo_how_it_is_going(self):
        logic.save_goal(self.core, "北京某大学")
        moment = datetime(2026, 11, 30, 21)
        topic = lambda text: logic.talk(self.core, text, moment, random.Random(1))[0]
        self.assertEqual(topic("今天好累啊"), "tired")
        self.assertEqual(topic("明天就考试了好紧张，睡不着"), "anxious")
        self.assertEqual(topic("高数又卡住了"), "math")
        self.assertEqual(topic("肖四背不完"), "politics")
        self.assertEqual(topic("英语作文没底"), "english")
        self.assertEqual(topic("408 的计组好难"), "course")
        self.assertEqual(topic("今天刷完了一套卷子"), "good")
        self.assertEqual(topic("感觉考不上了，想放弃"), "give_up")
        self.assertEqual(topic("嗯"), "else")
        self.assertEqual(topic("I'm so tired"), "tired")
        # Words that may mean danger win over everything else, and point to a person and the hotline.
        found, line, values, mood = logic.talk(self.core, "太累了，不想活了", moment, random.Random(1))
        self.assertEqual((found, mood), ("care", "idle"))
        self.assertIn("12356", WORDS[line])
        # The quick feelings go straight to their topic, and every one has an answer.
        for key, words in logic.TALK_CHIPS:
            found, line, values, _ = logic.talk(self.core, words, moment, random.Random(2), topic=key)
            self.assertEqual(found, key)
            self.assertNotIn("{", line.format(**values))
        # Without a school, no line asks for one.
        logic.save_goal(self.core, "")
        for seed in range(40):
            _, line, values, _ = logic.talk(self.core, "嗯", moment, random.Random(seed))
            self.assertNotIn("{", line.format(**values))

    def test_every_new_line_is_translated(self):
        import re
        lines = [line for pool in logic.CHEERS.values() for line in pool] + [line for *_, pool in logic.TALK for line in pool]
        lines += list(logic.TALK_ELSE) + [words for _, words in logic.TALK_CHIPS]
        for line in lines:
            self.assertIn(line, WORDS)
            self.assertEqual(set(re.findall(r"{\w+}", line)), set(re.findall(r"{\w+}", WORDS[line])), line)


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


class HomeHintTests(Archive):
    def test_the_home_page_hears_what_is_left_before_the_exam(self):
        hint = logic.home_hint(self.core, datetime(2026, 11, 30, 9))
        self.assertEqual(hint["key"], "kaoyan")
        self.assertEqual(hint["pill"], ("Kaoyan · {days} days", {"days": 19}))
        self.assertEqual(hint["line"], ("1 thing left today: {first}", {"first": "Know your exam site and how to get there"}))
        hint = logic.home_hint(self.core, datetime(2026, 12, 12, 9))  # The ticket and the clock have opened too.
        self.assertEqual(hint["line"][0], "{count} things left today, first: {first}")
        self.assertEqual(hint["line"][1]["count"], 3)
        self.assertEqual(logic.home_hint(self.core, datetime(2026, 12, 18, 9))["pill"], ("Kaoyan · tomorrow", {}))
        for key, *_ in logic.TODO:
            logic.tick_todo(self.core, key, True)
        self.assertEqual(logic.home_hint(self.core, datetime(2026, 12, 18, 9))["line"], ("Today's are all done", {}))

    def test_exam_days_name_the_paper_and_quiet_times_say_nothing(self):
        self.assertEqual(logic.home_hint(self.core, datetime(2026, 12, 19, 9))["line"], ("Under way: {subject}", {"subject": "Politics"}))
        self.assertEqual(logic.home_hint(self.core, datetime(2026, 12, 19, 12))["line"], ("Next: {time} {subject}", {"time": "14:00", "subject": "English I"}))
        self.assertIsNone(logic.home_hint(self.core, datetime(2026, 12, 22, 9)))  # Over: the page itself says what's next.
        self.assertIsNone(logic.home_hint(self.core, datetime(2026, 6, 1, 9)))  # Too far off to bring up every day.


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

    def test_a_long_subject_keeps_its_start_with_the_preview_open(self):
        """Seen on Windows: with the file preview open, 业务课二 showed only the end of "408 计算机学科专业基础"."""
        window, page = self.window, self.page
        combo = page.pickers["course2"]

        def readable():
            edit = combo.lineEdit()
            return edit.fontMetrics().horizontalAdvance(combo.currentText()) <= edit.text_room().width()

        window.select_place("all")
        self.settle()
        window.select_file(window.core.search("", limit=1)[0]["id"])
        self.settle()
        self.assertTrue(window.details.isVisible())
        window.select_place("study:kaoyan")
        page.select_section("timetable")
        self.settle()
        self.assertTrue(window.details.isVisible())  # The preview stays open beside the page.
        self.assertEqual(combo.currentText(), "408 计算机学科专业基础")
        self.assertEqual(page.picker_grid.columns, 2)  # Too narrow for four in a row: two by two, names whole.
        self.assertTrue(readable())
        self.assertEqual(combo.lineEdit().cursorPosition(), 0)
        # Without the preview, on a wide window, the four sit in one row again, still whole.
        window.close_details()
        window.resize(1440, 900)
        self.settle()
        self.assertEqual(page.picker_grid.columns, 4)
        self.assertTrue(readable())
        # A typed name too long for any layout ends in an ellipsis and keeps its code; the full name is the tooltip.
        window.resize(1100, 700)
        window.select_place("all")
        self.settle()
        window.select_file(window.core.search("", limit=1)[0]["id"])
        window.select_place("study:kaoyan")
        page.select_section("timetable")
        self.settle()
        long_name = "874 建筑设计与城乡规划理论综合（含快题）"
        combo.setEditText(long_name)
        page.pick_subject("course2")
        self.settle()
        edit = combo.lineEdit()
        self.assertEqual(combo.currentText(), long_name)
        self.assertTrue(edit.overflowing())
        self.assertEqual(edit.toolTip(), long_name)
        self.assertEqual(edit.cursorPosition(), 0)
        shown = edit.fontMetrics().elidedText(long_name, self.ui.Qt.ElideRight, edit.text_room().width())
        self.assertTrue(shown.startswith("874 ") and shown.endswith("…"), shown)

    def test_sections_countdown_and_bag(self):
        page = self.page
        self.assertTrue(page.isVisible())
        self.assertIn("19", page.hero_title.text())
        self.assertEqual(page.counter.text, "19")
        # The days are said once, on the big number; the caption says which exam.
        self.assertEqual(page.caption(), "2027 届 · 初试 12 月 19 日 – 12 月 20 日")
        self.assertNotIn("19 天", page.hero_title.text() + page.hero_line.text() + page.caption())
        self.assertEqual(page.hero_line.text(), "第一场 08:30 · 政治")
        page.pinned = datetime(2026, 12, 19, 9, 40)
        page.refresh()
        self.assertIn("政治", page.hero_title.text())
        self.assertEqual(page.counter.text, "1:50")  # Hours and minutes: no seconds ticking in an exam.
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
        # The to-do list ticks, and the next thing moves up. The first open one carries the page's one orange button.
        first = page.todo_rows[0]["key"]
        self.assertEqual(page.todo_first, first)
        frames = [page.todo_box.itemAt(i).widget() for i in range(page.todo_box.count())]
        self.assertEqual([frame.property("first") for frame in frames], [True] + [False] * (len(frames) - 1))
        do = [b for b in frames[0].findChildren(self.ui.QPushButton) if b.objectName() == "kyDo"]
        self.assertEqual([b.text() for b in do], ["做完了"])
        self.assertEqual(page.todo_count.text(), "已完成 0 / 5")
        do[0].click()
        self.settle()
        self.assertIn(first, logic.settings(self.window.core)["todo_done"])
        self.assertEqual(page.todo_rows[-1]["key"], first)
        self.assertEqual(page.todo_count.text(), "已完成 1 / 5")
        self.assertIsNone(page.todo_first)  # Nothing else is open on 30 November.
        # The sprint line runs from October's registration to the exam.
        self.assertFalse(page.hero_line_mark.isHidden())
        self.assertGreater(page.hero_line_mark.share, .7)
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
        self.assertEqual(page.counter.text, "51")  # No estimate yet: the days to scores.
        logic.save_settings(self.window.core, scores={"politics": 72, "foreign": 68, "course1": 118, "course2": 105},
                            target={"retest_total": 338, "national_total": 273})
        page.refresh()
        self.assertEqual((page.counter.text, page.counter.unit), ("363", "估分"))  # With one, the estimate is the number.
        self.assertEqual([words for _, words in page.hero_line_mark.marks], ["国家线 273", "去年复试线 338"])
        page.toggle_scores_out()
        self.assertEqual((page.stages.current, visible()), ("retest", ["scores", "after", "landing"]))
        self.assertIs(page.stack.currentWidget(), page.sections["scores"])
        self.assertEqual(page.scores_button.text(), "其实还没出分")
        self.assertEqual(page.hero_title.text(), "比去年复试线高 25 分")
        page.toggle_scores_out()
        self.assertEqual(page.stages.current, "waiting")
        page.pinned = None
        page.refresh()

    def test_the_stage_bar_shows_moving_on_once(self):
        from PySide6.QtTest import QTest
        page = self.page
        self.assertEqual(logic.settings(self.window.core)["stage_seen"], "sprint")  # Seen once, nothing to show.
        self.assertIsNone(page.stages.travel)
        page.pinned = datetime(2027, 1, 5, 10)  # Weeks later, the exam behind: waiting for scores.
        page.refresh()
        self.assertEqual(logic.settings(self.window.core)["stage_seen"], "waiting")
        self.assertEqual(page.stages.travel[0], 0)  # On its way from the sprint.
        page.stages.grab()  # Paints mid-way without trouble.
        QTest.qWait(self.ui.theme.MOTION_SLOW * 2 + 120)
        self.assertIsNone(page.stages.travel)
        page.refresh()
        self.assertIsNone(page.stages.travel)  # Once only.
        self.fun.set_reduced(True)
        logic.save_settings(self.window.core, stage_seen="sprint")
        page.refresh()
        self.assertIsNone(page.stages.travel)  # Reduced motion: it just is there.
        self.assertEqual(logic.settings(self.window.core)["stage_seen"], "waiting")
        page.pinned = None

    def test_the_home_page_says_what_is_left(self):
        window = self.window
        window.select_place("all")
        self.settle()
        self.assertFalse(window.home_hint.isHidden())
        self.assertEqual(window.home_hint_pill.text(), "考研 · 19 天")
        self.assertEqual(window.home_hint_text.text_full(), "今天还有 1 件事：确认考点和路线")
        window.home_hint_go.click()
        self.settle()
        self.assertEqual(window.place, "study:kaoyan")
        self.assertTrue(window.home_hint.isHidden())  # Only on the home page.

    def test_the_goal_pinned_to_the_sidebar_and_roo_on_call(self):
        card = self.window.pin_card
        self.assertTrue(card.isHidden())  # Nothing pinned until a school is set.
        page = self.page
        self.assertEqual(page.goal_button.text(), "钉上目标院校…")
        self.window.roo_say = MagicMock()
        page.save_goal("北京某大学", "计算机技术", 380, "一战上岸", True)
        self.settle()
        self.assertFalse(card.isHidden())
        self.assertEqual(page.goal_button.text(), "改我的目标…")
        self.assertEqual(card.badge.text(), "还有 19 天")
        self.assertEqual(card.full_title, "北京某大学")
        self.assertIn(card.line.text(), ("计算机技术 · 目标 380 分", "计算机技术\n目标 380 分"))
        self.assertEqual(card.full_motto, "「一战上岸」")
        self.window.roo_portrait.assert_called()
        # Cheer me on: Roo says a line with the goal in it, bounces, and the card shows it too.
        card.rng = random.Random(4)
        text = card.cheer()
        self.window.roo_say.assert_called_with(text, "excited", 6)
        self.window.roo_celebrate.assert_called_with("cheer")
        self.assertFalse(card.say.isHidden())
        self.assertEqual(card.say.text(), text)
        self.assertNotIn("{", text)
        again = card.cheer()
        self.assertNotEqual(again, text)
        # Tell Roo: a quick feeling, then a sentence of one's own.
        panel = card.open_talk()
        self.settle()
        self.assertEqual(len(panel.chips), len(logic.TALK_CHIPS))
        panel.chips["tired"].click()
        self.assertFalse(panel.say.isHidden())
        self.assertIn(panel.say.text(), [WORDS[line] for line in dict((k, v) for k, _, _, v in logic.TALK)["tired"]])
        panel.line.setText("高数又卡住了")
        panel.line.returnPressed.emit()
        self.assertIn(panel.say.text(), [WORDS[line] for line in dict((k, v) for k, _, _, v in logic.TALK)["math"]])
        self.assertEqual(panel.line.text(), "")
        panel.hide()
        # The icon rail keeps a single button that cheers.
        self.window.set_rail(True, animate=False)
        self.assertTrue(card.card.isHidden())
        self.assertFalse(card.rail_button.isHidden())
        self.assertIn("北京某大学", card.rail_button.toolTip())
        self.window.set_rail(False, animate=False)
        self.assertFalse(card.card.isHidden())
        # The theme switches without rebuilding the card.
        self.theme.use("light")
        self.window.restyle()
        self.assertIn(self.theme.LIGHT["CARD"], card.styleSheet())
        self.theme.use("dark")
        self.window.restyle()
        # Editing the school among the score lines moves the card along.
        page.target_school.setText("南方某大学")
        page.save_target()
        self.assertEqual(card.full_title, "南方某大学")
        # Taken off the sidebar, then the module turned off: the card goes, the goal stays.
        card.unpin("kaoyan")
        self.assertTrue(card.isHidden())
        self.assertEqual(logic.goal(logic.settings(self.window.core))["school"], "南方某大学")
        page.save_goal("南方某大学", pinned=True)
        self.assertFalse(card.isHidden())
        had, saved = "modules" in self.window.config, self.window.config.get("modules")

        def put_back():  # The demo's settings file is shared by every test: leave it as it was.
            if had:
                self.window.save_setting("modules", saved)
            else:
                self.window.config.pop("modules", None)
                self.window.save_config()
        self.addCleanup(put_back)
        self.window.set_module_enabled("kaoyan", False)
        self.window.refresh_pin()
        self.assertTrue(card.isHidden())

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
        import page_kaoyan
        self.assertEqual(image.pixelColor(10, 10).name().upper(), page_kaoyan.SHARE_PALETTES["light"]["BG"].upper())  # Its own paper, not the app's.
        page.share_palette.setCurrentIndex(page.share_palette.findData("dark"))
        self.assertEqual(page.card_image().pixelColor(10, 10).name().upper(), page_kaoyan.SHARE_PALETTES["dark"]["BG"].upper())
        page.share_palette.setCurrentIndex(page.share_palette.findData("light"))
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


    def test_the_share_card_is_its_own_paper_and_shows_only_what_was_chosen(self):
        import page_kaoyan
        from PySide6.QtGui import QPainter
        from i18n import app_name, t
        page = self.page
        page.select_section("landing")
        page.land_school.setText("北京某大学")
        page.land_major.setText("教育学原理")
        page.land()
        self.settle()
        self.assertEqual([page.share_palette.itemData(index) for index in range(page.share_palette.count())], ["light", "dark"])
        page.share_line_on.setChecked(True)
        page.share_line.setText("春天见")
        drawn = []
        original = QPainter.drawText

        def record(painter, *args):
            drawn.extend(arg for arg in args if isinstance(arg, str))
            return original(painter, *args)

        with patch.object(QPainter, "drawText", record):
            self.theme.use("dark")
            dark = page.card_image()
            self.theme.use("light")
            light = page.card_image()
        self.theme.use("dark")
        self.assertEqual((dark.width(), dark.height()), (page_kaoyan.CARD_W, page_kaoyan.CARD_H))
        self.assertTrue(dark == light)  # The same card whichever palette the app is in.
        shown = set(drawn)
        self.assertTrue({"北京某大学", "教育学原理", t("\u201c{words}\u201d", words="春天见")} <= shown)
        allowed = {t("Ashore"), "北京某大学", "教育学原理", t("\u201c{words}\u201d", words="春天见"), app_name(),
                   page_kaoyan.long_date(logic.today()), *(t(title) for _, title in logic.STAGES)}
        self.assertEqual(shown - allowed, set())  # Nothing else, so never a file name.
        # Unticked, the school, the major and the line are left off.
        drawn.clear()
        page.share_school_on.setChecked(False)
        page.share_line_on.setChecked(False)
        with patch.object(QPainter, "drawText", record):
            page.card_image()
        self.assertFalse({"北京某大学", "教育学原理"} & set(drawn))
        self.assertFalse([text for text in drawn if "春天见" in text])
        page.do_unland()

if __name__ == "__main__":
    unittest.main()
