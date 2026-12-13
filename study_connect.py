"""Folders other apps keep, Zotero's library, and setups for AI assistants. No Qt.

Students already keep their files in a handful of apps: WeChat and QQ for what
classmates send, Baidu Netdisk or Quark for downloaded past papers, OneDrive or
iCloud for coursework, Zotero for papers. This finds those apps' folders by their
known layouts, so a person can add them like any folder. It only looks: it never
writes to another app's folders or settings, and nothing is read until the person
adds a folder.

Every finder takes its roots (home, AppData, drives, environment) as arguments, so
tests can build a fake computer. Where a default below is a guess rather than a
documented layout, the comment says so.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sqlite3
import string
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

import chat_inbox

# key: (English name, kind). Kinds: chat, cloud, sync, research, notes.
APPS = {
    "wechat": ("WeChat", "chat"),
    "qq": ("QQ", "chat"),
    "baidu": ("Baidu Netdisk", "cloud"),
    "quark": ("Quark Drive", "cloud"),
    "aliyun": ("Aliyun Drive", "cloud"),
    "123pan": ("123 Cloud Drive", "cloud"),
    "onedrive": ("OneDrive", "sync"),
    "icloud": ("iCloud Drive", "sync"),
    "dropbox": ("Dropbox", "sync"),
    "nutstore": ("Nutstore", "sync"),
    "zotero": ("Zotero", "research"),
    "obsidian": ("Obsidian", "notes"),
}
CHAT_KEYS = {"WeChat": "wechat", "QQ": "qq"}

# Download folders of cloud drives, looked for under the home folder, Downloads,
# Documents and each drive's root.
# - Baidu Netdisk: "BaiduNetdiskDownload" is its long-standing default on Windows (the
#   installer puts it at the root of a data drive such as D:, or in the home folder).
#   The macOS names are a guess.
# - Quark, Aliyun and 123: their PC clients ask for a folder on first download. These
#   names are guesses from what the clients suggest; a person can pick the folder by hand.
CLOUD_FOLDERS = {
    "baidu": ("BaiduNetdiskDownload", "百度网盘", "BaiduNetdisk"),
    "quark": ("夸克网盘", "QuarkDownloads", "Quark Downloads", "QuarkNetdisk"),
    "aliyun": ("阿里云盘", "阿里云盘下载", "aDrive", "AliyunDrive"),
    "123pan": ("123云盘", "123云盘下载", "123pan"),
}
# Baidu keeps its settings in small .ini files under %APPDATA%\baidu\BaiduNetdisk. The key
# names differ between versions, so this looks for any key mentioning a download path. A guess.
_BAIDU_KEY = re.compile(r"^\s*[\w.]*(?:download|save)[\w.]*(?:path|dir|folder)[\w.]*\s*[=:]\s*(.+?)\s*$", re.I | re.M)
CONFIG_LIMIT = 256 * 1024
MAX_SCAN_FILES = 40


@dataclass
class Roots:
    """Where to look. Real values by default; tests pass a fake computer."""

    home: Path
    appdata: Path  # Windows %APPDATA% (Roaming)
    localappdata: Path  # Windows %LOCALAPPDATA%
    env: dict = field(default_factory=dict)
    drives: list = field(default_factory=list)  # Extra drive roots, D:\ and on.
    platform: str = sys.platform


def default_drives() -> list[Path]:
    if os.name != "nt":
        return []
    return [Path(f"{letter}:\\") for letter in string.ascii_uppercase[2:] if Path(f"{letter}:\\").exists()][:8]


def roots(home=None, appdata=None, localappdata=None, env=None, drives=None, platform=None) -> Roots:
    environ = dict(os.environ) if env is None else dict(env)
    home = Path(home) if home else Path.home()
    return Roots(
        home=home,
        appdata=Path(appdata) if appdata else Path(environ.get("APPDATA") or home / "AppData" / "Roaming"),
        localappdata=Path(localappdata) if localappdata else Path(environ.get("LOCALAPPDATA") or home / "AppData" / "Local"),
        env=environ,
        drives=[Path(drive) for drive in drives] if drives is not None else default_drives(),
        platform=platform or sys.platform,
    )


def _is_dir(path) -> bool:
    try:
        return Path(path).is_dir()
    except (OSError, ValueError):
        return False


def _children(folder) -> list[Path]:
    try:
        return sorted(entry for entry in Path(folder).iterdir() if entry.is_dir())
    except OSError:
        return []


def _read_small(path) -> str:
    try:
        path = Path(path)
        if not path.is_file() or path.stat().st_size > CONFIG_LIMIT:
            return ""
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _found(key, path, **extra) -> dict:
    name, kind = APPS[key]
    return {"key": key, "app": name, "kind": kind, "path": Path(path), **extra}


# ---------------------------------------------------------------- finders

def chat_found(r: Roots) -> list[dict]:
    """WeChat and QQ receive folders, through chat_inbox."""
    return [_found(CHAT_KEYS[item["app"]], item["path"], account=item.get("account", ""))
            for item in chat_inbox.chat_folders(r.home, r.appdata, r.drives) if item["app"] in CHAT_KEYS]


def _cloud_bases(r: Roots) -> list[Path]:
    return [r.home, r.home / "Downloads", r.home / "Documents", r.home / "Desktop", *r.drives]


def _baidu_configured(r: Roots) -> list[Path]:
    """Download folders named in Baidu Netdisk's settings files (a guess at the key names)."""
    found, looked = [], 0
    for base in (r.appdata / "baidu" / "BaiduNetdisk", r.localappdata / "baidu" / "BaiduNetdisk"):
        if not _is_dir(base):
            continue
        for depth in ("*.ini", "*/*.ini", "*/*/*.ini"):
            for config in sorted(base.glob(depth)):
                looked += 1
                if looked > MAX_SCAN_FILES:
                    return found
                for match in _BAIDU_KEY.finditer(_read_small(config)):
                    value = match.group(1).strip().strip('"\'')
                    if value and (len(value) > 2 and value[1] == ":" or value.startswith(("/", "\\\\"))):
                        found.append(Path(value))
    return found


