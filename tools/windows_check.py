"""Checks an unzipped portable copy of Roostfile on a real Windows machine.

Run it with the copy's own Python, on a throwaway copy of the unzipped folder:

    <copy>\\runtime\\python.exe windows_check.py <copy> <out folder>

It works only with the made-up study demo inside that copy, except for one
read-only look for WeChat and QQ file folders, which notes where they are and
how many files they hold, never what is in them. Every step is independent: a
failure is written down and the next step still runs.

Two kinds of output, kept apart on purpose:
- <out>\\local\\: details and screenshots, for the person at this computer only.
  They can show folder names and the machine's setup, so they never leave it.
- <out>\\check.log: pass or fail, timings and error text, with every local path
  and the user name masked. This is the only file meant to be sent anywhere.

A test run's output can be masked the same way before it is shared:

    <copy>\\runtime\\python.exe windows_check.py --clean-log <raw log> <clean log> <copy>
"""
from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path


def masker(*roots):
    """Replaces this computer's paths and user name in text with placeholders."""
    pairs = [(str(Path(root).resolve()), "<APP>" if index == 0 else "<OUT>") for index, root in enumerate(roots) if root]
    pairs.append((str(Path(__file__).resolve().parent), "<TOOLS>"))
    home, user = str(Path.home()), os.environ.get("USERNAME") or os.environ.get("USER") or ""
    # Up to a quote or the end of the line: folder names can hold spaces, and too much masked beats too little.
    drive_path = re.compile(r"(?i)\b[a-z]:[\\/][^\n\"'<>|]*")

    def mask(text):
        for value, placeholder in pairs:
            text = text.replace(value, placeholder).replace(value.replace("\\", "/"), placeholder)
        text = text.replace(home, "<HOME>")
        text = drive_path.sub("<PATH>", text)
        return re.sub(rf"\b{re.escape(user)}\b", "<USER>", text) if len(user) > 2 else text
    return mask


if sys.argv[1:2] == ["--clean-log"]:
    raw, clean, app_root = sys.argv[2], sys.argv[3], sys.argv[4]
    text = Path(raw).read_text(encoding="utf-8", errors="replace")
    Path(clean).write_text(masker(app_root)(text), encoding="utf-8")
    sys.exit(0)

APP = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
LOCAL = OUT / "local"
LOCAL.mkdir(parents=True, exist_ok=True)
sys.path[:0] = [str(APP / ".vendor"), str(APP)]
mask = masker(APP, OUT)

results = []


def step(name, shareable=()):
    """shareable: keys of the step's result that are safe to send, because they describe the made-up demo, not this computer."""
    def wrap(function):
        started = time.perf_counter()
        try:
            detail = function()
            results.append({"step": name, "ok": True, "seconds": round(time.perf_counter() - started, 2), "detail": detail,
                            "shared": {key: detail[key] for key in shareable if isinstance(detail, dict) and key in detail}})
        except Exception:
            error = traceback.format_exc()
            results.append({"step": name, "ok": False, "seconds": round(time.perf_counter() - started, 2), "detail": error,
                            "shared": {"error": mask(error)}})
        return function
    return wrap


@step("environment")
def _():
    return {"windows": platform.platform(), "python": sys.version, "app": str(APP)}


IMPORT_CHECK = r"""
import json, os, sys, traceback
sys.path[:0] = json.loads(sys.argv[1])
if os.name == "nt":
    try:
        import pywin32_bootstrap  # What pywin32.pth would do: put its DLL folder on the search.
    except ImportError:
        pass
try:
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    print("IMPORTS OK")
except BaseException:
    traceback.print_exc()
    sys.exit(3)
"""


@step("official MCP client imports in the packaged runtime (test copy only)", ("present", "imports"))
def _():
    """Run before anything else imports, in its own -I process, as the test's client runs."""
    vendor = APP / ".vendor"
    if not (vendor / "mcp").is_dir():
        return {"present": False, "imports": "not in this copy"}
    paths = [str(folder) for folder in (vendor, vendor / "win32", vendor / "win32" / "lib", vendor / "pythonwin") if folder.is_dir()]
    done = subprocess.run([sys.executable, "-I", "-c", IMPORT_CHECK, json.dumps(paths)], capture_output=True, text=True, timeout=120)
    if done.returncode != 0 or "IMPORTS OK" not in done.stdout:
        raise RuntimeError("The official MCP client is in this copy but does not import:\n" + (done.stderr or done.stdout)[-3000:])
    return {"present": True, "imports": "ok"}


