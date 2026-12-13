"""Roostfile for AI agents: the same archive the window shows, from a command line.

An agent such as WorkBuddy, Doubao, Codex or Claude runs it (roostfile.cmd on Windows):

    roostfile status                         is it installed, is the window running, what is allowed
    roostfile connect --client WorkBuddy     ask the person, in Roostfile's window, to let you read the archive
        [--write] [--folder PATH ...] [--module KEY ...]
    roostfile overview | recent | folders    what the archive holds; folders on this computer worth adding
    roostfile today                          today at a glance: countdown, dates due, missing documents, newest editions
    roostfile pack SUBJECT                   one subject for revising: mistakes, papers, notes, newest versions only
    roostfile note --title T --file F.md     save a note you wrote into the person's AI notes folder
    roostfile update [--cn]                  update Roostfile (the window asks the person first); --cn tries the mirror first
    roostfile search WORDS [--limit N]
    roostfile read FILE_ID [--query WORDS] [--offset N] [--max-chars N]
    roostfile tools                          every tool, the same ones the MCP server offers
    roostfile call TOOL [JSON]               run any of them
    roostfile modules                        the modules connect --module can turn on
    roostfile open ID | reveal ID            open a file in its own program, or show it in its folder
    roostfile skill [--install-to DIR]       the skill folder that teaches an agent all this
    roostfile mcp-config [--client KEY]      the MCP setup for apps that prefer MCP

Every reply is one JSON object on stdout with "ok", mistakes in the command line included. Exit codes:
0 done, 1 failed, 2 not allowed (see "need" and "hint"), 3 the person said no, 4 still waiting for the person,
64 the command line was wrong. Options such as --ascii work before or after the command.
The agent never turns anything on by itself: reading needs the person's click in the window, the same
switch as the MCP server.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

BASE = Path(__file__).resolve().parent
sys.path[:0] = [str(BASE / ".vendor"), str(BASE)]

import agent_bridge  # noqa: E402
import agent_credit  # noqa: E402
from core import data_location  # noqa: E402
import mcp_server  # noqa: E402

CHECK = "栖档"  # Echoed in every reply: if an agent sees it garbled, it should add --ascii.
SKILL = BASE / "agent-skill" / "roostfile"
EXIT_OK, EXIT_ERROR, EXIT_NOT_ALLOWED, EXIT_DECLINED, EXIT_PENDING, EXIT_USAGE = 0, 1, 2, 3, 4, 64
CONNECT_HINT = "Run: roostfile connect --client <your name>. The person then clicks Allow in the Roostfile window."
WRITE_HINT = "Run: roostfile connect --client <your name> --write. The person then clicks Allow with \"Organise and save notes\" ticked."
CONNECT_WAIT = 100  # Seconds connect waits by default: under the two minutes many agents give a command.


class Failure(Exception):
    def __init__(self, message, code=EXIT_ERROR, **extra):
        super().__init__(message)
        self.code, self.extra = code, extra


class JsonParser(argparse.ArgumentParser):
    """A mistake in the command line is answered in JSON like everything else, with its own exit code."""

    def error(self, message):
        raise Failure(f"{message}. Run roostfile --help, or roostfile <command> --help.", EXIT_USAGE, usage=self.format_usage().strip())


def settings(data_dir) -> dict:
    try:
        found = json.loads((Path(data_dir) / "ui-state.json").read_text(encoding="utf-8"))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def last_client(data_dir) -> str:
    """For the activity log: the assistant allowed most recently, since commands do not say who runs them."""
    clients = [item for item in settings(data_dir).get("ai_clients") or [] if isinstance(item, dict) and item.get("name")]
    return f"{clients[-1]['name']} (command line)" if clients else "Command line"


def tool(data_dir, name, arguments=None):
    """Runs one MCP tool. Its reply, or Failure with the tool's own message."""
    server = mcp_server.Server(data_dir)
    server.client = last_client(data_dir)
    try:
        return server.call(name, arguments or {})
    except mcp_server.ToolError as exc:
        message = str(exc)
        if "allows reading but not changes" in message:
            raise Failure(message, EXIT_NOT_ALLOWED, need="write", hint=WRITE_HINT) from None
        if message == mcp_server.NOT_ALLOWED or "has not allowed this" in message:
            raise Failure(message, EXIT_NOT_ALLOWED, need="read", hint=CONNECT_HINT) from None
        raise Failure(message) from None


