"""Checklists: the fixed set of documents a review, an application or an exam asks for.

A list is made from a template (or blank), each item is one document to hand in,
and the person fills an item with files from the archive. Likely files are
suggested from names, folders and the words in them, with the reason shown, but
nothing is filled until the person picks it. Validity dates in a file ("报告有效期至
2026年12月20日") are read so a report that runs out before the deadline is
flagged. Exports are new copies, renamed by item; originals are never touched.

No Qt here, so the logic can be tested alone and reused on other platforms.
Labels are English source text; the page translates them.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import time
import unicodedata
from pathlib import Path

# ---------------------------------------------------------------------------
# Templates. Labels and titles are English; words_checklist.py has the Chinese.
# Keywords are matched against names, folders, tags and the words in a file,
# in both languages. "needs" are words the right file usually shows (a stamp
# on a transcript); "patterns" are regular expressions tried on file names.

_ID_CARD = {"label": "ID card, both sides", "keywords": ["身份证", "居民身份证", "身份证正面", "身份证反面", "ID card", "identity card"]}
_TICKET = {"label": "Admission ticket", "keywords": ["准考证", "笔试准考证", "admission ticket", "exam ticket"]}
_PHOTO = {"label": "ID photo", "keywords": ["证件照", "照片", "一寸", "二寸", "蓝底", "白底", "photo"]}
_CHSI = {"label": "CHSI record / online verification report",
         "keywords": ["学信网", "备案表", "在线验证", "学籍", "学历电子注册", "CHSI", "verification report"]}
_ENROLMENT = {"label": "Proof of enrolment", "keywords": ["在读证明", "在校证明", "学籍证明", "就业推荐表", "enrolment", "enrollment"]}
_TRANSCRIPT = {"label": "Transcript (stamped)", "keywords": ["成绩单", "本科成绩", "成绩表", "transcript"],
               "needs": ["盖章", "公章", "教务处", "stamp", "seal"]}
_CET = {"label": "CET-4/6 score report", "keywords": ["四六级", "六级成绩", "四级成绩", "成绩报告单", "CET"]}
_FORM = {"label": "Application form", "keywords": ["报名表", "报名登记表", "登记表", "资格审查表", "application form"]}
_RESUME = {"label": "Résumé", "keywords": ["简历", "个人简历", "resume", "résumé"]}
_AWARDS = {"label": "Award certificates", "keywords": ["获奖", "奖状", "荣誉证书", "获奖证书", "竞赛", "award"]}
_INTERNSHIP = {"label": "Internship certificate", "keywords": ["实习证明", "实习鉴定", "internship certificate", "proof of internship"]}
_PRELIM = {"label": "Preliminary exam score report", "keywords": ["初试成绩", "考研成绩", "初试成绩单", "成绩查询", "preliminary score"]}
_THESIS = {"label": "Thesis, review version", "keywords": ["送审", "论文终稿", "终稿", "论文", "thesis"]}
_PLAGIARISM = {"label": "Plagiarism check report", "keywords": ["查重", "复制比", "相似度", "检测报告", "plagiarism", "similarity report"]}
_AIGC = {"label": "AIGC detection report", "keywords": ["AIGC", "AI 检测", "AI 生成", "AI detection", "AI generated"]}
_AI_STATEMENT = {"label": "AI use statement", "keywords": ["AI 使用声明", "使用声明", "AI 声明", "AI statement", "AI use"]}
_DEGREE_FORM = {"label": "Degree application form", "keywords": ["学位申请", "申请书", "申请表", "degree application"]}
_SLIDES = {"label": "Lecture slides", "keywords": ["课件", "讲义", "课堂", "ppt", "slides", "lecture"],
           "patterns": [r"第\s*\d+\s*[周章讲节课]", r"(?:week|lecture|chapter|ch)\s*\d+"]}
_PAST_PAPERS = {"label": "Past papers", "keywords": ["往年卷", "往年试卷", "期末卷", "试卷", "真题", "A卷", "B卷", "past paper", "past exam", "exam paper"]}
_SCOPE = {"label": "Exam scope", "keywords": ["复习范围", "考试范围", "复习提纲", "考点", "重点", "syllabus", "review guide", "exam scope"]}
_NOTES = {"label": "Notes", "keywords": ["笔记", "整理", "notes"]}

TEMPLATES = {
    "civil_review": {"title": "Civil service qualification review", "blurb": "For the document check after the written exam",
                     "items": [_ID_CARD, _TICKET, _PHOTO, _CHSI, _ENROLMENT, _TRANSCRIPT, _CET, _FORM]},
    "job_kit": {"title": "Online application kit", "blurb": "Résumé, certificates and proofs for online applications",
                "items": [_RESUME, _PHOTO, _ID_CARD, _TRANSCRIPT, _CET, _AWARDS, _INTERNSHIP, _CHSI]},
    "kaoyan_retest": {"title": "Postgraduate retest or transfer", "blurb": "What a retest or a transfer usually asks for",
                      "items": [_ID_CARD, _TICKET, _PRELIM, _CHSI, _TRANSCRIPT, _CET, _AWARDS, _RESUME, _ENROLMENT]},
    "degree": {"title": "Degree application", "blurb": "The thesis, its checks and the declarations",
               "items": [_THESIS, _PLAGIARISM, _AIGC, _AI_STATEMENT, _DEGREE_FORM, _TRANSCRIPT, _PHOTO]},
    "course_pack": {"title": "Course review pack", "blurb": "Slides, past papers and the exam scope for one course",
                    "items": [_SLIDES, _PAST_PAPERS, _SCOPE, _NOTES], "asks_course": True},
    "blank": {"title": "New list", "name": "Blank list", "blurb": "Add your own items", "items": []},
}


def template_name(key):
    """What a template is called on its tile and in the menu."""
    spec = TEMPLATES[key]
    return spec.get("name", spec["title"])


TEMPLATE_ORDER = ("civil_review", "job_kit", "kaoyan_retest", "degree", "course_pack", "blank")

SCHEMA = """
CREATE TABLE IF NOT EXISTS study_checklist_lists (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    title_custom INTEGER NOT NULL DEFAULT 0,
    template TEXT NOT NULL DEFAULT 'blank',
    course TEXT NOT NULL DEFAULT '',
    deadline TEXT NOT NULL DEFAULT '',
    prefix TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    completed_at REAL
);
CREATE TABLE IF NOT EXISTS study_checklist_items (
    id INTEGER PRIMARY KEY,
    list_id INTEGER NOT NULL REFERENCES study_checklist_lists(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    label_custom INTEGER NOT NULL DEFAULT 0,
    keywords TEXT NOT NULL DEFAULT '[]',
    needs TEXT NOT NULL DEFAULT '[]',
    patterns TEXT NOT NULL DEFAULT '[]',
    position INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS study_checklist_items_list ON study_checklist_items(list_id, position);
CREATE TABLE IF NOT EXISTS study_checklist_files (
    item_id INTEGER NOT NULL REFERENCES study_checklist_items(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    added_at REAL NOT NULL,
    PRIMARY KEY (item_id, file_id)
);
CREATE INDEX IF NOT EXISTS study_checklist_files_file ON study_checklist_files(file_id);
CREATE TABLE IF NOT EXISTS study_checklist_dismissed (
    item_id INTEGER NOT NULL REFERENCES study_checklist_items(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, file_id)
);
"""

_ready = set()


def ensure_schema(core):
    key = str(core.db_path)
    if key in _ready:
        return
    with core._write_lock, core._connect() as db:
        db.executescript(SCHEMA)
    _ready.add(key)


# ---------------------------------------------------------------------------
# Lists and items

def _decode(row):
    item = dict(row)
    for key in ("keywords", "needs", "patterns"):
        if key in item:
            try:
                item[key] = json.loads(item[key] or "[]")
            except ValueError:
                item[key] = []
    return item


def create_list(core, template="blank", title=None, course="", deadline=None):
    """A new list from a template. A title passed in is the person's own; otherwise the template's is used."""
    ensure_schema(core)
    spec = TEMPLATES.get(template, TEMPLATES["blank"])
    course = (course or "").strip()
    now = time.time()
    with core._write_lock, core._connect() as db:
        position = db.execute("SELECT COALESCE(MAX(position),0)+1 FROM study_checklist_lists").fetchone()[0]
        cursor = db.execute(
            "INSERT INTO study_checklist_lists(title,title_custom,template,course,deadline,position,created_at) VALUES(?,?,?,?,?,?,?)",
            (title or spec["title"], 1 if title else 0, template if template in TEMPLATES else "blank", course, _iso(deadline), position, now))
        list_id = cursor.lastrowid
        for index, entry in enumerate(spec["items"], 1):
            db.execute(
                "INSERT INTO study_checklist_items(list_id,label,label_custom,keywords,needs,patterns,position,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (list_id, entry["label"], 0, json.dumps(entry.get("keywords", []), ensure_ascii=False),
                 json.dumps(entry.get("needs", []), ensure_ascii=False), json.dumps(entry.get("patterns", []), ensure_ascii=False), index, now))
    return list_id


def lists(core):
    """Every list with its progress, in the order they were made."""
    ensure_schema(core)
    with core._connect() as db:
        rows = db.execute(
            "SELECT l.*,"
            " (SELECT COUNT(*) FROM study_checklist_items i WHERE i.list_id=l.id) AS total,"
            " (SELECT COUNT(*) FROM study_checklist_items i WHERE i.list_id=l.id"
            "   AND EXISTS (SELECT 1 FROM study_checklist_files a WHERE a.item_id=i.id)) AS done"
            " FROM study_checklist_lists l ORDER BY l.position, l.id").fetchall()
    return [dict(row) for row in rows]


def get_list(core, list_id):
    """A list with its items, each with the files filling it (full rows, missing ones flagged)."""
    ensure_schema(core)
    with core._connect() as db:
        head = db.execute("SELECT * FROM study_checklist_lists WHERE id=?", (int(list_id),)).fetchone()
        if head is None:
            return None
        items = [_decode(row) for row in db.execute(
            "SELECT * FROM study_checklist_items WHERE list_id=? ORDER BY position, id", (int(list_id),))]
        links = db.execute(
            "SELECT a.item_id,a.file_id FROM study_checklist_files a JOIN study_checklist_items i ON i.id=a.item_id"
            " WHERE i.list_id=? ORDER BY a.added_at, a.file_id", (int(list_id),)).fetchall()
        dismissed = db.execute(
            "SELECT d.item_id,d.file_id FROM study_checklist_dismissed d JOIN study_checklist_items i ON i.id=d.item_id"
            " WHERE i.list_id=?", (int(list_id),)).fetchall()
    result = dict(head)
    rows = {}
    for link in links:
        if link["file_id"] not in rows:
            rows[link["file_id"]] = core.get_file(link["file_id"])
    by_item = {}
    for link in links:
        row = rows.get(link["file_id"])
        if row:
            by_item.setdefault(link["item_id"], []).append(row)
    hidden = {}
    for row in dismissed:
        hidden.setdefault(row["item_id"], set()).add(row["file_id"])
    for number, item in enumerate(items, 1):
        item["number"] = number
        item["files"] = by_item.get(item["id"], [])
        item["dismissed"] = hidden.get(item["id"], set())
    result["items"] = items
    result["total"] = len(items)
    result["done"] = sum(1 for item in items if item["files"])
    return result


def rename_list(core, list_id, title):
    title = (title or "").strip()
    if not title:
        return
    with core._write_lock, core._connect() as db:
        db.execute("UPDATE study_checklist_lists SET title=?,title_custom=1 WHERE id=?", (title, int(list_id)))


def set_deadline(core, list_id, deadline):
    with core._write_lock, core._connect() as db:
        db.execute("UPDATE study_checklist_lists SET deadline=? WHERE id=?", (_iso(deadline), int(list_id)))


def set_prefix(core, list_id, prefix):
    with core._write_lock, core._connect() as db:
        db.execute("UPDATE study_checklist_lists SET prefix=? WHERE id=?", ((prefix or "").strip(), int(list_id)))


def set_completed(core, list_id, complete):
    with core._write_lock, core._connect() as db:
        db.execute("UPDATE study_checklist_lists SET completed_at=? WHERE id=?", (time.time() if complete else None, int(list_id)))


def delete_list(core, list_id):
    """Forgets the list. The files it pointed at are untouched."""
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_checklist_lists WHERE id=?", (int(list_id),))


def label_keywords(label):
    """Words to look for when a person names an item themselves."""
    words = [label.strip()] if label.strip() else []
    words += [part for part in re.split(r"[\s,，、/／()（）\[\]【】:：;；._\-]+", label) if len(part) >= 2]
    return list(dict.fromkeys(words))


def add_item(core, list_id, label):
    label = (label or "").strip()
    if not label:
        return None
    with core._write_lock, core._connect() as db:
        position = db.execute("SELECT COALESCE(MAX(position),0)+1 FROM study_checklist_items WHERE list_id=?", (int(list_id),)).fetchone()[0]
        cursor = db.execute(
            "INSERT INTO study_checklist_items(list_id,label,label_custom,keywords,position,created_at) VALUES(?,?,?,?,?,?)",
            (int(list_id), label, 1, json.dumps(label_keywords(label), ensure_ascii=False), position, time.time()))
        return cursor.lastrowid


def rename_item(core, item_id, label):
    """A new name, which is also searched for from now on."""
    label = (label or "").strip()
    if not label:
        return
    with core._write_lock, core._connect() as db:
        row = db.execute("SELECT keywords FROM study_checklist_items WHERE id=?", (int(item_id),)).fetchone()
        if row is None:
            return
        words = list(dict.fromkeys([*label_keywords(label), *json.loads(row["keywords"] or "[]")]))
        db.execute("UPDATE study_checklist_items SET label=?,label_custom=1,keywords=? WHERE id=?",
                   (label, json.dumps(words, ensure_ascii=False), int(item_id)))


def remove_item(core, item_id):
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_checklist_items WHERE id=?", (int(item_id),))


def assign(core, item_id, file_id):
    """Puts a file on an item. Only ever called for a person's own click or drop. True if it was new."""
    with core._write_lock, core._connect() as db:
        if db.execute("SELECT 1 FROM files WHERE id=?", (int(file_id),)).fetchone() is None:
            return False
        cursor = db.execute("INSERT OR IGNORE INTO study_checklist_files(item_id,file_id,added_at) VALUES(?,?,?)",
                            (int(item_id), int(file_id), time.time()))
        db.execute("DELETE FROM study_checklist_dismissed WHERE item_id=? AND file_id=?", (int(item_id), int(file_id)))
        return cursor.rowcount > 0


def unassign(core, item_id, file_id):
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_checklist_files WHERE item_id=? AND file_id=?", (int(item_id), int(file_id)))


def dismiss(core, item_id, file_id):
    """"Not this one": the suggestion stays away for this item."""
    with core._write_lock, core._connect() as db:
        db.execute("INSERT OR IGNORE INTO study_checklist_dismissed(item_id,file_id) VALUES(?,?)", (int(item_id), int(file_id)))


def file_ids_for_paths(core, paths):
    """Archive records for files dropped from a file manager or another list. Unknown paths are left out."""
    found = []
    with core._connect() as db:
        for path in paths:
            text = os.fspath(path)
            key = os.path.normcase(os.path.abspath(text))
            row = db.execute("SELECT id FROM files WHERE path_key=? OR path=? OR archive_path=? ORDER BY missing LIMIT 1",
                             (key, text, text)).fetchone()
            if row and row["id"] not in found:
                found.append(row["id"])
    return found


def display_label(item, translate=lambda text: text):
    return item["label"] if item.get("label_custom") else translate(item["label"])


def display_title(head, translate=lambda text: text):
    return head["title"] if head.get("title_custom") else translate(head["title"])


# ---------------------------------------------------------------------------
# Matching

def normal(text):
    """Folded for comparing: width, case, the radicals some PDFs use for 月 and 日, separators to spaces."""
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    text = re.sub(r"[_\-–—·•]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _ascii(word):
    return all(ord(character) < 128 for character in word)


def contains(haystack, word):
    """Whether a folded text holds a folded word: Latin words from a word start, Chinese anywhere, spaces ignored."""
    if not word or not haystack:
        return False
    if _ascii(word):
        # Short words must stand alone ("cet" is not in "facet"); longer ones may take an ending ("stamped", "photos").
        tail = "" if len(word) >= 4 else r"(?![a-z])"
        return re.search(r"(?<![a-z])" + re.escape(word) + tail, haystack) is not None
    return word.replace(" ", "") in haystack.replace(" ", "")


WEIGHTS = {"name": 6, "tags": 4, "text": 3, "ocr": 3, "path": 1}


def match_file(item, row, body="", course=""):
    """How well one file fits one item: (score, reason) with reason {"where", "word"}, or (0, None)."""
    name = normal(Path(row.get("name", "")).stem)
    folder = normal(os.path.dirname(row.get("relative_path", "")))
    tags = normal(" ".join(row.get("tags") or []) if isinstance(row.get("tags"), list) else row.get("tags", ""))
    text = normal(body or row.get("text") or "")
    reading = "ocr" if row.get("extraction_status") == "ocr" else "text"
    if course:
        scope = normal(course)
        if not any(contains(part, scope) for part in (name, folder, tags, text)):
            return 0, None
    score, reason, best = 0, None, 0
    for keyword in item.get("keywords", []):
        word = normal(keyword)
        for where, haystack in (("name", name), ("tags", tags), (reading, text), ("path", folder)):
            if contains(haystack, word):
                weight = WEIGHTS[where]
                score += weight
                if weight > best:
                    best, reason = weight, {"where": where, "word": keyword}
                break
    for pattern in item.get("patterns", []):
        hit = re.search(pattern, name, re.IGNORECASE)
        if hit:
            score += WEIGHTS["name"]
            if WEIGHTS["name"] > best:
                best, reason = WEIGHTS["name"], {"where": "name", "word": row.get("name", "")[hit.start():hit.end()] or hit.group(0)}
    return score, reason


def _candidates(core, item, course, cache):
    """Rows worth scoring, from the archive's own search, so this stays quick on a big archive."""
    queries = [course] if course else item.get("keywords", [])
    found = {}
    for query in queries:
        key = ("q", query, 300 if course else 24)
        if cache is not None and key in cache:
            page = cache[key]
        else:
            page = core.search_page(query=query, limit=key[2])["rows"]
            if cache is not None:
                cache[key] = page
        for row in page:
            found.setdefault(row["id"], row)
    return found


def suggest(core, item, course="", exclude=(), limit=3, cache=None):
    """Likely files for an empty item, best first, each with why it matched.

    Identical copies (same content) count once and say how many there are.
    Files in ``exclude`` (already used in this list) and ones dismissed for this
    item are left out. Weak matches far behind the best one are dropped.
    """
    rows = _candidates(core, item, course, cache)
    hidden = set(exclude) | set(item.get("dismissed") or ())
    ids = [file_id for file_id in rows if file_id not in hidden]
    bodies = {}
    if ids:
        missing = [file_id for file_id in ids if cache is None or ("b", file_id) not in cache]
        fetched = core.bodies(missing) if missing else {}
        for file_id in ids:
            if cache is not None and ("b", file_id) in cache:
                bodies[file_id] = cache[("b", file_id)]
            else:
                bodies[file_id] = fetched.get(file_id, "")
                if cache is not None:
                    cache[("b", file_id)] = bodies[file_id]
    scored = []
    for file_id in ids:
        row = rows[file_id]
        score, reason = match_file(item, row, bodies.get(file_id, ""), course)
        if score >= 3 and reason:
            scored.append({"row": row, "score": score, "reason": reason, "copies": 0, "body": bodies.get(file_id, "")})
    scored.sort(key=lambda entry: (-entry["score"], entry["row"].get("missing", 0), -(entry["row"].get("last_used") or 0),
                                   -(entry["row"].get("mtime") or 0), entry["row"]["id"]))
    if not scored:
        return []
    floor = scored[0]["score"] * .5
    kept, seen = [], {}
    for entry in scored:
        if entry["score"] <= floor:
            continue
        digest = _same_file_key(entry["row"], entry["body"])
        if digest in seen:
            seen[digest]["copies"] += 1
            continue
        seen[digest] = entry
        kept.append(entry)
    return kept[:limit]


def _same_file_key(row, body):
    """Files that are copies of each other: the archive's content hash, else the same size and words."""
    if row.get("content_hash"):
        return row["content_hash"]
    if body and body.strip():
        return f"{row.get('size')}:{row.get('ext', '')}:{normal(body)[:4000]}"
    return f"id:{row['id']}"


def needs_missing(item, row, body=""):
    """True when an item expects a word (a stamp) that neither the name nor the text shows."""
    needs = item.get("needs") or []
    if not needs:
        return False
    text = normal(f"{row.get('name', '')} {body or row.get('text') or ''}")
    return not any(contains(text, normal(word)) for word in needs)


# ---------------------------------------------------------------------------
# Validity dates

_MONTHS = {name: number for number, names in enumerate(
    (("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",), ("jun", "june"),
     ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"), ("dec", "december")), 1)
    for name in names}
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_DATES = [
    ("ymd", re.compile(r"(?<!\d)(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?")),
    ("ymd", re.compile(r"(?<!\d)(\d{4})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})(?!\d)")),
    ("ymd", re.compile(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)")),
    ("dmy", re.compile(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH + r",?\s+(\d{4})", re.IGNORECASE)),
    ("mdy", re.compile(_MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", re.IGNORECASE)),
    ("numeric", re.compile(r"(?<!\d)(\d{1,2})\s*[/.]\s*(\d{1,2})\s*[/.]\s*(\d{4})(?!\d)")),
]
_CUE = re.compile(
    r"有效期(?:限)?(?:截止)?(?:日期)?(?:至|到|止)?|有效截止(?:日期|时间)?|截止有效期|失效(?:日期|时间)|到期(?:日期|时间|日)"
    r"|valid\s+(?:until|through|thru|till|to)|expir(?:y|ation)(?:\s+date)?|expires?(?:\s+on)?|good\s+(?:until|through)",
    re.IGNORECASE)
_GAP = re.compile(r"[\s:,为是]*(?:(?:is|on|of)\b[\s:,]*)?", re.IGNORECASE)
_RANGE = re.compile(r"^\s*(?:至|到|~|～|-|–|—|to|until|through)\s*$", re.IGNORECASE)


def _month(name):
    key = name.lower().rstrip(".")
    return _MONTHS.get(key) or _MONTHS.get(key[:3])


def find_dates(text):
    """Every date in a text, as (start, end, date), in order."""
    found = []
    for order, pattern in _DATES:
        for hit in pattern.finditer(text):
            if order == "ymd":
                year, month, day = int(hit[1]), int(hit[2]), int(hit[3])
            elif order == "dmy":
                year, month, day = int(hit[3]), _month(hit[2]), int(hit[1])
            elif order == "mdy":
                year, month, day = int(hit[3]), _month(hit[1]), int(hit[2])
            else:  # 12/20/2026 or 20/12/2026: a first number over 12 can only be the day.
                first, second, year = int(hit[1]), int(hit[2]), int(hit[3])
                month, day = (second, first) if first > 12 else (first, second)
            try:
                moment = _dt.date(year, month, day)
            except (TypeError, ValueError):
                continue
            if any(start < hit.end() and hit.start() < end for start, end, _ in found):
                continue
            found.append((hit.start(), hit.end(), moment))
    return sorted(found)


def parse_expiry(text):
    """The date a file says it stops being valid, or None. With several, the earliest."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    best = None
    for cue in _CUE.finditer(text):
        window = text[cue.end():cue.end() + 80]
        lines = window.split("\n")
        window = "\n".join(lines[:2]) if not lines[0].strip(" :：\t") else lines[0]
        dates = find_dates(window)
        # Only a date that follows the cue directly: "有效期至：2026年…", "valid until 20 Dec…".
        if not dates or not _GAP.fullmatch(window[:dates[0][0]]):
            continue
        chosen = dates[0][2]
        if len(dates) > 1 and _RANGE.match(window[dates[0][1]:dates[1][0]]):
            chosen = dates[1][2]
        best = chosen if best is None or chosen < best else best
    return best


def expiry_status(expiry, today=None, deadline=None):
    """Days left and how worried to be: expired, before_deadline, soon (30 days) or ok."""
    if expiry is None:
        return None
    today = today or _dt.date.today()
    deadline = _date(deadline)
    days = (expiry - today).days
    if days < 0:
        state = "expired"
    elif deadline and expiry < deadline:
        state = "before_deadline"
    elif days <= 30:
        state = "soon"
    else:
        state = "ok"
    return {"date": expiry, "days": days, "state": state, "margin": (deadline - expiry).days if deadline else None}


def list_warnings(state, today=None, bodies=None):
    """Items whose file will not last until the deadline, or has already run out: [(item, file row, status)]."""
    warnings = []
    for item in state["items"]:
        for row in item["files"]:
            body = (bodies or {}).get(row["id"], row.get("text") or "")
            status = expiry_status(parse_expiry(body), today, state.get("deadline"))
            if status and status["state"] in ("expired", "before_deadline"):
                warnings.append((item, row, status))
    return warnings


def days_until(deadline, today=None):
    deadline = _date(deadline)
    return None if deadline is None else (deadline - (today or _dt.date.today())).days


def _date(value):
    if not value:
        return None
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    try:
        return _dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _iso(value):
    moment = _date(value)
    return moment.isoformat() if moment else ""


# ---------------------------------------------------------------------------
# Handing in

_UNSAFE = re.compile(r'[<>:"\\|?*\x00-\x1f]')


def safe_filename(text):
    """A label made safe as part of a file name on any system."""
    text = str(text or "").replace("/", "-").replace("／", "-")
    text = _UNSAFE.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text[:80] or "file"


def export_names(state, translate=lambda text: text, prefix=""):
    """(file row, new file name) for every file in a list, numbered by item: 01_身份证正反面.jpg."""
    total = len(state["items"])
    width = max(2, len(str(total)))
    prefix = safe_filename(prefix) if (prefix or "").strip() else ""
    names = []
    for item in state["items"]:
        label = safe_filename(display_label(item, translate))
        files = item["files"]
        for index, row in enumerate(files, 1):
            ext = (row.get("ext") or Path(row.get("name", "")).suffix or "").lower()
            stem = f"{item['number']:0{width}d}_{label}" + (f"_{index}" if len(files) > 1 else "")
            names.append((row, f"{prefix}_{stem}{ext}" if prefix else f"{stem}{ext}"))
    return names


def source_path(row):
    """Where a file can be read from: the original, or the archive's saved copy. None if neither is here."""
    for key in ("path", "archive_path"):
        value = row.get(key)
        if not value or (key == "path" and row.get("extraction_status") == "cloud_placeholder"):
            continue
        if os.path.isfile(value):
            return Path(value)
    return None


def _free(path):
    if not path.exists():
        return path
    for number in range(2, 1000):
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise OSError("No free file name")


def export_list(state, folder, translate=lambda text: text, prefix=""):
    """Copies every file into a folder under its item's name. Never overwrites; originals are only read.

    Returns (written paths, rows that could not be read)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    written, skipped = [], []
    for row, name in export_names(state, translate, prefix):
        source = source_path(row)
        if source is None:
            skipped.append(row)
            continue
        target = _free(folder / name)
        shutil.copy2(source, target)
        written.append(target)
    return written, skipped


def ready_rows(state):
    """One row per file that is filled in, for copying to the clipboard. Each file once."""
    seen, rows = set(), []
    for item in state["items"]:
        for row in item["files"]:
            if row["id"] not in seen and not row.get("missing"):
                seen.add(row["id"])
                rows.append(row)
    return rows
