"""Searches an assistant runs for a person: one search should answer, without opening files or walking folders."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import mcp_server
import study_connect
from core import ArchiveCore, _zip_text, zip_documents
from mcp_server import SNIPPET, Server, _snippet, _variants


class Library(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        source = self.root / "home"
        wechat = source / "WeChat Files" / "wxid_demo" / "FileStorage" / "File" / "2026-12"
        downloads = source / "下载"
        wechat.mkdir(parents=True)
        downloads.mkdir()
        weeks = " ".join(f"第{n}周 {topic}" for n, topic in enumerate(
            ["质点运动学", "牛顿运动定律", "动量与角动量", "刚体定轴转动", "静电场与高斯定理", "电势和电势能的计算方法"], 1))
        schedule = f"大学物理期末复习安排 大学物理期末复习安排 授课教师王老师 {weeks} 第7周 稳恒磁场与安培环路定理 第8周 电磁感应"
        (wechat / "大物期末复习安排.txt").write_text(schedule, encoding="utf-8")
        (downloads / "复习安排_别的课.txt").write_text("线性代数复习安排 第7周 二次型", encoding="utf-8")
        with zipfile.ZipFile(downloads / "大物往年题.zip", "w") as bundle:
            bundle.writestr("大物往年题/2022期末A卷.txt", "2022年期末A卷 选择题第4题：关于高斯定理的说法")
            bundle.writestr("大物往年题/2023期末B卷.txt", "2023年期末B卷 计算题第3题：用高斯定理求均匀带电球体的电场")
            bundle.writestr("大物往年题/说明.png", b"\x89PNG")
        self.source = source
        core = ArchiveCore(self.root / "data")
        core.add_source(source)
        core.scan_all()
        (self.root / "data" / "ui-state.json").write_text(json.dumps({"mcp": True}), encoding="utf-8")
        self.server = Server(self.root / "data")

    def search(self, query):
        return self.server.call("search_files", {"query": query})


class NumberTests(unittest.TestCase):
    def test_chinese_and_arabic_ordinals_find_each_other(self):
        self.assertEqual(_variants("第七周"), ("第七周", "第7周"))
        self.assertEqual(_variants("第7周"), ("第7周", "第七周"))
        self.assertIn("第12章", _variants("第十二章"))
        self.assertIn("第二十三题", _variants("第23题"))
        self.assertIn("第2套", _variants("第两套"))
        self.assertEqual(_variants("七周"), ("七周",))  # Only after 第: 七周 alone may be a length of time.
        self.assertIn("高等数学", _variants("高数"))
        self.assertIn("往年题", _variants("往年卷"))


class SnippetTests(unittest.TestCase):
    def test_the_snippet_is_where_most_words_are(self):
        text = "开头随便写点 高斯定理 " + "无关的话。" * 100 + "计算题第3题：用高斯定理求电场" + "无关的话。" * 100
        found = _snippet(text, ["高斯定理", "计算题", "电场"])
        self.assertIn("计算题第3题：用高斯定理求电场", found)
        self.assertLessEqual(len(found), SNIPPET + 2)

    def test_words_in_the_name_count_for_less(self):
        text = "复习安排 复习安排 " + "第1周 内容很多很多很多 " * 12 + "第7周 稳恒磁场与安培环路定理"
        found = _snippet(text, ["复习安排", "第7周"], name="大物期末复习安排.pdf")
        self.assertIn("第7周 稳恒磁场与安培环路定理", found)

    def test_none_when_no_word_is_in_the_text(self):
        self.assertIsNone(_snippet("这里什么都没有", ["电容器"]))


class SearchTests(Library):
    def test_the_answer_is_in_the_snippet(self):
        reply = self.search("第七周 复习安排 大学物理")
        top = reply["files"][0]
        self.assertEqual(top["name"], "大物期末复习安排.txt")
        self.assertIn("第7周 稳恒磁场与安培环路定理", top["snippet"])

    def test_wechat_is_where_it_came_from_not_a_word_to_find(self):
        reply = self.search("微信 复习安排")
        self.assertEqual(reply["listed_first"], ["received in WeChat"])
        self.assertEqual(reply["files"][0]["name"], "大物期末复习安排.txt")
        self.assertEqual(reply["files"][0]["from"], "WeChat")
        self.assertEqual(reply["total"], 2)  # The other course's schedule still comes back, after.

    def test_a_place_word_that_fits_nothing_changes_nothing(self):
        reply = self.search("桌面 复习安排")
        self.assertNotIn("listed_first", reply)
        self.assertEqual(reply["total"], 2)

    def test_a_zip_result_names_the_document_inside(self):
        reply = self.search("高斯定理 计算题 电场")
        top = reply["files"][0]
        self.assertEqual(top["name"], "大物往年题.zip")
        self.assertEqual(top["inside"], "大物往年题/2023期末B卷.txt")
        self.assertIn("计算题第3题", top["snippet"])
        self.assertEqual(top["also_inside"], ["大物往年题/2022期末A卷.txt"])  # It has 高斯定理 too; the picture has no text.

    def test_other_documents_with_the_words_are_named_too(self):
        top = self.search("往年卷 高斯定理")["files"][0]
        self.assertEqual(top["name"], "大物往年题.zip")
        self.assertIn(top["inside"], ("大物往年题/2022期末A卷.txt", "大物往年题/2023期末B卷.txt"))
        self.assertEqual(len(top["also_inside"]), 1)

    def test_a_zip_that_cannot_be_opened_keeps_its_own_snippet(self):
        with patch.object(mcp_server, "zip_documents", side_effect=OSError("locked")):
            top = self.search("高斯定理 计算题 电场")["files"][0]
        self.assertNotIn("inside", top)
        self.assertIn("高斯定理", top["snippet"])


class ZipTextTests(unittest.TestCase):
    def test_search_text_is_the_names_then_the_documents(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.zip"
            with zipfile.ZipFile(path, "w") as bundle:
                bundle.writestr("一.txt", "第一份")
                bundle.writestr("图.png", b"\x89PNG")
                bundle.writestr("二.txt", "第二份")
            self.assertEqual(_zip_text(path), "一.txt\n图.png\n二.txt\n第一份\n第二份")
            self.assertEqual(zip_documents(path), [("一.txt", "第一份"), ("二.txt", "第二份")])


class FolderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def files(self, folder, count, ext=".pdf"):
        folder.mkdir(parents=True, exist_ok=True)
        for n in range(count):
            (folder / f"{n}{ext}").write_text("x", encoding="utf-8")

    def test_folders_on_other_drives_that_hold_files(self):
        drive = self.root / "D"
        self.files(drive / "资料" / "考研", 15)
        self.files(drive / "Steam", 30)
        self.files(drive / "工具", 30, ".txt")
        (drive / "工具" / "tool.exe").write_bytes(b"MZ")
        self.files(drive / "几张", 3)
        self.files(drive / "$RECYCLE.BIN", 20)
        found = study_connect.drive_folders([drive])
        self.assertEqual([Path(item["path"]).name for item in found], ["资料"])
        self.assertEqual(found[0]["key"], "drive")

    def test_the_system_drive_is_left_out(self):
        drive = self.root / "C"
        self.files(drive / "资料", 15)
        with patch.dict(os.environ, {"SystemDrive": str(drive)}):
            self.assertEqual(study_connect.drive_folders([drive]), [])

    def test_pictures_is_suggested(self):
        home = self.root / "home"
        for name in ("Desktop", "Documents", "Downloads", "Pictures"):
            (home / name).mkdir(parents=True)
        data = self.root / "data"
        ArchiveCore(data)
        (data / "ui-state.json").write_text(json.dumps({"mcp": True}), encoding="utf-8")
        with patch.object(Path, "home", return_value=home), patch.object(study_connect, "find_folders", return_value=[]), \
                patch.object(study_connect, "default_drives", return_value=[]):
            reply = Server(data).call("suggest_folders", {})
        self.assertIn("pictures", [item["key"] for item in reply["folders"]])


if __name__ == "__main__":
    unittest.main()
