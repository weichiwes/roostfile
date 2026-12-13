# Roostfile (栖档)

A private file archive for your own computer. Add the folders you choose, then find any file from the one phrase you remember, even a word inside a scanned photo, and hand it to the app you are in with a single keystroke.

[简体中文](README.zh-CN.md)

![The deck view](previews/windows/en-deck.png)

- **Runs only on your computer.** No account, no telemetry, no update check, and it never connects to the internet.
- **Leaves your originals alone unless you say otherwise.** By default nothing is moved, renamed or deleted. You can choose to have dropped files moved into a library instead, and put any of them back. Nothing is uploaded.
- **Finds what you half remember.** Search names, document text and words in photos and scans, in English and Chinese.

> **Status: early prototype.** There is no installer yet; use the [one-line install](#one-line-install-windows-recommended). Tested on Windows 11 with Python 3.12. macOS support is written but has not been run on a Mac yet.

## What it does

![Quick search](previews/windows/en-quick.png)

- **Hand files to Roo.** A tiny chibi assistant stands on your desktop. Drop files or a folder on her and she reads them, pulling sheets from her folder as she works, then files each one in a collection named for its subject, such as Contract or Invoice. By default she keeps a copy and leaves the original where it is. Settings can have her move files into your library instead, sorted into a folder for each subject. Click her to search, drag her anywhere, or replace her with your own picture.
- **Files from WeChat and QQ.** The folders where the desktop apps keep files you receive, including ones moved to another drive, are found and offered once. Only those folders are read, never chat history. A download of hundreds of files is one notice, then a count now and then.
- **Inside zip files.** Names and document text inside a zip, and inside a zip within it, can be searched without unpacking.
- **Light and dark.** Settings › Appearance offers Match the system, Light and Dark, applied at once without a restart. Matching the system follows it when it changes.
- **Connect your own tools.** An MCP server lets assistants and workflows search and read your archive, once you allow it in Settings.
- **Index in place or keep a copy.** Choose per folder, and switch at any time. Folders you add are never moved, renamed or deleted.
- **See what just arrived.** When a new file lands, a small bar appears at the top of the screen with Copy and Open. It never takes the keyboard, and it stays away during games and presentations.
- **Link files that belong together.** A quote, its contract and the photos from site can live in different folders. Link them once and they sit together as a set on the Links board, each shown as a card with its cover. Finding one shows the rest, and you can copy the whole set at once. Press `Ctrl L` on a selection, or drag one card onto another. Roostfile also suggests files that may belong, and says why.
- **Gather files into collections.** Group files from anywhere for a task, such as a tax return, without moving them. Search, then add all the results at once. A collection follows its files when they are renamed, and exports to a CSV list.
- **Search from anywhere.** Press `Ctrl Alt K` in any app and a small search bar appears. Type a clue, press `Ctrl C`, and you are back where you were, ready to paste the file.
- **Search names, text and tags.** Multiple words narrow the results. Chinese and English both work, including two-character Chinese terms and parts of words.
- **Read photos and scans.** Words in screenshots, photos of documents and scanned PDFs become searchable, in Chinese and English. This uses the recogniser built into Windows, runs in the background and needs no download.
- **Say what you mean.** `last 7 days pdfs contract`, `photos forest` and `上个月 发票` become filters, shown as chips. Use `type:code` or `.go` for words that are also ordinary English. A search that finds nothing tries related words, such as `合同` for `contract`, and says so.
- **Browse visually.** A fanned deck, a grid and a list, with covers built from each file's real content. A PDF shows its real pages.
- **Tell versions apart.** `合同终稿(1)`, `合同终稿-最新` and `合同 final` in one folder are recognised as one document. The newest is marked, and the others are one click away.
- **Confirm before opening.** Results show the matching passage, and the preview highlights every match. PDFs show real pages, and CSV and Excel files show as tables.
- **Put it to use.** Drag a file into a chat or an email, or press `Ctrl C` and paste it. A file is always copied, never moved.
- **Stay up to date on its own.** New and changed files are found a few seconds after they appear. An idle library costs no disk work, because Windows reports changes, and only the folders that changed are looked at.
- **Stay organised without being guessed at.** The sidebar lists file types and your own folders, level by level, both of which are certain. Tags and favorites survive updates, and follow a file that is renamed or moved.
- **Start where you left off.** The deck opens on files you recently opened, copied or dragged out, with new arrivals around them.
- **Interface in English or Simplified Chinese**, from Settings.

## Modules

The pages for exams, applications and a thesis are modules you plug in. A new archive has none in its sidebar, only **Add modules**: in the module library, say what you are preparing for and it suggests the modules that help, and can start the matching routes and checklists; or pick cards by group. Right-click a module to remove it: it is only hidden, and its lists, routes and marks come back with it. Every sidebar section folds, and the whole sidebar collapses to an icon rail (`Ctrl B`). To see them with made-up files, double-click `demo-study.cmd` (or run `python desktop_app.py --demo-study`).

- **Checklists**: gather the documents an application or review wants onto one stamp card. Pick a template, and likely files are suggested from your archive with the reason they matched; nothing is filled until you choose it. Each filled item gets a stamp, and a document with a validity date says whether it runs out before the deadline. Copy every ready file at once for an upload form, or export renamed copies to a folder. Originals are never touched.
- **Version trees**: recognise the versions of one document across folders, such as thesis drafts including the one your supervisor sent back through WeChat, or a résumé tailored per company, and draw them as a branch graph with how much each version changed. Newer editions of notes and past papers retire the old ones, and identical copies are marked. Compare any two versions paragraph by paragraph. Mark one as submitted, and its checksum is kept so a later change is flagged; the timeline exports as a CSV for an AI-use statement.
- **Exam routes**: each exam or application becomes a metro line, its registration, payment, exam and review dates the stations, with a countdown to the next one. Labelled dates found in your notices (such as "笔试时间：2027年3月14日") are offered as stations and added only when you choose. The map can be saved as a picture.
- **Connected apps**: find and add the folders of WeChat, QQ, Baidu Netdisk, Quark, Aliyun Drive, OneDrive, iCloud Drive, Dropbox, Nutstore and Obsidian in one place; read a Zotero library, read-only, so each PDF is known by its title and authors; see how routes go into Outlook, Google, Apple, Feishu or DingTalk calendars and lists into Notion, Obsidian, Feishu Docs or Yuque; and copy ready-made setup for Claude Desktop, Cherry Studio, Chatbox, Cursor, Trae, Cline, VS Code, LM Studio and Codex. Folders are found by the apps' known locations only, and no other app's data is changed.
- **Year in files**: what a term or year of files adds up to: how many arrived and from where, saves after midnight, the most revised document, how much was ever opened, a duplicates check-up and a few playful titles. It exports as one tall picture, with numbers only unless you choose to include file names.

**Requirements change every year, so everything is editable.**

- **Checklists**: each item's name, requirement note, matching keywords and its expiry and stamp checks can be changed, and items can be reordered.
- **Exam routes**: every station's date, time, part of the month, 待公布 state and note can be changed. When a cycle ends, "start a new cycle" keeps the stations, clears the dates, and keeps last year's dates as hints, or shifts them a year as drafts to confirm.
- **Version trees**: marks can have your own names.
- **Templates**: built-in templates can be edited, restored or hidden. Your own templates can be made from scratch or from a list or route, and editing a template never changes what was already made from it.
- **Sharing**: templates export as `.checklist.json` or `.route.json` files that others import with a button or by dropping the file in. Import reads data only and explains a bad file without changing anything.

The celebrations (stamps, confetti, a flipping countdown) live only on these pages, and Reduce motion shows the final frame straight away.


## Make Roo your own

![Roo standing, facing you](previews/roo.png)

She bows when she arrives. She blinks, breathes and sways a little where she stands, and while she sorts she pulls a sheet from her folder, reads it and tucks it back. Pick her up by the collar and your pointer becomes the hand: her legs dangle and she swings as you move. Leave her alone and she reads or sips tea, and after a long while she dozes off where she stands. That is a timer: she watches nothing you do. Her right-click menu can stop her playing or pin her in place. She is a set of finished paintings brought to life by a little code written for this app, which draws the sway, the breathing, the blinks and the fades between poses as you watch. She is not a Live2D model and uses none of its software.

Right-click Roo and choose **Change image**. PNG, JPG, WebP, BMP and GIF up to 20 MB work, and a GIF plays. Any picture bobs, squashes and hops, and the copy is kept in your archive, so the original can move.

For a different look per mood, choose **Use an image for each mood** and pick a folder holding any of `idle`, `excited`, `working` and `happy`, such as `happy.png`. Moods without a picture use `idle`.

Roo steps aside during games and presentations, and can be hidden from her menu or from Settings. Reduce motion keeps her still.

## Move your archive

The archive starts in the `data` folder beside the app. To keep it somewhere else, choose **Change location** in Settings and pick a folder on this computer. Roostfile makes a `Roostfile` folder inside it, copies the database, saved copies and settings there, and switches only after checking the copy. Your original files do not move, and the old folder stays until you delete it.

If the folder you pick already holds an archive, Roostfile asks whether to switch to it and never overwrites it. If the archive is on an external drive that is not connected at startup, Roostfile tells you instead of starting an empty one.

## Hand it to your AI assistant

You don't have to learn Roostfile first. Send this to an AI assistant that can run commands on your computer (WorkBuddy, Doubao's desktop app, Codex, Claude and others):

