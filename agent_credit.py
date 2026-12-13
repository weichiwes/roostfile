"""One sentence per reply that says what Roostfile itself did, for the assistant to pass on to the person.

When WorkBuddy, Doubao or Claude answers from the archive, the person sees only the assistant's chat.
They should still know which part came from their own files: the search over everything on this
computer, the words read out of a photo, the copy received in WeChat, the newer version. So every
reply of the main tools carries "roostfile_did", in the interface language, and search results say
how each file was found ("found_by"). The assistant writes the answer; this says what it stood on.
"""
from __future__ import annotations

import json
from pathlib import Path

ARCHIVE_EXTS = {".zip", ".7z", ".rar", ".tar", ".gz"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".avif"}
FIELD = "roostfile_did"
GROUP_WORDS = {"mistakes": "{n} mistakes", "scope": "{n} on what is tested", "papers": "{n} papers", "notes": "{n} notes",
               "schedules": "{n} schedules", "ai_notes": "{n} AI notes", "other": "{n} other"}


def language(data_dir) -> str:
    try:
        found = json.loads((Path(data_dir) / "ui-state.json").read_text(encoding="utf-8")).get("language")
    except (OSError, ValueError, AttributeError):
        found = None
    return "zh" if found == "zh" else "en"


def words(lang, text, **values) -> str:
    """The wording in words_agent.py, without touching the window's language setting."""
    if lang == "zh":
        import words_agent
        text = words_agent.WORDS.get(text, text)
    return text.format(**values) if values else text


def found_by(name, terms, lang, from_picture=False) -> str | None:
    """How a search found a file: its name, its text, words read from a picture, or text inside a zip.

    from_picture: the text was read from the page images, as for a scanned PDF with no text of its own."""
    if not terms:
        return None
    lowered = str(name).casefold()
    if any(str(term).casefold() in lowered for term in terms):
        return words(lang, "its name")
    ext = Path(str(name)).suffix.casefold()
    if ext in IMAGE_EXTS or from_picture:
        return words(lang, "words read from the picture")
    if ext in ARCHIVE_EXTS:
        return words(lang, "text inside the zip")
    return words(lang, "text inside the file")


def library_size(server, core) -> int:
    hidden = server.hidden_sources(core)
    with core._connect() as db:
        if hidden:
            marks = ",".join("?" * len(hidden))
            row = db.execute(f"SELECT COUNT(*) FROM files WHERE missing=0 AND source_id NOT IN ({marks})", sorted(hidden)).fetchone()
        else:
            row = db.execute("SELECT COUNT(*) FROM files WHERE missing=0").fetchone()
    return int(row[0])


def _seconds(seconds) -> str:
    return f"{max(seconds, 0.01):.2f}".rstrip("0").rstrip(".")


def _join(lang, parts) -> str:
    return ("；" if lang == "zh" else "; ").join(parts)


def _end(lang, sentence) -> str:
    return sentence + ("。" if lang == "zh" else ".")


