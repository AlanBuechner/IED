// taskboard.test.js - the task board's pure parts (docs/36): which column a task shows in and the order there, the filter,
// dates and words, what a scratch pad selection becomes, the one change between two texts, links and page names.

import { test, assertEqual } from "./harness.js";
import { badgeOf, beforeAt, boardFrom, changeBetween, columnsOf, dueState, fileLook, fileUrl, foldEvent, labelColor, labelsOf, matches, modelText, offsetAt, parseFilter, positionAt, progressOf, queueStatus, sentence, shownColumn, sizeText, tasksFromLines, tookText } from "/plugins/ied.taskboard/ui/model.js";
import { cardFacts, columnId } from "/plugins/ied.taskboard/ui/boardview.js";
import { foldersOf, linkOfPath, linkOfTab, linkTitle } from "/plugins/ied.taskboard/ui/links.js";
import { besideLink, movedOffset, pageProblem } from "/plugins/ied.taskboard/ui/scratch.js";
import { pathLink, pathOfLink } from "/plugins/ied.taskboard/ui/prose.js";
import { nameOf, partsOf, stillTimes } from "/plugins/ied.taskboard/ui/upload.js";

const COLUMNS = [
	{ id: "backlog", title: "Backlog", kind: "open" }, { id: "todo", title: "To Do", kind: "open" }, { id: "ready", title: "Ready", kind: "ready" },
	{ id: "active", title: "In Progress", kind: "active" }, { id: "review", title: "Review", kind: "review" }, { id: "done", title: "Done", kind: "done" },
];

const task = (id, column, rank, more) => Object.assign({ id, title: id, column, rank, priority: "none", labels: [] }, more);

function board(tasks, queue) {
	return boardFrom({ columns: COLUMNS, tasks, queue: Object.assign({ paused: false, order: [], running: [] }, queue), pages: [] });
}

const shown = (b, filter, archived) => Object.fromEntries(columnsOf(b, filter, archived).map((c) => [c.column.id, c.tasks.map((t) => t.id).join(" ")]));

test("task board: a task shows where the queue has it, whatever its file says", () => {
	const b = board([task("T-1", "todo", 1), task("T-2", "backlog", 2), task("T-3", "gone", 3), task("T-4", "ready", 4)],
		{ order: [{ id: "T-2" }], running: [{ id: "T-1", chatId: "c1", state: "working", detail: "" }] });
	assertEqual(shownColumn(b, b.tasks.get("T-1")).id, "active", "it runs");
	assertEqual(shownColumn(b, b.tasks.get("T-2")).id, "ready", "it is queued");
	assertEqual(shownColumn(b, b.tasks.get("T-3")).id, "backlog", "a column that is gone");
	assertEqual(shownColumn(b, b.tasks.get("T-4")).id, "backlog", "Ready without a place in the queue");
});

test("task board: Ready is in the queue's order, the others by rank, the archived left out", () => {
	const b = board([task("T-1", "todo", 3), task("T-2", "todo", 1), task("T-3", "todo", 2, { archived: true }), task("T-4", "todo", 9), task("T-5", "todo", 8)], { order: [{ id: "T-4" }, { id: "T-5" }] });
	assertEqual(shown(b).todo, "T-2 T-1");
	assertEqual(shown(b).ready, "T-4 T-5");
	assertEqual(shown(b, null, true).todo, "T-2 T-3 T-1", "archived too");
	assertEqual(shown(b, parseFilter("t-2")).todo, "T-2");
});

test("task board: where a dropped card goes", () => {
	const tasks = [task("T-1"), task("T-2"), task("T-3")];
	assertEqual(beforeAt(tasks, 0, "T-9"), "T-1");
	assertEqual(beforeAt(tasks, 1, "T-2"), "T-3", "its own place is passed over");
	assertEqual(beforeAt(tasks, 3, "T-1"), "", "the end");
	assertEqual(beforeAt([], 0, "T-1"), "");
});

test("task board: the filter's words, labels, priorities and is:", () => {
	const t = task("T-7", "todo", 1, { title: "Pause menu", labels: ["ui", "Big Feature"], priority: "high", due: "2026-05-01" });
	const has = (text) => matches(t, parseFilter(text), "2026-06-01");
	assertEqual([has("pause"), has("menu pause"), has("t-7"), has("save")].join(), "true,true,true,false");
	assertEqual([has("label:ui"), has("label:big-feature"), has("label:engine"), has("priority:high menu"), has("priority:low")].join(), "true,true,false,true,false");
	assertEqual([has("is:overdue"), has("is:due"), has("is:archived")].join(), "true,true,false");
	assertEqual(has(""), true, "nothing filtered");
});

