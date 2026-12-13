"""Version trees: one document saved under many names, in many folders.

The archive already groups saves that share a name inside one folder
(``core.version_key``). Students scatter theirs: 论文终稿 in 论文/, 导师改3 in the
chat app's download folder, 简历-字节 next to 简历终版(2). This module finds those
families from two clues, the name with its version tails taken off and the text
itself, and lays each family out as a branch graph: every version hangs from the
earlier version it most resembles, so two drafts grown from one show as a fork.

It also keeps the marks a person puts on a version (sent for review, submitted,
current) with the SHA-256 of the file at that moment, so they can show later that
the file was not changed, and writes a version timeline as CSV for an AI-use
statement. No Qt here, so it can be tested alone and reused on other platforms.
Nothing here moves, renames or changes a person's files.
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import heapq
import os
import re
import sqlite3
import threading
import time
import unicodedata
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from core import VERSIONED_EXTS
import theme

# Grouping is conservative, because a wrong merge hides a file inside someone else's
# family. Which digits in a name matter is explicit:
#   - Version markers do not: (1), v2, 终稿, 最新, 导师改3, 第2稿, and editions 2026版 / 第2版 /
#     2nd edition. They come off the name (strong_base) and two names that differ only
#     there are the same name.
#   - Every other number does: 第1套 / 第2套, 2023年12月 / 2024年6月, 第3章, 作业1, Q1,
#     Lab 3, a date such as 0927. Names that differ only in those are different
#     documents unless the text is nearly identical (NEAR_SIM).
# Pairs and the bar each must clear (similarity is Jaccard on 3-character shingles):
#   same bytes ............................................. always (一模一样)
#   same name, same folder ................................. SAME_FOLDER_SIM, or either has no text
#   same name, different folders ........................... CROSS_FOLDER_SIM (作业.docx in two courses stays apart)
#   same name once a -公司 / _岗位 tag is off (no digits) .... LOOSE_SIM in one folder, else CROSS_FOLDER_SIM
#   names that differ only in numbers that matter .......... NEAR_SIM
#   unrelated names ........................................ TEXT_SIM
SHINGLE = 3
SKETCH = 256  # Bottom-k sketch size: exact Jaccard below this many shingles, an estimate above.
MIN_TEXT = 20  # Fewer characters than this and the text says nothing about kinship.
TEXT_ONLY_MIN = 40
SAME_FOLDER_SIM = .15
CROSS_FOLDER_SIM = .60
LOOSE_SIM = .25
NEAR_SIM = .90
TEXT_SIM = .80
BOILERPLATE_BASES = 4  # A line found in this many unrelated documents is a header or footer, not content.
MAX_TEXT = 20_000  # The opening 20,000 characters say enough about kinship.
MAX_HASH_BYTES = 512 * 1024 * 1024
LABELS = ("review", "submitted", "current")
CUSTOM = "custom:"  # A mark the person named themselves is stored as custom:<name>.
MAX_MARK_NAME = 24

_CN_NUM = "0-9一二三四五六七八九十"
_SEP = r"[\s_\-–—.·、,，+]*"
_HARD_SEP = r"[\s_\-–—.·]+"
_PEOPLE = "导师|老师|师兄|师姐|老板|领导|组长|同学|自己|学长|学姐|主任|校长|院长|经理|主管|甲方|客户|.总"
_WORDS_CN = (
    # Longer words first where one ends another: 更新版 before 新版, or 考试安排-更新版 would keep its 更.
    f"副本|拷贝|复件|(?:最新|最终|终极)版?[{_CN_NUM}]+|最新版?|最终版?|终极版|终稿|终版|定稿|初稿|草稿|二稿|三稿|修改稿|修改版?|修订版?|改稿|"
    "更新版|修正版|更正版|盖章版?|已盖章|扫描件|扫描版|签字版|签署版|已签字?|"
    "完整版|正式版|提交版|送审版|投递版|新版|旧版|备份|"
    f"第[{_CN_NUM}]+稿|"
    f"(?:{_PEOPLE})(?:再|又)?(?:修|批)?改[{_CN_NUM}]*(?:版|稿)?|"
    f"(?:再|又)?修?改[{_CN_NUM}]+(?:版|稿)?"
)
_WORDS_LATIN = (
    r"v\d+(?:\.\d+)*|ver\.?\s*\d+|version\s*\d+|rev\.?\s*\d*|final(?:\s*final)*|latest|draft|old|new|"
    r"copy(?:\s*\d+)?|edited|revised|updated?|backup|bak|改|"
    r"(?:advisor|supervisor|teacher|prof|tutor)?\s*(?:edits?|comments?|review(?:ed)?|changes|feedback)"
)
_EDITION_TEXT = rf"(?:19|20)\d\d\s*(?:年\s*)?(?:版|edition)|第\s*[{_CN_NUM}]+\s*版|\d+(?:st|nd|rd|th)\s+edition"
# Only version markers come off the end. A trailing number on its own (Lab 3, 作业 2, 0927)
# is part of the name, never a version.
# A bracket that only says which version this is: (1), (修正), (改), （张主任修改）, 【更新】.
_BRACKET_WORDS = "更新|更正|修正|修订|修改|改|最新|最终|终稿|定稿|副本|新|盖章|扫描|签字"
_TAIL = re.compile(
    rf"(?:{_SEP}[(（\[【]\s*\d+\s*[)）\]】]"
    rf"|{_SEP}[(（\[【][^()（）\[\]【】]{{0,8}}?(?:{_BRACKET_WORDS})[^()（）\[\]【】]{{0,4}}[)）\]】]"
    rf"|{_SEP}(?:{_WORDS_CN})"
    rf"|{_HARD_SEP}(?:{_WORDS_LATIN})"
    # 论文v2: after a Chinese character a v-number needs no separator, since no word runs on.
    r"|(?<=[\u3400-\u9fff])v\d+(?:\.\d+)*"
    rf"|{_SEP}(?:{_EDITION_TEXT}))$", re.IGNORECASE)
_EDITION_ANYWHERE = re.compile(rf"{_SEP}(?:(?:19|20)\d\d\s*(?:年\s*)?(?:版|edition)|第\s*[{_CN_NUM}]+\s*版)", re.IGNORECASE)
# A year on its own in a name, as in 2027国考职位表, but not the start of a date such as 2023年12月.
_BARE_YEAR = re.compile(r"(?<!\d)((?:19|20)\d\d)(?!\d)(?!\s*[年\-./]\s*\d{1,2}\s*[月\-./])")
_LOOSE_TAG = re.compile(r"[\s_\-–—]+[^\s_\-–—\d]{1,8}$")  # A tag with a digit in it is not a tag: Lab_3.
_NUMBER = re.compile(rf"\d+|(?<=第)[一二三四五六七八九十百]+")
_FINAL = re.compile(r"终稿|终版|定稿|最终|终极|final", re.IGNORECASE)
_UNNAMED = ("新建", "未命名", "untitled", "document", "文档", "工作簿", "微信图片", "img", "scan")
_STRIP = " _-.–—·、,，+()（）"

_EDITION_PATTERNS = (
    (re.compile(r"((?:19|20)\d\d)\s*(?:年\s*)?(?:版|edition|ed\.)", re.IGNORECASE), "year"),
    (re.compile(rf"第\s*([{_CN_NUM}]+)\s*版"), "ord"),
    (re.compile(r"(\d+)(?:st|nd|rd|th)\s+edition", re.IGNORECASE), "ord"),
)


def _nfkc(text) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def _cn_number(text: str) -> int:
    if text.isdigit():
        return int(text)
    digits = "零一二三四五六七八九"
    if text == "十":
        return 10
    if text.startswith("十"):
        return 10 + digits.index(text[1]) if len(text) > 1 else 10
    if "十" in text:
        tens, _, ones = text.partition("十")
        return digits.index(tens) * 10 + (digits.index(ones) if ones else 0)
    return digits.index(text) if text in digits else 0


def strong_base(name: str) -> str:
    """The name with version tails, copy numbers and editions taken off, keeping its case for display.

    论文-终稿-导师改2.docx, 论文终稿-最新.docx and 论文初稿.docx are all 论文.
    """
    stem = _nfkc(os.path.splitext(name)[0]).strip()
    base = stem
    for _ in range(12):
        shorter = _TAIL.sub("", base).rstrip(_STRIP)
        if shorter == base or not shorter:
            break
        base = shorter
    base = _EDITION_ANYWHERE.sub("", base).strip(_STRIP)
    base = re.sub(r"\s{2,}", " ", base)
    if base.count("(") > base.count(")"):
        base += ")"  # Stripping separators took the closing half of a bracket that belongs to the name: 简历(英文版).
    return base or stem


def tag_of(name: str) -> str:
    """The -公司 / -人名 tag loose_base takes off: 字节 for 简历-字节, 王强 for 劳动合同-王强, "" for none.

    Files with different tags are parallel copies for different companies or people, not older and newer versions.
    """
    strong, loose = strong_base(name), loose_base(name)
    return strong[len(loose):].strip(_STRIP) if strong != loose and strong.startswith(loose) else ""


def newest_key(version):
    """How versions rank, newest last: a newer edition beats a later save, and a copy never beats its original."""
    return (not getattr(version, "old", False), getattr(version, "copy_of", None) is None, version.mtime, version.id)


def number_skeleton(key: str) -> str:
    """A name key with its numbers blanked: 第1套 and 第2套 share one, so they differ only in numbers."""
    return _NUMBER.sub("#", key)


def loose_base(name: str) -> str:
    """The strong base with a trailing -公司 or _岗位 tag taken off too: 简历-字节 is 简历."""
    base = strong_base(name)
    for _ in range(2):
        shorter = _LOOSE_TAG.sub("", base).rstrip(_STRIP)
        if len(shorter) < 2 or shorter == base:
            break
        base = shorter
    return base


def name_key(base: str) -> str:
    """A base as a key, or "" when it is too generic to say two files are related."""
    key = _nfkc(base).casefold().strip()
    if len(key) < 2 or (key.isascii() and len(key) < 3) or key.startswith(_UNNAMED) or key.isdigit():
        return ""
    return key


def edition_of(name: str, text: str = ""):
    """(kind, number) for 2026版, 2027, 第3版 or 2nd edition, from the name or else the first lines."""
    stem = _nfkc(os.path.splitext(name)[0])
    for pattern, kind in _EDITION_PATTERNS:
        found = pattern.search(stem)
        if found:
            return kind, _cn_number(found.group(1))
    year = _BARE_YEAR.search(stem)
    if year:
        return "year", int(year.group(1))
    head = [line for line in _nfkc(text).splitlines() if line.strip()][:3]
    for line in head:
        for pattern, kind in _EDITION_PATTERNS:
            found = pattern.search(line)
            if found:
                return kind, _cn_number(found.group(1))
    return None


def is_final_name(name: str) -> bool:
    return bool(_FINAL.search(_nfkc(name)))


_RADICALS = re.compile("[\u2e80-\u2fdf]")


def readable(text) -> str:
    """Text as written, except the radical look-alikes some PDFs use for 大, 文 and the like."""
    return _RADICALS.sub(lambda found: unicodedata.normalize("NFKC", found.group()), str(text or ""))


def paragraphs(text: str) -> list:
    return [line.strip() for line in readable(text).splitlines() if line.strip()]


def clean_text(text: str, boilerplate=frozenset()) -> str:
    """Letters and digits only, without lines every other document carries too."""
    kept = [line for line in paragraphs(text) if line not in boilerplate]
    return re.sub(r"[\W_]+", "", _nfkc("".join(kept)).casefold())[:MAX_TEXT]


def shingles(clean: str) -> set:
    if len(clean) < SHINGLE:
        return set()
    # Python's own string hash: fast, and stable for the life of the process, which is all a cache needs.
    return {hash(clean[i:i + SHINGLE]) for i in range(len(clean) - SHINGLE + 1)}


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    shared = len(a & b)
    return shared / (len(a) + len(b) - shared)


def sketch(values: set):
    """The SKETCH smallest shingle hashes: the whole set for a short text."""
    if len(values) <= SKETCH:
        return frozenset(values), True
    return frozenset(heapq.nsmallest(SKETCH, values)), False


def sketch_similarity(one, other) -> float:
    (a, a_full), (b, b_full) = one, other
    if not a or not b:
        return 0.0
    if a_full and b_full:
        return jaccard(a, b)
    union = heapq.nsmallest(SKETCH, a | b)
    return sum(1 for value in union if value in a and value in b) / len(union)


def changed_chars(old: str, new: str) -> int:
    """How many characters were typed or deleted between two texts, paragraph by paragraph."""
    return diff(old, new)["summary"]["chars"]


def _inline(old: str, new: str):
    """Changed stretches inside a paragraph that was edited rather than replaced."""
    if len(old) + len(new) > 12_000:
        return None
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    if matcher.ratio() < .4:
        return None
    removed, added = [], []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            removed.append((old[i1:i2], False))
            added.append((new[j1:j2], False))
            continue
        if i2 > i1:
            removed.append((old[i1:i2], True))
        if j2 > j1:
            added.append((new[j1:j2], True))
    return removed, added


def diff(old: str, new: str) -> dict:
    """Paragraphs added and removed between two versions, with a summary.

    An edited paragraph shows as removed then added, with the changed stretches
    marked in ``segments`` so the panel can show exactly what moved.
    """
    a, b = paragraphs(old), paragraphs(new)
    entries = []
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            entries.extend({"kind": "same", "text": text} for text in a[i1:i2])
            continue
        olds, news = a[i1:i2], b[j1:j2]
        paired = []
        if tag == "replace" and len(olds) == len(news):
            paired = [_inline(one, other) for one, other in zip(olds, news)]
        if paired and all(paired):
            for one, other, (removed, added) in zip(olds, news, paired):
                entries.append({"kind": "removed", "text": one, "segments": removed})
                entries.append({"kind": "added", "text": other, "segments": added})
        else:
            entries.extend({"kind": "removed", "text": text} for text in olds)
            entries.extend({"kind": "added", "text": text} for text in news)
    summary = {"added": sum(entry["kind"] == "added" for entry in entries),
               "removed": sum(entry["kind"] == "removed" for entry in entries),
               "same": sum(entry["kind"] == "same" for entry in entries)}
    result = {"entries": entries, "summary": summary}
    chars = 0
    for entry in entries:
        if entry["kind"] == "same":
            continue
        if entry.get("segments"):
            chars += sum(len(re.sub(r"\s+", "", text)) for text, changed in entry["segments"] if changed)
        else:
            chars += len(re.sub(r"\s+", "", entry["text"]))
    summary["chars"] = chars
    return result


def file_sha256(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class Version:
    id: int
    name: str
    folder: str
    path: str
    ext: str
    size: int
    mtime: float
    last_used: float = 0.0
    parent: int | None = None
    changed: int | None = None  # Characters changed against the parent.
    similarity: float = 0.0
    edition: tuple | None = None
    old: bool = False  # An earlier edition than another in the family.
    copies: int = 1  # Identical copies in the archive, this one included.
    copy_of: int | None = None  # The earliest identical copy, when this is a repeat.
    final: bool = False  # 终稿 / final in the name.
    why: tuple | None = None  # (kind, similarity) from reason(): why it hangs from its parent.
    lane: int = 0
    row: int = 0


@dataclass
class Family:
    key: str
    title: str
    versions: list = field(default_factory=list)  # Oldest first.

    @property
    def ids(self):
        return [version.id for version in self.versions]

    @property
    def newest(self) -> float:
        return max(version.mtime for version in self.versions)

    @property
    def folders(self) -> int:
        return len({version.folder for version in self.versions})

    @property
    def finals(self) -> int:
        return sum(version.final for version in self.versions)

    @property
    def copies(self) -> int:
        """Files that are byte-for-byte repeats of an earlier one."""
        return sum(version.copy_of is not None for version in self.versions)

    @property
    def lanes(self) -> int:
        return max(version.lane for version in self.versions) + 1

    def version(self, file_id):
        return next((version for version in self.versions if version.id == file_id), None)


class _Union:
    def __init__(self, items):
        self.up = {item: item for item in items}

    def find(self, item):
        while self.up[item] != item:
            self.up[item] = self.up[self.up[item]]
            item = self.up[item]
        return item

    def join(self, one, other):
        one, other = self.find(one), self.find(other)
        if one != other:
            self.up[max(one, other)] = min(one, other)


def _rows(core):
    marks = ",".join("?" * len(VERSIONED_EXTS))
    with core._connect() as db:
        return [dict(row) for row in db.execute(
            f"SELECT id,name,relative_path,path,ext,size,mtime,content_hash,last_used FROM files "
            f"WHERE missing=0 AND lower(ext) IN ({marks}) ORDER BY mtime,id", sorted(VERSIONED_EXTS))]


def signature(core):
    """Changes whenever a document is added, removed, rescanned or saved again."""
    marks = ",".join("?" * len(VERSIONED_EXTS))
    with core._connect() as db:
        row = db.execute(f"SELECT COUNT(*),COALESCE(MAX(indexed_at),0),COALESCE(SUM(mtime),0),COALESCE(SUM(id),0),COALESCE(SUM(size),0) "
                         f"FROM files WHERE missing=0 AND lower(ext) IN ({marks})", sorted(VERSIONED_EXTS)).fetchone()
    return tuple(row)


def _boilerplate(texts: dict, bases: dict) -> frozenset:
    """Lines that turn up across many unrelated documents: a footer, a school's header."""
    seen = defaultdict(set)
    for file_id, text in texts.items():
        for line in set(paragraphs(text)):
            seen[line].add(bases[file_id] or f"#{file_id}")
    return frozenset(line for line, where in seen.items() if len(where) >= BOILERPLATE_BASES)