def did(server, name, arguments, reply, seconds) -> str | None:
    """The sentence for this reply, or None for tools where the assistant's own words say enough."""
    if not isinstance(reply, dict):
        return None
    lang = language(server.data_dir)
    arguments = arguments if isinstance(arguments, dict) else {}
    if name in ("search_files", "ask_files"):
        total = library_size(server, server.archive())
        files = reply.get("files") or []
        if not files:
            return _end(lang, words(lang, "Roostfile searched {total} files on this computer and found nothing", total=total))
        head = words(lang, "Roostfile searched {total} files on this computer in {seconds} s and found {found}",
                     total=total, seconds=_seconds(seconds), found=reply.get("total", len(files)))
        counts = {}
        for entry in files:
            counts[entry.get("found_by")] = counts.get(entry.get("found_by"), 0) + 1
        extras = []
        for key, text in (("words read from the picture", "{n} found by words it read from pictures"),
                          ("text inside the zip", "{n} found inside zip files"),
                          ("text inside the file", "{n} found by the text inside, not the name")):
            n = counts.get(words(lang, key), 0)
            if n:
                extras.append(words(lang, text, n=n))
        received = sum(1 for entry in files if entry.get("from"))
        if received:
            extras.append(words(lang, "{n} received in WeChat or QQ", n=received))
        newer = sum(1 for entry in files if entry.get("newer_version"))
        if newer:
            extras.append(words(lang, "{n} have a newer version, marked", n=newer))
        return _end(lang, head + (("：" if lang == "zh" else ": ") + _join(lang, extras) if extras else ""))
    if name == "read_file_text":
        file = reply.get("name") or ""
        image = Path(file).suffix.casefold() in IMAGE_EXTS
        if arguments.get("query") and "passages" in reply:
            return _end(lang, words(lang, "Roostfile read {file} and picked the {n} passages about {query}",
                                    file=file, n=len(reply.get("passages") or []), query=arguments["query"]))
        return _end(lang, words(lang, "Roostfile read the words in the picture {file}" if image else "Roostfile read the text of {file}", file=file))
    if name == "subject_pack":
        groups = reply.get("groups") or {}
        kept = sum(len(items) for items in groups.values())
        older = sum(item.get("older_left_out", 0) for items in groups.values() for item in items)
        parts = [words(lang, GROUP_WORDS.get(key, "{n} other"), n=len(items)) for key, items in groups.items() if items]
        sentence = words(lang, "Roostfile sorted {kept} files for {subject}", kept=kept, subject=reply.get("subject", ""))
        if parts:
            sentence += ("：" if lang == "zh" else ": ") + ("、" if lang == "zh" else ", ").join(parts)
        if older:
            sentence += ("；" if lang == "zh" else "; ") + words(lang, "{n} older versions left out", n=older)
        return _end(lang, sentence)
    if name == "library_overview":
        return _end(lang, words(lang, "Roostfile has read {files} files from {folders} folders on this computer",
                                files=reply.get("files", 0), folders=len(reply.get("folders") or [])))
    if name == "recent_files":
        return _end(lang, words(lang, "Roostfile listed {n} files received or changed in the last {days} days",
                                n=len(reply.get("files") or []), days=reply.get("days", "")))
    if name == "today_brief":
        return _end(lang, words(lang, "Roostfile put together today's brief from your files"))
    if name == "mistake_book":
        items = reply.get("items") or []
        photos = sum(1 for item in items if item.get("source_type") in ("photo", "scan"))
        sentence = words(lang, "Roostfile found {total} mistakes ({questions} different questions) in your photos and notes",
                         total=reply.get("total", len(items)), questions=reply.get("questions", len(items)))
        extras = []
        if photos:
            extras.append(words(lang, "{n} read from photos on this computer", n=photos))
        again = int(reply.get("total", len(items)) or 0) - int(reply.get("questions", len(items)) or 0)
        if again > 0:
            extras.append(words(lang, "{n} photos were a question photographed again, not counted twice", n=again))
        return _end(lang, sentence + (("：" if lang == "zh" else ": ") + _join(lang, extras) if extras else ""))
    if name == "new_files":
        files = reply.get("files") or []
        versions = sum(1 for entry in files if any(note.get("kind") == "new_version" for note in entry.get("notes") or []))
        dated = sum(1 for entry in files if any(note.get("kind") == "dates" for note in entry.get("notes") or []))
        same = sum(1 for entry in files if any(note.get("kind") == "same_as" for note in entry.get("notes") or []))
        extras = [words(lang, text, n=n) for n, text in ((versions, "{n} newer versions of files you have"),
                                                         (dated, "{n} with dates in them"), (same, "{n} identical to ones you have"))
                  if n]
        sentence = words(lang, "Roostfile looked at the {n} files that arrived in the last {days} days", n=len(files), days=reply.get("days", ""))
        return _end(lang, sentence + (("：" if lang == "zh" else ": ") + _join(lang, extras) if extras else ""))
    if name == "invoices":
        totals = reply.get("totals") or {}
        sentence = words(lang, "Roostfile found {n} invoices in your files", n=totals.get("count", 0))
        extras = []
        if reply.get("duplicates"):
            extras.append(words(lang, "{n} of them saved more than once, counted once", n=len(reply["duplicates"])))
        if reply.get("already_claimed"):
            extras.append(words(lang, "{n} claimed before", n=len(reply["already_claimed"])))
        return _end(lang, sentence + (("：" if lang == "zh" else ": ") + _join(lang, extras) if extras else ""))
    if name == "advisor_round" and reply.get("based_on"):
        summary = reply.get("summary") or {}
        return _end(lang, words(lang, "Roostfile found that {file} was edited from {base}, with {comments} comments, {changed} of them on paragraphs you have rewritten since",
                                file=(reply.get("revision") or {}).get("name", ""), base=reply["based_on"].get("name", ""),
                                comments=summary.get("comments", 0), changed=summary.get("already_changed", 0)))
    if name == "save_note":
        saved = Path(str(reply.get("saved") or ""))
        return _end(lang, words(lang, "Roostfile saved the note as {file} in {folder}; a search will find it later",
                                file=saved.name, folder=saved.parent.name))
    return None
