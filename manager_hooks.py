"""What runs after each scan, behind the window: fingerprints, writing snapshots, and what Roo should say.

Each 0.4 module keeps its own "already said" record, so a file is announced once. Roo says only what
matters to the person (a newer version and what changed, a date, a mistake photo filed, an invoice,
an advisor's revision), at most a few lines per scan; a plain new file stays quiet.
No Qt: the window runs after_scan() on a thread and shows the lines it returns.
"""
from __future__ import annotations

import importlib
import traceback

MAX_LINES = 3
_MISTAKES_STATE = {}  # mistakes.new_mistake_lines remembers the archive's last fingerprint here, to skip quiet scans.


def _module(name):
    try:
        return importlib.import_module(name)
    except Exception:
        return None


def _lines(call):
    try:
        found = call()
    except Exception:
        traceback.print_exc()
        return []
    if isinstance(found, str):
        return [found] if found else []
    lines = []
    for line in found or []:
        text = line.get("text") if isinstance(line, dict) else line  # arrivals gives {text, file_id, kind}.
        if isinstance(text, str) and text:
            lines.append(text)
    return lines


def after_scan(core, data_dir, lang, changed_ids=None, cancel=None) -> list[str]:
    """Runs the slow follow-ups and returns at most MAX_LINES lines for Roo, most important first."""
    try:
        core.fill_fingerprints(limit=3000, cancel=cancel)
    except Exception:
        traceback.print_exc()
    drafts = _module("drafts")
    if drafts is not None:
        try:
            rows = [{"id": file_id} for file_id in changed_ids] if changed_ids is not None else None
            drafts.take_snapshots(core, data_dir, rows=rows)
        except Exception:
            traceback.print_exc()
    lines = []
    if drafts is not None:
        lines += _lines(lambda: drafts.draft_lines(core, data_dir, lang))
    invoices = _module("invoices")
    if invoices is not None:
        lines += _lines(lambda: invoices.invoice_lines(core, data_dir, lang))
    arrivals = _module("arrivals")
    if arrivals is not None:
        # The window's own archive: every folder counts.
        lines += _lines(lambda: arrivals.announcements(core, data_dir, lang))
    mistakes = _module("mistakes")
    if mistakes is not None:
        lines += _lines(lambda: mistakes.new_mistake_lines(core, data_dir, lang, _MISTAKES_STATE))
    seen, out = set(), []
    for line in lines:
        if line not in seen:
            seen.add(line)
            out.append(line)
    return out[:MAX_LINES]
