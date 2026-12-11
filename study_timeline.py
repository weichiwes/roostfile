"""Exam routes: deadlines and exam days drawn as lines on a metro map.

A route is one exam or application season (postgraduate exam, national civil
service exam, campus recruiting...). Its stations are the steps: registration,
payment, admission ticket, the exam itself. Routes start from templates: the
built-ins bring the usual stations, with dates only where they were checked
against official sources and labelled with their cycle; everything else waits
as "to be announced". Every template can be edited (a built-in keeps the
person's version as an override that can be restored), saved from a route,
and shared as a .route.json file. When a cycle is over, a route can start the
next one with the same stations and last cycle's dates kept as hints.

The date finder reads the text already extracted from documents and photos. It
only proposes; nothing becomes a station until someone accepts it.

No Qt here, so the logic can be tested alone and reused on other platforms.
"""
from __future__ import annotations

import calendar
import hashlib
import json
import re
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import theme

TODAY = None  # Tests pin "today" here so nothing depends on the real date.


def today() -> date:
    return TODAY or date.today()


# ---------------------------------------------------------------- built-in templates (data)

# Stored as the dark palette's values; pages paint them through theme.fun(), so either palette reads.
COLORS = (theme.DARK["FUN_RED"], theme.DARK["FUN_SKY"], theme.DARK["FUN_GOLD"], theme.DARK["FUN_VIOLET"], theme.DARK["FUN_PINK"], theme.DARK["ACCENT"])
FUZZY_PARTS = ("early", "mid", "late")

KIND_NAMES = {
    "prereg": "Pre-registration", "reg": "Registration", "confirm": "Online confirmation",
    "payment": "Payment", "ticket": "Print admission ticket", "prelim": "Preliminary exam",
    "written": "Written exam", "oral": "Speaking test", "scores": "Scores out", "retest": "Second round",
    "adjust": "Adjustment", "review": "Qualification review", "interview": "Interview",
    "medical": "Medical check", "assess": "Assessment", "publicity": "Public notice period",
    "notice": "Notice published", "apply": "Online application", "test": "Online test",
    "interview1": "First interview", "interview2": "Second interview", "hr": "HR interview",
    "offer": "Offer", "reply": "Reply deadline", "sign": "Sign agreement", "proposal": "Proposal",
    "midterm": "Midterm check", "check": "Similarity check", "blind": "Thesis review",
    "defense": "Defense", "degree": "Degree application", "review_week": "Review week",
    "first_exam": "First exam", "last_exam": "Last exam", "break": "Holiday begins",
    "expiry": "Expires", "deadline": "Deadline", "exam": "Exam", "report": "Report for duty",
    "custom": "New station",
}


def _st(kind, name, start="", end="", time="", note="", hint="", fuzzy="", end_time=""):
    return {"name": name, "kind": kind, "start": start, "end": end or start, "time": time, "end_time": end_time,
            "fuzzy": fuzzy, "note": note, "hint": hint}


# The shipped templates. Dates appear only where the research report verified them, and
# each template says which cycle they belong to. Everything here can be edited by the
# person, stored as their own override, and restored.
BUILTINS = {
    "cet": {"name": "CET-4/6", "color": theme.DARK["FUN_VIOLET"], "year": "Second half of 2026",
            "note": "Dates from the 2026 second-half CET notice", "stations": [
        _st("reg", "Registration", hint="Usually mid-September, at your own school"),
        _st("oral", "Speaking test", "2026-11-21", "2026-11-22", note="CET-4 on Nov 21, CET-6 on Nov 22"),
        _st("written", "Written exam", "2026-12-12"),
        _st("scores", "Scores out"),
    ]},
    "kaoyan": {"name": "Postgraduate exam", "color": theme.DARK["FUN_RED"], "year": "Class of 2027",
               "note": "Dates from the Ministry of Education notice of Sep 24, 2026", "stations": [
        _st("prereg", "Pre-registration", "2026-10-09", "2026-10-12"),
        _st("reg", "Formal registration", "2026-10-15", "2026-10-24", "9:00", "Every day 9:00 to 22:00", end_time="22:00"),
        _st("confirm", "Online confirmation", "2026-10-15", "2026-10-24", note="Merged into registration this cycle"),
        _st("ticket", "Print admission ticket"),
        _st("prelim", "Preliminary exam", "2026-12-19", "2026-12-20"),
        _st("scores", "Scores out", hint="Last cycle the national lines came out on Feb 28"),
        _st("retest", "Second round"),
        _st("adjust", "Adjustment", hint="Last cycle the adjustment system opened on Apr 8"),
    ]},
    "guokao": {"name": "National civil service exam", "color": theme.DARK["FUN_SKY"], "year": "2027 recruitment",
               "note": "Dates from the national notice of Oct 13, 2026", "stations": [
        _st("reg", "Registration", "2026-10-14", "2026-10-24"),
        _st("payment", "Payment", "2026-11-01", "2026-11-06"),
        _st("ticket", "Print admission ticket", "2026-11-23", "2026-11-29"),
        _st("written", "Written exam", "2026-11-29", time="9:00",
            note="Specialised subjects on Nov 28 afternoon; aptitude test 9:00, essay 14:00"),
        _st("scores", "Scores out"),
        _st("review", "Qualification review"),
        _st("interview", "Interview"),
        _st("medical", "Medical and background check"),
    ]},
    "shengkao": {"name": "Provincial civil service exam", "color": theme.DARK["FUN_SKY"], "year": "", "note": "", "stations": [
        _st("notice", "Notice published"),
        _st("reg", "Registration"),
        _st("payment", "Payment"),
        _st("ticket", "Print admission ticket"),
        _st("written", "Written exam", hint="Many provinces sat a joint exam in mid-March last cycle"),
        _st("scores", "Scores out"),
        _st("review", "Qualification review"),
        _st("interview", "Interview"),
    ]},
    "xuandiao": {"name": "Xuandiao graduates", "color": theme.DARK["FUN_SKY"], "year": "", "note": "", "stations": [
        _st("notice", "Notice published", hint="Provinces open in batches from September to March"),
        _st("reg", "Registration"),
        _st("review", "Qualification review"),
        _st("written", "Written exam"),
        _st("interview", "Interview"),
        _st("assess", "Assessment"),
        _st("publicity", "Public notice period"),
    ]},
    "shiye": {"name": "Public institutions", "color": theme.DARK["FUN_SKY"], "year": "", "note": "", "stations": [
        _st("notice", "Notice published", hint="Joint exams are held about twice a year"),
        _st("reg", "Registration"),
        _st("payment", "Payment"),
        _st("ticket", "Print admission ticket"),
        _st("written", "Written exam"),
        _st("interview", "Interview"),
        _st("medical", "Medical check"),
    ]},
    "zhaopin": {"name": "Campus recruiting", "color": theme.DARK["FUN_PINK"], "year": "", "note": "", "stations": [
        _st("apply", "Online application"),
        _st("test", "Online test"),
        _st("interview1", "First interview"),
        _st("interview2", "Second interview"),
        _st("hr", "HR interview"),
        _st("offer", "Offer"),
        _st("reply", "Reply to offer"),
        _st("sign", "Sign agreement"),
    ]},
    "lunwen": {"name": "Thesis", "color": theme.DARK["ACCENT"], "year": "", "note": "", "stations": [
        _st("proposal", "Proposal"),
        _st("midterm", "Midterm check"),
        _st("check", "Similarity check"),
        _st("blind", "Thesis review"),
        _st("defense", "Defense"),
        _st("degree", "Degree application"),
    ]},
    "qimo": {"name": "Finals", "color": theme.DARK["FUN_GOLD"], "year": "", "note": "", "stations": [
        _st("review_week", "Review week"),
        _st("first_exam", "First exam"),
        _st("last_exam", "Last exam"),
        _st("break", "Holiday begins"),
    ]},
}
BUILTIN_ORDER = ("cet", "kaoyan", "guokao", "shengkao", "xuandiao", "shiye", "zhaopin", "lunwen", "qimo")
BLANK_NAME = "New route"

# Which kinds count as "the same step" when a found date meets a station.
SAME_STEP = {"prelim": {"prelim", "written", "exam"}, "written": {"written", "exam", "prelim"},
             "exam": {"exam", "written", "prelim", "first_exam"}, "reply": {"reply"},
             "check": {"check"}, "test": {"test", "written"}, "interview": {"interview", "interview1"},
             "deadline": {"deadline", "reply", "apply"}}


# ---------------------------------------------------------------- storage

