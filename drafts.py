"""Advisor rounds and writing snapshots, for people writing a thesis or a long report.

Two problems this answers, both about one document saved many times:

- An advisor sends back 「论文-导师改2.docx」 over WeChat, but edited a draft from three
  weeks ago. Compared with the newest draft it shows hundreds of differences, and the
  comments and tracked changes are easy to miss. ``advisor_round`` finds the draft the
  advisor started from (by paragraph similarity, with their comments and insertions left
  out), lists every comment and tracked change with the paragraph it sits on, and says
  which of those paragraphs the writer has already rewritten since.
- Word saves over the same file again and again, so nothing shows how a text grew when
  an AIGC detector flags it. ``take_snapshots`` keeps a dated copy of each new state of a
  draft in the archive's own data folder (rate-limited, deduplicated, within a size
  budget), and ``writing_timeline`` lists those states with their character counts.

Everything reads the person's files read-only. Snapshots are written only under
``<data_dir>/snapshots``. The one exception is ``restore_snapshot``, which creates a new
file beside the original, under a name that is free, and never overwrites anything.

No Qt, and never imports mcp_server: problems are reported with LookupError,
PermissionError and ValueError.
"""
from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
import os
import re
import time
import unicodedata
import uuid
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

import core as core_module
import i18n
import study_report
import study_versions
import words_drafts
from chat_inbox import chat_app_of

NOT_ALLOWED_WRITE = ("Roostfile allows reading but not changes. Run `roostfile connect --client <your name> --write` and ask the "
                     "person to click Allow with \"Organise and save notes\" ticked.")

SNAPSHOT_EXTS = {".docx", ".doc", ".pptx", ".xlsx", ".md", ".tex"}
WRITING_NAME = re.compile(r"论文|毕业|thesis|开题|中期|稿", re.IGNORECASE)
SNAPSHOT_EVERY = 10 * 60  # At most one snapshot of a file per ten minutes.
DEFAULT_BUDGET = 500 * 1024 * 1024
SNAPSHOT_DIR = "snapshots"
ANNOUNCE_LOOKBACK = 3 * 86400  # On the very first call, a revision received in the last three days still counts as new.
MATCH_MIN = .45  # Below this, a paragraph is not the same paragraph any more.
BASE_TIE = .001  # Candidates this close count as equally similar; the earlier one wins.
MAX_COMMENTS = 200
MAX_TIMELINE = 200
GENERIC_AUTHORS = {"", "author", "作者", "administrator", "admin", "user", "用户", "microsoft office user", "microsoft office 用户",
                   "windows user", "windows 用户", "owner", "unknown", "未知", "lenovo", "dell", "hp", "asus", "acer", "huawei",
                   "微软用户", "pc", "dell user"}
COMMENT_LINE = re.compile(r"^\[批注(?: [^\]]*)?\]")


# ---------------------------------------------------------------- small helpers

def _local(tag) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _attr(node, name, default=""):
    for key, value in node.attrib.items():
        if _local(key) == name:
            return value
    return default


def _norm(text) -> str:
    """Letters and digits only: what is left of a paragraph when spacing and punctuation are ignored."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(text or "")).casefold())


def _grams(clean: str) -> set:
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    shared = len(a & b)
    return shared / (len(a) + len(b) - shared)


def _short(text, limit) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _when(seconds) -> str | None:
    try:
        return dt.datetime.fromtimestamp(float(seconds)).isoformat(timespec="minutes")
    except (OSError, OverflowError, ValueError, TypeError):
        return None


def _number(value, name) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None


def _chars(text) -> int:
    return len(re.sub(r"\s+", "", str(text or "")))


def body_paragraphs(text) -> list:
    """Paragraphs of a stored body, without the comment lines core appends to a Word file's text."""
    return [line for line in study_versions.paragraphs(text) if not COMMENT_LINE.match(line)]


def is_chat(row) -> bool:
    """Received in WeChat or QQ: such a file was sent to the person, not written by them."""
    return bool(chat_app_of(row["path"]) or study_report.is_chat_path(row["relative_path"] if "relative_path" in row.keys() else ""))


class Matcher:
    """Finds the paragraph in a list that a given paragraph became, by bigrams then difflib."""

    def __init__(self, paragraphs):
        self.paragraphs = list(paragraphs)
        self.clean = [_norm(text) for text in self.paragraphs]
        self.grams = [_grams(text) for text in self.clean]

    def best(self, text, minimum=MATCH_MIN):
        """(index, score) of the closest paragraph, or (None, best score) when none is close enough."""
        clean = _norm(text)
        if not clean or not self.paragraphs:
            return None, 0.0
        for index, other in enumerate(self.clean):
            if other == clean:
                return index, 1.0
        grams = _grams(clean)
        ranked = sorted(range(len(self.paragraphs)), key=lambda index: -_jaccard(grams, self.grams[index]))[:6]
        found, top = None, 0.0
        for index in ranked:
            if not self.clean[index]:
                continue
            score = difflib.SequenceMatcher(None, clean, self.clean[index], autojunk=False).ratio()
            if score > top:
                found, top = index, score
        return (found, top) if top >= minimum else (None, top)


# ---------------------------------------------------------------- reading a Word file's review marks

