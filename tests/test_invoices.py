"""The invoice ledger: recognising invoices in PDF text, OCR'd photos, OFD and XML, counting each once, and remembering claims.

Every company name and tax id here is made up and marked as such (虚构 / 测试 / FAKE).
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import invoices
from core import ArchiveCore
from mcp_server import Server


def fake_id(first17):
    """A tax id with a valid check character, but obviously fake (it contains FAKE)."""
    return first17 + invoices.uscc_check_char(first17)


BUYER = "示例测试科技（虚构）有限公司"
BUYER_ID = fake_id("91110108MA0FAKE01")
SELLER = "虚构餐饮管理（测试）有限公司"
SELLER_ID = fake_id("91310000MA1FAKE02")
SHOP = "假想文具测试有限公司"
SHOP_ID = fake_id("91440300MA5FAKE03")
HOTEL = "虚构酒店测试有限公司"
HOTEL_ID = fake_id("91330100MA2FAKE04")
TRAVEL = "测试差旅虚构服务有限公司"
TRAVEL_ID = fake_id("91500000MA6FAKE05")
DIGITAL_NUMBER = "26312000000012345678"

# A 数电票 as pypdf gives its text layer: buyer and seller side by side, the 购/销 column letters around them.
DIGITAL_PDF = f"""电子发票（普通发票）
发票号码：{DIGITAL_NUMBER}
开票日期：2026年11月03日
购 名称：{BUYER} 销 名称：{SELLER}
买 售
方 统一社会信用代码/纳税人识别号：{BUYER_ID} 方 统一社会信用代码/纳税人识别号：{SELLER_ID}
信 信
息 息
项目名称 规格型号 单 位 数 量 单 价 金 额 税率/征收率 税 额
*餐饮服务*餐费 次 1 1132.74 1132.74 13% 147.26
合 计 ¥1132.74 ¥147.26
价税合计（大写） ⓧ壹仟贰佰捌拾圆整 （小写）¥1280.00
备
注
开票人：测试员"""

# The same invoice photographed and read by Windows OCR: Chinese characters run together or spaced out, ¥ read as Y,
# a 0 read as O, and lines in a different order.
DIGITAL_OCR = f"""电子发票(普通发票)
发 票 号 码:{DIGITAL_NUMBER}
开票日期:2026年11月03日
购名称:{BUYER}销名称:{SELLER}
买方统一社会信用代码/纳税人识别号:{BUYER_ID}
售方统一社会信用代码/纳税人识别号:{SELLER_ID}
项目名称规格型号单位数量单价金额税率/征收率税额
*餐饮服务*餐费次11132.741132.7413%147.26
合计Y1132.74 Y147.26
价税合计(大写)⊗壹仟贰佰捌拾圆整(小写)Y128O.00
开票人:测试员"""

# An old-style 增值税电子普通发票: 发票代码 + 8-digit 发票号码, buyer on top and seller at the bottom.
OLD_PDF = f"""增值税电子普通发票
发票代码: 044031900111
发票号码: 87654321
开票日期: 2026年11月12日
校 验 码: 12345 67890 12345 67890
机器编号: 499099999999
购
买
方
名 称: {BUYER}
纳税人识别号: {BUYER_ID}
地 址、电 话:
开户行及账号:
货物或应税劳务、服务名称 规格型号 单 位 数 量 单 价 金 额 税率 税 额
*纸制品*打印纸 箱 2 176.99 353.98 13% 46.02
合 计 ¥353.98 ¥46.02
价税合计（大写） ⓧ肆佰圆整 （小写）¥400.00
销
售
方
名 称: {SHOP}
纳税人识别号: {SHOP_ID}
地 址、电 话: 测试市虚构路1号
收 款 人: 测试 复 核: 测试 开 票 人: 测试 销 售 方：（章）"""

HOTEL_NUMBER = "26332000000087654321"
TRAVEL_NUMBER = "26502000000011112222"

XML_INVOICE = f"""<?xml version="1.0" encoding="UTF-8"?>
<EInvoice>
  <Header><EInvoiceTag>SWEI3200</EInvoiceTag><InherentLabel><EInvoiceType><LabelName>电子发票（普通发票）</LabelName></EInvoiceType></InherentLabel></Header>
  <EInvoiceData>
    <SellerInformation><SellerIdNum>{TRAVEL_ID}</SellerIdNum><SellerName>{TRAVEL}</SellerName></SellerInformation>
    <BuyerInformation><BuyerIdNum>{BUYER_ID}</BuyerIdNum><BuyerName>{BUYER}</BuyerName></BuyerInformation>
    <BasicInformation><TotalAmWithoutTax>566.04</TotalAmWithoutTax><TotalTaxAm>33.96</TotalTaxAm><TotalTax-includedAmount>600.00</TotalTax-includedAmount></BasicInformation>
    <IssuItemInformation><ItemName>*旅游服务*代订车票服务费</ItemName></IssuItemInformation>
  </EInvoiceData>
  <TaxSupervisionInfo><InvoiceNumber>{TRAVEL_NUMBER}</InvoiceNumber><IssueTime>2026-11-20</IssueTime></TaxSupervisionInfo>
