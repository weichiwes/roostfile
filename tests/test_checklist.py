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


def near(one, other, slack=4):
    """Two colours within a few steps of each other, as antialiased strokes come out."""
    channels = lambda value: [int(value.lstrip("#")[index:index + 2], 16) for index in (0, 2, 4)]
    return bool(one) and all(abs(a - b) <= slack for a, b in zip(channels(one), channels(other)))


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
        with self.core._write_lock, self.core._connect() as db:
            db.execute("DELETE FROM study_checklist_templates")
            db.execute("DELETE FROM study_checklist_hidden")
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
        self.assertTrue(logic.assign_item(self.core, resume, self.files["简历-字节.pdf"]["id"]))
        self.assertTrue(logic.assign_item(self.core, resume, self.files["简历_英文.pdf"]["id"]))
        self.assertFalse(logic.assign_item(self.core, resume, self.files["简历_英文.pdf"]["id"]), "already there")
        self.assertFalse(logic.assign_item(self.core, resume, 999999), "not in the archive")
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
        item = {"check_stamp": True}
        self.assertFalse(logic.needs_missing(item, self.files["本科成绩单_盖章.pdf"]))
        self.assertTrue(logic.needs_missing(item, {"name": "成绩单.pdf"}, "本科生成绩单"))
        self.assertFalse(logic.needs_missing({"check_stamp": False}, {"name": "x.pdf"}))
        self.assertFalse(logic.needs_missing(item, {"name": "transcript stamped.pdf"}))

    def test_dropped_paths_map_to_archive_records(self):
        row = self.files["在读证明.pdf"]
        self.assertEqual(logic.file_ids_for_paths(self.core, [row["path"], "/nowhere/else.pdf"]), [row["id"]])


ROUND_ONE_SCHEMA = """
CREATE TABLE study_checklist_lists (id INTEGER PRIMARY KEY, title TEXT NOT NULL, title_custom INTEGER NOT NULL DEFAULT 0,
    template TEXT NOT NULL DEFAULT 'blank', course TEXT NOT NULL DEFAULT '', deadline TEXT NOT NULL DEFAULT '',
    prefix TEXT NOT NULL DEFAULT '', position INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, completed_at REAL);
CREATE TABLE study_checklist_items (id INTEGER PRIMARY KEY, list_id INTEGER NOT NULL REFERENCES study_checklist_lists(id) ON DELETE CASCADE,
    label TEXT NOT NULL, label_custom INTEGER NOT NULL DEFAULT 0, keywords TEXT NOT NULL DEFAULT '[]', needs TEXT NOT NULL DEFAULT '[]',
    patterns TEXT NOT NULL DEFAULT '[]', position INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
CREATE TABLE study_checklist_files (item_id INTEGER NOT NULL REFERENCES study_checklist_items(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE, added_at REAL NOT NULL, PRIMARY KEY (item_id, file_id));
CREATE TABLE study_checklist_dismissed (item_id INTEGER NOT NULL, file_id INTEGER NOT NULL, PRIMARY KEY (item_id, file_id));
INSERT INTO study_checklist_lists VALUES (1, 'Civil service qualification review', 0, 'civil_review', '', '2026-12-26', '', 1, 0, NULL);
INSERT INTO study_checklist_lists VALUES (2, '大学物理 复习包', 1, 'course_pack', '大学物理', '', '', 2, 0, NULL);
INSERT INTO study_checklist_items VALUES (1, 1, 'ID card, both sides', 0, '["身份证"]', '[]', '[]', 1, 0);
INSERT INTO study_checklist_items VALUES (2, 1, 'Transcript (stamped)', 0, '["成绩单"]', '["盖章", "stamp"]', '[]', 2, 0);
INSERT INTO study_checklist_items VALUES (3, 2, 'Lecture slides', 0, '["课件"]', '[]', '["第\\\\s*\\\\d+\\\\s*[周章讲节课]"]', 1, 0);
"""


