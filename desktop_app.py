"""Native Qt archive UI. All assets, indexing and rendering stay on this PC."""
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent
# An embeddable Python (runtime\python.exe) leaves the script's folder off sys.path.
sys.path[:0] = [str(BASE / ".vendor"), str(BASE)]
from offline import enforce_offline
enforce_offline()

import argparse
from collections import OrderedDict
import datetime as dt
import json
import os
import sqlite3
import stat
import subprocess
import threading
import time
import weakref

from PySide6.QtCore import Qt, QEasingCurve, QEvent, QLibraryInfo, QPropertyAnimation, QSize, QPoint, QPointF, QRect, QRectF, QObject, QStandardPaths, QTranslator, Signal, QTimer, QAbstractListModel, QMimeData, QModelIndex, QUrl, QVariantAnimation
from PySide6.QtGui import QColor, QCursor, QDrag, QFont, QFontDatabase, QGuiApplication, QIcon, QKeyEvent, QPainter, QPainterPath, QPen, QPixmap, QKeySequence, QShortcut, QTextCursor, QTextCharFormat
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QLineEdit,
    QVBoxLayout, QHBoxLayout, QStackedWidget, QSplitter, QListView,
    QAbstractItemView, QStyledItemDelegate, QStyle, QComboBox, QDialog, QDialogButtonBox,
    QTextEdit, QFileDialog, QMessageBox, QCheckBox, QRadioButton, QButtonGroup,
    QHeaderView, QInputDialog, QKeySequenceEdit, QListWidget, QListWidgetItem, QMenu, QProgressDialog, QScrollArea, QSizePolicy, QSystemTrayIcon, QTableWidget,
    QTableWidgetItem,
)

from background import (
    AUTOSTART_AVAILABLE, DEFAULT_HOTKEY, FolderWatcher, GlobalHotkey, SingleInstance, autostart_command, autostart_enabled,
    foreground_window, give_keyboard_to, key_label, native_keys, open_with_default, set_autostart, show_in_folder, user_is_busy,
)
from agent_window import AgentRequests, add_assistants
from core import (
    ArchiveCore, MAX_PREVIEW_ROWS, TABLE_EXTS, _assert_local_path, _cloud_placeholder, archive_folder_in, data_location, forget_location, has_archive, is_noise,
    read_table, remember_location,
)
from demo import demo_data_dir, prepare_demo
from study_demo import prepare_study_demo, study_demo_dir
from i18n import LANGUAGES, app_name, condition_label, language, set_language, t
import ocr
from assistant import FRAME_MS, NAP_AFTER, PASTIMES, SIZES, Assistant, clear_images, clear_spot, install_image, install_image_set
import character
from link_board import LinkBoard
import fun
import importlib
import traceback
import roo_props
import module_pin
from study_kit import MODULES, ROO_PROPS, available_pages, clean_enabled
from chat_inbox import chat_folders
from pages import page_count, render_page
from search_ux import KIND_EXTS, example_word, explain_matches, file_group, highlight_spans, parse_query, related_queries, resolve_filters, topic_of
import theme
from visual_widgets import COVER_SIZE, ArchiveDeck, CoverLoader, as_plain, kind_text, preview_pixmap

PAGE_SIZE = 120
SCAN_REFRESH_SECONDS = 0.7
PREVIEW_PAGES = 10
MAX_COLLECTED_AT_ONCE = 5000
QT_WORDS = QTranslator()
OCR_PAUSE_SECONDS = 0.05
OCR_BATCH = 20
READ_ON_DROP = 40  # The rest of a large folder is read in the background.
MAX_ROWS_READ_ON_DROP = 2000
SORT_TEXT_CHARS = 20000
MAX_VERSIONS_SHOWN = 4
# Folder change notices replace polling, leaving a slow check for what they cannot
# see, such as a disk plugged in again. A busy folder still only scans once a minute.
SAFETY_SCAN_MS = 30 * 60 * 1000
CHANGE_SETTLE_MS = 3000
# More changes than this at once are quicker to find with a full look.
MAX_CHANGED_PATHS = 500
MIN_SCAN_GAP_SECONDS = 60
MIN_CELL_WIDTH = 188
GRID_TEXT_HEIGHT = 52
# Double-clicking any of these would run code, so the folder opens instead.
LAUNCHING_EXTS = {
    ".exe", ".msi", ".msp", ".mst", ".bat", ".cmd", ".com", ".scr", ".pif", ".cpl", ".msc", ".lnk", ".url",
    ".hta", ".reg", ".inf", ".scf", ".application", ".appx", ".msix", ".jar", ".ps1", ".psm1", ".py", ".pyw",
    ".js", ".jse", ".vbs", ".vbe", ".wsf", ".wsh", ".ws",
    ".app", ".command", ".pkg", ".dmg", ".sh",
}
PICKER_ROWS = 40
MAP_OFFERS = 5
ARRIVAL_QUIET_SECONDS = 45  # A download of hundreds of files is one piece of news, not hundreds.
AWAY_SECONDS = 3600
MAX_LINKS_SHOWN = 3
MATCH_LABELS = {"name": "Filename", "tags": "Tags", "body": "Text", "location": "Location", "info": "File details"}
ROO_EVERY_MS = 30 * 60 * 1000  # Roo asks the modules again this often, for countdowns.
ROO_CLICK_GAP = 20  # Seconds between lines a click can bring.
ROO_SAID_KEPT = 200  # Lines she has said, remembered so each is said once.
HOME_FILES = 9
HOME_USED = 5
FRESH_TILES = 3  # New arrivals under the deck.
CHAT_FOLDERS = ("wechat files", "xwechat_files", "tencent files", "wxwork files", "com.tencent.xinwechat", "com.tencent.qq")  # As study_report counts them.
FRESH_MIN_PAGE = 520  # Below this the deck keeps the room.
FILE_TYPES = (("Documents", "file"), ("Images", "image"), ("Spreadsheets", "table"), ("Media", "music"), ("Code", "code"), ("Other", "folder"))
_fonts_loaded = False


def load_local_fonts():
    global _fonts_loaded
    if _fonts_loaded:
        return
    fonts_dir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for name in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf", "seguisb.ttf"):
        path = fonts_dir / name
        if path.is_file():
            QFontDatabase.addApplicationFont(str(path))
    fun.load_figures()
    _fonts_loaded = True


def ui_font(size, weight=QFont.Weight.Normal):
    font = QFont()
    font.setFamilies(theme.FONT_FAMILIES)
    font.setPixelSize(size)
    font.setWeight(weight)
    return font


STROKES = {
    "search": '<circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 4.5 4.5"/>',
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1.4"/><rect x="14" y="3" width="7" height="7" rx="1.4"/><rect x="3" y="14" width="7" height="7" rx="1.4"/><rect x="14" y="14" width="7" height="7" rx="1.4"/>',
    "list": '<path d="M8 5h13M8 12h13M8 19h13M3 5h.1M3 12h.1M3 19h.1"/>',
    "deck": '<rect x="7" y="4" width="10" height="16" rx="2"/><path d="M3.5 6 1 7l3 13 3-1M20.5 6 23 7l-3 13-3-1"/>',
    "folder": '<path d="M3 7V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
    "star": '<path d="m12 3 2.8 5.7 6.3.9-4.5 4.4 1.1 6.2-5.7-3-5.7 3 1.1-6.2L3.2 9.6l6.2-.9Z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "file": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6M8 13h8M8 17h6"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8" cy="8" r="1.3"/><path d="m3 17 6-6 4 4 3-3 5 5"/>',
    "code": '<path d="m8 6-6 6 6 6m8-12 6 6-6 6M14 3 10 21"/>',
    "book": '<path d="M3 4c4-1 7 0 9 2 2-2 5-3 9-2v15c-4-1-7 0-9 2-2-2-5-3-9-2ZM12 6v15"/>',
    "home": '<path d="m3 10 9-8 9 8v11h-7v-7h-4v7H3Z"/>',
    "music": '<path d="M10 17V4l11-2v13M10 7l11-2"/><ellipse cx="6" cy="18" rx="4" ry="3"/><ellipse cx="17" cy="16" rx="4" ry="3"/>',
    "table": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M3 15h18M10 4v16"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "link": '<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3.2-3.2a4.5 4.5 0 0 0-6.4-6.4L11.8 5.800"/><path d="M14 10a4.500 4.500 0 0 0-6.400 0l-3.200 3.200a4.500 4.500 0 0 0 6.400 6.400l1.400-1.400"/>',
    "back": '<path d="m14 6-6 6 6 6"/>',
    "close": '<path d="m6 6 12 12M18 6 6 18"/>',
    "refresh": '<path d="M20 8a8 8 0 1 0 0 9M20 3v5h-5"/>',
    "settings": '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="9" cy="18" r="2"/>',
    "external": '<path d="M14 3h7v7m0-7-11 11M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"/>',
    "copy": '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
    "check": '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="m8 9 2 2 4-4M8 16h8"/>',
    "branch": '<circle cx="6" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="9" r="2"/><path d="M6 7v10M18 11c0 4-6 3-11 6"/>',
    "route": '<circle cx="5" cy="18" r="2"/><circle cx="19" cy="6" r="2"/><path d="M7 18h7a3 3 0 0 0 0-6h-4a3 3 0 0 1 0-6h7"/>',
    "chart": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    "trophy": '<path d="M8 4h8v5a4 4 0 0 1-8 0ZM8 6H4a3 3 0 0 0 4 4M16 6h4a3 3 0 0 1-4 4M12 13v4M8 21h8M9 17h6"/>',
    "inbox": '<path d="M3 13h5l2 3h4l2-3h5M5 5h14l2 8v6H3v-6Z"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
    "moon": '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5Z"/>',
    "contrast": '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5v17M12 7.5h6M12 12h8.5M12 16.5h6"/>',
    "sidebar": '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M9.5 4v16M5.5 8h1.5M5.5 11h1.5"/>',
}
SIDEBAR_WIDTH = 216
RAIL_WIDTH = 56
SECTIONS = (("modules", "My modules"), ("collections", "Collections"), ("types", "Types"), ("folders", "Folders"))
QUIET_WHEN_EMPTY = {"favorites"}  # A row that is still worth a click when empty shows no "0".
RAIL_SECTIONS = {"modules", "types"}  # Collections and folders are all one glyph, so the rail leaves them out.


# Widgets whose look was rendered from the palette once (an icon, a pixmap), with how to redo it.
_THEMED = weakref.WeakKeyDictionary()


def themed(widget, apply):
    """Applies a palette-dependent look now, and again whenever the palette changes."""
    apply()
    _THEMED.setdefault(widget, []).append(apply)
    return widget


def rethemed():
    """Redoes every registered look in the current palette."""
    for widget, applies in list(_THEMED.items()):
        for apply in applies:
            try:
                apply()
            except RuntimeError:
                break  # The widget has gone.


def icon(name, color=None, size=20):
    color = color or theme.TEXT_2
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">{STROKES.get(name, STROKES["file"])}</svg>'
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


def app_icon():
    """Solid, so the mark stays readable on a light taskbar."""
    pix = QPixmap(256, 256)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(theme.BG))
    painter.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 6))
    painter.drawRoundedRect(QRectF(3, 3, 250, 250), 56, 56)
    icon("book", theme.ACCENT, 80).paint(painter, QRect(48, 48, 160, 160))
    painter.end()
    return QIcon(pix)


def file_glyph(row):
    ext = str(row.get("ext", "")).lower()
    kind = row.get("kind", "")
    if kind == "Image":
        return "image"
    if kind in {"Audio", "Video"}:
        return "music"
    if kind == "Spreadsheet":
        return "table"
    if kind == "Code file":
        return "code"
    return "folder" if ext in {".zip", ".7z", ".rar", ".tar", ".gz"} else "file"


def show_qt_words(code):
    """Yes, No and the other words Qt draws itself."""
    if code == "zh" and QT_WORDS.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        QApplication.installTranslator(QT_WORDS)
    else:
        QApplication.removeTranslator(QT_WORDS)


def literal(text):
    """Buttons and menus read a lone & as a keyboard shortcut. In a folder's name it is just an &."""
    return str(text).replace("&", "&&")


def popup(menu, position):
    menu.exec(position)
    menu.deleteLater()


def label(text, name="", parent=None):
    result = QLabel(text, parent)
    # Names and text from files land here, and rich text would fetch any image they mention.
    result.setTextFormat(Qt.PlainText)
    if name:
        result.setObjectName(name)
    return result


class ElidingLabel(QLabel):
    """One line that shortens itself with an ellipsis instead of pushing its row wider; the full text is the tooltip."""

    def __init__(self, text="", name="", parent=None):
        super().__init__(parent)
        self.setTextFormat(Qt.PlainText)
        if name:
            self.setObjectName(name)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(24)
        self.full = ""
        self.setText(text)

    def setText(self, text):
        self.full = str(text)
        self._elide()

    def text_full(self):
        return self.full

    def _elide(self):
        shown = self.fontMetrics().elidedText(self.full, Qt.ElideRight, max(24, self.width()))
        super().setText(shown)
        self.setToolTip(self.full if shown != self.full else "")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.StyleChange):
            self._elide()


def arrival_source(row):
    """Where a file came from, in a student's words: the chat app, or the folder it sits in."""
    path = str(row.get("path") or "")
    lowered = path.replace("\\", "/").lower()
    if any(f"/{name}/" in f"/{lowered}/" for name in CHAT_FOLDERS):
        return t("From WeChat/QQ")
    folder = os.path.basename(os.path.dirname(path)) if path else ""
    return t("From {folder}", folder=folder) if folder else t("New")


def button(text, callback=None, glyph=None, name="", checkable=False):
    b = QPushButton(literal(text))
    b.setObjectName(name or "button")
    b.setCursor(Qt.PointingHandCursor)
    b.setCheckable(checkable)
    if glyph:
        themed(b, lambda: b.setIcon(icon(glyph, theme.ON_ACCENT if name == "primary" else theme.TEXT_2, 16)))
        b.setIconSize(QSize(16, 16))
    if callback:
        b.clicked.connect(callback)
    return b


def repolish(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def readable_path(row):
    for key in ("path", "archive_path"):
        value = row.get(key)
        if not value or (key == "path" and row.get("extraction_status") == "cloud_placeholder"):
            continue
        try:
            path = _assert_local_path(value, check_links=True)
            info = path.lstat()
            if stat.S_ISREG(info.st_mode) and not _cloud_placeholder(info):
                return path
        except (OSError, ValueError):
            pass
    return None


def suggested_folders():
    """The usual places people keep things, if they exist here. Nothing is read until chosen."""
    found = {}
    for title, location in (("Documents", QStandardPaths.DocumentsLocation), ("Desktop", QStandardPaths.DesktopLocation),
                            ("Downloads", QStandardPaths.DownloadLocation), ("Pictures", QStandardPaths.PicturesLocation)):
        path = QStandardPaths.writableLocation(location)
        if path and os.path.isdir(path):
            found.setdefault(os.path.normpath(path), title)
    for folder in chat_folders():
        found.setdefault(os.path.normpath(str(folder["path"])), "Files received in WeChat" if folder["app"] == "WeChat" else "Files received in QQ")
    return [(title, path) for path, title in found.items()]


def center_out(rows):
    """The first row in the middle of the deck, with the rest fanning out from it."""
    return rows[1::2][::-1] + rows[::2]


def file_mime(rows):
    """Hands other apps the file itself, as Explorer does. None if it is not on this computer."""
    paths = [path for path in map(readable_path, rows) if path]
    if not paths:
        return None
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    return mime


def folder_name(text):
    """A subject made safe to name a folder with."""
    return "".join("_" if character in '<>:"/\\|?*' or ord(character) < 32 else character for character in text).strip(" .") or "Files"


def load_results(core, args, offset=0, limit=PAGE_SIZE):
    """One page of results, explained, in the interface language."""
    page = core.search_page(**args, offset=offset, limit=limit)
    bodies = core.bodies(row["id"] for row in page["rows"]) if page["tokens"] else {}
    page["rows"] = explain_matches(page["rows"], bodies, args["query"])
    links = core.linked_counts([row["id"] for row in page["rows"]])
    for row in page["rows"]:
        row["links"] = links.get(row["id"], 0)
    for row in page["rows"]:
        # With no text, the summary is a stored message rather than the file's own words.
        if not row.get("text") and row.get("summary"):
            row["snippet"] = t(row["summary"])
    families = core.version_counts(row["version_key"] for row in page["rows"])
    for row in page["rows"]:
        total, newest = families.get(row["version_key"], (1, None))
        row["version_count"] = total
        row["is_newest"] = row["id"] == newest
    return page


def related_search(core, args, keywords):
    """Another wording that has results, for a search that found nothing."""
    return next((other for other in related_queries(keywords) if core.search_page(**{**args, "query": other}, limit=1)["total"]), None)


def size_text(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def date_text(value):
    try:
        return dt.datetime.fromtimestamp(float(value)).strftime("%Y.%m.%d")
    except (TypeError, ValueError, OSError):
        return "—"


def file_count(n):
    return t("{count} file", count=f"{n:,}") if n == 1 else t("{count} files", count=f"{n:,}")


class FileModel(QAbstractListModel):
    """Holds loaded pages only; Qt asks for the next page as the view nears the end."""

    def __init__(self, load_more, dragged=None, parent=None):
        super().__init__(parent)
        self.rows = []
        self.total = 0
        self.load_more = load_more
        self.dragged = dragged

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        row = self.rows[index.row()]
        if role == Qt.DisplayRole:
            return row["name"]
        if role == Qt.UserRole:
            return row
        if role == Qt.AccessibleTextRole:
            return f"{row['name']}, {kind_text(row)}"
        if role == Qt.ToolTipRole:
            return as_plain(f"{row['name']}, {kind_text(row)}")

    def flags(self, index):
        flags = super().flags(index)
        return flags | Qt.ItemIsDragEnabled if index.isValid() else flags

    def mimeTypes(self):
        return ["text/uri-list"]

    def mimeData(self, indexes):
        rows = [index.data(Qt.UserRole) for index in indexes]
        if self.dragged:
            for row in rows:
                self.dragged(row["id"])
        return file_mime(rows)

    def supportedDragActions(self):
        # Never a move: originals stay where they are.
        return Qt.CopyAction

    def replace(self, rows, total):
        self.beginResetModel()
        self.rows = rows
        self.total = total
        self.endResetModel()

    def canFetchMore(self, parent=QModelIndex()):
        return not parent.isValid() and len(self.rows) < self.total

    def fetchMore(self, parent=QModelIndex()):
        if parent.isValid() or len(self.rows) >= self.total:
            return
        rows = self.load_more(len(self.rows))
        if not rows:
            self.total = len(self.rows)
            return
        self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(rows) - 1)
        self.rows.extend(rows)
        self.endInsertRows()


class FileDelegate(QStyledItemDelegate):
    def __init__(self, mode, covers, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.covers = covers
        self.cell = QSize(MIN_CELL_WIDTH, 300)
        self.reveal = fun.Reveal(lambda: parent.viewport().update() if parent is not None and fun._alive(parent) else None, parent=self)

    def sizeHint(self, option, index):
        return self.cell if self.mode == "grid" else QSize(400, 66)

    def paint(self, painter, option, index):
        row = index.data(Qt.UserRole)
        if not row:
            return
        shown = self.reveal.alpha(index.row(), row.get("id"))
        if shown <= 0:
            return
        painter.save()
        if shown < 1:
            painter.setOpacity(shown)
            painter.translate(0, round((1 - fun.ease_out_cubic(shown)) * 10))
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        if self.mode == "grid":
            self.paint_tile(painter, QRectF(option.rect).adjusted(5, 5, -5, -5), row, selected, hover)
        else:
            self.paint_row(painter, QRectF(option.rect), row, selected, hover)
        painter.restore()

    def paint_tile(self, painter, r, row, selected, hover):
        target = QRectF(r.x(), r.y(), r.width(), r.width() * COVER_SIZE.height() / COVER_SIZE.width())
        if hover:
            # A gentle lift: the cover rises a little over a soft shadow.
            painter.setPen(Qt.NoPen)
            for ring in range(3):
                shadow = QColor(theme.SHADOW)
                shadow.setAlphaF(theme.SHADOW_ALPHA * (.3 - ring * .08))
                painter.setBrush(shadow)
                spread = 2 + ring * 2
                painter.drawRoundedRect(target.adjusted(-spread + 2, spread, spread - 2, spread + 2), 9 + spread, 9 + spread)
            target.translate(0, -3)
        cover = self.covers.cover(row, COVER_SIZE.width(), COVER_SIZE.height())
        if cover is None:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.RAISED))
            painter.drawRoundedRect(target, 9, 9)
        else:
            painter.drawPixmap(target, cover, QRectF(0, 0, COVER_SIZE.width(), COVER_SIZE.height()))
        if selected or hover:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(theme.ACCENT if selected else theme.HAIRLINE_STRONG), 1.4))
            painter.drawRoundedRect(target.adjusted(.5, .5, -.5, -.5), 9, 9)
        painter.setFont(ui_font(13))
        painter.setPen(QColor(theme.TEXT_3 if row.get("missing") else theme.TEXT))
        name = painter.fontMetrics().elidedText(row["name"], Qt.ElideMiddle, int(r.width() - 4))
        painter.drawText(QRectF(r.x() + 2, target.bottom() + 6, r.width() - 4, 20), Qt.AlignVCenter, name)
        painter.setFont(ui_font(12))
        painter.setPen(QColor(theme.TEXT_3))
        painter.drawText(QRectF(r.x() + 2, target.bottom() + 25, r.width() - 4, 18), Qt.AlignVCenter,
                         f"{kind_text(row)}   {date_text(row.get('mtime'))}")
        if row.get("favorite"):
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.BG))
            painter.drawEllipse(QRectF(target.right() - 30, target.y() + 8, 22, 22))
            icon("star", theme.ACCENT, 14).paint(painter, QRect(int(target.right() - 26), int(target.y() + 12), 14, 14))

    def paint_row(self, painter, rect, row, selected, hover):
        r = rect.adjusted(2, 2, -6, -2)
        if selected or hover:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.SELECTED if selected else theme.RAISED))
            painter.drawRoundedRect(r, 8, 8)
        else:
            painter.setPen(QPen(QColor(theme.HAIRLINE), 1))
            painter.drawLine(int(r.x() + 12), int(r.bottom() + 1), int(r.right() - 12), int(r.bottom() + 1))
        icon(file_glyph(row), theme.ACCENT if selected else theme.TEXT_3, 20).paint(painter, QRect(int(r.x() + 13), int(r.y() + 19), 20, 20))
        text_x = r.x() + 46
        meta_w = 150 if r.width() > 620 else 0
        text_w = max(120, r.width() - 60 - meta_w)
        painter.setFont(ui_font(14))
        painter.setPen(QColor(theme.TEXT_3 if row.get("missing") else theme.TEXT))
        name_rect = QRectF(text_x, r.y() + 8, text_w, 22)
        terms = row.get("match_terms", [])
        version = version_tag(row)
        reserved = (20 if row.get("favorite") else 0) + (100 if version else 0)
        name = painter.fontMetrics().elidedText(row["name"], Qt.ElideMiddle, int(text_w) - reserved)
        name_end = text_x + painter.fontMetrics().horizontalAdvance(name)
        draw_marked(painter, name_rect, name, terms, QColor(theme.TEXT_3 if row.get("missing") else theme.TEXT))
        painter.setFont(ui_font(12))
        if version:
            painter.setPen(QColor(theme.ACCENT if row.get("is_newest") else theme.TEXT_3))
            painter.drawText(QRectF(name_end + 8, r.y() + 8, 92, 22), Qt.AlignVCenter, version)
            name_end += 8 + painter.fontMetrics().horizontalAdvance(version)
        snippet = t("Not at its original location") if row.get("missing") else (row.get("snippet") or t(row.get("summary") or "") or kind_text(row))
        snippet = " ".join(snippet.split())
        color = QColor(theme.WARNING if row.get("missing") else theme.TEXT_3)
        draw_marked(painter, QRectF(text_x, r.y() + 32, text_w, 19), painter.fontMetrics().elidedText(snippet, Qt.ElideRight, int(text_w)), terms, color)
        painter.setPen(QColor(theme.TEXT_3))
        if meta_w:
            source = t(MATCH_LABELS[row["match_source"]]) if row.get("match_terms") and row.get("match_source") in MATCH_LABELS else kind_text(row)
            painter.drawText(QRectF(r.right() - 150, r.y() + 8, 138, 22), Qt.AlignRight | Qt.AlignVCenter, source)
            painter.drawText(QRectF(r.right() - 150, r.y() + 32, 138, 19), Qt.AlignRight | Qt.AlignVCenter, date_text(row.get("mtime")))
        if row.get("favorite"):
            icon("star", theme.ACCENT, 14).paint(painter, QRect(int(name_end + 6), int(r.y() + 12), 13, 13))
            name_end += 22
        if row.get("links"):
            icon("link", theme.ACCENT, 14).paint(painter, QRect(int(name_end + 8), int(r.y() + 12), 13, 13))
            painter.setPen(QColor(theme.TEXT_3))
            painter.drawText(QRectF(name_end + 24, r.y() + 8, 30, 22), Qt.AlignVCenter, str(row["links"]))


def version_tag(row):
    if row.get("version_count", 1) < 2:
        return ""
    return t("Latest of {count}", count=row["version_count"]) if row.get("is_newest") else t("Older version")


def table_widget(rows, terms=()):
    """A read-only table of a sheet's first rows, with the first row as its header."""
    widget = QTableWidget()
    widget.setEditTriggers(QAbstractItemView.NoEditTriggers)
    widget.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    widget.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    widget.verticalHeader().hide()
    widget.horizontalHeader().setMaximumSectionSize(240)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    fill_table(widget, rows, terms)
    return widget


def fill_table(widget, rows, terms=()):
    widget.clear()
    columns = max(len(row) for row in rows)
    widget.setColumnCount(columns)
    widget.setRowCount(len(rows) - 1)
    widget.setHorizontalHeaderLabels(rows[0] + [""] * (columns - len(rows[0])))
    first = None
    wanted = [term.casefold() for term in terms]
    for y, row in enumerate(rows[1:]):
        for x, value in enumerate(row):
            item = QTableWidgetItem(value)
            widget.setItem(y, x, item)
            if value and any(term in value.casefold() for term in wanted):
                item.setBackground(QColor(theme.MARK_BG))
                item.setForeground(QColor(theme.ACCENT))
                first = first or item
    widget.resizeColumnsToContents()
    if first:
        widget.scrollToItem(first)


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear_layout(item.layout())  # Rows inside a nested row go too, not just its frame.


