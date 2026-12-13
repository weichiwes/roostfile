"""The window's side of agent_bridge: shows what an AI agent asks for and applies what the person allows.

One dialog per request, on top of whatever is open, because the person is usually looking
at the agent's chat, not at Roostfile. Everything is ticked as asked; the person can untick
any part. Nothing happens until they click Allow, and Cancel or closing the dialog says no.
An update request gets its own short question. Settings lists the assistants allowed so far
and what they did (agent_bridge's activity log), with a way to take access back.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)

import agent_bridge
from i18n import t
import theme

TICK_MS = 1500
NOTE_FOLDERS = agent_bridge.NOTE_FOLDERS
READING_TOOLS = {"ask_files", "search_files", "read_file_text", "library_overview", "recent_files", "today_brief", "subject_pack",
                 "version_families", "checklist_status", "upcoming_deadlines", "dates_in_files", "compare_versions"}
ALIVE_EVERY = 4  # Ticks between touches of app-alive, well inside agent_bridge.ALIVE_SECONDS.


def style():
    return f"""
QDialog {{ background:{theme.BG}; }}
QLabel#agTitle {{ font-size:18px; font-weight:bold; color:{theme.TEXT}; }}
QLabel#agText {{ font-size:14px; color:{theme.TEXT_2}; }}
QLabel#agNote {{ font-size:13px; color:{theme.TEXT_3}; }}
QLabel#agGroup {{ font-size:13px; font-weight:bold; color:{theme.TEXT}; padding-top:6px; }}
QFrame#agCard {{ background:{theme.CARD}; border:1px solid {theme.HAIRLINE}; border-radius:{theme.RADIUS}px; }}
QCheckBox {{ font-size:14px; color:{theme.TEXT}; spacing:8px; }}
"""


def _label(text, name):
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


def folder_title(path) -> str:
    """What a folder is, in words a person knows: WeChat's download folder is not "FileStorage"."""
    lowered = str(path).replace("\\", "/").casefold()
    if "wechat files" in lowered or "xwechat_files" in lowered:
        return t("Files received in WeChat")
    if "tencent files" in lowered or "/qq/" in lowered:
        return t("Files received in QQ")
    return Path(str(path)).name or str(path)


