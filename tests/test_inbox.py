"""Files from chat apps and archives, quieter arrival notices, and folders kept from connected tools."""
import io
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".vendor"), str(ROOT)]
from chat_inbox import chat_app_of, chat_folders
from core import ArchiveCore, _zip_name, extract_text
from mcp_server import Server


class Scratch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)


class ChatFolderTests(Scratch):
    def make(self, *parts):
        path = self.root.joinpath(*parts)
        path.mkdir(parents=True)
        return path

    def test_finds_each_known_layout_and_skips_shared_folders(self):
        wechat3 = self.make("home", "Documents", "WeChat Files", "wxid_a1", "FileStorage", "File")
        wechat4 = self.make("home", "Documents", "xwechat_files", "wxid_b2_c3d4", "msg", "file")
        qq_old = self.make("home", "Documents", "Tencent Files", "12345", "FileRecv")
        qq_nt = self.make("home", "Documents", "Tencent Files", "67890", "nt_qq", "nt_data", "File")
        self.make("home", "Documents", "WeChat Files", "All Users", "FileStorage", "File")
        self.make("home", "Documents", "WeChat Files", "wxid_nofiles", "Msg")
        found = chat_folders(home=self.root / "home", appdata=self.root / "appdata", drives=[])
        self.assertEqual({str(item["path"]) for item in found}, {str(wechat3), str(wechat4), str(qq_old), str(qq_nt)})
        self.assertEqual({item["app"] for item in found}, {"WeChat", "QQ"})
        self.assertIn("wxid_a1", {item["account"] for item in found})

    def test_a_moved_wechat_folder_and_another_drive(self):
        moved = self.make("D", "微信", "WeChat Files", "wxid_moved", "FileStorage", "File")
        config = self.root / "appdata" / "Tencent" / "WeChat" / "All Users" / "config"
        config.mkdir(parents=True)
        (config / "3ebffe94.ini").write_text(str(self.root / "D" / "微信"), encoding="utf-8")
        other = self.make("E", "xwechat_files", "wxid_e", "msg", "file")
        found = chat_folders(home=self.root / "home", appdata=self.root / "appdata", drives=[self.root / "E"])
        self.assertEqual({str(item["path"]) for item in found}, {str(moved), str(other)})

    def test_default_location_setting_is_not_a_folder(self):
        config = self.root / "appdata" / "Tencent" / "WeChat" / "All Users" / "config"
        config.mkdir(parents=True)
        (config / "3ebffe94.ini").write_text("MyDocument:", encoding="utf-8")
        self.assertEqual(chat_folders(home=self.root / "home", appdata=self.root / "appdata", drives=[]), [])

    def test_which_app_a_path_came_from(self):
        self.assertEqual(chat_app_of(r"C:\Users\a\Documents\WeChat Files\wxid\FileStorage\File\2026-11\x.pdf"), "WeChat")
        self.assertEqual(chat_app_of("D:/xwechat_files/wxid/msg/file/2026-11/x.pdf"), "WeChat")
        self.assertEqual(chat_app_of(r"C:\Users\a\Documents\Tencent Files\123\FileRecv\x.pdf"), "QQ")
        self.assertEqual(chat_app_of(r"C:\Users\a\Downloads\x.pdf"), "")


