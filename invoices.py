"""Invoice ledger (发票台账): recognises invoices among archived files and remembers which were claimed.

Month-end reimbursement in a small company means invoices scattered over WeChat, Downloads and phone
photos. The archive already holds every file's text (PDF text layers, and words read from photos and
scans), so this module finds the invoices in it, reads number, date, amounts and both parties, counts
an invoice once however many copies exist, and keeps the claim by invoice number, so a new photo of an
invoice claimed in October is flagged.

Formats: old-style VAT invoices (发票代码 + 8-digit 发票号码), 数电票 / 全电发票 (20-digit number),
railway and air e-tickets issued as 数电票, OFD files (read straight from their path, read-only) and
XML 数电票.

Everything it keeps is in its own tables in the archive database; the person's files are only read.
This file never imports mcp_server, so it reports problems with LookupError, PermissionError and
ValueError.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

import core as core_module
import i18n

PARSER_VERSION = 1
LOW_CONFIDENCE = 0.7
OCR_FACTOR = 0.85
QUIET_AFTER_SECONDS = 3 * 86400  # Files older than this when first seen are not announced.
MAX_OFD_BYTES = 30 * 1024 * 1024
MAX_OFD_MEMBER = 4 * 1024 * 1024
MAX_OFD_READ = 16 * 1024 * 1024
MAX_XML_CHARS = 4 * 1024 * 1024
TEXT_EXTS = (".pdf", ".txt", ".xml", ".html", ".htm", ".md", ".docx", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")
OFD_EXT = ".ofd"
CANDIDATE_EXTS = TEXT_EXTS + (OFD_EXT,)
FIELDS = ("number", "code", "date", "total", "amount", "tax", "seller", "seller_tax_id", "buyer", "buyer_tax_id", "type", "item")
MONEY_FIELDS = ("total", "amount", "tax")
NOT_ALLOWED_WRITE = ("Roostfile allows reading but not changes. Run `roostfile connect --client <your name> --write` and ask the "
                     "person to click Allow with \"Organise and save notes\" ticked.")

SCHEMA = """
    CREATE TABLE IF NOT EXISTS invoice_parse (
        key TEXT PRIMARY KEY,
        version INTEGER NOT NULL,
        data TEXT NOT NULL,
        parsed_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS invoice_files (
        file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
        sig TEXT NOT NULL,
        parse_key TEXT NOT NULL DEFAULT '',
        invoice_key TEXT,
        seen_at REAL NOT NULL,
        announced INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS invoice_files_key ON invoice_files(invoice_key) WHERE invoice_key IS NOT NULL;
    CREATE TABLE IF NOT EXISTS invoice_ledger (
        invoice_key TEXT PRIMARY KEY,
        number TEXT NOT NULL,
        code TEXT NOT NULL DEFAULT '',
        file_id INTEGER,
        date TEXT,
        total TEXT,
        amount TEXT,
        tax TEXT,
        seller TEXT,
        seller_tax_id TEXT,
        buyer TEXT,
        buyer_tax_id TEXT,
        type TEXT,
        item TEXT,
        arrived REAL,
        first_seen REAL NOT NULL,
        claimed_month TEXT,
        claimed_at REAL
    );
    CREATE INDEX IF NOT EXISTS invoice_ledger_number ON invoice_ledger(number);
"""


def ensure_schema(core):
    with core._write_lock, core._connect() as db:
        db.executescript(SCHEMA)


# ---------------------------------------------------------------- text clean-up

_CJK = "㐀-鿿"
_YEN = re.compile(r"(?<![0-9A-Za-z])[YyΥ羊半¥]\s*(?=[0-9])")
_CJK_GAP = re.compile(rf"(?<=[{_CJK}]) +(?=[{_CJK}])")


def _tidy(text: str, ocr=False) -> str:
    """NFKC (fullwidth colon, brackets and ￥ become ASCII), ¥ that OCR read as Y, and no spaces between Chinese characters."""
    value = unicodedata.normalize("NFKC", str(text or "").translate(core_module._RADICALS))
    value = value.replace("\r", "\n").replace("\t", " ").replace("　", " ")
    value = _YEN.sub("¥", value)
    value = _CJK_GAP.sub("", value)
    if ocr:
        # 0/O and 1/l confusions next to digits. Tax ids never contain O or I, so this is safe for them too.
        for _ in range(2):
            value = re.sub(r"(?<=[0-9])[Oo]|[Oo](?=[0-9])|(?<=[0-9]\.)[Oo]|[Oo](?=\.[0-9Oo])", "0", value)
            value = re.sub(r"(?<=[0-9])[lI|](?=[0-9.])|(?<=[0-9.])[lI|](?=[0-9])", "1", value)
    return value


def _label(word: str) -> str:
    """A label as printed, with any spacing between its characters."""
    return r"\s*".join(re.escape(char) for char in word)


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


# Exactly two decimals, so amounts that OCR ran together ("1132.74147.26") still split.
_NUM = r"(?:\d{1,3}(?:,\d{3})+\.\d{2}|\d+\.\d{2}|\d+,\d{2}(?![\d.,]))"


def _money(raw):
    if raw is None:
        return None
    raw = str(raw).strip().replace("¥", "").replace(" ", "")
    if re.fullmatch(r"\d+,\d{2}", raw):
        raw = raw.replace(",", ".")
    raw = raw.replace(",", "")
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    if value < 0 or value > Decimal("100000000"):
        return None
    return value.quantize(Decimal("0.01"))


_DIGITS = "零壹贰叁肆伍陆柒捌玖"


def _chinese_amount(text):
    """壹仟贰佰捌拾圆整 -> Decimal('1280.00'): the 大写 amount, a check on the 小写 one."""
    text = text.replace("元", "圆").replace("〇", "零").replace("两", "贰")
    match = re.search(rf"[{_DIGITS}拾佰仟万亿圆角分整正]+", text)
    if not match or not re.search(f"[{_DIGITS}]", match[0]):
        return None
    run = match[0]
    yuan, _, cents = run.partition("圆")
    units = {"拾": 10, "佰": 100, "仟": 1000}
    total, section, digit = 0, 0, 0
    for char in yuan:
        if char in _DIGITS:
            digit = _DIGITS.index(char)
        elif char in units:
            section += (digit or (1 if char == "拾" else 0)) * units[char]
            digit = 0
        elif char in "万亿":
            total += (section + digit) * (10000 if char == "万" else 100000000)
            section, digit = 0, 0
    total += section + digit
    value = Decimal(total)
    for char, unit in (("角", Decimal("0.1")), ("分", Decimal("0.01"))):
        found = re.search(rf"([{_DIGITS}]){char}", cents if "圆" in run else run)
        if found:
            value += _DIGITS.index(found[1]) * unit
    return value.quantize(Decimal("0.01"))


# ---------------------------------------------------------------- tax ids

_USCC_CHARS = "0123456789ABCDEFGHJKLMNPQRTUWXY"
_USCC_WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)


def uscc_check_char(first17: str) -> str:
    """The 18th character of a 统一社会信用代码 (GB 32100-2015)."""
    total = sum(_USCC_CHARS.index(char) * weight for char, weight in zip(first17, _USCC_WEIGHTS))
    return _USCC_CHARS[(31 - total % 31) % 31]


def _uscc_valid(value: str) -> bool:
    return (len(value) == 18 and all(char in _USCC_CHARS for char in value)
            and uscc_check_char(value[:17]) == value[17])


def _tax_id(raw):
    """A cleaned tax id and its confidence."""
    value = re.sub(r"[^0-9A-Za-z]", "", str(raw or "")).upper()
    if len(value) < 15:
        return None, 0
    if len(value) > 18 and _uscc_valid(value[:18]):
        value = value[:18]
    fixed = value.translate(str.maketrans("OIZS", "0125"))
    if _uscc_valid(fixed):
        return fixed, 0.97 if fixed == value else 0.85
    if len(value) in (15, 17, 18, 20):
        return value, 0.6
    return value, 0.4


# ---------------------------------------------------------------- dates

def _date(year, month, day):
    try:
        found = dt.date(int(year), int(month), int(day))
    except (TypeError, ValueError):
        return None
    if not 2000 <= found.year <= dt.date.today().year + 1:
        return None
    return found.isoformat()


def _date_from(raw):
    raw = unicodedata.normalize("NFKC", str(raw or ""))
    match = (re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})", raw)
             or re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", raw)
             or re.search(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)", raw))
    return _date(*match.groups()) if match else None


# ---------------------------------------------------------------- recognising text

TYPES = (
    ("铁路电子客票", "railway"),
    ("航空运输电子客票行程单", "air"),
    ("电子发票(增值税专用发票)", "digital_special"),
    ("电子发票(普通发票)", "digital_normal"),
    ("增值税电子专用发票", "vat_e_special"),
    ("增值税电子普通发票", "vat_e_normal"),
    ("增值税专用发票", "vat_special"),
    ("增值税普通发票", "vat_normal"),
)
OLD_STYLE = {"vat_e_special", "vat_e_normal", "vat_special", "vat_normal"}
_NUMBER = re.compile(_label("发票号") + r"[码玛吗]?\s*[:：]?\s*((?:[0-9]\s?){8,40})")
_NUMBER_NO = re.compile(r"(?<![A-Za-z])N[oO0º°]\.?\s*:?\s*(\d{8})(?!\d)")
_BARE_DIGITAL = re.compile(r"(?<!\d)(2\d{19})(?!\d)")
_CODE = re.compile(_label("发票代码") + r"\s*[:：]?\s*((?:[0-9]\s?){10,14})")
_DATE = re.compile(_label("开票日期") + r"\s*[:：]?\s*(\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日?|\d{4}[-/.]\d{1,2}[-/.]\d{1,2})")
_ANY_DATE = re.compile(r"(?<!\d)(\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)")
_TOTAL = re.compile(_label("价税合计") + r"(?P<mid>[^¥\d]{0,60}?)¥?\s*(?P<num>" + _NUM + ")")
_FARE = re.compile(_label("票价") + r"\s*[:：]?\s*¥?\s*(" + _NUM + ")")
_SUM = re.compile(_label("合计"))
_ITEM = re.compile(r"\*[^*\s\d¥]{1,20}\*[^\s*\d¥]{1,40}")
_NAME_LABEL = re.compile(_label("名称"))
_TAX_LABEL = re.compile(r"(?:" + _label("统一社会信用代码") + r"\s*/?\s*)?" + _label("纳税人识别号") + r"|" + _label("统一社会信用代码"))
_STOP = (r"(?=\s|[购销]?" + _label("名称") + "|" + _label("统一") + "|" + _label("纳税人") + "|" + _label("地址") + "|"
         + _label("开户") + "|" + _label("销售方") + "|" + _label("购买方") + "|" + _label("电话") + "|$)")
_NAME_VALUE = re.compile(r"\s*[:：]?\s*(?P<v>[^\s:：]+?)" + _STOP)
_TAX_VALUE = re.compile(r"\s*[:：]?\s*([0-9A-Za-z]{15,20})(?![0-9A-Za-z])")
_NAME_ENDS = ("公司", "店", "厂", "部", "中心", "院", "所", "局", "行", "社", "会", "馆", "校", "学", "处", "室", "站", "场",
              "个人", "集团", "事务所", "委员会", "银行", "酒店", "宾馆", "超市", "药房", "工作室", "合作社")
STRONG_MARKERS = ("发票", "税额", "价税合计")


def _put(found, field, value, confidence):
    if value in (None, ""):
        return
    if confidence > found.get(field, (None, 0))[1]:
        found[field] = (value, round(confidence, 2))


def _role_marker(text, position):
    """购 / 销 written just before a label on the same line, as the printed 购买方 / 销售方 column does."""
    index = position - 1
    while index >= 0 and text[index] in " :：\t方信息()":
        index -= 1
    if index >= 0 and text[index] in "购买":
        return "buyer"
    if index >= 0 and text[index] in "销售":
        return "seller"
    return None


def _party_labels(text, pattern, value_pattern, skip_before=""):
    found = []
    for match in pattern.finditer(text):
        before = _compact(text[max(0, match.start() - 3):match.start()])
        if skip_before and before and before[-1] in skip_before:
            continue  # 项目名称, 货物或应税劳务、服务名称
        value = value_pattern.match(text, match.end())
        raw = value.group(1) if value else ""
        found.append((match.start(), raw, _role_marker(text, match.start())))
    return found


def _assign(labels, kind):
    """Which label is the buyer's and which the seller's: the printed 购/销 marks, else buyer first."""
    roles = {}
    marked = [role for _, _, role in labels]
    if len(labels) >= 2 and "buyer" in marked and "seller" in marked:
        for (_, raw, role) in labels:
            if role and role not in roles:
                roles[role] = raw
        return roles, 1.0
    if len(labels) >= 2:
        return {"buyer": labels[0][1], "seller": labels[1][1]}, 0.95
    if len(labels) == 1:
        position, raw, role = labels[0]
        if role:
            return {role: raw}, 0.95
        if kind in ("railway", "air"):
            return {"buyer": raw}, 0.95  # A ticket names only the buyer.
        return {"seller": raw}, 0.6
    return {}, 0


def _cjk_brackets(name):
    """Company names are printed with full-width brackets; NFKC made them ASCII."""
    return re.sub(r"\(([^()]*)\)", r"（\1）", name) if re.search(f"[{_CJK}]", name) else name


def _name_confidence(name):
    if not name or len(name) < 2:
        return 0
    return 0.9 if name.endswith(_NAME_ENDS) else 0.65


def parse_text(text, ocr=False):
    """Fields read from an invoice's text: {field: (value, confidence)}, or None when it is no invoice."""
    tidy = _tidy(text, ocr=ocr)
    compact = _compact(tidy)
    if not any(marker in compact for marker in ("发票", "价税合计", "税额", "纳税人识别号", "开票日期", "电子客票")):
        return None
    found = {}
    kind, type_name = "invoice", ""
    for title, code in TYPES:
        if title in compact:
            kind, type_name = code, title
            break
    _put(found, "type", kind, 0.95 if type_name else 0.5)

    code_match = _CODE.search(tidy)
    if code_match:
        digits = re.sub(r"\s", "", code_match[1])
        code = digits[:12] if len(digits) >= 12 else digits[:10]
        _put(found, "code", code, 0.95 if len(digits) in (10, 12) else 0.6)

    number_match = _NUMBER.search(tidy)
    if number_match:
        digits = re.sub(r"\s", "", number_match[1])
        old = kind in OLD_STYLE or "code" in found
        if len(digits) >= 20 and not old:
            _put(found, "number", digits[:20], 0.95 if len(digits) == 20 else 0.7)
        elif len(digits) >= 8:
            _put(found, "number", digits[:8], 0.95 if len(digits) == 8 else 0.7)
    if "number" not in found:
        match = _NUMBER_NO.search(tidy)
        if match and (kind in OLD_STYLE or "code" in found):
            _put(found, "number", match[1], 0.7)
    if "number" not in found and kind not in OLD_STYLE:
        match = _BARE_DIGITAL.search(tidy)
        if match:
            _put(found, "number", match[1], 0.55)

    date_match = _DATE.search(tidy)
    if date_match and _date_from(date_match[1]):
        _put(found, "date", _date_from(date_match[1]), 0.95)
    else:
        match = _ANY_DATE.search(tidy)
        if match and _date_from(match[1]):
            _put(found, "date", _date_from(match[1]), 0.6)
    if "number" in found and "date" in found and len(found["number"][0]) == 20:
        # A 数电票 number starts with the year it was issued.
        if found["number"][0][:2] == found["date"][0][2:4]:
            found["number"] = (found["number"][0], max(found["number"][1], 0.97))
        else:
            found["number"] = (found["number"][0], min(found["number"][1], 0.6))

    total, words = None, None
    total_match = _TOTAL.search(tidy)
    if total_match:
        total = _money(total_match["num"])
        words = _chinese_amount(total_match["mid"])
    if total is None:
        fare = _FARE.search(tidy)
        if fare:
            total = _money(fare[1])
    amount = tax = None
    for match in _SUM.finditer(tidy):
        before = _compact(tidy[max(0, match.start() - 4):match.start()])
        if before.endswith(("税", "价税")):
            continue
        window = tidy[match.end():match.end() + 80]
        window = re.split(_label("价税"), window)[0]
        numbers = [_money(value) for value in re.findall(_NUM, window)]
        numbers = [value for value in numbers if value is not None]
        if numbers:
            amount = numbers[0]
            if len(numbers) > 1:
                tax = numbers[1]
            elif "免税" in window or "***" in window or "不征税" in window:
                tax = Decimal("0.00")
            break
    if kind == "air" and total is None and amount is not None:
        total, amount, tax = amount, None, None
    if total is not None and amount is not None and tax is not None:
        if amount + tax == total:
            for field, value in (("total", total), ("amount", amount), ("tax", tax)):
                _put(found, field, str(value), 0.97)
        else:
            for field, value in (("total", total), ("amount", amount), ("tax", tax)):
                _put(found, field, str(value), 0.5)
    else:
        if total is not None:
            _put(found, "total", str(total), 0.8)
        if amount is not None:
            _put(found, "amount", str(amount), 0.7)
        if tax is not None:
            _put(found, "tax", str(tax), 0.7)
    if total is not None and words is not None:
        if words == total:
            found["total"] = (str(total), max(found["total"][1], 0.97))
        else:
            found["total"] = (str(total), min(found["total"][1], 0.5))
    if total is None and amount is not None and tax is not None:
        _put(found, "total", str(amount + tax), 0.6)

    names, name_trust = _assign(_party_labels(tidy, _NAME_LABEL, _NAME_VALUE, skip_before="目务物品"), kind)
    for role, raw in names.items():
        name = _cjk_brackets(raw.strip(" :：,，;；"))
        _put(found, role, name, _name_confidence(name) * name_trust)
    ids, id_trust = _assign(_party_labels(tidy, _TAX_LABEL, _TAX_VALUE), kind)
    for role, raw in ids.items():
        value, confidence = _tax_id(raw)
        _put(found, role + "_tax_id", value, confidence * id_trust)

    loose = _YEN.sub("¥", unicodedata.normalize("NFKC", str(text or "")))
    item = None if ocr else _ITEM.search(loose)
    if item:
        _put(found, "item", item[0], 0.9)
    else:
        item = _ITEM.search(tidy)
        if item:
            # Spaces were lost (OCR), so a unit such as 次 or 箱 may have run into the name.
            _put(found, "item", re.sub(r"(?<=[^*]{2})[次个件箱张份套台本盒包瓶支只批项天间晚人]$", "", item[0]), 0.7)

    has_total = "total" in found
    strong = all(marker in compact for marker in STRONG_MARKERS)
    if not (("number" in found and has_total) or strong):
        return None
    if ocr:
        found = {field: (value, round(confidence * OCR_FACTOR, 2) if field != "type" else confidence)
                 for field, (value, confidence) in found.items()}
    return {"fields": found, "type_name": _cjk_brackets(type_name)}


# ---------------------------------------------------------------- XML and OFD

_TAGS = {
    "number": {"invoicenumber", "invoiceno", "fphm", "发票号码", "einvoicenumber"},
    "code": {"invoicecode", "fpdm", "发票代码"},
    "date": {"issuetime", "issuedate", "kprq", "开票日期", "invoicedate", "issuedtime"},
    "total": {"totaltax-includedamount", "totaltaxincludedamount", "taxinclusivetotalamount", "totalamwithtax", "jshj",
              "价税合计", "价税合计小写", "amountwithtax"},
    "amount": {"totalamwithouttax", "taxexclusivetotalamount", "hjje", "合计金额", "totalamount", "amountwithouttax"},
    "tax": {"totaltaxam", "taxtotalamount", "hjse", "合计税额", "totaltax", "taxamount"},
    "seller": {"sellername", "xfmc", "销售方名称", "销方名称", "salername"},
    "seller_tax_id": {"selleridnum", "sellertaxid", "sellertaxno", "xfsbh", "销售方纳税人识别号", "销售方识别号", "sellertaxpayerid"},
    "buyer": {"buyername", "gfmc", "购买方名称", "购方名称"},
    "buyer_tax_id": {"buyeridnum", "buyertaxid", "buyertaxno", "gfsbh", "购买方纳税人识别号", "购买方识别号", "buyertaxpayerid"},
    "item": {"itemname", "spmc", "项目名称", "goodsname", "xmmc"},
    "type_name": {"invoicetype", "fplx", "发票类型", "invoicetypename", "labelname"},
}
_GENERIC_NAME = {"name", "名称", "mc"}
_GENERIC_ID = {"taxid", "idnum", "taxno", "纳税人识别号", "识别号", "taxpayerid", "sbh"}


def _local(tag):
    return str(tag).rsplit("}", 1)[-1].rsplit(":", 1)[-1].strip().lower()


def _safe_xml(raw):
    """Parsed XML, or None. Documents with a DTD are refused, so no entity can expand."""
    if isinstance(raw, bytes):
        head = raw[:4096].decode("utf-8", "ignore")
    else:
        head = raw[:4096]
    if "<!DOCTYPE" in head.upper() or "<!ENTITY" in head.upper() or len(raw) > MAX_XML_CHARS:
        return None
    try:
        return ET.fromstring(raw)
    except (ET.ParseError, ValueError):
        return None


def _role_of(path):
    joined = " ".join(path)
    if any(word in joined for word in ("seller", "saler", "销售", "销方", "xf")):
        return "seller"
    if any(word in joined for word in ("buyer", "购买", "购方", "gf")):
        return "buyer"
    return None


def _set_field(found, field, raw, confidence):
    raw = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not raw:
        return
    if field in MONEY_FIELDS:
        value = _money(raw)
        _put(found, field, str(value) if value is not None else None, confidence)
    elif field == "date":
        _put(found, field, _date_from(raw), confidence)
    elif field.endswith("_tax_id"):
        value, trust = _tax_id(raw)
        _put(found, field, value, min(confidence, trust + 0.02))
    elif field in ("number", "code"):
        digits = re.sub(r"\D", "", raw)
        _put(found, field, digits if len(digits) >= 8 or field == "code" else None, confidence)
    elif field in ("seller", "buyer"):
        _put(found, field, _cjk_brackets(raw[:120]), confidence)
    else:
        _put(found, field, raw[:120], confidence)


def parse_xml(raw, confidence=0.99):
    """Fields from an XML 数电票 (English or Chinese tags), or None."""
    root = _safe_xml(raw)
    if root is None:
        return None
    found, type_name = {}, ""

    def walk(node, path):
        nonlocal type_name
        name = _local(node.tag)
        text = (node.text or "").strip()
        if text and not len(node):
            matched = next((field for field, tags in _TAGS.items() if name in tags), None)
            if matched == "type_name":
                type_name = type_name or text
            elif matched:
                _set_field(found, matched, text, confidence)
            elif name in _GENERIC_NAME and _role_of(path):
                _set_field(found, _role_of(path), text, confidence - 0.02)
            elif name in _GENERIC_ID and _role_of(path):
                _set_field(found, _role_of(path) + "_tax_id", text, confidence - 0.02)
        for child in list(node)[:5000]:
            walk(child, path + [name])

    walk(root, [])
    if "number" not in found or not ({"total", "amount"} & set(found)):
        return None
    kind = next((code for title, code in TYPES if title in unicodedata.normalize("NFKC", type_name)), "")
    if not kind:
        kind = "digital_normal" if len(found["number"][0]) == 20 else "invoice"
    _put(found, "type", kind, 0.9)
    return {"fields": found, "type_name": type_name}


def _ofd_members(bundle):
    infos = [info for info in bundle.infolist()[:2000] if not info.is_dir()]
    budget = MAX_OFD_READ
    for info in infos:
        if info.file_size > MAX_OFD_MEMBER or not info.filename.lower().endswith(".xml"):
            continue
        budget -= info.file_size
        if budget < 0:
            break
        yield info.filename, bundle.read(info)


def _text_objects(root):
    """(id, x, y, text) for each TextObject on an OFD page or template."""
    found = []
    for node in root.iter():
        if _local(node.tag) != "textobject":
            continue
        text = "".join(code.text or "" for code in node.iter() if _local(code.tag) == "textcode")
        try:
            x, y = (float(part) for part in (node.get("Boundary") or "").split()[:2])
        except ValueError:
            x, y = None, None
        found.append((node.get("ID") or "", x, y, text))
    return found


def _layout(objects):
    """Rebuilds lines from positioned text, so labels sit next to their values."""
    if not objects:
        return ""
    if any(x is None for _, x, _, _ in objects):
        return "\n".join(text for _, _, _, text in objects)
    lines = []
    for _, x, y, text in sorted(objects, key=lambda item: (item[2], item[1])):
        if lines and abs(lines[-1][0] - y) <= 1.5:
            lines[-1][1].append((x, text))
        else:
            lines.append([y, [(x, text)]])
    return "\n".join(" ".join(text for _, text in sorted(parts)) for _, parts in lines)


def read_ofd(path):
    """Fields from an .ofd file, read-only: embedded invoice XML first, then tagged text, then the page text."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size > MAX_OFD_BYTES:
        return None
    try:
        bundle = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        return None
    results, objects, custom = [], [], []
    with bundle:
        try:
            for name, raw in _ofd_members(bundle):
                lowered = name.lower()
                if re.search(r"(^|/)(pages/page_\d+|tpls/tpl_\d+)/content\.xml$", lowered):
                    root = _safe_xml(raw)
                    if root is not None:
                        objects.extend(_text_objects(root))
                elif "customtag" in lowered:
                    custom.append(raw)
                elif "attach" in lowered or "invoice" in lowered:
                    parsed = parse_xml(raw, 0.99)
                    if parsed:
                        results.append(parsed)
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError):
            return None
    texts = {object_id: text for object_id, _, _, text in objects if object_id}
    for raw in custom:
        root = _safe_xml(raw)
        if root is None:
            continue
        tagged = {}
        for node in root.iter():
            refs = [ref.text.strip() for ref in node if _local(ref.tag) == "objectref" and ref.text]
            if refs:
                tagged[_local(node.tag)] = "".join(texts.get(ref, "") for ref in refs)
        found = {}
        for tag, value in tagged.items():
            field = next((field for field, tags in _TAGS.items() if tag in tags and field != "type_name"), None)
            if field:
                _set_field(found, field, value, 0.97)
        if "number" in found:
            results.append({"fields": found, "type_name": ""})
    page = parse_text(_layout(objects)) if objects else None
    if page:
        page["fields"] = {field: (value, round(confidence * 0.97, 2)) for field, (value, confidence) in page["fields"].items()}
        results.append(page)
    if not results:
        return None
    merged = {"fields": {}, "type_name": next((item["type_name"] for item in results if item["type_name"]), "")}
    for item in results:
        for field, (value, confidence) in item["fields"].items():
            _put(merged["fields"], field, value, confidence)
    return merged


# ---------------------------------------------------------------- the ledger

def _sig(row):
    return f"{row['size']}|{row['mtime_ns']}|{row['content_hash']}|{row['extraction_status']}|{row['ocr']}|{PARSER_VERSION}"


def _invoice_key(fields):
    number = fields.get("number", ("", 0))[0]
    if not number:
        return None
    code = fields.get("code", ("", 0))[0]
    if len(number) == 20 or not code:
        return number
    return f"{code}:{number}"


def _parse_key(row, text):
    """The parse cache key. Text rows: a hash of the stored text (copies with the same words share it). OFD rows, whose
    text the archive does not keep: content_hash, or path, size and mtime when no hash was taken. Two empty hashes never match."""
    if row["ext"] == OFD_EXT:
        if row["content_hash"]:
            return "ofd:" + row["content_hash"]
        return "ofd:" + hashlib.sha1(f"{row['path']}|{row['size']}|{row['mtime_ns']}".encode("utf-8", "replace")).hexdigest()
    ocr = row["extraction_status"] == "ocr"
    return hashlib.sha1(f"{PARSER_VERSION}|{row['ext'] == '.xml'}|{ocr}|".encode() + text.encode("utf-8", "replace")).hexdigest()


def _parse_now(row, text):
    if row["ext"] == OFD_EXT:
        for candidate in (row["path"], row["archive_path"]):
            if candidate:
                try:
                    parsed = read_ofd(candidate)
                except (OSError, ValueError):
                    parsed = None
                if parsed:
                    return parsed
        return None
    if row["ext"] == ".xml" or text.lstrip().startswith("<?xml"):
        parsed = parse_xml(text)
        if parsed:
            return parsed
        text = re.sub(r"<[^>]+>", " ", text)
    return parse_text(text, ocr=row["extraction_status"] == "ocr")


def _likely(text):
    return "票" in text or "税" in text or "invoice" in text.lower()


def refresh(core):
    """Reads files that are new or changed since the last call. Returns the ids of files newly found to be invoices."""
    ensure_schema(core)
    marks = ",".join("?" * len(CANDIDATE_EXTS))
    with core._connect() as db:
        rows = [dict(row) for row in db.execute(
            f"SELECT f.id,f.path,f.archive_path,f.ext,f.size,f.mtime,f.mtime_ns,f.content_hash,f.extraction_status,f.ocr,"
            f"s.sig AS old_sig,s.invoice_key AS old_key FROM files f LEFT JOIN invoice_files s ON s.file_id=f.id"
            f" WHERE f.missing=0 AND f.ext IN ({marks})", CANDIDATE_EXTS)]
    changed = [row for row in rows if row["old_sig"] != _sig(row)]
    if not changed:
        return []
    now = time.time()
    updates, affected, fresh, cache, written = [], set(), [], {}, {}
    # In chunks, and only the text of files that could be invoices, so a first run over a large archive stays light.
    for start in range(0, len(changed), 400):
        chunk = changed[start:start + 400]
        ids = [row["id"] for row in chunk if row["ext"] != OFD_EXT]
        texts = {}
        if ids:
            with core._connect() as db:
                texts = {found["file_id"]: found["text"] or "" for found in db.execute(
                    "SELECT file_id,CASE WHEN instr(text,'票')>0 OR instr(text,'税')>0 OR instr(lower(text),'invoice')>0"
                    f" THEN text ELSE '' END AS text FROM file_bodies WHERE file_id IN ({','.join('?' * len(ids))})", ids)}
        for row in chunk:
            text = texts.get(row["id"], "")
            if row["ext"] != OFD_EXT and not _likely(text):
                updates.append((row["id"], _sig(row), "", None, row))
                continue
            key = _parse_key(row, text)
            if key not in cache:
                with core._connect() as db:
                    stored = db.execute("SELECT data FROM invoice_parse WHERE key=? AND version=?", (key, PARSER_VERSION)).fetchone()
                if stored:
                    cache[key] = json.loads(stored["data"])
                else:
                    parsed = _parse_now(row, text)
                    cache[key] = written[key] = {"invoice": bool(parsed), **(parsed or {})}
            parsed = cache[key]
            invoice_key = _invoice_key(parsed["fields"]) if parsed.get("invoice") else None
            updates.append((row["id"], _sig(row), key, invoice_key, row))
    with core._write_lock, core._connect() as db:
        db.executemany("INSERT OR REPLACE INTO invoice_parse(key,version,data,parsed_at) VALUES(?,?,?,?)",
                       [(key, PARSER_VERSION, json.dumps(data, ensure_ascii=False), now) for key, data in written.items()])
        # A code-less copy (an OCR'd photo that missed 发票代码) joins the coded invoice with the same number.
        resolved = []
        for file_id, sig, key, invoice_key, row in updates:
            if invoice_key and ":" not in invoice_key and len(invoice_key) == 8:
                matches = [found[0] for found in db.execute(
                    "SELECT invoice_key FROM invoice_ledger WHERE number=? AND code<>''", (invoice_key,))]
                matches += [other[3] for other in updates if other[3] and other[3].endswith(":" + invoice_key)]
                if len(set(matches)) == 1:
                    invoice_key = matches[0]
            resolved.append((file_id, sig, key, invoice_key, row))
        for file_id, sig, key, invoice_key, row in resolved:
            old = db.execute("SELECT invoice_key,seen_at,announced FROM invoice_files WHERE file_id=?", (file_id,)).fetchone()
            same = old is not None and old["invoice_key"] == invoice_key
            seen_at = old["seen_at"] if same else now
            announced = old["announced"] if same else 0
            db.execute("INSERT OR REPLACE INTO invoice_files(file_id,sig,parse_key,invoice_key,seen_at,announced) VALUES(?,?,?,?,?,?)",
                       (file_id, sig, key, invoice_key, seen_at, announced))
            if old is not None and old["invoice_key"]:
                affected.add(old["invoice_key"])
            if invoice_key:
                affected.add(invoice_key)
                if not same:
                    fresh.append(file_id)
        for invoice_key in affected:
            _rebuild_entry(db, invoice_key, now)
        db.execute("DELETE FROM invoice_parse WHERE key NOT IN (SELECT parse_key FROM invoice_files)")
    return fresh


def _merge(parses):
    """The best value of each field across the copies of one invoice, and fields the copies disagree on."""
    best, conflicts = {}, set()
    seen = {}
    for parsed in parses:
        for field, (value, confidence) in parsed.get("fields", {}).items():
            _put(best, field, value, confidence)
            seen.setdefault(field, []).append((value, confidence))
    for field, values in seen.items():
        top = best[field][0]
        if any(value != top and confidence >= LOW_CONFIDENCE for value, confidence in values) and field != "type":
            conflicts.add(field)
    return best, sorted(conflicts)


def _rebuild_entry(db, invoice_key, now):
    rows = db.execute(
        "SELECT s.file_id,s.seen_at,p.data,f.mtime FROM invoice_files s JOIN files f ON f.id=s.file_id"
        " LEFT JOIN invoice_parse p ON p.key=s.parse_key WHERE s.invoice_key=?", (invoice_key,)).fetchall()
    if not rows:
        return
    parses = [json.loads(row["data"]) for row in rows if row["data"]]
    best, _ = _merge(parses)
    value = {field: best.get(field, (None, 0))[0] for field in FIELDS}
    first_file = min(rows, key=lambda row: row["seen_at"])["file_id"]
    arrived = min(row["mtime"] for row in rows)
    first_seen = min(row["seen_at"] for row in rows)
    number = value["number"] or invoice_key.rpartition(":")[2]
    code = value["code"] or (invoice_key.partition(":")[0] if ":" in invoice_key else "")
    existing = db.execute("SELECT first_seen,arrived FROM invoice_ledger WHERE invoice_key=?", (invoice_key,)).fetchone()
    if existing:
        db.execute("UPDATE invoice_ledger SET number=?,code=?,file_id=?,date=?,total=?,amount=?,tax=?,seller=?,seller_tax_id=?,"
                   "buyer=?,buyer_tax_id=?,type=?,item=?,arrived=?,first_seen=? WHERE invoice_key=?",
                   (number, code, first_file, value["date"], value["total"], value["amount"], value["tax"], value["seller"],
                    value["seller_tax_id"], value["buyer"], value["buyer_tax_id"], value["type"], value["item"],
                    min(arrived, existing["arrived"] or arrived), min(first_seen, existing["first_seen"]), invoice_key))
    else:
        db.execute("INSERT INTO invoice_ledger(invoice_key,number,code,file_id,date,total,amount,tax,seller,seller_tax_id,buyer,"
                   "buyer_tax_id,type,item,arrived,first_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (invoice_key, number, code, first_file, value["date"], value["total"], value["amount"], value["tax"],
                    value["seller"], value["seller_tax_id"], value["buyer"], value["buyer_tax_id"], value["type"], value["item"],
                    arrived, first_seen))


def entries(core):
    """Every invoice with present files: {invoice_key: {ledger, fields, confidence, conflicts, files}}."""
    ensure_schema(core)
    with core._connect() as db:
        ledger = {row["invoice_key"]: dict(row) for row in db.execute("SELECT * FROM invoice_ledger")}
        rows = [dict(row) for row in db.execute(
            "SELECT s.invoice_key,s.seen_at,s.announced,p.data,f.id,f.source_id,f.name,f.path,f.kind,f.tags,f.mtime,f.missing,"
            "f.extraction_status FROM invoice_files s JOIN files f ON f.id=s.file_id LEFT JOIN invoice_parse p ON p.key=s.parse_key"
            " WHERE s.invoice_key IS NOT NULL AND f.missing=0 ORDER BY f.mtime")]
    found = {}
    for row in rows:
        try:
            row["tags"] = json.loads(row["tags"] or "[]")
        except ValueError:
            row["tags"] = []
        row["parse"] = json.loads(row.pop("data") or "{}")
        entry = found.setdefault(row["invoice_key"], {"key": row["invoice_key"], "ledger": ledger.get(row["invoice_key"], {}),
                                                     "files": []})
        entry["files"].append(row)
    return found


def _describe(entry, summary):
    best, conflicts = _merge([row["parse"] for row in entry["files"]])
    ledger = entry["ledger"]
    value = lambda field: best.get(field, (None, 0))[0]
    money = lambda field: float(value(field)) if value(field) is not None else None
    confidence = {field: best[field][1] for field in FIELDS if field != "type" and field in best}
    ticket = value("type") in ("railway", "air")  # Tickets print no seller, no tax split and no item line.
    needs = [field for field in FIELDS if field not in ("type", "code") and confidence.get(field, 0) < LOW_CONFIDENCE
             and not (field.startswith("buyer") and value(field) is None and value("buyer") in (None, "个人"))
             and not (ticket and value(field) is None and field in ("seller", "seller_tax_id", "amount", "tax", "item"))]
    needs = sorted(set(needs) | set(conflicts), key=FIELDS.index)
    if value("code") is not None and confidence.get("code", 0) < LOW_CONFIDENCE:
        needs.append("code")
    type_name = next((row["parse"].get("type_name") for row in entry["files"] if row["parse"].get("type_name")), "")
    return {"number": ledger.get("number") or value("number"), "code": value("code") or ledger.get("code") or None,
            "date": value("date"), "total": money("total"), "amount": money("amount"), "tax": money("tax"),
            "seller": value("seller"), "seller_tax_id": value("seller_tax_id"), "buyer": value("buyer"),
            "buyer_tax_id": value("buyer_tax_id"), "type": value("type"), "type_name": type_name or None, "item": value("item"),
            "files": [summary(row) for row in entry["files"]],
            "from_photo": any(row["extraction_status"] == "ocr" for row in entry["files"]),
            "claimed_month": ledger.get("claimed_month"), "confidence": confidence, "needs_check": needs,
            "disagreeing_copies": conflicts}


def _month(value):
    value = str(value or "").strip()
    if not value:
        return ""
    match = re.fullmatch(r"(\d{4})[-/.年]?(\d{1,2})月?", value)
    if not match or not 1 <= int(match[2]) <= 12:
        raise ValueError("month must look like 2026-11")
    return f"{int(match[1]):04d}-{int(match[2]):02d}"


def _month_of(timestamp):
    try:
        return dt.datetime.fromtimestamp(timestamp).strftime("%Y-%m")
    except (OSError, OverflowError, ValueError, TypeError):
        return ""


def _visible_entries(server, core):
    found = entries(core)
    rows = [row for entry in found.values() for row in entry["files"]]
    allowed = {row["id"] for row in server.visible(core, rows)}
    out = {}
    for key, entry in found.items():
        entry["files"] = [row for row in entry["files"] if row["id"] in allowed]
        if entry["files"]:
            out[key] = entry
    return out


# ---------------------------------------------------------------- tools

def _read(description, properties=None, required=()):
    return {"annotations": {"readOnlyHint": True}, "description": description,
            "inputSchema": {"type": "object", "properties": properties or {}, **({"required": list(required)} if required else {})}}


def _write(description, properties, required):
    return {"annotations": {"readOnlyHint": False, "destructiveHint": False}, "description": description,
            "inputSchema": {"type": "object", "properties": properties, "required": list(required)}}


_NUMBERS = {"type": "array", "items": {"type": "string"},
            "description": "Invoice numbers from the invoices tool (20 digits for 数电票; 8 digits, or code:number, for older VAT invoices)"}

TOOLS = (
    {"name": "invoices", **_read(
        "The invoices (发票) Roostfile found among the person's files, PDFs, OFD and XML 数电票, and photos or scans whose "
        "text was read: number, date, total with tax, amount and tax, seller and buyer with tax ids, type and first item, "
        "and the files each was found in. Each invoice counts once however many copies exist (a PDF and a photo of it, "
        "a copy in WeChat and in Downloads); 'duplicates' lists those copies. 'already_claimed' lists invoices claimed in "
        "an earlier month that turned up again. Use it to build a reimbursement sheet (报销单), and double-check every "
        "field listed in needs_check with the person before submitting: those were read with low confidence, often "
        "from a photo. month gives invoices issued that month plus those whose file arrived that month.",
        {"month": {"type": "string", "description": "A month such as 2026-11, or empty for all", "default": ""},
         "status": {"type": "string", "enum": ["all", "unclaimed", "claimed"], "default": "all"},
         "limit": {"type": "integer", "description": "Most invoices to return, up to 500", "default": 100}})},
    {"name": "mark_invoices_claimed", **_write(
        "Record that these invoices were claimed (报销) in a month, after the person submitted them. Roostfile remembers it "
        "by invoice number, so a later copy of the same invoice is flagged as already claimed. Files are not touched. "
        "Needs write access in Settings.",
        {"numbers": _NUMBERS, "month": {"type": "string", "description": "The month they were claimed in, such as 2026-11"}},
        ("numbers", "month"))},
    {"name": "unmark_invoices_claimed", **_write(
        "Undo mark_invoices_claimed for these invoices, for example ones marked by mistake or sent back by finance. "
        "Needs write access in Settings.", {"numbers": _NUMBERS}, ("numbers",))},
)
NAMES = tuple(tool["name"] for tool in TOOLS)


def _number(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None


def invoices(server, month="", status="all", limit=100):
    core = server.archive()
    month = _month(month)
    if status not in ("all", "unclaimed", "claimed"):
        raise ValueError("status must be all, unclaimed or claimed")
    limit = max(1, min(_number(limit, "limit"), 500))
    refresh(core)
    found = _visible_entries(server, core)
    listed, already, duplicates = [], [], []
    total_sum, unread = Decimal("0"), 0
    for entry in found.values():
        info = _describe(entry, server.summary)
        ledger = entry["ledger"]
        claimed_at = ledger.get("claimed_at")
        if info["claimed_month"] and claimed_at:
            later = [row for row in entry["files"]
                     if (row["seen_at"] > claimed_at or row["mtime"] > claimed_at)
                     and (not month or (_month_of(row["mtime"]) == month and info["claimed_month"] < month))]
            if later:
                already.append({"number": info["number"], "claimed_month": info["claimed_month"], "total": info["total"],
                                "seller": info["seller"], "date": info["date"], "new_files": [server.summary(row) for row in later]})
        if month and not ((info["date"] or "").startswith(month) or any(_month_of(row["mtime"]) == month for row in entry["files"])):
            continue
        if status == "unclaimed" and info["claimed_month"] or status == "claimed" and not info["claimed_month"]:
            continue
        listed.append(info)
        if len(info["files"]) > 1:
            duplicates.append({"number": info["number"], "files": info["files"]})
        if info["total"] is None:
            unread += 1
        else:
            total_sum += Decimal(str(info["total"]))
    listed.sort(key=lambda item: (item["date"] or "9999", item["number"] or ""))
    return {"month": month or None, "status": status,
            "totals": {"count": len(listed), "sum": float(total_sum.quantize(Decimal("0.01"))), "without_total": unread,
                       "needs_check": sum(1 for item in listed if item["needs_check"])},
            "invoices": listed[:limit], "more": max(0, len(listed) - limit),
            "duplicates": duplicates, "already_claimed": already}


def _writing(server):
    core = server.archive()
    if not server.can_write():
        raise PermissionError(NOT_ALLOWED_WRITE)
    return core


def _wanted(numbers):
    if isinstance(numbers, str):
        numbers = re.split(r"[\s,，;；]+", numbers)
    if not isinstance(numbers, (list, tuple)):
        raise ValueError("numbers must be a list of invoice numbers")
    out = []
    for raw in numbers:
        text = unicodedata.normalize("NFKC", str(raw)).strip()
        code, _, number = text.rpartition(":") if ":" in text else ("", "", text)
        code, number = re.sub(r"\D", "", code), re.sub(r"\D", "", number)
        if number:
            out.append((text, code, number))
    if not out:
        raise ValueError("numbers must name at least one invoice number")
    return out[:500]


def _claimable(server, core):
    """Ledger rows the assistant may act on: those with a file in a visible folder, or with no file left at all."""
    ensure_schema(core)
    with core._connect() as db:
        ledger = {row["invoice_key"]: dict(row) for row in db.execute("SELECT * FROM invoice_ledger")}
        rows = [dict(row) for row in db.execute(
            "SELECT s.invoice_key,f.id,f.source_id FROM invoice_files s JOIN files f ON f.id=s.file_id WHERE s.invoice_key IS NOT NULL")]
    allowed = {row["id"] for row in server.visible(core, rows)}
    with_files, shown = set(), set()
    for row in rows:
        with_files.add(row["invoice_key"])
        if row["id"] in allowed:
            shown.add(row["invoice_key"])
    return {key: row for key, row in ledger.items() if key in shown or key not in with_files}


def _match(ledger, code, number):
    found = [row for row in ledger.values() if row["number"] == number and (not code or row["code"] == code)]
    return found


def _brief(row):
    return {"number": row["number"], "code": row["code"] or None, "date": row["date"],
            "total": float(row["total"]) if row["total"] else None, "seller": row["seller"]}


def mark_invoices_claimed(server, numbers, month):
    core = _writing(server)
    month = _month(month)
    if not month:
        raise ValueError("month must look like 2026-11")
    wanted = _wanted(numbers)
    refresh(core)
    ledger = _claimable(server, core)
    marked, already, missing, unclear = [], [], [], []
    now = time.time()
    with core._write_lock, core._connect() as db:
        for text, code, number in wanted:
            found = _match(ledger, code, number)
            if not found:
                missing.append(text)
                continue
            if len(found) > 1:
                unclear.append({"number": text, "candidates": [f"{row['code']}:{row['number']}" for row in found]})
                continue
            row = found[0]
            if row["claimed_month"]:
                already.append({**_brief(row), "claimed_month": row["claimed_month"]})
                continue
            db.execute("UPDATE invoice_ledger SET claimed_month=?,claimed_at=? WHERE invoice_key=?", (month, now, row["invoice_key"]))
            row["claimed_month"] = month
            marked.append({**_brief(row), "claimed_month": month})
    reply = {"marked": marked, "already": already, "not_found": missing}
    if unclear:
        reply["ambiguous"] = unclear
    return reply


def unmark_invoices_claimed(server, numbers):
    core = _writing(server)
    wanted = _wanted(numbers)
    refresh(core)
    ledger = _claimable(server, core)
    unmarked, not_claimed, missing, unclear = [], [], [], []
    with core._write_lock, core._connect() as db:
        for text, code, number in wanted:
            found = _match(ledger, code, number)
            if not found:
                missing.append(text)
                continue
            if len(found) > 1:
                unclear.append({"number": text, "candidates": [f"{row['code']}:{row['number']}" for row in found]})
                continue
            row = found[0]
            if not row["claimed_month"]:
                not_claimed.append(row["number"])
                continue
            db.execute("UPDATE invoice_ledger SET claimed_month=NULL,claimed_at=NULL WHERE invoice_key=?", (row["invoice_key"],))
            unmarked.append({**_brief(row), "was_claimed_month": row["claimed_month"]})
    reply = {"unmarked": unmarked, "not_claimed": not_claimed, "not_found": missing}
    if unclear:
        reply["ambiguous"] = unclear
    return reply


HANDLERS = {"invoices": invoices, "mark_invoices_claimed": mark_invoices_claimed, "unmark_invoices_claimed": unmark_invoices_claimed}


def _settings(server) -> dict:
    try:
        data = json.loads((server.data_dir / "ui-state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def call(server, name, arguments):
    """Runs one tool. Answers in the archive's interface language, then puts the language back."""
    if not isinstance(arguments, dict):
        raise ValueError("arguments must be an object")
    before = i18n.language()
    i18n.set_language(_settings(server).get("language", "en"))
    try:
        return HANDLERS[name](server, **arguments)
    finally:
        i18n.set_language(before)


# ---------------------------------------------------------------- 小栖

def _say(lang, english, **values):
    import words_invoices
    wording = words_invoices.WORDS.get(english, english) if str(lang or "").startswith("zh") else english
    return wording.format(**values) if values else wording


def _yuan(value):
    return f"¥{Decimal(str(value)):,.2f}" if value is not None else ""


def _short_seller(name):
    if not name:
        return ""
    short = re.sub(r"[(（][^)）]*[)）]", "", name)
    for ending in ("股份有限公司", "有限责任公司", "有限公司", "分公司", "公司"):
        if short.endswith(ending) and len(short) > len(ending) + 1:
            short = short[:-len(ending)]
            break
    return short[:14]


def _when(lang, month):
    year, number = (int(part) for part in month.split("-"))
    this_year = dt.date.today().year
    if str(lang or "").startswith("zh"):
        if year == this_year:
            return _say(lang, "in month {month}", month=number)
        return _say(lang, "in month {month} of {year}", month=number, year=year)
    name = dt.date(year, number, 1).strftime("%B")
    return name if year == this_year else f"{name} {year}"


def invoice_lines(core, data_dir=None, lang="zh"):
    """At most two lines for 小栖 about invoices that arrived since the last call; they are then marked as announced.

    Old files (more than three days old when first seen, as when a folder is first added) are marked silently.
    Another copy of an invoice already announced says nothing, unless that invoice was claimed before.
    """
    refresh(core)
    now = time.time()
    found = entries(core)
    pending = [(entry, row) for entry in found.values() for row in entry["files"] if not row["announced"]]
    if not pending:
        return []
    lines = []
    claimed, new = [], []
    by_key = {}
    for entry, row in pending:
        by_key.setdefault(entry["key"], (entry, []))[1].append(row)
    month_start = dt.datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
    arrivals = sorted((min(row["mtime"] for row in entry["files"]), key) for key, entry in found.items())
    for key, (entry, rows) in by_key.items():
        fresh_rows = [row for row in rows if now - row["mtime"] <= QUIET_AFTER_SECONDS]
        if not fresh_rows:
            continue
        ledger = entry["ledger"]
        if ledger.get("claimed_month") and ledger.get("claimed_at") and any(row["seen_at"] > ledger["claimed_at"] for row in fresh_rows):
            claimed.append(entry)
        elif all(row in rows for row in entry["files"]):  # Every copy is new: the invoice itself just arrived.
            new.append(entry)
    for entry in claimed:
        info = _describe(entry, lambda row: row["id"])
        lines.append(_say(lang, "This invoice ({amount}, {seller}) was already claimed {when}",
                          amount=_yuan(info["total"]) or info["number"], seller=_short_seller(info["seller"]) or info["number"],
                          when=_when(lang, info["claimed_month"])) if info["seller"] or info["total"] is not None else
                     _say(lang, "This invoice was already claimed {when}", when=_when(lang, info["claimed_month"])))
    new.sort(key=lambda entry: (min(row["mtime"] for row in entry["files"]), entry["key"]))
    shown = 0
    for entry in new:
        if len(lines) >= 2:
            break
        if len(lines) == 1 and len(new) - shown > 1:
            rest = len(new) - shown
            amounts = [Decimal(str(_describe(item, lambda row: row["id"])["total"] or 0)) for item in new[shown:]]
            lines.append(_say(lang, "{count} more new invoices, {amount} in total", count=rest, amount=_yuan(sum(amounts))))
            shown = len(new)
            break
        info = _describe(entry, lambda row: row["id"])
        this_month = [key for moment, key in arrivals if moment >= month_start]
        position = this_month.index(entry["key"]) + 1 if entry["key"] in this_month else None
        seller = _short_seller(info["seller"])
        amount = _yuan(info["total"])
        if amount and seller and position:
            lines.append(_say(lang, "New invoice {amount} from {seller}, number {count} this month", amount=amount, seller=seller, count=position))
        elif amount and seller:
            lines.append(_say(lang, "New invoice {amount} from {seller}", amount=amount, seller=seller))
        elif amount:
            lines.append(_say(lang, "New invoice {amount}", amount=amount))
        else:
            lines.append(_say(lang, "New invoice from {seller}", seller=seller or info["number"]))
        shown += 1
    with core._write_lock, core._connect() as db:
        db.executemany("UPDATE invoice_files SET announced=1 WHERE file_id=?", [(row["id"],) for _, row in pending])
    return lines[:2]
