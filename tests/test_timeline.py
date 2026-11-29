"""Exam routes: date finding, presets, next-station logic, storage, and a Qt smoke test."""
import ast
import base64
from datetime import date
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import ArchiveCore
import study_timeline as logic
from words_timeline import WORDS

DAY = date(2026, 11, 29)  # A fixed "today": the 2027 national civil service written exam.
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==")


def demo_lines():
    """The study demo's file contents, read from its source so no Qt is needed."""
    tree = ast.parse((ROOT / "study_demo.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "FILES" and isinstance(node.value, ast.Dict):
            zh = node.value.values[0]
            found = {}
            for element in zh.elts:
                try:
                    path, kind, content, days, *_ = ast.literal_eval(element)
                except ValueError:
                    continue
                found[path] = content
            return found
    raise AssertionError("FILES not found in study_demo.py")


def one(text, ref=DAY):
    found = logic.extract_dates(text, ref)
    assert len(found) == 1, (text, found)
    return found[0]


class DateFindingTests(unittest.TestCase):
    def setUp(self):
        logic.TODAY = DAY

    def tearDown(self):
        logic.TODAY = None

    def test_many_written_forms(self):
        cases = [
            ("报名时间：2026年10月15日至10月24日", "reg", "2026-10-15", "2026-10-24", "", ""),
            ("笔试时间：2027年3月14日", "written", "2027-03-14", "2027-03-14", "", ""),
            ("请于2026年12月15日前回复", "reply", "2026-12-15", "2026-12-15", "", ""),
            ("网上报名时间：2026年10月15日8:00至10月24日18:00", "reg", "2026-10-15", "2026-10-24", "8:00", "18:00"),
            ("初试时间：2026年12月19-20日", "prelim", "2026-12-19", "2026-12-20", "", ""),
            ("初试时间：2026年12月19日至20日", "prelim", "2026-12-19", "2026-12-20", "", ""),
            ("口试时间：2026年11月21日（星期六）至22日", "oral", "2026-11-21", "2026-11-22", "", ""),
            ("面试时间：2027 年 4 月 2 日 下午2点半", "interview", "2027-04-02", "2027-04-02", "14:30", ""),
            ("缴费：２０２６年１１月１日－６日", "payment", "2026-11-01", "2026-11-06", "", ""),
            ("报名：2026-10-15~10-24", "reg", "2026-10-15", "2026-10-24", "", ""),
            ("准考证打印 2026/11/23 - 2026/11/29", "ticket", "2026-11-23", "2026-11-29", "", ""),
            ("行测 2026-11-29 9:00–11:00", "written", "2026-11-29", "2026-11-29", "9:00", "11:00"),
            ("Registration: 2026-10-15 to 2026-10-24", "reg", "2026-10-15", "2026-10-24", "", ""),
            ("Written exam: 2027-03-14", "written", "2027-03-14", "2027-03-14", "", ""),
            ("Please reply by December 15, 2026.", "reply", "2026-12-15", "2026-12-15", "", ""),
            ("Interview on 3 March 2027 at 2 pm", "interview", "2027-03-03", "2027-03-03", "14:00", ""),
            ("Registration: Oct 15-24, 2026", "reg", "2026-10-15", "2026-10-24", "", ""),
            ("Online test due Jan. 5th, 2027 at 11:59 pm", "test", "2027-01-05", "2027-01-05", "23:59", ""),
            ("报告有效期至：2026年12月20日", "expiry", "2026-12-20", "2026-12-20", "", ""),
            ("答辩截止时间：2027年5月12日", "defense", "2027-05-12", "2027-05-12", "", ""),
        ]
        for text, kind, start, end, at, end_time in cases:
            with self.subTest(text=text):
                found = one(text)
                self.assertEqual((found["kind"], found["start"], found["end"], found["time"], found["end_time"]),
                                 (kind, start, end, at, end_time))

    def test_deadlines_and_labels(self):
        reply = one("请于2026年12月15日前回复是否接受（演示）")
        self.assertTrue(reply["deadline"])
        self.assertEqual(reply["kind"], "reply")
        written = one("公共科目笔试时间：2026年11月29日")
        self.assertEqual(written["label"], "公共科目笔试时间")
        self.assertEqual(written["written"], "2026年11月29日")
        self.assertEqual(one("Registration: 2026-10-15 to 2026-10-24")["label"], "Registration")

    def test_fuzzy_parts_of_a_month(self):
        mid = one("复试名单将于2027年3月中旬公布")
        self.assertEqual((mid["kind"], mid["start"], mid["end"], mid["fuzzy"]), ("retest", "2027-03-11", "2027-03-20", "mid"))
        late = one("国家线预计2027年2月底公布")
        self.assertEqual((late["start"], late["end"], late["fuzzy"]), ("2027-02-22", "2027-02-28", "late"))

    def test_years_are_inferred(self):
        # No year at all: the nearest sensible year around the file's own day.
        self.assertEqual(one("笔试时间：3月14日")["start"], "2027-03-14")
        self.assertTrue(one("笔试时间：3月14日")["year_guessed"])
        self.assertEqual(one("考试时间：12月20日", ref=date(2026, 9, 1))["start"], "2026-12-20")
        # From an earlier date in the same document, rolling into the next year.
        found = logic.extract_dates("停课考试：2026年12月28日\n期末考试结束：1月10日", DAY)
        self.assertEqual([item["start"] for item in found], ["2026-12-28", "2027-01-10"])
        # A range that crosses New Year.
        exam = one("期末考试时间：12月28日至1月10日")
        self.assertEqual((exam["start"], exam["end"]), ("2026-12-28", "2027-01-10"))
        # The end of a range takes its year from the start.
        self.assertEqual(one("报名时间：2027年1月20日至1月26日")["end"], "2027-01-26")

    def test_pdf_radical_forms_are_read(self):
        found = one("⽹上报名时间：2026年10⽉15⽇8:00⾄10⽉24⽇18:00")
        self.assertEqual((found["start"], found["end"], found["time"]), ("2026-10-15", "2026-10-24", "8:00"))
        self.assertEqual(found["sentence"], "网上报名时间：2026年10月15日8:00至10月24日18:00")

    def test_text_that_is_not_a_date(self):
        for text in ("2023年12月大学英语六级考试真题（第2套）", "第3周 高斯定理", "总文字复制比：6.2%", "资格复审时间另行通知",
                     "肖秀荣考研政治终极预测4套卷 2026版", "3.2 页表与地址变换", "资格复审：笔试成绩公布后5个工作日内",
                     "2026年12月20日"):  # A bare date with nothing saying what it is for.
            with self.subTest(text=text):
                self.assertEqual(logic.extract_dates(text, DAY), [])

    def test_study_demo_notices_and_offer(self):
        files = demo_lines()

        def found(path):
            content = files[path]
            return logic.extract_dates("\n".join(content) if isinstance(content, list) else content, DAY)

        province = found("公告/某省2027年度考试录用公务员公告.pdf")
        self.assertEqual([(item["kind"], item["start"], item["end"]) for item in province],
                         [("reg", "2027-01-20", "2027-01-26"), ("written", "2027-03-14", "2027-03-14")])
        central = found("公告/2027年度中央机关公务员招考公告.pdf")
        self.assertEqual([(item["kind"], item["start"], item["end"], item["time"], item["end_time"]) for item in central],
                         [("reg", "2026-10-15", "2026-10-24", "8:00", "18:00"), ("written", "2026-11-29", "2026-11-29", "", "")])
        cet = found("公告/2026年12月四六级考试报名通知.pdf")
        self.assertEqual([(item["kind"], item["start"], item["end"]) for item in cet],
                         [("written", "2026-12-12", "2026-12-12"), ("oral", "2026-11-21", "2026-11-22")])
        kaoyan = found("考研/择校/北京某大学2027年硕士研究生招生简章.pdf")
        self.assertEqual([(item["kind"], item["start"], item["end"]) for item in kaoyan],
                         [("reg", "2026-10-15", "2026-10-24"), ("prelim", "2026-12-19", "2026-12-20"), ("retest", "2027-03-11", "2027-03-20")])
        offer = found("求职/录用意向书截图.png")
        self.assertEqual([(item["kind"], item["start"], item["deadline"]) for item in offer], [("reply", "2026-12-15", True)])
        self.assertEqual(found("证件/学信网学历电子注册备案表.pdf")[0]["kind"], "expiry")
        for path in ("下载/2023年12月六级真题第2套.pdf", "考研/408/王道操作系统讲义_扫描版.pdf", "论文/检测/查重报告_第3版.pdf"):
            with self.subTest(path=path):
                self.assertEqual(found(path), [])

    def test_route_guessing(self):
        self.assertEqual(logic.guess_route("某省2027年度考试录用公务员公告.pdf"), "shengkao")
        self.assertEqual(logic.guess_route("2027年度中央机关公务员招考公告.pdf", "2027年度中央机关及其直属机构考试录用公务员公告"), "guokao")
        self.assertEqual(logic.guess_route("北京某大学2027年硕士研究生招生简章.pdf"), "kaoyan")
        self.assertEqual(logic.guess_route("2026年12月四六级考试报名通知.pdf"), "cet")
        self.assertEqual(logic.guess_route("录用意向书截图.png", "请于2026年12月15日前回复"), "zhaopin")
        self.assertEqual(logic.guess_route("湖南省2027年选调生公告.pdf"), "xuandiao")
        self.assertIsNone(logic.guess_route("学信网学历电子注册备案表.pdf", "教育部学籍在线验证报告"))


class PresetTests(unittest.TestCase):
    def test_every_preset_is_complete_and_translated(self):
        self.assertEqual(set(logic.PRESET_ORDER) | {"blank"}, set(logic.PRESETS))
        for key in logic.PRESET_ORDER:
            preset = logic.PRESETS[key]
            with self.subTest(preset=key):
                self.assertGreaterEqual(len(preset["stations"]), 4)
                self.assertIn(preset["name"], WORDS)
                for kind, name, start, end, at, note, hint in preset["stations"]:
                    self.assertIn(kind, logic.KIND_NAMES)
                    self.assertIn(name, WORDS)
                    for text in (note, hint):
                        if text:
                            self.assertIn(text, WORDS)
        for name in logic.KIND_NAMES.values():
            self.assertIn(name, WORDS)

    def test_only_verified_dates_are_prefilled(self):
        dated = {(key, kind): (start, end or start) for key, preset in logic.PRESETS.items()
                 for kind, _, start, end, *_ in preset["stations"] if start}
        self.assertEqual(dated[("cet", "written")], ("2026-12-12", "2026-12-12"))
        self.assertEqual(dated[("kaoyan", "prelim")], ("2026-12-19", "2026-12-20"))
        self.assertEqual(dated[("guokao", "written")], ("2026-11-29", "2026-11-29"))
        self.assertEqual({key for key, _ in dated}, {"cet", "kaoyan", "guokao"})
        names = [name for _, name, *_ in logic.PRESETS["kaoyan"]["stations"]]
        self.assertEqual(names, ["Pre-registration", "Formal registration", "Online confirmation", "Print admission ticket",
                                 "Preliminary exam", "Scores out", "Second round", "Adjustment"])


class ArchiveTests(unittest.TestCase):
    """Routes stored in a throwaway archive, with today pinned."""

    def setUp(self):
        logic.TODAY = DAY
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.folder.cleanup)
        base = Path(self.folder.name)
        self.files = base / "files"
        self.files.mkdir()
        self.core = ArchiveCore(base / "archive")
        logic.ensure_schema(self.core)

    def tearDown(self):
        logic.TODAY = None
        self.core.close()

    def scan(self, texts):
        for name, text in texts.items():
            (self.files / name).write_text(text, encoding="utf-8")
        if not self.core.sources():
            self.core.add_source(self.files, mode="index")
        self.core.scan_all()
        return {row["name"]: row["id"] for row in self.core.search(limit=100)}

    def routes(self, on=DAY):
        return logic.annotate(logic.routes(self.core), on)

    def test_next_station_with_a_fixed_today(self):
        for key in ("kaoyan", "guokao", "shengkao"):
            logic.add_route(self.core, key)
        routes = self.routes()
        route, station, days = logic.next_stop(routes)
        self.assertEqual((route["preset"], station["kind"], days), ("guokao", "written", 0))
        kaoyan, guokao, shengkao = routes
        self.assertEqual(kaoyan["next"]["kind"], "ticket")  # To be announced, still ahead.
        self.assertEqual(kaoyan["next_dated"]["kind"], "prelim")
        self.assertEqual(logic.days_until(kaoyan["next_dated"]), 20)
        self.assertEqual([s["state"] for s in guokao["stations"][:4]], ["past", "past", "now", "now"])
        self.assertEqual(shengkao["next"]["kind"], "notice")
        self.assertIsNone(shengkao["next_dated"])
        # The train pulls into the exam happening today.
        self.assertEqual(guokao["train"], (2, 3, .82))
        # The day after: the postgraduate exam is next, 19 days away.
        route, station, days = logic.next_stop(self.routes(date(2026, 11, 30)), date(2026, 11, 30))
        self.assertEqual((route["preset"], station["kind"], days), ("kaoyan", "prelim", 19))
        # During registration a station starting today beats the window that is already open.
        route, station, days = logic.next_stop(self.routes(date(2026, 10, 15)), date(2026, 10, 15))
        self.assertEqual((route["preset"], station["kind"], days), ("kaoyan", "reg", 0))
        route, station, days = logic.next_stop(self.routes(date(2026, 10, 20)), date(2026, 10, 20))
        self.assertEqual(station["state"], "now")
        self.assertEqual(days, 0)

    def test_ticking_off_and_implied_passing(self):
        route_id = logic.add_route(self.core, "zhaopin")
        stations = logic.routes(self.core)[0]["stations"]
        self.assertTrue(all(logic.station_state(s) == "tbd" for s in stations))
        logic.set_done(self.core, stations[2]["id"])  # First interview done
        route = self.routes()[0]
        self.assertEqual([s["state"] for s in route["stations"][:4]], ["past", "past", "done", "tbd"])
        self.assertEqual(route["next"]["kind"], "interview2")
        self.assertEqual(route["train"][:2], (2, 3))
        for station in stations:
            logic.set_done(self.core, station["id"])
        route = self.routes()[0]
        self.assertIsNone(route["next"])
        self.assertEqual(route["train"], (len(stations) - 1, len(stations), .5))
        logic.set_done(self.core, stations[-1]["id"], False)
        self.assertEqual(self.routes()[0]["next"]["kind"], "sign")
        logic.delete_route(self.core, route_id)
        self.assertEqual(logic.routes(self.core), [])

    def test_add_edit_and_delete_stations_keep_date_order(self):
        route_id = logic.add_route(self.core, "blank", "My thesis")
        late = logic.add_station(self.core, route_id, "Defense", "defense", "2027-05-20")
        early = logic.add_station(self.core, route_id, "Similarity check", "check", "2027-03-10")
        waiting = logic.add_station(self.core, route_id, "Hand in to advisor")
        middle = logic.add_station(self.core, route_id, "Blind review", "blind", "2027-04-01", "2027-04-20")
        names = [s["name"] for s in logic.routes(self.core)[0]["stations"]]
        self.assertEqual(names, ["Similarity check", "Blind review", "Defense", "Hand in to advisor"])
        logic.update_station(self.core, late, date_start="2027-03-01")  # Moved earlier: date order wins.
        stations = logic.routes(self.core)[0]["stations"]
        self.assertEqual([s["id"] for s in stations], [late, early, middle, waiting])
        self.assertEqual(stations[0]["date_end"], "2027-03-01")
        logic.update_station(self.core, middle, date_start="", note="Waiting")
        changed = next(s for s in logic.routes(self.core)[0]["stations"] if s["id"] == middle)
        self.assertEqual((changed["date_start"], changed["date_end"], changed["note"]), ("", "", "Waiting"))
        logic.update_station(self.core, early, date_start="2027-03-10", date_end="2027-03-01")  # End before start.
        fixed = next(s for s in logic.routes(self.core)[0]["stations"] if s["id"] == early)
        self.assertEqual(fixed["date_end"], "2027-03-10")
        logic.delete_station(self.core, waiting)
        self.assertEqual(len(logic.routes(self.core)[0]["stations"]), 3)
        logic.rename_route(self.core, route_id, "  Thesis 2027 ")
        self.assertEqual(logic.routes(self.core)[0]["name"], "Thesis 2027")

    def test_routes_get_different_colours_and_move(self):
        ids = [logic.add_route(self.core, key) for key in ("guokao", "zhaopin", "blank")]
        colours = [route["color"] for route in logic.routes(self.core)]
        self.assertEqual(len(set(colours)), 3)
        logic.move_route(self.core, ids[2], -2)
        self.assertEqual([route["id"] for route in logic.routes(self.core)], [ids[2], ids[0], ids[1]])

    def test_layout_puts_same_dates_in_one_column(self):
        kaoyan = logic.add_route(self.core, "kaoyan")
        guokao = logic.add_route(self.core, "guokao")
        reg = next(s for s in logic.routes(self.core)[1]["stations"] if s["kind"] == "reg")
        logic.update_station(self.core, reg["id"], date_start="2026-10-15", date_end="2026-10-24")
        routes = self.routes()
        columns, count, today_col = logic.layout_columns(routes)
        by_kind = {(route["id"], s["kind"]): columns[s["id"]] for route in routes for s in route["stations"]}
        self.assertEqual(by_kind[(kaoyan, "reg")], by_kind[(guokao, "reg")])  # An interchange.
        self.assertGreater(by_kind[(kaoyan, "confirm")], by_kind[(kaoyan, "reg")])  # Same day, same route: next column.
        dated = sorted((s["date_start"], columns[s["id"]]) for route in routes for s in route["stations"] if s["date_start"])
        self.assertEqual([c for _, c in dated], sorted(c for _, c in dated))
        self.assertEqual(today_col, by_kind[(guokao, "written")])
        for route in routes:  # Undated stations still ahead sit right of today.
            for station in route["stations"]:
                if station["state"] == "tbd":
                    self.assertGreater(columns[station["id"]], today_col)
        self.assertEqual(count, max(columns.values()) + 1)

    def test_suggestions_from_the_library(self):
        ids = self.scan({
            "某省2027年度考试录用公务员公告.txt": "某省2027年度考试录用公务员公告\n报名时间：2027年1月20日至1月26日\n笔试时间：2027年3月14日\n",
            "复习范围.txt": "大学物理期末复习范围\n第3周 高斯定理\n",
        })
        (self.files / "录用意向书截图.png").write_bytes(PNG)
        ids = self.scan({})
        self.core.save_ocr(ids["录用意向书截图.png"], "请于2026年12月15日前回复是否接受（演示）")
        logic.add_route(self.core, "shengkao")
        cache = {}
        found = logic.library_dates(self.core, cache)
        self.assertEqual(found[0]["file_name"], "录用意向书截图.png")  # Pictures and PDFs are read first.
        self.assertEqual(len(found), 3)
        offers = logic.suggestions(self.core, self.routes(), found)
        self.assertEqual([(o["kind"], o["mode"]) for o in offers], [("reply", "new"), ("reg", "fill"), ("written", "fill")])
        written = offers[2]
        self.assertEqual(written["route_name"], "Provincial civil service exam")
        self.assertEqual(written["station_name"], "Written exam")
        self.assertEqual(written["sentence"], "笔试时间：2027年3月14日")
        # Nothing is added until accepted; then the waiting station gets the date and its source.
        self.assertTrue(all(not s["date_start"] for s in logic.routes(self.core)[0]["stations"]))
        station_id = logic.accept(self.core, written)
        station = next(s for s in logic.routes(self.core)[0]["stations"] if s["id"] == station_id)
        self.assertEqual((station["kind"], station["date_start"]), ("written", "2027-03-14"))
        self.assertEqual(station["sources"][0]["file_id"], ids["某省2027年度考试录用公务员公告.txt"])
        offers = logic.suggestions(self.core, self.routes(), logic.library_dates(self.core, cache))
        self.assertEqual([o["kind"] for o in offers], ["reply", "reg"])
        # The offer starts a campus recruiting line with the reply date filled in.
        station_id = logic.accept(self.core, offers[0])
        recruiting = logic.routes(self.core)[1]
        self.assertEqual(recruiting["preset"], "zhaopin")
        reply = next(s for s in recruiting["stations"] if s["id"] == station_id)
        self.assertEqual((reply["kind"], reply["date_start"]), ("reply", "2026-12-15"))
        # Dismissed suggestions stay away.
        offers = logic.suggestions(self.core, self.routes(), logic.library_dates(self.core, cache))
        logic.dismiss(self.core, offers[0]["file_id"], offers[0]["signature"])
        self.assertEqual(logic.suggestions(self.core, self.routes(), logic.library_dates(self.core, cache)), [])
        # A station outlives its source leaving the archive; only the link goes.
        with self.core._write_lock, self.core._connect() as db:
            db.execute("DELETE FROM files WHERE id=?", (ids["某省2027年度考试录用公务员公告.txt"],))
        station = next(s for s in logic.routes(self.core)[0]["stations"] if s["kind"] == "written")
        self.assertEqual((station["date_start"], station["sources"]), ("2027-03-14", []))

    def test_updating_a_dated_station_and_choosing_a_line(self):
        self.scan({"国考公告.txt": "2027年度中央机关及其直属机构考试录用公务员公告\n网上报名时间：2026年10月15日8:00至10月24日18:00\n公共科目笔试时间：2026年11月29日\n",
                   "备案表.txt": "教育部学籍在线验证报告\n报告有效期至：2026年12月20日\n"})
        guokao = logic.add_route(self.core, "guokao")
        offers = logic.suggestions(self.core, self.routes(), logic.library_dates(self.core))
        modes = {o["kind"]: o["mode"] for o in offers}
        self.assertEqual(modes, {"reg": "update", "expiry": "choose"})  # The written exam is already on the map.
        reg = next(o for o in offers if o["kind"] == "reg")
        logic.accept(self.core, reg)
        station = next(s for s in logic.routes(self.core)[0]["stations"] if s["kind"] == "reg")
        self.assertEqual((station["date_start"], station["time"], station["end_time"]), ("2026-10-15", "8:00", "18:00"))
        expiry = next(o for o in offers if o["kind"] == "expiry")
        station_id = logic.accept(self.core, expiry, guokao)
        added = next(s for s in logic.routes(self.core)[0]["stations"] if s["id"] == station_id)
        self.assertEqual((added["name"], added["date_start"]), ("Expires", "2026-12-20"))

    def test_roo_cheers_once_a_day(self):
        logic.add_route(self.core, "guokao")
        routes = self.routes()
        route, station = logic.cheer_due(self.core, routes)
        self.assertEqual(station["kind"], "written")
        logic.mark_cheered(self.core)
        self.assertIsNone(logic.cheer_due(self.core, routes))  # Once is enough for today.
        self.assertIsNone(logic.cheer_due(self.core, self.routes(date(2026, 11, 30)), date(2026, 11, 30)))  # Nothing on.
        logic.add_route(self.core, "cet")
        exam_day = date(2026, 12, 12)
        route, station = logic.cheer_due(self.core, self.routes(exam_day), exam_day)
        self.assertEqual((route["preset"], station["kind"]), ("cet", "written"))


class PageTests(unittest.TestCase):
    """The page in the real window, on a copy of the study demo, with today pinned."""

    @classmethod
    def setUpClass(cls):
        import desktop_app as ui
        from study_demo import prepare_study_demo, study_demo_dir
        cls.ui = ui
        cls.app = ui.QApplication.instance() or ui.QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(ui.STYLE)
        prepare_study_demo(ui.BASE, "zh")
        cls.source = study_demo_dir(ui.BASE, "zh")

    def setUp(self):
        import fun
        from i18n import set_language
        self.fun = fun
        logic.TODAY = DAY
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
        self.window.roo_say = MagicMock()
        self.window.show()
        self.app.processEvents()
        self.addCleanup(set_language, "en")
        self.page = self.window.study_pages["timeline"]
        with self.window.core._write_lock, self.window.core._connect() as db:
            db.execute("DELETE FROM study_timeline_routes")
            db.execute("DELETE FROM study_timeline_meta")
            db.execute("DELETE FROM study_timeline_dismissed")

    def tearDown(self):
        logic.TODAY = None
        self.fun.set_reduced(False)
        self.window.close()
        self.app.processEvents()

    def settle(self, rounds=20):
        for _ in range(rounds):
            self.app.processEvents()

    def test_routes_countdown_suggestions_and_export(self):
        for key in ("kaoyan", "guokao", "shengkao"):
            logic.add_route(self.window.core, key)
        self.window.select_place("study:timeline")
        self.settle()
        page = self.page
        self.assertTrue(page.isVisible())
        self.assertEqual(len(page.routes), 3)
        route, station, days = page.countdown.next
        self.assertEqual((route["preset"], station["kind"], days), ("guokao", "written", 0))
        self.assertIn("3", page.caption())
        self.window.roo_say.assert_called_once()  # Exam day: Roo cheers, once.
        page.refresh()
        self.window.roo_say.assert_called_once()
        self.assertTrue(page.map.hits)
        self.assertGreater(page.map.width(), page.scroll.viewport().width() - 1)
        # Dates from the demo's notices wait in the side panel.
        kinds = {(o["preset"], o["kind"], o["mode"]) for o in page.offers}
        self.assertIn(("shengkao", "written", "fill"), kinds)
        self.assertIn(("guokao", "reg", "update"), kinds)
        self.assertIn(("cet", "written", "new"), kinds)
        cards = page.cards.findChildren(self.ui.QFrame, "tlCard")
        self.assertEqual(len(cards), len(page.offers))
        written = next(o for o in page.offers if o["preset"] == "shengkao" and o["kind"] == "written")
        page.accept_offer(written)
        self.settle()
        shengkao = next(r for r in page.routes if r["preset"] == "shengkao")
        filled = next(s for s in shengkao["stations"] if s["kind"] == "written")
        self.assertEqual(filled["date_start"], "2027-03-14")
        self.assertNotIn(written["signature"], [o["signature"] for o in page.offers if o["file_id"] == written["file_id"]])
        # Clicking a station with a source shows the file; double-clicking opens it.
        with patch.object(self.window, "select_file") as select, patch.object(self.window, "open_file") as opened:
            page.station_clicked(shengkao, filled)
            page.station_double_clicked(shengkao, filled)
        select.assert_called_once_with(written["file_id"])
        opened.assert_called_once_with(written["file_id"])
        # Ticking a station off.
        notice = shengkao["stations"][0]
        page.tick(shengkao, notice, True)
        self.assertEqual(next(r for r in page.routes if r["id"] == shengkao["id"])["stations"][0]["state"], "done")
        # The picture is a new file in the chosen folder, and never overwrites one.
        first = page.export_to(self.scratch)
        second = page.export_to(self.scratch)
        self.assertTrue(first.is_file() and second.is_file())
        self.assertNotEqual(first, second)
        from PySide6.QtGui import QImage
        image = QImage(str(first))
        self.assertGreater(image.width(), 800)

    def test_reduced_motion_shows_the_final_frame(self):
        self.fun.set_reduced(True)
        logic.add_route(self.window.core, "kaoyan")
        self.window.select_place("study:timeline")
        self.settle()
        self.assertEqual(self.page.countdown.tear, 1.0)
        self.assertEqual(self.page.map.drawn, 1.0)
        self.assertFalse(self.page.map.ticker.timer.isActive())
        self.assertEqual(self.page.countdown.value(), 20)

    def test_empty_state_offers_presets(self):
        self.window.select_place("study:timeline")
        self.settle()
        self.assertTrue(self.page.empty.isVisible())
        self.assertFalse(self.page.map.isVisible())
        self.page.add_route("cet")
        self.settle()
        self.assertFalse(self.page.empty.isVisible())
        self.assertEqual(self.page.routes[0]["preset"], "cet")
        self.assertEqual(self.page.countdown.value(), 13)


if __name__ == "__main__":
    unittest.main()