class ArchiveTextTests(Scratch):
    def test_names_text_and_one_level_of_nesting(self):
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w") as bundle:
            bundle.writestr("deep/gauss.txt", "Gauss law worked example")
            bundle.writestr("deeper.zip", b"PK")  # Two levels down is not opened.
        path = self.root / "old papers.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("2024 final A.txt", "Physics final, part three")
            bundle.writestr("scans/1.jpg", b"\xff\xd8" + bytes(64))
            bundle.writestr("nested.zip", inner.getvalue())
        text, status, error = extract_text(path, path.stat().st_size)
        self.assertEqual((status, error), ("ok", ""))
        for words in ("2024 final A.txt", "scans/1.jpg", "Physics final", "deep/gauss.txt", "Gauss law"):
            self.assertIn(words, text)

    def test_large_archives_are_still_listed(self):
        path = self.root / "pack.zip"
        with zipfile.ZipFile(path, "w") as bundle:
            bundle.writestr("listening.mp3", bytes(1000))
        with patch("core.MAX_EXTRACT_BYTES", 10):
            text, status, _ = extract_text(path, path.stat().st_size)
        self.assertEqual((text, status), ("listening.mp3", "ok"))

    def test_a_member_that_would_inflate_enormously_is_skipped(self):
        path = self.root / "bomb.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("zeros.txt", "0" * 2_000_000)
        text, _, _ = extract_text(path, path.stat().st_size)
        self.assertEqual(text, "zeros.txt")

    def test_names_saved_by_chinese_windows(self):
        info = zipfile.ZipInfo("x")
        info.filename = "复习范围.pdf".encode("gbk").decode("cp437")
        info.flag_bits = 0
        self.assertEqual(_zip_name(info), "复习范围.pdf")
        info.flag_bits = 0x800
        info.filename = "already.pdf"
        self.assertEqual(_zip_name(info), "already.pdf")

    def test_look_alike_radicals_from_pdfs_are_searchable(self):
        """PDF text often has the radicals ⻚ and ⽂ where 页 and 文 were meant."""
        from core import _clean_text, _normal
        self.assertEqual(_clean_text("3.2 \u2eda表与地址变换，此\u2f42件"), "3.2 页表与地址变换，此文件")
        self.assertEqual(_normal("\u2eda表"), "页表")
        source = self.root / "pdfs"
        source.mkdir()
        (source / "lecture.txt").write_text("多级\u2eda表可以减少内存", encoding="utf-8")
        core = ArchiveCore(self.root / "data")
        core.add_source(source)
        core.scan_all()
        self.assertEqual(core.search_page("页表")["total"], 1)

    def test_damaged_archive_is_an_error_not_a_crash(self):
        path = self.root / "broken.zip"
        path.write_bytes(b"PK\x03\x04 not really")
        self.assertEqual(extract_text(path, path.stat().st_size)[1], "error")

    def test_archives_indexed_before_are_read_again(self):
        source = self.root / "source"
        source.mkdir()
        path = source / "papers.zip"
        with zipfile.ZipFile(path, "w") as bundle:
            bundle.writestr("gauss.txt", "Gauss")
        core = ArchiveCore(self.root / "data")
        core.add_source(source)
        with patch("core.extract_text", return_value=("", "metadata", "Indexed name, path and file details only.")):
            core.scan_all()
        self.assertEqual(core.search_page("Gauss")["total"], 0)
        core.scan_all()
        self.assertEqual(core.search_page("Gauss")["total"], 1)



class StudyNotesFollowMovesTests(Scratch):
    def test_a_checklist_entry_follows_a_renamed_file(self):
        source = self.root / "source"
        source.mkdir()
        (source / "id card.jpg").write_bytes(b"\xff\xd8" + bytes(500))
        core = ArchiveCore(self.root / "data")
        core.add_source(source)
        core.scan_all()
        old_id = core.search(limit=5)[0]["id"]
        with core._write_lock, core._connect() as db:
            db.execute("CREATE TABLE study_demo_items(id INTEGER PRIMARY KEY, file_id INTEGER REFERENCES files(id) ON DELETE CASCADE)")
            db.execute("INSERT INTO study_demo_items(file_id) VALUES(?)", (old_id,))
        (source / "id card.jpg").rename(source / "身份证正面.jpg")
        core.scan_all()
        new_id = core.search(limit=5)[0]["id"]
        self.assertNotEqual(new_id, old_id)
        with core._connect() as db:
            self.assertEqual([row[0] for row in db.execute("SELECT file_id FROM study_demo_items")], [new_id])

class HiddenFromToolsTests(Scratch):
    def setUp(self):
        super().setUp()
        self.data = self.root / "data"
        self.open_folder, self.private = self.root / "open", self.root / "private"
        self.open_folder.mkdir()
        self.private.mkdir()
        (self.open_folder / "notes.txt").write_text("signal detection notes", encoding="utf-8")
        (self.private / "lab data.txt").write_text("signal detection confidential", encoding="utf-8")
        core = ArchiveCore(self.data)
        core.add_source(self.open_folder)
        core.add_source(self.private)
        core.scan_all()
        self.core = core
        self.server = Server(self.data)
        self.secret_id = next(row["id"] for row in core.search(limit=10) if row["name"] == "lab data.txt")
        collection = core.create_collection("Thesis")
        core.collect(collection, [row["id"] for row in core.search(limit=10)])

    def settings(self, hidden):
        (self.data / "ui-state.json").write_text(json.dumps({"mcp": True, "mcp_write": True, "mcp_hidden_sources": hidden}), encoding="utf-8")

    def call(self, name, **arguments):
        reply = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})["result"]
        text = reply["content"][0]["text"]
        return (text, True) if reply["isError"] else (json.loads(text), False)

    def test_a_hidden_folder_is_out_of_reach_and_comes_back_at_once(self):
        self.settings([str(self.private)])
        found, _ = self.call("search_files", query="signal")
        self.assertEqual((found["total"], [row["name"] for row in found["files"]]), (1, ["notes.txt"]))
        self.assertTrue(self.call("read_file_text", file_id=self.secret_id)[1])
        self.assertTrue(self.call("link_files", file_ids=[self.secret_id, found["files"][0]["id"]])[1])
        listed, _ = self.call("list_collection_files", collection="Thesis")
        self.assertEqual([row["name"] for row in listed["files"]], ["notes.txt"])
        self.settings([])
        self.assertEqual(self.call("search_files", query="signal")[0]["total"], 2)
        self.assertFalse(self.call("read_file_text", file_id=self.secret_id)[1])