def _identities(rows, texts):
    """file id -> identity of its bytes, for files that share a size with another."""
    by_size = defaultdict(list)
    for row in rows:
        if row["size"] > 0:
            by_size[row["size"]].append(row)
    found = {}
    for same_size in by_size.values():
        if len(same_size) < 2:
            continue
        for row in same_size:
            identity = row["content_hash"]
            if not identity and row["size"] <= MAX_HASH_BYTES:
                try:
                    identity = file_sha256(row["path"])
                except OSError:
                    identity = ""
            if not identity and texts.get(row["id"], "").strip():
                identity = "text:" + hashlib.sha256(_nfkc(texts[row["id"]]).encode("utf-8")).hexdigest()
            if identity:
                found[row["id"]] = (row["size"], identity)
    return found


def _folder(relative_path: str) -> str:
    folder = os.path.dirname(str(relative_path).replace("\\", "/"))
    return folder


def relation(names_one, names_other) -> str:
    """How two names relate, from the keys made by _name_keys: the first that holds of
    "same_name" (equal once version markers are off), "tag" (equal once a -公司 tag is off),
    "digits" (differ only in numbers that matter) and "text" (unrelated)."""
    strong, loose, skeleton = names_one
    if strong and strong == names_other[0]:
        return "same_name"
    if loose and loose == names_other[1]:
        return "tag"
    if skeleton and skeleton == names_other[2]:
        return "digits"
    return "text"