class RequestDialog(QDialog):
    """What one agent asks for, each part with its own tick."""

    def __init__(self, request, module_titles, parent=None):
        super().__init__(parent)
        self.request = request
        self.setWindowTitle(t("An AI assistant asks to use Roostfile"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setStyleSheet(style())
        self.setMinimumWidth(460)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 20, 22, 16)
        outer.setSpacing(10)
        outer.addWidget(_label(t("{client} asks to use Roostfile", client=request["client"]), "agTitle"))
        outer.addWidget(_label(t("It asked from your computer just now. Untick anything you don't want."), "agText"))
        outer.addWidget(_label(t("The name is what the program calls itself. Allow only if you just asked an AI assistant to use Roostfile."), "agNote"))
        card = QFrame()
        card.setObjectName("agCard")
        inside = QVBoxLayout(card)
        inside.setContentsMargins(16, 12, 16, 12)
        inside.setSpacing(6)
        self.read = QCheckBox(t("Search the archive and read the text of files"))
        self.read.setChecked(True)
        inside.addWidget(self.read)
        inside.addWidget(_label(t("What it reads goes to the AI service behind the assistant."), "agNote"))
        self.write = None
        if request["write"]:
            # A checkbox does not wrap its text, so the box says it short and a label under it says the rest.
            self.write = QCheckBox(t("Organise and save notes"))
            self.write.setChecked(True)
            inside.addWidget(self.write)
            inside.addWidget(_label(t("Collections, links, checklists, dates, and notes it writes for you as new files. "
                                      "Your files are not moved, renamed, changed or deleted: moving needs its own switch in Settings and your Allow each time."), "agNote"))
        self.folders = []
        paths = [path for path in request["paths"] if not agent_bridge.risky_folder(path)]
        if paths:
            inside.addWidget(_label(t("Add these folders to the archive"), "agGroup"))
            for path in paths:
                box = QCheckBox(folder_title(path))
                box.setToolTip(path)
                box.setChecked(True)
                inside.addWidget(box)
                note = _label(path, "agNote")
                note.setTextInteractionFlags(Qt.TextSelectableByMouse)
                inside.addWidget(note)
                self.folders.append((path, box))
        self.modules = []
        known = [key for key in request["modules"] if key in module_titles]
        if known:
            inside.addWidget(_label(t("Turn on these modules"), "agGroup"))
            for key in known:
                box = QCheckBox(t(module_titles[key]))
                box.setChecked(True)
                inside.addWidget(box)
                self.modules.append((key, box))
        outer.addWidget(card)
        outer.addWidget(_label(t("You can change this any time in Settings, under connected tools."), "agNote"))
        buttons = QDialogButtonBox()
        allow = buttons.addButton(t("Allow"), QDialogButtonBox.AcceptRole)
        allow.setObjectName("primary")
        buttons.addButton(t("Don't allow"), QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        # Organising and adding need reading: unticking it unticks and locks the rest.
        self.read.toggled.connect(self.follow_read)

    def follow_read(self, checked):
        for box in [self.write, *[box for _, box in self.folders], *[box for _, box in self.modules]]:
            if box is not None:
                box.setEnabled(checked)
                if not checked:
                    box.setChecked(False)

    def choices(self) -> dict:
        return {"read": self.read.isChecked(), "write": bool(self.write and self.write.isChecked()),
                "paths": [path for path, box in self.folders if box.isChecked()],
                "modules": [key for key, box in self.modules if box.isChecked()]}


class MovesDialog(QDialog):
    """A move plan an assistant proposed: every file, from where to where. Only Allow carries it out."""

    def __init__(self, request, plan, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("An AI assistant proposes moving files"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setStyleSheet(style())
        self.setMinimumWidth(560)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 20, 22, 16)
        outer.setSpacing(10)
        moving = [entry for entry in plan["entries"] if not entry.get("aside")]
        aside = [entry for entry in plan["entries"] if entry.get("aside")]
        outer.addWidget(_label(t("{client} proposes moving {count} files", client=request["client"], count=len(plan["entries"])), "agTitle"))
        if plan.get("reason"):
            outer.addWidget(_label(plan["reason"], "agText"))
        listing = QListWidget()
        for entry in moving:
            origin, target = Path(entry["from"]), Path(entry["to"])
            renamed = origin.name != target.name
            text = (f"{origin.name}  →  {target.parent.name}{'/' + target.name if renamed else ''}")
            item = QListWidgetItem(text)
            item.setToolTip(f"{entry['from']}\n→ {entry['to']}")
            listing.addItem(item)
        for entry in aside:
            item = QListWidgetItem(t("{name}  →  set aside", name=Path(entry["from"]).name))
            item.setToolTip(f"{entry['from']}\n→ {entry['to']}")
            listing.addItem(item)
        outer.addWidget(listing, 1)
        outer.addWidget(_label(t("Nothing is deleted: files set aside go to a set-aside folder beside them. "
                                 "Settings, under connected tools, puts everything back with one click."), "agNote"))
        buttons = QDialogButtonBox()
        allow = buttons.addButton(t("Move them"), QDialogButtonBox.AcceptRole)
        allow.setObjectName("primary")
        buttons.addButton(t("Don't move"), QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)


class AgentRequests(QObject):
    """Watches for requests while the window runs. host is the main window (desktop_app.ArchiveWindow).

    One watcher per program: the app has one window, and a window made later (tests make hundreds)
    takes over from the one before, whose timer stops.
    """

    active = None

    def __init__(self, host, data_dir, ask=None):
        super().__init__(host)
        previous = AgentRequests.active
        if previous is not None:
            try:
                previous.timer.stop()
            except RuntimeError:
                pass  # Its window is gone already.
        AgentRequests.active = self
        self.host = host
        self.data_dir = Path(data_dir)
        self.ask = ask or self.ask_person  # Tests answer for the person.
        self.ask_update_fn = self.ask_update
        self.ask_moves_fn = self.ask_moves
        self.start_updater = agent_bridge.start_updater
        self.busy = False
        self.ticks = 0
        self.last_activity = None
        self.announced = set()  # Assistants the tray has already told the person about, this run.
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(TICK_MS)
        agent_bridge.touch_alive(self.data_dir)

    def tick(self):
        self.ticks += 1
        if self.ticks % ALIVE_EVERY == 0:
            try:
                agent_bridge.touch_alive(self.data_dir)
            except OSError:
                pass
        self.watch_activity()
        if self.ticks % ALIVE_EVERY == 1:
            self.guard_settings()
        if self.busy:
            return
        for request in agent_bridge.pending(self.data_dir):
            self.busy = True
            try:
                self.handle(request)
            finally:
                self.busy = False
            break  # One at a time; the next tick shows the next.

    def module_titles(self) -> dict:
        import study_kit
        present = dict(getattr(self.host, "study_classes", {}) or {})
        return {key: info["title"] for key, info in study_kit.MODULES.items() if key in present}

    def ask_person(self, request):
        # No parent: the main window is often hidden in the tray, and a dialog must show on its own, on top.
        dialog = RequestDialog(request, self.module_titles(), None)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog.choices() if dialog.exec() == QDialog.Accepted else None

    def watch_activity(self):
        """While an assistant reads, Roo pulls sheets from her folder, as she does for a scan."""
        try:
            stamp = (self.data_dir / agent_bridge.LOG).stat().st_mtime
        except OSError:
            return
        if stamp != self.last_activity:
            first = self.last_activity is None
            self.last_activity = stamp
            if not first and time.time() - stamp < 10:
                found = agent_bridge.activity(self.data_dir, limit=1)
                if found and found[0].get("ok") and (found[0].get("tool") in READING_TOOLS or found[0].get("tool") == "save_note"):
                    self.show_work(found[0])

    def show_work(self, entry):
        """What the assistant just had Roostfile do, said by Roo; and once per assistant, a tray notice when the window is hidden.

        The person is looking at the assistant's chat. This is how they see that the answer stands on their own archive."""
        client = entry["client"].replace(" (command line)", "")
        self.host.roo_say(work_line(entry, client), "working", 3)
        if client in self.announced:
            return
        tray = getattr(self.host, "tray", None)
        hidden = not self.host.isVisible() if hasattr(self.host, "isVisible") else False
        if tray is not None and hidden:
            self.announced.add(client)
            try:
                from i18n import app_name
                tray.showMessage(app_name(), t("{client} is using Roostfile to find your files. Settings, under connected tools, shows what it looked at.",
                                               client=client))
            except RuntimeError:
                pass  # The tray icon is gone.

    def handle(self, request):
        if request.get("kind") == "update":
            self.handle_update(request)
            return
        if request.get("kind") == "moves":
            self.handle_moves(request)
            return
        choices = self.ask(request)
        if not agent_bridge.still_waiting(self.data_dir, request["id"]):
            return  # The agent gave up while the dialog was open.
        if not choices or not choices.get("read"):
            agent_bridge.respond(self.data_dir, request["id"], False)
            return
        host = self.host
        host.save_setting("mcp", True)
        if choices.get("write"):
            host.save_setting("mcp_write", True)
        added, covered, problems = [], [], []
        for path in choices.get("paths") or []:
            if path not in request["paths"] or agent_bridge.risky_folder(path):
                continue  # Only what the agent asked for and the person ticked, never a whole drive.
            outcome = self.add_folder(path)
            if outcome == "added":
                added.append(path)
            elif outcome == "covered":
                covered.append(path)
            else:
                problems.append({"path": path, "error": outcome})
        turned_on = []
        for key in choices.get("modules") or []:
            if key in request["modules"] and key in self.module_titles():
                host.set_module_enabled(key, True)
                turned_on.append(key)
        clients = [item for item in host.setting("ai_clients", []) or [] if isinstance(item, dict) and item.get("name") != request["client"]]
        host.save_setting("ai_clients", [*clients, {"name": request["client"], "allowed": time.strftime("%Y-%m-%d %H:%M")}])
        if added:
            host.refresh_stats()
            if not host.scanning:
                host.start_scan()
        agent_bridge.respond(self.data_dir, request["id"], True, can_change=host.setting("mcp_write") is True,
                             folders_added=added, folders_already_in=covered, folder_problems=problems, modules_on=turned_on,
                             scanning=bool(added))
        host.confirm(t("{client} can now use Roostfile", client=request["client"]), 5)
        host.roo_say(t("Hello, {client}! I'll show you where everything is.", client=request["client"]), "greeting", 5)

    def add_folder(self, path) -> str:
        """"added", "covered" (already in the archive, inside a folder it reads) or why it could not be added."""
        import study_connect
        core = self.host.core
        sources = core.sources()
        state = study_connect.folder_state(path, sources)
        if state in ("added", "inside"):
            return "covered"
        if state == "contains":
            inner = [source for source in sources if not source.get("picks") and study_connect._within(source["path"], path)]
            notes = {name.casefold() for name in NOTE_FOLDERS}
            if all(Path(source["path"]).name.casefold() in notes for source in inner):
                # Only the AI notes folder is inside: it simply becomes part of the bigger folder.
                for source in inner:
                    core.remove_source(source["id"])
            else:
                names = "、".join(Path(source["path"]).name for source in inner)
                return t("This folder already holds {names}, which Roostfile reads on its own. Remove that under Sources first to add the whole folder.", names=names)
        try:
            core.add_source(path)
            return "added"
        except (ValueError, OSError, RuntimeError) as exc:
            return t(str(exc))

    def guard_settings(self):
        """Permissions change only here. If something edited ui-state.json behind the window's back, put it back and say so."""
        host = self.host
        try:
            on_disk = json.loads(Path(host.config_file).read_text(encoding="utf-8"))
        except (OSError, ValueError, AttributeError):
            return
        keys = ("mcp", "mcp_write", "mcp_hidden_sources", "allow_moves")
        if not isinstance(on_disk, dict) or all(on_disk.get(key) == host.config.get(key) for key in keys):
            return
        raised = any(on_disk.get(key) is True and host.config.get(key) is not True for key in ("mcp", "mcp_write", "allow_moves"))
        host.save_config()
        if raised:
            host.show_status(t("A program outside Roostfile tried to turn on AI access. Roostfile turned it back off."), 8)

    def ask_moves(self, request, plan):
        dialog = MovesDialog(request, plan, None)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog.exec() == QDialog.Accepted

    def handle_moves(self, request):
        import moves
        try:
            plan = moves.load(self.data_dir, request.get("plan_id"))
        except LookupError:
            agent_bridge.respond(self.data_dir, request["id"], False, error="no such plan")
            return
        if self.host.setting(moves.SWITCH) is not True or plan.get("status") != "proposed":
            moves.decline(self.data_dir, plan["id"])
            agent_bridge.respond(self.data_dir, request["id"], False, error="moving files is off" if plan.get("status") == "proposed" else plan.get("status"))
            return
        allowed = self.ask_moves_fn(request, plan)
        if not allowed:
            moves.decline(self.data_dir, plan["id"])
            agent_bridge.respond(self.data_dir, request["id"], False)
            return
        result = moves.apply(self.data_dir, plan["id"])
        agent_bridge.respond(self.data_dir, request["id"], True, counts=result["counts"])
        host = self.host
        if not host.scanning:
            host.start_scan()
        done = result["counts"].get("moved", 0)
        host.confirm(t("Moved {count} files. Settings, under connected tools, can put them back.", count=done), 6)
        host.roo_say(t("Moved {count} files for {client}", count=done, client=request["client"]), "working", 4)

    def ask_update(self, request):
        box = QMessageBox(QMessageBox.Question, t("Update Roostfile"),
                          t("{client} asks to update Roostfile to the latest version.", client=request["client"]))
        box.setInformativeText(t("Roostfile closes, an installer window downloads the update, then Roostfile opens again. Your library is kept."))
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        go = box.addButton(t("Update now"), QMessageBox.AcceptRole)
        box.addButton(t("Not now"), QMessageBox.RejectRole)
        box.exec()
        return box.clickedButton() is go

    def handle_update(self, request):
        allowed = self.ask_update_fn(request)
        if not agent_bridge.still_waiting(self.data_dir, request["id"]):
            return
        if not allowed:
            agent_bridge.respond(self.data_dir, request["id"], False)
            return
        try:
            self.start_updater(request["mirror_first"])
        except OSError as exc:
            agent_bridge.respond(self.data_dir, request["id"], True, error=str(exc))
            return
        agent_bridge.respond(self.data_dir, request["id"], True)
        QTimer.singleShot(300, self.host.quit_app)  # The installer waits a few seconds for this window to close.


# ---------------------------------------------------------------- Settings

TOOL_WORDS = {
    "ask_files": "asked", "search_files": "searched", "read_file_text": "read", "library_overview": "looked over the archive",
    "recent_files": "listed recent files", "suggest_folders": "looked for folders to add", "today_brief": "read today's brief",
    "subject_pack": "looked at a subject's files", "save_note": "saved a note", "list_collections": "listed collections",
    "list_collection_files": "opened a collection", "list_linked_files": "listed linked files", "link_files": "linked files",
    "add_to_collection": "added to a collection", "upcoming_deadlines": "checked dates", "checklist_status": "checked checklists",
    "version_families": "compared versions", "term_summary": "read the year in files", "zotero_lookup": "looked up Zotero",
    "assign_to_checklist": "filled a checklist item", "add_route_station": "added a route stop",
    "dates_in_files": "looked for dates in files", "list_routes": "looked at routes", "list_checklist_templates": "looked at checklist templates",
    "accept_date": "put a date on a route", "create_route": "started a route", "remove_route_station": "removed a route stop",
    "create_checklist": "started a checklist", "remove_from_checklist": "took a file off a checklist", "unlink_files": "untied files",
    "remove_from_collection": "took files out of a collection", "compare_versions": "compared two versions",
    "open": "opened", "reveal": "showed in its folder",
}


def work_line(entry, client) -> str:
    """Roo's words for one call: what was found, read or saved, not just that something happened."""
    tool = entry.get("tool")
    if tool in ("search_files", "ask_files") and isinstance(entry.get("count"), int) and entry["count"]:
        return t("Found {count} files for {client}", count=entry["count"], client=client)
    if tool == "read_file_text" and entry.get("detail"):
        return t("{client} is reading {file}", client=client, file=entry["detail"].split(" · ")[0])
    if tool == "save_note":
        return t("Saved a note for {client}", client=client)
    return t("{client} is looking through your files", client=client)


def activity_line(entry) -> str:
    when = time.strftime("%m-%d %H:%M", time.localtime(entry.get("at", 0)))
    words = t(TOOL_WORDS.get(entry.get("tool"), "used {tool}"), tool=entry.get("tool", ""))
    detail = f"「{entry['detail']}」" if entry.get("detail") else ""
    count = t(" · {count} results", count=entry["count"]) if isinstance(entry.get("count"), int) else ""
    refused = t(" · refused") if entry.get("refused") else t(" · failed") if not entry.get("ok", True) else ""
    return f"{when}  {entry.get('client', '')} {words}{detail}{count}{refused}"


class ActivityDialog(QDialog):
    """What assistants did, newest first. The log stays in the archive folder."""

    def __init__(self, data_dir, parent=None):
        super().__init__(parent)
        self.data_dir = data_dir
        self.setWindowTitle(t("What AI assistants did"))
        self.setStyleSheet(style())
        self.resize(560, 460)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.addWidget(_label(t("Every search and read by a connected assistant, newest first. This record stays on this computer."), "agText"))
        self.list = QListWidget()
        outer.addWidget(self.list, 1)
        row = QHBoxLayout()
        clear = QPushButton(t("Clear the record"))
        clear.clicked.connect(self.clear)
        row.addWidget(clear)
        row.addStretch(1)
        close = QPushButton(t("Close the list"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        outer.addLayout(row)
        self.fill()

    def fill(self):
        self.list.clear()
        entries = agent_bridge.activity(self.data_dir)
        for entry in entries:
            self.list.addItem(QListWidgetItem(activity_line(entry)))
        if not entries:
            self.list.addItem(QListWidgetItem(t("No assistant has used Roostfile yet.")))

    def clear(self):
        agent_bridge.clear_activity(self.data_dir)
        self.fill()


def add_assistants(host, layout, read_box, write_box, label):
    """Settings: the assistants allowed so far, the activity record, and taking access back."""
    clients = [item for item in host.setting("ai_clients", []) or [] if isinstance(item, dict) and item.get("name")]
    if clients:
        names = "、".join(f"{item['name']}（{item.get('allowed', '')}）" for item in clients[-6:]) if host.setting("language") == "zh" \
            else ", ".join(f"{item['name']} ({item.get('allowed', '')})" for item in clients[-6:])
        line = label(t("Allowed so far: {names}", names=names), "caption")
        line.setWordWrap(True)
        layout.addWidget(line)
    row = QHBoxLayout()
    record = QPushButton(t("What AI assistants did"))
    record.setObjectName("quiet")
    record.clicked.connect(lambda: ActivityDialog(host.data_root, host).exec())
    row.addWidget(record)
    revoke = QPushButton(t("Take back access"))
    revoke.setObjectName("quiet")
    holder = []

    def take_back():
        host.save_setting("mcp", False)
        host.save_setting("mcp_write", False)
        host.save_setting("allow_moves", False)
        if holder:
            holder[0].setChecked(False)
        host.save_setting("ai_clients", [])
        read_box.setChecked(False)
        write_box.setChecked(False)
        host.confirm(t("Access taken back. An assistant has to ask again."), 4)
    revoke.clicked.connect(take_back)
    revoke.setEnabled(bool(host.setting("mcp")))
    read_box.toggled.connect(revoke.setEnabled)
    row.addWidget(revoke)
    row.addStretch(1)
    layout.addLayout(row)
    holder.append(add_moves(host, layout, label))


def add_moves(host, layout, label):
    """The switch for move plans, off until the person turns it on, and a way to put the last plan back."""
    import moves
    moves_box = QCheckBox(t("Let assistants propose moving and renaming files"))
    moves_box.setChecked(host.setting(moves.SWITCH) is True)
    moves_box.toggled.connect(lambda on: host.save_setting(moves.SWITCH, bool(on)))
    layout.addWidget(moves_box)
    note = label(t("Each plan shows here first and moves nothing until you allow it. Nothing is ever deleted, and every plan can be put back."), "caption")
    note.setWordWrap(True)
    layout.addWidget(note)
    done = [plan for plan in moves.recent(host.data_root) if plan["status"] in ("applied", "partly undone")]
    if done:
        last = done[0]
        row = QHBoxLayout()
        undo = QPushButton(t("Put back the last move ({count} files)", count=last["counts"].get("moved", 0)))
        undo.setObjectName("quiet")

        def put_back():
            result = moves.undo(host.data_root, last["plan_id"])
            undo.setEnabled(False)
            if not host.scanning:
                host.start_scan()
            left = sum(1 for move in result["moves"] if move.get("undo") not in (None, "put back"))
            host.confirm(t("Put the files back.") if not left else t("Put most files back; {count} could not go back.", count=left), 6)
        undo.clicked.connect(put_back)
        row.addWidget(undo)
        row.addStretch(1)
        layout.addLayout(row)
    return moves_box
