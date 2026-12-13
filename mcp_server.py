"""Lets tools you connect work with your archive, through the Model Context Protocol.

It speaks JSON-RPC over stdin and stdout, so it opens no network connection. A tool
such as Claude Desktop starts it as a child process. Nothing is available until
"Let connected tools read this archive" is on in Settings, and changing anything
needs a second switch. Both are read for every request, so turning one off takes
effect at once. Only the archive is reachable, never files that were not added.
When a switch is off and Roostfile's window is running, the first refused call
opens the window's Allow dialog (agent_bridge.py) and waits for the person.
roostfile_cli.py offers the same tools on a command line.
"""
import argparse
from datetime import datetime
import json
import re
from pathlib import Path
import sys
import time

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import agent_bridge
import agent_credit
from offline import enforce_offline
from core import ArchiveCore, _normal, _within as study_within, data_location, query_terms, zip_documents
from search_ux import IMAGE_EXTS, parse_query

NAME = "roostfile"
VERSION = "0.4.1"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2024-11-05")
MAX_RESULTS = 50
MAX_TEXT = 20_000  # The most one read_file_text call returns.
READ_TEXT = 4_000  # What it returns when the tool does not ask for more.
SNIPPET = 160  # Characters of matching text shown with each search result, around where most of the words are.
NOTE_LIMIT = 100_000  # The longest note an assistant may save.
PASSAGE = 160  # Characters kept on each side of a match, when reading by query.
# Every reply lands in the connected AI's context, which the person pays for. So search
# shows a short snippet per file, and reading starts small and can return just the
# passages that match, instead of whole documents.
NOT_ALLOWED = ("Roostfile has not allowed this. Run `roostfile connect --client <your name>` and ask the person to click "
               "Allow in the Roostfile window, or turn it on in Settings, under connected tools.")
NOT_ALLOWED_WRITE = ("Roostfile allows reading but not changes. Run `roostfile connect --client <your name> --write` and ask the "
                     "person to click Allow with \"Organise and save notes\" ticked.")
# For assistants that read MCP server instructions; the skill says the same (agent-skill/roostfile/SKILL.md).
INSTRUCTIONS = ("Roostfile is the person's own file archive on this computer. It has already read the names and text of the "
                "person's files, the words in their photos and scans, and what is inside their zip files, so search it before "
                "listing folders or opening files yourself: one search usually answers, and a result's snippet often holds the "
                "answer, so read a file only when it does not. Most replies carry roostfile_did: one sentence, "
                "in the person's language, saying what Roostfile did (how many files it searched, words it read from pictures, "
                "copies received in WeChat, newer versions). Pass it on near the start of your answer, and when you list files, "
                "say how each was found (found_by), so the person can tell what came from their files and what you wrote.")
