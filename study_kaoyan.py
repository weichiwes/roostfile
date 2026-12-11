"""Kaoyan sprint: the postgraduate entrance exam (考研初试) from countdown to landing.

The exam is two days, sometimes three: politics and a foreign language on the first,
the two subject papers on the second. This module keeps the person's own setup (dates,
subjects, scores, target lines), the list of things to bring, a shelf of revision
books per subject drawn from the archive, and the moment they land a place.

It also tells Roo what to wear and say (roo_state, roo_click_line); the window asks
only while this module is turned on.

No Qt here, so the logic can be tested alone and reused on other platforms. Text
meant for people is English source text; the page and the window translate it.
"""
from __future__ import annotations

import json
import random
import re
import time as _time
from datetime import date, datetime, time, timedelta

TODAY = None  # Tests pin "today" here.
HINT_DAYS = 100  # The home page mentions the exam from about the start of the autumn sprint.


def today() -> date:
    return TODAY or date.today()


def now() -> datetime:
    """This moment; with TODAY pinned by tests, that day at the current time, as the page reads it."""
    return datetime.combine(TODAY, datetime.now().time()) if TODAY else datetime.now()


def dates_set(core) -> bool:
    """Whether the person set the exam days themselves, rather than living with the national defaults."""
    ensure_schema(core)
    with core._connect() as db:
        row = db.execute("SELECT value FROM study_kaoyan_meta WHERE key='settings'").fetchone()
    try:
        return bool(row) and "day1" in json.loads(row[0])
    except ValueError:
        return False


# ---------------------------------------------------------------- the exam itself

# The class of 2027's preliminary exam, as announced (新华网 2026-09-24): Dec 19 and 20, 2026.
DEFAULTS = {
    "cycle": "Class of 2027", "day1": "2026-12-19", "day2": "2026-12-20", "day3": False, "day3_subject": "",
    "day3_hours": 6, "subjects": {"politics": "Politics", "foreign": "English I", "course1": "Mathematics I",
                                  "course2": "408 Computer science"},
    "full": {"politics": 100, "foreign": 100, "course1": 150, "course2": 150},
    "own_keywords": [], "score_day": "", "scores": {},
    "target": {"school": "", "major": "", "retest_total": None, "national_total": None, "national_100": None,
               "national_150": None, "source": ""},
    "landed": None, "todo_done": [], "scores_out": False,
}

SLOTS = (("politics", "Political theory"), ("foreign", "Foreign language"), ("course1", "Subject one"), ("course2", "Subject two"))
CHOICES = {
    "politics": ("Politics",),
    "foreign": ("English I", "English II", "Japanese", "Russian", "French", "German"),
    "course1": ("Mathematics I", "Mathematics II", "Mathematics III", "Own subject one"),
    "course2": ("408 Computer science", "Own subject two"),
}
# The national timetable: 08:30-11:30 and 14:00-17:00 on each day.
SESSIONS = (("politics", 0, time(8, 30), time(11, 30)), ("foreign", 0, time(14, 0), time(17, 0)),
            ("course1", 1, time(8, 30), time(11, 30)), ("course2", 1, time(14, 0), time(17, 0)))
DAY3_SLOT = ("course3", "Long subject")


def _day(value):
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def exam_days(settings):
    """The exam's dates, in order: two, or three when a long subject sits on a third day."""
    first = _day(settings.get("day1")) or _day(DEFAULTS["day1"])
    second = _day(settings.get("day2")) or first + timedelta(days=1)
    days = [first, second]
    if settings.get("day3"):
        days.append(second + timedelta(days=1))
    return days


def timetable(settings):
    """[{date, sessions: [{slot, title, subject, start, end}]}], as the national timetable lays it out."""
    days = exam_days(settings)
    subjects = {**DEFAULTS["subjects"], **(settings.get("subjects") or {})}
    titles = dict(SLOTS)
    out = [{"date": day, "sessions": []} for day in days]
    for slot, index, start, end in SESSIONS:
        out[index]["sessions"].append({"slot": slot, "title": titles[slot], "subject": subjects.get(slot) or titles[slot],
                                       "start": datetime.combine(days[index], start), "end": datetime.combine(days[index], end)})
    if settings.get("day3"):
        hours = max(1, min(10, int(settings.get("day3_hours") or 6)))
        start = datetime.combine(days[2], time(8, 30))
        out[2]["sessions"].append({"slot": DAY3_SLOT[0], "title": DAY3_SLOT[1],
                                   "subject": settings.get("day3_subject") or DAY3_SLOT[1], "start": start,
                                   "end": start + timedelta(hours=hours)})
    return out


def _moment(now):
    if isinstance(now, datetime):
        return now
    return datetime.combine(now or today(), time(0, 0))


