"""How an AI agent asks for access, and how the person answers in Roostfile's own window.

An agent (WorkBuddy, Doubao, Codex, Claude...) runs ``roostfile connect``. It cannot
turn anything on by itself: the command leaves a request in the archive folder, the
window shows it, and only a click there answers it. Files only, no network: the app
has no network transport at all (see offline.py), loopback included.

    data/agent-requests/<id>.json         the request, written by roostfile_cli.py
    data/agent-requests/<id>.answer.json  the answer, written by the window
    data/agent-requests/app-alive         touched by the window every few seconds

A request nobody answered expires, and the window ignores it once its file is gone,
so a dialog never appears long after the agent stopped waiting.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata
import uuid

FOLDER = "agent-requests"
# Where save_note puts what assistants write, in the interface language. Kept here so every part agrees.
NOTE_FOLDERS = ("栖档 AI 笔记", "Roostfile AI notes")
ALIVE = "app-alive"
ALIVE_SECONDS = 15  # The window touches app-alive more often than this while it runs.
EXPIRES = 10 * 60  # A request older than this is never shown.
MAX_PATHS = 20
MAX_MODULES = 12
KINDS = ("setup", "update", "moves")


def folder(data_dir) -> Path:
    return Path(data_dir) / FOLDER


_ID = re.compile(r"[0-9a-f]{12}")
FUTURE_SLACK = 60  # Seconds a request's time may run ahead of this clock before it counts as forged.


def _printable(text) -> str:
    """Text without control or format characters: no line breaks, and no right-to-left override that turns a name around."""
    return "".join(char for char in str(text or "") if unicodedata.category(char)[0] not in "C" and char not in "<>")


def clean_client(name) -> str:
    """The agent's name as shown in the dialog: printable, short, never empty."""
    text = " ".join(_printable(name).split())
    return text[:40] or "An AI assistant"


def valid_id(request_id) -> bool:
    """Only ids submit() makes: a request file can never name a path outside the requests folder."""
    return isinstance(request_id, str) and bool(_ID.fullmatch(request_id))


def risky_folder(path) -> str:
    """Why a folder may not be added on an agent's request, or "" when it may: a whole drive, or the system's own folders."""
    folder = Path(path)
    if folder == Path(folder.anchor) or len(folder.parts) <= 1:
        return "a whole drive"
    # Only Windows' own program folders, and only at the top of a drive: AppData stays allowed, since some
    # apps keep the files people receive there (and the temporary folder lives in it too).
    top = folder.parts[1].casefold() if len(folder.parts) > 1 else ""
    if os.name == "nt" and top in {"windows", "program files", "program files (x86)", "programdata"}:
        return "a system folder"
    if folder in (Path("/usr"), Path("/etc"), Path("/bin"), Path("/System"), Path("/Library")):
        return "a system folder"
    return ""


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temp, path)  # Readers see the old file or the whole new one, never half of it.


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def submit(data_dir, client, read=True, write=False, paths=(), modules=(), clock=time.time) -> str:
    """Leaves a setup request for the window and returns its id."""
    paths = [str(path) for path in paths][:MAX_PATHS]
    modules = [str(key) for key in modules if isinstance(key, str)][:MAX_MODULES]
    request_id = uuid.uuid4().hex[:12]
    _write_json(folder(data_dir) / f"{request_id}.json", {
        "id": request_id, "kind": "setup", "client": clean_client(client), "created": clock(),
        "read": bool(read or write), "write": bool(write), "paths": paths, "modules": modules})
    return request_id


def submit_update(data_dir, client, mirror_first=False, clock=time.time) -> str:
    """Asks the window to update Roostfile: it starts the installer, then quits so files can be replaced."""
    request_id = uuid.uuid4().hex[:12]
    _write_json(folder(data_dir) / f"{request_id}.json", {
        "id": request_id, "kind": "update", "client": clean_client(client), "created": clock(), "mirror_first": bool(mirror_first)})
    return request_id