def bar(kind, same_folder, both_have_text):
    """The similarity a pair must reach to be one document, or None when it never can."""
    if kind == "same_name":
        if same_folder:
            return SAME_FOLDER_SIM if both_have_text else 0.0
        return CROSS_FOLDER_SIM if both_have_text else None
    if not both_have_text:
        return None  # Without text a near name proves nothing.
    if kind == "tag":
        return LOOSE_SIM if same_folder else CROSS_FOLDER_SIM
    if kind == "digits":
        return NEAR_SIM
    return TEXT_SIM


def _name_keys(name):
    strong = name_key(strong_base(name))
    return strong, name_key(loose_base(name)), number_skeleton(strong) if strong else ""


def group(core, rows=None, texts=None, overrides=None):
    """Families of two or more versions, as lists of file ids, with the evidence used.

    overrides is {file id: (action, anchor)} from the person: "split" keeps a file out
    of every family, "join" puts it in the family of anchor. Either way its automatic
    links are ignored. Returns (families, info); info holds what build_family needs.
    """
    rows = _rows(core) if rows is None else rows
    overrides = overrides or {}
    ids = [row["id"] for row in rows]
    texts = core.bodies(ids) if texts is None else texts
    by_id = {row["id"]: row for row in rows}
    names = {row["id"]: _name_keys(row["name"]) for row in rows}
    loose = {file_id: keys[1] for file_id, keys in names.items()}
    boiler = _boilerplate(texts, loose)
    cleaned = {file_id: clean_text(texts.get(file_id, ""), boiler) for file_id in ids}
    sketches = {file_id: sketch(shingles(cleaned[file_id])) for file_id in ids}
    has_text = {file_id: len(cleaned[file_id]) >= MIN_TEXT for file_id in ids}
    union = _Union(ids)
    automatic = [file_id for file_id in ids if file_id not in overrides]

    identities = _identities(rows, texts)
    by_identity = defaultdict(list)
    for file_id in automatic:
        if file_id in identities:
            by_identity[identities[file_id]].append(file_id)
    for same in by_identity.values():
        for other in same[1:]:
            union.join(same[0], other)

    def similar(one, other):
        return sketch_similarity(sketches[one], sketches[other])

    def same_folder(one, other):
        return _folder(by_id[one]["relative_path"]) == _folder(by_id[other]["relative_path"])

    def consider(one, other):
        if union.find(one) == union.find(other):
            return
        need = bar(relation(names[one], names[other]), same_folder(one, other), has_text[one] and has_text[other])
        if need is not None and (need <= 0 or similar(one, other) >= need):
            union.join(one, other)

    for position in range(3):  # Strong name, loose name, then the name with its numbers blanked.
        buckets = defaultdict(list)
        for file_id in automatic:
            if names[file_id][position]:
                buckets[names[file_id][position]].append(file_id)
        for members in buckets.values():
            if 2 <= len(members) <= 400:
                for index, one in enumerate(members):
                    for other in members[index + 1:]:
                        consider(one, other)

    # Text alone, for versions saved under unrelated names. Candidates share a rare sketch value.
    postings = defaultdict(list)
    for file_id in automatic:
        if len(cleaned[file_id]) >= TEXT_ONLY_MIN:
            for value in sketches[file_id][0]:
                postings[value].append(file_id)
    shared = Counter()
    for members in postings.values():
        if 2 <= len(members) <= 60:
            for index, one in enumerate(members):
                for other in members[index + 1:]:
                    shared[(one, other)] += 1
    for (one, other), count in shared.items():
        if count >= 3:
            consider(one, other)

    for file_id, (action, anchor) in overrides.items():
        if action == "join" and file_id in by_id and anchor in by_id:
            union.join(file_id, anchor)

    clusters = defaultdict(list)
    for file_id in ids:
        clusters[union.find(file_id)].append(file_id)
    families = [members for members in clusters.values() if len(members) > 1]
    info = {"sketches": sketches, "identities": identities, "texts": texts, "rows": by_id, "names": names,
            "has_text": has_text, "overrides": overrides}
    return families, info


