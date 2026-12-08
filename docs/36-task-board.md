# 36 - The task board

## Purpose

Owner, 2026-12-03: "i would like for you to build out a jira/trello like system so i can keep track of tasks and future work. it should support attaching files like imgaes and video or referencing things like planning boards. there should also be a scratch pad for some general future planning. when a task is ready to be executed on i should be able to mark it as such and the AI model that is set for that task will do it in order of the other tasks that are queued up."

The plugin is `ied.taskboard` (`plugins/taskboard`), a built-in: its server code (`plugins/taskboard/code`, namespace `TaskBoard`) is compiled into the server, its UI module is `plugins/taskboard/ui`. It is the goal queue and board of `docs/features/16-orchestration.md` (F-ORC-10 to F-ORC-13): a goal there is a task here.

What it does:

1. **Tasks on a board.** Columns of cards, dragged between columns and up and down.
2. **A task holds everything about it.** Description, checklist, labels, priority, due date, comments, files (images, video, anything) and links (planning boards, workspace files, chats, other tasks, web pages).
3. **A queue.** Marking a task Ready puts it at the end of the queue. The server runs the queue in order, one task at a time, each in a chat of its own on the task's model. No browser needs to be open.
4. **Review.** A task the AI finished waits in Review with the AI's summary. The owner accepts it, or asks for changes and it goes back to the front of the queue, in the same chat.
5. **A scratch pad.** Markdown pages for planning; any line of a page becomes a task.

