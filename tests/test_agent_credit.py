"""What Roostfile did, said in each reply to an assistant; and the Windows shortcuts it repairs. Needs no Qt."""
import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import agent_credit
from core import ArchiveCore
from mcp_server import INSTRUCTIONS, Server
import shortcuts


class CreditTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.data = root / "data"
        source = root / "WeChat Files" / "wxid_demo" / "FileStorage" / "File"
        source.mkdir(parents=True)
        (source / "复习范围.txt").write_text("第3周 高斯定理\n第7周 静电场中的导体", encoding="utf-8")
        (source / "周报.txt").write_text("这周做完了首页", encoding="utf-8")
        (source / "错题本_大学物理.txt").write_text("错题：用高斯定理求均匀带电球体的场强", encoding="utf-8")
        # save_note writes into Documents in the home folder: a made-up one, never the real one.
        self.home = root / "home"
        (self.home / "Documents").mkdir(parents=True)
        home = patch("pathlib.Path.home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)
        core = ArchiveCore(self.data)
        core.add_source(root / "WeChat Files")
        core.scan_all()
        self.server = Server(self.data)
        self.server.client = "WorkBuddy"

    def settings(self, **values):
        (self.data / "ui-state.json").write_text(json.dumps({"mcp": True, "mcp_write": True, **values}), encoding="utf-8")

    def call(self, name, **arguments):
        reply = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})["result"]
        self.assertFalse(reply["isError"], reply)
        return json.loads(reply["content"][0]["text"])

    def test_a_search_says_how_much_it_searched_and_how_each_file_was_found(self):
        self.settings()
        reply = self.call("search_files", query="高斯定理")
        self.assertIn("searched 3 files on this computer", reply["roostfile_did"])
        self.assertIn("2 found by the text inside, not the name", reply["roostfile_did"])
        self.assertIn("2 received in WeChat or QQ", reply["roostfile_did"])
        self.assertEqual({entry["found_by"] for entry in reply["files"]}, {"text inside the file"})
        named = self.call("search_files", query="复习范围")["files"][0]
        self.assertEqual(named["found_by"], "its name")

    def test_it_speaks_the_language_the_window_is_in(self):
        self.settings(language="zh")
        reply = self.call("search_files", query="高斯定理")
        self.assertTrue(reply["roostfile_did"].startswith("栖档在这台电脑的 3 份文件里搜了"), reply["roostfile_did"])
        self.assertIn("2 份名字里没有，是文件里的字对上的", reply["roostfile_did"])
        self.assertTrue(reply["roostfile_did"].endswith("。"))
        self.assertEqual(reply["files"][0]["found_by"], "文件里的字")
        nothing = self.call("search_files", query="不存在的词语")
        self.assertEqual(nothing["roostfile_did"], "栖档在这台电脑的 3 份文件里搜过了，没有找到。")

    def test_reading_packing_and_saving_say_what_was_done(self):
        self.settings(language="zh")
        file_id = self.call("search_files", query="错题本")["files"][0]["id"]
        read = self.call("read_file_text", file_id=file_id, query="高斯")
        self.assertEqual(read["roostfile_did"], "栖档读了「错题本_大学物理.txt」，挑出和「高斯」有关的 1 段。")
        pack = self.call("subject_pack", subject="大学物理")
        self.assertIn("栖档把「大学物理」的", pack["roostfile_did"])
        self.assertIn("错题 1 份", pack["roostfile_did"])
        overview = self.call("library_overview")
        self.assertEqual(overview["roostfile_did"], "栖档已经读好这台电脑上 1 个文件夹里的 3 份文件。")
        saved = self.call("save_note", title="今日复习", text="1. 高斯定理")
        self.assertIn("「今日复习.md」", saved["roostfile_did"])
        self.assertIn("以后搜得到", saved["roostfile_did"])
        self.assertTrue((self.home / "Documents" / "栖档 AI 笔记" / "今日复习.md").is_file())

    def test_tools_without_a_sentence_answer_as_before(self):
        self.settings()
        self.assertNotIn("roostfile_did", self.call("list_collections"))

    def test_the_mcp_server_tells_assistants_to_pass_it_on(self):
        reply = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
        self.assertEqual(reply["result"]["instructions"], INSTRUCTIONS)
        self.assertIn("roostfile_did", INSTRUCTIONS)

    def test_how_a_file_was_found(self):
        terms = ["高斯"]
        self.assertEqual(agent_credit.found_by("微信图片_20261209.jpg", terms, "zh"), "图片里认出的字")
        self.assertEqual(agent_credit.found_by("往年卷.zip", terms, "zh"), "压缩包里的文字")
        self.assertEqual(agent_credit.found_by("第3周_高斯定理.pdf", terms, "zh"), "文件名")
        self.assertEqual(agent_credit.found_by("讲义.pdf", terms, "en"), "text inside the file")
        self.assertEqual(agent_credit.found_by("扫描全能王 2026-11-20 14.32.pdf", terms, "zh", from_picture=True), "图片里认出的字")
        self.assertIsNone(agent_credit.found_by("讲义.pdf", [], "en"))


