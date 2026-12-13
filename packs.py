"""Packs: one folder per purpose (复试材料, 职称材料, 期末·大学物理), without moving a single file.

A pack holds shortcuts to the person's files (or, if they ask, copies to send), the newest
version of each and one of each set of identical copies, in Documents\\栖档整理\\<name>.
The files themselves stay where they are. Packs live in a folder the archive never reads,
so a shortcut or a copy is never counted as one more file.

No Qt: the window and the assistants' tools both call make_pack.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

PACK_ROOTS = ("栖档整理", "Roostfile packs")
MAX_FILES = 300
STATE = "packs.json"
_BAD = '<>:"/\\|?*'


def safe_name(text, fallback="pack") -> str:
    name = "".join("_" if char in _BAD or ord(char) < 32 else char for char in " ".join(str(text or "").split()))
    return name.strip(" .")[:80] or fallback


def root_folder(home: Path, chinese: bool) -> Path:
    documents = home / "Documents"
    return (documents if documents.is_dir() else home) / PACK_ROOTS[0 if chinese else 1]


def free_path(folder: Path, name: str) -> Path:
    """name in folder, or name (2), name (3)… when it is taken: nothing is ever overwritten."""
    target = folder / name
    stem, suffix = os.path.splitext(name)
    if suffix.lower() == ".lnk":  # 报告.pdf.lnk: number the document's name, not the shortcut's.
        inner, inner_suffix = os.path.splitext(stem)
        stem, suffix = inner, inner_suffix + suffix
    number = 2
    while target.exists() or target.is_symlink():
        target = folder / f"{stem} ({number}){suffix}"
        number += 1
    return target


def _quoted(text) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def shortcut_script(pairs) -> str:
    """PowerShell that makes one .lnk per (target, link). WScript.Shell saves through the ANSI code page,
    so each shortcut is saved under a plain name and then renamed to its real one."""
    lines = ["$ErrorActionPreference = 'Continue'", "$shell = New-Object -ComObject WScript.Shell"]
    for target, link in pairs:
        temp = str(Path(link).parent / "roostfile-pack-new.lnk")
        lines.append("try {"
                     f" $l = $shell.CreateShortcut({_quoted(temp)}); $l.TargetPath = {_quoted(target)};"
                     f" $l.WorkingDirectory = {_quoted(Path(target).parent)}; $l.Save();"
                     f" Move-Item -LiteralPath {_quoted(temp)} -Destination {_quoted(link)} -Force"
                     " } catch { Write-Output ('failed: ' + $_) }")
    return "\n".join(lines) + "\n"


def _windows_shortcuts(pairs, run=None):
    """Writes the script to a temporary file (a long list would not fit a command line) and runs it."""
    handle, script = tempfile.mkstemp(suffix=".ps1", prefix="roostfile-pack-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8-sig") as out:  # The BOM tells Windows PowerShell the file is UTF-8.
            out.write(shortcut_script(pairs))
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script]
        (run or (lambda cmd: subprocess.run(cmd, capture_output=True, timeout=120,
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))))(command)
    finally:
        try:
            os.unlink(script)
        except OSError:
            pass


def _load(data_dir: Path) -> dict:
    try:
        data = json.loads((Path(data_dir) / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(data_dir: Path, data: dict) -> None:
    path = Path(data_dir) / STATE
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temp, path)


def choose(rows, newer_ids) -> tuple[list[dict], int, int]:
    """(rows to put in, older versions left out, identical copies left out). One of each set of copies, the
    one outside chat and download folders first, then the newest."""
    import study_report
    current = [row for row in rows if row["id"] not in newer_ids]
    older = len(rows) - len(current)
    kept, seen, copies = [], {}, 0

    def preference(row):
        chat = study_report.is_chat_path(row.get("path") or "")
        downloads = any(part.casefold() in ("downloads", "下载") for part in Path(str(row.get("path") or "")).parts)
        return (chat, downloads, -(row.get("mtime") or 0))

    for row in sorted(current, key=preference):
        key = row.get("content_hash") or ("same name", row.get("size"), study_report.copy_base(row.get("name") or ""))
        if key in seen:
            copies += 1
            continue
        seen[key] = row
        kept.append(row)
    return kept, older, copies


def make_pack(core, data_dir, rows, title, mode="shortcuts", newer_ids=(), home=None, chinese=True, system=None, run=None):
    """Makes or adds to the pack called title. rows are archive rows (path, name, id, mtime, content_hash)."""
    if mode not in ("shortcuts", "copies"):
        raise ValueError("mode is shortcuts or copies")
    name = safe_name(title)
    kept, older, copies = choose(list(rows)[:MAX_FILES * 2], set(newer_ids))
    kept = kept[:MAX_FILES]
    folder = root_folder(Path(home) if home else Path.home(), chinese) / name
    folder.mkdir(parents=True, exist_ok=True)
    state = _load(data_dir)
    record = state.get(name) or {"title": str(title), "folder": str(folder), "made": time.time(), "files": []}
    already = {item.get("source") for item in record["files"]}
    windows = (system or os.name) == "nt"
    made, missing, pairs = [], [], []
    for row in kept:
        source = str(row["path"])
        if source in already:
            continue
        if not os.path.isfile(source):
            missing.append(row["name"])
            continue
        if mode == "copies":
            target = free_path(folder, row["name"])
            shutil.copy2(source, target)
        elif windows:
            target = free_path(folder, row["name"] + ".lnk")
            pairs.append((source, str(target)))
        else:
            target = free_path(folder, row["name"])
            os.symlink(source, target)
        made.append({"id": row["id"], "name": row["name"], "source": source, "item": str(target)})
    if pairs:
        _windows_shortcuts(pairs, run)
        made = [item for item in made if not item["item"].endswith(".lnk") or os.path.exists(item["item"])]
    record["files"].extend({"source": item["source"], "item": item["item"], "id": item["id"]} for item in made)
    record["mode"], record["updated"] = mode, time.time()
    state[name] = record
    _save(data_dir, state)
    return {"pack": name, "folder": str(folder), "mode": mode, "added": [item["name"] for item in made],
            "already_in": len([row for row in kept if str(row["path"]) in already]), "older_left_out": older,
            "copies_left_out": copies, "missing": missing}


def list_packs(data_dir) -> list[dict]:
    return [{"pack": name, "title": record.get("title", name), "folder": record.get("folder"), "mode": record.get("mode", "shortcuts"),
             "files": len(record.get("files") or []), "updated": record.get("updated")}
            for name, record in sorted(_load(data_dir).items(), key=lambda item: -(item[1].get("updated") or 0))]