def reason(one, other, info):
    """Why one sits in its family, against the version it hangs from: (kind, similarity).

    kind is "identical", "same_name", "version_marker" (same name but for version markers),
    "tag", "digits", "text" or "manual".
    """
    similarity = sketch_similarity(info["sketches"][one], info["sketches"][other])
    identities = info["identities"]
    if one in identities and identities.get(one) == identities.get(other):
        return "identical", 1.0
    if info["overrides"].get(one, ("",))[0] == "join":
        return "manual", similarity
    kind = relation(info["names"][one], info["names"][other])
    if kind == "same_name":
        stems = [_nfkc(os.path.splitext(info["rows"][file_id]["name"])[0]).casefold() for file_id in (one, other)]
        kind = "same_name" if stems[0] == stems[1] else "version_marker"
    return kind, similarity


def _title(members, by_id):
    counts = Counter(strong_base(by_id[file_id]["name"]) for file_id in members)
    best = max(counts.items(), key=lambda item: (item[1], -len(item[0])))[0]
    return best


def build_family(members, info) -> Family:
    """Orders a family by saved time and hangs each version from its most similar elder."""
    by_id = info["rows"]
    members = sorted(members, key=lambda file_id: (by_id[file_id]["mtime"], file_id))
    texts, sketches, identities = info["texts"], info["sketches"], info["identities"]

    def alike(one, other):
        return sketch_similarity(sketches[one], sketches[other])
    versions = []
    for file_id in members:
        row = by_id[file_id]
        versions.append(Version(
            id=file_id, name=row["name"], folder=_folder(row["relative_path"]), path=row["path"],
            ext=row["ext"], size=row["size"], mtime=row["mtime"], last_used=row.get("last_used") or 0.0,
            edition=edition_of(row["name"], texts.get(file_id, "")), final=is_final_name(row["name"])))
    stems = {version.id: _nfkc(os.path.splitext(version.name)[0]).casefold() for version in versions}
    for index, version in enumerate(versions):
        same = identities.get(version.id)
        twins = [other for other in versions if same and identities.get(other.id) == same]
        version.copies = max(1, len(twins))
        if index == 0:
            continue
        elders = versions[:index]
        earlier_twin = next((other for other in elders if same and identities.get(other.id) == same), None)
        if earlier_twin is not None:
            version.parent, version.copy_of, version.similarity, version.changed = earlier_twin.id, earlier_twin.id, 1.0, 0
            version.why = ("identical", 1.0)
            continue
        # Most similar text first, then the closer name, then the later save.
        def score(other):
            name = difflib.SequenceMatcher(None, stems[version.id], stems[other.id]).ratio()
            return (round(alike(version.id, other.id), 6), name, other.mtime, other.id)
        parent = max((other for other in elders if other.copy_of is None), key=score, default=None) or max(elders, key=score)
        version.parent = parent.id
        version.similarity = alike(version.id, parent.id)
        version.changed = changed_chars(texts.get(parent.id, ""), texts.get(version.id, ""))
        version.why = reason(version.id, parent.id, info)
    if versions and info["overrides"].get(versions[0].id, ("",))[0] == "join":
        versions[0].why = ("manual", 0.0)
    _mark_editions(versions)
    family = Family(key=f"f{min(members)}", title=_title(members, by_id), versions=versions)
    layout(family)
    return family


