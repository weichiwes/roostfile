"""New files that just arrived, and the truth about versions.

An assistant only looks when asked, or rescans everything on a timer. Roostfile
watches the folders, so when a file lands (WeChat, QQ, Downloads) it can say at
once what the file means for the person:

- it is a new version of a document they have: which one it replaces and what changed;
- it is a byte-for-byte copy of a file they already have, and where that one is;
- it holds dates from today on (a deadline in a notice);
- where it came from.

Only a new version or a future date makes a file *notable*; assistants and 小栖
speak about notable files only, because announcing every file is harassment.

Version truth for search and ask results (version_facts): whether a file is the
latest of its document, how many older versions exist, and whether these exact
bytes went through WeChat or QQ (a copy sits in the chat app's file folder), which
answers "which version of the quote did I send". based_on finds the version a
returned revision (论文-导师改2) was edited from.

When a file "arrived": its indexed_at (first seen, or seen changed). Files found
by the first scan of a newly added folder were not delivered then, so for them
(indexed within FIRST_SCAN_GRACE of the folder being added) the saved time counts.

What 小栖 already said is kept in the archive database, table arrivals_seen
(file_id, indexed_at, state 'announced' or 'quiet', line, at), created on first use.
An announced file is never announced again; a quiet one is looked at again only if
it is rescanned with new contents.

No Qt here, never imports mcp_server, and never touches the person's files (it
reads files of equal size to compare their bytes when the archive has no hash yet).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import time

import chat_inbox
import study_report
import study_timeline
import study_versions
import words_arrivals
from core import VERSIONED_EXTS

FIRST_SCAN_GRACE = 3600  # Seconds after a folder is added during which its files count by their saved time.
TEXT_LIMIT = study_timeline.TEXT_LIMIT
DIFF_LIMIT = 60_000  # Characters of each version that go into a diff.
MAX_DATES = 3
MAX_SENTENCE = 120
MAX_LINES = 3
MAX_CHANGE_LINES = 3
ANNOUNCE_DAYS = 2
ANNOUNCE_BATCH = 40  # Files looked at per announcements() call; the rest wait for the next call.
REPEAT_LINE_FROM = 3  # Mention an identical copy only from the third time it arrives.
HASH_LIMIT = 8 * 1024 * 1024  # Matches the archive's own full SHA-256; bigger files compare only by stored hash.
MAX_CANDIDATES = 200
SHORT_SENTENCE = 28
NOTE_FOLDERS = study_timeline.NOTE_FOLDERS

_DOWNLOADS = {"downloads", "download", "下载"}
_DESKTOP = {"desktop", "桌面"}
_CHAT_LIKE = ("%wechat files%", "%xwechat_files%", "%tencent files%", "%com.tencent.xinwechat%", "%wxwork files%")


# ---------------------------------------------------------------- words

def say(text, lang="en", **values):
    """English source text, in Chinese when lang is "zh". Values are put in as given."""
    wording = words_arrivals.WORDS.get(text, text) if lang == "zh" else text
    return wording.format(**values) if values else wording


def _render(parts, lang):
    return ("，" if lang == "zh" else "; ").join(say(text, lang, **values) for text, values in parts)


def _iso(stamp, date_only=False):
    try:
        moment = dt.datetime.fromtimestamp(float(stamp))
    except (TypeError, ValueError, OSError, OverflowError):
        return None
    return moment.date().isoformat() if date_only else moment.isoformat(timespec="seconds")


def _number(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None


# ---------------------------------------------------------------- where a file is

def came_from(path):
    """"WeChat", "QQ", "Downloads" or "Desktop" when the path says so, else None."""
    app = chat_inbox.chat_app_of(path)
    if app:
        return app
    lowered = str(path or "").replace("\\", "/").casefold()
    if "/wxwork files/" in lowered:
        return "WeChat"  # WeCom keeps its files the same way.
    parts = [part for part in lowered.split("/") if part][:-1]
    if any(part in _DOWNLOADS for part in parts):
        return "Downloads"
    if any(part in _DESKTOP for part in parts):
        return "Desktop"
    return None


def _chat_app(path):
    app = chat_inbox.chat_app_of(path)
    if app:
        return app
    return "WeChat" if "/wxwork files/" in str(path or "").replace("\\", "/").casefold() else ""


def where(row):
    """A short label for a file's place: WeChat / QQ / Downloads / Desktop, or its top folder."""
    origin = came_from(row.get("path"))
    if origin:
        return origin
    parts = [part for part in re.split(r"[\\/]", str(row.get("relative_path") or "")) if part]
    if len(parts) > 1:
        return parts[0]
    return os.path.basename(str(row.get("source_path") or "").rstrip("\\/")) or "."


def _ai_note(row):
    return any(part in NOTE_FOLDERS for part in re.split(r"[\\/]", str(row.get("path") or "")))