def draw_marked(painter, rect, text, terms, color):
    metrics = painter.fontMetrics()
    x = rect.x()
    for part, hit in highlight_spans(text, terms):
        painter.setPen(QColor(theme.ACCENT) if hit else color)
        painter.drawText(QRectF(x, rect.y(), rect.right() - x, rect.height()), Qt.AlignVCenter, part)
        x += metrics.horizontalAdvance(part)


class GridView(QListView):
    """Fills the width with whole columns instead of leaving a gap on the right."""

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_cells()

    def fit_cells(self):
        delegate = self.itemDelegate()
        # Always leave room for the scroll bar: it can appear after this runs,
        # and a resize of the viewport alone does not call resizeEvent here.
        scroll_bar = self.style().pixelMetric(QStyle.PM_ScrollBarExtent, None, self.verticalScrollBar())
        width = self.width() - 2 * self.frameWidth() - scroll_bar - 1
        columns = max(2, width // MIN_CELL_WIDTH)
        cell_width = width // columns
        cover_height = round((cell_width - 10) * COVER_SIZE.height() / COVER_SIZE.width())
        cell = QSize(cell_width, cover_height + GRID_TEXT_HEIGHT + 10)
        if cell != delegate.cell:
            delegate.cell = cell
            self.setGridSize(cell)


class QuickSearch(QFrame):
    """Find a file from anywhere, act on it, and go straight back to what you were doing."""

    ROWS = 6
    ROW_HEIGHT = 66

    def __init__(self, archive):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.archive = archive
        self.args = {}
        self.previous_window = None
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedWidth(680)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.setSpacing(6)
        box = QFrame()
        box.setObjectName("searchBox")
        row = QHBoxLayout(box)
        row.setContentsMargins(12, 4, 12, 4)
        magnify = QLabel()
        themed(magnify, lambda magnify=magnify: magnify.setPixmap(icon("search", theme.TEXT_3, 18).pixmap(18, 18)))
        row.addWidget(magnify)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.installEventFilter(self)
        row.addWidget(self.search, 1)
        layout.addWidget(box)
        self.model = FileModel(lambda offset: load_results(self.archive.core, self.args, offset)["rows"], archive.mark_used, self)
        self.list = QListView()
        self.list.setModel(self.model)
        self.list.setItemDelegate(FileDelegate("list", archive.covers, self.list))
        self.list.setUniformItemSizes(True)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setDragEnabled(True)
        self.list.setDragDropMode(QAbstractItemView.DragOnly)
        self.list.setDefaultDropAction(Qt.CopyAction)
        # Typing always stays in the search box.
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.activated.connect(lambda index: self.open())
        layout.addWidget(self.list)
        self.pending = label("", "caption")  # Files that cannot be found yet because they are still being read.
        self.pending.setContentsMargins(4, 0, 4, 0)
        self.pending.setWordWrap(True)
        self.pending.hide()
        layout.addWidget(self.pending)
        self.hint = label("", "caption")
        self.hint.setContentsMargins(4, 0, 4, 0)
        layout.addWidget(self.hint)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda: self.timer.start())

    def toggle(self):
        if self.isVisible():
            self.dismiss()
            return
        dialog = QApplication.activeModalWidget()
        if dialog:  # It blocks every other window, so a search bar here could not be typed in.
            dialog.raise_()
            dialog.activateWindow()
            return
        self.previous_window = foreground_window()
        self.search.setPlaceholderText(t("Search your files"))
        self.search.clear()
        self.refresh()
        area = (QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()).availableGeometry()
        self.move(area.center().x() - self.width() // 2, area.top() + area.height() // 4)
        self.show()
        self.raise_()
        self.activateWindow()
        self.search.setFocus()

    def refresh(self):
        self.timer.stop()
        query = self.search.text().strip()
        parsed = parse_query(query)
        self.args = {"query": parsed["text"], "sort": "recent", "relevance": True, **resolve_filters(parsed)}
        core = self.archive.core
        page = load_results(core, self.args)
        replaced = related_search(core, self.args, parsed["text"]) if parsed["text"] and not page["total"] else None
        if replaced:
            self.args["query"] = replaced
            page = load_results(core, self.args)
        rows = page["rows"]
        self.model.replace(rows, page["total"])
        if rows:
            self.list.setCurrentIndex(self.model.index(0))
        self.list.setFixedHeight(min(len(rows), self.ROWS) * self.ROW_HEIGHT)
        self.list.setVisible(bool(rows))
        if replaced:
            self.hint.setText(t('No results for "{query}". Showing "{other}" instead.', query=parsed["text"], other=replaced))
        elif rows:
            self.hint.setText(native_keys(t("Enter to open  ·  Ctrl C to copy  ·  Ctrl Enter to show in folder  ·  Esc to close")))
        elif query and self.archive.pending_reads()["any"]:
            self.hint.setText(t("Not read yet") + "  ·  " + t("Enter to look in the main window"))
        elif query:
            self.hint.setText(t('Nothing found for "{query}"', query=query) + "  ·  " + t("Enter to look in the main window"))
        else:
            self.hint.setText(t("Enter to add a folder in the main window"))
        note = self.archive.pending_text()
        self.pending.setText(note)
        self.pending.setVisible(bool(note))
        self.adjustSize()

    def dismiss(self):
        """Back to the window that was in use, so a paste lands there straight away."""
        give_keyboard_to(self.previous_window)
        self.hide()

    def paintEvent(self, event):
        # Painted here: a stylesheet background does not fill a translucent window.
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(theme.BG))
        painter.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 14, 14)

    def step(self, by):
        row = self.list.currentIndex().row() + by
        if 0 <= row < self.model.rowCount():
            self.list.setCurrentIndex(self.model.index(row))

    def current_id(self):
        row = self.list.currentIndex().data(Qt.UserRole)
        return row["id"] if row else None

    def open(self):
        file_id = self.current_id()
        self.hide()
        if file_id:
            self.archive.open_file(file_id)
        else:
            self.archive.show_main(self.search.text().strip())

    def copy(self):
        file_id = self.current_id()
        if file_id is None:
            return  # Nothing is showing, so the clipboard stays as it was.
        if self.archive.copy_file(file_id):
            self.dismiss()
            self.archive.confirm_copied(file_id)
        else:
            self.hint.setText(t("File unavailable"))

    def copy_words(self):
        if self.current_id() is not None and self.archive.copy_text(self.current_id()):
            self.dismiss()

    def reveal(self):
        file_id = self.current_id()
        if file_id:
            self.hide()
            self.archive.reveal_file(file_id)

    def eventFilter(self, watched, event):
        if watched is self.search and event.type() == QEvent.KeyPress:
            key = event.key()
            if self.timer.isActive() and (key in (Qt.Key_Down, Qt.Key_Up, Qt.Key_Return, Qt.Key_Enter) or event.matches(QKeySequence.Copy) or key == Qt.Key_C and event.modifiers() & Qt.ControlModifier):
                self.refresh()  # Act on what is in the box, not on what was there a moment ago.
            if key == Qt.Key_Escape:
                self.dismiss()
            elif key in (Qt.Key_Down, Qt.Key_Up):
                self.step(1 if key == Qt.Key_Down else -1)
            elif key in (Qt.Key_Return, Qt.Key_Enter):
                self.reveal() if event.modifiers() & Qt.ControlModifier else self.open()
            elif key == Qt.Key_C and event.modifiers() & Qt.ControlModifier and event.modifiers() & Qt.ShiftModifier:
                self.copy_words()
            elif event.matches(QKeySequence.Copy) and not self.search.hasSelectedText():
                self.copy()
            else:
                return super().eventFilter(watched, event)
            return True
        return super().eventFilter(watched, event)

    def changeEvent(self, event):
        super().changeEvent(event)
        # A drag leaves the window without being finished with it.
        if event.type() == QEvent.ActivationChange and not self.isActiveWindow() and self.list.state() != QAbstractItemView.DraggingState:
            self.hide()


class LinkPicker(QDialog):
    """Pick files to tie together. Search and tick as many as you like, across searches."""

    def __init__(self, archive, base=None, chosen=()):
        super().__init__(archive)
        self.core = archive.core
        self.base = base
        self.chosen = {row["id"]: row["name"] for row in chosen}
        base_row = self.core.get_file(base) if base else None
        self.setWindowTitle(t("Link files"))
        self.setMinimumSize(520, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 16)
        layout.setSpacing(10)
        layout.addWidget(label(t("Link {name} with", name=base_row["name"]) if base_row else t("Choose files to link"), "title"))
        self.box = QLineEdit()
        self.box.setPlaceholderText(t("Search for a file"))
        self.box.textChanged.connect(self.fill)
        self.box.returnPressed.connect(self.tick_first)
        layout.addWidget(self.box)
        self.heading = label("", "caption")
        layout.addWidget(self.heading)
        self.results = QListWidget()
        self.results.itemChanged.connect(self.ticked)
        self.results.itemClicked.connect(self.clicked)
        layout.addWidget(self.results, 1)
        end = QHBoxLayout()
        self.summary = label("", "caption")
        end.addWidget(self.summary, 1)
        end.addWidget(button(t("Cancel"), self.reject, None, "quiet"))
        self.confirm = button(t("Link"), self.accept, "link", "primary")
        end.addWidget(self.confirm)
        layout.addLayout(end)
        self.fill()
        self.box.setFocus()

    def fill(self):
        text = self.box.text().strip()
        rows = []
        if text:
            self.heading.setText(t("Results"))
            rows = [dict(row, why="") for row in self.core.search(text, limit=PICKER_ROWS)]
        else:
            offers = self.core.suggest_links(self.base, PICKER_ROWS) if self.base else []
            self.heading.setText(t("Suggested") if offers else t("Recent files"))
            rows = offers or [dict(row, why="") for row in self.core.search("", limit=PICKER_ROWS)]
        linked = {row["id"] for row in self.core.bundle(self.base)} if self.base else set()
        self.results.blockSignals(True)
        self.results.clear()
        for row in rows:
            if row["id"] == self.base or row["id"] in linked:
                continue
            item = QListWidgetItem(f"{row['name']}   ·   {t(row['why'])}" if row.get("why") else row["name"])
            item.setData(Qt.UserRole, (row["id"], row["name"]))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if row["id"] in self.chosen else Qt.Unchecked)
            self.results.addItem(item)
        self.results.blockSignals(False)
        self.update_summary()

    def clicked(self, item):
        """A click anywhere on the row counts, since the box itself is small."""
        item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)

    def ticked(self, item):
        file_id, name = item.data(Qt.UserRole)
        if item.checkState() == Qt.Checked:
            self.chosen[file_id] = name
        else:
            self.chosen.pop(file_id, None)
        self.update_summary()

    def tick_first(self):
        if self.results.count():
            self.clicked(self.results.item(0))
            self.box.selectAll()

    def update_summary(self):
        count = len(self.chosen) + (1 if self.base else 0)
        self.summary.setText(t("{files} selected", files=file_count(len(self.chosen))))
        self.confirm.setEnabled(count >= 2)

    def ids(self):
        return ([self.base] if self.base else []) + list(self.chosen)


class Island(QFrame):
    """A small bar at the top of the screen for news worth a glance. It never takes the keyboard."""

    WIDTH = 480
    HEIGHT = 56

    def __init__(self, archive):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.archive = archive
        self.file_id = None
        self.growing = None
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        row = QHBoxLayout(self)
        row.setContentsMargins(20, 6, 12, 6)
        row.setSpacing(10)
        self.glyph = QLabel()
        row.addWidget(self.glyph)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.title = label("", "detailTitle")
        self.detail = label("", "caption")
        words.addWidget(self.title)
        words.addWidget(self.detail)
        row.addLayout(words, 1)
        self.copy_button = button(t("Copy file"), self.copy, None, "quiet")
        self.open_button = button(t("Open"), self.open, None, "quiet")
        for action in (self.copy_button, self.open_button):
            action.setFocusPolicy(Qt.NoFocus)
            row.addWidget(action)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def present(self, title, detail, file_id=None, seconds=6):
        self.file_id = file_id
        self.title.setText(self.title.fontMetrics().elidedText(title, Qt.ElideMiddle, 250))
        self.detail.setText(detail)
        self.glyph.setPixmap(icon("book", theme.ACCENT, 20).pixmap(20, 20))
        self.copy_button.setText(t("Copy file"))
        self.open_button.setText(t("Open"))
        self.copy_button.setVisible(file_id is not None)
        self.open_button.setVisible(file_id is not None)
        area = (QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()).availableGeometry()
        width = max(self.WIDTH, self.minimumSizeHint().width())
        end = QRect(area.center().x() - width // 2, area.top() + 10, width, self.HEIGHT)
        if self.archive.reduced_motion:
            self.setGeometry(end)
            self.show()
        else:
            # Grows out of a small pill, so it reads as one thing arriving.
            self.setGeometry(QRect(area.center().x() - 90, end.y(), 180, self.HEIGHT))
            self.show()
            self.growing = QPropertyAnimation(self, b"geometry", self)
            self.growing.setDuration(theme.MOTION_BASE)
            self.growing.setEndValue(end)
            self.growing.setEasingCurve(QEasingCurve.OutCubic)
            self.growing.start()
        self.timer.start(seconds * 1000)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(theme.BG))
        painter.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), self.HEIGHT / 2, self.HEIGHT / 2)

    def enterEvent(self, event):
        self.timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.timer.start(2000)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        file_id = self.file_id
        self.hide()
        if file_id:
            self.archive.show_main()
            self.archive.select_file(file_id)

    def copy(self):
        self.hide()
        self.archive.copy_file(self.file_id)

    def open(self):
        self.hide()
        self.archive.open_file(self.file_id)


class NavButton(QPushButton):
    def __init__(self, title, glyph, callback):
        super().__init__(literal(title))
        self.title = title
        self.place = None
        self.rail = False
        self.setObjectName("nav")
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        self.setProperty("squash", .97)  # A row gives a little under the finger; a button gives more.
        themed(self, lambda: self.setIcon(icon(glyph, theme.TEXT_2, 16)))
        self.setIconSize(QSize(16, 16))
        self.clicked.connect(callback)
        self.count = label("", "navCount", self)
        self.count.setAttribute(Qt.WA_TransparentForMouseEvents)
        themed(self.count, self.badge_look)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.addStretch()
        layout.addWidget(self.count, 0, Qt.AlignVCenter)  # A pill stays pill-sized, not row-tall.

    def set_count(self, value):
        self.count.setText("" if value is None else f"{value:,}")
        empty = value == 0
        if self.property("empty") != empty:
            self.setProperty("empty", empty)
            repolish(self)

    def set_badge(self, text):
        """Words in an orange pill instead of a count: the days left for a module with a deadline."""
        self.count.setText(text or "")
        signal = bool(text)
        if self.count.property("signal") != signal:
            self.count.setProperty("signal", signal)
            self.badge_look()

    def badge_look(self):
        """The pill carries its own sheet: a property rule alone is lost when the row it sits in is polished again."""
        signal = bool(self.count.property("signal"))
        self.count.setStyleSheet(f"QLabel {{ font-size:12px; font-weight:bold; color:{theme.SIGNAL}; background:{theme.SIGNAL_SOFT};"
                                 f" border-radius:9px; padding:1px 8px; }}" if signal else "")
        self.count.updateGeometry()

    def set_rail(self, rail):
        """In the icon rail a row is its glyph, and its name moves into a tooltip."""
        if rail == self.rail:
            return
        self.rail = rail
        self.setText("" if rail else literal(self.title))
        self.setToolTip(as_plain(self.title) if rail else "")
        self.count.setVisible(not rail)