def _mark_editions(versions):
    for kind in ("year", "ord"):
        numbers = {version.edition[1] for version in versions if version.edition and version.edition[0] == kind}
        if len(numbers) >= 2:
            newest = max(numbers)
            for version in versions:
                version.old = bool(version.edition and version.edition[0] == kind and version.edition[1] < newest)
            return


def layout(family: Family):
    """Rows by saved time; lanes like a git graph, so a fork takes a new lane.

    Each version continues the lane of its parent when it is that parent's main
    child (the one with the most descendants, a repeat copy never), otherwise it
    starts a branch in the lowest lane free for the rows the branch spans.
    """
    versions = family.versions
    index = {version.id: number for number, version in enumerate(versions)}
    children = defaultdict(list)
    for version in versions:
        version.row = index[version.id]
        if version.parent is not None:
            children[version.parent].append(version)
    size = {}
    for version in reversed(versions):
        size[version.id] = 1 + sum(size[child.id] for child in children[version.id])
    main = {}
    for parent, kids in children.items():
        if kids:
            main[parent] = max(kids, key=lambda kid: (kid.copy_of is None, size[kid.id], -kid.row)).id
    # A chain is a run of main children: it takes one lane from its first row to its last.
    chains = []
    for version in versions:
        if version.parent is not None and main.get(version.parent) == version.id:
            continue
        chain, current = [version], version
        while current.id in main:
            current = next(item for item in versions if item.id == main[current.id])
            chain.append(current)
        start = index[version.parent] + .5 if version.parent is not None else chain[0].row
        chains.append((start, chain[-1].row, chain))
    busy = defaultdict(list)
    for start, end, chain in sorted(chains, key=lambda item: item[0]):
        lane = 0
        while any(not (end < low or start > high) for low, high in busy[lane]):
            lane += 1
        busy[lane].append((start, end))
        for version in chain:
            version.lane = lane
    return family


