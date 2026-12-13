"""The mistake book that builds itself (错题自动归科), and its tool for connected AI assistants.

Students photograph the exercises they got wrong. The photos land in Pictures, in
WeChat's or QQ's folders, named IMG_2025…, and a text-only assistant cannot read
them. Roostfile already reads the words in photos and scans on this computer
(stored as the file's text, extraction_status='ocr'), so it can tell which photos
are exercises, look for red pen marks, file each one under a subject and chapter,
and notice when the same question was photographed twice.

Everything is remembered in this module's own tables, keyed by each file's
signature (and red marks by content), so a refresh only looks at new or changed
files and each image is opened at most once. The person's files are only read.

This file never imports mcp_server (run as a script, it would load twice), so it
reports problems with LookupError, PermissionError and ValueError.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import time
from collections import Counter, defaultdict

import i18n
from chat_inbox import chat_app_of
from core import _normal
from search_ux import DOCUMENT_EXTS, IMAGE_EXTS

UNSORTED = "未分科"
NO_CHAPTER = "未分章"
MIN_CONFIDENCE = 0.35
EXCERPT = 160
SIMILAR = 0.75  # Jaccard on character shingles: the same question photographed twice
SHINGLE = 2
NORM_LIMIT = 1200  # characters of a question kept for finding repeats
CLASSIFY_LIMIT = 20000  # characters of a long document read for its subject
RED_SIDE = 512  # images are looked at this small
RED_MIN, RED_MAX = 0.002, 0.25  # share of strongly red pixels that means pen marks, not a red poster
RED_MAX_BYTES = 60 * 1024 * 1024
BOOK_BUDGET = 8.0  # seconds a tool call may spend opening images
GUI_BUDGET = 1.5  # seconds after a scan
FRESH_DAYS = 7  # older photos whose words were only read now are filed without a word
MONTHS = 6
PHOTO_EXTS = frozenset(IMAGE_EXTS - {".svg", ".ico", ".gif"})
SCAN_TEXT_LIMIT = 3000  # a scanned page or two; a scanned book of exercises is not a mistake

# ---------------------------------------------------------------- lexicon
# Each subject: names (an explicit mention wins), sections with their own names (政治's 马原, 408's 数据结构),
# and chapters with keywords. Keywords are matched longest first, so 中心极限定理 never counts as 极限.

SUBJECTS = (
    {"subject": "高等数学", "names": ("高等数学", "高数", "微积分", "数学分析"), "sections": {}, "chapters": (
        ("函数与极限", ("极限", "连续性", "间断点", "无穷小", "无穷大", "洛必达", "夹逼", "等价无穷小", "重要极限", "lim")),
        ("导数与微分", ("导数", "微分", "求导", "切线方程", "隐函数", "高阶导数", "可导", "导函数")),
        ("中值定理与导数应用", ("中值定理", "罗尔定理", "拉格朗日中值", "柯西中值", "泰勒公式", "单调性", "极值", "凹凸", "拐点", "渐近线")),
        ("不定积分", ("不定积分", "原函数", "换元积分", "分部积分", "第一类换元", "第二类换元")),
        ("定积分及应用", ("定积分", "变上限积分", "反常积分", "广义积分", "旋转体体积", "弧长", "牛顿-莱布尼茨", "牛顿莱布尼茨")),
        ("多元函数微分学", ("偏导数", "偏导", "全微分", "多元函数", "方向导数", "梯度", "条件极值", "拉格朗日乘数")),
        ("重积分", ("二重积分", "三重积分", "累次积分", "交换积分次序", "积分区域", "极坐标")),
        ("曲线积分与曲面积分", ("曲线积分", "曲面积分", "格林公式", "高斯公式", "斯托克斯公式")),
        ("无穷级数", ("级数", "幂级数", "傅里叶级数", "收敛域", "收敛半径", "敛散性", "审敛法", "绝对收敛", "条件收敛")),
        ("微分方程", ("微分方程", "通解", "特解", "齐次方程", "伯努利方程", "一阶线性", "二阶常系数", "特征方程")),
        ("空间解析几何", ("向量积", "数量积", "空间直线", "平面方程", "曲面方程", "旋转曲面")),
    )},
    {"subject": "线性代数", "names": ("线性代数", "线代"), "sections": {}, "chapters": (
        ("行列式", ("行列式", "余子式", "代数余子式", "克拉默法则", "范德蒙")),
        ("矩阵", ("矩阵", "逆矩阵", "伴随矩阵", "初等变换", "初等矩阵", "矩阵的秩", "可逆矩阵", "分块矩阵", "转置")),
        ("向量组", ("向量组", "线性相关", "线性无关", "极大无关组", "极大线性无关组", "线性表示", "向量空间")),
        ("线性方程组", ("线性方程组", "齐次线性方程组", "基础解系", "非齐次", "增广矩阵", "解的结构", "通解")),
        ("特征值与特征向量", ("特征值", "特征向量", "相似对角化", "相似矩阵", "对角化", "特征多项式")),
        ("二次型", ("二次型", "正定", "标准形", "规范形", "合同", "正交变换", "惯性指数")),
    )},
    {"subject": "概率论", "names": ("概率论", "概率论与数理统计", "概率统计"), "sections": {}, "chapters": (
        ("随机事件与概率", ("随机事件", "概率", "条件概率", "全概率公式", "贝叶斯", "古典概型", "几何概型", "互斥", "独立性")),
        ("随机变量及其分布", ("随机变量", "分布函数", "概率密度", "分布律", "泊松分布", "二项分布", "正态分布", "指数分布", "均匀分布")),
        ("多维随机变量", ("二维随机变量", "联合分布", "边缘分布", "边缘密度", "条件分布", "联合密度")),
        ("数字特征", ("数学期望", "期望", "方差", "协方差", "相关系数")),
        ("大数定律与中心极限定理", ("大数定律", "中心极限定理", "切比雪夫")),
        ("数理统计", ("数理统计", "样本均值", "参数估计", "矩估计", "最大似然", "极大似然", "置信区间", "假设检验", "卡方分布", "无偏估计", "t分布")),
    )},
    {"subject": "大学物理", "names": ("大学物理", "大物", "普通物理"), "sections": {}, "chapters": (
        ("质点运动学", ("质点", "运动学", "位移", "加速度", "抛体", "圆周运动", "切向加速度", "法向加速度", "运动方程")),
        ("牛顿运动定律", ("牛顿定律", "牛顿第二定律", "摩擦力", "受力分析", "牛顿运动定律")),
        ("动量与角动量", ("动量", "冲量", "动量守恒", "角动量", "角动量守恒", "碰撞")),
        ("功和能", ("动能定理", "势能", "机械能守恒", "保守力", "做功")),
        ("刚体定轴转动", ("刚体", "转动惯量", "力矩", "角加速度", "定轴转动")),
        ("振动", ("简谐振动", "振动", "振幅", "初相位", "弹簧振子", "单摆", "旋转矢量")),
        ("波动", ("机械波", "波动方程", "波动", "波长", "波速", "驻波", "多普勒", "平面简谐波")),
        ("静电场", ("静电场", "电场强度", "电场", "库仑定律", "点电荷", "高斯定理", "电通量")),
        ("电势", ("电势", "电势能", "电势差", "等势面")),
        ("导体与电介质", ("电容", "电容器", "电介质", "静电平衡", "导体")),
        ("稳恒磁场", ("磁场", "磁感应强度", "毕奥-萨伐尔", "毕奥萨伐尔", "安培环路", "安培力", "洛伦兹力", "载流导线", "稳恒磁场")),
        ("电磁感应", ("电磁感应", "磁通量", "感应电动势", "法拉第", "楞次定律", "自感", "互感", "动生电动势", "感生电动势")),
        ("热力学", ("热力学", "理想气体", "卡诺", "熵", "内能", "等温", "绝热", "热机效率", "气体动理论")),
        ("光学", ("光学", "衍射", "光栅", "偏振", "双缝", "薄膜干涉", "干涉")),
    )},
    {"subject": "政治", "names": ("政治", "考研政治", "思想政治"), "sections": {
        "马原": ("马原", "马克思主义基本原理"),
        "毛中特": ("毛中特", "毛概", "毛泽东思想和中国特色社会主义理论体系概论"),
        "史纲": ("史纲", "中国近现代史纲要", "近现代史"),
        "思修": ("思修", "思想道德与法治", "思想道德修养"),
    }, "chapters": (
        ("马原·唯物论", ("物质", "意识", "物质统一性", "唯物主义", "运动和静止")),
        ("马原·唯物辩证法", ("唯物辩证法", "矛盾", "对立统一", "质量互变", "否定之否定", "普遍联系", "主要矛盾", "量变", "质变", "内因", "外因")),
        ("马原·认识论", ("认识论", "实践", "认识", "真理", "感性认识", "理性认识", "检验真理")),
        ("马原·唯物史观", ("唯物史观", "社会存在", "社会意识", "生产力", "生产关系", "经济基础", "上层建筑", "人民群众")),
        ("马原·政治经济学", ("剩余价值", "商品", "价值规律", "资本", "货币", "劳动二重性", "垄断")),
        ("毛中特·毛泽东思想", ("毛泽东思想", "新民主主义", "农村包围城市", "实事求是", "群众路线", "社会主义改造")),
        ("毛中特·中国特色社会主义", ("邓小平理论", "三个代表", "科学发展观", "新时代中国特色社会主义", "中国特色社会主义", "新发展理念", "全面深化改革", "五位一体", "四个全面")),
        ("史纲·近代中国", ("鸦片战争", "太平天国", "洋务运动", "戊戌变法", "辛亥革命", "五四运动")),
        ("史纲·新民主主义革命", ("中国共产党成立", "国共合作", "抗日战争", "解放战争", "遵义会议", "土地革命")),
        ("史纲·社会主义建设与改革", ("改革开放", "社会主义建设", "十一届三中全会")),
        ("思修·道德与法治", ("理想信念", "中国精神", "社会主义核心价值观", "道德", "法治", "宪法")),
    )},
    {"subject": "英语", "names": ("英语", "英语一", "英语二", "考研英语", "大学英语", "四级", "六级"), "sections": {}, "chapters": (
        ("阅读", ("阅读理解", "阅读", "reading comprehension", "text 1", "text 2", "text 3", "text 4", "主旨题", "推理题")),
        ("完形", ("完形填空", "完形", "use of english", "cloze")),
        ("翻译", ("翻译", "translation", "translate")),
        ("作文", ("作文", "写作", "writing", "书信", "图画作文", "小作文", "大作文")),
        ("长难句", ("长难句", "定语从句", "状语从句", "名词性从句", "非谓语", "虚拟语气", "倒装", "主谓一致")),
        ("词汇", ("单词", "词汇", "vocabulary", "词组", "近义词")),
    )},
    {"subject": "408", "names": ("408", "计算机学科专业基础", "计算机专业基础"), "sections": {
        "数据结构": ("数据结构",),
        "计组": ("计算机组成原理", "计组", "组成原理"),
        "操作系统": ("操作系统",),
        "计网": ("计算机网络", "计网"),
    }, "chapters": (
        ("数据结构·线性表", ("线性表", "顺序表", "单链表", "双链表", "循环链表", "链表")),
        ("数据结构·栈和队列", ("栈", "队列", "循环队列", "出栈", "入栈", "后缀表达式")),
        ("数据结构·树与二叉树", ("二叉树", "先序遍历", "中序遍历", "后序遍历", "层次遍历", "线索二叉树", "哈夫曼", "平衡二叉树", "二叉排序树", "avl", "红黑树", "b树", "b+树")),
        ("数据结构·图", ("邻接矩阵", "邻接表", "深度优先", "广度优先", "最小生成树", "prim", "kruskal", "dijkstra", "拓扑排序", "关键路径", "最短路径")),
        ("数据结构·查找", ("折半查找", "二分查找", "散列表", "哈希表", "装填因子", "查找长度", "asl")),
        ("数据结构·排序", ("快速排序", "堆排序", "归并排序", "希尔排序", "插入排序", "冒泡排序", "基数排序", "排序算法")),
        ("计组·数据的表示和运算", ("补码", "原码", "反码", "移码", "浮点数", "ieee 754", "ieee754", "溢出")),
        ("计组·存储系统", ("cache", "主存", "命中率", "虚拟存储器", "tlb", "直接映射", "组相联", "全相联")),
        ("计组·指令系统", ("指令系统", "寻址方式", "指令格式", "操作码", "risc", "cisc")),
        ("计组·中央处理器", ("数据通路", "指令流水线", "流水线", "微程序", "指令周期", "cpi")),
        ("计组·总线与输入输出", ("总线", "dma", "i/o", "中断向量")),
        ("操作系统·进程管理", ("进程", "线程", "pv操作", "信号量", "死锁", "银行家算法", "调度算法", "临界区", "进程同步")),
        ("操作系统·内存管理", ("分页", "分段", "页表", "页面置换", "lru", "fifo", "缺页", "快表")),
        ("操作系统·文件管理", ("文件系统", "索引节点", "inode", "目录结构", "磁盘调度", "fcb")),
        ("计网·体系结构", ("osi", "tcp/ip", "协议栈", "网络体系结构")),
        ("计网·物理层与数据链路层", ("数据链路层", "物理层", "csma/cd", "csma", "滑动窗口", "以太网", "crc", "奈奎斯特", "香农")),
        ("计网·网络层", ("网络层", "ip地址", "子网掩码", "子网划分", "路由", "icmp", "arp", "cidr")),
        ("计网·传输层", ("传输层", "tcp", "udp", "三次握手", "四次挥手", "拥塞控制", "慢开始")),
        ("计网·应用层", ("应用层", "dns", "http", "ftp", "smtp", "dhcp")),
    )},
    {"subject": "C语言", "names": ("c语言", "c程序设计", "c语言程序设计"), "sections": {}, "chapters": (
        ("基本语法与数据类型", ("数据类型", "运算符", "printf", "scanf", "#include", "int main", "sizeof", "转义字符")),
        ("控制结构", ("for循环", "while循环", "do-while", "switch", "break", "continue", "if语句")),
        ("数组与字符串", ("数组", "二维数组", "字符数组", "字符串", "strlen", "strcpy", "strcmp")),
        ("函数", ("函数调用", "形参", "实参", "返回值", "递归函数", "局部变量", "全局变量")),
        ("指针", ("指针", "指针变量", "野指针", "malloc", "指针数组", "数组指针")),
        ("结构体与文件", ("结构体", "struct", "typedef", "共用体", "fopen", "文件指针")),
    )},
)
SUBJECT_NAMES = tuple(entry["subject"] for entry in SUBJECTS)
CHAPTERS = {entry["subject"]: tuple(name for name, _ in entry["chapters"]) for entry in SUBJECTS}

# What people type for a subject, beyond the names above: (subject, chapter prefix)
EXTRA_ALIASES = {
    "数学": ("高等数学", ""), "高数上": ("高等数学", ""), "高数下": ("高等数学", ""),
    "概率": ("概率论", ""), "概率论与数理统计": ("概率论", ""), "概统": ("概率论", ""),
    "物理": ("大学物理", ""), "马克思": ("政治", "马原"), "思政": ("政治", ""), "思想道德": ("政治", "思修"),
    "英一": ("英语", ""), "英二": ("英语", ""), "cet": ("英语", ""), "cet4": ("英语", ""), "cet6": ("英语", ""),
    "计算机": ("408", ""), "os": ("408", "操作系统"), "c": ("C语言", ""), "c语言": ("C语言", ""),
    "advanced math": ("高等数学", ""), "calculus": ("高等数学", ""), "linear algebra": ("线性代数", ""),
    "probability": ("概率论", ""), "physics": ("大学物理", ""), "politics": ("政治", ""), "english": ("英语", ""),
    "data structures": ("408", "数据结构"), "operating systems": ("408", "操作系统"), "computer networks": ("408", "计网"),
    "unsorted": (UNSORTED, ""), UNSORTED: (UNSORTED, ""),
}

QUESTION_NUMBER = re.compile(
    r"(?m)^\s*(?:[(（]?\d{1,3}[)）]?\s*[.．、:：)）]|例\s*\d+|例题|【例|第\s*[\d一二三四五六七八九十]+\s*题|[一二三四五六七八九十]{1,3}\s*[、．.])"
    r"|第\s*[\d一二三四五六七八九十]+\s*题"
    # OCR often returns a photo as one line: "大学物理 第6章 7．真空中…". A number with a full-width point or 、 after a space counts.
    r"|(?<=\s)\d{1,3}\s*[．、]\s*(?=\S)")
QUESTION_WORDS = ("解：", "解:", "计算", "证明", "求证", "求解", "选择题", "填空题", "解答题", "判断题", "简答题", "已知", "下列", "正确的是",
                  "错误的是", "试求", "试证", "如图", "求出", "简述", "分析题", "论述")
QUESTION_CHARS = ("求", "设", "则", "若", "试")
MISTAKE_WORDS = ("错题", "订正", "正确答案", "错因", "易错", "错解", "改错", "答案", "解析", "做错")
DOC_WORDS = ("错题", "易错", "订正")
FORMULA = re.compile(r"[=＝∫∑√→≤≥≠∞π²³λαβθ]|\blim\b|\bsin\b|\bcos\b|\btan\b|\bln\b|\blog\b|\bd[xyt]\b|\^|f\s*\(\s*x\s*\)|x\s*[+\-*/]\s*\d")
HEADING = re.compile(r"第\s*[\d一二三四五六七八九十]+\s*[章节讲]|习题|练习|错题|试卷|期末|真题|作业|测验")
PLACES = (
    ("Pictures", {"pictures", "图片", "photos", "照片", "相册", "camera", "camera roll", "dcim", "screenshots", "截图", "屏幕截图"}),
    ("Downloads", {"downloads", "下载"}),
    ("Desktop", {"desktop", "桌面"}),
    ("Documents", {"documents", "文档", "my documents"}),
)


def _build_matcher():
    """{keyword: [(subject, chapter, what)]}, keywords longest first. what is 'name', 'section' or 'word'."""
    targets = defaultdict(list)
    for entry in SUBJECTS:
        subject = entry["subject"]
        for name in entry["names"]:
            targets[_normal(name)].append((subject, "", "name"))
        for section, names in entry["sections"].items():
            for name in names:
                targets[_normal(name)].append((subject, section, "section"))
        for chapter, words in entry["chapters"]:
            for word in words:
                targets[_normal(word)].append((subject, chapter, "word"))
    ordered = []
    for keyword in sorted(targets, key=lambda word: (-len(word), word)):
        if re.fullmatch(r"[\x00-\x7f]+", keyword):
            # Latin keywords match whole words only: tcp is not inside "tcpdump", os is not inside "cos".
            pattern = re.compile(r"(?<![a-z0-9])" + re.escape(keyword) + r"(?![a-z0-9])")
        else:
            pattern = None
        ordered.append((keyword, pattern, tuple(dict.fromkeys(targets[keyword]))))
    return ordered


MATCHER = _build_matcher()


def _aliases():
    found = {}
    for entry in SUBJECTS:
        found[_normal(entry["subject"])] = (entry["subject"], "")
        for name in entry["names"]:
            found.setdefault(_normal(name), (entry["subject"], ""))
        for section, names in entry["sections"].items():
            found[_normal(section)] = (entry["subject"], section)
            for name in names:
                found[_normal(name)] = (entry["subject"], section)
    for alias, target in EXTRA_ALIASES.items():
        found[_normal(alias)] = target
    return found


ALIASES = _aliases()


def resolve_subject(text):
    """What a person typed for a subject (高数, 大物, 马原, 计组…) → (subject, chapter prefix), or None."""
    key = _normal(re.sub(r"\s+", " ", str(text or "")).strip())
    if not key:
        return None
    if key in ALIASES:
        return ALIASES[key]
    for suffix in ("错题", "错题本", "部分"):
        if key.endswith(suffix) and key[:-len(suffix)] in ALIASES:
            return ALIASES[key[:-len(suffix)]]
    return None


# ---------------------------------------------------------------- reading one text

def _hits(text):
    """{keyword: count}, longest keyword first; a matched stretch is masked so shorter keywords inside it don't count."""
    found = {}
    for keyword, pattern, _ in MATCHER:
        if pattern is None:
            if keyword not in text:
                continue
            count = text.count(keyword)
            text = text.replace(keyword, "\x00")
        else:
            text, count = pattern.subn("\x00", text)
        if count:
            found[keyword] = count
    return found


