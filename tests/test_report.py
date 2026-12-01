"""The year in files: period boundaries, night saves, duplicates, badges, and the page itself."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".vendor"), str(ROOT)]
import study_report as sr
from i18n import ZH

CST = timezone(timedelta(hours=8))
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=CST).timestamp()
MB = 1024 * 1024


def at(*parts, tz=CST):
    return datetime(*parts, tzinfo=tz).timestamp()


_ids = iter(range(1, 100_000))


def row(name, folder="", when=None, size=1000, used=0.0, content_hash="", version_key=""):
    relative = f"{folder}/{name}" if folder else name
    return {"id": next(_ids), "source_id": 1, "path": f"/home/me/{relative}", "relative_path": relative, "name": name,
            "ext": Path(name).suffix.lower(), "kind": "", "size": size, "mtime": NOW - 86400 if when is None else when,
            "content_hash": content_hash, "version_key": version_key, "last_used": used, "indexed_at": NOW, "source_path": "/home/me"}


def report(rows, period="all"):
    return sr.build_report(rows, period, now=NOW, tz=CST)


class PeriodTests(unittest.TestCase):
    def test_term_starts_on_the_latest_first_of_september_or_february(self):
        self.assertEqual(sr.period_start("term", NOW, CST), at(2026, 9, 1))
        self.assertEqual(sr.period_start("term", at(2026, 3, 10, 9), CST), at(2026, 2, 1))
        self.assertEqual(sr.period_start("term", at(2026, 1, 15, 9), CST), at(2025, 9, 1))
        self.assertEqual(sr.period_start("term", at(2026, 9, 1), CST), at(2026, 9, 1))
        self.assertEqual(sr.period_start("term", at(2026, 8, 31, 23, 59), CST), at(2026, 2, 1))

    def test_year_and_all(self):
        self.assertEqual(sr.period_start("year", NOW, CST), at(2026, 1, 1))
        self.assertEqual(sr.period_start("all", NOW, CST), 0.0)

    def test_files_are_counted_in_their_period_only(self):
        rows = [row("before.pdf", when=at(2026, 8, 31, 23, 59)), row("first.pdf", when=at(2026, 9, 1, 0, 0)),
                row("last year.pdf", when=at(2025, 12, 31, 23, 0))]
        self.assertEqual(report(rows, "term")["count"], 1)
        self.assertEqual(report(rows, "year")["count"], 2)
        everything = report(rows, "all")
        self.assertEqual(everything["count"], 3)
        self.assertEqual(everything["start"], at(2025, 12, 31, 23, 0))  # All time starts at the first file.


class NightTests(unittest.TestCase):
    def test_saves_from_midnight_to_four_fifty_nine_count_in_local_time(self):
        rows = [row("a.docx", when=at(2026, 10, 10, 0, 0)), row("b.docx", when=at(2026, 10, 11, 2, 15)),
                row("c.docx", when=at(2026, 10, 12, 4, 59)), row("d.docx", when=at(2026, 10, 12, 5, 0)),
                row("e.docx", when=at(2026, 10, 12, 23, 59)), row("f.docx", when=at(2026, 10, 13, 2, 40))]
        r = report(rows)
        self.assertEqual(r["late_count"], 4)
        self.assertEqual(r["late_latest"]["time"], "04:59")
        self.assertEqual(r["late_latest"]["row"]["name"], "c.docx")
        self.assertEqual(r["late_hour"], 2)
        self.assertEqual(sum(r["hours"]), 6)

    def test_the_same_moment_is_not_late_elsewhere(self):
        moment = at(2026, 10, 11, 2, 15)  # 18:15 the evening before in UTC.
        self.assertEqual(sr.build_report([row("a.docx", when=moment)], "all", NOW, CST)["late_count"], 1)
        self.assertEqual(sr.build_report([row("a.docx", when=moment)], "all", NOW, timezone.utc)["late_count"], 0)

    def test_busiest_day(self):
        rows = [row(f"{n}.pdf", when=at(2026, 11, 2, 10 + n)) for n in range(3)] + [row("x.pdf", when=at(2026, 11, 3, 10))]
        busy = report(rows)["busiest"]
        self.assertEqual((busy["date"], busy["count"], busy["weekday"]), ("2026-11-02", 3, 0))


class DuplicateTests(unittest.TestCase):
    def test_same_hash_is_one_group_with_wasted_bytes(self):
        rows = [row("a.pdf", "x", size=5 * MB, content_hash="h1"), row("b.pdf", "y", size=5 * MB, content_hash="h1"),
                row("c.pdf", "z", size=5 * MB, content_hash="h1"), row("d.pdf", size=5 * MB, content_hash="h2")]
        groups = sr.duplicate_groups(rows)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["by"], "hash")
        self.assertEqual(groups[0]["extra"], 2)
        self.assertEqual(groups[0]["wasted"], 10 * MB)

    def test_different_hashes_are_never_duplicates_even_with_the_same_name(self):
        rows = [row("same.pdf", "x", size=2000, content_hash="h1"), row("same.pdf", "y", size=2000, content_hash="h2")]
        self.assertEqual(sr.duplicate_groups(rows), [])

    def test_without_a_hash_the_same_size_and_name_base_match(self):
        rows = [row("2023年12月六级真题第2套.pdf", "下载", size=15113), row("2023年12月六级真题第2套(1).pdf", "网盘", size=15113),
                row("2023年12月六级真题第2套 - 副本.pdf", "备份", size=15113), row("2023年12月六级真题第2套.pdf", "别处", size=15114),
                row("Report copy.pdf", size=4000), row("Report.pdf", "a", size=4000)]
        groups = sorted(sr.duplicate_groups(rows), key=lambda group: -group["extra"])
        self.assertEqual([len(group["copies"]) for group in groups], [3, 2])
        self.assertEqual(groups[0]["wasted"], 2 * 15113)
        self.assertEqual(groups[0]["copies"][0]["relative_path"], "下载/2023年12月六级真题第2套.pdf")
        self.assertTrue(all(group["by"] == "name" for group in groups))

    def test_a_shortened_name_at_exactly_the_same_size_matches_but_not_a_different_name(self):
        rows = [row("肖四_2026版.pdf", "考研", size=14302), row("肖四(1).pdf", "下载", size=14302), row("政治.pdf", size=14302)]
        groups = sr.duplicate_groups(rows)
        self.assertEqual(len(groups), 1)
        self.assertEqual({copy["name"] for copy in groups[0]["copies"]}, {"肖四_2026版.pdf", "肖四(1).pdf"})

    def test_empty_files_are_not_duplicates(self):
        self.assertEqual(sr.duplicate_groups([row("a.txt", size=0), row("a(1).txt", size=0)]), [])

    def test_report_keeps_groups_touching_the_period(self):
        old, new = at(2025, 3, 1), at(2026, 10, 1)
        rows = [row("a.pdf", "x", when=old, size=3000), row("a(1).pdf", "y", when=new, size=3000),
                row("b.pdf", "x", when=old, size=4000), row("b(1).pdf", "y", when=old, size=4000)]
        r = report(rows, "term")
        self.assertEqual([group["name"] for group in r["duplicates"]], ["a.pdf"])
        self.assertEqual((r["duplicate_extra"], r["duplicate_wasted"]), (1, 3000))


class ShelfAndFamilyTests(unittest.TestCase):
    def test_opened_ratio_by_count_and_size(self):
        rows = [row("a.pdf", size=900, used=NOW), row("b.pdf", size=50), row("c.pdf", size=50), row("d.pdf", size=0)]
        r = report(rows)
        self.assertEqual(r["opened_count"], 1)
        self.assertAlmostEqual(r["opened_share"], .25)
        self.assertAlmostEqual(r["opened_size_share"], .9)
        self.assertEqual(r["biggest"]["name"], "a.pdf")

    def test_shelf_sampling_keeps_opened_books(self):
        rows = [row(f"{n}.pdf", when=NOW - n * 60, used=NOW if n % 50 == 0 else 0) for n in range(500)]
        books = sr.shelf_books(rows, limit=96)
        self.assertEqual(len(books), 96)
        self.assertEqual(sum(book["opened"] for book in books), 10)

    def test_the_most_saved_file_joins_names_across_folders(self):
        rows = [row("论文初稿.docx", "论文", version_key="论文|论文.docx"), row("论文终稿.docx", "论文", version_key="论文|论文.docx"),
                row("论文终稿-最新.docx", "论文", version_key="论文|论文.docx"), row("论文-终稿-导师改2.docx", "论文"),
                row("论文-终稿-导师改3.docx", "WeChat Files/wxid/FileStorage/File/2026-11", when=NOW - 60),
                row("简历终版.pdf", "求职"), row("简历终版(2).pdf", "求职")]
        family = report(rows)["family"]
        self.assertEqual(family["count"], 5)
        self.assertEqual(family["name"], "论文-终稿-导师改3.docx")
        self.assertEqual(sr.family_core("肖四_2026版.pdf"), "肖四_2026版.pdf")
        self.assertEqual(sr.family_core("新建 Microsoft Word 文档.docx"), "")


class SourceTests(unittest.TestCase):
    def test_chat_folders_are_recognised_anywhere_in_the_path(self):
        for path in ("WeChat Files/wxid_1/FileStorage/File/2026-11/a.pdf", "Documents/xwechat_files/wxid/msg/file/a.pdf",
                     "Tencent Files/12345/FileRecv/a.pdf", "Library/Containers/com.tencent.xinWeChat/Data/a.pdf"):
            with self.subTest(path=path):
                self.assertTrue(sr.is_chat_path(path))
        for path in ("Documents/wechat notes.pdf", "WeChat Files", "下载/微信图片_20261102.jpg"):
            with self.subTest(path=path):
                self.assertFalse(sr.is_chat_path(path))

    def test_sources_are_top_folders_with_chat_folders_together(self):
        rows = [row("a.pdf", "WeChat Files/wxid/File"), row("b.pdf", "Tencent Files/1/FileRecv"), row("c.pdf", "下载"), row("d.pdf")]
        r = report(rows)
        self.assertEqual(r["sources"][0], {"source": sr.CHAT_SOURCE, "count": 2, "chat": True})
        self.assertEqual({item["source"] for item in r["sources"]}, {sr.CHAT_SOURCE, "下载", "me"})
        self.assertEqual(r["chat_share"], .5)
        self.assertEqual(r["folder_count"], 2)


class BadgeTests(unittest.TestCase):
    def keys(self, rows):
        return {badge["key"] for badge in report(rows)["badges"]}

    def test_hoarder_below_ten_percent_opened(self):
        rows = [row(f"{n}.bin", used=NOW if n < 2 else 0) for n in range(21)]  # 9.5%
        self.assertIn("hoarder", self.keys(rows))
        rows = [row(f"{n}.bin", used=NOW if n < 2 else 0) for n in range(20)]  # 10%
        self.assertNotIn("hoarder", self.keys(rows))

    def test_night_warrior_from_five_saves(self):
        late = [row(f"{n}.bin", when=at(2026, 10, 1 + n, 3)) for n in range(4)]
        self.assertNotIn("night", self.keys(late))
        self.assertIn("night", self.keys(late + [row("x.bin", when=at(2026, 10, 9, 1))]))

    def test_final_version_collector_from_five_versions(self):
        names = ["论文初稿.docx", "论文终稿.docx", "论文终稿-最新.docx", "论文终稿(2).docx", "论文-导师改2.docx"]
        self.assertNotIn("finals", self.keys([row(name, "论文") for name in names[:4]]))
        found = report([row(name, "论文") for name in names])["badges"]
        finals = next(badge for badge in found if badge["key"] == "finals")
        self.assertNotIn("论文", sr.badge_reason(finals))  # The shareable reason names no file.
        self.assertIn("论文", sr.badge_reason(finals, named=True))

    def test_copy_paste_hero_from_three_extra_copies(self):
        two = [row("a.pdf", size=2000), row("a(1).pdf", "x", size=2000), row("a(2).pdf", "y", size=2000)]
        self.assertNotIn("copies", self.keys(two))
        self.assertIn("copies", self.keys(two + [row("a - 副本.pdf", "z", size=2000)]))

    def test_wechat_courier_from_forty_percent(self):
        chat = [row(f"{n}.pdf", "WeChat Files/wxid/File") for n in range(5)]
        self.assertIn("chat", self.keys(chat + [row(f"o{n}.bin", "x") for n in range(7)]))  # 41.7%
        self.assertNotIn("chat", self.keys(chat + [row(f"o{n}.bin", "x") for n in range(8)]))  # 38.5%

    def test_calm_archivist_when_nothing_else_fits(self):
        self.assertEqual(self.keys([row("a.bin", used=NOW)]), {"calm"})
        self.assertEqual(report([])["badges"], [])

    def test_every_badge_and_caption_is_translated(self):
        rows = ([row(f"{n}.pdf", "WeChat Files/wxid/File", when=at(2026, 11, 7, 2, n), size=2 * 1024 ** 3 if n == 0 else 2000) for n in range(30)]
                + [row(f"简历{n}.pdf", size=3000 + n) for n in range(3)]
                + [row(name, "论文") for name in ("论文初稿.docx", "论文终稿.docx", "论文终稿-最新.docx", "论文终稿(2).docx", "论文-导师改2.docx")]
                + [row("a.pdf", size=2000), row("a(1).pdf", "x", size=2000), row("a(2).pdf", "y", size=2000), row("a(3).pdf", "z", size=2000)])
        everyone = report(rows)["badges"] + report([row(f"{n}.pdf", used=NOW) for n in range(12)])["badges"] + report([row("a.bin", used=NOW)])["badges"]
        keys = {badge["key"] for badge in everyone}
        self.assertTrue({"hoarder", "night", "finals", "copies", "chat", "resume", "pdf", "weekend", "big", "reader", "calm"} <= keys, keys)
        for badge in everyone:
            for text in (badge["title"], badge["reason"], badge["reason_named"]):
                self.assertIn(text, ZH)
        for name, _ in sr.TYPE_GROUPS:
            self.assertIn(name, ZH)

    def test_size_text(self):
        self.assertEqual(sr.size_text(512), "512 B")
        self.assertEqual(sr.size_text(1536), "1.5 KB")
        self.assertEqual(sr.size_text(83 * 1024 ** 3), "83 GB")


class PageTests(unittest.TestCase):
    """The page on the made-up student's archive. It only reads that archive."""

    @classmethod
    def setUpClass(cls):
        import desktop_app as ui
        from study_demo import prepare_study_demo
        cls.ui = ui
        cls.app = ui.QApplication.instance() or ui.QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(ui.STYLE)
        prepare_study_demo(ui.BASE, "zh")

    def setUp(self):
        import fun
        self.fun = fun
        self.window = self.ui.ArchiveWindow(demo="study", language_override="zh")
        self.window.setAttribute(self.ui.Qt.WA_DontShowOnScreen, True)
        self.window.resize(1440, 900)
        self.window.show()
        self.app.processEvents()
        self.page = self.window.study_pages["report"]

    def tearDown(self):
        from i18n import set_language
        self.fun.set_reduced(False)
        self.window.close()
        self.app.processEvents()
        set_language("en")

    def settle(self, ms=1800):
        from PySide6.QtTest import QTest
        QTest.qWait(ms)

    def test_the_story_shows_and_counts_up(self):
        self.window.open_module("report")
        self.app.processEvents()
        self.assertIs(self.window.pages.currentWidget(), self.page)
        self.assertGreater(self.page.report["count"], 20)
        self.assertTrue({"hero", "sources", "night", "busiest", "family", "shelf", "badges", "duplicates"} <= set(self.page.cards))
        self.assertIn(str(self.page.report["count"]), self.window.result_count.text())
        self.settle()
        hero = self.page.cards["hero"]
        self.assertTrue(hero.revealed)
        number, target, form = hero.counters[0]
        self.assertEqual(number.text(), form(target))
        for period in ("year", "all"):
            self.page.set_period(period)
            self.assertEqual(self.page.report["period"], period)
        self.page.scroll_to("shelf")
        self.settle(1600)
        self.assertTrue(self.page.cards["shelf"].revealed)
        self.assertTrue(self.page.shelf.ticker.timer.isActive())  # Dust drifts while the page is shown.
        self.window.select_place("all")
        self.settle(100)
        self.assertFalse(self.page.shelf.ticker.timer.isActive())

    def test_reduced_motion_shows_final_frames_at_once(self):
        self.fun.set_reduced(True)
        self.window.open_module("report")
        self.app.processEvents()
        self.page.check_reveal()
        hero = self.page.cards["hero"]
        number, target, form = hero.counters[0]
        self.assertEqual(number.text(), form(target))
        self.assertEqual(hero.drawings[0].progress, 1.0)
        self.page.scroll_to("shelf")
        self.assertEqual(self.page.shelf.progress, 1.0)
        self.assertFalse(self.page.shelf.ticker.timer.isActive())

    def test_duplicates_can_be_revealed_and_copied_but_not_deleted(self):
        from PySide6.QtWidgets import QApplication, QPushButton
        from i18n import t
        self.window.open_module("report")
        self.app.processEvents()
        self.assertGreaterEqual(len(self.page.report["duplicates"]), 3)
        buttons = [b.text() for b in self.page.cards["duplicates"].findChildren(QPushButton)]
        self.assertFalse([text for text in buttons if text not in (t("Show in folder"), t("Copy path"))])
        self.window.reveal_file = MagicMock()
        reveal = next(b for b in self.page.cards["duplicates"].findChildren(QPushButton) if b.text() == t("Show in folder"))
        reveal.click()
        first = self.page.report["duplicates"][0]["copies"][0]
        self.window.reveal_file.assert_called_once_with(first["id"])
        copy = next(b for b in self.page.cards["duplicates"].findChildren(QPushButton) if b.text() == t("Copy path"))
        copy.click()
        self.assertEqual(QApplication.clipboard().text(), first["path"])

    def test_the_shared_picture_hides_names_unless_asked(self):
        from PySide6.QtGui import QImage, QPainter
        import page_report
        self.window.open_module("report")
        self.app.processEvents()
        names = {row["name"] for row in self.page.rows} | {part for row in self.page.rows for part in row["relative_path"].split("/")[:-1]}
        names = {name for name in names if len(name) > 1}
        drawn = []
        original = QPainter.drawText

        def record(painter, *args):
            drawn.extend(arg for arg in args if isinstance(arg, str))
            return original(painter, *args)

        with tempfile.TemporaryDirectory() as folder, patch.object(QPainter, "drawText", record):
            path = self.page.export_to(folder)
            self.assertTrue(path and path.exists())
            image = QImage(str(path))
            self.assertEqual(image.width(), page_report.SHEET_W * page_report.SHEET_SCALE)
            self.assertGreater(image.height(), image.width() * 3)
            self.assertTrue(drawn)
            leaked = [text for text in drawn if any(name in text for name in names)]
            self.assertEqual(leaked, [])
            drawn.clear()
            again = self.page.export_to(folder, names=True)
            self.assertNotEqual(again, path)  # Never overwrites an earlier picture.
            self.assertTrue([text for text in drawn if any(name in text for name in names)])

    def test_the_story_lines_up_under_the_page_title(self):
        from PySide6.QtCore import QPoint
        import page_report
        self.window.open_module("report")
        self.app.processEvents()
        self.page.settle_layout()
        title_x = self.window.section_title.mapTo(self.window, QPoint(0, 0)).x()
        self.assertEqual(self.page.column.mapTo(self.window, QPoint(0, 0)).x(), title_x)
        self.assertLessEqual(self.page.column.width(), page_report.COLUMN)
        self.assertEqual(self.page.period_switch.objectName(), "viewSwitch")  # A segmented control, not loose tabs.

    def test_one_primary_button_and_names_are_chosen_in_the_export_dialog(self):
        from PySide6.QtWidgets import QCheckBox, QFileDialog, QPushButton
        from i18n import t
        self.window.open_module("report")
        self.app.processEvents()
        primaries = [b for b in self.page.findChildren(QPushButton) if b.objectName() == "primary" and b.isVisible()]
        self.assertEqual(primaries, [self.page.save_button])
        self.assertTrue(self.page.save_button.text().endswith("…"))
        self.assertEqual(self.page.findChildren(QCheckBox), [])  # The names box is in the dialog now.
        with tempfile.TemporaryDirectory() as folder, patch.object(QFileDialog, "getExistingDirectory", return_value=folder):
            dialog = self.page.open_export()
            self.assertFalse(dialog.names_box.isChecked())  # Off unless chosen.
            dialog.names_box.setChecked(True)
            with patch.object(self.page, "export_to", wraps=self.page.export_to) as export:
                dialog.export_button.click()
                export.assert_called_once_with(folder)
            self.assertTrue(self.page.show_names)
            self.assertEqual(len(list(Path(folder).glob("*.png"))), 1)
            again = self.page.open_export()
            self.assertTrue(again.names_box.isChecked())  # The last choice comes back.
            again.names_box.setChecked(False)
            again.cancel_button.click()
            self.assertTrue(self.page.show_names)  # Cancelling changes nothing.
            self.assertEqual(len(list(Path(folder).glob("*.png"))), 1)

    def test_bars_in_the_window_are_one_colour_and_the_longest_is_solid(self):
        from PySide6.QtGui import QImage, QPainter
        import page_report
        import theme
        items = [{"label": "a", "share": 1.0, "color": theme.FUN_RED, "note": "3"},
                 {"label": "b", "share": .5, "color": theme.FUN_SKY, "note": "1"}]
        brushes = []
        original = QPainter.setBrush

        def record(painter, brush):
            brushes.append(brush)
            return original(painter, brush)

        image = QImage(400, 60, QImage.Format_ARGB32)
        image.fill(0)
        with patch.object(QPainter, "setBrush", record):
            p = QPainter(image)
            page_report.paint_bars(p, page_report.QRectF(0, 0, 400, 60), items, 1.0, mono=True)
            p.end()
        fills = [page_report.QColor(b) for b in brushes if isinstance(b, page_report.QColor)]
        bars = [c for c in fills if c.rgb() == page_report.QColor(theme.ACCENT).rgb()]
        self.assertEqual([round(c.alphaF(), 1) for c in bars], [1.0, .6])
        self.assertFalse([c for c in fills if c.rgb() in (page_report.QColor(theme.FUN_RED).rgb(), page_report.QColor(theme.FUN_SKY).rgb())])

    def test_light_theme_switches_at_once_and_the_picture_follows(self):
        import theme
        import page_report
        from PySide6.QtGui import QImage
        self.addCleanup(theme.use, "dark")
        theme.use("dark")  # Whatever the saved appearance, start from dark; the setting itself is never written.
        self.window.select_place("study:report")
        self.settle(1300)
        page = self.page
        page.apply_theme()
        page.scroll_to("shelf")
        self.settle(1600)
        where = page.scroll.verticalScrollBar().value()
        hero = page.cards["hero"]
        self.assertIn(theme.DARK["TEXT"].lower(), hero.counters[0][0].styleSheet().lower())
        theme.use("light")
        page.apply_theme()
        hero = page.cards["hero"]
        number, target, form = hero.counters[0]
        self.assertIn(theme.LIGHT["TEXT"].lower(), number.styleSheet().lower())  # Was fixed at build time before.
        self.assertEqual(number.text(), form(target))  # The last frame at once, no replay.
        self.assertTrue(page.cards["shelf"].revealed)
        self.assertEqual(page.shelf.progress, 1.0)
        self.assertEqual(page.scroll.verticalScrollBar().value(), where)
        self.assertEqual(page_report.type_color("PDFs"), theme.LIGHT["FUN_RED"])
        self.assertEqual(page_report.badge_color("sky"), theme.LIGHT["FUN_SKY"])
        # Every colour used for text reads on the light card.
        for token in ("FUN_RED", "FUN_GOLD", "FUN_SKY", "FUN_PINK", "FUN_VIOLET", "ACCENT", "WARNING", "TEXT_2", "TEXT_3"):
            with self.subTest(token=token):
                self.assertGreaterEqual(theme.contrast(page_report.caption_color(theme.LIGHT[token]).name(), theme.LIGHT["CARD"]), 4.5)
        with tempfile.TemporaryDirectory() as folder:
            image = QImage(str(page.export_to(folder)))
            self.assertEqual(image.pixelColor(4, image.height() - 4).name(), page_report.PAPER["BG"].lower())  # The picture's own paper.
            theme.use("dark")
            page.apply_theme()
            self.assertIn(theme.DARK["TEXT"].lower(), page.cards["hero"].counters[0][0].styleSheet().lower())
            image = QImage(str(page.export_to(folder)))
            self.assertEqual(image.pixelColor(4, image.height() - 4).name(), page_report.PAPER["BG"].lower())  # Still paper on dark.

    def test_the_long_picture_is_the_same_in_either_theme_and_leaves_the_theme_alone(self):
        import theme
        import page_report
        from PySide6.QtGui import QImage, QPainter
        self.addCleanup(theme.use, "dark")
        self.window.open_module("report")
        self.app.processEvents()
        report = self.page.report
        pictures = {}
        for palette in ("dark", "light"):
            theme.use(palette)
            before = {key: getattr(theme, key) for key in (*theme.LIGHT, "name", "SHADOW_ALPHA", "FUN_COLORS")}
            with tempfile.TemporaryDirectory() as folder:
                pictures[palette] = QImage(str(self.page.export_to(folder)))
            self.assertEqual({key: getattr(theme, key) for key in before}, before)  # Every token is put back.
        dark, light = pictures["dark"], pictures["light"]
        self.assertEqual(dark.width(), page_report.SHEET_W * page_report.SHEET_SCALE)
        self.assertEqual(dark.height(), page_report.ShareSheet(report).size()[1])
        self.assertTrue(dark == light)
        # Each chapter is a numbered card; without names, the folders behind "where they came from" stay out too.
        drawn = []
        original = QPainter.drawText

        def record(painter, *args):
            drawn.extend(arg for arg in args if isinstance(arg, str))
            return original(painter, *args)

        with patch.object(QPainter, "drawText", record):
            sheet = page_report.ShareSheet(report, names=False)
            sheet.image()
        self.assertIn("01", drawn)
        self.assertIn(f"{len(sheet.blocks):02d}", drawn)
        folders = {item["source"] for item in report["sources"] if not item["chat"] and len(item["source"]) > 1}
        self.assertTrue(folders)
        self.assertFalse([text for text in drawn if any(folder in text for folder in folders)])
        drawn.clear()
        with patch.object(QPainter, "drawText", record):
            page_report.ShareSheet(report, names=True).image()
        self.assertTrue([text for text in drawn if any(folder in text for folder in folders)])


if __name__ == "__main__":
    unittest.main()