def read_docx(path) -> dict:
    """Paragraphs, comments and tracked changes of a .docx, read straight from its XML, read-only.

    Each paragraph has ``current`` (tracked changes accepted) and ``original`` (rejected:
    the text as it was before the reviewer touched it). Comments carry the paragraph index
    they are anchored to; tracked changes carry theirs.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if "word/document.xml" not in names:
                raise LookupError("This is not a Word document Roostfile can read.")
            for name in ("word/document.xml", "word/comments.xml"):
                if name in names and archive.getinfo(name).file_size > core_module.MAX_XML_BYTES:
                    raise LookupError("This Word document is too large to read its comments.")
            document = ET.fromstring(archive.read("word/document.xml"))
            comments_root = ET.fromstring(archive.read("word/comments.xml")) if "word/comments.xml" in names else None
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError) as error:
        raise LookupError(f"Roostfile could not read this Word document: {error}") from None

    comments = []
    if comments_root is not None:
        for node in comments_root.iter():
            if _local(node.tag) != "comment":
                continue
            text = " ".join("".join(part.text or "" for part in paragraph.iter() if _local(part.tag) == "t").strip()
                            for paragraph in node.iter() if _local(paragraph.tag) == "p").strip()
            comments.append({"id": _attr(node, "id"), "author": _attr(node, "author"), "date": _attr(node, "date"), "text": text})

    paragraphs, revisions, anchors = [], [], {}
    open_ids, waiting = set(), set()  # Comment ranges that are open, and ones opened between paragraphs.

    def anchor(comment_id):
        return anchors.setdefault(comment_id, {"start": None, "end": None, "ref": None, "selected": []})

    def walk(node, para, revision):
        tag = _local(node.tag)
        if tag == "p":
            record = {"current": [], "original": [], "index": len(paragraphs)}
            paragraphs.append(record)
            for comment_id in waiting:
                anchor(comment_id)["start"] = record["index"]
            waiting.clear()
            for child in node:
                walk(child, record, None)
            return
        if para is not None and tag in ("ins", "moveTo", "del", "moveFrom") and len(node):
            kind = "ins" if tag in ("ins", "moveTo") else "del"
            author = _attr(node, "author")
            last = revisions[-1] if revisions else None
            if last and last["para"] == para["index"] and last["kind"] == kind and last["author"] == author and not para.get("plain"):
                revision = last  # Word splits one edit into several marks; they read as one.
            else:
                revision = {"kind": kind, "author": author, "date": _attr(node, "date"), "para": para["index"], "text": []}
                revisions.append(revision)
            para["plain"] = False
            for child in node:
                walk(child, para, revision)
            return
        if tag == "commentRangeStart":
            comment_id = _attr(node, "id")
            open_ids.add(comment_id)
            if para is None:
                waiting.add(comment_id)
            else:
                anchor(comment_id)["start"] = para["index"]
        elif tag == "commentRangeEnd":
            comment_id = _attr(node, "id")
            open_ids.discard(comment_id)
            if para is not None:
                anchor(comment_id)["end"] = para["index"]
        elif tag == "commentReference" and para is not None:
            anchor(_attr(node, "id"))["ref"] = para["index"]
        elif para is not None and tag in ("t", "delText", "tab"):
            text = " " if tag == "tab" else (node.text or "")
            deleted = tag == "delText" or (revision is not None and revision["kind"] == "del")
            inserted = revision is not None and revision["kind"] == "ins"
            if not deleted:
                para["current"].append(text)
            if not inserted:
                para["original"].append(text)
                for comment_id in open_ids:
                    anchor(comment_id)["selected"].append(text)
            if revision is not None:
                revision["text"].append(text)
            else:
                para["plain"] = True
        for child in node:
            walk(child, para, revision)

    body = next((node for node in document if _local(node.tag) == "body"), document)
    walk(body, None, None)
    done = [{"current": "".join(record["current"]).strip(), "original": "".join(record["original"]).strip()} for record in paragraphs]
    for comment in comments:
        place = anchors.get(comment["id"], {})
        index = next((place.get(key) for key in ("start", "ref", "end") if place.get(key) is not None), None)
        comment["para"] = index
        selected = "".join(place.get("selected", [])).strip()
        comment["selected"] = selected
    changes = [{**revision, "text": "".join(revision["text"]).strip()} for revision in revisions]
    return {"paragraphs": done, "comments": comments, "revisions": [change for change in changes if change["text"]]}


# ---------------------------------------------------------------- families and rows

def _rows_by_id(core, ids) -> dict:
    ids = sorted({int(file_id) for file_id in ids})
    found = {}
    with core._connect() as db:
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            for row in db.execute(f"SELECT * FROM files WHERE id IN ({','.join('?' * len(chunk))})", chunk):
                found[row["id"]] = dict(row)
    return found


def _family_of(core, file_id):
    return next((family for family in study_versions.families(core) if file_id in family.ids), None)


def _texts(core, ids) -> dict:
    return {file_id: body_paragraphs(text) for file_id, text in core.bodies(ids).items()}


def _base_score(revision_paras, candidate_paras) -> float:
    """How much of the revision's pre-review text a candidate holds: paragraph overlap, then character bigrams."""
    one = Counter(text for text in map(_norm, revision_paras) if text)
    other = Counter(text for text in map(_norm, candidate_paras) if text)
    if not one or not other:
        return 0.0
    shared = sum((one & other).values())
    dice = 2 * shared / (sum(one.values()) + sum(other.values()))
    grams = _jaccard(_grams("".join(map(_norm, revision_paras))), _grams("".join(map(_norm, candidate_paras))))
    return round(.6 * dice + .4 * grams, 4)