test("task board: labels, the most used first, each with its color", () => {
	const b = board([task("T-1", "todo", 1, { labels: ["ui", "bug"] }), task("T-2", "todo", 2, { labels: ["bug"] })]);
	assertEqual(labelsOf(b).join(), "bug,ui");
	assertEqual(labelColor("UI"), labelColor("ui"), "the same in any case");
	assertEqual(/^var\(--series-[1-8]\)$/.test(labelColor("anything")), true);
});

test("task board: due dates and how long it took", () => {
	assertEqual(["", "2026-01-01", "2026-01-10", "2026-01-12", "2026-01-20"].map((due) => dueState(due, "2026-01-10")).join(), ",overdue,today,soon,later");
	assertEqual([tookText(4000), tookText(5 * 60000), tookText(3 * 3600000)].join(), "under a minute,5 min,3.0 h");
});

test("task board: what is said of a task in the queue", () => {
	const b = board([task("T-1"), task("T-2"), task("T-3"), task("T-4")], {
		order: [{ id: "T-2", waits: ["T-1"] }, { id: "T-3" }], running: [{ id: "T-1", chatId: "c", state: "needs", detail: "approval" }],
	});
	assertEqual(progressOf(b, "T-1").text, "Needs your approval");
	assertEqual(progressOf(b, "T-1").needs, true);
	assertEqual(progressOf(b, "T-2").text, "#1, after T-1");
	assertEqual(progressOf(b, "T-3").text, "#2 in the queue");
	assertEqual(progressOf(b, "T-4"), null);
	b.queue.running[0].state = "working";
	assertEqual(progressOf(b, "T-1").text, "The AI is working");
});

test("task board: the queue in a line, and the badge", () => {
	const b = board([task("T-1", "todo", 1), task("T-2", "todo", 2), task("T-3", "review", 3)], { paused: true, order: [{ id: "T-2" }], running: [{ id: "T-1", state: "working", detail: "" }] });
	assertEqual(queueStatus(b).text, "1 running, 1 queued, 1 to review, paused");
	assertEqual(JSON.stringify(badgeOf(b)), JSON.stringify({ count: 1, tone: "info", title: "Tasks: 1 running, 1 queued, 1 to review, paused" }));
	assertEqual(badgeOf(board([task("T-1", "todo", 1)])), null, "nothing to see to");
	foldEvent(b, "queue", { running: [{ id: "T-1", state: "needs", detail: "answer" }], problem: "the model is gone" });
	assertEqual(badgeOf(b).tone, "warn");
	assertEqual(b.queue.problem, "The model is gone.");
});

test("task board: events of the topic", () => {
	const b = board([task("T-1", "todo", 1)]);
	assertEqual(foldEvent(b, "task", task("T-2", "todo", 2)), true);
	foldEvent(b, "task.gone", { id: "T-1" });
	assertEqual([...b.tasks.keys()].join(), "T-2");
	assertEqual(foldEvent(b, "something else", {}), false);
});

test("task board: what a card says", () => {
	const facts = cardFacts(task("T-1", "todo", 1, { priority: "urgent", checks: 3, checked: 3, files: 1, links: 2, model: "opus" }), () => "Opus");
	assertEqual(facts.map((f) => f.text).join(), "Urgent,3/3,1,2,Opus");
	assertEqual(facts[1].tone, "c-saved", "all of it is checked off");
});

test("task board: a column's id from its title", () => {
	assertEqual(columnId("Next Release", COLUMNS), "next-release");
	assertEqual(columnId("To Do!", COLUMNS.concat({ id: "to-do" })), "to-do-2");
	assertEqual(columnId("***", COLUMNS), "column");
});

test("task board: the scratch pad's lines as tasks", () => {
	const of = (text) => tasksFromLines(text.split("\n"), 4).map((t) => [t.title, t.checklist.join("+"), t.line].join("|"));
	assertEqual(of("- One\n\t- a\n\t- b\n- [ ] Two").join(), "One|a+b|4,Two||7");
	assertEqual(of("# Heading ##\n\nA plain line\n3. Third").join(), "Heading||4,A plain line||6,Third||7");
	assertEqual(of("- Done already (T-3)\n- New").join(), "New||5", "a line that is a task already is passed over");
	assertEqual(of("   \n").length, 0);
});

