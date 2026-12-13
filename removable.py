"""USB drives: remember what is on them after they are unplugged, and find them again under another letter.

A teacher's lessons live on a USB stick as much as on the computer. An assistant only sees what is
plugged in right now. Roostfile reads a stick once, when the person says so, and keeps its records
when it is pulled out, so a search still answers "第3课终稿.pptx is on the blue stick, two days newer
than the copy on the computer". The stick is known by its volume serial number, so it is found again
when Windows gives it E: one day and F: the next.

No Qt. On systems without the Windows drive calls, drives() is empty and nothing here does anything.
"""
from __future__ import annotations

import os
from pathlib import Path
import string

DRIVE_REMOVABLE = 2
TABLE = """CREATE TABLE IF NOT EXISTS removable_sources (
    source_id INTEGER PRIMARY KEY,
    serial INTEGER NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    inside TEXT NOT NULL DEFAULT ''
)"""


def _windows_drives():
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.windll.kernel32
    mask = kernel.GetLogicalDrives()
    found = []
    for index, letter in enumerate(string.ascii_uppercase):
        if not mask & (1 << index):
            continue
        root = f"{letter}:\\"
        kind = kernel.GetDriveTypeW(root)
        label = ctypes.create_unicode_buffer(261)
        serial = wintypes.DWORD()
        ok = kernel.GetVolumeInformationW(root, label, 261, ctypes.byref(serial), None, None, None, 0)
        found.append({"root": root, "removable": kind == DRIVE_REMOVABLE, "label": label.value if ok else "",
                      "serial": int(serial.value) if ok else 0})
    return found


def drives(probe=None) -> list[dict]:
    """[{root, removable, label, serial}] for every drive letter in use. Empty off Windows."""
    if probe is not None:
        return list(probe())
    if os.name != "nt":
        return []
    try:
        return _windows_drives()
    except (OSError, AttributeError, ValueError):
        return []


def _ensure(db):
    db.execute(TABLE)


def remember(core, source_id, path, probe=None) -> dict | None:
    """Notes which stick a source is on, when it is on one. Returns the drive, or None."""
    here = os.path.normcase(os.path.abspath(str(path)))
    drive = next((item for item in drives(probe) if item["removable"] and item["serial"]
                  and (here + os.sep).startswith(os.path.normcase(os.path.abspath(item["root"])).rstrip("\\/") + os.sep)), None)
    if drive is None:
        return None
    inside = os.path.relpath(os.path.abspath(str(path)), drive["root"])
    with core._connect() as db:
        _ensure(db)
        db.execute("INSERT OR REPLACE INTO removable_sources(source_id,serial,label,inside) VALUES(?,?,?,?)",
                   (int(source_id), drive["serial"], drive["label"], "" if inside == "." else inside))
    return drive


def remembered(core) -> dict:
    """{source_id: {serial, label, inside}}"""
    with core._connect() as db:
        _ensure(db)
        return {row["source_id"]: {"serial": row["serial"], "label": row["label"], "inside": row["inside"]}
                for row in db.execute("SELECT source_id,serial,label,inside FROM removable_sources")}


def relocate(core, probe=None) -> list[dict]:
    """Sources on a stick that came back under another letter get their new paths. Returns what moved."""
    known = remembered(core)
    if not known:
        return []
    by_serial = {item["serial"]: item for item in drives(probe) if item["removable"] and item["serial"]}
    moved = []
    for source in core.sources():
        info = known.get(source["id"])
        drive = by_serial.get(info["serial"]) if info else None
        if drive is None:
            continue
        new_path = os.path.join(drive["root"], info["inside"]) if info["inside"] else drive["root"]
        old_path = source["path"]
        if os.path.normcase(os.path.abspath(new_path)) == os.path.normcase(os.path.abspath(old_path)) or Path(old_path).is_dir():
            continue
        core.relocate_source(source["id"], new_path)
        moved.append({"source_id": source["id"], "from": old_path, "to": new_path, "label": drive["label"]})
    return moved


def offline_note(core, rows) -> dict:
    """{file_id: "on USB drive «label», not plugged in"} for rows whose folder is a stick that is not there now."""
    known = remembered(core)
    if not known:
        return {}
    away = {source["id"] for source in core.sources() if source["id"] in known and not Path(source["path"]).is_dir()}
    notes = {}
    for row in rows:
        if row.get("source_id") in away:
            label = known[row["source_id"]]["label"]
            notes[row["id"]] = f"on USB drive «{label}», not plugged in" if label else "on a USB drive that is not plugged in"
    return notes


def new_sticks(core, declined=(), probe=None, count=None) -> list[dict]:
    """Sticks plugged in now that Roostfile has not read and the person has not said no to, with about how many files."""
    import study_connect
    known = {info["serial"] for info in remembered(core).values()}
    added = [os.path.normcase(source["path"]) for source in core.sources()]
    found = []
    for drive in drives(probe):
        if not drive["removable"] or not drive["serial"] or drive["serial"] in known or drive["serial"] in set(declined):
            continue
        if any(path.startswith(os.path.normcase(drive["root"])) for path in added):
            continue
        files = (count or study_connect.count_files)(drive["root"])
        if files is not None and files < 5:
            continue
        found.append({**drive, "files": files})
    return found