def _same_bytes(one: dict, other: dict) -> bool:
    if one.get("size") != other.get("size"):
        return False
    full = re.compile(r"[0-9a-f]{64}")
    if all(full.fullmatch(str(row.get("content_hash") or "")) for row in (one, other)):
        return one["content_hash"] == other["content_hash"]  # Two full SHA-256s; an empty or quick hash is never compared.
    try:
        return study_versions.file_sha256(one["path"]) == study_versions.file_sha256(other["path"])
    except OSError:
        return False


def analyse(core, revision_row, allowed=None) -> dict:
    """The advisor round for one received .docx. allowed: the file ids that may be named, or None for all.

    Returns the parts advisor_round reports, plus the rows it used, for the GUI line.
    """
    revision_row = dict(revision_row)
    doc = read_docx(revision_row["path"])
    original = [para["original"] for para in doc["paragraphs"] if para["original"]]
    family = _family_of(core, revision_row["id"])
    member_ids = [file_id for file_id in (family.ids if family else []) if file_id != revision_row["id"]]
    if allowed is not None:
        member_ids = [file_id for file_id in member_ids if file_id in allowed]
    rows = {file_id: row for file_id, row in _rows_by_id(core, member_ids).items() if not row["missing"]}
    texts = _texts(core, list(rows))
    candidates = [rows[file_id] for file_id in rows if not _same_bytes(rows[file_id], revision_row)]

    base, base_score = None, 0.0
    scored = sorted(((_base_score(original, texts.get(row["id"], [])), row) for row in candidates),
                    key=lambda item: (item[1]["mtime"], item[1]["id"]))
    if scored:
        top = max(score for score, _ in scored)
        if top > 0:
            # Equally similar copies (the draft on the desktop and the one sent): the earliest is the one sent.
            base_score, base = next((score, row) for score, row in scored if score >= top - BASE_TIE)

    versions = {version.id: version for version in (family.versions if family else [])}
    authored = [row for row in rows.values() if not is_chat(row)] or list(rows.values())
    newest = max(authored, key=lambda row: study_versions.newest_key(versions[row["id"]]) if row["id"] in versions
                 else (True, True, row["mtime"], row["id"]), default=None)

    base_paras = texts.get(base["id"], []) if base else []
    newest_paras = texts.get(newest["id"], []) if newest else []
    base_match, newest_match = Matcher(base_paras), Matcher(newest_paras)
    same = bool(base and newest and base["id"] == newest["id"])

    def place(index):
        """anchor, newest_paragraph, already_changed for a paragraph of the revision."""
        if index is None or index >= len(doc["paragraphs"]):
            return {"anchor": None, "newest_paragraph": None, "already_changed": False}
        para = doc["paragraphs"][index]
        text = para["original"] or para["current"]
        found, _ = base_match.best(text)
        before = base_paras[found] if found is not None else text
        if newest is None:
            return {"anchor": _short(text, 80), "newest_paragraph": None, "already_changed": False}
        if same:
            return {"anchor": _short(text, 80), "newest_paragraph": _short(before, 120), "already_changed": False}
        now, _ = newest_match.best(before)
        if now is None:
            now, _ = newest_match.best(text)
        after = newest_paras[now] if now is not None else None
        changed = after is None or _norm(after) != _norm(before)
        return {"anchor": _short(text, 80), "newest_paragraph": _short(after, 120) if after else None, "already_changed": changed}

    comments = []
    for comment in doc["comments"][:MAX_COMMENTS]:
        entry = {"author": comment["author"], "text": _short(comment["text"], 300), **place(comment["para"])}
        if comment["selected"] and entry["anchor"] and _norm(comment["selected"]) != _norm(entry["anchor"]):
            entry["selected"] = _short(comment["selected"], 80)
        comments.append(entry)
    changes = [{"author": change["author"], "kind": change["kind"], "text": _short(change["text"], 80), **place(change["para"])}
               for change in doc["revisions"][:MAX_COMMENTS]]
    return {"doc": doc, "family": family, "base": base, "base_score": base_score, "newest": newest,
            "comments": comments, "revisions": changes,
            "summary": {"comments": len(doc["comments"]), "revisions": len(doc["revisions"]),
                        "already_changed": sum(entry["already_changed"] for entry in comments)}}


def _received_docx(core, allowed_rows=None):
    """Received .docx files that belong to a version family, newest first."""
    in_family = {file_id for family in study_versions.families(core) for file_id in family.ids}
    with core._connect() as db:
        rows = [dict(row) for row in db.execute("SELECT * FROM files WHERE missing=0 AND lower(ext)='.docx' ORDER BY mtime DESC, id DESC")]
    rows = [row for row in rows if row["id"] in in_family and is_chat(row)]
    return allowed_rows(rows) if allowed_rows else rows


def _allowed_ids(server, core, ids) -> set:
    rows = list(_rows_by_id(core, ids).values())
    return {row["id"] for row in server.visible(core, rows)}


# ---------------------------------------------------------------- tools: advisor round, paragraph history

