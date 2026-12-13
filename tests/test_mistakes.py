"""The mistake book: photos of exercises filed by subject and chapter, red pen marks, repeats, and 小栖's one-time lines."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".vendor"))
from PIL import Image, ImageDraw

import mistakes
from core import ArchiveCore
from mcp_server import Server

DAY = 86400
# The same question, read twice by OCR with small differences.
INDUCTION_A = ("8．如图所示，无限长直导线中通有电流I，矩形线圈与导线共面，线圈宽为a，长为b，近边到导线距离为d。"
               "求通过线圈的磁通量，以及电流随时间变化时线圈中的感应电动势。解：Φ=μ0Ib/2π·ln((d+a)/d)")
INDUCTION_B = ("8. 如图所示,无限长直导线中通有电流I,矩形线圈与导线共面,线圈宽为a,长为b,近边到导线距离为d."
               "求通过线圈的磁通量,以及电流随时间变化时线圈中的感应电动势.解:Φ=μ0Ib/2π·ln((d+a)/d)")
INDUCTION_OLD = "5．一根导体棒在匀强磁场中以速度v运动，求棒两端的动生电动势，并用楞次定律判断方向。答案：ε=Blv"
INDUCTION_NEW = "3．线圈的自感系数为L，电流变化率为k，求自感电动势的大小，并说明楞次定律给出的方向。"
MAYUAN = "12．下列关于矛盾的普遍性和特殊性的说法，正确的是（ ）A．矛盾的特殊性寓于普遍性之中 B．…… 正确答案：C 错因：混淆了共性和个性"
MAYUAN_NEW = "7．实践是检验真理的唯一标准，这是因为（ ）A．实践具有直接现实性 B．真理是主观的 正确答案：A 错因：把认识的来源和检验标准弄混"
MENU = "本店菜单\n1. 宫保鸡丁 28元\n2. 鱼香肉丝 32元\n3. 米饭 2元\n欢迎光临"
UNKNOWN = "3．计算下列各式的值，并写出过程。答案：12"
HIDDEN = "1．求极限 lim(x→0) sin3x/x，错因：等价无穷小替换写错"
NOTEBOOK = ("高数错题本\n"
            "1. 求极限 lim(x→0)(1-cos x)/x² 错因：等价无穷小记错\n"
            "2. 计算二重积分 ∬D xy dσ，D 由 y=x 与 y=x² 围成，积分区域画错\n"
            "3. 求幂级数 Σ x^n/n 的收敛域，端点没检验\n")


def photo(path, red):
    """A light photo of a printed exercise; with red, a teacher's cross and circle in red pen."""
    image = Image.new("RGB", (1200, 900), (246, 244, 238))
    draw = ImageDraw.Draw(image)
    for row in range(14):
        draw.text((80, 60 + row * 55), "8. Find the flux and the EMF of the loop  x^2 + 2x = 0", fill=(30, 30, 30))
    draw.text((80, 840), path.name, fill=(90, 90, 90))  # each photo is its own picture
    if red:
        draw.line((700, 200, 900, 400), fill=(214, 28, 36), width=7)
        draw.line((900, 200, 700, 400), fill=(214, 28, 36), width=7)
        draw.ellipse((150, 500, 520, 700), outline=(220, 30, 40), width=7)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, quality=92)


def stamp(path, days_ago):
    moment = time.time() - days_ago * DAY
    os.utime(path, (moment, moment))


