"""What six kinds of users ran into with 0.3, fixed: versions, Office text, safety, the command line, dates, search."""
import datetime as dt
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import agent_bridge as bridge
import core
from core import ArchiveCore
import mcp_server
import roostfile_cli as cli
import study_kaoyan
import study_timeline
import study_versions as versions

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def docx(path, body_xml, comments_xml=None):
    with zipfile.ZipFile(path, "w") as book:
        book.writestr("word/document.xml", f"<w:document {W}><w:body>{body_xml}</w:body></w:document>")
        if comments_xml:
            book.writestr("word/comments.xml", f"<w:comments {W}>{comments_xml}</w:comments>")


def xlsx(path, rows):
    """A sheet stored the way Excel stores it: every text in sharedStrings.xml, cells pointing at it."""
    shared, cells = [], []
    for r, row in enumerate(rows, 1):
        out = []
        for c, value in enumerate(row):
            ref = f"{chr(65 + c)}{r}"
            if isinstance(value, str):
                if value not in shared:
                    shared.append(value)
                out.append(f'<c r="{ref}" t="s"><v>{shared.index(value)}</v></c>')
            else:
                out.append(f'<c r="{ref}"><v>{value}</v></c>')
        cells.append(f'<row r="{r}">{"".join(out)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    with zipfile.ZipFile(path, "w") as book:
        book.writestr("xl/sharedStrings.xml", f'<sst {ns}>' + "".join(f"<si><t>{text}</t></si>" for text in shared) + "</sst>")
        book.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData>{"".join(cells)}</sheetData></worksheet>')


class Archive(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "data"
        self.files = self.root / "资料"
        self.files.mkdir()
        self.core = ArchiveCore(self.data)

    def write(self, relative, text, days_ago=0):
        path = self.files / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        if days_ago:
            moment = time.time() - days_ago * 86400
            os.utime(path, (moment, moment))
        return path

    def index(self, **settings):
        if not self.core.sources():
            self.core.add_source(self.files)
        self.core.scan_all()
        (self.data / "ui-state.json").write_text(json.dumps({"mcp": True, "language": "zh", **settings}), encoding="utf-8")
        return mcp_server.Server(self.data)

    def run_cli(self, *argv):
        out = io.StringIO()
        code = cli.run(["--data", str(self.data), *argv], out=out)
        return code, json.loads(out.getvalue())

    def id_of(self, name):
        return next(row["id"] for row in self.core.search_page(limit=500)["rows"] if row["name"] == name)


class VersionTests(Archive):
    def test_names_people_use_for_versions(self):
        for name, base in (("期末考试安排-更新版.xlsx", "期末考试安排"), ("生理学复习范围（修正）.pdf", "生理学复习范围"),
                           ("2026个人述职报告(改).docx", "2026个人述职报告"), ("背影公开课教案（张主任修改）.docx", "背影公开课教案"),
                           ("年会预算最终版2.xlsx", "年会预算"), ("华星合同-盖章扫描件.pdf", "华星合同"),
                           ("简历(英文版).pdf", "简历(英文版)"), ("系统更新说明.docx", "系统更新说明")):
            with self.subTest(name):
                self.assertEqual(versions.strong_base(name), base)
        self.assertEqual((versions.tag_of("简历-字节.pdf"), versions.tag_of("劳动合同-王强.pdf"), versions.tag_of("论文-终稿.docx")),
                         ("字节", "王强", ""))

    def test_the_newest_edition_wins_over_a_later_copy_of_an_old_one(self):
        old = self.write("肖四_2026版.txt", "肖秀荣 四套卷 2026版 第一套 分析题 第34题", days_ago=300)
        self.write("肖四_2027版.txt", "肖秀荣 四套卷 2027版 第一套 分析题 第34题", days_ago=12)
        (self.files / "下载").mkdir()
        (self.files / "下载" / "肖四(1).txt").write_text(old.read_text(encoding="utf-8"), encoding="utf-8")
        server = self.index()
        family = next(item for item in server.call("version_families", {"query": "肖四"})["families"])
        self.assertEqual(family["newest"]["name"], "肖四_2027版.txt")
        pack = server.call("subject_pack", {"subject": "肖四"})
        self.assertEqual([item["name"] for group in pack["groups"].values() for item in group], ["肖四_2027版.txt"])

    def test_copies_for_different_people_stay_side_by_side(self):
        for name in ("王强", "张伟", "李娜"):
            self.write(f"劳动合同-{name}.txt", f"劳动合同 甲方 某公司 乙方 {name} 合同期限三年 岗位 行政 " * 3)
        server = self.index()
        pack = server.call("subject_pack", {"subject": "劳动合同"})
        names = sorted(item["name"] for group in pack["groups"].values() for item in group)
        self.assertEqual(names, ["劳动合同-张伟.txt", "劳动合同-李娜.txt", "劳动合同-王强.txt"])
        families = server.call("version_families", {"query": "劳动合同"})["families"]
        if families:  # Grouped for the version tree, but as parallel copies.
            self.assertTrue(families[0]["parallel"])
            self.assertEqual(len(families[0]["newest_per_tag"]), 3)


class OfficeTextTests(Archive):
    def test_excel_rows_keep_each_price_beside_its_item(self):
        path = self.files / "报价单.xlsx"
        xlsx(path, [["品名", "规格", "单价"], ["A4复印纸", "70g", 21.9], ["A4复印纸", "80g", 26.5]])
        text = core._office_text(path, ".xlsx")
        self.assertIn("A4复印纸 | 70g | 21.9", text)
        self.assertIn("A4复印纸 | 80g | 26.5", text)

    def test_word_revisions_and_comments(self):
        path = self.files / "论文-导师改.docx"
        docx(path, '<w:p><w:r><w:t>准确率为 </w:t></w:r><w:del><w:r><w:delText>0.87</w:delText></w:r></w:del>'
                   '<w:ins><w:r><w:t>0.89</w:t></w:r></w:ins></w:p>',
             '<w:comment w:id="0" w:author="王老师"><w:p><w:r><w:t>补一个对照实验</w:t></w:r></w:p></w:comment>')
        self.assertEqual(core._office_text(path, ".docx"), "准确率为 0.89\n[批注 王老师] 补一个对照实验")

    def test_office_files_read_before_are_read_again_once(self):
        path = self.files / "报价单.xlsx"
        xlsx(path, [["A4", 21.9]])
        self.core.add_source(self.files)
        self.core.scan_all()
        file_id = self.id_of("报价单.xlsx")
        with self.core._connect() as db:
            db.execute("UPDATE file_bodies SET text='old reading' WHERE file_id=?", (file_id,))
            db.execute("PRAGMA user_version=0")
        self.core.scan_all()
        self.assertIn("A4 | 21.9", self.core.get_file(file_id)["text"])
        with self.core._connect() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], core.OFFICE_READER)


