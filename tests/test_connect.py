"""Connected apps: other apps' folders, Zotero's library, client setups, and the study kit's MCP tools."""
import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import study_checklist
import study_connect as sc
import study_timeline
from core import ArchiveCore


class Scratch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def make(self, *parts):
        path = self.root.joinpath(*parts)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def write(self, text, *parts):
        path = self.root.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def roots(self, **extra):
        values = {"home": self.root / "home", "appdata": self.root / "appdata", "localappdata": self.root / "local",
                  "env": {}, "drives": [], "platform": "win32"}
        values.update(extra)
        return sc.roots(**values)


class FolderTests(Scratch):
    def test_nothing_is_found_on_an_empty_computer(self):
        self.make("home")
        self.assertEqual(sc.find_folders(self.roots()), [])

    def test_cloud_download_folders_on_home_and_drives(self):
        baidu = self.make("D", "BaiduNetdiskDownload")
        quark = self.make("home", "Downloads", "夸克网盘")
        aliyun = self.make("home", "阿里云盘")
        found = {item["key"]: item for item in sc.find_folders(self.roots(drives=[self.root / "D"]))}
        self.assertEqual(found["baidu"]["path"], baidu)
        self.assertEqual(found["quark"]["path"], quark)
        self.assertEqual(found["aliyun"]["path"], aliyun)
        self.assertEqual({found[key]["kind"] for key in found}, {"cloud"})
        self.assertTrue(found["quark"]["guess"])

    def test_baidu_folder_named_in_its_settings(self):
        moved = self.make("E", "网盘下载")
        self.write(f"[General]\nDownloadPath={moved}\n", "appdata", "baidu", "BaiduNetdisk", "users", "abc", "setting.ini")
        found = sc.find_folders(self.roots())
        self.assertEqual([item["path"] for item in found if item["key"] == "baidu"], [moved])

    def test_sync_folders(self):
        onedrive = self.make("elsewhere", "OneDrive - 某大学")
        personal = self.make("home", "OneDrive")
        icloud = self.make("home", "iCloudDrive")
        dropbox = self.make("F", "Dropbox (Personal)")
        self.write(json.dumps({"personal": {"path": str(dropbox), "host": 1}}), "local", "Dropbox", "info.json")
        nutstore = self.make("home", "Nutstore")
        found = sc.find_folders(self.roots(env={"OneDriveCommercial": str(onedrive)}))
        paths = {(item["key"], item["path"]) for item in found}
        self.assertEqual(paths, {("onedrive", onedrive), ("onedrive", personal), ("icloud", icloud), ("dropbox", dropbox),
                                 ("nutstore", nutstore)})
        self.assertEqual({item["kind"] for item in found}, {"sync"})

    def test_mac_layouts(self):
        icloud = self.make("home", "Library", "Mobile Documents", "com~apple~CloudDocs")
        onedrive = self.make("home", "Library", "CloudStorage", "OneDrive-Personal")
        found = sc.find_folders(self.roots(platform="darwin"))
        self.assertEqual({item["path"] for item in found}, {icloud, onedrive})

    def test_zotero_default_and_moved_data_folder(self):
        default = self.make("home", "Zotero", "storage")
        moved = self.make("D", "论文", "ZoteroData", "storage")
        (moved.parent / "zotero.sqlite").write_bytes(b"")
        linked = self.make("D", "论文", "附件")
        prefs = (f'user_pref("extensions.zotero.dataDir", {json.dumps(str(moved.parent))});\n'
                 'user_pref("extensions.zotero.useDataDir", true);\n'
                 f'user_pref("extensions.zotero.baseAttachmentPath", {json.dumps(str(linked))});\n')
        self.write(prefs, "appdata", "Zotero", "Zotero", "Profiles", "x1y2.default", "prefs.js")
        found = [item for item in sc.find_folders(self.roots()) if item["key"] == "zotero"]
        self.assertEqual([item["path"] for item in found], [moved, default, linked])
        self.assertEqual(found[0]["library"], moved.parent)
        self.assertEqual([item["role"] for item in found], ["storage", "storage", "linked"])

    def test_obsidian_vaults_and_chat_folders(self):
        vault = self.make("D", "笔记库")
        self.write(json.dumps({"vaults": {"a1": {"path": str(vault), "ts": 1, "open": True}, "gone": {"path": str(self.root / "nope")}}}),
                   "appdata", "obsidian", "obsidian.json")
        wechat = self.make("home", "Documents", "WeChat Files", "wxid_a1", "FileStorage", "File")
        found = {item["key"]: item for item in sc.find_folders(self.roots())}
        self.assertEqual(found["obsidian"]["path"], vault)
        self.assertEqual(found["wechat"]["path"], wechat)
        self.assertEqual(found["wechat"]["kind"], "chat")
        self.assertEqual(found["wechat"]["account"], "wxid_a1")

    def test_broken_settings_files_are_ignored(self):
        self.write("{not json", "local", "Dropbox", "info.json")
        self.write("{not json", "appdata", "obsidian", "obsidian.json")
        self.write('user_pref("extensions.zotero.dataDir", "unterminated);', "appdata", "Zotero", "Zotero", "Profiles", "p", "prefs.js")
        self.make("home")
        self.assertEqual(sc.find_folders(self.roots()), [])

    def test_state_against_the_archive(self):
        folder = self.make("D", "BaiduNetdiskDownload")
        inside = self.make("D", "BaiduNetdiskDownload", "考研")
        sources = [{"path": str(folder), "picks": ""}]
        self.assertEqual(sc.folder_state(folder, sources), "added")
        self.assertEqual(sc.folder_state(inside, sources), "inside")
        self.assertEqual(sc.folder_state(self.root / "D", sources), "contains")
        self.assertEqual(sc.folder_state(self.root / "E", sources), "new")
        self.assertEqual(sc.folder_state(folder, [{"path": str(folder), "picks": '["a.pdf"]'}]), "new")
        found = sc.annotate([{"path": inside}, {"path": self.root / "E"}], sources)
        self.assertEqual([item["in_archive"] for item in found], [True, False])

    def test_each_folder_once(self):
        self.make("home", "BaiduNetdiskDownload")
        found = sc.find_folders(self.roots(drives=[self.root / "home"]))
        self.assertEqual(len(found), 1)

    def test_counting_files_skips_hidden_ones_and_gives_up_on_huge_folders(self):
        for name in ("a.pdf", "b.docx", "sub/c.txt", "sub/deeper/d.png", ".hidden/e.pdf", ".DS_Store"):
            self.write("x", "box", *name.split("/"))
        self.assertEqual(sc.count_files(self.root / "box"), 4)
        self.assertIsNone(sc.count_files(self.root / "box", limit=3))
        self.assertIsNone(sc.count_files(self.root / "missing"))
        ticks = iter(range(100))
        self.assertIsNone(sc.count_files(self.root / "box", seconds=1, clock=lambda: next(ticks)))  # Too slow: no number.


