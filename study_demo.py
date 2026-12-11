"""A made-up student's computer, for trying the study kit. Never reads personal files.

Every file is invented and says so. The layout copies the mess the study kit is
for: exam papers saved three times, a thesis in a dozen "final" versions, the
same résumé tailored per company, certificates scattered across folders, and a
chat app's download folder. Saved times are spread over the term so the year in
review and the version trees have a history to show.
"""
from __future__ import annotations

import io
import os
import time
import zipfile
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter

from core import ArchiveCore

DAY = 86400
NOTE = {"zh": "此文件为演示资料，内容均为虚构。", "en": "Sample data. Everything here is made up."}

# (relative path, kind, content, days ago[, hour of the night it was saved]). kind: pdf, docx, text, image, bytes, zip.
FILES = {
    "zh": [
        ("下载/2023年12月六级真题第2套.pdf", "pdf", ["2023年12月大学英语六级考试真题（第2套）", "Part I Writing", "Part II Listening Comprehension", "Part III Reading Comprehension", "Part IV Translation"], 40),
        ("下载/六级资料包/2023年12月六级真题第2套.pdf", "copy:下载/2023年12月六级真题第2套.pdf", None, 38),
        ("下载/网盘合集/2023年12月六级真题第2套(1).pdf", "copy:下载/2023年12月六级真题第2套.pdf", None, 21),
        ("下载/2023年12月六级听力第2套.mp3", "bytes", b"ID3" + bytes(4000), 40),
        ("下载/2024年6月六级真题第1套.pdf", "pdf", ["2024年6月大学英语六级考试真题（第1套）", "Part I Writing", "Part II Listening Comprehension"], 30, 3.08),
        ("考研/政治/肖四_2026版.pdf", "pdf", ["肖秀荣考研政治终极预测4套卷 2026版", "第一套 分析题 第34题"], 370),
        ("考研/政治/肖四_2027版.pdf", "pdf", ["肖秀荣考研政治终极预测4套卷 2027版", "第一套 分析题 第34题"], 12),
        ("下载/肖四(1).pdf", "copy:考研/政治/肖四_2026版.pdf", None, 9),
        ("考研/择校/北京某大学2027年硕士研究生招生简章.pdf", "pdf", ["北京某大学2027年硕士研究生招生简章", "网上报名时间：2026年10月15日至10月24日", "初试时间：2026年12月19日至12月20日", "复试名单将于2027年3月中旬公布"], 60),
        ("考研/择校/历年复试分数线.csv", "text", "学校,专业,2025,2026\n北京某大学,计算机技术,345,338\n上海某大学,软件工程,350,341\n", 58),
        ("考研/408/王道操作系统讲义_扫描版.pdf", "pdf", ["第三章 内存管理", "3.2 页表与地址变换", "多级页表可以减少页表所占的内存空间"], 120, 1.33),
        ("公告/2027年度中央机关公务员招考公告.pdf", "pdf", ["2027年度中央机关及其直属机构考试录用公务员公告", "网上报名时间：2026年10月15日8:00至10月24日18:00", "公共科目笔试时间：2026年11月29日", "资格复审时间另行通知"], 50),
        ("公告/某省2027年度考试录用公务员公告.pdf", "pdf", ["某省2027年度考试录用公务员公告", "报名时间：2027年1月20日至1月26日", "笔试时间：2027年3月14日", "资格复审：笔试成绩公布后5个工作日内"], 3),
        ("公告/2027国考职位表.csv", "text", "部门,职位,学历,专业,备注\n某海关,综合管理,硕士研究生及以上,法学,需经常出差\n某税务局,一级科员,本科及以上,经济学类,限应届毕业生\n某统计局,统计调查,本科及以上,统计学,不限户籍\n", 50),
        ("公告/2026年12月四六级考试报名通知.pdf", "pdf", ["2026年下半年全国大学英语四六级考试报名通知", "笔试时间：2026年12月12日", "口试时间：2026年11月21日至11月22日"], 80),
        ("证件/身份证正面.jpg", "image", "居民身份证（演示）", 200),
        ("证件/证件照_蓝底.jpg", "image", "证件照（演示）", 200),
        ("证件/学信网学历电子注册备案表.pdf", "pdf", ["教育部学籍在线验证报告（演示）", "在线验证码：DEMO-0000", "报告有效期至：2026年12月20日"], 25),
        ("证件/在读证明.pdf", "pdf", ["在读证明（演示）", "兹证明该生为我校在读研究生"], 25),
        ("证件/大学英语四六级成绩单.pdf", "pdf", ["全国大学英语四、六级考试成绩报告单（演示）", "六级 总分 552"], 300),
        ("证件/本科成绩单_盖章.pdf", "pdf", ["本科生成绩单（演示）", "教务处盖章"], 150),
        ("证件/获奖证书_数学建模.jpg", "image", "全国大学生数学建模竞赛 获奖证书（演示）", 260),
        ("求职/简历终版.pdf", "pdf", ["个人简历", "教育背景：某大学 计算机科学与技术", "实习经历：某科技公司 后端开发实习生"], 75),
        ("求职/简历终版(2).pdf", "pdf", ["个人简历", "教育背景：某大学 计算机科学与技术", "实习经历：某科技公司 后端开发实习生", "项目经历：校园二手交易平台"], 52),
        ("求职/简历-字节.pdf", "pdf", ["个人简历", "求职意向：后端开发", "实习经历：某科技公司 后端开发实习生", "项目经历：高并发消息队列"], 33, 0.87),
        ("求职/简历_英文.pdf", "pdf", ["Resume", "Education: Computer Science", "Internship: Backend developer"], 44),
        ("求职/面经/微信图片_20261102.jpg", "image", "二面：讲讲 Redis 持久化（演示）", 27),
        ("求职/录用意向书截图.png", "image", "请于2026年12月15日前回复是否接受（演示）", 6),
        ("论文/论文初稿.docx", "docx", ["第一章 绪论", "本文研究低信噪比条件下的信号检测方法。", "第二章 相关工作"], 210),
        ("论文/论文终稿.docx", "docx", ["第一章 绪论", "本文研究低信噪比条件下的信号检测方法，并提出一种改进算法。", "第二章 相关工作", "第三章 方法"], 95),
        ("论文/论文终稿-最新.docx", "docx", ["第一章 绪论", "本文研究低信噪比条件下的信号检测方法，并提出一种改进算法。", "第二章 相关工作", "第三章 方法", "第四章 实验"], 41, 1.67),
        ("论文/论文-终稿-导师改2.docx", "docx", ["第一章 绪论", "本文针对低信噪比条件下的信号检测问题，提出一种改进算法。", "第二章 相关工作", "第三章 方法", "第四章 实验", "第五章 总结"], 18, 2.22),
        ("WeChat Files/wxid_demo/FileStorage/File/2026-11/论文-终稿-导师改3.docx", "docx", ["第一章 绪论", "本文针对低信噪比条件下的信号检测问题，提出一种改进的检测算法。", "第二章 相关工作", "第三章 方法", "第四章 实验与分析", "第五章 总结与展望"], 2),
        ("论文/检测/查重报告_第3版.pdf", "pdf", ["学位论文检测报告（演示）", "总文字复制比：6.2%"], 15),
        ("论文/检测/AIGC检测报告.pdf", "pdf", ["AIGC 检测报告（演示）", "疑似 AI 生成比例：11%"], 14, 0.5),
        ("WeChat Files/wxid_demo/FileStorage/File/2026-11/复习范围.pdf", "pdf", ["大学物理（上）期末复习范围", "第3周 高斯定理", "第7周 静电场中的导体"], 10),
        ("下载/复习范围(1).pdf", "copy:WeChat Files/wxid_demo/FileStorage/File/2026-11/复习范围.pdf", None, 9),
        ("课程/大学物理/第3周_高斯定理.pdf", "pdf", ["第3周 高斯定理", "通过任意闭合曲面的电通量等于该曲面所包围的电荷除以真空介电常数"], 70),
        ("课程/大学物理/往年卷.zip", "zip", {"2024期末A卷.txt": "大学物理期末 A 卷\n三、计算题 用高斯定理求均匀带电球体的场强\n", "2023期末B卷.txt": "大学物理期末 B 卷\n一、选择题\n"}, 20),
        ("课程/高等数学/第12周_重积分.pdf", "pdf", ["第12周 重积分", "二重积分的计算"], 55),
        # For an AI assistant to revise from: mistake notes and photos of them, editions to tell apart, retest papers.
        ("考研/政治/肖八_2027版.pdf", "pdf", ["肖秀荣考研政治冲刺8套卷 2027版", "第三套 单选题 第5题 矛盾的同一性"], 30),
        ("考研/政治/腿姐背诵手册_2026版.pdf", "pdf", ["考研政治背诵手册 2026版", "马原 第一章 物质与意识"], 400),
        ("考研/政治/腿姐背诵手册_2027版.pdf", "pdf", ["考研政治背诵手册 2027版", "马原 第一章 物质与意识", "新增：中国式现代化"], 45),
        ("考研/政治/错题本_马原.docx", "docx", ["政治错题本 · 马原",
            "1. 肖八第三套第5题：把矛盾的同一性当成了斗争性。错因：没看清「相互依存、相互贯通」是同一性。",
            "2. 1000题第42题：实践是认识的来源，选成了「认识的目的」。错因：来源、动力、目的、标准分不清。",
            "3. 肖四第一套第7题：量变质变，把「度」理解成了数量。错因：度是保持质的数量界限。",
            "4. 腿姐押题第12题：社会存在决定社会意识，漏选「社会意识有相对独立性」。"], 6),
        ("考研/政治/错题/微信图片_20261205.jpg", "image", "政治错题 肖四第二套第3题\n联系的普遍性 vs 客观性\n错因：题干说「人为的联系」也是客观的", 7, 23.4),
        ("考研/政治/错题/微信图片_20261208.jpg", "image", "政治错题 史纲 第16题\n遵义会议的意义：选漏了「独立自主」\n错因：背诵手册第88页", 4),
        ("考研/英语/英语一_2025真题.pdf", "pdf", ["2025年全国硕士研究生招生考试 英语（一）", "Section II Reading Comprehension Part A"], 90),
        ("考研/英语/作文模板_笔记.docx", "docx", ["英语一大作文模板", "图表作文：先描述趋势，再分析原因，最后给出建议。"], 35),
        ("考研/英语/错题本_阅读.docx", "docx", ["英语阅读错题本", "2023 Text 2 第24题：推断题选了原文复述，错因：推断题答案不会照抄原文。", "2021 Text 4 第37题：态度题，作者是 cautious 不是 negative。"], 11),
        ("考研/数学/张宇1000题_错题整理.docx", "docx", ["数学一错题整理 · 张宇1000题", "第3章 第17题：洛必达用早了，先判断是不是未定式。", "第8章 第5题：二重积分换极坐标漏乘 r。"], 9, 1.5),
        ("考研/数学/数学一_2024真题.pdf", "pdf", ["2024年全国硕士研究生招生考试 数学（一）", "一、选择题"], 100),
        ("考研/复试/个人陈述_初稿.docx", "docx", ["个人陈述", "我本科就读于某大学计算机科学与技术专业。"], 20),
        ("考研/复试/个人陈述_改2.docx", "docx", ["个人陈述", "我本科就读于某大学计算机科学与技术专业，参与过两个科研项目。", "研究生阶段，我希望在分布式系统方向深入学习。"], 5),
        ("考研/复试/英语自我介绍.docx", "docx", ["Self-introduction", "Good morning, dear professors. My name is Xiao Qi."], 5),
    ],
}
FILES["en"] = [
    ("Downloads/CET6_2023-12_paper2.pdf", "pdf", ["CET-6 December 2023, paper 2", "Part I Writing"], 40),
    ("Downloads/pack/CET6_2023-12_paper2(1).pdf", "copy:Downloads/CET6_2023-12_paper2.pdf", None, 21),
    ("Exams/Civil service notice 2027.pdf", "pdf", ["Civil service exam notice", "Registration: 2026-10-15 to 2026-10-24", "Written exam: 2027-03-14"], 50),
    ("Documents/ID card front.jpg", "image", "ID card (sample)", 200),
    ("Documents/Transcript stamped.pdf", "pdf", ["Transcript (sample)"], 150),
    ("Jobs/Resume final.pdf", "pdf", ["Resume", "Education: Computer Science"], 75),
    ("Jobs/Resume final (2).pdf", "pdf", ["Resume", "Education: Computer Science", "Projects: campus marketplace"], 52),
    ("Thesis/Thesis draft.docx", "docx", ["Chapter 1 Introduction", "This thesis studies signal detection at low SNR."], 210),
    ("Thesis/Thesis final.docx", "docx", ["Chapter 1 Introduction", "This thesis studies signal detection at low SNR and proposes a better detector."], 41),
    ("Thesis/Thesis final - advisor edits.docx", "docx", ["Chapter 1 Introduction", "This thesis addresses signal detection at low SNR with an improved detector.", "Chapter 5 Conclusion"], 2),
]
USED = {"zh": ("简历-字节.pdf", "论文-终稿-导师改3.docx", "肖四_2027版.pdf", "复习范围.pdf"), "en": ("Resume final (2).pdf",)}