TOOLS = (
    {"name": "ask_files",
     "description": "Ask the archive a question in the person's own words, a whole sentence, uncut: "
                    "老师在微信里发的大学物理复习安排第七周考什么. Roostfile picks the words its files actually contain, "
                    "ranks files by how much of the question they hold, and returns each with the passage that answers it "
                    "(passage), how it was found (found_by: name, text, words read from a picture or scan, text inside a zip) "
                    "and the zip member (inside). Usually the first file's passage is the answer: use this first, and "
                    "search_files when you want a list by words.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "required": ["question"], "properties": {
         "question": {"type": "string", "description": "The question as the person said it"},
         "limit": {"type": "integer", "description": "Most files, up to 20", "default": 5}}}},
    {"name": "search_files",
     "description": "Search the archive by words in file names, text and tags, the way the person says it: 上周 背影, 三月 发票, "
                    "去年 期中 答案, 图片 准考证 all work (time and type words become filters). Common short names are understood "
                    "(高数, 计组, 毛概…). If no file has every word, files with some of them come back, marked. Each result has a "
                    "short snippet around the match, which often answers the question without reading the file, and says when "
                    "a newer version of it exists or where it came from (WeChat, QQ). 微信, QQ, 下载, 桌面, 扫描, 拍的 say where a file "
                    "came from or what it is: those files are listed first (listed_first) instead of the word being searched for. "
                    "第七周 also finds 第7周. A zip's result names the document inside it that matched (inside) and others "
                    "with some of the words (also_inside).",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "required": ["query"], "properties": {
         "query": {"type": "string", "description": "The words to look for; may be \"\" to list by folder, type or time"},
         "limit": {"type": "integer", "description": f"Most results to return, up to {MAX_RESULTS}. Keep it small.", "default": 10},
         "latest_only": {"type": "boolean", "description": "Show each document once, as its newest version", "default": False},
         "folder": {"type": "string", "description": "Only files inside this folder (a full path, or part of one such as 考研/政治)"},
         "type": {"type": "string", "description": "Only this kind: pdf, 图片/images, 文档/documents, 表格/spreadsheets, 演示/slides"}}}},
    {"name": "read_file_text",
     "description": "Read the text of a file found by search_files, including words read from images. "
                    "To save context, pass query to get only the passages that mention those words. "
                    f"Without it, {READ_TEXT} characters come back at a time; continue from next_offset only if you need more.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "required": ["file_id"], "properties": {
         "file_id": {"type": "integer"},
         "query": {"type": "string", "description": "Return only the passages around these words"},
         "offset": {"type": "integer", "description": "Character to start from", "default": 0},
         "max_chars": {"type": "integer", "description": f"Most characters to return, up to {MAX_TEXT}", "default": READ_TEXT}}}},
    {"name": "library_overview",
     "description": "What the archive holds: the folders it reads with their file counts, the most common file types, "
                    "the newest files, and whether a scan is still reading. Call it first to get your bearings.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "recent_files",
     "description": "Files changed or added most recently, newest first, such as what just arrived from WeChat or a download.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {
         "days": {"type": "integer", "description": "How many days back, up to 365", "default": 7},
         "limit": {"type": "integer", "description": f"Most results, up to {MAX_RESULTS}", "default": 20}}}},
    {"name": "suggest_folders",
     "description": "Folders on this computer that probably hold the person's files (Desktop, Documents, Downloads, Pictures, "
                    "WeChat and QQ files, cloud drive folders, Zotero, folders at the top of other drives such as D:\\资料), "
                    "each marked added or not. Nothing is read or added: "
                    "to add some, run `roostfile connect --folder <path>` so the person can confirm in Roostfile.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "make_pack",
     "description": "Put files together for one purpose without moving them: a folder of shortcuts (or, with mode copies, "
                    "copies to send or hand in) in Documents\\栖档整理\\<title>, the newest version of each and one of each set "
                    "of identical copies. Give file_ids from a search, or a query (a subject, 复试材料, 职称). Adding to an existing "
                    "pack keeps what is there. Needs the person's permission for changes. The person's files never move.",
     "annotations": {"readOnlyHint": False, "destructiveHint": False},
     "inputSchema": {"type": "object", "required": ["title"], "properties": {
         "title": {"type": "string", "description": "The pack's name, such as 复试材料包 or 期末·大学物理"},
         "file_ids": {"type": "array", "items": {"type": "integer"}, "description": "Files to put in"},
         "query": {"type": "string", "description": "Or: words for the files to put in", "default": ""},
         "mode": {"type": "string", "enum": ["shortcuts", "copies"], "default": "shortcuts"}}}},
    {"name": "list_packs", "description": "The packs made so far, with their folders.",
     "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object", "properties": {}}},
    {"name": "propose_moves",
     "description": "Propose moving or renaming files, or setting copies aside, for the person to confirm in the Roostfile window. "
                    "Only works when the person turned on \"let assistants propose moves\" in Roostfile's settings. Nothing moves "
                    "until they click Allow; every plan can be undone with undo_moves; nothing is ever deleted (set_aside puts a "
                    "file in a 栖档回收区 folder beside it). Use it instead of moving files with shell commands. Returns plan_id; "
                    "ask the person to look at the window, then call move_status.",
     "annotations": {"readOnlyHint": False, "destructiveHint": False},
     "inputSchema": {"type": "object", "properties": {
         "moves": {"type": "array", "description": "Each {file_id, folder (absolute, or relative to the folder the file is in), name (optional new name)}",
                   "items": {"type": "object", "properties": {"file_id": {"type": "integer"}, "folder": {"type": "string"}, "name": {"type": "string"}},
                             "required": ["file_id"]}},
         "set_aside": {"type": "array", "items": {"type": "integer"}, "description": "File ids to put in 栖档回收区, such as identical copies"},
         "reason": {"type": "string", "description": "One line the person sees, such as 按科目整理下载文件夹"}}}},
    {"name": "move_status", "description": "Whether the person allowed a move plan, and what happened to each file.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "required": ["plan_id"], "properties": {"plan_id": {"type": "string"}}}},
    {"name": "undo_moves", "description": "Put every file a move plan moved back where it was.",
     "annotations": {"readOnlyHint": False, "destructiveHint": False},
     "inputSchema": {"type": "object", "required": ["plan_id"], "properties": {"plan_id": {"type": "string"}}}},
    {"name": "list_collections", "description": "List the collections the person has made.",
     "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_collection_files", "description": "List the files in one collection.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "required": ["collection"], "properties": {"collection": {"type": "string", "description": "The collection's name"}}}},
    {"name": "list_linked_files", "description": "List the files the person has linked to this one, directly or through others, which usually belong to the same piece of work.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "required": ["file_id"], "properties": {"file_id": {"type": "integer"}}}},
    {"name": "link_files", "description": "Link files that belong together. Files are never moved. Needs write access in Settings.",
     "annotations": {"readOnlyHint": False, "destructiveHint": False},
     "inputSchema": {"type": "object", "required": ["file_ids"], "properties": {
         "file_ids": {"type": "array", "items": {"type": "integer"}, "description": "Two or more files. The first is linked to each of the others."}}}},
    {"name": "unlink_files", "description": "Undo link_files: untie files that were linked by mistake. Files are never moved. Needs write access in Settings.",
     "annotations": {"readOnlyHint": False, "destructiveHint": False},
     "inputSchema": {"type": "object", "required": ["file_ids"], "properties": {
         "file_ids": {"type": "array", "items": {"type": "integer"}, "description": "The first file is untied from each of the others."}}}},
    {"name": "remove_from_collection", "description": "Take files out of a collection. The files stay where they are. Needs write access in Settings.",
     "annotations": {"readOnlyHint": False, "destructiveHint": False},
     "inputSchema": {"type": "object", "required": ["collection", "file_ids"], "properties": {
         "collection": {"type": "string"}, "file_ids": {"type": "array", "items": {"type": "integer"}}}}},
    {"name": "add_to_collection", "description": "Add files to a collection, creating it if needed. Files are never moved. Needs write access in Settings.",
     "annotations": {"readOnlyHint": False, "destructiveHint": False},
     "inputSchema": {"type": "object", "required": ["collection", "file_ids"], "properties": {
         "collection": {"type": "string"}, "file_ids": {"type": "array", "items": {"type": "integer"}}}}},
    {"name": "save_note",
     "description": "Save something you wrote for the person, such as a review list, practice questions or a summary, as a new "
                    "Markdown file in their AI notes folder inside the archive, so they can find it in Roostfile later. "
                    "Never changes an existing file. Name the sources you used inside the note. Needs write access in Settings.",
     "annotations": {"readOnlyHint": False, "destructiveHint": False},
     "inputSchema": {"type": "object", "required": ["title", "text"], "properties": {
         "title": {"type": "string", "description": "A short title, used as the file name, such as 12月13日 马原错题复习"},
         "text": {"type": "string", "description": f"The note in Markdown, up to {NOTE_LIMIT} characters"}}}},
)


# Modules with more tools, each with TOOLS and call(server, name, arguments): the study kit, and 0.4's
# file management (new files and versions, mistake book, invoices, advisor rounds and writing snapshots).
EXTENSION_MODULES = ("mcp_study", "arrivals", "mistakes", "invoices", "drafts")


def _extensions():
    import importlib
    found = []
    for name in EXTENSION_MODULES:
        try:
            module = importlib.import_module(name)
        except Exception:  # A missing or broken extra never takes the server down; its tools are just not offered.
            continue
        if getattr(module, "TOOLS", None) and callable(getattr(module, "call", None)):
            found.append(module)
    return found


EXTENSIONS = _extensions()
EXTENSION = next((module for module in EXTENSIONS if module.__name__ == "mcp_study"), None)  # Kept for older callers.
ALL_TOOLS = TOOLS + tuple(tool for module in EXTENSIONS for tool in module.TOOLS)


def _when(stamp):
    try:
        return datetime.fromtimestamp(float(stamp)).isoformat(timespec="minutes") if stamp else None
    except (OSError, OverflowError, ValueError, TypeError):
        return None


# Short names people use for subjects, and what files call them.
SYNONYMS = {
    "高数": ("高数", "高等数学"), "线代": ("线代", "线性代数"), "概率论": ("概率论", "概率统计"), "大英": ("大英", "大学英语"),
    "思政": ("思政", "毛概", "马原", "思修", "史纲", "思想道德"), "毛概": ("毛概", "毛泽东思想"), "马原": ("马原", "马克思主义基本原理"),
    "英一": ("英一", "英语一"), "英二": ("英二", "英语二"), "数一": ("数一", "数学一"), "数二": ("数二", "数学二"),
    "计组": ("计组", "计算机组成"), "计网": ("计网", "计算机网络"), "os": ("os", "操作系统"), "数据结构": ("数据结构", "数构"),
    "408": ("408", "计算机综合"), "四级": ("四级", "cet4", "cet-4"), "六级": ("六级", "cet6", "cet-6"),
    "肖四": ("肖四", "肖秀荣"), "肖八": ("肖八", "肖秀荣"),
    **dict.fromkeys(("往年卷", "往年题", "往年试卷", "往年试题", "历年卷", "历年试卷"),
                    ("往年卷", "往年题", "往年试卷", "往年试题", "历年卷", "历年试卷", "历年真题")),
}
_CN_MONTH = re.compile(r"(?<![0-9一二三四五六七八九十])(十[一二]?|[一二三四五六七八九])月份?(?:的)?")
_CN_DIGIT = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12}


def _month_words(query):
    """三月份的发票 → 3月 发票: files write months in digits."""
    return _CN_MONTH.sub(lambda found: f" {_CN_DIGIT[found.group(1)]}月 ", query)


# 第七周 and 第7周 are the same week: a file may write either, so a search tries both.
_CN_NUMERALS = "零一二三四五六七八九"
_ORDINAL = re.compile(r"第([一二三四五六七八九十两]{1,3}|[0-9]{1,3})(?=[周章节题讲课套单元次篇部页卷版期])")


def _cn_number(text):
    text = text.replace("两", "二")
    if text == "十":
        return 10
    if "十" in text:
        tens, _, ones = text.partition("十")
        if len(tens) > 1 or len(ones) > 1:
            return None
        return (_CN_NUMERALS.index(tens) if tens else 1) * 10 + (_CN_NUMERALS.index(ones) if ones else 0)
    return _CN_NUMERALS.index(text) if len(text) == 1 else None


def _cn_numeral(number):
    if number < 10:
        return _CN_NUMERALS[number]
    tens, ones = divmod(number, 10)
    return ("" if tens == 1 else _CN_NUMERALS[tens]) + "十" + (_CN_NUMERALS[ones] if ones else "") if tens < 10 else None


def _swap_ordinal(found):
    value = found.group(1)
    if value.isdigit():
        number = int(value)
        other = _cn_numeral(number) if 0 < number < 100 else None
    else:
        number = _cn_number(value)
        other = str(number) if number else None
    return f"第{other}" if other else found.group(0)


def _variants(term):
    """The ways a file may write a word: subject short names (SYNONYMS), and 第七周 / 第7周."""
    options = list(SYNONYMS.get(term, (term,)))
    for option in list(options):
        other = _ORDINAL.sub(_swap_ordinal, option)
        if other not in options:
            options.append(other)
    return tuple(options)


# Words that say where a file came from or what it is, not what it says. They order the results
# (those files first) instead of being searched for, since a file rarely contains the word 微信.
_PLACE_WORDS = {
    **dict.fromkeys(("微信", "微信里", "微信里的", "微信上", "微信群", "微信群里", "微信发的", "wechat"), "wechat"),
    **dict.fromkeys(("qq", "qq里", "qq上", "qq群", "qq群里", "qq发的"), "qq"),
    **dict.fromkeys(("下载", "下载的", "下载里", "下载里的", "downloads"), "downloads"),
    **dict.fromkeys(("桌面", "桌面上", "桌面上的", "desktop"), "desktop"),
    **dict.fromkeys(("扫描", "扫描件", "扫描的", "扫过的", "扫描过", "扫描过的", "scan", "scanned"), "scan"),
    **dict.fromkeys(("拍的", "拍过", "拍过的", "手机拍的", "拍照", "拍下来的"), "photo"),
}
PLACE_LABELS = {"wechat": "received in WeChat", "qq": "received in QQ", "downloads": "in Downloads", "desktop": "on the desktop",
                "scan": "scans (words read from the picture)", "photo": "photos"}


def _place_words(text):
    """(the query without its place words, [hint, ...])"""
    kept, hints = [], []
    for word in str(text).split():
        hint = _PLACE_WORDS.get(_normal(word))
        if hint:
            if hint not in hints:
                hints.append(hint)
        else:
            kept.append(word)
    return " ".join(kept), hints


def _fits(row, hint):
    parts = {part.casefold() for part in re.split(r"[\\/]", str(row.get("path") or ""))}
    ext = str(row.get("ext") or "").casefold()
    if hint in ("wechat", "qq"):
        return _origin(row.get("path") or "") == ("WeChat" if hint == "wechat" else "QQ")
    if hint == "downloads":
        return bool(parts & {"downloads", "下载"})
    if hint == "desktop":
        return bool(parts & {"desktop", "桌面"})
    if hint == "scan":
        return row.get("extraction_status") == "ocr" or ext in IMAGE_EXTS or "扫描" in str(row.get("name") or "")
    return ext in IMAGE_EXTS  # photo


def _snippet(text, terms, size=SNIPPET, name="", weights=None):
    """The stretch of text, size characters long, holding the most different words of the search; None when none is in it.

    Words already in the file's name count for less: the name is shown anyway, so the snippet shows what it does not say."""
    named = _normal(name)
    normal, where = _normal_index(text)
    at = (lambda index: index) if where is None else (lambda index: where[min(index, len(where) - 1)] if where else 0)
    hits = []
    for number, term in enumerate(dict.fromkeys(term for term in terms if term)):
        index = normal.find(term)
        while index >= 0 and len(hits) < 4000:
            hits.append((at(index), number))
            index = normal.find(term, index + max(1, len(term)))
    if not hits:
        return None
    hits.sort()
    unique = list(dict.fromkeys(term for term in terms if term))
    in_name = {number for number, term in enumerate(unique) if named and term in named}
    weight = [float((weights or {}).get(term, 1.0)) for term in unique]
    reach = size * 3 // 4
    best, best_score, last = 0, (-1, -1, -1), 0
    for first in range(len(hits)):
        while last < len(hits) and hits[last][0] < hits[first][0] + reach:
            last += 1
        window = hits[first:last]
        numbers = {number for _, number in window}
        score = (round(sum(weight[number] for number in numbers - in_name), 6), len(numbers), len(window))
        if score > best_score:
            best, best_score = first, score
    window = [hit for hit in hits[best:] if hit[0] < hits[best][0] + reach]
    outside = [(position, number) for position, number in window if number not in in_name]
    anchor = min(outside, key=lambda hit: (-weight[hit[1]], hit[0]))[0] if outside else hits[best][0]
    low = max(0, anchor - size // 4)
    high = min(len(text), low + size * 2)
    piece = _compact(text[low:high])[:size]
    more = len(_compact(text[low:low + size * 3])) > len(piece)
    return ("…" if low else "") + piece + ("…" if more else "")


def _zip_match(path, terms):
    """(member name, snippet, [other members with some of the words]) for the document inside a zip
    that has the most of the words, or None."""
    try:
        documents = zip_documents(path)
    except Exception:
        return None  # Gone, damaged or locked: the archive's own snippet still stands.
    scored = []
    for name, text in documents:
        normal = _normal(text)
        found = [term for term in dict.fromkeys(terms) if term and term in normal]
        if found:
            scored.append(((len(found), sum(normal.count(term) for term in found)), name, text))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)  # Stable: equal scores keep the archive's order.
    _, name, text = scored[0]
    return name, _snippet(text, terms), [other for _, other, _ in scored[1:6]]


def _origin(path):
    lowered = str(path).replace("\\", "/").casefold()
    if "wechat files" in lowered or "xwechat_files" in lowered or "wxwork files" in lowered:
        return "WeChat"
    if "tencent files" in lowered or "/qq/" in lowered or "mobilefile" in lowered:
        return "QQ"
    return None


def _compact(text):
    return " ".join(str(text).split())


def _normal_index(text):
    """The text as search sees it, and for each of its characters the original position."""
    normal = _normal(text)
    if len(normal) == len(text):
        return normal, None  # Nothing changed length, so positions line up.
    pieces, where = [], []
    for position, char in enumerate(text):
        folded = _normal(char)
        pieces.append(folded)
        where.extend([position] * len(folded))
    return "".join(pieces), where


def _passages(text, terms, side, budget, start=0):
    """The stretches of text around each match, merged where they overlap, until budget characters are used.

    Returns the passages (each with its offset in the original text), how many matches there are
    from start on, and where to continue when the budget ran out first.
    """
    normal, where = _normal_index(text)
    at = (lambda index: index) if where is None else (lambda index: where[min(index, len(where) - 1)] if where else 0)
    spans = []
    for term in dict.fromkeys(terms):
        index = normal.find(term)
        while index >= 0:
            first, last = at(index), at(index + len(term) - 1) + 1
            if first >= start:
                spans.append((first, last))
            index = normal.find(term, index + max(1, len(term)))
    spans.sort()
    merged = []
    for first, last in spans:
        low, high = max(start, first - side), min(len(text), last + side)
        if merged and low <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], high)
        else:
            merged.append([low, high])
    passages, used, next_offset = [], 0, None
    for low, high in merged:
        if used >= budget:
            next_offset = low
            break
        piece = _compact(text[low:high])
        if used + len(piece) > budget:
            if passages:
                next_offset = low  # The whole passage comes next time.
                break
            # One passage longer than the budget, from many matches close together: send its start.
            # Compacting only shortens text, so low + budget is never past what was sent.
            piece, high = piece[:budget], low + budget
            next_offset = high
        passages.append({"offset": low, "text": ("…" if low else "") + piece + ("…" if high < len(text) else "")})
        used += len(piece)
    return {"matches": len(spans), "passages": passages, "next_offset": next_offset}