def cloud_found(r: Roots) -> list[dict]:
    found = []
    for key, names in CLOUD_FOLDERS.items():
        places = _baidu_configured(r) if key == "baidu" else []
        places += [base / name for base in _cloud_bases(r) for name in names]
        if r.platform == "darwin":  # Guess: the Mac clients default to a folder in Downloads.
            places += [r.home / "Downloads" / name for name in names]
        for place in places:
            if _is_dir(place):
                found.append(_found(key, place, guess=key != "baidu"))
    return found


def onedrive_found(r: Roots) -> list[dict]:
    """The OneDrive client sets %OneDrive%, %OneDriveConsumer% and %OneDriveCommercial% on Windows."""
    places = [Path(r.env[name]) for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial") if r.env.get(name)]
    places += [child for child in _children(r.home) if child.name == "OneDrive" or child.name.startswith("OneDrive - ")]
    places += [child for child in _children(r.home / "Library" / "CloudStorage") if child.name.startswith("OneDrive")]
    return [_found("onedrive", place) for place in places if _is_dir(place)]


def icloud_found(r: Roots) -> list[dict]:
    """iCloud for Windows keeps %USERPROFILE%\\iCloudDrive; a Mac keeps Mobile Documents."""
    places = [r.home / "iCloudDrive", r.home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"]
    return [_found("icloud", place) for place in places if _is_dir(place)]


def dropbox_found(r: Roots) -> list[dict]:
    """Dropbox writes its folders to info.json: {"personal": {"path": ...}, "business": {"path": ...}}."""
    places = []
    for info in (r.appdata / "Dropbox" / "info.json", r.localappdata / "Dropbox" / "info.json", r.home / ".dropbox" / "info.json"):
        try:
            data = json.loads(_read_small(info) or "{}")
        except ValueError:
            continue
        for account in (data.values() if isinstance(data, dict) else ()):
            if isinstance(account, dict) and isinstance(account.get("path"), str):
                places.append(Path(account["path"]))
    places += [r.home / "Dropbox"]
    places += [child for child in _children(r.home / "Library" / "CloudStorage") if child.name.startswith("Dropbox")]
    return [_found("dropbox", place) for place in places if _is_dir(place)]


def nutstore_found(r: Roots) -> list[dict]:
    """Nutstore (坚果云) syncs into a folder in the home folder. Names are a guess from its defaults."""
    places = [r.home / "Nutstore", r.home / "Nutstore Files", r.home / "坚果云"]
    return [_found("nutstore", place, guess=True) for place in places if _is_dir(place)]


def _profiles(r: Roots) -> list[Path]:
    """Firefox-style profile folders, as Zotero uses."""
    folders = [r.appdata.joinpath("Zotero", "Zotero", "Profiles"),  # Windows
               r.home.joinpath("Library", "Application Support", "Zotero", "Profiles"),  # macOS
               r.home.joinpath(".zotero", "zotero")]  # Linux
    return [profile for folder in folders for profile in _children(folder)]


_PREF = re.compile(r'user_pref\(\s*"([^"]+)"\s*,\s*("(?:[^"\\]|\\.)*"|true|false|-?\d+)\s*\)')


def zotero_prefs(r: Roots) -> dict:
    """extensions.zotero.* preferences from each profile's prefs.js, the last profile winning."""
    prefs = {}
    for profile in _profiles(r):
        for key, value in _PREF.findall(_read_small(profile / "prefs.js")):
            if key.startswith("extensions.zotero."):
                try:
                    prefs[key[len("extensions.zotero."):]] = json.loads(value)
                except ValueError:
                    continue
    return prefs


def zotero_dirs(r: Roots) -> list[Path]:
    """Zotero data folders: the one set in Settings > Advanced (prefs.js dataDir), then ~/Zotero."""
    prefs = zotero_prefs(r)
    places = []
    if prefs.get("useDataDir") is not False and isinstance(prefs.get("dataDir"), str) and prefs["dataDir"]:
        places.append(Path(prefs["dataDir"]))
    places.append(r.home / "Zotero")
    unique = []
    for place in places:
        if (place / "zotero.sqlite").is_file() or _is_dir(place / "storage"):
            if _key(place) not in {_key(seen) for seen in unique}:
                unique.append(place)
    return unique


def zotero_found(r: Roots) -> list[dict]:
    """Each Zotero data folder's storage folder, and the base folder for linked files if one is set."""
    found = []
    for data_dir in zotero_dirs(r):
        storage = data_dir / "storage"
        if _is_dir(storage):
            found.append(_found("zotero", storage, library=data_dir, role="storage"))
    base = zotero_prefs(r).get("baseAttachmentPath")
    if isinstance(base, str) and base and _is_dir(base):
        found.append(_found("zotero", Path(base), role="linked"))
    return found


def obsidian_found(r: Roots) -> list[dict]:
    """Obsidian lists its vaults in obsidian.json: {"vaults": {id: {"path": ...}}}."""
    places = []
    for config in (r.appdata / "obsidian" / "obsidian.json",
                   r.home / "Library" / "Application Support" / "obsidian" / "obsidian.json",
                   r.home / ".config" / "obsidian" / "obsidian.json"):
        try:
            vaults = (json.loads(_read_small(config) or "{}") or {}).get("vaults") or {}
        except (ValueError, AttributeError):
            continue
        if isinstance(vaults, dict):
            places += [Path(vault["path"]) for vault in vaults.values() if isinstance(vault, dict) and isinstance(vault.get("path"), str)]
    return [_found("obsidian", place) for place in places if _is_dir(place)]


FINDERS = (chat_found, cloud_found, onedrive_found, icloud_found, dropbox_found, nutstore_found, zotero_found, obsidian_found)


def find_folders(r: Roots | None = None) -> list[dict]:
    """[{key, app, kind, path, ...}] for every app folder that exists, each path once."""
    r = r or roots()
    found, seen = [], set()
    for finder in FINDERS:
        try:
            items = finder(r)
        except OSError:
            continue
        for item in items:
            key = _key(item["path"])
            if key not in seen:
                seen.add(key)
                found.append(item)
    return found


# Top-level folders on other drives that hold programs, games or the system, never a person's files.
_NOT_FILES = {"$recycle.bin", "system volume information", "program files", "program files (x86)", "programdata", "windows",
              "recovery", "perflogs", "msocache", "boot", "config.msi", "windowsapps", "wpsystem", "xboxgames", "onedrivetemp",
              "intel", "amd", "nvidia", "drivers", "steam", "steamlibrary", "epic games", "wegame", "games", "riot games",
              "tencent", "netease", "mihoyo", "genshin impact", "battle.net", "origin games", "ea games", "ubisoft", "jetbrains",
              "python", "anaconda3", "miniconda3", "msys64", "cygwin64", "android", "androidsdk", "vmware", "virtualbox vms",
              "docker", "wsl", "cache", "temp", "tmp", "users", "documents and settings"}
_PROGRAM_EXTS = (".exe", ".dll", ".sys", ".msi")


def drive_folders(drives, most=8, seconds=0.2) -> list[dict]:
    """[{key, app, path}] for folders at the top of other drives (D:\\资料, E:\\课件) that look like they hold files.

    Program, game and system folders are skipped, and so is any folder with programs at its top.
    Only names are listed; nothing is read.
    """
    found = []
    system = os.environ.get("SystemDrive", "C:").casefold()
    for drive in drives:
        if str(drive).casefold().startswith(system):
            continue  # The system drive: its own folders are Users, Windows and programs.
        try:
            children = sorted(_children(drive), key=lambda child: child.name.casefold())
        except OSError:
            continue
        for child in children:
            name = child.name.casefold()
            if name in _NOT_FILES or name.startswith(("$", ".")):
                continue
            try:
                with os.scandir(child) as entries:
                    if any(entry.name.casefold().endswith(_PROGRAM_EXTS) for entry, _ in zip(entries, range(200))):
                        continue
            except OSError:
                continue
            count = count_files(child, seconds=seconds)
            if count is not None and count < 10:
                continue
            found.append({"key": "drive", "app": str(drive).rstrip("\\/"), "path": str(child)})
            if len(found) >= most:
                return found
    return found


def count_files(folder, limit=20000, seconds=1.0, clock=None) -> int | None:
    """How many files a found folder holds, for a card's "about 230 files". Only names are listed, nothing is read.

    Hidden folders are skipped. None when it cannot be counted, or there are more than
    limit entries, or it takes longer than seconds (a huge chat folder), so a card then
    says only that the folder was found.
    """
    import time
    clock = clock or time.monotonic
    deadline = clock() + seconds
    root = os.fspath(folder)
    pending, count, seen = [root], 0, 0
    while pending:
        here = pending.pop()
        try:
            with os.scandir(here) as entries:
                for entry in entries:
                    seen += 1
                    if seen > limit or clock() > deadline:
                        return None
                    if entry.name.startswith("."):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            count += 1
                    except OSError:
                        continue
        except OSError:
            if here == root:
                return None  # The folder itself cannot be listed; a locked subfolder is just skipped.
    return count


# ---------------------------------------------------------------- the archive

def _key(path) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path))).rstrip("\\/")


