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
# Templates. Labels, notes and titles are English; words_checklist.py has the
# Chinese. Keywords are matched against names, folders, tags and the words in a
# file, in both languages. "check_stamp" looks for the words a stamped document
# shows; "patterns" are regular expressions tried on file names. Shipped
# templates are a starting point: a person can edit, hide or replace them, and
# share their own as a file (see "Template files" below).

_ID_CARD = {"label": "ID card, both sides", "keywords": ["身份证", "居民身份证", "身份证正面", "身份证反面", "ID card", "identity card"]}
_TICKET = {"label": "Admission ticket", "keywords": ["准考证", "笔试准考证", "admission ticket", "exam ticket"]}
_PHOTO = {"label": "ID photo", "note": "Background colour and size as the notice says", "keywords": ["证件照", "照片", "一寸", "二寸", "蓝底", "白底", "photo"]}
_CHSI = {"label": "CHSI record / online verification report", "note": "Still valid on the day you hand it in",
         "keywords": ["学信网", "备案表", "在线验证", "学籍", "学历电子注册", "CHSI", "verification report"]}
_ENROLMENT = {"label": "Proof of enrolment", "note": "Usually issued within the last 3 months", "keywords": ["在读证明", "在校证明", "学籍证明", "就业推荐表", "enrolment", "enrollment"]}
_TRANSCRIPT = {"label": "Transcript (stamped)", "note": "Stamped by the registrar", "keywords": ["成绩单", "本科成绩", "成绩表", "transcript"],
               "check_stamp": True}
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
    """What a shipped template is called on its tile and in the menu."""
    spec = TEMPLATES[key]
    return spec.get("name", spec["title"])