def _headings(name, text):
    """The file name, the first line and heading-like lines (第8章, 习题, 期末…): words there weigh more."""
    stem = os.path.splitext(str(name or ""))[0]
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    picked = [stem] + lines[:1] + [line for line in lines[1:200] if len(line) <= 60 and HEADING.search(line)][:10]
    return "\n".join(picked)


def classify(name, text):
    """(subject, chapter, confidence 0–1) from a file's name and text. Low confidence gives 未分科."""
    body = _normal(str(text or "")[:CLASSIFY_LIMIT])
    in_body = _hits(body)
    in_head = _hits(_normal(_headings(name, text)))
    total, explicit, chapters, sections = Counter(), Counter(), Counter(), Counter()
    for keyword, _, targets in MATCHER:
        count, head = in_body.get(keyword, 0), in_head.get(keyword, 0)
        if not count and not head:
            continue
        for subject, chapter, what in targets:
            if what == "word":
                # Longer keywords are more telling: 中心极限定理 says more than 概率.
                points = 1.5 + 0.25 * min(len(keyword), 6) + 0.5 * min(max(count - 1, 0), 2) + (2 if head else 0)
                total[subject] += points
                chapters[(subject, chapter)] += points
            else:
                points = 8 if head else 3
                explicit[subject] += points
                if what == "section":
                    sections[(subject, chapter)] += points
    for key, value in explicit.items():
        total[key] += value
    if not total:
        return UNSORTED, "", 0.0
    ranked = total.most_common()
    if explicit:
        # An explicit subject name wins over keywords from another subject.
        best = max(explicit, key=lambda subject: (explicit[subject] + total[subject], -SUBJECT_NAMES.index(subject)))
    else:
        best = ranked[0][0]
    first = total[best]
    second = max([value for subject, value in ranked if subject != best] or [0])
    margin = max(0.0, (first - second) / first)
    confidence = min(1.0, first / 4) * (0.4 + 0.6 * margin)
    if explicit.get(best):
        confidence = max(confidence, 0.9 if explicit[best] >= 8 else 0.6)
    confidence = round(min(confidence, 1.0), 2)
    if confidence < MIN_CONFIDENCE:
        return UNSORTED, "", confidence
    section = max((key for key in sections if key[0] == best), key=lambda key: sections[key], default=None)
    options = [(value + (3 if section and chapter.startswith(section[1] + "·") else 0), -CHAPTERS[best].index(chapter), chapter)
               for (subject, chapter), value in chapters.items() if subject == best]
    if section:
        options = [option for option in options if option[2].startswith(section[1] + "·")] or []
    if options:
        return best, max(options)[2], confidence
    return best, section[1] if section else "", confidence


