"""Version trees: finding families across folders, editions, parents, diffs, marks and the CSV timeline."""
import csv
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import study_versions as sv
from core import ArchiveCore

DAY = 86400


def row(file_id, name, folder="", size=None, mtime=None, path=None):
    return {"id": file_id, "name": name, "relative_path": f"{folder}/{name}" if folder else name,
            "path": path or f"/nowhere/{file_id}/{name}", "ext": os.path.splitext(name)[1], "size": size or 1000 + file_id,
            "mtime": mtime if mtime is not None else 1_700_000_000 + file_id * DAY, "content_hash": "", "last_used": 0}


class NameTests(unittest.TestCase):
    def test_version_tails_come_off(self):
        cases = {
            "论文终稿.docx": "论文", "论文终稿-最新.docx": "论文", "论文-终稿-导师改2.docx": "论文",
            "论文初稿.docx": "论文", "论文定稿(1).docx": "论文", "毕业论文_v3_老师批改.docx": "毕业论文",
            "简历终版(2).pdf": "简历", "简历终版.pdf": "简历", "合同 - 副本.docx": "合同",
            "肖四_2026版.pdf": "肖四", "肖四(1).pdf": "肖四", "查重报告_第3版.pdf": "查重报告",
            "Thesis final - advisor edits.docx": "Thesis", "Calculus 2nd edition.pdf": "Calculus",
            "report v2 final.docx": "report", "Resume final (2).pdf": "Resume", "高数教材_第3版.pdf": "高数教材",
        }
        for name, base in cases.items():
            with self.subTest(name=name):
                self.assertEqual(sv.strong_base(name), base)

    def test_names_that_are_not_versions_stay_whole(self):
        # Numbers that are not version or edition markers are part of the name.
        for name in ("整改报告.docx", "2023年12月六级真题第2套.pdf", "2024年6月六级真题第1套.pdf", "第3周_高斯定理.pdf",
                     "2027国考职位表.xlsx", "合同 2.docx", "方案20261102.docx", "方案_2026-11-02.docx", "Lab 3.docx",
                     "作业1.docx", "Q1 财报.pdf", "第3章.docx", "周报_0927.docx"):
            with self.subTest(name=name):
                self.assertEqual(sv.strong_base(name), os.path.splitext(name)[0])
        self.assertEqual(sv.strong_base("2023年12月六级真题第2套(1).pdf"), "2023年12月六级真题第2套")

    def test_company_and_role_tags_come_off_the_loose_base(self):
        self.assertEqual(sv.strong_base("简历-字节.pdf"), "简历-字节")
        self.assertEqual(sv.loose_base("简历-字节.pdf"), "简历")
        self.assertEqual(sv.loose_base("简历_英文.pdf"), "简历")
        self.assertEqual(sv.loose_base("简历-腾讯-后端.pdf"), "简历")

    def test_generic_names_are_not_keys(self):
        for base in ("新建 Microsoft Word 文档", "未命名", "a", "ab", "2026", "微信图片_20261102"):
            with self.subTest(base=base):
                self.assertEqual(sv.name_key(base), "")
        self.assertEqual(sv.name_key("论文"), "论文")

    def test_final_names(self):
        self.assertTrue(sv.is_final_name("论文终稿-最新.docx"))
        self.assertTrue(sv.is_final_name("Thesis FINAL.docx"))
        self.assertFalse(sv.is_final_name("论文初稿.docx"))


