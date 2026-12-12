"""The study kit's tools for connected AI assistants, loaded by mcp_server.py.

Reading needs "Let connected tools read this archive"; the two tools that change
anything also need the write switch. Folders the person keeps from connected tools
stay out of every answer: their files are never named, and nothing read from them
(an expiry date, a Zotero record) is passed on. Names come in the archive's
interface language.

This file never imports mcp_server (run as a script, it would load twice), so it
reports problems with LookupError, PermissionError and ValueError.
"""
from __future__ import annotations

import datetime as dt
import json

import i18n
import study_checklist
import study_connect
import study_kaoyan
import study_report
import study_timeline
import study_versions

NOT_ALLOWED_WRITE = ("Roostfile allows reading but not changes. Run `roostfile connect --client <your name> --write` and ask the "
                     "person to click Allow with \"Organise and save notes\" ticked.")
NOT_ALLOWED = ("Roostfile has not allowed this. Run `roostfile connect --client <your name>` and ask the person to click "
               "Allow in the Roostfile window, or turn it on in Settings, under connected tools.")
MAX_FAMILIES = 50
MARK_NAMES = {"review": "Review copy", "submitted": "Submitted copy", "current": "Current copy"}


def _read(description, properties=None, required=()):
    return {"annotations": {"readOnlyHint": True}, "description": description,
            "inputSchema": {"type": "object", "properties": properties or {}, **({"required": list(required)} if required else {})}}


def _write(description, properties, required):
    return {"annotations": {"readOnlyHint": False, "destructiveHint": False}, "description": description,
            "inputSchema": {"type": "object", "properties": properties, "required": list(required)}}