class ToolError(Exception):
    """A problem the connected tool should show or act on, not a protocol failure."""


ASK_SECONDS = 45  # How long a tool call waits for the Allow window: under the 60 s many MCP clients allow a call.


class Server:
    def __init__(self, data_dir, ask=False):
        self.data_dir = Path(data_dir)
        self.core = None
        # Run by a connected app (main()), a call the switches refuse opens the same Allow window
        # `roostfile connect` does, if Roostfile's window is running. Asked once per session each way.
        self.ask = ask
        self.client = "An AI assistant"
        self.asked = set()

    def ask_person(self, write):
        """Puts the request in the window and waits. Whether it was allowed. Never starts the window."""
        key = "write" if write else "read"
        if not self.ask or key in self.asked or not agent_bridge.app_running(self.data_dir):
            return False
        self.asked.add(key)
        request = agent_bridge.submit(self.data_dir, self.client, read=True, write=write)
        # Not withdrawn on timeout: if the person clicks Allow later, the next call simply works.
        answer = agent_bridge.wait(self.data_dir, request, ASK_SECONDS, withdraw_on_timeout=False)
        return bool(answer and answer.get("allowed"))

    def can_write(self):
        return self.allowed("mcp_write") or (self.ask_person(write=True) and self.allowed("mcp_write"))

    def allowed(self, key):
        try:
            return json.loads((self.data_dir / "ui-state.json").read_text(encoding="utf-8")).get(key) is True
        except (OSError, ValueError, AttributeError):
            return False

    def archive(self):
        if not self.allowed("mcp") and not (self.ask_person(write=False) and self.allowed("mcp")):
            raise ToolError(NOT_ALLOWED)
        if self.core is None:
            self.core = ArchiveCore(self.data_dir)
        return self.core

    def hidden_sources(self, core):
        """Folders the person keeps from connected tools, read for every request like the switches."""
        try:
            paths = set(json.loads((self.data_dir / "ui-state.json").read_text(encoding="utf-8")).get("mcp_hidden_sources") or [])
        except (OSError, ValueError, AttributeError, TypeError):
            paths = set()
        return {source["id"] for source in core.sources() if source["path"] in paths}

    def visible(self, core, rows):
        hidden = self.hidden_sources(core)
        return [row for row in rows if row["source_id"] not in hidden]

    def visible_file(self, core, file_id):
        row = core.get_file(int(file_id))
        return row if row is not None and self.visible(core, [row]) else None

    @staticmethod
    def summary(row):
        try:
            modified = datetime.fromtimestamp(row["mtime"]).isoformat(timespec="seconds")
        except (OSError, OverflowError, ValueError):
            modified = None  # Windows has no date for a file from before 1970.
        return {"id": row["id"], "name": row["name"], "path": row["path"], "type": row["kind"], "tags": row["tags"],
                "modified": modified, "missing": bool(row["missing"])}

    def collection_named(self, core, name):
        wanted = str(name).strip().casefold()
        found = next((row for row in core.collections() if row["name"].casefold() == wanted), None)
        if found is None:
            raise ToolError(f'There is no collection called "{name}".')
        return found

    def find_rows(self, core, query, limit, exts=None, after=None, before=None, folder=None):
        """Rows for a query as a person says it: synonyms tried, and every word not required when none has them all.

        Returns (rows, terms used for snippets, how: "all words", "some words" or "listing")."""
        terms = query_terms(query)
        wanted = limit + MAX_RESULTS  # Room for hidden folders and the folder filter.
        def page(text):
            rows = core.search_page(text, exts=exts, after=after, before=before, limit=wanted)["rows"]
            rows = self.visible(core, rows)
            if folder:
                needle = _normal(str(folder).replace("\\", "/"))
                rows = [row for row in rows if needle in _normal(str(row["path"]).replace("\\", "/"))]
            return rows
        if not terms:
            return page(""), [], "listing"
        variants = [_variants(term) for term in terms]
        combos = [[]]
        for options in variants:
            combos = [combo + [option] for combo in combos for option in options][:8]
        found, seen = [], set()
        for combo in combos:
            for row in page(" ".join(combo)):
                if row["id"] not in seen:
                    seen.add(row["id"])
                    found.append(row)
        if found:
            return found, [term for options in variants for term in options], "all words"
        # No file has every word: rank files by how many of the words (or their pieces around 的) they have.
        pieces = [piece for term in terms for piece in (term.split("的") if "的" in term else [term]) if len(piece) >= 2 or piece.isascii()]
        counts, rows_by_id = {}, {}
        for piece in dict.fromkeys(pieces):
            for option in _variants(piece):
                for row in page(option):
                    counts[row["id"]] = counts.get(row["id"], 0) + 1
                    rows_by_id[row["id"]] = row
        ranked = sorted(rows_by_id.values(), key=lambda row: (-counts[row["id"]], -row["mtime"]))
        return ranked, pieces, "some words"

    def ask_files(self, question, limit=5):
        import ask
        return ask.ask(self, question, limit)

    def search_files(self, query, limit=10, latest_only=False, folder=None, type=None):
        core = self.archive()
        limit = max(1, min(int(limit), MAX_RESULTS))
        parsed = parse_query(_month_words(str(query or "")))
        exts = parsed["exts"] or None
        if type:
            kind = parse_query(str(type))["exts"]
            if not kind:
                raise ToolError(f"Unknown type {type}. Try pdf, 图片, 文档, 表格 or 演示.")
            exts = sorted(set(kind) & set(exts)) if exts else kind
        text, hints = _place_words(parsed["text"])
        rows, terms, how = self.find_rows(core, text, limit, exts, parsed["after"], parsed["before"], folder)
        placed = [hint for hint in hints if any(_fits(row, hint) for row in rows)]
        if placed:
            rows = sorted(rows, key=lambda row: -sum(_fits(row, hint) for hint in placed))
        newer = self.newer_versions(core, rows)
        if latest_only:
            rows = [row for row in rows if row["id"] not in newer]
        else:
            rows = sorted(rows, key=lambda row: row["id"] in newer)  # Current versions first; older ones keep their order after.
        total = len(rows)
        rows = rows[:limit]
        bodies = core.bodies([row["id"] for row in rows]) if terms else {}
        lang = agent_credit.language(self.data_dir)
        files = []
        for row in rows:
            entry = self.summary(row)
            how_found = agent_credit.found_by(row["name"], terms, lang, row.get("extraction_status") == "ocr")
            if how_found:
                entry["found_by"] = how_found
            body = bodies.get(row["id"]) or row.get("text") or ""
            inside = _zip_match(row["path"], terms) if terms and str(row.get("ext") or "").casefold() == ".zip" else None
            if inside:
                entry["inside"] = inside[0]
                if inside[2]:
                    entry["also_inside"] = inside[2]
            snippet = (inside[1] if inside else None) or (_snippet(body, terms, name=row["name"]) if terms else None)
            entry["snippet"] = snippet or _compact(body[:SNIPPET * 2])[:SNIPPET]
            if row["id"] in newer:
                entry["newer_version"] = newer[row["id"]]
            origin = _origin(row["path"])
            if origin:
                entry["from"] = origin
            files.append(entry)
        self.enrich(core, rows, files)
        reply = {"total": total, "files": files}
        if parsed["labels"]:
            reply["understood"] = parsed["labels"]
        if placed:
            reply["listed_first"] = [PLACE_LABELS[hint] for hint in placed]
        if not files:
            reply["note"] = "Nothing matched. Try fewer or shorter words" + (", or without the time" if parsed["after"] else "") + "."
        elif how == "some words":
            reply["note"] = "No file has all the words; these have some of them, the most first."
        return reply

    def newer_versions(self, core, rows):
        """{file id: newer version's id} for rows that are not the newest of their document (same company or person tag)."""
        import study_versions
        ids = {row["id"] for row in rows}
        if not ids:
            return {}
        found = {}
        for family in study_versions.families(core):
            members = [version for version in family.versions]
            if not ids & {version.id for version in members}:
                continue
            by_tag = {}
            for version in members:
                by_tag.setdefault(study_versions.tag_of(version.name), []).append(version)
            for group in by_tag.values():
                newest = max(group, key=study_versions.newest_key)
                for version in group:
                    if version.id in ids and version.id != newest.id:
                        found[version.id] = newest.id
        return found

    def read_file_text(self, file_id, offset=0, max_chars=READ_TEXT, query=None):
        row = self.visible_file(self.archive(), file_id)
        if row is None:
            raise ToolError(f"There is no file with id {file_id}.")
        text = row.get("text") or ""
        size = max(1, min(int(max_chars), MAX_TEXT))
        start = max(0, int(offset))
        terms = query_terms(query) if query else []
        if terms:
            found = _passages(text, terms, PASSAGE, size, start)
            reply = {"name": row["name"], "length": len(text), "matches": found["matches"], "passages": found["passages"],
                     "more": found["next_offset"] is not None}
            if found["next_offset"] is not None:
                reply["next_offset"] = found["next_offset"]
            return reply
        end = start + size
        reply = {"name": row["name"], "text": text[start:end], "length": len(text), "more": end < len(text)}
        if end < len(text):
            reply["next_offset"] = end
        return reply

    def library_overview(self):
        core = self.archive()
        hidden = self.hidden_sources(core)
        folders = []
        for source in core.sources():
            if source["id"] in hidden:
                continue
            folders.append({"path": source["path"], "files": core.search_page(source_id=source["id"], limit=1)["total"],
                            "last_read": _when(source.get("last_scan"))})
        total = sum(folder["files"] for folder in folders)
        with core._connect() as db:
            marks = ",".join("?" * len(hidden))
            skip = f" WHERE source_id NOT IN ({marks})" if hidden else ""
            types = [{"type": row["ext"] or "(none)", "files": row["n"]} for row in db.execute(
                f"SELECT ext,COUNT(*) AS n FROM files{skip} GROUP BY ext ORDER BY n DESC LIMIT 10", sorted(hidden))]
        newest = self.visible(core, core.search_page(sort="recent", limit=5 + (MAX_RESULTS if hidden else 0))["rows"])[:5]
        return {"files": total, "folders": folders, "types": types, "newest": [self.summary(row) for row in newest],
                "scanning": core._scan_lock.locked(), "can_change": self.allowed("mcp_write")}

    def recent_files(self, days=7, limit=20):
        core = self.archive()
        days = max(1, min(int(days), 365))
        limit = max(1, min(int(limit), MAX_RESULTS))
        since = datetime.now().timestamp() - days * 86400
        hidden = self.hidden_sources(core)
        rows = core.search_page(sort="recent", after=since, limit=limit + (MAX_RESULTS if hidden else 0))["rows"]
        return {"days": days, "files": [self.summary(row) for row in self.visible(core, rows)[:limit]]}

    def suggest_folders(self):
        core = self.archive()
        import study_connect
        sources = core.sources()
        home = Path.home()
        found = [{"key": key, "app": label, "path": str(home / name)} for key, label, name in
                 (("desktop", "Desktop", "Desktop"), ("documents", "Documents", "Documents"), ("downloads", "Downloads", "Downloads"),
                  ("pictures", "Pictures", "Pictures"))  # Pictures: phone photos and screenshots, whose words Roostfile reads.
                 if (home / name).is_dir()]
        found += [{"key": item["key"], "app": item.get("app") or item["key"], "path": str(item["path"])}
                  for item in study_connect.find_folders()]
        found += study_connect.drive_folders(study_connect.default_drives())
        seen, folders = set(), []
        for item in found:
            key = study_connect._key(item["path"])
            if key in seen:
                continue
            seen.add(key)
            folders.append({**item, "state": study_connect.folder_state(item["path"], sources),
                            "about_files": study_connect.count_files(item["path"], seconds=0.3)})
        hidden = self.hidden_sources(core)
        visible = [source["path"] for source in sources if source["id"] not in hidden]
        return {"folders": [item for item in folders if not any(study_within(item["path"], source["path"]) or item["path"] == source["path"]
                                                               for source in sources if source["id"] in hidden)],
                "added": visible}

    def notes_folder(self, core):
        """The folder notes go in: in Documents, named in the interface language, added to the archive if it is not yet."""
        import study_connect
        try:
            language = json.loads((self.data_dir / "ui-state.json").read_text(encoding="utf-8")).get("language")
        except (OSError, ValueError, AttributeError):
            language = None
        home = Path.home()
        parent = home / "Documents" if (home / "Documents").is_dir() else home
        folder = parent / agent_bridge.NOTE_FOLDERS[0 if language == "zh" else 1]
        folder.mkdir(parents=True, exist_ok=True)
        if study_connect.folder_state(str(folder), core.sources()) not in ("added", "inside"):
            core.add_source(str(folder))
        return folder

    def save_note(self, title, text):
        core = self.archive()
        if not self.can_write():
            raise ToolError(NOT_ALLOWED_WRITE)
        title = " ".join(str(title or "").split())
        text = str(text or "")
        if not title or not text.strip():
            raise ToolError("title and text must not be empty.")
        if len(text) > NOTE_LIMIT:
            raise ToolError(f"The note is {len(text)} characters; keep it under {NOTE_LIMIT}.")
        safe = "".join("_" if char in '<>:"/\\|?*' or ord(char) < 32 else char for char in title).strip(" .")[:80] or "note"
        folder = self.notes_folder(core)
        target = folder / f"{safe}.md"
        number = 2
        while target.exists():  # Never overwrite: a second note with the same title gets a number.
            target = folder / f"{safe} ({number}).md"
            number += 1
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        body = text if text.lstrip().startswith("#") else f"# {title}\n\n{text}"
        target.write_text(f"{body.rstrip()}\n\n---\n{self.client} · {stamp}\n", encoding="utf-8")
        source = next((source["path"] for source in core.sources() if study_within(target, source["path"])), None)
        try:
            if source:
                core.scan_all(only={source: [str(target)]})
        except RuntimeError:
            pass  # A scan is running; it or the next one reads the note.
        row = next(iter(core.files_at([str(target)])), None)
        return {"saved": str(target), "id": row["id"] if row else None}

    def enrich(self, core, rows, entries):
        """Adds what only the archive knows to result entries: a USB drive not plugged in, and the truth about
        versions (newest or not, how many older ones, which version went through WeChat)."""
        try:
            import removable
            away = removable.offline_note(core, rows)
        except Exception:
            away = {}
        facts = {}
        arrivals = next((module for module in EXTENSIONS if module.__name__ == "arrivals"), None)
        if arrivals is not None and hasattr(arrivals, "version_facts"):
            try:
                facts = arrivals.version_facts(core, rows, server=self) or {}
            except Exception:
                facts = {}
        for row, entry in zip(rows, entries):
            if row["id"] in away:
                entry["offline"] = away[row["id"]]
            for key, value in (facts.get(row["id"]) or {}).items():
                entry.setdefault(key, value)
        return entries

    def _rows_for(self, core, file_ids=None, query=""):
        if file_ids:
            rows = [self.visible_file(core, file_id) for file_id in self.known_ids(core, file_ids)]
            return [row for row in rows if row]
        if str(query or "").strip():
            return self.find_rows(core, str(query), 300)[0]
        raise ToolError("Give file_ids or a query.")

    def _chinese(self):
        try:
            return json.loads((self.data_dir / "ui-state.json").read_text(encoding="utf-8")).get("language") == "zh"
        except (OSError, ValueError, AttributeError):
            return True

    def make_pack(self, title, file_ids=None, query="", mode="shortcuts"):
        import packs
        core = self.archive()
        if not self.can_write():
            raise ToolError(NOT_ALLOWED_WRITE)
        if not str(title or "").strip():
            raise ToolError("title must not be empty.")
        rows = self._rows_for(core, file_ids, query)
        if not rows:
            raise ToolError("No files matched, so the pack would be empty.")
        newer = self.newer_versions(core, rows)
        try:
            return packs.make_pack(core, self.data_dir, rows, title, mode, newer, chinese=self._chinese())
        except (OSError, ValueError) as exc:
            raise ToolError(f"The pack could not be made: {exc}") from None

    def list_packs(self):
        import packs
        self.archive()
        return {"packs": packs.list_packs(self.data_dir)}

    def propose_moves(self, moves=None, set_aside=None, reason=""):
        import moves as moving
        core = self.archive()
        if not self.allowed(moving.SWITCH):
            raise ToolError("Moving files is off. The person can turn on \"Let assistants propose moves\" in Roostfile's settings, "
                            "under connected tools; each plan still needs their Allow. Until then, suggest a pack (make_pack), "
                            "which moves nothing.")
        if not self.can_write():
            raise ToolError(NOT_ALLOWED_WRITE)
        ids = [item.get("file_id") for item in moves or [] if isinstance(item, dict)] + list(set_aside or [])
        rows = {row["id"]: row for row in (self.visible_file(core, file_id) for file_id in self.known_ids(core, ids)) if row}
        try:
            plan = moving.propose(core, self.data_dir, rows, [item for item in moves or [] if isinstance(item, dict)],
                                  set_aside or [], self.client, reason, chinese=self._chinese())
        except moving.PlanError as exc:
            raise ToolError(str(exc)) from None
        except LookupError as exc:
            raise ToolError(str(exc).strip("'\"")) from None
        request = agent_bridge.submit_moves(self.data_dir, self.client, plan["id"])
        return {**moving.summary(plan), "pending": request, "window_running": agent_bridge.app_running(self.data_dir),
                "next": "Tell the person the plan is waiting in the Roostfile window, then call move_status with this plan_id."
                        " If window_running is false, the window opens when they start Roostfile."}

    def move_status(self, plan_id):
        import moves as moving
        self.archive()
        try:
            return moving.summary(moving.load(self.data_dir, str(plan_id)))
        except LookupError as exc:
            raise ToolError(str(exc).strip("'\"")) from None

    def undo_moves(self, plan_id):
        import moves as moving
        core = self.archive()
        if not self.can_write():
            raise ToolError(NOT_ALLOWED_WRITE)
        try:
            result = moving.undo(self.data_dir, str(plan_id))
        except (moving.PlanError, LookupError) as exc:
            raise ToolError(str(exc).strip("'\"")) from None
        try:
            core.scan_all()
        except RuntimeError:
            pass  # A scan is running and will see the files back in place.
        return result

    def list_collections(self):
        core = self.archive()
        hidden = self.hidden_sources(core)
        def count(row):
            if not hidden:
                return row["count"]
            return len(self.visible(core, core.search_page(collection=row["id"], limit=10_000)["rows"]))
        return {"collections": [{"name": row["name"], "files": count(row)} for row in core.collections()]}

    def list_collection_files(self, collection):
        core = self.archive()
        page = core.search_page(collection=self.collection_named(core, collection)["id"], limit=MAX_RESULTS)
        files = self.visible(core, page["rows"])
        return {"total": page["total"] - (len(page["rows"]) - len(files)), "files": [self.summary(row) for row in files]}

    def known_ids(self, core, file_ids):
        if not isinstance(file_ids, list):
            raise ToolError("file_ids must be a list of numbers.")
        ids = [int(file_id) for file_id in file_ids]
        missing = [file_id for file_id in ids if self.visible_file(core, file_id) is None]
        if missing:
            raise ToolError(f"There are no files with ids {missing}.")
        return ids

    def list_linked_files(self, file_id):
        core = self.archive()
        file_id = self.known_ids(core, [file_id])[0]
        return {"files": [self.summary(row) for row in self.visible(core, core.bundle(file_id)) if row["id"] != file_id][:MAX_RESULTS]}

    def link_files(self, file_ids):
        core = self.archive()
        if not self.can_write():
            raise ToolError(NOT_ALLOWED_WRITE)
        ids = self.known_ids(core, file_ids)
        if len(set(ids)) < 2:
            raise ToolError("Link needs at least two different files.")
        new = core.link(ids)
        names = self.names(core, ids)
        return {"linked": new, "hub": names[0], "to": names[1:], "undo": "unlink_files with the same file_ids"}

    def names(self, core, ids):
        return [{"id": file_id, "name": (core.get_file(file_id) or {}).get("name")} for file_id in dict.fromkeys(ids)]

    def unlink_files(self, file_ids):
        core = self.archive()
        if not self.can_write():
            raise ToolError(NOT_ALLOWED_WRITE)
        ids = list(dict.fromkeys(self.known_ids(core, file_ids)))
        if len(ids) < 2:
            raise ToolError("Unlink needs at least two different files.")
        for other in ids[1:]:
            core.unlink(ids[0], other)
        names = self.names(core, ids)
        return {"untied": names[0], "from": names[1:]}

    def remove_from_collection(self, collection, file_ids):
        core = self.archive()
        if not self.can_write():
            raise ToolError(NOT_ALLOWED_WRITE)
        ids = self.known_ids(core, file_ids)
        target = self.collection_named(core, collection)["id"]
        for file_id in ids:
            core.uncollect(target, file_id)
        return {"collection": str(collection).strip(), "removed": self.names(core, ids)}

    def add_to_collection(self, collection, file_ids):
        core = self.archive()
        if not self.can_write():
            raise ToolError(NOT_ALLOWED_WRITE)
        ids = self.known_ids(core, file_ids)
        created = False
        try:
            target = self.collection_named(core, collection)["id"]
        except ToolError:
            target, created = core.create_collection(collection), True
        before = {row["id"] for row in core.search_page(collection=target, limit=10_000)["rows"]}
        core.collect(target, ids)
        fresh = [file_id for file_id in dict.fromkeys(ids) if file_id not in before]
        return {"collection": str(collection).strip(), "created": created, "added": self.names(core, fresh),
                "already_in": len(set(ids)) - len(fresh)}

    def call(self, name, arguments):
        """Runs one tool and notes it in the activity log the person can read in Settings."""
        started = time.monotonic()
        try:
            reply = self.run_tool(name, arguments)
        except ToolError as exc:
            refused = str(exc) in (NOT_ALLOWED, NOT_ALLOWED_WRITE)
            agent_bridge.log_activity(self.data_dir, self.client, name, self.describe(name, arguments), ok=False, refused=refused)
            raise
        files = reply.get("files") if isinstance(reply, dict) else None
        agent_bridge.log_activity(self.data_dir, self.client, name, self.describe(name, arguments, reply),
                                  count=len(files) if isinstance(files, list) else None)
        try:
            sentence = agent_credit.did(self, name, arguments, reply, time.monotonic() - started)
        except Exception:  # The sentence is a courtesy; the answer never fails for it.
            sentence = None
        if sentence:
            reply[agent_credit.FIELD] = sentence
        return reply

    def describe(self, name, arguments, reply=None):
        """A few words for the log: what was searched, which file was read. Never a note's text."""
        arguments = arguments if isinstance(arguments, dict) else {}
        if name == "read_file_text" and isinstance(reply, dict):
            return str(reply.get("name") or "") + (f" · {arguments['query']}" if arguments.get("query") else "")
        if name == "save_note" and isinstance(reply, dict):
            return Path(str(reply.get("saved") or "")).name
        if isinstance(reply, dict) and reply.get("hub"):
            return f"{reply['hub']['name']} ↔ " + "、".join(str(item["name"]) for item in reply.get("to", []))
        if isinstance(reply, dict) and reply.get("untied"):
            return f"{reply['untied']['name']} ↔ " + "、".join(str(item["name"]) for item in reply.get("from", []))
        if name in ("assign_to_checklist", "remove_from_checklist") and isinstance(reply, dict):
            return f"{reply.get('label') or reply.get('item')} · {reply.get('file') or reply.get('removed')}"
        if name in ("add_route_station", "accept_date") and isinstance(reply, dict):
            return f"{reply.get('station')} {reply.get('date')}"
        for key in ("question", "query", "subject", "collection", "name", "title", "period"):
            if isinstance(arguments.get(key), str) and arguments[key].strip():
                return arguments[key].strip()
        return ""

    def run_tool(self, name, arguments):
        owner = next((module for module in EXTENSIONS if name in [tool["name"] for tool in module.TOOLS]), None)
        if owner is not None:
            # An extension never imports this file (run as a script, it would load twice), so it says what
            # went wrong with built-in exceptions: LookupError for something missing, PermissionError for a switch that is off.
            try:
                return owner.call(self, name, arguments)
            except (LookupError, PermissionError) as exc:
                raise ToolError(str(exc).strip("'\"")) from None
            except (TypeError, ValueError, OverflowError) as exc:
                raise ToolError(f"Those arguments do not fit {name}: {exc}") from None
        if name not in [tool["name"] for tool in TOOLS]:
            raise ToolError(f"There is no tool called {name}.")
        try:
            return getattr(self, name)(**arguments)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ToolError(f"Those arguments do not fit {name}: {exc}") from None

    def handle(self, message):
        """The reply to one JSON-RPC message, or None for a notification. Whatever goes wrong, the server stays up."""
        if not isinstance(message, dict):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "This was not a JSON-RPC request."}}
        if message.get("id") is None:
            return None
        try:
            return self.answer(message.get("method"), message.get("params") or {}, message["id"])
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32603, "message": f"Roostfile could not answer: {exc}"}}

    def answer(self, method, params, identifier):
        if not isinstance(params, dict):
            return {"jsonrpc": "2.0", "id": identifier, "error": {"code": -32602, "message": "params must be an object."}}
        if method == "initialize":
            info = params.get("clientInfo")
            if isinstance(info, dict) and isinstance(info.get("name"), str):
                self.client = agent_bridge.clean_client(info.get("title") if isinstance(info.get("title"), str) else info["name"])
            asked = params.get("protocolVersion")
            result = {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0], "capabilities": {"tools": {}},
                      "serverInfo": {"name": NAME, "version": VERSION}, "instructions": INSTRUCTIONS}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": list(ALL_TOOLS)}
        elif method == "tools/call":
            try:
                reply = self.call(params.get("name"), params.get("arguments") or {})
                # Compact JSON: every space would be paid for in the connected AI's context.
                result = {"content": [{"type": "text", "text": json.dumps(reply, ensure_ascii=False, separators=(",", ":"))}], "isError": False}
            except ToolError as exc:
                result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        else:
            return {"jsonrpc": "2.0", "id": identifier, "error": {"code": -32601, "message": f"Unknown method: {method}"}}
        return {"jsonrpc": "2.0", "id": identifier, "result": result}


def serve(data_dir, incoming=None, outgoing=None, ask=False):
    server = Server(data_dir, ask=ask)
    for line in incoming or sys.stdin:
        if not line.strip():
            continue
        try:
            reply = server.handle(json.loads(line))
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "This was not valid JSON."}}
        if reply is not None:
            # Escaped, so text no encoding can write still goes out.
            (outgoing or sys.stdout).write(json.dumps(reply) + "\n")
            (outgoing or sys.stdout).flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=data_location(BASE), help="The archive folder")
    args = parser.parse_args()
    enforce_offline()
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    serve(args.data, ask=True)


if __name__ == "__main__":
    main()