path_key = _key  # How two paths are compared, for pages that remember folders.


def _within(child, parent) -> bool:
    child, parent = _key(child), _key(parent)
    return child == parent or child.startswith(parent + os.sep) or child.startswith(parent + "/")


def folder_state(path, sources) -> str:
    """added (it is a source), inside (a source holds it), contains (it holds a source) or new."""
    folders = [source["path"] for source in sources if not source.get("picks")]
    if any(_key(path) == _key(folder) for folder in folders):
        return "added"
    if any(_within(path, folder) for folder in folders):
        return "inside"
    if any(_within(folder, path) for folder in folders):
        return "contains"
    return "new"


IN_ARCHIVE = ("added", "inside")


def annotate(found, sources) -> list[dict]:
    """Adds state and in_archive to each found folder. Returns the list."""
    for item in found:
        item["state"] = folder_state(item["path"], sources)
        item["in_archive"] = item["state"] in IN_ARCHIVE
    return found


def by_app(found) -> dict:
    grouped = {}
    for item in found:
        grouped.setdefault(item["key"], []).append(item)
    return grouped


# ---------------------------------------------------------------- Zotero's library

ZOTERO_DB = "zotero.sqlite"
_PUBLICATION_FIELDS = ("publicationTitle", "proceedingsTitle", "bookTitle", "university", "publisher", "websiteTitle", "repository")
_library_cache: dict = {}
_cache_lock = threading.Lock()


