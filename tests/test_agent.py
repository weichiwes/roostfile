"""AI agents: the request the window answers, the roostfile command line, and the tools added for agents."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import agent_bridge as bridge
from core import ArchiveCore
import mcp_server
import roostfile_cli as cli


class Scratch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "data"
        self.source = self.root / "资料"
        self.source.mkdir()
        (self.source / "肖四2027.txt").write_text("政治 肖秀荣 四套卷 二零二七版 第一套", encoding="utf-8")
        (self.source / "错题本.txt").write_text("马原 错题：矛盾的同一性和斗争性", encoding="utf-8")
        self.core = ArchiveCore(self.data)
        self.core.add_source(self.source)
        self.core.scan_all()

    def allow(self, **settings):
        (self.data / "ui-state.json").write_text(json.dumps(settings), encoding="utf-8")

    def run_cli(self, *argv):
        out = io.StringIO()
        code = cli.run(["--data", str(self.data), *argv], out=out)
        return code, json.loads(out.getvalue())


class BridgeTests(Scratch):
    def test_a_request_waits_until_the_window_answers(self):
        request = bridge.submit(self.data, "WorkBuddy", write=True, paths=[str(self.source)], modules=["kaoyan"])
        [found] = bridge.pending(self.data)
        self.assertEqual((found["id"], found["client"], found["read"], found["write"]), (request, "WorkBuddy", True, True))
        self.assertEqual((found["paths"], found["modules"]), ([str(self.source)], ["kaoyan"]))
        bridge.respond(self.data, request, True, can_change=True)
        self.assertEqual(bridge.pending(self.data), [])
        answer = bridge.wait(self.data, request, timeout=1)
        self.assertTrue(answer["allowed"])
        self.assertFalse(bridge.still_waiting(self.data, request))

    def test_an_unanswered_request_is_withdrawn_and_never_shown_late(self):
        ticks = iter(range(100))
        request = bridge.submit(self.data, "Doubao")
        self.assertIsNone(bridge.wait(self.data, request, timeout=3, clock=lambda: next(ticks), sleep=lambda s: None))
        self.assertEqual(bridge.pending(self.data), [])
        bridge.respond(self.data, request, True)  # The window answers after the agent gave up.
        self.assertFalse((bridge.folder(self.data) / f"{request}.answer.json").exists())

    def test_old_requests_expire(self):
        bridge.submit(self.data, "Old", clock=lambda: time.time() - bridge.EXPIRES - 5)
        self.assertEqual(bridge.pending(self.data), [])
        self.assertEqual([p for p in bridge.folder(self.data).iterdir() if p.suffix == ".json"], [])

    def test_names_are_cleaned_and_lists_capped(self):
        self.assertEqual(bridge.clean_client("Work\x00Buddy<script>"), "WorkBuddyscript")
        self.assertEqual(bridge.clean_client(""), "An AI assistant")
        self.assertEqual(len(bridge.clean_client("x" * 99)), 40)
        bridge.submit(self.data, "A", paths=[f"C:\\{n}" for n in range(50)])
        self.assertEqual(len(bridge.pending(self.data)[0]["paths"]), bridge.MAX_PATHS)

    def test_broken_files_are_ignored(self):
        bridge.folder(self.data).mkdir(parents=True)
        (bridge.folder(self.data) / "junk.json").write_text("{not json", encoding="utf-8")
        (bridge.folder(self.data) / "other.json").write_text(json.dumps({"id": "x", "kind": "format_disk", "created": time.time()}), encoding="utf-8")
        self.assertEqual(bridge.pending(self.data), [])

    def test_the_window_counts_as_running_only_while_it_touches_the_file(self):
        self.assertFalse(bridge.app_running(self.data))
        bridge.touch_alive(self.data)
        self.assertTrue(bridge.app_running(self.data))
        self.assertFalse(bridge.app_running(self.data, clock=lambda: time.time() + bridge.ALIVE_SECONDS + 5))


class CommandLineTests(Scratch):
    def test_nothing_is_readable_until_the_person_allows_it(self):
        code, reply = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertFalse(reply["can_read"])
        self.assertNotIn("files", reply)
        self.assertIn("connect", reply["next"])
        code, reply = self.run_cli("search", "肖四")
        self.assertEqual(code, cli.EXIT_NOT_ALLOWED)
        self.assertFalse(reply["ok"])
        self.assertIn("connect", reply["hint"])
        self.assertEqual(reply["check"], "栖档")

    def test_search_and_read_once_allowed(self):
        self.allow(mcp=True)
        code, reply = self.run_cli("search", "肖四", "2027")
        self.assertEqual(code, 0)
        [found] = reply["files"]
        self.assertEqual(found["name"], "肖四2027.txt")
        code, reply = self.run_cli("read", str(found["id"]), "--query", "四套卷")
        self.assertEqual(code, 0)
        self.assertIn("四套卷", reply["passages"][0]["text"])
        code, reply = self.run_cli("status")
        self.assertEqual((reply["files"], reply["folders"]), (2, [str(self.source)]))

    def test_changing_things_needs_the_second_switch(self):
        self.allow(mcp=True)
        ids = [row["id"] for row in self.core.search_page(limit=5)["rows"]]
        code, reply = self.run_cli("call", "add_to_collection", json.dumps({"collection": "政治", "file_ids": ids}))
        self.assertEqual(code, cli.EXIT_NOT_ALLOWED)
        self.allow(mcp=True, mcp_write=True)
        code, reply = self.run_cli("call", "add_to_collection", json.dumps({"collection": "政治", "file_ids": ids}))
        self.assertEqual((code, len(reply["added"])), (0, 2))

    def test_call_reports_bad_arguments_as_json(self):
        self.allow(mcp=True)
        code, reply = self.run_cli("call", "search_files", "{oops")
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("not JSON", reply["error"])
        code, reply = self.run_cli("call", "no_such_tool")
        self.assertIn("no tool called", reply["error"])

    def test_tools_lists_every_mcp_tool(self):
        code, reply = self.run_cli("tools")
        self.assertEqual([item["name"] for item in reply["tools"]], [item["name"] for item in mcp_server.ALL_TOOLS])
        self.assertTrue(next(item for item in reply["tools"] if item["name"] == "add_to_collection")["changes_things"])

    def window(self, decide, delay=0.05):
        """A stand-in for the window: answers the first request the way decide says, as agent_window would."""
        def answer():
            for _ in range(200):
                found = bridge.pending(self.data)
                if found:
                    request = found[0]
                    allowed = decide(request)
                    if allowed:
                        self.allow(mcp=True, mcp_write=request["write"])
                    bridge.respond(self.data, request["id"], allowed, can_change=request["write"])
                    return
                time.sleep(delay)
        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)

    def test_connect_starts_the_window_and_waits_for_the_answer(self):
        launched = []
        self.window(lambda request: True)
        with patch.object(cli, "launch_app", lambda *a: (launched.append(1), bridge.touch_alive(self.data))):
            code, reply = self.run_cli("connect", "--client", "WorkBuddy", "--write", "--timeout", "10")
        self.assertEqual(code, 0, reply)
        self.assertEqual(launched, [1])
        self.assertTrue(reply["allowed"])
        self.assertTrue(reply["can_change"])
        # Asked again once allowed: no second dialog.
        code, reply = self.run_cli("connect", "--client", "WorkBuddy", "--write")
        self.assertEqual((code, reply.get("already")), (0, True))

    def test_a_refusal_is_reported_and_changes_nothing(self):
        bridge.touch_alive(self.data)
        self.window(lambda request: False)
        code, reply = self.run_cli("connect", "--client", "Doubao", "--timeout", "10")
        self.assertEqual(code, cli.EXIT_DECLINED)
        self.assertTrue(reply["answered"])
        self.assertFalse((self.data / "ui-state.json").exists())

    def test_connect_checks_folders_before_asking(self):
        code, reply = self.run_cli("connect", "--folder", "relative/path")
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("Not a folder", reply["error"])
        self.assertEqual(bridge.pending(self.data), [])

    def test_a_folder_already_added_needs_no_new_question(self):
        self.allow(mcp=True)
        code, reply = self.run_cli("connect", "--folder", str(self.source))
        self.assertEqual((code, reply.get("already")), (0, True))
        other = self.root / "下载"
        other.mkdir()
        bridge.touch_alive(self.data)
        seen = []
        self.window(lambda request: seen.append(request["paths"]) or False)
        self.run_cli("connect", "--folder", str(other), "--timeout", "10")
        self.assertEqual(seen, [[str(other)]])

    def test_no_window_means_no_question(self):
        ticks = iter(range(1000))
        with patch.object(cli, "launch_app", lambda *a: None), \
             patch.object(cli.time, "monotonic", lambda: next(ticks)), patch.object(cli.time, "sleep", lambda s: None):
            code, reply = self.run_cli("connect", "--timeout", "5")
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("did not start", reply["error"])
        self.assertEqual(bridge.pending(self.data), [])

    def test_skill_folder_is_shipped_and_installs(self):
        code, reply = self.run_cli("skill", "--install-to", str(self.root / "skills"))
        self.assertEqual(code, 0, reply)
        installed = Path(reply["installed_to"])
        self.assertEqual(installed, self.root / "skills" / "roostfile")
        text = (installed / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: roostfile\ndescription: "))
        # Every command the skill mentions exists, and the main ones are mentioned.
        import re
        choices = cli.parser()._subparsers._group_actions[0].choices
        mentioned = set(re.findall(r"roostfile ([a-z][a-z-]*)", text)) - {"cmd"}
        self.assertTrue(mentioned)
        for command in mentioned:
            self.assertIn(command, choices)
        for command in ("connect", "folders", "today", "search", "read", "pack", "note", "open"):
            self.assertIn(command, mentioned)

    def test_skill_names_only_real_tools(self):
        text = (cli.SKILL / "SKILL.md").read_text(encoding="utf-8")
        names = {item["name"] for item in mcp_server.ALL_TOOLS}
        import re
        for tool in re.findall(r"call (\w+)", text):
            self.assertIn(tool, names)

    def test_output_is_utf8_json_from_a_real_process(self):
        self.allow(mcp=True)
        env = {**os.environ, "PYTHONPATH": ""}
        for extra, ascii_only in (([], False), (["--ascii"], True)):
            done = subprocess.run([sys.executable, str(ROOT / "roostfile_cli.py"), "--data", str(self.data), *extra, "search", "错题"],
                                  capture_output=True, env=env, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            if ascii_only:
                self.assertTrue(all(byte < 128 for byte in done.stdout))
            reply = json.loads(done.stdout.decode("utf-8"))
            self.assertEqual((reply["check"], reply["files"][0]["name"]), ("栖档", "错题本.txt"))


class McpAskTests(CommandLineTests.__base__):
    """A connected app's refused call opens the same Allow window, once, and only if the window runs."""

    def answering(self, allowed):
        def answer():
            for _ in range(200):
                found = bridge.pending(self.data)
                if found:
                    if allowed:
                        self.allow(mcp=True, mcp_write=found[0]["write"])
                    bridge.respond(self.data, found[0]["id"], allowed)
                    return
                time.sleep(0.05)
        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)

    def server(self):
        server = mcp_server.Server(self.data, ask=True)
        server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "doubao-work", "title": "豆包"}}})
        return server

    def call(self, server, name, arguments):
        reply = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        return reply["result"]

    def test_allowed_in_the_window_then_answered(self):
        bridge.touch_alive(self.data)
        seen = []
        real = bridge.submit
        with patch.object(bridge, "submit", lambda *a, **k: seen.append(a[1]) or real(*a, **k)):
            self.answering(True)
            result = self.call(self.server(), "search_files", {"query": "肖四"})
        self.assertFalse(result["isError"], result)
        self.assertEqual(seen, ["豆包"])

    def test_refused_once_means_no_second_window(self):
        bridge.touch_alive(self.data)
        server = self.server()
        self.answering(False)
        self.assertTrue(self.call(server, "search_files", {"query": "肖四"})["isError"])
        self.assertTrue(self.call(server, "search_files", {"query": "肖四"})["isError"])
        self.assertEqual(bridge.pending(self.data), [])

    def test_no_window_no_question_and_tests_never_ask(self):
        self.assertTrue(self.call(self.server(), "search_files", {"query": "x"})["isError"])
        bridge.touch_alive(self.data)
        quiet = mcp_server.Server(self.data)
        with self.assertRaises(mcp_server.ToolError):
            quiet.call("search_files", {"query": "x"})
        self.assertEqual(bridge.pending(self.data), [])

    def test_a_write_tool_asks_for_write(self):
        self.allow(mcp=True)
        bridge.touch_alive(self.data)
        ids = [row["id"] for row in self.core.search_page(limit=5)["rows"]]
        self.answering(True)
        result = self.call(self.server(), "add_to_collection", {"collection": "政治", "file_ids": ids})
        self.assertFalse(result["isError"], result)