PAPERS = [
    {"key": "AAAA1111", "title": "Attention Is All You Need", "creators": [("Ashish", "Vaswani"), ("Noam", "Shazeer"), ("Niki", "Parmar")],
     "date": "2017-06-12 2017-06-12 June 12, 2017", "publication": "NeurIPS", "file": "Vaswani 2017.pdf", "attachment_key": "BBBB2222"},
    {"key": "CCCC3333", "title": "低信噪比信号检测综述", "creators": [("明", "李")], "date": "2023", "publication": "电子学报",
     "file": "李明 2023.pdf", "attachment_key": "DDDD4444"},
    {"key": "EEEE5555", "title": "A paper without a PDF", "creators": [("Jimmy", "Ba"), ("Diederik", "Kingma")], "date": "2014"},
]


class ZoteroTests(Scratch):
    def setUp(self):
        super().setUp()
        self.data_dir = self.root / "Zotero"
        sc.write_zotero_library(self.data_dir, PAPERS)
        db = sqlite3.connect(self.data_dir / "zotero.sqlite")
        # A note and a deleted paper do not count; a standalone note is not a paper.
        db.execute("INSERT INTO items(itemID,itemTypeID,key) VALUES(90,3,'NOTE0001')")
        db.execute("INSERT INTO itemNotes VALUES(90,NULL,'x')")
        db.execute("INSERT INTO items(itemID,itemTypeID,key) VALUES(91,1,'GONE0001')")
        db.execute("INSERT INTO deletedItems VALUES(91)")
        db.commit()
        db.close()

    def test_reads_papers_and_their_pdfs(self):
        library = sc.read_library(self.data_dir)
        self.assertEqual(library["items"], 3)
        self.assertEqual(set(library["attachments"]), {"BBBB2222", "DDDD4444"})
        paper = library["attachments"]["BBBB2222"]
        self.assertEqual(paper["title"], "Attention Is All You Need")
        self.assertEqual(paper["creators"], ["Ashish Vaswani", "Noam Shazeer", "Niki Parmar"])
        self.assertEqual(paper["year"], "2017")
        self.assertEqual(paper["publication"], "NeurIPS")
        self.assertEqual(paper["citation"], "Attention Is All You Need (Vaswani et al., 2017)")
        self.assertEqual(library["attachments"]["DDDD4444"]["citation"], "低信噪比信号检测综述 (李明, 2023)")

    def test_never_writes_to_zotero(self):
        database = self.data_dir / "zotero.sqlite"
        before = (database.read_bytes(), database.stat().st_mtime_ns)
        sc.read_library(self.data_dir)
        self.assertEqual((database.read_bytes(), database.stat().st_mtime_ns), before)
        self.assertEqual(sorted(path.name for path in self.data_dir.iterdir()), ["storage", "zotero.sqlite"])

    def test_reads_while_zotero_holds_its_lock(self):
        holder = sqlite3.connect(self.data_dir / "zotero.sqlite")
        self.addCleanup(holder.close)
        holder.execute("PRAGMA locking_mode=EXCLUSIVE")
        holder.execute("BEGIN EXCLUSIVE")
        sc._library_cache.clear()
        self.assertEqual(sc.read_library(self.data_dir)["items"], 3)

    def test_lookup_by_path(self):
        pdf = self.data_dir / "storage" / "BBBB2222" / "Vaswani 2017.pdf"
        self.assertEqual(sc.storage_key_of(pdf), (self.data_dir, "BBBB2222"))
        self.assertEqual(sc.lookup_path(pdf, libraries=[])["title"], "Attention Is All You Need")
        self.assertIsNone(sc.lookup_path(self.root / "elsewhere" / "storage" / "BBBB2222" / "x.pdf", libraries=[]))
        self.assertIsNone(sc.lookup_path(self.root / "a.pdf", libraries=[]))

    def test_cached_until_the_database_changes(self):
        first = sc.read_library(self.data_dir)
        self.assertIs(sc.read_library(self.data_dir), first)
        time.sleep(.01)
        sc.write_zotero_library(self.data_dir, PAPERS[:1])
        self.assertEqual(sc.read_library(self.data_dir)["items"], 1)

    def test_a_damaged_database_is_none(self):
        broken = self.make("Broken")
        (broken / "zotero.sqlite").write_bytes(b"not a database at all" * 20)
        self.assertIsNone(sc.read_library(broken))
        self.assertIsNone(sc.read_library(self.root / "nowhere"))

    def test_names(self):
        self.assertEqual(sc.person_name("Kaiming", "He"), "Kaiming He")
        self.assertEqual(sc.person_name("明", "李"), "李明")
        self.assertEqual(sc.person_name("", "WHO", 1), "WHO")


