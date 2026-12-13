"""Moving and renaming files, only when the person turned it on, only after they confirm each plan, always undoable.

An assistant with a shell can move or delete a file in one command, with no preview and no way back.
Roostfile does it differently:
  1. The switch "let assistants propose moves" is off until the person turns it on in the window.
  2. An assistant proposes a plan: each file, where it goes, what it will be called. Nothing moves yet.
  3. The window shows the plan; only Allow there carries it out.
  4. Every move is written down first, so one click puts everything back.
Nothing is ever deleted. A copy the person no longer wants goes to a 栖档回收区 folder beside it, on the same
drive, where they can look before emptying it themselves.

No Qt: the window confirms and calls apply(); assistants call propose() and undo().
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import time
import uuid

SWITCH = "allow_moves"
FOLDER = "moves"
SET_ASIDE = ("栖档回收区", "Roostfile set aside")
MAX_ITEMS = 200
_BAD = '<>:"/\\|?*'


class PlanError(ValueError):
    """A plan that cannot be carried out as written."""


def _within(path, root) -> bool:
    try:
        Path(os.path.normcase(os.path.abspath(path))).relative_to(Path(os.path.normcase(os.path.abspath(root))))
        return True
    except ValueError:
        return False


def _plans(data_dir) -> Path:
    folder = Path(data_dir) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def load(data_dir, plan_id) -> dict:
    if not isinstance(plan_id, str) or len(plan_id) != 12 or not all(char in "0123456789abcdef" for char in plan_id):
        raise LookupError(f"There is no move plan {plan_id}.")
    try:
        return json.loads((_plans(data_dir) / f"{plan_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise LookupError(f"There is no move plan {plan_id}.") from None


def _store(data_dir, plan) -> None:
    path = _plans(data_dir) / f"{plan['id']}.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temp, path)


def _clean_name(name) -> str:
    name = " ".join(str(name or "").split()).strip(" .")
    if not name or any(char in _BAD or ord(char) < 32 for char in name):
        raise PlanError(f"{name!r} is not a usable file name.")
    return name


def _free(target: Path, taken: set) -> Path:
    stem, suffix = target.stem, target.suffix
    number = 2
    while target.exists() or os.path.normcase(str(target)) in taken:
        target = target.with_name(f"{stem} ({number}){suffix}")
        number += 1
    return target


def propose(core, data_dir, rows_by_id, items, set_aside=(), client="", reason="", chinese=True, clock=time.time) -> dict:
    """Writes a plan and returns it. items: [{file_id, folder?, name?}]; set_aside: file ids to put in 栖档回收区.

    A folder must be inside a folder the archive reads (or be made inside one); a new name keeps the
    file's extension. Nothing is overwritten: a taken name gets (2).
    """
    roots = [source["path"] for source in core.sources()]
    entries, taken = [], set()
    wanted = [dict(item, aside=False) for item in items or []] + [{"file_id": file_id, "aside": True} for file_id in set_aside or []]
    if not wanted:
        raise PlanError("The plan is empty.")
    if len(wanted) > MAX_ITEMS:
        raise PlanError(f"At most {MAX_ITEMS} files in one plan.")
    seen = set()
    for item in wanted:
        try:
            file_id = int(item.get("file_id"))
        except (TypeError, ValueError):
            raise PlanError("Each item needs a file_id.") from None
        if file_id in seen:
            raise PlanError(f"File {file_id} is in the plan twice.")
        seen.add(file_id)
        row = rows_by_id.get(file_id)
        if row is None:
            raise LookupError(f"There is no file with id {file_id}.")
        origin = Path(row["path"])
        if not origin.is_file():
            raise PlanError(f"{row['name']} is not where the archive last saw it; scan first.")
        root = next((root for root in roots if _within(origin, root)), None)
        if root is None:
            raise PlanError(f"{row['name']} is not in a folder Roostfile reads.")
        if item["aside"]:
            folder = Path(root) / SET_ASIDE[0 if chinese else 1] / time.strftime("%Y-%m-%d", time.localtime(clock()))
            name = origin.name
        else:
            folder = Path(item.get("folder") or origin.parent)
            if not folder.is_absolute():
                folder = Path(root) / folder
            if not any(_within(folder, root) for root in roots):
                raise PlanError(f"{folder} is outside the folders Roostfile reads; moves stay inside them.")
            if any(part.casefold() in ("wechat files", "xwechat_files", "tencent files") for part in folder.parts):
                raise PlanError("Files are not moved into a chat app's own folders.")
            name = _clean_name(item.get("name") or origin.name)
            if Path(name).suffix.casefold() != origin.suffix.casefold():
                name += origin.suffix  # A new name keeps what kind of file it is.
        target = _free(folder / name, taken)
        if os.path.normcase(str(target)) == os.path.normcase(str(origin)):
            continue
        taken.add(os.path.normcase(str(target)))
        entries.append({"file_id": file_id, "from": str(origin), "to": str(target), "aside": item["aside"],
                        "hash": row.get("content_hash") or "", "size": origin.stat().st_size})
    if not entries:
        raise PlanError("Every file is already where the plan puts it.")
    plan = {"id": uuid.uuid4().hex[:12], "client": str(client)[:60], "reason": " ".join(str(reason or "").split())[:200],
            "created": clock(), "status": "proposed", "entries": entries}
    _store(data_dir, plan)
    return plan


def apply(data_dir, plan_id, clock=time.time) -> dict:
    """Carries out a confirmed plan. Each move is recorded before the next starts; a file that changed or
    vanished since the plan was made is skipped, never guessed at."""
    plan = load(data_dir, plan_id)
    if plan["status"] != "proposed":
        raise PlanError(f"The plan is {plan['status']}, not waiting.")
    plan["status"], plan["started"] = "applying", clock()
    _store(data_dir, plan)
    for entry in plan["entries"]:
        origin, target = Path(entry["from"]), Path(entry["to"])
        try:
            if not origin.is_file() or origin.stat().st_size != entry["size"]:
                entry["result"] = "changed since the plan"
            elif target.exists():
                entry["result"] = "the new place is taken"
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.rename(origin, target) if _same_drive(origin, target) else _copy_then_remove(origin, target)
                entry["result"] = "moved"
        except OSError as exc:
            entry["result"] = f"failed: {exc.strerror or exc}"
        _store(data_dir, plan)
    plan["status"], plan["applied"] = "applied", clock()
    _store(data_dir, plan)
    return summary(plan)


def _same_drive(one: Path, other: Path) -> bool:
    try:
        return os.stat(one).st_dev == os.stat(other.parent).st_dev
    except OSError:
        return False


def _copy_then_remove(origin: Path, target: Path) -> None:
    import shutil
    shutil.copy2(origin, target)
    if target.stat().st_size != origin.stat().st_size:
        target.unlink()
        raise OSError("the copy came out a different size")
    origin.unlink()


def decline(data_dir, plan_id, clock=time.time) -> dict:
    plan = load(data_dir, plan_id)
    if plan["status"] == "proposed":
        plan["status"], plan["declined"] = "declined", clock()
        _store(data_dir, plan)
    return summary(plan)


def undo(data_dir, plan_id, clock=time.time) -> dict:
    """Puts every moved file back where it was, unless something else now sits there or it moved on again."""
    plan = load(data_dir, plan_id)
    if plan["status"] not in ("applied", "partly undone"):
        raise PlanError(f"The plan is {plan['status']}; only a carried-out plan can be undone.")
    left = 0
    for entry in plan["entries"]:
        if entry.get("result") != "moved":
            continue
        origin, target = Path(entry["from"]), Path(entry["to"])
        try:
            if not target.is_file():
                entry["undo"] = "no longer at the new place"
                left += 1
            elif origin.exists():
                entry["undo"] = "something else is at the old place now"
                left += 1
            else:
                origin.parent.mkdir(parents=True, exist_ok=True)
                os.rename(target, origin) if _same_drive(target, origin) else _copy_then_remove(target, origin)
                entry["result"], entry["undo"] = "put back", "put back"
                _remove_empty(target.parent)
        except OSError as exc:
            entry["undo"] = f"failed: {exc.strerror or exc}"
            left += 1
        _store(data_dir, plan)
    plan["status"], plan["undone"] = ("undone" if not left else "partly undone"), clock()
    _store(data_dir, plan)
    return summary(plan)


def _remove_empty(folder: Path) -> None:
    """A dated set-aside folder the undo emptied goes too; nothing else is ever removed."""
    try:
        if folder.parent.name in SET_ASIDE and not any(folder.iterdir()):
            folder.rmdir()
    except OSError:
        pass


def summary(plan) -> dict:
    counts = {}
    for entry in plan["entries"]:
        key = entry.get("result", "waiting")
        counts[key] = counts.get(key, 0) + 1
    return {"plan_id": plan["id"], "status": plan["status"], "client": plan.get("client", ""), "reason": plan.get("reason", ""),
            "counts": counts, "moves": [{"file_id": entry["file_id"], "from": entry["from"], "to": entry["to"],
                                         "set_aside": entry["aside"], **({"result": entry["result"]} if "result" in entry else {}),
                                         **({"undo": entry["undo"]} if "undo" in entry else {})} for entry in plan["entries"]]}


def recent(data_dir, limit=10) -> list[dict]:
    plans = []
    for path in _plans(data_dir).glob("*.json"):
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        plans.append(plan)
    plans.sort(key=lambda plan: -(plan.get("created") or 0))
    return [summary(plan) | {"created": plan.get("created")} for plan in plans[:limit]]