def submit_moves(data_dir, client, plan_id, clock=time.time) -> str:
    """Asks the window to show a move plan (moves.py) for the person to allow or not."""
    request_id = uuid.uuid4().hex[:12]
    _write_json(folder(data_dir) / f"{request_id}.json", {
        "id": request_id, "kind": "moves", "client": clean_client(client), "created": clock(), "plan_id": str(plan_id)[:12]})
    return request_id


def answer_of(data_dir, request_id):
    if not valid_id(request_id):
        return None
    return _read_json(folder(data_dir) / f"{request_id}.answer.json")


def withdraw(data_dir, request_id) -> None:
    """The agent stopped waiting: the window will not show this request any more."""
    if not valid_id(request_id):
        return
    for name in (f"{request_id}.json", f"{request_id}.answer.json"):
        try:
            (folder(data_dir) / name).unlink()
        except OSError:
            pass


def wait(data_dir, request_id, timeout, clock=time.monotonic, sleep=time.sleep, step=0.5, withdraw_on_timeout=True):
    """The answer, or None when the person did not answer in time.

    On timeout the request is withdrawn, unless withdraw_on_timeout is False: then it stays in the
    window until it expires, and an Allow clicked later still counts.
    """
    deadline = clock() + timeout
    while True:
        found = answer_of(data_dir, request_id)
        if found is not None:
            withdraw(data_dir, request_id)
            return found
        if clock() >= deadline:
            if withdraw_on_timeout:
                withdraw(data_dir, request_id)
            return None
        sleep(step)


def pending(data_dir, clock=time.time) -> list[dict]:
    """Requests the window should show, oldest first. Expired ones are removed."""
    where = folder(data_dir)
    if not where.is_dir():
        return []
    found = []
    for path in sorted(where.glob("*.json")):
        if path.name.endswith(".answer.json"):
            continue
        request = _read_json(path)
        # The id must be one submit() makes and match the file's own name, or the file is ignored.
        if (not isinstance(request, dict) or request.get("kind") not in KINDS or not valid_id(request.get("id"))
                or path.name != f"{request['id']}.json"):
            continue
        if (where / f"{request['id']}.answer.json").exists():
            continue
        created = request.get("created")
        age = clock() - created if isinstance(created, (int, float)) else None
        if age is None or age > EXPIRES or age < -FUTURE_SLACK:
            withdraw(data_dir, request["id"])  # Expired, or dated in the future to jump the queue.
            continue
        request["client"] = clean_client(request.get("client"))
        request["mirror_first"] = bool(request.get("mirror_first"))
        request["plan_id"] = str(request.get("plan_id") or "")[:12]
        request["paths"] = [str(path) for path in request.get("paths") or [] if isinstance(path, str)][:MAX_PATHS]
        request["modules"] = [key for key in request.get("modules") or [] if isinstance(key, str)][:MAX_MODULES]
        request["read"], request["write"] = bool(request.get("read")), bool(request.get("write"))
        found.append(request)
    return sorted(found, key=lambda item: item["created"])


def still_waiting(data_dir, request_id) -> bool:
    return valid_id(request_id) and (folder(data_dir) / f"{request_id}.json").exists()


def respond(data_dir, request_id, allowed, **details) -> None:
    """The window's answer. Nothing is written for a request the agent already withdrew."""
    if still_waiting(data_dir, request_id):
        _write_json(folder(data_dir) / f"{request_id}.answer.json", {"id": request_id, "allowed": bool(allowed), **details})


def touch_alive(data_dir, clock=time.time) -> None:
    path = folder(data_dir) / ALIVE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{os.getpid()} {clock():.3f}", encoding="utf-8")


def app_running(data_dir, clock=time.time) -> bool:
    """Whether the window touched app-alive recently, so it will see a request."""
    try:
        stamp = float((folder(data_dir) / ALIVE).read_text(encoding="utf-8").split()[1])
    except (OSError, ValueError, IndexError):
        return False
    return -2 <= clock() - stamp <= ALIVE_SECONDS  # A little slack for clocks read a moment apart.


# ---------------------------------------------------------------- starting the window