class SectionHeader(QPushButton):
    """A quiet sidebar heading that folds its rows away. Folded, it says how many rows it holds."""

    HEIGHT = 28

    def __init__(self, title):
        super().__init__()
        self.title = title
        self.count = 0
        self.collapsed = False
        self.turn = 1.0  # 1 points the chevron down (open), 0 to the right (folded).
        self.setObjectName("sectionHeader")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setProperty("squash", 1.0)
        self.setFixedHeight(self.HEIGHT)
        self.setMinimumWidth(0)
        self.setAccessibleName(title)

    def sizeHint(self):
        return QSize(120, self.HEIGHT)

    def minimumSizeHint(self):
        return QSize(0, self.HEIGHT)

    def caption(self):
        return f"{self.title} \u00b7 {self.count:,}" if self.collapsed and self.count else self.title

    def set_count(self, count):
        if count != self.count:
            self.count = count
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hover = self.underMouse()
        if self.hasFocus():
            p.setPen(QPen(QColor(theme.FOCUS_RING), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), theme.RADIUS_SMALL, theme.RADIUS_SMALL)
        p.setFont(ui_font(12))
        p.setPen(QColor(theme.TEXT_2 if hover else theme.TEXT_3))
        text_rect = QRectF(9, 0, self.width() - 36, self.height())
        p.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, p.fontMetrics().elidedText(self.caption(), Qt.ElideRight, int(text_rect.width())))
        # The chevron sits at the right and turns as the rows fold.
        p.translate(self.width() - 17, self.height() / 2)
        p.rotate(90 * self.turn)
        chevron = QPainterPath()
        chevron.moveTo(-2, -4)
        chevron.lineTo(2, 0)
        chevron.lineTo(-2, 4)
        p.setPen(QPen(QColor(theme.TEXT_2 if hover else theme.TEXT_3), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(chevron)


class _Fold(QWidget):
    """Holds a section's rows at their full height and clips them while it shrinks, so rows never squash."""

    def __init__(self):
        super().__init__()
        self.inner = QWidget(self)
        self.inner.installEventFilter(self)

    def sizeHint(self):
        return self.inner.sizeHint()

    def minimumSizeHint(self):
        # Full height, so the sidebar scrolls instead of squeezing rows; the fold animation caps it with a maximum height.
        return QSize(0, self.inner.sizeHint().height())

    def fit(self):
        self.inner.setGeometry(0, 0, self.width(), max(self.inner.sizeHint().height(), self.inner.minimumSizeHint().height()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def eventFilter(self, watched, event):
        if watched is self.inner and event.type() == QEvent.LayoutRequest:
            self.updateGeometry()
            self.fit()
        return False


class SidebarSection(QWidget):
    """A heading and its rows. The rows fold away with a height animation; in the rail the heading becomes a hairline."""

    toggled = Signal(str, bool)
    moved = Signal()

    def __init__(self, key, title, parent=None):
        super().__init__(parent)
        self.key = key
        self.collapsed = False
        self.rail = False
        self.present = True
        self.animation = QVariantAnimation(self)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self._step)
        self.animation.finished.connect(self._settle)
        self._from = (0, 1.0)
        self._to = (0, 1.0)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.header = SectionHeader(title)
        self.header.clicked.connect(lambda checked=False: self.set_collapsed(not self.collapsed, animate=True, by_user=True))
        column.addWidget(self.header)
        self.divider = QFrame()
        self.divider.setObjectName("railDivider")
        self.divider.setFixedHeight(1)
        self.divider_gap = QWidget()
        self.divider_gap.setFixedHeight(8)
        self.divider.hide()
        self.divider_gap.hide()
        column.addWidget(self.divider)
        column.addWidget(self.divider_gap)
        self.body = _Fold()
        self.rows = QVBoxLayout(self.body.inner)
        self.rows.setContentsMargins(0, 2, 0, 0)
        self.rows.setSpacing(2)
        column.addWidget(self.body)

    def is_open(self):
        return self.rail or not self.collapsed

    def set_collapsed(self, collapsed, animate=False, by_user=False):
        self.collapsed = bool(collapsed)
        self.header.collapsed = self.collapsed
        self.apply(animate)
        if by_user:
            self.toggled.emit(self.key, self.collapsed)

    def set_rail(self, rail):
        self.rail = rail
        self.header.setVisible(not rail)
        self.divider.setVisible(rail)
        self.divider_gap.setVisible(rail)
        self.apply(False)

    def apply(self, animate):
        opened = self.is_open()
        height = self.body.sizeHint().height()
        start = (self.body.height() if not self.body.isHidden() else 0, self.header.turn)
        end = (height if opened else 0, 1.0 if opened else 0.0)
        self.animation.stop()
        if opened:
            if self.body.isHidden():
                self.body.setMaximumHeight(0)
            self.body.show()
        if not animate or fun.reduced() or not self.isVisible() or start == end:
            self._from = self._to = end
            self._settle()
            return
        self._from, self._to = start, end
        self.animation.setDuration(theme.MOTION_BASE)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.start()

    def _step(self, x):
        x = float(x)
        (h0, t0), (h1, t1) = self._from, self._to
        self.body.setMaximumHeight(max(0, round(h0 + (h1 - h0) * x)))
        self.header.turn = t0 + (t1 - t0) * x
        self.header.update()
        self.moved.emit()

    def _settle(self):
        opened = self.is_open()
        self.header.collapsed = self.collapsed
        self.header.turn = 1.0 if opened else 0.0
        self.header.update()
        self.body.setMaximumHeight(16777215 if opened else 0)
        self.body.setVisible(opened)
        self.moved.emit()


class NavIndicator(QWidget):
    """The soft pill behind the selected row. It slides from the old row to the new one rather than jumping."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.target = None
        self.watched = []
        self.start_rect = QRectF()
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(theme.MOTION_BASE)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self._slide)
        self.animation.finished.connect(self.follow)
        self.hide()

    def rect_for(self, button):
        """Where the button is inside the sidebar, cut to whatever clips it (a folding section)."""
        host = self.parentWidget()
        if button is None or not fun._alive(button) or not button.isVisibleTo(host):
            return None
        rect = QRect(button.mapTo(host, QPoint(0, 0)), button.size())
        ancestor = button.parentWidget()
        while ancestor is not None and ancestor is not host:
            rect = rect.intersected(QRect(ancestor.mapTo(host, QPoint(0, 0)), ancestor.size()))
            ancestor = ancestor.parentWidget()
        return rect if rect.height() > 4 and rect.width() > 4 else None

    def point_at(self, button, animate=True):
        previous = self.target
        self._watch(button)
        end = self.rect_for(button)
        if end is None:
            self.animation.stop()
            self.hide()
            return
        if animate and previous is not None and previous is not button and self.isVisible() and not fun.reduced():
            self.start_rect = QRectF(self.geometry())
            self.animation.stop()
            self.animation.setStartValue(0.0)
            self.animation.setEndValue(1.0)
            self.animation.start()
            return
        self.animation.stop()
        self.setGeometry(end)
        self.show()
        self.lower()

    def _slide(self, x):
        end = self.rect_for(self.target)
        if end is None:
            self.animation.stop()
            self.hide()
            return
        x = float(x)
        s, e = self.start_rect, QRectF(end)
        self.setGeometry(QRectF(s.x() + (e.x() - s.x()) * x, s.y() + (e.y() - s.y()) * x,
                                s.width() + (e.width() - s.width()) * x, s.height() + (e.height() - s.height()) * x).toRect())

    def follow(self):
        """Keeps the pill on its row while rows move: a section folding, the rail opening, a list refilling."""
        if self.animation.state() == QVariantAnimation.Running:
            return
        end = self.rect_for(self.target)
        if end is None:
            self.hide()
            return
        if self.geometry() != end:
            self.setGeometry(end)
        if self.isHidden():
            self.show()
            self.lower()

    def final_rect(self):
        return self.rect_for(self.target)

    def _watch(self, button):
        for widget in self.watched:
            if fun._alive(widget):
                widget.removeEventFilter(self)
        self.watched = []
        self.target = button
        host = self.parentWidget()
        widget = button
        while widget is not None and fun._alive(widget) and widget is not host:
            widget.installEventFilter(self)
            self.watched.append(widget)
            widget = widget.parentWidget()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.Hide):
            self.follow()
        return False

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        # The selected row is a small card on the sunken sidebar (in dark, a raised one), with no bar.
        p.setBrush(QColor(theme.CARD if theme.is_light() else theme.RAISED))
        p.drawRoundedRect(QRectF(self.rect()), theme.RADIUS_SMALL, theme.RADIUS_SMALL)
        if theme.is_light():
            p.setPen(QPen(QColor(theme.HAIRLINE), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), theme.RADIUS_SMALL, theme.RADIUS_SMALL)


class FadeStack(QStackedWidget):
    """The main pages. A change of page dissolves the old one away over the new, which is usable at once."""

    def setCurrentWidget(self, widget):
        self._change(widget, lambda: QStackedWidget.setCurrentWidget(self, widget))

    def setCurrentIndex(self, index):
        self._change(self.widget(index), lambda: QStackedWidget.setCurrentIndex(self, index))

    def _change(self, widget, switch):
        old = self.currentWidget()
        if fun.reduced() or old is None or widget is None or old is widget or not self.isVisible() or self.width() < 2:
            switch()
            return
        shot = old.grab()
        switch()
        fun.crossfade(self, shot, theme.MOTION_BASE)


class GhostDeck(QWidget):
    """Dashed outlines of the deck: the shape of what will be here."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(226)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(theme.HAIRLINE_STRONG), 1, Qt.CustomDashLine)
        pen.setDashPattern([3, 4])
        painter.setPen(pen)
        painter.setBrush(QColor(theme.BG))
        center = self.width() / 2
        for offset in (-2, 2, -1, 1, 0):
            painter.save()
            painter.translate(center + offset * 62, self.height() - 118 + offset * offset * 5)
            painter.rotate(offset * 7)
            scale = 1 - abs(offset) * .07
            painter.drawRoundedRect(QRectF(-55 * scale, -75 * scale, 110 * scale, 150 * scale), 8, 8)
            painter.restore()


class WorkerSignals(QObject):
    progress = Signal(object)
    finished = Signal(object)
    failed = Signal(str)
    changed = Signal(str, object)
    reading = Signal(int)
    sorted = Signal(object)
    copying = Signal(float)
    copied = Signal(object)
    managed = Signal(object)


_QSS = """
* { font-family:@fonts; font-size:14px; color:@text; }
QMainWindow,QDialog { background:@bg; }
QWidget#root,QWidget#main,QWidget#content,QScrollArea,QWidget#holder { background:@bg; }
QFrame#sidebar { background:@sunken; border-right:1px solid @hairline; }
QFrame#sidebar QWidget#content { background:transparent; }
QFrame#details { background:@bg; border-left:1px solid @hairline; }
QFrame#railDivider { background:@hairline; border:none; }
QLabel { background:transparent; }
QLabel#brand { font-size:16px; font-weight:bold; }
QLabel#brandSub,QLabel#caption { font-size:12px; color:@text3; }
QLabel#section { font-size:12px; color:@text3; }
QLabel#navCount { font-size:12px; color:@text3; }
QLabel#title { font-size:20px; font-weight:bold; }
QLabel#hint { font-size:13px; color:@text2; }
QLabel#keycap { font-size:12px; color:@text2; background:@raised; border:none; border-radius:6px; padding:2px 6px; }
QLabel#detailTitle { font-size:16px; font-weight:bold; }
QLabel#selectTitle,QLabel#sectionTitle { font-size:16px; font-weight:bold; color:@text; }
QFrame#selectBar { background:@card; border:1px solid @hairline; border-radius:14px; }
QFrame#homeHint { background:@card; border:1px solid @hairline; border-radius:14px; min-height:34px; }
QLabel#hintPill { background:@signalSoft; color:@signal; font-size:12px; font-weight:bold; border-radius:12px; padding:3px 10px; }
QLabel#hintLine { font-size:14px; color:@text; }
QLabel#freshName { font-size:14px; color:@text; }
QPushButton#freshTile { background:@card; border:1px solid @hairline; border-radius:14px; text-align:left; padding:0; }
QPushButton#freshTile:hover { background:@cardHover; }
QPushButton#freshTile:focus { border-color:@focus; }
QPushButton#freshAdd { background:transparent; border:1px dashed @hairlineStrong; border-radius:14px; color:@text2; font-size:13px; font-weight:normal; padding:0 12px; }
QPushButton#freshAdd:hover { color:@text; background:@raised; }
QLabel#chip { color:@accent; background:@selected; border:none; border-radius:10px; padding:3px 10px; font-size:12px; }
QLabel#match { color:@accent; font-size:12px; }
QLabel#warning { color:@warning; font-size:12px; }
QPushButton { background:@card; border:1px solid @hairline; border-radius:8px; padding:@padV 14px; color:@text; }
QPushButton:hover { background:@cardHover; border-color:@hairlineStrong; }
QPushButton:pressed { background:@pressed; }
QPushButton:focus { border-color:@focus; }
QPushButton:disabled { color:@text3; background:@raised; border-color:transparent; }
QPushButton#primary { background:@accent; color:@onAccent; border:1px solid transparent; font-weight:bold; padding:@padV 16px; }
QPushButton#primary:hover { background:@accentHover; }
QPushButton#primary:pressed { background:@accentPressed; }
QPushButton#primary:focus { border-color:@text; }
QPushButton#primary:disabled { background:@raised; color:@text3; }
QPushButton#signal { background:@signalSolid; color:@onSignal; border:1px solid transparent; font-weight:bold; padding:@padV 16px; }
QPushButton#button, QPushButton#primary, QPushButton#signal { min-height:@controlInner; }
QPushButton#nav { text-align:left; background:transparent; border:1px solid transparent; border-radius:8px; color:@text2; padding:@navPadV 7px; min-height:@navInner; }
QPushButton#nav:hover { background:@navHover; color:@text; }
QPushButton#nav:pressed { background:@pressed; }
QPushButton#nav:checked { background:transparent; color:@text; font-weight:bold; }
QPushButton#nav:focus { border-color:@focus; }
QPushButton#nav[empty="true"] { color:@text3; }
QPushButton#nav[empty="true"]:hover { color:@text2; }
QPushButton#sectionHeader { background:transparent; border:none; padding:0; }
QPushButton#railToggle { background:transparent; border:1px solid transparent; border-radius:8px; padding:0; }
QPushButton#railToggle:hover { background:@raised; }
QPushButton#railToggle:pressed { background:@pressed; }
QPushButton#railToggle:focus { border-color:@focus; }
QPushButton#quiet { background:transparent; border:1px solid transparent; color:@text2; padding:@padV 10px; }
QPushButton#quiet:hover { color:@text; background:@raised; }
QPushButton#quiet:pressed { background:@pressed; }
QPushButton#quiet:focus { border-color:@focus; }
QPushButton#view { padding:5px 12px; background:transparent; border:1px solid transparent; border-radius:6px; color:@text2; }
QPushButton#view:hover { color:@text; background:transparent; }
QPushButton#view:checked { background:@card; color:@text; font-weight:bold; }
QPushButton#recentQuery { background:@raised; border:1px solid transparent; border-radius:8px; padding:4px 10px; font-size:13px; color:@text2; }
QPushButton#recentQuery:hover { background:@raisedHover; color:@text; }
QFrame#viewSwitch { background:@raised; border:none; border-radius:10px; }
QLineEdit { background:@card; border:1px solid @hairlineStrong; border-radius:8px; padding:@padV 10px; selection-background-color:@selection; }
QLineEdit:hover { border-color:@text3; }
QLineEdit:focus { border-color:@accent; }
QFrame#tip { background:@selected; border:none; border-radius:14px; }
QFrame#sourceRow { background:transparent; border:1px solid @hairline; border-radius:8px; }
QFrame#searchBox { background:@card; border:1px solid @hairline; border-radius:10px; }
QFrame#searchBox:hover { border-color:@hairlineStrong; }
QFrame#searchBox[focused="true"] { border-color:@accent; }
QLineEdit#search { border:none; background:transparent; padding:8px 2px; font-size:14px; }
QComboBox { background:@card; border:1px solid @hairlineStrong; border-radius:8px; padding:@comboPadV 10px; min-height:20px; color:@text; }
QComboBox:hover { border-color:@text3; }
QComboBox:focus { border-color:@accent; }
QComboBox[active="true"] { background:@selected; color:@accent; border-color:@accent; }
QComboBox::drop-down { border:none; width:22px; subcontrol-position:center right; }
QComboBox::down-arrow { image:url(@arrow); width:10px; height:10px; }
QComboBox QAbstractItemView { background:@card; selection-background-color:@selected; selection-color:@text; border:1px solid @hairlineStrong; padding:4px; outline:none; }
QSpinBox,QDoubleSpinBox,QDateEdit { background:@card; border:1px solid @hairlineStrong; border-radius:8px; padding:6px 10px; color:@text; selection-background-color:@selection; }
QSpinBox:focus,QDoubleSpinBox:focus,QDateEdit:focus { border-color:@accent; }
QSpinBox::up-button,QSpinBox::down-button,QDoubleSpinBox::up-button,QDoubleSpinBox::down-button { width:0; border:none; }
QDateEdit::drop-down { border:none; width:22px; }
QDateEdit::down-arrow { image:url(@arrow); width:10px; height:10px; }
QListView { background:transparent; border:none; outline:none; }
QListView::item { background:transparent; }
QTableWidget { background:transparent; border:none; gridline-color:@hairline; color:@text2; selection-background-color:@raisedHover; outline:none; }
QHeaderView { background:@bg; border:none; }
QTableCornerButton::section { background:@bg; border:none; }
QHeaderView::section { background:@card; color:@text2; border:none; border-bottom:1px solid @hairline; padding:4px 8px; }
QTextEdit { background:transparent; border:none; padding:0; selection-background-color:@selection; color:@text2; }
QScrollArea { border:none; }
QScrollBar:vertical { background:transparent; width:8px; margin:0; }
QScrollBar::handle:vertical { background:@hairline; border-radius:3px; min-height:28px; margin:0 1px; }
QScrollBar::handle:vertical:hover { background:@hairlineStrong; }
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0; }
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical { background:transparent; }
QScrollBar:horizontal { background:transparent; height:8px; margin:0; }
QScrollBar::handle:horizontal { background:@hairline; border-radius:3px; min-width:28px; margin:1px 0; }
QScrollBar::handle:horizontal:hover { background:@hairlineStrong; }
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal { width:0; }
QScrollBar::add-page:horizontal,QScrollBar::sub-page:horizontal { background:transparent; }
QSplitter::handle { background:transparent; }
QCheckBox { spacing:8px; color:@text2; }
QCheckBox::indicator { width:16px; height:16px; border:1px solid @hairlineStrong; border-radius:5px; background:@card; }
QCheckBox::indicator:hover { border-color:@accent; }
QCheckBox::indicator:checked { background:@accent; border-color:@accent; image:url(@check); }
QRadioButton { padding:4px; spacing:8px; }
QRadioButton::indicator { width:16px; height:16px; border:1px solid @hairlineStrong; border-radius:8px; background:@card; }
QRadioButton::indicator:hover { border-color:@accent; }
QRadioButton::indicator:checked { background:@accent; border:4px solid @card; }
QMenu { background:@card; border:1px solid @hairlineStrong; border-radius:8px; padding:4px; }
QMenu::item { padding:7px 16px; border-radius:6px; }
QMenu::item:selected { background:@selected; }
QMenu::separator { height:1px; background:@hairline; margin:4px 8px; }
QToolTip { background:@card; border:1px solid @hairlineStrong; padding:6px 8px; color:@text; }
"""
def _glyph_file(name, svg):
    """A small SVG the stylesheet can point at (a combo box arrow, a check), written once per colour."""
    import hashlib
    import tempfile
    folder = Path(tempfile.gettempdir()) / "roostfile-style"
    path = folder / f"{name}-{hashlib.sha1(svg.encode()).hexdigest()[:10]}.svg"
    try:
        if not path.exists():
            folder.mkdir(parents=True, exist_ok=True)
            path.write_text(svg, encoding="utf-8")
    except OSError:
        return ""
    return path.as_posix()


def build_style():
    """The stylesheet in the current palette. Rebuilt and reapplied whenever the palette changes."""
    style = _QSS
    arrow = _glyph_file("arrow", f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><path d="M2 3.5l3 3 3-3" fill="none" stroke="{theme.TEXT_2}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    check = _glyph_file("check", f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M4 8.2l2.6 2.6L12 5.4" fill="none" stroke="{theme.ON_ACCENT}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    # Padding carries the density: 36-high controls and 34-high sidebar rows for a mouse, 44 for a finger.
    # A minimum height under the padding keeps that true when the font's line is shorter, as Segoe UI's is on Windows.
    grow = (theme.CONTROL_HEIGHT - 36) // 2
    pad, nav_pad = 7 + grow, 7 + (theme.NAV_ROW - 34) // 2
    for token, value in (("@navPadV", f"{nav_pad}px"), ("@comboPadV", f"{6 + grow}px"), ("@padV", f"{pad}px"),
                         ("@controlInner", f"{theme.CONTROL_HEIGHT - 2 * pad - 2}px"), ("@navInner", f"{theme.NAV_ROW - 2 * nav_pad - 2}px"),
                         ("@arrow", arrow), ("@check", check), ("@sunken", theme.SUNKEN), ("@signalSoft", theme.SIGNAL_SOFT), ("@signalSolid", theme.SIGNAL_SOLID),
                         ("@onSignal", theme.ON_SIGNAL), ("@signal", theme.SIGNAL), ("@fonts", ",".join(f"'{family}'" for family in theme.FONT_FAMILIES)), ("@bg", theme.BG), ("@raisedHover", theme.RAISED_HOVER), ("@raised", theme.RAISED), ("@selected", theme.SELECTED),
                         ("@cardHover", theme.CARD_HOVER), ("@card", theme.CARD), ("@pressed", theme.PRESSED), ("@navHover", theme.NAV_HOVER), ("@focus", theme.FOCUS_RING),
                         ("@accentPressed", theme.ACCENT_PRESSED), ("@accentHover", theme.ACCENT_HOVER), ("@selection", theme.SELECTION),
                         ("@hairlineStrong", theme.HAIRLINE_STRONG), ("@hairline", theme.HAIRLINE), ("@text2", theme.TEXT_2), ("@text3", theme.TEXT_3),
                         ("@text", theme.TEXT), ("@accent", theme.ACCENT), ("@onAccent", theme.ON_ACCENT), ("@warning", theme.WARNING)):
        style = style.replace(token, value)
    return style


STYLE = build_style()  # The dark palette, as the app starts; tests and tools use it directly.


class _ModulePages(dict):
    """Module pages by key, each made the first time something asks for it."""

    def __init__(self, window):
        super().__init__()
        self.window = window

    def __missing__(self, key):
        page = self.window.study_classes[key](self.window)
        self.window.pages.addWidget(page)
        self[key] = page
        return page


class ArchiveWindow(QMainWindow):
    def __init__(self, demo=False, language_override=None):
        super().__init__()
        load_local_fonts()
        self.demo = demo
        self.data_root = BASE / ".demo-data" if demo else data_location(BASE)
        self.data_root.mkdir(parents=True, exist_ok=True)
        self.config_file = self.data_root / "ui-state.json"
        self.config = self.load_config()
        set_language(language_override or self.config.get("language", "en"))
        show_qt_words(language())
        # demo="study" is a made-up student's computer, for the study kit.
        self.core = ArchiveCore(study_demo_dir(BASE, language()) if demo == "study" else demo_data_dir(BASE, language()) if demo else self.data_root)
        self.setWindowTitle(app_name())
        self.resize(1360, 850)
        self.setMinimumSize(1100, 700)
        self.place = "all"
        self.used_total = 0
        self.home_stale = False
        self.view_mode = "fan"
        self.view_before_search = None
        self.selected_id = None
        self.rows = []
        self.search_args = {}
        self.scanning = False
        self.scan_automatic = False
        self.scan_thread = None
        self.scan_refreshed = 0.0
        self.closing = False
        self.quitting = False
        self.last_scan_end = 0.0
        self.tray = None
        self.hotkey = None
        self.quick = None
        self.island = None
        self.folders = None
        self.replaced_query = None
        self.empty_adds_folder = False
        self.starter_boxes = []
        self.status_timer = QTimer(self)
        self.status_timer.setSingleShot(True)
        self.status_timer.timeout.connect(lambda: self.show_status(""))
        self.source_dialog_open = False
        self.cancel = threading.Event()
        self.covers = CoverLoader(self)
        self.covers.ready.connect(self.update_covers)
        self.signals = WorkerSignals(self)
        self.signals.progress.connect(self.scan_progress)
        self.signals.finished.connect(self.scan_finished)
        self.signals.managed.connect(self.say_managed)
        self.manage_thread = None
        self.roo_lines = []
        self.drive_timer = None
        self.drives_seen = None
        self.signals.failed.connect(self.scan_failed)
        self.signals.changed.connect(self.note_change)
        self.signals.copying.connect(lambda share: self.copy_box.setValue(round(share * 1000)))
        self.signals.copied.connect(self.archive_copied)
        self.changed_paths = {}
        self.signals.reading.connect(self.reading_progress)
        self.signals.sorted.connect(self.finish_sorting)
        self.assistant = None
        self.assistant_greeted = False
        self.roo_home = None  # Where she stands when nothing is in her way: where she was put, or the corner.
        self.roo_glide = None
        self.roo_dodge = QTimer(self)
        self.roo_dodge.setSingleShot(True)
        self.roo_dodge.setInterval(150)
        self.roo_dodge.timeout.connect(self.dodge_assistant)
        # Qt shows tooltips only in the active window. On Windows Roo, the island or another program can hold that
        # while the pointer is here: the buttons still light up, but the icon-only ones would never say what they do.
        self.setAttribute(Qt.WA_AlwaysShowToolTips, True)
        self.last_sorted = []
        self.scan_partial = False
        self.sorting = []
        self.ocr_thread = None
        self.ocr_stop = threading.Event()
        self.change_timer = QTimer(self)
        self.change_timer.setSingleShot(True)
        self.change_timer.timeout.connect(self.scan_changes)
        self.reduced_motion = bool(self.config.get("reduced_motion", False))
        # The palette is chosen before anything is drawn, so the first frame is already right.
        theme.use(theme.resolve(self.config.get("appearance", "system")))
        theme.set_density(self.config.get("density", "pointer"))
        fun.set_reduced(self.reduced_motion)
        fun.install_feedback(QApplication.instance())
        self.rail = bool(self.config.get("sidebar_rail", False))
        self.scan_waiting = 0  # Files a running update was asked to read, when known.
        self.pending_query = False  # A search came up short while files were waiting: run it again after reading.
        self.rail_animation = None
        self.study_pages = _ModulePages(self)
        self.library = None
        self.pending_arrivals = []
        self.last_arrival_note = 0.0
        self.arrival_timer = QTimer(self)
        self.arrival_timer.setSingleShot(True)
        self.arrival_timer.timeout.connect(self.flush_arrivals)
        self.away_until = 0.0
        # Roo's hidden cheering: only modules that are turned on are asked (roo_state, roo_click_line).
        self.roo_offered = set()
        self.roo_last_line = -1e9
        self.roo_timer = None
        self.roo_puppet = None
        self.query_timer = QTimer(self)
        self.query_timer.setSingleShot(True)
        self.query_timer.setInterval(120)
        self.query_timer.timeout.connect(self.refresh_results)
        self.shortcuts = []
        self.build()
        self.unlisten_theme = theme.on_change(lambda name: self.restyle())
        # A window kept in the tray is never closed for good, so it also stops listening when it is deleted.
        self.destroyed.connect(lambda *args, stop=self.unlisten_theme: stop())
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self.system_scheme_changed)
        self.restyle(quiet=True)
        self.refresh()
        self.setup_shortcuts()
        self.watch = QTimer(self)
        self.watch.timeout.connect(self.auto_scan)
        self.watch.start(30000)
        # AI agents ask for access through files in the archive folder; this window shows each request.
        self.agent_requests = None if self.demo else AgentRequests(self, self.data_root)

    def load_config(self):
        try:
            data = json.loads(self.config_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_config(self):
        self.data_root.mkdir(parents=True, exist_ok=True)
        # Whole or not at all: the MCP server and roostfile read this file at any moment, and half a file
        # would read as "nothing hidden from connected tools".
        temp = self.config_file.with_name(self.config_file.name + ".tmp")
        temp.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.config_file)

    def build(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        shell.addWidget(self.build_sidebar())

        main = QWidget()
        main.setObjectName("main")
        self.main_area = main
        shell.addWidget(main, 1)
        body = QVBoxLayout(main)
        body.setContentsMargins(24, 16, 24, 16)
        body.setSpacing(0)
        body.addLayout(self.build_toolbar())
        body.addSpacing(16)
        self.filter_row = QWidget()
        self.filter_row.setLayout(self.build_filters())
        self.filter_row.layout().setContentsMargins(0, 0, 0, 0)
        body.addWidget(self.filter_row)
        body.addSpacing(8)
        self.chip_row = QWidget()
        self.query_chips = QHBoxLayout(self.chip_row)
        self.query_chips.setContentsMargins(0, 4, 0, 4)
        self.query_chips.setSpacing(8)
        body.addWidget(self.chip_row)
        body.addSpacing(8)
        self.tip = QFrame()
        self.tip.setObjectName("tip")
        tip_row = QHBoxLayout(self.tip)
        tip_row.setContentsMargins(16, 8, 8, 8)
        tip_row.setSpacing(8)
        self.tip_text = label("", "hint")
        tip_row.addWidget(self.tip_text, 1)
        self.tip_action = button("", self.accept_tip, None, "primary")
        tip_row.addWidget(self.tip_action)
        tip_row.addWidget(button(t("Not now"), self.dismiss_tip, None, "quiet"))
        self.tip.hide()
        self.tip_id = None
        self.tip_word = ""
        body.addWidget(self.tip)
        body.addSpacing(8)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setHandleWidth(1)
        self.content = QWidget()
        self.content.setObjectName("content")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(0)
        content_header = QHBoxLayout()
        self.section_title = label("", "title")
        self.result_count = label("", "caption")
        content_header.addWidget(self.section_title, 0, Qt.AlignBaseline)
        content_header.addSpacing(8)
        content_header.addWidget(self.result_count, 0, Qt.AlignBaseline)
        content_header.addStretch()
        self.collect_all = button(t("Add all to collection"), self.collect_results, None, "quiet")
        content_header.addWidget(self.collect_all)
        self.clear_filters = button(t("Clear filters"), self.reset_filters, None, "quiet")
        content_header.addWidget(self.clear_filters)
        self.content_layout.addLayout(content_header)
        self.content_layout.addSpacing(8)
        self.home_hint = QFrame()
        self.home_hint.setObjectName("homeHint")
        hint_row = QHBoxLayout(self.home_hint)
        hint_row.setContentsMargins(12, 8, 8, 8)
        hint_row.setSpacing(12)
        self.home_hint_pill = label("", "hintPill")
        hint_row.addWidget(self.home_hint_pill, 0, Qt.AlignVCenter)
        self.home_hint_text = ElidingLabel("", "hintLine")
        hint_row.addWidget(self.home_hint_text, 1)
        self.home_hint_go = button(t("Take a look ›"), lambda checked=False: self.open_home_hint(), None, "quiet")
        hint_row.addWidget(self.home_hint_go, 0, Qt.AlignVCenter)
        self.home_hint_key = None
        self.home_hint.hide()
        self.content_layout.addWidget(self.home_hint)
        self.content_layout.addSpacing(8)
        self.pages = FadeStack()
        self.content_layout.addWidget(self.pages, 1)
        self.pending_note = label("", "caption")  # "3 new files are not read yet", under results that may be missing them.
        self.pending_note.setContentsMargins(8, 8, 0, 0)
        self.pending_note.setWordWrap(True)
        self.pending_note.hide()
        self.content_layout.addWidget(self.pending_note)
        self.model = FileModel(self.load_more, self.mark_used, self)
        self.build_fan_page()
        self.grid = self.make_view("grid")
        self.list = self.make_view("list")
        self.pages.addWidget(self.grid)
        self.pages.addWidget(self.list)
        self.pages.addWidget(self.build_empty_page())
        self.pages.addWidget(self.build_links_page())
        self.splitter.addWidget(self.content)
        self.build_details()
        self.splitter.addWidget(self.details)
        self.details.hide()
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        body.addWidget(self.splitter, 1)
        self.status = label("", "caption")
        self.status.setContentsMargins(8, 8, 0, 0)
        self.status.hide()
        body.addWidget(self.status)
        self.search.installEventFilter(self)
        self.apply_rail_look(self.rail)
        self.sidebar.setFixedWidth(RAIL_WIDTH if self.rail else SIDEBAR_WIDTH)

    def build_sidebar(self):
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(SIDEBAR_WIDTH)
        self.sidebar = side
        nav = QVBoxLayout(side)
        nav.setContentsMargins(12, 16, 12, 12)
        nav.setSpacing(2)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(8, 0, 0, 0)
        brand_row.setSpacing(8)
        self.brand_mark = label("")
        themed(self.brand_mark, lambda: self.brand_mark.setPixmap(icon("book", theme.ACCENT, 20).pixmap(20, 20)))
        brand_row.addWidget(self.brand_mark)
        self.brand = label(app_name(), "brand")
        brand_row.addWidget(self.brand)
        brand_row.addStretch()
        self.rail_button = QPushButton()
        self.rail_button.setObjectName("railToggle")
        self.rail_button.setCursor(Qt.PointingHandCursor)
        self.rail_button.setFixedSize(32, 32)
        themed(self.rail_button, lambda: self.rail_button.setIcon(icon("sidebar", theme.TEXT_3, 18)))
        self.rail_button.setIconSize(QSize(18, 18))
        self.rail_button.clicked.connect(self.toggle_rail)
        brand_row.addWidget(self.rail_button)
        nav.addLayout(brand_row)
        self.brand_sub = label(t("Personal archive"), "brandSub")
        self.brand_sub.setContentsMargins(8, 0, 0, 0)
        nav.addWidget(self.brand_sub)
        nav.addSpacing(16)
        # Everything that can be chosen scrolls together, so the pill behind the
        # selected row lives in one place and moves with it.
        places = QWidget()
        places.setObjectName("content")
        self.sidebar_rows = places
        column = QVBoxLayout(places)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.nav_indicator = NavIndicator(places)
        self.nav_buttons = {}
        for place, title, glyph in (("all", "All files", "grid"), ("used", "Recently used", "external"), ("recent", "Last 7 days", "clock"), ("favorites", "Favorites", "star"), ("links", "Links", "link")):
            self.add_nav(column, place, t(title), glyph)
        self.study_classes = dict(available_pages())
        collapsed = set(self.config.get("collapsed_sections") or [])
        self.sections = {}
        for key, title in SECTIONS:
            column.addSpacing(16)
            section = SidebarSection(key, t(title))
            section.set_collapsed(key in collapsed)
            section.toggled.connect(self.section_toggled)
            section.moved.connect(self.nav_indicator.follow)
            self.sections[key] = section
            column.addWidget(section)
        # Modules: only the ones this person turned on, then a way to the library.
        self.module_heading = self.sections["modules"].header
        self.module_nav = QVBoxLayout()
        self.module_nav.setSpacing(2)
        self.sections["modules"].rows.addLayout(self.module_nav)
        self.add_nav(self.sections["modules"].rows, "library", t("Add modules"), "plus")
        self.collection_nav = QVBoxLayout()
        self.collection_nav.setSpacing(2)
        self.sections["collections"].rows.addLayout(self.collection_nav)
        self.new_collection_button = NavButton(t("New collection"), "plus", lambda checked=False: self.new_collection())
        self.new_collection_button.setCheckable(False)
        self.sections["collections"].rows.addWidget(self.new_collection_button)
        self.type_heading = self.sections["types"].header
        self.type_nav = QVBoxLayout()
        self.type_nav.setSpacing(2)
        self.sections["types"].rows.addLayout(self.type_nav)
        self.folder_heading = self.sections["folders"].header
        self.folder_nav = QVBoxLayout()
        self.folder_nav.setSpacing(2)
        self.sections["folders"].rows.addLayout(self.folder_nav)
        column.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(places)
        scroll.setStyleSheet("QScrollArea { background:transparent; border:none; }")
        scroll.viewport().setAutoFillBackground(False)
        self.sidebar_scroll = scroll
        nav.addWidget(scroll, 1)
        # A module's goal, pinned where every page shows it (Kaoyan sprint: the school to aim for).
        self.pin_card = module_pin.PinCard(self, icon)
        nav.addWidget(self.pin_card)
        nav.addSpacing(8)
        self.sources_button = NavButton(t("Sources"), "folder", self.show_sources)
        self.sources_button.setCheckable(False)
        nav.addWidget(self.sources_button)
        self.settings_button = NavButton(t("Settings"), "settings", self.show_settings)
        self.settings_button.setCheckable(False)
        nav.addWidget(self.settings_button)
        return side

    # Sidebar: sections that fold, and the icon rail --------------------------

    def section_toggled(self, key, collapsed):
        keys = [name for name in self.config.get("collapsed_sections") or [] if name != key]
        self.save_setting("collapsed_sections", keys + ([key] if collapsed else []))

    def set_section_collapsed(self, key, collapsed, animate=True):
        section = self.sections[key]
        if section.collapsed != bool(collapsed):
            section.set_collapsed(collapsed, animate=animate, by_user=True)

    def all_nav_rows(self):
        return [*self.nav_buttons.values(), self.new_collection_button, self.sources_button, self.settings_button]

    def layout_sections(self):
        for key, section in self.sections.items():
            section.setVisible(section.present and (not self.rail or key in RAIL_SECTIONS))
            section.set_rail(self.rail)

    def apply_rail_look(self, rail):
        """Names and headings in the full sidebar; glyphs with tooltips in the rail."""
        for widget in (self.brand_mark, self.brand, self.brand_sub):
            widget.setVisible(not rail)
        for row in self.all_nav_rows():
            row.set_rail(rail)
        self.pin_card.set_rail(rail)
        self.layout_sections()
        self.sidebar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff if rail else Qt.ScrollBarAsNeeded)
        words = t("Expand sidebar") if rail else t("Collapse sidebar")
        self.rail_button.setToolTip(f"{words}  {native_keys('Ctrl B')}")
        self.rail_button.setAccessibleName(words)
        self.nav_indicator.follow()

    def toggle_rail(self, checked=False):
        self.set_rail(not self.rail)

    def set_rail(self, rail, animate=True):
        """The sidebar folds to a rail of glyphs, or opens again. Remembered."""
        rail = bool(rail)
        if self.rail_animation is not None:
            self.rail_animation.stop()
            self.rail_animation = None
        self.rail = rail
        self.save_setting("sidebar_rail", rail)
        start, end = self.sidebar.width(), RAIL_WIDTH if rail else SIDEBAR_WIDTH
        if rail:
            self.apply_rail_look(True)  # Names go first, so nothing is squeezed on the way.

        def width(x):
            self.sidebar.setFixedWidth(round(start + (end - start) * x))

        def done():
            self.rail_animation = None
            self.sidebar.setFixedWidth(end)
            if not rail:
                self.apply_rail_look(False)
            self.nav_indicator.follow()

        if not animate or fun.reduced() or not self.isVisible() or start == end:
            done()
            return
        self.rail_animation = QVariantAnimation(self)
        self.rail_animation.setDuration(theme.MOTION_SLOW)
        self.rail_animation.setEasingCurve(QEasingCurve.OutCubic)
        self.rail_animation.setStartValue(0.0)
        self.rail_animation.setEndValue(1.0)
        self.rail_animation.valueChanged.connect(lambda x: width(float(x)))
        self.rail_animation.finished.connect(done)
        self.rail_animation.start()

    def add_nav(self, layout, place, title, glyph):
        b = NavButton(title, glyph, lambda checked=False, p=place: self.select_place(p))
        b.place = place
        b.set_rail(self.rail)
        self.nav_buttons[place] = b
        layout.addWidget(b)

    def build_toolbar(self):
        top = QHBoxLayout()
        top.setSpacing(8)
        search_box = QFrame()
        search_box.setObjectName("searchBox")
        search_box.setFixedHeight(40)
        self.search_box = search_box
        search_layout = QHBoxLayout(search_box)
        search_layout.setContentsMargins(14, 0, 10, 0)
        magnify = label("")
        themed(magnify, lambda magnify=magnify: magnify.setPixmap(icon("search", theme.TEXT_3, 18).pixmap(18, 18)))
        search_layout.addWidget(magnify)
        search_layout.addSpacing(8)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setAccessibleName(t("Search names, text and tags"))
        self.search.setPlaceholderText(t("Search names, text or tags, e.g. last 7 days pdfs contract"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.query_changed)
        self.search.returnPressed.connect(self.commit_query)
        search_layout.addWidget(self.search, 1)
        search_layout.addWidget(label(native_keys("Ctrl K"), "keycap"), 0, Qt.AlignVCenter)
        search_box.setMaximumWidth(560)  # The search leads, but need not outshout the page.
        top.addWidget(search_box, 1)
        top.addStretch()
        self.scan_button = button(t("Update"), self.start_scan, "refresh", "quiet")
        top.addWidget(self.scan_button)
        self.add_button = button(t("Add folder"), self.add_source, "plus")
        top.addWidget(self.add_button)
        return top

    def build_filters(self):
        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.period = QComboBox()
        for value in ("Any time", "Last 7 days", "Last 30 days", "This year"):
            self.period.addItem(t(value), value)
        self.sort = QComboBox()
        for value, title in (("recent", "Recently updated"), ("name", "Name"), ("size", "Size")):
            self.sort.addItem(t(title), value)
        for combo in (self.period, self.sort):
            combo.currentIndexChanged.connect(self.refresh_results)
            filters.addWidget(combo)
        filters.addStretch()
        switch = QFrame()
        switch.setObjectName("viewSwitch")
        switch_layout = QHBoxLayout(switch)
        switch_layout.setContentsMargins(2, 2, 2, 2)
        switch_layout.setSpacing(2)
        self.view_group = QButtonGroup(self)
        self.view_buttons = {}
        for mode, title, glyph in (("fan", "Deck", "deck"), ("grid", "Grid", "grid"), ("list", "List", "list")):
            b = button(t(title), lambda checked=False, m=mode: self.set_view(m), glyph, "view", True)
            self.view_buttons[mode] = b
            self.view_group.addButton(b)
            switch_layout.addWidget(b)
        self.view_buttons[self.view_mode].setChecked(True)
        filters.addWidget(switch)
        return filters

    def build_fan_page(self):
        page = QWidget()
        page.setObjectName("content")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.deck = ArchiveDeck(self.covers)
        self.deck.setMinimumHeight(230)
        self.deck.installEventFilter(self)
        self.deck.set_reduced_motion(self.reduced_motion)
        self.deck.selected.connect(self.select_file)
        self.deck.activated.connect(self.open_file)
        self.deck.dragged.connect(self.drag_file)
        self.deck.menu_requested.connect(self.show_file_menu)
        layout.addWidget(self.deck, 1)
        layout.addSpacing(8)
        # The chosen file and what can be done with it, so a selection always leads somewhere.
        self.select_bar = QFrame()
        self.select_bar.setObjectName("selectBar")
        bar = QHBoxLayout(self.select_bar)
        bar.setContentsMargins(16, 10, 10, 10)
        bar.setSpacing(8)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.deck_focus_label = label("", "selectTitle")
        self.deck_focus_label.setMinimumWidth(80)
        self.deck_focus_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        words.addWidget(self.deck_focus_label)
        self.deck_focus_meta = label("", "caption")
        self.deck_focus_meta.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        words.addWidget(self.deck_focus_meta)
        bar.addLayout(words, 1)
        self.deck_keys = label("← →", "keycap")
        self.deck_keys.setToolTip(t("Press ← or → to pick another file"))
        bar.addWidget(self.deck_keys, 0, Qt.AlignVCenter)
        self.deck_mode = button(t("Spread out"), self.toggle_deck_layout, None, "quiet")
        bar.addWidget(self.deck_mode, 0, Qt.AlignVCenter)
        self.deck_folder = button(t("Show in folder"), lambda checked=False: self.reveal_file(self.deck_focus_id), "folder")
        bar.addWidget(self.deck_folder, 0, Qt.AlignVCenter)
        self.deck_open = button(t("Open"), lambda checked=False: self.open_file(self.deck_focus_id), None, "primary")
        bar.addWidget(self.deck_open, 0, Qt.AlignVCenter)
        self.deck_focus_id = None
        layout.addWidget(self.select_bar)
        self.select_bar.installEventFilter(self)  # Roo keeps clear of its buttons.
        # New arrivals: what "Last 7 days" in the sidebar used to show, a glance rather than a place.
        self.fresh = QWidget()
        fresh = QVBoxLayout(self.fresh)
        fresh.setContentsMargins(0, 16, 0, 0)
        fresh.setSpacing(8)
        fresh.addWidget(label(t("Just came in"), "sectionTitle"))
        self.fresh_row = QHBoxLayout()
        self.fresh_row.setSpacing(8)
        fresh.addLayout(self.fresh_row)
        self.fresh_tiles = []
        self.fresh_rows = []
        self.fresh.hide()
        layout.addWidget(self.fresh)
        page.installEventFilter(self)
        self.fan_page = page
        self.pages.addWidget(page)

    def build_empty_page(self):
        self.starter_boxes = []
        self.empty = QWidget()
        self.empty.setObjectName("content")
        layout = QVBoxLayout(self.empty)
        layout.addStretch()
        self.ghost_deck = GhostDeck()
        layout.addWidget(self.ghost_deck)
        layout.addSpacing(18)
        self.empty_title = label("", "title")
        self.empty_title.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty_title)
        layout.addSpacing(6)
        self.empty_hint = label("", "hint")
        self.empty_hint.setAlignment(Qt.AlignCenter)
        self.empty_hint.setWordWrap(True)
        layout.addWidget(self.empty_hint)
        layout.addSpacing(18)
        self.starter = QWidget()
        starter_row = QHBoxLayout(self.starter)
        starter_row.addStretch()
        self.starter_list = QVBoxLayout()
        self.starter_list.setSpacing(8)
        starter_row.addLayout(self.starter_list)
        starter_row.addStretch()
        layout.addWidget(self.starter)
        self.suggestion_row = QWidget()
        self.suggestions = QHBoxLayout(self.suggestion_row)
        self.suggestions.setContentsMargins(0, 0, 0, 10)
        self.suggestions.setSpacing(6)
        layout.addWidget(self.suggestion_row)
        row = QHBoxLayout()
        row.addStretch()
        self.empty_action = button(t("Add folder"), self.empty_clicked, "plus", "primary")
        row.addWidget(self.empty_action)
        self.empty_other = button(t("Choose another folder"), lambda checked=False: self.add_source(), None, "quiet")
        row.addWidget(self.empty_other)
        row.addStretch()
        layout.addLayout(row)
        layout.addStretch()
        return self.empty

    def build_links_page(self):
        self.links_page = QWidget()
        self.links_page.setObjectName("content")
        layout = QVBoxLayout(self.links_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        tools = QHBoxLayout()
        tools.setSpacing(8)
        self.map_find = QLineEdit()
        self.map_find.setPlaceholderText(t("Find on this board"))
        self.map_find.setClearButtonEnabled(True)
        self.map_find.setMaximumWidth(280)
        self.map_find.textChanged.connect(self.find_on_map)
        self.map_find.returnPressed.connect(self.go_to_match)
        tools.addWidget(self.map_find)
        tools.addWidget(label(t("Drag one file onto another to link them. Double-click to open."), "caption"), 1)
        tools.addWidget(button(t("Show all"), lambda: self.map.fit(), "grid", "quiet"))
        tools.addWidget(button(t("Link files"), lambda: self.link_files(), "link", "primary"))
        layout.addLayout(tools)
        self.map_pages = QStackedWidget()
        self.map = LinkBoard(self.covers)
        self.covers.ready.connect(self.map.update)
        self.map.cut_hint = t("Right-click to remove this link")
        self.map.drop_hint = t("Release to link")
        self.map.offers_title = t("Might belong here")
        self.map.describe = lambda row: (str(row.get("ext", "")).lstrip(".").upper() or t("File"), date_text(row.get("mtime")))
        self.map.title_of = lambda name, count: t("{name} and {count} more", name=name, count=count - 1)
        self.map.set_reduced_motion(self.reduced_motion)
        self.map.selected.connect(self.select_file)
        self.map.opened.connect(self.open_file)
        self.map.tied.connect(lambda one, other: self.tie([one, other]))
        self.map.offer_taken.connect(lambda one, other: self.tie([one, other]))
        self.map.untied.connect(self.offer_untie)
        self.map.menu_requested.connect(self.show_file_menu)
        self.map_pages.addWidget(self.map)
        waiting = QWidget()
        column = QVBoxLayout(waiting)
        column.addStretch()
        for text, name in ((t("Link the files that belong together"), "title"),
                           (t("A quote, its contract and the photos from site: link them once, and finding one finds them all."), "hint"),
                           (t("Select files in any list and press Ctrl+L, or right-click a file and choose Link."), "hint")):
            line = label(text, name)
            line.setAlignment(Qt.AlignCenter)
            line.setWordWrap(True)
            column.addWidget(line)
        column.addSpacing(14)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button(t("Link files"), lambda: self.link_files(), "link", "primary"))
        row.addStretch()
        column.addLayout(row)
        column.addStretch()
        self.map_pages.addWidget(waiting)
        layout.addWidget(self.map_pages, 1)
        return self.links_page

    # Modules ---------------------------------------------------------------

    def enabled_modules(self):
        saved = self.config.get("modules")
        if saved is None and self.demo == "study":
            saved = list(self.study_classes)  # The made-up student shows every module.
        return clean_enabled(saved, self.study_classes)

    def set_module_enabled(self, key, enabled):
        """Adds a module to the sidebar or hides it. Its lists, routes and marks stay in the archive."""
        modules = [name for name in self.enabled_modules() if name != key]
        if enabled and key in self.study_classes:
            modules.append(key)
        self.save_setting("modules", modules)
        self.fill_module_nav()
        self.roo_refresh()
        if not enabled and self.place == f"study:{key}":
            self.place = "library"
        self.refresh_stats()

    def fill_module_nav(self):
        rows = [(f"study:{key}", t(MODULES[key]["title"]), MODULES[key]["glyph"], None) for key in self.enabled_modules()]
        self.fill_nav(self.module_nav, rows)
        for place, *_ in rows:
            row = self.nav_buttons[place]
            if not row.property("menu"):  # Rows are kept while the list is unchanged, so this is wired once each.
                row.setProperty("menu", True)
                row.setContextMenuPolicy(Qt.CustomContextMenu)
                row.customContextMenuRequested.connect(lambda position, p=place, b=row: popup(self.module_menu(p[6:]), b.mapToGlobal(position)))

    def module_menu(self, key):
        menu = QMenu(self)
        menu.addAction(t("Remove from sidebar"), lambda: self.set_module_enabled(key, False))
        menu.addAction(t("Module library"), lambda: self.select_place("library"))
        return menu

    def module_page(self, key):
        """A module's page, made the first time it is shown."""
        return self.study_pages[key]

    def open_module(self, key):
        if key in self.study_classes:
            if key not in self.enabled_modules():
                self.set_module_enabled(key, True)
            self.select_place(f"study:{key}")

    def library_page(self):
        if self.library is None:
            try:
                from module_library import LibraryPage
            except ModuleNotFoundError:
                return None
            self.library = LibraryPage(self)
            self.pages.addWidget(self.library)
        return self.library

    def show_library(self):
        page = self.library_page()
        self.section_title.setText(t("Module library"))
        self.section_title.show()
        self.collect_all.hide()
        self.clear_filters.hide()
        if page is None:
            self.set_page_caption("")
            return
        self.pages.setCurrentWidget(page)
        page.refresh()
        self.set_page_caption(page.caption())

    def add_folder(self, path):
        try:
            self.core.add_source(str(path))
        except (ValueError, OSError, RuntimeError) as exc:
            self.show_status(t(str(exc)), 6)
            return False
        self.refresh_stats()
        self.start_scan()
        self.confirm(t("Added {name} \u00b7 reading its files", name=Path(str(path)).name or str(path)), 4)
        return True

    def setting(self, key, default=None):
        return self.config.get(key, default)

    def show_study(self, key):
        if key not in self.study_classes:
            self.place = "library"
            self.show_library()
            return
        page = self.module_page(key)
        self.pages.setCurrentWidget(page)
        self.section_title.setText(t(page.title))
        self.section_title.show()
        self.collect_all.hide()
        self.clear_filters.hide()
        page.refresh()
        self.set_page_caption(page.caption())

    def set_page_caption(self, text):
        self.result_count.setText(text)
        self.result_count.setVisible(bool(text))

    def roo_say(self, text, mood="happy", seconds=4):
        if self.assistant and self.assistant.isVisible():
            self.assistant.set_mood(mood, seconds)
            self.assistant.say(text, seconds + 1)

    def show_map(self):
        graph = self.core.link_graph()
        self.map.set_graph(graph["nodes"], graph["edges"])
        self.map_pages.setCurrentIndex(0 if graph["nodes"] else 1)
        self.pages.setCurrentWidget(self.links_page)
        self.section_title.setText(t("Links"))
        self.section_title.show()
        self.result_count.setText(t("{files} linked", files=file_count(len(graph["nodes"]))))
        self.result_count.show()
        self.collect_all.hide()
        self.clear_filters.hide()
        if self.selected_id:
            self.point_map_at(self.selected_id)

    def point_map_at(self, file_id):
        """Shows a file's group, and what might belong in it, with nothing tied until someone says so."""
        if file_id not in self.map.nodes:
            self.map.focus(None)
            return
        self.map.set_offers([dict(offer, why_text=t(offer["why"])) for offer in self.core.suggest_links(file_id, MAP_OFFERS)])
        self.map.focus(file_id, centred=True)

    def find_on_map(self, text):
        text = text.strip()
        self.map.set_matches([row["id"] for row in self.core.search(text, limit=300)] if text else None)

    def go_to_match(self):
        found = sorted(self.map.matches or ())
        if found:
            self.select_file(found[0])

    def tie(self, file_ids):
        """Ties files together and shows the result wherever the person is."""
        ids = list(dict.fromkeys(file_ids))
        if len(ids) < 2:
            return
        self.core.link(ids)
        self.links_changed()
        self.confirm(t("Linked {files}", files=file_count(len(ids))), 4)

    def links_changed(self):
        if self.place == "links":
            self.show_map()
        else:
            self.refresh_results()
        if self.selected_id:
            row = self.core.get_file(self.selected_id)
            if row:
                self.show_linked(row)

    def link_files(self, base=None, chosen=()):
        picker = LinkPicker(self, base, chosen)
        if picker.exec() == QDialog.Accepted:
            self.tie(picker.ids())
        picker.deleteLater()

    def link_selection(self):
        rows = self.selected_rows()
        if len(rows) > 1:
            self.tie([row["id"] for row in rows])
        elif self.selected_id:
            self.link_files(self.selected_id)
        else:
            self.link_files()

    def active_view(self):
        return {"grid": self.grid, "list": self.list}.get(self.view_mode)

    def selected_rows(self):
        """The files picked in the list or grid, or just the one being looked at."""
        view = self.active_view()
        rows = [index.data(Qt.UserRole) for index in view.selectionModel().selectedIndexes()] if view else []
        if len(rows) > 1:
            return rows
        row = self.core.get_file(self.selected_id) if self.selected_id else None
        return [row] if row else []

    def offer_untie(self, one, other):
        menu = QMenu(self)
        menu.addAction(t("Remove this link"), lambda: self.untie(one, other))
        popup(menu, QCursor.pos())

    def untie(self, one, other):
        self.core.unlink(one, other)
        self.links_changed()

    def untie_all(self, file_id):
        self.core.unlink_all(file_id)
        self.links_changed()

    def show_linked(self, row):
        """The files tied to this one, and what can be done with all of them at once."""
        clear_layout(self.linked)
        direct = self.core.links_of(row["id"])
        head = QHBoxLayout()
        head.setSpacing(4)
        head.addWidget(label(t("Linked files"), "caption"))
        head.addStretch()
        head.addWidget(button(t("Link a file"), lambda: self.link_files(row["id"]), "plus", "quiet"))
        self.linked.addLayout(head)
        if not direct:
            return
        for item in direct[:MAX_LINKS_SHOWN]:
            name = self.path_label.fontMetrics().elidedText(item["name"], Qt.ElideMiddle, 260)
            choice = button(name, lambda checked=False, i=item["id"]: self.select_file(i), "link", "quiet")
            choice.setStyleSheet("text-align:left;")
            self.linked.addWidget(choice)
        family = self.core.bundle(row["id"])
        if len(direct) > MAX_LINKS_SHOWN:
            self.linked.addWidget(label(t("and {count} more", count=len(direct) - MAX_LINKS_SHOWN), "caption"))
        actions = QHBoxLayout()
        actions.setSpacing(2)
        actions.addWidget(button(t("Copy all ({count})", count=len(family)), lambda: self.copy_rows(self.core.bundle(row["id"])), "copy", "quiet"))
        actions.addWidget(button(t("Save as collection"), lambda: self.new_collection([item["id"] for item in self.core.bundle(row["id"])]), "book", "quiet"))
        if self.place != "links":
            actions.addWidget(button(t("See on board"), lambda: self.see_on_map(row["id"]), "link", "quiet"))
        actions.addStretch()
        self.linked.addLayout(actions)

    def see_on_map(self, file_id):
        self.selected_id = file_id
        self.select_place("links")

    def copy_rows(self, rows):
        mime = file_mime(rows)
        if not mime:
            self.show_status(t("File unavailable"))
            return False
        QApplication.clipboard().setMimeData(mime)
        self.confirm(t("{files} copied \u00b7 paste them into a chat", files=file_count(len(mime.urls()))), 4)
        return True

    def make_view(self, mode):
        view = GridView() if mode == "grid" else QListView()
        view.setModel(self.model)
        view.setItemDelegate(FileDelegate(mode, self.covers, view))
        view.setMouseTracking(True)
        view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        if mode == "grid":
            view.setViewMode(QListView.IconMode)
            view.setResizeMode(QListView.Adjust)
            view.setMovement(QListView.Static)
            view.setSpacing(0)
        # After setMovement, which turns dragging off.
        view.setDragEnabled(True)
        view.setDragDropMode(QAbstractItemView.DragOnly)
        view.setDefaultDropAction(Qt.CopyAction)
        view.setUniformItemSizes(True)
        view.setContextMenuPolicy(Qt.CustomContextMenu)
        view.customContextMenuRequested.connect(lambda position: self.list_menu(view, position))
        view.clicked.connect(lambda index: self.select_file(index.data(Qt.UserRole)["id"]))
        view.activated.connect(lambda index: self.open_file(index.data(Qt.UserRole)["id"]))
        view.selectionModel().currentChanged.connect(lambda current, previous: self.select_file(current.data(Qt.UserRole)["id"]) if current.isValid() else None)
        view.installEventFilter(self)
        return view

    def build_details(self):
        self.details = QFrame()
        self.details.setObjectName("details")
        self.details.setMinimumWidth(300)
        self.details.setMaximumWidth(380)
        detail = QVBoxLayout(self.details)
        detail.setContentsMargins(20, 6, 8, 8)
        detail.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label(t("Preview"), "caption"))
        head.addStretch()
        head.addWidget(button(t("Close"), self.close_details, "close", "quiet"))
        detail.addLayout(head)
        self.detail_title = label("", "detailTitle")
        self.detail_title.setWordWrap(True)
        self.detail_title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        detail.addWidget(self.detail_title)
        self.detail_meta = label("", "caption")
        detail.addWidget(self.detail_meta)
        self.availability = label("", "warning")
        self.availability.setWordWrap(True)
        self.availability.hide()
        detail.addWidget(self.availability)
        detail.addSpacing(2)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        open_button = button(t("Open"), lambda: self.open_file(), "external", "primary")
        copy_button = button(t("Copy file"), lambda: self.copy_file(), "copy")
        self.favorite_button = button(t("Favorite"), self.toggle_favorite, "star")
        for widget in (open_button, copy_button, self.favorite_button):
            actions.addWidget(widget)
        actions.addStretch()
        detail.addLayout(actions)
        self.match_label = label("", "match")
        detail.addWidget(self.match_label)
        self.preview_image = QLabel()
        self.preview_image.setAlignment(Qt.AlignCenter)
        self.preview_image.hide()
        detail.addWidget(self.preview_image)
        self.version_panel = QWidget()
        self.versions = QVBoxLayout(self.version_panel)
        self.versions.setContentsMargins(0, 0, 0, 0)
        self.versions.setSpacing(0)
        self.version_panel.hide()
        detail.addWidget(self.version_panel)
        self.linked_panel = QWidget()
        self.linked = QVBoxLayout(self.linked_panel)
        self.linked.setContentsMargins(0, 0, 0, 0)
        self.linked.setSpacing(0)
        detail.addWidget(self.linked_panel)
        self.preview_table = table_widget([[""]])
        self.preview_table.hide()
        detail.addWidget(self.preview_table, 1)
        self.preview_text = QTextEdit()
        self.preview_text.setReadOnly(True)
        self.preview_text.setMinimumHeight(120)
        self.preview_text.setAcceptRichText(False)
        self.preview_text.setAccessibleName(t("Preview"))
        self.preview_text.document().setDocumentMargin(0)
        detail.addWidget(self.preview_text, 1)
        self.metadata_editor = QWidget(self.details)
        self.metadata_editor.hide()
        self.tags_edit = QLineEdit(self.metadata_editor)
        self.tags_edit.setPlaceholderText(t("Projects, topics, or your own clues"))
        self.tags_edit.returnPressed.connect(self.save_tags)
        self.tags_edit.editingFinished.connect(self.save_tags)
        self.tags_file_id = None
        self.path_label = label("", "caption")
        self.path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        detail.addWidget(self.path_label)
        bottom_actions = QHBoxLayout()
        bottom_actions.setSpacing(2)
        tags_button = button(t("Tags"), self.edit_metadata, "settings", "quiet")
        reveal_button = button(t("Show in folder"), self.reveal_file, "folder", "quiet")
        collect_button = button(t("Collections"), self.show_collect_menu, "book", "quiet")
        copy_path = button("", self.copy_path, "copy", "quiet")
        copy_path.setToolTip(t("Copy path"))
        copy_path.setAccessibleName(t("Copy path"))
        self.put_back_button = button(t("Put back"), self.put_back, "back", "quiet")
        self.put_back_button.setToolTip(t("Return this file to the folder it came from"))
        self.put_back_button.hide()
        for widget in (tags_button, reveal_button, collect_button, copy_path, self.put_back_button):
            bottom_actions.addWidget(widget)
        bottom_actions.addStretch()
        detail.addLayout(bottom_actions)
        # When the panel is narrow, these say only their icon (the words become the tooltip); Open always keeps its words.
        self.detail_rows = (((open_button,), (copy_button, self.favorite_button), 6),
                            ((copy_path,), (tags_button, reveal_button, collect_button, self.put_back_button), 2))
        self.detail_words = {widget: widget.text() for _, row, _ in self.detail_rows for widget in row}
        self.detail_tips = {self.put_back_button: self.put_back_button.toolTip()}
        self.detail_path = ""
        self.details.installEventFilter(self)

    def set_detail_words(self, widget, text):
        """Changes a preview button's words, which it shows when there is room."""
        self.detail_words[widget] = text
        self.fit_details()

    def fit_details(self):
        """Fits the preview's buttons and path to its width: words where they fit, otherwise icons with tooltips."""
        margins = self.details.layout().contentsMargins()
        room = self.details.width() - margins.left() - margins.right()
        for keep, row, spacing in self.detail_rows:
            for widget in row:
                widget.setText(self.detail_words[widget])
                widget.setToolTip(self.detail_tips.get(widget, ""))
                widget.setAccessibleName(self.detail_words[widget])  # Said aloud even as an icon.
            shown = [widget for widget in (*keep, *row) if not widget.isHidden()]
            wide = sum(widget.sizeHint().width() for widget in shown) + spacing * max(0, len(shown) - 1)
            if wide > room:
                for widget in row:
                    widget.setText("")
                    widget.setToolTip(self.detail_tips.get(widget) or self.detail_words[widget])
        self.path_label.setText(self.path_label.fontMetrics().elidedText(self.detail_path, Qt.ElideMiddle, max(60, room)))

    def setup_shortcuts(self):
        for shortcut in self.shortcuts:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self.shortcuts = []
        for key, callback in (("Ctrl+K", self.focus_search), ("Ctrl+F", self.focus_search), ("Ctrl+R", self.start_scan), ("Ctrl+B", self.toggle_rail), ("Escape", self.escape)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(callback)
            self.shortcuts.append(shortcut)
        for view in (self.grid, self.list, self.deck):
            for key, callback in (("Space", self.open_preview), ("Ctrl+L", self.link_selection)):
                shortcut = QShortcut(QKeySequence(key), view)
                shortcut.setContext(Qt.WidgetWithChildrenShortcut)
                shortcut.activated.connect(callback)
                self.shortcuts.append(shortcut)

    def eventFilter(self, watched, event):
        """Arrow keys move between the search box and the results."""
        if watched is getattr(self, "fan_page", None) and event.type() == QEvent.Resize:
            self.fit_fan_page()
            return False
        if watched is getattr(self, "details", None) and event.type() in (QEvent.Resize, QEvent.Show, QEvent.Hide):
            if event.type() != QEvent.Hide:
                self.fit_details()
            self.roo_soon()
            return False
        if watched is getattr(self, "select_bar", None) and event.type() in (QEvent.Show, QEvent.Hide, QEvent.Resize):
            self.roo_soon()
            return False
        if watched is self.search and event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            focused = event.type() == QEvent.FocusIn
            if self.search_box.property("focused") != focused:
                self.search_box.setProperty("focused", focused)
                repolish(self.search_box)
        if event.type() == QEvent.KeyPress:
            if event.matches(QKeySequence.Copy) and watched in (self.grid, self.list, self.deck):
                rows = self.selected_rows()
                self.copy_rows(rows) if len(rows) > 1 else self.copy_file()
                return True
            if watched is self.search and event.key() == Qt.Key_Down:
                return self.focus_results()
            if watched is self.list and event.key() == Qt.Key_Up and self.list.currentIndex().row() <= 0:
                self.focus_search()
                return True
        return super().eventFilter(watched, event)

    def focus_results(self):
        if not self.rows:
            return False
        if self.view_mode == "fan":
            self.deck.setFocus()
            return True
        view = self.grid if self.view_mode == "grid" else self.list
        view.setFocus()
        if not view.currentIndex().isValid():
            view.setCurrentIndex(self.model.index(0))
        return True

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def escape(self):
        if self.details.isVisible():
            self.close_details()
        elif self.search.text():
            self.search.clear()

    def query_changed(self):
        text = self.search.text().strip()
        if text and self.view_mode == "fan":
            self.view_before_search = "fan"
            self.view_mode = "list"
            self.view_buttons["list"].setChecked(True)
        elif not text and self.view_before_search:
            self.view_mode = self.view_before_search
            self.view_before_search = None
            self.view_buttons[self.view_mode].setChecked(True)
        self.query_timer.start()

    def commit_query(self):
        query = self.search.text().strip()
        if query:
            history = self.config.get("queries", [])
            self.config["queries"] = [query] + [q for q in history if q != query][:3]
            self.save_config()
        self.query_timer.stop()
        self.refresh_results()
        self.focus_results()
        self.search.setFocus()

    def refresh(self):
        self.refresh_stats()
        self.refresh_results()
        self.refresh_tip()

    def refresh_stats(self):
        stats = self.core.stats()
        week_ago = time.time() - 7 * 86400
        groups = {}
        for ext, count in self.core.ext_counts().items():
            groups[file_group(ext)] = groups.get(file_group(ext), 0) + count
        types = [(f"type:{name}", t(name), glyph, groups[name]) for name, glyph in FILE_TYPES if name in groups]
        folders = self.folder_rows()
        collections = [(f"collection:{row['id']}", row["name"], "book", row["count"]) for row in self.core.collections()]
        self.fill_module_nav()
        self.fill_nav(self.collection_nav, collections)
        self.fill_nav(self.type_nav, types)
        self.fill_nav(self.folder_nav, folders)
        self.sections["types"].present = bool(types)
        self.sections["folders"].present = bool(folders)
        for key, count in (("modules", len(self.enabled_modules())), ("collections", len(collections)), ("types", len(types)),
                           ("folders", len([row for row in folders if not row[0].startswith("up:")]))):
            self.sections[key].header.set_count(count)
        self.layout_sections()
        if self.place not in self.nav_buttons and not self.scanning:
            self.place = "all"
        self.used_total = stats["used"]
        counts = {"all": stats["total"], "used": stats["used"], "recent": self.core.count_since(week_ago), "favorites": stats["favorites"]}
        counts.update({place: count for place, _, _, count in collections + types + folders})
        for place, b in self.nav_buttons.items():
            count = None if place.startswith("study:") or place == "library" else counts.get(place, 0)
            b.set_count(None if count == 0 and place in QUIET_WHEN_EMPTY else count)
            b.setChecked(place == self.place)
        # Fewer rows: "Last 7 days" is the home page's "just came in", and Links shows once there are some.
        self.nav_buttons["recent"].setVisible(False)
        with self.core._connect() as db:
            linked = db.execute("SELECT 1 FROM file_links LIMIT 1").fetchone() is not None
        self.nav_buttons["links"].setVisible(linked or self.place == "links")
        self.refresh_nav_badges()
        self.nav_indicator.point_at(self.nav_buttons.get(self.place))
        self.sources_button.set_count(stats["sources"] or None)
        has_sources = bool(stats["sources"])
        # Filters belong to the file views; the map, the library and module pages keep their layout still.
        self.filter_row.setVisible(has_sources and not self.on_own_page())
        self.scan_button.setVisible(has_sources)

    def folder_rows(self):
        """The top folders, or once inside one, its contents and the way back."""
        if self.place.startswith("folder:"):
            source, folder = self.place.split(":", 2)[1:]
            match = next((row for row in self.core.sources() if str(row["id"]) == source), None)
            count = self.core.search_page(source_id=int(source), folder=folder or None, limit=1)["total"] if match else 0
            if count:
                parent = os.path.dirname(folder)
                title = os.path.basename(folder) or Path(match["path"]).name or match["path"]
                up = f"up:folder:{source}:{parent}" if parent else "up:all"
                inside = self.core.subfolders(int(source), folder)
                return [(up, t("Up one level"), "back", None), (self.place, title, "folder", count)] + [
                    (f"folder:{row['source_id']}:{row['folder']}", row["name"], "folder", row["count"]) for row in inside]
        return [(f"folder:{row['source_id']}:{row['folder']}", row["name"], "folder", row["count"]) for row in self.core.folders()]

    def fill_nav(self, layout, rows):
        """Types and folders come and go with the files, so these rows are rebuilt to match."""
        wanted = [row[:2] for row in rows]
        current = [(widget.place, widget.title) for widget in (layout.itemAt(index).widget() for index in range(layout.count()))]
        if wanted == current:
            return
        for place, _ in current:
            del self.nav_buttons[place]
        clear_layout(layout)
        for place, title, glyph, _ in rows:
            self.add_nav(layout, place, title, glyph)
            row = self.nav_buttons[place]
            row.place = place
            if place.startswith("collection:"):
                row.setContextMenuPolicy(Qt.CustomContextMenu)
                row.customContextMenuRequested.connect(lambda position, p=place, b=row: popup(self.collection_menu(int(p[11:]), b.title), b.mapToGlobal(position)))

    def select_place(self, place):
        self.save_tags()
        self.place = place.removeprefix("up:")
        self.refresh()
        self.roo_soon()

    def ask_name(self, title, name=""):
        text, accepted = QInputDialog.getText(self, title, t("Collection name"), text=name)
        return text if accepted else None

    def new_collection(self, file_ids=()):
        name = self.ask_name(t("New collection"))
        if name is None:
            return None
        try:
            collection = self.core.create_collection(name)
        except ValueError as exc:
            QMessageBox.information(self, t("New collection"), t(str(exc)))
            return None
        self.core.collect(collection, file_ids)
        if file_ids:
            self.refresh_stats()
            self.confirm(t("Added {files} to {name}", files=file_count(len(file_ids)), name=name.strip()), 4)
        else:
            self.select_place(f"collection:{collection}")
        return collection

    def collect_files(self, collection, file_ids, name):
        self.core.collect(collection, file_ids)
        self.refresh_stats()
        self.confirm(t("Added {files} to {name}", files=file_count(len(file_ids)), name=name), 4)

    def collection_choices(self, menu, file_ids, members=()):
        """One entry per collection, then a way to start a new one."""
        for collection in self.core.collections():
            if collection["id"] in members:
                choice = menu.addAction(literal(collection["name"]), lambda c=collection: self.leave_collection(c["id"], file_ids[0]))
                choice.setCheckable(True)
                choice.setChecked(True)
            else:
                menu.addAction(literal(collection["name"]), lambda c=collection: self.collect_files(c["id"], file_ids, c["name"]))
        if self.core.collections():
            menu.addSeparator()
        menu.addAction(t("New collection"), lambda: self.new_collection(file_ids))

    def leave_collection(self, collection, file_id):
        self.core.uncollect(collection, file_id)
        self.refresh()

    def show_collect_menu(self):
        if self.selected_id:
            menu = QMenu(self)
            self.collection_choices(menu, [self.selected_id], self.core.collections_of(self.selected_id))
            popup(menu, QCursor.pos())

    def collect_results(self):
        rows = self.core.search_page(**self.search_args, limit=MAX_COLLECTED_AT_ONCE)["rows"]
        menu = QMenu(self)
        self.collection_choices(menu, [row["id"] for row in rows])
        popup(menu, QCursor.pos())

    def collection_menu(self, collection, name):
        menu = QMenu(self)
        menu.addAction(t("Rename"), lambda: self.rename_collection(collection, name))
        menu.addAction(t("Export list"), lambda: self.export_collection(collection, name))
        menu.addSeparator()
        menu.addAction(t("Delete collection"), lambda: self.delete_collection(collection, name))
        return menu

    def rename_collection(self, collection, name):
        wanted = self.ask_name(t("Rename"), name)
        if wanted is None:
            return
        try:
            self.core.rename_collection(collection, wanted)
        except ValueError as exc:
            QMessageBox.information(self, t("Rename"), t(str(exc)))
            return
        self.refresh()

    def export_collection(self, collection, name):
        path, _ = QFileDialog.getSaveFileName(self, t("Export list"), f"{name}.csv", "CSV (*.csv)")
        if path:
            try:
                self.show_status(t("Exported {files}", files=file_count(self.core.export_collection(collection, path))), 5)
            except OSError as exc:  # Most often the list is open in Excel.
                QMessageBox.warning(self, t("Could not export"), as_plain(exc))

    def delete_collection(self, collection, name):
        asked = t('Delete "{name}"? Your files stay where they are.', name=name)
        if QMessageBox.question(self, t("Delete collection"), as_plain(asked)) == QMessageBox.Yes:
            self.core.delete_collection(collection)
            self.refresh()

    def missing_chat_folders(self):
        """Chat apps' file folders on this computer that are not in the archive yet."""
        if self.demo or self.config.get("chat_tip_done"):
            return []
        added = [os.path.normcase(os.path.normpath(source["path"])) for source in self.core.sources()]
        return [folder for folder in chat_folders()
                if not any(os.path.normcase(os.path.normpath(str(folder["path"]))).startswith(root) for root in added)]

    def next_tip(self):
        """One suggestion at a time, each offered once, when it has just become useful."""
        if self.core.sources():
            chats = self.missing_chat_folders()
            if chats:
                apps = t(" / ").join(dict.fromkeys(t(folder["app"]) for folder in chats))
                return "chat", t("Found the folder where {apps} keeps files you receive. Add it, so they can be found too?", apps=apps), t("Add it"), ""
        if not self.config.get("words_tip_done") and ocr.available():
            word = example_word(self.core.ocr_texts())
            if word and self.core.search_page(word, limit=1)["total"]:
                return "words", t('Words in your photos can be searched now. Try "{word}".', word=word), t("Try it"), word
        if self.hotkey and self.hotkey.active and AUTOSTART_AVAILABLE and not self.demo and self.used_total \
                and not self.config.get("autostart_asked") and not autostart_enabled():
            key = key_label(self.config.get("hotkey", DEFAULT_HOTKEY))
            return "autostart", t("Start when you sign in, so {key} is always ready?", key=key), t("Start when I sign in"), ""
        return None

    def refresh_tip(self):
        tip = self.next_tip()
        self.tip.setVisible(tip is not None and not self.on_own_page())
        if tip:
            self.tip_id, text, action, self.tip_word = tip
            self.tip_text.setText(text)
            self.tip_action.setText(action)

    def accept_tip(self):
        tip, word = self.tip_id, self.tip_word
        chats = self.missing_chat_folders() if tip == "chat" else []
        self.dismiss_tip()
        if tip == "words":
            self.search.setText(word)
        elif tip == "autostart":
            set_autostart(True, autostart_command(BASE / "desktop_app.py"))
        elif tip == "chat":
            for folder in chats:
                try:
                    self.core.add_source(str(folder["path"]))
                except (ValueError, OSError, RuntimeError):
                    pass
            self.refresh_stats()
            self.start_scan()

    def dismiss_tip(self):
        self.save_setting({"words": "words_tip_done", "chat": "chat_tip_done"}.get(self.tip_id, "autostart_asked"), True)
        self.refresh_tip()

    def load_page(self, offset):
        return load_results(self.core, self.search_args, offset)

    def matches(self, **changes):
        return self.core.search_page(**{**self.search_args, **changes}, limit=1)["total"]

    def has_filters(self):
        return bool(self.period.currentIndex() or self.place != "all")

    def start_with_folders(self):
        chosen = [box.property("path") for box in self.starter_boxes if box.isChecked()]
        if not chosen:
            self.add_source()
            return
        problems = []
        for path in chosen:
            try:
                self.core.add_source(path)
            except (ValueError, OSError, RuntimeError) as exc:
                problems.append(t(str(exc)))
        if len(problems) == len(chosen):
            QMessageBox.warning(self, t("Could not add folder"), as_plain(problems[0]))
            return
        self.refresh_stats()
        self.start_scan()

    def show_starter(self, folders):
        wanted = [path for _, path in folders]
        if wanted != [box.property("path") for box in self.starter_boxes]:
            clear_layout(self.starter_list)
            self.starter_boxes = []
            for title, path in folders:
                box = QCheckBox(literal(f"{t(title)}   {path}"))
                box.setProperty("path", path)
                box.setChecked(True)
                self.starter_list.addWidget(box)
                self.starter_boxes.append(box)
        self.starter.setVisible(bool(folders))
        self.empty_other.setVisible(bool(folders))

    def place_filters(self, parsed):
        """What the place chosen in the sidebar means as search arguments."""
        place = self.place
        period = "Last 7 days" if place == "recent" else self.period.currentData()
        kind = place[5:] if place.startswith("type:") else "All"
        filters = resolve_filters(parsed, kind, period)
        if kind == "Other":
            other = {ext for ext in self.core.ext_counts() if file_group(ext) == "Other"}
            filters["exts"] = sorted(other & set(filters["exts"]) if filters["exts"] is not None else other)
        if place.startswith("folder:"):
            source, folder = place.split(":", 2)[1:]
            filters.update(source_id=int(source), folder=folder or None)
        if place.startswith("collection:"):
            filters["collection"] = int(place[11:])
        return {"view": place if place in ("favorites", "used") else "all", **filters}

    def place_title(self):
        place = self.place
        if place == "all" and self.view_mode == "fan" and self.used_total:
            return t("Pick up where you left off")
        titles = {"all": "Recent files", "used": "Recently used", "recent": "Last 7 days", "favorites": "Favorites"}
        if place in titles:
            return t(titles[place])
        return t(place[5:]) if place.startswith("type:") else self.nav_buttons[place].title if place in self.nav_buttons else ""

    def home_rows(self):
        """What the deck opens on: recent use in the middle, new arrivals around it."""
        used = load_results(self.core, {**self.search_args, "view": "used", "sort": "used", "relevance": False}, limit=HOME_USED)["rows"]
        known = {row["id"] for row in used}
        fresh = [row for row in self.rows if row["id"] not in known]
        return center_out((used + fresh)[:HOME_FILES])

    def mark_used(self, file_id):
        self.core.mark_used(file_id)
        self.home_stale = True

    def load_more(self, offset):
        return self.load_page(offset)["rows"]

    def on_own_page(self):
        """The links map, the module library or a module: pages with their own layout rather than a file view."""
        return self.place in ("links", "library") or self.place.startswith("study:")

    def refresh_results(self, *args):
        query = self.search.text().strip()
        if self.place in ("links", "library") or self.place.startswith("study:"):
            if not query:
                self.filter_row.hide()
                self.chip_row.hide()
                self.home_hint.hide()
                self.pending_note.hide()
                if self.place == "links":
                    self.show_map()
                elif self.place == "library":
                    self.show_library()
                else:
                    self.show_study(self.place[6:])
                return
            self.place = "all"  # Searching means looking through everything.
            self.refresh_stats()
        self.filter_row.show()
        parsed = parse_query(query)
        sort = self.sort.currentData()
        previous = self.search_args
        self.search_args = {
            "query": parsed["text"], "sort": "used" if self.place == "used" and sort == "recent" else sort,
            "relevance": sort == "recent", **self.place_filters(parsed),
        }
        page = self.load_page(0)
        shown_before = {row["id"] for row in self.rows[:40]}
        self.replaced_query = related_search(self.core, self.search_args, parsed["text"]) if parsed["text"] and not page["total"] else None
        if self.replaced_query:
            self.search_args["query"] = self.replaced_query
            page = self.load_page(0)
        self.rows = page["rows"]
        total = page["total"]
        self.model.replace(self.rows, total)
        self.home_stale = False
        at_home = self.place == "all" and not query and not self.has_filters() and sort == "recent"
        visible = self.home_rows() if at_home else self.rows[:HOME_FILES]
        self.deck.set_files(visible)
        focus_row = next((r for r in visible if r["id"] == self.selected_id), None)
        if focus_row is None and visible:
            focus_row = visible[len(visible) // 2]
        if focus_row:
            self.deck.set_selected(focus_row["id"])
        self.update_deck_caption(focus_row)
        self.fill_home_hint(at_home)
        self.fill_fresh(at_home and self.view_mode == "fan")
        self.section_title.setText(t("Results") if query else self.place_title())
        self.result_count.setText(file_count(total))
        first_run = not self.rows and (not self.core.sources() or (self.scanning and not self.scan_automatic and not query))
        self.section_title.setVisible(not first_run)
        self.result_count.setVisible(not first_run)
        self.update_chips(query, parsed)
        active = self.period.currentIndex() != 0
        if self.period.property("active") != active:
            self.period.setProperty("active", active)
            repolish(self.period)
        # The empty state has its own button for this.
        self.clear_filters.setVisible(bool(self.rows) and bool(query or self.has_filters()))
        self.collect_all.setVisible(bool(self.rows) and bool(query or self.has_filters()) and not self.place.startswith("collection:"))
        if not self.rows:
            self.show_empty(query, parsed)
            self.pages.setCurrentWidget(self.empty)
        else:
            self.pages.setCurrentIndex({"fan": 0, "grid": 1, "list": 2}[self.view_mode])
            if self.search_args != previous and self.view_mode in ("grid", "list"):
                view = self.grid if self.view_mode == "grid" else self.list
                view.itemDelegate().reveal.start(shown_before)
        if self.selected_id and self.selected_id not in {r["id"] for r in self.rows} and (len(self.rows) >= total or self.search_args != previous):
            self.close_details()
        note = self.pending_text() if self.rows else ""
        self.pending_note.setText(note)
        self.pending_note.setVisible(bool(note))

    def show_empty(self, query, parsed):
        """Says what actually happened, and offers the one step most likely to help."""
        has_sources = bool(self.core.sources())
        reading = self.scanning and not self.scan_automatic
        filtered = self.has_filters()
        clear_layout(self.suggestions)
        folders = suggested_folders() if not has_sources else []
        self.show_starter(folders)
        if not has_sources:
            title, hint = t("Start with a folder"), t("Files stay where they are. You can also keep a copy, and change that at any time.")
            action = t("Start with these folders") if folders else t("Add folder")
        elif self.place.startswith("collection:") and not query:
            title, hint, action = t("This collection is empty"), t("Right-click a file to add it, or search and add all the results."), None
        elif query and self.pending_reads()["any"]:
            # Not "nothing found": what they want may be among the files not read yet.
            pending = self.pending_reads()
            title, hint = t("Not read yet"), self.pending_text()
            action = t("Read now") if pending["files"] and not self.scanning else None
            self.pending_query = True
        elif query or filtered:
            title = t('Nothing found for "{query}"', query=query) if query else t("Nothing found")
            without = self.matches(view="all", source_id=None, folder=None, collection=None, **resolve_filters(parsed)) if filtered else 0
            if reading:
                hint = t("Still reading your files, so more may appear.")
            elif without:
                hint = t("Without these filters: {files}", files=file_count(without))
            elif filtered:
                hint = t("Try a shorter keyword, or look in all files.")
            else:
                hint = t("Photos are found by the words in them, their name or date, not by what they show.") if ocr.available() else t("Photos and scanned pages are found by name or date, not by what is in them.")
            action = t("Clear filters") if filtered else t("Clear search")
            words = parsed["text"].split()
            for word, count in ((word, self.matches(query=word)) for word in (words if len(words) > 1 else ())):
                if count:
                    self.suggestions.addWidget(button(f"{word}  ·  {file_count(count)}", lambda checked=False, w=word: self.search.setText(w), None, "recentQuery"))
        elif reading:
            title, hint, action = t("Reading your files"), t("The first ones appear here in a moment. You can start searching now."), None
        else:
            title, hint, action = t("No files here yet"), t("Add another folder, or press Update after adding files."), t("Add folder")
        self.suggestions.insertStretch(0)
        self.suggestions.addStretch()
        self.suggestion_row.setVisible(self.suggestions.count() > 2)
        self.ghost_deck.setVisible(not folders and (not has_sources or (reading and not query)))
        self.empty_title.setText(title)
        self.empty_hint.setText(hint)
        self.empty_adds_folder = action == t("Add folder")
        self.empty_action.setVisible(action is not None)
        self.empty_action.setText(action or "")
        self.empty_action.setObjectName("primary" if self.empty_adds_folder or folders or action == t("Read now") else "button")
        self.empty_action.setIcon(icon("plus", theme.ON_ACCENT, 16) if self.empty_adds_folder else QIcon())
        repolish(self.empty_action)

    def update_chips(self, query, parsed):
        clear_layout(self.query_chips)
        chips = parsed.get("labels", [])
        history = self.config.get("queries", [])
        if self.replaced_query:
            self.query_chips.addWidget(label(t('No results for "{query}". Showing "{other}" instead.', query=parsed["text"], other=self.replaced_query), "caption"))
        if chips:
            for text in chips:
                self.query_chips.addWidget(label(condition_label(text), "chip"))
        elif not query and history:
            self.query_chips.addWidget(label(t("Recent searches"), "caption"))
            for text in history[:3]:
                self.query_chips.addWidget(button(text, lambda checked=False, q=text: self.search.setText(q), None, "recentQuery"))
        self.query_chips.addStretch()
        self.chip_row.setVisible(bool(chips or self.replaced_query) or (not query and bool(history)))

    def set_view(self, mode):
        self.view_mode = mode
        self.view_before_search = None
        self.view_buttons[mode].setChecked(True)
        self.refresh_results()

    def toggle_deck_layout(self):
        line = self.deck_mode.text() == t("Spread out")
        self.deck.set_layout_mode("line" if line else "fan")
        self.deck_mode.setText(t("Fan out") if line else t("Spread out"))

    def set_reduced_motion(self, checked):
        self.reduced_motion = checked
        fun.set_reduced(checked)
        self.deck.set_reduced_motion(checked)
        self.map.set_reduced_motion(checked)
        if self.assistant:
            self.assistant.reduced_motion = checked
        self.config["reduced_motion"] = checked
        self.save_config()

    def reset_filters(self):
        self.place = "all"
        self.search.clear()
        self.period.setCurrentIndex(0)
        self.refresh()

    def empty_clicked(self):
        if self.empty_action.text() == t("Read now"):
            self.read_now()
        elif self.starter_boxes and self.starter.isVisibleTo(self.empty):
            self.start_with_folders()
        elif self.empty_adds_folder:
            self.add_source()
        elif self.has_filters() and self.search.text().strip():
            self.place = "all"
            self.period.setCurrentIndex(0)
            self.refresh()
        else:
            self.reset_filters()

    def select_file(self, file_id):
        if file_id != self.selected_id:
            self.save_tags()
        row = self.core.get_file(file_id)
        if not row:
            return
        self.selected_id = file_id
        self.deck.set_selected(file_id)
        self.update_deck_caption(row)
        self.tags_file_id = None
        self.detail_title.setText(row["name"])
        self.detail_meta.setText(f"{kind_text(row)}   {size_text(row['size'])}   {date_text(row['mtime'])}")
        self.set_detail_words(self.favorite_button, t("Favorited") if row.get("favorite") else t("Favorite"))
        displayed = next((r for r in self.rows if r["id"] == file_id), row)
        source = displayed.get("match_source") if displayed.get("match_terms") else None
        self.match_label.setText(t("Found in {place}", place=t(MATCH_LABELS[source])) if source in MATCH_LABELS else "")
        self.match_label.setVisible(bool(self.match_label.text()))
        path = readable_path(row)
        self.update_availability(row, path)
        self.show_versions(row)
        self.show_linked(row)
        self.put_back_button.setVisible(bool(self.core.moved_from(file_id)))
        pix = preview_pixmap(row, 340, 300) if path and (row.get("kind") == "Image" or row.get("ext") == ".pdf") else None
        self.preview_image.setVisible(pix is not None)
        if pix is not None:
            self.preview_image.setPixmap(pix)
        body = row.get("text") or t(row.get("summary") or "")
        self.preview_text.setPlainText(body or t("No text preview for this format. Open the file, or find it again by name and tags."))
        table = read_table(path, row.get("ext")) if path and row.get("ext") in TABLE_EXTS else []
        if table:
            fill_table(self.preview_table, table, displayed.get("match_terms", []))
        self.preview_table.setVisible(bool(table))
        self.preview_text.setVisible(not table and (bool(body) or pix is None))
        self.mark_preview(displayed.get("match_terms", []))
        self.tags_edit.setText(", ".join(row.get("tags", [])))
        self.tags_file_id = file_id
        path_text = row.get("path", "")
        self.detail_path = path_text
        self.path_label.setToolTip(as_plain(path_text))
        arriving = self.details.isHidden()
        self.details.show()
        self.fit_details()  # Put back may have come or gone, and the path is new.
        if arriving:
            fun.slide_in(self.details, 32, theme.MOTION_SLOW)
        if self.splitter.sizes()[1] < 280:
            self.splitter.setSizes([max(400, self.splitter.width() - 345), 345])
        self.show_status("")
        if self.place == "links":
            self.point_map_at(file_id)

    def show_versions(self, row):
        family = self.core.versions(row.get("version_key"))
        clear_layout(self.versions)
        others = [item for item in family if item["id"] != row["id"]]
        self.version_panel.setVisible(bool(others))
        if not others:
            return
        self.versions.addWidget(label(t("Other versions"), "caption"))
        for item in others[:MAX_VERSIONS_SHOWN]:
            tag = "  ·  " + t("Latest") if item["id"] == family[0]["id"] else ""
            name = self.path_label.fontMetrics().elidedText(item["name"], Qt.ElideMiddle, 200)
            choice = button(f"{name}  {date_text(item['mtime'])}{tag}", lambda checked=False, i=item["id"]: self.select_file(i), None, "quiet")
            choice.setStyleSheet("text-align:left;")
            self.versions.addWidget(choice)

    def update_availability(self, row, path):
        message = ""
        if row.get("missing"):
            message = t("Not at its original location")
            if path and str(path) != row.get("path"):
                message += "  ·  " + t("A saved copy is available")
        elif path is None:
            message = t("File unavailable")
        self.availability.setText(message)
        self.availability.setVisible(bool(message))

    def mark_preview(self, terms, scroll=True):
        """Highlight every match, and scroll to the first."""
        self.preview_terms = list(terms)
        document = self.preview_text.document()
        marker = QTextCharFormat()
        marker.setBackground(QColor(theme.MARK_BG))
        marker.setForeground(QColor(theme.ACCENT))
        selections = []
        first = None
        for term in terms:
            cursor = QTextCursor(document)
            while len(selections) < 300:
                cursor = document.find(term, cursor)
                if cursor.isNull():
                    break
                selection = QTextEdit.ExtraSelection()
                selection.cursor = cursor
                selection.format = marker
                selections.append(selection)
                if first is None or cursor.position() < first.position():
                    first = QTextCursor(cursor)
        self.preview_text.setExtraSelections(selections)
        if first is not None and scroll:
            first.clearSelection()
            self.preview_text.setTextCursor(first)
            self.preview_text.ensureCursorVisible()

    def update_deck_caption(self, row):
        self.deck_focus_id = row["id"] if row else None
        self.deck_focus_name = row["name"] if row else ""
        if row and row.get("last_used"):
            self.deck_focus_meta.setText(f"{kind_text(row)}   {t('Used {date}', date=date_text(row['last_used']))}")
        else:
            self.deck_focus_meta.setText(f"{kind_text(row)}   {date_text(row.get('mtime'))}" if row else "")
        self.select_bar.setVisible(bool(row))
        self.elide_deck_caption()

    def elide_deck_caption(self):
        name = getattr(self, "deck_focus_name", "")
        room = max(80, self.deck_focus_label.width())
        self.deck_focus_label.setText(self.deck_focus_label.fontMetrics().elidedText(name, Qt.ElideMiddle, room))
        self.deck_focus_label.setToolTip(name if self.deck_focus_label.text() != name else "")

    def fit_fan_page(self):
        """New arrivals only when the deck keeps enough room to be a deck."""
        page = getattr(self, "fan_page", None)
        if page is None:
            return
        wanted = bool(self.fresh_rows)
        room = page.height() >= FRESH_MIN_PAGE
        if self.fresh.isVisibleTo(page) != (wanted and room):
            self.fresh.setVisible(wanted and room)
        QTimer.singleShot(0, self, self.elide_deck_caption)

    def fill_fresh(self, at_home):
        """The newest few files of the past week, as tiles, with where each came from."""
        rows = []
        if at_home:
            filters = resolve_filters({}, "All", "Last 7 days")
            try:
                rows = load_results(self.core, {**self.search_args, **filters, "sort": "recent", "relevance": False}, limit=FRESH_TILES)["rows"]
            except Exception:
                traceback.print_exc()
        self.fresh_rows = rows
        while self.fresh_row.count():
            item = self.fresh_row.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.fresh_tiles = []
        for row in rows:
            tile = QPushButton()
            tile.setObjectName("freshTile")
            tile.setCursor(Qt.PointingHandCursor)
            tile.setMinimumHeight(60)
            tile.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            inner = QHBoxLayout(tile)
            inner.setContentsMargins(12, 8, 12, 8)
            inner.setSpacing(10)
            glyph = QLabel()
            glyph.setPixmap(icon(file_glyph(row), theme.ACCENT, 20).pixmap(20, 20))
            glyph.setAttribute(Qt.WA_TransparentForMouseEvents)
            inner.addWidget(glyph, 0, Qt.AlignVCenter)
            words = QVBoxLayout()
            words.setSpacing(1)
            name = ElidingLabel(row["name"], "freshName")
            words.addWidget(name)
            words.addWidget(ElidingLabel(f"{arrival_source(row)} · {date_text(row.get('mtime'))}", "caption"))
            inner.addLayout(words, 1)
            tile.setToolTip(row["name"])
            tile.clicked.connect(lambda checked=False, file_id=row["id"]: self.pick_fresh(file_id))
            self.fresh_row.addWidget(tile, 1)
            self.fresh_tiles.append(tile)
        add = QPushButton(t("Add a folder and new files show up here"))
        add.setObjectName("freshAdd")
        add.setCursor(Qt.PointingHandCursor)
        add.setMinimumHeight(60)
        add.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        add.clicked.connect(lambda checked=False: self.add_source())
        self.fresh_row.addWidget(add, 1)
        for tile in self.fresh_tiles + [add]:
            tile.show()
        self.fit_fan_page()

    def pick_fresh(self, file_id):
        """A tile picks its file in the deck when it is there, and shows its details either way."""
        if file_id in {tile.file_id for tile in self.deck._tiles}:
            self.deck.set_selected(file_id)
        self.select_file(file_id)

    def fill_home_hint(self, at_home):
        """A turned-on module with something due puts one line above the files: the reason to open it today."""
        found = None
        if at_home:
            for key in self.enabled_modules():
                try:
                    ask = getattr(importlib.import_module(f"study_{key}"), "home_hint", None)
                    found = ask(self.core) if callable(ask) else None
                except Exception:
                    traceback.print_exc()
                    found = None
                if found:
                    break
        self.home_hint_key = found["key"] if found else None
        if found:
            wording, values = found["pill"]
            self.home_hint_pill.setText(t(wording, **values))
            wording, values = found["line"]
            self.home_hint_text.setText(t(wording, **{name: t(value) if isinstance(value, str) else value for name, value in values.items()}))
        self.home_hint.setVisible(bool(found))

    def open_home_hint(self):
        if self.home_hint_key:
            self.select_place(f"study:{self.home_hint_key}")

    def close_details(self):
        self.save_tags()
        self.details.hide()
        self.selected_id = None
        self.tags_file_id = None

    def show_status(self, text, seconds=0, check=False):
        """A message that passes (seconds given) is a toast; one that lasts, such as progress, stays as a line below."""
        self.status_timer.stop()
        if text and seconds:
            self.status.hide()
            fun.toast(self.main_area, text, seconds, check)
        else:
            self.status.setText(text)
            self.status.setVisible(bool(text))
        if seconds:
            self.status_timer.start(seconds * 1000)

    def confirm(self, text, seconds=3):
        """Something just worked: a toast with a check mark."""
        self.show_status(text, seconds, check=True)

    def save_tags(self):
        if getattr(self, "tags_file_id", None):
            row = self.core.get_file(self.tags_file_id)
            if row:
                tags = [x.strip() for x in self.tags_edit.text().replace("，", ",").split(",") if x.strip()]
                if tags != row.get("tags", []):
                    self.core.set_tags(self.tags_file_id, tags)
                    self.show_status(t("Tags saved"))

    def edit_metadata(self):
        if not self.selected_id:
            return
        file_id = self.selected_id
        row = self.core.get_file(file_id)
        dialog = QDialog(self)
        dialog.setWindowTitle(t("Tags"))
        dialog.setMinimumWidth(440)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22, 22, 22, 18)
        layout.setSpacing(10)
        title = label(row["name"], "detailTitle")
        title.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(label(t("Tags stay with the file when it changes, and can be searched."), "hint"))
        layout.addSpacing(4)
        layout.addWidget(label(t("Tags, separated by commas"), "caption"))
        tags = QLineEdit(", ".join(row.get("tags", [])))
        tags.setPlaceholderText(t("Projects, topics, or your own clues"))
        layout.addWidget(tags)
        actions = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        actions.button(QDialogButtonBox.Save).setText(t("Save"))
        actions.button(QDialogButtonBox.Cancel).setText(t("Cancel"))
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        layout.addWidget(actions)
        accepted = dialog.exec() == QDialog.Accepted
        text = tags.text()
        dialog.deleteLater()
        if accepted:
            self.core.set_tags(file_id, text)
            self.tags_file_id = None
            self.select_file(file_id)
            self.refresh_stats()
            self.refresh_results()
            self.show_status(t("Tags saved"))

    def toggle_favorite(self):
        if self.selected_id:
            row = self.core.get_file(self.selected_id)
            self.core.set_favorite(self.selected_id, not row["favorite"])
            self.select_file(self.selected_id)
            self.refresh_stats()
            self.refresh_in_place()

    def open_preview(self):
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QTextEdit)) or not self.selected_id:
            return
        row = self.core.get_file(self.selected_id)
        dialog = QDialog(self)
        dialog.setWindowTitle(row["name"])
        dialog.resize(840, 760)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.addWidget(label(row["name"], "detailTitle"))
        pages = self.preview_pages(row)
        sheet = read_table(readable_path(row), row.get("ext")) if not pages and readable_path(row) and row.get("ext") in TABLE_EXTS else []
        if sheet:
            pages = table_widget(sheet)
        if pages:
            layout.addWidget(pages, 3)
        if len(sheet) >= MAX_PREVIEW_ROWS:
            layout.addWidget(label(t("Showing the first {rows} rows", rows=MAX_PREVIEW_ROWS), "caption"))
        text = QTextEdit()
        text.setReadOnly(True)
        text.setPlainText(row.get("text") or t(row.get("summary") or "") or t("No text preview for this format. Open the file, or find it again by name and tags."))
        text.setVisible(not sheet and (not pages or bool(row.get("text"))))
        layout.addWidget(text, 1)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button(t("Open"), lambda: self.open_file(row["id"]), "external", "primary"))
        actions.addWidget(button(t("Close preview"), dialog.accept))
        layout.addLayout(actions)
        dialog.exec()
        dialog.deleteLater()  # It holds rendered pages.

    def preview_pages(self, row):
        """The file as it looks: PDF pages to scroll through, or the photo."""
        path = readable_path(row)
        if not path or not (row.get("kind") == "Image" or row.get("ext") == ".pdf"):
            return None
        holder = QWidget()
        holder.setObjectName("content")
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        ratio = self.devicePixelRatioF()
        if row.get("ext") == ".pdf":
            total = page_count(path)
            for index in range(min(total, PREVIEW_PAGES)):
                image = render_page(path, index, round(760 * ratio))
                if not image.isNull():
                    image.setDevicePixelRatio(ratio)
                    page = QLabel()
                    page.setPixmap(QPixmap.fromImage(image))
                    column.addWidget(page, 0, Qt.AlignHCenter)
            if total > PREVIEW_PAGES:
                column.addWidget(label(t("Showing the first {shown} of {total} pages", shown=PREVIEW_PAGES, total=total), "caption"), 0, Qt.AlignHCenter)
        else:
            photo = preview_pixmap(row, 780, 620)
            if photo:
                page = QLabel()
                page.setPixmap(photo)
                column.addWidget(page, 0, Qt.AlignHCenter)
        if not column.count():
            return None
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(holder)
        return scroll

    def open_file(self, file_id=None):
        file_id = file_id if isinstance(file_id, int) and not isinstance(file_id, bool) else self.selected_id
        row = self.core.get_file(file_id) if file_id else None
        if not row:
            return
        path = readable_path(row)
        if not path:
            QMessageBox.information(self, t("File unavailable"), t("Connect the disk that holds this file. Cloud placeholders are not downloaded automatically. A saved copy is used when there is one."))
            return
        if path.suffix.lower() in LAUNCHING_EXTS:
            self.reveal_file(row["id"])
            self.show_status(t("Scripts and apps are shown in their folder instead of being run."))
            return
        self.mark_used(row["id"])
        try:
            open_with_default(path)
        except (OSError, subprocess.SubprocessError) as exc:
            QMessageBox.warning(self, t("Could not open"), as_plain(exc))

    def reveal_file(self, file_id=None):
        file_id = file_id if isinstance(file_id, int) and not isinstance(file_id, bool) else self.selected_id
        row = self.core.get_file(file_id) if file_id else None
        path = readable_path(row) if row else None
        if path:
            self.mark_used(row["id"])
            show_in_folder(path)
        else:
            QMessageBox.information(self, t("Location unavailable"), t("Connect the disk that holds this file."))

    def list_menu(self, view, position):
        index = view.indexAt(position)
        row = index.data(Qt.UserRole)
        if not row:
            return
        picked = [item.data(Qt.UserRole) for item in view.selectionModel().selectedIndexes()]
        where = view.viewport().mapToGlobal(position)
        if len(picked) > 1 and view.selectionModel().isSelected(index):
            popup(self.many_menu(picked), where)
        else:
            self.show_file_menu(row["id"], where)

    def many_menu(self, rows):
        ids = [row["id"] for row in rows]
        menu = QMenu(self)
        menu.addAction(t("Link these {files}", files=file_count(len(ids))), lambda: self.tie(ids))
        menu.addAction(t("Copy these {files}", files=file_count(len(ids))), lambda: self.copy_rows(rows))
        self.collection_choices(menu.addMenu(t("Add to collection")), ids, set())
        return menu

    def file_menu(self, file_id):
        self.select_file(file_id)
        row = self.core.get_file(file_id)
        menu = QMenu(self)
        menu.addAction(t("Open"), lambda: self.open_file(file_id))
        menu.addAction(t("Copy file"), lambda: self.copy_file(file_id))
        if row.get("text"):
            menu.addAction(t("Copy text"), lambda: self.copy_text(file_id))
        menu.addAction(t("Show in folder"), lambda: self.reveal_file(file_id))
        menu.addAction(t("Copy path"), self.copy_path)
        menu.addSeparator()
        menu.addAction(t("Favorited") if row.get("favorite") else t("Favorite"), self.toggle_favorite)
        menu.addAction(t("Tags"), self.edit_metadata)
        self.collection_choices(menu.addMenu(t("Add to collection")), [file_id], self.core.collections_of(file_id))
        if self.place.startswith("collection:"):
            menu.addAction(t("Remove from this collection"), lambda: self.leave_collection(int(self.place[11:]), file_id))
        menu.addSeparator()
        menu.addAction(t("Link a file"), lambda: self.link_files(file_id))
        if self.core.links_of(file_id):
            menu.addAction(t("Remove all its links"), lambda: self.untie_all(file_id))
        if self.core.moved_from(file_id):
            menu.addAction(t("Put back"), lambda: self.put_back(file_id))
        return menu

    def put_back(self, file_id=None):
        file_id = file_id if isinstance(file_id, int) and not isinstance(file_id, bool) else self.selected_id
        try:
            self.core.move_back(file_id)
        except (ValueError, OSError) as exc:
            QMessageBox.information(self, t("Put back"), t(str(exc)))
            return
        self.refresh()
        self.select_file(file_id)
        self.show_status(t("Back in its original folder"), 5)

    def show_file_menu(self, file_id, position):
        popup(self.file_menu(file_id), position)

    def copy_file(self, file_id=None):
        file_id = file_id if isinstance(file_id, int) and not isinstance(file_id, bool) else self.selected_id
        row = self.core.get_file(file_id) if file_id else None
        if not row:
            return False
        mime = file_mime([row])
        if not mime:
            self.show_status(t("File unavailable"))
            return False
        QApplication.clipboard().setMimeData(mime)
        self.mark_used(row["id"])
        self.confirm(t("Copied \u00b7 paste it into a chat"), 4)
        return True

    def copy_text(self, file_id=None):
        """Just the words: a quote from a PDF, or what a screenshot said."""
        row = self.core.get_file(file_id or self.selected_id) if file_id or self.selected_id else None
        if not row or not row.get("text"):
            return False
        QApplication.clipboard().setText(row["text"])
        self.mark_used(row["id"])
        self.confirm(t("Text copied"), 4)
        return True

    def confirm_copied(self, file_id):
        row = self.core.get_file(file_id)
        if self.island and row and not user_is_busy():
            self.island.present(row["name"], t("Copied. Ready to paste."), seconds=2)

    def announce_arrivals(self, file_ids):
        """Only when it is news: not to someone already here, or in a game or presentation.

        A folder that keeps filling, such as a download of hundreds of files, gets one
        note and then at most one more every ARRIVAL_QUIET_SECONDS, with the count.
        """
        if not self.island or not file_ids or not self.config.get("island", True):
            return
        self.pending_arrivals += list(file_ids)
        wait = self.last_arrival_note + ARRIVAL_QUIET_SECONDS - time.time()
        if wait > 0:
            if not self.arrival_timer.isActive():
                self.arrival_timer.start(int(wait * 1000))
            return
        self.flush_arrivals()

    def flush_arrivals(self):
        file_ids, self.pending_arrivals = self.pending_arrivals, []
        if not file_ids or self.isActiveWindow() or user_is_busy():
            return
        self.last_arrival_note = time.time()
        rows = [row for row in map(self.core.get_file, file_ids[-50:]) if row and not is_noise(row["relative_path"])]
        if rows:
            count = len(rows) + max(0, len(file_ids) - 50)
            detail = t("{count} new files", count=count) if count > 1 else t("New file")
            self.island.present(rows[-1]["name"], detail, rows[-1]["id"])

    def drag_file(self, file_id):
        row = self.core.get_file(file_id)
        mime = file_mime([row]) if row else None
        if mime:
            self.mark_used(file_id)
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.exec(Qt.CopyAction)

    def copy_path(self):
        row = self.core.get_file(self.selected_id) if self.selected_id else None
        if row:
            QApplication.clipboard().setText(row.get("path", ""))
            self.confirm(t("Path copied"))

    def add_source(self):
        if self.scanning and not self.scan_automatic:
            self.show_status(t("You can add a folder once the update finishes."))
            return
        path = QFileDialog.getExistingDirectory(self, t("Choose a folder"))
        if not path:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(t("Add a folder"))
        dialog.setMinimumWidth(520)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(10)
        layout.addWidget(label(t("How should these files be archived?"), "detailTitle"))
        path_label = label(path, "caption")
        path_label.setWordWrap(True)
        layout.addWidget(path_label)
        layout.addSpacing(6)
        index = QRadioButton(t("Index in place"))
        index.setChecked(True)
        copy = QRadioButton(t("Keep a copy"))
        layout.addWidget(index)
        layout.addWidget(label(t("Keep files where they are and make them searchable. Nothing is copied."), "hint"))
        layout.addWidget(copy)
        layout.addWidget(label(t("Also copy files into the archive. Originals stay put. This uses extra disk space."), "hint"))
        layout.addSpacing(4)
        layout.addWidget(label(t("You can change this later in Sources."), "caption"))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(t("Add and index"))
        buttons.button(QDialogButtonBox.Cancel).setText(t("Cancel"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        accepted = dialog.exec() == QDialog.Accepted
        mode = "copy" if copy.isChecked() else "index"
        dialog.deleteLater()
        if accepted:
            try:
                self.core.add_source(path, mode=mode)
            except (ValueError, OSError, RuntimeError) as exc:
                QMessageBox.warning(self, t("Could not add folder"), t(str(exc)))
                return
            self.refresh_stats()
            self.start_scan()
            self.confirm(t("Added {name} \u00b7 reading its files", name=Path(path).name or path), 4)

    def source_status(self, source):
        if source["status"] == "unavailable":
            return t("Unavailable. Existing records are kept.")
        if source.get("last_error"):
            return t(source["last_error"])
        return t("Updated {when}", when=date_text(source["last_scan"])) if source.get("last_scan") else t("Not updated yet")

    def show_sources(self):
        if self.scanning and not self.scan_automatic:
            self.show_status(t("You can manage sources once the update finishes. Use Stop update to stop it safely."))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(t("Sources"))
        dialog.resize(760, 480)
        self.source_dialog_open = True
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)
        layout.addWidget(label(t("Sources"), "title"))
        layout.addWidget(label(t("Choose how each folder is archived. Original files and saved copies are always kept."), "hint"))
        area = QScrollArea()
        area.setWidgetResizable(True)
        holder = QWidget()
        holder.setObjectName("holder")
        entries = QVBoxLayout(holder)
        entries.setContentsMargins(0, 0, 8, 0)
        entries.setSpacing(6)
        changed = [False]
        for source in self.core.sources():
            line = QFrame()
            line.setObjectName("sourceRow")  # Styled by the app stylesheet, so it follows a switch.
            row = QHBoxLayout(line)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            title = label(source["path"])
            title.setWordWrap(True)
            texts.addWidget(title)
            if source["picks"]:
                texts.addWidget(label(t("Only {files} from this folder", files=file_count(len(json.loads(source["picks"])))), "caption"))
            texts.addWidget(label(self.source_status(source), "warning" if source["status"] == "unavailable" else "caption"))
            row.addLayout(texts, 1)
            readable = QCheckBox(t("Connected tools can read it"))
            readable.setToolTip(t("Turn off for folders with private or confidential work. They stay searchable here."))
            readable.setChecked(source["path"] not in self.config.get("mcp_hidden_sources", []))
            def tools_may_read(checked, path=source["path"]):
                hidden = [value for value in self.config.get("mcp_hidden_sources", []) if value != path]
                self.save_setting("mcp_hidden_sources", hidden if checked else [*hidden, path])
            readable.toggled.connect(tools_may_read)
            row.addWidget(readable)
            mode = QComboBox()
            mode.addItems([t("Index in place"), t("Keep a copy")])
            mode.setCurrentIndex(1 if source["mode"] == "copy" else 0)
            def change_mode(value, sid=source["id"], box=mode):
                try:
                    self.core.set_source_mode(sid, "copy" if value == 1 else "index")
                    changed[0] = True
                except (ValueError, RuntimeError) as exc:
                    QMessageBox.warning(dialog, t("Could not switch"), t(str(exc)))
                    box.setCurrentIndex(1 - value)
            mode.activated.connect(change_mode)
            row.addWidget(mode)
            def remove_source(checked=False, sid=source["id"], widget=line):
                if QMessageBox.question(dialog, t("Remove source"), t("This removes the index for this source only. Original files and saved copies stay. Continue?")) == QMessageBox.Yes:
                    try:
                        self.core.remove_source(sid)
                        widget.hide()
                        changed[0] = True
                    except (ValueError, RuntimeError) as exc:
                        QMessageBox.warning(dialog, t("Could not remove"), t(str(exc)))
            row.addWidget(button(t("Remove"), remove_source, None, "quiet"))
            entries.addWidget(line)
        entries.addStretch()
        area.setWidget(holder)
        layout.addWidget(area, 1)
        location = label(t("Archive location: {path}", path=str(self.core.data_dir)), "caption")
        location.setWordWrap(True)
        layout.addWidget(location)
        end = QHBoxLayout()
        end.addStretch()
        end.addWidget(button(t("Done"), dialog.accept, None, "primary"))
        layout.addLayout(end)
        dialog.exec()
        dialog.deleteLater()
        self.source_dialog_open = False
        self.watch_sources()
        self.refresh()
        if changed[0] and self.core.sources():
            self.start_scan()

    def start_background(self, app):
        """Everything that works with the window closed. Tests and --render stay without it."""
        self.quick = QuickSearch(self)
        self.island = Island(self)
        self.start_assistant()
        self.hotkey = GlobalHotkey(self.quick.toggle)
        app.installNativeEventFilter(self.hotkey)
        key = self.config.get("hotkey", DEFAULT_HOTKEY)
        if not self.hotkey.register(key) and FolderWatcher.available:
            self.show_status(t("{key} is used by another program. Choose another shortcut in Settings.", key=key_label(key)))
        if not self.demo:
            import shortcuts
            shortcuts.ensure(BASE, self.config, self.save_setting, language() == "zh")
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app_icon(), self)
            self.tray.setToolTip(app_name())
            self.tray.activated.connect(self.tray_activated)
            self.build_tray_menu()
            self.tray.show()
            app.setQuitOnLastWindowClosed(False)
        app.commitDataRequest.connect(self.session_ending)
        app.aboutToQuit.connect(self.stop_background)
        self.folders = FolderWatcher(self.folder_changed)
        self.watch_sources()
        if FolderWatcher.available:
            self.watch.start(SAFETY_SCAN_MS)
        self.start_reading()
        if os.name == "nt" and not self.demo:
            self.drive_timer = QTimer(self)
            self.drive_timer.timeout.connect(self.watch_drives)
            self.drive_timer.start(5000)
        # Catches what changed while the app was not running.
        QTimer.singleShot(10000, self.auto_scan)

    def start_reading(self):
        """Reads the words in photos and scans, one file at a time, behind everything else."""
        if not ocr.available() or (self.ocr_thread and self.ocr_thread.is_alive()):
            return
        self.ocr_thread = threading.Thread(target=self.read_waiting_files, args=(self.core,), daemon=True, name="ocr")
        self.ocr_thread.start()

    def read_waiting_files(self, core):
        last_report = 0.0
        skipped = set()  # Unreadable for now, on a disk that is unplugged say. They stay in the queue for next time.
        while not self.ocr_stop.is_set():
            waiting = [row for row in core.ocr_waiting(OCR_BATCH + len(skipped)) if row["id"] not in skipped]
            if not waiting:
                break
            for row in waiting:
                if self.ocr_stop.is_set():
                    return
                if not self.read_one(core, row):
                    skipped.add(row["id"])
                if time.monotonic() - last_report >= 1:
                    last_report = time.monotonic()
                    self.report_reading(core.ocr_remaining())
                time.sleep(OCR_PAUSE_SECONDS)
        self.report_reading(0)

    @staticmethod
    def read_one(core, row):
        """False if it could not be read this time, which is not the same as having no words."""
        path = readable_path(row)
        words = ocr.read_file(path) if path else None
        if words is None:
            return False
        core.save_ocr(row["id"], words)
        return True

    def report_reading(self, remaining):
        try:
            self.signals.reading.emit(remaining)
        except RuntimeError:
            pass  # The window has gone.

    def reading_progress(self, remaining):
        if not remaining and self.hotkey and not self.scanning:
            self.start_managing({"arrived": []})  # Photos just read may be mistakes or invoices worth a word.
        if not remaining and self.search.text().strip() and not self.on_own_page():
            self.refresh_in_place()  # The words just read may be what they searched for.
        if self.scanning:
            return
        if remaining:
            self.show_status(t("Reading the words in photos and scans  ·  {count} left", count=f"{remaining:,}"), 3)
        self.refresh_tip()

    def assistant_folder(self):
        return self.data_root / "assistant"

    def start_assistant(self):
        self.assistant = Assistant(self.assistant_folder(), self.config.get("assistant_size", "medium"), self.reduced_motion)
        self.assistant.clicked.connect(self.roo_clicked)
        self.assistant.dropped.connect(self.organise_drop)
        self.assistant.menu_requested.connect(lambda position: popup(self.assistant_menu(), position))
        self.assistant.moved.connect(lambda position: self.save_setting("assistant_at", [position.x(), position.y()]))
        self.assistant.moved.connect(self.roo_settled)
        self.assistant.plays = self.config.get("assistant_play", True)
        self.assistant.pinned = self.config.get("assistant_pinned", False)
        self.assistant_watch = QTimer(self)
        self.assistant_watch.timeout.connect(self.place_assistant)
        self.assistant_watch.start(3000)
        self.place_assistant()
        self.roo_timer = QTimer(self)
        self.roo_timer.timeout.connect(self.roo_refresh)
        self.roo_timer.start(ROO_EVERY_MS)
        self.roo_after_midnight()
        self.roo_refresh()

    # Roo's hidden cheering ----------------------------------------------------

    def roo_modules(self):
        """The study_<key> logic of each turned-on module, in sidebar order. A broken one is skipped."""
        found = []
        for key in self.enabled_modules():
            try:
                found.append((key, importlib.import_module(f"study_{key}")))
            except Exception:  # A module mid-update must not take Roo down with it.
                traceback.print_exc()
        return found

    def roo_ask(self, name, today=None):
        """What each turned-on module that defines `name` answers today, skipping any that fail."""
        # The time, not just the date, so an exam day can have a line for each session.
        today = today or dt.datetime.now()
        answers = []
        for key, module in self.roo_modules():
            ask = getattr(module, name, None)
            if not callable(ask):
                continue
            try:
                answers.append(ask(self.core, today))
            except Exception:
                traceback.print_exc()
        return answers

    def roo_quiet(self):
        """She keeps her words to herself in a game or presentation, while away, and with reduced motion."""
        return (self.assistant is None or not self.assistant.isVisible() or self.reduced_motion
                or user_is_busy() or time.time() < self.away_until)

    def roo_refresh(self, today=None):
        """Asks the turned-on modules what Roo should wear and say. With none of them on, nothing changes."""
        states = [state for state in self.roo_ask("roo_state", today) if isinstance(state, dict)]
        self.roo_offered = {name for state in states for name in (state.get("props") or ()) if name in ROO_PROPS}
        props = self.roo_offered - ({"hat"} if self.config.get("roo_hat_off") else set())
        if self.assistant is not None:
            self.assistant.set_props(props)
        self.refresh_pin()
        if not states or self.roo_quiet():
            return
        said = dict(self.config.get("roo_said") or {})
        moods = [state.get("mood") for state in states]
        mood = "excited" if "excited" in moods else "happy" if "happy" in moods else "idle"
        for state in states:
            key, text = str(state.get("say_key") or ""), state.get("say")
            if text and key and key not in said:
                self.assistant.say(t(text), 6)
                said[key] = (today or dt.date.today()).isoformat()
                # Only the newest keys are kept; a key is a day or an exam, so old ones never come back.
                self.save_setting("roo_said", dict(sorted(said.items(), key=lambda item: item[1])[-ROO_SAID_KEPT:]))
                break
        if mood != "idle" and self.assistant.mood == "idle":
            self.assistant.set_mood(mood, 3)

    def refresh_pin(self):
        """The pinned goal at the foot of the sidebar, asked again of the turned-on modules."""
        card = getattr(self, "pin_card", None)
        if card is not None:
            card.refresh()
        self.refresh_nav_badges()

    def refresh_nav_badges(self):
        """A module with a deadline puts the days left at the end of its row, in orange: the most urgent thing shows."""
        for key in self.enabled_modules():
            row = self.nav_buttons.get(f"study:{key}")
            if row is None:
                continue
            badge = None
            try:
                ask = getattr(importlib.import_module(f"study_{key}"), "nav_badge", None)
                badge = ask(self.core) if callable(ask) else None
            except Exception:
                traceback.print_exc()
            row.set_badge(t(badge[0], **badge[1]) if badge else None)

    def roo_after_midnight(self):
        """A new day can bring a new countdown line, so she asks again just after midnight."""
        now = dt.datetime.now()
        midnight = dt.datetime.combine(now.date() + dt.timedelta(days=1), dt.time(0, 0, 5))
        QTimer.singleShot(int((midnight - now).total_seconds() * 1000), self, lambda: (self.roo_refresh(), self.roo_after_midnight()))

    def roo_clicked(self):
        """A click can bring a line from a turned-on module, at most every 20 seconds. Otherwise she opens search, as always."""
        now = time.monotonic()
        if now - self.roo_last_line >= ROO_CLICK_GAP and not self.roo_quiet():
            line = next((text for text in self.roo_ask("roo_click_line") if text), None)
            if line:
                self.roo_last_line = now
                self.assistant.say(t(line), 5)
                self.assistant.set_mood("happy", 2)
                return
        self.quick.toggle()

    def roo_celebrate(self, kind):
        """"landed": a golden scroll, fireworks and the hat. "cheer": a quick pom-pom bounce. Skipped in a game or while away."""
        if kind not in ("landed", "cheer") or self.assistant is None or not self.assistant.isVisible():
            return
        if user_is_busy() or time.time() < self.away_until:
            return
        self.assistant.celebrate(kind)

    def roo_portrait(self, height, props=()):
        """Roo standing with these props on a transparent background, for a share card."""
        if self.roo_puppet is None:
            self.roo_puppet = character.Puppet()
        return roo_props.portrait(height, [name for name in props if name in ROO_PROPS], self.roo_puppet)

    def toggle_roo_hat(self):
        self.save_setting("roo_hat_off", not self.config.get("roo_hat_off", False))
        self.roo_refresh()

    def place_assistant(self):
        """On show unless it was turned off, and out of the way during games and presentations."""
        if not self.assistant:
            return
        if not self.config.get("assistant", True) or user_is_busy() or time.time() < self.away_until:
            self.assistant.hide()
            self.assistant.bubble.hide()
        elif not self.assistant.isVisible():
            spot = self.config.get("assistant_at")
            area = QGuiApplication.primaryScreen().availableGeometry()
            start = QPoint(*spot) if spot else QPoint(area.right() - self.assistant.width() - 24, area.bottom() - self.assistant.height() - 24)
            if not any(screen.availableGeometry().contains(start) for screen in QGuiApplication.screens()):
                start = QPoint(area.right() - self.assistant.width() - 24, area.bottom() - self.assistant.height() - 24)
            self.assistant.move(start)
            self.keep_assistant_on_screen()  # Her size follows the screen, so a saved spot may no longer fit her.
            self.roo_home = self.assistant.pos()
            self.assistant.show()
            self.greet()
            self.roo_soon()
        else:
            self.dodge_assistant()  # Every few seconds, in case something moved under her unannounced.

    def greet(self):
        """She bows each time she arrives, and introduces herself the first time."""
        if self.assistant_greeted:
            return
        self.assistant_greeted = True
        self.assistant.set_mood("greeting", 3)
        if not self.config.get("greeted"):
            self.assistant.say(t("Hi! I'm {name}.", name=t("Roo")), 4)
            self.save_setting("greeted", True)

    def assistant_menu(self):
        menu = QMenu(self)
        menu.addAction(t("Search"), lambda: QTimer.singleShot(0, self.quick.toggle))
        menu.addAction(t("Open {name}", name=app_name()), self.show_main)
        menu.addSeparator()
        menu.addAction(t("Change image"), self.choose_assistant_image)
        menu.addAction(t("Use an image for each mood"), self.choose_assistant_images)
        if self.assistant.custom:
            menu.addAction(t("Back to {name}", name=t("Roo")), self.reset_assistant)
        plays = menu.addAction(t("Let {name} play on her own", name=t("Roo")), self.toggle_assistant_play)
        plays.setCheckable(True)
        plays.setChecked(self.assistant.plays)
        pinned = menu.addAction(t("Pin {name} here", name=t("Roo")), self.toggle_assistant_pinned)
        pinned.setCheckable(True)
        pinned.setChecked(self.assistant.pinned)
        sizes = menu.addMenu(t("Size on screen"))
        for name, title in (("small", "Small"), ("medium", "Medium"), ("large", "Large")):
            choice = sizes.addAction(t(title), lambda checked=False, n=name: self.resize_assistant(n))
            choice.setCheckable(True)
            choice.setChecked(self.assistant.size_name == name)
        if "hat" in self.roo_offered:  # Only once a module offers it: the hat is earned.
            menu.addAction(t("Put on the landing hat") if self.config.get("roo_hat_off") else t("Take off the landing hat"), self.toggle_roo_hat)
        menu.addSeparator()
        if len(self.last_sorted) > 1:
            menu.addAction(t("Link the {files} I just sorted", files=file_count(len(self.last_sorted))), lambda: self.tie(self.last_sorted))
        menu.addAction(t("Away for an hour, for a meeting or a timed test"), self.send_assistant_away)
        menu.addAction(t("Hide {name}", name=t("Roo")), lambda: self.show_assistant(False))
        return menu

    def send_assistant_away(self):
        """Sharing a window in a meeting is not full screen, so she cannot tell. This lets her step out."""
        self.away_until = time.time() + AWAY_SECONDS
        self.place_assistant()
        QTimer.singleShot(AWAY_SECONDS * 1000 + 500, self.place_assistant)
        self.show_status(t("{name} will be back in an hour.", name=t("Roo")), 4)

    def toggle_assistant_play(self):
        self.assistant.plays = not self.assistant.plays
        self.save_setting("assistant_play", self.assistant.plays)

    def toggle_assistant_pinned(self):
        self.assistant.pinned = not self.assistant.pinned
        self.assistant.setCursor(Qt.ArrowCursor if self.assistant.pinned else Qt.OpenHandCursor)
        self.save_setting("assistant_pinned", self.assistant.pinned)

    def show_assistant(self, shown):
        self.save_setting("assistant", shown)
        self.place_assistant()

    def resize_assistant(self, name):
        self.assistant.set_size(name)
        self.keep_assistant_on_screen()
        self.save_setting("assistant_size", name)

    def roo_settled(self, position):
        """Put down by hand: that is her own spot now, and she still steps aside from it if it covers a button."""
        self.roo_home = position
        self.roo_soon()

    def roo_soon(self):
        """The window or its panels changed: Roo checks her spot once things settle."""
        if getattr(self, "assistant", None) is not None and getattr(self, "roo_dodge", None) is not None:
            self.roo_dodge.start()

    def roo_keep_clear(self):
        """What Roo must never cover, on screen: the main buttons, the home deck's actions, and the preview's actions and path."""
        if not self.isVisible() or self.isMinimized():
            return []
        widgets = [widget for widget in self.findChildren(QPushButton) if widget.objectName() == "primary" and widget.window() is self]
        widgets += self.select_bar.findChildren(QPushButton)
        widgets += [widget for keep, row, _ in self.detail_rows for widget in (*keep, *row)] + [self.path_label]
        zones = []
        for widget in dict.fromkeys(widgets):
            shown = widget.visibleRegion().boundingRect() if widget.isVisible() else QRect()
            if not shown.isEmpty():
                zones.append(self.on_screen(widget, shown))
        return zones

    def on_screen(self, widget, rect):
        """Where a part of this window is, in the coordinates Roo's pos() uses: from the window's own geometry.

        mapToGlobal asks the native window instead, which stays where Windows made it while a window that is
        never shown (the Windows check) is moved: every button looked a few hundred pixels away from her.
        """
        return QRect(self.geometry().topLeft() + widget.mapTo(self, rect.topLeft()), rect.size())

    def assistant_area(self, rect):
        screen = QGuiApplication.screenAt(rect.center()) or self.assistant.screen() or QGuiApplication.primaryScreen()
        return screen.availableGeometry()

    def dodge_assistant(self):
        """Roo steps aside from the buttons she would cover, by the shortest way, and goes back to her own spot when they go.

        Never while she is held or celebrating, and never by hiding: she only moves, and only on her screen.
        """
        roo = self.assistant
        if roo is None or not roo.isVisible() or roo.lifting or roo.pressed_at is not None or roo.celebration is not None:
            return
        home = QRect(self.roo_home or roo.pos(), roo.size())
        spot = clear_spot(home, self.roo_keep_clear(), self.assistant_area(home))
        try:
            if self.roo_glide is not None and self.roo_glide.targetObject() is not roo:
                self.roo_glide = None
        except RuntimeError:
            self.roo_glide = None  # A new Roo, after a reset: the old glide went with the old one.
        gliding = self.roo_glide is not None and self.roo_glide.state() == QPropertyAnimation.State.Running
        if spot == (self.roo_glide.endValue() if gliding else roo.pos()):
            return
        if gliding:
            self.roo_glide.stop()
        if roo.bubble.isVisible():
            roo.bubble.move(roo.bubble.pos() + spot - roo.pos())
        if self.reduced_motion:
            roo.move(spot)
            return
        if self.roo_glide is None:
            self.roo_glide = QPropertyAnimation(roo, b"pos", roo)  # One, reused, and gone with her.
            self.roo_glide.setDuration(260)
            self.roo_glide.setEasingCurve(QEasingCurve.OutCubic)
        self.roo_glide.setStartValue(roo.pos())
        self.roo_glide.setEndValue(spot)
        self.roo_glide.start()

    def keep_assistant_on_screen(self):
        area = self.assistant.screen().availableGeometry()
        x = max(area.left(), min(self.assistant.x(), area.right() - self.assistant.width()))
        y = max(area.top(), min(self.assistant.y(), area.bottom() - self.assistant.height()))
        self.assistant.move(x, y)

    def choose_assistant_image(self):
        path, _ = QFileDialog.getOpenFileName(self, t("Change image"), "", "Images (*.png *.jpg *.jpeg *.webp *.gif *.bmp)")
        if path:
            self.set_assistant_image(path)

    def set_assistant_image(self, path):
        self.assistant.release_images()
        changed = install_image(path, self.assistant_folder())
        self.assistant.load_images()
        if changed:
            self.assistant.set_mood("happy", 2)
            self.assistant.say(t("New look!"), 3)
        else:
            self.assistant.say(t("That picture cannot be used. Try a PNG, JPG, WebP or GIF under 20 MB."))

    def choose_assistant_images(self):
        folder = QFileDialog.getExistingDirectory(self, t("Use an image for each mood"))
        if folder:
            self.set_assistant_images(folder)

    def set_assistant_images(self, folder):
        self.assistant.release_images()
        changed = install_image_set(folder, self.assistant_folder())
        self.assistant.load_images()
        if changed:
            self.assistant.set_mood("happy", 2)
            self.assistant.say(t("New look!"), 3)
        else:
            self.assistant.say(t("Name the pictures idle, excited, working and happy."))

    def reset_assistant(self):
        self.assistant.release_images()
        clear_images(self.assistant_folder())
        self.assistant.load_images()
        self.assistant.set_mood("happy", 2)

    def organise_drop(self, paths):
        """Files handed to the assistant: read them, then group them. They move only if that was chosen."""
        self.assistant.set_mood("working")
        self.assistant.say(t("Let me have a look..."), 60)
        worker = threading.Thread(target=self.sort_dropped, args=(self.core, paths), daemon=True, name="sorting")
        self.sorting.append(worker)
        worker.start()

    def sort_dropped(self, core, paths):
        moving = self.config.get("drop_action") == "move"
        try:
            only = core.adopt(paths, "index" if moving else "copy")
            while not self.ocr_stop.is_set():
                try:
                    core.scan_all(cancel=self.ocr_stop, only=only)
                    break
                except RuntimeError:  # Another scan is finishing. These can wait a moment.
                    time.sleep(.3)
            if ocr.available():
                ids = [row["id"] for row in core.files_at(paths)][:MAX_ROWS_READ_ON_DROP]
                for row in core.ocr_waiting(READ_ON_DROP, ids):
                    if self.ocr_stop.is_set():
                        break
                    self.read_one(core, row)
            rows = core.files_at(paths)
            result = self.sort_rows(core, rows)
            if moving:
                result.update(self.move_sorted(core, paths, rows, result["topics"]))
        except Exception as exc:  # Whatever it was, Roo must not stay stuck working.
            result = {"problem": str(exc)}
        try:
            self.signals.sorted.emit(result)
        except RuntimeError:
            pass  # The window has gone.

    @staticmethod
    def sort_rows(core, rows):
        """Each file goes to a collection named for its subject, or its type if that is unclear."""
        english = language() == "en"
        groups, topics = {}, {}
        for row in rows:
            topic = topic_of(row["name"], english) or topic_of(row["text"][:SORT_TEXT_CHARS], english) or t(file_group(row["ext"]))
            groups.setdefault(topic, []).append(row["id"])
            topics[row["id"]] = topic
        existing = {row["name"].casefold(): row["id"] for row in core.collections()}
        for name, ids in groups.items():
            core.collect(existing.get(name.casefold()) or core.create_collection(name), ids)
        return {"groups": {name: len(ids) for name, ids in groups.items()}, "files": len(rows), "topics": topics, "ids": [row["id"] for row in rows]}

    def library_folder(self):
        return Path(self.config.get("library_folder") or BASE / "library")

    def move_sorted(self, core, paths, rows, topics):
        """Last of all, so reading and sorting are done before anything leaves its folder.

        A loose file goes under its subject. A folder keeps its shape.
        """
        folders = [Path(path) for path in paths if Path(path).is_dir()]
        moves = []
        for row in rows:
            place = Path(row["path"])
            holder = next((folder for folder in folders if place.is_relative_to(folder)), None)
            moves.append((row["id"], Path(holder.name) / place.relative_to(holder) if holder else Path(folder_name(topics[row["id"]])) / place.name))
        return core.move_files(moves, self.library_folder(), folders)

    def finish_sorting(self, result):
        if self.sorting:
            self.sorting.pop(0)
        if not self.assistant:
            return
        self.refresh()
        self.watch_sources()
        self.start_reading()
        self.scan_new_sources()
        groups = result.get("groups")
        if not groups:
            self.assistant.set_mood("idle")
            self.assistant.say(t(result["problem"]) if result.get("problem") else t("I could not find a file to keep there."))
            return
        self.assistant.set_mood("happy", 3)
        names = "、".join(f"“{name}”" for name in list(groups)[:3]) if language() == "zh" else ", ".join(f'"{name}"' for name in list(groups)[:3])
        self.last_sorted = result.get("ids", [])
        if "moved" not in result:
            self.assistant.say(t("Sorted {files} into {names}. The originals stayed put.", files=file_count(result["files"]), names=names), 6)
        elif result["problems"]:
            self.assistant.say(t("Moved {files} into your library. {count} could not move and stayed where they were.", files=file_count(len(result["moved"])), count=len(result["problems"])), 8)
        else:
            self.assistant.say(t("Moved {files} into your library, sorted into {names}.", files=file_count(len(result["moved"])), names=names), 6)

    def stop_background(self):
        if self.drive_timer:
            self.drive_timer.stop()
        if self.assistant:
            self.assistant_watch.stop()
            self.assistant.timer.stop()
            self.assistant.close()
            self.assistant = None
        self.ocr_stop.set()
        if self.hotkey:
            self.hotkey.unregister()
        if self.folders:
            self.folders.stop()
        if self.tray:
            self.tray.hide()

    def build_tray_menu(self):
        self.tray_menu = QMenu()
        key = key_label(self.config.get("hotkey", DEFAULT_HOTKEY))
        self.tray_menu.addAction(f"{t('Search')}\t{key}", lambda: QTimer.singleShot(0, self.quick.toggle))
        self.tray_menu.addAction(t("Open {name}", name=app_name()), self.show_main)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction(t("Quit"), self.quit_app)
        self.tray.setContextMenu(self.tray_menu)

    def tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_main()

    def show_main(self, query=""):
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        if query:
            self.search.setText(query)
        self.focus_search()

    def quit_app(self):
        self.quitting = True
        self.close()

    def session_ending(self, manager):
        # An ignored close here would stop Windows from signing out.
        self.quitting = True

    def watch_sources(self):
        if self.folders:
            self.folders.watch(source["path"] for source in self.core.sources() if not source["picks"])

    def folder_changed(self, folder, paths):
        try:
            self.signals.changed.emit(folder, paths)
        except RuntimeError:
            pass  # The window has gone; the notice no longer matters.

    def note_change(self, folder, paths):
        known = self.changed_paths.get(folder, set())
        self.changed_paths[folder] = None if paths is None or known is None else known | set(paths)
        self.change_timer.start(CHANGE_SETTLE_MS)
        self.update_pending()

    # Files not read yet --------------------------------------------------------

    def pending_reads(self):
        """What cannot be found yet because it has not been read: new files noticed or being read, and pictures waiting for their words."""
        new, unknown = 0, False
        for paths in self.changed_paths.values():
            if paths is None:
                unknown = True
            else:
                new += sum(1 for path in paths if os.path.isfile(path))
        if self.scanning:
            new += self.scan_waiting
            unknown = unknown or not self.scan_waiting
        pictures = self.core.ocr_remaining() if self.hotkey and ocr.available() else 0  # Only while the reader runs.
        return {"new": new, "unknown": unknown, "pictures": pictures, "files": bool(new or unknown), "any": bool(new or unknown or pictures)}

    def pending_text(self):
        """One honest line, or "" when nothing is waiting."""
        pending = self.pending_reads()
        lines = []
        if pending["new"]:
            lines.append(t("{count} new files are not read yet. They can be found once they are.", count=f"{pending['new']:,}"))
        elif pending["unknown"]:
            lines.append(t("New files are still being read. They can be found once they are."))
        if pending["pictures"]:
            lines.append(t("The words in {count} pictures are still being read.", count=f"{pending['pictures']:,}"))
        return "  ".join(lines)

    def read_now(self):
        """Reads the waiting files at once instead of after the quiet moment, and searches again when done."""
        self.pending_query = bool(self.search.text().strip())
        if self.scanning:
            return
        self.change_timer.stop()
        only, self.changed_paths = self.changed_paths, {}
        if only and all(paths is not None and len(paths) <= MAX_CHANGED_PATHS for paths in only.values()):
            self.scan_waiting = sum(1 for paths in only.values() for path in paths if os.path.isfile(path))
            self.start_scan(only={folder: sorted(paths) for folder, paths in only.items()})
        else:
            self.start_scan()
        self.update_pending()

    def update_pending(self):
        """Keeps the notes in step as notices arrive and reading ends. An empty search is run again."""
        if self.pages.currentWidget() is self.empty and self.search.text().strip():
            self.refresh_results()
            return
        note = self.pending_text()
        self.pending_note.setText(note)
        self.pending_note.setVisible(bool(note) and bool(self.rows) and not self.on_own_page())

    def scan_changes(self):
        """Files often arrive in a burst, so wait for a quiet moment, then look only where they changed."""
        if self.scanning or self.sorting or self.source_dialog_open:
            self.change_timer.start(CHANGE_SETTLE_MS)
            return
        if any(paths is None or len(paths) > MAX_CHANGED_PATHS for paths in self.changed_paths.values()):
            wait = MIN_SCAN_GAP_SECONDS - (time.monotonic() - self.last_scan_end)
            if wait > 0:
                self.change_timer.start(int(wait * 1000))
                return
            self.changed_paths = {}
            self.auto_scan()
        elif self.changed_paths:
            only, self.changed_paths = self.changed_paths, {}
            self.scan_waiting = sum(1 for paths in only.values() for path in paths if os.path.isfile(path))
            self.start_scan(automatic=True, only={folder: sorted(paths) for folder, paths in only.items()})

    def show_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(t("Settings"))
        dialog.setMinimumWidth(420)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(10)
        layout.addWidget(label(t("Settings"), "title"))
        layout.addSpacing(6)
        layout.addWidget(label(t("Language"), "caption"))
        choice = QComboBox()
        for code, name in LANGUAGES.items():
            choice.addItem(name, code)
        choice.setCurrentIndex(choice.findData(language()))
        layout.addWidget(choice)
        layout.addSpacing(6)
        layout.addWidget(label(t("Appearance"), "caption"))
        # Three choices side by side, like the view switch: each takes effect at once, Settings included.
        look = QFrame()
        look.setObjectName("viewSwitch")
        look_row = QHBoxLayout(look)
        look_row.setContentsMargins(2, 2, 2, 2)
        look_row.setSpacing(2)
        group = QButtonGroup(look)
        self.appearance_buttons = {}
        current = self.config.get("appearance", "system")
        for value, title, glyph in (("system", "Match the system", "contrast"), ("light", "Light", "sun"), ("dark", "Dark", "moon")):
            choice_button = button(t(title), lambda checked=False, v=value: self.set_appearance(v), None, "view", True)
            themed(choice_button, lambda b=choice_button, g=glyph: (b.setIcon(icon(g, theme.TEXT_2, 16)), b.setIconSize(QSize(16, 16))))
            choice_button.setChecked(value == current if current in theme.CHOICES else value == "system")
            group.addButton(choice_button)
            self.appearance_buttons[value] = choice_button
            look_row.addWidget(choice_button, 1)
        layout.addWidget(look)
        layout.addSpacing(6)
        motion = QCheckBox(t("Reduce motion"))
        motion.setChecked(self.reduced_motion)
        motion.toggled.connect(self.set_reduced_motion)
        layout.addWidget(motion)
        touch = QCheckBox(t("Bigger buttons for a touch screen"))
        touch.setChecked(theme.DENSITY == "touch")
        touch.toggled.connect(lambda on: self.set_density("touch" if on else "pointer"))
        layout.addWidget(touch)
        layout.addSpacing(6)
        if self.hotkey:
            self.add_background_settings(layout)
        # Connected tools do not need a global shortcut, so they show on every platform.
        self.add_connected_tools(layout)
        location = label(t("Archive location: {path}", path=str(self.core.data_dir)), "caption")
        location.setWordWrap(True)
        location.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(location)
        if not self.demo:
            def change():
                dialog.accept()
                QTimer.singleShot(0, self.change_archive_location)
            layout.addWidget(button(t("Change location"), change, "folder", "quiet"), 0, Qt.AlignLeft)
        end = QHBoxLayout()
        end.addStretch()
        end.addWidget(button(t("Done"), dialog.accept, None, "primary"))
        layout.addLayout(end)
        dialog.exec()
        dialog.deleteLater()
        if choice.currentData() != language():
            self.apply_language(choice.currentData())

    # Appearance ------------------------------------------------------------

    def set_appearance(self, choice):
        """Light, dark or the system's, switched at once without rebuilding anything."""
        choice = choice if choice in theme.CHOICES else "system"
        self.save_setting("appearance", choice)
        theme.use(theme.resolve(choice))

    def set_density(self, density):
        """Bigger controls and sidebar rows for a finger, or the usual ones for a mouse. Takes effect at once."""
        density = density if density in theme.DENSITIES else "pointer"
        self.save_setting("density", density)
        if theme.set_density(density):
            self.restyle()

    def system_scheme_changed(self, *args):
        if self.config.get("appearance", "system") == "system":
            theme.use(theme.system_palette())

    def restyle(self, quiet=False):
        """Puts the current palette on everything: the stylesheet, rendered icons, covers and every page."""
        app = QApplication.instance()
        style = build_style()
        if app is not None and app.styleSheet() != style:
            app.setStyleSheet(style)
        if quiet:
            return
        rethemed()
        for page in [*self.study_pages.values(), self.library]:
            if page is not None and hasattr(page, "apply_theme"):
                page.apply_theme()
        if hasattr(self, "deck"):
            self.deck.apply_theme()
            self.deck.refresh_covers()
        self.retheme_details()
        self.pin_card.apply_theme()
        if self.assistant is not None:
            self.assistant.bubble.apply_theme()
        self.update_covers()
        for widget in QApplication.allWidgets():
            widget.update()

    def retheme_details(self):
        """Marked words in the preview and the table hold their colours, so they are marked again."""
        if not hasattr(self, "preview_text"):
            return
        self.mark_preview(getattr(self, "preview_terms", []), scroll=False)
        for y in range(self.preview_table.rowCount()):
            for x in range(self.preview_table.columnCount()):
                item = self.preview_table.item(y, x)
                if item is not None and item.background().style() != Qt.NoBrush:
                    item.setBackground(QColor(theme.MARK_BG))
                    item.setForeground(QColor(theme.ACCENT))

    def change_archive_location(self):
        if self.scanning or self.sorting:
            QMessageBox.information(self, t("Change location"), t("Wait for the current update or sorting to finish, then try again."))
            return
        chosen = QFileDialog.getExistingDirectory(self, t("Choose where to keep your archive"), str(self.data_root.parent))
        if not chosen:
            return
        try:
            target = self.core.check_new_folder(archive_folder_in(_assert_local_path(chosen)))  # Before anything looks inside it.
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, t("Could not move the archive"), as_plain(t(str(exc))))
            return
        if has_archive(target):
            if QMessageBox.question(self, t("Change location"), as_plain(t("{path} already holds an archive. Switch to it? Your current archive stays as it is.", path=str(target)))) == QMessageBox.Yes:
                self.use_archive(target, t("Your archive is now in {path}.", path=str(target)))
        elif QMessageBox.question(self, t("Change location"), as_plain(t("Copy your archive to {path}? Your original files do not move.", path=str(target)))) == QMessageBox.Yes:
            self.copy_archive(target)

    def copy_archive(self, target):
        """A large archive takes a while, so it copies in the background. Scans wait, as they do for sorting."""
        self.save_tags()
        self.copy_box = QProgressDialog(t("Copying your archive..."), t("Cancel"), 0, 1000, self)
        self.copy_box.setWindowTitle(t("Change location"))
        self.copy_box.setWindowModality(Qt.ApplicationModal)
        self.copy_box.setAutoClose(False)
        self.copy_box.setAutoReset(False)
        self.copy_box.setMinimumDuration(0)
        # Held here, not only by the worker: if its end dropped the last reference, Qt would undo this connection
        # on that thread just as closing the box fires it, and the two would wait for each other for ever.
        self.copy_cancel = threading.Event()
        self.copy_box.canceled.connect(self.copy_cancel.set)
        self.ocr_stop.set()
        worker = threading.Thread(target=self.copy_in_background, args=(self.core, target, self.copy_cancel), daemon=True, name="moving")
        self.sorting.append(worker)
        worker.start()

    def copy_in_background(self, core, target, cancel):
        try:
            if self.ocr_thread:
                self.ocr_thread.join()
            result = {"target": target} if core.copy_to(target, self.signals.copying.emit, cancel) else {}
        except Exception as exc:
            result = {"problem": str(exc)}
        try:
            self.signals.copied.emit(result)
        except RuntimeError:
            pass  # The window has gone.

    def archive_copied(self, result):
        self.sorting.pop(0)
        self.copy_box.close()
        self.ocr_stop.clear()
        if "target" in result:
            old = self.data_root
            note = t("Your archive is now in {path}.", path=str(result["target"])) + "\n\n" + t("The old folder is still at {path}. You can delete it once everything looks right.", path=str(old))
            if self.config.get("mcp"):
                note += "\n\n" + t("Connected tools still use the old folder. Copy the setup for your tool again.")
            self.use_archive(result["target"], note)
        else:
            if "problem" in result:
                QMessageBox.warning(self, t("Could not move the archive"), as_plain(t(result["problem"])))
            self.start_reading()

    def use_archive(self, target, note):
        """Everything that reads the data folder turns to the new one, as a restart would."""
        try:
            core = ArchiveCore(target)
            remember_location(BASE, target)
        except (OSError, ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, t("Could not move the archive"), as_plain(t(str(exc))))
            self.start_reading()
            return
        self.ocr_stop.set()
        if self.ocr_thread:
            self.ocr_thread.join(3)
        self.ocr_stop.clear()
        self.core = core
        self.data_root = target
        self.config_file = target / "ui-state.json"
        self.config = self.load_config()
        self.selected_id = None
        self.place = "all"
        self.last_sorted = []
        if self.assistant:
            self.assistant.release_images()
            self.assistant.images_folder = self.assistant_folder()
            self.assistant.load_images()
        self.watch_sources()
        self.apply_language(self.config.get("language", language()))
        self.start_reading()
        QMessageBox.information(self, t("Change location"), as_plain(note))

    def add_drop_settings(self, layout):
        layout.addWidget(label(t("Files you drop on {name}", name=t("Roo")), "caption"))
        action = QComboBox()
        for value, title in (("copy", "Keep a copy, and leave the originals where they are"), ("move", "Move them into my library")):
            action.addItem(t(title), value)
        action.setCurrentIndex(action.findData(self.config.get("drop_action", "copy")))
        layout.addWidget(action)
        where = label("", "caption")
        where.setWordWrap(True)
        where.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(where)
        change = button(t("Choose library folder"), None, "folder", "quiet")
        layout.addWidget(change, 0, Qt.AlignLeft)
        def show():
            moving = action.currentData() == "move"
            where.setText(t("They leave their folder for {path}, sorted by subject. You can put any of them back from its details.", path=str(self.library_folder())) if moving
                          else t("A copy is saved in the archive, so a file stays safe even if the original is deleted."))
            change.setVisible(moving)
        def picked():
            self.save_setting("drop_action", action.currentData())
            show()
        def choose():
            chosen = QFileDialog.getExistingDirectory(self, t("Choose library folder"), str(self.library_folder()))
            if chosen:
                self.save_setting("library_folder", chosen)
                show()
        action.currentIndexChanged.connect(picked)
        change.clicked.connect(choose)
        show()

    def add_background_settings(self, layout):
        layout.addWidget(label(t("Quick search shortcut"), "caption"))
        shortcut = QKeySequenceEdit(QKeySequence(self.config.get("hotkey", DEFAULT_HOTKEY)))
        shortcut.setMaximumSequenceLength(1)
        layout.addWidget(shortcut)
        problem = label("", "warning")
        problem.hide()
        layout.addWidget(problem)
        shortcut.editingFinished.connect(lambda: self.change_hotkey(shortcut, problem))
        if self.tray:
            keep = QCheckBox(t("Keep running in the tray after closing the window"))
            keep.setChecked(self.config.get("keep_running", True))
            keep.toggled.connect(lambda checked: self.save_setting("keep_running", checked))
            layout.addWidget(keep)
        roo = QCheckBox(t("Show {name} on the desktop", name=t("Roo")))
        roo.setChecked(self.config.get("assistant", True))
        roo.toggled.connect(self.show_assistant)
        layout.addWidget(roo)
        self.add_drop_settings(layout)
        island = QCheckBox(t("Show new files at the top of the screen"))
        island.setChecked(self.config.get("island", True))
        island.toggled.connect(lambda checked: self.save_setting("island", checked))
        layout.addWidget(island)
        if AUTOSTART_AVAILABLE and not self.demo:
            start = QCheckBox(t("Start when I sign in"))
            start.setChecked(autostart_enabled())
            start.toggled.connect(lambda checked: set_autostart(checked, autostart_command(BASE / "desktop_app.py")))
            layout.addWidget(start)
        layout.addSpacing(6)

    def add_connected_tools(self, layout):
        layout.addWidget(label(t("Connected tools and AI assistants"), "caption"))
        read = QCheckBox(t("Let connected tools read this archive"))
        read.setChecked(self.config.get("mcp", False))
        write = QCheckBox(t("Also let them organise and save notes"))
        write.setChecked(self.config.get("mcp_write", False))
        write.setEnabled(read.isChecked())
        read.toggled.connect(lambda checked: (self.save_setting("mcp", checked), write.setEnabled(checked), write.setChecked(checked and write.isChecked())))
        write.toggled.connect(lambda checked: self.save_setting("mcp_write", checked))
        layout.addWidget(read)
        layout.addWidget(write)
        note = label(t("A connected tool can read the text of your files, and may send it to an online service."), "caption")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addWidget(button(t("Copy setup for your tool"), self.copy_mcp_setup, "copy", "quiet"), 0, Qt.AlignLeft)
        if not self.demo:
            add_assistants(self, layout, read, write, label)
        layout.addSpacing(6)

    def mcp_setup(self):
        server = {"command": str(Path(sys.executable).with_name("python.exe") if os.name == "nt" else sys.executable),
                  "args": [str(BASE / "mcp_server.py"), "--data", str(self.data_root)]}
        return json.dumps({"mcpServers": {"roostfile": server}}, ensure_ascii=False, indent=2)

    def copy_mcp_setup(self):
        QApplication.clipboard().setText(self.mcp_setup())
        self.show_status(t("Setup copied. Paste it into your tool's MCP settings."), 5)

    def save_setting(self, key, value):
        self.config[key] = value
        self.save_config()

    def change_hotkey(self, editor, problem):
        wanted = editor.keySequence().toString(QKeySequence.PortableText)
        current = self.config.get("hotkey", DEFAULT_HOTKEY)
        if not wanted or wanted == current:
            return
        accepted = self.hotkey.register(wanted)
        problem.setText("" if accepted else t("That shortcut cannot be used. It may belong to another program."))
        problem.setVisible(not accepted)
        if accepted:
            self.save_setting("hotkey", wanted)
            self.build_tray_menu()
        else:
            self.hotkey.register(current)
            editor.setKeySequence(QKeySequence(current))

    def apply_language(self, code):
        """Rebuild the interface in place; the search and view stay as they were."""
        self.save_tags()
        self.query_timer.stop()
        query, selected = self.search.text(), self.selected_id
        period, sort = self.period.currentIndex(), self.sort.currentIndex()
        set_language(code)
        show_qt_words(code)
        self.config["language"] = code
        self.save_config()
        if self.demo:
            prepare_demo(BASE, code)
            self.core = ArchiveCore(demo_data_dir(BASE, code))
            selected = None
        self.selected_id = None
        self.tags_file_id = None
        self.setWindowTitle(app_name())
        self.build()
        self.setup_shortcuts()
        if self.scanning and not self.scan_automatic:
            self.scan_button.setText(t("Stop update"))
        if self.tray:
            self.tray.setToolTip(app_name())
            self.build_tray_menu()
        self.search.blockSignals(True)
        self.search.setText(query)
        self.search.blockSignals(False)
        for combo, index in ((self.period, period), (self.sort, sort)):
            combo.setCurrentIndex(index)
        self.refresh()
        if selected:
            self.select_file(selected)

    def start_scan(self, checked=False, automatic=False, only=None):
        if self.sorting:
            if not automatic:
                self.show_status(t("Wait for {name} to finish sorting.", name=t("Roo")))
            return
        if self.scanning:
            if not automatic:
                if self.scan_automatic:
                    # A background check is running: show it instead of stopping it.
                    self.scan_automatic = False
                    self.scan_button.setText(t("Stop update"))
                    return
                self.cancel.set()
                self.show_status(t("Stopping safely. Finished records are kept."))
            return
        if not self.core.sources():
            if not automatic:
                self.add_source()
            return
        self.scanning = True
        self.scan_automatic = automatic
        self.scan_partial = only is not None
        if only is None:
            self.scan_waiting = 0  # A full update: how many are new is not known until it is done.
        self.scan_refreshed = 0.0
        self.cancel.clear()
        if not automatic:
            self.scan_button.setText(t("Stop update"))
        def work():
            try:
                result = self.core.scan_all(progress=self.signals.progress.emit, cancel=self.cancel, only=only)
                self.signals.finished.emit(result)
            except Exception as exc:
                if not self.closing:
                    self.signals.failed.emit(str(exc))
        self.scan_thread = threading.Thread(target=work, daemon=True)
        self.scan_thread.start()
        if not automatic and not self.rows:
            self.refresh_results()

    def scan_progress(self, progress):
        if self.scan_automatic:
            return
        self.show_status(t("Indexing {count} files  ·  {name}", count=progress.get("scanned", 0), name=progress.get("name", "")))
        moment = time.monotonic()
        if moment - self.scan_refreshed < SCAN_REFRESH_SECONDS:
            return
        self.scan_refreshed = moment
        self.refresh_stats()
        # A full page is left alone, so the list does not jump under the reader.
        if len(self.rows) < PAGE_SIZE and QApplication.focusWidget() is not self.tags_edit:
            self.refresh_results()
        elif self.search_args:
            self.result_count.setText(file_count(self.matches()))

    def scan_finished(self, result):
        automatic = self.scan_automatic
        self.scanning = False
        self.scan_waiting = 0
        # With the window as context, so a window closed and deleted meanwhile is simply skipped.
        QTimer.singleShot(0, self, self.update_pending)
        if self.pending_query:  # Someone searched while it was reading: run their search again now.
            self.pending_query = False
            QTimer.singleShot(0, self, self.refresh_in_place)
        self.scan_automatic = False
        self.last_scan_end = time.monotonic()
        self.scan_button.setText(t("Update"))
        self.watch_sources()
        if self.hotkey:
            self.start_reading()
            self.start_managing(result)
        # A full check finds what arrived hours ago, which is not news.
        if automatic and self.scan_partial:
            self.announce_arrivals(result.get("arrived", []))
        if automatic and not result.get("indexed") and not result.get("state_changes"):
            self.scan_new_sources()
            return
        self.refresh_stats()
        if QApplication.focusWidget() is not self.tags_edit:
            self.refresh_in_place() if automatic else self.refresh_results()
        message = t("Updated  ·  {indexed} new or changed, {skipped} skipped", indexed=result.get("indexed", 0), skipped=result.get("skipped", 0))
        if result.get("cancelled"):
            message = t("Update stopped. Finished records are kept.")
        if result.get("errors"):
            message += t(", {errors} could not be read fully", errors=result["errors"])
        self.show_status(message)
        self.refresh_tip()
        if self.hotkey and self.hotkey.active and not automatic and not self.config.get("hotkey_shown"):
            self.save_setting("hotkey_shown", True)
            self.show_status(t("Press {key} to search from anywhere.", key=key_label(self.config.get("hotkey", DEFAULT_HOTKEY))), 12)
        self.scan_new_sources()

    def start_managing(self, result):
        """Fingerprints, writing snapshots and what Roo should say about new files, on a thread after each scan."""
        if self.demo or (self.manage_thread and self.manage_thread.is_alive()):
            return
        # Snapshots look at what changed; once an hour they look at everything, for saves a scan missed.
        changed = list(result.get("arrived") or [])
        if time.monotonic() - getattr(self, "last_full_manage", -10 ** 9) > 3600:
            self.last_full_manage, changed = time.monotonic(), None
        core, data_dir, lang = self.core, self.data_root, language()

        def work():
            import manager_hooks
            lines = manager_hooks.after_scan(core, data_dir, lang, changed, cancel=self.ocr_stop)
            if lines and not self.closing:
                self.signals.managed.emit(lines)
        self.manage_thread = threading.Thread(target=work, daemon=True, name="managing")
        self.manage_thread.start()

    def say_managed(self, lines):
        """Roo says one line now and the rest a few seconds apart, unless the person is busy in a full-screen app."""
        self.roo_lines += list(lines)
        if len(self.roo_lines) == len(lines):
            self.next_roo_line()

    def next_roo_line(self):
        if not self.roo_lines or self.closing:
            return
        if user_is_busy():
            self.roo_lines = []  # Old news by the time they are back.
            return
        self.roo_say(self.roo_lines.pop(0), "happy", 6)
        if self.roo_lines:
            QTimer.singleShot(7000, self, self.next_roo_line)

    def watch_drives(self):
        """A USB stick plugged in: one known before is found again (even under a new letter); a new one is offered once."""
        import removable
        found = removable.drives()
        serials = {item["serial"] for item in found if item["removable"]}
        if serials == self.drives_seen:
            return
        first, self.drives_seen = self.drives_seen is None, serials
        if self.scanning:
            self.drives_seen = None  # Look again when the scan is done.
            return
        try:
            if removable.relocate(self.core):
                self.start_scan(automatic=True)
        except RuntimeError:
            self.drives_seen = None
            return
        if first:
            return  # Sticks already in when Roostfile started are offered next time they are plugged in.
        declined = self.config.get("removable_declined") or []
        for stick in removable.new_sticks(self.core, declined):
            self.offer_stick(stick)
            break

    def offer_stick(self, stick):
        import removable
        if user_is_busy():
            return
        name = stick["label"] or stick["root"]
        box = QMessageBox(QMessageBox.Question, app_name(),
                          t("A USB drive «{name}» is plugged in. Should Roostfile remember what is on it?", name=name))
        count = stick.get("files")
        box.setInformativeText((t("About {count} files.", count=f"{count:,}") + " " if count else "")
                               + t("Searches find them even after you unplug it, and say which drive they are on. Nothing on the drive is changed."))
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        yes = box.addButton(t("Remember it"), QMessageBox.AcceptRole)
        box.addButton(t("Not this drive"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            self.save_setting("removable_declined", [*(self.config.get("removable_declined") or []), stick["serial"]][-50:])
            return
        try:
            source = self.core.add_source(stick["root"])
        except (ValueError, OSError, RuntimeError) as exc:
            self.show_status(t(str(exc)), 6)
            return
        source_id = source["id"] if isinstance(source, dict) else source
        removable.remember(self.core, source_id, stick["root"])
        self.refresh_stats()
        self.start_scan()
        self.roo_say(t("I'll remember what is on «{name}»", name=name), "happy", 5)

    def scan_new_sources(self):
        """A folder added while something else was running has not been looked at yet."""
        if not self.closing and any(source["last_scan"] is None and source["status"] == "ready" for source in self.core.sources()):
            self.start_scan()

    def refresh_in_place(self):
        """For changes behind the reader's back: the list stays where they left it."""
        view = self.grid if self.view_mode == "grid" else self.list
        offset, loaded, current = view.verticalScrollBar().value(), len(self.rows), view.currentIndex().data(Qt.UserRole)
        self.refresh_results()
        while len(self.rows) < loaded and self.model.canFetchMore():
            self.model.fetchMore()
        row = next((index for index, item in enumerate(self.rows) if current and item["id"] == current["id"]), None)
        if row is not None:
            view.setCurrentIndex(self.model.index(row))
        view.doItemsLayout()
        view.verticalScrollBar().setValue(offset)

    def scan_failed(self, message):
        self.scanning = False
        self.scan_automatic = False
        self.scan_button.setText(t("Update"))
        self.show_status(t("Update failed: {message}", message=t(message)))

    def auto_scan(self):
        if not self.scanning and not self.source_dialog_open:
            self.start_scan(automatic=True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.roo_soon()

    def moveEvent(self, event):
        super().moveEvent(event)
        self.roo_soon()

    def showEvent(self, event):
        super().showEvent(event)
        self.roo_soon()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.roo_soon()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            self.roo_soon()  # Maximised, her corner is the window's corner.
        # Not on the open itself: the deck should not shuffle under the pointer.
        if event.type() == QEvent.ActivationChange and self.isActiveWindow() and self.home_stale and not self.search.text():
            self.refresh()

    def update_covers(self):
        self.grid.viewport().update()
        self.deck.refresh_covers()

    def closeEvent(self, event):
        self.save_tags()
        if self.quitting or not (self.tray and self.config.get("keep_running", True)):
            getattr(self, "unlisten_theme", lambda: None)()
        if self.tray and self.config.get("keep_running", True) and not self.quitting:
            self.hide()
            event.ignore()
            if not self.config.get("tray_tip_shown"):
                self.save_setting("tray_tip_shown", True)
                self.tray.showMessage(app_name(), t("Still running here. Press {key} to search from anywhere.", key=key_label(self.config.get("hotkey", DEFAULT_HOTKEY))))
            return
        self.closing = True
        self.ocr_stop.set()
        if self.ocr_thread and self.ocr_thread.is_alive():
            self.ocr_thread.join(3)
        for worker in self.sorting:
            worker.join(3)
        self.cancel.set()
        self.watch.stop()
        self.query_timer.stop()
        self.status_timer.stop()
        self.covers.stop()
        if self.scan_thread and self.scan_thread.is_alive():
            self.scan_thread.join(3)
        event.accept()
        if self.tray:
            QApplication.quit()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--demo-study", action="store_true", help="A made-up student's files, for the study kit")
    parser.add_argument("--render", help="Render this application's widgets to a PNG and exit")
    parser.add_argument("--view", choices=["fan", "grid", "list"], default="fan")
    parser.add_argument("--query", default="")
    parser.add_argument("--select-first", action="store_true")
    parser.add_argument("--line", action="store_true")
    parser.add_argument("--language", choices=list(LANGUAGES))
    parser.add_argument("--background", action="store_true", help="Start in the tray, as at sign-in")
    parser.add_argument("--width", type=int, default=1360)
    parser.add_argument("--height", type=int, default=850)
    args = parser.parse_args()
    args.demo = "study" if args.demo_study else args.demo
    if os.name == "nt":
        import ctypes
        # Otherwise the taskbar files this window under python.exe and uses its icon.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Roostfile.Archive")
    app = QApplication(sys.argv[:1])
    app.setWindowIcon(app_icon())
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(theme.FONT_FAMILIES)
    font.setPixelSize(13)
    app.setFont(font)
    app.setStyleSheet(STYLE)
    instance = SingleInstance(str(BASE / (".demo-data" if args.demo else "data")))
    if not args.render and not instance.claim():
        return 0
    if not args.demo and not args.render and not find_archive():
        return 0
    if args.demo:
        (BASE / ".demo-data").mkdir(exist_ok=True)
        state = BASE / ".demo-data" / "ui-state.json"
        if args.demo == "study" and not args.language:
            # The made-up student studies in China, so her files open in Chinese unless a language was chosen.
            args.language = json_language(state) if state.is_file() and '"language"' in state.read_text(encoding="utf-8", errors="ignore") else "zh"
        probe = args.language or json_language(state)
        prepare_study_demo(BASE, probe) if args.demo == "study" else prepare_demo(BASE, probe)
    window = ArchiveWindow(demo=args.demo, language_override=args.language)
    window.resize(args.width, args.height)
    if args.render:
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
    window.set_view(args.view)
    if args.query:
        window.search.setText(args.query)
        window.refresh_results()
    if args.select_first and window.rows:
        window.select_file(window.rows[0]["id"])
    if args.line:
        window.toggle_deck_layout()
    if not args.render:
        window.start_background(app)
        instance.activated.connect(window.show_main)
    if not args.background or not window.tray:
        window.show()
    if args.render:
        window.deck.set_reduced_motion(True)
        app.processEvents()
        def render():
            window.grab().save(str(Path(args.render).resolve()), "PNG")
            app.quit()
        QTimer.singleShot(450, render)
    code = app.exec()
    ocr.release()
    return code


def find_archive():
    """A chosen folder may be on a drive that is not connected. An empty archive in its place would look like everything had gone."""
    set_language(json_language(BASE / "data" / "ui-state.json"))
    while True:
        folder = data_location(BASE)
        if folder == BASE / "data" or has_archive(folder):
            return True
        box = QMessageBox(QMessageBox.Warning, app_name(), as_plain(t("Could not find your archive at {path}. If it is on an external drive, connect the drive and try again.", path=str(folder))))
        retry = box.addButton(t("Try again"), QMessageBox.AcceptRole)
        default = box.addButton(t("Use the default folder"), QMessageBox.DestructiveRole)
        box.addButton(t("Quit"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() == default:
            forget_location(BASE)
        elif box.clickedButton() != retry:
            return False


def json_language(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("language", "en") if isinstance(data, dict) else "en"
    except (OSError, ValueError):
        return "en"


if __name__ == "__main__":
    sys.exit(main())