_cache = {}
_cache_lock = threading.Lock()


def families(core, use_cache=True) -> list:
    """Every family of two or more versions, most versions first. Cached until a document changes."""
    key = str(core.db_path)
    chosen = overrides(core)
    stamp = (signature(core), tuple(sorted(chosen.items())))
    with _cache_lock:
        cached = _cache.get(key)
    if use_cache and cached and cached[0] == stamp:
        return cached[1]
    rows = _rows(core)
    clusters, info = group(core, rows, overrides=chosen)
    found = [build_family(members, info) for members in clusters]
    found.sort(key=lambda family: (-len(family.versions), -family.newest, family.title))
    with _cache_lock:
        _cache[key] = (stamp, found)
    return found


def families_if_cached(core):
    """families(core) when the cache is current, else None. Never rebuilds (that can take seconds)."""
    with _cache_lock:
        cached = _cache.get(str(core.db_path))
    if not cached:
        return None
    stamp = (signature(core), tuple(sorted(overrides(core).items())))
    return cached[1] if cached[0] == stamp else None


def sort_families(found, order="versions"):
    if order == "recent":
        return sorted(found, key=lambda family: (-family.newest, -len(family.versions), family.title))
    return sorted(found, key=lambda family: (-len(family.versions), -family.newest, family.title))


