"""Advisor rounds and writing snapshots (drafts.py), on small Word files made here."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from xml.sax.saxutils import escape
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import drafts
import i18n
from core import ArchiveCore
from mcp_server import Server

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
TYPES = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="xml" ContentType="application/xml"/></Types>')

COMMON = [
    "绪论部分介绍了城市社区养老服务的研究背景与现实意义，并梳理了国内外相关政策的演变过程。",
    "文献综述从需求评估、服务供给和满意度评价三个方面整理了近十年的主要研究成果。",
    "理论基础部分引入了福利多元主义理论，说明政府、市场、社会组织和家庭在养老服务中的分工。",
    "研究区域选在华东地区某市的六个街道，这些街道的老龄化程度和经济水平各不相同。",
    "数据分析使用描述统计、相关分析和多元回归三种方法，软件为统计分析工具第二十六版。",
    "结果显示，服务可及性与老人满意度之间存在显著的正相关关系，交通距离影响最大。",
    "讨论部分将结果与已有研究进行比较，并解释了部分街道满意度偏低的可能原因。",
    "政策建议包括优化服务站点布局、引入专业社工以及建立需求动态评估机制。",
    "研究不足在于样本只来自一个城市，结论的推广需要更多地区的数据支持。",
    "致谢部分感谢导师在选题和写作过程中的悉心指导，以及各街道工作人员的配合。",
]
A_OLD = "本文采用问卷调查法收集数据，共发放问卷200份。"
A_NEW = "本文采用问卷调查与深度访谈相结合的方法收集数据，共发放问卷300份，回收有效问卷276份。"
B = "研究对象为六十岁以上、在社区居住满一年的老年人，排除了长期住院的个案。"
C = "附录中列出了预调查阶段被删除的十二道题目及其删除理由，供审阅参考。"
D = "问卷信度检验的克朗巴哈系数为零点八七，效度检验采用验证性因子分析。"
E_KEEP = "访谈提纲经过两轮专家咨询后定稿"
E_DROP = "，这里的表述其实还比较啰嗦需要再改"
E = E_KEEP + E_DROP
H_V1 = "第三章的实验设计部分详细说明了对照组的选择依据和分组方法。"
H_V3 = "第三章的实验设计部分详细说明了对照组的选择依据、分组方法以及样本量的计算过程。"
X2 = "第二版新增：补充了社区养老服务站点的空间分布图和服务半径的测算方法。"
X3 = "第三版新增：加入了不同年龄段老人在服务使用频率上的差异分析结果。"
X4 = "最新版新增：结论部分重新组织为三个层次，分别对应个人、社区和政府。"


def run(text):
    return f'<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def plain(text):
    return f"<w:p>{run(text)}</w:p>"


def docx(path, body_xml, comments=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", TYPES)
        archive.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document {NS}><w:body>{body_xml}</w:body></w:document>')
        if comments:
            items = "".join(f'<w:comment w:id="{cid}" w:author="{escape(author)}" w:date="2026-12-05T10:00:00Z">'
                            f'<w:p><w:r><w:annotationRef/></w:r>{run(text)}</w:p></w:comment>' for cid, author, text in comments)
            archive.writestr("word/comments.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:comments {NS}>{items}</w:comments>')


def version_paras(which):
    paras = COMMON[:4] + [A_OLD if which != "newest" else A_NEW, B, D, E]
    if which != "newest":
        paras.append(C)
    if which in ("v1", "v2"):
        paras.append(H_V1)
    elif which == "v3":
        paras.append(H_V3)
    if which in ("v2", "v3", "newest"):
        paras.append(X2)
    if which in ("v3", "newest"):
        paras.append(X3)
    if which == "newest":
        paras.append(X4)
    return paras + COMMON[4:]


def revision_body():
    """v2 with the advisor's comments and tracked changes."""
    parts = []
    for text in version_paras("v2"):
        if text == A_OLD:  # A comment with a range and a reference.
            parts.append(f'<w:p><w:commentRangeStart w:id="0"/>{run(text)}<w:commentRangeEnd w:id="0"/>'
                         f'<w:r><w:commentReference w:id="0"/></w:r></w:p>')
        elif text == B:  # Only a reference.
            parts.append(f'<w:p>{run(text)}<w:r><w:commentReference w:id="1"/></w:r></w:p>')
        elif text == C:  # The range opens between paragraphs.
            parts.append(f'<w:commentRangeStart w:id="2"/><w:p>{run(text)}<w:commentRangeEnd w:id="2"/>'
                         f'<w:r><w:commentReference w:id="2"/></w:r></w:p>')
        elif text == D:
            parts.append(f'<w:p>{run(text)}<w:ins w:id="10" w:author="王老师" w:date="2026-12-05T10:00:00Z">'
                         f'{run("（补充样本来源说明）")}</w:ins></w:p>')
        elif text == E:
            parts.append(f'<w:p>{run(E_KEEP)}<w:del w:id="11" w:author="王老师" w:date="2026-12-05T10:00:00Z">'
                         f'<w:r><w:delText>{escape(E_DROP)}</w:delText></w:r></w:del></w:p>')
        else:
            parts.append(plain(text))
    return "".join(parts)


