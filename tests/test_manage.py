"""0.4's file management: one-sentence questions, packs, move plans with undo, and USB drives remembered."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".vendor"), str(ROOT)]
import agent_bridge as bridge
import ask
import moves
import packs
import removable
from core import ArchiveCore
from mcp_server import Server, ToolError


class Archive(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "home"
        wechat = self.source / "WeChat Files" / "wxid_demo" / "FileStorage" / "File" / "2026-12"
        self.downloads = self.source / "下载"
        wechat.mkdir(parents=True)
        self.downloads.mkdir()
        (wechat / "大物期末复习安排.txt").write_text(
            "大学物理期末复习安排 授课教师王老师 " + " ".join(f"第{n}周 内容{n}" for n in range(1, 7))
            + " 第7周 稳恒磁场与安培环路定理 第8周 电磁感应", encoding="utf-8")
        (self.downloads / "高数期末复习安排.txt").write_text("高等数学期末复习安排 第7周 定积分及其应用", encoding="utf-8")
        (self.downloads / "大物复习范围_学长版.txt").write_text("大学物理期末复习范围 2025 学长整理 第7周 静电场中的导体", encoding="utf-8")
        for n in range(30):
            (self.source / f"杂项{n}.txt").write_text(f"老师说的第{n}件事，和考试无关", encoding="utf-8")
        with zipfile.ZipFile(self.downloads / "大物往年题.zip", "w") as bundle:
            bundle.writestr("大物往年题/2022期末A卷.txt", "2022年期末A卷 选择题第4题：关于高斯定理的说法")
            bundle.writestr("大物往年题/2023期末B卷.txt", "2023年期末B卷 计算题第3题：用高斯定理求均匀带电球体的电场")
        (self.downloads / "简历.txt").write_text("简历 一份", encoding="utf-8")
        (self.downloads / "简历(1).txt").write_text("简历 一份", encoding="utf-8")
        self.data = self.root / "data"
        self.core = ArchiveCore(self.data)
        self.core.add_source(self.source)
        self.core.scan_all()
        self.allow(mcp=True)
        self.server = Server(self.data)

    def allow(self, **settings):
        (self.data / "ui-state.json").write_text(json.dumps(settings), encoding="utf-8")

    def ids(self, *names):
        rows = {row["name"]: row["id"] for row in self.core.search(limit=500)}
        return [rows[name] for name in names]


class AskTests(Archive):
    def test_a_whole_sentence_finds_the_answer_without_cutting_words(self):
        reply = self.server.call("ask_files", {"question": "老师在微信里发过大学物理的期末复习安排，第七周考什么？"})
        top = reply["files"][0]
        self.assertEqual(top["name"], "大物期末复习安排.txt")
        self.assertIn("第7周 稳恒磁场与安培环路定理", top["passage"])
        self.assertEqual(top["from"], "WeChat")
        self.assertIn("期末复习安排", reply["words"])
        self.assertNotIn("什么", reply["words"])
        self.assertEqual(reply["listed_first"], ["received in WeChat"])
        self.assertIn("roostfile_did", reply)

    def test_a_zip_member_answers(self):
        top = self.server.call("ask_files", {"question": "大学物理往年题里考过用高斯定理算电场的大题吗"})["files"][0]
        self.assertEqual(top["name"], "大物往年题.zip")
        self.assertEqual(top["inside"], "大物往年题/2023期末B卷.txt")
        self.assertIn("计算题第3题", top["passage"])

    def test_a_question_about_nothing_in_the_archive(self):
        reply = self.server.call("ask_files", {"question": "量子色动力学的渐近自由"})
        self.assertEqual(reply["files"], [])
        self.assertIn("note", reply)

    def test_cut_prefers_long_rare_stretches_and_skips_question_words(self):
        counts = {"期末复习安排": 2, "复习": 3, "安排": 3, "期末": 3, "大学物理": 2, "第七周": 0, "第7周": 3, "老师": 40, "什么": 1}
        words = ask.cut(["大学物理期末复习安排", "第七周考什么"], lambda word: counts.get(word, 0), 50,
                        lambda word: (word, "第7周") if word == "第七周" else (word,))
        self.assertEqual([word for word, _ in words], ["大学物理", "期末复习安排", "第七周"])
        common = ask.cut(["老师"], lambda word: counts.get(word, 0), 50, lambda word: (word,))
        self.assertEqual(common, [])  # In 40 of 50 files: too common to rank by.


class PackTests(Archive):
    def setUp(self):
        super().setUp()
        self.home = self.root / "person"
        (self.home / "Documents").mkdir(parents=True)

    def test_a_pack_holds_links_to_the_newest_one_of_each_copy(self):
        rows = [self.core.get_file(file_id) for file_id in self.ids("简历.txt", "简历(1).txt", "大物期末复习安排.txt")]
        result = packs.make_pack(self.core, self.data, rows, "求职材料", home=self.home, system="posix")
        folder = self.home / "Documents" / "栖档整理" / "求职材料"
        self.assertEqual(Path(result["folder"]), folder)
        self.assertEqual(result["copies_left_out"], 1)
        self.assertEqual(len(result["added"]), 2)
        links = sorted(path.name for path in folder.iterdir())
        self.assertEqual(len(links), 2)
        self.assertTrue(all((folder / name).is_symlink() for name in links))
        again = packs.make_pack(self.core, self.data, rows, "求职材料", home=self.home, system="posix")
        self.assertEqual(again["added"], [])
        self.assertEqual(again["already_in"], 2)
        self.assertEqual(packs.list_packs(self.data)[0]["files"], 2)
        self.assertTrue((self.downloads / "简历.txt").exists() and (self.downloads / "简历(1).txt").exists())  # Nothing moved.

    def test_copies_never_overwrite(self):
        rows = [self.core.get_file(file_id) for file_id in self.ids("高数期末复习安排.txt")]
        folder = self.home / "Documents" / "Roostfile packs" / "send"
        folder.mkdir(parents=True)
        (folder / "高数期末复习安排.txt").write_text("the person's own", encoding="utf-8")
        result = packs.make_pack(self.core, self.data, rows, "send", mode="copies", home=self.home, chinese=False, system="posix")
        self.assertEqual((folder / "高数期末复习安排.txt").read_text(encoding="utf-8"), "the person's own")
        self.assertTrue((folder / "高数期末复习安排 (2).txt").is_file())
        self.assertEqual(result["mode"], "copies")

    def test_windows_shortcuts_are_made_by_one_script(self):
        ran = []

        def run(command):
            ran.append(command)
            script = Path(command[-1]).read_text(encoding="utf-8-sig")
            self.assertIn("CreateShortcut", script)
            for line in script.splitlines():
                if "Move-Item" in line:
                    target = line.split("-Destination '")[1].split("' -Force")[0].replace("''", "'")
                    Path(target).write_bytes(b"lnk")
        rows = [self.core.get_file(file_id) for file_id in self.ids("高数期末复习安排.txt")]
        result = packs.make_pack(self.core, self.data, rows, "期末", home=self.home, system="nt", run=run)
        self.assertEqual(len(ran), 1)
        self.assertEqual(result["added"], ["高数期末复习安排.txt"])
        self.assertTrue((self.home / "Documents" / "栖档整理" / "期末" / "高数期末复习安排.txt.lnk").exists())

    def test_pack_folders_are_never_read_into_the_archive(self):
        inside = self.source / "栖档整理" / "期末"
        inside.mkdir(parents=True)
        (inside / "副本.txt").write_text("复习安排的副本", encoding="utf-8")
        self.core.scan_all()
        self.assertNotIn("副本.txt", [row["name"] for row in self.core.search(limit=500)])

    def test_the_tool_needs_permission_for_changes(self):
        with self.assertRaises(ToolError):
            self.server.call("make_pack", {"title": "期末", "query": "复习安排"})


class MoveTests(Archive):
    def rows(self, *names):
        return {file_id: self.core.get_file(file_id) for file_id in self.ids(*names)}

    def test_a_plan_moves_nothing_until_applied_and_undo_puts_it_back(self):
        rows = self.rows("高数期末复习安排.txt", "简历(1).txt")
        gaoshu, copy = self.ids("高数期末复习安排.txt", "简历(1).txt")
        plan = moves.propose(self.core, self.data, rows, [{"file_id": gaoshu, "folder": "课程/高数", "name": "期末安排"}], [copy])
        origin = self.downloads / "高数期末复习安排.txt"
        self.assertTrue(origin.exists())
        targets = {entry["file_id"]: Path(entry["to"]) for entry in plan["entries"]}
        self.assertEqual(targets[gaoshu], self.source / "课程" / "高数" / "期末安排.txt")  # The extension stays.
        self.assertEqual(targets[copy].parent.parent.name, "栖档回收区")
        result = moves.apply(self.data, plan["id"])
        self.assertEqual(result["counts"], {"moved": 2})
        self.assertFalse(origin.exists())
        self.assertTrue(targets[gaoshu].is_file() and targets[copy].is_file())
        undone = moves.undo(self.data, plan["id"])
        self.assertEqual(undone["status"], "undone")
        self.assertTrue(origin.exists() and (self.downloads / "简历(1).txt").exists())
        self.assertFalse(targets[copy].parent.exists())  # The emptied dated set-aside folder goes too.

    def test_plans_stay_inside_the_archive_and_never_overwrite(self):
        rows = self.rows("高数期末复习安排.txt")
        [gaoshu] = self.ids("高数期末复习安排.txt")
        with self.assertRaises(moves.PlanError):
            moves.propose(self.core, self.data, rows, [{"file_id": gaoshu, "folder": str(self.root / "outside")}])
        with self.assertRaises(moves.PlanError):
            moves.propose(self.core, self.data, rows, [{"file_id": gaoshu, "name": "a/b"}])
        (self.source / "期末安排.txt").write_text("someone else's", encoding="utf-8")
        plan = moves.propose(self.core, self.data, rows, [{"file_id": gaoshu, "folder": str(self.source), "name": "期末安排.txt"}])
        self.assertEqual(Path(plan["entries"][0]["to"]).name, "期末安排 (2).txt")

    def test_a_file_changed_after_the_plan_is_skipped(self):
        rows = self.rows("高数期末复习安排.txt")
        [gaoshu] = self.ids("高数期末复习安排.txt")
        plan = moves.propose(self.core, self.data, rows, [{"file_id": gaoshu, "folder": "课程"}])
        (self.downloads / "高数期末复习安排.txt").write_text("改过了，长度不一样了", encoding="utf-8")
        result = moves.apply(self.data, plan["id"])
        self.assertEqual(result["counts"], {"changed since the plan": 1})
        self.assertTrue((self.downloads / "高数期末复习安排.txt").exists())

    def test_the_tool_needs_the_switch_and_write_permission_then_waits_for_the_window(self):
        [gaoshu] = self.ids("高数期末复习安排.txt")
        self.allow(mcp=True, mcp_write=True)
        with self.assertRaises(ToolError) as caught:
            self.server.call("propose_moves", {"moves": [{"file_id": gaoshu, "folder": "课程"}]})
        self.assertIn("off", str(caught.exception))
        self.allow(mcp=True, mcp_write=True, allow_moves=True)
        reply = self.server.call("propose_moves", {"moves": [{"file_id": gaoshu, "folder": "课程"}], "reason": "按科目整理"})
        self.assertEqual(reply["status"], "proposed")
        [request] = bridge.pending(self.data)
        self.assertEqual((request["kind"], request["plan_id"]), ("moves", reply["plan_id"]))
        self.assertTrue((self.downloads / "高数期末复习安排.txt").exists())
        self.assertEqual(self.server.call("move_status", {"plan_id": reply["plan_id"]})["status"], "proposed")


class WindowMoveTests(Archive):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_only_allow_in_the_window_moves_and_only_with_the_switch_on(self):
        import agent_window
        from test_agent_window import Host
        host = Host(self.data)
        host.core = self.core
        watcher = agent_window.AgentRequests(host, self.data, ask=lambda request: None)
        watcher.timer.stop()
        rows = {file_id: self.core.get_file(file_id) for file_id in self.ids("高数期末复习安排.txt")}
        [gaoshu] = rows
        plan = moves.propose(self.core, self.data, rows, [{"file_id": gaoshu, "folder": "课程"}])
        request = bridge.submit_moves(self.data, "WorkBuddy", plan["id"])
        watcher.ask_moves_fn = lambda request, plan: True
        watcher.tick()  # The switch is off in the window: refused without asking.
        self.assertFalse(bridge.answer_of(self.data, request)["allowed"])
        self.assertEqual(moves.load(self.data, plan["id"])["status"], "declined")
        host.config["allow_moves"] = True
        plan = moves.propose(self.core, self.data, rows, [{"file_id": gaoshu, "folder": "课程"}])
        request = bridge.submit_moves(self.data, "WorkBuddy", plan["id"])
        watcher.ask_moves_fn = lambda request, plan: False
        watcher.tick()
        self.assertFalse(bridge.answer_of(self.data, request)["allowed"])
        self.assertTrue((self.downloads / "高数期末复习安排.txt").exists())
        plan = moves.propose(self.core, self.data, rows, [{"file_id": gaoshu, "folder": "课程"}])
        request = bridge.submit_moves(self.data, "WorkBuddy", plan["id"])
        watcher.ask_moves_fn = lambda request, plan: True
        watcher.tick()
        self.assertTrue(bridge.answer_of(self.data, request)["allowed"])
        self.assertTrue((self.source / "课程" / "高数期末复习安排.txt").exists())
        self.assertEqual(host.scans, 1)

    def test_the_dialog_lists_every_move(self):
        import agent_window
        import i18n
        i18n.set_language("zh")
        self.addCleanup(i18n.set_language, "en")
        rows = {file_id: self.core.get_file(file_id) for file_id in self.ids("高数期末复习安排.txt", "简历(1).txt")}
        gaoshu, copy = self.ids("高数期末复习安排.txt", "简历(1).txt")
        plan = moves.propose(self.core, self.data, rows, [{"file_id": gaoshu, "folder": "课程"}], [copy], reason="整理下载")
        dialog = agent_window.MovesDialog({"client": "WorkBuddy"}, plan)
        texts = [label.text() for label in dialog.findChildren(agent_window.QLabel)]
        self.assertIn("「WorkBuddy」想移动 2 个文件", texts)
        listing = dialog.findChild(agent_window.QListWidget)
        self.assertEqual(listing.count(), 2)
        self.assertIn("放进栖档回收区", listing.item(1).text())


class AfterScanTests(Archive):
    def test_after_a_scan_fingerprints_are_filled_and_a_newer_version_is_announced_once(self):
        import manager_hooks
        with self.core._connect() as db:
            db.execute("UPDATE files SET content_hash=''")
        (self.downloads / "大物期末复习安排(1).txt").write_text(
            "大学物理期末复习安排 授课教师王老师 第7周 稳恒磁场与安培环路定理 第9周 电容器 12月20日前交实验报告", encoding="utf-8")
        self.core.scan_all()
        first = manager_hooks.after_scan(self.core, self.data, "zh")
        with self.core._connect() as db:
            empty = db.execute("SELECT COUNT(*) FROM files WHERE content_hash='' AND missing=0").fetchone()[0]
        self.assertEqual(empty, 0)
        self.assertLessEqual(len(first), manager_hooks.MAX_LINES)
        self.assertTrue(all(isinstance(line, str) for line in first))
        self.assertEqual(manager_hooks.after_scan(self.core, self.data, "zh"), [])  # Each thing is said once.


class RemovableTests(Archive):
    def probe(self, letter="E", serial=1234):
        root = self.root / f"drive{letter}"
        return lambda: [{"root": str(root) + os.sep, "removable": True, "label": "蓝色", "serial": serial}]

    def test_a_stick_is_remembered_found_under_a_new_letter_and_noted_when_away(self):
        stick = self.root / "driveE" / "课件"
        stick.mkdir(parents=True)
        (stick / "第3课终稿.txt").write_text("第3课 浮力", encoding="utf-8")
        source_id = self.core.add_source(stick)
        self.core.scan_all()
        source_id = next(source["id"] for source in self.core.sources() if source["path"].endswith("课件"))
        self.assertIsNotNone(removable.remember(self.core, source_id, stick, probe=self.probe("E")))
        moved_root = self.root / "driveF"
        (self.root / "driveE").rename(moved_root)  # Unplugged, and back as F:.
        rows = [row for row in self.core.search(limit=500) if row["name"] == "第3课终稿.txt"]
        self.assertIn("蓝色", removable.offline_note(self.core, rows)[rows[0]["id"]])
        moved = removable.relocate(self.core, probe=self.probe("F"))
        self.assertEqual(len(moved), 1)
        row = self.core.get_file(rows[0]["id"])
        self.assertTrue(Path(row["path"]).is_file())
        self.assertEqual(removable.offline_note(self.core, [row]), {})

    def test_new_sticks_are_offered_once(self):
        stick = self.root / "driveE"
        stick.mkdir()
        offered = removable.new_sticks(self.core, probe=self.probe("E"), count=lambda root: 40)
        self.assertEqual(len(offered), 1)
        self.assertEqual(removable.new_sticks(self.core, declined=[1234], probe=self.probe("E"), count=lambda root: 40), [])
        self.assertEqual(removable.new_sticks(self.core, probe=self.probe("E"), count=lambda root: 2), [])

    def test_no_drives_off_windows(self):
        if os.name != "nt":
            self.assertEqual(removable.drives(), [])


if __name__ == "__main__":
    unittest.main()