def _has_table(db, name) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _copy_database(source: Path, folder: Path) -> Path:
    """Zotero holds its database locked while it runs, so this reads a copy.

    SQLite's locks sit at the 1 GB offset, past the data of any normal library, so the
    bytes can still be copied while Zotero is open. The copy goes to a temporary folder
    and is deleted afterwards; Zotero's own files are only read.
    """
    target = folder / ZOTERO_DB
    shutil.copyfile(source, target)
    for tail in ("-wal",):
        extra = source.with_name(source.name + tail)
        if extra.is_file():
            shutil.copyfile(extra, folder / (ZOTERO_DB + tail))
    return target


def person_name(first, last, mode=0) -> str:
    first, last = (first or "").strip(), (last or "").strip()
    if mode == 1 or not first:
        return last
    if not last:
        return first
    if re.search(r"[\u3400-\u9fff]", last + first):
        return last + first
    return f"{first} {last}"


def short_authors(creators) -> str:
    """Smith; Smith and Lee; Smith et al. Chinese names: 张三; 张三、李四; 张三等."""
    lasts = [creator["last"] or creator["name"] for creator in creators]
    if not lasts:
        return ""
    chinese = bool(re.search(r"[\u3400-\u9fff]", lasts[0]))
    if chinese:
        names = [creator["name"] for creator in creators]
        return names[0] if len(names) == 1 else "、".join(names) if len(names) == 2 else names[0] + "等"
    return lasts[0] if len(lasts) == 1 else f"{lasts[0]} and {lasts[1]}" if len(lasts) == 2 else f"{lasts[0]} et al."


