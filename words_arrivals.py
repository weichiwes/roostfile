"""Chinese wording for what 小栖 says about new arrivals (arrivals.py)."""

WORDS = {
    # Where a file came from
    "WeChat": "微信",
    "QQ": "QQ",
    "Downloads": "下载",
    "Desktop": "桌面",
    # Lines for 小栖
    'New version of "{name}" from {source}: {summary}': "{source}收到《{name}》新版：{summary}",
    'New version of "{name}": {summary}': "《{name}》有新版：{summary}",
    '"{name}" has a date: {when}': "《{name}》里有日期：{when}",
    '"{name}" arrived again ({count} copies now), identical to one you already have':
        "《{name}》第 {count} 次收到，和你已有的一模一样",
    '"{name}" came in through {source} again ({count} copies now), identical to one you already have':
        "《{name}》第 {count} 次{source}转来，和你已有的一模一样",
    # Dates
    "{month}/{day}": "{month} 月 {day} 日",
    "{date}: {what}": "{date}：{what}",
    "by {date}: {what}": "{date}前：{what}",
    # What changed between two versions
    "removed {what}": "{what}删了",
    "adds {what}": "多了{what}",
    'adds "{what}"': "多了一段“{what}”",
    "adds {count} paragraphs": "多了 {count} 段",
    'removes "{what}"': "删了一段“{what}”",
    "removes {count} paragraphs": "删了 {count} 段",
    'changed "{what}"': "改了“{what}”",
    "{chars} characters changed in {count} paragraphs": "{count} 段里改了 {chars} 个字",
    "the text is the same": "正文没变",
    "no readable text to compare": "没有可比较的正文",
}