class NewToolCreditTests(unittest.TestCase):
    """0.4's tools say what Roostfile did, in the person's language, like search does."""

    def test_mistakes_new_files_and_invoices_get_a_sentence(self):
        server = type("S", (), {"data_dir": Path(tempfile.mkdtemp())})()
        (server.data_dir / "ui-state.json").write_text('{"language": "zh"}', encoding="utf-8")
        book = {"total": 4, "questions": 3, "items": [{"source_type": "photo"}] * 4}
        self.assertEqual(agent_credit.did(server, "mistake_book", {}, book, 0.1),
                         "栖档从你的照片和笔记里找到 4 道错题（3 道不同的题）：4 道是在这台电脑上从照片里认出来的；有 1 张是同一道题又拍了一次，没有重复算。")
        new = {"days": 1, "files": [{"notes": [{"kind": "new_version"}, {"kind": "dates"}]}, {"notes": []}]}
        self.assertEqual(agent_credit.did(server, "new_files", {}, new, 0.1),
                         "栖档看了最近 1 天收到的 2 份文件：1 份是你已有资料的新版本；1 份里有日期。")
        self.assertIn("2 张发票", agent_credit.did(server, "invoices", {}, {"totals": {"count": 2}}, 0.1))


class ShortcutTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name) / "Roostfile"
        (self.base / "assets").mkdir(parents=True)
        (self.base / "start.cmd").write_text("@echo off", encoding="utf-8")
        (self.base / "assets" / "roostfile.ico").write_bytes(b"\0")
        self.config, self.runs = {}, []

    def ensure(self, system="nt"):
        return shortcuts.ensure(self.base, self.config, self.config.__setitem__, True, run=self.runs.append, system=system)

    def test_it_checks_once_per_revision_on_windows(self):
        self.assertTrue(self.ensure())
        self.assertEqual(self.config[shortcuts.KEY], shortcuts.REVISION)
        self.assertFalse(self.ensure())
        self.assertEqual(len(self.runs), 1)
        script = base64.b64decode(self.runs[0][-1]).decode("utf-16-le")
        self.assertIn(str(self.base), script)
        self.assertIn("栖档 Roostfile.lnk", script)
        self.assertIn("IconLocation", script)

    def test_it_does_nothing_elsewhere_or_when_run_from_source(self):
        self.assertFalse(self.ensure(system="posix"))
        (self.base / "assets" / "roostfile.ico").unlink()
        self.assertFalse(self.ensure())
        self.assertEqual(self.runs, [])
        self.assertNotIn(shortcuts.KEY, self.config)

    def test_a_folder_with_a_quote_stays_one_string(self):
        script = shortcuts.script(Path("C:/Users/O'Neil/Roostfile"), False)
        self.assertIn("'C:/Users/O''Neil/Roostfile'", script)
        self.assertIn("Join-Path $folder 'Roostfile.lnk'", script)

    def test_the_icon_is_in_the_repository(self):
        icon = ROOT / "assets" / "roostfile.ico"
        self.assertTrue(icon.is_file())
        self.assertEqual(icon.read_bytes()[:4], b"\0\0\1\0")  # An ICO file's header.


if __name__ == "__main__":
    unittest.main()
