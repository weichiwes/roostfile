"""The study kit: pages for exam seasons, applications and theses.

Each page lives in its own ``page_<key>.py`` with a ``Page`` class built on
``StudyPage``, its data logic in ``study_<key>.py`` (no Qt, so it can be tested
alone and reused on other platforms), and its Chinese wording in
``words_<key>.py``. The window lists whichever pages are present, in ``PAGES``
order, under one sidebar heading.

A page talks to the window only through ``Host`` below, so pages never reach into
the window's internals and the window can change without breaking them.
"""
from __future__ import annotations

import importlib
import traceback
from typing import Protocol

from PySide6.QtWidgets import QWidget

PAGES = ("checklist", "versions", "timeline", "report")


class Host(Protocol):
    """What the window offers a study page."""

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


class StudyPage(QWidget):
    """Base for a study kit page. Subclasses set the class attributes and build themselves in __init__."""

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


def available_pages():
    """(key, Page class) for each page that is present, in order."""
    found = []
    for key in PAGES:
        try:
            module = importlib.import_module(f"page_{key}")
        except ModuleNotFoundError as error:
            if error.name == f"page_{key}":
                continue
            raise
        except Exception:  # A broken page must not take the archive down with it. Its own tests catch it.
            traceback.print_exc()
            continue
        found.append((key, module.Page))
    return found