def exercise_score(name, relative_path, text):
    """How much a photo's words look like an exercise: numbering, 求/证明/选择, formulas, 错因/订正."""
    raw = str(text or "")
    score = 0
    if QUESTION_NUMBER.search(raw):
        score += 1
    words = sum(1 for word in QUESTION_WORDS if word in raw)
    chars = sum(1 for char in QUESTION_CHARS if char in raw)
    score += min(3, words + (1 if chars else 0))
    if len(set(match.group(0) for match in FORMULA.finditer(raw))) >= 2:
        score += 1
    if any(word in raw for word in MISTAKE_WORDS):
        score += 2
    if any(word in _normal(f"{relative_path} {name}") for word in DOC_WORDS):
        score += 2
    if HEADING.search(raw[:200]):
        score += 1  # 「大学物理 第6章」「习题」 at the top of the page: a textbook or exercise sheet.
    return score


def is_mistake_doc(name, text):
    """A 错题本: the name says so, or the opening does, or it keeps coming back to it."""
    if any(word in str(name or "") for word in DOC_WORDS):
        return True
    raw = str(text or "")
    return any(word in raw[:400] for word in DOC_WORDS) or sum(raw.count(word) for word in DOC_WORDS) >= 3


def excerpt(text):
    """The question's words, from its number on, at most 160 characters."""
    raw = str(text or "")
    found = QUESTION_NUMBER.search(raw)
    start = found.start() if found and found.start() < len(raw) - 20 else 0
    return re.sub(r"\s+", " ", raw[start:]).strip()[:EXCERPT]