class ClientTests(unittest.TestCase):
    server = {"command": r"C:\Program Files\Roostfile\python.exe", "args": [r"C:\Program Files\Roostfile\mcp_server.py", "--data", r"D:\栖档\data"]}

    def test_json_clients_share_the_desktop_setup(self):
        setup = json.dumps({"mcpServers": {"roostfile": self.server}})
        self.assertEqual(sc.server_from_setup(setup), self.server)
        self.assertIsNone(sc.server_from_setup("{}"))
        for key in ("claude", "cursor", "cherry", "cline", "trae", "lmstudio"):
            self.assertEqual(json.loads(sc.config_text(key, self.server)), {"mcpServers": {"roostfile": self.server}})

    def test_vscode_codex_and_a_command_line(self):
        vscode = json.loads(sc.config_text("vscode", self.server))
        self.assertEqual(vscode["servers"]["roostfile"]["type"], "stdio")
        toml = sc.config_text("codex", self.server)
        self.assertIn("[mcp_servers.roostfile]", toml)
        try:
            import tomllib
        except ImportError:
            tomllib = None
        if tomllib:
            self.assertEqual(tomllib.loads(toml)["mcp_servers"]["roostfile"], self.server)
        else:
            self.assertIn(r'"C:\\Program Files\\Roostfile\\python.exe"', toml)
        line = sc.config_text("chatbox", self.server, platform="nt")
        self.assertTrue(line.startswith('"C:\\Program Files\\Roostfile\\python.exe" '))
        self.assertEqual(sc.command_line({"command": "/usr/bin/python3", "args": ["/a b/mcp_server.py"]}, platform="darwin"),
                         "/usr/bin/python3 '/a b/mcp_server.py'")

    def test_default_server_points_at_this_folder(self):
        server = sc.default_server("/data")
        self.assertEqual(Path(server["args"][0]).name, "mcp_server.py")
        self.assertEqual(server["args"][1:], ["--data", "/data"])

    def test_where_each_client_keeps_its_setup(self):
        self.assertIn("claude_desktop_config.json", sc.where(sc.client("claude"), "nt"))
        self.assertIn("Application Support", sc.where(sc.client("claude"), "darwin"))
        self.assertEqual(sc.where(sc.client("codex"), "nt"), "~/.codex/config.toml")


