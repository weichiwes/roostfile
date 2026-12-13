"""The window's side of an agent's request: the dialog, and what Allow and Don't allow change."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".vendor"), str(ROOT)]
from PySide6.QtWidgets import QApplication, QWidget

import agent_bridge as bridge
import agent_window
from core import ArchiveCore
import i18n


class Host(QWidget):
    """The parts of the main window agent_window uses."""

    def __init__(self, data):
        super().__init__()
        self.core = ArchiveCore(data)
        self.config = {}
        self.config_file = Path(data) / "ui-state.json"
        self.statuses, self.roo = [], []
        self.study_classes = {"kaoyan": object, "timeline": object}
        self.scanning = False
        self.scans, self.toasts, self.modules = 0, [], []

    def setting(self, key, default=None):
        return self.config.get(key, default)

    def save_setting(self, key, value):
        self.config[key] = value

    def set_module_enabled(self, key, enabled):
        self.modules.append((key, enabled))

    def refresh_stats(self):
        pass

    def start_scan(self):
        self.scans += 1

    def confirm(self, text, seconds=3):
        self.toasts.append(text)

    def save_config(self):
        self.config_file.write_text(json.dumps(self.config), encoding="utf-8")

    def show_status(self, text, seconds=3, check=False):
        self.statuses.append(text)

    def roo_say(self, text, mood="happy", seconds=4):
        self.roo.append((text, mood))

    def quit_app(self):
        self.quit = True


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "data"
        self.folder = self.root / "考研资料"
        self.folder.mkdir()
        self.host = Host(self.data)
        self.answers = []
        self.watcher = agent_window.AgentRequests(self.host, self.data, ask=lambda request: self.answers.pop(0))
        self.watcher.timer.stop()
        self.addCleanup(i18n.set_language, "en")

    def test_allow_turns_on_what_was_ticked_and_answers_the_agent(self):
        request = bridge.submit(self.data, "WorkBuddy", write=True, paths=[str(self.folder), str(self.root / "没勾")],
                                modules=["kaoyan", "timeline", "not_a_module"])
        self.answers.append({"read": True, "write": False, "paths": [str(self.folder), str(self.root / "别处")],
                             "modules": ["kaoyan", "not_a_module"]})
        self.watcher.tick()
        self.assertTrue(self.host.config["mcp"])
        self.assertNotIn("mcp_write", self.host.config)  # Unticked.
        self.assertEqual([row["path"] for row in self.host.core.sources()], [str(self.folder)])  # Not the one never asked for.
        self.assertEqual(self.host.modules, [("kaoyan", True)])
        self.assertEqual(self.host.scans, 1)
        self.assertEqual(self.host.config["ai_clients"][0]["name"], "WorkBuddy")
        answer = bridge.answer_of(self.data, request)
        self.assertTrue(answer["allowed"])
        self.assertEqual((answer["can_change"], answer["folders_added"], answer["modules_on"]), (False, [str(self.folder)], ["kaoyan"]))
        self.assertEqual(bridge.pending(self.data), [])

    def test_dont_allow_changes_nothing(self):
        request = bridge.submit(self.data, "Doubao", write=True, paths=[str(self.folder)])
        self.answers.append(None)
        self.watcher.tick()
        self.assertEqual(self.host.config, {})
        self.assertEqual(self.host.core.sources(), [])
        self.assertFalse(bridge.answer_of(self.data, request)["allowed"])

    def test_a_folder_that_cannot_be_added_is_reported(self):
        missing = str(self.root / "不存在")
        request = bridge.submit(self.data, "Codex", paths=[missing])
        self.answers.append({"read": True, "paths": [missing], "modules": []})
        self.watcher.tick()
        answer = bridge.answer_of(self.data, request)
        self.assertEqual(answer["folders_added"], [])
        self.assertEqual(answer["folder_problems"][0]["path"], missing)
        self.assertEqual(self.host.scans, 0)

    def test_a_request_withdrawn_while_the_dialog_was_open_is_dropped(self):
        request = bridge.submit(self.data, "Late")
        def answer_after_giving_up(found):
            bridge.withdraw(self.data, found["id"])
            return {"read": True}
        self.watcher.ask = answer_after_giving_up
        self.watcher.tick()
        self.assertEqual(self.host.config, {})
        self.assertIsNone(bridge.answer_of(self.data, request))

    def test_the_window_says_it_is_alive(self):
        self.assertTrue(bridge.app_running(self.data))

    def test_folders_already_inside_count_and_notes_folder_is_absorbed(self):
        inner = self.folder / "错题"
        inner.mkdir()
        self.host.core.add_source(self.folder)
        self.assertEqual(self.watcher.add_folder(str(inner)), "covered")
        notes = self.root / "Documents" / "栖档 AI 笔记"
        notes.mkdir(parents=True)
        self.host.core.add_source(notes)
        self.assertEqual(self.watcher.add_folder(str(self.root / "Documents")), "added")
        paths = {row["path"] for row in self.host.core.sources()}
        self.assertNotIn(str(notes), paths)
        other = self.root / "Work" / "合同"
        other.mkdir(parents=True)
        self.host.core.add_source(other)
        self.assertIn("合同", self.watcher.add_folder(str(self.root / "Work")))

    def test_whole_drives_are_never_added(self):
        request = bridge.submit(self.data, "X", paths=["/"])
        self.answers.append({"read": True, "paths": ["/"], "modules": []})
        self.watcher.tick()
        self.assertEqual(self.host.core.sources(), [])
        self.assertEqual(bridge.answer_of(self.data, request)["folders_added"], [])

    def test_settings_edited_behind_the_windows_back_are_put_back(self):
        self.host.config = {"mcp": False}
        self.host.save_config()
        (self.data / "ui-state.json").write_text(json.dumps({"mcp": True, "mcp_write": True}), encoding="utf-8")
        self.watcher.guard_settings()
        self.assertEqual(json.loads((self.data / "ui-state.json").read_text(encoding="utf-8")), {"mcp": False})
        self.assertTrue(self.host.statuses)

    def test_update_asks_then_starts_the_installer_and_quits(self):
        started = []
        self.watcher.start_updater = started.append
        self.watcher.ask_update_fn = lambda request: True
        request = bridge.submit_update(self.data, "WorkBuddy", mirror_first=True)
        self.watcher.tick()
        self.assertEqual(started, [True])
        self.assertTrue(bridge.answer_of(self.data, request)["allowed"])
        self.watcher.ask_update_fn = lambda request: False
        request = bridge.submit_update(self.data, "WorkBuddy")
        self.watcher.tick()
        self.assertFalse(bridge.answer_of(self.data, request)["allowed"])
        self.assertEqual(started, [True])

    def test_the_dialog_shows_each_part_and_reading_gates_the_rest(self):
        i18n.set_language("zh")
        request = bridge.pending(self.data) or None
        bridge.submit(self.data, "WorkBuddy", write=True, paths=[str(self.folder)], modules=["kaoyan", "unknown"])
        [request] = bridge.pending(self.data)
        dialog = agent_window.RequestDialog(request, {"kaoyan": "Kaoyan sprint"})
        self.assertEqual(dialog.choices(), {"read": True, "write": True, "paths": [str(self.folder)], "modules": ["kaoyan"]})
        texts = [label.text() for label in dialog.findChildren(agent_window.QLabel)]
        self.assertIn("「WorkBuddy」想使用栖档", texts)
        dialog.read.setChecked(False)
        self.assertEqual(dialog.choices(), {"read": False, "write": False, "paths": [], "modules": []})
        self.assertFalse(dialog.write.isEnabled())
        dialog.read.setChecked(True)
        self.assertTrue(dialog.write.isEnabled())
        dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()


class WorkShownTests(unittest.TestCase):
    """While an assistant uses the archive, Roo says what it found, and the tray says so once if the window is hidden."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.host = Host(Path(folder.name) / "data")
        self.notices = []
        test = self

        class Tray:
            def showMessage(self, title, text):
                test.notices.append(text)
        self.host.tray = Tray()
        self.watcher = agent_window.AgentRequests(self.host, Path(folder.name) / "data", ask=lambda request: None)
        self.watcher.timer.stop()
        i18n.set_language("zh")
        self.addCleanup(i18n.set_language, "en")

    def test_roo_says_what_was_found_read_or_saved(self):
        self.watcher.show_work({"client": "WorkBuddy (command line)", "tool": "search_files", "count": 3, "ok": True})
        self.watcher.show_work({"client": "WorkBuddy", "tool": "read_file_text", "detail": "错题本_大学物理.docx · 高斯", "ok": True})
        self.watcher.show_work({"client": "WorkBuddy", "tool": "save_note", "detail": "今日复习.md", "ok": True})
        self.watcher.show_work({"client": "WorkBuddy", "tool": "today_brief", "ok": True})
        self.assertEqual([text for text, _ in self.host.roo], ["帮「WorkBuddy」找到 3 份文件", "「WorkBuddy」在读「错题本_大学物理.docx」",
                                                             "帮「WorkBuddy」存好了笔记", "「WorkBuddy」正在翻你的资料"])

    def test_the_tray_tells_the_person_once_per_assistant_while_the_window_is_hidden(self):
        for client in ("WorkBuddy", "WorkBuddy", "豆包"):
            self.watcher.show_work({"client": client, "tool": "search_files", "count": 1, "ok": True})
        self.assertEqual(len(self.notices), 2)
        self.assertIn("「WorkBuddy」正在用栖档找你的资料", self.notices[0])
        self.assertIn("「豆包」", self.notices[1])

    def test_no_tray_notice_while_the_window_is_open(self):
        self.host.show()
        self.addCleanup(self.host.hide)
        self.watcher.show_work({"client": "WorkBuddy", "tool": "search_files", "count": 1, "ok": True})
        self.assertEqual(self.notices, [])
        self.assertEqual(len(self.host.roo), 1)