def ensure_schema(core):
    with core._write_lock, core._connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS study_timeline_routes (
                id INTEGER PRIMARY KEY,
                preset TEXT NOT NULL DEFAULT 'blank',
                name TEXT NOT NULL,
                color TEXT NOT NULL,
                position INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS study_timeline_stations (
                id INTEGER PRIMARY KEY,
                route_id INTEGER NOT NULL REFERENCES study_timeline_routes(id) ON DELETE CASCADE,
                seq INTEGER NOT NULL DEFAULT 0,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'custom',
                date_start TEXT NOT NULL DEFAULT '',
                date_end TEXT NOT NULL DEFAULT '',
                time TEXT NOT NULL DEFAULT '',
                end_time TEXT NOT NULL DEFAULT '',
                fuzzy TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                hint TEXT NOT NULL DEFAULT '',
                done INTEGER NOT NULL DEFAULT 0,
                done_at REAL NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS study_timeline_stations_route ON study_timeline_stations(route_id, seq);
            CREATE TABLE IF NOT EXISTS study_timeline_sources (
                station_id INTEGER NOT NULL REFERENCES study_timeline_stations(id) ON DELETE CASCADE,
                file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
                sentence TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (station_id, file_id)
            );
            CREATE TABLE IF NOT EXISTS study_timeline_dismissed (
                file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
                signature TEXT NOT NULL,
                PRIMARY KEY (file_id, signature)
            );
            CREATE TABLE IF NOT EXISTS study_timeline_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS study_timeline_templates (
                id INTEGER PRIMARY KEY,
                builtin TEXT NOT NULL DEFAULT '',
                preset TEXT NOT NULL DEFAULT 'blank',
                name TEXT NOT NULL,
                color TEXT NOT NULL DEFAULT '',
                year TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                made TEXT NOT NULL DEFAULT '',
                stations TEXT NOT NULL DEFAULT '[]',
                updated_at REAL NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS study_timeline_templates_builtin ON study_timeline_templates(builtin) WHERE builtin<>'';
            CREATE TABLE IF NOT EXISTS study_timeline_hidden (
                builtin TEXT PRIMARY KEY
            );
        """)
        # Columns added after the first release; older archives get them here.
        for table, column, definition in (
            ("study_timeline_routes", "template", "TEXT NOT NULL DEFAULT ''"),
            ("study_timeline_routes", "cycle", "TEXT NOT NULL DEFAULT ''"),
            ("study_timeline_routes", "archived", "INTEGER NOT NULL DEFAULT 0"),
            ("study_timeline_routes", "previous_id", "INTEGER NOT NULL DEFAULT 0"),
            ("study_timeline_stations", "draft", "INTEGER NOT NULL DEFAULT 0"),
        ):
            have = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
            if column not in have:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _next_color(db, preferred=""):
    used = [row[0] for row in db.execute("SELECT color FROM study_timeline_routes WHERE archived=0")]
    if preferred and preferred not in used:
        return preferred
    return min(COLORS, key=lambda color: (used.count(color), COLORS.index(color)))


# ---------------------------------------------------------------- templates

class TemplateError(ValueError):
    """A template file that cannot be used. The message is English interface text, ready for t()."""


def _copy_stations(stations):
    return [dict(station) for station in stations]


def builtin_template(key):
    """The shipped version of a built-in template, as a fresh copy."""
    spec = BUILTINS[key]
    return {"id": f"builtin:{key}", "builtin": key, "preset": key, "name": spec["name"], "color": spec["color"],
            "year": spec["year"], "note": spec["note"], "made": "", "stations": _copy_stations(spec["stations"]),
            "overridden": False, "hidden": False}


def _from_row(row):
    try:
        stations = json.loads(row["stations"])
    except (TypeError, ValueError):
        stations = []
    builtin = row["builtin"]
    return {"id": f"builtin:{builtin}" if builtin else f"own:{row['id']}", "builtin": builtin, "preset": row["preset"],
            "name": row["name"], "color": row["color"], "year": row["year"], "note": row["note"], "made": row["made"],
            "stations": [clean_station(s) for s in stations if isinstance(s, dict)], "overridden": bool(builtin), "hidden": False}


def templates(core, include_hidden=True):
    """The person's own templates first, then the built-ins (with any edits they made)."""
    with core._connect() as db:
        rows = db.execute("SELECT * FROM study_timeline_templates ORDER BY builtin<>'', updated_at DESC, id").fetchall()
        hidden = {row[0] for row in db.execute("SELECT builtin FROM study_timeline_hidden")}
    own = [_from_row(row) for row in rows if not row["builtin"]]
    overrides = {row["builtin"]: _from_row(row) for row in rows if row["builtin"] in BUILTINS}
    found = list(own)
    for key in BUILTIN_ORDER:
        template = overrides.get(key) or builtin_template(key)
        template["hidden"] = key in hidden
        if include_hidden or not template["hidden"]:
            found.append(template)
    return found


def template(core, template_id):
    """One template by id ("builtin:kaoyan", "own:3", or a bare built-in key)."""
    if template_id in BUILTINS:
        template_id = f"builtin:{template_id}"
    return next((tpl for tpl in templates(core) if tpl["id"] == template_id), None)


def _own_names(db, skip=None):
    return {row[0] for row in db.execute("SELECT name FROM study_timeline_templates WHERE builtin='' AND id<>?", (skip or 0,))}


def unique_name(name, taken):
    """name, or "name (2)", "name (3)"... if that is taken."""
    if name not in taken:
        return name
    number = 2
    while f"{name} ({number})" in taken:
        number += 1
    return f"{name} ({number})"


def save_template(core, tpl, taken=()):
    """Stores a template and returns its id. A built-in is saved as the person's override of it."""
    name = str(tpl.get("name") or BLANK_NAME).strip()[:NAME_CAP] or BLANK_NAME
    fields = {
        "preset": tpl.get("preset") or "blank", "color": str(tpl.get("color") or ""),
        "year": str(tpl.get("year") or "")[:YEAR_CAP], "note": str(tpl.get("note") or "")[:NOTE_CAP],
        "made": str(tpl.get("made") or today().isoformat()),
        "stations": json.dumps([clean_station(s) for s in tpl.get("stations", [])][:MAX_STATIONS], ensure_ascii=False),
        "updated_at": time.time(),
    }
    builtin = tpl.get("builtin") or ""
    with core._write_lock, core._connect() as db:
        if builtin:
            db.execute("DELETE FROM study_timeline_templates WHERE builtin=?", (builtin,))
            db.execute(f"INSERT INTO study_timeline_templates(builtin,name,{','.join(fields)}) VALUES(?,?,{','.join('?' * len(fields))})",
                       (builtin, name, *fields.values()))
            return f"builtin:{builtin}"
        own_id = int(str(tpl["id"])[4:]) if str(tpl.get("id", "")).startswith("own:") else None
        name = unique_name(name, _own_names(db, own_id) | set(taken))
        if own_id and db.execute("SELECT 1 FROM study_timeline_templates WHERE id=? AND builtin=''", (own_id,)).fetchone():
            db.execute(f"UPDATE study_timeline_templates SET name=?,{','.join(f'{key}=?' for key in fields)} WHERE id=?",
                       (name, *fields.values(), own_id))
            return f"own:{own_id}"
        new_id = db.execute(f"INSERT INTO study_timeline_templates(builtin,name,{','.join(fields)}) VALUES('',?,{','.join('?' * len(fields))})",
                            (name, *fields.values())).lastrowid
        return f"own:{new_id}"


def restore_default(core, key):
    """Throws away the person's edits to a built-in template."""
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_timeline_templates WHERE builtin=?", (key,))


def set_hidden(core, key, hidden=True):
    with core._write_lock, core._connect() as db:
        if hidden:
            db.execute("INSERT OR IGNORE INTO study_timeline_hidden(builtin) VALUES(?)", (key,))
        else:
            db.execute("DELETE FROM study_timeline_hidden WHERE builtin=?", (key,))


def delete_template(core, template_id):
    """Deletes one of the person's own templates. Built-ins are hidden or restored instead."""
    if not str(template_id).startswith("own:"):
        return
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_timeline_templates WHERE id=? AND builtin=''", (int(str(template_id)[4:]),))


def clean_station(station):
    """A template station with every field present and of the right type."""
    start = _iso(station.get("start"))
    end = _iso(station.get("end")) if start else ""
    if start and (not end or end < start):
        end = start
    fuzzy = station.get("fuzzy") if station.get("fuzzy") in FUZZY_PARTS and start else ""
    kind = station.get("kind") if station.get("kind") in KIND_NAMES else "custom"
    return {"name": str(station.get("name") or KIND_NAMES[kind]).strip()[:NAME_CAP] or KIND_NAMES[kind], "kind": kind,
            "start": start, "end": end, "time": _clock(station.get("time")) if start else "",
            "end_time": _clock(station.get("end_time")) if start else "", "fuzzy": fuzzy,
            "note": str(station.get("note") or "")[:NOTE_CAP], "hint": str(station.get("hint") or "")[:NOTE_CAP]}


def _clock(value):
    value = str(value or "").strip()
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", value)
    return f"{int(match[1])}:{match[2]}" if match and int(match[1]) < 24 and int(match[2]) < 60 else ""


def fuzzy_range(year, month, part):
    """The days 上旬, 中旬 and 下旬 stand for."""
    last = calendar.monthrange(year, month)[1]
    low, high = {"early": (1, 10), "mid": (11, 20), "late": (21, last)}[part]
    return date(year, month, low), date(year, month, high)


# ---------------------------------------------------------------- the shared file format

NAME_CAP, NOTE_CAP, YEAR_CAP, MAX_STATIONS = 80, 300, 40, 100
FILE_CAP = 1_000_000
ENVELOPE_KIND = "route-template"


def to_envelope(tpl, translate=lambda text: text):
    """The template as the shared JSON envelope, in the person's language."""
    return {
        "roostfile": ENVELOPE_KIND, "format": 1,
        "name": translate(tpl["name"]), "year": translate(tpl.get("year") or "") if tpl.get("year") else "",
        "note": translate(tpl["note"]) if tpl.get("note") else "", "made": tpl.get("made") or today().isoformat(),
        "color": tpl.get("color") or "",
        "stations": [{
            "name": translate(s["name"]), "kind": s["kind"], "start": s["start"], "end": s["end"], "time": s["time"],
            "end_time": s["end_time"], "fuzzy": s["fuzzy"],
            "note": translate(s["note"]) if s["note"] else "", "hint": translate(s["hint"]) if s["hint"] else "",
        } for s in (clean_station(station) for station in tpl["stations"])],
    }


def safe_filename(name):
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", str(name)).strip(" .")
    return name[:80] or "route"


def export_template(tpl, folder, translate=lambda text: text):
    """Writes one template as name.route.json in the folder, never over an existing file. Returns the path."""
    data = to_envelope(tpl, translate)
    base = safe_filename(data["name"])
    path = Path(folder) / f"{base}.route.json"
    number = 2
    while path.exists():
        path = Path(folder) / f"{base} ({number}).route.json"
        number += 1
    with open(path, "x", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return path


def _text(data, key, cap, required=False):
    value = data.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise TemplateError("The template file has a field of the wrong type.")
    if len(value) > cap:
        raise TemplateError("The template file has text that is too long.")
    if required and not value.strip():
        raise TemplateError("The template file has no name.")
    return value.strip()


def parse_template(raw):
    """Reads a template file's text or bytes. Data only; anything unexpected raises TemplateError and changes nothing."""
    if isinstance(raw, bytes):
        if len(raw) > FILE_CAP:
            raise TemplateError("The template file is too large.")
        try:
            raw = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise TemplateError("This file is not a template: it is not JSON.") from None
    if len(raw) > FILE_CAP:
        raise TemplateError("The template file is too large.")
    try:
        data = json.loads(raw)
    except ValueError:
        raise TemplateError("This file is not a template: it is not JSON.") from None
    if not isinstance(data, dict) or "roostfile" not in data:
        raise TemplateError("This file is not a Roostfile template.")
    if data["roostfile"] == "checklist-template":
        raise TemplateError("This is a checklist template. Import it on the Checklists page.")
    if data["roostfile"] != ENVELOPE_KIND:
        raise TemplateError("This file is not a Roostfile template.")
    if data.get("format") != 1 or isinstance(data.get("format"), bool):
        raise TemplateError("This template was made by a newer version and cannot be read here.")
    name = _text(data, "name", NAME_CAP, required=True)
    year, note, made = _text(data, "year", YEAR_CAP), _text(data, "note", NOTE_CAP), _text(data, "made", 10)
    color = _text(data, "color", 7)
    if color and not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
        color = ""
    stations = data.get("stations", [])
    if not isinstance(stations, list):
        raise TemplateError("The template file has a field of the wrong type.")
    if len(stations) > MAX_STATIONS:
        raise TemplateError("The template has more than 100 stations.")
    cleaned = []
    for station in stations:
        if not isinstance(station, dict):
            raise TemplateError("The template file has a field of the wrong type.")
        values = {key: _text(station, key, NAME_CAP if key == "name" else 40 if key in ("kind", "start", "end", "time", "end_time", "fuzzy") else NOTE_CAP)
                  for key in ("name", "kind", "start", "end", "time", "end_time", "fuzzy", "note", "hint")}
        cleaned.append(clean_station(values))  # Dates, times and parts of a month that do not make sense are dropped.
    return {"id": "", "builtin": "", "preset": guess_route(name, note) or "blank", "name": name, "color": color,
            "year": year, "note": note, "made": _iso(made) or today().isoformat(), "stations": cleaned,
            "overridden": False, "hidden": False}


def import_template(core, raw, taken=()):
    """Adds a template from a file's contents as the person's own. Returns its id; a clashing name becomes "name (2)"."""
    tpl = parse_template(raw)
    return save_template(core, tpl, taken)


# ---------------------------------------------------------------- routes

def add_route(core, source="blank", name=None, cycle=None):
    """A new line at the bottom of the map, copied from a template. Returns its id.

    source is a built-in key, a template id, or a template dict. Later edits to the
    template do not reach this route.
    """
    if isinstance(source, dict):
        tpl = source
    elif source == "blank" or not source:
        tpl = {"id": "", "preset": "blank", "name": BLANK_NAME, "color": "", "year": "", "stations": []}
    else:
        tpl = template(core, source) or {"id": "", "preset": "blank", "name": BLANK_NAME, "color": "", "year": "", "stations": []}
    now = time.time()
    with core._write_lock, core._connect() as db:
        position = db.execute("SELECT COALESCE(MAX(position),0)+1 FROM study_timeline_routes").fetchone()[0]
        route_id = db.execute(
            "INSERT INTO study_timeline_routes(preset,name,color,position,created_at,template,cycle) VALUES(?,?,?,?,?,?,?)",
            (tpl.get("preset") or "blank", (name or tpl["name"]).strip()[:NAME_CAP] or BLANK_NAME,
             _next_color(db, tpl.get("color") or ""), position, now, tpl.get("id") or "",
             tpl.get("year", "") if cycle is None else cycle)).lastrowid
        for seq, station in enumerate(clean_station(s) for s in tpl["stations"]):
            db.execute(
                "INSERT INTO study_timeline_stations(route_id,seq,name,kind,date_start,date_end,time,end_time,fuzzy,note,hint,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (route_id, seq, station["name"], station["kind"], station["start"], station["end"], station["time"],
                 station["end_time"], station["fuzzy"], station["note"], station["hint"], now))
        _resequence(db, route_id)
    return route_id


def rename_route(core, route_id, name):
    name = str(name).strip()[:NAME_CAP]
    if name:
        with core._write_lock, core._connect() as db:
            db.execute("UPDATE study_timeline_routes SET name=? WHERE id=?", (name, route_id))


def set_cycle(core, route_id, cycle):
    with core._write_lock, core._connect() as db:
        db.execute("UPDATE study_timeline_routes SET cycle=? WHERE id=?", (str(cycle).strip()[:YEAR_CAP], route_id))


def delete_route(core, route_id):
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_timeline_routes WHERE id=?", (route_id,))


def set_archived(core, route_id, archived=True):
    """Archived routes leave the map but keep everything, and can come back."""
    with core._write_lock, core._connect() as db:
        db.execute("UPDATE study_timeline_routes SET archived=? WHERE id=?", (int(bool(archived)), route_id))


def move_route(core, route_id, step):
    """Up or down one line on the map."""
    with core._write_lock, core._connect() as db:
        ids = [row[0] for row in db.execute("SELECT id FROM study_timeline_routes WHERE archived=0 ORDER BY position,id")]
        if route_id not in ids:
            return
        at = ids.index(route_id)
        to = max(0, min(len(ids) - 1, at + step))
        ids.insert(to, ids.pop(at))
        for position, rid in enumerate(ids):
            db.execute("UPDATE study_timeline_routes SET position=? WHERE id=?", (position, rid))


def _clean_dates(start, end):
    start = _iso(start)
    end = _iso(end) if start else ""
    if start and (not end or end < start):
        end = start
    return start, end


def _iso(value):
    if not value:
        return ""
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        return ""


def add_station(core, route_id, name, kind="custom", start="", end="", at="", end_time="", fuzzy="", note="",
                file_id=None, sentence="", hint=""):
    start, end = _clean_dates(start, end)
    with core._write_lock, core._connect() as db:
        seq = db.execute("SELECT COALESCE(MAX(seq),-1)+1 FROM study_timeline_stations WHERE route_id=?", (route_id,)).fetchone()[0]
        if start:  # A dated station goes after the last station dated on or before it.
            rows = db.execute("SELECT seq,date_start FROM study_timeline_stations WHERE route_id=? ORDER BY seq", (route_id,)).fetchall()
            later = [row["seq"] for row in rows if row["date_start"] and row["date_start"] > start]
            if later:
                seq = later[0]
                db.execute("UPDATE study_timeline_stations SET seq=seq+1 WHERE route_id=? AND seq>=?", (route_id, seq))
        station_id = db.execute(
            "INSERT INTO study_timeline_stations(route_id,seq,name,kind,date_start,date_end,time,end_time,fuzzy,note,hint,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (route_id, seq, str(name).strip()[:NAME_CAP] or KIND_NAMES["custom"], kind if kind in KIND_NAMES else "custom",
             start, end, _clock(at) if start else "", _clock(end_time) if start else "", fuzzy if fuzzy in FUZZY_PARTS and start else "",
             str(note)[:NOTE_CAP], str(hint)[:NOTE_CAP], time.time())).lastrowid
        if file_id:
            db.execute("INSERT OR REPLACE INTO study_timeline_sources(station_id,file_id,sentence) VALUES(?,?,?)", (station_id, file_id, sentence[:300]))
        _resequence(db, route_id)
    return station_id


def update_station(core, station_id, **fields):
    """Changes any of a station's fields. Editing its dates confirms a drafted date."""
    allowed = {"name", "kind", "date_start", "date_end", "time", "end_time", "fuzzy", "note", "hint", "done", "draft"}
    with core._write_lock, core._connect() as db:
        row = db.execute("SELECT * FROM study_timeline_stations WHERE id=?", (station_id,)).fetchone()
        if row is None:
            return
        values = {key: value for key, value in fields.items() if key in allowed}
        if "date_start" in values or "date_end" in values:
            end = values.get("date_end", row["date_end"])
            if "date_end" not in values and row["date_end"] == row["date_start"]:
                end = values["date_start"]  # A one-day station stays one day when it moves.
            values["date_start"], values["date_end"] = _clean_dates(values.get("date_start", row["date_start"]), end)
            values.setdefault("draft", 0)
            if not values["date_start"]:
                values.update(time="", end_time="", fuzzy="", draft=0)
        for key in ("time", "end_time"):
            if key in values:
                values[key] = _clock(values[key])
        if "fuzzy" in values and values["fuzzy"] not in FUZZY_PARTS:
            values["fuzzy"] = ""
        if "kind" in values and values["kind"] not in KIND_NAMES:
            values["kind"] = "custom"
        if "name" in values:
            values["name"] = str(values["name"]).strip()[:NAME_CAP] or row["name"]
        for key in ("note", "hint"):
            if key in values:
                values[key] = str(values[key])[:NOTE_CAP]
        if "done" in values:
            values["done"] = int(bool(values["done"]))
            values["done_at"] = time.time() if values["done"] else 0
        if "draft" in values:
            values["draft"] = int(bool(values["draft"]))
        if values:
            db.execute(f"UPDATE study_timeline_stations SET {','.join(f'{key}=?' for key in values)} WHERE id=?", (*values.values(), station_id))
        if "file_id" in fields and fields["file_id"]:
            db.execute("INSERT OR REPLACE INTO study_timeline_sources(station_id,file_id,sentence) VALUES(?,?,?)",
                       (station_id, fields["file_id"], str(fields.get("sentence", ""))[:300]))
        _resequence(db, row["route_id"])


def set_done(core, station_id, done=True):
    update_station(core, station_id, done=done)


def delete_station(core, station_id):
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_timeline_stations WHERE id=?", (station_id,))


def can_move_station(stations, index, step):
    """Two dated stations always stay in date order, so only a swap that keeps it is allowed."""
    other = index + step
    if not 0 <= other < len(stations):
        return False
    return not (stations[index]["date_start"] and stations[other]["date_start"])


def move_station(core, station_id, step):
    """One place left or right along its route. Returns whether it moved."""
    with core._write_lock, core._connect() as db:
        row = db.execute("SELECT route_id FROM study_timeline_stations WHERE id=?", (station_id,)).fetchone()
        if row is None:
            return False
        rows = [dict(r) for r in db.execute("SELECT id,date_start FROM study_timeline_stations WHERE route_id=? ORDER BY seq,id", (row["route_id"],))]
        index = next(i for i, r in enumerate(rows) if r["id"] == station_id)
        if not can_move_station(rows, index, step):
            return False
        rows.insert(index + step, rows.pop(index))
        for seq, r in enumerate(rows):
            db.execute("UPDATE study_timeline_stations SET seq=? WHERE id=?", (seq, r["id"]))
        _resequence(db, row["route_id"])
        return True


def _resequence(db, route_id):
    """Dated stations always run in date order; undated ones keep their places between them."""
    rows = db.execute("SELECT id,date_start,date_end FROM study_timeline_stations WHERE route_id=? ORDER BY seq,id", (route_id,)).fetchall()
    slots = [index for index, row in enumerate(rows) if row["date_start"]]
    dated = sorted((rows[index] for index in slots), key=lambda row: (row["date_start"], row["date_end"]))
    order = list(rows)
    for slot, row in zip(slots, dated):
        order[slot] = row
    for seq, row in enumerate(order):
        db.execute("UPDATE study_timeline_stations SET seq=? WHERE id=?", (seq, row["id"]))


def routes(core, archived=False):
    """Routes on the map (or the archived ones) with their stations in order, and each station's source files."""
    with core._connect() as db:
        found = [dict(row) for row in db.execute("SELECT * FROM study_timeline_routes WHERE archived=? ORDER BY position,id", (int(bool(archived)),))]
        ids = [route["id"] for route in found]
        marks = ",".join("?" * len(ids))
        stations = [dict(row) for row in db.execute(f"SELECT * FROM study_timeline_stations WHERE route_id IN ({marks}) ORDER BY route_id,seq,id", ids)] if ids else []
        sources = db.execute("SELECT s.station_id,s.file_id,s.sentence,f.name FROM study_timeline_sources s JOIN files f ON f.id=s.file_id").fetchall()
    by_station = {}
    for row in sources:
        by_station.setdefault(row["station_id"], []).append({"file_id": row["file_id"], "sentence": row["sentence"], "name": row["name"]})
    by_route = {route["id"]: route for route in found}
    for route in found:
        route["stations"] = []
    for station in stations:
        station["sources"] = by_station.get(station["id"], [])
        if station["route_id"] in by_route:
            by_route[station["route_id"]]["stations"].append(station)
    return found


def route_as_template(route, keep_dates=True, hint_text=None):
    """A route's stations as a new template of the person's own.

    With keep_dates False the dates become hints ("Last cycle: Mar 14"), so the template
    carries the experience without pretending to know next year's dates.
    """
    hint_text = hint_text or _default_hint
    stations = []
    for s in route["stations"]:
        item = {"name": s["name"], "kind": s["kind"], "start": s["date_start"], "end": s["date_end"], "time": s["time"],
                "end_time": s["end_time"], "fuzzy": s["fuzzy"], "note": s["note"], "hint": s["hint"]}
        if not keep_dates and s["date_start"]:
            item.update(start="", end="", time="", end_time="", fuzzy="", hint=hint_text(s))
        stations.append(item)
    return {"id": "", "builtin": "", "preset": route.get("preset") or "blank", "name": route["name"], "color": route["color"],
            "year": route.get("cycle", "") if keep_dates else "", "note": "", "made": today().isoformat(), "stations": stations}


def _default_hint(station):
    start, end = station["date_start"], station["date_end"] or station["date_start"]
    return f"Last cycle: {start}" + (f" to {end}" if end != start else "")


def bump_year(label):
    """The next cycle's label: every year in it moves on by one ("2027 届" becomes "2028 届")."""
    return re.sub(r"(?<!\d)(19|20)(\d{2})(?!\d)", lambda m: str(int(m[0]) + 1), str(label or ""))


def _next_year(value):
    day = date.fromisoformat(value)
    try:
        return day.replace(year=day.year + 1).isoformat()
    except ValueError:  # 29 February
        return day.replace(year=day.year + 1, day=28).isoformat()


def needs_new_cycle(route, on=None):
    """True once every dated station on the route is behind it, so next year's round can begin."""
    on = on or today()
    dated = [s for s in route["stations"] if s["date_start"]]
    if not dated or route.get("archived"):
        return False
    return all((s.get("state") or station_state(s, on)) in PASSED for s in dated)


def start_new_cycle(core, route_id, shift=False, archive=True, hint_text=None, cycle=None):
    """Starts next year's round of a route. Returns the new route's id.

    The new route has the same stations with empty dates; last cycle's dates are kept as
    hints. With shift, every date moves on by a year instead, marked as a draft to confirm.
    The old route is archived (hidden, never deleted) unless archive is False.
    """
    hint_text = hint_text or _default_hint
    with core._connect() as db:
        old = db.execute("SELECT * FROM study_timeline_routes WHERE id=?", (route_id,)).fetchone()
        stations = [dict(row) for row in db.execute("SELECT * FROM study_timeline_stations WHERE route_id=? ORDER BY seq,id", (route_id,))]
    if old is None:
        return None
    now = time.time()
    with core._write_lock, core._connect() as db:
        if archive:
            db.execute("UPDATE study_timeline_routes SET archived=1 WHERE id=?", (route_id,))
        new_id = db.execute(
            "INSERT INTO study_timeline_routes(preset,name,color,position,created_at,template,cycle,previous_id) VALUES(?,?,?,?,?,?,?,?)",
            (old["preset"], old["name"], old["color"] if archive else _next_color(db, old["color"]), old["position"] if archive else old["position"] + 1,
             now, old["template"], bump_year(old["cycle"]) if cycle is None else cycle, route_id)).lastrowid
        if not archive:
            db.execute("UPDATE study_timeline_routes SET position=position+1 WHERE archived=0 AND position>? AND id<>?", (old["position"], new_id))
        for seq, s in enumerate(stations):
            dated = bool(s["date_start"])
            hint = hint_text(s) if dated else s["hint"]
            if shift and dated:
                values = (_next_year(s["date_start"]), _next_year(s["date_end"] or s["date_start"]), s["time"], s["end_time"], s["fuzzy"], 1)
            else:
                values = ("", "", "", "", "", 0)
            db.execute(
                "INSERT INTO study_timeline_stations(route_id,seq,name,kind,date_start,date_end,time,end_time,fuzzy,draft,note,hint,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (new_id, seq, s["name"], s["kind"], *values, s["note"], hint, now))
        _resequence(db, new_id)
    return new_id


def get_meta(core, key, default=""):
    with core._connect() as db:
        row = db.execute("SELECT value FROM study_timeline_meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(core, key, value):
    with core._write_lock, core._connect() as db:
        db.execute("INSERT INTO study_timeline_meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def dismiss(core, file_id, signature):
    with core._write_lock, core._connect() as db:
        db.execute("INSERT OR IGNORE INTO study_timeline_dismissed(file_id,signature) VALUES(?,?)", (file_id, signature))


def dismissed(core):
    with core._connect() as db:
        return {(row[0], row[1]) for row in db.execute("SELECT file_id,signature FROM study_timeline_dismissed")}


# ---------------------------------------------------------------- where everyone is today

def _day(value):
    return date.fromisoformat(value) if value else None


def station_state(station, on=None):
    """done (ticked), past (its day has gone), now (today falls in it), upcoming, or tbd (no date yet)."""
    on = on or today()
    if station.get("done"):
        return "done"
    start, end = _day(station.get("date_start")), _day(station.get("date_end") or station.get("date_start"))
    if not start:
        return "tbd"
    if end < on:
        return "past"
    if start <= on:
        return "now"
    return "upcoming"


PASSED = ("done", "past")


def annotate(route_list, on=None):
    """Adds each station's state, the route's next stop and where its train sits. Returns the list."""
    on = on or today()
    for route in route_list:
        stations = route["stations"]
        reached = False
        for station in reversed(stations):  # Anything before a station already reached has been passed.
            state = station_state(station, on)
            if reached and state in ("tbd", "upcoming") and not station.get("date_start"):
                state = "past"
            station["state"] = state
            reached = reached or state in ("done", "past", "now")
        route["next"] = next((s for s in stations if s["state"] not in PASSED), None)
        route["next_dated"] = next((s for s in stations if s["state"] in ("now", "upcoming")), None)
        route["train"] = train_spot(route, on)
    return route_list


def days_until(station, on=None):
    on = on or today()
    start = _day(station.get("date_start"))
    return None if start is None else (start - on).days


def next_stop(route_list, on=None):
    """(route, station, days) for the next dated station across all routes, or None.

    A station starting today comes first, then one already under way (a registration
    window), then the soonest ahead.
    """
    on = on or today()
    best = None
    for route in route_list:
        for station in route["stations"]:
            state = station.get("state") or station_state(station, on)
            if state not in ("now", "upcoming"):
                continue
            start, end = _day(station["date_start"]), _day(station["date_end"] or station["date_start"])
            key = (max(0, (start - on).days), start < on, end, route.get("position", 0))
            if best is None or key < best[0]:
                best = (key, route, station)
    if best is None:
        return None
    return best[1], best[2], max(0, (_day(best[2]["date_start"]) - on).days)


def train_spot(route, on=None):
    """(from index, to index, share of the way) for the little train on a route.

    It sits between the last station passed and the next one, placed by date when both
    have dates. from is -1 before the first station; to equals len(stations) past the last.
    """
    on = on or today()
    stations = route["stations"]
    states = [s.get("state") or station_state(s, on) for s in stations]
    nows = [i for i, state in enumerate(states) if state == "now"]
    if nows:  # Under way: the train is pulling into the latest station happening now.
        return nows[-1] - 1, nows[-1], .82
    last = max((i for i, state in enumerate(states) if state in PASSED), default=-1)
    following = last + 1
    if following >= len(stations):
        return last, len(stations), .5
    target = stations[following]
    if last < 0:
        return -1, following, .5
    left = _day(stations[last]["date_end"] or stations[last]["date_start"])
    right = _day(target["date_start"])
    if left and right and right > left:
        share = (on - left).days / max(1, (right - left).days)
        return last, following, max(.15, min(.85, share))
    return last, following, .4


def layout_columns(route_list, on=None):
    """A column for every station so that dates read left to right across all routes.

    Stations on the same date share a column (an interchange); undated stations only keep
    their order within the route and stay right of today unless already passed. Returns
    ({station id: column}, column count, today's column as a float).
    """
    on = on or today()
    col, chains, groups = {}, [], {}
    pending = []
    for route in route_list:
        chain = route["stations"]
        chains.append(chain)
        seen = {}
        last_passed = max((i for i, s in enumerate(chain) if (s.get("state") or station_state(s, on)) in PASSED), default=-1)
        for index, station in enumerate(chain):
            col[station["id"]] = 0
            if station["date_start"]:
                k = seen.get(station["date_start"], 0)
                seen[station["date_start"]] = k + 1
                groups.setdefault((station["date_start"], k), []).append(station["id"])
            elif index > last_passed and not station.get("done"):
                pending.append(station["id"])
    keys = sorted(groups)
    on_iso = on.isoformat()
    for _ in range(400):
        changed = False

        def push(station_id, at_least):
            nonlocal changed
            if col[station_id] < at_least:
                col[station_id] = at_least
                changed = True

        for chain in chains:
            for one, other in zip(chain, chain[1:]):
                push(other["id"], col[one["id"]] + 1)
        for key in keys:
            top = max(col[i] for i in groups[key])
            for i in groups[key]:
                push(i, top)
        for one, other in zip(keys, keys[1:]):
            floor = max(col[i] for i in groups[one]) + 1
            for i in groups[other]:
                push(i, floor)
        reached = [col[i] for key in keys if key[0] <= on_iso for i in groups[key]]
        if reached:
            for i in pending:
                push(i, max(reached) + 1)
        if not changed:
            break
    count = max(col.values(), default=-1) + 1
    today_group = [col[i] for key in keys if key[0] == on_iso for i in groups[key]]
    before = [col[i] for key in keys if key[0] < on_iso for i in groups[key]]
    later = [col[i] for key in keys if key[0] > on_iso for i in groups[key]]
    if today_group:
        today_col = float(min(today_group))
    elif before:
        today_col = max(before) + .5
    elif later:
        today_col = min(later) - .5
    else:
        today_col = -.5
    return col, count, today_col


# ---------------------------------------------------------------- finding dates in text

_MON = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
        r"Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)")
_MONTHS = {name: number for number, names in enumerate(
    (("jan",), ("feb",), ("mar",), ("apr",), ("may",), ("jun",), ("jul",), ("aug",), ("sep",), ("oct",), ("nov",), ("dec",)), 1)
    for name in names}
_ORD = r"(?:st|nd|rd|th)?"

# Order matters: earlier patterns win when two overlap at the same place.
_TOKENS = [
    ("cnr", re.compile(r"(?<!\d)(?:(?P<y>\d{4})\s*年\s*)?(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*[日号]?\s*[-~至到–—]\s*(?P<d2>\d{1,2})\s*[日号]")),
    ("cn", re.compile(r"(?<!\d)(?:(?P<y>\d{4})\s*年\s*)?(?P<m>\d{1,2})\s*月\s*(?:(?P<d>\d{1,2})\s*[日号]|(?P<f>上旬|中旬|下旬|初|底|末))")),
    ("iso", re.compile(r"(?<![\d.])(?P<y>(?:19|20)\d{2})[-/.](?P<m>\d{1,2})[-/.](?P<d>\d{1,2})(?![\d.])")),
    ("en", re.compile(rf"\b(?P<mon>{_MON})\.?\s+(?P<d>\d{{1,2}}){_ORD}\b(?:\s*[-–~]\s*(?P<d2>\d{{1,2}}){_ORD}\b)?(?:,?\s*(?P<y>(?:19|20)\d{{2}})\b)?", re.I)),
    ("en2", re.compile(rf"\b(?P<d>\d{{1,2}}){_ORD}(?:\s*[-–]\s*(?P<d2>\d{{1,2}}){_ORD})?\s+(?:of\s+)?(?P<mon>{_MON})\b\.?(?:,?\s*(?P<y>(?:19|20)\d{{2}})\b)?", re.I)),
    ("time", re.compile(r"(?:(?P<ap>上午|下午|晚上|中午|早上|凌晨)\s*)?(?<![\d.])(?P<h>[01]?\d|2[0-4])\s*:\s*(?P<min>[0-5]\d)(?!\d)(?:\s*(?P<ampm>[ap]\.?\s?m\b\.?))?", re.I)),
    ("time", re.compile(r"(?P<ap>上午|下午|晚上|中午|早上)\s*(?P<h>\d{1,2})\s*[点时](?:\s*(?P<min>\d{1,2})\s*分|(?P<half>半))?")),
    ("time", re.compile(r"\b(?P<h>1[0-2]|0?[1-9])\s*(?P<ampm>[ap]\.?m)\b\.?", re.I)),
    ("md", re.compile(r"(?<![\d.\-/:])(?P<m>\d{1,2})[-/.](?P<d>\d{1,2})(?![\d.\-/%:])")),
    ("day", re.compile(r"(?<![\d月])(?P<d>\d{1,2})\s*[日号]")),
]
_FULL = ("cnr", "cn", "iso", "en", "en2")
_BETWEEN_TIME = re.compile(r"^[\s,，()（）]*(?:(?:星期|周|礼拜)[一二三四五六日天])?[\s,，()（）]*(?:at|from)?\s*$", re.I)
_SEP = re.compile(r"^[\s,，()（）]*(?:(?:星期|周|礼拜)[一二三四五六日天])?[\s,，()（）]*(?:至|到|~|-|–|—|―|to|until|through|thru|till)\s*$", re.I)
_DEADLINE_AFTER = re.compile(r"^\s*(?:\([^)]{0,8}\))?\s*(?:之前|以前|前|止|为止)")
_DEADLINE_BEFORE = re.compile(r"(?:截止|截至|不晚于|deadline|due|by|before|no later than)\W*$", re.I)
_DATEISH = re.compile(r"\d\s*[月/.\-]|\d\s*[日号]|" + _MON + r"\.?\s+\d|\d\s+" + _MON, re.I)

# Keywords that say what a date is for, most specific first.
_KINDS = [
    ("prereg", r"预报名|pre-?registration"),
    ("ticket", r"准考证|admission (?:ticket|card)|exam ticket"),
    ("payment", r"缴费|交费|支付|payment|pay the fee"),
    ("confirm", r"网上确认|现场确认|报名确认|online confirmation"),
    ("scores", r"成绩|出分|查分|分数线|国家线|results?\b|scores?\b"),
    ("adjust", r"调剂"),
    ("retest", r"复试|second round"),
    ("prelim", r"初试|preliminary"),
    ("oral", r"口试|口语|speaking"),
    ("review", r"资格复审|资格审查|复审|qualification"),
    ("test", r"测评|在线测试|网测|online test|assessment"),
    ("hr", r"HR\s*面|hr\s*interview"),
    ("interview2", r"二面|复面|second interview"),
    ("interview1", r"一面|初面|first interview"),
    ("interview", r"面试|终面|三面|群面|interview"),
    ("written", r"笔试|公共科目|行测|申论|written"),
    ("medical", r"体检|政审|medical"),
    ("assess", r"考察|考核"),
    ("publicity", r"公示"),
    ("reply", r"回复|答复|接受|reply|respond|accept"),
    ("sign", r"签约|三方|签署|sign"),
    ("report", r"报到|入职|onboard"),
    ("proposal", r"开题|proposal"),
    ("midterm", r"中期"),
    ("check", r"查重|检测|similarity|plagiarism"),
    ("blind", r"送审|盲审|评阅"),
    ("defense", r"答辩|defen[cs]e"),
    ("degree", r"学位申请|degree"),
    ("expiry", r"有效期|valid until|expir"),
    ("reg", r"报名|注册|registration|register|sign[- ]up|enrol"),
    ("apply", r"网申|投递|申请|application|apply"),
    # After 报名 and 申请, so 报名期限 stays a registration: contracts, leases and IDs that run out.
    ("expiry", r"租期|到期|届满|合同期限|期限至|有效期限|expires?\b"),
    ("exam", r"考试|exam|test\b"),
    ("deadline", r"截止|截至|deadline|due"),
]
_KIND_RES = [(kind, re.compile(pattern, re.I)) for kind, pattern in _KINDS]

_ROUTES = [
    # Not 大学英语: that is a course, and its final exam belongs to the finals, not to CET.
    ("cet", r"四六级|四级|六级|CET"),
    ("xuandiao", r"选调"),
    ("shiye", r"事业单位|事业编|教师招聘|教招"),
    ("guokao", r"国考|中央机关|国家公务员|national civil service"),
    ("shengkao", r"省考|省.{0,12}公务员|provincial"),
    ("guokao", r"公务员|civil service"),
    ("kaoyan", r"考研|研究生招生|硕士研究生|研招|初试|复试|调剂|postgraduate|graduate admission"),
    ("lunwen", r"论文|答辩|查重|盲审|开题|学位|thesis|dissertation"),
    ("zhaopin", r"offer|录用意向|意向书|校招|秋招|春招|实习|面试|入职|三方|招聘|recruit|internship|job"),
    ("qimo", r"期末|考试安排|课程|复习|final exam|finals"),
]
_ROUTE_RES = [(key, re.compile(pattern, re.I)) for key, pattern in _ROUTES]
_KIND_ROUTE = {"reply": "zhaopin", "sign": "zhaopin", "offer": "zhaopin", "apply": "zhaopin", "defense": "lunwen",
               "check": "lunwen", "blind": "lunwen", "proposal": "lunwen", "prelim": "kaoyan", "retest": "kaoyan",
               "adjust": "kaoyan", "oral": "cet"}


def normalize(text):
    """Full-width digits and the radical forms some PDFs use for 月 and 日 become plain characters."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    text = re.sub(r"[:]\s*\n\s*", ":", text)  # "报名时间：\n2026年..." on two lines
    text = re.sub(r"\n\s*(?=(?:至|到|~|–|—)\s*\d)", "", text)  # A range broken across lines
    return text


def tidy(text):
    """The sentence as shown: Chinese punctuation back where the normalising took it away."""
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"(?<=[一-鿿]):", "：", text)
    text = re.sub(r"\((?=[一-鿿])", "（", text)
    text = re.sub(r"(?<=[一-鿿])\)", "）", text)
    return text[:160]


def _sentences(text):
    for line in re.split(r"[\n\r]+", text):
        for part in re.split(r"[。；;！？!?]|\.\s+(?=[A-Z])", line):
            part = part.strip()
            if part and re.search(r"\d", part) and _DATEISH.search(part):
                yield part


def _tokens(sentence):
    found = []
    for priority, (kind, pattern) in enumerate(_TOKENS):
        for match in pattern.finditer(sentence):
            found.append((match.start(), -(match.end() - match.start()), priority, kind, match))
    found.sort()
    picked, reach = [], -1
    for start, _, _, kind, match in found:
        if start >= reach:
            picked.append((kind, match))
            reach = match.end()
    return picked


def _group(match, name):
    return match[name] if name in match.re.groupindex else None


def _month_of(match):
    if "mon" in match.re.groupindex and match["mon"]:
        return _MONTHS[match["mon"][:3].lower()]
    return int(match["m"])


def _time_of(match):
    hour, minute = int(match["h"]), int(_group(match, "min") or 0)
    if _group(match, "half"):
        minute = 30
    marker = _group(match, "ap") or ""
    ampm = (_group(match, "ampm") or "").lower().replace(".", "").replace(" ", "")
    if (marker in ("下午", "晚上") or ampm == "pm") and hour < 12:
        hour += 12
    if (marker == "凌晨" or ampm == "am") and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return ""
    return f"{hour}:{minute:02d}"


def _valid(y, m, d):
    try:
        return date(y, m, d)
    except (ValueError, TypeError):
        return None


def _guess_year(m, d, anchor, ref):
    """A year for a date written without one: the nearest earlier date in the text, else the file's own time."""
    if anchor is not None:
        year = anchor.year + (1 if m < anchor.month - 3 else 0)
        return year
    for year in (ref.year, ref.year + 1, ref.year - 1):
        found = _valid(year, m, min(d, 28))
        if found and -120 <= (found - ref).days <= 245:
            return year
    return ref.year


_FUZZY = {"上旬": ("early", 1, 10), "初": ("early", 1, 10), "中旬": ("mid", 11, 20), "下旬": ("late", 21, 31),
          "底": ("late", 21, 31), "末": ("late", 21, 31)}


def extract_dates(text, ref=None):
    """Labelled dates in a text: [{start, end, time, end_time, fuzzy, kind, label, sentence, year_guessed, deadline}].

    Handles 2026年10月15日至10月24日, 12月19-20日, 2026-10-15 to 2026-10-24, Oct 15-24, 2026,
    15 October 2026, times such as 8:00 or 下午2点, 上旬/中旬/下旬, and 请于…前 deadlines. A date
    with no year takes it from the date before it in the same text, else from ref (the
    file's saved day). Only sentences that say what the date is for are returned.
    """
    ref = ref or today()
    text = normalize(text)
    anchor, results = None, []
    for sentence in _sentences(text):
        tokens = _tokens(sentence)
        index = 0
        while index < len(tokens):
            kind, match = tokens[index]
            if kind not in _FULL:
                index += 1
                continue
            begin = match.start()
            month = _month_of(match)
            year_text = match["y"]
            year_guessed = not year_text
            fuzzy = match["f"] if "f" in match.re.groupindex else None
            if fuzzy:
                name, low, high = _FUZZY[fuzzy]
                year = int(year_text) if year_text else _guess_year(month, low, anchor, ref)
                high = min(high, calendar.monthrange(year, month)[1]) if 1 <= month <= 12 else high
                if fuzzy in ("底", "末"):
                    low = high - 6
                start, end = _valid(year, month, low), _valid(year, month, high)
            else:
                day = int(match["d"])
                year = int(year_text) if year_text else _guess_year(month, day, anchor, ref)
                start = _valid(year, month, day)
                end = start
                name = ""
                second = match["d2"] if "d2" in match.re.groupindex else None
                if start and second:
                    end = _valid(year, month, int(second)) or start
            if start is None:
                index += 1
                continue
            at = end_time = ""
            last = match
            step = index + 1
            if step < len(tokens) and tokens[step][0] == "time" and _BETWEEN_TIME.match(sentence[last.end():tokens[step][1].start()]):
                at = _time_of(tokens[step][1])
                last = tokens[step][1]
                step += 1
            if step < len(tokens) and _SEP.match(sentence[last.end():tokens[step][1].start()]):
                kind2, other = tokens[step]
                if kind2 == "time" and at:
                    end_time = _time_of(other)
                    last, step = other, step + 1
                elif kind2 in _FULL or kind2 in ("md", "day"):
                    month2 = _month_of(other) if kind2 != "day" else start.month
                    year2 = int(other["y"]) if kind2 in _FULL and other["y"] else start.year
                    day2 = int(other["d"])
                    candidate = _valid(year2, month2, day2)
                    if candidate and candidate < start and not (kind2 in _FULL and other["y"]):
                        candidate = _valid(year2 + 1, month2, day2) if kind2 != "day" else _valid(
                            start.year + (start.month == 12), start.month % 12 + 1, day2)
                    if candidate and candidate >= start and (candidate - start).days <= 366:
                        end = candidate
                        if kind2 in ("cnr", "en", "en2") and other["d2"]:
                            end = _valid(end.year, end.month, int(other["d2"])) or end
                        last, step = other, step + 1
                        if step < len(tokens) and tokens[step][0] == "time" and _BETWEEN_TIME.match(sentence[last.end():tokens[step][1].start()]):
                            end_time = _time_of(tokens[step][1])
                            last, step = tokens[step][1], step + 1
            before, after = sentence[:begin], sentence[last.end():]
            deadline = bool(_DEADLINE_AFTER.match(after) or _DEADLINE_BEFORE.search(before[-16:]))
            what = _kind_of(before, after, deadline)
            anchor = end
            if what:
                results.append({
                    "start": start.isoformat(), "end": end.isoformat(), "time": at, "end_time": end_time,
                    "fuzzy": name, "kind": what, "label": _label(before, after, what), "sentence": tidy(sentence),
                    "written": tidy(sentence[begin:last.end()]),
                    "year_guessed": year_guessed, "deadline": deadline,
                })
            index = step
    return results


def _kind_of(before, after, deadline):
    near = before[-24:]
    for text in (near, after[:24], before):
        for kind, pattern in _KIND_RES:
            if pattern.search(text):
                return kind
    return "deadline" if deadline else ""


def _label(before, after, kind):
    """The words the document used for the date, such as 笔试时间 or 网上报名时间."""
    label = re.split(r"[,，、]", before)[-1]
    label = re.sub(r"^\s*[\d一二三四五六七八九十]+\s*[、.)）]\s*", "", label)
    label = label.strip(" :：-—~(（[【").strip()
    label = re.sub(r"(?:请于|请在|应于|将于|定于|拟于|于|在|为|是|(?:^|\s)(?:from|on|at|by|before|until|is))\s*$", "", label, flags=re.I).strip(" :：")
    if not label or len(label) > 24:
        tail = re.sub(r"^\s*(?:\([^)]*\))?\s*(?:之前|以前|前|止|为止)?", "", after).strip(" ,，:：")
        label = (tail[:14] if tail else "") or KIND_NAMES.get(kind, "")
    return label


def guess_route(name, text=""):
    """Which preset a document belongs to, from its name and opening lines. None when unclear."""
    blob = normalize(f"{name}\n{text[:600]}")
    for key, pattern in _ROUTE_RES:
        if pattern.search(blob):
            return key
    return None


# ---------------------------------------------------------------- suggestions from the library

NOTE_FOLDERS = ("栖档 AI 笔记", "Roostfile AI notes")  # agent_bridge.NOTE_FOLDERS (no import: this file is loaded by the window)
DOC_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".heic", ".bmp", ".gif", ".tif", ".tiff")
SCAN_LIMIT = 300
TEXT_LIMIT = 12000


def library_dates(core, cache=None, limit=SCAN_LIMIT):
    """Dates found in the archive's text, newest PDFs and pictures first. cache maps file id to results."""
    cache = cache if cache is not None else {}
    marks = ",".join("?" * len(DOC_EXTS))
    with core._connect() as db:
        rows = db.execute(
            f"SELECT f.id,f.name,f.path,f.mtime,f.indexed_at,substr(b.text,1,{TEXT_LIMIT}) AS text FROM files f JOIN file_bodies b ON b.file_id=f.id"
            f" WHERE f.missing=0 AND b.text<>'' AND b.text GLOB '*[0-9]*'"
            f" ORDER BY (lower(f.ext) IN ({marks})) DESC, f.mtime DESC LIMIT ?", (*DOC_EXTS, int(limit))).fetchall()
    found = []
    for row in rows:
        if any(part in NOTE_FOLDERS for part in Path(row["path"] or "").parts):
            continue  # Notes an AI assistant wrote repeat dates from real documents; they are not a source.
        key = (row["id"], row["indexed_at"])
        if key not in cache:
            ref = date.fromtimestamp(row["mtime"]) if row["mtime"] else today()
            dates = extract_dates(row["text"], ref)
            route = guess_route(row["name"], row["text"]) if dates else None
            cache[key] = [{**item, "file_id": row["id"], "file_name": row["name"], "mtime": row["mtime"],
                           "preset": route or _KIND_ROUTE.get(item["kind"])} for item in dates]
        found.extend(cache[key])
    return found


def signature(item):
    return f"{item['kind']}|{item['start']}|{item['end']}"


def suggestions(core, route_list, found, on=None):
    """What to offer for each found date: fill a waiting station, update one, add one, or start a route.

    Dates already on the map and dismissed ones are left out. Upcoming dates come first.
    """
    on = on or today()
    gone = dismissed(core)
    offers, seen = [], set()
    for item in found:
        sig = signature(item)
        if (item["file_id"], sig) in gone or (item["file_id"], sig) in seen:
            continue
        seen.add((item["file_id"], sig))
        route = next((r for r in route_list if item["preset"] and r["preset"] == item["preset"]), None)
        among = [route] if route else route_list if not item["preset"] else []
        if any(s["date_start"] == item["start"] and s["date_end"] == item["end"] and _same_step(s["kind"], item["kind"])
               for r in among for s in r["stations"]):
            continue  # Already on that line.
        if any(source["file_id"] == item["file_id"] and s["date_start"] == item["start"]
               for r in route_list for s in r["stations"] for source in s["sources"]):
            continue
        offer = {**item, "signature": sig, "route_id": route["id"] if route else None,
                 "route_name": route["name"] if route else BUILTINS.get(item["preset"] or "", {}).get("name", ""),
                 "station_id": None, "mode": "add" if route else ("new" if item["preset"] else "choose")}
        if route:
            match = next((s for s in route["stations"] if _same_step(s["kind"], item["kind"]) and not s["done"]), None)
            if match is not None:
                offer["station_id"] = match["id"]
                offer["station_name"] = match["name"]
                offer["mode"] = "fill" if not match["date_start"] else "update"
        offers.append(offer)
    def order(offer):
        gone_by = offer["end"] < on.isoformat()
        ordinal = date.fromisoformat(offer["start"]).toordinal()
        return gone_by, -ordinal if gone_by else ordinal, -offer["mtime"]

    offers.sort(key=order)
    return offers


def _same_step(kind, other):
    return kind == other or other in SAME_STEP.get(kind, ()) or kind in SAME_STEP.get(other, ())


def accept(core, offer, route_id=None):
    """Puts a suggestion on the map. Returns the station's id."""
    route_id = route_id or offer.get("route_id")
    fields = dict(date_start=offer["start"], date_end=offer["end"], time=offer.get("time", ""),
                  end_time=offer.get("end_time", ""), fuzzy=offer.get("fuzzy", ""), file_id=offer["file_id"], sentence=offer["sentence"])
    if route_id is None:
        route_id = add_route(core, offer.get("preset") or "blank")
        chosen = next(r for r in routes(core) if r["id"] == route_id)
        match = next((s for s in chosen["stations"] if _same_step(s["kind"], offer["kind"])), None)
        if match is not None:
            update_station(core, match["id"], **fields)
            return match["id"]
    elif offer.get("station_id") and offer.get("route_id") == route_id:
        update_station(core, offer["station_id"], **fields)
        return offer["station_id"]
    # A generic kind says little ("Deadline" five times over); the document's own words say what it is.
    generic = offer["kind"] in ("deadline", "exam", "expiry", "custom", "") and offer.get("label")
    name = offer["label"] if generic else KIND_NAMES.get(offer["kind"], offer["label"])
    return add_station(core, route_id, name, offer["kind"], offer["start"], offer["end"],
                       offer.get("time", ""), offer.get("end_time", ""), offer.get("fuzzy", ""), "", offer["file_id"], offer["sentence"])


def cheer_due(core, route_list, on=None):
    """The station that starts today, if Roo has not cheered for today yet."""
    on = on or today()
    if get_meta(core, "cheered") == on.isoformat():
        return None
    for route in route_list:
        for station in route["stations"]:
            if station["date_start"] == on.isoformat() and not station["done"]:
                return route, station
    return None


def mark_cheered(core, on=None):
    set_meta(core, "cheered", (on or today()).isoformat())


# ---------------------------------------------------------------- what is coming, for other apps

def upcoming(core, on=None, days=60):
    """Dated stations from today to `days` ahead (and any under way), soonest first.

    Each is a dict: route, station, start, end, time, end_time, days_left, done, file_ids,
    plus route_id, station_id, kind, cycle and draft. Names and cycles are in the
    interface language. Used by the MCP tools, so the name and keys stay as they are.
    Archived routes are left out.
    """
    from i18n import t  # Pure Python; built-in names are stored as English source text.
    on = on or today()
    last = on + timedelta(days=max(0, int(days)))
    found = []
    for position, route in enumerate(annotate(routes(core), on)):
        for station in route["stations"]:
            start, end = _day(station["date_start"]), _day(station["date_end"] or station["date_start"])
            if start is None or end < on or start > last:
                continue
            found.append({
                "route": t(route["name"]), "station": t(station["name"]), "start": station["date_start"],
                "end": station["date_end"] or station["date_start"], "time": station["time"], "end_time": station["end_time"],
                "days_left": max(0, (start - on).days), "done": bool(station["done"]),
                "file_ids": [source["file_id"] for source in station["sources"]],
                "route_id": route["id"], "station_id": station["id"], "kind": station["kind"], "cycle": t(route["cycle"]) if route.get("cycle") else "",
                "draft": bool(station.get("draft")), "_order": (station["date_start"], _clock_key(station["time"]), position, station["seq"]),
            })
    found.sort(key=lambda item: item["_order"])
    for item in found:
        del item["_order"]
    return found


def _clock_key(value):
    hour, _, minute = (value or "99:99").partition(":")
    return int(hour or 99), int(minute or 99)


# ---------------------------------------------------------------- calendar files (RFC 5545)

ICS_TZ = "Asia/Shanghai"
_VTIMEZONE = ["BEGIN:VTIMEZONE", f"TZID:{ICS_TZ}", "BEGIN:STANDARD", "DTSTART:19700101T000000", "TZOFFSETFROM:+0800",
              "TZOFFSETTO:+0800", "TZNAME:CST", "END:STANDARD", "END:VTIMEZONE"]


def ics_escape(text):
    """TEXT values: backslash, semicolon, comma and line breaks escaped."""
    text = str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return re.sub(r"\r\n|\r|\n", "\\\\n", text)


def ics_fold(line):
    """Lines longer than 75 octets go on in continuation lines that start with a space, never inside a character."""
    out, current, size = [], "", 0
    limit = 75
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > limit:
            out.append(current)
            current, size, limit = " ", 1, 75
        current += char
        size += width
    out.append(current)
    return "\r\n".join(out)


def station_uid(route, station):
    """The same station gets the same UID in every export, so a calendar updates it instead of adding a copy."""
    seed = f"{route['id']}:{route.get('created_at', 0)}:{station['id']}:{station.get('created_at', 0)}"
    return f"{hashlib.sha1(seed.encode()).hexdigest()[:20]}@roostfile.timeline"


def _stamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _local(day, clock):
    hour, minute = (int(part) for part in clock.split(":"))
    return datetime(day.year, day.month, day.day, hour, minute)


def ics_events(route_list, translate=lambda text: text):
    """(events, skipped): a dict per exportable station, and how many had no exact date (TBA or 上旬/中旬/下旬)."""
    events, skipped = [], 0
    for route in route_list:
        for station in route["stations"]:
            start = _day(station["date_start"])
            if start is None or station.get("fuzzy"):
                skipped += 1
                continue
            end = _day(station["date_end"] or station["date_start"])
            summary = f"{translate(route['name'])} \u00b7 {translate(station['name'])}"
            if station.get("draft"):
                summary += f" ({translate('to confirm')})"
            lines = [translate(station["note"])] if station.get("note") else []
            if station.get("hint"):
                lines.append(translate(station["hint"]))
            if end != start and station.get("time"):  # A window over several days: an all-day span, with its hours here.
                lines.append(translate("Opens {time}").format(time=station["time"]))
                if station.get("end_time"):
                    lines.append(translate("Closes {time}").format(time=station["end_time"]))
            lines += [translate("From {file}").format(file=source["name"]) for source in station.get("sources", [])]
            events.append({"uid": station_uid(route, station), "summary": summary, "description": "\n".join(lines),
                           "start": start, "end": end, "time": station.get("time", "") if end == start else "",
                           "end_time": station.get("end_time", "") if end == start else "",
                           "done": bool(station.get("done"))})
    return events, skipped


def to_ics(route_list, translate=lambda text: text, name="Exam routes", now=None):
    """The routes as one iCalendar file. Returns (text, events written, stations skipped)."""
    now = now or datetime.now(timezone.utc)
    events, skipped = ics_events(route_list, translate)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Roostfile//Exam routes//ZH", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
             f"X-WR-CALNAME:{ics_escape(name)}", f"X-WR-TIMEZONE:{ICS_TZ}"]
    if any(event["time"] for event in events):
        lines += _VTIMEZONE
    sequence = int(now.timestamp() // 60)  # Later exports win when a calendar compares them.
    for event in events:
        lines += ["BEGIN:VEVENT", f"UID:{event['uid']}", f"DTSTAMP:{_stamp(now)}", f"LAST-MODIFIED:{_stamp(now)}", f"SEQUENCE:{sequence}"]
        start, end = event["start"], event["end"]
        if event["time"]:
            begins = _local(start, event["time"])
            finishes = _local(end, event["end_time"]) if event["end_time"] else begins + timedelta(hours=1)
            if finishes <= begins:
                finishes = begins + timedelta(hours=1)
            lines += [f"DTSTART;TZID={ICS_TZ}:{begins:%Y%m%dT%H%M%S}", f"DTEND;TZID={ICS_TZ}:{finishes:%Y%m%dT%H%M%S}"]
        else:
            lines += [f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end + timedelta(days=1):%Y%m%d}", "TRANSP:TRANSPARENT"]
        lines.append(f"SUMMARY:{ics_escape(event['summary'])}")
        if event["description"]:
            lines.append(f"DESCRIPTION:{ics_escape(event['description'])}")
        lines += ["STATUS:CONFIRMED", "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{ics_escape(event['summary'])}",
                  "TRIGGER:-P1D", "END:VALARM", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "".join(ics_fold(line) + "\r\n" for line in lines), len(events), skipped


def free_path(folder, base, suffix):
    """folder/base.suffix, or "base (2).suffix" and so on; an existing file is never reused."""
    base = safe_filename(base)
    path = Path(folder) / f"{base}{suffix}"
    number = 2
    while path.exists():
        path = Path(folder) / f"{base} ({number}){suffix}"
        number += 1
    return path


def export_ics(route_list, folder, base, translate=lambda text: text, name="Exam routes"):
    """Writes a new .ics file. Returns (path, events written, stations skipped)."""
    text, count, skipped = to_ics(route_list, translate, name)
    path = free_path(folder, base, ".ics")
    with open(path, "x", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return path, count, skipped


# ---------------------------------------------------------------- Markdown, for note apps

def _md_date(station, translate):
    start, end = station["date_start"], station["date_end"] or station["date_start"]
    if not start:
        return translate("To be announced")
    if station.get("fuzzy") in FUZZY_PARTS:
        part = {"early": "Early in the month", "mid": "Middle of the month", "late": "Late in the month"}[station["fuzzy"]]
        return f"{start[:7]} {translate(part)}"
    text = start + (f" {station['time']}" if station.get("time") else "")
    if end != start:
        text += f" ~ {end[5:] if end[:4] == start[:4] else end}"
    if station.get("end_time"):
        text += f" {station['end_time']}" if end != start else f"\u2013{station['end_time']}"
    return text


def _md_state(station, on, translate):
    state = station.get("state") or station_state(station, on)
    if state == "done":
        return translate("Arrived")
    if state == "past":
        return translate("Passed")
    if state == "tbd":
        return ""
    start, end = _day(station["date_start"]), _day(station["date_end"] or station["date_start"])
    if state == "now":
        return translate("Today") if start == on else translate("Under way")
    days = (start - on).days
    return translate("Tomorrow") if days == 1 else translate("In {days} days").format(days=days)


def _md_text(text):
    return re.sub(r"([\\`*_\[\]<>|#])", r"\\\1", str(text)).replace("\n", " ")


def to_markdown(route_list, on=None, translate=lambda text: text, title="Exam routes"):
    """The whole map as Markdown: a heading per route and a task bullet per station, for Notion, Obsidian, Feishu or Yuque."""
    on = on or today()
    route_list = annotate(route_list, on)
    out = [f"# {_md_text(translate(title))} \u00b7 {on.isoformat()}", ""]
    for route in route_list:
        heading = translate(route["name"]) + (f" \u00b7 {translate(route['cycle'])}" if route.get("cycle") else "")
        out += [f"## {_md_text(heading)}", ""]
        if not route["stations"]:
            out.append(f"- {translate('No stations yet')}")
        for station in route["stations"]:
            box = "x" if station["state"] in PASSED else " "
            parts = [_md_date(station, translate), f"**{_md_text(translate(station['name']))}**"]
            state = _md_state(station, on, translate)
            if state:
                parts.append(state)
            if station.get("draft"):
                parts.append(translate("to confirm"))
            line = f"- [{box}] " + " \u00b7 ".join(parts)
            extras = [_md_text(translate(text)) for text in (station.get("note"), station.get("hint")) if text]
            extras += [_md_text(translate("From {file}").format(file=source["name"])) for source in station.get("sources", [])]
            if extras:
                line += " \u2014 " + "; ".join(extras)
            out.append(line)
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def export_markdown(route_list, folder, base, on=None, translate=lambda text: text, title="Exam routes"):
    path = free_path(folder, base, ".md")
    with open(path, "x", encoding="utf-8") as handle:
        handle.write(to_markdown(route_list, on, translate, title))
    return path