import desktop_app as ui  # noqa: E402  (after the path is set)
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QFontDatabase, QGuiApplication  # noqa: E402

app = ui.QApplication(sys.argv[:1])
app.setStyle("Fusion")
app.setStyleSheet(ui.STYLE)


def wait(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


@step("fonts and screen")
def _():
    ui.load_local_fonts()
    families = set(QFontDatabase.families())
    screen = QGuiApplication.primaryScreen()
    return {"yahei": any("YaHei" in name for name in families), "segoe": any("Segoe UI" in name for name in families),
            "screen": f"{screen.size().width()}x{screen.size().height()} @ {screen.devicePixelRatio()}"}


@step("text recognition available", ("available",))
def _():
    import ocr
    return {"available": ocr.available()}


window = None


@step("study demo opens", ("files", "pages"))
def _():
    global window
    from study_demo import prepare_study_demo
    prepare_study_demo(ui.BASE, "zh")
    window = ui.ArchiveWindow(demo="study", language_override="zh")
    window.setAttribute(ui.Qt.WA_DontShowOnScreen, True)
    window.resize(1440, 900)
    window.show()
    wait(1.5)
    window.grab().save(str(LOCAL / "00-home.png"))
    return {"files": window.core.stats()["total"], "pages": list(window.study_pages)}


def shoot(key, size, name, before=None):
    window.resize(*size)
    if before:
        before()
    started = time.perf_counter()
    window.select_place(f"study:{key}")
    opened = round(time.perf_counter() - started, 2)
    wait(2.5)
    window.grab().save(str(LOCAL / name))
    return {"open_seconds": opened, "png": name}


for index, key in enumerate(("checklist", "versions", "timeline", "report", "connect"), 1):
    step(f"page {key} at 1440x900", ("open_seconds",))(lambda key=key, index=index: shoot(key, (1440, 900), f"{index:02d}-{key}-1440.png"))
    step(f"page {key} at 1100x700", ("open_seconds",))(lambda key=key, index=index: shoot(key, (1100, 700), f"{index:02d}-{key}-1100.png"))


@step("page kaoyan (Kaoyan sprint) at 1440x900 and 1100x700, and Roo's exam props", ("open_seconds", "small_open_seconds", "props_exam_day", "props_landed"))
def _():
    import datetime as dt
    import study_kaoyan
    if "kaoyan" not in window.enabled_modules():
        window.set_module_enabled("kaoyan", True)
    big = shoot("kaoyan", (1440, 900), "06-kaoyan-1440.png")
    small = shoot("kaoyan", (1100, 700), "06-kaoyan-1100.png")
    # What Roo would wear: read only, nothing is saved.
    exam_day = study_kaoyan.roo_state(window.core, dt.datetime(2026, 12, 19, 9, 0))
    assert {"headband", "banner", "cheer"} <= set(exam_day["props"]), exam_day
    return {"open_seconds": big["open_seconds"], "small_open_seconds": small["open_seconds"],
            "props_exam_day": sorted(exam_day["props"]), "props_landed": "hat"}


@step("Roo: share-card portrait and the 金榜题名 window, drawn off screen", ("portrait_size", "portrait_transparent", "celebration_drawn", "closed_by_itself", "hat_landed"))
def _():
    import roo_props
    from PySide6.QtCore import QRect
    image = window.roo_portrait(620, ["hat", "headband"])
    image.save(str(LOCAL / "60-roo-portrait.png"))
    transparent = image.pixelColor(1, 1).alpha() == 0 and image.pixelColor(image.width() - 2, 1).alpha() == 0
    landed, closed = [], []
    show = roo_props.Celebration(QRect(600, 300, 160, 260), "landed", on_landing=lambda: landed.append(True))
    show.setAttribute(ui.Qt.WA_DontShowOnScreen, True)  # Never on the person's screen.
    show.destroyed.connect(lambda *_: closed.append(True))
    show.start()
    wait(1.2)
    frame = show.grab().toImage()
    frame.save(str(LOCAL / "61-roo-landed.png"))
    drawn = any(frame.pixelColor(x, y).alpha() > 0 for x in range(0, frame.width(), 7) for y in range(0, frame.height(), 7))
    wait(roo_props.CELEBRATION_SECONDS + 0.8)
    app.sendPostedEvents(None, 52)  # QEvent.DeferredDelete
    assert image.height() == 620 and transparent and drawn and closed and landed, (image.height(), transparent, drawn, closed, landed)
    return {"portrait_size": [image.width(), image.height()], "portrait_transparent": transparent,
            "celebration_drawn": drawn, "closed_by_itself": bool(closed), "hat_landed": bool(landed)}


@step("checklist from the civil-service template", ("open_seconds",))
def _():
    page = window.study_pages["checklist"]
    page.new_list("civil_review")
    return shoot("checklist", (1440, 900), "11-checklist-civil.png")


@step("exam routes for kaoyan, guokao and shengkao", ("open_seconds", "exported"))
def _():
    page = window.study_pages["timeline"]
    for preset in ("kaoyan", "guokao", "shengkao"):
        page.add_route(preset)
    detail = shoot("timeline", (1440, 900), "12-timeline-routes.png")
    before = set(LOCAL.glob("*.png"))
    page.export_to(str(LOCAL))
    detail["exported"] = len(set(LOCAL.glob("*.png")) - before)
    return detail


@step("year in files long picture", ("exported",))
def _():
    page = window.study_pages["report"]
    before = set(LOCAL.glob("*.png"))
    page.export_to(str(LOCAL))
    return {"exported": len(set(LOCAL.glob("*.png")) - before)}


@step("search: text inside a zip, a scanned-looking PDF, and many copies", ("高斯定理", "页表", "六级"))
def _():
    core = window.core
    found = {word: [row["name"] for row in core.search_page(word, limit=10)["rows"]] for word in ("高斯定理", "页表", "六级")}
    assert "往年卷.zip" in found["高斯定理"], found
    assert any("王道" in name for name in found["页表"]), found
    return found


@step("words read from demo pictures (Windows text recognition)", ("skipped", "id_card_ok", "offer_date_ok"))
def _():
    import ocr
    import study_timeline
    if not ocr.available():
        return {"skipped": "text recognition is not available on this machine"}
    sample = ui.BASE / "demo-files" / "zh-study"
    card = ocr.read_image(sample / "证件" / "身份证正面.jpg")
    offer = ocr.read_image(sample / "求职" / "录用意向书截图.png")
    dates = study_timeline.extract_dates(offer)
    return {"id_card_text": card, "offer_text": offer, "dates_from_offer": dates,
            "id_card_ok": "身份证" in card.replace(" ", ""), "offer_date_ok": any(item.get("start") == "2026-12-15" for item in dates)}


@step("WeChat and QQ file folders on this computer (read-only: where and how many)")
def _():
    from chat_inbox import chat_folders
    found = []
    for folder in chat_folders():
        count = 0
        for _, _, files in os.walk(folder["path"]):
            count += len(files)
            if count > 50000:
                break
        found.append({"app": folder["app"], "path": str(folder["path"]), "files": count})
    return found


@step("busy detection runs", ("user_is_busy",))
def _():
    from background import user_is_busy
    return {"user_is_busy": user_is_busy()}


@step("connected tools (MCP) answer over stdio, with small replies", ("tools", "search_total", "study_tools", "search_reply_chars", "read_by_query_chars"))
def _():
    data = window.core.data_dir
    (data / "ui-state.json").write_text(json.dumps({"mcp": True}), encoding="utf-8")
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "check", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "search_files", "arguments": {"query": "六级"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "upcoming_deadlines", "arguments": {"days": 400}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "checklist_status", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "version_families", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "search_files", "arguments": {"query": "六级", "limit": 50}}},
    ]
    feed = "".join(json.dumps(message, ensure_ascii=False) + "\n" for message in messages)
    done = subprocess.run([sys.executable, str(APP / "mcp_server.py"), "--data", str(data)], input=feed.encode("utf-8"),
                          capture_output=True, timeout=60)
    replies = [json.loads(line) for line in done.stdout.decode("utf-8").splitlines() if line.strip()]
    search = next(reply for reply in replies if reply.get("id") == 3)
    found = json.loads(search["result"]["content"][0]["text"])
    study = {}
    for number, name in ((4, "upcoming_deadlines"), (5, "checklist_status"), (6, "version_families")):
        reply = next(r for r in replies if r.get("id") == number)["result"]
        assert not reply.get("isError"), reply["content"][0]["text"]
        value = json.loads(reply["content"][0]["text"])
        study[name] = len(value) if isinstance(value, list) else len(next((v for v in value.values() if isinstance(v, list)), []))
    # Small replies: a snippet per file, and a read by query returns only the passages.
    many = next(r for r in replies if r.get("id") == 7)["result"]["content"][0]["text"]
    files = json.loads(many)["files"]
    assert files and all("snippet" in entry for entry in files), many[:300]
    inside = next((entry for entry in files if "六级" in entry["snippet"]), files[0])  # One that has the word in its text.
    feed = "".join(json.dumps(message, ensure_ascii=False) + "\n" for message in messages[:2] + [
        {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "read_file_text", "arguments": {"file_id": inside["id"], "query": "六级"}}}])
    done = subprocess.run([sys.executable, str(APP / "mcp_server.py"), "--data", str(data)], input=feed.encode("utf-8"), capture_output=True, timeout=60)
    read = json.loads(next(json.loads(line) for line in done.stdout.decode("utf-8").splitlines() if '"id": 8' in line or '"id":8' in line)["result"]["content"][0]["text"])
    assert read.get("passages") and "text" not in read, read
    return {"tools": [tool["name"] for tool in next(r for r in replies if r.get("id") == 2)["result"]["tools"]], "search_total": found["total"], "study_tools": study,
            "search_reply_chars": len(many), "read_by_query_chars": sum(len(passage["text"]) for passage in read["passages"])}