def _read_library(db) -> dict:
    fields_table = "fieldsCombined" if _has_table(db, "fieldsCombined") else "fields"
    names = {row[0]: row[1] for row in db.execute(f"SELECT fieldID, fieldName FROM {fields_table}")}
    values = {}
    for item_id, field_id, value in db.execute(
            "SELECT d.itemID, d.fieldID, v.value FROM itemData d JOIN itemDataValues v ON v.valueID=d.valueID"):
        values.setdefault(item_id, {})[names.get(field_id, "")] = value
    creator_types = {row[0]: row[1] for row in db.execute("SELECT creatorTypeID, creatorType FROM creatorTypes")} if _has_table(db, "creatorTypes") else {}
    people = {}
    for item_id, first, last, mode, type_id in db.execute(
            "SELECT ic.itemID, c.firstName, c.lastName, c.fieldMode, ic.creatorTypeID FROM itemCreators ic"
            " JOIN creators c ON c.creatorID=ic.creatorID ORDER BY ic.itemID, ic.orderIndex"):
        people.setdefault(item_id, []).append({"name": person_name(first, last, mode or 0), "last": (last or "").strip(),
                                               "role": creator_types.get(type_id, "author")})
    types = {row[0]: row[1] for row in db.execute("SELECT itemTypeID, typeName FROM itemTypes")} if _has_table(db, "itemTypes") else {}
    keys, kinds = {}, {}
    for item_id, key, type_id in db.execute("SELECT itemID, key, itemTypeID FROM items"):
        keys[item_id], kinds[item_id] = key, types.get(type_id, "")
    skipped = set()
    for table in ("itemAttachments", "itemNotes", "itemAnnotations", "deletedItems", "feedItems"):
        if _has_table(db, table):
            skipped |= {row[0] for row in db.execute(f"SELECT itemID FROM {table}")}
    deleted = {row[0] for row in db.execute("SELECT itemID FROM deletedItems")} if _has_table(db, "deletedItems") else set()

    def describe(item_id):
        data = values.get(item_id, {})
        creators = people.get(item_id, [])
        authors = [creator for creator in creators if creator["role"] == "author"] or creators
        year = re.search(r"\d{4}", data.get("date", "") or "")
        entry = {"title": data.get("title", "") or "", "creators": [creator["name"] for creator in authors],
                 "year": year.group(0) if year else "", "publication": next((data[name] for name in _PUBLICATION_FIELDS if data.get(name)), ""),
                 "type": kinds.get(item_id, ""), "item_key": keys.get(item_id, ""), "doi": data.get("DOI", "") or ""}
        tail = ", ".join(part for part in (short_authors(authors), entry["year"]) if part)
        entry["citation"] = f"{entry['title']} ({tail})" if tail else entry["title"]
        return entry

    attachments, linked = {}, {}
    for item_id, parent, mode, path in db.execute("SELECT itemID, parentItemID, linkMode, path FROM itemAttachments"):
        if item_id in deleted or not path:
            continue
        entry = describe(parent if parent else item_id)
        if parent in deleted:
            continue
        if str(path).startswith("storage:"):
            entry["file"] = str(path)[len("storage:"):]
            entry["attachment_key"] = keys.get(item_id, "")
            attachments[keys.get(item_id, "")] = entry
        elif mode == 2 and not str(path).startswith("attachments:"):
            entry["file"] = os.path.basename(str(path))
            linked[_key(path)] = entry
    count = sum(1 for item_id in keys if item_id not in skipped)
    return {"items": count, "attachments": attachments, "linked": linked}


