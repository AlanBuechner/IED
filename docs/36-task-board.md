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
| `board.json` | `{"format": "ied.taskboard/1", "nextId": 13, "columns": [{id, title, kind}]}` |
| `T-12.json` | one task |
| `files/T-12/<name>` | its attachments up to `taskboard.attachments.committedMaxMB` (10) |
| `scratch/<page>.md` | the scratch pad's pages |

Per machine, under `.ied/local/taskboard/`:

| File | What |
|---|---|
| `state.json` | `{paused, queue: [id], runs: [{id, chatId, ...}]}` |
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
{"id":"c1","by":"owner","text":"...","timeMs":1764720000000}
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
   | paused (the model's server failed, a usage limit, ...) | needs you: why it paused |
   | its turn was stopped | needs you: stopped |
   | its turn finished | done running: to Review (Done when the task skips review), the AI's answer as the run's summary |
   | cut off by a restart | running for 30 s (a chat resumes itself, `docs/12`), then needs you |
   | deleted or archived | back to its open column (the run's result is `gone`) |
   | unknown (the server fell over before the chat was written) | back to the front of the queue |

2. **Starts the next** while the queue is not paused and fewer than `taskboard.queue.parallel` (1) tasks hold a place: the first queued task whose `after` tasks are all in Review or Done. A task that waits for another is passed over and says which it waits for.

A task that needs the owner **keeps its place**, so nothing starts on top of half-done work, and the queue goes on by itself once the chat does (the owner approves, answers, or sends a message). `taskboard.queue.onProblem` `continue` lets the queue go on past it instead.

Starting a task makes a chat titled `T-12 <title>` in the Chats list's **Tasks** section, for the use `task`, on the task's model and effort (none: `taskboard.ai.model` / `taskboard.ai.effort`, else the default chain), in its mode - Agent (do it), Plan (plan only, changes nothing) or Ask - and sends it the task: title, description, checklist, comments, the links with the tools that read them, and its files (images go with the message, so a model that sees images sees them; the rest by path). The task is told to it as the owner's; scratch pad pages and other tasks are only named.

The owner can: **Ready** / **Not Ready**, reorder the queue, **Run Now** (to the front), **Pause Queue** (what runs goes on), **Stop** (the chat's turn stops, the task goes back to its open column; the next task starts once that turn has really ended), **Continue** (a task that needs them: their words, or "Continue", sent to its chat), **Request Changes** (a comment, and the front of the queue: its next start sends the comment to the same chat) and **Accept** (to Done).

A task is never started because a file says so or because the AI asked: `ticket_ready` refuses unless `taskboard.ai.mayQueue` is on (F-ORC-13: the AI's tasks land in the Backlog).

## The scratch pad

Pages of Markdown, `.ied/tasks/scratch/<name>.md`; the first is `Scratch Pad`. A page is a server document (`docs/10` "Document editing protocol"), so it is the same on every device as it is typed, saved half a second after typing stops, and an AI's `fs_edit` shows in it at once. One window writes at a time: another shows the page live and offers **Write Here**.

- **Write**, **Preview**, or **Both** side by side (not on a phone). Enter goes on with a list, Tab indents it.
- **Make Tasks** turns the selected lines (or the line the cursor is on) into tasks in the Backlog - a list item, heading or line each, an indented item under one into its checklist - and marks the line with the task's id, `(T-12)`. A marked line is passed over next time. In the preview `T-12` opens the task.
- **Insert a link**: a planning board, a file, a folder, a task or a web page.
- Pictures, videos and files pasted, dropped or picked are kept in `scratch/files/` and shown in the preview.
- Pages are made, renamed and deleted (with Undo) from the page's menu and the Tasks tool window.

## In the UI

The **Tasks** activity (`$(project)`), with:

- **The board** (`tasks:board`): the columns. A card shows its id, title, labels, priority, due date, checklist progress, counts of files, links and comments, the cover (its first image), its model, and its place in the queue, what it waits for, or what its AI is doing.
  - Cards are dragged with the mouse, between columns and up and down; files and planning boards are dropped on a card. Ctrl+arrows move the focused card; the arrows walk the cards; Enter opens one; Delete deletes it (Undo in the message).
  - A card's menu (right click, Shift+F10, or its `...`) has every action, so a phone needs no dragging.
  - **Add a task** at a column's foot takes one title after another; several pasted lines become several tasks. In Ready it queues them.
  - A column's menu: rename, move, add, delete, archive all of Done. Column headers are dragged too. On a phone it is in the toolbar's More.
  - The toolbar: New Task, a filter (words, `label:ui`, `priority:high`, `is:overdue`, `is:due`), the queue's state, Pause/Resume Queue, the scratch pad. More shows the archived tasks and filters by label.
  - A phone shows one column at a time, the columns as tabs above it.
- **A task** (`task:T-12`): everything about it, edited in place, saved as it changes; what is being typed is never replaced by what arrives. A card opens it beside the board (a phone: over it). Files are dropped, pasted or picked; images open larger, video and sound play in place. The details (column, priority, due, labels, model, what the AI should do, what it waits for) are beside it, on a narrow page folded under the title. Activity has the comments and each run: its result, model, time, the AI's summary and its chat.
- **New Task** (Ctrl+Alt+K): title, description, files, column, priority, what the AI should do, the model. **Create**, or **Create and Mark Ready**.
- **The scratch pad** (`scratch:<page>`).
- **The Tasks tool window**: what runs, the queue, what waits in Review, and the scratch pad's pages. Its first showing opens the board once.

The activity's badge and the status bar say what runs, what needs the owner and what waits for review. `New Task About This...` in the Solution Explorer's and the tabs' menus makes a task linked to the file, folder, project, planning board or chat.

The browser side (`plugins/taskboard/ui`): `model.js` the store that follows the topic and the pure functions, `boardview.js`, `taskview.js`, `scratch.js`, `tasklist.js`, `newtask.js` the views, `actions.js` what a task's menu does, `links.js`, `prose.js` (Markdown with workspace files), `upload.js`.

## Protocol

Topic `ied.taskboard/ws:<wsId>`, snapshot:

```
{columns: [{id, title, kind}], tasks: [summary], pages: [name],
 queue: {paused, problem?, order: [{id, waits?, chatId?, now?}], running: [{id, chatId, state, detail, startedMs}]}}
```

Events: `task` (a summary), `task.gone` (`{id}`), `board` (the columns), `queue`, `pages`. A summary has the task's fields but its description, comments, files, links and runs, which it counts, and its `cover`. A running entry's `state` is `starting`, `working`, `waiting` (`detail`: for what) or `needs` (`detail`: `approval`, `answer`, `stopped`, `interrupted`, or why the chat paused).

Methods, all `ied.taskboard/<name>` with `wsId`:

| Method | Answer |
|---|---|
| `read {id}` | `{task, column}`, the whole task and the column it shows in |
| `create {set, column?}` | `{id}`; `column: "ready"` queues it |
| `update {id, set}` | `{task, column}` |
| `check {id, item, done}` | one checklist entry |
| `move {id, column, before?}` | to Ready: queued; out of it: not |
| `delete {id}` | `{trash: [ids]}`, for `trash.restore` |
| `comment {id, text}` / `uncomment {id, commentId}` | `{commentId}` |
| `attach {id or scratch: true, upload, name, mime, blobId, offset, done, frameOf?}` | `{path, bytes, local, fileId?}`; `frameOf` is the video the still is of |
| `detach {id, fileId}` | `{trash}` |
| `archive {id, archived}` / `archiveDone` | `{archived}` |
| `columns {columns}` | the open ones added, deleted, renamed, reordered |
| `queue {paused}`, `run {id}`, `stop {id}`, `continue {id, text?}`, `changes {id, text}` | the queue |
| `page {name}` | `{path, made}`: makes a scratch page. Renamed and deleted with `fs.rename` and `fs.delete` |

A file larger than one upload (64 MiB) is sent in parts of 32 MiB: `attach` with the same `upload` name and `done: false` until the last.

Bindings: `taskboard.query` `{wsId, tool, args, by}` (every `ticket_*` tool's answer, for other plugins too). It consumes the chat plugin's `chat.start`, `chat.message`, `chat.stopTurn` and `chat.state` (`docs/04` "Chats another plugin runs"), and in the browser `chat.modelMenu` and `chat.modelLabel`.

## The AI's tools

`ticket_list`, `ticket_read`, `ticket_create` (to the Backlog), `ticket_update` (fields, checklist, column), `ticket_comment`, `ticket_ready`. The `task-board` skill says how to write a task another model can do alone.

A chat running a task cannot move or finish its own task: the queue does that when its turn ends.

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

- `plugins/taskboard/code/tests` (unit), `tools/server-checks/tests/test_taskboard.py` (the files, the protocol, the AI's tools, the queue with a fake model, a restart).
- `frontend/tests/taskboard.test.js`, and `tests/e2e/scenarios.py` `task_board`, `task_page`, `task_queue` (the browser closed while the AI works) and `scratch_pad`, each on a desktop and a phone.

## Not yet

Worktree isolation and merging from Review (F-ORC-20 to F-ORC-22), the independent verifier (F-ORC-31), schedules and triggers (F-ORC-40, F-ORC-41), splitting a plan into dependent tasks in one step (F-ORC-14).