def advisor_round(server, file_id=0):
    core = server.archive()
    file_id = _number(file_id, "file_id")
    if file_id:
        row = server.visible_file(core, file_id)
        if row is None:
            raise LookupError(f"There is no file with id {file_id}.")
        if str(row["ext"]).lower() != ".docx":
            raise ValueError("advisor_round reads Word comments and tracked changes, so it needs a .docx file.")
    else:
        found = _received_docx(core, lambda rows: server.visible(core, rows))
        if not found:
            raise LookupError("No Word file received in WeChat or QQ belongs to a version family yet. Pass file_id to read a specific one.")
        row = core.get_file(found[0]["id"])
    family = _family_of(core, row["id"])
    allowed = _allowed_ids(server, core, family.ids) if family else set()
    result = analyse(core, row, allowed)
    base, newest = result["base"], result["newest"]
    reply = {"revision": {**server.summary(row), "received_in": chat_app_of(row["path"]) or ("WeChat/QQ" if is_chat(row) else "")},
             "based_on": {"id": base["id"], "name": base["name"], "modified": _when(base["mtime"]), "similarity": result["base_score"]}
             if base else None,
             "newest": {"id": newest["id"], "name": newest["name"], "modified": _when(newest["mtime"])} if newest else None,
             "comments": result["comments"], "revisions": result["revisions"], "summary": result["summary"]}
    if base is None:
        reply["note"] = ("No other version of this document is in the archive, so there is nothing to compare it with. "
                         "The comments and tracked changes are still listed.")
    elif newest and base["id"] != newest["id"]:
        reply["note"] = (f"The reviewer edited from an older version ({base['name']}, saved {_when(base['mtime'])}), not the newest "
                         f"draft ({newest['name']}). Comments marked already_changed sit on paragraphs the writer has rewritten "
                         "since; compare_versions(older_id=based_on.id, newer_id=revision.id) shows only the reviewer's edits.")
    return reply


def _query_score(query, paragraph) -> float:
    """How much of the query a paragraph holds: whole words first, then character bigrams."""
    clean = _norm(paragraph)
    if not clean:
        return 0.0
    words = [_norm(word) for word in str(query).split() if _norm(word)]
    if not words:
        return 0.0
    hits = sum(word in clean for word in words) / len(words)
    grams = _grams("".join(words))
    covered = len(grams & _grams(clean)) / len(grams) if grams else 0.0
    return round(.5 * hits + .5 * covered, 4)


def paragraph_history(server, query, family=""):
    core = server.archive()
    query = str(query or "").strip()
    if not _norm(query):
        raise ValueError("query needs a few words from the paragraph")
    found = study_versions.families(core)
    if str(family or "").strip():
        found = study_versions.filter_families(found, str(family))
    if not found:
        raise LookupError("No version family matches. Try version_families to see their titles.")
    allowed = _allowed_ids(server, core, [file_id for item in found for file_id in item.ids])
    texts = _texts(core, sorted(allowed))
    best = None  # (score, family, file id, paragraph)
    for item in found:
        for version in item.versions:
            if version.id not in allowed:
                continue
            for paragraph in texts.get(version.id, []):
                score = _query_score(query, paragraph)
                if best is None or score > best[0] or (score == best[0] and item.newest > best[1].newest):
                    best = (score, item, version.id, paragraph)
    if best is None or best[0] < .5:
        raise LookupError("No version of any matching document has a paragraph with those words.")
    _, chosen, _, reference = best
    rows = _rows_by_id(core, [version.id for version in chosen.versions if version.id in allowed])
    entries, previous = [], None
    for version in chosen.versions:  # Oldest first.
        row = rows.get(version.id)
        if row is None:
            continue
        paragraphs = texts.get(version.id, [])
        matcher = Matcher(paragraphs)
        index, score = matcher.best(reference)
        if previous is not None:
            other, other_score = matcher.best(previous)
            if other is not None and other_score > score:
                index, score = other, other_score
        entry = {"id": row["id"], "name": row["name"], "modified": _when(row["mtime"]), "received": is_chat(row)}
        if index is None:
            entry.update(status="missing", text=None)
        else:
            text = paragraphs[index]
            entry.update(status="changed" if previous is not None and _norm(text) != _norm(previous) else "present",
                         text=_short(text, 200))
            previous = text
        entries.append(entry)
    present = [entry for entry in entries if entry["status"] != "missing"]
    return {"family": chosen.title, "query": query, "versions": entries,
            "first_seen": present[0]["id"] if present else None, "last_seen": present[-1]["id"] if present else None}


# ---------------------------------------------------------------- snapshots