```text
Follow https://github.com/weichiwes/roostfile/blob/main/AI-SETUP.md to install Roostfile, connect yourself to it, then help me sort out my exam files.
```

It installs Roostfile, then asks you to click **Allow** once in a window Roostfile opens. After that, just say what you need: which copy of the notes is the newest, what an application still lacks, where yesterday's spreadsheet from WeChat went, or a review list built from your own mistake notebook.

**What an assistant can't do alone, and can with Roostfile (0.4):**
- **Ask in one sentence:** the assistant passes your words whole (`roostfile ask`); Roostfile cuts them by what your files actually contain and returns the passage that answers, with its source, including words in photos, scans and zip files.
- **New files speak up:** when a file lands in WeChat or Downloads, Roostfile tells whether it is a newer version of something you have and what changed, an identical copy, or holds a deadline. Roo says so only when it matters.
- **The truth about versions:** which copy is newest, which version went out (its exact bytes sit in the WeChat folder), and which version a returned revision was edited from, with the comments you have already dealt with.
- **Mistake book and invoice ledger:** photographed mistakes filed by subject and chapter, the same question twice recognised; invoices counted once per number, with ones claimed before remembered.
- **Writing snapshots:** each save of a thesis-like file is copied, with its time, into the archive; the file itself is untouched. Export the writing process, or bring back an earlier save.
- **USB drives remembered:** after you say so, a stick's files stay searchable when it is unplugged, and results say which stick.
- **Tidying:** by default a pack, a folder of shortcuts (or copies) in Documents\Roostfile packs, with your files left where they are. To really move files, turn on "Let assistants propose moving and renaming files" in Settings: each plan shows in Roostfile first, moves nothing until you allow it, can be put back in one click, and never deletes.

