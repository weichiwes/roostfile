"""Checklists: templates, matching, validity dates, exports, and the page in the window."""
import ast
import datetime as dt
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".vendor"), str(ROOT)]

import study_checklist as logic
from core import ArchiveCore
from words_checklist import WORDS

TODAY = dt.date(2026, 11, 29)


def demo_copy(target):
    """The study demo's archive, copied so tests never change the shared one. Its files are only read."""
    from PySide6.QtWidgets import QApplication
    from study_demo import prepare_study_demo, study_demo_dir
    QApplication.instance() or QApplication([])
    source = prepare_study_demo(ROOT, "zh")
    folder = study_demo_dir(Path(target), "zh")
    folder.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(source / "archive.sqlite3")) as live, sqlite3.connect(str(folder / "archive.sqlite3")) as copy:
        live.backup(copy)
        for (table,) in copy.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'study_checklist_%'").fetchall():
            copy.execute(f"DROP TABLE {table}")
    logic._ready.discard(str(folder / "archive.sqlite3"))
    return folder


def by_name(core):
    return {row["name"]: row for row in core.search(limit=500)}


class ArchiveFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.folder = demo_copy(cls.scratch.name)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def setUp(self):
        self.core = ArchiveCore(self.folder)
        logic.ensure_schema(self.core)
        for summary in logic.lists(self.core):
            logic.delete_list(self.core, summary["id"])
        self.files = by_name(self.core)


class TemplateTests(ArchiveFixture):
    def test_every_template_and_item_is_translated_and_searchable_in_both_languages(self):
        for key in logic.TEMPLATE_ORDER:
            spec = logic.TEMPLATES[key]
            self.assertIn(spec["title"], WORDS)
            self.assertIn(spec["blurb"], WORDS)
            self.assertIn(logic.template_name(key), WORDS)
            for item in spec["items"]:
                with self.subTest(item=item["label"]):
                    self.assertIn(item["label"], WORDS)
                    words = item["keywords"]
                    self.assertTrue(any(not logic._ascii(word) for word in words), "needs a Chinese keyword")
                    self.assertTrue(any(logic._ascii(word) for word in words), "needs an English keyword")
        self.assertEqual(logic.TEMPLATES["blank"]["items"], [])
        self.assertTrue(logic.TEMPLATES["course_pack"].get("asks_course"))

    def test_the_templates_the_students_asked_for(self):
        labels = {key: [item["label"] for item in logic.TEMPLATES[key]["items"]] for key in logic.TEMPLATES}
        self.assertIn("CHSI record / online verification report", labels["civil_review"])
        self.assertIn("Transcript (stamped)", labels["civil_review"])
        self.assertIn("Résumé", labels["job_kit"])
        self.assertIn("Preliminary exam score report", labels["kaoyan_retest"])
        for label in ("Plagiarism check report", "AIGC detection report", "AI use statement", "Thesis, review version"):
            self.assertIn(label, labels["degree"])
        self.assertEqual(labels["course_pack"], ["Lecture slides", "Past papers", "Exam scope", "Notes"])

    def test_a_list_is_made_from_a_template_and_can_be_changed(self):
        list_id = logic.create_list(self.core, "civil_review", deadline=dt.date(2026, 12, 26))
        state = logic.get_list(self.core, list_id)
        self.assertEqual(state["total"], 8)
        self.assertEqual(state["done"], 0)
        self.assertEqual(state["deadline"], "2026-12-26")
        self.assertEqual([item["number"] for item in state["items"]], list(range(1, 9)))
        self.assertEqual(logic.display_title(state, WORDS.get), "考公资格复审")
        self.assertEqual(logic.display_label(state["items"][0], WORDS.get), "身份证正反面")

        added = logic.add_item(self.core, list_id, "政审表 / 无犯罪记录证明")
        logic.rename_item(self.core, state["items"][1]["id"], "笔试准考证")
        logic.remove_item(self.core, state["items"][7]["id"])
        logic.rename_list(self.core, list_id, "某省考 复审")
        logic.set_deadline(self.core, list_id, None)
        state = logic.get_list(self.core, list_id)
        self.assertEqual(state["total"], 8)
        self.assertEqual(state["deadline"], "")
        self.assertEqual(logic.display_title(state, WORDS.get), "某省考 复审")
        renamed = state["items"][1]
        self.assertEqual(logic.display_label(renamed, WORDS.get), "笔试准考证")
        self.assertIn("准考证", renamed["keywords"], "a renamed item still looks for what it looked for")
        self.assertIn("笔试准考证", renamed["keywords"])
        mine = next(item for item in state["items"] if item["id"] == added)
        self.assertEqual(mine["keywords"][:3], ["政审表 / 无犯罪记录证明", "政审表", "无犯罪记录证明"])
        self.assertEqual(mine["number"], 8)

    def test_a_course_pack_is_named_for_its_course(self):
        list_id = logic.create_list(self.core, "course_pack", title="大学物理 复习包", course="大学物理")
        state = logic.get_list(self.core, list_id)
        self.assertEqual(state["course"], "大学物理")
        self.assertEqual(logic.display_title(state, WORDS.get), "大学物理 复习包")

    def test_progress_counts_items_not_files_and_deleting_a_list_leaves_files_alone(self):
        list_id = logic.create_list(self.core, "job_kit")
        state = logic.get_list(self.core, list_id)
        resume = state["items"][0]["id"]
        self.assertTrue(logic.assign(self.core, resume, self.files["简历-字节.pdf"]["id"]))
        self.assertTrue(logic.assign(self.core, resume, self.files["简历_英文.pdf"]["id"]))
        self.assertFalse(logic.assign(self.core, resume, self.files["简历_英文.pdf"]["id"]), "already there")
        self.assertFalse(logic.assign(self.core, resume, 999999), "not in the archive")
        summary = next(entry for entry in logic.lists(self.core) if entry["id"] == list_id)
        self.assertEqual((summary["done"], summary["total"]), (1, 8))
        logic.delete_list(self.core, list_id)
        self.assertEqual(logic.lists(self.core), [])
        self.assertEqual(len(by_name(self.core)), len(self.files))