def ensure_schema(core):
    with core._write_lock, core._connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS drafts_snapshots (
                id INTEGER PRIMARY KEY,
                file_id INTEGER NOT NULL,
                source_id INTEGER NOT NULL DEFAULT 0,
                family_key TEXT NOT NULL,
                path TEXT NOT NULL,
                name TEXT NOT NULL,
                ext TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                size INTEGER NOT NULL,
                chars INTEGER NOT NULL DEFAULT 0,
                src_mtime REAL NOT NULL,
                taken_at REAL NOT NULL,
                stored TEXT NOT NULL,
                pinned INTEGER NOT NULL DEFAULT 0
            )""")
        db.execute("CREATE INDEX IF NOT EXISTS drafts_snapshots_file ON drafts_snapshots(file_id, taken_at)")
        # The last state each file was hashed in, so an unchanged file is not read again.
        db.execute("CREATE TABLE IF NOT EXISTS drafts_seen (file_id INTEGER PRIMARY KEY, size INTEGER, mtime REAL, sha256 TEXT)")
        # Files that changed inside the ten-minute window: picked up by the next call.
        db.execute("CREATE TABLE IF NOT EXISTS drafts_pending (file_id INTEGER PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS drafts_announced (file_id INTEGER PRIMARY KEY, at REAL NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS drafts_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")


def should_snapshot(row, in_family=False) -> bool:
    """A draft the person writes: an editable document that has versions or a thesis-like name, not one received in a chat app."""
    row = dict(row)
    name = str(row.get("name") or "")
    if str(row.get("ext") or "").lower() not in SNAPSHOT_EXTS or row.get("missing"):
        return False
    if name.startswith(("~$", ".~")):  # Word's lock files.
        return False
    if "path" in row and is_chat(row):
        return False
    return bool(in_family or WRITING_NAME.search(name))


def _text_of(path, ext, fallback="") -> str:
    """Text of a stored snapshot, comments left out."""
    ext = ext.lower()
    try:
        if ext in (".docx", ".pptx", ".xlsx"):
            text = core_module._office_text(path, ext)
        elif ext in (".md", ".tex", ".txt"):
            text = core_module._decode_text(Path(path).read_bytes()[:core_module.MAX_TEXT_CHARS * 4])
        else:
            text = fallback
    except Exception:  # A damaged file still counts as a snapshot; it just has no text.
        text = fallback
    return "\n".join(body_paragraphs(text))


def _snapshot_root(data_dir) -> Path:
    return Path(data_dir) / SNAPSHOT_DIR


def _safe_key(key) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(key))[:40] or "file"


def _copy_hashing(source: Path, target: Path) -> tuple:
    """Copies source to a new file target (never an existing one). Returns (sha256, size); OSError if the file changed meanwhile."""
    before = source.stat()
    digest, size = hashlib.sha256(), 0
    with source.open("rb") as original, target.open("xb") as copy:
        for block in iter(lambda: original.read(1 << 20), b""):
            copy.write(block)
            digest.update(block)
            size += len(block)
    after = source.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        target.unlink(missing_ok=True)
        raise OSError("changed while copying")
    return digest.hexdigest(), size


def _snapshot_one(core, data_dir, row, family_key, now) -> bool:
    file_id = row["id"]
    with core._connect() as db:
        last = db.execute("SELECT * FROM drafts_snapshots WHERE file_id=? ORDER BY taken_at DESC, id DESC LIMIT 1", (file_id,)).fetchone()
        seen = db.execute("SELECT * FROM drafts_seen WHERE file_id=?", (file_id,)).fetchone()
        hashes = {item["sha256"] for item in db.execute("SELECT sha256 FROM drafts_snapshots WHERE file_id=?", (file_id,))}
    # files.content_hash is not trusted here (it can be empty, or a quick fingerprint for big files):
    # a snapshot's identity is the SHA-256 of the bytes it copied, remembered with the size and time they had.
    if seen and seen["size"] == row["size"] and abs(seen["mtime"] - row["mtime"]) < 1e-6 and seen["sha256"] in hashes:
        _pending(core, file_id, False)
        return False
    if last and now - last["taken_at"] < SNAPSHOT_EVERY:
        _pending(core, file_id, True)
        return False
    source = Path(row["path"])
    folder = _snapshot_root(data_dir) / _safe_key(family_key)
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / (uuid.uuid4().hex + ".part")
    try:
        stat = source.stat()
        digest, size = _copy_hashing(source, temporary)
    except OSError:
        temporary.unlink(missing_ok=True)
        _pending(core, file_id, True)  # Locked or being written: try again next time.
        return False
    with core._write_lock, core._connect() as db:
        db.execute("INSERT OR REPLACE INTO drafts_seen(file_id,size,mtime,sha256) VALUES(?,?,?,?)", (file_id, stat.st_size, stat.st_mtime, digest))
    if digest in hashes:
        temporary.unlink(missing_ok=True)
        _pending(core, file_id, False)
        return False
    ext = str(row["ext"]).lower()
    stamp = dt.datetime.fromtimestamp(now).strftime("%Y%m%d-%H%M%S")
    final, number = folder / f"{stamp}_{digest[:8]}{ext}", 2
    while final.exists():
        final, number = folder / f"{stamp}_{digest[:8]}-{number}{ext}", number + 1
    os.replace(temporary, final)
    fallback = ""
    if abs(stat.st_mtime - row["mtime"]) < 1e-6:
        fallback = core.bodies([file_id]).get(file_id, "")
    chars = _chars(_text_of(final, ext, fallback))
    with core._write_lock, core._connect() as db:
        db.execute("""INSERT INTO drafts_snapshots(file_id,source_id,family_key,path,name,ext,sha256,size,chars,src_mtime,taken_at,stored)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (file_id, row.get("source_id") or 0, str(family_key), str(source), row["name"], ext, digest, size, chars,
                    stat.st_mtime, now, final.relative_to(Path(data_dir)).as_posix()))
        db.execute("DELETE FROM drafts_pending WHERE file_id=?", (file_id,))
    return True


def _pending(core, file_id, waiting):
    with core._write_lock, core._connect() as db:
        if waiting:
            db.execute("INSERT OR IGNORE INTO drafts_pending(file_id) VALUES(?)", (file_id,))
        else:
            db.execute("DELETE FROM drafts_pending WHERE file_id=?", (file_id,))


def prune(core, data_dir, budget=DEFAULT_BUDGET) -> int:
    """Deletes the oldest unpinned snapshots until all fit the budget; the first and latest of each file always stay."""
    with core._connect() as db:
        rows = [dict(row) for row in db.execute("SELECT * FROM drafts_snapshots ORDER BY taken_at, id")]
    total = sum(row["size"] for row in rows)
    if total <= budget:
        return 0
    keep = set()
    by_file = {}
    for row in rows:
        by_file.setdefault(row["file_id"], []).append(row)
        if row["pinned"]:
            keep.add(row["id"])
    for group in by_file.values():
        keep.update({group[0]["id"], group[-1]["id"]})
    root = _snapshot_root(data_dir).resolve()
    removed = 0
    for row in rows:
        if total <= budget:
            break
        if row["id"] in keep:
            continue
        stored = (Path(data_dir) / row["stored"]).resolve()
        if root in stored.parents:  # Only ever our own copies.
            stored.unlink(missing_ok=True)
        with core._write_lock, core._connect() as db:
            db.execute("DELETE FROM drafts_snapshots WHERE id=?", (row["id"],))
        total -= row["size"]
        removed += 1
    return removed