def normalised(text):
    """For comparing two photos of one question: no case, spaces or punctuation."""
    return re.sub(r"[\W_]+", "", _normal(str(text or "")))[:NORM_LIMIT]


def shingles(norm):
    return {norm[index:index + SHINGLE] for index in range(max(0, len(norm) - SHINGLE + 1))}


def jaccard(one, other):
    if not one or not other:
        return 0.0
    return len(one & other) / len(one | other)


def repeat_groups(items):
    """[(id, norm)] → {id: group id (the smallest id in its group)} for Jaccard ≥ SIMILAR. Prefix filtering keeps it near linear."""
    sets = {item_id: shingles(norm) for item_id, norm in items if len(norm) >= 8}
    frequency = Counter(token for tokens in sets.values() for token in tokens)
    index = defaultdict(list)
    parent = {item_id: item_id for item_id, _ in items}

    def root(item_id):
        while parent[item_id] != item_id:
            parent[item_id] = parent[parent[item_id]]
            item_id = parent[item_id]
        return item_id

    for item_id, tokens in sorted(sets.items(), key=lambda pair: len(pair[1])):
        ordered = sorted(tokens, key=lambda token: (frequency[token], token))
        prefix = ordered[:len(ordered) - math.ceil(SIMILAR * len(ordered)) + 1]
        candidates = {other for token in prefix for other in index[token]}
        for other in candidates:
            if len(sets[other]) >= SIMILAR * len(tokens) and jaccard(tokens, sets[other]) >= SIMILAR:
                low, high = sorted((root(item_id), root(other)))
                parent[high] = low
        for token in prefix:
            index[token].append(item_id)
    return {item_id: root(item_id) for item_id in parent}