TEMPLATE_ORDER = ("civil_review", "job_kit", "kaoyan_retest", "degree", "course_pack", "blank")
STAMP_WORDS = ["盖章", "公章", "教务处", "印章", "stamp", "seal"]
LIMITS = {"name": 80, "label": 80, "note": 300, "keyword": 30, "keywords": 40, "items": 100, "year": 20}
FILE_KIND = "checklist-template"
FILE_SUFFIX = ".checklist.json"
MAX_FILE_BYTES = 1_000_000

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
    completed_at REAL,
    exam INTEGER NOT NULL DEFAULT 0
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
    created_at REAL NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    check_validity INTEGER NOT NULL DEFAULT 1,
    check_stamp INTEGER NOT NULL DEFAULT 0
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
CREATE TABLE IF NOT EXISTS study_checklist_templates (
    id INTEGER PRIMARY KEY,
    builtin TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    name_custom INTEGER NOT NULL DEFAULT 1,
    year TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    asks_course INTEGER NOT NULL DEFAULT 0,
    deadline TEXT NOT NULL DEFAULT '',
    deadline_days INTEGER,
    items TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS study_checklist_templates_builtin ON study_checklist_templates(builtin) WHERE builtin<>'';
CREATE TABLE IF NOT EXISTS study_checklist_hidden (
    builtin TEXT PRIMARY KEY
);
"""

# Columns added after the first version, with what an older row should get.
_ADDED = {
    "study_checklist_lists": [("exam", "INTEGER NOT NULL DEFAULT 0", "UPDATE study_checklist_lists SET exam=1 WHERE template='course_pack'")],
    "study_checklist_items": [
        ("note", "TEXT NOT NULL DEFAULT ''", None),
        ("check_validity", "INTEGER NOT NULL DEFAULT 1", None),
        ("check_stamp", "INTEGER NOT NULL DEFAULT 0", "UPDATE study_checklist_items SET check_stamp=1 WHERE needs NOT IN ('', '[]')"),
    ],
}

_ready = set()


def ensure_schema(core):
    """Makes the tables, and brings tables from an older version up to date in place."""
    key = str(core.db_path)
    if key in _ready:
        return
    with core._write_lock, core._connect() as db:
        db.executescript(SCHEMA)
        for table, columns in _ADDED.items():
            present = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
            for name, kind, backfill in columns:
                if name not in present:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                    if backfill:
                        db.execute(backfill)
    _ready.add(key)


# ---------------------------------------------------------------------------
# Templates: the shipped ones, the person's changes to them, and their own

def _clean_item(entry):
    """A template item with every field present."""
    return {
        "label": str(entry.get("label", "")).strip(),
        "note": str(entry.get("note", "") or "").strip(),
        "custom": bool(entry.get("custom", False)),
        "keywords": [str(word) for word in entry.get("keywords", []) if str(word).strip()],
        "check_validity": bool(entry.get("check_validity", True)),
        "check_stamp": bool(entry.get("check_stamp", False)),
        "patterns": [str(pattern) for pattern in entry.get("patterns", [])],
    }


def builtin_template(key):
    """A shipped template as it ships."""
    spec = TEMPLATES[key]
    return {
        "ref": key, "builtin": key, "id": None, "name": template_name(key), "name_custom": False, "title": spec["title"],
        "year": "", "note": "", "blurb": spec.get("blurb", ""), "asks_course": bool(spec.get("asks_course")),
        "deadline": "", "deadline_days": None, "items": [_clean_item(entry) for entry in spec["items"]],
        "overridden": False, "hidden": False,
    }


def _from_row(row):
    try:
        items = [_clean_item(entry) for entry in json.loads(row["items"] or "[]") if isinstance(entry, dict)]
    except ValueError:
        items = []
    builtin = row["builtin"] or None
    base = builtin_template(builtin) if builtin in TEMPLATES else {}
    return {
        "ref": builtin if builtin in TEMPLATES else f"own:{row['id']}", "builtin": builtin if builtin in TEMPLATES else None,
        "id": row["id"], "name": row["name"], "name_custom": bool(row["name_custom"]),
        "title": base.get("title", row["name"]) if not row["name_custom"] else row["name"],
        "year": row["year"], "note": row["note"], "blurb": base.get("blurb", ""), "asks_course": bool(row["asks_course"]),
        "deadline": row["deadline"], "deadline_days": row["deadline_days"], "items": items,
        "overridden": bool(builtin), "hidden": False, "updated_at": row["updated_at"],
    }


def templates(core, include_hidden=True):
    """The person's own templates first, newest first, then the shipped ones in their order (with any changes)."""
    ensure_schema(core)
    with core._connect() as db:
        rows = db.execute("SELECT * FROM study_checklist_templates ORDER BY id DESC").fetchall()
        hidden = {row["builtin"] for row in db.execute("SELECT builtin FROM study_checklist_hidden")}
    own = [_from_row(row) for row in rows if not row["builtin"]]
    changed = {row["builtin"]: _from_row(row) for row in rows if row["builtin"] in TEMPLATES}
    shipped = []
    for key in TEMPLATE_ORDER:
        entry = changed.get(key) or builtin_template(key)
        entry["hidden"] = key in hidden
        if include_hidden or not entry["hidden"]:
            shipped.append(entry)
    return own + shipped


def get_template(core, ref):
    """A template by its reference: a shipped key such as "civil_review", or "own:12"."""
    ref = str(ref)
    if ref.startswith("own:"):
        ensure_schema(core)
        with core._connect() as db:
            row = db.execute("SELECT * FROM study_checklist_templates WHERE id=? AND builtin=''", (int(ref[4:]),)).fetchone()
        return _from_row(row) if row else None
    return next((entry for entry in templates(core) if entry["ref"] == ref), None)


def template_title(template, translate=lambda text: text):
    return template["name"] if template.get("name_custom") else translate(template["name"])


def save_template(core, template):
    """Stores a template. A shipped one is kept as the person's own version of it; returns its reference."""
    ensure_schema(core)
    items = [_clean_item(entry) for entry in template.get("items", [])][:LIMITS["items"]]
    values = (str(template.get("name", "")).strip()[:LIMITS["name"]] or "Untitled", 1 if template.get("name_custom", True) else 0,
              str(template.get("year", "") or "")[:LIMITS["year"]], str(template.get("note", "") or "")[:LIMITS["note"]],
              1 if template.get("asks_course") else 0, _iso(template.get("deadline")),
              _days(template.get("deadline_days")), json.dumps(items, ensure_ascii=False), time.time())
    builtin = template.get("builtin")
    with core._write_lock, core._connect() as db:
        if builtin in TEMPLATES:
            db.execute(
                "INSERT INTO study_checklist_templates(builtin,name,name_custom,year,note,asks_course,deadline,deadline_days,items,created_at,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(builtin) WHERE builtin<>'' DO UPDATE SET name=excluded.name,"
                " name_custom=excluded.name_custom,year=excluded.year,note=excluded.note,asks_course=excluded.asks_course,"
                " deadline=excluded.deadline,deadline_days=excluded.deadline_days,items=excluded.items,updated_at=excluded.updated_at",
                (builtin, *values[:-1], values[-1], values[-1]))
            return builtin
        if template.get("id"):
            db.execute("UPDATE study_checklist_templates SET name=?,name_custom=?,year=?,note=?,asks_course=?,deadline=?,"
                       "deadline_days=?,items=?,updated_at=? WHERE id=? AND builtin=''", (*values, int(template["id"])))
            return f"own:{int(template['id'])}"
        cursor = db.execute(
            "INSERT INTO study_checklist_templates(builtin,name,name_custom,year,note,asks_course,deadline,deadline_days,items,created_at,updated_at)"
            " VALUES('',?,?,?,?,?,?,?,?,?,?)", (*values, values[-1]))
        return f"own:{cursor.lastrowid}"


def restore_default(core, key):
    """Forgets the person's changes to a shipped template."""
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_checklist_templates WHERE builtin=?", (str(key),))


def set_hidden(core, key, hidden):
    """A shipped template someone never uses can leave the picker, and come back."""
    if key not in TEMPLATES:
        return
    ensure_schema(core)
    with core._write_lock, core._connect() as db:
        if hidden:
            db.execute("INSERT OR IGNORE INTO study_checklist_hidden(builtin) VALUES(?)", (key,))
        else:
            db.execute("DELETE FROM study_checklist_hidden WHERE builtin=?", (key,))


def delete_template(core, ref):
    """Deletes one of the person's own templates. Lists made from it stay as they are."""
    ref = str(ref)
    if ref.startswith("own:"):
        with core._write_lock, core._connect() as db:
            db.execute("DELETE FROM study_checklist_templates WHERE id=? AND builtin=''", (int(ref[4:]),))


def unique_name(core, name, translate=lambda text: text, ignore=None):
    """The name, or "name (2)" and so on when a template already has it."""
    taken = {template_title(entry, translate).casefold() for entry in templates(core) if entry["ref"] != ignore}
    base = name.strip() or "Untitled"
    if base.casefold() not in taken:
        return base
    for number in range(2, 1000):
        candidate = f"{base} ({number})"
        if candidate.casefold() not in taken:
            return candidate
    return f"{base} ({int(time.time())})"


def template_from_list(core, list_id, translate=lambda text: text):
    """Saves a list, with every change made to its items, as a new template of the person's own."""
    state = get_list(core, list_id)
    if state is None:
        return None
    name = unique_name(core, display_title(state, translate), translate)
    items = [{"label": item["label"], "note": item.get("note", ""), "custom": bool(item.get("label_custom")),
              "keywords": item.get("keywords", []), "check_validity": bool(item.get("check_validity", 1)),
              "check_stamp": bool(item.get("check_stamp")), "patterns": item.get("patterns", [])} for item in state["items"]]
    return save_template(core, {"name": name, "name_custom": True, "asks_course": bool(state.get("exam")),
                                "deadline": state.get("deadline", ""), "items": items})


def _days(value):
    if value is None or value == "":
        return None
    try:
        days = int(value)
    except (TypeError, ValueError):
        return None
    return days if 0 <= days <= 3650 else None


def _decode(row):
    item = dict(row)
    for key in ("keywords", "needs", "patterns"):
        if key in item:
            try:
                item[key] = json.loads(item[key] or "[]")
            except ValueError:
                item[key] = []
    return item


def create_list(core, template="blank", title=None, course="", deadline=None, today=None):
    """A new list, copied from a template so later edits to the template leave it alone.

    A title passed in is the person's own; otherwise the template's is used. The deadline is
    the one passed in, else the template's fixed date or its "so many days from today"."""
    ensure_schema(core)
    spec = get_template(core, template) or builtin_template("blank")
    course = (course or "").strip()
    if deadline is None:
        if spec.get("deadline"):
            deadline = spec["deadline"]
        elif spec.get("deadline_days") is not None:
            deadline = (today or _dt.date.today()) + _dt.timedelta(days=int(spec["deadline_days"]))
    if title:
        heading, custom = title, 1
    elif spec.get("name_custom"):
        heading, custom = spec["name"], 1
    else:
        heading, custom = spec.get("title", spec["name"]), 0
    now = time.time()
    with core._write_lock, core._connect() as db:
        position = db.execute("SELECT COALESCE(MAX(position),0)+1 FROM study_checklist_lists").fetchone()[0]
        cursor = db.execute(
            "INSERT INTO study_checklist_lists(title,title_custom,template,course,deadline,position,created_at,exam) VALUES(?,?,?,?,?,?,?,?)",
            (heading, custom, spec["ref"], course, _iso(deadline), position, now, 1 if spec.get("asks_course") else 0))
        list_id = cursor.lastrowid
        for index, entry in enumerate(spec["items"], 1):
            db.execute(
                "INSERT INTO study_checklist_items(list_id,label,label_custom,keywords,patterns,position,created_at,note,check_validity,check_stamp)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (list_id, entry["label"], 1 if entry.get("custom") else 0, json.dumps(entry.get("keywords", []), ensure_ascii=False),
                 json.dumps(entry.get("patterns", []), ensure_ascii=False), index, now, entry.get("note", ""),
                 1 if entry.get("check_validity", True) else 0, 1 if entry.get("check_stamp") else 0))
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