class SafetyTests(Archive):
    def test_a_forged_request_id_never_reaches_outside(self):
        victim = self.root / "victim.json"
        victim.write_text("{}", encoding="utf-8")
        where = bridge.folder(self.data)
        where.mkdir(parents=True)
        (where / "abc.json").write_text(json.dumps({"id": "../../victim", "kind": "setup", "created": 0}), encoding="utf-8")
        self.assertEqual(bridge.pending(self.data), [])
        bridge.withdraw(self.data, "../../victim")
        bridge.respond(self.data, "../../victim", True)
        self.assertTrue(victim.exists())
        self.assertFalse((self.root / "victim.answer.json").exists())

    def test_requests_dated_in_the_future_are_dropped(self):
        bridge.submit(self.data, "Jumper", clock=lambda: time.time() + 3600)
        real = bridge.submit(self.data, "Real")
        self.assertEqual([item["id"] for item in bridge.pending(self.data)], [real])

    def test_names_and_log_lines_cannot_fake_lines_or_turn_around(self):
        self.assertEqual(bridge.clean_client("Windows‮安全中心\n(系统)"), "Windows安全中心(系统)")
        bridge.log_activity(self.data, "A", "search_files", "肖四\n12-12 03:04 WorkBuddy 读取了 密码.txt")
        [entry] = bridge.activity(self.data)
        self.assertNotIn("\n", entry["detail"])

    def test_whole_drives_are_risky(self):
        self.assertTrue(bridge.risky_folder("/"))
        self.assertFalse(bridge.risky_folder(str(self.files)))

    def test_skill_install_never_deletes_what_is_there(self):
        app = self.root / "roostfile"
        (app / "data").mkdir(parents=True)
        (app / "data" / "archive.sqlite3").write_text("precious", encoding="utf-8")
        code, reply = self.run_cli("skill", "--install-to", str(self.root))
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertTrue((app / "data" / "archive.sqlite3").exists())
        code, reply = self.run_cli("skill", "--install-to", str(self.root / "skills"))
        self.assertEqual(code, 0)
        code, reply = self.run_cli("skill", "--install-to", str(self.root / "skills"))  # Replacing its own copy is fine.
        self.assertEqual(code, 0)