class MistakeBook(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        home, private = self.root / "home", self.root / "private"
        self.pictures = home / "Pictures"
        wechat = home / "WeChat Files" / "wxid_demo" / "FileStorage" / "File" / "2026-12"
        files = {
            self.pictures / "IMG_20251211_101500.jpg": (True, 2, INDUCTION_A),
            wechat / "mmexport1765500000000.jpg": (False, 1, INDUCTION_B),
            self.pictures / "IMG_20251020_090000.jpg": (False, 50, INDUCTION_OLD),
            self.pictures / "IMG_20251015_211000.jpg": (True, 58, MAYUAN),
            self.pictures / "IMG_20251212_220000.jpg": (True, 1, MAYUAN_NEW),
            self.pictures / "IMG_20251201_120000.jpg": (False, 3, MENU),
            self.pictures / "IMG_20251205_120000.jpg": (False, 4, UNKNOWN),
            private / "IMG_20251210_080000.jpg": (True, 2, HIDDEN),
        }
        for path, (red, days, _) in files.items():
            photo(path, red)
            stamp(path, days)
        (home / "下载").mkdir(parents=True)
        (home / "下载" / "高数错题本.txt").write_text(NOTEBOOK, encoding="utf-8")
        stamp(home / "下载" / "高数错题本.txt", 5)
        (home / "下载" / "班级通知.txt").write_text("周五下午开班会，请准时参加。", encoding="utf-8")
        self.core = ArchiveCore(self.root / "data")
        self.core.add_source(home)
        self.core.add_source(private)
        self.core.scan_all()
        self.ids = {}
        for path, (_, _, text) in files.items():
            file_id = self.file_id(path.name)
            self.core.save_ocr(file_id, text)  # as Windows OCR would
            self.ids[path.name] = file_id
        self.ids["高数错题本.txt"] = self.file_id("高数错题本.txt")
        hidden = [source["path"] for source in self.core.sources() if Path(source["path"]).name == "private"]
        (self.root / "data" / "ui-state.json").write_text(json.dumps({"mcp": True, "mcp_hidden_sources": hidden}), encoding="utf-8")
        self.server = Server(self.root / "data")

    def file_id(self, name):
        with self.core._connect() as db:
            return db.execute("SELECT id FROM files WHERE name=?", (name,)).fetchone()[0]

    def book(self, **arguments):
        return mistakes.call(self.server, "mistake_book", arguments)

    def item(self, reply, name):
        return next((item for item in reply["items"] if item["name"] == name), None)

    def test_classifier_and_subject_words(self):
        self.assertEqual(mistakes.classify("IMG_1.jpg", INDUCTION_A)[:2], ("大学物理", "电磁感应"))
        self.assertEqual(mistakes.classify("大学物理 第8章 习题.pdf", "1. 求电场强度 2. 求电势")[0], "大学物理")
        self.assertEqual(mistakes.classify("x.jpg", MAYUAN)[:2], ("政治", "马原·唯物辩证法"))
        self.assertEqual(mistakes.classify("x.jpg", "用中心极限定理近似计算概率")[:2], ("概率论", "大数定律与中心极限定理"))
        self.assertEqual(mistakes.classify("x.jpg", "设A为3阶矩阵，特征值为1,2,3，求A的特征向量")[0], "线性代数")
        self.assertEqual(mistakes.classify("x.jpg", "进程P1和P2用信号量实现同步，写出PV操作")[:2], ("408", "操作系统·进程管理"))
        self.assertEqual(mistakes.classify("x.jpg", MENU)[0], mistakes.UNSORTED)
        # An explicit subject name wins over another subject's keywords.
        self.assertEqual(mistakes.classify("线性代数 期末.jpg", "求极限和矩阵的秩")[0], "线性代数")
        subject, _, confidence = mistakes.classify("x.jpg", "导数")
        self.assertEqual(subject, "高等数学")
        self.assertTrue(0 < confidence <= 1)
        self.assertEqual(mistakes.resolve_subject("大物"), ("大学物理", ""))
        self.assertEqual(mistakes.resolve_subject("高数"), ("高等数学", ""))
        self.assertEqual(mistakes.resolve_subject("线代"), ("线性代数", ""))
        self.assertEqual(mistakes.resolve_subject("马原"), ("政治", "马原"))
        self.assertEqual(mistakes.resolve_subject("计组"), ("408", "计组"))
        self.assertIsNone(mistakes.resolve_subject("烹饪"))

    def test_red_pen_marks(self):
        marked = mistakes.red_share(str(self.pictures / "IMG_20251211_101500.jpg"))
        plain = mistakes.red_share(str(self.pictures / "IMG_20251201_120000.jpg"))
        self.assertTrue(mistakes.has_red_marks(marked), marked)
        self.assertFalse(mistakes.has_red_marks(plain), plain)
        self.assertIsNone(mistakes.red_share(str(self.root / "nothing.jpg")))

    def test_book_files_photos_and_notes(self):
        reply = self.book()
        names = {item["name"] for item in reply["items"]}
        self.assertNotIn("IMG_20251201_120000.jpg", names)  # the menu
        self.assertNotIn("班级通知.txt", names)
        self.assertNotIn("IMG_20251210_080000.jpg", names)  # in a folder hidden from assistants
        first = self.item(reply, "IMG_20251211_101500.jpg")
        self.assertEqual((first["subject"], first["chapter"]), ("大学物理", "电磁感应"))
        self.assertTrue(first["red_marks"])
        self.assertEqual(first["from"], "Pictures")
        self.assertIn("磁通量", first["excerpt"])
        self.assertLessEqual(len(first["excerpt"]), 160)
        self.assertEqual(first["id"], self.ids["IMG_20251211_101500.jpg"])
        self.assertIn("path", first)
        second = self.item(reply, "mmexport1765500000000.jpg")
        self.assertEqual(second["from"], "WeChat")
        self.assertFalse(second["red_marks"])
        # The same question photographed twice.
        self.assertEqual(first["repeats"], [second["id"]])
        self.assertEqual(second["repeats"], [first["id"]])
        self.assertEqual(self.item(reply, "IMG_20251020_090000.jpg")["repeats"], [])
        # The older 电磁感应 question came first; the two photos of the new one are the chapter's second question.
        self.assertEqual(self.item(reply, "IMG_20251020_090000.jpg")["times_in_chapter"], 1)
        self.assertEqual(first["times_in_chapter"], 2)
        self.assertEqual(second["times_in_chapter"], 2)
        notes = self.item(reply, "高数错题本.txt")
        self.assertEqual((notes["subject"], notes["source_type"], notes["questions"]), ("高等数学", "document", 3))
        self.assertEqual(notes["from"], "Downloads")
        unsorted = self.item(reply, "IMG_20251205_120000.jpg")
        self.assertEqual(unsorted["subject"], mistakes.UNSORTED)
        # Newest first.
        times = [item["modified"] for item in reply["items"]]
        self.assertEqual(times, sorted(times, reverse=True))
        subjects = {entry["subject"]: entry for entry in reply["subjects"]}
        self.assertEqual(subjects["大学物理"]["count"], 3)
        self.assertEqual(subjects["大学物理"]["chapters"], [{"chapter": "电磁感应", "count": 3}])
        self.assertEqual(subjects["政治"]["count"], 2)
        self.assertEqual(reply["subjects"][-1]["subject"], mistakes.UNSORTED)
        self.assertEqual(reply["total"], 7)
        self.assertEqual(reply["questions"], 6)  # two photos of one question count once
        json.dumps(reply, ensure_ascii=False)

    def test_filters_and_months(self):
        physics = self.book(subject="大物")
        self.assertEqual({item["subject"] for item in physics["items"]}, {"大学物理"})
        self.assertEqual(physics["total"], 3)
        politics = self.book(subject="马原")
        self.assertEqual(politics["total"], 2)
        self.assertTrue(all(item["chapter"].startswith("马原") for item in politics["items"]))
        self.assertEqual(self.book(subject="高数")["total"], 1)
        self.assertEqual(self.book(chapter="电磁感应")["total"], 3)
        self.assertEqual(self.book(subject="电磁感应")["total"], 3)  # a chapter typed as the subject still works
        recent = self.book(subject="大学物理", days=10)
        self.assertEqual(recent["total"], 2)
        limited = self.book(limit=2)
        self.assertEqual((len(limited["items"]), limited["more"]), (2, 5))
        self.assertEqual(self.book(subject="烹饪")["total"], 0)
        months = politics["by_month"]
        self.assertEqual(len(months), 6)
        self.assertEqual(months[-1]["month"], time.strftime("%Y-%m"))
        expected = {}
        for days in (58, 1):
            key = mistakes._month(time.time() - days * DAY)
            expected[key] = expected.get(key, 0) + 1
        self.assertEqual({entry["month"]: entry["count"] for entry in months if entry["count"]}, expected)
        # Two photos of one question count once a month.
        physics_months = {entry["month"]: entry["count"] for entry in physics["by_month"]}
        self.assertEqual(sum(physics_months.values()), 2)
        with self.assertRaises(ValueError):
            self.book(days="soon")
        with self.assertRaises(LookupError):
            mistakes.call(self.server, "nothing", {})

    def test_only_new_or_changed_files_are_read_and_each_image_opened_once(self):
        mistakes.refresh(self.core)
        with patch.object(mistakes, "red_share", wraps=mistakes.red_share) as looked, \
                patch.object(mistakes, "classify", wraps=mistakes.classify) as filed:
            self.assertEqual(mistakes.refresh(self.core)["changed"], 0)
            self.book()
            self.assertEqual((looked.call_count, filed.call_count), (0, 0))
            # The same picture saved again elsewhere, with the same content hash: no second look.
            copy = self.pictures / "IMG_20251211_101500(1).jpg"
            copy.write_bytes((self.pictures / "IMG_20251211_101500.jpg").read_bytes())
            self.core.scan_all()
            copy_id = self.file_id(copy.name)
            with self.core._connect() as db:
                original = self.ids["IMG_20251211_101500.jpg"]
                db.execute("UPDATE files SET content_hash='abc123' WHERE id IN (?,?)", (original, copy_id))
            self.core.save_ocr(copy_id, INDUCTION_A)
            mistakes.refresh(self.core)
            self.assertEqual(looked.call_count, 1)  # the original's hash changed, so it is looked at once
            self.assertEqual(filed.call_count, 2)
        with self.core._connect() as db:
            red = db.execute("SELECT red FROM mistake_items WHERE file_id=?", (copy_id,)).fetchone()[0]
        self.assertEqual(red, 1)

    def test_files_without_a_hash_never_share_a_key(self):
        one = {"content_hash": "", "path": "/a/IMG_1.jpg", "size": 10, "mtime_ns": 5, "name": "IMG_1.jpg"}
        other = {**one, "path": "/b/IMG_1.jpg"}
        self.assertNotEqual(mistakes._mark_key(one), mistakes._mark_key(other))
        self.assertEqual(mistakes._mark_key({**one, "content_hash": "x"}), mistakes._mark_key({**other, "content_hash": "x"}))

    def test_repeat_groups(self):
        groups = mistakes.repeat_groups([(1, mistakes.normalised(INDUCTION_A)), (2, mistakes.normalised(INDUCTION_B)),
                                         (3, mistakes.normalised(INDUCTION_OLD)), (4, mistakes.normalised(MAYUAN))])
        self.assertEqual(groups[1], groups[2])
        self.assertEqual(len({groups[1], groups[3], groups[4]}), 3)

    def test_new_mistakes_are_announced_once(self):
        state = {}
        self.assertEqual(mistakes.new_mistake_lines(self.core, self.root / "data", "zh", state), [])  # takes note of what is there
        self.assertEqual(mistakes.new_mistake_lines(self.core, self.root / "data", "zh", state), [])
        new = self.pictures / "IMG_20251213_093000.jpg"
        photo(new, True)
        old = self.pictures / "IMG_20250901_100000.jpg"
        photo(old, True)
        stamp(old, 100)
        self.core.scan_all()
        self.assertEqual(mistakes.new_mistake_lines(self.core, None, "zh", state), [])  # words not read yet
        self.core.save_ocr(self.file_id(new.name), INDUCTION_NEW)
        self.core.save_ocr(self.file_id(old.name), HIDDEN)  # an old photo read only now: filed quietly
        lines = mistakes.new_mistake_lines(self.core, None, "zh", state)
        self.assertEqual(lines, ["新错题：大学物理·电磁感应（这一章第 3 次错）"])
        self.assertEqual(mistakes.new_mistake_lines(self.core, None, "zh", state), [])
        self.assertEqual(mistakes.new_mistake_lines(self.core, None, "zh", {}), [])  # said once, even without the state
        again = self.pictures / "IMG_20251213_120000.jpg"
        photo(again, False)
        self.core.scan_all()
        self.core.save_ocr(self.file_id(again.name), INDUCTION_A.replace("求通过", "求出通过"))
        self.assertEqual(mistakes.new_mistake_lines(self.core, None, "en", state),
                         ["New mistake: 大学物理·电磁感应 (you photographed this question before)"])
        self.assertEqual(mistakes.new_mistake_lines(self.core, None, "en", state), [])
        self.assertIn(self.file_id(old.name), {item["id"] for item in self.book(subject="高数")["items"]})

    def test_many_new_mistakes_make_two_lines_at_most(self):
        mistakes.new_mistake_lines(self.core, None, "zh", {})
        texts = (INDUCTION_NEW, "2．设A为3阶矩阵，特征值为1,2,3，求A的特征向量。错因：算错", "4．用中心极限定理近似计算概率，答案见解析",
                 "6．进程P1和P2用信号量实现同步，写出PV操作，错因：漏了互斥")
        for number, text in enumerate(texts):
            path = self.pictures / f"IMG_20251213_10{number}000.jpg"
            photo(path, True)
        self.core.scan_all()
        for number, text in enumerate(texts):
            self.core.save_ocr(self.file_id(f"IMG_20251213_10{number}000.jpg"), text)
        lines = mistakes.new_mistake_lines(self.core, None, "zh", {})
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "新错题：大学物理·电磁感应（这一章第 3 次错）")
        self.assertTrue(lines[1].startswith("另有 3 道新错题，已归到"), lines[1])
        self.assertEqual(mistakes.new_mistake_lines(self.core, None, "zh", {}), [])

    def test_the_hook_never_raises(self):
        class Broken:
            db_path = "nowhere"

            def _connect(self):
                raise OSError("gone")
        self.assertEqual(mistakes.new_mistake_lines(Broken(), None, "zh", {}), [])


if __name__ == "__main__":
    unittest.main()