class MatchingTests(ArchiveFixture):
    def suggestions(self, template, course=""):
        list_id = logic.create_list(self.core, template, course=course)
        state = logic.get_list(self.core, list_id)
        cache = {}
        return state, {item["label"]: logic.suggest(self.core, item, course=course, cache=cache) for item in state["items"]}

    def names(self, found):
        return [entry["row"]["name"] for entry in found]

    def test_civil_service_review_finds_the_scattered_certificates(self):
        _, found = self.suggestions("civil_review")
        self.assertEqual(self.names(found["ID card, both sides"]), ["身份证正面.jpg"])
        self.assertEqual(self.names(found["ID photo"]), ["证件照_蓝底.jpg"])
        self.assertEqual(self.names(found["CHSI record / online verification report"]), ["学信网学历电子注册备案表.pdf"])
        self.assertEqual(self.names(found["Proof of enrolment"]), ["在读证明.pdf"])
        self.assertEqual(self.names(found["Transcript (stamped)"])[0], "本科成绩单_盖章.pdf")
        self.assertEqual(self.names(found["CET-4/6 score report"]), ["大学英语四六级成绩单.pdf"], "not the exam notice")
        self.assertEqual(found["Admission ticket"], [])
        self.assertEqual(found["Application form"], [])

    def test_a_suggestion_says_why(self):
        _, found = self.suggestions("civil_review")
        reason = found["CHSI record / online verification report"][0]["reason"]
        self.assertEqual(reason, {"where": "name", "word": "学信网"})
        _, found = self.suggestions("degree")
        # The words come from the PDF, where 月 and 日 arrive as Kangxi radicals and words split over lines.
        aigc = found["AIGC detection report"][0]
        self.assertEqual(aigc["row"]["name"], "AIGC检测报告.pdf")
        self.assertEqual(self.names(found["Plagiarism check report"]), ["查重报告_第3版.pdf"])
        self.assertEqual(found["AI use statement"], [])

    def test_text_and_folder_reasons(self):
        item = {"keywords": ["复制比", "检测"], "patterns": []}
        row = self.files["查重报告_第3版.pdf"]
        score, reason = logic.match_file(item, row, self.core.bodies([row["id"]])[row["id"]])
        self.assertEqual(reason, {"where": "text", "word": "复制比"})
        self.assertEqual(score, 3 + 3)
        row = self.files["在读证明.pdf"]
        score, reason = logic.match_file({"keywords": ["证件"]}, row, self.core.bodies([row["id"]])[row["id"]])
        self.assertEqual((score, reason), (1, {"where": "path", "word": "证件"}))
        ocr = dict(row, extraction_status="ocr", name="scan.jpg", relative_path="scan.jpg")
        self.assertEqual(logic.match_file({"keywords": ["复制比"]}, ocr, "总文字复制比：6.2%")[1]["where"], "ocr")

    def test_most_recently_used_resume_comes_first(self):
        _, found = self.suggestions("job_kit")
        self.assertEqual(self.names(found["Résumé"])[0], "简历-字节.pdf")
        self.assertEqual(len(found["Résumé"]), 3)

    def test_a_course_pack_stays_inside_its_course_and_counts_copies_once(self):
        _, found = self.suggestions("course_pack", course="大学物理")
        self.assertEqual(self.names(found["Lecture slides"]), ["第3周_高斯定理.pdf"])
        self.assertEqual(found["Lecture slides"][0]["reason"]["where"], "name")
        self.assertEqual(self.names(found["Past papers"]), ["往年卷.zip"], "the CET papers are a different course")
        scope = found["Exam scope"]
        self.assertEqual(len(scope), 1)
        self.assertEqual(scope[0]["copies"], 1)
        self.assertEqual(found["Notes"], [])
        _, other = self.suggestions("course_pack", course="高等数学")
        self.assertEqual(self.names(other["Lecture slides"]), ["第12周_重积分.pdf"])
        self.assertEqual(other["Past papers"], [])

    def test_files_used_elsewhere_in_the_list_or_dismissed_are_not_offered(self):
        state, _ = self.suggestions("job_kit")
        resume = state["items"][0]
        first = self.files["简历-字节.pdf"]["id"]
        logic.dismiss(self.core, resume["id"], first)
        resume = logic.get_list(self.core, state["id"])["items"][0]
        self.assertNotIn("简历-字节.pdf", self.names(logic.suggest(self.core, resume)))
        transcript = next(item for item in state["items"] if item["label"] == "Transcript (stamped)")
        used = {self.files["本科成绩单_盖章.pdf"]["id"]}
        self.assertNotIn("本科成绩单_盖章.pdf", self.names(logic.suggest(self.core, transcript, exclude=used)))

    def test_nothing_is_filled_until_the_person_picks(self):
        state, found = self.suggestions("civil_review")
        self.assertTrue(any(found.values()))
        self.assertEqual(logic.get_list(self.core, state["id"])["done"], 0)

    def test_folding_and_word_edges(self):
        self.assertEqual(logic.normal("报告有效期⾄：2026年12⽉20⽇"), "报告有效期至:2026年12月20日")
        self.assertTrue(logic.contains(logic.normal("CET6_2023-12_paper2"), "cet"))
        self.assertFalse(logic.contains(logic.normal("facet report"), "cet"))
        self.assertTrue(logic.contains(logic.normal("ID_card_front"), "id card"))
        self.assertTrue(logic.contains(logic.normal("Transcript stamped.pdf"), "stamp"))
        self.assertFalse(logic.contains(logic.normal("photocopy"), "copy"))
        self.assertTrue(logic.contains(logic.normal("AIGC 检测报告"), logic.normal("AIGC检测")))

    def test_a_transcript_without_a_stamp_is_flagged(self):
        item = {"needs": ["盖章", "stamp"]}
        self.assertFalse(logic.needs_missing(item, self.files["本科成绩单_盖章.pdf"]))
        self.assertTrue(logic.needs_missing(item, {"name": "成绩单.pdf"}, "本科生成绩单"))
        self.assertFalse(logic.needs_missing({"needs": []}, {"name": "x.pdf"}))

    def test_dropped_paths_map_to_archive_records(self):
        row = self.files["在读证明.pdf"]
        self.assertEqual(logic.file_ids_for_paths(self.core, [row["path"], "/nowhere/else.pdf"]), [row["id"]])


