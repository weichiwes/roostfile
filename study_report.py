"""The year in files: what came in over a term or a year, and what is just gathering dust.

Everything here is worked out from the archive's file rows alone (sizes, saved
times, folders, recent use). No file is opened and nothing is changed, so a
report over a few thousand files takes a moment and can be rebuilt on every
visit. There is no Qt here, so the same numbers can be shown on other platforms.

Saved times are read in local time, because "2 a.m." means the clock on the
wall of the person who stayed up.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
import os
import re
import time

from core import _UNNAMED, _VERSION_TAIL, VERSIONED_EXTS, _normal

PERIODS = ("term", "year", "all")
LATE_HOURS = range(0, 5)  # 0:00 to 4:59.

# Badge thresholds, kept here so tests and the wording agree.
HOARDER_OPENED = .10
HOARDER_MIN_FILES = 20
NIGHT_MIN_SAVES = 5
FINALS_MIN_VERSIONS = 5
COPY_MIN_EXTRA = 3
CHAT_SHARE = .40
CHAT_MIN_FILES = 5
RESUME_MIN = 3
READER_OPENED = .50
READER_MIN_FILES = 10
PDF_SHARE = .60
WEEKEND_SHARE = .40
SHARE_MIN_FILES = 10
BIG_FILE = 1024 ** 3

# Folders that a chat app downloads into. Matched anywhere in the path, case-insensitively.
CHAT_FOLDERS = ("wechat files", "xwechat_files", "tencent files", "wxwork files", "com.tencent.xinwechat", "com.tencent.qq")
CHAT_SOURCE = "From WeChat/QQ"

# Kinds of file, by extension, in the order the report lists them.
TYPE_GROUPS = (
    ("PDFs", {".pdf"}),
    ("Documents", {".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".pages", ".wps", ".tex", ".epub", ".caj", ".mobi"}),
    ("Slides", {".ppt", ".pptx", ".key", ".odp", ".dps"}),
    ("Spreadsheets", {".xls", ".xlsx", ".csv", ".numbers", ".ods", ".et"}),
    ("Images", {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".bmp", ".svg", ".tif", ".tiff"}),
    ("Audio & video", {".mp3", ".m4a", ".wav", ".flac", ".aac", ".mp4", ".mov", ".mkv", ".avi", ".webm"}),
    ("Archives", {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"}),
)
OTHER_TYPE = "Other"
TYPE_ORDER = tuple(name for name, _ in TYPE_GROUPS) + (OTHER_TYPE,)

_COPY_TAIL = re.compile(r"(?:\s*[(（]\d+[)）]|[\s_\-]*(?:副本|拷贝)(?:\s*[(（]?\d+[)）]?)?|[\s_\-]+copy(?:\s*\d+)?|\s*-\s*copy)$", re.IGNORECASE)
# On top of the archive's own version words: the ones theses collect.
_MORE_TAIL = re.compile(r"[\s_\-.]*(?:(?:导师|老师)改\d*|改\d+|第\d+版|终版|最终|二稿|三稿|再改|修改稿|v\d+)$", re.IGNORECASE)
_RESUME = re.compile(r"简历|resume|\bcv\b", re.IGNORECASE)


def size_text(n) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else (f"{n:.0f} {unit}" if n >= 10 else f"{n:.1f} {unit}")
        n /= 1024
    return ""


def type_of(ext) -> str:
    ext = str(ext or "").lower()
    for name, exts in TYPE_GROUPS:
        if ext in exts:
            return name
    return OTHER_TYPE


def _local(moment, tz=None) -> datetime:
    return datetime.fromtimestamp(moment, tz)


def period_start(period, now=None, tz=None) -> float:
    """The first moment of a period. A term starts on 1 September or 1 February, whichever came last."""
    now = time.time() if now is None else now
    today = _local(now, tz)
    if period == "all":
        return 0.0
    if period == "year":
        start = today.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        autumn = today.replace(month=9, day=1, hour=0, minute=0, second=0, microsecond=0)
        spring = today.replace(month=2, day=1, hour=0, minute=0, second=0, microsecond=0)
        if today >= autumn:
            start = autumn
        elif today >= spring:
            start = spring
        else:
            start = autumn.replace(year=today.year - 1)
    return start.timestamp()


def is_chat_path(relative_path) -> bool:
    parts = [_normal(part) for part in re.split(r"[\\/]", str(relative_path or "")) if part]
    return any(part in CHAT_FOLDERS for part in parts[:-1])


def source_of(row) -> str:
    """Where a file came from: a chat app's download folder, or the top folder it sits in."""
    relative = str(row.get("relative_path") or row.get("name") or "")
    # The added folder may itself be WeChat's (…\WeChat Files\wxid…\FileStorage\File): then only the full path says so.
    if is_chat_path(relative) or is_chat_path(row.get("path") or row.get("source_path") and f"{row['source_path']}/x" or ""):
        return CHAT_SOURCE
    parts = [part for part in re.split(r"[\\/]", relative) if part]
    if len(parts) > 1:
        return parts[0]
    return os.path.basename(str(row.get("source_path") or "").rstrip("\\/")) or "."


