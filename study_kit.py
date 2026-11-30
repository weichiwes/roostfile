"""Modules: optional pages a person picks from a library, for exams, applications, a thesis.

Nobody needs all of them. Someone sitting only CET-6 has no thesis, and a PhD has
no civil-service exam, so the sidebar starts with none, and the module library
offers them grouped by what people are doing. Turning one off only hides it: its
lists, routes and marks stay in the archive and come back with it.

Each module lives in its own ``page_<key>.py`` with a ``Page`` class built on
``StudyPage``, its data logic in ``study_<key>.py`` (no Qt, so it can be tested
alone and reused on other platforms), and its Chinese wording in
``words_<key>.py``. ``MODULES`` says what each one is for; the window lists the
ones a person turned on, in the order they chose.

A page talks to the window only through ``Host`` below, so pages never reach into
the window's internals and the window can change without breaking them.
"""
from __future__ import annotations

import importlib
import traceback
from typing import Protocol

from PySide6.QtWidgets import QWidget

# Groups in the library, in order: (key, English title, glyph).
GROUPS = (
    ("exam", "Exams", "route"),
    ("job", "Applications and jobs", "check"),
    ("research", "Thesis and research", "branch"),
    ("review", "Look back and tidy up", "chart"),
    ("connect", "Work with other apps", "link"),
)

# What people are preparing for, offered as a first question in the library.
SCENARIOS = (
    ("cet", "CET-4/6"),
    ("finals", "Midterms and finals"),
    ("kaoyan", "Postgraduate exam"),
    ("civil", "Civil service and public jobs"),
    ("job", "Job hunting"),
    ("thesis", "Thesis"),
)

# Each module: English title and one-line summary (translated by the window), glyph,
# the groups it is listed under, and the scenarios it helps with.
MODULES = {
    "timeline": {"title": "Exam routes", "summary": "Every exam and application as a metro line, with a countdown to the next stop.",
                 "glyph": "route", "groups": ("exam", "job", "research"), "scenarios": ("cet", "kaoyan", "civil", "job", "thesis", "finals")},
    "checklist": {"title": "Checklists", "summary": "Collect the documents a review, an application or a course needs on one stamp card.",
                  "glyph": "check", "groups": ("exam", "job", "research"), "scenarios": ("kaoyan", "civil", "job", "thesis", "finals")},
    "versions": {"title": "Version trees", "summary": "Which draft is which, across folders, and which one you sent.",
                 "glyph": "branch", "groups": ("research", "job"), "scenarios": ("thesis", "job", "kaoyan")},
    "report": {"title": "Year in files", "summary": "A term of files in numbers, a dusty bookshelf and duplicates to clear.",
               "glyph": "chart", "groups": ("review",), "scenarios": ()},
    "connect": {"title": "Connected apps", "summary": "WeChat, cloud drives, Zotero, calendars, notes and AI assistants, in one place.",
                "glyph": "link", "groups": ("connect",), "scenarios": ("thesis",)},
    "kaoyan": {"title": "Kaoyan sprint", "summary": "The exam countdown and timetable, what to bring, a shelf per subject, your scores, and Roo cheering you on.",
               "glyph": "trophy", "groups": ("exam",), "scenarios": ("kaoyan",)},
}

# Roo's props, drawn over her (or a person's own picture) by the window. A module asks for them
# through roo_state() in its study_<key>.py; only modules that are turned on are asked.
ROO_PROPS = ("headband", "banner", "cheer", "hat")
PAGES = tuple(MODULES)


class Host(Protocol):
    """What the window offers a module page and the library."""

    core: object  # core.ArchiveCore
    covers: object  # visual_widgets.CoverLoader
    reduced_motion: bool

    def select_file(self, file_id: int) -> None: ...  # Shows it in the details panel.
    def open_file(self, file_id: int) -> None: ...
    def reveal_file(self, file_id: int) -> None: ...
    def copy_rows(self, rows: list) -> bool: ...  # Puts files on the clipboard, ready to paste.
    def drag_file(self, file_id: int) -> None: ...
    def show_file_menu(self, file_id: int, position) -> None: ...  # position is global.
    def show_status(self, text: str, seconds: int = 0) -> None: ...
    def roo_say(self, text: str, mood: str = "happy", seconds: int = 4) -> None: ...  # Roo reacts, if she is out.
    def set_page_caption(self, text: str) -> None: ...  # The small text beside the page title.
    # Modules
    def enabled_modules(self) -> list: ...  # Keys, in sidebar order.
    def set_module_enabled(self, key: str, enabled: bool) -> None: ...  # Adds or hides it; data is kept.
    def open_module(self, key: str) -> None: ...  # Shows a module's page.
    def add_folder(self, path: str) -> bool: ...  # Adds a folder to the archive and starts reading it; False if it cannot be added.
    def setting(self, key: str, default=None): ...  # The window's saved settings (ui-state.json).
    def save_setting(self, key: str, value) -> None: ...
    # Roo, for modules that cheer. A module's study_<key>.py may define:
    #   roo_state(core, today) -> {"props": [names from ROO_PROPS], "say": text or None,
    #                              "say_key": an id said at most once (e.g. "kaoyan-daily-2026-11-30"),
    #                              "mood": "happy" | "excited" | "idle"}
    #   roo_click_line(core, today) -> text or None   (when someone clicks her; the window limits how often)
    # today is a datetime (the window passes now()), so call .date() before comparing with dates.
    # Text is English source, translated with t() by the window.
    def roo_refresh(self) -> None: ...  # Asks the modules again now, after their data changed.
    def roo_celebrate(self, kind: str) -> None: ...  # "landed" (golden scroll and fireworks) or "cheer".
    def roo_portrait(self, height: int, props=()) -> object: ...  # A QImage of her with these props, transparent, for share cards.


class StudyPage(QWidget):
    """Base for a module page. Subclasses set the class attributes and build themselves in __init__."""

    key = ""
    title = ""  # English; translated with t() by the window.
    glyph = "book"  # A name from desktop_app.STROKES.

    def __init__(self, host: Host, parent=None):
        super().__init__(parent)
        self.host = host
        self.setObjectName("content")

    def refresh(self):
        """Called each time the page is shown and after the archive changes."""

    def caption(self) -> str:
        """Shown beside the title, such as "3 of 7 ready"."""
        return ""


def page_class(key):
    """The Page class of a module, or None when it is missing or broken (its own tests catch that)."""
    try:
        return importlib.import_module(f"page_{key}").Page
    except ModuleNotFoundError as error:
        if error.name != f"page_{key}":
            traceback.print_exc()
        return None
    except Exception:  # A broken module must not take the archive down with it.
        traceback.print_exc()
        return None


def available_pages():
    """(key, Page class) for each module that is present, in library order."""
    return [(key, page) for key in PAGES for page in (page_class(key),) if page is not None]


def clean_enabled(saved, present) -> list:
    """The saved module list, kept to modules that exist, each once, in the person's order."""
    present = set(present)
    return list(dict.fromkeys(key for key in (saved or []) if isinstance(key, str) and key in present))


def recommended(scenarios) -> list:
    """Modules that help with any of these scenarios, in library order."""
    wanted = set(scenarios)
    return [key for key, info in MODULES.items() if wanted & set(info["scenarios"])]