def add_item(core, list_id, label, note="", keywords=None, check_validity=True, check_stamp=False):
    label = (label or "").strip()[:LIMITS["label"]]
    if not label:
        return None
    words = clean_keywords(keywords) if keywords else label_keywords(label)
    with core._write_lock, core._connect() as db:
        position = db.execute("SELECT COALESCE(MAX(position),0)+1 FROM study_checklist_items WHERE list_id=?", (int(list_id),)).fetchone()[0]
        cursor = db.execute(
            "INSERT INTO study_checklist_items(list_id,label,label_custom,keywords,position,created_at,note,check_validity,check_stamp)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (int(list_id), label, 1, json.dumps(words, ensure_ascii=False), position, time.time(),
             (note or "").strip()[:LIMITS["note"]], 1 if check_validity else 0, 1 if check_stamp else 0))
        return cursor.lastrowid


def clean_keywords(words):
    """Keywords as a person typed them: trimmed, capped, each once."""
    found = []
    for word in words or []:
        word = re.sub(r"\s+", " ", str(word)).strip()[:LIMITS["keyword"]]
        if word and word.casefold() not in {other.casefold() for other in found}:
            found.append(word)
    return found[:LIMITS["keywords"]]


def update_item(core, item_id, label, note="", keywords=None, check_validity=True, check_stamp=False, custom=True):
    """Everything about one item. ``custom`` False keeps a shipped label and note, so they follow the language."""
    label = (label or "").strip()[:LIMITS["label"]]
    if not label:
        return
    with core._write_lock, core._connect() as db:
        db.execute("UPDATE study_checklist_items SET label=?,label_custom=?,note=?,keywords=?,check_validity=?,check_stamp=? WHERE id=?",
                   (label, 1 if custom else 0, (note or "").strip()[:LIMITS["note"]], json.dumps(clean_keywords(keywords), ensure_ascii=False),
                    1 if check_validity else 0, 1 if check_stamp else 0, int(item_id)))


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
                   (label[:LIMITS["label"]], json.dumps(clean_keywords(words), ensure_ascii=False), int(item_id)))