class ExpiryTests(unittest.TestCase):
    def test_validity_dates_in_many_formats(self):
        cases = {
            "教育部学籍在线验证报告\n报告有效期至：2026年12月20日": dt.date(2026, 12, 20),
            "报告有效期⾄：2026年12⽉20⽇": dt.date(2026, 12, 20),
            "有效期至 2026-12-20": dt.date(2026, 12, 20),
            "有效期至2026/1/5": dt.date(2026, 1, 5),
            "有效期至 2026.12.20": dt.date(2026, 12, 20),
            "有效截止日期：20261220": dt.date(2026, 12, 20),
            "有效期：2025年1月1日至2026年12月20日": dt.date(2026, 12, 20),
            "有效期 2025-01-01 ~ 2026-06-30": dt.date(2026, 6, 30),
            "报告有效期至：\n2026年12月20日": dt.date(2026, 12, 20),
            "Valid until 20 December 2026": dt.date(2026, 12, 20),
            "valid through Dec. 5, 2027": dt.date(2027, 12, 5),
            "Expires on 3rd March 2027": dt.date(2027, 3, 3),
            "Expiry date: 12/20/2026": dt.date(2026, 12, 20),
            "Expiration date 20/12/2026": dt.date(2026, 12, 20),
            "有效期至 ２０２６年１２月２０日": dt.date(2026, 12, 20),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(logic.parse_expiry(text), expected)

    def test_dates_that_are_not_validity_dates_are_ignored(self):
        for text in ("笔试时间：2026年12月12日", "Issued 2026-11-01", "有效期至 2026年2月30日", "", None,
                     "有效期至长期", "有效期至：请见背面。另：2026年12月20日 打印"):
            with self.subTest(text=text):
                self.assertIsNone(logic.parse_expiry(text))

    def test_the_earliest_validity_date_wins(self):
        self.assertEqual(logic.parse_expiry("有效期至 2027-01-01\nValid until 2026-12-20"), dt.date(2026, 12, 20))

    def test_days_left_and_deadline_warnings(self):
        expiry = dt.date(2026, 12, 20)
        status = logic.expiry_status(expiry, TODAY, "2026-12-26")
        self.assertEqual((status["days"], status["state"], status["margin"]), (21, "before_deadline", 6))
        self.assertEqual(logic.expiry_status(expiry, TODAY, "2026-12-15")["state"], "soon")
        self.assertEqual(logic.expiry_status(expiry, TODAY)["state"], "soon")
        self.assertEqual(logic.expiry_status(dt.date(2027, 6, 1), TODAY)["state"], "ok")
        self.assertEqual(logic.expiry_status(dt.date(2026, 11, 1), TODAY, "2026-12-26")["state"], "expired")
        self.assertEqual(logic.expiry_status(dt.date(2026, 11, 1), TODAY)["days"], -28)
        self.assertIsNone(logic.expiry_status(None, TODAY))
        self.assertEqual(logic.days_until("2026-12-26", TODAY), 27)
        self.assertIsNone(logic.days_until("", TODAY))

    def test_list_warnings_name_the_item(self):
        report = {"id": 1, "name": "备案表.pdf", "text": "报告有效期至：2026年12月20日"}
        fine = {"id": 2, "name": "身份证.jpg", "text": ""}
        state = {"deadline": "2026-12-26", "items": [
            {"label": "CHSI record / online verification report", "files": [report]}, {"label": "ID card", "files": [fine]}]}
        warnings = logic.list_warnings(state, TODAY)
        self.assertEqual([(item["label"], status["state"]) for item, _, status in warnings],
                         [("CHSI record / online verification report", "before_deadline")])
        state["deadline"] = "2026-12-10"
        self.assertEqual(logic.list_warnings(state, TODAY), [])


class ExportTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "src").mkdir()
        self.rows = []
        for index, name in enumerate(("身份证正面.JPG", "证件照.jpg", "a.pdf", "b.pdf"), 1):
            path = self.root / "src" / name
            path.write_bytes(name.encode() * 10)
            self.rows.append({"id": index, "name": name, "ext": path.suffix.lower(), "path": str(path)})
        self.state = {"items": [
            {"number": 1, "label": "ID card, both sides", "files": [self.rows[0]]},
            {"number": 2, "label": "ID photo", "files": [self.rows[1]]},
            {"number": 3, "label": "CHSI record / online verification report", "files": []},
            {"number": 4, "label": "奖状: 校级/省级?", "label_custom": 1, "files": [self.rows[2], self.rows[3]]},
        ]}

    def test_names_follow_the_items(self):
        names = [name for _, name in logic.export_names(self.state, WORDS.get)]
        self.assertEqual(names, ["01_身份证正反面.jpg", "02_证件照.jpg", "04_奖状_ 校级-省级__1.pdf", "04_奖状_ 校级-省级__2.pdf"])
        prefixed = [name for _, name in logic.export_names(self.state, WORDS.get, prefix=" 张三 ")]
        self.assertEqual(prefixed[0], "张三_01_身份证正反面.jpg")
        english = [name for _, name in logic.export_names(self.state)]
        self.assertEqual(english[0], "01_ID card, both sides.jpg")
        many = {"items": [{"number": number, "label": "x", "files": [self.rows[0]] if number == 7 else []} for number in range(1, 101)]}
        self.assertEqual(logic.export_names(many)[0][1], "007_x.jpg")

    def test_safe_filenames(self):
        self.assertEqual(logic.safe_filename("学信网备案表/学籍在线验证报告"), "学信网备案表-学籍在线验证报告")
        self.assertEqual(logic.safe_filename('a<b>c:"d|e?*'), "a_b_c__d_e__")
        self.assertEqual(logic.safe_filename("  ..  "), "file")

    def test_export_copies_and_never_overwrites_or_touches_originals(self):
        before = {row["path"]: (Path(row["path"]).read_bytes(), os.stat(row["path"]).st_mtime_ns) for row in self.rows}
        out = self.root / "out"
        out.mkdir()
        (out / "01_身份证正反面.jpg").write_text("already here")
        written, skipped = logic.export_list(self.state, out, WORDS.get, prefix="")
        self.assertEqual(skipped, [])
        self.assertEqual(sorted(path.name for path in written),
                         sorted(["01_身份证正反面 (2).jpg", "02_证件照.jpg", "04_奖状_ 校级-省级__1.pdf", "04_奖状_ 校级-省级__2.pdf"]))
        self.assertEqual((out / "01_身份证正反面.jpg").read_text(), "already here")
        self.assertEqual((out / "02_证件照.jpg").read_bytes(), Path(self.rows[1]["path"]).read_bytes())
        after = {row["path"]: (Path(row["path"]).read_bytes(), os.stat(row["path"]).st_mtime_ns) for row in self.rows}
        self.assertEqual(before, after)

    def test_unreadable_files_are_skipped_and_the_saved_copy_is_used(self):
        gone = dict(self.rows[1], path=str(self.root / "gone.jpg"))
        kept = dict(self.rows[0], path=str(self.root / "moved.jpg"), archive_path=self.rows[0]["path"])
        state = {"items": [{"number": 1, "label": "a", "label_custom": 1, "files": [kept]},
                           {"number": 2, "label": "b", "label_custom": 1, "files": [gone]}]}
        written, skipped = logic.export_list(state, self.root / "fresh")
        self.assertEqual([path.name for path in written], ["01_a.jpg"])
        self.assertEqual(skipped, [gone])

    def test_ready_rows_lists_each_file_once(self):
        state = {"items": [{"files": [self.rows[0]]}, {"files": [self.rows[0], dict(self.rows[1], missing=1)]}]}
        self.assertEqual([row["id"] for row in logic.ready_rows(state)], [1])