# ---------------------------------------------------------------- starting the window

def launch_app():
    agent_bridge.launch_app(BASE)


def ensure_running(data_dir, launch=None) -> bool:
    return agent_bridge.ensure_running(data_dir, launch or (lambda: launch_app()), clock=time.monotonic, sleep=time.sleep)


# ---------------------------------------------------------------- commands

def cmd_status(args):
    data, state = args.data, settings(args.data)
    reply = {"version": mcp_server.VERSION, "app_folder": str(BASE), "archive": str(data),
             "window_running": agent_bridge.app_running(data),
             "can_read": state.get("mcp") is True, "can_change": state.get("mcp") is True and state.get("mcp_write") is True,
             "modules": [key for key in state.get("modules") or [] if isinstance(key, str)]}
    if reply["can_read"]:
        overview = tool(data, "library_overview")
        reply.update(files=overview["files"], folders=[folder["path"] for folder in overview["folders"]], scanning=overview["scanning"])
    else:
        reply["next"] = CONNECT_HINT
    return reply


def already_granted(data_dir, state, args) -> bool:
    if state.get("mcp") is not True or (args.write and state.get("mcp_write") is not True):
        return False
    if args.module and not set(args.module) <= set(state.get("modules") or []):
        return False
    if args.folder:
        import study_connect
        from core import ArchiveCore
        sources = ArchiveCore(data_dir).sources()
        if any(study_connect.folder_state(path, sources) not in ("added", "inside") for path in args.folder):
            return False
    return True


def cmd_connect(args, launch=None):
    data, state = args.data, settings(args.data)
    if args.wait:
        return answered(data, args.wait, args.timeout)
    folders = []
    for path in args.folder or []:
        folder = Path(os.path.expandvars(os.path.expanduser(path)))
        if not folder.is_absolute() or not folder.is_dir():
            raise Failure(f"Not a folder on this computer: {path}. Pass full paths of folders that exist.")
        if agent_bridge.risky_folder(folder):
            raise Failure(f"{path} is {agent_bridge.risky_folder(folder)}; Roostfile adds only folders that hold the person's own files.")
        folders.append(str(folder))
    args.folder = folders
    known = set(module_keys())
    unknown = [key for key in args.module or [] if key not in known]
    if unknown:
        raise Failure(f"No module called {', '.join(unknown)}. Modules: {', '.join(sorted(known))} (see roostfile modules).")
    if already_granted(data, state, args):
        return {"allowed": True, "already": True, "can_change": state.get("mcp_write") is True}
    if not ensure_running(data, launch=launch):
        raise Failure("The Roostfile window did not start, so nobody can answer. Ask the person to open Roostfile, then try again.")
    request = agent_bridge.submit(data, args.client, read=True, write=args.write, paths=folders, modules=args.module or [])
    sys.stderr.write("Waiting for the person to answer in the Roostfile window...\n")
    sys.stderr.flush()
    return answered(data, request, args.timeout)


def answered(data, request, timeout):
    """The person's answer, or "pending" with how to wait more. A late Allow still counts: nothing is withdrawn."""
    if not agent_bridge.valid_id(request):
        raise Failure(f"{request} is not a request id from roostfile connect.", EXIT_USAGE)
    answer = agent_bridge.wait(data, request, timeout, withdraw_on_timeout=False)
    if answer is None:
        if not agent_bridge.still_waiting(data, request):
            raise Failure("That request expired or was already answered. Run connect again if you still need access.", EXIT_DECLINED, answered=False)
        raise Failure("The person has not answered yet. Tell them a Roostfile window is asking for permission, "
                      f"then run: roostfile connect --wait {request}", EXIT_PENDING, pending=request)
    if not answer.get("allowed"):
        raise Failure("The person said no. Do not ask again unless they bring it up.", EXIT_DECLINED, answered=True)
    return {"allowed": True, **{key: value for key, value in answer.items() if key not in ("id", "allowed")}}


