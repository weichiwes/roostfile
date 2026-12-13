"""One question, the way the person asked it, to the passages that answer it.

An assistant otherwise has to cut a Chinese sentence into search words itself, and a
wrong cut (第七周考什么 as one word) finds nothing. Here the archive cuts it: every
stretch of the sentence that some file actually contains is a candidate, longer and
rarer stretches win, and words in most files (老师, 资料) count for little. Files are
ranked by how much of the question they hold, rare words weighing more, and each comes
back with the passage where most of those words sit, so one call usually answers.

No model and no network: the counts come from the archive's own index.
"""
from __future__ import annotations

import math
import re
import time

from core import _normal

MAX_SENTENCE = 60  # Characters of the question looked at; a pasted paragraph is cut.
LONGEST = 8  # Longest stretch tried as one word.
PER_WORD = 200  # Files looked at for each word.
PASSAGE = 240  # Characters of answer text per file.
COMMON = 0.5  # A word in more than this share of the files is too common to rank by (in a library of 40 or more).

# Never search words on their own: they ask, point or fill, and say nothing about which file.
QUESTION_WORDS = {
    "什么", "哪个", "哪份", "哪些", "哪里", "哪儿", "在哪", "在哪里", "在哪儿", "怎么", "怎样", "如何", "为什么", "多少", "几个",
    "有没有", "是不是", "能不能", "可不可以", "一下", "帮我", "给我", "告诉我", "我的", "你的", "这个", "那个", "这份", "那份",
    "这张", "那张", "一份", "一张", "一个", "之前", "以前", "上次", "那次", "东西", "文件", "资料", "内容", "时候", "我们", "他们",
    "发过", "发的", "发了", "收到", "找到", "找找", "看看", "考什么", "讲什么", "写了", "写的", "里面", "里的", "上面",
    "还有", "就是", "然后", "应该", "可以", "需要", "知道", "记得", "好像", "大概",
}
# Words for when and what kind, cut out with spaces so the query parser sees them as conditions.
_CONDITIONS = re.compile(
    r"(最近一周|近一周|最近一个月|近一个月|最近\d{1,4}天|近\d{1,4}天|上个月|这个月|本月|上月|本周|这周|上周|今年|本年|去年|昨天|今天"
    r"|照片|图片|表格|视频|幻灯片|演示文稿|pdf|ppt|excel|word)", re.IGNORECASE)
# Where a file came from, said inside a sentence: 微信里发的, QQ群里, 下载里的, 桌面上, 扫描的, 拍的.
_PLACES = (
    (re.compile(r"微信群?里?的?|wechat", re.IGNORECASE), "wechat"),
    (re.compile(r"qq群?里?的?", re.IGNORECASE), "qq"),
    (re.compile(r"下载(?:文件夹)?里的?|下载的"), "downloads"),
    (re.compile(r"桌面上?的?"), "desktop"),
    (re.compile(r"扫描(?:件|的|过的?)?|扫过的?"), "scan"),
    (re.compile(r"(?:手机)?拍(?:过的?|的|照|下来的?)"), "photo"),
)
_SPLIT = re.compile(r"[\s，。？！、,.?!；;：:“”\"'‘’（）()【】\[\]《》<>~～…—\-]+")
_CJK = re.compile(r"[㐀-鿿豈-﫿]")


def _places(sentence):
    hints = []
    for pattern, hint in _PLACES:
        if pattern.search(sentence):
            sentence = pattern.sub(" ", sentence)
            if hint not in hints:
                hints.append(hint)
    return sentence, hints


def _chunks(text):
    """Runs of the sentence between punctuation, ASCII words kept whole."""
    out = []
    for piece in _SPLIT.split(text):
        for run in re.findall(r"[A-Za-z0-9.+#]+|[^A-Za-z0-9.+#]+", piece):
            run = run.strip()
            if run:
                out.append(run)
    return out


def cut(chunks, count, total, variants):
    """[(word, files with it)]: the stretches of the sentence to search, chosen by what the archive holds.

    count(word) is how many files contain it. Longer stretches are tried first, then rarer
    ones; each character of the sentence belongs to one word at most.
    """
    common = total * COMMON if total >= 40 else total + 1
    picked = []
    for chunk in chunks:
        if not _CJK.search(chunk):
            word = _normal(chunk)
            if len(word) >= 2 or word.isdigit():
                found = max(count(option) for option in variants(word))
                if found:
                    picked.append((word, found))
            continue
        text = _normal(chunk)[:MAX_SENTENCE]
        options = []
        for start in range(len(text)):
            for length in range(min(LONGEST, len(text) - start), 1, -1):
                word = text[start:start + length]
                if word in QUESTION_WORDS or not _CJK.search(word):
                    continue
                options.append((start, length, word))
        found_at = {}
        for start, length, word in options:
            if word not in found_at:
                found_at[word] = max(count(option) for option in variants(word))
        # Longest first, then the rarer: 期末复习安排 before 复习, 第七周 kept whole.
        ranked = sorted((item for item in options if found_at[item[2]]), key=lambda item: (-item[1], found_at[item[2]], item[0]))
        taken = [False] * len(text)
        chosen = []
        for start, length, word in ranked:
            if any(taken[start:start + length]) or found_at[word] > common:
                continue
            for index in range(start, start + length):
                taken[index] = True
            chosen.append((start, word))
        picked.extend((word, found_at[word]) for _, word in sorted(chosen))
    seen, out = set(), []
    for word, found in picked:
        if word not in seen:
            seen.add(word)
            out.append((word, found))
    return out