# ---------------------------------------------------------------- red pen marks

def red_share(path):
    """The share of strongly red pixels in a small copy of the image, or None if it cannot be read."""
    try:
        if os.path.getsize(path) > RED_MAX_BYTES:
            return None
        from PIL import Image, ImageChops
        with Image.open(path) as image:
            image.draft("RGB", (RED_SIDE * 2, RED_SIDE * 2))  # JPEGs decode straight at a smaller size
            picture = image.convert("RGB")
        width, height = picture.size
        scale = RED_SIDE / max(width, height)
        if scale < 1:
            # Nearest keeps a thin pen stroke's colour; averaging would wash it out to pink.
            picture = picture.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.Resampling.NEAREST)
        red, green, blue = picture.split()
        lead = ImageChops.subtract(red, ImageChops.lighter(green, blue))
        strong = ImageChops.multiply(lead.point(lambda value: 255 if value >= 70 else 0),
                                     red.point(lambda value: 255 if value >= 130 else 0))
        pixels = picture.size[0] * picture.size[1]
        return strong.histogram()[255] / pixels if pixels else None
    except Exception:  # A broken, huge or unsupported image only means no answer.
        return None


def has_red_marks(share):
    return share is not None and RED_MIN <= share <= RED_MAX


# ---------------------------------------------------------------- the tables

_SCHEMA = """
    CREATE TABLE IF NOT EXISTS mistake_items (
        file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
        sig TEXT NOT NULL,
        mark_key TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL DEFAULT '',
        base INTEGER NOT NULL DEFAULT 0,
        red INTEGER,
        is_mistake INTEGER NOT NULL DEFAULT 0,
        subject TEXT NOT NULL DEFAULT '',
        chapter TEXT NOT NULL DEFAULT '',
        confidence REAL NOT NULL DEFAULT 0,
        excerpt TEXT NOT NULL DEFAULT '',
        norm TEXT NOT NULL DEFAULT '',
        questions INTEGER NOT NULL DEFAULT 0,
        group_id INTEGER NOT NULL DEFAULT 0,
        first_seen REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS mistake_items_found ON mistake_items(is_mistake) WHERE is_mistake=1;
    CREATE TABLE IF NOT EXISTS mistake_marks (
        mark_key TEXT PRIMARY KEY,
        red_share REAL,
        checked_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS mistake_announced (
        mark_key TEXT PRIMARY KEY,
        announced_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS mistake_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
"""
_READY = set()


def ensure_schema(core):
    if str(core.db_path) in _READY:
        return
    with core._write_lock, core._connect() as db:
        db.executescript(_SCHEMA)
    _READY.add(str(core.db_path))


def _sig(row):
    return f"{row['content_hash']}|{row['size']}|{row['mtime_ns']}|{row['extraction_status']}|{row['ocr']}"


def _mark_key(row):
    """Same picture, same key: by content hash when the scan filled one, otherwise by path, size and time.

    Two files without a hash never share a key."""
    if row["content_hash"]:
        return "h:" + row["content_hash"]
    return f"p:{_normal(row['path'])}:{row['size']}:{row['mtime_ns']}"


def _kind(row):
    ext = str(row["ext"] or "").lower()
    if ext in PHOTO_EXTS:
        return "photo"
    if row["extraction_status"] == "ocr":
        return "scan"
    if ext in DOCUMENT_EXTS:
        return "document"
    return ""


def _decide(kind, base, red, doc, text_length):
    if kind == "photo":
        return base >= 3 or (base >= 2 and red == 1)
    if kind == "scan":
        return doc or (base >= 3 and text_length <= SCAN_TEXT_LIMIT)
    if kind == "document":
        return doc
    return False


def _doc_candidates(core, rows):
    """Documents whose name or text mentions 错题/易错/订正. SQLite looks through the text, so bodies are only fetched for these."""
    named = {row["id"] for row in rows if any(word in str(row["name"]) for word in DOC_WORDS)}
    others = [row["id"] for row in rows if row["id"] not in named]
    found = set(named)
    condition = " OR ".join("instr(text,?)>0" for _ in DOC_WORDS)
    with core._connect() as db:
        for start in range(0, len(others), 400):
            chunk = others[start:start + 400]
            found.update(row[0] for row in db.execute(
                f"SELECT file_id FROM file_bodies WHERE file_id IN ({','.join('?' * len(chunk))}) AND ({condition})",
                (*chunk, *DOC_WORDS)))
    return found