def filter_families(found, query):
    """Families whose title, a version's name or a folder holds every word of the query."""
    words = [_nfkc(word).casefold() for word in str(query or "").split()]
    if not words:
        return list(found)
    kept = []
    for family in found:
        haystack = " ".join([family.title, *(version.name for version in family.versions),
                             *(version.folder for version in family.versions)])
        haystack = _nfkc(haystack).casefold()
        if all(word in haystack for word in words):
            kept.append(family)
    return kept


# Marks ---------------------------------------------------------------------

def ensure_schema(core):
    with core._write_lock, core._connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS study_versions_marks (
                file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
                label TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                size INTEGER NOT NULL,
                mtime REAL NOT NULL,
                marked_at REAL NOT NULL,
                path TEXT NOT NULL DEFAULT ''
            )""")
        db.execute("""
            CREATE TABLE IF NOT EXISTS study_versions_overrides (
                file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
                action TEXT NOT NULL,
                anchor INTEGER REFERENCES files(id) ON DELETE CASCADE,
                at REAL NOT NULL
            )""")
        db.execute("""
            CREATE TABLE IF NOT EXISTS study_versions_names (
                name TEXT PRIMARY KEY,
                used_at REAL NOT NULL
            )""")


def marks(core) -> dict:
    ensure_schema(core)
    with core._connect() as db:
        return {row["file_id"]: dict(row) for row in db.execute("SELECT * FROM study_versions_marks")}


def mark(core, file_id, label, family_ids=(), now=None) -> dict:
    """Marks a version and records the SHA-256 of its bytes and the time.

    label is one of LABELS or custom_label(name). One version per label in a family:
    marking another as current takes the label off the last. A custom name is remembered.
    """
    if is_custom(label):
        label = custom_label(label[len(CUSTOM):])
    elif label not in LABELS:
        raise ValueError(label)
    ensure_schema(core)
    row = core.get_file(file_id)
    if not row:
        raise ValueError(file_id)
    digest = file_sha256(row["path"])
    stat = os.stat(row["path"])
    record = {"file_id": int(file_id), "label": label, "sha256": digest, "size": stat.st_size,
              "mtime": stat.st_mtime, "marked_at": time.time() if now is None else now, "path": row["path"]}
    others = [int(other) for other in family_ids if int(other) != int(file_id)]
    with core._write_lock, core._connect() as db:
        if others:
            db.execute(f"DELETE FROM study_versions_marks WHERE label=? AND file_id IN ({','.join('?' * len(others))})", [label, *others])
        db.execute("INSERT OR REPLACE INTO study_versions_marks(file_id,label,sha256,size,mtime,marked_at,path) VALUES(?,?,?,?,?,?,?)",
                   tuple(record.values()))
        if is_custom(label):
            _remember(db, mark_text(label), record["marked_at"])
    return record


# Corrections -------------------------------------------------------------

def overrides(core) -> dict:
    """{file id: (action, anchor)}: what the person said about a file's family. Survives rescans."""
    try:
        with core._connect() as db:
            return {row["file_id"]: (row["action"], row["anchor"]) for row in db.execute(
                "SELECT file_id,action,anchor FROM study_versions_overrides")}
    except sqlite3.OperationalError:  # Not created yet: nothing was ever corrected.
        return {}


def _override(core, file_id, action, anchor=None, now=None):
    ensure_schema(core)
    with core._write_lock, core._connect() as db:
        db.execute("INSERT OR REPLACE INTO study_versions_overrides(file_id,action,anchor,at) VALUES(?,?,?,?)",
                   (int(file_id), action, None if anchor is None else int(anchor), time.time() if now is None else now))


def split(core, file_id, now=None):
    """「不是同一份」: the file leaves its family and is never grouped automatically again."""
    _override(core, file_id, "split", None, now)


def join(core, file_id, anchor_id, now=None):
    """「和这一族是同一份」: the file joins the family that anchor_id is in, whatever its name or text."""
    if int(file_id) == int(anchor_id):
        raise ValueError("A file cannot join itself.")
    _override(core, file_id, "join", anchor_id, now)


def clear_override(core, file_id):
    """Back to automatic grouping for this file."""
    ensure_schema(core)
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_versions_overrides WHERE file_id=?", (int(file_id),))


def file_id_for_path(core, path):
    """The archive's id for a file on disk, as dropped from Explorer or Finder, or None."""
    key = os.path.normcase(os.path.abspath(str(path)))
    with core._connect() as db:
        row = db.execute("SELECT id FROM files WHERE path_key=? AND missing=0", (key,)).fetchone()
    return row["id"] if row else None