def study_demo_dir(base, language):
    return base / ".demo-data" / f"{language}-study"


def _pdf(path, lines, note):
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setPageMargins(QMarginsF(18, 18, 18, 18), QPageLayout.Millimeter)
    writer.setResolution(96)
    painter = QPainter(writer)
    font = QFont()
    font.setFamilies(["Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", "Noto Serif CJK SC"])
    font.setPixelSize(22)
    painter.setFont(font)
    y = 40
    for index, line in enumerate([*lines, "", note]):
        if index == 1:
            font.setPixelSize(15)
            painter.setFont(font)
        painter.drawText(QRectF(0, y, 640, 40), Qt.AlignLeft | Qt.AlignVCenter, line)
        y += 44 if index == 0 else 30
    painter.end()


def _docx(path, paragraphs):
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f"<w:body>{body}</w:body></w:document>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                        '<Default Extension="xml" ContentType="application/xml"/>'
                        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        bundle.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        bundle.writestr("word/document.xml", document)


def _image(path, caption):
    image = QImage(720, 460, QImage.Format_RGB32)
    image.fill(QColor("#E8E3D6"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor("#C9D7E6"))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(QRectF(30, 30, 660, 400), 22, 22)
    font = QFont()
    font.setFamilies(["Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", "Noto Serif CJK SC"])
    font.setPixelSize(30)
    painter.setFont(font)
    painter.setPen(QColor("#2D3A46"))
    painter.drawText(QRectF(60, 60, 600, 340), Qt.AlignCenter | Qt.TextWordWrap, caption)
    painter.end()
    image.save(str(path))


def prepare_study_demo(base, language="zh"):
    """Writes the sample files once, indexes them, and returns the archive folder."""
    language = language if language in FILES else "en"
    sample = base / "demo-files" / f"{language}-study"
    now = time.time()
    midnight = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
    for relative, kind, content, days, *hour in FILES[language]:
        path = sample / relative
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "pdf":
            _pdf(path, content, NOTE[language])
        elif kind == "docx":
            _docx(path, [*content, NOTE[language]])
        elif kind == "text":
            path.write_text(content, encoding="utf-8")
        elif kind == "image":
            _image(path, content)
        elif kind == "bytes":
            path.write_bytes(content)
        elif kind == "zip":
            with zipfile.ZipFile(path, "w") as bundle:
                for name, text in content.items():
                    bundle.writestr(name, text + NOTE[language])
        elif kind.startswith("copy:"):
            path.write_bytes((sample / kind[5:]).read_bytes())
        # A few saves at 2 a.m., which a student's term always has.
        moment = midnight - days * DAY + hour[0] * 3600 if hour else now - days * DAY
        os.utime(path, (moment, moment))
    folder = study_demo_dir(base, language)
    core = ArchiveCore(folder)
    if not core.sources():
        core.add_source(sample, mode="index")
        core.scan_all()
        for row in core.search(limit=500):
            if row["name"] in USED[language]:
                core.mark_used(row["id"])
    return folder
