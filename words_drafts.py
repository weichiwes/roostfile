"""Chinese wording for advisor rounds and writing snapshots (drafts.py)."""

WORDS = {
    # 小栖's line when an advisor's revision arrives
    "{author} sent back edits": "{author}发回改稿",
    "Your advisor sent back edits": "导师发回改稿",
    "based on your newest version": "基于你的最新版",
    "based on your {date} version": "基于 {date}版",
    "{count} comments": "{count} 条批注",
    "{count} tracked changes": "{count} 处修订",
    "{count} you have already changed": "{count} 条你已经改过",
    # The writing timeline export
    "Writing timeline: {title}": "写作过程记录：{title}",
    "Recorded by Roostfile on this computer from file save times and dated copies. Generated {date}.":
        "由栖档在本机根据文件保存时间和带时间的副本记录，生成于 {date}。",
    "{chars} characters": "{chars} 字",
    "(received in a chat app)": "（从聊天软件收到）",
    "{count} saved states from {first} to {last}; characters went from {start} to {end}.":
        "从 {first} 到 {last} 共 {count} 个保存状态，字数从 {start} 变为 {end}。",
    # A restored snapshot's file name
    "{stem} (snapshot {time}){ext}": "{stem}（快照 {time}）{ext}",
    "{stem} (snapshot {time}) ({number}){ext}": "{stem}（快照 {time}）({number}){ext}",
}
