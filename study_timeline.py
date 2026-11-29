"""Exam routes: deadlines and exam days drawn as lines on a metro map.

A route is one exam or application season (postgraduate exam, national civil
service exam, campus recruiting...). Its stations are the steps: registration,
payment, admission ticket, the exam itself. Presets bring the usual stations,
with dates filled in only where they were checked against official sources for
the current cycle; everything else waits as "to be announced" for the person to
fill in, often from a suggestion found in their own files.

The date finder reads the text already extracted from documents and photos. It
only proposes; nothing becomes a station until someone accepts it.

No Qt here, so the logic can be tested alone and reused on other platforms.
"""
from __future__ import annotations

import calendar
import re
import time
import unicodedata
from datetime import date

from theme import ACCENT, FUN_GOLD, FUN_PINK, FUN_RED, FUN_SKY, FUN_VIOLET

TODAY = None  # Tests pin "today" here so nothing depends on the real date.


def today() -> date:
    return TODAY or date.today()


# ---------------------------------------------------------------- presets

COLORS = (FUN_RED, FUN_SKY, FUN_GOLD, FUN_VIOLET, FUN_PINK, ACCENT)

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

# Stations: (kind, name, start, end, time, note, hint). Dates only where the research
# report verified them for the current cycle (2026 second half / 2027 intake).
PRESETS = {
    "cet": {"name": "CET-4/6", "color": FUN_VIOLET, "stations": [
        ("reg", "Registration", "", "", "", "", "Usually mid-September, at your own school"),
        ("oral", "Speaking test", "2026-11-21", "2026-11-22", "", "CET-4 on Nov 21, CET-6 on Nov 22", ""),
        ("written", "Written exam", "2026-12-12", "", "", "", ""),
        ("scores", "Scores out", "", "", "", "", ""),
    ]},
    "kaoyan": {"name": "Postgraduate exam", "color": FUN_RED, "stations": [
        ("prereg", "Pre-registration", "2026-10-09", "2026-10-12", "", "", ""),
        ("reg", "Formal registration", "2026-10-15", "2026-10-24", "9:00", "Every day 9:00 to 22:00", ""),
        ("confirm", "Online confirmation", "2026-10-15", "2026-10-24", "", "Merged into registration this cycle", ""),
        ("ticket", "Print admission ticket", "", "", "", "", ""),
        ("prelim", "Preliminary exam", "2026-12-19", "2026-12-20", "", "", ""),
        ("scores", "Scores out", "", "", "", "", "Last cycle the national lines came out on Feb 28"),
        ("retest", "Second round", "", "", "", "", ""),
        ("adjust", "Adjustment", "", "", "", "", "Last cycle the adjustment system opened on Apr 8"),
    ]},
    "guokao": {"name": "National civil service exam", "color": FUN_SKY, "stations": [
        ("reg", "Registration", "2026-10-14", "2026-10-24", "", "", ""),
        ("payment", "Payment", "2026-11-01", "2026-11-06", "", "", ""),
        ("ticket", "Print admission ticket", "2026-11-23", "2026-11-29", "", "", ""),
        ("written", "Written exam", "2026-11-29", "", "9:00",
         "Specialised subjects on Nov 28 afternoon; aptitude test 9:00, essay 14:00", ""),
        ("scores", "Scores out", "", "", "", "", ""),
        ("review", "Qualification review", "", "", "", "", ""),
        ("interview", "Interview", "", "", "", "", ""),
        ("medical", "Medical and background check", "", "", "", "", ""),
    ]},
    "shengkao": {"name": "Provincial civil service exam", "color": FUN_GOLD, "stations": [
        ("notice", "Notice published", "", "", "", "", ""),
        ("reg", "Registration", "", "", "", "", ""),
        ("payment", "Payment", "", "", "", "", ""),
        ("ticket", "Print admission ticket", "", "", "", "", ""),
        ("written", "Written exam", "", "", "", "", "Many provinces sat a joint exam in mid-March last cycle"),
        ("scores", "Scores out", "", "", "", "", ""),
        ("review", "Qualification review", "", "", "", "", ""),
        ("interview", "Interview", "", "", "", "", ""),
    ]},
    "xuandiao": {"name": "Xuandiao graduates", "color": FUN_PINK, "stations": [
        ("notice", "Notice published", "", "", "", "", "Provinces open in batches from September to March"),
        ("reg", "Registration", "", "", "", "", ""),
        ("review", "Qualification review", "", "", "", "", ""),
        ("written", "Written exam", "", "", "", "", ""),
        ("interview", "Interview", "", "", "", "", ""),
        ("assess", "Assessment", "", "", "", "", ""),
        ("publicity", "Public notice period", "", "", "", "", ""),
    ]},
    "shiye": {"name": "Public institutions", "color": ACCENT, "stations": [
        ("notice", "Notice published", "", "", "", "", "Joint exams are held about twice a year"),
        ("reg", "Registration", "", "", "", "", ""),
        ("payment", "Payment", "", "", "", "", ""),
        ("ticket", "Print admission ticket", "", "", "", "", ""),
        ("written", "Written exam", "", "", "", "", ""),
        ("interview", "Interview", "", "", "", "", ""),
        ("medical", "Medical check", "", "", "", "", ""),
    ]},
    "zhaopin": {"name": "Campus recruiting", "color": FUN_SKY, "stations": [
        ("apply", "Online application", "", "", "", "", ""),
        ("test", "Online test", "", "", "", "", ""),
        ("interview1", "First interview", "", "", "", "", ""),
        ("interview2", "Second interview", "", "", "", "", ""),
        ("hr", "HR interview", "", "", "", "", ""),
        ("offer", "Offer", "", "", "", "", ""),
        ("reply", "Reply to offer", "", "", "", "", ""),
        ("sign", "Sign agreement", "", "", "", "", ""),
    ]},
    "lunwen": {"name": "Thesis", "color": FUN_VIOLET, "stations": [
        ("proposal", "Proposal", "", "", "", "", ""),
        ("midterm", "Midterm check", "", "", "", "", ""),
        ("check", "Similarity check", "", "", "", "", ""),
        ("blind", "Thesis review", "", "", "", "", ""),
        ("defense", "Defense", "", "", "", "", ""),
        ("degree", "Degree application", "", "", "", "", ""),
    ]},
    "qimo": {"name": "Finals", "color": FUN_GOLD, "stations": [
        ("review_week", "Review week", "", "", "", "", ""),
        ("first_exam", "First exam", "", "", "", "", ""),
        ("last_exam", "Last exam", "", "", "", "", ""),
        ("break", "Holiday begins", "", "", "", "", ""),
    ]},
    "blank": {"name": "New route", "color": "", "stations": []},
}
PRESET_ORDER = ("cet", "kaoyan", "guokao", "shengkao", "xuandiao", "shiye", "zhaopin", "lunwen", "qimo")