# ---------------------------------------------------------------- rows

_COLUMNS = ("f.id,f.source_id,f.path,f.relative_path,f.name,f.ext,f.kind,f.size,f.mtime,f.mtime_ns,f.tags,f.missing,"
            "f.content_hash,f.version_key,f.indexed_at,f.extraction_status,s.path AS source_path,s.added_at AS source_added")
_ARRIVED = f"(CASE WHEN f.indexed_at - s.added_at < {FIRST_SCAN_GRACE} THEN f.mtime ELSE f.indexed_at END)"


def _row(record):
    row = dict(record)
    try:
        row["tags"] = json.loads(row.get("tags") or "[]")
    except (TypeError, ValueError):
        row["tags"] = []
    row["missing"] = bool(row.get("missing"))
    return row


def _select(db, where_sql, params=()):
    return [_row(record) for record in db.execute(
        f"SELECT {_COLUMNS},{_ARRIVED} AS arrived FROM files f JOIN sources s ON s.id=f.source_id WHERE {where_sql}", params)]


# ---------------------------------------------------------------- same bytes

_hashes = {}
_hash_lock = threading.Lock()


def identity(row):
    """What the file's bytes are: the archive's content_hash, else a SHA-256 read now (files up to 8 MB). "" is unknown."""
    stored = str(row.get("content_hash") or "")
    if stored:
        return stored
    size = int(row.get("size") or 0)
    if size <= 0 or size > HASH_LIMIT or not row.get("path"):
        return ""
    key = (str(row["path"]), size, row.get("mtime_ns") or row.get("mtime"))
    with _hash_lock:
        found = _hashes.get(key)
    if found is None:
        try:
            found = study_versions.file_sha256(row["path"])
        except OSError:
            found = ""
        with _hash_lock:
            if len(_hashes) > 20_000:
                _hashes.clear()
            _hashes[key] = found
    return found


# ---------------------------------------------------------------- families

_index_cache = (None, {})


def _family_index(found):
    """{file id: members} for a families() result, members as small dicts. Cached for the same result."""
    global _index_cache
    cached = _index_cache
    if cached[0] is found:
        return cached[1]
    index = {}
    for family in found:
        members = [{"id": version.id, "name": version.name, "path": version.path, "mtime": version.mtime,
                    "old": bool(version.old), "root": version.copy_of if version.copy_of is not None else version.id}
                   for version in family.versions]
        for member in members:
            index[member["id"]] = members
    _index_cache = (found, index)
    return index


def _cached_families(core):
    """study_versions.families(core) when its cache is current, else None (it can take seconds to rebuild)."""
    return study_versions.families_if_cached(core)


_keys_cache = {}
_keys_lock = threading.Lock()


def _keys(file_id, name):
    """(strong, loose, numbers blanked, family_core) name keys, cached by id and name."""
    key = (file_id, name)
    with _keys_lock:
        found = _keys_cache.get(key)
    if found is None:
        strong = study_versions.name_key(study_versions.strong_base(name))
        found = (strong, study_versions.name_key(study_versions.loose_base(name)),
                 study_versions.number_skeleton(strong) if strong else "", study_report.family_core(name))
        with _keys_lock:
            if len(_keys_cache) > 50_000:
                _keys_cache.clear()
            _keys_cache[key] = found
    return found


_tags = {}


def _tag(name):
    found = _tags.get(name)
    if found is None:
        found = _tags[name] = study_versions.tag_of(name)
    return found


def _shingles(text):
    return study_versions.shingles(study_versions.clean_text(text or ""))


def similarity(old_text, new_text):
    """Jaccard similarity of two texts on 3-character shingles, letters and digits only."""
    return study_versions.jaccard(_shingles(old_text), _shingles(new_text))


def _folder(row):
    return (row.get("source_id"), os.path.dirname(str(row.get("relative_path") or "").replace("\\", "/")))


