"""Chinese wording for the Connected apps page (page_connect.py) and its app names (study_connect.py)."""
WORDS = {
    # AI agents in China
    "Easiest: send it the AI-SETUP.md link and it connects itself. Or Connectors > Custom connector: line 1 is the command, line 2 the arguments.":
        "最省事：把 AI-SETUP.md 的链接发给它，它会自己接好。也可以在「连接器」里点「自定义连接器」：第一行填运行命令，第二行填参数。",
    "In the desktop app's work mode. Easiest: send it the AI-SETUP.md link. Or Plugins > Add > Custom connector, STDIO: line 1 is the command, line 2 the arguments.":
        "用电脑版的豆包工作。最省事：把 AI-SETUP.md 的链接发给它。也可以在「插件」里点「+ 添加」，新建自定义连接器，选 STDIO：第一行填运行命令，第二行填参数。",
    "As far as we know, these chat apps cannot start a program on this computer. WorkBuddy and Doubao's desktop app can use the same models, and connect {name}.":
        "据我们所知，这几个聊天 App 不能启动你电脑上的程序。WorkBuddy 和电脑版豆包可以用同样的模型，并且能接入{name}。",
    "Show WorkBuddy": "看 WorkBuddy",
    # Apps
    "Baidu Netdisk": "百度网盘",
    "Quark Drive": "夸克网盘",
    "Aliyun Drive": "阿里云盘",
    "123 Cloud Drive": "123 云盘",
    "OneDrive": "OneDrive",
    "iCloud Drive": "iCloud 云盘",
    "Dropbox": "Dropbox",
    "Nutstore": "坚果云",
    "Zotero": "Zotero",
    "Obsidian": "Obsidian",
    "Calendars": "日历",
    "Note apps": "笔记软件",
    "DeepSeek, Kimi, Yuanbao apps": "DeepSeek、Kimi、元宝 App",
    # Sections
    "Chat apps": "聊天",
    "Calendars and notes": "日历与笔记",
    "Connect an AI assistant": "连接 AI 助手",
    # Header
    "Only reads the folders you add, and never changes other apps' data.": "只读取你接入的文件夹，不会改动其他软件的数据。",
    "Look again": "重新查找",
    "Looked again": "找完了",
    "Found": "找到了",
    "Nothing found on this computer": "这台电脑上没找到",
    "Not found: {count}": "没找到的 {count} 个",
    "Unfold": "展开",
    "Fold up": "收起",
    "Installed somewhere else? Choose its folder by hand.": "装在别的位置？可以手动选择它的文件夹。",
    "{found} folders found, about {count} files": "找到 {found} 个文件夹，约 {count} 份文件",
    "{found} folders found": "找到 {found} 个文件夹",
    "{found} folders found, {count} files": "找到 {found} 个文件夹，{count} 份文件",
    "Not added yet": "还没接入",
    "Added to the archive": "已接入",
    "{added} added": "已接入 {added} 个",
    "{found} found · {added} added": "找到 {found} 个 · 已接入 {added}",
    # Folder cards
    "Looking for it...": "正在查找……",
    "Not installed, or not found": "未安装或没找到",
    "Choose folder": "手动选择",
    "Choose the folder {app} uses": "选择「{app}」使用的文件夹",
    "View": "查看",
    "Add all": "全部接入",
    "In the archive": "已接入",
    "{app} added. Its files are being read now.": "已接入「{app}」，正在读取里面的文件。",
    "{app} is in. I'll read it in the background.": "「{app}」接好啦，我在后台慢慢读。",
    "Zotero library: {count} items, storage folder added. Assistants can tell which paper a PDF is.":
        "Zotero 文库：{count} 篇，已接入 storage 文件夹。AI 助手能认出每个 PDF 是哪篇文献。",
    "Zotero library: {count} items, storage folder not added yet. Once it is, assistants can tell which paper a PDF is.":
        "Zotero 文库：{count} 篇，storage 文件夹还没接入。接入后，AI 助手能认出每个 PDF 是哪篇文献。",
    "Zotero folder found. Its library could not be read, but the PDFs can still be added.": "找到了 Zotero 文件夹，但读不出文库信息；PDF 仍然可以接入。",
    # Calendars and notes
    "Save a route as an .ics file from the routes page's Export menu. Outlook, Google, Apple, Feishu and DingTalk calendars can import it.":
        "在上岸线路图的「导出」菜单里存成 .ics 文件，Outlook、Google、Apple、飞书和钉钉日历都能导入。",
    "Open routes": "去线路图",
    "Checklists and routes export as Markdown. Notion, Obsidian, Feishu Docs and Yuque can paste or import it.":
        "材料清单和线路图都能导出 Markdown，Notion、Obsidian、飞书文档和语雀可以直接粘贴或导入。",
    "Open checklists": "去材料清单",
    # AI assistants
    "An assistant that supports local MCP can search your archive, see upcoming deadlines and checklists, "
    "find the newest draft and name Zotero PDFs. Changing anything needs the second switch.":
        "支持本地 MCP 的 AI 助手可以搜索你的资料库，查看临近的截止日期和材料清单，找出最新的一版草稿，认出 Zotero 里的 PDF。要改动任何内容，还需要打开第二个开关。",
    "Reading: on": "读取：已开启",
    "Reading: off": "读取：未开启",
    "Changes: on": "修改：已开启",
    "Changes: off": "修改：未开启",
    "Turn on reading in Settings first, or assistants get only a refusal.": "先在设置里打开读取，否则 AI 助手只会收到拒绝。",
    "Open settings": "打开设置",
    "Copy setup": "复制配置",
    "Copy command": "复制命令",
    "Copies the setup for {app}.": "复制「{app}」的接入配置。",
    "Setup for {app} copied. Paste it where the card says.": "已复制「{app}」的配置，按卡片上写的位置粘贴即可。",
    "Copied. Remember to turn on reading in Settings.": "复制好了。别忘了在设置里打开读取。",
    "Supports local MCP. Settings > Developer > Edit Config, paste, then restart Claude.": "支持本地 MCP。设置 → 开发者 → 编辑配置，粘贴后重启 Claude。",
    "Supports local MCP. Settings > MCP servers > Add > Import from JSON.": "支持本地 MCP。设置 → MCP 服务器 → 添加 → 从 JSON 导入。",
    "Supports local MCP in the desktop app. Fill in its MCP settings page with this command.": "桌面版支持本地 MCP。按它的 MCP 设置页填写，命令用这一条。",
    "Supports local MCP. Settings > MCP > Add, or paste into mcp.json.": "支持本地 MCP。设置 → MCP → 添加，或粘贴到 mcp.json。",
    "Supports local MCP. In its MCP settings, add a server manually and paste.": "支持本地 MCP。在 MCP 设置里选手动添加，再粘贴。",
    "Supports local MCP. MCP Servers > Configure, then paste into the file.": "支持本地 MCP。MCP Servers → Configure，粘贴进打开的文件。",
    "Supports local MCP in agent mode. Paste into .vscode/mcp.json.": "智能体模式支持本地 MCP。粘贴到 .vscode/mcp.json。",
    "Supports local MCP from version 0.3.17. Program > Install > Edit mcp.json.": "0.3.17 版起支持本地 MCP。Program → Install → Edit mcp.json。",
    "Supports local MCP. Add these lines to config.toml.": "支持本地 MCP。把这几行加到 config.toml。",
    "As far as we know, these apps cannot start a local MCP server. Use their models in Cherry Studio or Chatbox instead, and connect {name} there.":
        "据我们所知，这几个 App 还连不上本地 MCP。可以在 Cherry Studio 或 Chatbox 里填它们的模型 API，再在那里接入{name}。",
    "Show Cherry Studio": "看 Cherry Studio",
}