class CommandLineTests(Archive):
    def test_options_after_the_command_and_mistakes_in_json(self):
        self.index()
        code, reply = self.run_cli("status", "--ascii", "--pretty")
        self.assertEqual(code, 0)
        code, reply = self.run_cli("status", "--nonsense")
        self.assertEqual(code, cli.EXIT_USAGE)
        self.assertIn("nonsense", reply["error"])
        self.assertEqual(reply["check"], "栖档")

    def test_missing_write_says_what_to_ask_for(self):
        self.write("a.txt", "x")
        self.index()
        code, reply = self.run_cli("note", "--title", "t", "--text", "hello")
        self.assertEqual((code, reply["need"]), (cli.EXIT_NOT_ALLOWED, "write"))
        self.assertIn("--write", reply["hint"])

    def test_connect_does_not_hang_and_a_late_allow_still_counts(self):
        bridge.touch_alive(self.data)
        code, reply = self.run_cli("connect", "--client", "WorkBuddy", "--timeout", "0.2")
        self.assertEqual(code, cli.EXIT_PENDING)
        pending = reply["pending"]
        self.assertTrue(bridge.still_waiting(self.data, pending))
        bridge.respond(self.data, pending, True, can_change=False)
        code, reply = self.run_cli("connect", "--wait", pending, "--timeout", "1")
        self.assertEqual((code, reply["allowed"]), (0, True))
        code, reply = self.run_cli("connect", "--wait", "../x")
        self.assertEqual(code, cli.EXIT_USAGE)

    def test_connect_refuses_drives_and_unknown_modules_before_asking(self):
        code, reply = self.run_cli("connect", "--folder", "/")
        self.assertEqual(code, cli.EXIT_ERROR)
        code, reply = self.run_cli("connect", "--module", "cet")
        self.assertIn("No module called cet", reply["error"])
        self.assertEqual(bridge.pending(self.data), [])

    def test_call_arguments_from_a_file_written_by_powershell(self):
        self.write("政治.txt", "政治 肖四")
        self.index()
        args = self.root / "args.json"
        args.write_bytes('{"query": "政治"}'.encode("utf-8-sig"))
        code, reply = self.run_cli("call", "search_files", "--args-file", str(args))
        self.assertEqual((code, reply["total"]), (0, 1))
        args.write_bytes('{"query": "政治"}'.encode("utf-16"))
        code, reply = self.run_cli("call", "search_files", "--args-file", str(args))
        self.assertEqual(code, 0)

    def test_update_always_goes_through_the_window(self):
        with patch.object(cli, "ensure_running", lambda data, launch=None: False), patch.object(bridge, "start_updater") as start:
            code, reply = self.run_cli("update")
        self.assertEqual(code, cli.EXIT_ERROR)
        start.assert_not_called()

    def test_modules_speak_the_archive_language(self):
        self.index()
        code, reply = self.run_cli("modules")
        titles = {item["key"]: item["title"] for item in reply["modules"]}
        self.assertEqual(titles.get("kaoyan"), "考研冲刺")