class MergeRuleTests(unittest.TestCase):
    """Conservative grouping: a wrong merge hides a file, so every bar is tested from both sides."""

    PAPER = "\n".join(f"第{i}题 根据材料回答问题，说明理由并给出计算过程。" for i in range(1, 9))

    def grouped(self, rows, texts, overrides=None):
        families, _ = sv.group(None, rows, texts, overrides)
        return sorted(sorted(members) for members in families)

    def edit(self, text, share):
        """The text with roughly share of its lines rewritten."""
        lines = text.split("\n")
        cut = max(1, int(len(lines) * share))
        return "\n".join([f"完全不同的新内容第{i}行，换了题目和数据。" for i in range(cut)] + lines[cut:])

    def test_which_digits_matter_is_explicit(self):
        key = lambda name: sv.name_key(sv.strong_base(name))
        for one, other in (("肖四_2026版.pdf", "肖四_2027版.pdf"), ("教材第2版.pdf", "教材第3版.pdf"), ("报告 v2.docx", "报告 v3.docx"),
                           ("论文(1).docx", "论文.docx"), ("论文终稿.docx", "论文-最新.docx"), ("论文-导师改3.docx", "论文-导师改2.docx"),
                           ("Calculus 2nd edition.pdf", "Calculus 3rd edition.pdf")):
            with self.subTest(markers=(one, other)):
                self.assertEqual(key(one), key(other))
        for one, other in (("真题第1套.pdf", "真题第2套.pdf"), ("2023年12月六级.pdf", "2024年6月六级.pdf"), ("第3章.docx", "第4章.docx"),
                           ("作业1.docx", "作业2.docx"), ("Q1 report.pdf", "Q2 report.pdf"), ("Lab 3.docx", "Lab 4.docx"),
                           ("周报0927.docx", "周报1004.docx"), ("第三章.docx", "第四章.docx")):
            with self.subTest(numbers=(one, other)):
                self.assertNotEqual(key(one), key(other))
                self.assertEqual(sv.number_skeleton(key(one)), sv.number_skeleton(key(other)))
                self.assertEqual(sv.relation(sv._name_keys(one), sv._name_keys(other)), "digits")

    def test_names_differing_only_in_numbers_stay_apart(self):
        pairs = (("真题第1套.pdf", "真题第2套.pdf"), ("2023年12月六级真题第2套.pdf", "2024年6月六级真题第1套.pdf"), ("第3章.docx", "第4章.docx"),
                 ("作业1.docx", "作业2.docx"), ("Q1 report.pdf", "Q2 report.pdf"), ("Lab 3.docx", "Lab 4.docx"), ("周报0927.docx", "周报1004.docx"))
        for one, other in pairs:
            with self.subTest(pair=(one, other)):
                # Same template, a third rewritten: about 0.6 alike, which once was plenty.
                rows = [row(1, one, "资料"), row(2, other, "资料")]
                self.assertEqual(self.grouped(rows, {1: self.PAPER, 2: self.edit(self.PAPER, .3)}), [])
                # Nearly identical text: then it is one document saved under two numbers.
                self.assertEqual(self.grouped(rows, {1: self.PAPER, 2: self.PAPER + "\n补充说明。"}), [[1, 2]])

    def test_same_name_in_different_folders_needs_the_same_document(self):
        homework_a = "高等数学作业：计算二重积分，并用极坐标换元，写出详细步骤与答案。"
        homework_b = "大学物理作业：用高斯定理求均匀带电球体内外的场强，并画出电场分布。"
        rows = [row(1, "作业.docx", "高数"), row(2, "作业.docx", "物理")]
        self.assertEqual(self.grouped(rows, {1: homework_a, 2: homework_b}), [])
        resume_one = "个人简历\n张同学 计算机科学与技术 本科\n实习：某公司 后端开发\n项目：校园二手平台"
        resume_two = "个人简历\n李同学 汉语言文学 本科\n实习：某出版社 编辑助理\n项目：古籍数字化整理"
        rows = [row(1, "简历.pdf", "我的/求职"), row(2, "简历.pdf", "下载/同学发的")]
        self.assertEqual(self.grouped(rows, {1: resume_one, 2: resume_two}), [])
        # A third rewritten across folders is not enough any more (it was at 0.1).
        rows = [row(1, "报告.docx", "a"), row(2, "报告.docx", "b")]
        self.assertEqual(self.grouped(rows, {1: self.PAPER, 2: self.edit(self.PAPER, .5)}), [])
        # Clearly the same document, or the same bytes, does join.
        self.assertEqual(self.grouped(rows, {1: self.PAPER, 2: self.PAPER + "\n再改一句。"}), [[1, 2]])
        same = [row(1, "作业.docx", "高数", size=5000), row(2, "作业.docx", "下载", size=5000)]
        self.assertEqual(self.grouped(same, {1: homework_a, 2: homework_a}), [[1, 2]])
        # Without text a name alone across folders proves nothing.
        self.assertEqual(self.grouped(rows, {1: "", 2: ""}), [])

    def test_true_families_still_group(self):
        rows = [row(1, "肖四_2026版.pdf", "政治"), row(2, "肖四_2027版.pdf", "政治")]
        texts = {1: self.PAPER, 2: self.PAPER.replace("计算过程", "推理过程")}
        self.assertEqual(self.grouped(rows, texts), [[1, 2]])
        rows = [row(1, "论文终稿.docx", "论文"), row(2, "论文-导师改3.docx", "WeChat Files/File")]
        self.assertEqual(self.grouped(rows, {1: self.PAPER, 2: self.PAPER + "\n导师批注。"}), [[1, 2]])
        rows = [row(1, "简历终版.pdf", "求职"), row(2, "简历-字节.pdf", "求职")]
        cv = "个人简历\n教育背景：某大学 计算机科学与技术\n实习经历：某科技公司 后端开发实习生"
        self.assertEqual(self.grouped(rows, {1: cv, 2: cv.replace("教育背景：某大学 计算机科学与技术", "求职意向：后端开发")}), [[1, 2]])
        rows[1] = row(2, "简历-字节.pdf", "别人的文件夹")  # The same tag rule across folders needs the higher bar.
        self.assertEqual(self.grouped(rows, {1: cv, 2: cv.replace("教育背景：某大学 计算机科学与技术", "求职意向：后端开发")}), [])

    def test_reasons(self):
        rows = [row(1, "论文终稿.docx", "a"), row(2, "论文终稿.docx", "a"), row(3, "论文-最新.docx", "a"),
                row(4, "论文终稿.docx", "b", size=1001), row(5, "毕业设计.docx", "c")]
        texts = {1: self.PAPER, 2: self.PAPER + "\n一句。", 3: self.PAPER + "\n一句。\n两句。", 4: self.PAPER, 5: self.PAPER + "\n一句。\n两句。\n三句"}
        families, info = sv.group(None, rows, texts)
        self.assertEqual(len(families), 1)
        self.assertEqual(sv.reason(2, 1, info)[0], "same_name")
        self.assertEqual(sv.reason(3, 2, info)[0], "version_marker")
        self.assertEqual(sv.reason(4, 1, info), ("identical", 1.0))
        self.assertEqual(sv.reason(5, 3, info)[0], "text")
        kind, similarity = sv.reason(2, 1, info)
        self.assertGreater(similarity, .8)
        family = sv.build_family(families[0], info)
        self.assertIsNone(family.versions[0].why)
        self.assertTrue(all(version.why for version in family.versions[1:]))

    def test_overrides_split_and_join(self):
        rows = [row(1, "方案.docx"), row(2, "方案-最新.docx"), row(3, "别的名字.docx"), row(4, "方案(1).docx")]
        texts = {1: self.PAPER, 2: self.PAPER + "\n新增。", 3: "毫不相干的一段文字，讲的是别的事情，和方案没有关系。", 4: self.PAPER + "\n新增。\n又一句"}
        self.assertEqual(self.grouped(rows, texts), [[1, 2, 4]])
        self.assertEqual(self.grouped(rows, texts, {2: ("split", None)}), [[1, 4]])
        self.assertEqual(self.grouped(rows, texts, {3: ("join", 1)}), [[1, 2, 3, 4]])
        self.assertEqual(self.grouped(rows, texts, {3: ("join", 1), 2: ("split", None), 4: ("split", None)}), [[1, 3]])
        families, info = sv.group(None, rows, texts, {3: ("join", 1)})
        family = sv.build_family(families[0], info)
        self.assertEqual(family.version(3).why[0], "manual")


