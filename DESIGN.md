# Design

The goal is to help one person find their own files from a small clue. Browsing can feel like handling a collection. Searching, filtering and opening stay direct.

## Principles

**The files are the interface.** Interface chrome stays neutral so covers and images carry the colour. Nothing decorative competes with them.

**Colour means something, and only four things.** Moss (`ACCENT`) marks what the user selected or matched, what is done, and the one main action on screen. Orange (`SIGNAL`) marks "now": the current stage, the days to go, today's first thing, at most twice on a screen. `WARNING` is a heads-up and `DANGER` is removal or something truly expired. Everything else is neutral. If everything is highlighted, nothing is.

**One neutral, a few strengths.** Text is a single warm off-white at three strengths, not a set of unrelated greys. Depth comes from four surfaces you can tell apart (sunken sidebar, page, card, control) and hairlines. Shadows are kept for things that float over the page: the deck's cards, a menu, a dialog, Roo's bubble.

**Hierarchy comes from size and weight, in a short scale.** Page and card titles are bold, body text is regular, and nothing else gets a weight of its own. Chinese at a regular weight cannot separate a title from body text by size alone. Two weights only, because Microsoft YaHei has no medium and fakes it.

**One main action per screen.** Buttons come in three kinds: primary (solid moss, at most one on a screen), secondary (card with a hairline) and ghost (text that gains a fill on hover). The one exception is orange for today's first thing, and a screen that has it has no moss button. An empty state is a question and a button that starts the task, never a paragraph.

**Give the space to content.** No breadcrumbs that do not navigate, no page title that repeats the sidebar, and no boxes around boxes. Search sits at the top; everything below it serves the result.

**Show the shape of what is coming.** Empty slots appear as dashed outlines of the deck rather than a blank page.

**Motion serves browsing.** Three speeds, as tokens in `theme.py`: `MOTION_FAST` (120 ms) for hover, press and a tick; `MOTION_BASE` (180 ms) for a page fading in or a pill sliding; `MOTION_SLOW` (280 ms) for the deck moving between fan and row, a panel opening, or the stage bar moving on a stop. Celebrations stay under `MOTION_CELEBRATE` (1.6 s). Pages use the tokens, not their own numbers. Position and size may overshoot a little; colour and opacity never do. Cards lift on hover and neighbours make room, buttons give under a press, results fade in one after another, and confirmations rise from the bottom as a small pill.

**A finger as well as a mouse.** Settings has "Bigger buttons for a touch screen": the density tokens grow controls from 36 to 44 px and sidebar rows from 34 to 44. Anything that appears on hover also has a way in that needs no hover (a visible button or the … menu). Search, filters, preview and opening are never delayed by animation, and Reduce motion turns it off.

**Only what this person uses.** Exam, application and thesis pages are modules, and a new archive has none. People add them from a library grouped by what they are doing, and removing one only hides it. The sidebar's sections fold, and the sidebar folds to an icon rail, so a person who uses three things sees three things.

**No claims in the interface.** Do not add copy such as "fully offline", "your data stays on this device" or "no account needed". These are true technical constraints, and they belong in the README.

## Tokens

Defined in `theme.py`, in two palettes with the same names: dark (below) and light. Light is warm paper (`#F7F4EC`) with ink text (`#1C1D19`), white-ish cards and a deeper moss (`#2F6B46`) that carries white type; the playful colours are deepened so stamps read as ink on paper. Every text colour, the accent, the signal and the playful colours keep 4.5:1 on every surface in both, which `tests/test_theme.py` checks.

**Light and dark are the same design, not an inversion.** Settings › Appearance offers Match the system, Light and Dark, and a change applies at once: nothing is rebuilt, so the page, the selection and the scroll position stay. Code reads `theme.X` when it paints and never copies a colour at import; whatever caches a colour (a stylesheet, a rendered icon, a page's own styles) redoes it when the palette changes. File covers keep their own look in both, because they show the file. A colour that was saved, such as a route's, is stored as its dark value and painted through `theme.fun()`, so it reads in either palette.

The dark values (the 2026-12 redesign; see [docs/design/ui-redesign-plan.md](docs/design/ui-redesign-plan.md)):

| Token | Value | Use |
| --- | --- | --- |
| `SUNKEN` | `#0E0E0C` | The sidebar, a step below the page |
| `BG` | `#141412` | Page and details |
| `CARD` / `CARD_HOVER` | `#1D1D1A` / `#242420` | Cards, the search box, secondary buttons |
| `RAISED` / `RAISED_HOVER` | `#272723` / `#31312C` | Controls inside cards, the selected sidebar row |
| `HAIRLINE` | `#2F2F2A` | Card edges and separators |
| `HAIRLINE_STRONG` | `#77766C` | Input and checkbox edges, at least 3:1 |
| `TEXT` | `#F0EDE5` | Names and titles |
| `TEXT_2` | `#B8B5AC` | Body and controls |
| `TEXT_3` | `#9C9A91` | Metadata, at least 4.5:1 on every surface |
| `ACCENT` | `#A8D5B5` | Selection, matches, done, the main action |
| `SIGNAL` / `SIGNAL_SOFT` | `#F2A65A` / `#3A2A18` | "Now": the current stage, the days to go |
| `WARNING` | `#D9B98A` | A file that is not where it was, something due soon |
| `DANGER` | `#EE7A70` | Removing, or truly expired |
| `FOCUS_RING` | `#7FA98B` | Keyboard focus |
| `RADIUS` / `RADIUS_SMALL` / `SPACE` | 14 / 8 / 8 px | Cards; buttons, inputs and rows; the spacing unit |

Type sizes are 12 (captions, counts), 13 (secondary text), 14 (body, buttons, the sidebar), 16 bold (card titles), 20 bold (the page title), 28 bold (the question of an empty state), and one display figure of 88 with tabular digits (a countdown). Fonts are the system's: Segoe UI with Microsoft YaHei on Windows, and San Francisco with PingFang on macOS. The one exception is the big bold numbers (the countdown, the report's figures, the share card), which use "Roostfile Figures", the digits of Inter Display Bold bundled in `assets/fonts` at about 5 KB, so a countdown looks the same on every computer. Get them through `fun.figures(size)`; everything that is not a digit falls through to the system fonts. No remote fonts or images are loaded.