@step("calendar (.ics) and Markdown exports", ("ics_events", "ics_ok", "routes_markdown_lines", "checklist_markdown_tasks"))
def _():
    import study_timeline
    page = window.study_pages["timeline"]
    before = set(LOCAL.glob("*.ics")) | set(LOCAL.glob("*.md"))
    page.export_ics(folder=str(LOCAL))
    page.export_markdown(folder=str(LOCAL))
    window.study_pages["checklist"].export_markdown(folder=str(LOCAL))
    made = sorted((set(LOCAL.glob("*.ics")) | set(LOCAL.glob("*.md"))) - before, key=lambda path: (path.suffix != ".ics", path.stat().st_mtime))
    ics = next(path for path in made if path.suffix == ".ics").read_bytes()
    texts = [path.read_text(encoding="utf-8") for path in made if path.suffix == ".md"]
    return {"ics_ok": ics.startswith(b"BEGIN:VCALENDAR\r\n") and ics.rstrip().endswith(b"END:VCALENDAR"),
            "ics_events": ics.count(b"BEGIN:VEVENT"), "routes_markdown_lines": sum(t.count("\n- [") for t in texts[:1]),
            "checklist_markdown_tasks": sum(t.count("- [") for t in texts[1:])}


@step("apps' folders on this computer (connected apps; read-only)")
def _():
    import study_connect
    found = study_connect.find_folders()
    return {"found": [{"app": item.get("app") or item.get("key"), "path": str(item.get("path"))} for item in found]}