It is not the chat's own task list (`docs/04`): that one is the steps of one chat's work. To keep them apart for the AI, its tools call these tasks **tickets** (`ticket_*`), and their ids look like `T-12` (a chat's are `t2`).

## Columns and stages

A task's **stage** is the column it is in. Six columns to begin with:

| Column | id | Kind | Meaning |
|---|---|---|---|
| Backlog | `backlog` | open | future work |
| To Do | `todo` | open | planned |
| Ready | `ready` | ready | queued for the AI, in this order |
| In Progress | `active` | active | the AI is running it, or the owner is doing it by hand |
| Review | `review` | review | the AI finished; the owner looks |
| Done | `done` | done | finished |

The owner renames any column, and adds, reorders and deletes **open** ones. The other four kinds exist exactly once each.

The queue and what runs are **this machine's**, so they are not in the committed files: two machines with the same repository never both run a task. A task file says the open column it came from while it is Ready or running; the board shows it in Ready or In Progress because this machine's queue has it. A task the owner drags to In Progress by hand says `active` in its file.

A task's order in a column is its `rank` (a number; a task put between two others takes the number between theirs, so a move changes one file). Ready's order is the queue's.

## Files

Committed, under the workspace's `.ied/tasks/`:

| File | What |
|---|---|
| `board.json` | `{"format": "ied.taskboard/1", "nextId": 13, "columns": [{id, title, kind}], "views": [{id, name, kind, filter, sort, group}]}` |
| `T-12.json` | one task (a draft says `"draft": true`) |
| `files/T-12/<name>` | its attachments up to `taskboard.attachments.committedMaxMB` (10) |
| `scratch/<page>.md` | the scratch pad's pages |

Per machine, under `.ied/local/taskboard/`:

| File | What |
|---|---|
| `state.json` | `{paused, queue: [{id, chatId?, text?, commentId?, now?}], runs: [{id, chatId, startedMs}], deleted: [{id, chats, trash}]}` (`deleted`: tasks deleted with their chats, "A task and its chat") |
| `files/T-12/<name>` | its larger attachments (a video would stop a push to most git hosts) |

A task file, one field to a line and one list entry to a line, so a diff shows what changed:

```
{
"format": "ied.task/1",
"id": "T-12",
"title": "Pause menu",
"column": "todo",
"rank": 1024,
"priority": "high",
"labels": ["ui"],
"due": "2026-12-20",
"model": "claude-opus",
"effort": "high",
"mode": "agent",
"after": ["T-9"],
"description": "...",
"checklist": [
{"id":"k1","text":"Resume button","done":false}
],
"files": [
{"id":"f1","name":"mock.png","path":".ied/tasks/files/T-12/mock.png","mime":"image/png","bytes":48211},
{"id":"f2","name":"demo.mp4","path":".ied/local/taskboard/files/T-12/demo.mp4","mime":"video/mp4","bytes":88211000,"frames":[".ied/tasks/files/T-12/demo-1.jpg"]}
],
"links": [
{"kind":"board","ref":"design/menus.iedboard","title":"Menus"}
],
"comments": [
{"id":"c1","by":"owner","text":"...","timeMs":1764720000000},
{"id":"c2","by":"owner","text":"Darker, please","files":[{"name":"shot.png","path":".ied/tasks/files/T-12/shot.png","mime":"image/png","bytes":20100}],"timeMs":1764720000000}
],
"runs": [
{"chatId":"c5f1","startedMs":1,"endedMs":2,"result":"finished","model":"claude-opus","summary":"..."}
],
"createdMs": 1764720000000,
"updatedMs": 1764720000000,
"archived": false
}
```

Fields at their defaults are left out. Priorities: `none`, `low`, `medium`, `high`, `urgent`. Link kinds: `board`, `file`, `folder`, `chat`, `task`, `url`. A file changed on disk (a pull, an editor, the AI's `fs_*` tools) is read again and the board follows. A file that cannot be read is left as it is, said in the IED output and not shown.

Ids are never used again: `nextId` is past every id there has been (or the highest on disk, when that is larger).

**A video's stills.** A model sees pictures and no video, so the browser that adds a video also takes up to six stills across its length (`frames`) and sends them with it. The AI gets the stills and the video's path.

## The queue

For each workspace a runner on the server does this whenever something changes, and every two seconds:

1. **Looks at what runs.** It asks the chat plugin for each running task's chat (`chat.state`):

   | The chat | The task |
   |---|---|
   | in a turn, or suspended (waiting for another chat or a background job) | running |
   | waits for an approval or an answer | needs you |
   | paused (the step budget the owner set ran out: nothing else pauses a turn, `docs/12` "Nothing stops a turn by itself") | needs you: why it paused |
   | its turn was stopped | needs you: stopped |
   | its turn finished | done running: to Review (Done when the task skips review), the AI's answer as the run's summary |
   | cut off by a restart | running for 30 s (a chat resumes itself, `docs/12`), then needs you |
   | deleted or archived | the run's result is `gone`, and the task is deleted or archived with it ("A task and its chat") |
   | unknown (the server fell over before the chat was written) | back to the front of the queue |

2. **Starts the next** while the queue is not paused and fewer than `taskboard.queue.parallel` (1) tasks hold a place: the first queued task whose `after` tasks are all in Review or Done. A task that waits for another is passed over and says which it waits for.

A task that needs the owner **keeps its place**, so nothing starts on top of half-done work, and the queue goes on by itself once the chat does (the owner approves, answers, or sends a message). `taskboard.queue.onProblem` `continue` lets the queue go on past it instead.

Starting a task makes a chat titled `T-12 <title>` in the Chats list's **Tasks** section, for the use `task`, on the task's model and effort (none: `taskboard.ai.model` / `taskboard.ai.effort`, else the default chain), in its mode - Agent (do it), Plan (plan only, changes nothing) or Ask - and sends it the task: title, description, checklist, comments, the links with the tools that read them, and its files (images go with the message, so a model that sees images sees them; the rest by path). The task is told to it as the owner's; scratch pad pages and other tasks are only named.

The owner can: **Ready** / **Not Ready**, reorder the queue, **Run Now** (to the front), **Pause Queue** (what runs goes on), **Stop** (the chat's turn stops, the task goes back to its open column; the next task starts once that turn has really ended), **Continue** (a task that needs them: their words and files, or "Continue", sent to its chat), **Request Changes** (a comment with any files, and the front of the queue: its next start sends the comment and its files to the same chat) and **Accept** (to Done).

A task is never started because a file says so or because the AI asked: `ticket_ready` refuses unless `taskboard.ai.mayQueue` is on (F-ORC-13: the AI's tasks land in the Backlog).

### A task and its chat

Owner, 2026-12-04: "the chats should be tied to the task its self. so if i send a message to the chat then it will automatically get put into in progress or if i delete/archive a task the same will happen to the chat and vice versa. also i should be able to attach files to follow up prompts in the "request changes" menu just like i would with a normal chat."

A task's chats are the ones its runs name: one, unless its chat was deleted before 2026-12-04 and it started again in another. The two go together:

- **A turn in its chat is the task In Progress.** When a turn starts in a task's chat and the queue is not running the task already - the owner wrote in the chat, or another chat sent it a message - the task is a run again: In Progress, followed like any other (Review when the turn finishes, needs you when it waits). It leaves the queue if it was there, and changes that waited for its next start (Request Changes) are sent to that turn with their files. It takes one of `taskboard.queue.parallel`'s places, so no other task starts beside it.
- **Deleted together.** Deleting a task deletes its chats; deleting a task's chat deletes the task (to the trash, as Delete does). Either one brought back brings the other back: the task's Undo (or anything that puts its file back) restores its chats, and a chat restored (its Undo, or the Chats list's Deleted section) restores the task from the trash. What went together is kept in `state.json`'s `deleted`, the last 200.
- **Archived together.** Archiving a task (Done's Archive All too) archives its chats; archiving a task's chat archives the task. Unarchiving either one unarchives the other; so does moving an archived task to a column.
- Neither half goes from under a turn: a running task is neither deleted nor archived (stop it first), and nor is a chat in a turn. A run that needs the owner, whose chat is deleted or archived, ends `gone`.
- **One model and effort** (owner, 2026-12-05: "we should make sure that the model and effort are synced between the task and the ticket as well"). Changing the task's model or effort (its Model button) sets them on its chats; changing the chat's (its Model menu, the AI's `chat_set_model`) sets them on the task. Empty is the default on both sides: `taskboard.ai.model` / `taskboard.ai.effort`, the use `task`'s. A follow-up that starts in the same chat sets them first, so a chat that disagreed (one from before 2026-12-05) agrees again. A turn under way takes a new model at its next step (`docs/04` "A new model mid-turn"): the task need not be stopped, nor its chat.

The board does this with the chat plugin's bindings `chat.delete`, `chat.archive`, `chat.unarchive`, `chat.restore` and `chat.set` (`docs/04` "Chats another plugin runs"), and hears its events `turn.start`, `chat.deleted`, `chat.archived`, `chat.restored` and `chat.modelChanged`. It calls them on the queue's thread, never inside a lock; each side first looks whether the other is already so, so a change made on one side ends there.

**Files in a follow-up.** Request Changes and Continue take files as a chat's composer does: the paper clip, a paste, or a drop on the dialog, each a chip (a picture's thumbnail, else its icon, name and size) with a button that takes it off. On Send they are uploaded into the task's files folder as follow-up files (`attach {..., loose: true}`: kept with the task, not in its Files; a video's stills too) and go with the words. In the chat they are the owner's message's attachments: pictures and a video's stills reach a model that sees images, the rest is named by path. Request Changes keeps them on its comment, which the Activity shows under it, and its next start sends them; Continue sends them at once. Where the AI reads the task (`ticket_read`, a new chat's first message) a comment names its files. Deleting the comment puts them in the trash. The words and the files are a draft until sent (`taskboard.changes:<id>`, `taskboard.continue:<id>`, `docs/15` "Never lose input"): each file is kept on the server with the draft as soon as it is added (a dashed chip with a percentage while it goes), so a closed dialog, a reload or another device shows the same chips; Send waits for any still going and uploads the kept bytes to the task from there.

## The scratch pad

Pages of Markdown, `.ied/tasks/scratch/<name>.md`; the first is `Scratch Pad`. A page is a server document (`docs/10` "Document editing protocol"), so it is the same on every device as it is typed, saved half a second after typing stops, and an AI's `fs_edit` shows in it at once. One window writes at a time: another shows the page live and offers **Write Here**.

- **Write**, **Preview**, or **Both** side by side (not on a phone).
- Write is the Editor's text editor (owner, 2026-12-05: "the scratchpad should allow for indentation controls and see white space as well as line numbers and multi line editing like in the normal text editor. keep the split views as they are and the text wrapping."), lent by the editor plugin (`editor.embed`, `docs/02` "Client bindings as built"): line numbers, white space shown, indentation guides, Tab / Shift+Tab indenting the selected lines and Enter keeping a line's indentation, carets on several lines (Alt+click, Ctrl+Alt+Up / Down, Shift+Alt+arrows for a box, Shift+Alt+. for the next match), Find, Markdown's colors, and the editor's keys and right-click menu (Make Tasks and Insert a Link at its top). It follows the workspace's editor settings (Settings > Text Editor; View White Space, Ctrl+R, Ctrl+W, too), except that lines always wrap. With one caret, Enter goes on with a list (an empty item ends it) and Tab with the caret before a list item's text indents the item. Without the editor plugin, Write is a plain text box (Tab indents the lines, Enter goes on with a list).
- **Make Tasks** turns the selected lines (or the line the cursor is on) into tasks in the Backlog - a list item, heading or line each, an indented item under one into its checklist - and marks the line with the task's id, `(T-12)`. A marked line is passed over next time. In the preview `T-12` opens the task.
- **Insert a link**: a planning board, a file, a folder, a task or a web page.
- Pictures, videos and files pasted, dropped or picked are kept in `scratch/files/` and shown in the preview.
- Pages are made, renamed and deleted (with Undo) from the page's menu and the Tasks tool window.

## In the UI

The **Tasks** activity (`$(project)`), with:

- **Views** (`tasks:<view id>`), like Jira's: each tab of the activity's document well is a saved way of looking at the tasks - a **Board**, a **List** or a **Calendar** - with its own name and filter. The board starts with one of each (`board`, `list`, `calendar`; `tasks:board` is the first). The strip's "+" asks for the kind, a name and a filter, and opens the new view; its right-click menu also has New Task and Scratch Pad. Views are saved in `board.json`, so every device and everyone who pulls the repository has them; closing a tab keeps its view. Each view's toolbar starts with its **view menu** (its kind's icon and name): the other views, New View..., Rename, Duplicate, Delete (never the last one). On a phone, which has no tab strip, that menu is how you change views. The filter (words, `label:ui`, `priority:high`, `is:overdue`, `is:due`) is saved with the view half a second after typing stops.
- **The Board view**: the columns. A card shows its id, title, labels, priority, due date, checklist progress, counts of files, links and comments, the cover (its first image), its model, and its place in the queue, what it waits for, or what its AI is doing.
  - Cards are dragged with the mouse, between columns and up and down: a card dragged to another column goes to its bottom (Done: its top, the newest first), wherever it is let go, as Move To and Ctrl+arrows put it; between cards only within its own column; files and planning boards are dropped on a card. Ctrl+arrows move the focused card; the arrows walk the cards; Enter opens one; Delete deletes it (Undo in the message).
  - A card's menu (right click, Shift+F10, or its `...`) has every action, so a phone needs no dragging.
  - **Add a task** at a column's foot, like its header's "+", is New Task with the draft in that column (in Ready, Create queues it).
  - A column's menu: rename, move, add, delete, archive all of Done. Column headers are dragged too. On a phone it is in the toolbar's More.
  - The toolbar: New Task, a filter (words, `label:ui`, `priority:high`, `is:overdue`, `is:due`), the queue's state, Pause/Resume Queue, the scratch pad. More shows the archived tasks and filters by label.
  - A phone shows one column at a time, the columns as tabs above it.
- **The List view**: a table, a row per task - id, title and labels, column, priority, due date, checklist, model, when it changed. A header's click sorts by it (again: the other way); the sort and the grouping (none, column, priority, label, due date) are saved with the view. A row opens the task beside the list; its menu is the card's; the arrows walk the rows, Enter opens one. **Add a task** at the foot is New Task. A phone shows each row as two lines and puts Sort and Group in the view menu.
- **The Calendar view**: a month, the tasks on their due dates (an overdue one red, a finished one struck through). Dragging a task to another day changes its due date; dragging it to **No due date** beside the month clears it, and dragging one from there gives it one. A day's "+" (or a double click on it) starts a new task due that day. The arrows either side of the month's name, and Today, change the month. A phone shows the days of the month that have tasks, one under the other, with the month's controls on a row of their own.
- **A task** (`task:T-12`): everything about it, edited in place, saved as it changes; what is being typed is never replaced by what arrives. A card opens it beside the view (a phone: over it). Files are dropped, pasted or picked; images open larger, video and sound play in place. The details (column, priority, due, labels, model, what the AI should do, what it waits for) are beside it, on a narrow page folded under the title. Activity has the comments and each run: its result, model, time, the AI's summary and its chat.
- **New Task** (Ctrl+Alt+K, a view's New Task, a column's or a day's "+"): the same page as a task's, for a **draft** - a task the server keeps (`"draft": true`, its next number) that is on no view, in no queue and not seen by the AI. Everything is typed, attached and picked as on any task, and saved as it changes, so a closed browser loses nothing. Its header has **Create** (Ctrl+Enter), **Create and Mark Ready** (Ctrl+Shift+Enter) and **Discard**. Create puts it in the column its Column field names (Ready queues it) and the page stays open, now as the task. Several lines pasted into a blank draft's title (nothing typed, attached or linked yet) become a task each, after a question: in the draft's column, with its due date, priority, labels, model and what the AI should do; the draft is then gone. The title keeps the space being typed while it is saved (the server keeps titles without their outer spaces). Leaving a draft's page - closing its tab, or on a phone going back from it - deletes it when nothing was typed (its number is used again when it was the last one). One with something in it is kept as a draft: the message offers Reopen, the Tasks tool window lists it under Drafts, and so does each view's More menu (a phone has no Tasks window). The server deletes empty drafts when it starts.
- **The scratch pad** (`scratch:<page>`).
- **The Tasks tool window**: what runs, the queue, what waits in Review, the drafts, the views and the scratch pad's pages. Its first showing opens the first view once.

The activity's badge and the status bar say what runs, what needs the owner and what waits for review. `New Task About This...` in the Solution Explorer's and the tabs' menus makes a task linked to the file, folder, project, planning board or chat.

The browser side (`plugins/taskboard/ui`): `model.js` the store that follows the topic and the pure functions, `views.js` (a view's frame: its toolbar, its view menu, New View), `boardview.js`, `listview.js`, `calendarview.js`, `taskview.js` (a task's page and a draft's), `scratch.js` and `scratchfield.js` (where a page is written: the editor plugin's `editor.embed`, else a text box), `tasklist.js` the views, `newtask.js` (a draft started and opened), `actions.js` what a task's menu does, `links.js`, `prose.js` (Markdown with workspace files), `upload.js`.

## Protocol

Topic `ied.taskboard/ws:<wsId>`, snapshot:

```
{columns: [{id, title, kind}], views: [{id, name, kind, filter, sort, group}], tasks: [summary], pages: [name],
 queue: {paused, problem?, order: [{id, waits?, chatId?, now?}], running: [{id, chatId, state, detail, startedMs}]}}
```

Events: `task` (a summary), `task.gone` (`{id}`), `board` (`{columns, views}`), `queue`, `pages`. A summary has the task's fields but its description, comments, files, links and runs, which it counts, and its `cover`; a draft's says `draft: true`.

A view's `kind` is `board`, `list` or `calendar`; `sort` is a field (`id`, `title`, `column`, `priority`, `due`, `updated`, `created`), `-` before it for the other way, or empty for the board's order; `group` is empty, `column`, `priority`, `label` or `due`. A running entry's `state` is `starting`, `working`, `waiting` (`detail`: for what) or `needs` (`detail`: `approval`, `answer`, `stopped`, `interrupted`, or why the chat paused).

Methods, all `ied.taskboard/<name>` with `wsId`:

| Method | Answer |
|---|---|
| `read {id}` | `{task, column}`, the whole task and the column it shows in |
| `create {set, column?, draft?}` | `{id}`; `column: "ready"` queues it. With `draft: true` a draft: it may have no title yet, and `column` is where Create will put it |
| `publish {id, ready?}` | `{task, column}`: the draft goes on the board, in its column (`ready: true` or a Ready column queues it); it needs a title |
| `discard {id, ifEmpty?}` | a draft: one with nothing in it is deleted (`{gone: true}`; its number is used again when it was the last), another goes to the trash (`{trash}`); with `ifEmpty` another is kept (`{gone: false}`) |
| `update {id, set}` | `{task, column}`; a draft's `set.column` is where Create will put it |
| `view {id, set?, remove?, before?}` | a view made (an `id` the board has not, `set.kind` its kind), changed (`name`, `filter`, `sort`, `group`), moved before view `before`, or removed (`remove: true`; never the last) |
| `check {id, item, done}` | one checklist entry |
| `move {id, column, before?}` | to Ready: queued; out of it: not |
| `delete {id}` | `{trash: [ids]}`, for `trash.restore` |
| `comment {id, text}` / `uncomment {id, commentId}` | `{commentId}` |
| `attach {id or scratch: true, upload, name, mime, blobId, offset, done, frameOf?, loose?}` | `{path, bytes, local, fileId?}`; `frameOf` is the video the still is of; `loose`: a follow-up's file, kept with the task but not in its Files (no `fileId`) |
| `detach {id, fileId}` | `{trash}` |
| `archive {id, archived}` / `archiveDone` | `{archived}` |
| `columns {columns}` | the open ones added, deleted, renamed, reordered |
| `queue {paused}`, `run {id}`, `stop {id}`, `continue {id, text?, files?}`, `changes {id, text, files?}` | the queue; `files` are the task's loose files, `[{name, path, mime, bytes, frames?}]` |
| `page {name}` | `{path, made}`: makes a scratch page. Renamed and deleted with `fs.rename` and `fs.delete` |

A file larger than one upload (64 MiB) is sent in parts of 32 MiB: `attach` with the same `upload` name and `done: false` until the last.

Bindings: `taskboard.query` `{wsId, tool, args, chatId?}` (every `ticket_*` tool's answer and `project_message`'s, tool `message`, for other plugins too). It consumes the chat plugin's `chat.start`, `chat.message`, `chat.stopTurn`, `chat.state`, `chat.delete`, `chat.archive`, `chat.unarchive`, `chat.restore` and `chat.set` (`docs/04` "Chats another plugin runs"), and in the browser `chat.modelMenu` and `chat.modelLabel`; it hears `turn.start`, `turn.end`, `chat.deleted`, `chat.archived`, `chat.restored` and `chat.modelChanged`.

## The AI's tools

`ticket_list`, `ticket_read`, `ticket_create` (to the Backlog), `ticket_update` (fields, checklist, column), `ticket_comment`, `ticket_ready`; `project_message` (a task on another project's board, below). Drafts are the owner's alone: the tools neither list nor find them. The `task-board` skill says how to write a task another model can do alone.

A chat running a task cannot move or finish its own task: the queue does that when its turn ends.

### A message to another project

Owner, 2026-12-07 (T-4): "we should have the ability for projects to send messages to other projects. that way agents that use some other project as a dependency can coordinate work on that project."

`project_message {project, title, description?, column?, priority?, labels?, due?, checklist?, links?}` files a task on the board of a project this workspace uses that has a board of its own: a linked project (`@Engine`, docs/03 "Linked projects") or a package clone with a repository of its own (`packages/claymore/`, docs/31). It is how an agent that finds what a dependency needs - a bug in the engine, an API the game wants - asks that project's owner and agents for it instead of working around it here.

- **Where its board is.** From the project's root upward, the first folder holding `.ied/` or else the top of its repository (holding `.git`); the project's root when there is neither (`BoardFolderOf`). A project whose board is this workspace's own (the workspace's root) is refused with "ticket_create"; a name no project has is refused with the projects that have boards of their own. Only in a trusted workspace (its linked folders are out of reach otherwise).
- **Written as files, not through a server.** Each open workspace runs in a server process of its own (docs/01), so no workspace server holds another's board. The tool reads the board's files (`board.json`, the task files), takes the next id past every task file there, and writes only the new task's file (and any whose rank its place changed). It never writes `board.json`, which stays the project's own IED's; one that cannot be read refuses the message rather than being written over. The project's own IED, open now or later, reads the file as it reads one a pull brought ("A file changed on disk is read again"), so it shows at once in its Tasks activity.
- **What it says.** The task goes to the first open column (or the open one named), headed `From the workspace <name> (<root>), which uses this project:`. Links in it are the target's own (workspace-relative there), so where it came from is said in words, not as a link. Only that project's owner marks it ready.
- **Another machine** gets it when that repository's `.ied/tasks` is committed and pushed - the same way every task travels.

Checked by `plugins/taskboard/code/tests/ProjectMessageTests.cf` (where a project's board is, the refusals, the file written after the others, a board.json it cannot read) and `tools/server-checks/tests/test_project_message.py` (a chat's `project_message` in a game's solution shows at once on the board of the engine's workspace, open in its own server).

## Settings

| Key | Default | |
|---|---|---|
| `taskboard.ai.model`, `taskboard.ai.effort` | empty | what a task with none runs on |
| `taskboard.ai.mayQueue` | false | the AI may mark tasks Ready |
| `taskboard.queue.parallel` | 1 | tasks at once (they share the working folder) |
| `taskboard.queue.onProblem` | `hold` | `hold` or `continue` |
| `taskboard.queue.review` | true | finished tasks wait in Review; off: straight to Done |
| `taskboard.attachments.committedMaxMB` | 10 | larger files stay on this machine |

## Checked by

- `plugins/taskboard/code/tests` (unit: drafts and views among them), `tools/server-checks/tests/test_taskboard.py` (the files, the protocol, drafts made, created, kept and discarded, views saved with the board, the AI's tools, the queue with a fake model, a restart).
- `frontend/tests/taskboard.test.js` (drafts, a List's sorts and groups, a Calendar's days, a list's keys on the scratch pad), and `tests/e2e/scenarios.py` `task_board` (a column's Add a task and New Task on the task page, pasted lines, a title typed across its saves), `task_page`, `task_queue` (the browser closed while the AI works), `task_views` (New View, a List sorted and grouped and still so after a reload, the Calendar's drag and its day "+", a draft left empty, kept, reopened and discarded, a view renamed and deleted) and `scratch_pad` (the editor's line numbers, white space and wrapping, two carets typed into, lines indented and back, its right-click menu, the editor beside the preview), each on a desktop and a phone.

## Not yet

Worktree isolation and merging from Review (F-ORC-20 to F-ORC-22), the independent verifier (F-ORC-31), schedules and triggers (F-ORC-40, F-ORC-41), splitting a plan into dependent tasks in one step (F-ORC-14).