def read_library(data_dir) -> dict | None:
    """{data_dir, items, attachments: {storage key: entry}, linked: {path key: entry}}, or None.

    Cached until zotero.sqlite changes. Each entry has title, creators, year, publication,
    type, item_key, doi, citation and file. Zotero is never written to.
    """
    data_dir = Path(data_dir)
    database = data_dir / ZOTERO_DB
    try:
        stat = database.stat()
    except OSError:
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    with _cache_lock:
        cached = _library_cache.get(_key(data_dir))
    if cached and cached[0] == stamp:
        return cached[1]
    folder = Path(tempfile.mkdtemp(prefix="roostfile-zotero-"))
    try:
        copy = _copy_database(database, folder)
        db = sqlite3.connect(f"file:{copy.as_posix()}?mode=ro", uri=True)
        try:
            library = _read_library(db)
        finally:
            db.close()
    except (OSError, sqlite3.Error):
        return None
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    library["data_dir"] = data_dir
    with _cache_lock:
        _library_cache[_key(data_dir)] = (stamp, library)
    return library


def storage_key_of(path):
    """(data folder, attachment key) when a path is storage/<KEY>/file inside a Zotero data folder, else None."""
    path = Path(os.fspath(path))
    parts = path.parts
    for index in range(len(parts) - 3, 0, -1):  # data/storage/KEY/file, the file perhaps in a subfolder.
        if parts[index].lower() == "storage":
            key = parts[index + 1]
            data_dir = Path(*parts[:index])
            if re.fullmatch(r"[A-Z0-9]{8}", key) and (data_dir / ZOTERO_DB).is_file():
                return data_dir, key
    return None


def lookup_path(path, libraries=None) -> dict | None:
    """Zotero's record for a file in its storage folder (or linked from elsewhere), or None."""
    spot = storage_key_of(path)
    if spot:
        library = read_library(spot[0])
        if library and spot[1] in library["attachments"]:
            return dict(library["attachments"][spot[1]], data_dir=str(spot[0]))
    for data_dir in libraries if libraries is not None else zotero_dirs(roots()):
        library = read_library(data_dir)
        if library and _key(path) in library["linked"]:
            return dict(library["linked"][_key(path)], data_dir=str(data_dir))
    return None


# ---------------------------------------------------------------- AI assistants

# Each client: key, name, whether it can start a local (stdio) MCP server, the setup format
# and where that setup goes. "command" means the client has no file or JSON import we are
# sure of, so the person fills in its MCP settings page with the command line.
CLIENTS = (
    # Desktop agents popular in China. Both add a local (stdio) server in a form with separate
    # command and argument fields, and both can also run roostfile.cmd directly (AI-SETUP.md).
    {"key": "workbuddy", "name": "WorkBuddy", "local": True, "format": "fields", "where": {}},
    {"key": "doubao", "name": "豆包 Doubao", "local": True, "format": "fields", "where": {}},
    {"key": "claude", "name": "Claude Desktop", "local": True, "format": "json",
     "where": {"nt": r"%APPDATA%\Claude\claude_desktop_config.json", "darwin": "~/Library/Application Support/Claude/claude_desktop_config.json"}},
    {"key": "cherry", "name": "Cherry Studio", "local": True, "format": "json", "where": {}},
    {"key": "chatbox", "name": "Chatbox", "local": True, "format": "command", "where": {}},
    {"key": "cursor", "name": "Cursor", "local": True, "format": "json", "where": {"any": "~/.cursor/mcp.json"}},
    {"key": "trae", "name": "Trae", "local": True, "format": "json", "where": {}},
    {"key": "cline", "name": "Cline", "local": True, "format": "json", "where": {"any": "cline_mcp_settings.json"}},
    {"key": "vscode", "name": "VS Code", "local": True, "format": "vscode", "where": {"any": ".vscode/mcp.json"}},
    {"key": "lmstudio", "name": "LM Studio", "local": True, "format": "json", "where": {"nt": r"%USERPROFILE%\.lmstudio\mcp.json", "darwin": "~/.lmstudio/mcp.json"}},
    {"key": "codex", "name": "Codex", "local": True, "format": "toml", "where": {"any": "~/.codex/config.toml"}},
)
# Chat apps without local MCP, as far as is known at the end of 2026: they run in the
# cloud or on a phone and cannot start a program on this computer. (Doubao's desktop app
# can, through its work mode, so it is a client above.)
NO_LOCAL_MCP = ("DeepSeek", "Kimi", "Yuanbao")
SERVER_NAME = "roostfile"