def clean_mark_name(name) -> str:
    """A name someone typed for a mark: trimmed, single spaces, at most MAX_MARK_NAME characters."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(name or ""))).strip()[:MAX_MARK_NAME].strip()


def custom_label(name) -> str:
    name = clean_mark_name(name)
    if not name:
        raise ValueError("A mark needs a name.")
    return CUSTOM + name


def is_custom(label) -> bool:
    return str(label).startswith(CUSTOM)


def mark_text(label, names=None) -> str:
    """What a mark says: a built-in's wording from names, or the person's own words."""
    if is_custom(label):
        return label[len(CUSTOM):]
    return (names or {}).get(label, label)


# Built-in marks keep their colour; a named one gets one from the playful set, the same
# every time and on every computer, because it comes from the name itself.
MARK_COLORS = {"review": theme.DARK["FUN_RED"], "submitted": theme.DARK["FUN_GOLD"], "current": theme.DARK["FUN_SKY"]}
CUSTOM_COLORS = (theme.DARK["FUN_GOLD"], theme.DARK["FUN_SKY"], theme.DARK["FUN_PINK"], theme.DARK["FUN_VIOLET"])


def mark_color(label) -> str:
    """In the current palette, so a mark reads on dark and on light alike."""
    if label in MARK_COLORS:
        return theme.fun(MARK_COLORS[label])
    return theme.fun(CUSTOM_COLORS[zlib.crc32(mark_text(label).casefold().encode("utf-8")) % len(CUSTOM_COLORS)])


def _remember(db, name, now):
    db.execute("INSERT INTO study_versions_names(name,used_at) VALUES(?,?) "
               "ON CONFLICT(name) DO UPDATE SET used_at=excluded.used_at", (name, now))


def mark_names(core) -> list:
    """Mark names the person made up before, most recently used first, to offer again."""
    ensure_schema(core)
    with core._connect() as db:
        return [row["name"] for row in db.execute("SELECT name FROM study_versions_names ORDER BY used_at DESC, name")]


def remember_mark_name(core, name, now=None) -> str:
    name = clean_mark_name(name)
    if not name:
        raise ValueError("A mark needs a name.")
    ensure_schema(core)
    with core._write_lock, core._connect() as db:
        _remember(db, name, time.time() if now is None else now)
    return name


def forget_mark_name(core, name):
    """Takes a name off the list offered next time. Versions already marked with it keep their mark."""
    ensure_schema(core)
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_versions_names WHERE name=?", (clean_mark_name(name),))


def unmark(core, file_id):
    ensure_schema(core)
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_versions_marks WHERE file_id=?", (int(file_id),))


def check(record: dict, path=None) -> str:
    """"same" when the bytes still hash to what was recorded, "changed" or "missing" otherwise."""
    path = path or record["path"]
    try:
        return "same" if file_sha256(path) == record["sha256"] else "changed"
    except OSError:
        return "missing"


def mark_states(core) -> dict:
    """Each mark with its check, read again from disk. Run off the interface thread."""
    found = marks(core)
    paths = {}
    if found:
        with core._connect() as db:
            ids = list(found)
            paths = {row["id"]: row["path"] for row in db.execute(
                f"SELECT id,path FROM files WHERE id IN ({','.join('?' * len(ids))})", ids)}
    for file_id, record in found.items():
        record["state"] = check(record, paths.get(file_id))
    return found


# Timeline export -----------------------------------------------------------

HEADERS = ("File name", "Folder path", "Saved at", "Size in bytes", "SHA-256", "Version mark", "Characters changed vs parent", "Parent version")


def timeline_rows(family: Family, marked=None, mark_names=None, hashes=None):
    """One row per version, oldest first: what a person attaches to an AI-use statement."""
    marked = marked or {}
    mark_names = mark_names or {}
    by_id = {version.id: version for version in family.versions}
    rows = []
    for version in family.versions:
        digest = (hashes or {}).get(version.id)
        if digest is None:
            try:
                digest = file_sha256(version.path)
            except OSError:
                digest = ""
        record = marked.get(version.id)
        label = mark_text(record["label"], mark_names) if record else ""
        rows.append([
            version.name, version.folder or "/", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(version.mtime)),
            version.size, digest, label, "" if version.changed is None else version.changed,
            by_id[version.parent].name if version.parent in by_id else "",
        ])
    return rows


def _free_path(folder: Path, filename: str) -> Path:
    target = folder / filename
    stem, suffix = os.path.splitext(filename)
    number = 2
    while target.exists():
        target = folder / f"{stem} ({number}){suffix}"
        number += 1
    return target


def export_timeline(family: Family, folder, filename=None, headers=HEADERS, marked=None, mark_names=None) -> Path:
    """Writes the timeline as CSV into a folder the person picked. Never overwrites a file."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r'[\\/:*?"<>|]+', "_", family.title).strip() or "versions"
    filename = filename or f"{safe} timeline {time.strftime('%Y-%m-%d')}.csv"
    target = _free_path(folder, re.sub(r'[\\/:*?"<>|]+', "_", filename))
    with open(target, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(list(headers))
        writer.writerows(timeline_rows(family, marked, mark_names))
    return target