</EInvoice>"""


def text_objects(lines):
    """Content.xml TextObjects: each line a list of (x, text), placed at increasing y."""
    objects, number = [], 100
    for row, parts in enumerate(lines):
        for x, text in parts:
            number += 1
            objects.append(f'<ofd:TextObject ID="{number}" Boundary="{x} {10 + row * 6} 60 5" Font="1" Size="3">'
                           f'<ofd:TextCode X="0" Y="3">{text}</ofd:TextCode></ofd:TextObject>')
    return objects


def write_ofd(path, extra=None):
    lines = [
        [(80, "电子发票（普通发票）")],
        [(140, "发票号码："), (160, HOTEL_NUMBER)],
        [(140, "开票日期："), (160, "2026年11月08日")],
        [(5, "购买方信息"), (15, "名称："), (25, BUYER), (105, "销售方信息"), (115, "名称："), (125, HOTEL)],
        [(15, "统一社会信用代码/纳税人识别号："), (55, BUYER_ID), (115, "统一社会信用代码/纳税人识别号："), (155, HOTEL_ID)],
        [(5, "项目名称"), (60, "金额"), (90, "税额")],
        [(5, "*住宿服务*住宿费"), (60, "1886.79"), (90, "113.21")],
        [(5, "合计"), (60, "¥1886.79"), (90, "¥113.21")],
        [(5, "价税合计（大写）"), (40, "贰仟圆整"), (120, "（小写）¥2000.00")],
    ]
    content = ('<?xml version="1.0" encoding="UTF-8"?><ofd:Page xmlns:ofd="http://www.ofdspec.org/2016"><ofd:Content>'
               '<ofd:Layer ID="2">' + "".join(text_objects(lines)) + '</ofd:Layer></ofd:Content></ofd:Page>')
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("OFD.xml", '<?xml version="1.0" encoding="UTF-8"?><ofd:OFD xmlns:ofd="http://www.ofdspec.org/2016" '
                                   'Version="1.1" DocType="OFD"><ofd:DocBody><ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot>'
                                   '</ofd:DocBody></ofd:OFD>')
        bundle.writestr("Doc_0/Document.xml", '<?xml version="1.0"?><ofd:Document xmlns:ofd="http://www.ofdspec.org/2016"/>')
        bundle.writestr("Doc_0/Pages/Page_0/Content.xml", content)
        for name, data in (extra or {}).items():
            bundle.writestr(name, data)


class Parsing(unittest.TestCase):
    def value(self, parsed, field):
        return parsed["fields"][field][0]

    def test_digital_invoice_text_layer(self):
        parsed = invoices.parse_text(DIGITAL_PDF)
        self.assertIsNotNone(parsed)
        expect = {"number": DIGITAL_NUMBER, "date": "2026-11-03", "total": "1280.00", "amount": "1132.74", "tax": "147.26",
                  "buyer": BUYER, "buyer_tax_id": BUYER_ID, "seller": SELLER, "seller_tax_id": SELLER_ID,
                  "type": "digital_normal", "item": "*餐饮服务*餐费"}
        for field, value in expect.items():
            with self.subTest(field=field):
                self.assertEqual(self.value(parsed, field), value)
                self.assertGreaterEqual(parsed["fields"][field][1], 0.9)
        self.assertEqual(parsed["type_name"], "电子发票（普通发票）")

    def test_old_style_vat_invoice(self):
        parsed = invoices.parse_text(OLD_PDF)
        expect = {"code": "044031900111", "number": "87654321", "date": "2026-11-12", "total": "400.00", "amount": "353.98",
                  "tax": "46.02", "buyer": BUYER, "buyer_tax_id": BUYER_ID, "seller": SHOP, "seller_tax_id": SHOP_ID,
                  "type": "vat_e_normal", "item": "*纸制品*打印纸"}
        for field, value in expect.items():
            with self.subTest(field=field):
                self.assertEqual(self.value(parsed, field), value)

    def test_messy_ocr_reads_the_same_invoice_with_less_confidence(self):
        parsed = invoices.parse_text(DIGITAL_OCR, ocr=True)
        for field in ("number", "date", "total", "amount", "tax", "buyer", "seller", "buyer_tax_id", "seller_tax_id"):
            with self.subTest(field=field):
                self.assertEqual(self.value(parsed, field), invoices.parse_text(DIGITAL_PDF)["fields"][field][0])
        self.assertLess(parsed["fields"]["total"][1], invoices.parse_text(DIGITAL_PDF)["fields"]["total"][1])

    def test_ocr_total_without_cross_checks_needs_a_look(self):
        parsed = invoices.parse_text("电子发票(普通发票)\n发票号码:26312000000099990000\n开票日期:2026年11月05日\n价税合计 Y88.00", ocr=True)
        self.assertEqual(self.value(parsed, "total"), "88.00")
        self.assertLess(parsed["fields"]["total"][1], invoices.LOW_CONFIDENCE)

    def test_not_an_invoice(self):
        self.assertIsNone(invoices.parse_text("周五前记得把发票交给财务，报销单模板在群文件里。"))
        self.assertIsNone(invoices.parse_text("会议纪要 第三季度预算 合计 ¥1200.00"))

    def test_strong_markers_alone_make_an_invoice(self):
        parsed = invoices.parse_text("某发票 税额 13.00 价税合计 ¥113.00")
        self.assertIsNotNone(parsed)
        self.assertEqual(self.value(parsed, "total"), "113.00")

    def test_chinese_amounts_and_tax_ids(self):
        self.assertEqual(str(invoices._chinese_amount("壹仟贰佰捌拾圆整")), "1280.00")
        self.assertEqual(str(invoices._chinese_amount("贰万零伍拾叁圆柒角伍分")), "20053.75")
        self.assertEqual(str(invoices._chinese_amount("拾伍圆整")), "15.00")
        self.assertTrue(invoices._uscc_valid(BUYER_ID))
        self.assertFalse(invoices._uscc_valid(BUYER_ID[:-1] + ("0" if BUYER_ID[-1] != "0" else "1")))
        value, confidence = invoices._tax_id(BUYER_ID.replace("0", "O"))
        self.assertEqual(value, BUYER_ID)
        self.assertLess(confidence, 0.97)

    def test_xml_invoice(self):
        parsed = invoices.parse_xml(XML_INVOICE)
        expect = {"number": TRAVEL_NUMBER, "date": "2026-11-20", "total": "600.00", "amount": "566.04", "tax": "33.96",
                  "seller": TRAVEL, "seller_tax_id": TRAVEL_ID, "buyer": BUYER, "buyer_tax_id": BUYER_ID,
                  "item": "*旅游服务*代订车票服务费"}
        for field, value in expect.items():
            with self.subTest(field=field):
                self.assertEqual(self.value(parsed, field), value)

    def test_xml_with_a_dtd_is_refused(self):
        bomb = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><EInvoice><InvoiceNumber>&a;</InvoiceNumber></EInvoice>'
        self.assertIsNone(invoices.parse_xml(bomb))

    def test_ofd_page_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "hotel.ofd"
            write_ofd(path)
            parsed = invoices.read_ofd(path)
        expect = {"number": HOTEL_NUMBER, "date": "2026-11-08", "total": "2000.00", "amount": "1886.79", "tax": "113.21",
                  "buyer": BUYER, "seller": HOTEL, "seller_tax_id": HOTEL_ID, "item": "*住宿服务*住宿费"}
        for field, value in expect.items():
            with self.subTest(field=field):
                self.assertEqual(self.value(parsed, field), value)

    def test_ofd_custom_tags_and_attachment_win(self):
        tags = ('<?xml version="1.0"?><ofd:CustomTag xmlns:ofd="http://www.ofdspec.org/2016"><InvoiceNo>'
                '<ofd:ObjectRef PageRef="1">102</ofd:ObjectRef></InvoiceNo></ofd:CustomTag>')
        attachment = XML_INVOICE.replace(TRAVEL_NUMBER, HOTEL_NUMBER).replace("600.00", "2000.00")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "hotel.ofd"
            write_ofd(path, {"Doc_0/Tags/CustomTag.xml": tags, "Doc_0/Attachs/original_invoice.xml": attachment})
            parsed = invoices.read_ofd(path)
        self.assertEqual(self.value(parsed, "number"), HOTEL_NUMBER)
        self.assertEqual(parsed["fields"]["number"][1], 0.99)
        self.assertEqual(self.value(parsed, "seller"), TRAVEL)  # The attached XML is trusted over the page text.


class Ledger(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        home = self.root / "home"
        wechat = home / "WeChat Files" / "wxid_fake" / "FileStorage" / "File" / "2026-11"
        downloads = home / "Downloads"
        photos = home / "Pictures"
        for path in (wechat, downloads, photos):
            path.mkdir(parents=True)
        (wechat / "餐费发票.txt").write_text(DIGITAL_PDF, encoding="utf-8")
        (downloads / "餐费发票(1).txt").write_text(DIGITAL_PDF, encoding="utf-8")
        (downloads / "打印纸发票.txt").write_text(OLD_PDF, encoding="utf-8")
        (downloads / "备忘.txt").write_text("周五前记得把发票交给财务。", encoding="utf-8")
        (downloads / "dzfp_hotel.ofd").write_bytes(b"")
        write_ofd(downloads / "dzfp_hotel.ofd")
        (downloads / "dzfp_travel.xml").write_text(XML_INVOICE, encoding="utf-8")
        (photos / "IMG_0001.jpg").write_bytes(b"\xff\xd8\xff\xe0 fake photo")
        self.home, self.photos = home, photos
        self.data = self.root / "data"
        self.core = ArchiveCore(self.data)
        self.core.add_source(home)
        self.core.scan_all()
        self.core.save_ocr(self.file_id("IMG_0001.jpg"), DIGITAL_OCR)
        self.settings({"mcp": True})
        self.server = Server(self.data)

    def settings(self, values):
        (self.data / "ui-state.json").write_text(json.dumps(values), encoding="utf-8")

    def file_id(self, name):
        with self.core._connect() as db:
            return db.execute("SELECT id FROM files WHERE name=?", (name,)).fetchone()[0]

    def call(self, name, **arguments):
        return invoices.call(self.server, name, arguments)

    def by_number(self, reply):
        return {item["number"]: item for item in reply["invoices"]}

    def test_each_invoice_counts_once(self):
        reply = self.call("invoices")
        found = self.by_number(reply)
        self.assertEqual(set(found), {DIGITAL_NUMBER, "87654321", HOTEL_NUMBER, TRAVEL_NUMBER})
        self.assertEqual(reply["totals"]["count"], 4)
        self.assertEqual(reply["totals"]["sum"], 1280 + 400 + 2000 + 600)
        meal = found[DIGITAL_NUMBER]
        self.assertEqual({entry["name"] for entry in meal["files"]}, {"餐费发票.txt", "餐费发票(1).txt", "IMG_0001.jpg"})
        self.assertTrue(meal["from_photo"])
        self.assertEqual(meal["total"], 1280.0)
        self.assertEqual(meal["seller"], SELLER)
        self.assertEqual(meal["needs_check"], [])  # The PDF copies vouch for what the photo read.
        self.assertEqual(found["87654321"]["code"], "044031900111")
        self.assertEqual(found[HOTEL_NUMBER]["seller_tax_id"], HOTEL_ID)
        self.assertEqual(found[TRAVEL_NUMBER]["type_name"], "电子发票（普通发票）")
        self.assertEqual([group["number"] for group in reply["duplicates"]], [DIGITAL_NUMBER])
        self.assertEqual(reply["already_claimed"], [])
        json.dumps(reply)

    def test_photo_alone_and_its_checks(self):
        os.remove(self.home / "WeChat Files" / "wxid_fake" / "FileStorage" / "File" / "2026-11" / "餐费发票.txt")
        os.remove(self.home / "Downloads" / "餐费发票(1).txt")
        self.core.scan_all()
        meal = self.by_number(self.call("invoices"))[DIGITAL_NUMBER]
        self.assertEqual([entry["name"] for entry in meal["files"]], ["IMG_0001.jpg"])
        self.assertEqual(meal["total"], 1280.0)
        self.assertLess(meal["confidence"]["total"], 0.97)

    def test_parsing_is_cached_and_incremental(self):
        self.call("invoices")
        with self.core._connect() as db:
            parsed = db.execute("SELECT COUNT(*) FROM invoice_parse").fetchone()[0]
        self.assertEqual(invoices.refresh(self.core), [])  # Nothing changed, nothing read again.
        with self.core._connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM invoice_parse").fetchone()[0], parsed)
        # The two identical text copies share one parse.
        with self.core._connect() as db:
            keys = {row[0] for row in db.execute(
                "SELECT parse_key FROM invoice_files s JOIN files f ON f.id=s.file_id WHERE f.name LIKE '餐费发票%'")}
        self.assertEqual(len(keys), 1)

    def test_month_and_status_filters(self):
        self.assertEqual(self.call("invoices", month="2026-10")["totals"]["count"], 0)
        self.assertEqual(self.call("invoices", month="2026-11")["totals"]["count"], 4)
        with self.assertRaises(ValueError):
            self.call("invoices", month="November")
        with self.assertRaises(ValueError):
            self.call("invoices", status="paid")

    def test_claim_then_a_new_copy_is_flagged(self):
        self.settings({"mcp": True, "mcp_write": True})
        reply = self.call("mark_invoices_claimed", numbers=[DIGITAL_NUMBER, "87654321", "99999999"], month="2026-10")
        self.assertEqual({item["number"] for item in reply["marked"]}, {DIGITAL_NUMBER, "87654321"})
        self.assertEqual(reply["not_found"], ["99999999"])
        self.assertEqual(self.call("invoices", status="unclaimed")["totals"]["count"], 2)
        claimed = self.by_number(self.call("invoices", status="claimed"))
        self.assertEqual(claimed[DIGITAL_NUMBER]["claimed_month"], "2026-10")
        invoices.invoice_lines(self.core, self.data, "zh")  # What arrived before the claim is announced and done with.

        time.sleep(0.01)
        (self.photos / "IMG_0002.jpg").write_bytes(b"\xff\xd8\xff\xe0 another fake photo")
        self.core.scan_all()
        self.core.save_ocr(self.file_id("IMG_0002.jpg"), DIGITAL_OCR.replace("\n", " \n"))
        reply = self.call("invoices")
        self.assertEqual([item["number"] for item in reply["already_claimed"]], [DIGITAL_NUMBER])
        self.assertEqual([entry["name"] for entry in reply["already_claimed"][0]["new_files"]], ["IMG_0002.jpg"])
        self.assertEqual(reply["already_claimed"][0]["claimed_month"], "2026-10")
        this_month = time.strftime("%Y-%m")
        self.assertEqual(len(self.call("invoices", month=this_month)["already_claimed"]), 1)
        lines = invoices.invoice_lines(self.core, self.data, "zh")
        self.assertEqual(len(lines), 1)
        self.assertIn("已经报过", lines[0])
        self.assertIn("¥1,280.00", lines[0])
        self.assertEqual(invoices.invoice_lines(self.core, self.data, "zh"), [])

        again = self.call("mark_invoices_claimed", numbers=[DIGITAL_NUMBER], month="2026-12")
        self.assertEqual(again["marked"], [])
        self.assertEqual(again["already"][0]["claimed_month"], "2026-10")

    def test_claims_survive_the_files(self):
        self.settings({"mcp": True, "mcp_write": True})
        self.call("mark_invoices_claimed", numbers=["044031900111:87654321"], month="2026-11")
        os.remove(self.home / "Downloads" / "打印纸发票.txt")
        self.core.scan_all()
        self.assertNotIn("87654321", self.by_number(self.call("invoices")))
        (self.home / "Downloads" / "打印纸发票-重发.txt").write_text(OLD_PDF, encoding="utf-8")
        self.core.scan_all()
        self.assertEqual(self.by_number(self.call("invoices"))["87654321"]["claimed_month"], "2026-11")

    def test_unmark(self):
        self.settings({"mcp": True, "mcp_write": True})
        self.call("mark_invoices_claimed", numbers=[DIGITAL_NUMBER], month="2026-11")
        reply = self.call("unmark_invoices_claimed", numbers=[DIGITAL_NUMBER, HOTEL_NUMBER])
        self.assertEqual([item["number"] for item in reply["unmarked"]], [DIGITAL_NUMBER])
        self.assertEqual(reply["unmarked"][0]["was_claimed_month"], "2026-11")
        self.assertEqual(reply["not_claimed"], [HOTEL_NUMBER])
        self.assertIsNone(self.by_number(self.call("invoices"))[DIGITAL_NUMBER]["claimed_month"])

    def test_writing_needs_permission(self):
        with self.assertRaises(PermissionError):
            self.call("mark_invoices_claimed", numbers=[DIGITAL_NUMBER], month="2026-11")
        with self.assertRaises(PermissionError):
            self.call("unmark_invoices_claimed", numbers=[DIGITAL_NUMBER])
        self.settings({"mcp": True, "mcp_write": True})
        with self.assertRaises(ValueError):
            self.call("mark_invoices_claimed", numbers=[DIGITAL_NUMBER], month="")
        with self.assertRaises(ValueError):
            self.call("mark_invoices_claimed", numbers=[], month="2026-11")

    def test_hidden_folders_stay_out(self):
        self.settings({"mcp": True, "mcp_write": True, "mcp_hidden_sources": [str(self.home)]})
        reply = self.call("invoices")
        self.assertEqual(reply["invoices"], [])
        self.assertEqual(self.call("mark_invoices_claimed", numbers=[DIGITAL_NUMBER], month="2026-11")["not_found"], [DIGITAL_NUMBER])

    def test_xiaoqi_announces_new_invoices_once(self):
        lines = invoices.invoice_lines(self.core, self.data, "zh")
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("收到发票 ¥"), lines)
        self.assertIn("本月第 1 张", lines[0])
        self.assertIn("还有 3 张新发票", lines[1])
        self.assertEqual(invoices.invoice_lines(self.core, self.data, "zh"), [])
        # Another copy of an invoice already announced says nothing.
        (self.home / "Downloads" / "餐费发票(2).txt").write_text(DIGITAL_PDF, encoding="utf-8")
        self.core.scan_all()
        self.assertEqual(invoices.invoice_lines(self.core, self.data, "en"), [])

    def test_xiaoqi_line_for_one_invoice_in_english(self):
        invoices.invoice_lines(self.core, self.data, "en")
        (self.home / "Downloads" / "new.xml").write_text(
            XML_INVOICE.replace(TRAVEL_NUMBER, "26502000000033334444").replace("600.00", "1000.00").replace("566.04", "966.04"),
            encoding="utf-8")
        self.core.scan_all()
        lines = invoices.invoice_lines(self.core, self.data, "en")
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("New invoice ¥1,000.00 from 测试差旅虚构服务, number 5 this month"), lines)

    def test_old_files_are_not_announced(self):
        old = time.time() - 30 * 86400
        for path in self.home.rglob("*"):
            if path.is_file():
                os.utime(path, (old, old))
        self.core.scan_all()
        self.core.save_ocr(self.file_id("IMG_0001.jpg"), DIGITAL_OCR)
        self.assertEqual(invoices.invoice_lines(self.core, self.data, "zh"), [])

    def test_tool_definitions(self):
        self.assertEqual(set(invoices.NAMES), set(invoices.HANDLERS))
        for tool in invoices.TOOLS:
            self.assertIn("inputSchema", tool)
        self.assertTrue(invoices.TOOLS[0]["annotations"]["readOnlyHint"])
        self.assertIn("needs_check", invoices.TOOLS[0]["description"])


if __name__ == "__main__":
    unittest.main()
