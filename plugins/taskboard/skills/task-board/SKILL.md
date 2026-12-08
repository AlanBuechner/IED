---
name: task-board
description: "Writing and working on tasks of the owner's task board (ticket_*): what makes a task another model can carry out alone, splitting work, linking planning boards and files, and how to work on one from the queue."
---

# The task board

The board holds the owner's planned work as tasks `T-1`, `T-2`, ... in columns: Backlog (future work), To Do (planned), Ready (queued for the AI), In Progress, Review, Done. It is not your own task list (`tasks_set`), which is the steps of this chat.

The owner marks tasks ready. The queue then starts each one in a chat of its own, on the model the task names, with nothing but the task to go on.

## Writing a task

Write for a model that has never seen this chat.

- **Title**: what will be true when it is done. "Pause menu opens with Escape", not "Pause menu stuff".
- **Description**: what to change and why, where it is (paths, names), what must not change, and how to tell it works (the test to run, the screen to look at). Say what was already tried or decided.
- **Checklist**: the parts that can each be checked. Leave it out for a task of one part.
- **Links**: what the description talks about. A planning board (`board`), files and folders, the chat it came from (`chat`), other tasks, web pages. A link is better than a copy.
- **after**: the tasks that must be finished first. The queue passes a task over until they are.
- **Size**: what one model finishes in one go. Split what is larger, and join the parts with `after`.

Look at `ticket_list` before you make a task: if it is there, add to it with `ticket_update` or `ticket_comment`.

Do not set the model or mark tasks ready unless the owner asks.

## A task for a project this one uses

When a dependency needs a change - a bug in a linked engine, a package's API the program needs - do not work around it here: `project_message` files a task on that project's own board (its repository's `.ied/tasks`), written as above, for its owner or its agents. `project` is its name from `project_list` (a linked project, or a package clone with its own repository). Say in the description what you saw, how to reproduce it, and what this project needs; then tell the owner you filed it. Edit the dependency yourself only when the owner asks you to.

## Splitting a plan into tasks

1. Read the plan (a planning board: `board_view` and `board_read`; a scratch page: `.ied/tasks/scratch/<page>.md`).
2. Tell the owner the split in a list, with what depends on what.
3. Make the tasks in order, so `after` can name the earlier ones, each with a link to the plan.

## Working on a task from the queue

Your chat's first message is the task.

- Read what it links before you start.
- Tick each checklist entry when it is done (`ticket_update` with `check`), so the owner sees how far you are.
- Decide what you can. A question stops the queue until the owner answers it.
- `ticket_comment` for a decision the owner should know of later. `ticket_create` for work you notice that is not part of the task.
- Check that it works before you end. End with what you did, how you checked it, and what is left: the owner reads that in Review.
- Do not move the task. The queue does when your turn ends.
