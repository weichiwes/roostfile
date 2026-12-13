"""The MCP server, spoken to the way a connected tool does. Needs no Qt."""
import asyncio
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import importlib.util
import traceback
import mcp_server
from core import ArchiveCore
from mcp_server import NOT_ALLOWED, MAX_TEXT, PASSAGE, READ_TEXT, SNIPPET, Server, serve
from _vendor import prepare

# The official client is a development dependency: a copy without it skips that test. A copy that
# has it but cannot import it (on Windows, pywin32 missing or not on the path) fails, with the error.
prepare(ROOT)
HAS_CLIENT = importlib.util.find_spec("mcp") is not None
CLIENT_IMPORT_ERROR = None
if HAS_CLIENT:
    try:
        from mcp.client.session import ClientSession  # noqa: F401
        from mcp.client.stdio import StdioServerParameters, stdio_client  # noqa: F401
    except ImportError:
        CLIENT_IMPORT_ERROR = traceback.format_exc()


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "data"
        source = self.root / "source"
        source.mkdir()
        (source / "租房合同.txt").write_text("房东与租客的约定，押金两个月", encoding="utf-8")
        (source / "周报.txt").write_text("这周做完了首页", encoding="utf-8")
        (source / "长文.txt").write_text("字" * (MAX_TEXT + 10), encoding="utf-8")
        # A long note whose answer sits deep inside, the case where reading everything wastes context.
        filler = "今天按计划复习。\n" * 1200
        (source / "复习笔记.txt").write_text(filler + "英语二作文模板：图表作文先写趋势。" + filler + "作文 结尾要点题。" + filler, encoding="utf-8")
        self.outside = self.root / "没有收录.txt"
        self.outside.write_text("这份没有加入资料库", encoding="utf-8")
        core = ArchiveCore(self.data)
        core.add_source(source)
        core.scan_all()
        self.core = core
        self.server = Server(self.data)

    def allow(self, **settings):
        (self.data / "ui-state.json").write_text(json.dumps(settings), encoding="utf-8")

    def call(self, name, **arguments):
        reply = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})["result"]
        text = reply["content"][0]["text"]
        return (text, True) if reply["isError"] else (json.loads(text), False)


class PermissionTests(Base):
    def test_nothing_is_available_until_it_is_turned_on(self):
        for settings in (None, {}, {"mcp": False}, {"mcp": "yes"}, []):
            if settings is not None:
                (self.data / "ui-state.json").write_text(json.dumps(settings), encoding="utf-8")
            with self.subTest(settings=settings):
                self.assertEqual(self.call("search_files", query="合同"), (NOT_ALLOWED, True))

    def test_a_damaged_settings_file_means_no(self):
        (self.data / "ui-state.json").write_text('{"mcp": tr', encoding="utf-8")
        self.assertEqual(self.call("list_collections"), (NOT_ALLOWED, True))

    def test_turning_it_off_takes_effect_on_the_next_request(self):
        self.allow(mcp=True)
        self.assertFalse(self.call("search_files", query="合同")[1])
        self.allow(mcp=False)
        self.assertEqual(self.call("search_files", query="合同"), (NOT_ALLOWED, True))

    def test_reading_does_not_allow_changing(self):
        self.allow(mcp=True)
        file_id = self.call("search_files", query="合同")[0]["files"][0]["id"]
        self.assertEqual(self.call("add_to_collection", collection="家", file_ids=[file_id]), (mcp_server.NOT_ALLOWED_WRITE, True))
        self.assertEqual(self.core.collections(), [])

    def test_changing_alone_does_not_allow_anything(self):
        self.allow(mcp_write=True)
        self.assertEqual(self.call("add_to_collection", collection="家", file_ids=[1]), (NOT_ALLOWED, True))