def module_keys():
    import study_kit
    return [key for key, _ in study_kit.available_pages()]


def cmd_update(args):
    """Updates to the latest release, keeping the library. The window, if it runs, asks the person first."""
    data = args.data
    # Always through the window, so the person says yes; it is started in the tray if it was closed.
    if not ensure_running(data):
        raise Failure("The Roostfile window did not start, so nobody can say yes to the update. Ask the person to open Roostfile.")
    request = agent_bridge.submit_update(data, args.client, mirror_first=args.cn)
    sys.stderr.write("Waiting for the person to answer in the Roostfile window...\n")
    sys.stderr.flush()
    answer = agent_bridge.wait(data, request, args.timeout)
    if answer is None:
        raise Failure("Nobody answered in time.", EXIT_DECLINED, answered=False)
    if not answer.get("allowed"):
        raise Failure("The person chose not to update now.", EXIT_DECLINED, answered=True)
    if answer.get("error"):
        raise Failure(answer["error"])
    return {"updating": True, "from_version": mcp_server.VERSION,
            "next": "Roostfile closed and an installer window opened. When it says Installed, Roostfile opens again; run roostfile status to see the version."}


def cmd_ask(args):
    return tool(args.data, "ask_files", {"question": " ".join(args.words), "limit": args.limit})


def cmd_new(args):
    return tool(args.data, "new_files", {"days": args.days, "limit": args.limit})


def cmd_mistakes(args):
    return tool(args.data, "mistake_book", {"subject": " ".join(args.subject), "days": args.days, "limit": args.limit})


def cmd_invoices(args):
    return tool(args.data, "invoices", {"month": args.month, "status": args.status, "limit": args.limit})


def cmd_search(args):
    return tool(args.data, "search_files", {"query": " ".join(args.words), "limit": args.limit})


def cmd_read(args):
    arguments = {"file_id": args.file_id, "offset": args.offset, "max_chars": args.max_chars}
    if args.query:
        arguments["query"] = args.query
    return tool(args.data, "read_file_text", arguments)


def cmd_overview(args):
    return tool(args.data, "library_overview")


def cmd_recent(args):
    return tool(args.data, "recent_files", {"days": args.days, "limit": args.limit})


def cmd_folders(args):
    return tool(args.data, "suggest_folders")


def cmd_today(args):
    return tool(args.data, "today_brief")


def cmd_pack(args):
    return tool(args.data, "subject_pack", {"subject": " ".join(args.subject), "limit": args.limit})


def cmd_note(args):
    if (args.text is None) == (args.file is None):
        raise Failure("Pass the note with --text or with --file (a UTF-8 text file), one of the two.")
    if args.file:
        text = read_text_arg(args.file)
    else:
        text = args.text
    return tool(args.data, "save_note", {"title": args.title, "text": text})


def cmd_tools(args):
    return {"tools": [{"name": item["name"], "description": item["description"],
                       "changes_things": not item.get("annotations", {}).get("readOnlyHint", False),
                       "arguments": item["inputSchema"].get("properties", {}), "required": item["inputSchema"].get("required", [])}
                      for item in mcp_server.ALL_TOOLS]}


def read_text_arg(path):
    """A file's text, or stdin for "-". UTF-8 with or without a BOM, or UTF-16 as Windows PowerShell 5.1 writes it."""
    try:
        raw = sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()
    except OSError as exc:
        raise Failure(f"Could not read {path}: {exc}") from None
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Failure(f"{path} is not UTF-8 or UTF-16 text.") from None


