"""Where chat apps keep the files people receive, so they can be added like any folder.

Most of a student's files arrive through WeChat or QQ and land in folders few
people ever open. This only looks for those folders by their known layout and
returns the file folders inside them, never chat history, images in the apps'
own formats, or databases. Nothing is read until the person adds a folder.
"""
from __future__ import annotations

import os
import re
import string
import sys
from pathlib import Path

# (app, root folder name, the file folder inside each account folder)
LAYOUTS = (
    ("WeChat", "WeChat Files", ("FileStorage", "File")),  # WeChat 3 for Windows
    ("WeChat", "xwechat_files", ("msg", "file")),  # WeChat 4
    ("QQ", "Tencent Files", ("FileRecv",)),  # QQ before QQ NT
    ("QQ", "Tencent Files", ("nt_qq", "nt_data", "File")),  # QQ NT
)
SKIPPED_ACCOUNTS = {"all users", "applet", "wmpf", "backup", "all_users"}
MAX_ROOTS = 12


def _documents(home: Path) -> list[Path]:
    places = [home / "Documents", home / "OneDrive" / "Documents", home / "OneDrive" / "文档"]
    return [place for place in places if place.is_dir()]


def _configured_wechat_root(appdata: Path) -> list[Path]:
    """WeChat 3 writes a moved storage folder into a small config file."""
    found = []
    config = appdata / "Tencent" / "WeChat" / "All Users" / "config" / "3ebffe94.ini"
    try:
        value = config.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return found
    if value and value.lower() not in ("mydocument:", "mydocument"):
        found.append(Path(value) / "WeChat Files")
    return found


def _drive_roots() -> list[Path]:
    if os.name != "nt":
        return []
    return [Path(f"{letter}:\\") for letter in string.ascii_uppercase[2:] if Path(f"{letter}:\\").exists()][:8]


def _mac_roots(home: Path) -> list[Path]:
    container = home / "Library" / "Containers" / "com.tencent.xinWeChat" / "Data"
    return [container / "Documents"] if container.is_dir() else []


def candidate_roots(home=None, appdata=None, drives=None) -> list[Path]:
    """Folders that may hold a chat app's storage root, nearest first."""
    home = Path(home) if home else Path.home()
    appdata = Path(appdata) if appdata else Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    roots = [*_documents(home), *_configured_wechat_root(appdata), home]
    if sys.platform == "darwin":
        roots += _mac_roots(home)
    roots += list(drives) if drives is not None else _drive_roots()
    unique, seen = [], set()
    for root in roots:
        key = str(root).lower()
        if key not in seen:
            seen.add(key)
            unique.append(Path(root))
    return unique[:MAX_ROOTS]


def chat_folders(home=None, appdata=None, drives=None) -> list[dict]:
    """[{"app": "WeChat", "account": "wxid_…", "path": Path}] for each file folder that exists."""
    found, seen = [], set()
    for base in candidate_roots(home, appdata, drives):
        for app, root_name, inside in LAYOUTS:
            # A moved WeChat folder may itself be the root, or hold it one level down.
            for root in (base / root_name, base) if base.name == root_name else (base / root_name,):
                try:
                    accounts = [entry for entry in root.iterdir() if entry.is_dir()] if root.is_dir() else []
                except OSError:
                    continue
                for account in sorted(accounts):
                    if account.name.lower() in SKIPPED_ACCOUNTS:
                        continue
                    folder = account.joinpath(*inside)
                    key = str(folder).lower()
                    if key in seen or not folder.is_dir():
                        continue
                    seen.add(key)
                    found.append({"app": app, "account": account.name, "path": folder})
    return found


def chat_app_of(path) -> str:
    """"WeChat" or "QQ" when a path is inside one of their storage folders, else ""."""
    text = str(path).replace("\\", "/").lower()
    if re.search(r"/(wechat files|xwechat_files)/|com\.tencent\.xinwechat", text):
        return "WeChat"
    if "/tencent files/" in text:
        return "QQ"
    return ""