Controls are 36 px tall. The search box is 40 px tall and at most 560 px wide. Pills (a tag, a count, the days left at the end of a sidebar row) are fully rounded; buttons never are.

## Finding a file

The main window has two routes. A third, quick search, works from anywhere.

- **By appearance.** The deck shows recent files. Arrow keys move through it, and the selected card stays centred.
- **By clue.** Typing switches to the list, and clearing the search returns to the deck. Recognised conditions appear as chips, so the user can see how the query was read. Words the parser does not recognise stay as keywords; it never pretends to understand arbitrary language.
- **When nothing matches.** A short list of related words is tried, in both languages, and the interface says which word it used. An exact match is never replaced. If that fails too, the page says why and offers the most useful next step.

While the first scan runs, files appear as they are read, and searching already works. Selecting a file opens the preview beside the results. Filename matches rank first, then tags, then text, then location. A result always shows why it matched.

Quick search is a small bar rather than the main window, because the person is in the middle of something else. It covers little, so the app behind it stays visible as a drop target. It starts on recent files, keeps typing in the box, and when it closes the keyboard goes back to the window that was in use, so a paste lands there straight away. Clicking elsewhere closes it. The default shortcut, `Ctrl Alt K`, echoes `Ctrl K` in the main window and avoids `Ctrl Space`, which switches Chinese input, and `Alt Space`, which belongs to the window menu and many assistants.

Most of what people remember about a photo of a receipt is words, so words in photos and scans are read in the background, newest first, and then search like any other text. It never gets in the way: one file at a time, with a pause between them, and only a passing note in the status line. A misread word is possible, so the interface says what cannot be found rather than implying everything can.

When a folder holds several saves of one document, the list marks the newest and the preview lists the others. Nothing is hidden or merged, because a name is only a clue and the person decides which version they want.

Folders open level by level, with a way back at the top, because that is how people already think about where they put things. A file that is renamed or moved keeps its tags, favorite and recent use: the same size and saved time tie the old record to the new one, and when two files match equally nothing is assumed.

The sidebar only says what is certain. A guessed category reads as a fact, and a few wrong guesses cost trust in everything else, so there are none: types come from the file extension and folders from the person's own structure. Tags are for anything else. Rows that would be empty are left out.

The deck opens on recent use, because what someone touched yesterday is the best guess at what they want now. The most recently used file sits in the middle. Up to five used files share the deck with new arrivals, so something that just came in is still seen. It rearranges when the window comes back, never under the pointer.

The arrival bar answers "I just saved that, where did it go?". It grows out of a small pill at the top of the screen when a new file lands, offers Copy and Open, and leaves after a few seconds. It is not always on screen, because something that is always there soon stops being seen. It never takes the keyboard, it stays away when the window is already in use, and it does not appear over a game, film or presentation. It also confirms a copy from quick search, because that bar has just disappeared.

First use is designed for a win within a minute: suggested folders that are read only after confirming, then a real word from the person's own photos to try, and only after a file has been used, the offer to start at sign-in. Each is offered once.

Collections are the one structure a person builds here, so they are lists over files rather than folders: a file can be in several, and nothing moves.

Links answer a different question: which files belong to the same piece of work. A set is shown as cards inside a dashed frame, because a person recognises a file by its cover and name, and a dot tells them neither. The tree is laid out in tidy columns rather than by a physics simulation, so a set always looks the same and can be remembered. Suggestions wait along the bottom and say why they appear. Nothing is linked until someone chooses it.

Roo's pastimes run on a timer alone. She never watches what someone is doing, so "keeping them company" can never turn into collecting anything, and she stops the moment she is touched. Being picked up is drawn as a hand on her collar rather than a window following a pointer, because a small thing that reacts to being held is what makes her feel present.