class EditionTests(unittest.TestCase):
    def test_editions_from_names(self):
        self.assertEqual(sv.edition_of("肖四_2026版.pdf"), ("year", 2026))
        self.assertEqual(sv.edition_of("2027国考职位表.xlsx"), ("year", 2027))
        self.assertEqual(sv.edition_of("查重报告_第3版.pdf"), ("ord", 3))
        self.assertEqual(sv.edition_of("高数教材第三版.pdf"), ("ord", 3))
        self.assertEqual(sv.edition_of("Calculus 2nd edition.pdf"), ("ord", 2))
        self.assertIsNone(sv.edition_of("2023年12月六级真题第2套.pdf"))  # A date, not an edition.
        self.assertIsNone(sv.edition_of("论文终稿.docx"))

    def test_edition_from_first_lines(self):
        text = "肖秀荣考研政治终极预测4套卷 2026版\n第一套"
        self.assertEqual(sv.edition_of("肖四(1).pdf", text), ("year", 2026))
        self.assertIsNone(sv.edition_of("公告.pdf", "报名时间：2026年10月15日"))

    def test_older_editions_are_marked_old(self):
        rows = [row(1, "肖四_2026版.pdf", "政治"), row(2, "肖四_2027版.pdf", "政治"), row(3, "肖四(1).pdf", "下载", size=1001)]
        texts = {1: "肖秀荣 4套卷 2026版\n第一套 分析题 第34题\n马克思主义基本原理",
                 2: "肖秀荣 4套卷 2027版\n第一套 分析题 第34题\n马克思主义基本原理",
                 3: "肖秀荣 4套卷 2026版\n第一套 分析题 第34题\n马克思主义基本原理"}
        families, info = sv.group(None, rows, texts)
        self.assertEqual(len(families), 1)
        family = sv.build_family(families[0], info)
        old = {version.name: version.old for version in family.versions}
        self.assertEqual(old, {"肖四_2026版.pdf": True, "肖四_2027版.pdf": False, "肖四(1).pdf": True})


class DiffTests(unittest.TestCase):
    def test_counts_and_paragraphs(self):
        old = "第一章 绪论\n本文研究方法。\n第二章 相关工作"
        new = "第一章 绪论\n本文研究改进方法。\n第二章 相关工作\n第三章"
        result = sv.diff(old, new)
        self.assertEqual(result["summary"]["added"], 2)
        self.assertEqual(result["summary"]["removed"], 1)
        self.assertEqual(result["summary"]["same"], 2)
        self.assertEqual(result["summary"]["chars"], 5)  # 改进 typed, 第三章 added.
        self.assertEqual(sv.changed_chars(old, new), 5)
        edited = next(entry for entry in result["entries"] if entry["kind"] == "added" and entry.get("segments"))
        self.assertIn(("改进", True), edited["segments"])
        self.assertEqual(sv.changed_chars(old, old), 0)

    def test_removed_and_replaced_paragraphs(self):
        result = sv.diff("甲\n乙乙乙乙\n丙", "甲\n丙\n完全不同的一段话")
        kinds = [entry["kind"] for entry in result["entries"]]
        self.assertEqual(kinds.count("removed"), 1)
        self.assertEqual(kinds.count("added"), 1)
        self.assertEqual(result["summary"]["chars"], 4 + 8)

    def test_whitespace_is_not_a_change_and_radicals_read_as_characters(self):
        self.assertEqual(sv.changed_chars("个人简历\n教育背景", "  个人简历  \n\n教育背景"), 0)
        self.assertEqual(sv.paragraphs("⼤学"), ["大学"])
        self.assertEqual(sv.paragraphs("经历：某公司"), ["经历：某公司"])  # Full-width punctuation kept for display.


class ParentTests(unittest.TestCase):
    def test_a_fork_takes_a_new_lane(self):
        trunk = "\n".join(f"第{i}节 这一节讨论检测算法的第{i}个方面，并给出实验数据。" for i in range(1, 9))
        rows = [row(1, "方案.docx"), row(2, "方案-修改版.docx"), row(3, "方案-老师改.docx"), row(4, "方案-最新.docx")]
        texts = {
            1: trunk,
            2: trunk + "\n新增一节：讨论在复杂电磁环境下的鲁棒性和改进方向。",
            3: trunk.replace("实验数据", "仿真结果"),  # Grew from 1, not from 2.
            4: trunk + "\n新增一节：讨论在复杂电磁环境下的鲁棒性和改进方向。\n再加一段总结。",
        }
        families, info = sv.group(None, rows, texts)
        family = sv.build_family(families[0], info)
        parents = {version.id: version.parent for version in family.versions}
        self.assertEqual(parents, {1: None, 2: 1, 3: 1, 4: 2})
        lanes = {version.id: version.lane for version in family.versions}
        self.assertEqual(lanes[1], lanes[2])
        self.assertEqual(lanes[2], lanes[4])
        self.assertNotEqual(lanes[3], lanes[1])
        self.assertEqual(family.lanes, 2)
        self.assertEqual([version.row for version in family.versions], [0, 1, 2, 3])
        self.assertEqual(family.version(2).changed, sv.changed_chars(texts[1], texts[2]))

    def test_lanes_are_reused_once_a_branch_ends(self):
        family = sv.Family("f1", "x", [sv.Version(i, f"{i}.docx", "", "", ".docx", 1, i) for i in range(1, 6)])
        for child, parent in ((2, 1), (3, 1), (4, 2), (5, 4)):
            family.version(child).parent = parent
        family.version(3).copy_of = 1  # A repeat copy never carries the trunk.
        sv.layout(family)
        self.assertEqual([family.version(i).lane for i in range(1, 6)], [0, 0, 1, 0, 0])

    def test_unrelated_text_with_one_name_stays_apart_across_folders(self):
        rows = [row(1, "笔记.docx", "高数"), row(2, "笔记.docx", "物理")]
        texts = {1: "二重积分的计算方法与换元法，极坐标下的面积元素。", 2: "高斯定理：通过闭合曲面的电通量与包围的电荷成正比。"}
        families, _ = sv.group(None, rows, texts)
        self.assertEqual(families, [])

    def test_same_text_under_unrelated_names(self):
        body = "\n".join(f"第{i}段 低信噪比条件下的信号检测问题与改进算法的推导过程。" for i in range(6))
        rows = [row(1, "毕业设计.docx", "a"), row(2, "交给导师的.docx", "b")]
        families, _ = sv.group(None, rows, {1: body, 2: body + "\n致谢"})
        self.assertEqual(len(families), 1)