def folder_of(row) -> str:
    relative = str(row.get("relative_path") or "")
    head = re.split(r"[\\/](?=[^\\/]*$)", relative)
    return head[0] if len(head) > 1 else ""


def copy_base(name) -> str:
    """A name without the marks a second copy picks up: (1), 副本, copy."""
    stem, ext = os.path.splitext(str(name))
    base = _normal(stem).strip()
    shorter = _COPY_TAIL.sub("", base)
    while shorter != base:
        base, shorter = shorter, _COPY_TAIL.sub("", shorter).strip()
    return base.strip(" _-.")


def family_core(name) -> str:
    """The document a save belongs to, without 终稿, 最新, 导师改2 and the like. Empty for unnamed files."""
    stem, ext = os.path.splitext(str(name))
    if ext.lower() not in VERSIONED_EXTS:
        return ""
    family = _normal(stem)
    while True:
        shorter = _MORE_TAIL.sub("", _VERSION_TAIL.sub("", family)).strip(" _-.")
        if shorter == family or not shorter:
            break
        family = shorter
    if len(family) < 2 or family.startswith(_UNNAMED):
        return ""
    return family + ext.lower()


def load_rows(core) -> list[dict]:
    """Every file that is still there, without bodies. One query, cached by the caller."""
    with core._connect() as db:
        sources = {row["id"]: row["path"] for row in db.execute("SELECT id,path FROM sources")}
        rows = [dict(row) for row in db.execute(
            "SELECT id,source_id,path,relative_path,name,ext,kind,size,mtime,content_hash,version_key,last_used,indexed_at"
            " FROM files WHERE missing=0")]
    for row in rows:
        row["source_path"] = sources.get(row["source_id"], "")
    return rows


def saved_at(row) -> float:
    return float(row.get("mtime") or row.get("indexed_at") or 0)


def duplicate_groups(rows) -> list[dict]:
    """Copies of one file. The same content hash is certain; without one, the same size and a matching name.

    A name matches when it is the same once (1) or 副本 is taken off, or when one
    is the start of the other (肖四 and 肖四_2026版) at exactly the same size.
    """
    groups = []
    by_hash = defaultdict(list)
    unhashed = defaultdict(list)
    for row in rows:
        if int(row.get("size") or 0) <= 0:
            continue
        if row.get("content_hash"):
            by_hash[row["content_hash"]].append(row)
        else:
            unhashed[(int(row["size"]), str(row.get("ext") or "").lower())].append(row)
    for copies in by_hash.values():
        if len(copies) > 1:
            groups.append(("hash", copies))
    for (size, _), bucket in unhashed.items():
        if len(bucket) < 2:
            continue
        clusters = []  # [root base, rows]
        for row in sorted(bucket, key=lambda row: (len(copy_base(row["name"])), saved_at(row))):
            base = copy_base(row["name"])
            for cluster in clusters:
                root = cluster[0]
                if base == root or (size >= 1024 and len(root) >= 2 and base.startswith(root)):
                    cluster[1].append(row)
                    break
            else:
                clusters.append([base, [row]])
        groups += [("name", members) for _, members in clusters if len(members) > 1]
    found = []
    for by, copies in groups:
        copies = sorted(copies, key=lambda row: (saved_at(row), row["id"]))
        size = int(copies[0]["size"])
        found.append({"by": by, "size": size, "copies": copies, "extra": len(copies) - 1, "wasted": size * (len(copies) - 1),
                      "name": copies[0]["name"]})
    return sorted(found, key=lambda group: (-group["wasted"], group["name"]))