def move_item(core, item_id, index):
    """Puts an item at a new place in its list (0 is first); the others close up."""
    with core._write_lock, core._connect() as db:
        row = db.execute("SELECT list_id FROM study_checklist_items WHERE id=?", (int(item_id),)).fetchone()
        if row is None:
            return
        order = [entry["id"] for entry in db.execute(
            "SELECT id FROM study_checklist_items WHERE list_id=? ORDER BY position, id", (row["list_id"],))]
        order.remove(int(item_id))
        order.insert(max(0, min(int(index), len(order))), int(item_id))
        for position, entry in enumerate(order, 1):
            db.execute("UPDATE study_checklist_items SET position=? WHERE id=?", (position, entry))


def remove_item(core, item_id):
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_checklist_items WHERE id=?", (int(item_id),))


def assign_item(core, item_id, file_id):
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


def display_note(item, translate=lambda text: text):
    note = item.get("note") or ""
    return note if item.get("label_custom") or item.get("custom") or not note else translate(note)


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
    """True when an item should show a stamp and neither the name nor the text mentions one."""
    if not item.get("check_stamp"):
        return False
    needs = item.get("needs") or STAMP_WORDS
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
        if not item.get("check_validity", 1):
            continue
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


# ---------------------------------------------------------------------------
# Template files: one template as JSON, to share a year's requirements.
# The envelope is shared with the routes module.