def ask(server, question, limit=5):
    """The files that answer a question, best first, each with the passage that answers it."""
    import mcp_server
    from search_ux import parse_query
    started = time.monotonic()
    core = server.archive()
    limit = max(1, min(int(limit), 20))
    sentence = mcp_server._month_words(str(question or "").strip())
    sentence, hints = _places(sentence)
    parsed = parse_query(_CONDITIONS.sub(lambda found: f" {found.group(0)} ", sentence))
    exts = parsed["exts"] or None
    total = max(1, core.stats()["total"])
    counts = {}

    def count(word):
        if word not in counts:
            counts[word] = core.search_page(word, exts=exts, after=parsed["after"], before=parsed["before"],
                                            limit=1, relevance=False)["total"]
        return counts[word]

    words = cut(_chunks(parsed["text"]), count, total, mcp_server._variants)
    reply = {"question": str(question or ""), "words": [word for word, _ in words]}
    if parsed["labels"]:
        reply["understood"] = parsed["labels"]
    if not words:
        reply.update(total=0, files=[], note="No file holds any word of the question. Try other words, or check that the folder is added.")
        return reply
    scores, rows, matched, weights = {}, {}, {}, {}
    for word, found in words:
        weight = math.log(1 + total / max(1, found)) * (1 + 0.15 * min(len(word), 6))
        weights.update((option, weight) for option in mcp_server._variants(word))
        for option in mcp_server._variants(word):
            page = core.search_page(option, exts=exts, after=parsed["after"], before=parsed["before"], limit=PER_WORD)["rows"]
            for row in server.visible(core, page):
                if word in matched.setdefault(row["id"], set()):
                    continue
                matched[row["id"]].add(word)
                rows[row["id"]] = row
                scores[row["id"]] = scores.get(row["id"], 0.0) + weight
    placed = [hint for hint in hints if any(mcp_server._fits(row, hint) for row in rows.values())]
    newer = server.newer_versions(core, list(rows.values()))

    def rank(file_id):
        row = rows[file_id]
        boost = 1 + 0.5 * sum(mcp_server._fits(row, hint) for hint in placed)
        older = 0.7 if file_id in newer else 1.0
        return (-scores[file_id] * boost * older, -row["mtime"])

    ordered = sorted(rows, key=rank)
    # Files holding a fair part of the question; the rest share a common word or two.
    top = scores[ordered[0]] if ordered else 0
    ordered = [file_id for file_id in ordered if scores[file_id] >= top * 0.4]
    best = ordered[:limit]
    bodies = core.bodies(best)
    import agent_credit
    lang = agent_credit.language(server.data_dir)
    files = []
    for file_id in best:
        row = rows[file_id]
        entry = server.summary(row)
        hits = sorted(matched[file_id], key=lambda word: [w for w, _ in words].index(word))
        entry["matched"] = hits
        hit_terms = [option for word in hits for option in mcp_server._variants(word)]
        how_found = agent_credit.found_by(row["name"], hit_terms, lang, row.get("extraction_status") == "ocr")
        if how_found:
            entry["found_by"] = how_found
        body = bodies.get(file_id) or ""
        inside = mcp_server._zip_match(row["path"], hit_terms) if str(row.get("ext") or "").casefold() == ".zip" else None
        if inside:
            entry["inside"] = inside[0]
            if inside[2]:
                entry["also_inside"] = inside[2]
        passage = (inside[1] if inside else None) or mcp_server._snippet(body, hit_terms, PASSAGE, name=row["name"], weights=weights)
        entry["passage"] = passage or mcp_server._compact(body[:PASSAGE * 2])[:PASSAGE]
        if file_id in newer:
            entry["newer_version"] = newer[file_id]
        origin = mcp_server._origin(row["path"])
        if origin:
            entry["from"] = origin
        files.append(entry)
    server.enrich(core, [rows[file_id] for file_id in best], files)
    reply.update(total=len(ordered), files=files, seconds=round(time.monotonic() - started, 2))
    if placed:
        reply["listed_first"] = [mcp_server.PLACE_LABELS[hint] for hint in placed]
    return reply