# Which kinds count as "the same step" when a found date meets a preset station.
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
        """)


def _next_color(db, preferred=""):
    used = [row[0] for row in db.execute("SELECT color FROM study_timeline_routes")]
    if preferred and preferred not in used:
        return preferred
    return min(COLORS, key=lambda color: (used.count(color), COLORS.index(color)))


def add_route(core, preset="blank", name=None):
    """A new line at the bottom of the map, with the preset's stations. Returns its id."""
    spec = PRESETS.get(preset, PRESETS["blank"])
    now = time.time()
    with core._write_lock, core._connect() as db:
        position = db.execute("SELECT COALESCE(MAX(position),0)+1 FROM study_timeline_routes").fetchone()[0]
        route_id = db.execute(
            "INSERT INTO study_timeline_routes(preset,name,color,position,created_at) VALUES(?,?,?,?,?)",
            (preset if preset in PRESETS else "blank", (name or spec["name"]).strip()[:40] or spec["name"],
             _next_color(db, spec["color"]), position, now)).lastrowid
        for seq, (kind, title, start, end, at, note, hint) in enumerate(spec["stations"]):
            db.execute(
                "INSERT INTO study_timeline_stations(route_id,seq,name,kind,date_start,date_end,time,note,hint,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)", (route_id, seq, title, kind, start, end or start if start else "", at, note, hint, now))
    return route_id