# ---------------------------------------------------------------- MCP tools

DAY = dt.date(2026, 11, 29)


class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import mcp_server
        cls.mcp_server = mcp_server

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "data"
        study_timeline.TODAY = DAY
        self.addCleanup(setattr, study_timeline, "TODAY", None)
        open_folder = self.root / "资料"
        secret = self.root / "私人"
        zotero = self.root / "Zotero"
        open_folder.mkdir()
        secret.mkdir()
        (open_folder / "身份证正反面.txt").write_text("居民身份证 正反面扫描", encoding="utf-8")
        (open_folder / "考研报名公告.txt").write_text("网上报名时间：2026年12月10日", encoding="utf-8")
        draft = "本文针对低信噪比条件下的信号检测问题，提出一种改进的检测算法，并在仿真中验证。" * 4
        (open_folder / "论文-初稿.txt").write_text(draft, encoding="utf-8")
        (open_folder / "论文-终稿.txt").write_text(draft + "第五章 总结与展望。", encoding="utf-8")
        (secret / "学信网在线验证报告.txt").write_text("教育部学籍在线验证报告 有效期至：2026年12月05日", encoding="utf-8")
        sc.write_zotero_library(zotero, PAPERS[:2])
        core = ArchiveCore(self.data)
        for path in (open_folder, secret, zotero / "storage"):
            core.add_source(path)
        core.scan_all()
        self.core = core
        self.secret = secret
        self.ids = {row["name"]: row["id"] for row in core.search_page("", limit=100)["rows"]}
        self.server = self.mcp_server.Server(self.data)
        # A checklist and a route made the way the pages make them.
        self.list_id = study_checklist.create_list(self.core, "blank", title="资格复审", deadline="2026-12-20")
        self.id_item = study_checklist.add_item(self.core, self.list_id, "身份证")
        self.chsi_item = study_checklist.add_item(self.core, self.list_id, "学信网报告")
        study_checklist.add_item(self.core, self.list_id, "报名表")
        study_checklist.assign_item(self.core, self.chsi_item, self.ids["学信网在线验证报告.txt"])
        study_timeline.ensure_schema(self.core)
        self.route_id = study_timeline.add_route(self.core, "blank", name="考研")
        study_timeline.add_station(self.core, self.route_id, "网上报名", start="2026-12-10", file_id=self.ids["考研报名公告.txt"])
        study_timeline.add_station(self.core, self.route_id, "初试", start="2027-03-20")

    def allow(self, **settings):
        (self.data / "ui-state.json").write_text(json.dumps(settings), encoding="utf-8")

    def call(self, tool, **arguments):
        reply = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})["result"]
        text = reply["content"][0]["text"]
        return (text, True) if reply["isError"] else (json.loads(text), False)

    def hide_secret(self, **settings):
        self.allow(mcp=True, mcp_hidden_sources=[str(self.secret)], **settings)

    def test_listed_with_clear_descriptions(self):
        tools = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
        names = [tool["name"] for tool in tools]
        for name in ("upcoming_deadlines", "checklist_status", "version_families", "term_summary", "zotero_lookup",
                     "assign_to_checklist", "add_route_station"):
            self.assertIn(name, names)
        for tool in tools:
            if tool["name"] not in names[-7:]:
                continue
            self.assertGreater(len(tool["description"]), 60, tool["name"])
            self.assertEqual(tool["inputSchema"]["type"], "object")

    def test_nothing_without_the_switch(self):
        for name, arguments in (("upcoming_deadlines", {}), ("checklist_status", {}), ("term_summary", {}),
                                ("zotero_lookup", {"file_id": 1}), ("add_route_station", {"route_id": 1, "name": "x", "date": "2027-01-01"})):
            with self.subTest(name=name):
                self.assertEqual(self.call(name, **arguments), (self.mcp_server.NOT_ALLOWED, True))

    def test_upcoming_deadlines(self):
        self.allow(mcp=True)
        result, error = self.call("upcoming_deadlines", days=30)
        self.assertFalse(error)
        self.assertEqual([(item["station"], item["days_left"]) for item in result["deadlines"]], [("网上报名", 11)])
        self.assertEqual(result["deadlines"][0]["route_id"], self.route_id)
        self.assertEqual(result["deadlines"][0]["source_file_ids"], [self.ids["考研报名公告.txt"]])
        self.assertEqual(len(self.call("upcoming_deadlines", days=200)[0]["deadlines"]), 2)
        self.assertTrue(self.call("upcoming_deadlines", days="soon")[1])

    def test_checklist_status_and_hidden_folders(self):
        self.allow(mcp=True)
        state = self.call("checklist_status")[0]["lists"][0]
        self.assertEqual((state["name"], state["ready"], state["total"]), ("资格复审", 1, 3))
        self.assertEqual(state["missing"], ["身份证", "报名表"])
        self.assertEqual([entry["label"] for entry in state["expiring"]], ["学信网报告"])
        self.hide_secret()
        text = json.dumps(self.call("checklist_status")[0], ensure_ascii=False)
        self.assertNotIn("学信网在线验证报告", text)
        self.assertNotIn(str(self.ids["学信网在线验证报告.txt"]), json.dumps([item["files"] for item in json.loads(text)["lists"][0]["items"]]))
        self.assertEqual(json.loads(text)["lists"][0]["expiring"], [])

    def test_version_families(self):
        self.allow(mcp=True)
        result = self.call("version_families", query="论文")[0]
        self.assertEqual(result["total"], 1)
        family = result["families"][0]
        self.assertEqual(family["versions"], 2)
        self.assertEqual(family["newest"]["id"], max(self.ids["论文-初稿.txt"], self.ids["论文-终稿.txt"],
                                                    key=lambda file_id: (self.core.get_file(file_id)["mtime"], file_id)))
        self.assertEqual(self.call("version_families", query="没有这个词")[0]["families"], [])

    def test_term_summary_has_numbers_and_no_names(self):
        self.allow(mcp=True)
        result = self.call("term_summary", period="all")[0]
        self.assertEqual(result["files"], len(self.ids))
        self.assertNotIn("论文", json.dumps(result, ensure_ascii=False))
        self.hide_secret()
        self.assertEqual(self.call("term_summary", period="all")[0]["files"], len(self.ids) - 1)
        self.assertTrue(self.call("term_summary", period="decade")[1])

    def test_zotero_lookup(self):
        self.allow(mcp=True)
        result = self.call("zotero_lookup", file_id=self.ids["Vaswani 2017.pdf"])[0]
        self.assertEqual(result["citation"], "Attention Is All You Need (Vaswani et al., 2017)")
        self.assertEqual(result["creators"][0], "Ashish Vaswani")
        text, error = self.call("zotero_lookup", file_id=self.ids["身份证正反面.txt"])
        self.assertTrue(error)
        self.assertIn("Zotero", text)
        self.hide_secret()
        self.assertTrue(self.call("zotero_lookup", file_id=self.ids["学信网在线验证报告.txt"])[1])

    def test_writing_needs_the_second_switch(self):
        self.allow(mcp=True)
        self.assertEqual(self.call("assign_to_checklist", list_id=self.list_id, item="身份证", file_id=self.ids["身份证正反面.txt"]),
                         (self.mcp_server.NOT_ALLOWED_WRITE, True))
        self.assertEqual(self.call("add_route_station", route_id=self.route_id, name="缴费", date="2026-12-15"),
                         (self.mcp_server.NOT_ALLOWED_WRITE, True))
        self.assertEqual(study_checklist.get_list(self.core, self.list_id)["done"], 1)
        self.assertEqual(len(study_timeline.routes(self.core)[0]["stations"]), 2)

    def test_assign_to_checklist(self):
        self.allow(mcp=True, mcp_write=True)
        result, error = self.call("assign_to_checklist", list_id=self.list_id, item="身份证", file_id=self.ids["身份证正反面.txt"])
        self.assertFalse(error, result)
        self.assertEqual((result["ready"], result["total"], result["added"]), (2, 3, True))
        self.assertTrue(self.call("assign_to_checklist", list_id=999, item="身份证", file_id=self.ids["身份证正反面.txt"])[1])
        self.assertTrue(self.call("assign_to_checklist", list_id=self.list_id, item="没有这项", file_id=self.ids["身份证正反面.txt"])[1])
        self.hide_secret(mcp_write=True)
        text, error = self.call("assign_to_checklist", list_id=self.list_id, item="报名表", file_id=self.ids["学信网在线验证报告.txt"])
        self.assertTrue(error)
        self.assertEqual(study_checklist.get_list(self.core, self.list_id)["done"], 2)

    def test_add_route_station(self):
        self.allow(mcp=True, mcp_write=True)
        result, error = self.call("add_route_station", route_id=self.route_id, name="缴费", date="2026-12-15")
        self.assertFalse(error, result)
        self.assertEqual(result["days_left"], 16)
        stations = [station["name"] for station in study_timeline.routes(self.core)[0]["stations"]]
        self.assertEqual(stations, ["网上报名", "缴费", "初试"])
        self.assertTrue(self.call("add_route_station", route_id=self.route_id, name="缴费", date="12月15日")[1])
        self.assertTrue(self.call("add_route_station", route_id=999, name="缴费", date="2026-12-15")[1])
        self.assertTrue(self.call("add_route_station", route_id=self.route_id, name=" ", date="2026-12-15")[1])

    def test_answers_in_the_archive_language(self):
        self.allow(mcp=True, language="zh")
        result = self.call("term_summary", period="all")[0]
        self.assertTrue(all(isinstance(item["type"], str) for item in result["types"]))
        import i18n
        self.assertEqual(i18n.language(), "en")