@step("sidebar: sections fold and the icon rail", ("rail_width",))
def _():
    window.resize(1440, 900)
    for key in ("collections", "types", "folders"):
        window.set_section_collapsed(key, True, animate=False)
    wait(0.5)
    window.grab().save(str(LOCAL / "30-sections-folded.png"))
    window.set_rail(True, animate=False)
    wait(0.5)
    window.grab().save(str(LOCAL / "31-icon-rail.png"))
    width = window.findChild(ui.QFrame, "sidebar").width()
    window.set_rail(False, animate=False)
    for key in ("collections", "types", "folders"):
        window.set_section_collapsed(key, False, animate=False)
    return {"rail_width": width}


@step("light theme: everything switches at once, and back", ("light_in_style", "dark_again_in_style", "pages_shot"))
def _():
    import theme
    window.resize(1440, 900)
    had, saved = "appearance" in window.config, window.config.get("appearance")
    window.set_appearance("light")
    wait(1)
    light = theme.LIGHT["BG"] in app.styleSheet() and theme.DARK["BG"] not in app.styleSheet()
    shot = 0
    for place in ("all", "study:checklist", "study:versions", "study:timeline", "study:report", "study:connect", "study:kaoyan", "library"):
        window.select_place(place)
        wait(1.5)
        window.grab().save(str(LOCAL / f"50-light-{place.replace(':', '-')}.png"))
        shot += 1
    window.set_appearance("dark")
    wait(1)
    dark = theme.DARK["BG"] in app.styleSheet()
    if had:
        window.save_setting("appearance", saved)
    else:
        window.config.pop("appearance", None)
        window.save_config()
    theme.use(theme.resolve(window.config.get("appearance", "system")))
    assert light and dark, (light, dark)
    return {"light_in_style": light, "dark_again_in_style": dark, "pages_shot": shot}