class ToolTests(Base):
    def setUp(self):
        super().setUp()
        self.allow(mcp=True, mcp_write=True)

    def test_a_tool_can_find_a_file_and_read_it(self):
        found, failed = self.call("search_files", query="押金")
        self.assertFalse(failed)
        self.assertEqual(found["total"], 1)
        entry = found["files"][0]
        self.assertEqual(entry["name"], "租房合同.txt")
        self.assertRegex(entry["modified"], r"^\d{4}-\d\d-\d\dT")
        text, failed = self.call("read_file_text", file_id=entry["id"])
        self.assertFalse(failed)
        self.assertIn("押金两个月", text["text"])
        self.assertFalse(text["more"])

    def test_results_are_capped(self):
        self.assertEqual(len(self.call("search_files", query="", limit=1000)[0]["files"]), 4)
        self.assertEqual(len(self.call("search_files", query="", limit=1)[0]["files"]), 1)

    def test_long_text_comes_back_in_small_parts(self):
        file_id = self.call("search_files", query="长文")[0]["files"][0]["id"]
        first = self.call("read_file_text", file_id=file_id)[0]
        self.assertEqual(len(first["text"]), READ_TEXT)
        self.assertEqual(first["next_offset"], READ_TEXT)
        self.assertTrue(first["more"])
        most = self.call("read_file_text", file_id=file_id, max_chars=10 ** 9)[0]
        self.assertEqual(len(most["text"]), MAX_TEXT)
        rest = self.call("read_file_text", file_id=file_id, offset=MAX_TEXT)[0]
        self.assertEqual(len(rest["text"]), 10)
        self.assertFalse(rest["more"])
        self.assertNotIn("next_offset", rest)

    def test_search_shows_the_matching_words_not_the_whole_file(self):
        entry = self.call("search_files", query="图表作文")[0]["files"][0]
        self.assertEqual(entry["name"], "复习笔记.txt")
        self.assertIn("图表作文", entry["snippet"])
        self.assertLessEqual(len(entry["snippet"]), SNIPPET + 2)
        self.assertIn("押金", self.call("search_files", query="合同")[0]["files"][0]["snippet"])

    def test_a_reply_stays_small(self):
        reply = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                    "params": {"name": "search_files", "arguments": {"query": "复习", "limit": 50}}})
        text = reply["result"]["content"][0]["text"]
        self.assertNotIn(": ", text)  # Compact JSON.
        self.assertLess(len(text), 1000)

    def test_reading_by_query_returns_only_the_passages(self):
        file_id = self.call("search_files", query="作文")[0]["files"][0]["id"]
        found = self.call("read_file_text", file_id=file_id, query="作文")[0]
        self.assertEqual(found["matches"], 3)  # Two close together share a passage.
        self.assertNotIn("text", found)
        self.assertEqual(len(found["passages"]), 2)
        self.assertIn("图表作文先写趋势", found["passages"][0]["text"])
        self.assertIn("结尾要点题", found["passages"][1]["text"])
        self.assertLess(sum(len(passage["text"]) for passage in found["passages"]), 4 * PASSAGE + 60)
        self.assertFalse(found["more"])
        # Any one of the words is enough.
        self.assertEqual(self.call("read_file_text", file_id=file_id, query="ＡＢ 趋势")[0]["matches"], 1)
        # A tight budget leaves the next passage for a second call.
        first = self.call("read_file_text", file_id=file_id, query="作文", max_chars=PASSAGE * 2 + 20)[0]
        self.assertEqual(len(first["passages"]), 1)
        self.assertTrue(first["more"])
        second = self.call("read_file_text", file_id=file_id, query="作文", offset=first["next_offset"])[0]
        self.assertIn("结尾要点题", second["passages"][0]["text"])
        self.assertEqual(self.call("read_file_text", file_id=file_id, query="没有这个词")[0]["passages"], [])

    def test_matches_packed_together_still_come_back_in_parts(self):
        file_id = self.call("search_files", query="长文")[0]["files"][0]["id"]
        first = self.call("read_file_text", file_id=file_id, query="字", max_chars=500)[0]
        self.assertEqual(len(first["passages"]), 1)
        self.assertLessEqual(len(first["passages"][0]["text"]), 502)
        self.assertEqual(first["next_offset"], 500)

    def test_the_tools_tell_an_ai_how_to_read_sparingly(self):
        read = next(tool for tool in mcp_server.TOOLS if tool["name"] == "read_file_text")
        self.assertIn("query", read["inputSchema"]["properties"])
        self.assertIn("max_chars", read["inputSchema"]["properties"])
        self.assertIn("save context", read["description"])
        self.assertIn("snippet", next(tool for tool in mcp_server.TOOLS if tool["name"] == "search_files")["description"])

    def test_only_what_is_in_the_archive_can_be_reached(self):
        self.assertEqual(self.call("search_files", query="没有收录")[0]["total"], 0)
        self.assertTrue(self.call("read_file_text", file_id=9999)[1])
        self.assertTrue(self.call("read_file_text", file_id=str(self.outside))[1])
        self.assertFalse(any(tool["name"] in ("read_file", "read_path") for tool in mcp_server.TOOLS))

    def test_files_go_into_a_collection_without_being_touched(self):
        entry = self.call("search_files", query="合同")[0]["files"][0]
        before = Path(entry["path"]).read_bytes()
        self.assertEqual(self.call("add_to_collection", collection="家", file_ids=[entry["id"]])[0],
                         {"collection": "家", "created": True, "added": [{"id": entry["id"], "name": entry["name"]}], "already_in": 0})
        self.assertEqual(self.call("add_to_collection", collection="家", file_ids=[entry["id"]])[0]["already_in"], 1)  # Said once, not counted twice.
        self.assertEqual(self.call("list_collections")[0], {"collections": [{"name": "家", "files": 1}]})
        self.assertEqual(self.call("list_collection_files", collection="家")[0]["files"][0]["id"], entry["id"])
        self.assertEqual(Path(entry["path"]).read_bytes(), before)

    def test_linked_files_can_be_read_and_linking_needs_permission(self):
        self.allow(mcp=True)
        ids = [row["id"] for row in self.call("search_files", query="", limit=3)[0]["files"]]
        self.assertEqual(self.call("list_linked_files", file_id=ids[0])[0], {"files": []})
        self.assertEqual(self.call("link_files", file_ids=ids[:2]), (mcp_server.NOT_ALLOWED_WRITE, True))
        self.allow(mcp=True, mcp_write=True)
        self.assertEqual(self.call("link_files", file_ids=ids[:2])[0]["linked"], 1)
        self.assertEqual([row["id"] for row in self.call("list_linked_files", file_id=ids[0])[0]["files"]], [ids[1]])
        self.assertTrue(self.call("link_files", file_ids=[ids[0], ids[0]])[1])
        self.assertTrue(self.call("list_linked_files", file_id=99999)[1])

    def test_mistakes_come_back_as_messages_a_tool_can_act_on(self):
        for name, arguments in (("no_such_tool", {}), ("search_files", {}), ("search_files", {"query": "x", "limit": "many"}),
                                ("search_files", {"query": "x", "extra": 1}), ("list_collection_files", {"collection": "没有"}),
                                ("add_to_collection", {"collection": "家", "file_ids": [9999]}),
                                ("add_to_collection", {"collection": " ", "file_ids": []})):
            with self.subTest(name=name, arguments=arguments):
                self.assertTrue(self.call(name, **arguments)[1])
        self.assertEqual(self.core.collections(), [])