class _Context:
    """What one call looks up, looked up once: families, texts, who may be named."""

    def __init__(self, core, server=None, full=True):
        self.core, self.server, self.full = core, server, full
        self._index = None
        self._texts = {}
        self._sources = {}
        self._pool = None
        self._overrides = None

    def index(self):
        """{file id: members}, or None when families are not at hand (announcements: then by name)."""
        if self._index is None:
            found = study_versions.families(self.core) if self.full else _cached_families(self.core)
            self._index = _family_index(found) if found is not None else False
        return self._index or None

    def texts(self, ids):
        wanted = [int(file_id) for file_id in ids if int(file_id) not in self._texts]
        if wanted:
            found = self.core.bodies(wanted)
            for file_id in wanted:
                self._texts[file_id] = found.get(file_id) or ""
        return {int(file_id): self._texts[int(file_id)] for file_id in ids}

    def text(self, file_id):
        return self.texts([file_id])[int(file_id)]

    def nameable(self, ids):
        """The ids among these that may be named (not in a folder kept from connected tools)."""
        ids = {int(file_id) for file_id in ids}
        if self.server is None or not ids:
            return ids
        wanted = sorted(ids - set(self._sources))
        if wanted:
            with self.core._connect() as db:
                for start in range(0, len(wanted), 400):
                    chunk = wanted[start:start + 400]
                    for record in db.execute(f"SELECT id,source_id FROM files WHERE id IN ({','.join('?' * len(chunk))})", chunk):
                        self._sources[record["id"]] = record["source_id"]
        rows = [{"id": file_id, "source_id": self._sources.get(file_id)} for file_id in ids if file_id in self._sources]
        return {row["id"] for row in self.server.visible(self.core, rows)}

    def overrides(self):
        if self._overrides is None:
            self._overrides = study_versions.overrides(self.core)
        return self._overrides

    def pool(self):
        if self._pool is None:
            marks = ",".join("?" * len(VERSIONED_EXTS))
            with self.core._connect() as db:
                self._pool = [dict(record) for record in db.execute(
                    f"SELECT id,source_id,name,path,relative_path,size,mtime,mtime_ns,content_hash,version_key FROM files "
                    f"WHERE missing=0 AND lower(ext) IN ({marks})", sorted(VERSIONED_EXTS))]
        return self._pool


def _quick_members(ctx, row):
    """The family of one file from names and text, the same bars study_versions uses, without building every family."""
    if str(row.get("ext") or "").lower() not in VERSIONED_EXTS:
        return []
    chosen = ctx.overrides()
    if row["id"] in chosen:
        return []  # The person said where this file belongs; only the full families know that.
    mine = _keys(row["id"], row["name"])
    candidates = []
    for other in ctx.pool():
        if other["id"] == row["id"] or other["id"] in chosen:
            continue
        theirs = _keys(other["id"], other["name"])
        if any(mine[position] and mine[position] == theirs[position] for position in range(4)) or (
                row.get("version_key") and row["version_key"] == other["version_key"]):
            candidates.append((other, theirs))
            if len(candidates) >= MAX_CANDIDATES:
                break
    if not candidates:
        return []
    texts = ctx.texts([row["id"], *(other["id"] for other, _ in candidates)])
    clean = {file_id: study_versions.clean_text(text) for file_id, text in texts.items()}
    sets = {file_id: study_versions.shingles(text) for file_id, text in clean.items()}
    my_identity = identity(row)
    members = [row]
    for other, theirs in candidates:
        kind = study_versions.relation(mine[:3], theirs[:3])
        if kind == "text":
            kind = "same_name"  # Same version_key or family_core: the archive's own name families.
        both = len(clean[row["id"]]) >= study_versions.MIN_TEXT and len(clean[other["id"]]) >= study_versions.MIN_TEXT
        need = study_versions.bar(kind, _folder(row) == _folder(other), both)
        same = need is not None and (need <= 0 or study_versions.jaccard(sets[row["id"]], sets[other["id"]]) >= need)
        if not same and my_identity and other["size"] == row["size"] and identity(other) == my_identity:
            same = True
        if same:
            members.append(other)
    if len(members) < 2:
        return []
    roots = {}
    for member in sorted(members, key=lambda item: (item["mtime"], item["id"])):
        bytes_are = identity(member)
        roots.setdefault(bytes_are or f"#{member['id']}", member["id"])
    editions = {member["id"]: study_versions.edition_of(member["name"], texts.get(member["id"], "")) for member in members}
    newest = {}
    for kind in ("year", "ord"):
        numbers = {edition[1] for edition in editions.values() if edition and edition[0] == kind}
        if len(numbers) >= 2:
            newest = {kind: max(numbers)}
            break
    found = []
    for member in members:
        edition = editions[member["id"]]
        old = bool(edition and edition[0] in newest and edition[1] < newest[edition[0]])
        found.append({"id": member["id"], "name": member["name"], "path": member["path"], "mtime": member["mtime"],
                      "old": old, "root": roots[identity(member) or f"#{member['id']}"]})
    return found


def _members(ctx, row):
    index = ctx.index()
    if index is not None:
        return list(index.get(row["id"]) or [])
    return _quick_members(ctx, row)


def _rank(member):
    return (not member["old"], member["mtime"], member["id"])


def _brief(member, modified=True):
    entry = {"id": member["id"], "name": member["name"]}
    if modified:
        entry["modified"] = _iso(member["mtime"])
    return entry


def _by_root(members, nameable):
    """{root: the member that stands for it}: the original when it may be named, else a nameable copy."""
    chosen = {}
    for member in sorted(members, key=lambda item: (item["mtime"], item["id"])):
        if member["id"] not in nameable:
            continue
        best = chosen.get(member["root"])
        if best is None or (member["id"] == member["root"] and best["id"] != best["root"]):
            chosen[member["root"]] = member
    return chosen