COMMENTS = [("0", "王老师", "方法部分太单薄，建议补充访谈。"),
            ("1", "王老师", "研究对象的界定很清楚。"),
            ("2", "王老师", "附录这段可以删掉。")]


class Library(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        home = patch("pathlib.Path.home", return_value=self.root / "realhome")
        home.start()
        self.addCleanup(home.stop)
        self.addCleanup(i18n.set_language, i18n.language())
        source = self.root / "home"
        desk = source / "Desktop" / "论文"
        wechat = source / "WeChat Files" / "wxid_demo" / "FileStorage" / "File" / "2026-12"
        now = time.time()
        self.days = {"v1": now - 60 * 86400, "v2": now - 40 * 86400, "v3": now - 25 * 86400, "newest": now - 10 * 86400}
        self.paths = {}
        names = {"v1": "毕业论文_v1.docx", "v2": "毕业论文_v2.docx", "v3": "毕业论文_v3.docx", "newest": "毕业论文_最新.docx"}
        for key, name in names.items():
            path = desk / name
            docx(path, "".join(plain(text) for text in version_paras(key)))
            os.utime(path, (self.days[key], self.days[key]))
            self.paths[key] = path
        self.revision = wechat / "毕业论文_导师改2.docx"
        docx(self.revision, revision_body(), COMMENTS)
        os.utime(self.revision, (now - 3600, now - 3600))
        (desk / "随笔.md").write_text("今天天气很好，随便写几句。", encoding="utf-8")
        (desk / "开题报告.md").write_text("# 开题报告\n\n研究问题：社区养老服务的可及性。", encoding="utf-8")
        self.source = source
        self.data = self.root / "data"
        self.core = ArchiveCore(self.data)
        self.core.add_source(source)
        self.core.scan_all()
        self.settings({"mcp": True})
        self.server = Server(self.data)
        self.ids = {key: self.id_of(path) for key, path in self.paths.items()}
        self.ids["revision"] = self.id_of(self.revision)

    def settings(self, values):
        (self.data / "ui-state.json").write_text(json.dumps(values), encoding="utf-8")

    def id_of(self, path):
        with self.core._connect() as db:
            return db.execute("SELECT id FROM files WHERE path=?", (str(path),)).fetchone()["id"]

    def call(self, name, **arguments):
        return drafts.call(self.server, name, arguments)


class AdvisorRoundTests(Library):
    def test_the_family_holds_all_five(self):
        family = drafts._family_of(self.core, self.ids["revision"])
        self.assertIsNotNone(family)
        self.assertEqual(set(family.ids), set(self.ids.values()))

    def test_reads_comments_anchors_and_tracked_changes(self):
        doc = drafts.read_docx(self.revision)
        anchored = {comment["text"]: doc["paragraphs"][comment["para"]]["original"] for comment in doc["comments"]}
        self.assertEqual(anchored["方法部分太单薄，建议补充访谈。"], A_OLD)
        self.assertEqual(anchored["研究对象的界定很清楚。"], B)
        self.assertEqual(anchored["附录这段可以删掉。"], C)
        kinds = {(change["kind"], change["author"], change["text"]) for change in doc["revisions"]}
        self.assertEqual(kinds, {("ins", "王老师", "（补充样本来源说明）"), ("del", "王老师", E_DROP)})
        para_e = next(para for para in doc["paragraphs"] if para["original"] == E)
        self.assertEqual(para_e["current"], E_KEEP)

    def test_finds_the_older_base_and_what_was_already_changed(self):
        reply = self.call("advisor_round")  # file_id 0: the newest received .docx with versions.
        self.assertEqual(reply["revision"]["id"], self.ids["revision"])
        self.assertEqual(reply["revision"]["received_in"], "WeChat")
        self.assertEqual(reply["based_on"]["id"], self.ids["v2"])
        self.assertEqual(reply["newest"]["id"], self.ids["newest"])
        self.assertIn("older version", reply["note"])
        by_text = {comment["text"]: comment for comment in reply["comments"]}
        self.assertEqual({comment["author"] for comment in reply["comments"]}, {"王老师"})
        rewritten = by_text["方法部分太单薄，建议补充访谈。"]
        self.assertEqual(rewritten["anchor"], A_OLD)
        self.assertTrue(rewritten["already_changed"])
        self.assertEqual(rewritten["newest_paragraph"], A_NEW)
        kept = by_text["研究对象的界定很清楚。"]
        self.assertFalse(kept["already_changed"])
        self.assertEqual(kept["newest_paragraph"], B)
        gone = by_text["附录这段可以删掉。"]
        self.assertTrue(gone["already_changed"])
        self.assertIsNone(gone["newest_paragraph"])
        self.assertEqual(reply["summary"], {"comments": 3, "revisions": 2, "already_changed": 2})
        inserted = next(change for change in reply["revisions"] if change["kind"] == "ins")
        self.assertEqual(inserted["anchor"], D)
        self.assertFalse(inserted["already_changed"])
        json.dumps(reply, ensure_ascii=False)

    def test_explicit_file_id_and_bad_ones(self):
        reply = self.call("advisor_round", file_id=self.ids["revision"])
        self.assertEqual(reply["based_on"]["id"], self.ids["v2"])
        with self.assertRaises(LookupError):
            self.call("advisor_round", file_id=999999)
        with self.assertRaises(ValueError):
            self.call("advisor_round", file_id=self.id_of(self.source / "Desktop" / "论文" / "开题报告.md"))

    def test_hidden_folders_are_not_named(self):
        self.settings({"mcp": True, "mcp_hidden_sources": [str(self.source)]})
        with self.assertRaises(LookupError):
            self.call("advisor_round")


class ParagraphHistoryTests(Library):
    def test_follows_one_paragraph_through_the_versions(self):
        reply = self.call("paragraph_history", query="对照组 选择依据", family="毕业论文")
        self.assertEqual(reply["family"], "毕业论文")
        statuses = {entry["id"]: entry["status"] for entry in reply["versions"]}
        self.assertEqual(statuses[self.ids["v1"]], "present")
        self.assertEqual(statuses[self.ids["v2"]], "present")
        self.assertEqual(statuses[self.ids["v3"]], "changed")
        self.assertEqual(statuses[self.ids["newest"]], "missing")
        self.assertEqual([entry["id"] for entry in reply["versions"]][:4],
                         [self.ids["v1"], self.ids["v2"], self.ids["v3"], self.ids["newest"]])
        self.assertEqual(reply["first_seen"], self.ids["v1"])
        v3 = next(entry for entry in reply["versions"] if entry["id"] == self.ids["v3"])
        self.assertEqual(v3["text"], H_V3)

    def test_found_without_naming_the_family(self):
        reply = self.call("paragraph_history", query="对照组的选择依据")
        self.assertEqual(reply["family"], "毕业论文")

    def test_nothing_matches(self):
        with self.assertRaises(LookupError):
            self.call("paragraph_history", query="量子纠缠 超导")
        with self.assertRaises(ValueError):
            self.call("paragraph_history", query="  ")


class SnapshotTests(Library):
    def rewrite(self, key, extra, when):
        path = self.paths[key]
        docx(path, "".join(plain(text) for text in version_paras(key) + [extra]))
        os.utime(path, (when, when))
        self.core.scan_all()

    def snaps(self, file_id=None):
        with self.core._connect() as db:
            rows = [dict(row) for row in db.execute("SELECT * FROM drafts_snapshots ORDER BY taken_at, id")]
        return [row for row in rows if file_id is None or row["file_id"] == file_id]

    def test_which_files_are_drafts(self):
        rows = {path.name: row for path, row in ((Path(row["path"]), dict(row)) for row in self.core.search(limit=100))}
        self.assertFalse(drafts.should_snapshot(rows["随笔.md"]))
        self.assertTrue(drafts.should_snapshot(rows["随笔.md"], in_family=True))
        self.assertTrue(drafts.should_snapshot(rows["开题报告.md"]))
        self.assertTrue(drafts.should_snapshot(rows["毕业论文_v1.docx"]))
        self.assertFalse(drafts.should_snapshot(rows["毕业论文_导师改2.docx"], in_family=True))  # Received, not written.
        self.assertFalse(drafts.should_snapshot({"name": "~$业论文.docx", "ext": ".docx", "path": "/x/~$业论文.docx"}))

    def test_taken_on_change_skipped_when_same_rate_limited_and_pruned(self):
        t0 = time.time()
        self.assertEqual(drafts.take_snapshots(self.core, self.data, now=t0), 5)  # Four drafts and 开题报告.md.
        self.assertFalse(self.snaps(self.ids["revision"]))
        first = self.snaps(self.ids["newest"])[0]
        stored = self.data / first["stored"]
        self.assertTrue(stored.is_file())
        self.assertEqual(stored.read_bytes(), self.paths["newest"].read_bytes())
        self.assertTrue(str(stored).startswith(str(self.data / "snapshots")))
        self.assertGreater(first["chars"], 300)
        self.assertEqual(drafts.take_snapshots(self.core, self.data, now=t0 + 1), 0)  # Nothing changed.

        self.rewrite("newest", "第一次修改：补充了一段。", t0 + 30)
        newest = [{"id": self.ids["newest"]}]
        self.assertEqual(drafts.take_snapshots(self.core, self.data, rows=newest, now=t0 + 60), 0)  # Within ten minutes.
        self.assertEqual(drafts.take_snapshots(self.core, self.data, rows=[], now=t0 + 700), 1)  # Picked up later.

        before = self.paths["newest"].read_bytes()
        os.utime(self.paths["newest"], (t0 + 800, t0 + 800))  # Saved again, same bytes.
        self.core.scan_all()
        self.assertEqual(drafts.take_snapshots(self.core, self.data, rows=newest, now=t0 + 1500), 0)
        self.assertEqual(self.paths["newest"].read_bytes(), before)

        for number, when in enumerate((t0 + 2400, t0 + 3200, t0 + 4000), 2):
            self.rewrite("newest", f"第{number}次修改：又写了一段内容。", when - 10)
            self.assertEqual(drafts.take_snapshots(self.core, self.data, rows=newest, now=when), 1)
        mine = self.snaps(self.ids["newest"])
        self.assertEqual(len(mine), 5)
        removed = drafts.prune(self.core, self.data, budget=1)
        self.assertEqual(removed, 3)
        left = self.snaps(self.ids["newest"])
        self.assertEqual([row["id"] for row in left], [mine[0]["id"], mine[-1]["id"]])
        for row in mine[1:-1]:
            self.assertFalse((self.data / row["stored"]).exists())
        for key in ("v1", "v2", "v3"):
            self.assertEqual(len(self.snaps(self.ids[key])), 1)  # A file's only snapshot is its first and latest.

    def test_budget_applies_inside_take_snapshots(self):
        t0 = time.time()
        drafts.take_snapshots(self.core, self.data, now=t0)
        self.rewrite("newest", "改了一段。", t0 + 10)
        drafts.take_snapshots(self.core, self.data, now=t0 + 700)
        self.rewrite("newest", "又改了一段。", t0 + 710)
        drafts.take_snapshots(self.core, self.data, now=t0 + 1400, budget=1)
        self.assertEqual(len(self.snaps(self.ids["newest"])), 2)

    def test_timeline_and_export(self):
        self.settings({"mcp": True, "language": "zh"})
        t0 = time.time()
        drafts.take_snapshots(self.core, self.data, now=t0)
        self.rewrite("newest", "新写的一整段内容，用来看字数增长。" * 3, t0 + 100)
        drafts.take_snapshots(self.core, self.data, now=t0 + 700)
        reply = self.call("writing_timeline", query="毕业论文")
        self.assertEqual(reply["document"], "毕业论文")
        kinds = [entry["kind"] for entry in reply["entries"]]
        self.assertIn("snapshot", kinds)  # The old state of 最新, saved over since.
        times = [entry["time"] for entry in reply["entries"]]
        self.assertEqual(times, sorted(times))
        received = next(entry for entry in reply["entries"] if entry["file_id"] == self.ids["revision"])
        self.assertTrue(received["received"])
        newest = next(entry for entry in reply["entries"] if entry["kind"] == "version" and entry["file_id"] == self.ids["newest"])
        self.assertIn("snapshot_id", newest)
        old = next(entry for entry in reply["entries"] if entry["kind"] == "snapshot")
        self.assertGreater(newest["chars"], old["chars"])
        self.assertIn("写作过程记录：毕业论文", reply["export"])
        self.assertIn("字", reply["export"])
        self.assertIn("SHA-256", reply["export"])
        self.assertEqual(self.call("writing_timeline", file_id=self.ids["v1"])["document"], "毕业论文")

    def test_restore_never_overwrites_and_needs_write(self):
        t0 = time.time()
        drafts.take_snapshots(self.core, self.data, now=t0)
        snap = self.snaps(self.ids["newest"])[0]
        with self.assertRaises(PermissionError):
            self.call("restore_snapshot", snapshot_id=snap["id"])
        self.settings({"mcp": True, "mcp_write": True, "language": "zh"})
        original = self.paths["newest"].read_bytes()
        stamp = dt.datetime.fromtimestamp(snap["src_mtime"]).strftime("%Y-%m-%d %H.%M")
        squatter = self.paths["newest"].parent / f"毕业论文_最新（快照 {stamp}）.docx"
        squatter.write_bytes(b"someone else's file")
        first = self.call("restore_snapshot", snapshot_id=snap["id"])
        second = self.call("restore_snapshot", snapshot_id=snap["id"])
        self.assertEqual(squatter.read_bytes(), b"someone else's file")
        self.assertEqual(Path(first["path"]).name, f"毕业论文_最新（快照 {stamp}）(2).docx")
        self.assertNotEqual(first["path"], second["path"])
        for reply in (first, second):
            self.assertEqual(Path(reply["path"]).parent, self.paths["newest"].parent)
            self.assertEqual(Path(reply["path"]).read_bytes(), original)
        self.assertEqual(self.paths["newest"].read_bytes(), original)
        with self.assertRaises(LookupError):
            self.call("restore_snapshot", snapshot_id=99999)


class AnnouncementTests(Library):
    def test_told_once(self):
        lines = drafts.draft_lines(self.core, self.data, "zh")
        day = dt.datetime.fromtimestamp(self.days["v2"])
        self.assertEqual(lines, [f"王老师发回改稿：基于 {day.month} 月 {day.day} 日版，3 条批注，2 处修订，2 条你已经改过"])
        self.assertEqual(drafts.draft_lines(self.core, self.data, "zh"), [])

    def test_generic_author_and_english(self):
        docx(self.revision, revision_body(), [(cid, "Administrator", text) for cid, _, text in COMMENTS])
        self.core.scan_all()
        with self.core._connect() as db:
            db.execute("UPDATE files SET mtime=? WHERE id=?", (time.time() - 60, self.ids["revision"]))
        drafts.ensure_schema(self.core)
        # 王老师 is still the author of the tracked changes, so make those generic too by checking the comment-only case.
        analysis = drafts.analyse(self.core, self.core.get_file(self.ids["revision"]))
        self.assertEqual(drafts._author_of({"comments": analysis["comments"], "revisions": []}), "")
        line = drafts.draft_lines(self.core, self.data, "en")[0]
        self.assertTrue(line.startswith("王老师 sent back edits: based on your "), line)
        self.assertIn("3 comments", line)

    def test_generic_authors_say_advisor(self):
        docx(self.revision, revision_body().replace("王老师", "Administrator"),
             [(cid, "Microsoft Office User", text) for cid, _, text in COMMENTS])
        os.utime(self.revision, (time.time() - 60, time.time() - 60))
        self.core.scan_all()
        line = drafts.draft_lines(self.core, self.data, "zh")[0]
        self.assertTrue(line.startswith("导师发回改稿：基于 "), line)


if __name__ == "__main__":
    unittest.main()