TOOLS = (
    {"name": "upcoming_deadlines", **_read(
        "The student's next exam and application dates from their exam routes (registration, payment, exams, interviews), "
        "soonest first, with days left and the archive files each date came from. Use it for 'what is due soon' or 'when is my exam'.",
        {"days": {"type": "integer", "description": "How many days ahead to look", "default": 60}})},
    {"name": "checklist_status", **_read(
        "Each document checklist (for a qualification review, an application, a degree, a course): how many items are ready, "
        "which are still missing, and which files run out before the deadline. Item ids and labels here work with assign_to_checklist.")},
    {"name": "version_families", **_read(
        "Groups of files that are versions of the same document (thesis drafts, résumés, lecture notes), across folders, "
        "with the newest version and any marks such as the copy sent for review. Use it to find the latest draft.",
        {"query": {"type": "string", "description": "Words to narrow the families, such as 论文 or resume. Empty for all.", "default": ""}})},
    {"name": "term_summary", **_read(
        "Numbers about the files saved this term, this year or ever: how many, what types, how many came from WeChat or QQ, "
        "late-night saves, duplicates, how many were opened. No file names.",
        {"period": {"type": "string", "enum": list(study_report.PERIODS), "description": "term, year or all", "default": "term"}})},
    {"name": "zotero_lookup", **_read(
        "What Zotero knows about an archived PDF kept in Zotero's storage folder: title, authors, year, publication and a short citation. "
        "Use it to say which paper a file is.",
        {"file_id": {"type": "integer", "description": "A file id from search_files"}}, ["file_id"])},
    {"name": "today_brief", **_read(
        "One look at the student's day: the exam countdown and stage (when the Kaoyan sprint module is on), what to do before "
        "the exam, dates due in the next two weeks, checklists still missing items, the newest edition on each subject shelf, "
        "and files that arrived in the last three days. Call it first when asked what to do today or how things stand.")},
    {"name": "subject_pack", **_read(
        "Everything the archive holds for one subject, sorted for revising: mistake notes (including photos of them, whose text "
        "was read), past papers and mock exams, lecture notes, and the rest. Each document appears once, as its newest version, "
        "with how many older versions were left out.",
        {"subject": {"type": "string", "description": "A subject or keyword, such as 政治, 马原, 英语一 or 数据结构"},
         "limit": {"type": "integer", "description": "Most files per group, up to 20", "default": 8}}, ["subject"])},
    {"name": "dates_in_files", **_read(
        "Dates found in the person's own documents (notices, exam announcements, offers, contracts, schedules): what the date "
        "is for in the document's words, the sentence, and the file. Includes dates not yet on any route, so use it for "
        "'what is due next week' or 'which contracts run out soon'. Each has an offer_key for accept_date.",
        {"days": {"type": "integer", "description": "How many days ahead, up to 400", "default": 60},
         "past_days": {"type": "integer", "description": "Also dates up to this many days ago", "default": 0},
         "query": {"type": "string", "description": "Only dates whose sentence or file name has these words", "default": ""}})},
    {"name": "compare_versions", **_read(
        "What changed between two versions of a document (two file ids, for example from version_families): only the "
        "paragraphs that differ, each edited one with its changed words marked as [-old-]{+new+}, and how many characters "
        "changed. Much cheaper than reading both files, and sends far less of the document.",
        {"older_id": {"type": "integer"}, "newer_id": {"type": "integer"},
         "limit": {"type": "integer", "description": "Most changed paragraphs to return, up to 60", "default": 20}},
        ["older_id", "newer_id"])},
    {"name": "list_routes", **_read(
        "The person's routes (exam, application, thesis, finals and their own date lines) with every stop, done or not. "
        "Route and stop ids here work with add_route_station, remove_route_station and accept_date.")},
    {"name": "list_checklist_templates", **_read(
        "The checklist templates create_checklist can start from, with their items.")},
    {"name": "accept_date", **_write(
        "Put a date from dates_in_files on a route, as the person would by clicking Add. Without route_id it goes on the route "
        "dates_in_files suggested, or starts that route. Needs write access in Settings.",
        {"offer_key": {"type": "string", "description": "offer_key from dates_in_files"},
         "route_id": {"type": "integer", "description": "A route id from list_routes, to put it somewhere else"}}, ("offer_key",))},
    {"name": "create_route", **_write(
        "Start a new route (a date line), blank or from a built-in template. Needs write access in Settings.",
        {"name": {"type": "string", "description": "Its name, such as 期末考试 or 合同到期"},
         "template": {"type": "string", "description": "blank, or one of: " + ", ".join(study_timeline.BUILTINS), "default": "blank"}},
        ("name",))},
    {"name": "remove_route_station", **_write(
        "Remove one stop from a route, for example one added by mistake. Needs write access in Settings.",
        {"station_id": {"type": "integer", "description": "A stop id from list_routes"}}, ("station_id",))},
    {"name": "create_checklist", **_write(
        "Start a document checklist from a template (see list_checklist_templates) or blank with your own items, such as "
        "the documents a notice asks for. Roostfile then suggests matching files for each item. Needs write access in Settings.",
        {"title": {"type": "string", "description": "Its name, such as 教研组期末材料 or 资格复审"},
         "template": {"type": "string", "description": "A template key, or blank", "default": "blank"},
         "items": {"type": "array", "items": {"type": "string"}, "description": "Items to add, such as 身份证复印件"},
         "deadline": {"type": "string", "description": "YYYY-MM-DD, optional"}}, ("title",))},
    {"name": "remove_from_checklist", **_write(
        "Take a file off a checklist item, for example one put there by mistake. The file is not touched. "
        "Needs write access in Settings.",
        {"list_id": {"type": "integer"}, "item": {"type": "string", "description": "The item's id or label"},
         "file_id": {"type": "integer"}}, ("list_id", "item", "file_id"))},
    {"name": "assign_to_checklist", **_write(
        "Put an archived file on one item of a document checklist, as the student would by hand. The file is not moved or changed. "
        "Needs write access in Settings.",
        {"list_id": {"type": "integer", "description": "A checklist id from checklist_status"},
         "item": {"type": "string", "description": "The item's id from checklist_status (as text, such as \"12\"), or its label, such as 身份证"},
         "file_id": {"type": "integer", "description": "A file id from search_files"}},
        ("list_id", "item", "file_id"))},
    {"name": "add_route_station", **_write(
        "Add a dated stop, such as a registration deadline or an interview, to one of the person's routes (create_route "
        "makes one). A stop with the same name and day is not added twice. Needs write access in Settings.",
        {"route_id": {"type": "integer", "description": "A route id from list_routes"},
         "name": {"type": "string", "description": "What happens, such as 笔试 or Registration closes"},
         "date": {"type": "string", "description": "The day, as YYYY-MM-DD"},
         "end": {"type": "string", "description": "The last day, for a period such as 12-15 to 12-19"},
         "time": {"type": "string", "description": "HH:MM, optional"},
         "file_id": {"type": "integer", "description": "The file the date came from, optional"}},
        ("route_id", "name", "date"))},
)
NAMES = tuple(tool["name"] for tool in TOOLS)


# ---------------------------------------------------------------- helpers

