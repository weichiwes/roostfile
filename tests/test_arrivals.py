"""New files that arrive, and version truth: what Roostfile says when a file lands, and which version is which."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import arrivals
import study_versions
import words_arrivals
from core import ArchiveCore
from mcp_server import Server

DAY = 86400
NOW = time.time()


def write_docx(path, paragraphs):
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f"<w:body>{body}</w:body></w:document>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                        '<Default Extension="xml" ContentType="application/xml"/>'
                        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        bundle.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        bundle.writestr("word/document.xml", document)


QUOTE_V3 = ["报价单", "客户：某某中学信息中心", "第1项 投影仪 3台 单价 4000 元", "第2项 幕布 3块 单价 600 元",
            "第3项 安装调试 1次 800 元", "合计 14600 元", "报价有效期 30 天，含税含运费"]
QUOTE_V4 = [line.replace("单价 4000", "单价 3800").replace("14600", "14000") for line in QUOTE_V3]
QUOTE_V5 = QUOTE_V4[:5] + ["第4项 售后服务 1年 1200 元"] + [QUOTE_V4[5].replace("14000", "15200"), QUOTE_V4[6]]
QUOTE_CLIENT = [line.replace("单价 600", "单价 550") for line in QUOTE_V3] + ["客户备注：幕布请换成电动款，安装请安排在放学以后"]

CHAPTERS = ["质点运动学与相对运动", "牛顿运动定律及其应用", "动量守恒与角动量守恒", "刚体的定轴转动",
            "静电场与高斯定理", "电势与电势能的计算", "稳恒磁场与安培环路定理", "电磁感应与麦克斯韦方程", "电磁感应定律的应用"]
REVIEW_OLD = ["大学物理期末复习安排", *(f"第{n}章 {topic}，重点看课后习题" for n, topic in enumerate(CHAPTERS, 1))]
REVIEW_NEW = REVIEW_OLD[:9]  # 第9章 dropped.


class Arrivals(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        home = self.root / "home"
        self.home = home
        self.wechat = home / "WeChat Files" / "wxid_x" / "FileStorage" / "File" / "2026-12"
        self.docs = home / "文档"
        self.downloads = home / "Downloads"
        for place in (self.wechat, self.docs, self.downloads):
            place.mkdir(parents=True)
        self.future = dt.date.today() + dt.timedelta(days=7)
        self.past = dt.date.today() - dt.timedelta(days=5)
        # (path, writer, days ago saved, days ago first seen)
        self.plan = {}
        self.put(self.docs / "报价单_v3.docx", lambda p: write_docx(p, QUOTE_V3), 30, 30)
        self.put(self.docs / "报价单_v4.docx", lambda p: write_docx(p, QUOTE_V4), 12, 12)
        self.put(self.wechat / "报价单_v4.docx", lambda p: p.write_bytes((self.docs / "报价单_v4.docx").read_bytes()), 11, 11)
        self.put(self.docs / "报价单_v5.docx", lambda p: write_docx(p, QUOTE_V5), 0.05, 0.05)
        self.put(self.downloads / "大物期末复习安排.txt", lambda p: p.write_text("\n".join(REVIEW_OLD), encoding="utf-8"), 20, 20)
        self.put(self.wechat / "大物期末复习安排(更正).txt", lambda p: p.write_text("\n".join(REVIEW_NEW), encoding="utf-8"), 0.1, 0.1)
        notice = (f"听课记录通知\n{self.future.month}月{self.future.day}日前交听课记录\n"
                  f"{self.past.year}年{self.past.month}月{self.past.day}日前交教案\n各位老师按时提交")
        self.put(self.wechat / "听课记录通知.txt", lambda p: p.write_text(notice, encoding="utf-8"), 0.2, 0.2)
        paper = "肖秀荣考研政治终极预测4套卷 2027版\n第一套 分析题 第34题\n第二套 分析题 第35题"
        self.put(self.downloads / "肖四_2027版.txt", lambda p: p.write_text(paper, encoding="utf-8"), 15, 15)
        self.put(self.wechat / "肖四_2027版(1).txt", lambda p: p.write_text(paper, encoding="utf-8"), 9, 9)
        self.put(self.wechat / "肖四_2027版(2).txt", lambda p: p.write_text(paper, encoding="utf-8"), 0.3, 0.3)
        self.put(self.downloads / "随手记.txt", lambda p: p.write_text("今天的天气不错，记得买牛奶和面包", encoding="utf-8"), 0.4, 0.4)
        self.data = self.root / "data"
        self.core = ArchiveCore(self.data)
        self.core.add_source(home)
        self.core.scan_all()
        self.settle()
        (self.data / "ui-state.json").write_text(json.dumps({"mcp": True}), encoding="utf-8")
        self.server = Server(self.data)

    def put(self, path, writer, saved_days, seen_days):
        writer(path)
        os.utime(path, (NOW - saved_days * DAY, NOW - saved_days * DAY))
        self.plan[str(path)] = seen_days

    def settle(self):
        """Pretend the folder was added a month ago and each file was first seen when the plan says, with hashes filled in."""
        with self.core._write_lock, self.core._connect() as db:
            db.execute("UPDATE sources SET added_at=?", (NOW - 40 * DAY,))
            for path, seen in self.plan.items():
                digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
                db.execute("UPDATE files SET indexed_at=?, content_hash=? WHERE path=?", (NOW - seen * DAY, digest, path))

    def id_of(self, path):
        with self.core._connect() as db:
            return db.execute("SELECT id FROM files WHERE path=?", (str(path),)).fetchone()["id"]

    def entry(self, reply, path):
        file_id = self.id_of(path)
        return next(entry for entry in reply["files"] if entry["id"] == file_id)

    @staticmethod
    def note(entry, kind):
        return next((note for note in entry["notes"] if note["kind"] == kind), None)

    # ------------------------------------------------------------ new_files

    def test_new_files_lists_recent_arrivals_with_notes(self):
        reply = arrivals.call(self.server, "new_files", {"days": 3})
        names = [entry["name"] for entry in reply["files"]]
        self.assertEqual(names[0], "报价单_v5.docx")  # Newest first.
        self.assertNotIn("报价单_v4.docx", names)
        self.assertNotIn("肖四_2027版.txt", names)
        json.dumps(reply, ensure_ascii=False)

        quote = self.entry(reply, self.docs / "报价单_v5.docx")
        version = self.note(quote, "new_version")
        self.assertEqual(version["replaces"]["id"], self.id_of(self.docs / "报价单_v4.docx"))
        self.assertEqual(version["changes"]["paragraphs_added"], 2)
        self.assertEqual(version["changes"]["paragraphs_removed"], 1)
        self.assertGreater(version["changes"]["chars"], 0)
        self.assertIn("adds 第4项", version["changes"]["summary"])
        self.assertTrue(any("第4项" in line for line in version["changes"]["lines"]))
        self.assertLessEqual(len(version["changes"]["lines"]), 3)
        self.assertNotIn("_parts", version["changes"])
        self.assertTrue(quote["notable"])

        review = self.entry(reply, self.wechat / "大物期末复习安排(更正).txt")
        version = self.note(review, "new_version")
        self.assertEqual(version["replaces"]["name"], "大物期末复习安排.txt")
        self.assertEqual(version["changes"]["summary"], "removed 第9章")
        self.assertEqual(version["changes"]["paragraphs_removed"], 1)
        self.assertEqual(self.note(review, "came_from")["where"], "WeChat")
        self.assertTrue(review["notable"])

        notice = self.entry(reply, self.wechat / "听课记录通知.txt")
        dates = self.note(notice, "dates")["dates"]
        self.assertEqual([item["date"] for item in dates], [self.future.isoformat()])
        self.assertEqual(dates[0]["what"], "交听课记录")
        self.assertIn("听课记录", dates[0]["sentence"])
        self.assertTrue(notice["notable"])

        repeat = self.entry(reply, self.wechat / "肖四_2027版(2).txt")
        same = self.note(repeat, "same_as")
        self.assertEqual({copy["name"] for copy in same["copies"]}, {"肖四_2027版.txt", "肖四_2027版(1).txt"})
        self.assertEqual({copy["where"] for copy in same["copies"]}, {"Downloads", "WeChat"})
        self.assertIsNone(self.note(repeat, "new_version"))
        self.assertFalse(repeat["notable"])

        plain = self.entry(reply, self.downloads / "随手记.txt")
        self.assertFalse(plain["notable"])
        self.assertEqual([note["kind"] for note in plain["notes"]], ["came_from"])
        self.assertEqual(reply["notable"], 3)

    def test_first_scan_counts_saved_time_not_first_seen(self):
        with self.core._write_lock, self.core._connect() as db:
            db.execute("UPDATE sources SET added_at=?", (NOW - 0.5 * DAY,))
            db.execute("UPDATE files SET indexed_at=?", (NOW - 0.5 * DAY + 60,))
        names = {entry["name"] for entry in arrivals.new_files(self.server, days=3)["files"]}
        self.assertIn("报价单_v5.docx", names)
        self.assertNotIn("报价单_v3.docx", names)  # Saved a month ago, only found by the first scan.

    def test_a_copied_old_file_counts_when_it_arrived(self):
        old = self.downloads / "旧合同扫描.txt"
        old.write_text("某某合同 甲方 乙方 签字页", encoding="utf-8")
        os.utime(old, (NOW - 400 * DAY, NOW - 400 * DAY))
        self.core.scan_all()
        names = {entry["name"] for entry in arrivals.new_files(self.server, days=1)["files"]}
        self.assertIn("旧合同扫描.txt", names)

    # ------------------------------------------------------------ announcements

    def test_announcements_say_each_file_once(self):
        study_versions._cache.clear()  # Families not built yet: the quick name lookup has to find the versions.
        first = arrivals.announcements(self.core, self.data, "zh")
        self.assertEqual(len(first), 3)
        texts = [line["text"] for line in first]
        self.assertIn("微信收到《大物期末复习安排》新版：第9章删了", texts)
        self.assertIn("《报价单》有新版：多了第4项", texts)
        self.assertTrue(any(text.startswith("《听课记录通知》里有日期：") and "交听课记录" in text for text in texts))
        second = arrivals.announcements(self.core, self.data, "zh")
        self.assertEqual([line["text"] for line in second], ["《肖四_2027版(2)》第 3 次微信转来，和你已有的一模一样"])
        self.assertEqual(arrivals.announcements(self.core, self.data, "zh"), [])
        with self.core._connect() as db:
            states = dict(db.execute("SELECT state, COUNT(*) FROM arrivals_seen GROUP BY state").fetchall())
        self.assertEqual(states, {"announced": 4, "quiet": 1})

    def test_announcements_in_english_after_families_are_built(self):
        arrivals.new_files(self.server)
        lines = arrivals.announcements(self.server, lang="en")
        self.assertIn('New version of "大物期末复习安排" from WeChat: removed 第9章', [line["text"] for line in lines])
        self.assertEqual({line["kind"] for line in lines}, {"new_version", "dates"})

    def test_a_file_arriving_later_is_announced_later(self):
        arrivals.announcements(self.core, self.data, "zh")
        arrivals.announcements(self.core, self.data, "zh")
        later = self.wechat / "教研会通知.txt"
        day = dt.date.today() + dt.timedelta(days=3)
        later.write_text(f"教研会通知\n{day.month}月{day.day}日前交期末试卷，请准时提交", encoding="utf-8")
        self.core.scan_all()
        lines = arrivals.announcements(self.core, self.data, "zh")
        self.assertEqual(len(lines), 1)
        self.assertIn("教研会通知", lines[0]["text"])

    def test_announcements_are_fast(self):
        arrivals.announcements(self.core, self.data, "zh")
        started = time.perf_counter()
        arrivals.announcements(self.core, self.data, "zh")
        self.assertLess(time.perf_counter() - started, 0.5)

    # ------------------------------------------------------------ version truth

    def test_version_facts(self):
        ids = {name: self.id_of(self.docs / name) for name in ("报价单_v3.docx", "报价单_v4.docx", "报价单_v5.docx")}
        chat_copy = self.id_of(self.wechat / "报价单_v4.docx")
        with self.core._connect() as db:
            rows = [dict(row) for row in db.execute(
                f"SELECT id,path,name,content_hash,mtime,version_key FROM files WHERE id IN ({','.join('?' * 4)})", [*ids.values(), chat_copy])]
        facts = arrivals.version_facts(self.core, rows, server=self.server)
        v3, v4, v5 = (facts[ids[name]] for name in ("报价单_v3.docx", "报价单_v4.docx", "报价单_v5.docx"))
        self.assertTrue(v5["latest"])
        self.assertEqual(v5["older_versions"], 2)
        self.assertEqual(v5["sent_version"]["id"], ids["报价单_v4.docx"])
        self.assertEqual(v5["sent_version"]["via"], "WeChat")
        self.assertFalse(v5["sent_version"]["is_latest"])
        self.assertNotIn("shared_in_chat", v5)
        self.assertFalse(v4["latest"])
        self.assertEqual(v4["newer"]["id"], ids["报价单_v5.docx"])
        self.assertEqual(v4["older_versions"], 1)
        self.assertEqual(v4["shared_in_chat"], {"via": "WeChat", "at": dt.date.fromtimestamp(NOW - 11 * DAY).isoformat()})
        self.assertEqual(v3["older_versions"], 0)
        self.assertNotIn("shared_in_chat", v3)
        self.assertNotIn("shared_in_chat", facts[chat_copy])  # The chat copy itself is not "shared": it is the chat copy.

    def test_version_facts_for_a_file_outside_any_family(self):
        picture = self.docs / "报价截图.png"
        picture.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4)
        (self.wechat / "报价截图.png").write_bytes(picture.read_bytes())
        self.core.scan_all()
        with self.core._connect() as db:
            rows = [dict(row) for row in db.execute("SELECT id,path,name,content_hash,mtime,version_key FROM files WHERE name='报价截图.png'")]
        facts = arrivals.version_facts(self.core, rows)
        mine = next(row["id"] for row in rows if "WeChat" not in row["path"])
        self.assertEqual(facts[mine]["shared_in_chat"]["via"], "WeChat")
        self.assertEqual(len(facts), 1)

    def test_parallel_tagged_versions_are_not_older(self):
        for company, days in (("字节", 5), ("腾讯", 2)):
            path = self.docs / f"简历-{company}.docx"
            write_docx(path, ["个人简历", "教育背景：某大学 计算机科学与技术", f"求职意向：{company} 后端开发", "实习经历：某科技公司 后端开发实习生"])
            os.utime(path, (NOW - days * DAY, NOW - days * DAY))
        self.core.scan_all()
        with self.core._connect() as db:
            rows = [dict(row) for row in db.execute("SELECT id,path,name,content_hash,mtime,version_key FROM files WHERE name LIKE '简历%'")]
        facts = arrivals.version_facts(self.core, rows)
        for row in rows:
            self.assertTrue(facts.get(row["id"], {"latest": True})["latest"], row["name"])

    # ------------------------------------------------------------ based_on

    def test_based_on_finds_the_version_a_revision_was_edited_from(self):
        revision = self.wechat / "报价单_v3-客户改.docx"
        write_docx(revision, QUOTE_CLIENT)
        self.core.scan_all()
        reply = arrivals.call(self.server, "based_on", {"file_id": self.id_of(revision)})
        self.assertEqual(reply["based_on"]["id"], self.id_of(self.docs / "报价单_v3.docx"))
        self.assertGreater(reply["based_on"]["similarity"], .5)
        self.assertEqual(reply["newest"]["id"], self.id_of(self.docs / "报价单_v5.docx"))
        self.assertIn("报价单_v5.docx", reply["note"])
        self.assertEqual(reply["changes_vs_base"]["paragraphs_added"], 2)
        self.assertTrue(any("{+55+}" in line for line in reply["changes_vs_base"]["lines"]))
        json.dumps(reply, ensure_ascii=False)

    def test_based_on_the_newest_has_no_note(self):
        reply = arrivals.based_on(self.server, self.id_of(self.docs / "报价单_v5.docx"))
        self.assertEqual(reply["based_on"]["id"], self.id_of(self.docs / "报价单_v4.docx"))
        self.assertNotIn("note", reply)

    def test_based_on_errors(self):
        with self.assertRaises(LookupError):
            arrivals.based_on(self.server, self.id_of(self.downloads / "随手记.txt"))
        with self.assertRaises(LookupError):
            arrivals.based_on(self.server, 99999)
        with self.assertRaises(ValueError):
            arrivals.based_on(self.server, "x")

    # ------------------------------------------------------------ hidden folders and tools

    def test_hidden_folders_are_never_named(self):
        state = {"mcp": True, "mcp_hidden_sources": [str(self.core.sources()[0]["path"])]}
        (self.data / "ui-state.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual(arrivals.new_files(self.server)["files"], [])

    def test_tools_are_described_and_read_only(self):
        self.assertEqual(set(arrivals.HANDLERS), {"new_files", "based_on"})
        for tool in arrivals.TOOLS:
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertGreater(len(tool["description"]), 80)
        with self.assertRaises(ValueError):
            arrivals.call(self.server, "new_files", [])


class Wording(unittest.TestCase):
    def test_chinese_wording_keeps_placeholders(self):
        import re
        for english, chinese in words_arrivals.WORDS.items():
            self.assertEqual(set(re.findall(r"{(\w+)}", english)), set(re.findall(r"{(\w+)}", chinese)), english)
            self.assertIsNone(re.search(r"[一-鿿][A-Za-z0-9]|[A-Za-z0-9][一-鿿]", chinese), chinese)

    def test_changes_summaries(self):
        self.assertEqual(arrivals.changes("第1章 力学\n第2章 热学", "第1章 力学\n第2章 热学\n第3套 答案")["summary"], "adds 第3套")
        self.assertEqual(arrivals.changes("同一段文字内容", "同一段文字内容")["summary"], "the text is the same")
        self.assertEqual(arrivals.changes("", "abc")["summary"], "no readable text to compare")
        self.assertIn("changed", arrivals.changes("合计金额 14000 元整，含税", "合计金额 15200 元整，含税")["summary"])


if __name__ == "__main__":
    unittest.main()