def pythonw(base) -> list[str]:
    """How to start the window without a console."""
    if os.name == "nt":
        for candidate in (Path(base) / "runtime" / "pythonw.exe", Path(sys.executable).with_name("pythonw.exe")):
            if candidate.is_file():
                return [str(candidate)]
    return [sys.executable]


def launch_app(base) -> None:
    """Starts the window in the tray, detached from whoever asked."""
    base = Path(base)
    command = [*pythonw(base), str(base / "desktop_app.py"), "--background"]
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(command, cwd=base, creationflags=flags, close_fds=True, **quiet)
    else:
        subprocess.Popen(command, cwd=base, start_new_session=True, **quiet)


def ensure_running(data_dir, launch, clock=time.monotonic, sleep=time.sleep, timeout=30) -> bool:
    """Calls launch() if the window is not running. Whether it is running now."""
    if app_running(data_dir):
        return True
    launch()
    deadline = clock() + timeout
    while clock() < deadline:
        sleep(0.5)
        if app_running(data_dir):
            return True
    return False


# ---------------------------------------------------------------- updating

# Where install.ps1 lives. The mirror in mainland China serves the same release with install-cn.ps1;
# its address is filled in once it is deployed (empty: GitHub only).
INSTALLERS = {"github": "https://raw.githubusercontent.com/weichiwes/roostfile/main/install.ps1", "cn": ""}


def updater_script(mirror_first=False, wait_seconds=3) -> str:
    """PowerShell that waits for Roostfile to close, then runs the first installer that downloads."""
    order = [INSTALLERS["cn"], INSTALLERS["github"]] if mirror_first else [INSTALLERS["github"], INSTALLERS["cn"]]
    urls = ", ".join(f"'{url}'" for url in order if url)
    return (f"Start-Sleep {int(wait_seconds)}; $script = $null; "
            f"foreach ($url in @({urls})) {{ try {{ $script = Invoke-RestMethod -Uri $url -TimeoutSec 20; break }} catch {{ }} }}; "
            "if ($script) { Invoke-Expression $script } else { Write-Host 'Could not download the installer. Check the network and try again.' -ForegroundColor Red; Start-Sleep 15 }")


def start_updater(mirror_first=False) -> None:
    """Opens a PowerShell window that runs the installer. Windows only: the installer is install.ps1."""
    if os.name != "nt":
        raise OSError("Updating from here works on Windows. On a Mac, update the copy you run from source.")
    subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", updater_script(mirror_first)],
                     creationflags=subprocess.CREATE_NEW_CONSOLE, close_fds=True)


# ---------------------------------------------------------------- what assistants did

LOG = "ai-activity.jsonl"
LOG_KEEP = 2000  # Lines kept; older ones are dropped when the file grows past twice this.


def log_activity(data_dir, client, tool, detail="", count=None, ok=True, clock=time.time, refused=False) -> None:
    """One line per tool call: who, when, which tool, what it looked for. Stays in the archive folder."""
    path = Path(data_dir) / LOG
    entry = {"at": round(clock()), "client": clean_client(client), "tool": _printable(tool)[:60],
             "detail": " ".join(_printable(detail).split())[:160], "ok": bool(ok)}
    if count is not None:
        entry["count"] = count
    if refused:
        entry["refused"] = True  # Not allowed, as opposed to a call that failed for its own reasons.
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if path.stat().st_size > LOG_KEEP * 2 * 200:
            lines = path.read_text(encoding="utf-8").splitlines()[-LOG_KEEP:]
            _write_text(path, "\n".join(lines) + "\n")
    except OSError:
        pass  # A log that cannot be written never stops the answer.


def _write_text(path: Path, text: str) -> None:
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def activity(data_dir, limit=200) -> list[dict]:
    """The newest entries first."""
    try:
        lines = (Path(data_dir) / LOG).read_text(encoding="utf-8").splitlines()[-limit:]
    except OSError:
        return []
    found = []
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and "tool" in entry:
            found.append(entry)
    return found


def clear_activity(data_dir) -> None:
    try:
        (Path(data_dir) / LOG).unlink()
    except OSError:
        pass