def _settings(server) -> dict:
    try:
        data = json.loads((server.data_dir / "ui-state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _visible_ids(server, core, ids) -> set:
    """The ids among these whose folder connected tools may see."""
    ids = sorted({int(file_id) for file_id in ids if file_id is not None})
    if not ids:
        return set()
    with core._connect() as db:
        rows = [dict(row) for row in db.execute(
            f"SELECT id, source_id FROM files WHERE id IN ({','.join('?' * len(ids))})", ids)]
    return {row["id"] for row in server.visible(core, rows)}


def _writing(server):
    core = server.archive()
    if not server.can_write():
        raise PermissionError(NOT_ALLOWED_WRITE)
    return core


def _number(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None


# ---------------------------------------------------------------- reading

def upcoming_deadlines(server, days=60):
    core = server.archive()
    days = max(0, min(_number(days, "days"), 3660))
    study_timeline.ensure_schema(core)
    found = study_timeline.upcoming(core, days=days)
    seen = _visible_ids(server, core, [file_id for item in found for file_id in item["file_ids"]])
    stops = []
    for item in found:
        stops.append({"route": item["route"], "route_id": item["route_id"], "station": item["station"], "station_id": item["station_id"],
                      "kind": item["kind"], "date": item["start"], "end": item["end"], "time": item["time"], "days_left": item["days_left"],
                      "done": item["done"], "draft": item["draft"], "cycle": item["cycle"],
                      "source_file_ids": [file_id for file_id in item["file_ids"] if file_id in seen]})
    return {"today": study_timeline.today().isoformat(), "days": days, "deadlines": stops}


def checklist_status(server):
    core = server.archive()
    found = study_checklist.status(core, translate=i18n.t)
    seen = _visible_ids(server, core, [entry["id"] for state in found for item in state["items"] for entry in item["files"]]
                        + [entry["file_id"] for state in found for entry in state["expiring"]])
    lists = []
    for state in found:
        items = [{"id": item["id"], "number": number, "label": item["label"], "note": item["note"], "ready": bool(item["files"]),
                  "files": [entry for entry in item["files"] if entry["id"] in seen]}
                 for number, item in enumerate(state["items"], 1)]
        lists.append({"id": state["id"], "name": state["name"], "deadline": state["deadline"], "days_left": state["days_left"],
                      "ready": state["ready"], "total": state["total"], "missing": state["missing"], "items": items,
                      "expiring": [entry for entry in state["expiring"] if entry["file_id"] in seen]})
    return {"lists": lists}


def version_families(server, query=""):
    core = server.archive()
    found = study_versions.filter_families(study_versions.families(core), str(query or ""))
    seen = _visible_ids(server, core, [version.id for family in found for version in family.versions])
    marked = study_versions.marks(core)
    names = {label: i18n.t(text) for label, text in MARK_NAMES.items()}
    families = []
    for family in found:
        versions = [version for version in family.versions if version.id in seen]
        if not versions:
            continue
        newest = max(versions, key=study_versions.newest_key)
        tags = {}
        for version in versions:
            tags.setdefault(study_versions.tag_of(version.name), []).append(version)
        entry = {
            "title": family.title, "versions": len(versions), "folders": len({version.folder for version in versions}),
            "newest": _version_brief(newest),
            "members": [{**_version_brief(version), "final_in_name": version.final, "older_edition": version.old,
                         "copy_of": version.copy_of if version.copy_of in seen else None, "tag": study_versions.tag_of(version.name)}
                        for version in versions],
            "marks": [{"file_id": version.id, "name": version.name, "mark": study_versions.mark_text(marked[version.id]["label"], names)}
                      for version in versions if version.id in marked],
        }
        if len([tag for tag in tags if tag]) >= 2:
            # 简历-字节 / 简历-腾讯, 劳动合同-王强 / -张伟: copies for different companies or people sit side by side.
            # Each has its own newest; none is an old version of another.
            entry["parallel"] = True
            entry["newest_per_tag"] = {tag or "(untagged)": _version_brief(max(group, key=study_versions.newest_key))
                                       for tag, group in tags.items()}
        families.append(entry)
        if len(families) >= MAX_FAMILIES:
            break
    return {"total": len(families), "families": families}


def _version_brief(version):
    return {"id": version.id, "name": version.name, "path": version.path,
            "saved": dt.datetime.fromtimestamp(version.mtime).isoformat(timespec="minutes")}


def term_summary(server, period="term"):
    core = server.archive()
    if period not in study_report.PERIODS:
        raise ValueError(f"period must be one of {', '.join(study_report.PERIODS)}")
    rows = server.visible(core, study_report.load_rows(core))
    report = study_report.build_report(rows, period)
    busiest = report["busiest"]
    return {
        "period": period, "since": dt.date.fromtimestamp(report["start"]).isoformat() if report["start"] else None,
        "files": report["count"], "size": study_report.size_text(report["size"]),
        "types": [{"type": i18n.t(item["type"]), "files": item["count"], "size": study_report.size_text(item["size"])} for item in report["types"]],
        "from_wechat_or_qq": report["chat_count"], "from_chat_share": round(report["chat_share"], 3),
        "folders": report["folder_count"], "saved_after_midnight": report["late_count"], "weekend_share": round(report["weekend_share"], 3),
        "busiest_day": {"date": busiest["date"], "files": busiest["count"]} if busiest else None,
        "opened": report["opened_count"], "opened_share": round(report["opened_share"], 3),
        "median_size": study_report.size_text(report["median_size"]),
        "extra_copies": report["duplicate_extra"], "space_in_copies": study_report.size_text(report["duplicate_wasted"]),
        "resumes": report["resume_count"], "pdf_share": round(report["pdf_share"], 3),
        "badges": [i18n.t(badge["title"]) for badge in report["badges"]],
    }


def zotero_lookup(server, file_id):
    core = server.archive()
    row = server.visible_file(core, _number(file_id, "file_id"))
    if row is None:
        raise LookupError(f"There is no file with id {file_id}.")
    found = study_connect.lookup_path(row["path"])
    if found is None:
        raise LookupError(f"{row['name']} is not in a Zotero storage folder that Roostfile can read.")
    keep = ("title", "creators", "year", "publication", "type", "doi", "citation", "item_key")
    return {"file_id": row["id"], "name": row["name"], **{key: found[key] for key in keep}}



# ---------------------------------------------------------------- a day at a glance

def _module_on(server, key) -> bool:
    return key in (_settings(server).get("modules") or [])


def _session(session, state=None, seconds=None):
    entry = {"subject": i18n.t(session.get("subject") or session.get("title") or ""),
             "starts": session["start"].strftime("%m-%d %H:%M"), "ends": session["end"].strftime("%H:%M")}
    if state:
        entry["state"] = "now" if state == "now" else "next"
        entry["minutes_left" if state == "now" else "starts_in_minutes"] = max(0, seconds // 60)
    return entry


def _kaoyan_brief(server, core):
    """What a postgraduate candidate needs today, which depends on where in the season they are."""
    setup = study_kaoyan.settings(core)
    moment = study_kaoyan.now()
    where = study_kaoyan.phase(setup, moment)
    current = study_kaoyan.stage(setup, moment)
    brief = {"stage": current, "phase": where["phase"], "days_to_exam": where["days"],
             "exam_days": [day.isoformat() for day in study_kaoyan.exam_days(setup)],
             "exam_days_set_by_person": study_kaoyan.dates_set(core)}
    goal = study_kaoyan.goal(setup)
    if goal:
        brief["goal"] = {key: goal.get(key) for key in ("school", "major", "score", "motto") if goal.get(key)}
    sessions = [session for day in study_kaoyan.timetable(setup) for session in day["sessions"]]
    if where["phase"] in ("before", "eve"):
        brief["first_session"] = _session(sessions[0])
    if where["phase"] == "exam":
        if where.get("session"):
            brief["session"] = _session(where["session"], where["state"], where["seconds"])
        brief["sessions_left_today"] = [_session(session) for session in sessions
                                        if session["start"].date() == moment.date() and session["end"] > moment]
    if where["phase"] in ("eve", "exam"):
        line, values, _ = study_kaoyan.cheer(core, moment)
        brief["roo_says"] = study_kaoyan._fill(i18n.t(line), values) or i18n.t(line)
        brief["tone"] = "Exam time: keep it short and warm, no new material, no pressure."
        brief["still_to_pack"] = [i18n.t(item["label"]) for item in study_kaoyan.items(core) if not item["checked"]]
    if current == "sprint":
        brief["todo"] = [{"title": i18n.t(item["title"]), "how": i18n.t(item["words"]), "state": item["state"], "due": item["due"].isoformat()}
                         for item in study_kaoyan.todo(setup, moment.date()) if item["state"] in ("late", "now")]
    if current in ("sprint",) and where["phase"] == "before":
        shelves = []
        for shelf in study_kaoyan.shelves(core, setup, limit=10):
            rows = [item for group in shelf["groups"] for item in group["files"]]
            seen = _visible_ids(server, core, [row["id"] for row in rows])
            newest = [row for row in rows if row["id"] in seen and not row["older"]][:5]
            if newest:
                shelves.append({"subject": i18n.t(shelf["title"]), "newest": [{"id": row["id"], "name": row["name"]} for row in newest],
                                "older_left_out": sum(1 for row in rows if row["id"] in seen and row["older"])})
        brief["shelves"] = shelves
    if current in ("waiting", "retest"):
        day, known = study_kaoyan.scores_day(setup)
        brief["scores_day"] = {"date": day.isoformat(), "set_by_person": known}
        summary = study_kaoyan.score_summary(setup)
        if summary["total"] is not None:
            brief["scores"] = {"total": summary["total"], "retest_line": summary["retest_total"], "national_line": summary["national_total"],
                               "subjects": [{"subject": i18n.t(row["subject"]), "score": row["score"], "line": row["line"]}
                                            for row in summary["rows"] if row["score"] is not None]}
    return brief


def _recent_mistakes(server, core, days=7):
    """Mistake notes and photos saved this week: what to revise first."""
    since = (dt.datetime.now() - dt.timedelta(days=days)).timestamp()
    rows, _, how = server.find_rows(core, "错题", 8, after=since)
    return [{"id": row["id"], "name": row["name"]} for row in rows[:6]] if how == "all words" else []


def today_brief(server):
    core = server.archive()
    brief = {"today": study_timeline.today().isoformat()}
    exam_time = False
    if _module_on(server, "kaoyan"):
        brief["kaoyan"] = _kaoyan_brief(server, core)
        exam_time = brief["kaoyan"]["phase"] in ("eve", "exam")
    brief["due_soon"] = [{"what": stop["station"], "route": stop["route"], "date": stop["date"], "time": stop.get("time") or None,
                          "days_left": stop["days_left"]}
                         for stop in upcoming_deadlines(server, days=14)["deadlines"] if not stop["done"]][:8]
    if exam_time:
        return brief  # The night before and on exam days: nothing else competes for attention.
    on_routes = {(stop["date"], stop["what"]) for stop in brief["due_soon"]}
    found = [entry for entry in dates_in_files(server, days=14)["dates"] if (entry["date"], entry["what"]) not in on_routes]
    if found:
        brief["dates_in_files"] = [{key: entry[key] for key in ("date", "time", "what", "days_left", "offer_key")} | {"file": entry["file"]["name"]}
                                   for entry in found[:8]]
    lists = checklist_status(server)["lists"]
    brief["checklists"] = [{"name": state["name"], "missing": len(state["missing"]), "total": state["total"], "days_left": state["days_left"],
                            "first_missing": state["missing"][:3]}
                           for state in lists if state["missing"]][:5]
    expiring = [{"file": entry["file"], "for": entry["label"], "until": entry["date"],
                 "state": "expired" if entry["expired"] else entry.get("state", "before_deadline")}
                for state in lists for entry in state["expiring"]]
    if expiring:
        brief["documents_running_out"] = expiring[:5]
    if _module_on(server, "kaoyan"):
        mistakes = _recent_mistakes(server, core)
        if mistakes:
            brief["recent_mistake_notes"] = mistakes
    brief["arrived"] = [{"id": row["id"], "name": row["name"], "from": _origin_of(row["path"])}
                        for row in server.recent_files(days=3, limit=5)["files"]]
    return brief


def _origin_of(path):
    """WeChat or QQ when a file sits in their download folders (the same test as mcp_server._origin)."""
    lowered = str(path).replace("\\", "/").casefold()
    if "wechat files" in lowered or "xwechat_files" in lowered or "wxwork files" in lowered:
        return "WeChat"
    if "tencent files" in lowered or "/qq/" in lowered or "mobilefile" in lowered:
        return "QQ"
    return None


# ---------------------------------------------------------------- one subject, ready to revise

PACK_GROUPS = (
    ("mistakes", ("错题", "错因", "易错", "订正", "mistake", "wrong")),
    ("scope", ("复习范围", "考试范围", "提纲", "考点", "重点", "划重点", "范围", "scope", "syllabus")),
    ("papers", ("真题", "试卷", "模拟", "押题", "预测", "套卷", "四套", "八套", "肖四", "肖八", "卷", "past paper", "exam paper", "paper")),
    ("notes", ("讲义", "笔记", "总结", "知识点", "背诵", "手册", "复习指导", "教材", "框架", "思维导图", "课件", "ppt", "notes", "lecture", "slides")),
    # Not revision material, but people ask "when is it": kept apart so they never crowd a subject.
    ("schedules", ("考试安排", "安排表", "课表", "课程表", "作息", "日程", "timetable", "schedule")),
)
PACK_SCAN = 150


def _group_of(row) -> str:
    path = str(row.get("path") or "")
    if any(folder in path for folder in ("栖档 AI 笔记", "Roostfile AI notes")):
        return "ai_notes"  # Written by an assistant earlier: useful, but never the person's own mistakes.
    name = f"{row.get('relative_path') or ''} {row['name']}".lower()
    for key, words in PACK_GROUPS[-1:] + PACK_GROUPS[:-1]:  # A timetable named 期末考试安排 is a schedule, not a paper.
        if any(word in name for word in words):
            return key
    head = (row.get("text") or "")[:200].lower()
    for key, words in PACK_GROUPS[:1]:  # A photo of mistakes is often named IMG_1234: its text says what it is.
        if any(word in head for word in words):
            return key
    return "other"


def _pack_rank(row, copies):
    """Newest first: a newer edition (2027 over 2026), then an original over a copy, then the later save."""
    old, copy_of = copies.get(row["id"], (False, None))
    edition = study_kaoyan._edition(row)
    return (not old, edition[1] if edition else 0, copy_of is None, row["mtime"])


def subject_pack(server, subject, limit=8):
    core = server.archive()
    subject = str(subject or "").strip()
    if not subject:
        raise ValueError("subject must not be empty")
    limit = max(1, min(_number(limit, "limit"), 20))
    found, _, how = server.find_rows(core, subject, PACK_SCAN)  # Synonyms too: 思政 finds 毛概, 高数 finds 高等数学.
    rows = [row for row in found if not row.get("missing")] if how != "some words" else []
    family_of, copies = {}, {}
    for family in study_versions.families(core):
        for version in family.versions:
            family_of[version.id] = family.key
            copies[version.id] = (version.old, version.copy_of)
    kept, older = {}, {}
    for row in rows:
        # A family's copies for different people or companies (劳动合同-王强 / -张伟) each stay.
        key = (family_of.get(row["id"], f"file:{row['id']}"), study_versions.tag_of(row["name"]))
        best = kept.get(key)
        if best is None:
            kept[key] = row
            continue
        older[key] = older.get(key, 0) + 1
        if _pack_rank(row, copies) > _pack_rank(best, copies):
            kept[key] = row
    groups = {key: [] for key, _ in PACK_GROUPS}
    groups["ai_notes"], groups["other"] = [], []
    for key, row in kept.items():
        groups[_group_of(row)].append((row, older.get(key, 0)))
    reply = {"subject": subject, "files_matched": len(rows), "groups": {}, "more": {}}
    for name, items in groups.items():
        if not items:
            continue
        items.sort(key=lambda pair: -pair[0]["mtime"])
        reply["groups"][name] = [{"id": row["id"], "name": row["name"], "path": row["path"],
                                  "saved": dt.date.fromtimestamp(row["mtime"]).isoformat(), "older_left_out": count}
                                 for row, count in items[:limit]]
        if len(items) > limit:
            reply["more"][name] = len(items) - limit
    if not rows:
        reply["note"] = "Nothing in the archive mentions this subject. Try another name for it, or search_files."
    return reply

# ---------------------------------------------------------------- changing

def assign_to_checklist(server, list_id, item, file_id):
    core = _writing(server)
    file_id = _number(file_id, "file_id")
    if server.visible_file(core, file_id) is None:
        raise LookupError(f"There is no file with id {file_id}.")
    result = study_checklist.assign(core, _number(list_id, "list_id"), item, file_id, translate=i18n.t)
    # Say at once what the person would want to know about this file on this item.
    state = study_checklist.get_list(core, result["list_id"])
    entry = next((each for each in state["items"] if each["id"] == result["item_id"]), {})
    row = core.get_file(file_id)
    body = core.bodies([file_id]).get(file_id, "")
    warnings = []
    expiry = study_checklist.expiry_status(study_checklist.parse_expiry(body), deadline=state.get("deadline")) if entry.get("check_validity", True) else None
    if expiry and expiry["state"] in ("expired", "before_deadline", "soon"):
        warnings.append({"expired": "It has expired.", "before_deadline": "It runs out before the checklist's deadline.",
                         "soon": "It runs out within 30 days."}[expiry["state"]] + f" Valid until {expiry['date'].isoformat()}.")
    if row and study_checklist.needs_missing(entry, row, body):
        warnings.append("This item asks for a stamped copy, and nothing in this file mentions a stamp.")
    if warnings:
        result["warnings"] = warnings
    return result


def add_route_station(server, route_id, name, date, end=None, time=None, file_id=None):
    core = _writing(server)
    route_id = _number(route_id, "route_id")
    name = str(name or "").strip()
    if not name:
        raise ValueError("name must not be empty")
    try:
        day = dt.date.fromisoformat(str(date).strip())
    except ValueError:
        raise ValueError("date must be a day as YYYY-MM-DD") from None
    study_timeline.ensure_schema(core)
    route = next((route for route in study_timeline.routes(core) if route["id"] == route_id), None)
    if route is None:
        raise LookupError(f"There is no route with id {route_id}. list_routes shows the routes; create_route makes one.")
    last = day
    if end:
        try:
            last = dt.date.fromisoformat(str(end).strip())
        except ValueError:
            raise ValueError("end must be a day as YYYY-MM-DD") from None
        if last < day:
            raise ValueError("end is before date")
    same = next((stop for stop in route["stations"] if stop["name"] == name and stop["date_start"] == day.isoformat()), None)
    if same is not None:
        return {"route": i18n.t(route["name"]), "route_id": route_id, "station_id": same["id"], "station": name,
                "date": day.isoformat(), "already_there": True}
    sentence = ""
    if file_id is not None:
        file_id = _number(file_id, "file_id")
        if server.visible_file(core, file_id) is None:
            raise LookupError(f"There is no file with id {file_id}.")
    station_id = study_timeline.add_station(core, route_id, name, start=day.isoformat(),
                                            end=last.isoformat() if last != day else "", at=str(time or "").strip()[:5],
                                            file_id=file_id, sentence=sentence)
    reply = {"route": i18n.t(route["name"]), "route_id": route_id, "station_id": station_id, "station": name, "date": day.isoformat(),
             "days_left": (day - study_timeline.today()).days}
    if reply["days_left"] < 0:
        reply["note"] = "This day has already passed."
    return reply


# ---------------------------------------------------------------- dates, routes and checklists

def _offer_key(offer):
    return f"{offer['file_id']}|{offer['signature']}"


def _offers(server, core):
    study_timeline.ensure_schema(core)
    found = study_timeline.library_dates(core)
    seen = _visible_ids(server, core, [item["file_id"] for item in found])
    found = [item for item in found if item["file_id"] in seen]
    return study_timeline.suggestions(core, study_timeline.routes(core), found)


def dates_in_files(server, days=60, past_days=0, query=""):
    core = server.archive()
    days = max(0, min(_number(days, "days"), 400))
    past_days = max(0, min(_number(past_days, "past_days"), 400))
    today = study_timeline.today()
    first, last = (today - dt.timedelta(days=past_days)).isoformat(), (today + dt.timedelta(days=days)).isoformat()
    words = [word for word in str(query or "").split() if word]
    dates, repeats = [], {}
    for offer in _offers(server, core):
        end = offer["end"] or offer["start"]
        if end < first or offer["start"] > last:
            continue
        sentence = " ".join(str(offer.get("sentence") or "").split())
        if words and not all(word in sentence or word in offer["file_name"] for word in words):
            continue
        same = (offer["start"], offer["end"], sentence)
        if same in repeats:  # The same sentence in three copies of a notice is one date.
            repeats[same]["also_in"] += 1
            continue
        entry = {"date": offer["start"], "end": offer["end"] if offer["end"] != offer["start"] else None,
                 "time": offer.get("time") or None, "what": offer.get("label") or i18n.t(study_timeline.KIND_NAMES.get(offer["kind"], "")),
                 "kind": offer["kind"], "days_left": (dt.date.fromisoformat(offer["start"]) - today).days,
                 "sentence": sentence[:160], "file": {"id": offer["file_id"], "name": offer["file_name"]},
                 "on_route": offer.get("route_name") and i18n.t(offer["route_name"]) or None, "offer_key": _offer_key(offer), "also_in": 0}
        repeats[same] = entry
        dates.append(entry)
    dates.sort(key=lambda entry: entry["date"])
    return {"today": today.isoformat(), "dates": dates[:80], "more": max(0, len(dates) - 80)}


def _marked(segments, sign):
    return "".join(f"[{sign}{text}{sign}]" if changed and sign == "-" else f"{{+{text}+}}" if changed else text
                   for text, changed in segments)


def compare_versions(server, older_id, newer_id, limit=20):
    core = server.archive()
    rows = []
    for name, value in (("older_id", older_id), ("newer_id", newer_id)):
        file_id = _number(value, name)
        row = server.visible_file(core, file_id)
        if row is None:
            raise LookupError(f"There is no file with id {file_id}.")
        rows.append(row)
    limit = max(1, min(_number(limit, "limit"), 60))
    found = study_versions.diff(rows[0].get("text") or "", rows[1].get("text") or "")
    changes, entries = [], found["entries"] if "entries" in found else found.get("paragraphs", [])
    pending = None
    for entry in entries:
        if entry["kind"] == "removed" and entry.get("segments"):
            pending = entry
            continue
        if entry["kind"] == "added" and entry.get("segments") and pending is not None:
            changes.append({"edited": _marked(pending["segments"], "-")[:200] + " → " + _marked(entry["segments"], "+")[:200]})
            pending = None
            continue
        pending = None
        if entry["kind"] in ("added", "removed"):
            changes.append({entry["kind"]: entry["text"][:300]})
    return {"older": rows[0]["name"], "newer": rows[1]["name"], "chars_changed": found["summary"]["chars"],
            "paragraphs_added": found["summary"]["added"], "paragraphs_removed": found["summary"]["removed"],
            "changes": changes[:limit], "more": max(0, len(changes) - limit)}


def list_routes(server):
    core = server.archive()
    study_timeline.ensure_schema(core)
    today = study_timeline.today()
    out = []
    for route in study_timeline.routes(core):
        out.append({"id": route["id"], "name": i18n.t(route["name"]), "template": route["preset"],
                    "stops": [{"id": stop["id"], "name": i18n.t(stop["name"]), "date": stop["date_start"] or None,
                               "end": stop["date_end"] if stop["date_end"] and stop["date_end"] != stop["date_start"] else None,
                               "time": stop["time"] or None, "done": bool(stop["done"]),
                               "days_left": (dt.date.fromisoformat(stop["date_start"]) - today).days if stop["date_start"] else None}
                              for stop in route["stations"]]})
    return {"routes": out, "templates": list(study_timeline.BUILTINS)}


def accept_date(server, offer_key, route_id=None):
    core = _writing(server)
    offer = next((item for item in _offers(server, core) if _offer_key(item) == str(offer_key)), None)
    if offer is None:
        raise LookupError("No such date, or it is already on a route. Call dates_in_files again for current offer_key values.")
    target = _number(route_id, "route_id") if route_id is not None else None
    if target is not None and not any(route["id"] == target for route in study_timeline.routes(core)):
        raise LookupError(f"There is no route with id {target}. list_routes shows them; create_route makes one.")
    station_id = study_timeline.accept(core, offer, target)
    route = next(route for route in study_timeline.routes(core) if any(stop["id"] == station_id for stop in route["stations"]))
    stop = next(stop for stop in route["stations"] if stop["id"] == station_id)
    return {"route": i18n.t(route["name"]), "route_id": route["id"], "station_id": station_id, "station": i18n.t(stop["name"]),
            "date": stop["date_start"], "from_file": offer["file_name"]}


def create_route(server, name, template="blank"):
    core = _writing(server)
    name = str(name or "").strip()
    if not name:
        raise ValueError("name must not be empty")
    template = str(template or "blank")
    if template != "blank" and template not in study_timeline.BUILTINS:
        raise LookupError(f"No route template {template}. Use blank or one of: {', '.join(study_timeline.BUILTINS)}.")
    study_timeline.ensure_schema(core)
    route_id = study_timeline.add_route(core, template, name=name)
    return {"route_id": route_id, "name": name, "stops": [{"id": stop["id"], "name": i18n.t(stop["name"])}
            for route in study_timeline.routes(core) if route["id"] == route_id for stop in route["stations"]]}


def remove_route_station(server, station_id):
    core = _writing(server)
    station_id = _number(station_id, "station_id")
    study_timeline.ensure_schema(core)
    stop = next((stop for route in study_timeline.routes(core) for stop in route["stations"] if stop["id"] == station_id), None)
    if stop is None:
        raise LookupError(f"There is no stop with id {station_id}.")
    study_timeline.delete_station(core, station_id)
    return {"removed": i18n.t(stop["name"]), "date": stop["date_start"] or None}


def list_checklist_templates(server):
    core = server.archive()
    study_checklist.ensure_schema(core)
    found = []
    for spec in study_checklist.templates(core, include_hidden=False):
        found.append({"key": spec["ref"], "title": study_checklist.template_title(spec, i18n.t),
                      "items": [i18n.t(item.get("label", "")) for item in spec.get("items", [])]})
    return {"templates": found}


def create_checklist(server, title, template="blank", items=None, deadline=None):
    core = _writing(server)
    title = str(title or "").strip()
    if not title:
        raise ValueError("title must not be empty")
    study_checklist.ensure_schema(core)
    if template not in (None, "", "blank") and study_checklist.get_template(core, template) is None:
        raise LookupError(f"No checklist template {template}. list_checklist_templates shows them.")
    day = None
    if deadline:
        try:
            day = dt.date.fromisoformat(str(deadline).strip())
        except ValueError:
            raise ValueError("deadline must be a day as YYYY-MM-DD") from None
    list_id = study_checklist.create_list(core, template or "blank", title=title, deadline=day)
    for label in [str(item).strip() for item in (items or []) if str(item).strip()][:40]:
        study_checklist.add_item(core, list_id, label)
    state = study_checklist.get_list(core, list_id)
    return {"list_id": list_id, "title": title, "items": [{"id": item["id"], "label": study_checklist.display_label(item, i18n.t)}
                                                          for item in state["items"]]}


def remove_from_checklist(server, list_id, item, file_id):
    core = _writing(server)
    list_id, file_id = _number(list_id, "list_id"), _number(file_id, "file_id")
    state = study_checklist.get_list(core, list_id)
    if state is None:
        raise LookupError(f"There is no checklist with id {list_id}.")
    found = study_checklist._find_item(state, item, i18n.t)
    study_checklist.unassign(core, found["id"], file_id)
    row = core.get_file(file_id)
    return {"list_id": list_id, "item": study_checklist.display_label(found, i18n.t), "removed": row["name"] if row else file_id}


HANDLERS = {"upcoming_deadlines": upcoming_deadlines, "checklist_status": checklist_status, "version_families": version_families,
            "term_summary": term_summary, "zotero_lookup": zotero_lookup, "assign_to_checklist": assign_to_checklist,
            "add_route_station": add_route_station, "today_brief": today_brief, "subject_pack": subject_pack,
            "dates_in_files": dates_in_files, "compare_versions": compare_versions, "list_routes": list_routes, "list_checklist_templates": list_checklist_templates,
            "accept_date": accept_date, "create_route": create_route, "remove_route_station": remove_route_station,
            "create_checklist": create_checklist, "remove_from_checklist": remove_from_checklist}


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