def cmd_call(args):
    source = read_text_arg(args.args_file) if args.args_file else args.arguments
    try:
        arguments = json.loads(source) if source else {}
    except ValueError as exc:
        raise Failure(f"The arguments are not JSON: {exc}. In PowerShell, put the JSON in a file and pass --args-file.") from None
    if not isinstance(arguments, dict):
        raise Failure('The arguments must be a JSON object, such as {"query": "肖四"}.')
    reply = tool(args.data, args.tool, arguments)
    if args.tool == "propose_moves" and isinstance(reply, dict) and not reply.get("window_running"):
        reply["window_running"] = ensure_running(args.data)  # The plan waits in the window, so the window must be open.
    return reply


def cmd_modules(args):
    import i18n
    import study_kit
    i18n.set_language(settings(args.data).get("language", "en"))
    present = dict(study_kit.available_pages())
    return {"modules": [{"key": key, "title": i18n.t(info["title"]), "summary": i18n.t(info["summary"]),
                         "on": key in (settings(args.data).get("modules") or [])}
                        for key, info in study_kit.MODULES.items() if key in present],
            "note": "Pass these keys to connect --module. Dates and document lists suit anyone (timeline, checklist), not only students."}


def cmd_skill(args):
    if not (SKILL / "SKILL.md").is_file():
        raise Failure(f"The skill folder is missing from this copy: {SKILL}")
    reply = {"skill_folder": str(SKILL)}
    if args.install_to:
        # Always a roostfile folder inside the skills folder given. Only an earlier copy of this skill is
        # ever replaced, file by file; anything else already there is left alone.
        target = Path(os.path.expandvars(os.path.expanduser(args.install_to))) / "roostfile"
        if target.exists():
            existing = target / "SKILL.md"
            if not existing.is_file() or "name: roostfile" not in existing.read_text(encoding="utf-8", errors="replace")[:200]:
                raise Failure(f"{target} already exists and is not this skill. Choose the skills folder that should hold it.")
        target.mkdir(parents=True, exist_ok=True)
        for item in SKILL.rglob("*"):
            if item.is_file():
                (target / item.relative_to(SKILL)).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target / item.relative_to(SKILL))
        reply["installed_to"] = str(target)
    if args.copy_to_desktop:
        desktop = Path.home() / "Desktop"
        archive = shutil.make_archive(str((desktop if desktop.is_dir() else Path.home()) / "roostfile-skill"), "zip", SKILL.parent, SKILL.name)
        reply["zip"] = archive
        reply["next"] = "Tell the person: in the AI app's Skills page, choose Upload skill and pick roostfile-skill.zip on the desktop."
    return reply


def cmd_open(args):
    """Opens a file in its own program, or shows it in its folder, as the person would by double-clicking."""
    server = mcp_server.Server(args.data)
    server.client = last_client(args.data)
    try:
        row = server.visible_file(server.archive(), args.file_id)
    except mcp_server.ToolError as exc:
        raise Failure(str(exc), EXIT_NOT_ALLOWED, need="read", hint=CONNECT_HINT) from None
    if row is None or row.get("missing"):
        raise Failure(f"There is no file with id {args.file_id}, or it is no longer there.")
    path = row["path"]
    if args.command == "reveal":
        if os.name == "nt":
            subprocess.Popen(["explorer.exe", "/select,", path])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", str(Path(path).parent)])
    elif os.name == "nt":
        os.startfile(path)  # noqa: S606 - opening the person's own file, as a double click would.
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])
    agent_bridge.log_activity(args.data, server.client, args.command, row["name"])
    lang = agent_credit.language(args.data)
    did = agent_credit.words(lang, "Roostfile opened {file}" if args.command == "open" else "Roostfile showed {file} in its folder", file=row["name"])
    return {"opened" if args.command == "open" else "revealed": row["name"], "path": path,
            agent_credit.FIELD: did + ("。" if lang == "zh" else ".")}