def _classify_rows(core, rows, marks):
    kinds = {row["id"]: _kind(row) for row in rows}
    wanted = {row["id"] for row in rows if kinds[row["id"]] in ("photo", "scan")}
    documents = [row for row in rows if kinds[row["id"]] == "document"]
    wanted |= _doc_candidates(core, documents) if documents else set()
    texts = core.bodies(sorted(wanted)) if wanted else {}
    records = []
    for row in rows:
        kind, text = kinds[row["id"]], texts.get(row["id"], "")
        record = {"file_id": row["id"], "sig": _sig(row), "mark_key": _mark_key(row), "kind": kind, "base": 0, "red": None,
                  "is_mistake": 0, "subject": "", "chapter": "", "confidence": 0.0, "excerpt": "", "norm": "", "questions": 0}
        if kind and (text or kind == "photo"):
            doc = is_mistake_doc(row["name"], text) if kind != "photo" else False
            base = exercise_score(row["name"], row["relative_path"], text)
            red = None
            if kind == "photo":
                share = marks.get(record["mark_key"], "unknown")
                red = None if share == "unknown" else int(has_red_marks(share))
            mistake = _decide(kind, base, red, doc, len(text))
            record.update(base=base, red=red, is_mistake=int(mistake))
            if mistake or (kind == "photo" and base >= 2):
                subject, chapter, confidence = classify(row["name"], text)
                record.update(subject=subject, chapter=chapter, confidence=confidence, excerpt=excerpt(text),
                              norm=normalised(text) if kind != "document" else "",
                              questions=len(QUESTION_NUMBER.findall(text)) if kind == "document" else 0)
        records.append(record)
    return records


_UPSERT = """
    INSERT INTO mistake_items(file_id,sig,mark_key,kind,base,red,is_mistake,subject,chapter,confidence,excerpt,norm,questions,first_seen)
    VALUES(:file_id,:sig,:mark_key,:kind,:base,:red,:is_mistake,:subject,:chapter,:confidence,:excerpt,:norm,:questions,:now)
    ON CONFLICT(file_id) DO UPDATE SET sig=excluded.sig,mark_key=excluded.mark_key,kind=excluded.kind,base=excluded.base,
        red=excluded.red,is_mistake=excluded.is_mistake,subject=excluded.subject,chapter=excluded.chapter,
        confidence=excluded.confidence,excerpt=excluded.excerpt,norm=excluded.norm,questions=excluded.questions,
        first_seen=CASE WHEN mistake_items.is_mistake=0 AND excluded.is_mistake=1 THEN excluded.first_seen ELSE mistake_items.first_seen END
"""


def _check_red(core, deadline):
    """Looks at photos that may be mistakes and have not been looked at, until the time is up. Each picture once."""
    with core._connect() as db:
        waiting = [dict(row) for row in db.execute(
            "SELECT m.file_id,m.mark_key,m.base,f.path,f.archive_path FROM mistake_items m JOIN files f ON f.id=m.file_id"
            " WHERE m.kind='photo' AND m.base>=2 AND m.red IS NULL AND f.missing=0 ORDER BY f.mtime DESC")]
        known = {row["mark_key"]: row["red_share"] for row in db.execute("SELECT mark_key,red_share FROM mistake_marks")} if waiting else {}
    updates, looked = [], []
    for item in waiting:
        if item["mark_key"] in known:
            share = known[item["mark_key"]]
        elif time.monotonic() < deadline:
            path = item["archive_path"] if item["archive_path"] and os.path.exists(item["archive_path"]) else item["path"]
            share = red_share(path)
            known[item["mark_key"]] = share
            looked.append((item["mark_key"], share, time.time()))
        else:
            continue
        red = int(has_red_marks(share))
        updates.append((red, int(_decide("photo", item["base"], red, False, 0)), item["file_id"]))
    if updates or looked:
        with core._write_lock, core._connect() as db:
            db.executemany("INSERT OR REPLACE INTO mistake_marks(mark_key,red_share,checked_at) VALUES(?,?,?)", looked)
            db.executemany("UPDATE mistake_items SET red=?,is_mistake=? WHERE file_id=?", updates)
    return bool(updates)


def _regroup(core):
    with core._connect() as db:
        items = [(row["file_id"], row["norm"], row["group_id"]) for row in db.execute(
            "SELECT m.file_id,m.norm,m.group_id FROM mistake_items m JOIN files f ON f.id=m.file_id WHERE m.is_mistake=1 AND f.missing=0")]
    groups = repeat_groups([(item_id, norm) for item_id, norm, _ in items])
    changes = [(groups[item_id], item_id) for item_id, _, group in items if groups[item_id] != group]
    if changes:
        with core._write_lock, core._connect() as db:
            db.executemany("UPDATE mistake_items SET group_id=? WHERE file_id=?", changes)


def pending_red_checks(core):
    ensure_schema(core)
    with core._connect() as db:
        return db.execute("SELECT COUNT(*) FROM mistake_items m JOIN files f ON f.id=m.file_id"
                          " WHERE m.kind='photo' AND m.base>=2 AND m.red IS NULL AND f.missing=0").fetchone()[0]


def refresh(core, budget=BOOK_BUDGET):
    """Brings the mistake book up to date: only new or changed files are read, and images are opened until budget seconds pass."""
    ensure_schema(core)
    deadline = time.monotonic() + max(0.0, float(budget))
    with core._connect() as db:
        rows = [dict(row) for row in db.execute(
            "SELECT id,name,path,relative_path,ext,size,mtime_ns,content_hash,extraction_status,ocr FROM files WHERE missing=0")]
        known = {row["file_id"]: (row["sig"], row["is_mistake"]) for row in db.execute("SELECT file_id,sig,is_mistake FROM mistake_items")}
        marks = {row["mark_key"]: row["red_share"] for row in db.execute("SELECT mark_key,red_share FROM mistake_marks")}
    changed = [row for row in rows if known.get(row["id"], ("",))[0] != _sig(row)]
    regroup = False
    for start in range(0, len(changed), 300):
        records = _classify_rows(core, changed[start:start + 300], marks)
        now = time.time()
        with core._write_lock, core._connect() as db:
            db.executemany(_UPSERT, [{**record, "now": now} for record in records])
        regroup = regroup or any(record["is_mistake"] or known.get(record["file_id"], ("", 0))[1] for record in records)
    regroup = _check_red(core, deadline) or regroup
    if regroup:
        _regroup(core)
    return {"changed": len(changed)}


# ---------------------------------------------------------------- reading the book