class DemoArchiveTests(unittest.TestCase):
    """The study demo: a made-up student's files."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from study_demo import prepare_study_demo
        cls.app = QApplication.instance() or QApplication([])
        source = prepare_study_demo(ROOT, "zh")
        cls.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.copy = Path(cls.folder.name) / "archive"
        shutil.copytree(source, cls.copy, ignore=shutil.ignore_patterns("vault"))
        cls.core = ArchiveCore(cls.copy)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def family_of(self, name):
        for family in sv.families(self.core):
            if any(version.name == name for version in family.versions):
                return family
        return None

    def names(self, family):
        return {version.name for version in family.versions}

    def test_families_found_across_folders(self):
        found = sv.families(self.core)
        thesis = self.family_of("论文终稿.docx")
        self.assertEqual(self.names(thesis), {"论文初稿.docx", "论文终稿.docx", "论文终稿-最新.docx", "论文-终稿-导师改2.docx", "论文-终稿-导师改3.docx"})
        self.assertIn("WeChat Files/wxid_demo/FileStorage/File/2026-11", {version.folder for version in thesis.versions})
        self.assertEqual(thesis.title, "论文")
        self.assertEqual(thesis.finals, 4)
        resume = self.family_of("简历终版.pdf")
        self.assertEqual(self.names(resume), {"简历终版.pdf", "简历终版(2).pdf", "简历-字节.pdf"})
        self.assertIsNone(self.family_of("简历_英文.pdf"))  # Same base, different text.
        for unrelated in ("2024年6月六级真题第1套.pdf", "在读证明.pdf", "本科成绩单_盖章.pdf", "2027年度中央机关公务员招考公告.pdf",
                          "某省2027年度考试录用公务员公告.pdf", "查重报告_第3版.pdf", "AIGC检测报告.pdf"):
            with self.subTest(name=unrelated):
                self.assertIsNone(self.family_of(unrelated))
        self.assertEqual(len(found), 7)  # 0.3 added 个人陈述 drafts and two 背诵手册 editions to the demo.
        self.assertTrue(all(version.ext.lower() in sv.VERSIONED_EXTS for family in found for version in family.versions))

    def test_identical_copies(self):
        papers = self.family_of("2023年12月六级真题第2套(1).pdf")
        self.assertEqual(len(papers.versions), 3)
        self.assertEqual(papers.copies, 2)
        self.assertTrue(all(version.copies == 3 for version in papers.versions))
        first = papers.versions[0]
        self.assertTrue(all(version.copy_of == first.id and version.changed == 0 for version in papers.versions[1:]))

    def test_reasons_in_the_demo(self):
        why = {version.name: version.why for family in sv.families(self.core) for version in family.versions}
        self.assertIsNone(why["论文初稿.docx"])
        self.assertEqual(why["论文-终稿-导师改3.docx"][0], "version_marker")
        self.assertGreaterEqual(why["论文-终稿-导师改3.docx"][1], sv.CROSS_FOLDER_SIM)  # In the WeChat folder, so the high bar.
        self.assertEqual(why["简历-字节.pdf"][0], "tag")
        self.assertEqual(why["肖四_2027版.pdf"][0], "version_marker")
        self.assertEqual(why["肖四(1).pdf"], ("identical", 1.0))
        self.assertEqual(why["2023年12月六级真题第2套(1).pdf"], ("identical", 1.0))

    def test_editions_and_parents_in_the_demo(self):
        xiaosi = self.family_of("肖四_2027版.pdf")
        by_name = {version.name: version for version in xiaosi.versions}
        self.assertTrue(by_name["肖四_2026版.pdf"].old)
        self.assertFalse(by_name["肖四_2027版.pdf"].old)
        self.assertTrue(by_name["肖四(1).pdf"].old)
        self.assertEqual(by_name["肖四(1).pdf"].parent, by_name["肖四_2026版.pdf"].id)  # The copy, not the newer edition.
        self.assertEqual(by_name["肖四_2027版.pdf"].parent, by_name["肖四_2026版.pdf"].id)
        self.assertEqual(xiaosi.lanes, 2)
        thesis = self.family_of("论文终稿.docx")
        order = [version.name for version in thesis.versions]
        self.assertEqual(order, ["论文初稿.docx", "论文终稿.docx", "论文终稿-最新.docx", "论文-终稿-导师改2.docx", "论文-终稿-导师改3.docx"])
        self.assertEqual([version.parent for version in thesis.versions], [None, *[version.id for version in thesis.versions[:-1]]])
        self.assertTrue(all(version.changed > 0 for version in thesis.versions[1:]))

    def test_cache_until_something_changes(self):
        first = sv.families(self.core)
        self.assertIs(sv.families(self.core), first)
        self.assertIsNot(sv.families(self.core, use_cache=False), first)

    def test_sort_and_filter(self):
        found = sv.families(self.core)
        self.assertEqual(sv.sort_families(found, "versions")[0].title, "论文")
        recent = sv.sort_families(found, "recent")
        self.assertEqual([family.newest for family in recent], sorted((family.newest for family in found), reverse=True))
        self.assertEqual([family.title for family in sv.filter_families(found, "字节")], ["简历"])
        self.assertEqual([family.title for family in sv.filter_families(found, "wechat 论文")], ["论文"])
        self.assertEqual(len(sv.filter_families(found, "")), len(found))


class MarkAndExportTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.folder.cleanup)
        base = Path(self.folder.name)
        self.files = base / "files"
        (self.files / "thesis").mkdir(parents=True)
        (self.files / "chat").mkdir()
        body = "\n".join(f"第{i}章 低信噪比条件下的信号检测方法研究，第{i}部分。" for i in range(1, 6))
        self.paths = {
            "draft": self.files / "thesis" / "论文终稿.md",
            "advisor": self.files / "chat" / "论文-终稿-导师改2.md",
        }
        self.paths["draft"].write_text(body, encoding="utf-8")
        self.paths["advisor"].write_text(body + "\n第6章 总结与展望。", encoding="utf-8")
        now = time.time()
        os.utime(self.paths["draft"], (now - 10 * DAY, now - 10 * DAY))
        os.utime(self.paths["advisor"], (now - 2 * DAY, now - 2 * DAY))
        self.core = ArchiveCore(base / "archive")
        self.core.add_source(self.files, mode="index")
        self.core.scan_all()
        found = sv.families(self.core, use_cache=False)
        self.assertEqual(len(found), 1)
        self.family = found[0]
        self.ids = {version.name: version.id for version in self.family.versions}

    def test_mark_records_sha256_and_notices_a_change(self):
        file_id = self.ids["论文-终稿-导师改2.md"]
        record = sv.mark(self.core, file_id, "review", self.family.ids, now=1_800_000_000)
        expected = hashlib.sha256(self.paths["advisor"].read_bytes()).hexdigest()
        self.assertEqual(record["sha256"], expected)
        stored = sv.marks(self.core)[file_id]
        self.assertEqual((stored["label"], stored["sha256"], stored["marked_at"]), ("review", expected, 1_800_000_000))
        self.assertEqual(sv.mark_states(self.core)[file_id]["state"], "same")
        with open(self.paths["advisor"], "a", encoding="utf-8") as handle:  # A test file of our own.
            handle.write("\n又改了一句。")
        self.assertEqual(sv.mark_states(self.core)[file_id]["state"], "changed")
        self.paths["advisor"].unlink()
        self.assertEqual(sv.mark_states(self.core)[file_id]["state"], "missing")

    def test_one_version_per_label_in_a_family(self):
        draft, advisor = self.ids["论文终稿.md"], self.ids["论文-终稿-导师改2.md"]
        sv.mark(self.core, draft, "current", self.family.ids)
        sv.mark(self.core, advisor, "current", self.family.ids)
        self.assertEqual({key: value["label"] for key, value in sv.marks(self.core).items()}, {advisor: "current"})
        sv.mark(self.core, draft, "review", self.family.ids)
        self.assertEqual({key: value["label"] for key, value in sv.marks(self.core).items()}, {advisor: "current", draft: "review"})
        sv.unmark(self.core, advisor)
        self.assertEqual(set(sv.marks(self.core)), {draft})
        with self.assertRaises(ValueError):
            sv.mark(self.core, draft, "favourite", self.family.ids)

    def test_custom_mark_is_set_moved_and_remembered(self):
        draft, advisor = self.ids["论文终稿.md"], self.ids["论文-终稿-导师改2.md"]
        label = sv.custom_label("  盲审版 ")
        self.assertEqual(label, "custom:盲审版")
        sv.mark(self.core, draft, label, self.family.ids, now=100)
        sv.mark(self.core, draft, "custom:投递版-字节", self.family.ids, now=200)  # Replaces this version's mark.
        sv.mark(self.core, advisor, "custom:盲审版", self.family.ids, now=300)
        sv.mark(self.core, advisor, "custom:投递版-字节", self.family.ids, now=400)  # Moves it: one version per mark.
        self.assertEqual({key: value["label"] for key, value in sv.marks(self.core).items()}, {advisor: "custom:投递版-字节"})
        sv.mark(self.core, draft, "custom:盲审版", self.family.ids, now=500)
        sv.mark(self.core, advisor, "review", self.family.ids)
        self.assertEqual({key: sv.mark_text(value["label"]) for key, value in sv.marks(self.core).items()},
                         {draft: "盲审版", advisor: "review"})
        self.assertEqual(sv.mark_names(self.core), ["盲审版", "投递版-字节"])  # Most recently used first.
        sv.remember_mark_name(self.core, "预答辩版", now=600)
        self.assertEqual(sv.mark_names(self.core)[0], "预答辩版")
        sv.forget_mark_name(self.core, "盲审版")
        self.assertNotIn("盲审版", sv.mark_names(self.core))
        self.assertEqual(sv.marks(self.core)[draft]["label"], "custom:盲审版")  # The version keeps its mark.
        self.assertEqual(sv.mark_states(self.core)[draft]["state"], "same")
        with self.assertRaises(ValueError):
            sv.mark(self.core, draft, "custom:   ", self.family.ids)
        self.assertEqual(len(sv.clean_mark_name("x" * 80)), sv.MAX_MARK_NAME)

    def test_mark_colours_are_stable(self):
        from theme import FUN_GOLD, FUN_PINK, FUN_RED, FUN_SKY, FUN_VIOLET
        self.assertEqual(sv.mark_color("review"), FUN_RED)
        names = ["盲审版", "预答辩版", "导师确认版", "投递版-字节", "投递版-腾讯", "开题版", "中期版", "Final for committee"]
        colours = [sv.mark_color(sv.custom_label(name)) for name in names]
        self.assertEqual(colours, [sv.mark_color(sv.custom_label(name)) for name in names])
        self.assertTrue(set(colours) <= {FUN_GOLD, FUN_SKY, FUN_PINK, FUN_VIOLET})
        self.assertGreater(len(set(colours)), 1)
        self.assertEqual(sv.mark_color("custom:盲审版"), sv.mark_color(sv.custom_label(" 盲审版")))
        # From the name alone: the same on every computer, not from Python's per-run hash.
        import zlib
        self.assertEqual(sv.mark_color("custom:盲审版"), sv.CUSTOM_COLORS[zlib.crc32("盲审版".encode("utf-8")) % 4])

    def test_csv_uses_the_mark_text(self):
        draft, advisor = self.ids["论文终稿.md"], self.ids["论文-终稿-导师改2.md"]
        sv.mark(self.core, draft, "custom:预答辩版", self.family.ids)
        sv.mark(self.core, advisor, "review", self.family.ids)
        path = sv.export_timeline(self.family, Path(self.folder.name) / "out", "t.csv", marked=sv.marks(self.core), mark_names={"review": "送审版"})
        with open(path, encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual([line[5] for line in rows[1:]], ["预答辩版", "送审版"])

    def test_corrections_survive_a_rescan(self):
        advisor = self.ids["论文-终稿-导师改2.md"]
        sv.split(self.core, advisor)
        self.core.scan_all()
        self.assertEqual(sv.families(self.core), [])
        self.assertEqual(sv.overrides(self.core), {advisor: ("split", None)})
        sv.join(self.core, advisor, self.ids["论文终稿.md"])
        self.core.scan_all()
        family = sv.families(self.core)[0]
        self.assertEqual(family.version(advisor).why[0], "manual")
        sv.clear_override(self.core, advisor)
        self.assertEqual(sv.families(self.core)[0].version(advisor).why[0], "version_marker")
        self.assertEqual(sv.file_id_for_path(self.core, self.paths["advisor"]), advisor)
        self.assertIsNone(sv.file_id_for_path(self.core, Path(self.folder.name) / "elsewhere.md"))
        with self.assertRaises(ValueError):
            sv.join(self.core, advisor, advisor)

    def test_marks_go_with_the_file_record(self):
        draft = self.ids["论文终稿.md"]
        sv.mark(self.core, draft, "submitted", self.family.ids)
        with self.core._write_lock, self.core._connect() as db:
            db.execute("DELETE FROM files WHERE id=?", (draft,))
        self.assertEqual(sv.marks(self.core), {})

    def test_csv_timeline(self):
        advisor = self.ids["论文-终稿-导师改2.md"]
        sv.mark(self.core, advisor, "review", self.family.ids)
        out = Path(self.folder.name) / "export"
        marked = sv.mark_states(self.core)
        path = sv.export_timeline(self.family, out, "timeline.csv", marked=marked, mark_names={"review": "Review copy"})
        self.assertEqual(path, out / "timeline.csv")
        with open(path, encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0], list(sv.HEADERS))
        self.assertEqual([line[0] for line in rows[1:]], ["论文终稿.md", "论文-终稿-导师改2.md"])
        first, second = rows[1], rows[2]
        self.assertEqual(first[1], "thesis")
        self.assertEqual(second[1], "chat")
        self.assertEqual(int(second[3]), self.paths["advisor"].stat().st_size)
        self.assertEqual(second[4], hashlib.sha256(self.paths["advisor"].read_bytes()).hexdigest())
        self.assertEqual(first[4], hashlib.sha256(self.paths["draft"].read_bytes()).hexdigest())
        self.assertEqual((first[5], second[5]), ("", "Review copy"))
        self.assertEqual(first[6], "")
        self.assertEqual(int(second[6]), sv.changed_chars(self.paths["draft"].read_text(encoding="utf-8"), self.paths["advisor"].read_text(encoding="utf-8")))
        self.assertEqual(second[7], "论文终稿.md")
        self.assertRegex(first[2], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        again = sv.export_timeline(self.family, out, "timeline.csv")
        self.assertEqual(again.name, "timeline (2).csv")  # Never overwrites.
        self.assertTrue(path.exists())


def ui_left():
    from PySide6.QtCore import Qt
    return Qt.LeftButton


def QColor_of(color):
    """A colour as the rgba() prefix the comparison panel writes."""
    color = color.lstrip("#")
    return "rgba({},{},{},".format(*(int(color[i:i + 2], 16) for i in (0, 2, 4)))


class QtSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import desktop_app as ui
        from study_demo import prepare_study_demo
        cls.ui = ui
        cls.app = ui.QApplication.instance() or ui.QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(ui.STYLE)
        source = prepare_study_demo(ui.BASE, "zh")
        cls.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.copy = Path(cls.folder.name) / "archive"
        shutil.copytree(source, cls.copy, ignore=shutil.ignore_patterns("vault"))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def setUp(self):
        import fun
        from i18n import set_language
        self.fun = fun
        self.addCleanup(set_language, "en")
        self.addCleanup(fun.set_reduced, False)
        with patch.object(self.ui, "study_demo_dir", lambda base, language: self.copy):
            self.window = self.ui.ArchiveWindow(demo="study", language_override="zh")
        self.window.setAttribute(self.ui.Qt.WA_DontShowOnScreen, True)
        self.window.resize(1440, 900)
        self.window.show()
        self.app.processEvents()
        self.addCleanup(self.window.close)

    def test_page_shows_families_and_compares(self):
        self.window.open_module("versions")
        page = self.window.study_pages["versions"]
        self.assertTrue(page.wait_loaded())
        self.assertEqual(page.list.count(), 7)
        self.assertIn("7", self.window.result_count.text())
        family = page.show_family("简历")
        self.assertEqual(page.canvas.family, family)
        self.assertEqual(page.heading.text(), "简历")
        with patch.object(self.window, "select_file") as selected:
            page.select_versions(page.version_named("简历终版(2).pdf").id, page.version_named("简历-字节.pdf").id)
            selected.assert_called_once()
        self.assertTrue(page.diff.isVisible())
        summary = page.diff.result["summary"]
        self.assertGreater(summary["added"], 0)
        self.assertIn(str(summary["chars"]), page.diff.summary.text())
        self.assertIn("高并发消息队列", page.diff.text.toPlainText())
        page.close_diff()
        self.assertFalse(page.diff.isVisible())
        page.filter.setText("肖四")
        self.assertEqual(page.list.count(), 1)
        page.filter.setText("")
        image = page.canvas.grab().toImage()
        self.assertFalse(image.isNull())

    def test_mark_draws_and_export_writes_csv(self):
        self.fun.set_reduced(True)
        self.window.open_module("versions")
        page = self.window.study_pages["versions"]
        page.wait_loaded()
        family = page.show_family("论文")
        self.assertGreater(page.canvas.clock, 1.6)  # Reduced motion: the final frame at once.
        target = page.version_named("论文-终稿-导师改2.docx")
        page.select_versions(target.id)
        self.assertTrue(page.mark_button.isEnabled())
        record = page.mark_version(target.id, "review")
        self.assertEqual(record["sha256"], hashlib.sha256(Path(target.path).read_bytes()).hexdigest())
        self.assertIn(target.id, page.canvas.marks)
        self.assertGreaterEqual(page.canvas.circle_share[target.id], 1.0)
        self.assertEqual(sv.marks(self.window.core)[target.id]["label"], "review")
        page.canvas.grab()
        with tempfile.TemporaryDirectory() as out:
            path = page.export_to(out)
            self.assertTrue(path.exists())
            with open(path, encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows[0][0], "文件名")
            self.assertEqual(len(rows), 1 + len(family.versions))
            self.assertIn("送审版", [line[5] for line in rows])
        page.unmark_version(target.id)
        self.assertNotIn(target.id, sv.marks(self.window.core))

    def test_custom_marks_get_a_tag_not_the_circle(self):
        self.fun.set_reduced(True)
        self.window.open_module("versions")
        page = self.window.study_pages["versions"]
        page.wait_loaded()
        page.show_family("简历")
        byte = page.version_named("简历-字节.pdf")
        page.select_versions(byte.id)
        record = page.mark_custom(byte.id, "投递版-字节")
        self.assertEqual(record["label"], "custom:投递版-字节")
        self.assertNotIn(byte.id, page.canvas.circled())
        self.assertEqual(page.canvas.marks[byte.id]["label"], "custom:投递版-字节")
        self.assertIn("投递版-字节", sv.mark_names(self.window.core))
        first = page.version_named("简历终版.pdf")
        self.assertEqual(page.mark_custom(first.id, " 送审版 ")["label"], "review")  # The built-in's own words pick it.
        self.assertEqual(page.canvas.circled(), [first.id])
        page.mark_custom(first.id, "投递版-字节")  # Moved: the other version loses it.
        self.assertNotIn(byte.id, page.marks)
        self.assertEqual(page.marks[first.id]["label"], "custom:投递版-字节")
        page.canvas.grab()
        with tempfile.TemporaryDirectory() as out:
            with open(page.export_to(out), encoding="utf-8-sig", newline="") as handle:
                self.assertIn("投递版-字节", [line[5] for line in csv.reader(handle)])
        page.forget_mark_name("投递版-字节")
        self.assertNotIn("投递版-字节", sv.mark_names(self.window.core))
        page.unmark_version(first.id)

    def test_light_and_dark_switch_at_once(self):
        import theme
        saved = self.window.config.get("appearance")

        def restore():
            theme.use("dark")
            if saved is None:
                self.window.config.pop("appearance", None)
                self.window.save_config()
            else:
                self.window.save_setting("appearance", saved)
        self.addCleanup(restore)
        self.window.set_appearance("dark")
        self.window.select_place("study:versions")
        page = self.window.study_pages["versions"]
        page.wait_loaded()
        page.show_family("简历", animate=False)
        page.select_versions(page.version_named("简历终版(2).pdf").id, page.version_named("简历-字节.pdf").id)
        version = page.family.versions[0]
        red = QColor_of(theme.DARK["FUN_RED"])
        self.assertIn(theme.DARK["TEXT_2"], page.finals.styleSheet())
        self.assertIn(theme.DARK["BG"], page.diff.styleSheet())
        self.assertIn(red, page.diff.render(page.diff.result))
        self.window.set_appearance("light")  # The window restyles and calls apply_theme.
        self.app.processEvents()
        self.assertEqual(theme.name, "light")
        self.assertIn(theme.LIGHT["TEXT_2"], page.finals.styleSheet())  # The joke line is quiet, not gold.
        self.assertIn(theme.LIGHT["BG"], page.diff.styleSheet())
        self.assertIn(theme.LIGHT["HAIRLINE_STRONG"], page.scroll.styleSheet())
        self.assertIn(QColor_of(theme.LIGHT["FUN_RED"]), page.diff.text.toHtml().replace(" ", ""))
        self.assertEqual(page.canvas.lane_color(version).name().upper(), theme.LIGHT["ACCENT"].upper())
        self.assertEqual(sv.mark_color("review"), theme.LIGHT["FUN_RED"])
        self.assertGreaterEqual(theme.contrast(theme.TEXT_3, theme.CARD), 4.5)
        page.canvas.grab()
        theme.use("dark")
        page.apply_theme()
        self.assertIn(theme.DARK["TEXT_2"], page.finals.styleSheet())
        self.assertIn(theme.DARK["BG"], page.diff.styleSheet())
        self.assertEqual(sv.mark_color("review"), theme.DARK["FUN_RED"])

    def test_split_and_join_from_the_page(self):
        from PySide6.QtTest import QTest
        import page_versions
        self.fun.set_reduced(True)
        core = self.window.core

        def clear():
            with core._write_lock, core._connect() as db:
                db.execute("DELETE FROM study_versions_overrides")
        self.addCleanup(clear)
        self.window.select_place("study:versions")
        page = self.window.study_pages["versions"]
        page.wait_loaded()
        page.show_family("简历", animate=False)
        byte = page.version_named("简历-字节.pdf")
        self.assertEqual(page_versions.reason_text(byte), "去掉后缀同名  \u00b7  内容 {}% 相同".format(round(byte.why[1] * 100)))
        page.select_versions(byte.id)
        page.canvas.repaint()
        pill = page.canvas.split_rect(byte)
        QTest.mouseClick(page.canvas, ui_left(), pos=pill.center().toPoint())
        page.wait_loaded()
        self.assertEqual(sv.overrides(core)[byte.id], ("split", None))
        self.assertEqual(page.family.title, "简历")
        self.assertIsNone(page.version_named("简历-字节.pdf"))
        self.assertEqual(len(page.family.versions), 2)
        self.assertTrue(page.join_file(byte.id))
        page.wait_loaded()
        back = page.version_named("简历-字节.pdf")
        self.assertEqual(back.why[0], "manual")
        self.assertEqual(page_versions.reason_text(back), "你手动加进这一族的")
        self.assertEqual(page.canvas.selected, back.id)
        english = page.host.core.search_page("简历_英文", limit=5)["rows"][0]
        page.join_paths([english["path"]])  # As if dropped from the file manager.
        page.wait_loaded()
        self.assertIsNotNone(page.version_named("简历_英文.pdf"))
        self.assertFalse(page.join_file(back.id))  # Already a member.
        page.canvas.grab()

    def test_newest_on_top_with_its_pill_and_left_aligned_cards(self):
        self.fun.set_reduced(True)
        self.window.select_place("study:versions")
        page = self.window.study_pages["versions"]
        page.wait_loaded()
        family = page.show_family("论文", animate=False)
        canvas = page.canvas
        newest, oldest = family.versions[-1], family.versions[0]
        self.assertLess(canvas.dot(newest).y(), canvas.dot(oldest).y())
        self.assertEqual(canvas.display_ids(), list(reversed(family.ids)))
        self.assertIs(canvas.newest(), newest)
        for version in family.versions:
            card = canvas.card(version)
            self.assertLessEqual(card.width(), 560)
            self.assertLess(card.left(), 120)  # On the content's left edge, not centred in the space.
            if version.parent is not None:  # The days since the parent sit on the line, below the card toward it.
                pill, _ = canvas.gap_rect(version)
                self.assertAlmostEqual(pill.center().x(), canvas.dot(version).x(), delta=1)
                self.assertGreater(pill.top(), card.bottom())
        # The pill goes to the current version, not to a fresh copy of a retired edition.
        xiao = page.show_family("肖四", animate=False)
        current = canvas.newest()
        self.assertFalse(current.old or current.copy_of is not None)
        self.assertNotEqual(current.id, xiao.versions[-1].id)

    def test_one_primary_button_and_compare_buttons_on_cards(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QPushButton
        self.fun.set_reduced(True)
        self.window.select_place("study:versions")
        page = self.window.study_pages["versions"]
        page.wait_loaded()
        family = page.show_family("论文", animate=False)
        canvas = page.canvas
        self.assertFalse(hasattr(page, "hint"))  # The Ctrl help line is gone: the buttons say it.
        solid = [button for button in page.findChildren(QPushButton) if button.objectName() in ("primary", "signal") and button.isVisible()]
        self.assertEqual(solid, [page.compare_button])
        self.assertEqual(page.export_button.objectName(), "quiet")
        self.assertNotIn(page.mark_button.objectName(), ("primary", "signal"))
        # With nothing selected, the header compares the newest version with the one before it.
        self.assertIsNone(canvas.selected)
        self.assertTrue(page.compare_button.isEnabled())
        newest = canvas.newest()
        with patch.object(self.window, "select_file"):
            page.compare_button.click()
        self.assertTrue(page.diff.isVisible())
        self.assertEqual((canvas.selected, canvas.second), (newest.id, newest.parent))
        page.close_diff()
        # Every card but the oldest has its own compare; every card can be opened.
        oldest, middle = family.versions[0], family.versions[2]
        self.assertNotIn("compare", canvas.card_buttons(oldest))
        self.assertIn("open", canvas.card_buttons(oldest))
        self.assertIn("compare", canvas.card_buttons(middle))
        self.app.processEvents()
        with patch.object(self.window, "select_file"):
            button = canvas.card_buttons(middle)["compare"][0]
            QTest.mouseClick(canvas, Qt.LeftButton, pos=button.center().toPoint())
        self.assertTrue(page.diff.isVisible())
        self.assertEqual((canvas.selected, canvas.second), (middle.id, middle.parent))
        page.close_diff()
        self.app.processEvents()
        opened = []
        canvas.opened.connect(opened.append)
        with patch.object(self.ui, "open_with_default"):
            button = canvas.card_buttons(oldest)["open"][0]
            QTest.mouseClick(canvas, Qt.LeftButton, pos=button.center().toPoint())
        canvas.opened.disconnect(opened.append)
        self.assertEqual(opened, [oldest.id])
        # Ctrl-click still compares any two, for those who know it.
        with patch.object(self.window, "select_file"):
            page.select_versions(oldest.id)
            self.app.processEvents()
            QTest.mouseClick(canvas, Qt.LeftButton, Qt.ControlModifier, canvas.card(middle).center().toPoint())
        self.assertTrue(page.diff.isVisible())
        self.assertEqual((canvas.selected, canvas.second), (oldest.id, middle.id))
        page.close_diff()
        # Down walks down the screen: from the top (newest) to older versions.
        canvas.selected = None
        with patch.object(self.window, "select_file"):
            QTest.keyClick(canvas, Qt.Key_Down)
            self.assertEqual(canvas.selected, family.versions[-1].id)
            QTest.keyClick(canvas, Qt.Key_Down)
            self.assertEqual(canvas.selected, family.versions[-2].id)
        self.assertGreaterEqual(page.delegate.sizeHint(None, None).height(), 44)
        canvas.grab()

    def test_intro_animation_runs_and_ends(self):
        self.window.open_module("versions")
        page = self.window.study_pages["versions"]
        page.wait_loaded()
        page.show_family("肖四", animate=True)
        self.assertLess(page.canvas.clock, 1.0)
        deadline = time.monotonic() + 3
        while page.canvas._animation is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.assertIsNone(page.canvas._animation)
        self.assertGreater(page.canvas.clock, 1.6)


if __name__ == "__main__":
    unittest.main()


class ChineseVersionNumberTests(unittest.TestCase):
    def test_a_v_number_straight_after_chinese_is_a_version(self):
        for name in ("论文v2.docx", "论文V3.docx", "论文v2.1.docx", "论文 v2.docx"):
            self.assertEqual(sv.strong_base(name), "论文", name)
        self.assertEqual(sv.relation(sv._name_keys("论文v2.docx"),
                                                 sv._name_keys("论文v3.docx")), "same_name")

    def test_latin_words_and_plain_numbers_keep_theirs(self):
        self.assertEqual(sv.strong_base("thesisv2.docx"), "thesisv2")
        self.assertEqual(sv.strong_base("作业2.docx"), "作业2")
        self.assertEqual(sv.strong_base("lab3.pdf"), "lab3")