def _root_rank(members):
    """Rank of each root by its original (the earliest copy): a later copy never makes old bytes new."""
    originals = {}
    for member in sorted(members, key=lambda item: (item["mtime"], item["id"])):
        originals.setdefault(member["root"], member)
    return {root: _rank(member) for root, member in originals.items()}


# ---------------------------------------------------------------- what changed

_UNITS = r"(?:单元|部分|章|节|套|讲|课|篇|卷|题|周|次|项|条)"  # Words, not single characters: 部分 and 单元 stay whole.
_LABEL = re.compile(r"第\s*[0-9一二三四五六七八九十百两]+\s*" + _UNITS +
                    r"|\b(?:chapter|section|part|unit|lesson|week|set|item)\s+\d+", re.IGNORECASE)
_CN_DIGITS = "零一二三四五六七八九"


def _cn(text):
    if text.isdigit():
        return text
    text = text.replace("两", "二")
    total, current = 0, 0
    for char in text:
        if char in _CN_DIGITS:
            current = _CN_DIGITS.index(char)
        elif char == "十":
            total += (current or 1) * 10
            current = 0
        elif char == "百":
            total += (current or 1) * 100
            current = 0
    return str(total + current)


def _label_key(label):
    flat = re.sub(r"\s+", " ", label).strip().casefold()
    flat = re.sub(r"(?<=第)\s*", "", flat)
    flat = re.sub(r"\s*(?=" + _UNITS + r"$)", "", flat)
    return re.sub(r"[一二三四五六七八九十百两]+", lambda found: _cn(found.group()), flat)


def _labels(paragraph_list):
    found = {}
    for paragraph in paragraph_list:
        for match in _LABEL.finditer(paragraph):
            found.setdefault(_label_key(match.group()), match.group().strip())
    return found


def _clip(text, size=24):
    text = " ".join(str(text).split())
    return text if len(text) <= size else text[:size - 1] + "…"


def _around(segments, size=24):
    """The first changed stretch of an edited paragraph, with a little of what stands around it."""
    text, start, end, position = "", None, None, 0
    for piece, changed in segments:
        if changed and start is None:
            start, end = position, position + len(piece)
        text += piece
        position += len(piece)
    if start is None:
        return _clip(text, size)
    left = max(0, start - 8)
    return _clip(text[left:max(end, left) + 8], size)


def _marked(segments, sign):
    if sign == "-":
        return "".join(f"[-{text}-]" if changed else text for text, changed in segments)
    return "".join(f"{{+{text}+}}" if changed else text for text, changed in segments)


def changes(old_text, new_text):
    """A compact summary of what changed from one version to the next.

    {chars, paragraphs_added, paragraphs_removed, lines (≤3), summary} plus "_parts", the
    summary as (English text, values) pairs for say().
    """
    old_text, new_text = str(old_text or "")[:DIFF_LIMIT], str(new_text or "")[:DIFF_LIMIT]
    if not old_text.strip() or not new_text.strip():
        parts = [("no readable text to compare", {})]
        return {"chars": None, "paragraphs_added": None, "paragraphs_removed": None, "lines": [],
                "summary": _render(parts, "en"), "_parts": parts}
    found = study_versions.diff(old_text, new_text)
    entries, summary = found["entries"], found["summary"]
    lines, edited, pending = [], [], None
    added_text, removed_text = [], []
    for entry in entries:
        if entry["kind"] == "removed":
            removed_text.append(entry["text"])
        elif entry["kind"] == "added":
            added_text.append(entry["text"])
        if entry["kind"] == "removed" and entry.get("segments"):
            pending = entry
            continue
        if entry["kind"] == "added" and entry.get("segments") and pending is not None:
            edited.append(entry)
            lines.append("~ " + _clip(_marked(pending["segments"], "-"), 60) + " → " + _clip(_marked(entry["segments"], "+"), 60))
            pending = None
            continue
        pending = None
        if entry["kind"] == "added":
            lines.append("+ " + _clip(entry["text"], 80))
        elif entry["kind"] == "removed":
            lines.append("- " + _clip(entry["text"], 80))
    old_labels = _labels(study_versions.paragraphs(old_text))
    new_labels = _labels(study_versions.paragraphs(new_text))
    parts = []
    gone = [label for key, label in _labels(removed_text).items() if key not in new_labels]
    came = [label for key, label in _labels(added_text).items() if key not in old_labels]
    parts += [("removed {what}", {"what": label}) for label in gone[:2]]
    parts += [("adds {what}", {"what": label}) for label in came[:2]]
    added, removed, chars = summary["added"], summary["removed"], summary["chars"]
    if not parts:
        if chars == 0:
            parts = [("the text is the same", {})]
        elif len(edited) == 1 and added == 1 and removed == 1:
            parts = [('changed "{what}"', {"what": _around(edited[0]["segments"])})]
        elif removed == 0:
            parts = [('adds "{what}"', {"what": _clip(added_text[0])})] if added == 1 else [("adds {count} paragraphs", {"count": added})]
        elif added == 0:
            parts = [('removes "{what}"', {"what": _clip(removed_text[0])})] if removed == 1 else [("removes {count} paragraphs", {"count": removed})]
        else:
            parts = [("{chars} characters changed in {count} paragraphs", {"chars": chars, "count": max(added, removed)})]
    return {"chars": chars, "paragraphs_added": added, "paragraphs_removed": removed, "lines": lines[:MAX_CHANGE_LINES],
            "summary": _render(parts, "en"), "_parts": parts}