def pin_snapshot(core, snapshot_id, pinned=True):
    """Keeps a snapshot out of pruning (for one the person marked, such as the copy sent for review)."""
    ensure_schema(core)
    with core._write_lock, core._connect() as db:
        if not db.execute("UPDATE drafts_snapshots SET pinned=? WHERE id=?", (int(bool(pinned)), int(snapshot_id))).rowcount:
            raise LookupError(f"There is no snapshot with id {snapshot_id}.")


def take_snapshots(core, data_dir, rows=None, budget=DEFAULT_BUDGET, now=None) -> int:
    """Keeps a dated copy of each draft whose content changed since its last snapshot. Returns how many were taken.

    rows: the files a scan just changed (rows or dicts with at least ``id``), or None for every eligible file.
    Files that changed inside their ten-minute window last time are looked at again on every call.
    """
    ensure_schema(core)
    now = time.time() if now is None else float(now)
    families = study_versions.families(core)
    key_of = {file_id: family.key for family in families for file_id in family.ids}
    with core._connect() as db:
        if rows is None:
            marks = ",".join("?" * len(SNAPSHOT_EXTS))
            ids = [row["id"] for row in db.execute(f"SELECT id FROM files WHERE missing=0 AND lower(ext) IN ({marks})", sorted(SNAPSHOT_EXTS))]
        else:
            ids = [int(dict(row)["id"]) for row in rows]
        ids += [row["file_id"] for row in db.execute("SELECT file_id FROM drafts_pending")]
    taken = 0
    for file_id, row in sorted(_rows_by_id(core, ids).items()):
        if not should_snapshot(row, file_id in key_of):
            _pending(core, file_id, False)
            continue
        try:
            taken += _snapshot_one(core, data_dir, row, key_of.get(file_id, f"file{file_id}"), now)
        except OSError:
            continue
    prune(core, data_dir, budget)
    return taken


def _snapshots(core, file_ids) -> list:
    ensure_schema(core)
    ids = sorted({int(file_id) for file_id in file_ids})
    if not ids:
        return []
    with core._connect() as db:
        return [dict(row) for row in db.execute(
            f"SELECT * FROM drafts_snapshots WHERE file_id IN ({','.join('?' * len(ids))}) ORDER BY src_mtime, id", ids)]


def _hidden_sources(server, core, source_ids) -> set:
    return {source_id for source_id in source_ids if not server.visible(core, [{"source_id": source_id}])}


def writing_timeline(server, file_id=0, query=""):
    core = server.archive()
    ensure_schema(core)
    file_id = _number(file_id, "file_id")
    query = str(query or "").strip()
    families = study_versions.families(core)
    family, ids = None, []
    if file_id:
        if server.visible_file(core, file_id) is None:
            raise LookupError(f"There is no file with id {file_id}.")
        family = next((item for item in families if file_id in item.ids), None)
        ids = family.ids if family else [file_id]
    elif query:
        matched = study_versions.filter_families(families, query)
        if matched:
            family = max(matched, key=lambda item: item.newest)
            ids = family.ids
        else:
            words = [_norm(word) for word in query.split() if _norm(word)]
            with core._connect() as db:
                names = {row["file_id"]: row["name"] for row in db.execute("SELECT file_id, name FROM drafts_snapshots")}
            ids = [key for key, name in names.items() if all(word in _norm(name) for word in words)]
    else:
        with core._connect() as db:
            last = db.execute("SELECT file_id FROM drafts_snapshots ORDER BY taken_at DESC, id DESC LIMIT 1").fetchone()
        if last:
            family = next((item for item in families if last["file_id"] in item.ids), None)
            ids = family.ids if family else [last["file_id"]]
    if not ids:
        raise LookupError("No document matches. Pass file_id, or words from its name as query.")

    rows = {key: row for key, row in _rows_by_id(core, ids).items() if not row["missing"]}
    rows = {row["id"]: row for row in server.visible(core, list(rows.values()))}
    snapshots = _snapshots(core, ids)
    hidden = _hidden_sources(server, core, {snap["source_id"] for snap in snapshots})
    snapshots = [snap for snap in snapshots if snap["source_id"] not in hidden]
    entries = []
    for row in rows.values():
        entries.append({"kind": "version", "file_id": row["id"], "name": row["name"], "time": row["mtime"], "size": row["size"],
                        "received": is_chat(row)})
    by_version = {(entry["file_id"]): entry for entry in entries}
    for snap in snapshots:
        version = by_version.get(snap["file_id"])
        if version and version["size"] == snap["size"] and abs(version["time"] - snap["src_mtime"]) < 1:
            version.update(snapshot_id=snap["id"], sha256=snap["sha256"], chars=snap["chars"])  # The current file is this snapshot.
            continue
        entries.append({"kind": "snapshot", "snapshot_id": snap["id"], "file_id": snap["file_id"], "name": snap["name"],
                        "time": snap["src_mtime"], "size": snap["size"], "sha256": snap["sha256"], "chars": snap["chars"],
                        "stored": snap["stored"], "received": False})
    if not entries:
        raise LookupError("Nothing is recorded for this document yet.")
    entries.sort(key=lambda entry: (entry["time"], entry.get("snapshot_id") or 0))
    dropped = max(0, len(entries) - MAX_TIMELINE)
    if dropped:
        entries = entries[:1] + entries[-(MAX_TIMELINE - 1):]
    bodies = core.bodies([entry["file_id"] for entry in entries if entry["kind"] == "version"])
    previous_text, previous_chars = None, None
    for entry in entries:
        if entry["kind"] == "version":
            text = "\n".join(body_paragraphs(bodies.get(entry["file_id"], "")))
        else:
            text = _text_of(Path(server.data_dir) / entry.pop("stored"), Path(entry["name"]).suffix)
        if entry["kind"] == "version" or not entry.get("chars"):
            entry["chars"] = _chars(text)
        entry["changed"] = study_versions.changed_chars(previous_text, text) if previous_text is not None else None
        entry["growth"] = entry["chars"] - previous_chars if previous_chars is not None else None
        entry["time"] = _when(entry["time"])
        previous_text, previous_chars = text, entry["chars"]
    title = family.title if family else entries[-1]["name"]
    reply = {"document": title, "entries": entries, "snapshots": len(snapshots), "export": _export(title, entries)}
    if dropped:
        reply["note"] = f"{dropped} entries in the middle were left out; the first and the latest {MAX_TIMELINE - 1} are shown."
    return reply