def families(rows) -> list[dict]:
    """Saves of one document, largest first: the archive's own version families, and the same name across folders."""
    keyed = defaultdict(list)
    named = defaultdict(list)
    for row in rows:
        if row.get("version_key"):
            keyed[row["version_key"]].append(row)
        core_name = family_core(row["name"])
        if core_name:
            named[core_name].append(row)
    found = [members for members in [*keyed.values(), *named.values()] if len(members) > 1]
    result = []
    for members in found:
        members = sorted(members, key=lambda row: (saved_at(row), row["id"]))
        result.append({"count": len(members), "files": members, "latest": members[-1], "name": members[-1]["name"]})
    return sorted(result, key=lambda family: (-family["count"], -saved_at(family["latest"])))


def _ratio(part, whole):
    return part / whole if whole else 0.0


def build_report(rows, period="term", now=None, tz=None) -> dict:
    """All the numbers for one period. rows come from load_rows."""
    now = time.time() if now is None else now
    start = period_start(period, now, tz)
    inside = [row for row in rows if start <= saved_at(row) <= now + 86400]
    if period == "all" and inside:
        start = min(saved_at(row) for row in inside)
    report = {"period": period, "start": start, "now": now, "count": len(inside), "size": sum(int(row.get("size") or 0) for row in inside)}

    types = defaultdict(lambda: [0, 0])
    for row in inside:
        entry = types[type_of(row.get("ext"))]
        entry[0] += 1
        entry[1] += int(row.get("size") or 0)
    report["types"] = [{"type": name, "count": types[name][0], "size": types[name][1]} for name in TYPE_ORDER if name in types]
    report["types"].sort(key=lambda item: -item["count"])

    sources = Counter(source_of(row) for row in inside)
    report["sources"] = [{"source": name, "count": count, "chat": name == CHAT_SOURCE} for name, count in sources.most_common()]
    report["chat_count"] = sources.get(CHAT_SOURCE, 0)
    report["chat_share"] = _ratio(report["chat_count"], len(inside))
    report["folder_count"] = len([name for name in sources if name != CHAT_SOURCE])

    hours = [0] * 24
    late = []
    days = Counter()
    weekend = 0
    for row in inside:
        moment = _local(saved_at(row), tz)
        hours[moment.hour] += 1
        days[moment.date()] += 1
        weekend += moment.weekday() >= 5
        if moment.hour in LATE_HOURS:
            late.append((moment, row))
    report["hours"] = hours
    report["late_count"] = len(late)
    report["weekend_share"] = _ratio(weekend, len(inside))
    if late:
        latest_moment, latest_row = max(late, key=lambda item: (item[0].hour, item[0].minute, item[0].second, item[0]))
        report["late_latest"] = {"row": latest_row, "time": latest_moment.strftime("%H:%M"), "date": latest_moment.date().isoformat()}
        report["late_hour"] = Counter(moment.hour for moment, _ in late).most_common(1)[0][0]
    else:
        report["late_latest"] = None
        report["late_hour"] = None

    if days:
        day, count = max(days.items(), key=lambda item: (item[1], item[0]))
        report["busiest"] = {"date": day.isoformat(), "count": count, "weekday": day.weekday()}
    else:
        report["busiest"] = None

    family_list = families(inside)
    report["family"] = family_list[0] if family_list else None

    opened = [row for row in inside if float(row.get("last_used") or 0) > 0]
    report["opened_count"] = len(opened)
    report["opened_size"] = sum(int(row.get("size") or 0) for row in opened)
    report["opened_share"] = _ratio(len(opened), len(inside))
    report["opened_size_share"] = _ratio(report["opened_size"], report["size"])

    report["biggest"] = max(inside, key=lambda row: (int(row.get("size") or 0), saved_at(row))) if inside else None
    sizes = sorted(int(row.get("size") or 0) for row in inside)
    report["median_size"] = sizes[len(sizes) // 2] if sizes else 0

    ids = {row["id"] for row in inside}
    report["duplicates"] = [group for group in duplicate_groups(rows) if any(row["id"] in ids for row in group["copies"])]
    report["duplicate_extra"] = sum(group["extra"] for group in report["duplicates"])
    report["duplicate_wasted"] = sum(group["wasted"] for group in report["duplicates"])

    report["resume_count"] = sum(1 for row in inside if _RESUME.search(str(row.get("name") or "")))
    report["pdf_share"] = _ratio(types["PDFs"][0] if "PDFs" in types else 0, len(inside))
    report["shelf"] = shelf_books(inside)
    report["badges"] = badges(report)
    return report


def shelf_books(rows, limit=96) -> list[dict]:
    """Book spines for the shelf, oldest first. Above the limit, every opened file stays and the rest are sampled evenly."""
    rows = sorted(rows, key=lambda row: (saved_at(row), row["id"]))
    if len(rows) > limit:
        opened = [row for row in rows if float(row.get("last_used") or 0) > 0][:limit // 2]
        rest = [row for row in rows if float(row.get("last_used") or 0) <= 0]
        room = limit - len(opened)
        step = len(rest) / room if room else 0
        sampled = [rest[int(index * step)] for index in range(room)] if room else []
        rows = sorted([*opened, *sampled], key=lambda row: (saved_at(row), row["id"]))
    return [{"id": row["id"], "size": int(row.get("size") or 0), "type": type_of(row.get("ext")), "opened": float(row.get("last_used") or 0) > 0,
             "name": row["name"]} for row in rows]


def badges(report) -> list[dict]:
    """Funny titles earned by the numbers. Each says why, once without names (for sharing) and once with them."""
    earned = []

    def give(key, title, reason, named=None, color="gold", **values):
        earned.append({"key": key, "title": title, "reason": reason, "reason_named": named or reason, "values": values, "color": color})

    count = report["count"]
    if count >= HOARDER_MIN_FILES and report["opened_share"] < HOARDER_OPENED:
        give("hoarder", "Master hoarder", "Opened only {opened} of {count} files", color="gold", opened=report["opened_count"], count=count)
    if report["late_count"] >= NIGHT_MIN_SAVES:
        give("night", "Night warrior", "Saved {count} times between midnight and 5 a.m.", color="violet", count=report["late_count"])
    family = report.get("family")
    if family and family["count"] >= FINALS_MIN_VERSIONS:
        give("finals", "Final-version collector", "One document saved in {count} versions", "{name}: {count} versions", color="red",
             count=family["count"], name=family["name"])
    if report["duplicate_extra"] >= COPY_MIN_EXTRA:
        give("copies", "Copy-paste hero", "{count} extra copies taking up {size}", color="sky",
             count=report["duplicate_extra"], size=size_text(report["duplicate_wasted"]))
    if report["chat_count"] >= CHAT_MIN_FILES and report["chat_share"] >= CHAT_SHARE:
        give("chat", "WeChat courier", "{percent}% of your files came from WeChat/QQ", color="accent", percent=round(report["chat_share"] * 100))
    if report["resume_count"] >= RESUME_MIN:
        give("resume", "Sends résumés everywhere", "{count} résumés and counting", color="pink", count=report["resume_count"])
    if count >= READER_MIN_FILES and report["opened_share"] >= READER_OPENED:
        give("reader", "Actually reads them", "Opened {percent}% of what came in", color="accent", percent=round(report["opened_share"] * 100))
    if count >= SHARE_MIN_FILES and report["pdf_share"] >= PDF_SHARE:
        give("pdf", "PDF collector", "{percent}% of your files are PDFs", color="red", percent=round(report["pdf_share"] * 100))
    if count >= SHARE_MIN_FILES and report["weekend_share"] >= WEEKEND_SHARE:
        give("weekend", "Open on weekends", "{percent}% saved on a Saturday or Sunday", color="sky", percent=round(report["weekend_share"] * 100))
    biggest = report.get("biggest")
    if biggest and int(biggest.get("size") or 0) >= BIG_FILE:
        give("big", "Keeper of huge files", "The biggest one is {size}", "{name} is {size}", color="violet",
             size=size_text(biggest["size"]), name=biggest["name"])
    if not earned and count:
        give("calm", "Calm archivist", "No hoarding, no all-nighters, no copies", color="accent")
    return earned


def badge_reason(badge, named=False) -> str:
    """The English reason with its numbers, for tests and logs. The page translates the template first."""
    return (badge["reason_named"] if named else badge["reason"]).format(**badge["values"])