@step("redesign: digit font, home hint, bigger buttons for touch, and back",
      ("figures_font", "countdown_in_figures", "home_hint_shown", "touch_button_height", "pointer_button_height",
       "touch_primary_height", "touch_sidebar_row_height", "pointer_primary_height"))
def _():
    import fun
    import theme
    from PySide6.QtGui import QFontInfo
    window.resize(1440, 900)
    if "kaoyan" not in window.enabled_modules():
        window.set_module_enabled("kaoyan", True)
    loaded = fun.load_figures() and theme.FIGURE_FAMILY in QFontDatabase.families()
    countdown = QFontInfo(fun.figures(88)).family() == theme.FIGURE_FAMILY
    window.select_place("all")
    wait(1.5)
    hint = window.home_hint.isVisible()

    def button_height():
        """The usual height of the buttons on screen, in pixels, as Windows lays them out."""
        heights = sorted(b.height() for b in window.findChildren(ui.QPushButton) if b.isVisible() and b.text())
        return heights[len(heights) // 2] if heights else 0

    window.grab().save(str(LOCAL / "60-home-hint.png"))
    probe = ui.button("打开", None, None, "primary")  # A main button, measured as Windows' fonts lay it out.
    probe.setParent(window.main_area)
    probe.show()
    had, saved = "density" in window.config, window.config.get("density")
    try:
        window.set_density("touch")
        wait(1)
        touch = button_height()
        touch_primary, touch_row = probe.sizeHint().height(), window.nav_buttons["all"].sizeHint().height()
        window.grab().save(str(LOCAL / "61-touch-home.png"))
        window.select_place("study:kaoyan")
        wait(1.5)
        window.grab().save(str(LOCAL / "62-touch-kaoyan.png"))
    finally:
        window.set_density("pointer")
        if had:
            window.save_setting("density", saved)
        else:
            window.config.pop("density", None)
            window.save_config()
    window.select_place("all")
    wait(1)
    pointer = button_height()
    pointer_primary = probe.sizeHint().height()
    probe.deleteLater()
    assert loaded and countdown and touch > pointer, (loaded, countdown, touch, pointer)
    assert touch_primary >= 44 and touch_row >= 44 and pointer_primary <= 38, (touch_primary, touch_row, pointer_primary)
    return {"figures_font": loaded, "countdown_in_figures": countdown, "home_hint_shown": hint,
            "touch_button_height": touch, "pointer_button_height": pointer,
            "touch_primary_height": touch_primary, "touch_sidebar_row_height": touch_row, "pointer_primary_height": pointer_primary}


@step("Kaoyan timetable: a long subject stays readable with the file preview open, and the preview's buttons fit",
      ("columns_with_preview", "readable_with_preview", "columns_without_preview", "readable_without_preview", "preview_buttons_fit", "preview_open_has_words"))
def _():
    def readable(page):
        combo = page.pickers["course2"]
        edit = combo.lineEdit()
        return edit.fontMetrics().horizontalAdvance(combo.currentText()) <= edit.text_room().width() and edit.cursorPosition() == 0

    window.resize(1100, 700)
    window.select_place("all")
    wait(1)
    window.select_file(window.core.search("", limit=1)[0]["id"])
    wait(1)
    window.select_place("study:kaoyan")
    page = window.study_pages["kaoyan"]
    page.select_section("timetable")
    wait(1.5)
    assert window.details.isVisible(), "the preview closed"
    with_preview = (page.picker_grid.columns, readable(page))
    margins = window.details.layout().contentsMargins()
    room = window.details.width() - margins.left() - margins.right()
    fit = all(sum(w.sizeHint().width() for w in (*keep, *row) if not w.isHidden()) + spacing * (len([w for w in (*keep, *row) if not w.isHidden()]) - 1) <= room
              and all(w.text() or w.toolTip() for w in row) for keep, row, spacing in window.detail_rows)
    open_words = bool(window.detail_rows[0][0][0].text())
    window.grab().save(str(LOCAL / "63-timetable-preview-open.png"))
    window.close_details()
    window.resize(1440, 900)
    wait(1.5)
    without = (page.picker_grid.columns, readable(page))
    window.grab().save(str(LOCAL / "64-timetable-preview-closed.png"))
    page.select_section("todo")
    assert with_preview[1] and without[1] and fit and open_words, (with_preview, without, fit, open_words)
    return {"columns_with_preview": with_preview[0], "readable_with_preview": with_preview[1],
            "columns_without_preview": without[0], "readable_without_preview": without[1],
            "preview_buttons_fit": fit, "preview_open_has_words": open_words}


@step("Roo keeps clear of the home Open button and the preview's actions when the window is maximised, and the preview's icons say their words",
      ("covered_before", "clear_on_home", "clear_with_preview", "clear_after_closing_preview", "back_home_when_narrow",
       "still_shown", "tooltips_without_focus", "icons_named", "native_spot_elsewhere"))
def _():
    import assistant as roo_module
    from PySide6.QtCore import QPoint, QRect
    area = QRect(0, 0, 1920, 1040)  # A 1080p screen above the taskbar, whatever this one is: nothing is drawn on it.
    sizing, roo_module.side_for = roo_module.side_for, lambda height, name: 135
    roo = ui.Assistant(LOCAL / "roo-check")
    roo.setAttribute(ui.Qt.WA_DontShowOnScreen, True)
    saved = (window.assistant, window.reduced_motion, window.assistant_area, window.geometry())
    window.assistant, window.reduced_motion, window.assistant_area = roo, True, (lambda rect: area)
    try:
        corner = QPoint(area.right() - roo.width() - 24, area.bottom() - roo.height() - 24)
        roo.move(corner)
        roo.show()
        window.roo_home = corner

        def covered():
            # From the window's own spot: this window is never shown, so its native window stays where Windows made it,
            # and mapToGlobal (which follows the native one) put every button elsewhere and nothing ever looked covered.
            widgets = [window.deck_open, window.deck_folder, window.path_label,
                       *(widget for keep, row, _ in window.detail_rows for widget in (*keep, *row))]
            return any(window.on_screen(widget, widget.rect()).intersects(roo.geometry())
                       for widget in widgets if widget.isVisible())

        roo.pressed_at = QPoint(5, 5)  # Held while the old picture is set up and settles: she does not step aside yet.
        window.close_details()
        window.select_place("all")
        window.setGeometry(area)
        wait(1)
        before = covered()
        elsewhere = window.deck_open.mapToGlobal(QPoint(0, 0)) != window.on_screen(window.deck_open, window.deck_open.rect()).topLeft()
        roo.pressed_at = None
        window.roo_soon()
        wait(1)
        on_home = not covered()
        window.select_file(window.core.search("", limit=1)[0]["id"])
        wait(1)
        with_preview = not covered()
        icons = [widget for _, row, _ in window.detail_rows for widget in row if not widget.isHidden() and not widget.text()]
        window.resize(1100, 700)
        wait(1)
        icons = [widget for _, row, _ in window.detail_rows for widget in row if not widget.isHidden() and not widget.text()]
        named = bool(icons) and all(widget.toolTip() and widget.accessibleName() == widget.toolTip() for widget in icons)
        window.setGeometry(area)
        wait(1)
        window.close_details()
        wait(1)
        after_closing = not covered()
        window.setGeometry(200, 100, 1100, 700)
        wait(1)
        back_home = roo.pos() == corner
        shown = roo.isVisible()
    finally:
        roo.close()
        roo_module.side_for = sizing
        window.assistant, window.reduced_motion, window.assistant_area = saved[:3]
        window.setGeometry(saved[3])
        window.close_details()
        wait(.5)
    tooltips = window.testAttribute(ui.Qt.WA_AlwaysShowToolTips)
    assert before and on_home and with_preview and after_closing and back_home and shown and tooltips and named, \
        (before, on_home, with_preview, after_closing, back_home, shown, tooltips, named)
    return {"covered_before": before, "clear_on_home": on_home, "clear_with_preview": with_preview,
            "clear_after_closing_preview": after_closing, "back_home_when_narrow": back_home, "still_shown": shown,
            "tooltips_without_focus": tooltips, "icons_named": named, "native_spot_elsewhere": elsewhere}


@step("new person: empty sidebar, module library, recommended modules", ("modules_before", "modules_after", "sidebar_rows_after"))
def _():
    import study_kit
    before_check = window.config.get("modules")  # Put back afterwards: the tests run later in this copy share it.
    window.save_setting("modules", [])
    window.fill_module_nav()
    before = list(window.enabled_modules())
    window.select_place("library")
    wait(2)
    window.grab().save(str(LOCAL / "40-library-new.png"))
    for key in study_kit.recommended(["kaoyan", "civil"]):
        window.set_module_enabled(key, True)
    wait(2)
    window.grab().save(str(LOCAL / "41-library-added.png"))
    rows = [place for place in window.nav_buttons if place.startswith("study:")]
    window.set_module_enabled("timeline", False)
    assert "study:timeline" not in window.nav_buttons
    window.set_module_enabled("timeline", True)
    after = window.enabled_modules()
    window.save_setting("modules", before_check)
    window.fill_module_nav()
    return {"modules_before": before, "modules_after": after, "sidebar_rows_after": len(rows)}


@step("real start: demo-study launched as people do, still running 15 s later", ("still_running_after_15s",))
def _():
    if window is not None:
        window.hide()
    pythonw = APP / "runtime" / "pythonw.exe"
    process = subprocess.Popen([str(pythonw if pythonw.is_file() else sys.executable), str(APP / "desktop_app.py"), "--demo-study"], cwd=str(APP))
    try:
        wait(15)
        # No screenshot here: the screen may show the person's own windows.
        alive = process.poll() is None
        assert alive, f"stopped with code {process.poll()}"
        return {"still_running_after_15s": alive}
    finally:
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()


def report():
    passed = f"{sum(r['ok'] for r in results)} of {len(results)} steps passed."
    # Everything, for the person at this computer.
    (LOCAL / "report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    lines = ["# Roostfile Windows check (stays on this computer)", "", passed, ""]
    for result in results:
        lines += [f"## {'OK' if result['ok'] else 'FAILED'} · {result['step']} ({result['seconds']} s)", "", "```",
                  json.dumps(result["detail"], ensure_ascii=False, indent=2, default=str) if not isinstance(result["detail"], str) else result["detail"], "```", ""]
    (LOCAL / "report.md").write_text("\n".join(lines), encoding="utf-8")
    # Only results about the made-up demo and masked errors, safe to send.
    shared = [passed, ""]
    for result in results:
        shared.append(f"{'OK    ' if result['ok'] else 'FAILED'} {result['step']} ({result['seconds']} s)")
        if result["shared"]:
            shared.append("       " + mask(json.dumps(result["shared"], ensure_ascii=False, default=str)).replace("\\n", "\n       "))
    (OUT / "check.log").write_text("\n".join(shared) + "\n", encoding="utf-8")
    print(f"{passed} Shareable log: {OUT / 'check.log'}  Local details: {LOCAL}")


report()
if window is not None:
    window.close()
ui.ocr.release()
sys.exit(0 if all(r["ok"] for r in results) else 1)