class ProtocolTests(Base):
    def exchange(self, *messages):
        incoming = [json.dumps(message) if not isinstance(message, str) else message for message in messages]
        outgoing = io.StringIO()
        serve(self.data, incoming, outgoing)
        return [json.loads(line) for line in outgoing.getvalue().splitlines()]

    def test_the_handshake_describes_the_server(self):
        reply = self.exchange({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})[0]["result"]
        self.assertEqual(reply["protocolVersion"], "2025-06-18")
        self.assertEqual(reply["serverInfo"]["name"], "roostfile")
        self.assertIn("tools", reply["capabilities"])

    def test_an_unknown_protocol_gets_the_newest_this_server_speaks(self):
        reply = self.exchange({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})[0]["result"]
        self.assertEqual(reply["protocolVersion"], mcp_server.PROTOCOLS[0])

    def test_notifications_get_no_reply(self):
        self.assertEqual(self.exchange({"jsonrpc": "2.0", "method": "notifications/initialized"}), [])

    def test_a_bad_message_does_not_end_the_session(self):
        replies = self.exchange("not json", "[1, 2]", {"jsonrpc": "2.0", "id": 2, "method": "nope"}, {"jsonrpc": "2.0", "id": 3, "method": "ping"})
        self.assertEqual([reply["error"]["code"] for reply in replies[:3]], [-32700, -32600, -32601])
        self.assertEqual(replies[3], {"jsonrpc": "2.0", "id": 3, "result": {}})

    def test_every_tool_says_how_to_call_it(self):
        tools = self.exchange({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[0]["result"]["tools"]
        self.assertEqual(len(tools), len(mcp_server.ALL_TOOLS))
        self.assertEqual(len({tool["name"] for tool in tools}), len(tools))
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertTrue(tool["description"])
        writes = [tool["name"] for tool in tools if not tool["annotations"]["readOnlyHint"]]
        self.assertEqual(writes[:8], ["make_pack", "propose_moves", "undo_moves", "link_files", "unlink_files",
                                      "remove_from_collection", "add_to_collection", "save_note"])
        if mcp_server.EXTENSION:  # The study kit's tools.
            self.assertEqual(writes[8:15], ["accept_date", "create_route", "remove_route_station", "create_checklist",
                                          "remove_from_checklist", "assign_to_checklist", "add_route_station"])

    def test_it_runs_with_only_the_standard_library(self):
        # -I keeps out site-packages' paths from the environment, as the embedded runtime does.
        script = ("import sys; sys.path.insert(0, sys.argv[1]); import mcp_server;"
                  "print(sorted(name for name in sys.modules if name.split('.')[0] in ('PySide6', 'socket_open')))")
        output = subprocess.run([sys.executable, "-I", "-c", script, str(mcp_server.BASE)], capture_output=True, text=True, timeout=60)
        self.assertEqual(output.returncode, 0, output.stderr)
        self.assertEqual(output.stdout.strip(), "[]")

    def test_it_cannot_open_a_network_connection(self):
        script = ("import sys; sys.path.insert(0, sys.argv[1]); sys.argv = ['mcp_server', '--data', sys.argv[2]]\n"
                  "import mcp_server, socket\nmcp_server.main()\n"
                  "try:\n    socket.create_connection(('127.0.0.1', 9), 1)\n"
                  "except Exception as exc:\n    print(type(exc).__name__)\n")
        output = subprocess.run([sys.executable, "-c", script, str(mcp_server.BASE), str(self.data)],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertEqual(output.returncode, 0, output.stderr)
        self.assertEqual(output.stdout.strip(), "PermissionError")


def child_text(raw):
    """A child's stderr for a failure message: never lost to a decoding error."""
    return raw.decode("utf-8", errors="backslashreplace")


def child_json(stdout, stderr=b""):
    """The last line a child printed, as JSON. It must be ASCII, so no code page can garble it."""
    lines = stdout.strip().splitlines()
    if not lines:
        raise AssertionError("The client printed nothing. Its stderr:\n" + child_text(stderr))
    last = lines[-1]
    if not last.isascii():
        start = next(i for i, byte in enumerate(last) if byte > 127)
        raise AssertionError(f"The client's reply is not ASCII at byte {start}: {last[max(0, start - 20):start + 20]!r}. "
                             "Its stdout followed the console code page instead of UTF-8 with escapes.")
    return json.loads(last.decode("ascii"))


class ChildOutputTests(unittest.TestCase):
    """The way the official-client test reads its child, on any machine and any console code page."""

    def test_an_isolated_child_sends_chinese_as_ascii_json(self):
        script = OfficialClientTests.CLIENT.split("import asyncio")[0] + "print(json.dumps({'text': '押金两个月 · 第1套'}))\n"
        done = subprocess.run([sys.executable, "-I", "-c", script, "", "", "[]", "[]"], capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, child_text(done.stderr))
        self.assertTrue(done.stdout.isascii(), done.stdout)
        self.assertEqual(child_json(done.stdout)["text"], "押金两个月 · 第1套")

    def test_a_reply_in_a_console_code_page_is_reported_where_it_breaks(self):
        garbled = json.dumps({"text": "押金"}, ensure_ascii=False).encode("gbk")
        with self.assertRaisesRegex(AssertionError, "not ASCII at byte 10"):
            child_json(b"log line\n" + garbled + b"\n")

    def test_no_reply_shows_what_the_child_said(self):
        with self.assertRaisesRegex(AssertionError, "(?s)printed nothing.*出错了"):
            child_json(b"  \n", "出错了".encode("utf-8"))


@unittest.skipUnless(HAS_CLIENT, "The official MCP client is a development dependency.")
class OfficialClientTests(Base):
    """The reference client over a real pipe: what Claude Desktop and others are built on."""

    # The client runs in its own Python. The app blocks every socket for the rest of its process
    # (offline.py), and asyncio needs a local socket pair, so once another test has imported the
    # window, a client in this process could not even start its event loop.
    CLIENT = r"""
import json, sys
# -I ignores PYTHONIOENCODING, and a Windows pipe otherwise takes the console code page (GBK on a
# Chinese system). The parent reads UTF-8, so say so here; the JSON is ASCII-escaped on top of that.
sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
# The packaged runtime ignores PYTHONPATH (its ._pth file decides), so the paths come as an argument.
sys.path[:0] = json.loads(sys.argv[4])
import os
if os.name == "nt":
    try:
        import pywin32_bootstrap  # pywin32's DLL folder, as its .pth file would add it.
    except ImportError:
        pass
import asyncio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

async def session(server_file, data, study_tools):
    server = StdioServerParameters(command=sys.executable, args=[server_file, "--data", data])
    async with stdio_client(server) as (reading, writing), ClientSession(reading, writing) as client:
        await client.initialize()
        tools = await client.list_tools()
        found = await client.call_tool("search_files", {"query": "押金"})
        file_id = json.loads(found.content[0].text)["files"][0]["id"]
        replies = {
            "text": await client.call_tool("read_file_text", {"file_id": file_id}),
            "collections": await client.call_tool("list_collections", {}),
            "files": await client.call_tool("list_collection_files", {"collection": "工作"}),
            "added": await client.call_tool("add_to_collection", {"collection": "家", "file_ids": [file_id]}),
            "wrong": await client.call_tool("read_file_text", {"file_id": 99999}),
        }
        for name in study_tools:
            replies[name] = await client.call_tool(name, {})
        return {"tools": [tool.name for tool in tools.tools],
                "replies": {key: {"error": bool(reply.is_error), "text": reply.content[0].text} for key, reply in replies.items()}}

print(json.dumps(asyncio.run(session(sys.argv[1], sys.argv[2], json.loads(sys.argv[3])))))
"""

    def test_the_official_client_can_use_every_read_tool(self):
        if CLIENT_IMPORT_ERROR:
            self.fail("The official MCP client is here but cannot be imported:\n" + CLIENT_IMPORT_ERROR)
        self.allow(mcp=True, mcp_write=True)
        collection = self.core.create_collection("工作")
        self.core.collect(collection, [row["id"] for row in self.core.search_page("周报")["rows"]])
        study_tools = ["upcoming_deadlines", "checklist_status", "version_families", "term_summary"] if mcp_server.EXTENSION else []
        paths = json.dumps([path for path in sys.path if path])
        # -I: like the packaged runtime, the client gets nothing from the environment but what it is given.
        # Bytes, not text: the parent decodes them itself, so a wrong encoding is reported, not hidden.
        done = subprocess.run([sys.executable, "-I", "-c", self.CLIENT, str(Path(mcp_server.__file__)), str(self.data), json.dumps(study_tools), paths],
                              capture_output=True, timeout=120)
        self.assertEqual(done.returncode, 0, child_text(done.stderr))
        result = child_json(done.stdout, done.stderr)
        replies = result["replies"]
        self.assertEqual(set(result["tools"]), {tool["name"] for tool in mcp_server.ALL_TOOLS})
        self.assertIn("押金两个月", json.loads(replies["text"]["text"])["text"])
        self.assertEqual(json.loads(replies["collections"]["text"])["collections"][0]["name"], "工作")
        self.assertEqual(json.loads(replies["files"]["text"])["files"][0]["name"], "周报.txt")
        self.assertEqual(json.loads(replies["added"]["text"])["added"], 1)
        self.assertTrue(replies["wrong"]["error"])
        for name in study_tools:  # The study kit's tools answer the reference client too, with JSON it can read.
            self.assertFalse(replies[name]["error"], replies[name]["text"])
            json.loads(replies[name]["text"])


class BundledPathTests(unittest.TestCase):
    def test_the_folders_pywin32s_pth_file_would_add(self):
        from _vendor import prepare, search_paths
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for part in ("win32/lib", "pythonwin", "pywin32_system32"):
                (root / ".vendor" / part).mkdir(parents=True)
            expected = [str(root / ".vendor"), str(root / ".vendor" / "win32"), str(root / ".vendor" / "win32" / "lib"), str(root / ".vendor" / "pythonwin")]
            self.assertEqual(search_paths(root), expected)
            before = list(sys.path)
            self.addCleanup(lambda: sys.path.__setitem__(slice(None), before))
            self.assertEqual(prepare(root), expected)
            self.assertEqual(sys.path[:4], expected)
            prepare(root)  # A second call adds nothing twice.
            self.assertEqual(sum(path in expected for path in sys.path), 4)
            self.assertEqual(search_paths(root / "elsewhere"), [])


class RobustnessTests(Base):
    """Whatever a connected tool sends, the server answers and carries on."""

    def setUp(self):
        super().setUp()
        self.allow(mcp=True, mcp_write=True)

    def run_server(self, *lines):
        outgoing = io.StringIO()
        serve(self.data, list(lines) + [json.dumps({"jsonrpc": "2.0", "id": "last", "method": "ping"})], outgoing)
        return [json.loads(line) for line in outgoing.getvalue().splitlines()]

    def test_strange_arguments_get_a_reply_with_the_request_id(self):
        calls = [("search_files", '{"query": "x", "limit": 1e999}'), ("read_file_text", '{"file_id": %d}' % 2 ** 70),
                 (["search_files"], "{}"), ("list_collection_files", '{"collection": "\\ud800"}'),
                 ("add_to_collection", '{"collection": "家", "file_ids": "123"}'), ("search_files", "[1]")]
        lines = ['{"jsonrpc":"2.0","id":%d,"method":"tools/call","params":{"name":%s,"arguments":%s}}' % (index, json.dumps(name), arguments)
                 for index, (name, arguments) in enumerate(calls)]
        replies = self.run_server(*lines)
        self.assertEqual([reply["id"] for reply in replies], [*range(len(calls)), "last"])
        for reply in replies[:-1]:
            self.assertTrue(reply.get("error") or reply["result"]["isError"], reply)
        self.assertEqual(self.core.collections(), [])

    def test_params_that_are_not_an_object_still_get_their_id_back(self):
        reply = self.run_server('{"jsonrpc":"2.0","id":7,"method":"tools/call","params":[1]}')[0]
        self.assertEqual((reply["id"], reply["error"]["code"]), (7, -32602))

    def test_text_that_cannot_be_encoded_still_goes_out(self):
        with self.core._connect() as db:
            db.execute("UPDATE file_bodies SET text=? WHERE file_id=1", ("坏字符",))
        reply = self.run_server('{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"read_file_text","arguments":{"file_id":1}}}')[0]
        self.assertIn("坏字符", reply["result"]["content"][0]["text"])

    def test_a_failure_inside_is_an_error_not_an_exit(self):
        with patch.object(ArchiveCore, "search_page", side_effect=KeyError(5)):
            replies = self.run_server('{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search_files","arguments":{"query":"x"}}}')
        self.assertEqual(replies[0]["error"]["code"], -32603)
        self.assertEqual(replies[1]["id"], "last")

    def test_a_file_with_no_date_windows_can_show(self):
        row = {"id": 1, "name": "a", "path": "p", "kind": "k", "tags": [], "mtime": 1e30, "missing": 0}
        self.assertIsNone(Server.summary(row)["modified"])

    def test_invalid_bytes_on_stdin_do_not_stop_the_server(self):
        code = "import sys; sys.argv = ['x', '--data', sys.argv[2]]; sys.path.insert(0, sys.argv[1] if False else %r); import mcp_server; mcp_server.main()" % str(mcp_server.BASE)
        output = subprocess.run([sys.executable, "-c", code, "x", str(self.data)], input=b'\xff\xfe not utf8\n{"jsonrpc":"2.0","id":2,"method":"ping"}\n',
                                capture_output=True, timeout=60)
        self.assertEqual(output.returncode, 0, output.stderr)
        self.assertEqual(json.loads(output.stdout.splitlines()[-1])["id"], 2)


if __name__ == "__main__":
    unittest.main()