She never covers what a person came to press. Her corner of the screen is the window's corner once it is maximised, so whenever the window moves, resizes, changes page or opens or closes the preview, she checks the main buttons, the home deck's actions and the preview's actions and path. If she covers any of them, she glides the shortest way to the nearest clear spot on her screen, up past a row before sideways. When they are gone she goes back to her own spot, the corner or wherever she was last put down. She is never hidden to make room, and never moved while she is held or celebrating.

Roo exists because handing something over is easier than filing it. She is the one thing that stays on screen, so she earns that by being small, never taking the keyboard, and leaving during games and presentations. Dropping a file on her is the only place the app groups by subject, and that does not break the rule against guessed categories: the person asked, the answer comes straight back in words, the name is a word from the file, and a wrong result is one file in a list rather than a label on everything. She stays the size of an icon, so the art is a chibi: a big face and few shapes still read at 72 pixels. She is a layered illustration, and a handful of parameters move the layers, so her moods blend instead of swapping pictures. A person's own picture gets the same hops and bounces, so a chosen image never feels like a downgrade.

Connected tools are off by default and split into reading and changing, because the person giving access should see exactly what they are giving. The warning that a tool may send text online sits beside the switch, and it stays there: this is the one place in the interface that states a data boundary, because here it is a risk rather than a claim.

## The study kit

Students are the first people the archive is shaped around (see [docs/users.md](docs/users.md)). Their year runs on deadlines: 四六级, finals, 考研, 考公, 秋招 and a thesis, with two peaks from September to December and from February to May. The study kit is a set of modules, each a page under My modules in the sidebar and each answering one of their moments: a list of documents to hand in, which version is which, what is due next, and what a term of files adds up to.

**This is the one loud part of the interface.** The archive stays quiet, because it is a tool reached for in the middle of something else. The study kit is somewhere people come to on purpose, often under pressure, and the moments it marks are small wins: the last certificate found, a station passed, a thesis version sealed. Those moments get stamps, confetti, numbers that count up and lines that draw themselves, in the playful colours `FUN_*` in `theme.py`. The chrome around them stays the same dark neutral, so the celebration has something to stand out against.

**Fun never waits.** An effect plays over a result that is already on screen and never takes the mouse or the keyboard. One-off effects last under two seconds; gentle loops such as a pulsing station stop when the page is hidden. Reduce motion shows every final frame at once. All of it goes through `fun.py`, so one switch governs it.

**Jokes are about the situation, never the person.** "这份你存了 3 遍" and "终稿进化次数：14" laugh at the mess everyone shares. Nothing scolds, and nothing is said about how hard someone is working.

**A picture someone shares shows numbers, not names.** The year in files and the exam routes can be saved as images for 朋友圈 or 小红书. By default they leave out file and folder names; including them is a choice made each time.

**Suggestions wait for a click.** A checklist suggests which file is the ID card, an exam notice offers its dates, a version tree guesses which files are one document. None of it is applied until the person confirms, for the same reason the sidebar does not guess categories.

**Built-in content is a starting point.** Requirements and dates change every year and differ by province, school and company, so every template, item, station and mark can be changed, and templates travel as small JSON files. A shipped date always says which cycle it belongs to, and a new cycle keeps last year's dates only as hints, never as facts.

**Logic lives apart from Qt.** Each page keeps its rules in `study_<key>.py`, with no Qt import, so the same rules can serve the Mac and iPad versions.

Chat apps are where most of a student's files arrive, so the archive looks for WeChat's and QQ's file folders by their known layout and offers to add them once. Only those file folders are read, never chat history. A download of hundreds of files is one arrival notice and then a count, at most once every 45 seconds. Roo can step away for an hour, because sharing a window in a meeting is not full screen and she cannot tell. Any folder can be kept from connected tools while staying searchable here.

See [docs/users.md](docs/users.md) for who this is for.

Finding a file is rarely the end of the job. A file can be dragged out or copied with `Ctrl C`, and both hand over a copy, so an original can never be moved by accident.

## References

The direction started from a dark card interface with a fanned deck, a smooth transition to a row and neighbours that make room on hover.

The 2026 revision studied [variant.com](https://variant.com) for its restraint: a near-black warm neutral, one off-white at reduced strengths, hairline borders around 10% white, regular-weight headlines, tight gutters and dashed placeholders. These are general principles. No Variant code, fonts or assets are used.

## Checking a change

Render the real widgets, then look at them. Check spacing, contrast, long filenames, the 1100 × 700 minimum window, the empty state and both languages. Windows is the reference platform, and screenshots from elsewhere use substitute fonts.

```powershell
python desktop_app.py --demo --render previews/windows/en-deck.png
python desktop_app.py --demo --view list --query "cognitive load" --select-first --render previews/windows/en-search.png
python desktop_app.py --demo --language zh --width 1100 --height 700 --render previews/windows/zh-narrow.png
```