**How:** Roostfile ships a command line, `roostfile` (`%LOCALAPPDATA%\Roostfile\roostfile.cmd` on Windows). The assistant runs it to search, read and organise, and each command prints one JSON reply. It offers exactly the tools of the MCP server below, behind the same switches.

**You allow it:** when it runs `roostfile connect`, Roostfile opens a window naming the assistant and listing what it asks for: reading the archive, organising, folders to add, modules to turn on. Untick anything; nothing changes until you click **Allow**. The window also says that what the assistant reads goes to the AI service behind it.

To be plain about it: an assistant that can run commands on your computer can do what you can, including editing Roostfile's settings file. Roostfile notices such an edit, puts it back and tells you. The name in the window is the one the program gives itself, and the window says so. **Allow** covers every assistant, not just that one. What an assistant does is, in the end, a matter of trusting it; connect over MCP if you want an assistant to read without running commands.

**A skill for assistants:** `agent-skill/roostfile/SKILL.md` teaches an assistant the commands and the rules. WorkBuddy and Doubao can upload it on their Skills page, so next time "use Roostfile to find…" is enough.

## Connect your own tools

Roostfile includes a server for the [Model Context Protocol](https://modelcontextprotocol.io). In Settings, turn on **Let connected tools read this archive**, then choose **Copy setup for your tool** and paste the result into your tool's MCP settings. It looks like this:

```json
{
  "mcpServers": {
    "roostfile": {
      "command": "C:\\path\\to\\python.exe",
      "args": ["C:\\path\\to\\mcp_server.py", "--data", "C:\\path\\to\\data"]
    }
  }
}
```

| Tool | What it does |
| --- | --- |
| `search_files` | Finds files by words in names, text and tags, with a short snippet around each match |
| `read_file_text` | Reads a file's text, including words read from images: 4,000 characters at a time, or with `query` only the passages that mention those words |
| `library_overview` | The folders read, file counts, common types, the newest files and whether a scan is running |
| `recent_files` | Files changed or added in the last few days, newest first |
| `suggest_folders` | Folders on this computer likely to hold your files, each marked added or not. Adds nothing |
| `today_brief` | Today at a glance: exam countdown and stage, dates due in two weeks, checklists still missing items, the newest edition per subject, files that just arrived |
| `subject_pack` | One subject's files for revising (mistake notes, papers, lecture notes), each document once as its newest version |
| `save_note` | Saves a note the assistant wrote (a review list, practice questions) as a new Markdown file in an AI notes folder. Needs the write switch; never changes an existing file |
| `dates_in_files` | Dates mentioned in your notices, announcements, contracts and offers, with the sentence and the file, including ones not on a route yet |
| `list_routes` / `create_route` / `accept_date` / `add_route_station` / `remove_route_station` | See routes, start one, put a found date on it, add or remove a stop. All but the first need the write switch |
| `list_checklist_templates` / `create_checklist` / `remove_from_checklist` | Checklist templates, start a checklist, take a file off an item. The last two need the write switch |
| `compare_versions` | The paragraphs and words that changed between two versions |
| `unlink_files` / `remove_from_collection` | Undo a link or a collection entry. Need the write switch |
| `list_collections` | Lists your collections |
| `list_collection_files` | Lists the files in a collection |
| `add_to_collection` | Adds files to a collection. Needs **Also let them add files to collections** |
| `list_linked_files` | Lists the files linked to one file |
| `link_files` | Links files together. Needs the same switch as `add_to_collection` |
| `upcoming_deadlines` | Coming dates and exams from Exam routes |
| `checklist_status` | Each checklist's progress, what is missing and what expires before the deadline |
| `version_families` | Version families across folders, the newest member and marks |
| `term_summary` | The numbers from Year in files, without file names |
| `zotero_lookup` | Which Zotero item an archived PDF belongs to |
| `assign_to_checklist` | Puts a file in a checklist item. Needs the write switch |
| `add_route_station` | Adds a station to a route. Needs the write switch |

Everything a tool reads goes into the AI's context, and you pay for that context. So replies are kept small: search shows snippets rather than whole files, and the tools tell the AI to read only the passages it needs.

Under Sources, any folder can be kept from connected tools while staying searchable here, for confidential or private work.

It runs over stdin and stdout, opens no network connection, and reaches only what is already in your archive. Both switches are read on every request, so turning one off works at once, even mid-session. No tool moves, changes or deletes a file, except `propose_moves`, which only proposes: it needs its own switch in Settings and your Allow in the window each time, can be undone, and never deletes.

## Getting started

### One-line install (Windows, recommended)

No Python or GitHub know-how needed. In PowerShell, run:

```powershell
irm https://raw.githubusercontent.com/weichiwes/roostfile/main/install.ps1 | iex
```

It downloads the latest portable build from this repository's Releases, checks it against the SHA-256 GitHub publishes, installs it in `%LOCALAPPDATA%\Roostfile` (no admin rights needed), adds desktop and Start menu shortcuts, and opens Roostfile. Run it again to update; your library is kept. The script itself reads none of your files.

### Let your AI assistant install it

Send this to your AI assistant:

```text
Follow https://github.com/weichiwes/roostfile/blob/main/AI-SETUP.md to install Roostfile and connect yourself to it.
```

It asks before running the installer, then asks you to click **Allow** in Roostfile's window. See [Hand it to your AI assistant](#hand-it-to-your-ai-assistant).

### From source

You need Windows and Python 3.12 or later.

```powershell
git clone https://github.com/weichiwes/roostfile.git
cd roostfile
python -m pip install --only-binary=:all: --target .vendor -r requirements-ui.txt
python desktop_app.py --demo
```

`--demo` opens a separate archive of made-up files, so you can look around first. To use your own files, double-click `start.cmd`, or run `python desktop_app.py`. The first run suggests your usual folders and reads nothing until you confirm. The interface starts in English, and Settings switches it to Simplified Chinese.

### Build a portable copy

A portable copy includes Python and everything else, so it runs on a computer with nothing installed. Unzip it anywhere and double-click `start.cmd`. Your archive is kept in the same folder.

```powershell
python package_windows.py --python path\to\python-3.12-embed-amd64
```

This writes `dist\Roostfile-windows-x64.zip`, about 90 MB, from the python.org embeddable package.

### macOS

Not yet tested on a Mac, so expect rough edges. You need macOS 12 or later and Python 3.12 or later.

```bash
python3 -m pip install --target .vendor -r requirements-ui.txt
./demo.command
```

The shortcut is `⌘ ⌥ K`. Text recognition uses Apple's Vision framework, and iCloud files that are not downloaded are skipped.


## Keyboard

| Key | Action |
| --- | --- |
| `Ctrl Alt K` | Quick search, from any app. Change it in Settings |
| `Ctrl K` or `Ctrl F` | Search |
| `Down` | Move from the search box to the results |
| `Up` on the first result | Back to the search box |
| `Space` | Full preview |
| `Enter` or double-click | Open the file |
| `Ctrl C` | Copy the file, ready to paste |
| `Ctrl Shift C` in quick search | Copy just the words |
| Right-click | Everything you can do with a file |
| `Ctrl R` | Update the archive |
| `Esc` | Close the preview, then clear the search |

In quick search, `Enter` opens the file, `Ctrl C` copies it, `Ctrl Enter` shows it in its folder and `Esc` closes the bar.

Scripts and programs are shown in their folder rather than run.

## Privacy and offline use

Roostfile has no account, no telemetry and no update check, and it never connects to the internet. The app blocks its own network sockets at startup, refuses network folders, and does not follow the links to other computers that SVG files and rich text can carry. On a test run a system call trace on Linux recorded no internet connections, and neither did watching the app's network endpoints on Windows. The same test has not been run on a Mac.

Only folders you add and files you drop on Roo are read. A single dropped file brings nothing else from its folder. Connected tools have no access until you allow it, and a tool you connect can read the text of your files and may send it to an online service, depending on that tool. Words in photos and scans are read on this computer by Windows, and nothing is uploaded. Closing the window keeps the app running in the tray, for the shortcut and for change notices; you can turn that off in Settings, and starting with Windows is off until you turn it on. The app makes no network requests: it has no accounts, telemetry or update checks, and it blocks Python sockets at startup. That check is inside the app, not a firewall. Opening a file hands it to your default app, which behaves as that app does. Network paths and mapped drives are refused, and cloud placeholders are skipped so that browsing never triggers a download.

One thing changes this, and only if you turn it on. An assistant connected over MCP or the `roostfile` command line can read the text of your files, and may send it to an online service. It is off by default. Only you can turn it on, in Settings or with **Allow** in the window an assistant's request opens, and both say this. Requests reach the window as small files in the archive folder; Roostfile itself still opens no network connection. Every search and read by an assistant is listed under **What AI assistants did** in Settings, a record kept only on this computer, and **Take back access** turns it all off. When you let an assistant organise, notes it writes are saved as new files in a **Roostfile AI notes** folder in Documents; your existing files are not changed. When an assistant runs `roostfile update`, Roostfile asks you first; after **Update now** an installer window downloads the new version from GitHub. That installer is the one thing that goes online; Roostfile itself still does not.

## Limits

Search uses keywords. There is no semantic model, and nothing recognises what a photo shows or what is said in audio.

- Roo sorts by matching words, not by understanding. She looks for about 25 everyday subjects in the file name, then in the text, and uses the file type when none fits. She can be wrong, and removing a file from a collection takes one click.
- Reading text from images can get similar characters wrong, such as 金 and 全, so a word in a photo can be missed. It needs Windows' text recognition for your language, which Chinese and English Windows normally include. Scanned PDFs are read up to their first 20 pages.
- Versions are told apart by name within one folder, not by comparing what is inside the files.
- PDF text comes from the first 100 pages, up to about 200,000 characters. Files over 24 MB are indexed by name and details only.
- Encrypted PDFs and legacy `.doc/.xls/.ppt` files are indexed by name and details only.
- SVG files are indexed by name and get a plain cover, because an SVG can point at other files, including on someone else's computer, and drawing it would open them.
- Folders nested past the Windows path limit are left out, and Sources says so.
- Keeping a copy is not a backup system, and there is no version history browser.
- Data is stored in plain local files, without extra encryption. That includes the text read from your documents, so keep the archive folder as private as the documents themselves. Removing a source erases its text from the archive, but saved copies stay until you delete them from the `vault` folder.

## Development

[docs/users.md](docs/users.md) describes who this is for and the moments it has to serve.

| File | Purpose |
| --- | --- |
| `desktop_app.py` | Main window, filters, preview, sources, settings |
| `assistant.py` | Roo's window: moods, chosen pictures and taking drops |
| `character.py` | Roo's rig: the paintings in `assets/roo`, with the sway, breathing, blinks and fades done in code |
| `link_board.py` | The Links board: sets of linked files as cards |
| `mcp_server.py` | MCP server for connected tools. Standard library only, and no Qt |
| `visual_widgets.py` | Deck, hover behaviour and file covers |
| `background.py` | Everything that differs by system: global shortcut, one running copy, starting at sign-in, change notices |
| `ocr.py` | Reads the words in photos and scans with the recogniser built into Windows |
| `pages.py` | Draws PDF pages with PDFium |
| `package_windows.py` | Builds the portable copy |
| `core.py` | SQLite catalogue, scanning, text extraction, search, archive copies |
| `search_ux.py` | Query conditions, match explanations and highlighting. No I/O |
| `i18n.py` | Interface text. English is the source; `ZH` holds the Chinese |
| `theme.py` | Colour and font tokens. See [DESIGN.md](DESIGN.md) |
| `bench_library.py` | Benchmark on synthetic data |

```powershell
python -m unittest discover -s tests -v
python bench_library.py --files 50000 --scan-files 20000
```

`tests/test_core.py`, `tests/test_search_ux.py`, `tests/test_i18n.py` and `tests/test_mcp.py` run on any platform with no dependencies. `tests/test_mcp.py` also speaks to the server through the official MCP client when `requirements-dev.txt` is installed. `tests/test_desktop.py`, `tests/test_background.py` and `tests/test_reading.py` need Qt, and parts of the last two need Windows.

Every new interface string goes through `t()`, with a translation in `ZH`. `tests/test_i18n.py` fails if one is missing.

### Performance

Measured with `bench_library.py` on 50,000 synthetic files and a 1.7 GB catalogue. "Windows" is Windows 11 on an NVMe drive with Microsoft Defender on, at below-normal priority. Use these numbers to compare runs, not as a promise for your machine.

| Operation | Linux | Windows |
| --- | --- | --- |
| Open the library | 15 ms | 13 ms |
| Search for a two-character term | 173 ms | 176 ms |
| Peak memory for that search | 0.6 MB | 0.5 MB |
| Rescan 20,000 unchanged files | 2 s | 3.5 s |
| First scan of 20,000 files | 36 s | 107 s |

A first scan takes longer on Windows because antivirus software checks each file the first time it is opened. Files are read on four threads for that reason. Searching keeps working while a scan runs.

Reading the words in 216 simulated photos and scans took 30 seconds in the background, with the interface never held up for more than 37 ms.

## Author

Made by 未弛 Wes.

- YouTube: [未弛 Wes](https://www.youtube.com/channel/UC8lBHxdII_tXiCGd9Y5lNbg)
- X (Twitter): [@weichiwes](https://x.com/weichiwes)
- GitHub: [weichiwes](https://github.com/weichiwes)

## License

[MIT](LICENSE). The packages Roostfile depends on keep their own licenses, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