def QColorName(color):
    from PySide6.QtGui import QColor
    return QColor(color).name()


class PageTests(unittest.TestCase):
    """The page on the made-up student's computer. Adding is caught, so the demo archive stays as it is."""

    @classmethod
    def setUpClass(cls):
        import desktop_app as ui
        from study_demo import prepare_study_demo
        cls.ui = ui
        cls.app = ui.QApplication.instance() or ui.QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(ui.STYLE)
        prepare_study_demo(ui.BASE, "zh")

    def setUp(self):
        import fun
        self.fun = fun
        self.window = self.ui.ArchiveWindow(demo="study", language_override="zh")
        self.window.setAttribute(self.ui.Qt.WA_DontShowOnScreen, True)
        self.window.resize(1440, 900)
        self.window.show()
        self.added = []
        self.window.add_folder = lambda path: self.added.append(path) or True
        # Opening a module can turn it on, which is saved in the demo's shared state: put it back.
        had, saved = "modules" in self.window.config, self.window.config.get("modules")

        def put_back():
            if had:
                self.window.config["modules"] = saved
            else:
                self.window.config.pop("modules", None)
            self.window.save_config()
        self.addCleanup(put_back)
        self.app.processEvents()

    def tearDown(self):
        from i18n import set_language
        self.fun.set_reduced(False)
        self.window.close()
        self.app.processEvents()
        set_language("en")

    def open(self):
        """Opens the page the way the app does, then waits for the folder search to come back.

        Each step is checked on its own, so a failure says where the chain stopped: the page
        was not shown, the search was never started, or it started and nothing came back.
        """
        from PySide6.QtTest import QTest
        self.window.open_module("connect")  # Turns the module on first if the saved demo state has it off.
        page = self.window.study_pages["connect"]
        self.assertEqual(self.window.place, "study:connect")
        self.assertIs(self.window.pages.currentWidget(), page)
        self.assertTrue(page.looking or page.result is not None, "refresh() did not start the folder search")
        for _ in range(100):
            if page.result is not None:
                break
            QTest.qWait(50)
        self.assertIsNotNone(page.result, "the folder search started but its result never reached the page")
        return page

    def test_opens_even_when_the_saved_state_has_the_module_off(self):
        """The study demo keeps its module list between runs, and other checks change it."""
        self.window.config["modules"] = ["checklist", "versions", "timeline"]
        self.window.fill_module_nav()
        self.window.select_place("study:connect")  # Not in the sidebar: the window stays on files.
        self.assertNotEqual(self.window.place, "study:connect")
        page = self.open()
        self.assertIn("connect", self.window.enabled_modules())
        self.assertIsNotNone(page.result)

    def test_cards_show_what_was_found_and_adding_flips_one(self):
        page = self.open()
        self.assertEqual(page.cards["wechat"].tone, "added")
        self.assertEqual(page.cards["qq"].tone, "missing")
        baidu = page.cards["baidu"]
        self.assertEqual((baidu.tone, baidu.action), ("found", "接入"))
        self.assertIn("Zotero 文库：4 篇", page.cards["zotero"].status)
        baidu.trigger()
        self.assertEqual(len(self.added), 1)
        self.assertTrue(self.added[0].endswith("BaiduNetdiskDownload"))
        self.assertEqual((baidu.tone, baidu.action), ("added", "查看"))
        self.assertIn("已接入 2", page.caption())

    def test_copying_a_setup_uses_the_window_command(self):
        from PySide6.QtWidgets import QApplication
        page = self.open()
        page.cards["client:claude"].trigger()
        setup = json.loads(QApplication.clipboard().text())
        self.assertEqual(setup, json.loads(self.window.mcp_setup()))
        page.cards["client:codex"].trigger()
        self.assertIn("[mcp_servers.roostfile]", QApplication.clipboard().text())
        self.assertIn("未开启", page.read_pill.text())

    def test_calendar_card_opens_the_routes(self):
        page = self.open()
        page.cards["calendar"].trigger()
        self.assertEqual(self.window.place, "study:timeline")

    def test_reduced_motion_shows_the_last_frame(self):
        self.fun.set_reduced(True)
        page = self.open()
        self.assertTrue(all(card.appear == 1.0 for card in page.cards.values()))
        page.cards["onedrive"].trigger()
        self.assertEqual(page.cards["onedrive"].check, 1.0)

    def test_switching_to_light_and_back_restyles_the_page(self):
        import theme
        page = self.open()
        saved = self.window.config.get("appearance")

        def restore():
            theme.use("dark")
            if saved is None:
                self.window.config.pop("appearance", None)
            else:
                self.window.config["appearance"] = saved
        self.addCleanup(restore)
        theme.use("dark")
        page.apply_theme()
        card = page.cards["wechat"]

        def card_fill():
            card.appear = 1.0  # Past its entrance, which may still be playing.
            return card.grab().toImage().pixelColor(card.width() // 2, card.height() - 8).name()

        dark_fill = card_fill()
        self.assertIn(theme.DARK["TEXT"].lower(), page.headings[0].styleSheet().lower())
        theme.use("light")
        page.apply_theme()
        self.assertIn(theme.LIGHT["TEXT"].lower(), page.headings[0].styleSheet().lower())
        self.assertIn(theme.LIGHT["TEXT_3"].lower(), page.read_pill.styleSheet().lower())
        self.assertEqual(card_fill(), QColorName(theme.LIGHT["CARD"]))
        self.assertGreaterEqual(theme.contrast(theme.ACCENT, theme.CARD), 4.5)
        theme.use("dark")
        page.apply_theme()
        self.assertIn(theme.DARK["TEXT"].lower(), page.headings[-1].styleSheet().lower())
        self.assertEqual(card_fill(), dark_fill)

    def test_found_apps_are_cards_and_the_rest_fold_into_one_row(self):
        from PySide6.QtWidgets import QFileDialog
        from unittest.mock import patch
        page = self.open()
        shown = [card.key for card in page.found_grid.cards]
        self.assertEqual(shown, ["wechat", "baidu", "onedrive", "zotero"])
        self.assertTrue(all(card.isVisible() for card in page.found_grid.cards))
        self.assertFalse(page.cards["qq"].isVisible())
        missing = [key for key, *_ in page.missing.entries]
        self.assertIn("qq", missing)
        self.assertNotIn("baidu", missing)
        self.assertEqual(page.missing_heading.text(), f"没找到的 {len(missing)} 个")
        self.assertEqual(page.missing.buttons, {})  # Folded: names only, no buttons.
        page.missing.set_open(True)
        self.assertEqual(set(page.missing.buttons), set(missing))
        self.assertEqual(page.missing.buttons["qq"].text(), "手动选择")
        with tempfile.TemporaryDirectory() as folder, patch.object(QFileDialog, "getExistingDirectory", return_value=folder):
            page.missing.buttons["qq"].click()
            self.assertEqual(self.added, [folder])
        self.assertIn("qq", [card.key for card in page.found_grid.cards])  # Chosen by hand, it is found now.
        self.assertNotIn("qq", [key for key, *_ in page.missing.entries])
        page.missing.set_open(False)
        self.assertEqual(page.missing.buttons, {})

    def test_one_primary_button_on_the_first_app_not_added_yet(self):
        from PySide6.QtWidgets import QPushButton
        page = self.open()
        self.app.processEvents()

        def primaries():
            return [b for b in page.findChildren(QPushButton) if b.objectName() == "primary" and b.isVisibleTo(page)]
        self.assertEqual(primaries(), [page.cards["baidu"].button])
        self.assertEqual(page.cards["baidu"].button.text(), "接入")
        self.assertEqual(page.cards["wechat"].button.objectName(), "")  # Secondary, like every other card's button.
        page.cards["baidu"].button.click()
        self.assertEqual(primaries(), [page.cards["onedrive"].button])
        page.cards["onedrive"].trigger()
        page.cards["zotero"].trigger()
        self.assertEqual(primaries(), [])  # Everything found is in: no primary left to press.

    def test_cards_say_how_much_was_found_and_keep_paths_in_the_tooltip(self):
        page = self.open()
        for key in ("wechat", "baidu", "onedrive"):
            card = page.cards[key]
            paths = [str(item["path"]) for item in page.states() if item["key"] == key]
            with self.subTest(key=key):
                self.assertTrue(card.status.startswith("找到 1 个文件夹"), card.status)
                self.assertIn("份文件", card.status)
                for path in paths:
                    self.assertNotIn(path, card.status + card.detail)
                    self.assertIn(path, card.toolTip())
        self.assertIn("还没接入", page.cards["baidu"].detail)
        self.assertEqual(page.cards["wechat"].detail, "已接入")

    def test_the_promise_sits_in_a_hint_bar_with_a_quiet_look_again(self):
        page = self.open()
        self.assertIn("不会改动其他软件的数据", page.intro.text())
        self.assertIs(page.intro.parent(), page.hint_bar)
        self.assertFalse(page.lock.pixmap().isNull())
        self.assertEqual(page.again.objectName(), "quiet")
        self.assertIs(page.again.parent(), page.hint_bar)


if __name__ == "__main__":
    unittest.main()