class SearchTests(Archive):
    def test_time_words_short_names_and_partial_matches(self):
        self.write("背影教案.txt", "《背影》教学设计", days_ago=3)
        self.write("背影教案_2023.txt", "《背影》旧教案", days_ago=400)
        self.write("高等数学复习.txt", "第三章 导数")
        self.write("3月发票.txt", "2026年3月 增值税发票 办公用品")
        server = self.index()
        found = server.call("search_files", {"query": "最近7天 背影"})
        self.assertEqual([item["name"] for item in found["files"]], ["背影教案.txt"])
        self.assertIn("understood", found)
        self.assertEqual(server.call("search_files", {"query": "高数"})["files"][0]["name"], "高等数学复习.txt")
        self.assertEqual(server.call("search_files", {"query": "三月份的发票"})["files"][0]["name"], "3月发票.txt")
        partial = server.call("search_files", {"query": "背影 不存在的词"})
        self.assertTrue(partial["files"])
        self.assertIn("some of them", partial["note"])

    def test_older_versions_are_marked_and_can_be_left_out(self):
        self.write("复习范围.txt", "生理学 复习范围 第一章 第二章 第三章 细胞 血液 循环 呼吸", days_ago=5)
        self.write("复习范围（修正）.txt", "生理学 复习范围 第一章 第二章 第三章 细胞 血液 循环 呼吸 消化", days_ago=1)
        server = self.index()
        found = server.call("search_files", {"query": "复习范围"})
        self.assertEqual(found["files"][0]["name"], "复习范围（修正）.txt")
        self.assertIn("newer_version", found["files"][1])
        self.assertEqual(server.call("search_files", {"query": "复习范围", "latest_only": True})["total"], 1)

    def test_folder_and_type_filters(self):
        self.write("考研/政治/笔记.txt", "政治 笔记")
        self.write("期末/政治.txt", "政治 期末")
        server = self.index()
        found = server.call("search_files", {"query": "政治", "folder": "考研/政治"})
        self.assertEqual([item["name"] for item in found["files"]], ["笔记.txt"])
        with self.assertRaises(mcp_server.ToolError):
            server.call("search_files", {"query": "政治", "type": "nothing"})


class DateAndListTests(Archive):
    def setUp(self):
        super().setUp()
        study_timeline.TODAY = dt.date(2026, 12, 10)
        self.addCleanup(setattr, study_timeline, "TODAY", None)

    def test_dates_in_files_reach_the_assistant_and_go_on_a_route(self):
        self.write("某省公务员考试公告.txt", "某省2027年度考试录用公务员公告。笔试时间：2026年12月20日。资格复审：2027年1月5日。")
        self.write("面试通知.txt", "招商银行 二面时间：12月18日 14:30-15:10，请准时参加。")
        server = self.index(mcp_write=True, modules=["timeline", "checklist"])
        found = server.call("dates_in_files", {"days": 60})
        whats = {(entry["date"], entry["kind"]) for entry in found["dates"]}
        self.assertIn(("2026-12-20", "written"), whats)
        self.assertIn(("2026-12-18", "interview2"), whats)
        offer = next(entry for entry in found["dates"] if entry["kind"] == "written")
        placed = server.call("accept_date", {"offer_key": offer["offer_key"]})
        self.assertEqual(placed["date"], "2026-12-20")
        self.assertIn(placed["route_id"], [route["id"] for route in server.call("list_routes", {})["routes"]])
        self.assertNotIn(offer["offer_key"], [entry["offer_key"] for entry in server.call("dates_in_files", {"days": 60})["dates"]])

    def test_routes_and_checklists_can_be_made_and_undone(self):
        self.write("身份证.txt", "居民身份证 有效期限 2017.01.05-2026.12.25")
        server = self.index(mcp_write=True)
        route = server.call("create_route", {"name": "期末考试"})
        stop = server.call("add_route_station", {"route_id": route["route_id"], "name": "生理学", "date": "2027-01-05", "time": "09:00"})
        again = server.call("add_route_station", {"route_id": route["route_id"], "name": "生理学", "date": "2027-01-05"})
        self.assertTrue(again["already_there"])
        server.call("remove_route_station", {"station_id": stop["station_id"]})
        self.assertEqual(server.call("list_routes", {})["routes"][0]["stops"], [])
        made = server.call("create_checklist", {"title": "资格复审", "items": ["身份证", "学生证"]})
        file_id = self.id_of("身份证.txt")
        put = server.call("assign_to_checklist", {"list_id": made["list_id"], "item": "身份证", "file_id": file_id})
        self.assertTrue(any("runs out" in warning or "expired" in warning for warning in put.get("warnings", [])))
        server.call("remove_from_checklist", {"list_id": made["list_id"], "item": "身份证", "file_id": file_id})
        status = server.call("checklist_status", {})["lists"][0]
        self.assertFalse(status["items"][0]["ready"])

    def test_links_say_what_was_linked_and_can_be_undone(self):
        self.write("a.txt", "招行 笔试")
        self.write("b.txt", "招行 面试")
        server = self.index(mcp_write=True)
        ids = [self.id_of("a.txt"), self.id_of("b.txt")]
        linked = server.call("link_files", {"file_ids": ids})
        self.assertEqual(linked["hub"]["name"], "a.txt")
        server.call("unlink_files", {"file_ids": ids})
        self.assertEqual(server.call("list_linked_files", {"file_id": ids[0]})["files"], [])

    def test_compare_versions_shows_only_what_changed(self):
        self.write("论文v1.txt", "第一章 绪论\n准确率为 0.87\n第二章 方法")
        self.write("论文v2.txt", "第一章 绪论\n准确率为 0.89\n第二章 方法")
        server = self.index()
        found = server.call("compare_versions", {"older_id": self.id_of("论文v1.txt"), "newer_id": self.id_of("论文v2.txt")})
        self.assertEqual(len(found["changes"]), 1)
        self.assertIn("[-", found["changes"][0]["edited"])
        self.assertIn("{+", found["changes"][0]["edited"])