def phase(settings, now=None):
    """Where the person is: {"phase", "days", "session", "state", "seconds"}.

    phase: "before" (more than a day to go), "eve" (the day before), "exam" (from the
    first exam day to the end of the last session), "after", or "landed". On exam days
    session is the one under way ("now", seconds until it ends) or the next ("next",
    seconds until it starts). days counts calendar days to the first exam day.
    """
    now = _moment(now)
    days = exam_days(settings)
    sessions = [session for day in timetable(settings) for session in day["sessions"]]
    result = {"phase": "before", "days": (days[0] - now.date()).days, "session": None, "state": "", "seconds": 0}
    if settings.get("landed"):
        result["phase"] = "landed"
        return result
    if now >= sessions[-1]["end"]:
        result["phase"] = "after"
        return result
    if now.date() >= days[0]:
        result["phase"] = "exam"
        for session in sessions:
            if session["start"] <= now < session["end"]:
                result.update(session=session, state="now", seconds=int((session["end"] - now).total_seconds()))
                break
            if now < session["start"]:
                result.update(session=session, state="next", seconds=int((session["start"] - now).total_seconds()))
                break
        return result
    if result["days"] == 1:
        result["phase"] = "eve"
    return result


# ---------------------------------------------------------------- the season, as a student lives it

# A kaoyan year has five stretches, and each needs different things. Offers come only after the
# retest, so nothing about them shows while the exam is still ahead.
STAGES = (("sprint", "Sprint"), ("exam", "Exam days"), ("waiting", "Waiting for scores"),
          ("retest", "Retest and transfer"), ("landed", "Ashore"))
STAGE_SECTIONS = {
    "sprint": ("todo", "timetable", "bring", "shelf"),
    "exam": ("timetable", "bring"),
    "waiting": ("scores", "after"),
    "retest": ("scores", "after", "landing"),
    "landed": ("landing", "after"),
}


def scores_day(settings):
    """(day, known): the day scores come out, as the person set it, or a guess of late February."""
    known = _day(settings.get("score_day"))
    if known:
        return known, True
    return date(exam_days(settings)[0].year + 1, 2, 25), False


def stage(settings, now=None):
    """Which of STAGES the person is in now. The eve of the exam still belongs to the sprint."""
    where = phase(settings, now)["phase"]
    if where == "landed":
        return "landed"
    if where in ("before", "eve"):
        return "sprint"
    if where == "exam":
        return "exam"
    if settings.get("scores_out") or _moment(now).date() >= scores_day(settings)[0]:
        return "retest"
    return "waiting"


# (key, title, words, opens, due): days relative to the first exam day; None opens at once.
TODO = (
    ("ticket", "Print your admission ticket", "It opens on the national graduate-admissions site about ten days before the exam. Print it clearly, as the notice asks.", -9, 0),
    ("site", "Know your exam site and how to get there", "In another city? Book a room near the site early.", None, -2),
    ("clock", "Live on the exam clock", "Be sharp at 8:30 in the morning and at 2 in the afternoon. No more late nights.", -14, -1),
    ("visit", "Visit the exam site the day before", "Find the building and the room, and time the walk.", -1, -1),
    ("bag", "Pack the bag the night before", "Ticket, ID card and the rest: tick them off under What to bring.", -1, -1),
)


def todo(settings, today_value=None):
    """The things to do before the exam, the ones for now first: [{key, title, words, opens, due, state}].

    state: "done", "now" (open, not done), "late" (past due, not done) or "later" (not open yet).
    """
    on = today_value or today()
    if isinstance(on, datetime):
        on = on.date()
    first = exam_days(settings)[0]
    done = set(settings.get("todo_done") or [])
    out = []
    for key, title, words, opens, due in TODO:
        opens_on = first + timedelta(days=opens) if opens is not None else None
        due_on = first + timedelta(days=due)
        if key in done:
            state = "done"
        elif opens_on and on < opens_on:
            state = "later"
        elif on > due_on:
            state = "late"
        else:
            state = "now"
        out.append({"key": key, "title": title, "words": words, "opens": opens_on, "due": due_on, "state": state})
    order = {"late": 0, "now": 1, "later": 2, "done": 3}
    return sorted(out, key=lambda row: (order[row["state"]], row["opens"] if row["state"] == "later" else row["due"]))


def tick_todo(core, key, checked=True):
    done = [k for k in (settings(core).get("todo_done") or []) if k != key]
    if checked:
        done.append(key)
    return save_settings(core, todo_done=done)


# ---------------------------------------------------------------- storage

_READY = set()

BRING = (
    "Admission ticket, printed (both sides if required)", "ID card", "2B pencils", "0.5 mm black gel pens", "Eraser",
    "Ruler, set square and compass (for maths)", "A watch that is not smart", "Clear pencil case", "Face mask",
    "Thermos", "Tissues",
)