class WordingTests(unittest.TestCase):
    def test_words_do_not_change_the_rest_of_the_app(self):
        tree = ast.parse((ROOT / "i18n.py").read_text(encoding="utf-8"))
        base = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(getattr(target, "id", "") == "ZH" for target in node.targets) and isinstance(node.value, ast.Dict):
                base = {key.value: value.value for key, value in zip(node.value.keys, node.value.values)
                        if isinstance(key, ast.Constant) and isinstance(value, ast.Constant)}
        self.assertGreater(len(base), 100)
        for key, value in WORDS.items():
            if key in base:
                self.assertEqual(base[key], value, key)

    def test_page_strings_are_all_here(self):
        from tests.test_i18n import translated_strings
        import i18n
        for text in translated_strings("page_checklist.py"):
            self.assertIn(text, i18n.ZH, text)


class PageTests(unittest.TestCase):
    """The page inside the real window, on a copy of the study demo."""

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
        self.window = self.ui.ArchiveWindow(demo="study", language_override="zh")
        self.window.setAttribute(self.ui.Qt.WA_DontShowOnScreen, True)
        self.window.resize(1440, 900)
        self.window.show()
        self.app.processEvents()
        self.window.roo_say = MagicMock()
        self.window.select_place("study:checklist")
        self.page = self.window.study_pages["checklist"]
        self.page.fixed_today = TODAY
        self.app.processEvents()

    def tearDown(self):
        from i18n import set_language
        from PySide6.QtCore import QCoreApplication, QEvent
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()
        set_language("en")

    def live(self, widget, kind):
        """Children still on screen, after the ones a refresh replaced are gone."""
        from PySide6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        return widget.findChildren(kind)

    def wait(self, ms):
        from PySide6.QtTest import QTest
        QTest.qWait(ms)

    def cell(self, label):
        item = next(item for item in self.page.state["items"] if item["label"] == label)
        return self.page.card.cells[item["id"]]

    def test_start_view_then_a_card_filled_by_clicks(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        import page_checklist
        self.assertTrue(self.page.isVisible())
        self.assertIs(self.page.stack.currentWidget(), self.page.start)
        self.assertEqual(len(self.page.start.tiles), 6)
        self.page.new_list("civil_review")
        self.app.processEvents()
        self.assertIs(self.page.stack.currentWidget(), self.page.card_scroll)
        self.assertEqual(len(self.page.card.cells), 8)
        self.assertEqual(self.page.state["done"], 0)
        self.assertEqual(self.page.card.title.text(), "考公资格复审")
        self.assertEqual(self.window.result_count.text(), "已备齐 0 / 8")

        id_cell = self.cell("ID card, both sides")
        rows = self.live(id_cell, page_checklist.SuggestionRow)
        self.assertEqual([row.entry["row"]["name"] for row in rows], ["身份证正面.jpg"])
        self.assertIn("身份证", rows[0].why.text())
        QTest.mouseClick(rows[0].use, Qt.LeftButton)
        self.wait(700)
        id_cell = self.cell("ID card, both sides")
        self.assertEqual(self.page.state["done"], 1)
        self.assertTrue(id_cell.stamp_shown, "the stamp stays after it lands")
        self.assertEqual(len(self.live(id_cell, page_checklist.FileChip)), 1)
        self.assertEqual(self.page.card.slots.slots[0], (1, True))
        self.assertIn("还差 7 份", self.page.card.progress.text())

        self.page.set_deadline(dt.date(2026, 12, 26))
        self.assertIn("12 月 26 日截止", self.page.card.deadline.text().replace(" 截止", "截止"))
        self.page.use_suggestion(3)
        self.app.processEvents()
        tags = self.live(self.cell("CHSI record / online verification report"), page_checklist.ExpiryTag)
        self.assertEqual(len(tags), 1)
        self.assertEqual(tags[0].level, "warn")
        self.assertIn("比截止日早 6 天", tags[0].text)
        self.assertTrue(self.page.card.warning.isVisible())
        self.assertIn("学信网备案表", self.page.card.warning.text())

        # Unassigning brings the suggestions back; dismissing hides one.
        chsi = self.cell("CHSI record / online verification report")
        file_id = chsi.item["files"][0]["id"]
        self.page.unassign(chsi.item["id"], file_id)
        self.assertEqual(self.page.state["done"], 1)
        offered = [row.entry["row"]["id"] for row in self.live(self.cell("CHSI record / online verification report"), page_checklist.SuggestionRow)]
        self.assertEqual(offered[0], file_id)
        self.page.dismiss(chsi.item["id"], file_id)
        offered = [row.entry["row"]["id"] for row in self.live(self.cell("CHSI record / online verification report"), page_checklist.SuggestionRow)]
        self.assertNotIn(file_id, offered)

    def test_drop_copy_export_and_the_gold_stamp(self):
        import fun
        fun.set_reduced(True)
        self.page.new_list("civil_review")
        for item in list(self.page.state["items"]):
            if item["label"] in ("Admission ticket", "Application form"):
                self.page.remove_item(item["id"])
        transcript = self.cell("Transcript (stamped)").item
        path = next(row for row in self.page.core.search(limit=500) if row["name"] == "本科成绩单_盖章.pdf")["path"]
        self.page.drop_on(transcript["id"], [path])
        self.assertEqual(self.cell("Transcript (stamped)").item["files"][0]["name"], "本科成绩单_盖章.pdf")
        self.page.drop_on(transcript["id"], [str(self.base / "not-archived.pdf")])
        for index in range(len(self.page.state["items"])):
            if not self.page.state["items"][index]["files"]:
                self.page.use_suggestion(index)
        self.app.processEvents()
        self.assertEqual(self.page.state["done"], self.page.state["total"])
        self.assertTrue(self.page.card.gold_shown)
        self.window.roo_say.assert_called_once()
        self.assertTrue(all(cell.stamp_shown for cell in self.page.card.cells.values()))

        self.assertTrue(self.page.copy_ready())
        self.assertEqual(len(self.app.clipboard().mimeData().urls()), 6)
        self.app.clipboard().clear()  # A clipboard still holding files at exit can crash the offscreen platform.

        out = self.base / "handed-in"
        self.page.card.prefix.setText("张三")
        written = self.page.export(str(out))
        self.assertEqual(sorted(path.name for path in written), [
            "张三_01_身份证正反面.jpg", "张三_02_证件照.jpg", "张三_03_学信网备案表-学籍在线验证报告.pdf",
            "张三_04_在读证明.pdf", "张三_05_本科成绩单（盖章）.pdf", "张三_06_四六级成绩单.pdf"])
        self.assertEqual(self.page.state["prefix"], "张三")

        # Taking a file out takes the gold stamp away again.
        cell = self.cell("ID photo")
        self.page.unassign(cell.item["id"], cell.item["files"][0]["id"])
        self.assertFalse(self.page.card.gold_shown)

    def test_the_celebration_runs_and_settles(self):
        self.page.new_list("course_pack", course="大学物理")
        self.page.remove_item(self.cell("Notes").item["id"])
        for index in range(3):
            self.page.use_suggestion(index)
        self.wait(1400)
        self.assertTrue(self.page.card.gold_shown)
        self.assertEqual(self.page.card.title.text(), "大学物理 复习包")
        self.assertEqual(self.page.card.grab().isNull(), False)

    def test_lists_live_in_the_rail_and_survive_a_new_window(self):
        first = self.page.new_list("job_kit")
        second = self.page.new_list("degree")
        self.assertEqual(len(self.page.rail_cards), 2)
        self.page.select_list(first)
        self.assertEqual(self.page.card.title.text(), "网申证件包")
        self.page.use_suggestion(0)
        self.window.resize(1100, 700)
        self.app.processEvents()
        self.assertTrue(self.page.compact or self.page.width() >= 820)
        again = logic.get_list(self.window.core, first)
        self.assertEqual(again["done"], 1)
        self.assertEqual(logic.get_list(self.window.core, second)["done"], 0)


if __name__ == "__main__":
    unittest.main()