def client(key) -> dict:
    return next(item for item in CLIENTS if item["key"] == key)


def where(item, platform=None) -> str:
    platform = platform or ("nt" if os.name == "nt" else sys.platform)
    places = item["where"]
    return places.get(platform) or places.get("any") or places.get("nt" if platform.startswith("win") else "darwin", "") or ""


def server_from_setup(text) -> dict | None:
    """{"command", "args"} out of the JSON desktop_app.mcp_setup() makes, or None."""
    try:
        server = json.loads(text)["mcpServers"][SERVER_NAME]
    except (ValueError, KeyError, TypeError):
        return None
    if isinstance(server, dict) and isinstance(server.get("command"), str) and isinstance(server.get("args"), list):
        return {"command": server["command"], "args": [str(arg) for arg in server["args"]]}
    return None


def default_server(data_dir, base=None) -> dict:
    """The same command desktop_app.mcp_setup() builds, for when no window is there to ask."""
    base = Path(base) if base else Path(__file__).resolve().parent
    command = str(Path(sys.executable).with_name("python.exe")) if os.name == "nt" else sys.executable
    return {"command": command, "args": [str(base / "mcp_server.py"), "--data", str(data_dir)]}


def command_line(server, platform=None) -> str:
    parts = [server["command"], *server["args"]]
    windows = (platform or ("nt" if os.name == "nt" else sys.platform)) in ("nt", "win32")
    return subprocess.list2cmdline(parts) if windows else shlex.join(parts)


def config_text(key, server, platform=None) -> str:
    """What to paste into one client: JSON, VS Code's JSON, TOML for Codex, or a command line."""
    fmt = client(key)["format"]
    if fmt == "json":
        return json.dumps({"mcpServers": {SERVER_NAME: dict(server)}}, ensure_ascii=False, indent=2)
    if fmt == "vscode":
        return json.dumps({"servers": {SERVER_NAME: {"type": "stdio", **server}}}, ensure_ascii=False, indent=2)
    if fmt == "fields":
        # One line per field of the client's form: the program, then its arguments.
        return f"{server['command']}\n{command_line({'command': server['args'][0], 'args': server['args'][1:]}, platform)}"
    if fmt == "toml":
        # JSON strings are valid TOML basic strings, backslashes in Windows paths included.
        args = ", ".join(json.dumps(arg, ensure_ascii=False) for arg in server["args"])
        return f"[mcp_servers.{SERVER_NAME}]\ncommand = {json.dumps(server['command'], ensure_ascii=False)}\nargs = [{args}]\n"
    return command_line(server, platform)


# ---------------------------------------------------------------- the demo

_DEMO_PDF = """%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 420 300]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj
4 0 obj<</Length {length}>>stream
{stream}
endstream endobj
5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj
trailer<</Root 1 0 R>>
%%EOF
"""


def _tiny_pdf(path: Path, lines):
    stream = "BT /F1 14 Tf 30 250 Td " + " ".join(f"({line}) Tj 0 -22 Td" for line in lines) + " ET"
    path.write_text(_DEMO_PDF.format(length=len(stream), stream=stream), encoding="latin-1")


ZOTERO_SCHEMA = """
CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INT, libraryID INT DEFAULT 1, key TEXT NOT NULL);
CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INT, linkMode INT, contentType TEXT, path TEXT);
CREATE TABLE itemNotes (itemID INTEGER PRIMARY KEY, parentItemID INT, note TEXT);
CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT);
CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value);
CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INT);
CREATE TABLE itemCreators (itemID INT, creatorID INT, creatorTypeID INT, orderIndex INT);
"""