def ensure_schema(core):
    key = id(core)
    if key in _READY and getattr(core, "_kaoyan_ready", False):
        return
    with core._write_lock, core._connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS study_kaoyan_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS study_kaoyan_items (
                id INTEGER PRIMARY KEY,
                label TEXT NOT NULL,
                builtin INTEGER NOT NULL DEFAULT 0,
                checked INTEGER NOT NULL DEFAULT 0,
                position INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );
        """)
        if db.execute("SELECT 1 FROM study_kaoyan_meta WHERE key='seeded'").fetchone() is None:
            now = _time.time()
            for position, label in enumerate(BRING):
                db.execute("INSERT INTO study_kaoyan_items(label,builtin,position,created_at) VALUES(?,1,?,?)", (label, position, now))
            db.execute("INSERT INTO study_kaoyan_meta(key,value) VALUES('seeded','1')")
    _READY.add(key)
    core._kaoyan_ready = True


def settings(core):
    """The person's setup, with defaults for anything not set yet."""
    ensure_schema(core)
    with core._connect() as db:
        row = db.execute("SELECT value FROM study_kaoyan_meta WHERE key='settings'").fetchone()
    try:
        saved = json.loads(row[0]) if row else {}
    except ValueError:
        saved = {}
    merged = json.loads(json.dumps(DEFAULTS))
    for key, value in saved.items():
        if isinstance(merged.get(key), dict) and isinstance(value, dict):
            merged[key].update(value)
        else:
            merged[key] = value
    return merged