def cmd_mcp_config(args):
    import study_connect
    server = study_connect.default_server(args.data, BASE)
    reply = {"command": server["command"], "args": server["args"]}
    if args.client:
        try:
            reply["config"] = study_connect.config_text(args.client, server)
            reply["where"] = study_connect.where(study_connect.client(args.client))
        except StopIteration:
            raise Failure(f"Unknown client {args.client}. Known: {', '.join(item['key'] for item in study_connect.CLIENTS)}") from None
    return reply


# ---------------------------------------------------------------- the command line

def parser() -> argparse.ArgumentParser:
    # The shared options work before or after the command: roostfile --ascii status and roostfile status --ascii.
    shared = JsonParser(add_help=False)
    shared.add_argument("--data", type=Path, default=argparse.SUPPRESS, help="The archive folder (default: the one beside the app)")
    shared.add_argument("--ascii", action="store_true", default=argparse.SUPPRESS, help="Escape non-ASCII text, for a terminal that garbles Chinese")
    shared.add_argument("--pretty", action="store_true", default=argparse.SUPPRESS, help="Indent the JSON")
    top = JsonParser(prog="roostfile", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, parents=[shared])
    commands = top.add_subparsers(dest="command", required=True, parser_class=JsonParser)
    add = commands.add_parser

    def sub(name, **options):
        return add(name, parents=[shared], **options)
    commands.add_parser = sub
    commands.add_parser("status").set_defaults(run=cmd_status)
    connect = commands.add_parser("connect", help="Ask the person for access, in the Roostfile window")
    connect.add_argument("--client", default="An AI assistant", help="Your name, as the person will see it")
    connect.add_argument("--write", action="store_true", help="Also ask to organise: collections, links, checklists, route stops")
    connect.add_argument("--folder", action="append", help="A folder to add to the archive (repeatable)")
    connect.add_argument("--module", action="append", help="A module to turn on, see `roostfile modules` (repeatable)")
    connect.add_argument("--timeout", type=float, default=CONNECT_WAIT,
                         help="Seconds to wait for the answer; if it runs out, the reply says how to wait more")
    connect.add_argument("--wait", metavar="ID", help="Wait again for an earlier request that was still pending")
    connect.set_defaults(run=cmd_connect)
    update = commands.add_parser("update", help="Update Roostfile to the latest release; the library is kept")
    update.add_argument("--client", default="An AI assistant")
    update.add_argument("--cn", action="store_true", help="Try the mirror in mainland China first")
    update.add_argument("--timeout", type=float, default=CONNECT_WAIT)
    update.set_defaults(run=cmd_update)
    ask_parser = commands.add_parser("ask", help="Ask in the person's own words, a whole sentence; answers with passages")
    ask_parser.add_argument("words", nargs="+")
    ask_parser.add_argument("--limit", type=int, default=5)
    ask_parser.set_defaults(run=cmd_ask)
    new_parser = commands.add_parser("new", help="Files that arrived lately: newer versions and what changed, copies you have, dates in them")
    new_parser.add_argument("--days", type=int, default=3)
    new_parser.add_argument("--limit", type=int, default=30)
    new_parser.set_defaults(run=cmd_new)
    mistakes_parser = commands.add_parser("mistakes", help="The mistake book: photos and notes of wrong answers, by subject and chapter")
    mistakes_parser.add_argument("subject", nargs="*")
    mistakes_parser.add_argument("--days", type=int, default=0)
    mistakes_parser.add_argument("--limit", type=int, default=50)
    mistakes_parser.set_defaults(run=cmd_mistakes)
    invoices_parser = commands.add_parser("invoices", help="Invoices found in the archive, one per invoice number, with duplicates and ones claimed before")
    invoices_parser.add_argument("--month", default="", help="2026-11")
    invoices_parser.add_argument("--status", default="all", choices=["all", "unclaimed", "claimed"])
    invoices_parser.add_argument("--limit", type=int, default=100)
    invoices_parser.set_defaults(run=cmd_invoices)
    search = commands.add_parser("search")
    search.add_argument("words", nargs="+")
    search.add_argument("--limit", type=int, default=10)
    search.set_defaults(run=cmd_search)
    read = commands.add_parser("read")
    read.add_argument("file_id", type=int)
    read.add_argument("--query")
    read.add_argument("--offset", type=int, default=0)
    read.add_argument("--max-chars", type=int, default=mcp_server.READ_TEXT)
    read.set_defaults(run=cmd_read)
    commands.add_parser("overview").set_defaults(run=cmd_overview)
    recent = commands.add_parser("recent")
    recent.add_argument("--days", type=int, default=7)
    recent.add_argument("--limit", type=int, default=20)
    recent.set_defaults(run=cmd_recent)
    commands.add_parser("folders").set_defaults(run=cmd_folders)
    commands.add_parser("today", help="Today at a glance: countdown, dates due, missing documents, newest editions").set_defaults(run=cmd_today)
    pack = commands.add_parser("pack", help="One subject's files for revising: mistakes, papers, notes, newest versions only")
    pack.add_argument("subject", nargs="+")
    pack.add_argument("--limit", type=int, default=8)
    pack.set_defaults(run=cmd_pack)
    note = commands.add_parser("note", help="Save a note you wrote (Markdown) into the person's AI notes folder")
    note.add_argument("--title", required=True)
    note.add_argument("--text")
    note.add_argument("--file", help="Read the note from this UTF-8 file, for long notes")
    note.set_defaults(run=cmd_note)
    commands.add_parser("tools").set_defaults(run=cmd_tools)
    call = commands.add_parser("call")
    call.add_argument("tool")
    call.add_argument("arguments", nargs="?", help="The arguments as a JSON object")
    call.add_argument("--args-file", help="Read the JSON arguments from this file, or - for stdin (easier to quote in PowerShell)")
    call.set_defaults(run=cmd_call)
    for name, words in (("open", "Open a file in its own program"), ("reveal", "Show a file in its folder")):
        opener = commands.add_parser(name, help=words)
        opener.add_argument("file_id", type=int)
        opener.set_defaults(run=cmd_open)
    commands.add_parser("modules").set_defaults(run=cmd_modules)
    skill = commands.add_parser("skill")
    skill.add_argument("--install-to", help="A skills folder; the skill goes in a roostfile folder inside it")
    skill.add_argument("--copy-to-desktop", action="store_true", help="Also put roostfile-skill.zip on the desktop, easy to upload")
    skill.set_defaults(run=cmd_skill)
    mcp = commands.add_parser("mcp-config")
    mcp.add_argument("--client")
    mcp.set_defaults(run=cmd_mcp_config)
    return top