class TemplateError(ValueError):
    """Why a file is not a template this version can read. ``message`` is English, with {placeholders}."""

    def __init__(self, message, **values):
        super().__init__(message.format(**values) if values else message)
        self.message, self.values = message, values


ERRORS = (
    "The file could not be read.",
    "This file is too big to be a template.",
    "This is not a template file: it is not valid JSON.",
    "This file is a {kind}, not a checklist template.",
    "This file is not a checklist template.",
    "This template uses format {format}, which this version cannot read.",
    "The template needs a name.",
    "{field} must be text.",
    "{field} is longer than {limit} characters.",
    "The items must be a list.",
    "A template can have at most {limit} items. This one has {count}.",
    "Item {number} is not an item.",
    "Item {number} needs a label.",
    "Item {number}: {field} must be text.",
    "Item {number}: {field} is longer than {limit} characters.",
    "Item {number}: the keywords must be a list of words.",
    "Item {number} has more than {limit} keywords.",
    "Item {number}: a keyword is longer than {limit} characters.",
    "Item {number}: {field} must be true or false.",
    "{field} must be true or false.",
)


def template_to_data(template, translate=lambda text: text, today=None):
    """The shareable form of a template, in the language it is shown in."""
    data = {"roostfile": FILE_KIND, "format": 1, "name": template_title(template, translate),
            "year": template.get("year", ""), "note": template.get("note", ""),
            "made": (today or _dt.date.today()).isoformat()}
    if template.get("asks_course"):
        data["asks_course"] = True
    if template.get("deadline"):
        data["deadline"] = template["deadline"]
    elif template.get("deadline_days") is not None:
        data["deadline_days"] = int(template["deadline_days"])
    data["items"] = [{
        "label": item["label"] if item.get("custom") else translate(item["label"]),
        "note": (item.get("note", "") if item.get("custom") or not item.get("note") else translate(item["note"])),
        "keywords": list(item.get("keywords", [])),
        "check_validity": bool(item.get("check_validity", True)),
        "check_stamp": bool(item.get("check_stamp")),
    } for item in template.get("items", [])]
    return data