def _rows(core):
    """Every mistake item whose file is still there, with its file's details."""
    with core._connect() as db:
        rows = [dict(row) for row in db.execute(
            "SELECT f.id,f.source_id,f.path,f.relative_path,f.name,f.kind AS type_kind,f.ext,f.tags,f.mtime,f.missing,"
            " s.path AS source_path, m.kind,m.red,m.subject,m.chapter,m.confidence,m.excerpt,m.questions,m.group_id,"
            " m.mark_key,m.first_seen FROM mistake_items m JOIN files f ON f.id=m.file_id LEFT JOIN sources s ON s.id=f.source_id"
            " WHERE m.is_mistake=1 AND f.missing=0")]
    for row in rows:
        try:
            row["tags"] = json.loads(row["tags"] or "[]")
        except (TypeError, ValueError):
            row["tags"] = []
        row["group_id"] = row["group_id"] or row["id"]
        row["subject"] = row["subject"] or UNSORTED
    return rows


def _chapter_times(rows):
    """{id: how many different questions of this chapter, this one included, up to it}. Repeats of one question count once."""
    seen, times = defaultdict(set), {}
    for row in sorted(rows, key=lambda row: (row["mtime"], row["id"])):
        if row["chapter"] and row["subject"] != UNSORTED:
            key = (row["subject"], row["chapter"])
            seen[key].add(row["group_id"])
            times[row["id"]] = len(seen[key])
    return times


def came_from(row):
    """WeChat, QQ, Pictures, Downloads… or the top folder the file sits in."""
    app = chat_app_of(row.get("path") or "") or chat_app_of(f"{row.get('source_path') or ''}/x")
    if app:
        return app
    text = f"{row.get('source_path') or ''}/{row.get('relative_path') or ''}".replace("\\", "/")
    if "/wxwork files/" in text.lower():
        return "WeCom"
    parts = [_normal(part) for part in text.split("/") if part]
    for label, names in PLACES:
        if any(part in names for part in parts[:-1]):
            return label
    relative = [part for part in str(row.get("relative_path") or "").replace("\\", "/").split("/") if part]
    if len(relative) > 1:
        return relative[0]
    return os.path.basename(str(row.get("source_path") or "").rstrip("\\/")) or ""


def _month(moment):
    try:
        return dt.date.fromtimestamp(moment).strftime("%Y-%m")
    except (OSError, OverflowError, ValueError):
        return ""


def _last_months(today=None, count=MONTHS):
    today = today or dt.date.today()
    year, month = today.year, today.month
    found = []
    for _ in range(count):
        found.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return found[::-1]