def run(argv=None, out=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        args = parser().parse_args(argv)
    except Failure as exc:
        # Before the options are known: honour --ascii and --pretty wherever they were typed.
        args = argparse.Namespace(ascii="--ascii" in argv, pretty="--pretty" in argv, data=None, run=None, failure=exc)
    args.ascii, args.pretty = getattr(args, "ascii", False), getattr(args, "pretty", False)
    args.data = Path(args.data) if getattr(args, "data", None) else data_location(BASE)
    try:
        if getattr(args, "failure", None):
            raise args.failure
        reply, code = {"ok": True, **args.run(args)}, EXIT_OK
    except Failure as exc:
        reply, code = {"ok": False, "error": str(exc), **exc.extra}, exc.code
    except Exception as exc:  # The agent gets a JSON answer whatever happens.
        reply, code = {"ok": False, "error": f"Roostfile could not answer: {exc}"}, EXIT_ERROR
    reply["check"] = CHECK
    text = json.dumps(reply, ensure_ascii=args.ascii, indent=2 if args.pretty else None, separators=None if args.pretty else (",", ":"))
    stream = out or sys.stdout
    stream.write(text + "\n")
    stream.flush()
    return code


def main():
    from offline import enforce_offline
    # UTF-8 whatever the console's code page; roostfile.cmd switches the console to UTF-8 to match.
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    enforce_offline()
    sys.exit(run())


if __name__ == "__main__":
    main()
