"""Exam routes: date finding, presets, next-station logic, storage, and a Qt smoke test."""
import ast
import base64
import json
from datetime import date, datetime, timezone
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


class BuiltinTemplateTests(unittest.TestCase):
    def test_every_builtin_is_complete_and_translated(self):
        self.assertEqual(set(logic.BUILTIN_ORDER), set(logic.BUILTINS))
        for key in logic.BUILTIN_ORDER:
            spec = logic.BUILTINS[key]
            with self.subTest(template=key):
                self.assertGreaterEqual(len(spec["stations"]), 4)
                self.assertIn(spec["name"], WORDS)
                for text in (spec["year"], spec["note"]):
                    if text:
                        self.assertIn(text, WORDS)
                for station in spec["stations"]:
                    self.assertEqual(station, logic.clean_station(station))  # Shipped data is already in shape.
                    self.assertIn(station["name"], WORDS)
                    for text in (station["note"], station["hint"]):
                        if text:
                            self.assertIn(text, WORDS)
        for name in logic.KIND_NAMES.values():
            self.assertIn(name, WORDS)

    def test_only_verified_dates_are_prefilled_and_labelled_with_their_cycle(self):
        dated = {(key, s["kind"]): (s["start"], s["end"]) for key, spec in logic.BUILTINS.items()
                 for s in spec["stations"] if s["start"]}
        self.assertEqual(dated[("cet", "written")], ("2026-12-12", "2026-12-12"))
        self.assertEqual(dated[("kaoyan", "prelim")], ("2026-12-19", "2026-12-20"))
        self.assertEqual(dated[("guokao", "written")], ("2026-11-29", "2026-11-29"))
        self.assertEqual({key for key, _ in dated}, {"cet", "kaoyan", "guokao"})
        for key in ("cet", "kaoyan", "guokao"):
            self.assertTrue(logic.BUILTINS[key]["year"] and logic.BUILTINS[key]["note"])
        self.assertEqual(WORDS[logic.BUILTINS["kaoyan"]["year"]], "2027 届")
        self.assertEqual(WORDS[logic.BUILTINS["cet"]["year"]], "2026 下半年")
        names = [s["name"] for s in logic.BUILTINS["kaoyan"]["stations"]]
        self.assertEqual(names, ["Pre-registration", "Formal registration", "Online confirmation", "Print admission ticket",
                                 "Preliminary exam", "Scores out", "Second round", "Adjustment"])

    def test_every_template_error_is_translated(self):
        source = (ROOT / "study_timeline.py").read_text(encoding="utf-8")
        import re
        for message in set(re.findall(r'TemplateError\("([^"]+)"\)', source)):
            with self.subTest(message=message):
                self.assertIn(message, WORDS)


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
        # A generic kind is named in the document's own words.
        self.assertEqual((added["name"], added["date_start"]), ("报告有效期至", "2026-12-20"))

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

    # Templates, sharing and new cycles ---------------------------------

    def own_template(self):
        return {"id": "", "builtin": "", "preset": "shengkao", "name": "某省考公 2027", "color": "#E9C46A", "year": "2027 年度",
                "note": "出自某省人事考试网公告", "made": "2026-11-20", "stations": [
                    {"name": "报名", "kind": "reg", "start": "2027-01-20", "end": "2027-01-26", "time": "9:00", "end_time": "18:00",
                     "fuzzy": "", "note": "每天 9:00 至 18:00", "hint": ""},
                    {"name": "笔试", "kind": "written", "start": "2027-03-14", "end": "2027-03-14", "time": "", "end_time": "",
                     "fuzzy": "", "note": "", "hint": ""},
                    {"name": "成绩公布", "kind": "scores", "start": "2027-04-11", "end": "2027-04-20", "time": "", "end_time": "",
                     "fuzzy": "mid", "note": "", "hint": ""},
                    {"name": "资格复审", "kind": "review", "start": "", "end": "", "time": "", "end_time": "", "fuzzy": "",
                     "note": "带上学信网备案表", "hint": "上一届：4 月下旬"},
                ]}

    def test_export_and_import_round_trip(self):
        template_id = logic.save_template(self.core, self.own_template())
        saved = logic.template(self.core, template_id)
        folder = Path(self.folder.name) / "out"
        folder.mkdir()
        first = logic.export_template(saved, folder)
        second = logic.export_template(saved, folder)
        self.assertEqual([first.name, second.name], ["某省考公 2027.route.json", "某省考公 2027 (2).route.json"])
        data = json.loads(first.read_text(encoding="utf-8"))
        self.assertEqual((data["roostfile"], data["format"], data["name"], data["year"], data["made"], data["color"]),
                         ("route-template", 1, "某省考公 2027", "2027 年度", "2026-11-20", "#E9C46A"))
        self.assertEqual(data["stations"], self.own_template()["stations"])
        # Into another archive, and out again: the same file.
        other = ArchiveCore(Path(self.folder.name) / "other")
        self.addCleanup(other.close)
        imported = logic.template(other, logic.import_template(other, first.read_bytes()))
        self.assertEqual(logic.to_envelope(imported), data)
        self.assertEqual(imported["preset"], "shengkao")
        # A second import of the same name is kept apart.
        again = logic.template(other, logic.import_template(other, first.read_text(encoding="utf-8")))
        self.assertEqual(again["name"], "某省考公 2027 (2)")
        # Built-ins export in the person's language.
        words = {"Postgraduate exam": "考研", "Preliminary exam": "初试", "Class of 2027": "2027 届"}
        exported = logic.to_envelope(logic.template(self.core, "kaoyan"), lambda text: words.get(text, text))
        self.assertEqual((exported["name"], exported["year"]), ("考研", "2027 届"))
        self.assertIn({"name": "初试", "kind": "prelim", "start": "2026-12-19", "end": "2026-12-20", "time": "", "end_time": "",
                       "fuzzy": "", "note": "", "hint": ""}, exported["stations"])

    def test_import_is_validated_strictly(self):
        good = logic.to_envelope(self.own_template())

        def variant(**changes):
            data = json.loads(json.dumps(good))
            data.update(changes)
            return json.dumps(data, ensure_ascii=False)

        station = dict(good["stations"][0])
        bad = {
            "not JSON": "{\"roostfile\": ",
            "not UTF-8": b"\xff\xfe\x00garbage",
            "a list": "[1, 2]",
            "no kind": json.dumps({"format": 1, "name": "x"}),
            "checklist": variant(roostfile="checklist-template"),
            "other kind": variant(roostfile="photo-album"),
            "newer format": variant(format=2),
            "format as text": variant(format="1"),
            "format as bool": variant(format=True),
            "no name": variant(name="   "),
            "name not text": variant(name=42),
            "huge name": variant(name="长" * 81),
            "huge note": variant(note="x" * 301),
            "huge station name": variant(stations=[dict(station, name="站" * 81)]),
            "huge station note": variant(stations=[dict(station, note="注" * 301)]),
            "too many stations": variant(stations=[station] * 101),
            "stations not a list": variant(stations={"name": "报名"}),
            "station not an object": variant(stations=["报名"]),
            "station field not text": variant(stations=[dict(station, start=20270120)]),
            "too large": b" " * (logic.FILE_CAP + 1),
        }
        before = logic.templates(self.core)
        for label, raw in bad.items():
            with self.subTest(case=label):
                with self.assertRaises(logic.TemplateError) as caught:
                    logic.import_template(self.core, raw)
                self.assertIn(str(caught.exception), WORDS)
        self.assertEqual(logic.templates(self.core), before)  # Nothing changed.
        self.assertEqual(str(self.capture(variant(roostfile="checklist-template"))),
                         "This is a checklist template. Import it on the Checklists page.")
        # Dates, times and parts of a month that make no sense are dropped, not fatal.
        odd = variant(stations=[dict(station, start="2027-02-30", end="2027-03-02", time="25:00", end_time="9:7"),
                                dict(station, start="2027-03-10", end="soon", fuzzy="sometime"),
                                dict(station, start="", fuzzy="mid", time="9:00")], color="red")
        tpl = logic.template(self.core, logic.import_template(self.core, odd))
        self.assertEqual([(s["start"], s["end"], s["time"], s["end_time"], s["fuzzy"]) for s in tpl["stations"]],
                         [("", "", "", "", ""), ("2027-03-10", "2027-03-10", "9:00", "18:00", ""), ("", "", "", "", "")])
        self.assertEqual(tpl["color"], "")
        self.assertEqual(len(logic.templates(self.core)), len(before) + 1)

    def capture(self, raw):
        try:
            logic.parse_template(raw)
        except logic.TemplateError as error:
            return error
        return None

    def test_builtins_can_be_edited_restored_and_hidden(self):
        shipped = logic.template(self.core, "kaoyan")
        self.assertFalse(shipped["overridden"])
        edited = dict(shipped, name="考研（本校版）", stations=shipped["stations"][:3])
        edited["stations"][0] = dict(edited["stations"][0], start="2027-10-09", end="2027-10-12")
        self.assertEqual(logic.save_template(self.core, edited), "builtin:kaoyan")
        now = logic.template(self.core, "kaoyan")
        self.assertTrue(now["overridden"])
        self.assertEqual((now["name"], len(now["stations"]), now["stations"][0]["start"]), ("考研（本校版）", 3, "2027-10-09"))
        self.assertEqual(sum(1 for tpl in logic.templates(self.core) if tpl["builtin"] == "kaoyan"), 1)
        route_id = logic.add_route(self.core, "kaoyan")
        self.assertEqual(len(next(r for r in logic.routes(self.core) if r["id"] == route_id)["stations"]), 3)
        logic.restore_default(self.core, "kaoyan")
        self.assertEqual(logic.template(self.core, "kaoyan"), logic.builtin_template("kaoyan"))
        logic.set_hidden(self.core, "qimo")
        self.assertNotIn("builtin:qimo", [tpl["id"] for tpl in logic.templates(self.core, include_hidden=False)])
        self.assertTrue(logic.template(self.core, "qimo")["hidden"])
        logic.set_hidden(self.core, "qimo", False)
        self.assertIn("builtin:qimo", [tpl["id"] for tpl in logic.templates(self.core, include_hidden=False)])
        # Own templates come first, can be renamed through a save, and deleted.
        own = logic.save_template(self.core, self.own_template())
        self.assertEqual(logic.templates(self.core)[0]["id"], own)
        logic.save_template(self.core, dict(logic.template(self.core, own), name="改名后的模板"))
        self.assertEqual(logic.template(self.core, own)["name"], "改名后的模板")
        logic.delete_template(self.core, own)
        self.assertIsNone(logic.template(self.core, own))
        logic.delete_template(self.core, "builtin:cet")  # Built-ins are never deleted.
        self.assertIsNotNone(logic.template(self.core, "cet"))

    def test_routes_are_copies_of_their_template(self):
        own = logic.save_template(self.core, self.own_template())
        route_id = logic.add_route(self.core, own)
        route = logic.routes(self.core)[0]
        self.assertEqual((route["name"], route["cycle"], route["preset"], route["template"]), ("某省考公 2027", "2027 年度", "shengkao", own))
        self.assertEqual([(s["name"], s["date_start"], s["time"], s["end_time"], s["fuzzy"], s["note"], s["hint"]) for s in route["stations"]],
                         [("报名", "2027-01-20", "9:00", "18:00", "", "每天 9:00 至 18:00", ""), ("笔试", "2027-03-14", "", "", "", "", ""),
                          ("成绩公布", "2027-04-11", "", "", "mid", "", ""), ("资格复审", "", "", "", "", "带上学信网备案表", "上一届：4 月下旬")])
        changed = logic.template(self.core, own)
        changed["stations"] = changed["stations"][:1]
        changed["name"] = "改过的模板"
        logic.save_template(self.core, changed)
        route = next(r for r in logic.routes(self.core) if r["id"] == route_id)
        self.assertEqual((route["name"], len(route["stations"])), ("某省考公 2027", 4))

    def test_a_route_saved_as_a_template(self):
        route_id = logic.add_route(self.core, logic.save_template(self.core, self.own_template()))
        route = logic.routes(self.core)[0]
        kept = logic.route_as_template(route, keep_dates=True)
        self.assertEqual([s["start"] for s in kept["stations"]], ["2027-01-20", "2027-03-14", "2027-04-11", ""])
        hints = logic.route_as_template(route, keep_dates=False, hint_text=lambda s: f"上一届：{s['date_start']}")
        self.assertEqual([(s["start"], s["hint"]) for s in hints["stations"]],
                         [("", "上一届：2027-01-20"), ("", "上一届：2027-03-14"), ("", "上一届：2027-04-11"), ("", "上一届：4 月下旬")])
        self.assertEqual(hints["year"], "")
        saved = logic.template(self.core, logic.save_template(self.core, kept))
        self.assertEqual(saved["name"], "某省考公 2027 (2)")
        self.assertEqual(route_id, logic.routes(self.core)[0]["id"])

    def test_a_new_cycle_keeps_last_cycles_dates_as_hints(self):
        old = logic.add_route(self.core, "kaoyan")
        self.assertFalse(logic.needs_new_cycle(self.routes()[0]))
        logic.TODAY = date(2027, 5, 1)  # Every dated station has passed.
        route = logic.annotate(logic.routes(self.core))[0]
        self.assertTrue(logic.needs_new_cycle(route))
        new = logic.start_new_cycle(self.core, old)
        self.assertEqual([r["id"] for r in logic.routes(self.core)], [new])
        self.assertEqual([r["id"] for r in logic.routes(self.core, archived=True)], [old])  # Hidden, not deleted.
        fresh = logic.routes(self.core)[0]
        self.assertEqual((fresh["cycle"], fresh["previous_id"], fresh["name"]), ("Class of 2028", old, "Postgraduate exam"))
        self.assertEqual(len(fresh["stations"]), 8)
        self.assertTrue(all(not s["date_start"] and not s["draft"] for s in fresh["stations"]))
        prelim = next(s for s in fresh["stations"] if s["kind"] == "prelim")
        self.assertEqual(prelim["hint"], "Last cycle: 2026-12-19 to 2026-12-20")
        scores = next(s for s in fresh["stations"] if s["kind"] == "scores")
        self.assertEqual(scores["hint"], "Last cycle the national lines came out on Feb 28")  # Undated hints stay.
        self.assertFalse(logic.needs_new_cycle(logic.annotate(logic.routes(self.core))[0]))
        # Or every date moved on a year, as a draft until checked.
        logic.set_archived(self.core, old, False)
        drafted = logic.start_new_cycle(self.core, old, shift=True, archive=False, hint_text=lambda s: "上一届", cycle="2028 届")
        self.assertEqual(len(logic.routes(self.core)), 3)
        route = next(r for r in logic.routes(self.core) if r["id"] == drafted)
        self.assertEqual(route["cycle"], "2028 届")
        prelim = next(s for s in route["stations"] if s["kind"] == "prelim")
        self.assertEqual((prelim["date_start"], prelim["date_end"], prelim["draft"], prelim["hint"]), ("2027-12-19", "2027-12-20", 1, "上一届"))
        logic.update_station(self.core, prelim["id"], date_start="2027-12-25", date_end="2027-12-26")
        confirmed = next(s for s in logic.routes(self.core) if s["id"] == drafted)["stations"]
        self.assertEqual(next(s for s in confirmed if s["kind"] == "prelim")["draft"], 0)
        # 29 February moves to the 28th.
        leap = logic.add_route(self.core, "blank", "Leap")
        logic.add_station(self.core, leap, "Exam", "exam", "2028-02-29")
        moved = logic.start_new_cycle(self.core, leap, shift=True)
        self.assertEqual(next(r for r in logic.routes(self.core) if r["id"] == moved)["stations"][0]["date_start"], "2029-02-28")
        self.assertEqual(logic.bump_year("2027 届 / 2026 下半年"), "2028 届 / 2027 下半年")

    def test_stations_can_be_reordered(self):
        route_id = logic.add_route(self.core, "zhaopin")
        ids = [s["id"] for s in logic.routes(self.core)[0]["stations"]]
        self.assertTrue(logic.move_station(self.core, ids[0], 1))
        self.assertEqual([s["id"] for s in logic.routes(self.core)[0]["stations"]][:2], [ids[1], ids[0]])
        self.assertFalse(logic.move_station(self.core, ids[1], -1))  # Already first.
        logic.update_station(self.core, ids[2], date_start="2026-12-01")
        logic.update_station(self.core, ids[3], date_start="2026-12-05")
        self.assertFalse(logic.move_station(self.core, ids[3], -1))  # Two dated stations stay in date order.
        self.assertTrue(logic.move_station(self.core, ids[4], -1))
        order = [s["id"] for s in logic.routes(self.core)[0]["stations"]]
        self.assertEqual(order[2:5], [ids[2], ids[4], ids[3]])
        self.assertEqual(route_id, logic.routes(self.core)[0]["id"])

    def test_archives_from_the_first_release_gain_the_new_columns(self):
        with self.core._write_lock, self.core._connect() as db:
            db.executescript("""
                DROP TABLE study_timeline_sources; DROP TABLE study_timeline_stations; DROP TABLE study_timeline_routes;
                CREATE TABLE study_timeline_routes (id INTEGER PRIMARY KEY, preset TEXT NOT NULL DEFAULT 'blank', name TEXT NOT NULL,
                    color TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
                CREATE TABLE study_timeline_stations (id INTEGER PRIMARY KEY, route_id INTEGER NOT NULL REFERENCES study_timeline_routes(id) ON DELETE CASCADE,
                    seq INTEGER NOT NULL DEFAULT 0, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'custom', date_start TEXT NOT NULL DEFAULT '',
                    date_end TEXT NOT NULL DEFAULT '', time TEXT NOT NULL DEFAULT '', end_time TEXT NOT NULL DEFAULT '', fuzzy TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT '', hint TEXT NOT NULL DEFAULT '', done INTEGER NOT NULL DEFAULT 0, done_at REAL NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL);
                INSERT INTO study_timeline_routes(id,preset,name,color,position,created_at) VALUES(1,'guokao','Old','#8EC5E8',1,0);
                INSERT INTO study_timeline_stations(route_id,name,kind,date_start,date_end,created_at) VALUES(1,'Written exam','written','2026-11-29','2026-11-29',0);
            """)
        logic.ensure_schema(self.core)
        route = self.routes()[0]
        self.assertEqual((route["name"], route["archived"], route["cycle"], route["stations"][0]["draft"]), ("Old", 0, "", 0))
        self.assertEqual(logic.next_stop([route])[1]["kind"], "written")

    # Calendars, notes and other apps -------------------------------------

    def calendar_routes(self):
        ids = self.scan({"国考公告.txt": "2027年度中央机关公务员考试公告\n公共科目笔试时间：2026年11月29日\n"})
        logic.add_route(self.core, "kaoyan")
        guokao = logic.add_route(self.core, "guokao")
        written = next(s for s in logic.routes(self.core)[1]["stations"] if s["kind"] == "written")
        logic.update_station(self.core, written["id"], note="带身份证, 准考证; 2B 铅笔\n别迟到", end_time="11:00",
                             file_id=ids["国考公告.txt"], sentence="公共科目笔试时间：2026年11月29日")
        mine = logic.add_route(self.core, "blank", "My very long route name that keeps going and going for the folding test")
        logic.add_station(self.core, mine, "Results", "scores", "2027-03-11", "2027-03-20", fuzzy="mid")
        drafted = logic.add_station(self.core, mine, "Interview", "interview", "2027-04-02")
        logic.update_station(self.core, drafted, draft=1)
        logic.add_station(self.core, mine, "Sign", "sign")
        return guokao, mine

    def test_calendar_file_follows_rfc_5545(self):
        self.calendar_routes()
        route_list = logic.routes(self.core)
        moment = datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc)
        text, count, skipped = logic.to_ics(route_list, now=moment)
        # Structure: CRLF everywhere, folded lines at most 75 octets, balanced blocks.
        self.assertTrue(text.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"))
        self.assertTrue(text.endswith("END:VCALENDAR\r\n"))
        self.assertNotIn("\n", text.replace("\r\n", ""))
        physical = text.split("\r\n")[:-1]
        self.assertTrue(all(len(line.encode("utf-8")) <= 75 for line in physical))
        self.assertTrue(any(line.startswith(" ") for line in physical))  # The long summary was folded.
        lines = text.replace("\r\n ", "").split("\r\n")[:-1]
        for block in ("VCALENDAR", "VEVENT", "VALARM", "VTIMEZONE", "STANDARD"):
            self.assertEqual(lines.count(f"BEGIN:{block}"), lines.count(f"END:{block}"), block)
        self.assertEqual(lines.count("BEGIN:VEVENT"), count)
        self.assertEqual(lines.count("TRIGGER:-P1D"), count)  # One reminder a day before each.
        # Skipped: to-be-announced stations and parts of a month.
        tba = sum(1 for route in route_list for s in route["stations"] if not s["date_start"])
        self.assertEqual(skipped, tba + 1)
        self.assertEqual(count, sum(1 for route in route_list for s in route["stations"] if s["date_start"]) - 1)
        events = {}
        for chunk in "\r\n".join(lines).split("BEGIN:VEVENT\r\n")[1:]:
            fields = dict(line.split(":", 1) for line in chunk.split("\r\nBEGIN:VALARM")[0].split("\r\n") if ":" in line and not line.startswith(("BEGIN", "END", "ACTION", "TRIGGER")))
            events[fields["SUMMARY"]] = fields
        # All-day, timed and multi-day.
        prelim = events["Postgraduate exam · Preliminary exam"]
        self.assertEqual((prelim["DTSTART;VALUE=DATE"], prelim["DTEND;VALUE=DATE"]), ("20261219", "20261221"))
        written = events["National civil service exam · Written exam"]
        self.assertEqual((written["DTSTART;TZID=Asia/Shanghai"], written["DTEND;TZID=Asia/Shanghai"]), ("20261129T090000", "20261129T110000"))
        self.assertIn("TZID:Asia/Shanghai", lines)
        registration = events["Postgraduate exam · Formal registration"]  # A window with hours: an all-day span.
        self.assertEqual((registration["DTSTART;VALUE=DATE"], registration["DTEND;VALUE=DATE"]), ("20261015", "20261025"))
        self.assertIn("Opens 9:00", registration["DESCRIPTION"])
        # Escaped text with the note and the source file's name.
        self.assertEqual(written["DESCRIPTION"], "带身份证\\, 准考证\\; 2B 铅笔\\n别迟到\\nFrom 国考公告.txt")
        self.assertIn("My very long route name that keeps going and going for the folding test · Interview (to confirm)", events)
        self.assertEqual(written["DTSTAMP"], "20261129T080000Z")
        # UIDs: one per station, the same in every export.
        uids = [line[4:] for line in lines if line.startswith("UID:")]
        self.assertEqual(len(uids), len(set(uids)))
        again, _, _ = logic.to_ics(logic.routes(self.core))
        self.assertEqual(uids, [line[4:] for line in again.replace("\r\n ", "").split("\r\n") if line.startswith("UID:")])
        # In the person's language, and to a new file each time.
        words = {"Postgraduate exam": "考研", "Preliminary exam": "初试"}
        translated, _, _ = logic.to_ics(route_list, lambda text: words.get(text, text))
        self.assertIn("SUMMARY:考研 · 初试", translated.replace("\r\n ", ""))
        folder = Path(self.folder.name) / "calendar"
        folder.mkdir()
        first, written_count, _ = logic.export_ics(route_list, folder, "上岸线路图 2026-11-29")
        second, _, _ = logic.export_ics(route_list, folder, "上岸线路图 2026-11-29")
        self.assertEqual((first.name, second.name), ("上岸线路图 2026-11-29.ics", "上岸线路图 2026-11-29 (2).ics"))
        self.assertIn(b"\r\nEND:VCALENDAR\r\n", first.read_bytes())
        self.assertEqual(written_count, count)
        self.assertEqual(logic.ics_escape("a\\b,c;d\r\ne"), "a\\\\b\\,c\\;d\\ne")
        self.assertEqual(logic.ics_fold("X" * 75), "X" * 75)
        self.assertEqual(logic.ics_fold("X" * 76), "X" * 75 + "\r\n X")

    def test_markdown_for_note_apps(self):
        self.calendar_routes()
        text = logic.to_markdown(logic.routes(self.core), DAY)
        self.assertTrue(text.startswith("# Exam routes · 2026-11-29\n\n## Postgraduate exam · Class of 2027\n"))
        self.assertIn("## National civil service exam · 2027 recruitment", text)
        self.assertIn("- [x] 2026-10-09 ~ 10-12 · **Pre-registration** · Passed", text)
        self.assertIn("- [ ] 2026-12-19 ~ 12-20 · **Preliminary exam** · In 20 days", text)
        self.assertIn("- [ ] To be announced · **Print admission ticket**", text)
        self.assertIn("- [ ] 2026-11-29 9:00–11:00 · **Written exam** · Today — 带身份证, 准考证; 2B 铅笔 别迟到; From 国考公告.txt", text)
        self.assertIn("- [ ] 2027-03 Middle of the month · **Results**", text)
        self.assertIn("**Interview** · In 124 days · to confirm", text)
        self.assertIn("- [ ] 2026-11-23 ~ 11-29 · **Print admission ticket** · Under way", text)
        self.assertNotIn("\r", text)
        words = {"Exam routes": "上岸线路图", "Passed": "已过", "Postgraduate exam": "考研"}
        self.assertIn("# 上岸线路图 · 2026-11-29", logic.to_markdown(logic.routes(self.core), DAY, lambda w: words.get(w, w)))
        path = logic.export_markdown(logic.routes(self.core), Path(self.folder.name), "routes", DAY)
        self.assertEqual(path.read_text(encoding="utf-8"), text)
        self.assertEqual(logic.export_markdown([], Path(self.folder.name), "routes", DAY).name, "routes (2).md")

    def test_upcoming_lists_the_next_stops(self):
        guokao, mine = self.calendar_routes()
        found = logic.upcoming(self.core, days=30)
        self.assertEqual([(item["route"], item["station"], item["days_left"]) for item in found],
                         [("National civil service exam", "Print admission ticket", 0),
                          ("National civil service exam", "Written exam", 0),
                          ("Postgraduate exam", "Preliminary exam", 20)])
        written = found[1]
        self.assertEqual((written["start"], written["end"], written["time"], written["end_time"], written["done"]),
                         ("2026-11-29", "2026-11-29", "9:00", "11:00", False))
        self.assertEqual(len(written["file_ids"]), 1)
        self.assertEqual(set(written), {"route", "station", "start", "end", "time", "end_time", "days_left", "done", "file_ids",
                                        "route_id", "station_id", "kind", "cycle", "draft"})
        self.assertEqual([item["station"] for item in logic.upcoming(self.core, days=10)], ["Print admission ticket", "Written exam"])
        self.assertEqual(len(logic.upcoming(self.core, on=date(2027, 3, 1), days=40)), 2)  # Results (mid-March) and the drafted interview.
        logic.set_done(self.core, written["station_id"])
        self.assertTrue(logic.upcoming(self.core, days=0)[1]["done"])
        logic.set_archived(self.core, guokao)
        self.assertEqual([item["station"] for item in logic.upcoming(self.core, days=30)], ["Preliminary exam"])
        self.assertEqual(logic.upcoming(self.core, on=date(2030, 1, 1)), [])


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
        self.window.open_module("timeline")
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
        self.window.open_module("timeline")
        self.settle()
        self.assertEqual(self.page.countdown.tear, 1.0)
        self.assertEqual(self.page.map.drawn, 1.0)
        self.assertFalse(self.page.map.ticker.timer.isActive())
        self.assertEqual(self.page.countdown.value(), 20)

    def test_template_editor_station_editor_and_import(self):
        import page_timeline as ui_page
        from PySide6.QtCore import QDate, QMimeData, QPointF, QUrl
        from PySide6.QtGui import QDropEvent
        page = self.page
        self.window.open_module("timeline")
        self.settle()
        # The station editor covers a part of a month, a range with times, and refuses a bad time.
        dialog = ui_page.StationDialog(page, None, DAY)
        dialog.name.setText("Results")
        dialog.kind.setCurrentIndex(dialog.kind.findData("scores"))
        dialog.mode.setCurrentIndex(ui_page.DATE_MODES.index("fuzzy"))
        dialog.month.setDate(QDate(2027, 3, 1))
        dialog.part.setCurrentIndex(dialog.part.findData("late"))
        self.assertEqual({k: dialog.values()[k] for k in ("name", "kind", "start", "end", "fuzzy")},
                         {"name": "Results", "kind": "scores", "start": "2027-03-21", "end": "2027-03-31", "fuzzy": "late"})
        dialog.mode.setCurrentIndex(ui_page.DATE_MODES.index("range"))
        dialog.start.setDate(QDate(2027, 1, 20))
        dialog.end.setDate(QDate(2027, 1, 26))
        dialog.time.setText("8:00")
        dialog.end_time.setText("18:00")
        dialog.hint.setText("上一届：1 月下旬")
        values = dialog.values()
        self.assertEqual((values["start"], values["end"], values["time"], values["end_time"], values["fuzzy"], values["hint"]),
                         ("2027-01-20", "2027-01-26", "8:00", "18:00", "", "上一届：1 月下旬"))
        dialog.show()
        dialog.time.setText("8 o'clock")
        dialog.check()
        self.assertEqual(dialog.result(), 0)
        self.assertTrue(dialog.problem.isVisible())
        dialog.close()

        # Editing a built-in through the template editor stores an override.
        def edit(self):
            self.name.setText("国考（我的版本）")
            self.list.setCurrentRow(0)
            self.move(1)
            self.remove()
            return ui_page.QDialog.Accepted

        with patch.object(ui_page.TemplateDialog, "exec", edit):
            page.edit_template(logic.template(self.window.core, "guokao"))
        edited = logic.template(self.window.core, "guokao")
        self.assertTrue(edited["overridden"])
        self.assertEqual(edited["name"], "国考（我的版本）")
        self.assertEqual(len(edited["stations"]), 7)
        self.assertEqual([s["kind"] for s in edited["stations"][:2]], ["payment", "ticket"])  # Registration moved down, then removed.
        self.assertNotIn("reg", [s["kind"] for s in edited["stations"]])
        manager = ui_page.TemplateManager(page)
        self.assertEqual(set(manager.rows), {tpl["id"] for tpl in logic.templates(self.window.core)})
        manager.close()
        # Import from a file, then a route from the imported template.
        folder = self.scratch / "shared"
        folder.mkdir()
        envelope = {"roostfile": "route-template", "format": 1, "name": "某省考公（2027）", "year": "2027 年度",
                    "note": "博主整理", "made": "2026-11-28", "color": "#F2A7C3", "stations": [
                        {"name": "报名", "kind": "reg", "start": "2027-01-20", "end": "2027-01-26", "time": "", "end_time": "",
                         "fuzzy": "", "note": "", "hint": ""},
                        {"name": "笔试", "kind": "written", "start": "2027-03-14", "end": "2027-03-14", "time": "9:00", "end_time": "",
                         "fuzzy": "", "note": "", "hint": ""}]}
        good = folder / "某省考公.route.json"
        good.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")
        template_id = page.import_file(good)
        imported = logic.template(self.window.core, template_id)
        self.assertEqual((imported["name"], len(imported["stations"])), ("某省考公（2027）", 2))
        route_id = page.add_route(imported)
        self.settle()
        route = next(r for r in page.routes if r["id"] == route_id)
        self.assertEqual((route["name"], route["cycle"], route["color"]), ("某省考公（2027）", "2027 年度", "#F2A7C3"))
        self.assertEqual([s["date_start"] for s in route["stations"]], ["2027-01-20", "2027-03-14"])
        # A bad file is explained and changes nothing; a dropped file imports like a picked one.
        bad = folder / "bad.route.json"
        bad.write_text(json.dumps(dict(envelope, roostfile="checklist-template")), encoding="utf-8")
        count = len(logic.templates(self.window.core))
        with patch.object(ui_page.QMessageBox, "warning") as warned:
            self.assertIsNone(page.import_file(bad))
        warned.assert_called_once()
        self.assertIn("材料清单", warned.call_args[0][2])
        self.assertEqual(len(logic.templates(self.window.core)), count)
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(good))])
        drop = QDropEvent(QPointF(20, 20), ui_page.Qt.CopyAction, mime, ui_page.Qt.LeftButton, ui_page.Qt.NoModifier)
        page.dropEvent(drop)
        self.assertIn("某省考公（2027） (2)", [tpl["name"] for tpl in logic.templates(self.window.core)])
        # Exported from the page, the file is named after the template and never overwrites.
        first = page.export_template(imported, folder)
        second = page.export_template(imported, folder)
        self.assertEqual((first.name, second.name), ("某省考公（2027）.route.json", "某省考公（2027） (2).route.json"))
        self.assertEqual(json.loads(first.read_text(encoding="utf-8")), envelope)  # Round trip through the page.

    def test_a_new_cycle_from_the_page(self):
        import page_timeline as ui_page
        old = logic.add_route(self.window.core, "kaoyan")
        logic.TODAY = date(2027, 6, 1)
        self.window.open_module("timeline")
        self.settle()
        route = self.page.routes[0]
        self.assertTrue(logic.needs_new_cycle(route, date(2027, 6, 1)))
        self.assertTrue(any(kind == "newcycle" for _, kind, _, _ in self.page.map.hits))
        dialog = ui_page.NewCycleDialog(self.page, route)
        self.assertEqual(dialog.cycle.text(), "2028 届")
        with patch.object(dialog, "exec", return_value=ui_page.QDialog.Accepted):
            new = self.page.new_cycle(route, dialog)
        self.settle()
        self.assertEqual([r["id"] for r in self.page.routes], [new])
        fresh = self.page.routes[0]
        self.assertEqual(fresh["cycle"], "2028 届")
        prelim = next(s for s in fresh["stations"] if s["kind"] == "prelim")
        self.assertEqual(prelim["hint"], "上一届：12 月 19 日 – 12 月 20 日")
        self.assertEqual([r["id"] for r in logic.routes(self.window.core, archived=True)], [old])
        # Save it as a template keeping only hints.
        template_id = self.page.save_route_as_template(fresh, keep_dates=False)
        saved = logic.template(self.window.core, template_id)
        self.assertEqual(saved["name"], "考研 (2)")  # The built-in already reads 考研 in Chinese.
        self.assertTrue(all(not s["start"] for s in saved["stations"]))

    def test_calendar_and_markdown_exports_from_the_page(self):
        from PySide6.QtGui import QGuiApplication
        for key in ("kaoyan", "guokao", "shengkao"):
            logic.add_route(self.window.core, key)
        self.window.open_module("timeline")
        self.settle()
        page = self.page
        menu = page.export_menu()
        texts = [action.text() for action in menu.actions() if action.text()]
        self.assertEqual(texts[:2], ["存为图片…", "导出到日历（.ics）…"])
        self.assertIn("复制为 Markdown", texts)
        self.assertIn("导出 Markdown…", texts)
        path, count, skipped = page.export_ics(folder=str(self.scratch))
        self.assertEqual(path.name, "上岸线路图 2026-11-29.ics")
        body = path.read_text(encoding="utf-8")
        self.assertIn("SUMMARY:考研 · 初试", body.replace("\r\n ", ""))
        self.assertEqual(body.count("BEGIN:VEVENT"), count)
        self.assertEqual(skipped, sum(1 for r in page.routes for s in r["stations"] if not s["date_start"]))
        one, single, _ = page.export_ics([page.routes[1]], str(self.scratch))
        self.assertTrue(one.name.startswith("国考 2026-11-29"))
        self.assertEqual(single, 4)
        markdown = page.export_markdown(str(self.scratch))
        content = markdown.read_text(encoding="utf-8")
        self.assertTrue(content.startswith("# 上岸线路图 · 2026-11-29"))
        self.assertIn("## 省考", content)
        self.assertIn("**初试** · 还有 20 天", content)
        page.copy_markdown()
        self.assertEqual(QGuiApplication.clipboard().text(), page.markdown())

    def test_light_theme_switches_without_rebuilding(self):
        import theme
        import page_timeline as ui_page
        from PySide6.QtGui import QImage
        self.addCleanup(theme.use, "dark")
        theme.use("dark")  # Whatever the saved appearance, start from dark.
        for key in ("kaoyan", "guokao", "shengkao"):
            logic.add_route(self.window.core, key)
        self.window.select_place("study:timeline")
        self.settle()
        page = self.page
        page.apply_theme()
        kaoyan = next(r for r in page.routes if r["preset"] == "kaoyan")
        self.assertEqual(kaoyan["color"], theme.DARK["FUN_RED"])  # Stored once, in the dark palette's value.
        dialog = ui_page.TemplateDialog(page, logic.template(self.window.core, "kaoyan"), DAY)
        dialog.show()
        self.addCleanup(dialog.reject)
        dark_sheet = page.styleSheet()
        self.assertIn(theme.DARK["RAISED"], dark_sheet)
        ics_before, _, _ = logic.to_ics(page.routes, now=datetime(2026, 11, 29, tzinfo=timezone.utc))
        markdown_before = page.markdown()
        theme.use("light")
        page.apply_theme()
        self.settle()
        sheet = page.styleSheet()
        self.assertIn(theme.LIGHT["CARD"], sheet)
        self.assertNotIn(theme.DARK["RAISED"], sheet)
        self.assertNotEqual(sheet, dark_sheet)
        self.assertIn(theme.LIGHT["CARD"], dialog.styleSheet())  # An open dialog follows on its own.
        self.assertIn(theme.LIGHT["FUN_RED"].lower(), dialog.swatches[0].styleSheet().lower())
        self.assertEqual(ui_page.color_of(kaoyan).name().upper(), theme.LIGHT["FUN_RED"].upper())
        self.assertEqual(ui_page.paper().name().upper(), theme.LIGHT["CARD"].upper())
        for key in theme.FUN_KEYS + ("ACCENT",):  # Badge text and route-coloured text stay readable on paper.
            self.assertGreaterEqual(theme.contrast(ui_page.on_color().name(), theme.LIGHT[key]), 4.5, key)
            self.assertGreaterEqual(theme.contrast(theme.LIGHT["BG"], theme.LIGHT[key]), 4.5, key)
        picture = page.export_to(self.scratch)
        self.assertEqual(QImage(str(picture)).pixelColor(4, 4).name().upper(), theme.LIGHT["BG"].upper())
        # Calendar and note exports do not depend on the palette.
        self.assertEqual(logic.to_ics(page.routes, now=datetime(2026, 11, 29, tzinfo=timezone.utc))[0], ics_before)
        self.assertEqual(page.markdown(), markdown_before)
        theme.use("dark")
        page.apply_theme()
        self.assertEqual(page.styleSheet(), dark_sheet)
        self.assertIn(theme.DARK["RAISED"], dialog.styleSheet())
        self.assertEqual(ui_page.color_of(kaoyan).name().upper(), theme.DARK["FUN_RED"].upper())
        for key in theme.FUN_KEYS + ("ACCENT",):
            self.assertGreaterEqual(theme.contrast(ui_page.on_color().name(), theme.DARK[key]), 4.5, key)
        dark_picture = page.export_to(self.scratch)
        self.assertEqual(QImage(str(dark_picture)).pixelColor(4, 4).name().upper(), theme.DARK["BG"].upper())

    def test_empty_state_offers_presets(self):
        self.window.open_module("timeline")
        self.settle()
        self.assertTrue(self.page.empty.isVisible())
        self.assertFalse(self.page.map.isVisible())
        # The guide reads in full, light or dark, side panel open or folded, wide or narrow.
        from PySide6.QtWidgets import QPushButton
        import theme
        self.addCleanup(theme.use, "dark")
        for width, palette, side in ((1100, "light", True), (1100, "light", False), (900, "dark", True), (1440, "dark", False)):
            theme.use(palette)
            self.page.apply_theme()
            self.window.resize(width, 700)
            if self.page.side_open != side:
                self.page.toggle_side()
            self.settle()
            hint = self.page.empty_hint
            room = self.page.scroll.viewport().width()
            self.assertGreaterEqual(hint.height(), hint.heightForWidth(hint.width()), (width, palette, side))
            self.assertLessEqual(hint.mapTo(self.page.scroll.viewport(), hint.rect().topRight()).x(), room, (width, palette, side))
            for chip in self.page.empty.findChildren(QPushButton):
                self.assertGreaterEqual(chip.height(), chip.sizeHint().height(), chip.text())
        # One choice of six is picked; the button that draws it is the page's only solid one.
        page = self.page
        import page_timeline as ui_page
        self.assertTrue(page.found)
        self.assertEqual([c.key for c in page.choices][:6], [title for title, _, _ in ui_page.CHOICES])
        self.assertEqual([c.name.full for c in page.choices][:6], ["考研", "四六级", "考公考编", "期中期末", "求职", "毕业论文"])
        checked = [c for c in page.choices if c.isChecked()]
        self.assertEqual([c.key for c in checked], ["Postgraduate exam"])  # Its dates were found in the demo's files.
        self.assertTrue(checked[0].found)
        self.assertTrue(checked[0].note.full.startswith("已找到"), checked[0].note.full)
        self.assertEqual(page.draw_button.text(), "画出考研线路")
        self.assertEqual(self.primaries(), [page.draw_button])
        self.assertEqual(page.blank_button.objectName(), "quiet")
        # Empty, there is no countdown art and no export; only a quiet "import" up top.
        self.assertFalse(page.countdown.isVisible())
        self.assertFalse(page.more_button.isVisible())
        self.assertFalse(page.add_button.isVisible())
        self.assertTrue(page.import_button.isVisible())
        self.assertEqual(page.import_button.objectName(), "quiet")
        # Found dates: a heading with the count, one line on what "Add" does, then Add / Dismiss per date.
        self.assertEqual(page.side_title.text(), f"资料里找到 {len(page.offers)} 个日期")
        self.assertTrue(page.side_note.isVisible())
        cards = page.cards.findChildren(ui_page.SuggestionCard)
        self.assertEqual(len(cards), len(page.offers))
        cet = next(card for card in cards if card.offer["preset"] == "cet" and card.offer["kind"] == "written")
        self.assertEqual((cet.add_button.text(), cet.skip_button.text()), ("加入四六级线", "忽略"))
        self.assertEqual(cet.findChild(ui_page.QLabel, "tlFound").text(), "四六级笔试")
        for card in cards:
            self.assertLessEqual(card.minimumSizeHint().width(), page.side_scroll.viewport().width() - 8, card.add_button.text())
        # Picking another answer moves the tick and the button's words; a refresh keeps the pick.
        other = next(c for c in page.choices if c.key == "CET-4/6")
        other.click()
        self.assertEqual([c.key for c in page.choices if c.isChecked()], ["CET-4/6"])
        self.assertEqual(page.draw_button.text(), "画出四六级线路")
        page.refresh()
        self.settle()
        self.assertEqual([c.key for c in page.choices if c.isChecked()], ["CET-4/6"])
        page.draw_button.click()
        self.settle()
        self.assertFalse(self.page.empty.isVisible())
        self.assertEqual(self.page.routes[0]["preset"], "cet")
        self.assertEqual(self.page.countdown.value(), 13)
        # With a route on the map: "Add route" is the one main action; templates and export wait behind "...".
        self.assertEqual(self.primaries(), [page.add_button])
        self.assertTrue(page.more_button.isVisible())
        self.assertFalse(page.import_button.isVisible())
        texts = [action.text() for action in page.more_menu().actions() if action.text()]
        for text in ("模板…", "导入模板…", "存为图片…", "导出到日历（.ics）…", "复制为 Markdown"):
            self.assertIn(text, texts)

    def primaries(self):
        from PySide6.QtWidgets import QPushButton
        return [button for button in self.page.findChildren(QPushButton) if button.objectName() == "primary" and button.isVisible()]

    def test_empty_state_blank_route_and_hidden_templates(self):
        import page_timeline as ui_page
        core = self.window.core
        for key in ("guokao", "shengkao", "qimo"):
            logic.set_hidden(core, key)
        self.window.open_module("timeline")
        self.settle()
        page = self.page
        keys = [c.key for c in page.choices]
        self.assertNotIn("Midterms and finals", keys)  # Its only template was hidden.
        civil = next(c for c in page.choices if c.key == "Civil service and public jobs")
        self.assertEqual(civil.tpl["builtin"], "xuandiao")  # The group falls back to a template that is still shown.
        civil.click()
        self.assertEqual(page.draw_button.text(), "画出选调生线路")
        # The person's own template is an answer too, after the six.
        logic.save_template(core, {"id": "", "builtin": "", "preset": "blank", "name": "我的模板", "color": "", "year": "",
                                   "note": "", "made": "", "stations": [{"name": "开始", "kind": "custom"}]})
        page.refresh()
        self.settle()
        self.assertEqual(page.choices[-1].name.full, "我的模板")
        self.assertEqual(page.choices[-1].note.full, "1 站")
        self.assertEqual([c.key for c in page.choices if c.isChecked()], ["Civil service and public jobs"])
        with patch.object(ui_page.QInputDialog, "getText", return_value=("我的线", True)):
            page.blank_button.click()
        self.settle()
        self.assertEqual([(r["name"], r["stations"]) for r in page.routes], [("我的线", [])])


if __name__ == "__main__":
    unittest.main()