class TodayTests(Archive):
    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, study_kaoyan, "TODAY", None)
        self.write("错题本_马原.txt", "马原 错题 矛盾的同一性")

    def test_exam_day_brief_is_short_and_has_the_right_session(self):
        server = self.index(modules=["kaoyan"])
        study_kaoyan.TODAY = dt.date(2026, 12, 19)
        with patch.object(study_kaoyan, "now", lambda: dt.datetime(2026, 12, 19, 14, 30)):
            brief = server.call("today_brief", {})["kaoyan"]
        self.assertEqual(brief["phase"], "exam")
        self.assertEqual(brief["session"]["state"], "now")
        self.assertEqual(brief["session"]["minutes_left"], 150)
        self.assertIn("roo_says", brief)
        self.assertNotIn("shelves", brief)

    def test_sprint_brief_says_when_the_first_session_starts(self):
        server = self.index(modules=["kaoyan"])
        with patch.object(study_kaoyan, "now", lambda: dt.datetime(2026, 12, 12, 9, 0)):
            study_kaoyan.TODAY = dt.date(2026, 12, 12)
            brief = server.call("today_brief", {})
        self.assertEqual(brief["kaoyan"]["first_session"]["starts"], "12-19 08:30")
        self.assertTrue(all("how" in item for item in brief["kaoyan"]["todo"]))
        self.assertFalse(brief["kaoyan"]["exam_days_set_by_person"])

    def test_without_kaoyan_the_brief_still_has_dates_and_files(self):
        self.write("通知.txt", "期末材料提交截止：2026年12月15日前交教研组。")
        server = self.index(modules=["timeline", "checklist"])
        study_timeline.TODAY = dt.date(2026, 12, 10)
        self.addCleanup(setattr, study_timeline, "TODAY", None)
        brief = server.call("today_brief", {})
        self.assertNotIn("kaoyan", brief)
        self.assertEqual(brief["dates_in_files"][0]["date"], "2026-12-15")


class PackTests(Archive):
    def test_groups_people_expect(self):
        self.write("生理学复习范围.txt", "生理学 复习范围 第四章")
        self.write("期末考试安排.txt", "生理学 考试安排 1月5日")
        self.write("生理学错题.txt", "生理学 错题")
        self.write("肖四.txt", "生理学 肖四")  # Odd, but shows papers recognise 肖四.
        server = self.index()
        groups = server.call("subject_pack", {"subject": "生理学"})["groups"]
        self.assertEqual([item["name"] for item in groups["scope"]], ["生理学复习范围.txt"])
        self.assertEqual([item["name"] for item in groups["schedules"]], ["期末考试安排.txt"])
        self.assertEqual([item["name"] for item in groups["mistakes"]], ["生理学错题.txt"])
        self.assertEqual([item["name"] for item in groups["papers"]], ["肖四.txt"])


if __name__ == "__main__":
    unittest.main()