def _public(value):
    """A note without the keys that are only for 小栖's lines."""
    if isinstance(value, dict):
        return {key: _public(item) for key, item in value.items() if not str(key).startswith("_")}
    if isinstance(value, list):
        return [_public(item) for item in value]
    return value


# ---------------------------------------------------------------- notes on one file

def _version_note(ctx, row, members):
    me = next((member for member in members if member["id"] == row["id"]), None)
    if me is None:
        return None
    tag = _tag(row["name"])
    group = [member for member in members if _tag(member["name"]) == tag]
    nameable = ctx.nameable([member["id"] for member in group]) | {row["id"]}
    ranks = _root_rank(group)
    standing = _by_root([member for member in group if member["root"] != me["root"]], nameable)
    if not standing:
        return None  # Only identical copies: same_as says that.
    mine = _rank(me)
    older = [member for root, member in standing.items() if ranks[root] < mine]
    newer = [member for root, member in standing.items() if ranks[root] > mine]
    if older:
        previous = max(older, key=lambda member: ranks[member["root"]])
        texts = ctx.texts([previous["id"], row["id"]])
        note = {"kind": "new_version", "replaces": _brief(previous), "changes": changes(texts[previous["id"]], texts[row["id"]])}
        if newer:
            note["newest"] = _brief(max(newer, key=lambda member: ranks[member["root"]]))
        return note
    if newer:
        return {"kind": "older_version", "newest": _brief(max(newer, key=lambda member: ranks[member["root"]]))}
    return None


def _copies(ctx, row):
    mine = identity(row)
    if not mine or int(row.get("size") or 0) <= 0:
        return []
    with ctx.core._connect() as db:
        others = _select(db, "f.missing=0 AND f.size=? AND f.id<>? ORDER BY f.mtime,f.id", (int(row["size"]), row["id"]))
    same = [other for other in others if identity(other) == mine]
    nameable = ctx.nameable([other["id"] for other in same])
    return [other for other in same if other["id"] in nameable]


def _month_day(day, lang):
    return say("{month}/{day}", lang, month=day.month, day=day.day)


def dates_in(text, ref=None, limit=MAX_DATES):
    """Dates from today on in a text, at most limit: [{date, end, time, what, deadline, sentence}]."""
    if not text or not re.search(r"\d", text):
        return []
    today = study_timeline.today().isoformat()
    found, seen = [], set()
    for item in study_timeline.extract_dates(text[:TEXT_LIMIT], ref or study_timeline.today()):
        if (item["end"] or item["start"]) < today:
            continue
        sentence = " ".join(str(item.get("sentence") or "").split())[:MAX_SENTENCE]
        if (item["start"], sentence) in seen:
            continue
        seen.add((item["start"], sentence))
        found.append({"date": item["start"], "end": item["end"] if item["end"] != item["start"] else None,
                      "time": item.get("time") or None, "what": item.get("label") or "", "deadline": bool(item.get("deadline")),
                      "sentence": sentence})
    found.sort(key=lambda entry: entry["date"])
    return found[:limit]


def _notes(ctx, row):
    notes = []
    members = _members(ctx, row)
    version = _version_note(ctx, row, members) if members else None
    if version:
        notes.append(version)
    copies = _copies(ctx, row)
    if copies:
        notes.append({"kind": "same_as", "copies": [{"id": other["id"], "name": other["name"], "where": where(other)} for other in copies]})
    try:
        ref = dt.date.fromtimestamp(float(row.get("arrived") or row["mtime"]))
    except (TypeError, ValueError, OSError, OverflowError):
        ref = None
    found = dates_in(ctx.text(row["id"]), ref)
    if found:
        notes.append({"kind": "dates", "dates": found})
    origin = came_from(row["path"])
    if origin:
        notes.append({"kind": "came_from", "where": origin})
    return notes


def is_notable(notes):
    return any(note["kind"] in ("new_version", "dates") for note in notes)


# ---------------------------------------------------------------- tool: new_files