class MigrationTests(unittest.TestCase):
    def test_round_one_lists_still_open_after_the_upgrade(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            core = ArchiveCore(folder)  # Opening already prepares the tables; start again from the old shape.
            with core._write_lock, core._connect() as db:
                for table in ("study_checklist_dismissed", "study_checklist_files", "study_checklist_items", "study_checklist_lists",
                              "study_checklist_templates", "study_checklist_hidden"):
                    db.execute(f"DROP TABLE IF EXISTS {table}")
                db.executescript(ROUND_ONE_SCHEMA)
            logic._ready.discard(str(core.db_path))
            logic.ensure_schema(core)
            civil = logic.get_list(core, 1)
            self.assertEqual([item["label"] for item in civil["items"]], ["ID card, both sides", "Transcript (stamped)"])
            self.assertEqual([item["check_stamp"] for item in civil["items"]], [0, 1], "the old stamp words became the toggle")
            self.assertEqual([item["check_validity"] for item in civil["items"]], [1, 1])
            self.assertEqual(civil["items"][0]["note"], "")
            self.assertEqual(civil["deadline"], "2026-12-26")
            course = logic.get_list(core, 2)
            self.assertEqual(course["exam"], 1)
            self.assertEqual(course["items"][0]["patterns"], [r"第\s*\d+\s*[周章讲节课]"])
            logic._ready.discard(str(core.db_path))
            logic.ensure_schema(core)  # Running it again changes nothing.
            self.assertEqual(logic.get_list(core, 1)["items"][1]["check_stamp"], 1)


class TemplateStoreTests(ArchiveFixture):
    def test_a_shipped_template_can_be_edited_and_restored(self):
        template = logic.get_template(self.core, "civil_review")
        self.assertFalse(template["overridden"])
        made_before = logic.create_list(self.core, "civil_review")
        template["year"] = "2027"
        template["note"] = "某省 2027 公告第 12 条"
        template["items"][2] = dict(template["items"][2], label="证件照（蓝底）", note="JPG ≤200KB 蓝底", custom=True)
        template["items"].append({"label": "政审表", "note": "复印件 2 份", "custom": True, "keywords": ["政审"]})
        self.assertEqual(logic.save_template(self.core, template), "civil_review")
        edited = logic.get_template(self.core, "civil_review")
        self.assertTrue(edited["overridden"])
        self.assertEqual((edited["year"], len(edited["items"])), ("2027", 9))
        self.assertEqual(logic.template_title(edited, WORDS.get), "考公资格复审", "an unchanged name still follows the language")
        made_after = logic.get_list(self.core, logic.create_list(self.core, "civil_review"))
        self.assertEqual(made_after["total"], 9)
        self.assertEqual(made_after["items"][2]["note"], "JPG ≤200KB 蓝底")
        self.assertEqual(logic.display_label(made_after["items"][2], WORDS.get), "证件照（蓝底）")
        self.assertEqual(logic.display_note(made_after["items"][4], WORDS.get), "一般要近 3 个月内开具")
        self.assertEqual(logic.get_list(self.core, made_before)["total"], 8, "lists made earlier stay as they were")
        logic.restore_default(self.core, "civil_review")
        restored = logic.get_template(self.core, "civil_review")
        self.assertFalse(restored["overridden"])
        self.assertEqual(len(restored["items"]), 8)
        self.assertEqual(logic.get_list(self.core, made_after["id"])["total"], 9, "restoring a template leaves lists alone")

    def test_a_shipped_template_can_be_hidden_and_shown_again(self):
        logic.set_hidden(self.core, "degree", True)
        shown = [entry["ref"] for entry in logic.templates(self.core, include_hidden=False)]
        self.assertNotIn("degree", shown)
        everything = {entry["ref"]: entry for entry in logic.templates(self.core)}
        self.assertTrue(everything["degree"]["hidden"])
        logic.set_hidden(self.core, "degree", False)
        self.assertIn("degree", [entry["ref"] for entry in logic.templates(self.core, include_hidden=False)])

    def test_own_templates_come_first_and_can_be_renamed_and_deleted(self):
        ref = logic.save_template(self.core, {"name": "某国企网申 2027", "year": "2027", "items": [
            {"label": "简历（中文）", "note": "PDF，1 页", "keywords": ["简历"]}, {"label": "成绩单", "check_stamp": True}]})
        self.assertTrue(ref.startswith("own:"))
        self.assertEqual(logic.templates(self.core)[0]["ref"], ref)
        template = logic.get_template(self.core, ref)
        template["name"] = "某国企网申（秋招）"
        self.assertEqual(logic.save_template(self.core, template), ref)
        list_id = logic.create_list(self.core, ref)
        state = logic.get_list(self.core, list_id)
        self.assertEqual(logic.display_title(state, WORDS.get), "某国企网申（秋招）")
        self.assertEqual([item["check_stamp"] for item in state["items"]], [0, 1])
        logic.delete_template(self.core, ref)
        self.assertIsNone(logic.get_template(self.core, ref))
        self.assertEqual(logic.get_list(self.core, list_id)["total"], 2)
        logic.delete_template(self.core, "civil_review")  # Shipped templates are hidden, never deleted.
        self.assertIsNotNone(logic.get_template(self.core, "civil_review"))

    def test_a_list_with_its_changes_becomes_a_template(self):
        list_id = logic.create_list(self.core, "civil_review", deadline="2026-12-26")
        items = logic.get_list(self.core, list_id)["items"]
        logic.update_item(self.core, items[0]["id"], "身份证（正反面在一页）", "复印件 2 份", ["身份证", "ID card", " 身份证 "], True, False)
        logic.update_item(self.core, items[1]["id"], items[1]["label"], items[1]["note"], items[1]["keywords"], False, False, custom=False)
        logic.move_item(self.core, items[7]["id"], 0)
        logic.remove_item(self.core, items[6]["id"])
        state = logic.get_list(self.core, list_id)
        self.assertEqual(state["items"][0]["label"], "Application form")
        self.assertEqual(state["items"][1]["keywords"], ["身份证", "ID card"])
        ref = logic.template_from_list(self.core, list_id, WORDS.get)
        template = logic.get_template(self.core, ref)
        self.assertEqual(template["name"], "考公资格复审 (2)", "a clash gets a number")
        self.assertEqual([entry["label"] for entry in template["items"]][:2], ["Application form", "身份证（正反面在一页）"])
        self.assertEqual(template["items"][1]["note"], "复印件 2 份")
        self.assertFalse(template["items"][2]["check_validity"])
        self.assertEqual(template["deadline"], "2026-12-26")
        self.assertEqual(len(template["items"]), 7)

    def test_a_template_deadline_is_a_date_or_days_from_today(self):
        fixed = logic.save_template(self.core, {"name": "固定", "deadline": "2027-03-14", "items": []})
        relative = logic.save_template(self.core, {"name": "相对", "deadline_days": 10, "items": []})
        self.assertEqual(logic.get_list(self.core, logic.create_list(self.core, fixed))["deadline"], "2027-03-14")
        self.assertEqual(logic.get_list(self.core, logic.create_list(self.core, relative, today=TODAY))["deadline"], "2026-12-09")
        self.assertEqual(logic.get_list(self.core, logic.create_list(self.core, relative, deadline=dt.date(2027, 1, 1)))["deadline"], "2027-01-01")

    def test_the_course_pack_still_asks_for_a_course(self):
        self.assertTrue(logic.get_template(self.core, "course_pack")["asks_course"])
        state = logic.get_list(self.core, logic.create_list(self.core, "course_pack", title="大学物理 复习包", course="大学物理"))
        self.assertEqual(state["exam"], 1)
        self.assertEqual(state["items"][0]["patterns"][0], r"第\s*\d+\s*[周章讲节课]")

    def test_item_order_and_edits(self):
        list_id = logic.create_list(self.core, "course_pack", course="大学物理")
        items = logic.get_list(self.core, list_id)["items"]
        logic.move_item(self.core, items[0]["id"], 99)
        self.assertEqual([item["label"] for item in logic.get_list(self.core, list_id)["items"]],
                         ["Past papers", "Exam scope", "Notes", "Lecture slides"])
        logic.update_item(self.core, items[3]["id"], "手写笔记", "拍照也行", ["笔记"] + [f"w{n}" for n in range(60)], False, False)
        item = logic.get_list(self.core, list_id)["items"][2]
        self.assertEqual((item["label"], item["note"], item["label_custom"]), ("手写笔记", "拍照也行", 1))
        self.assertEqual(len(item["keywords"]), logic.LIMITS["keywords"])
        self.assertEqual(item["check_validity"], 0)


class TemplateFileTests(ArchiveFixture):
    def setUp(self):
        super().setUp()
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)

    def write(self, data, name="t.checklist.json"):
        path = self.dir / name
        path.write_text(data if isinstance(data, str) else __import__("json").dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def good(self, **changes):
        data = {"roostfile": "checklist-template", "format": 1, "name": "考公资格复审（某省 2027）", "year": "2027",
                "note": "来源：某省 2027 年公告", "made": "2026-11-29", "deadline": "2027-03-20",
                "items": [{"label": "身份证正反面", "note": "复印在一页", "keywords": ["身份证"], "check_validity": False, "check_stamp": False},
                          {"label": "本科成绩单", "note": "", "keywords": ["成绩单"], "check_validity": True, "check_stamp": True}]}
        data.update(changes)
        return data

    def test_round_trip(self):
        import json
        path = logic.export_template(logic.get_template(self.core, "civil_review"), self.dir, WORDS.get, TODAY)
        self.assertEqual(path.name, "考公资格复审.checklist.json")
        again = logic.export_template(logic.get_template(self.core, "civil_review"), self.dir, WORDS.get, TODAY)
        self.assertEqual(again.name, "考公资格复审 (2).checklist.json", "never overwrites")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((data["roostfile"], data["format"], data["made"]), ("checklist-template", 1, "2026-11-29"))
        self.assertEqual(data["items"][0]["label"], "身份证正反面")
        self.assertEqual(data["items"][4]["note"], "一般要近 3 个月内开具")
        self.assertTrue(data["items"][5]["check_stamp"])
        self.assertNotIn("patterns", data["items"][0])
        ref = logic.import_template(self.core, path, WORDS.get)
        imported = logic.get_template(self.core, ref)
        self.assertEqual(imported["name"], "考公资格复审 (2)")
        self.assertEqual([entry["label"] for entry in imported["items"]], [entry["label"] for entry in data["items"]])
        self.assertEqual([entry["keywords"] for entry in imported["items"]], [entry["keywords"] for entry in data["items"]])
        self.assertEqual([entry["check_stamp"] for entry in imported["items"]], [entry["check_stamp"] for entry in data["items"]])
        course = logic.export_template(logic.get_template(self.core, "course_pack"), self.dir, WORDS.get, TODAY)
        self.assertTrue(logic.get_template(self.core, logic.import_template(self.core, course, WORDS.get))["asks_course"])

    def test_an_imported_template_makes_a_list(self):
        ref = logic.import_template(self.core, self.write(self.good()), WORDS.get)
        template = logic.get_template(self.core, ref)
        self.assertEqual((template["name"], template["year"], template["deadline"]), ("考公资格复审（某省 2027）", "2027", "2027-03-20"))
        state = logic.get_list(self.core, logic.create_list(self.core, ref))
        self.assertEqual(state["deadline"], "2027-03-20")
        self.assertEqual([(item["label"], item["note"], item["check_validity"], item["check_stamp"]) for item in state["items"]],
                         [("身份证正反面", "复印在一页", 0, 0), ("本科成绩单", "", 1, 1)])
        self.assertEqual(logic.import_template(self.core, self.write(self.good()), WORDS.get), "own:%d" % (int(ref[4:]) + 1))
        self.assertEqual(logic.templates(self.core)[0]["name"], "考公资格复审（某省 2027） (2)")

    def test_bad_files_are_refused_with_a_reason_and_change_nothing(self):
        many = [{"label": f"第 {n} 项"} for n in range(101)]
        cases = {
            "not json": ("{oops", "not valid JSON"),
            "list": ("[1, 2]", "not valid JSON"),
            "route": (self.good(roostfile="route-template"), "route-template"),
            "missing kind": (self.good(roostfile=None), "not a checklist template"),
            "format": (self.good(format=2), "format 2"),
            "format text": (self.good(format="1"), "format 1"),
            "no name": (self.good(name="  "), "needs a name"),
            "name type": (self.good(name=7), "name must be text"),
            "huge name": (self.good(name="名" * 81), "name is longer than 80"),
            "huge note": (self.good(note="注" * 301), "note is longer than 300"),
            "items type": (self.good(items={"label": "x"}), "must be a list"),
            "too many": (self.good(items=many), "at most 100 items"),
            "item type": (self.good(items=["身份证"]), "Item 1 is not an item"),
            "no label": (self.good(items=[{"note": "x"}]), "Item 1 needs a label"),
            "huge label": (self.good(items=[{"label": "x" * 81}]), "Item 1: label is longer than 80"),
            "huge item note": (self.good(items=[{"label": "x", "note": "x" * 301}]), "Item 1: note is longer than 300"),
            "keyword type": (self.good(items=[{"label": "x", "keywords": "身份证"}]), "list of words"),
            "huge keyword": (self.good(items=[{"label": "x", "keywords": ["k" * 31]}]), "keyword is longer than 30"),
            "too many keywords": (self.good(items=[{"label": "x", "keywords": [f"k{n}" for n in range(41)]}]), "more than 40 keywords"),
            "flag type": (self.good(items=[{"label": "x", "check_stamp": "yes"}]), "check_stamp must be true or false"),
        }
        before = len(logic.templates(self.core))
        for name, (data, reason) in cases.items():
            with self.subTest(name):
                with self.assertRaises(logic.TemplateError) as caught:
                    logic.import_template(self.core, self.write(data), WORDS.get)
                self.assertIn(reason, str(caught.exception))
                self.assertIn(caught.exception.message, WORDS, "the reason can be shown in Chinese")
        big = self.dir / "big.checklist.json"
        big.write_bytes(b" " * (logic.MAX_FILE_BYTES + 1))
        with self.assertRaises(logic.TemplateError):
            logic.import_template(self.core, big)
        with self.assertRaises(logic.TemplateError):
            logic.import_template(self.core, self.dir / "missing.json")
        self.assertEqual(len(logic.templates(self.core)), before)

    def test_bad_dates_are_dropped_not_refused(self):
        for value in ("2027-02-30", "next spring", 20270320, "2027/03/20"):
            with self.subTest(value=value):
                template = logic.parse_template(self.good(deadline=value))
                self.assertEqual(template["deadline"], "")
        self.assertEqual(logic.parse_template(self.good(year=2027))["year"], "2027")
        self.assertEqual(logic.parse_template(self.good(deadline_days=7, deadline=""))["deadline_days"], 7)
        self.assertIsNone(logic.parse_template(self.good(deadline_days=-3))["deadline_days"])

    def test_every_reason_has_chinese(self):
        for message in logic.ERRORS:
            self.assertIn(message, WORDS)


class OtherAppsTests(ArchiveFixture):
    """Markdown for note apps, and the plain functions AI tools call."""

    def civil(self):
        list_id = logic.create_list(self.core, "civil_review", deadline="2026-12-26")
        state = logic.get_list(self.core, list_id)
        by_label = {item["label"]: item for item in state["items"]}
        logic.assign_item(self.core, by_label["ID card, both sides"]["id"], self.files["身份证正面.jpg"]["id"])
        logic.assign_item(self.core, by_label["CHSI record / online verification report"]["id"], self.files["学信网学历电子注册备案表.pdf"]["id"])
        logic.assign_item(self.core, by_label["Transcript (stamped)"]["id"], self.files["本科成绩单_盖章.pdf"]["id"])
        return list_id

    def test_markdown_task_list(self):
        state = logic.get_list(self.core, self.civil())
        text = logic.markdown(state, WORDS.get, TODAY)
        lines = text.splitlines()
        self.assertEqual(lines[0], "# 考公资格复审")
        self.assertIn("- 截止：2026-12-26（还有 27 天）", lines)
        self.assertIn("- 进度：已备齐 3 / 8", lines)
        self.assertIn("- [x] 身份证正反面 — 身份证正面.jpg", lines)
        self.assertIn("- [x] 学信网备案表/学籍在线验证报告 — 学信网学历电子注册备案表.pdf"
                      "（要求：确认交材料当天仍在有效期内；有效期至 2026-12-20；截止前会过期）", lines)
        self.assertIn("- [x] 本科成绩单（盖章） — 本科成绩单\\_盖章.pdf（要求：教务处盖章）", lines)
        self.assertIn("- [ ] 在读证明 — 还差（要求：一般要近 3 个月内开具）", lines)
        self.assertIn("- [ ] 准考证 — 还差", lines)
        self.assertEqual(sum(line.startswith("- [") for line in lines), 8)
        english = logic.markdown(state, lambda text: text, TODAY)
        self.assertIn("- Deadline: 2026-12-26 (27 days left)", english)
        self.assertIn("- [ ] Admission ticket — still missing", english)

    def test_markdown_escaping(self):
        list_id = logic.create_list(self.core, "blank", title="#1 [重要] *面试* 材料")
        logic.add_item(self.core, list_id, "1. 简历 | 中英文 <PDF>", note="`最新` 版\n两页以内")
        state = logic.get_list(self.core, list_id)
        state["items"][0]["files"] = [{"id": 1, "name": "简历_v2 [final].pdf", "text": ""}]
        lines = logic.markdown(state, WORDS.get, TODAY).splitlines()
        self.assertEqual(lines[0], r"# \#1 \[重要\] \*面试\* 材料")
        self.assertEqual(lines[2], "- 进度：已备齐 0 / 1")
        self.assertEqual(lines[4], r"- [x] 1\. 简历 \| 中英文 \<PDF\> — 简历\_v2 \[final\].pdf（要求：\`最新\` 版 两页以内）")
        self.assertNotIn("截止", "\n".join(lines))

    def test_markdown_export_never_overwrites(self):
        state = logic.get_list(self.core, self.civil())
        with tempfile.TemporaryDirectory() as folder:
            first = logic.export_markdown(state, folder, WORDS.get, TODAY)
            second = logic.export_markdown(state, folder, WORDS.get, TODAY)
            self.assertEqual((first.name, second.name), ("考公资格复审.md", "考公资格复审 (2).md"))
            self.assertEqual(first.read_text(encoding="utf-8"), logic.markdown(state, WORDS.get, TODAY))

    def test_status_for_ai_tools(self):
        list_id = self.civil()
        found = logic.status(self.core, TODAY, WORDS.get)
        self.assertEqual(len(found), 1)
        entry = found[0]
        self.assertEqual((entry["id"], entry["name"], entry["deadline"], entry["days_left"]), (list_id, "考公资格复审", "2026-12-26", 27))
        self.assertEqual((entry["ready"], entry["total"]), (3, 8))
        self.assertEqual(entry["missing"], ["准考证", "证件照", "在读证明", "四六级成绩单", "报名登记表"])
        self.assertEqual(entry["expiring"], [{"label": "学信网备案表/学籍在线验证报告", "date": "2026-12-20",
                                              "file": "学信网学历电子注册备案表.pdf",
                                              "file_id": self.files["学信网学历电子注册备案表.pdf"]["id"], "expired": False,
                                              "state": "before_deadline"}])
        import json
        json.dumps(found, ensure_ascii=False)  # Plain data, ready for an MCP reply.
        self.assertEqual(logic.status(self.core, dt.date(2027, 1, 1), WORDS.get)[0]["expiring"][0]["expired"], True)
        english = logic.status(self.core, TODAY, lambda text: text)[0]
        self.assertEqual(english["missing"][0], "Admission ticket")

    def test_assign_by_label_number_or_id(self):
        list_id = self.civil()
        photo = self.files["证件照_蓝底.jpg"]["id"]
        done = logic.assign(self.core, list_id, "证件照", photo, WORDS.get)
        self.assertEqual((done["label"], done["added"], done["ready"], done["total"]), ("证件照", True, 4, 8))
        self.assertFalse(logic.assign(self.core, list_id, "ID photo", photo, WORDS.get)["added"], "English label, already there")
        enrol = self.files["在读证明.pdf"]["id"]
        self.assertEqual(logic.assign(self.core, list_id, 5, enrol, WORDS.get)["label"], "在读证明", "item number 5")
        item_id = logic.get_list(self.core, list_id)["items"][6]["id"]
        self.assertEqual(logic.assign(self.core, list_id, item_id, self.files["大学英语四六级成绩单.pdf"]["id"], WORDS.get)["label"], "四六级成绩单")
        self.assertEqual(logic.assign(self.core, list_id, "报名登记", self.files["简历终版.pdf"]["id"], WORDS.get)["label"], "报名登记表")
        with self.assertRaises(LookupError):
            logic.assign(self.core, 999, "证件照", photo)
        with self.assertRaises(LookupError):
            logic.assign(self.core, list_id, "毕业证", photo, WORDS.get)
        with self.assertRaises(LookupError):
            logic.assign(self.core, list_id, "证件照", 999999, WORDS.get)
        with self.assertRaises(ValueError):
            logic.assign(self.core, list_id, "", photo)
        with self.assertRaises(ValueError):
            logic.assign(self.core, "one", "证件照", photo)
        with self.assertRaises(ValueError):
            logic.assign(self.core, list_id, "成绩单", photo, WORDS.get)  # The transcript and the CET report both say it.
        self.assertEqual(logic.status(self.core, TODAY, WORDS.get)[0]["missing"], ["准考证"])

    def test_markdown_words_have_chinese(self):
        for text in logic.MARKDOWN_WORDS:
            self.assertIn(text, WORDS)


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
        self.window.open_module("checklist")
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
        self.assertIs(self.page.stack.currentWidget(), self.page.start_scroll)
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
        self.assertEqual(self.page.card.progress.text(), "已备齐 1 / 8")
        self.assertEqual(self.page.card.progress.toolTip(), "还差 7 份")

        self.page.set_deadline(dt.date(2026, 12, 26))
        self.assertIn("12 月 26 日截止", self.page.card.deadline.text().replace(" 截止", "截止"))
        self.page.use_suggestion(3)
        self.app.processEvents()
        tags = self.live(self.cell("CHSI record / online verification report"), page_checklist.ExpiryTag)
        self.assertEqual(len(tags), 1)
        self.assertEqual(tags[0].level, "warn")
        self.assertIn("比截止日早 6 天", tags[0].text)
        self.assertTrue(self.page.card.warning.isVisible())
        hints = self.page.card.hints
        self.assertEqual(len(hints), 1)
        self.assertEqual((hints[0].pill.text(), hints[0].level), ("截止前会过期", "warn"))
        self.assertIn("学信网备案表", hints[0].sentence.text())
        self.assertIn("交之前记得重新开一份", hints[0].sentence.text())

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
        written = self.page.export(str(out), prefix="张三")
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

    def later(self, action, ms=60):
        """Acts on a dialog once its exec() is running, the way a person would."""
        from PySide6.QtCore import QTimer
        QTimer.singleShot(ms, action)

    def test_the_item_editor(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        import page_checklist
        self.page.new_list("civil_review")
        transcript = self.cell("Transcript (stamped)").item

        def edit():
            editor = self.page.editor
            self.assertEqual(editor.label.text(), "本科成绩单（盖章）")
            self.assertEqual(editor.note.text(), "教务处盖章")
            self.assertTrue(editor.stamp.isChecked())
            editor.note.setText("教务处盖章，复印件 2 份")
            editor.keywords.entry.setText("成绩证明")
            QTest.keyClick(editor.keywords.entry, Qt.Key_Return)
            editor.keywords.entry.textEdited.emit("学业成绩，")
            editor.keywords.remove("成绩表")
            editor.validity.setChecked(False)
            editor.accept()

        self.later(edit)
        value = self.page.edit_item(transcript["id"])
        self.assertTrue(value["custom"])
        item = self.cell("本科成绩单（盖章）").item  # Changed, so now the person's own words.
        self.assertEqual(item["note"], "教务处盖章，复印件 2 份")
        self.assertEqual(item["keywords"], ["成绩单", "本科成绩", "transcript", "成绩证明", "学业成绩"])
        self.assertEqual((item["check_validity"], item["check_stamp"]), (0, 1))
        cell = self.cell("本科成绩单（盖章）")
        self.assertEqual(cell.note.text(), "教务处盖章，复印件 2 份")
        self.assertFalse(cell.note.isHidden())

        # Leaving a shipped label alone keeps it shipped, so it still follows the language.
        photo = self.cell("ID photo").item
        self.later(lambda: self.page.editor.accept())
        self.assertFalse(self.page.edit_item(photo["id"])["custom"])
        self.assertEqual(self.cell("ID photo").item["label_custom"], 0)

        # Reordering: the menu's move, and dragging one slot onto another.
        self.page.move_item(photo["id"], 0)
        self.assertEqual(self.page.state["items"][0]["label"], "ID photo")
        from PySide6.QtCore import QByteArray, QMimeData, QPointF
        from PySide6.QtGui import QDropEvent
        mime = QMimeData()
        mime.setData(page_checklist.ITEM_MIME, QByteArray(str(photo["id"]).encode()))
        target = self.page.card.cells[self.page.state["items"][3]["id"]]
        target.dropEvent(QDropEvent(QPointF(20, 20), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        self.wait(30)
        self.assertEqual(self.page.state["items"][3]["label"], "ID photo")

    def test_the_template_editor_and_manager(self):
        import page_checklist

        def edit():
            editor = self.page.editor
            self.assertIn("改模板不会影响已经建好的清单", " ".join(label.text() for label in editor.findChildren(page_checklist.QLabel)))
            self.assertEqual(editor.list.count(), 8)
            editor.year.setText("2027")
            editor.list.setCurrentRow(7)
            editor.shift(-1)
            editor.items.append({"label": "政审表", "note": "复印件 2 份", "custom": True, "keywords": ["政审"],
                                 "check_validity": True, "check_stamp": True})
            editor.fill()
            editor.mode.setCurrentIndex(2)
            editor.days.setValue(21)
            editor.accept()

        self.later(edit)
        self.assertEqual(self.page.edit_template("civil_review"), "civil_review")
        template = logic.get_template(self.window.core, "civil_review")
        self.assertTrue(template["overridden"])
        self.assertEqual(template["year"], "2027")
        self.assertEqual([entry["label"] for entry in template["items"]][6:], ["Application form", "CET-4/6 score report", "政审表"])
        self.assertEqual(template["deadline_days"], 21)
        self.assertFalse(template["name_custom"])

        def manage():
            manager = self.page.manager
            rows = manager.findChildren(page_checklist.TemplateRow)
            self.assertEqual(len(rows), 6)
            manager.run(self.page.hide_template, "degree", True)
            manager.run(self.page.restore_template, "civil_review")
            manager.accept()

        self.later(manage)
        self.page.manage_templates()
        self.assertFalse(logic.get_template(self.window.core, "civil_review")["overridden"])
        names = [tile.template["ref"] for tile in self.page.start.tiles]
        self.assertNotIn("degree", names)
        self.assertEqual(len(names), 5)

    def test_import_through_the_page_and_a_list_from_it(self):
        import json
        import page_checklist
        from PySide6.QtCore import QMimeData, QPointF, QUrl, Qt
        from PySide6.QtGui import QDropEvent
        good = self.base / "某省考 2027.checklist.json"
        good.write_text(json.dumps({"roostfile": "checklist-template", "format": 1, "name": "某省考 2027 复审", "year": "2027",
                                    "note": "来源：某省 2027 年公告", "items": [
                                        {"label": "身份证正反面", "note": "复印在一页", "keywords": ["身份证"]},
                                        {"label": "学信网备案表", "note": "有效期覆盖复审当天", "keywords": ["学信网"], "check_validity": True}]},
                                   ensure_ascii=False), encoding="utf-8")
        bad = self.base / "坏的.checklist.json"
        bad.write_text('{"roostfile": "route-template", "format": 1}', encoding="utf-8")
        with patch.object(page_checklist.QMessageBox, "warning") as warned:
            self.assertEqual(self.page.import_templates([str(bad)]), [])
            warned.assert_called_once()
            self.assertIn("route-template", warned.call_args[0][2])
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(good))])
        self.page.dropEvent(QDropEvent(QPointF(40, 40), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
        self.wait(50)
        first = self.page.start.tiles[0].template
        self.assertEqual(first["name"], "某省考 2027 复审")
        self.assertEqual(len(self.page.start.tiles), 7)
        self.page.new_list(first["ref"])
        self.assertEqual(self.page.card.title.text(), "某省考 2027 复审")
        cell = self.cell("学信网备案表")
        self.assertEqual(cell.note.text(), "有效期覆盖复审当天")
        self.assertEqual(self.live(cell, page_checklist.SuggestionRow)[0].entry["row"]["name"], "学信网学历电子注册备案表.pdf")
        exported = self.page.export_template(first["ref"], folder=str(self.base / "out"))
        self.assertEqual(exported.name, "某省考 2027 复审.checklist.json")
        saved = self.page.save_list_as_template.__func__  # The list menu's "Save as template", without its editor.
        with patch.object(self.page, "edit_template"):
            ref = saved(self.page)
        self.assertEqual(logic.get_template(self.window.core, ref)["name"], "某省考 2027 复审 (2)")

    def test_waiting_slots_stand_out_and_done_ones_step_back(self):
        import theme
        import page_checklist
        from PySide6.QtWidgets import QPushButton
        saved = self.window.config.get("appearance")

        def restore():
            theme.use("dark")
            if saved is None:
                self.window.config.pop("appearance", None)
            else:
                self.window.config["appearance"] = saved
            self.window.save_config()

        self.addCleanup(restore)
        import fun
        fun.set_reduced(True)  # No fade-in, so the picture is the slot itself.
        self.page.new_list("civil_review")
        self.page.use_suggestion(0)
        for mode, palette in (("light", theme.LIGHT), ("dark", theme.DARK)):
            self.window.set_appearance(mode)
            self.app.processEvents()
            done, waiting = self.cell("ID card, both sides"), self.cell("Admission ticket")
            for cell, wanted in ((done, page_checklist.done_fill()), (waiting, page_checklist.todo_fill())):
                picture = cell.grab().toImage()
                with self.subTest(mode=mode, filled=bool(cell.item["files"])):
                    got = picture.pixelColor(picture.width() // 2, picture.height() - 10).name()
                    self.assertTrue(near(got, wanted), (got, wanted))
            self.assertEqual(page_checklist.todo_fill(), palette["CARD"] if mode == "light" else palette["RAISED_HOVER"])
            self.assertEqual(page_checklist.done_fill(), palette["BG"] if mode == "light" else palette["CARD"])
        # A waiting slot offers a real button to go and find its file.
        self.assertEqual(self.cell("Admission ticket").find.objectName(), "button")
        # The whole card has one primary button: copying what is ready.
        primaries = [button for button in self.page.card.findChildren(QPushButton)
                     if button.objectName() == "primary" and button.isVisibleTo(self.page.card)]
        self.assertEqual(primaries, [self.page.card.copy])
        # The header's progress is one segment per item, not a second row of numbers.
        self.assertEqual(len(self.page.card.slots.slots), 8)
        self.assertIsInstance(self.page.card.slots, page_checklist.SegmentBar)
        self.assertNotIn("01", self.page.card.progress.text())

    def test_a_filled_slot_keeps_open_on_the_chip_and_the_rest_in_its_menu(self):
        import page_checklist
        from PySide6.QtWidgets import QPushButton
        self.page.new_list("civil_review")
        self.page.use_suggestion(0)
        cell = self.cell("ID card, both sides")
        chip = [chip for chip in self.live(cell, page_checklist.FileChip) if not chip.isHidden()][0]
        self.assertEqual([button.text() for button in chip.findChildren(QPushButton)], ["打开"])
        self.window.open_file = MagicMock()
        chip.open.click()
        self.window.open_file.assert_called_once_with(cell.item["files"][0]["id"])
        menu = cell.build_menu()
        texts = [action.text() for action in menu.actions()]
        self.assertIn("显示位置", texts)
        self.assertIn("从这一项移除", texts)
        file_id = cell.item["files"][0]["id"]
        self.window.reveal_file = MagicMock()
        next(action for action in menu.actions() if action.text() == "显示位置").trigger()
        self.window.reveal_file.assert_called_once_with(file_id)
        next(action for action in menu.actions() if action.text() == "从这一项移除").trigger()
        menu.deleteLater()
        self.assertEqual(self.cell("ID card, both sides").item["files"], [])
        # With two files in one slot, each gets its own submenu under its name.
        self.page.use_suggestion(0)
        cell = self.cell("ID card, both sides")
        other = next(row for row in self.page.core.search(limit=500) if row["name"] == "证件照_蓝底.jpg")
        self.page.assign(cell.item["id"], other["id"])
        menu = self.cell("ID card, both sides").build_menu()
        self.assertEqual([action.menu().title() for action in menu.actions() if action.menu()], ["身份证正面.jpg", "证件照_蓝底.jpg"])
        menu.deleteLater()

    def test_the_name_prefix_is_asked_for_when_exporting(self):
        import page_checklist
        self.page.new_list("civil_review")
        self.page.use_suggestion(0)
        self.assertFalse(hasattr(self.page.card, "prefix"), "the prefix field lives in the export dialog")
        out = self.base / "exported"

        def fill():
            dialog = self.page.export_dialog
            self.assertEqual(dialog.field.text(), "")
            dialog.field.setText("李四")
            self.assertIn("李四_01_身份证正反面.jpg", dialog.example.text())
            dialog.go.click()

        self.later(fill)
        with patch.object(page_checklist.QFileDialog, "getExistingDirectory", return_value=str(out)) as chosen:
            written = self.page.export()
        chosen.assert_called_once()
        self.assertEqual([path.name for path in written], ["李四_01_身份证正反面.jpg"])
        self.assertEqual(self.page.state["prefix"], "李四")
        self.assertIsNone(self.page.export_dialog)

        def check_and_cancel():
            self.assertEqual(self.page.export_dialog.field.text(), "李四", "the prefix is remembered for next time")
            self.page.export_dialog.reject()

        self.later(check_and_cancel)
        with patch.object(page_checklist.QFileDialog, "getExistingDirectory") as chosen:
            self.assertIsNone(self.page.export())
        chosen.assert_not_called()

    def test_markdown_copy_and_export(self):
        self.page.new_list("civil_review")
        self.page.set_deadline(dt.date(2026, 12, 26))
        self.page.use_suggestion(0)
        text = self.page.copy_markdown()
        self.assertEqual(self.app.clipboard().text(), text)
        self.assertTrue(text.startswith("# 考公资格复审\n"))
        self.assertIn("- [x] 身份证正反面 — 身份证正面.jpg", text)
        self.app.clipboard().clear()
        out = self.base / "notes"
        first = self.page.export_markdown(str(out))
        second = self.page.export_markdown(str(out))
        self.assertEqual((first.name, second.name), ("考公资格复审.md", "考公资格复审 (2).md"))
        self.assertEqual(first.read_text(encoding="utf-8"), text)

    def test_the_page_follows_a_switch_to_light_and_back(self):
        import theme
        import page_checklist
        saved = self.window.config.get("appearance")

        def restore():
            theme.use("dark")
            if saved is None:
                self.window.config.pop("appearance", None)
            else:
                self.window.config["appearance"] = saved
            self.window.save_config()

        self.addCleanup(restore)
        self.window.set_appearance("dark")
        self.page.new_list("civil_review")
        self.page.use_suggestion(0)
        self.app.processEvents()

        def looks():
            cell = self.cell("ID card, both sides")
            chip = [chip for chip in self.live(cell, page_checklist.FileChip) if not chip.isHidden()][0]
            icon = self.page.card.export.icon().pixmap(16, 16).toImage()
            inked = [icon.pixelColor(x, y) for x in range(icon.width()) for y in range(icon.height()) if icon.pixelColor(x, y).alpha() > 200]
            return cell.title.styleSheet(), chip.name.styleSheet(), self.page.card.kicker.styleSheet(), inked[0].name() if inked else ""

        title, name, kicker, ink = looks()
        self.assertIn(theme.DARK["TEXT"], title)
        self.assertIn(theme.DARK["TEXT"], name)
        self.window.set_appearance("light")
        self.app.processEvents()
        self.assertTrue(theme.is_light())
        title, name, kicker, ink = looks()
        self.assertIn(theme.LIGHT["TEXT"], title, "cell titles must not stay pale on paper")
        self.assertIn(theme.LIGHT["TEXT"], name)
        self.assertIn(theme.LIGHT["TEXT_3"], kicker)
        self.assertTrue(near(ink, theme.LIGHT["TEXT_2"]), ink)
        self.assertEqual(page_checklist.card_fill(), theme.LIGHT["CARD"])
        self.assertEqual(page_checklist.ink(40).name().upper(), theme.LIGHT["FUN_RED"].upper())
        editor = page_checklist.TemplateEditor(self.page, logic.get_template(self.window.core, "civil_review"))
        self.assertIn(theme.LIGHT["RAISED"], editor.styleSheet())
        editor.deleteLater()
        self.window.set_appearance("dark")
        self.app.processEvents()
        title, name, kicker, ink = looks()
        self.assertIn(theme.DARK["TEXT"], title)
        self.assertTrue(near(ink, theme.DARK["TEXT_2"]), ink)

    def test_light_colours_read_on_paper(self):
        import theme
        light = theme.LIGHT
        for color, ground, least in ((light["WARNING"], light["RAISED"], 4.5), (light["WARNING"], light["CARD"], 4.5),
                                     (light["TEXT_3"], light["RAISED"], 4.5), (light["FUN_RED"], light["RAISED"], 3),
                                     (light["FUN_GOLD"], light["CARD"], 3), (light["ACCENT"], light["CARD"], 4.5)):
            with self.subTest(color=color, ground=ground):
                self.assertGreaterEqual(theme.contrast(color, ground), least)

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