test("task board: the one change between two texts", () => {
	const change = (before, after) => JSON.stringify(changeBetween(before, after));
	assertEqual(change("same", "same"), "[]");
	assertEqual(change("ab\ncd", "ab\nXcd"), JSON.stringify([{ range: { start: { line: 1, col: 0 }, end: { line: 1, col: 0 } }, text: "X" }]));
	assertEqual(change("aaa", "aa"), JSON.stringify([{ range: { start: { line: 0, col: 2 }, end: { line: 0, col: 3 } }, text: "" }]), "repeats do not overlap");
	const text = "one\ntwo\n\nfour";
	for (const offset of [0, 3, 4, 8, 9, text.length]) assertEqual(offsetAt(text, positionAt(text, offset)), offset);
	assertEqual(offsetAt(text, { line: 0, col: 99 }), 3, "past a line's end");
});

test("task board: a cursor stays at its text when another device types", () => {
	const insert = (line, col, text) => [{ range: { start: { line, col }, end: { line, col } }, text }];
	assertEqual(movedOffset("one\ntwo", insert(0, 0, "ab"), 5), 7, "before it");
	assertEqual(movedOffset("one\ntwo", insert(1, 3, "ab"), 5), 5, "after it");
});

test("task board: the scratch pad's page names and links", () => {
	assertEqual(pageProblem("Ideas", ["Scratch Pad"]), "");
	assertEqual(pageProblem("ideas", ["Ideas"]) !== "", true, "taken in any case");
	assertEqual(pageProblem("Ideas", ["Ideas"], "Ideas"), "", "its own");
	assertEqual(pageProblem("a/b", []) !== "", true);
	assertEqual(pageProblem(".hidden", []) !== "", true);
	assertEqual(besideLink(".ied/tasks/scratch/files/a.png"), "files/a.png");
	assertEqual(besideLink("design/x.png"), "design/x.png");
});

test("task board: paths in Markdown links, there and back", () => {
	for (const path of ["src/a b (1).png", "docs/50%.md", "x/#1.md"]) assertEqual(pathOfLink(pathLink(path), ""), path);
	assertEqual(/[ ()]/.test(pathLink("a b (1).png")), false, "nothing that ends a link");
});

test("task board: links of paths and tabs", () => {
	assertEqual(JSON.stringify(linkOfPath("design/menus.iedboard")), JSON.stringify({ kind: "board", ref: "design/menus.iedboard", title: "menus" }));
	assertEqual(linkOfPath("src/a.c").kind, "file");
	assertEqual(linkOfTab("chat:c1", "Fix it").title, "Fix it");
	assertEqual(linkOfTab("chat:new", ""), null);
	assertEqual(linkOfTab("doc:file:///C:/x.txt", ""), null, "outside the workspace");
	assertEqual(linkOfTab("doc:src/a.c", "").ref, "src/a.c");
	assertEqual(linkTitle({ kind: "task", ref: "T-9" }, { task: () => ({ title: "Save games" }) }), "T-9 Save games");
	assertEqual(foldersOf(["src/ui/a.c", "src/b.c"], "ui").join(), "src/ui,src");
});

test("task board: files - their look, size, address, parts and stills", () => {
	assertEqual([fileLook({ mime: "image/png" }), fileLook({ name: "A.MP4" }), fileLook({ name: "a.ogg" }), fileLook({ name: "a.zip" })].join(), "image,video,audio,file");
	assertEqual([sizeText(12), sizeText(2048), sizeText(5 * 1024 * 1024)].join(), "12 B,2 KB,5.0 MB");
	assertEqual(fileUrl("w1", ".ied/a b#.png"), "/w/w1/files/.ied/a%20b%23.png");
	const parts = partsOf(70 * 1024 * 1024);
	assertEqual(parts.length, 3, "32 MiB each");
	assertEqual(stillTimes(0).length <= 1, true, "a video of no known length");
	const times = stillTimes(60);
	assertEqual(times.every((t, i) => t >= 0 && t < 60 && (!i || t > times[i - 1])), true, "in order, inside it");
	assertEqual(nameOf(new File(["x"], "mock.png")), "mock.png");
	assertEqual(/^pasted-\d{8}-\d{6}\.png$/.test(nameOf(new File(["x"], "image.png", { type: "image/png" }))), true, "a pasted picture has a name of its own");
});

test("task board: sentences and the model button's words", () => {
	assertEqual(sentence("no such model"), "No such model.");
	assertEqual(sentence("T-3 is running"), "T-3 is running.");
	assertEqual(modelText("", { model: "Opus 5.5", effort: "High" }), "Default: Opus 5.5, High");
	assertEqual(modelText("opus", { model: "Opus 5.5", effort: "Default" }), "Opus 5.5");
});