class NewToolTests(Scratch):
    def test_overview_recent_and_folders(self):
        self.allow(mcp=True)
        server = mcp_server.Server(self.data)
        overview = server.call("library_overview", {})
        self.assertEqual(overview["files"], 2)
        self.assertEqual(overview["folders"][0]["path"], str(self.source))
        self.assertEqual({item["type"] for item in overview["types"]}, {".txt"} | {item["type"] for item in overview["types"]})
        self.assertEqual(len(overview["newest"]), 2)
        self.assertFalse(overview["can_change"])
        recent = server.call("recent_files", {"days": 2})
        self.assertEqual(len(recent["files"]), 2)
        old = self.source / "旧讲义.txt"
        old.write_text("旧", encoding="utf-8")
        os.utime(old, (time.time() - 40 * 86400,) * 2)
        self.core.scan_all()
        self.assertEqual(len(server.call("recent_files", {"days": 7})["files"]), 2)
        home = self.root / "home"
        (home / "Downloads").mkdir(parents=True)
        with patch.object(Path, "home", lambda: home), patch("study_connect.find_folders", lambda: []), \
                patch("study_connect.default_drives", lambda: []):  # A Windows runner's D: has folders of its own.
            found = server.call("suggest_folders", {})
        self.assertEqual([(item["key"], item["state"]) for item in found["folders"]], [("downloads", "new")])
        self.assertEqual(found["added"], [str(self.source)])

    def test_hidden_folders_stay_out_of_the_overview(self):
        self.allow(mcp=True, mcp_hidden_sources=[str(self.source)])
        server = mcp_server.Server(self.data)
        overview = server.call("library_overview", {})
        self.assertEqual((overview["files"], overview["folders"], overview["newest"], overview["types"]), (0, [], [], []))
        self.assertEqual(server.call("recent_files", {})["files"], [])

    def test_new_tools_need_the_switch(self):
        server = mcp_server.Server(self.data)
        for name in ("library_overview", "recent_files", "suggest_folders"):
            with self.subTest(name), self.assertRaises(mcp_server.ToolError):
                server.call(name, {})


if __name__ == "__main__":
    unittest.main()