def rename_route(core, route_id, name):
    name = str(name).strip()[:40]
    if name:
        with core._write_lock, core._connect() as db:
            db.execute("UPDATE study_timeline_routes SET name=? WHERE id=?", (name, route_id))


def delete_route(core, route_id):
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_timeline_routes WHERE id=?", (route_id,))


def move_route(core, route_id, step):
    """Up or down one line on the map."""
    with core._write_lock, core._connect() as db:
        ids = [row[0] for row in db.execute("SELECT id FROM study_timeline_routes ORDER BY position,id")]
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
                file_id=None, sentence=""):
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
            "INSERT INTO study_timeline_stations(route_id,seq,name,kind,date_start,date_end,time,end_time,fuzzy,note,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (route_id, seq, str(name).strip()[:40] or KIND_NAMES["custom"], kind, start, end, at, end_time, fuzzy, note, time.time())).lastrowid
        if file_id:
            db.execute("INSERT OR REPLACE INTO study_timeline_sources(station_id,file_id,sentence) VALUES(?,?,?)", (station_id, file_id, sentence[:300]))
        _resequence(db, route_id)
    return station_id


def update_station(core, station_id, **fields):
    allowed = {"name", "kind", "date_start", "date_end", "time", "end_time", "fuzzy", "note", "done"}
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
            if not values["date_start"]:
                values.update(time="", end_time="", fuzzy="")
        if "name" in values:
            values["name"] = str(values["name"]).strip()[:40] or row["name"]
        if "done" in values:
            values["done"] = int(bool(values["done"]))
            values["done_at"] = time.time() if values["done"] else 0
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


def routes(core):
    """Every route with its stations in order, and each station's source files."""
    with core._connect() as db:
        found = [dict(row) for row in db.execute("SELECT * FROM study_timeline_routes ORDER BY position,id")]
        stations = [dict(row) for row in db.execute("SELECT * FROM study_timeline_stations ORDER BY route_id,seq,id")]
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
    ("interview", r"面试|interview"),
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
    ("exam", r"考试|exam|test\b"),
    ("deadline", r"截止|截至|deadline|due"),
]
_KIND_RES = [(kind, re.compile(pattern, re.I)) for kind, pattern in _KINDS]

_ROUTES = [
    ("cet", r"四六级|四级|六级|大学英语|CET"),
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

DOC_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".heic", ".bmp", ".gif", ".tif", ".tiff")
SCAN_LIMIT = 300
TEXT_LIMIT = 12000


def library_dates(core, cache=None, limit=SCAN_LIMIT):
    """Dates found in the archive's text, newest PDFs and pictures first. cache maps file id to results."""
    cache = cache if cache is not None else {}
    marks = ",".join("?" * len(DOC_EXTS))
    with core._connect() as db:
        rows = db.execute(
            f"SELECT f.id,f.name,f.mtime,f.indexed_at,substr(b.text,1,{TEXT_LIMIT}) AS text FROM files f JOIN file_bodies b ON b.file_id=f.id"
            f" WHERE f.missing=0 AND b.text<>'' AND b.text GLOB '*[0-9]*'"
            f" ORDER BY (lower(f.ext) IN ({marks})) DESC, f.mtime DESC LIMIT ?", (*DOC_EXTS, int(limit))).fetchall()
    found = []
    for row in rows:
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
                 "route_name": route["name"] if route else PRESETS.get(item["preset"] or "", {}).get("name", ""),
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
    return add_station(core, route_id, KIND_NAMES.get(offer["kind"], offer["label"]), offer["kind"], offer["start"], offer["end"],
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