def _export(title, entries) -> str:
    """A short factual timeline in the interface language, to attach where a writing process must be shown."""
    t = i18n.t
    lines = [t("Writing timeline: {title}", title=title),
             t("Recorded by Roostfile on this computer from file save times and dated copies. Generated {date}.",
               date=dt.date.today().isoformat()), ""]
    for entry in entries:
        growth = entry["growth"]
        parts = [str(entry["time"]).replace("T", " "), t("{chars} characters", chars=f"{entry['chars']:,}")]
        if growth is not None:
            parts.append(f"{growth:+,}")
        parts.append(entry["name"])
        if entry.get("sha256"):
            parts.append(f"SHA-256 {entry['sha256'][:12]}")
        if entry.get("received"):
            parts.append(t("(received in a chat app)"))
        lines.append("  ".join(parts))
    first, last = entries[0], entries[-1]
    lines += ["", t("{count} saved states from {first} to {last}; characters went from {start} to {end}.",
                    count=len(entries), first=str(first["time"])[:10], last=str(last["time"])[:10],
                    start=f"{first['chars']:,}", end=f"{last['chars']:,}")]
    return "\n".join(lines)


def restore_snapshot(server, snapshot_id):
    core = server.archive()
    if not server.can_write():
        raise PermissionError(NOT_ALLOWED_WRITE)
    ensure_schema(core)
    snapshot_id = _number(snapshot_id, "snapshot_id")
    with core._connect() as db:
        snap = db.execute("SELECT * FROM drafts_snapshots WHERE id=?", (snapshot_id,)).fetchone()
    if snap is None or _hidden_sources(server, core, {snap["source_id"]}):
        raise LookupError(f"There is no snapshot with id {snapshot_id}.")
    stored = Path(server.data_dir) / snap["stored"]
    if not stored.is_file():
        raise LookupError("The saved copy of this snapshot is gone from the data folder.")
    current = core.get_file(snap["file_id"])
    original = Path(current["path"]) if current and not current["missing"] else Path(snap["path"])
    folder = original.parent
    if not folder.is_dir():
        raise LookupError(f"The folder the document was in is gone: {folder}")
    stamp = dt.datetime.fromtimestamp(snap["src_mtime"]).strftime("%Y-%m-%d %H.%M")
    stem, ext = Path(snap["name"]).stem, Path(snap["name"]).suffix
    name = i18n.t("{stem} (snapshot {time}){ext}", stem=stem, time=stamp, ext=ext)
    number = 2
    while True:
        target = folder / name
        try:
            digest, size = _copy_hashing(stored, target)  # Opened with "x": an existing file is never touched.
            break
        except FileExistsError:
            name = i18n.t("{stem} (snapshot {time}) ({number}){ext}", stem=stem, time=stamp, number=number, ext=ext)
            number += 1
            if number > 200:
                raise LookupError("No free name for the restored copy.") from None
    if digest != snap["sha256"]:
        target.unlink(missing_ok=True)
        raise LookupError("The saved copy of this snapshot is damaged, so it was not restored.")
    return {"path": str(target), "name": target.name, "snapshot_id": snapshot_id, "size": size, "sha256": digest,
            "note": "A new file next to the original. The original was not changed."}


# ---------------------------------------------------------------- GUI hook

def _author_of(analysis) -> str:
    """The reviewer's name when the comments name one person, else ""."""
    names = Counter(entry["author"].strip() for entry in analysis["comments"] + analysis["revisions"]
                    if entry["author"].strip().casefold() not in GENERIC_AUTHORS)
    return names.most_common(1)[0][0] if names else ""


def _say(key, lang, **values) -> str:
    text = words_drafts.WORDS.get(key, key) if lang == "zh" else key
    return text.format(**values) if values else text