def export_template(template, folder, translate=lambda text: text, today=None):
    """Writes one template to a new file in a folder, named after it. Never overwrites."""
    data = template_to_data(template, translate, today)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = safe_filename(data["name"])
    target = folder / (stem + FILE_SUFFIX)
    number = 2
    while target.exists():
        target = folder / f"{stem} ({number}){FILE_SUFFIX}"
        number += 1
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def _text(value, field, limit, number=None, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise TemplateError("Item {number}: {field} must be text." if number else "{field} must be text.",
                            **({"number": number} if number else {}), field=field)
    value = value.strip()
    if len(value) > limit:
        raise TemplateError("Item {number}: {field} is longer than {limit} characters." if number else "{field} is longer than {limit} characters.",
                            **({"number": number} if number else {}), field=field, limit=limit)
    return value


def _flag(value, field, default, number=None):
    if value is None:
        return default
    if not isinstance(value, bool):
        raise TemplateError("Item {number}: {field} must be true or false." if number else "{field} must be true or false.",
                            **({"number": number} if number else {}), field=field)
    return value


def _valid_date(value):
    """An ISO date, or "" for anything else: a bad date is dropped rather than refused."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return ""
    moment = _date(value.strip())
    return moment.isoformat() if moment else ""


def parse_template(data):
    """Checks a decoded file strictly and returns a template, or raises TemplateError. Data only: nothing runs."""
    if not isinstance(data, dict):
        raise TemplateError("This is not a template file: it is not valid JSON.")
    kind = data.get("roostfile")
    if kind != FILE_KIND:
        if isinstance(kind, str) and kind.endswith("-template") and len(kind) <= 40:
            raise TemplateError("This file is a {kind}, not a checklist template.", kind=kind)
        raise TemplateError("This file is not a checklist template.")
    if data.get("format") != 1 or isinstance(data.get("format"), bool):
        shown = data.get("format")
        raise TemplateError("This template uses format {format}, which this version cannot read.",
                            format=str(shown)[:12] if shown is not None else "?")
    name = _text(data.get("name"), "name", LIMITS["name"])
    if not name:
        raise TemplateError("The template needs a name.")
    year = data.get("year", "")
    year = str(year) if isinstance(year, int) and not isinstance(year, bool) else year
    year = _text(year, "year", LIMITS["year"])
    note = _text(data.get("note"), "note", LIMITS["note"])
    items = data.get("items", [])
    if not isinstance(items, list):
        raise TemplateError("The items must be a list.")
    if len(items) > LIMITS["items"]:
        raise TemplateError("A template can have at most {limit} items. This one has {count}.", limit=LIMITS["items"], count=len(items))
    cleaned = []
    for number, entry in enumerate(items, 1):
        if not isinstance(entry, dict):
            raise TemplateError("Item {number} is not an item.", number=number)
        label = _text(entry.get("label"), "label", LIMITS["label"], number)
        if not label:
            raise TemplateError("Item {number} needs a label.", number=number)
        item_note = _text(entry.get("note"), "note", LIMITS["note"], number)
        words = entry.get("keywords", [])
        if not isinstance(words, list) or not all(isinstance(word, str) for word in words):
            raise TemplateError("Item {number}: the keywords must be a list of words.", number=number)
        if len(words) > LIMITS["keywords"]:
            raise TemplateError("Item {number} has more than {limit} keywords.", number=number, limit=LIMITS["keywords"])
        if any(len(word.strip()) > LIMITS["keyword"] for word in words):
            raise TemplateError("Item {number}: a keyword is longer than {limit} characters.", number=number, limit=LIMITS["keyword"])
        cleaned.append({"label": label, "note": item_note, "custom": True,
                        "keywords": clean_keywords(words) or label_keywords(label),
                        "check_validity": _flag(entry.get("check_validity"), "check_validity", True, number),
                        "check_stamp": _flag(entry.get("check_stamp"), "check_stamp", False, number), "patterns": []})
    return {"ref": None, "builtin": None, "id": None, "name": name, "name_custom": True, "year": year, "note": note,
            "asks_course": _flag(data.get("asks_course"), "asks_course", False),
            "deadline": _valid_date(data.get("deadline")), "deadline_days": _days(data.get("deadline_days")) if not isinstance(data.get("deadline_days"), bool) else None,
            "items": cleaned}


def load_template_file(path):
    """Reads and checks a template file. Raises TemplateError with what was wrong."""
    path = Path(path)
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise TemplateError("This file is too big to be a template.")
        raw = path.read_bytes()
    except OSError:
        raise TemplateError("The file could not be read.") from None
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise TemplateError("This is not a template file: it is not valid JSON.") from None
    return parse_template(data)


def import_template(core, path, translate=lambda text: text):
    """Adds a template from a file as the person's own. Nothing is stored if the file is wrong."""
    template = load_template_file(path)
    template["name"] = unique_name(core, template["name"], translate)
    return save_template(core, template)


# ---------------------------------------------------------------------------
# For other apps: Markdown for note apps, and a plain summary for AI tools.

MARKDOWN_WORDS = (
    "Deadline: {date} ({days} days left)", "Deadline: {date} (today)", "Deadline: {date} (passed)",
    "Exam: {date} ({days} days left)", "Exam: {date} (today)", "Exam: {date} (passed)",
    "Ready: {done} of {total}", "still missing", "Requirement: {note}", "valid until {date}", "expired on {date}",
    "runs out before the deadline", " ({details})", "; ", ", ",
)
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_\[\]<>#|~!])")


def _i18n():
    try:
        from i18n import t
    except ImportError:  # pragma: no cover - the archive always ships i18n
        return lambda text, **values: text.format(**values) if values else text
    return t


def markdown_text(text):
    """Text from a label or a file name, safe inside Markdown: one line, its marks escaped."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = _MARKDOWN_SPECIAL.sub(r"\\\1", text)
    return re.sub(r"^(\d+)\.", r"\1\\.", text)  # "1. 简历" would start a numbered list.


def markdown(state, translate=None, today=None):
    """A list as Markdown for Notion, Obsidian, Feishu or Yuque: a heading, the deadline, progress, a task per item."""
    translate = translate or _i18n()
    today = today or _dt.date.today()

    def say(text, **values):
        wording = translate(text)
        return wording.format(**values) if values else wording

    exam = bool(state.get("exam")) or state.get("template") == "course_pack"
    lines = [f"# {markdown_text(display_title(state, translate))}", ""]
    deadline = _date(state.get("deadline"))
    if deadline:
        days = (deadline - today).days
        kind = "Exam" if exam else "Deadline"
        pattern = f"{kind}: {{date}} ({{days}} days left)" if days > 0 else f"{kind}: {{date}} (today)" if days == 0 else f"{kind}: {{date}} (passed)"
        lines.append("- " + say(pattern, date=deadline.isoformat(), days=days))
    lines.append("- " + say("Ready: {done} of {total}", done=state.get("done", 0), total=state.get("total", len(state["items"]))))
    lines.append("")
    for item in state["items"]:
        label = markdown_text(display_label(item, translate))
        files = [row for row in item["files"] if row]
        details = []
        note = display_note(item, translate)
        if note:
            details.append(say("Requirement: {note}", note=markdown_text(note)))
        for row in files:
            if not item.get("check_validity", 1):
                break
            status = expiry_status(parse_expiry(row.get("text") or ""), today, state.get("deadline"))
            if status:
                details.append(say("expired on {date}", date=status["date"].isoformat()) if status["state"] == "expired"
                               else say("valid until {date}", date=status["date"].isoformat()))
                if status["state"] == "before_deadline":
                    details.append(say("runs out before the deadline"))
        what = say(", ").join(markdown_text(row["name"]) for row in files) if files else say("still missing")
        extra = say(" ({details})", details=say("; ").join(details)) if details else ""
        lines.append(f"- [{'x' if files else ' '}] {label} — {what}{extra}")
    return "\n".join(lines).rstrip() + "\n"


def export_markdown(state, folder, translate=None, today=None):
    """Writes the list as a new .md file in a folder, named after it. Never overwrites."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = _free(folder / (safe_filename(display_title(state, translate or _i18n())) + ".md"))
    target.write_text(markdown(state, translate, today), encoding="utf-8")
    return target


def status(core, today=None, translate=None):
    """Every list in plain data, for AI tools: what is ready, what is missing, what runs out before the deadline."""
    translate = translate or _i18n()
    today = today or _dt.date.today()
    found = []
    for summary in lists(core):
        state = get_list(core, summary["id"])
        if state is None:
            continue
        ids = [row["id"] for item in state["items"] for row in item["files"]]
        bodies = core.bodies(ids) if ids else {}
        expiring = []
        for item in state["items"]:
            if not item.get("check_validity", 1):
                continue
            for row in item["files"]:
                found_status = expiry_status(parse_expiry(bodies.get(row["id"], "")), today, state.get("deadline"))
                if found_status and found_status["state"] in ("expired", "before_deadline", "soon"):
                    expiring.append({"label": display_label(item, translate), "date": found_status["date"].isoformat(),
                                     "file": row["name"], "file_id": row["id"], "expired": found_status["state"] == "expired",
                                     "state": found_status["state"]})
        found.append({
            "id": state["id"], "name": display_title(state, translate), "deadline": state.get("deadline") or "",
            "days_left": days_until(state.get("deadline"), today), "ready": state["done"], "total": state["total"],
            "missing": [display_label(item, translate) for item in state["items"] if not item["files"]],
            "items": [{"id": item["id"], "label": display_label(item, translate), "note": display_note(item, translate),
                       "files": [{"id": row["id"], "name": row["name"]} for row in item["files"]]} for item in state["items"]],
            "expiring": expiring,
        })
    return found


def _find_item(state, item_ref, translate):
    """An item of a list by its id, its number in the list, or its name in either language."""
    items = state["items"]
    if isinstance(item_ref, bool):
        raise ValueError("item must be an item id or a label")
    if isinstance(item_ref, int) or (isinstance(item_ref, str) and item_ref.strip().isdigit()):
        number = int(item_ref)
        match = next((item for item in items if item["id"] == number), None)
        if match is None and 1 <= number <= len(items):
            match = items[number - 1]
        if match is None:
            raise LookupError(f"No item {number} in this list")
        return match
    if not isinstance(item_ref, str) or not item_ref.strip():
        raise ValueError("item must be an item id or a label")
    wanted = normal(item_ref)
    names = lambda item: {normal(item["label"]), normal(display_label(item, translate))}
    exact = [item for item in items if wanted in names(item)]
    if len(exact) == 1:
        return exact[0]
    partial = [item for item in items if any(wanted in name for name in names(item))] if not exact else exact
    if len(partial) == 1:
        return partial[0]
    if not partial:
        raise LookupError(f"No item called {item_ref!r} in this list")
    raise ValueError(f"{item_ref!r} matches several items: " + ", ".join(display_label(item, translate) for item in partial))


def assign(core, list_id, item_ref, file_id, translate=None):
    """Puts an archived file on one item of a list, as a person's click would. For AI tools acting for the person.

    ``item_ref`` is the item's id, its number in the list, or its label. Raises LookupError for an unknown
    list, item or file, ValueError for bad arguments. Returns what was done."""
    translate = translate or _i18n()
    try:
        list_id, file_id = int(list_id), int(file_id)
    except (TypeError, ValueError):
        raise ValueError("list_id and file_id must be numbers") from None
    state = get_list(core, list_id)
    if state is None:
        raise LookupError(f"No checklist {list_id}")
    item = _find_item(state, item_ref, translate)
    row = core.get_file(file_id)
    if row is None:
        raise LookupError(f"No file {file_id} in the archive")
    added = assign_item(core, item["id"], file_id)
    after = get_list(core, list_id)
    return {"list_id": list_id, "item_id": item["id"], "label": display_label(item, translate), "file": row["name"],
            "added": added, "ready": after["done"], "total": after["total"]}
