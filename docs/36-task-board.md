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
{"id":"f1","name":"mock.png","path":".ied/tasks/files/T-12/mock.png","mime":"image/png","bytes":48211}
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
   | deleted or archived | back to its open column |

2. **Starts the next** while the queue is not paused and fewer than `taskboard.queue.parallel` (1) tasks hold a place: the first queued task whose `after` tasks are all in Review or Done. A task that waits for another is passed over and says which it waits for.

A task that needs the owner **keeps its place**, so nothing starts on top of half-done work, and the queue goes on by itself once the chat does (the owner approves, answers, or sends a message). `taskboard.queue.onProblem` `continue` lets the queue go on past it instead.

Starting a task makes a chat titled `T-12 <title>` in the Chats list's **Tasks** section, for the use `task`, on the task's model and effort (none: `taskboard.ai.model` / `taskboard.ai.effort`, else the default chain), in its mode - Agent (do it), Plan (plan only, changes nothing) or Ask - and sends it the task: title, description, checklist, comments, the links with the tools that read them, and its files (images go with the message, so a model that sees images sees them; the rest by path). The task is told to it as the owner's; scratch pad pages and other tasks are only named.

The owner can: **Ready** / **Not Ready**, reorder the queue, **Run Now** (to the front), **Pause Queue** (what runs goes on), **Stop** (the chat's turn stops, the task goes back to its open column), **Continue** (a task that needs them: their words, or "Continue", sent to its chat), **Request Changes** (a comment, and the front of the queue: its next start sends the comment to the same chat) and **Accept** (to Done).

A task is never started because a file says so or because the AI asked: `ticket_ready` refuses unless `taskboard.ai.mayQueue` is on (F-ORC-13: the AI's tasks land in the Backlog).

## The scratch pad

Pages of Markdown, `.ied/tasks/scratch/<name>.md`; the first is `Scratch Pad`. A page is a server document (`docs/10` "Document editing protocol"), so it is the same on every device as it is typed, saved half a second after typing stops, and an AI's `fs_edit` shows in it at once. Write and Preview; **Make Tasks** turns the selected lines (or the line the cursor is on) into tasks in the Backlog - a list item or a line each, an indented one under it into its checklist - and marks the line with the task's id. An image or video pasted or dropped in is kept in `scratch/files/` and shown in the preview.

## In the UI

The **Tasks** activity (`$(project)`), with:

- **The board** (`tasks:board`): the columns. A card shows its id, title, labels, priority, checklist progress, counts of files, links and comments, the cover (its first image), its model, and for one in Ready its number in the queue or what it waits for, for one running its chat's state. Cards are dragged; the menu (right click, or the card's `...` on a phone) has every move. The toolbar: New Task, a filter (words, `label:ui`, `priority:high`), the queue's state with Pause/Resume. A phone shows one column at a time, with the columns as tabs above it.
- **A task** (`task:T-12`): everything about it, edited in place, saved as it changes. A card opens it beside the board (a phone: over it). Files are dropped, pasted or picked; images open larger, video plays in place.
- **The scratch pad** (`scratch:<page>`).
- **The Tasks tool window**: what runs, the queue, what waits in Review, and the scratch pad's pages.

The activity's badge and the status bar say what runs, what needs the owner and what waits for review. `New Task...` is in the palette (Ctrl+Alt+K), `New Task About This...` in the Solution Explorer's and the tabs' menus (a file, a planning board or a chat is linked).

## Protocol

Topic `ied.taskboard/ws:<wsId>`: `{columns, tasks: [summary], queue: {paused, order: [id], running: [{id, chatId, state, detail}], waiting: {id: [id]}}, pages: [name]}`; events `task` (a summary), `task.gone` (`{id}`), `board` (the columns), `queue`, `pages`. A summary has the task's fields but its description, comments, files, links and runs, which it counts; `ied.taskboard/read` gives the whole task.

Methods, all `ied.taskboard/<name>` with `wsId`: `read {id}`, `create {title, ...fields}`, `update {id, set}`, `move {id, column, before?}`, `delete {id}`, `comment {id, text}`, `uncomment {id, commentId}`, `attach {id | page, name, mime, blobId, upload?, done}`, `detach {id, fileId}`, `columns {columns}`, `queue {paused}`, `run {id}`, `stop {id}`, `continue {id, text?}`, `changes {id, text}`, `archiveDone`, `page {action: create|rename|delete, name, to?}`.

A file larger than one upload (64 MiB) is sent in parts: `attach` with the same `upload` name and `done: false` until the last.

Bindings: `taskboard.query` `{wsId, tool, args, by}` (every `ticket_*` tool's answer, for other plugins too). The chat plugin gains `chat.start` `{wsId, title, text, section?, use?, model?, effort?, mode?, meta?, files?}` -> `{chatId}`, `chat.message` `{chatId, text}`, `chat.stopTurn` `{chatId}`, and `chat.state` also answers `stop`, `reason` and, with `answer: true`, the last turn's `answer`.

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

## Not yet

Worktree isolation and merging from Review (F-ORC-20 to F-ORC-22), the independent verifier (F-ORC-31), schedules and triggers (F-ORC-40, F-ORC-41), splitting a plan into dependent tasks in one step (F-ORC-14).