def draft_lines(core, data_dir, lang="zh") -> list:
    """At most one line for 小栖 when an advisor's revision arrived since the last call. Each revision is told once."""
    ensure_schema(core)
    now = time.time()
    with core._write_lock, core._connect() as db:
        row = db.execute("SELECT value FROM drafts_state WHERE key='announce_since'").fetchone()
        since = float(row["value"]) if row else now - ANNOUNCE_LOOKBACK
        if row is None:
            db.execute("INSERT INTO drafts_state(key,value) VALUES('announce_since',?)", (str(since),))
        told = {item["file_id"] for item in db.execute("SELECT file_id FROM drafts_announced")}
        fresh = [dict(item) for item in db.execute(
            "SELECT * FROM files WHERE missing=0 AND lower(ext)='.docx' AND mtime>=? ORDER BY mtime DESC, id DESC", (since,))]
    fresh = [item for item in fresh if item["id"] not in told and is_chat(item)]
    if not fresh:
        return []
    in_family = {file_id for family in study_versions.families(core) for file_id in family.ids}
    fresh = [item for item in fresh if item["id"] in in_family]
    line = None
    for item in fresh:
        if line is not None:
            break
        try:
            analysis = analyse(core, item)
        except LookupError:
            continue
        summary = analysis["summary"]
        if not summary["comments"] and not summary["revisions"]:
            continue  # A version sent back without review marks is not an advisor round.
        author = _author_of(analysis)
        head = _say("{author} sent back edits", lang, author=author) if author else _say("Your advisor sent back edits", lang)
        parts = []
        base, newest = analysis["base"], analysis["newest"]
        if base and newest and base["id"] == newest["id"]:
            parts.append(_say("based on your newest version", lang))
        elif base:
            day = dt.datetime.fromtimestamp(base["mtime"])
            date = f"{day.month} 月 {day.day} 日" if lang == "zh" else day.strftime("%b ") + str(day.day)
            parts.append(_say("based on your {date} version", lang, date=date))
        if summary["comments"]:
            parts.append(_say("{count} comments", lang, count=summary["comments"]))
        if summary["revisions"]:
            parts.append(_say("{count} tracked changes", lang, count=summary["revisions"]))
        if summary["already_changed"]:
            parts.append(_say("{count} you have already changed", lang, count=summary["already_changed"]))
        line = head + ("：" if lang == "zh" else ": ") + ("，" if lang == "zh" else ", ").join(parts)
    with core._write_lock, core._connect() as db:
        db.executemany("INSERT OR IGNORE INTO drafts_announced(file_id,at) VALUES(?,?)", [(item["id"], now) for item in fresh])
    return [line] if line else []


# ---------------------------------------------------------------- MCP plumbing

def _read(description, properties=None, required=()):
    return {"annotations": {"readOnlyHint": True}, "description": description,
            "inputSchema": {"type": "object", "properties": properties or {}, **({"required": list(required)} if required else {})}}


def _write(description, properties, required):
    return {"annotations": {"readOnlyHint": False, "destructiveHint": False}, "description": description,
            "inputSchema": {"type": "object", "properties": properties, "required": list(required)}}


TOOLS = (
    {"name": "advisor_round", **_read(
        "What an advisor or reviewer changed in a Word file they sent back (导师改了什么 / 导师的意见 / 老师的批注): finds the version "
        "they actually edited (often not the newest draft), lists every comment with its author and the paragraph it is on, and "
        "every tracked insertion or deletion, each mapped to the matching paragraph of the newest draft, with already_changed "
        "when the writer has rewritten that paragraph since. Use this instead of reading or diffing the files yourself: a diff "
        "against the newest draft shows hundreds of unrelated changes and misses the comments.",
        {"file_id": {"type": "integer", "description": "The returned .docx. 0 (default) takes the newest Word file received in "
                                                       "WeChat or QQ that has other versions in the archive.", "default": 0}})},
    {"name": "paragraph_history", **_read(
        "Follows one paragraph through every version of a document, oldest to newest: in which version it appears, when it was "
        "changed and when it disappeared, with its text in each. Use it for questions like 'which version had the paragraph in "
        "chapter 3 my advisor liked' (导师说上上版第三章那段写得好，是哪一版).",
        {"query": {"type": "string", "description": "Words the person remembers from the paragraph"},
         "family": {"type": "string", "description": "Words from the document's name, such as 论文 or 开题, to pick the document", "default": ""}},
        ["query"])},
    {"name": "writing_timeline", **_read(
        "How a document grew over time: every saved copy Roostfile kept of it and every version file, in time order, with size, "
        "character count and characters changed since the one before, plus 'export', a short factual plain-text timeline the "
        "person can attach to an appeal against an AIGC detection result (dates, character counts, growth, checksums). "
        "Snapshot ids work with restore_snapshot.",
        {"file_id": {"type": "integer", "description": "Any version of the document. 0 with no query: the most recently saved draft.", "default": 0},
         "query": {"type": "string", "description": "Words from the document's name, instead of file_id", "default": ""}})},
    {"name": "restore_snapshot", **_write(
        "Brings back an earlier saved state of a document from writing_timeline as a NEW file next to the original, named like "
        "论文（快照 2026-12-03 14.32）.docx. Nothing existing is overwritten or changed. Needs write access in Settings.",
        {"snapshot_id": {"type": "integer", "description": "snapshot_id from writing_timeline"}}, ("snapshot_id",))},
)
NAMES = tuple(tool["name"] for tool in TOOLS)
HANDLERS = {"advisor_round": advisor_round, "paragraph_history": paragraph_history, "writing_timeline": writing_timeline,
            "restore_snapshot": restore_snapshot}


def _settings(server) -> dict:
    try:
        data = json.loads((Path(server.data_dir) / "ui-state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def call(server, name, arguments):
    """Runs one tool. Answers in the archive's interface language, then puts the language back."""
    if not isinstance(arguments, dict):
        raise ValueError("arguments must be an object")
    before = i18n.language()
    i18n.set_language(_settings(server).get("language", "en"))
    try:
        return HANDLERS[name](server, **arguments)
    finally:
        i18n.set_language(before)
