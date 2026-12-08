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
import study_report
import study_timeline
import study_versions

NOT_ALLOWED = "Roostfile has not allowed this. Turn it on in Settings, under connected tools."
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
    {"name": "assign_to_checklist", **_write(
        "Put an archived file on one item of a document checklist, as the student would by hand. The file is not moved or changed. "
        "Needs write access in Settings.",
        {"list_id": {"type": "integer", "description": "A checklist id from checklist_status"},
         "item": {"type": "string", "description": "The item's id from checklist_status (as text, such as \"12\"), or its label, such as 身份证"},
         "file_id": {"type": "integer", "description": "A file id from search_files"}},
        ("list_id", "item", "file_id"))},
    {"name": "add_route_station", **_write(
        "Add a dated stop, such as a registration deadline or an interview, to one of the student's exam routes. "
        "Needs write access in Settings.",
        {"route_id": {"type": "integer", "description": "A route id from upcoming_deadlines"},
         "name": {"type": "string", "description": "What happens, such as 笔试 or Registration closes"},
         "date": {"type": "string", "description": "The day, as YYYY-MM-DD"}},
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
    if not server.allowed("mcp_write"):
        raise PermissionError(NOT_ALLOWED)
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
        newest = max(versions, key=lambda version: (version.mtime, version.id))
        families.append({
            "title": family.title, "versions": len(versions), "folders": len({version.folder for version in versions}),
            "newest": {"id": newest.id, "name": newest.name, "folder": newest.folder, "saved": dt.date.fromtimestamp(newest.mtime).isoformat()},
            "members": [{"id": version.id, "name": version.name, "folder": version.folder, "final_in_name": version.final,
                         "older_edition": version.old, "copy_of": version.copy_of if version.copy_of in seen else None}
                        for version in versions],
            "marks": [{"file_id": version.id, "name": version.name, "mark": study_versions.mark_text(marked[version.id]["label"], names)}
                      for version in versions if version.id in marked],
        })
        if len(families) >= MAX_FAMILIES:
            break
    return {"total": len(families), "families": families}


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


# ---------------------------------------------------------------- changing

def assign_to_checklist(server, list_id, item, file_id):
    core = _writing(server)
    file_id = _number(file_id, "file_id")
    if server.visible_file(core, file_id) is None:
        raise LookupError(f"There is no file with id {file_id}.")
    return study_checklist.assign(core, _number(list_id, "list_id"), item, file_id, translate=i18n.t)


def add_route_station(server, route_id, name, date):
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
        raise LookupError(f"There is no route with id {route_id}.")
    station_id = study_timeline.add_station(core, route_id, name, start=day.isoformat())
    return {"route": i18n.t(route["name"]), "route_id": route_id, "station_id": station_id, "station": name, "date": day.isoformat(),
            "days_left": (day - study_timeline.today()).days}


HANDLERS = {"upcoming_deadlines": upcoming_deadlines, "checklist_status": checklist_status, "version_families": version_families,
            "term_summary": term_summary, "zotero_lookup": zotero_lookup, "assign_to_checklist": assign_to_checklist,
            "add_route_station": add_route_station}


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