@unittest.skipUnless(__import__("importlib").util.find_spec("PySide6"), "needs Qt")
class QuieterArrivalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import desktop_app as ui
        from demo import prepare_demo
        cls.ui = ui
        cls.app = ui.QApplication.instance() or ui.QApplication([])
        prepare_demo(ui.BASE, "en")

    def setUp(self):
        self.window = self.ui.ArchiveWindow(demo=True, language_override="en")
        self.window.setAttribute(self.ui.Qt.WA_DontShowOnScreen, True)
        self.window.island = self.ui.Island(self.window)
        self.addCleanup(self.window.close)
        self.shown = []
        self.window.island.present = lambda title, detail, file_id=None, seconds=6: self.shown.append(detail)

    def test_a_flood_of_files_is_one_note_then_a_summary(self):
        ids = [row["id"] for row in self.window.core.search(limit=10)]
        with patch.object(self.ui, "user_is_busy", return_value=False), patch.object(self.window, "isActiveWindow", return_value=False):
            self.window.announce_arrivals(ids[:1])
            for file_id in ids[1:6]:
                self.window.announce_arrivals([file_id])
            self.assertEqual(len(self.shown), 1)
            self.assertTrue(self.window.arrival_timer.isActive())
            self.window.last_arrival_note = time.time() - self.ui.ARRIVAL_QUIET_SECONDS
            self.window.flush_arrivals()
        self.assertEqual(self.shown, ["New file", "5 new files"])

    def test_away_for_an_hour(self):
        self.window.assistant = self.ui.Assistant(self.window.assistant_folder())
        self.addCleanup(self.window.assistant.close)
        with patch.object(self.ui, "user_is_busy", return_value=False):
            self.window.place_assistant()
            self.assertTrue(self.window.assistant.isVisible())
            self.window.send_assistant_away()
            self.assertFalse(self.window.assistant.isVisible())
            self.window.away_until = time.time() - 1
            self.window.place_assistant()
            self.assertTrue(self.window.assistant.isVisible())



class PackageTests(unittest.TestCase):
    def test_the_portable_copy_has_every_module_the_app_imports(self):
        """A module left out of the package only shows when the packaged app fails to start."""
        import ast
        import package_windows
        packaged = set(package_windows.APP_FILES + package_windows.STUDY_FILES())
        local = {path.stem for path in ROOT.glob("*.py")}
        from study_kit import PAGES as MODULE_KEYS
        needed, waiting = set(), ["desktop_app", "mcp_server", *(name for key in MODULE_KEYS for name in (f"page_{key}", f"study_{key}")
                                                              if (ROOT / f"{name}.py").exists())]
        while waiting:
            name = waiting.pop()
            if name in needed:
                continue
            needed.add(name)
            tree = ast.parse((ROOT / f"{name}.py").read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    waiting += [alias.name.split(".")[0] for alias in node.names if alias.name.split(".")[0] in local]
                elif isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in local:
                    waiting.append(node.module.split(".")[0])
        from core import STUDY_MODULES
        from study_kit import PAGES
        needed |= set(STUDY_MODULES) | {f"page_{key}" for key in PAGES} | {f"words_{key}" for key in PAGES}
        needed = {name for name in needed if (ROOT / f"{name}.py").exists()}  # A module not written yet is not needed.
        self.assertEqual(sorted(f"{name}.py" for name in needed if f"{name}.py" not in packaged), [])

if __name__ == "__main__":
    unittest.main()