def write_zotero_library(data_dir, papers) -> Path:
    """A small zotero.sqlite with Zotero's own table layout, for the demo and tests.

    papers: [{"key", "title", "creators": [(first, last)], "date", "publication", "file", "attachment_key"}];
    a paper without a file has no attachment. Writes storage/<attachment_key>/<file> as a tiny PDF.
    """
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    database = data_dir / ZOTERO_DB
    if database.exists():
        database.unlink()
    db = sqlite3.connect(database)
    try:
        db.executescript(ZOTERO_SCHEMA)
        db.executemany("INSERT INTO itemTypes VALUES(?,?)", [(1, "journalArticle"), (2, "attachment"), (3, "note")])
        fields = {"title": 1, "date": 2, "publicationTitle": 3, "DOI": 4}
        db.executemany("INSERT INTO fields VALUES(?,?)", [(number, name) for name, number in fields.items()])
        next_id = 1
        for paper in papers:
            item_id = next_id
            next_id += 1
            db.execute("INSERT INTO items(itemID,itemTypeID,key) VALUES(?,?,?)", (item_id, 1, paper["key"]))
            for name, value in (("title", paper.get("title")), ("date", paper.get("date")), ("publicationTitle", paper.get("publication"))):
                if value:
                    value_id = db.execute("INSERT INTO itemDataValues(value) VALUES(?)", (value,)).lastrowid
                    db.execute("INSERT INTO itemData VALUES(?,?,?)", (item_id, fields[name], value_id))
            for order, (first, last) in enumerate(paper.get("creators", ())):
                creator = db.execute("INSERT INTO creators(firstName,lastName,fieldMode) VALUES(?,?,0)", (first, last)).lastrowid
                db.execute("INSERT INTO itemCreators VALUES(?,?,1,?)", (item_id, creator, order))
            if paper.get("file"):
                attachment = next_id
                next_id += 1
                db.execute("INSERT INTO items(itemID,itemTypeID,key) VALUES(?,?,?)", (attachment, 2, paper["attachment_key"]))
                db.execute("INSERT INTO itemAttachments VALUES(?,?,?,?,?)", (attachment, item_id, 0, "application/pdf", "storage:" + paper["file"]))
                folder = data_dir / "storage" / paper["attachment_key"]
                folder.mkdir(parents=True, exist_ok=True)
                _tiny_pdf(folder / paper["file"], [paper.get("title_ascii") or "Paper", paper.get("date", "")])
        db.commit()
    finally:
        db.close()
    return database


DEMO_PAPERS = (
    {"key": "P8QK2M1A", "title": "Attention Is All You Need", "creators": [("Ashish", "Vaswani"), ("Noam", "Shazeer"), ("Niki", "Parmar")],
     "date": "2017-06-12", "publication": "Advances in Neural Information Processing Systems", "file": "Vaswani - 2017 - Attention Is All You Need.pdf",
     "attachment_key": "ZK3D7WQ2", "title_ascii": "Attention Is All You Need"},
    {"key": "R2TB9X4C", "title": "低信噪比条件下的信号检测方法综述", "creators": [("明", "李"), ("华", "王")],
     "date": "2023-03-01", "publication": "电子学报", "file": "李明 - 2023 - 低信噪比信号检测综述.pdf", "attachment_key": "M4VN8E6H",
     "title_ascii": "Signal detection at low SNR: a review"},
    {"key": "H7LC3P5D", "title": "Deep Residual Learning for Image Recognition", "creators": [("Kaiming", "He"), ("Xiangyu", "Zhang")],
     "date": "2016", "publication": "CVPR", "file": "He - 2016 - Deep Residual Learning.pdf", "attachment_key": "Q9JS2R7T",
     "title_ascii": "Deep Residual Learning for Image Recognition"},
    {"key": "W5YF6K8E", "title": "Adam: A Method for Stochastic Optimization", "creators": [("Diederik P.", "Kingma"), ("Jimmy", "Ba")],
     "date": "2014-12-22", "publication": "arXiv"},
)


def build_demo_apps(folder) -> Roots:
    """A made-up student's other apps beside the study demo: a Baidu download folder, OneDrive, Zotero.

    Written once into the demo's own folder; nothing on the real computer is looked at.
    """
    home = Path(folder)
    if not (home / "Zotero" / ZOTERO_DB).is_file():
        downloads = home / "BaiduNetdiskDownload" / "2027考研英语"
        downloads.mkdir(parents=True, exist_ok=True)
        _tiny_pdf(downloads / "2027考研英语一真题解析.pdf", ["2027 kaoyan English I: past papers"])
        _tiny_pdf(home / "BaiduNetdiskDownload" / "六级听力原文合集.pdf", ["CET-6 listening scripts"])
        onedrive = home / "OneDrive" / "课程作业"
        onedrive.mkdir(parents=True, exist_ok=True)
        (onedrive / "信号与系统-第三次作业.txt").write_text("信号与系统 第三次作业：卷积与冲激响应（演示）", encoding="utf-8")
        write_zotero_library(home / "Zotero", DEMO_PAPERS)
    return roots(home=home, appdata=home / "AppData" / "Roaming", localappdata=home / "AppData" / "Local", env={}, drives=[], platform="win32")