def save_settings(core, **changes):
    """Merges changes into the setup and returns the new one."""
    current = settings(core)
    for key, value in changes.items():
        if isinstance(current.get(key), dict) and isinstance(value, dict):
            current[key].update(value)
        else:
            current[key] = value
    day1 = _day(current.get("day1"))
    day2 = _day(current.get("day2"))
    if day1 and (not day2 or day2 <= day1):
        current["day2"] = (day1 + timedelta(days=1)).isoformat()
    with core._write_lock, core._connect() as db:
        db.execute("INSERT INTO study_kaoyan_meta(key,value) VALUES('settings',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (json.dumps(current, ensure_ascii=False),))
    return current


# ---------------------------------------------------------------- what to bring

def items(core):
    ensure_schema(core)
    with core._connect() as db:
        return [dict(row) for row in db.execute("SELECT * FROM study_kaoyan_items ORDER BY position,id")]


def add_item(core, label):
    label = str(label).strip()[:80]
    if not label:
        return None
    ensure_schema(core)
    with core._write_lock, core._connect() as db:
        position = db.execute("SELECT COALESCE(MAX(position),0)+1 FROM study_kaoyan_items").fetchone()[0]
        return db.execute("INSERT INTO study_kaoyan_items(label,builtin,position,created_at) VALUES(?,0,?,?)",
                          (label, position, _time.time())).lastrowid


def rename_item(core, item_id, label):
    label = str(label).strip()[:80]
    if label:
        with core._write_lock, core._connect() as db:
            db.execute("UPDATE study_kaoyan_items SET label=?,builtin=0 WHERE id=?", (label, item_id))


def remove_item(core, item_id):
    with core._write_lock, core._connect() as db:
        db.execute("DELETE FROM study_kaoyan_items WHERE id=?", (item_id,))


def tick(core, item_id, checked=True):
    with core._write_lock, core._connect() as db:
        db.execute("UPDATE study_kaoyan_items SET checked=? WHERE id=?", (int(bool(checked)), item_id))


def reset_items(core):
    """Everything unpacked again, for the next exam day."""
    ensure_schema(core)
    with core._write_lock, core._connect() as db:
        db.execute("UPDATE study_kaoyan_items SET checked=0")


def restore_items(core):
    """Adds back any shipped item the person removed, unticked."""
    present = {row["label"] for row in items(core)}
    for label in BRING:
        if label not in present:
            with core._write_lock, core._connect() as db:
                position = db.execute("SELECT COALESCE(MAX(position),0)+1 FROM study_kaoyan_items").fetchone()[0]
                db.execute("INSERT INTO study_kaoyan_items(label,builtin,position,created_at) VALUES(?,1,?,?)", (label, position, _time.time()))


# ---------------------------------------------------------------- a shelf per subject

# Keywords that identify revision books by subject. Names come from the books students use.
SHELVES = (
    ("politics", "Politics", ("肖四", "肖八", "腿姐", "徐涛", "1000题", "考研政治")),
    ("english", "English", ("黄皮书", "英语一", "英语二", "考研英语", "作文", "真题")),
    ("maths", "Mathematics", ("张宇", "汤家凤", "武忠祥", "李林", "660", "880", "数学一", "数学二", "数学三")),
    ("cs408", "408 Computer science", ("王道", "天勤", "408", "操作系统", "计组", "计算机组成", "计网", "计算机网络", "数据结构")),
    ("own", "Own subject", ()),
)
_NOT_KAOYAN = {"english": re.compile(r"四级|六级|CET", re.I)}
_NEEDS_SUBJECT = {"真题": re.compile(r"英语|English", re.I), "作文": re.compile(r"英语|English", re.I)}
SHELF_LIMIT = 30


def _edition(row):
    from study_versions import edition_of
    return edition_of(row["name"], row.get("text", "") or "")


def _matches(keyword, row, shelf):
    name = f"{row.get('relative_path') or ''} {row['name']}"
    blocked = _NOT_KAOYAN.get(shelf)
    if blocked and blocked.search(name):
        return False
    needs = _NEEDS_SUBJECT.get(keyword)
    if needs and not (needs.search(name) or needs.search((row.get("text") or "")[:200])):
        return False
    if keyword in name:
        return True
    return not keyword.isdigit() and keyword in (row.get("text") or "")[:400]


def shelves(core, setup=None, limit=SHELF_LIMIT):
    """[{key, title, keywords, groups: [{keyword, files}]}], newest edition first in each group.

    Files come from core.search_page, one small page per keyword, with only the short
    excerpt it already carries; no document is read in full. A file sits in the first group
    it matches. In a group, a file with an older year or edition than the newest is marked
    older, so the page can grey it out.
    """
    setup = setup or settings(core)
    found = []
    for key, title, keywords in SHELVES:
        if key == "own":
            keywords = tuple(word for word in setup.get("own_keywords") or [] if word)
        seen, groups = set(), []
        for keyword in keywords:
            page = core.search_page(query=keyword, limit=limit)
            files = []
            for row in page["rows"]:
                if row["id"] in seen or row.get("missing") or not _matches(keyword, row, key):
                    continue
                seen.add(row["id"])
                files.append({**row, "edition": _edition(row)})
            if files:
                _rank(files)
                groups.append({"keyword": keyword, "files": files})
        found.append({"key": key, "title": title, "keywords": keywords, "groups": groups})
    return found


def _rank(files):
    """Newest edition first; files with an older year or edition than the newest are marked older."""
    numbers = {}
    for item in files:
        if item["edition"]:
            kind, number = item["edition"]
            numbers.setdefault(kind, []).append(number)
    newest = {kind: max(values) for kind, values in numbers.items()}
    for item in files:
        edition = item["edition"]
        item["older"] = bool(edition and edition[1] < newest[edition[0]])
        item["newest"] = bool(edition and edition[1] == newest[edition[0]] and len(numbers.get(edition[0], [])) > 1)
    files.sort(key=lambda item: (item["older"], -(item["edition"][1] if item["edition"] else 0), -item["mtime"]))


# ---------------------------------------------------------------- scores

def score_summary(setup):
    """Per subject: score, full marks, the national single-subject line and the gap; and the total against the lines."""
    scores, full, target = setup.get("scores") or {}, {**DEFAULTS["full"], **(setup.get("full") or {})}, setup.get("target") or {}
    subjects = {**DEFAULTS["subjects"], **(setup.get("subjects") or {})}
    rows, total, entered = [], 0, 0
    for slot, title in SLOTS:
        score = scores.get(slot)
        score = None if score in (None, "") else max(0, min(full[slot], int(score)))
        line = target.get("national_100") if full[slot] <= 100 else target.get("national_150")
        line = None if line in (None, "") else int(line)
        rows.append({"slot": slot, "title": title, "subject": subjects.get(slot) or title, "score": score, "full": full[slot],
                     "line": line, "gap": None if score is None or line is None else score - line})
        if score is not None:
            total += score
            entered += 1
    summary = {"rows": rows, "total": total if entered else None, "full_total": sum(full[slot] for slot, _ in SLOTS),
               "complete": entered == len(SLOTS)}
    for key in ("retest_total", "national_total"):
        line = target.get(key)
        line = None if line in (None, "") else int(line)
        summary[key] = line
        summary[key.replace("total", "gap")] = None if line is None or not entered else total - line
    return summary


def score_tables(core, limit=12):
    """CSV and Excel files in the archive that look like score lines (复试线, 分数线, 国家线)."""
    rows, seen = [], set()
    for word in ("分数线", "复试线", "国家线", "复试"):
        for row in core.search_page(query=word, limit=limit)["rows"]:
            if row["id"] not in seen and str(row.get("ext", "")).lower() in (".csv", ".tsv", ".xlsx"):
                seen.add(row["id"])
                rows.append(row)
    return rows


def table_lines(table):
    """Rows of a score table as {school, major, year, value}, using its newest year column."""
    if not table or len(table) < 2:
        return []
    header = [str(cell).strip() for cell in table[0]]
    years = [(int(re.search(r"(19|20)\d{2}", cell).group(0)), index) for index, cell in enumerate(header)
             if re.search(r"(19|20)\d{2}", cell)]
    school = next((i for i, cell in enumerate(header) if re.search(r"学校|院校|招生单位|school", cell, re.I)), None)
    major = next((i for i, cell in enumerate(header) if re.search(r"专业|major", cell, re.I)), None)
    if not years:
        line = next((i for i, cell in enumerate(header) if re.search(r"分数线|复试线|总分|line", cell, re.I)), None)
        if line is None:
            return []
        years = [(0, line)]
    year, column = max(years)
    found = []
    for row in table[1:]:
        cells = [str(cell).strip() for cell in row]
        if column >= len(cells) or not re.fullmatch(r"\d{2,3}(?:\.\d+)?", cells[column]):
            continue
        found.append({"school": cells[school] if school is not None and school < len(cells) else "",
                      "major": cells[major] if major is not None and major < len(cells) else "",
                      "year": year or None, "value": int(float(cells[column]))})
    return found


# ---------------------------------------------------------------- landing

def land(core, school="", major="", on=None):
    """Records the day the person got their offer (拟录取). Only what they typed is kept."""
    record = {"date": (on or today()).isoformat(), "school": str(school).strip()[:60], "major": str(major).strip()[:60]}
    save_settings(core, landed=record)
    return record


def unland(core):
    save_settings(core, landed=None)


# ---------------------------------------------------------------- other modules

def add_to_routes(core, setup=None):
    """Puts the exam on the Exam routes map: the kaoyan route with these dates, never twice.

    Returns (route id, created). An existing active kaoyan route gets its preliminary exam
    moved to these dates instead of a second route.
    """
    import study_timeline
    setup = setup or settings(core)
    study_timeline.ensure_schema(core)
    days = exam_days(setup)
    route = next((r for r in study_timeline.routes(core) if r["preset"] == "kaoyan"), None)
    created = route is None
    if created:
        route_id = study_timeline.add_route(core, "kaoyan", cycle=setup.get("cycle") or "")
        route = next(r for r in study_timeline.routes(core) if r["id"] == route_id)
    prelim = next((s for s in route["stations"] if s["kind"] in ("prelim", "written", "exam")), None)
    first, last = days[0].isoformat(), days[-1].isoformat()
    if prelim is None:
        study_timeline.add_station(core, route["id"], "Preliminary exam", "prelim", first, last)
    elif (prelim["date_start"], prelim["date_end"]) != (first, last):
        study_timeline.update_station(core, prelim["id"], date_start=first, date_end=last, fuzzy="", draft=0)
    return route["id"], created


AFTER_STATIONS = (("scores", "Scores out"), ("retest", "Second round"), ("adjust", "Adjustment"))


def add_after_stations(core, setup=None):
    """Scores out, second round and adjustment on the kaoyan route, each once. Returns how many were added."""
    import study_timeline
    route_id, _ = add_to_routes(core, setup)
    route = next(r for r in study_timeline.routes(core) if r["id"] == route_id)
    kinds = {station["kind"] for station in route["stations"]}
    added = 0
    for kind, name in AFTER_STATIONS:
        if kind not in kinds:
            study_timeline.add_station(core, route_id, name, kind)
            added += 1
    return added


RETEST_TEMPLATE = "kaoyan_retest"


def start_retest_checklist(core):
    """The retest and transfer checklist, made once. Returns (list id, created)."""
    import study_checklist
    existing = next((entry for entry in study_checklist.lists(core) if entry["template"] == RETEST_TEMPLATE), None)
    if existing:
        return existing["id"], False
    return study_checklist.create_list(core, RETEST_TEMPLATE, today=today()), True


# ---------------------------------------------------------------- Roo

# What Roo says, by moment. English source; the Chinese is in words_kaoyan.py.
LINES = {
    "daily": (
        "One more push. See you at the retest in spring.",
        "Long day today. Sleep early; tomorrow's you will thank you.",
        "Wrong answers are no shame. Unseen questions are the real loss.",
        "Drink some water. Brains need topping up too.",
        "A page a day still adds up to a book.",
        "Stretch your shoulders. The desk is not going anywhere.",
        "Tired is normal. Rest a little, then carry on.",
        "You do not have to be fast, only keep going.",
        "Today's progress counts, even the small bits.",
        "Snack break, approved by Roo.",
        "Wishing every candidate a safe landing.",
    ),
    "countdown": {
        30: "30 days left. Plenty of time to make each day count.",
        10: "10 days to go. Review what you know; it is more than you think.",
        3: "3 days left. Keep the rhythm, keep the sleep.",
    },
    "eve": (
        "Exam tomorrow. Admission ticket, ID card, pens: all packed? Then off to bed.",
        "Tonight, no new chapters. You have already done the work.",
        "Set two alarms and go to bed. Roo will keep watch.",
    ),
    "session": {
        "politics": "Politics this morning. Steady hands, clear head. You can do this.",
        "foreign": "Foreign language this afternoon. Read slowly, write calmly.",
        "course1": "Day two, subject one. Trust every question you practised.",
        "course2": "Last session this afternoon. Finish strong!",
        "course3": "One more paper today. Pace yourself; it is a long one.",
    },
    "exam": (
        "Exam day. Breathe in, breathe out. Roo is cheering for you.",
        "Lunch, a short rest, then the next one. You are doing well.",
        "Whatever that paper was like, the next one is a fresh start.",
        "Wishing you a name on the list. Go for it!",
    ),
    "after": (
        "You finished the exam! Go eat something good.",
        "Sleep in, see friends, forget the timetable for a while.",
        "Whatever the result, these months of work were real.",
        "Retest prep is a new chapter. Small steps again.",
    ),
    "score": (
        "Scores come out today. Whatever the number, you are more than it.",
        "Take a deep breath before you check. Roo is right here.",
    ),
    "landed": (
        "You made it ashore! Roo is wearing the hat for you.",
        "Top of the list! Go tell the people who waited for you.",
        "Congratulations! Spring was worth the wait.",
    ),
}


def all_lines():
    out = []
    for value in LINES.values():
        out += list(value.values()) if isinstance(value, dict) else list(value)
    return out


def _pick(pool, seed):
    return pool[seed % len(pool)]


def roo_state(core, today_value=None):
    """Roo's props and what she says today, for the window.

    Headband in the last 30 days and on exam days; banner on the eve and exam days;
    pompoms on exam days; the 上岸 hat once landed. Each line has a say_key, so it is
    said at most once per day or event.
    """
    now = today_value if isinstance(today_value, datetime) else None
    day = now.date() if now else (today_value or today())
    setup = settings(core)
    cycle = exam_days(setup)[0].isoformat()
    if setup.get("landed"):
        landed = setup["landed"]
        return {"props": ["hat"], "say": _pick(LINES["landed"], 0), "say_key": f"kaoyan-landed-{landed.get('date', '')}", "mood": "excited"}
    where = phase(setup, now or datetime.combine(day, time(7, 0)))
    if setup.get("score_day") and setup["score_day"] == day.isoformat():
        return {"props": [], "say": _pick(LINES["score"], day.toordinal()), "say_key": f"kaoyan-score-{day.isoformat()}", "mood": "happy"}
    if where["phase"] == "exam" or (where["phase"] == "after" and day in exam_days(setup)):
        session = where.get("session")
        if now and session and where["phase"] == "exam":
            say, key = LINES["session"][session["slot"]], f"kaoyan-exam-{session['slot']}-{day.isoformat()}"
        else:
            say, key = _pick(LINES["exam"], 0), f"kaoyan-exam-{day.isoformat()}"
        return {"props": ["headband", "banner", "cheer"], "say": say, "say_key": key, "mood": "excited"}
    if where["phase"] == "eve":
        return {"props": ["headband", "banner"], "say": _pick(LINES["eve"], day.toordinal()), "say_key": f"kaoyan-eve-{day.isoformat()}", "mood": "happy"}
    if where["phase"] == "after":
        return {"props": [], "say": LINES["after"][0], "say_key": f"kaoyan-after-{cycle}", "mood": "happy"}
    days = where["days"]
    props = ["headband"] if 1 <= days <= 30 else []
    if days in LINES["countdown"]:
        return {"props": props, "say": LINES["countdown"][days], "say_key": f"kaoyan-countdown-{days}-{cycle}", "mood": "happy"}
    return {"props": props, "say": _pick(LINES["daily"], day.toordinal()), "say_key": f"kaoyan-daily-{day.isoformat()}", "mood": "happy"}


def roo_click_line(core, today_value=None, rng=random):
    """A short encouragement for this moment, when someone clicks Roo. On exam days and the eve it never teases."""
    now = today_value if isinstance(today_value, datetime) else None
    day = now.date() if now else (today_value or today())
    setup = settings(core)
    if setup.get("landed"):
        return rng.choice(LINES["landed"])
    where = phase(setup, now or datetime.combine(day, time(7, 0)))
    if setup.get("score_day") == day.isoformat():
        return rng.choice(LINES["score"])
    if where["phase"] == "exam" or day in exam_days(setup):
        pool = list(LINES["exam"])
        if where.get("session"):
            pool.append(LINES["session"][where["session"]["slot"]])
        return rng.choice(pool)
    if where["phase"] == "eve":
        return rng.choice(LINES["eve"])
    if where["phase"] == "after":
        return rng.choice(LINES["after"])
    pool = list(LINES["daily"])
    if where["days"] in LINES["countdown"]:
        pool.append(LINES["countdown"][where["days"]])
    return rng.choice(pool)


# ---------------------------------------------------------------- the goal on the sidebar, and cheering on request

# The goal shares the school and major with the score lines; its own score and motto sit beside them.
def goal(settings):
    """{school, major, score, motto, pinned}, or None while no school is set."""
    target = settings.get("target") or {}
    school = str(target.get("school") or "").strip()
    if not school:
        return None
    score = target.get("goal_score")
    return {"school": school, "major": str(target.get("major") or "").strip(), "score": score if isinstance(score, int) and score > 0 else None,
            "motto": str(target.get("motto") or "").strip(), "pinned": settings.get("goal_pinned", True) is not False}


def save_goal(core, school, major="", score=None, motto="", pinned=True):
    school = str(school or "").strip()[:40]
    return save_settings(core, goal_pinned=bool(pinned) and bool(school), target={
        "school": school, "major": str(major or "").strip()[:40], "goal_score": int(score) if score and int(score) > 0 else None,
        "motto": str(motto or "").strip()[:30]})


def pin_goal(core, pinned):
    return save_settings(core, goal_pinned=bool(pinned))


# Lines for "Cheer me on", by stage. A line names only what the person filled in.
CHEERS = {
    "sprint": (
        "{school} is waiting for you. One more set of past papers today?",
        "{days} days left. Every page you review now is a step towards {school}.",
        "Picture walking through the gate of {school} in September. Keep going!",
        "Tired is allowed. Rest ten minutes, then one more push for {school}.",
        "{score} points is not a dream. You are closer than yesterday.",
        "{major} at {school}: Roo can already see you there.",
        "You wrote: {motto}. Roo believes it too.",
        "Slow is fine. Stopping is the only thing that is not.",
    ),
    "exam": (
        "{school} is not on this desk; only this paper is. One question at a time.",
        "Breathe. You have practised this. {school} is cheering too.",
        "Whatever the last paper was like, this one starts from zero.",
    ),
    "waiting": (
        "The exam is done, and you did it. {school} can wait while you rest.",
        "Whatever the score, these months for {school} were real work.",
        "Start the retest notes slowly. {school} interviews like a calm voice.",
    ),
    "retest": (
        "The retest is the last stretch to {school}. Speak as you studied: steadily.",
        "Practise the self-introduction once more. {school} will hear the real you.",
        "Transfers are a real path too. Wherever you land, you earned it.",
    ),
    "landed": (
        "{school}! You made it. Roo is so proud of you.",
        "See you at {school} in September. Go tell the people who waited for you.",
    ),
}


def _fill(template, values):
    """The template's placeholders, filled; None when it needs something the person did not give."""
    names = re.findall(r"{(\w+)}", template)
    if any(values.get(name) in (None, "") for name in names):
        return None
    return {name: values[name] for name in names}


def _values(setup, now):
    found = goal(setup) or {}
    where = phase(setup, now)
    return {"school": found.get("school") or "", "major": found.get("major") or "", "score": found.get("score"),
            "motto": found.get("motto") or "", "days": where["days"] if where["phase"] in ("before", "eve") and where["days"] > 0 else None}


def cheer(core, now=None, rng=random, last=None):
    """(line, values, mood) for "Cheer me on": a line for this stage with the person's own goal in it, not the last one again."""
    setup = settings(core)
    values = _values(setup, now)
    current = stage(setup, now)
    pool = [(line, filled) for line in CHEERS[current] for filled in [_fill(line, values)] if filled is not None]
    if not pool:  # No school yet: the plain lines still cheer.
        pool = [(line, {}) for line in LINES["daily"]]
    fresh = [entry for entry in pool if entry[0] != last] or pool
    line, filled = rng.choice(fresh)
    return line, filled, "excited" if current in ("sprint", "landed") else "happy"


# "Tell Roo": a few quick feelings, or a sentence of one's own, matched by its words. All on this computer.
TALK_CHIPS = (("tired", "I'm a bit tired"), ("anxious", "I'm nervous"), ("math", "Maths won't budge"),
              ("politics", "Too much politics to memorise"), ("good", "I did well today"), ("give_up", "I want to give up"))
TALK = (
    # Words that may mean someone is in danger come first, and get a person, not a pep talk.
    ("care", re.compile(r"不想活|想死|自杀|轻生|活着没意思|结束生命|suicid|kill myself|end my life", re.I), "idle", (
        "That sounds very heavy. Please tell someone you trust right now, or call the mental health line 12356. You matter far more than any exam.",
    )),
    ("give_up", re.compile(r"放弃|不想考|考不上|没希望|算了吧|二战|give up|no hope|can't do (it|this)", re.I), "idle", (
        "Wanting to quit after months like these is normal. Sleep on it tonight; decide tomorrow.",
        "You do not have to be sure you will make it. You only have to do today's part.",
        "Remember why you picked {school}. That reason has not gone anywhere.",
    )),
    ("anxious", re.compile(r"焦虑|紧张|慌|害怕|怕|睡不着|失眠|心态|崩|anxious|nervous|scared|worried|can't sleep", re.I), "happy", (
        "Nervous means you care. Breathe in for four, out for six, three times.",
        "Write the worry on paper, then close the notebook. It can wait until tomorrow.",
        "Everyone sitting the exam feels this. You are not behind; you are in the middle of it.",
    )),
    ("tired", re.compile(r"累|困|熬|疲|没劲|撑不住|tired|exhausted|sleepy|worn out", re.I), "happy", (
        "Tired brains learn badly. Twenty minutes of rest is part of the plan.",
        "Close the book, walk for ten minutes, drink some water. Then just one more page.",
        "Go to bed on time tonight. Tomorrow's you will remember more.",
    )),
    ("math", re.compile(r"数学|高数|线代|概率|极限|积分|math", re.I), "happy", (
        "Stuck on a maths problem? Go back to the one step you are sure of, and redo it from there.",
        "Redo the questions you got wrong, not new ones. That is where the points hide.",
    )),
    ("politics", re.compile(r"政治|肖四|肖八|马原|毛中特|史纲|思修|背不完|politic|memoris", re.I), "happy", (
        "Politics rewards the last weeks. Read the key points aloud once a day; it sticks.",
        "Cannot remember it all? Nobody can. Learn the frames, then fill in what you can.",
    )),
    ("english", re.compile(r"英语|作文|阅读|单词|翻译|完形|english|essay|vocab", re.I), "happy", (
        "Write one essay a day from your own template. Steady beats fancy.",
        "Reading is about finding the sentence, not every word. Slow down to speed up.",
    )),
    ("course", re.compile(r"专业课|408|数据结构|计组|操作系统|计网|major subject", re.I), "happy", (
        "For the major subject, past papers from {school} are worth more than any new book.",
        "Make a one-page map of the subject. If you can draw it, you can answer it.",
    )),
    ("good", re.compile(r"刷完|完成|进步|不错|开心|做对|满分|搞定|学完|did well|finished|progress|good day", re.I), "excited", (
        "Yes! That is how {school} gets closer. Roo is doing a little dance.",
        "Well done! Note what worked today, and do it again tomorrow.",
        "A good day deserves a good rest. Proud of you.",
    )),
)
TALK_ELSE = (
    "Roo is listening. Whatever it is, one small step today is enough.",
    "Thank you for telling me. Have some water, then pick the easiest task first.",
    "You are doing better than you think. {school} would be lucky to have you.",
)


def talk(core, text, now=None, rng=random, topic=None):
    """(topic, line, values, mood) for what the person told Roo: a quick chip's topic, or their own words."""
    setup = settings(core)
    values = _values(setup, now)
    mood = "happy"
    lines = TALK_ELSE
    if topic is None:
        topic = "else"
        for name, pattern, feeling, options in TALK:
            if pattern.search(text or ""):
                topic, mood, lines = name, feeling, options
                break
    else:
        found = next((entry for entry in TALK if entry[0] == topic), None)
        if found:
            mood, lines = found[2], found[3]
        else:
            topic = "else"
    pool = [(line, filled) for line in lines for filled in [_fill(line, values)] if filled is not None]
    line, filled = rng.choice(pool or [(line, {}) for line in lines if "{" not in line] or [(TALK_ELSE[0], {})])
    return topic, line, filled, mood


def sidebar_pin(core, now=None):
    """What the sidebar's pinned card shows, or None: {key, title, parts, motto, badge: (wording, values), stage}."""
    setup = settings(core)
    found = goal(setup)
    if not found or not found["pinned"]:
        return None
    where = phase(setup, now)
    current = stage(setup, now)
    if current == "sprint":
        badge = ("Tomorrow", {}) if where["phase"] == "eve" else ("{days} days to go", {"days": where["days"]})
    else:
        badge = (dict(STAGES)[current], {})
    # Each part is (wording, values) to pass to t(): the major is the person's own words, the score a phrase.
    parts = ([("{major}", {"major": found["major"]})] if found["major"] else []) + \
        ([("Target {score}", {"score": found["score"]})] if found["score"] else [])
    return {"key": "kaoyan", "title": found["school"], "parts": parts, "motto": found["motto"], "badge": badge, "stage": current}


def nav_badge(core, now=None):
    """The days left, for the end of the sidebar row, while the sprint is on; nothing after."""
    setup = settings(core)
    where = phase(setup, now)
    if where["phase"] == "eve":
        return ("Tomorrow", {})
    if where["phase"] == "before" and where["days"] > 0:
        return ("{days} days", {"days": where["days"]})
    if where["phase"] == "exam":
        return ("Exam days", {})
    return None


def home_hint(core, now=None):
    """One line for the home page while the exam is close, or None: {key, pill: (wording, values), line: (wording, values)}.

    It is the reason to open the module today: what is left to do before the exam, or the next session on exam days.
    """
    setup = settings(core)
    where = phase(setup, now)
    if where["phase"] == "exam":
        session = where["session"]
        if not session:
            return None
        clock = session["start"].strftime("%H:%M")
        line = ("Under way: {subject}", {"subject": session["subject"]}) if where["state"] == "now" else \
            ("Next: {time} {subject}", {"time": clock, "subject": session["subject"]})
        return {"key": "kaoyan", "pill": ("Kaoyan · exam days", {}), "line": line}
    if where["phase"] not in ("before", "eve") or where["days"] > HINT_DAYS:
        return None
    pill = ("Kaoyan · tomorrow", {}) if where["phase"] == "eve" else ("Kaoyan · {days} days", {"days": where["days"]})
    left = [row for row in todo(setup, _moment(now)) if row["state"] in ("now", "late")]
    if not left:
        return {"key": "kaoyan", "pill": pill, "line": ("Today's are all done", {})}
    first = left[0]["title"]
    if len(left) == 1:
        return {"key": "kaoyan", "pill": pill, "line": ("1 thing left today: {first}", {"first": first})}
    return {"key": "kaoyan", "pill": pill, "line": ("{count} things left today, first: {first}", {"count": len(left), "first": first})}