def new_files(server, days=3, limit=30):
    core = server.archive()
    days = max(1, min(_number(days, "days"), 60))
    limit = max(1, min(_number(limit, "limit"), 100))
    since = time.time() - days * 86400
    with core._connect() as db:
        rows = _select(db, f"f.missing=0 AND {_ARRIVED} >= ? ORDER BY arrived DESC, f.id DESC LIMIT ?", (since, limit * 3 + 50))
    rows = [row for row in server.visible(core, rows) if not _ai_note(row)][:limit]
    ctx = _Context(core, server, full=True)
    files = []
    for row in rows:
        notes = _notes(ctx, row)
        files.append({**server.summary(row), "arrived": _iso(row["arrived"]), "notes": _public(notes), "notable": is_notable(notes)})
    return {"days": days, "files": files, "notable": sum(entry["notable"] for entry in files)}


# ---------------------------------------------------------------- GUI hook: what 小栖 says

_ready = set()
_ready_lock = threading.Lock()


def _ensure_table(core):
    key = str(core.db_path)
    with _ready_lock:
        if key in _ready:
            return
    with core._write_lock, core._connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS arrivals_seen (
                file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
                indexed_at REAL NOT NULL,
                state TEXT NOT NULL,
                line TEXT NOT NULL DEFAULT '',
                at REAL NOT NULL
            )""")
    with _ready_lock:
        _ready.add(key)


def _stem(name):
    return os.path.splitext(str(name))[0]


def _line(row, notes, lang):
    """(priority, text) for 小栖, or None. Priority 0 is notable; 1 is a repeat copy, said only when room is left."""
    kinds = {note["kind"]: note for note in notes}
    source = came_from(row["path"])
    if "new_version" in kinds:
        summary = _render(kinds["new_version"]["changes"]["_parts"], lang)
        name = study_versions.strong_base(row["name"])
        if source:
            return 0, say('New version of "{name}" from {source}: {summary}', lang, name=name, source=say(source, lang), summary=summary)
        return 0, say('New version of "{name}": {summary}', lang, name=name, summary=summary)
    if "dates" in kinds:
        first = kinds["dates"]["dates"][0]
        if first["sentence"] and len(first["sentence"]) <= SHORT_SENTENCE:
            when = first["sentence"]  # The document's own words say it best.
        else:
            day = _month_day(dt.date.fromisoformat(first["date"]), lang)
            when = say("by {date}: {what}" if first["deadline"] else "{date}: {what}", lang, date=day,
                       what=_clip(first["what"] or first["sentence"], 20))
        return 0, say('"{name}" has a date: {when}', lang, name=_stem(row["name"]), when=when)
    if "same_as" in kinds:
        count = len(kinds["same_as"]["copies"]) + 1
        if count >= REPEAT_LINE_FROM:
            if source in ("WeChat", "QQ"):
                return 1, say('"{name}" came in through {source} again ({count} copies now), identical to one you already have',
                              lang, name=_stem(row["name"]), source=say(source, lang), count=count)
            return 1, say('"{name}" arrived again ({count} copies now), identical to one you already have',
                          lang, name=_stem(row["name"]), count=count)
    return None


def _resolve(server_or_core, data_dir):
    if server_or_core is None:
        from core import ArchiveCore
        return ArchiveCore(data_dir), None
    if hasattr(server_or_core, "archive") and hasattr(server_or_core, "visible"):
        return server_or_core.archive(), server_or_core
    return server_or_core, None


def announcements(server_or_core, data_dir=None, lang="en", now=None):
    """At most 3 lines for 小栖 about files that just arrived, each file said once.

    Call after each background scan; cheap to call often. Returns
    [{"text", "file_id", "kind"}], kind "new_version", "dates" or "same_as". Files
    that are not worth a word are remembered as quiet so they are not looked at again.
    server_or_core is an ArchiveCore (the window: every folder) or a Server (folders
    kept from connected tools stay out); with None, the archive in data_dir is opened.
    """
    core, server = _resolve(server_or_core, data_dir)
    _ensure_table(core)
    now = time.time() if now is None else now
    since = now - ANNOUNCE_DAYS * 86400
    with core._connect() as db:
        # A folder's first scan is not news: everything in it was already there. Only files that came later are announced.
        rows = _select(db, f"f.missing=0 AND f.indexed_at - s.added_at >= {FIRST_SCAN_GRACE} AND {_ARRIVED} >= ? AND NOT EXISTS (SELECT 1 FROM arrivals_seen a WHERE a.file_id=f.id "
                           f"AND (a.state='announced' OR a.indexed_at=f.indexed_at)) ORDER BY arrived DESC, f.id DESC LIMIT ?",
                       (since, ANNOUNCE_BATCH))
    if server is not None:
        rows = server.visible(core, rows)
    if not rows:
        return []
    ctx = _Context(core, server, full=False)
    ctx.texts([row["id"] for row in rows])
    waiting, quiet = [], []
    for row in rows:
        if _ai_note(row):
            quiet.append(row)
            continue
        notes = _notes(ctx, row)
        line = _line(row, notes, lang)
        if line is None:
            quiet.append(row)
        else:
            kind = next(note["kind"] for note in notes if note["kind"] in ("new_version", "dates", "same_as"))
            waiting.append((line[0], row, line[1], kind))
    picked = sorted(waiting, key=lambda item: item[0])[:MAX_LINES]  # Stable: newest first within a priority.
    with core._write_lock, core._connect() as db:
        db.executemany("INSERT OR REPLACE INTO arrivals_seen(file_id,indexed_at,state,line,at) VALUES(?,?,?,?,?)",
                       [(row["id"], row["indexed_at"], "announced", text, now) for _, row, text, _ in picked]
                       + [(row["id"], row["indexed_at"], "quiet", "", now) for row in quiet])
    return [{"text": text, "file_id": row["id"], "kind": kind} for _, row, text, kind in picked]


# ---------------------------------------------------------------- version truth for search results

def _chat_copies(core, rows):
    """{row id: (app, latest chat copy mtime, how many)} for rows outside chat folders whose bytes sit in one."""
    rows = [row for row in rows if not _chat_app(row.get("path"))]
    if not rows:
        return {}
    ids = [int(row["id"]) for row in rows]
    with core._connect() as db:
        known = {record["id"]: dict(record) for record in db.execute(
            f"SELECT id,path,size,mtime,mtime_ns,content_hash FROM files WHERE id IN ({','.join('?' * len(ids))})", ids)}
        sizes = sorted({record["size"] for record in known.values() if record["size"] > 0})
        if not sizes:
            return {}
        like = " OR ".join("lower(path) LIKE ?" for _ in _CHAT_LIKE)
        chat = [dict(record) for record in db.execute(
            f"SELECT id,path,size,mtime,mtime_ns,content_hash FROM files WHERE missing=0 AND size IN ({','.join('?' * len(sizes))}) AND ({like})",
            (*sizes, *_CHAT_LIKE))]
    chat = [record for record in chat if _chat_app(record["path"])]
    found = {}
    for file_id, record in known.items():
        same_size = [other for other in chat if other["size"] == record["size"] and other["id"] != file_id]
        mine = identity(record) if same_size else ""
        copies = [other for other in same_size if mine and identity(other) == mine]
        if copies:
            latest = max(copies, key=lambda other: other["mtime"])
            found[file_id] = (_chat_app(latest["path"]), latest["mtime"], len(copies))
    return found


def _family_facts(row, members, nameable):
    me = next((member for member in members if member["id"] == row["id"]), None)
    if me is None:
        return {}
    group = [member for member in members if _tag(member["name"]) == _tag(row["name"])]
    ranks = _root_rank(group)
    standing = _by_root(group, nameable | {row["id"]})
    newest = max(ranks, key=ranks.get)
    facts = {"latest": me["root"] == newest, "older_versions": sum(1 for rank in ranks.values() if rank < ranks[me["root"]])}
    if not facts["latest"] and newest in standing:
        facts["newer"] = _brief(standing[newest], modified=False)
    if not _chat_app(me["path"]):
        through = [member for member in group if member["root"] == me["root"] and _chat_app(member["path"])]
        if through:
            latest = max(through, key=lambda member: member["mtime"])
            facts["shared_in_chat"] = {"via": _chat_app(latest["path"]), "at": _iso(latest["mtime"], date_only=True)}
            if len(through) > 1:
                facts["shared_in_chat"]["times"] = len(through)
    if facts["latest"] and len(ranks) > 1:
        sent = []
        for root in ranks:
            inside = [member for member in group if member["root"] == root and _chat_app(member["path"])]
            outside = [member for member in group if member["root"] == root and not _chat_app(member["path"]) and member["id"] in nameable | {row["id"]}]
            if inside and outside:
                latest = max(inside, key=lambda member: member["mtime"])
                own = next((member for member in outside if member["id"] == root), outside[0])
                sent.append((latest["mtime"], own, latest))
        if sent:
            at, own, latest = max(sent, key=lambda item: item[0])
            facts["sent_version"] = {"id": own["id"], "name": own["name"], "at": _iso(at, date_only=True),
                                     "via": _chat_app(latest["path"]), "is_latest": own["root"] == newest}
    return facts


def version_facts(core, rows, server=None):
    """{file id: facts} for up to 20 search or ask results, to merge into each result.

    facts: latest (bool), newer {id, name} when not, older_versions (n), shared_in_chat
    {via, at[, times]} when these exact bytes sit in a WeChat or QQ folder and the file
    itself does not, and on the newest member sent_version {id, name, at, via, is_latest}:
    the most recent version that went through chat. Rows with nothing to say are left
    out. Pass server so files in folders kept from connected tools are never named.
    families() is cached (search already builds it), so this is a few SQL queries.
    """
    rows = [dict(row) for row in list(rows)[:20]]
    if not rows:
        return {}
    ctx = _Context(core, server, full=True)
    index = ctx.index() or {}
    facts, loose = {}, []
    for row in rows:
        members = index.get(row["id"])
        if not members:
            loose.append(row)
            continue
        found = _family_facts(row, members, ctx.nameable([member["id"] for member in members]))
        if found:
            facts[row["id"]] = found
    for file_id, (app, at, count) in _chat_copies(core, loose).items():
        shared = {"via": app, "at": _iso(at, date_only=True)}
        if count > 1:
            shared["times"] = count
        facts.setdefault(file_id, {})["shared_in_chat"] = shared
    return facts


# ---------------------------------------------------------------- tool: based_on

def based_on(server, file_id):
    core = server.archive()
    file_id = _number(file_id, "file_id")
    found = server.visible_file(core, file_id)
    if found is None:
        raise LookupError(f"There is no file with id {file_id}.")
    with core._connect() as db:
        rows = _select(db, "f.id=?", (file_id,))
    row = rows[0] if rows else {**found}
    ctx = _Context(core, server, full=True)
    members = _members(ctx, row)
    me = next((member for member in members if member["id"] == file_id), None)
    if me is None:
        raise LookupError(f"{row['name']} has no other version in the archive.")
    standing = _by_root([member for member in members if member["root"] != me["root"]],
                        ctx.nameable([member["id"] for member in members]))
    if not standing:
        raise LookupError(f"{row['name']} has only identical copies in the archive, no other version.")
    ranks = _root_rank(members)
    earlier = [member for member in standing.values() if member["mtime"] <= me["mtime"]] or list(standing.values())
    texts = ctx.texts([file_id, *(member["id"] for member in earlier)])
    mine = _shingles(texts[file_id])
    scored = [(study_versions.jaccard(mine, _shingles(texts[member["id"]])), member["mtime"], member) for member in earlier]
    score, _, base = max(scored, key=lambda item: (round(item[0], 6), item[1], item[2]["id"]))
    newest = max(standing.values(), key=lambda member: ranks[member["root"]])
    reply = {"file": server.summary(row), "based_on": {**_brief(base), "similarity": round(score, 3)},
             "newest": _brief(newest, modified=False), "changes_vs_base": _public(changes(texts[base["id"]], texts[file_id]))}
    if newest["root"] != base["root"]:
        reply["note"] = f"Edited from an older version; your newest is {newest['name']}."
    return reply


# ---------------------------------------------------------------- tools

def _read(description, properties=None, required=()):
    return {"annotations": {"readOnlyHint": True}, "description": description,
            "inputSchema": {"type": "object", "properties": properties or {}, **({"required": list(required)} if required else {})}}


TOOLS = (
    {"name": "new_files", **_read(
        "Files that arrived recently (received in WeChat or QQ, downloaded, saved), newest first, each with notes on what "
        "it means: new_version (a newer version of a document the person has: which file it replaces and a short summary "
        "of what changed, e.g. 'removed 第9章'), older_version (an older edition than one they have), same_as (identical "
        "to files already in the archive, and where those are), dates (dates from today on found in it, such as a "
        "deadline in a notice), came_from (WeChat / QQ / Downloads / Desktop). Only files marked notable (a new version "
        "or an upcoming date) are worth mentioning unprompted; do not announce the rest. Use it for 'anything new?', "
        "'what did the teacher send', or before a daily summary, instead of rescanning folders.",
        {"days": {"type": "integer", "description": "How many days back, 1 to 60", "default": 3},
         "limit": {"type": "integer", "description": "Most files to return, up to 100", "default": 30}})},
    {"name": "based_on", **_read(
        "For a revision someone sent back (for example 论文-导师改2.docx from a supervisor, or a quote a client edited), "
        "which existing version it was most likely edited from, by text similarity, what changed against that version, "
        "and the person's newest version. When the base is not the newest, the note says so: the person changed the "
        "document after sending it, and the edits must be carried over. Compare against based_on, not the newest file.",
        {"file_id": {"type": "integer", "description": "A file id from new_files or search_files"}}, ["file_id"])},
)
NAMES = tuple(tool["name"] for tool in TOOLS)
HANDLERS = {"new_files": new_files, "based_on": based_on}


def _settings(server) -> dict:
    try:
        data = json.loads((server.data_dir / "ui-state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def call(server, name, arguments):
    """Runs one tool. Answers in the archive's interface language, then puts the language back."""
    import i18n
    if not isinstance(arguments, dict):
        raise ValueError("arguments must be an object")
    before = i18n.language()
    i18n.set_language(_settings(server).get("language", "en"))
    try:
        return HANDLERS[name](server, **arguments)
    finally:
        i18n.set_language(before)