def _number(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None


def _summary(server, row):
    file_row = {"id": row["id"], "name": row["name"], "path": row["path"], "kind": row["type_kind"], "tags": row["tags"],
                "mtime": row["mtime"], "missing": row["missing"]}
    return server.summary(file_row)


def mistake_book(server, subject="", chapter="", days=0, limit=50):
    core = server.archive()
    days = max(0, min(_number(days, "days"), 3660))
    limit = max(1, min(_number(limit, "limit"), 200))
    subject, chapter = str(subject or "").strip(), str(chapter or "").strip()
    refresh(core, budget=BOOK_BUDGET)
    rows = server.visible(core, _rows(core))
    times = _chapter_times(rows)
    members = defaultdict(list)
    for row in rows:
        members[row["group_id"]].append(row["id"])

    wanted_subject, prefix, loose = "", "", ""
    if subject:
        resolved = resolve_subject(subject)
        if resolved:
            wanted_subject, prefix = resolved
        else:
            loose = _normal(subject)  # Not a subject we know: match it against subjects and chapters, such as 电磁感应.
    chapter_key = _normal(chapter)

    def matches(row):
        if wanted_subject and row["subject"] != wanted_subject:
            return False
        if prefix and not (row["chapter"] == prefix or row["chapter"].startswith(prefix + "·")):
            return False
        if loose and loose not in _normal(row["subject"]) and loose not in _normal(row["chapter"]):
            return False
        return not chapter_key or chapter_key in _normal(row["chapter"] or NO_CHAPTER)

    since = time.time() - days * 86400 if days else None
    recent = [row for row in rows if since is None or row["mtime"] >= since]
    overview = defaultdict(Counter)
    for row in recent:
        overview[row["subject"]][row["chapter"] or NO_CHAPTER] += 1
    subjects = [{"subject": name, "count": sum(counter.values()),
                 "chapters": [{"chapter": key, "count": value} for key, value in counter.most_common()]}
                for name, counter in sorted(overview.items(), key=lambda pair: (pair[0] == UNSORTED, -sum(pair[1].values()), pair[0]))]

    chosen = sorted((row for row in recent if matches(row)), key=lambda row: (-row["mtime"], -row["id"]))
    items = []
    for row in chosen[:limit]:
        entry = {**_summary(server, row), "subject": row["subject"], "chapter": row["chapter"], "confidence": row["confidence"],
                 "excerpt": row["excerpt"], "from": came_from(row), "repeats": sorted(other for other in members[row["group_id"]] if other != row["id"]),
                 "red_marks": bool(row["red"]), "source_type": row["kind"]}
        if row["id"] in times:
            entry["times_in_chapter"] = times[row["id"]]
        if row["kind"] == "document":
            entry["questions"] = row["questions"]
        items.append(entry)

    months = _last_months()
    per_month = {month: set() for month in months}
    for row in rows:
        month = _month(row["mtime"])
        if month in per_month and matches(row):
            per_month[month].add(row["group_id"])
    reply = {"total": len(chosen), "questions": len({row["group_id"] for row in chosen}), "subjects": subjects, "items": items,
             "by_month": [{"month": month, "count": len(per_month[month])} for month in months]}
    if subject and not wanted_subject and not loose:
        reply["subject"] = subject
    if wanted_subject:
        reply["subject"] = wanted_subject + (f"·{prefix}" if prefix else "")
    if len(chosen) > limit:
        reply["more"] = len(chosen) - limit
    waiting = pending_red_checks(core)
    if waiting:
        reply["still_checking"] = waiting
        reply["note"] = f"{waiting} photos are still being looked at for red pen marks; ask again in a moment for a complete book."
    elif not chosen:
        reply["note"] = ("No mistakes found for this. Photos count once their words have been read on this computer "
                         "(Settings → read text in photos); search_files with words from the question may still find them.")
    return reply


# ---------------------------------------------------------------- 小栖

def _say(lang, text, **values):
    wording = i18n.ZH.get(text, text) if lang == "zh" else text
    return wording.format(**values) if values else wording


def _where(row):
    if row["subject"] == UNSORTED:
        return UNSORTED
    return f"{row['subject']}·{row['chapter']}" if row["chapter"] else row["subject"]


def _quick_sig(core):
    with core._connect() as db:
        row = db.execute("SELECT COUNT(*),COALESCE(MAX(indexed_at),0),COALESCE(SUM(ocr),0),COALESCE(SUM(missing),0),"
                         "COALESCE(MAX(mtime_ns),0) FROM files").fetchone()
    return tuple(row)


def new_mistake_lines(core, data_dir=None, lang="zh", seen_state=None):
    """At most two short lines for 小栖 about mistakes first found since the last call; each is said once.

    Call after every scan (and after photos' words are read). The first call ever only takes note of what is
    already there. Photos older than a week whose words were read only now are filed without a word.
    seen_state, if a dict, keeps a quick fingerprint of the archive so a call with nothing new returns at once.
    data_dir is not needed: what was said is kept in the archive's own database.
    """
    try:
        return _new_lines(core, lang, seen_state)
    except Exception:  # Never in the way of a scan.
        return []


def _new_lines(core, lang, seen_state):
    ensure_schema(core)
    quick = _quick_sig(core)
    if isinstance(seen_state, dict) and seen_state.get("mistakes") == quick:
        return []
    refresh(core, budget=GUI_BUDGET)
    rows = _rows(core)
    now = time.time()
    with core._connect() as db:
        said = {row[0] for row in db.execute("SELECT mark_key FROM mistake_announced")}
        started = db.execute("SELECT value FROM mistake_meta WHERE key='announcing'").fetchone()
    fresh = [row for row in rows if (row["mark_key"] or f"id:{row['id']}") not in said]
    if fresh or not started:
        with core._write_lock, core._connect() as db:
            db.executemany("INSERT OR IGNORE INTO mistake_announced(mark_key,announced_at) VALUES(?,?)",
                           [(row["mark_key"] or f"id:{row['id']}", now) for row in fresh])
            db.execute("INSERT OR IGNORE INTO mistake_meta(key,value) VALUES('announcing',?)", (str(now),))
    if isinstance(seen_state, dict) and not pending_red_checks(core):
        seen_state["mistakes"] = quick
    if not started:
        return []
    fresh_ids = {row["id"] for row in fresh}
    groups = defaultdict(list)
    for row in rows:
        groups[row["group_id"]].append(row)
    times = _chapter_times(rows)
    news, reported = [], set()
    for row in sorted(fresh, key=lambda row: (row["mtime"], row["id"])):
        if row["mtime"] < now - FRESH_DAYS * 86400 or row["group_id"] in reported:
            continue
        reported.add(row["group_id"])
        before = any(other["id"] not in fresh_ids for other in groups[row["group_id"]])
        news.append((row, times.get(row["id"], 0), before))
    if not news:
        return []
    news.sort(key=lambda entry: (entry[1] < 2 and not entry[2], -entry[0]["mtime"]))

    def line(entry):
        row, count, before = entry
        if row["kind"] == "document":
            return _say(lang, "New mistake notes: {name}, filed under {where}", name=row["name"], where=_where(row))
        if before:
            return _say(lang, "New mistake: {where} (you photographed this question before)", where=_where(row))
        if count >= 2:
            return _say(lang, "New mistake: {where} (mistake {count} in this chapter)", where=_where(row), count=count)
        return _say(lang, "New mistake: {where}", where=_where(row))

    lines = [line(news[0])]
    if len(news) == 2:
        lines.append(line(news[1]))
    elif len(news) > 2:
        rest = list(dict.fromkeys(entry[0]["subject"] for entry in news[1:] if entry[0]["subject"] != UNSORTED))[:3]
        if rest:
            lines.append(_say(lang, "{count} more new mistakes, filed under {subjects}.", count=len(news) - 1,
                              subjects=_say(lang, " / ").join(rest)))
        else:
            lines.append(_say(lang, "{count} more new mistakes.", count=len(news) - 1))
    return lines


# ---------------------------------------------------------------- the tool

TOOLS = (
    {"name": "mistake_book", "annotations": {"readOnlyHint": True},
     "description": (
         "The student's mistake book (错题本), built by Roostfile from their own files: photos and scans of exercises they "
         "got wrong (the words in each photo were read on this computer, and red pen marks are detected) and 错题本 "
         "documents, each filed under a subject and chapter (高等数学, 线性代数, 概率论, 大学物理, 政治 with 马原/毛中特/"
         "史纲/思修, 英语, 408, C语言). Use this instead of opening photos one by one whenever asked to 汇总我的错题, "
         "按错题出题, 错题复习 or what they keep getting wrong: each item has the question's words as excerpt, where it "
         "came from (WeChat, QQ, Pictures, Downloads…), repeats (ids of other photos of the same question) and "
         "times_in_chapter. subjects gives counts per subject and chapter; by_month gives counts per month for the last "
         "six months, for saying how mistakes went down. Open a file only when the excerpt is not enough."),
     "inputSchema": {"type": "object", "properties": {
         "subject": {"type": "string", "description": "A subject or its short name, such as 高数, 线代, 概率论, 大物, 马原, 英语, 计组 or 408. Empty for all.", "default": ""},
         "chapter": {"type": "string", "description": "Words of a chapter name, such as 电磁感应 or 二重积分. Empty for all.", "default": ""},
         "days": {"type": "integer", "description": "Only mistakes saved in the last this many days; 0 for all", "default": 0},
         "limit": {"type": "integer", "description": "Most items to return, up to 200", "default": 50}}}},
)
NAMES = tuple(tool["name"] for tool in TOOLS)
HANDLERS = {"mistake_book": mistake_book}


def call(server, name, arguments):
    """Runs one tool. The replies are English keys plus the person's own data, so the language does not matter."""
    if not isinstance(arguments, dict):
        raise ValueError("arguments must be an object")
    if name not in HANDLERS:
        raise LookupError(f"There is no tool called {name}.")
    return HANDLERS[name](server, **arguments)
