// index.js - the task board's UI module (docs/36): the board ("tasks:board"), a task ("task:T-12") and the scratch pad's
// pages ("scratch:<page>") as documents, the Tasks tool window, the status bar's item, the activity's badge, and the
// commands.

import { h, icon, replace } from "/ui-kit/dom.js";
import { isPhone, TaskActions } from "./actions.js";
import { BoardView } from "./boardview.js";
import { linkOfPath, linkOfTab } from "./links.js";
import { badgeOf, coalesced, queueStatus, storeOf } from "./model.js";
import { showNewTask } from "./newtask.js";
import { openPage, ScratchView } from "./scratch.js";
import { TaskListView } from "./tasklist.js";
import { TaskView } from "./taskview.js";

const BOARD = "tasks:board";

async function newTask(ied, start) {
	const id = await showNewTask(ied, start || {});
	if (id) ied.toast("Made " + id + ".", { action: { label: "Open", run: () => ied.tabs.open("task:" + id, { preview: false }) } });
	return id;
}

// What New Task About This... is about: the tab or the Solution Explorer's item its menu was opened on.
function aboutOf(ied, args) {
	const given = args || {};
	if (given.ref) return linkOfTab(given.ref, given.title);
	const path = given.path || ied.context.get("resourcePath");
	if (!path) return null;
	const kind = given.kind || ied.context.get("explorerItemKind");
	if (kind === "folder") return { kind: "folder", ref: path };
	if (kind !== "project") return linkOfPath(path);
	const parts = path.split("/");
	return { kind: "folder", ref: parts.length > 1 && parts[parts.length - 1].includes(".") ? parts.slice(0, -1).join("/") : path, title: given.project || undefined };
}

function badge(ied) {
	let stop = null;
	const follow = () => {
		if (stop) stop();
		stop = null;
		ied.activities.badge("ied.taskboard", null);
		const wsId = ied.workspace.wsId;
		if (!wsId) return;
		const store = storeOf(ied, wsId);
		const render = coalesced(() => ied.activities.badge("ied.taskboard", badgeOf(store.board)));
		const off = store.on(render);
		stop = () => {
			off();
			render.cancel();
		};
	};
	if (ied.workspace.on) ied.workspace.on(follow);
	follow();
}

export function activate(ied) {
	if (!document.querySelector("link[href='" + ied.plugin.base + "ui/tasks.css']")) document.head.append(h("link", { rel: "stylesheet", href: ied.plugin.base + "ui/tasks.css" }));
	ied.tabs.kind("tasks", { view: "TasksDocument", title: () => "Task Board", icon: () => "$(project)" });
	ied.tabs.kind("task", { view: "TaskDocument", title: (id) => id, icon: () => "$(tasklist)" });
	ied.tabs.kind("scratch", { view: "ScratchDocument", title: (page) => page, icon: () => "$(notebook)" });
	ied.commands.handle("ied.taskboard.show", () => ied.tabs.open(BOARD, { preview: false }));
	ied.commands.handle("ied.taskboard.new", (args) => newTask(ied, args));
	ied.commands.handle("ied.taskboard.newAbout", (args) => {
		const link = aboutOf(ied, args);
		return newTask(ied, { links: link ? [link] : [] });
	});
	ied.commands.handle("ied.taskboard.open", (args) => {
		if (args && args.id) ied.tabs.open("task:" + args.id, { preview: false });
	});
	ied.commands.handle("ied.taskboard.scratch", (args) => openPage(ied, args && args.page));
	ied.commands.handle("ied.taskboard.pause", () => {
		const store = storeOf(ied, ied.workspace.wsId);
		return new TaskActions(ied, store).pause(!store.board.queue.paused);
	});
	badge(ied);
}

export function TasksDocument(ctx) {
	const view = new BoardView(ctx, (start) => newTask(ctx.ied, start));
	// For the e2e checks and the browser's console: the view behind the tab.
	ctx.el.taskView = view;
	return { dispose: () => view.dispose(), focus: () => view.focus() };
}

export function TaskDocument(ctx) {
	const view = new TaskView(ctx, ctx.ref.slice("task:".length));
	ctx.el.taskView = view;
	return { dispose: () => view.dispose(), focus: () => view.focus(), visible: (shown) => { if (shown && view.task) view.renderAll(); } };
}

export function ScratchDocument(ctx) {
	const view = new ScratchView(ctx, ctx.ref.slice("scratch:".length));
	ctx.el.taskView = view;
	return { dispose: () => view.dispose(), focus: () => view.focus() };
}

let openedBoard = false;

export function TaskList(ctx) {
	const view = new TaskListView(ctx, (start) => newTask(ctx.ied, start));
	return {
		dispose: () => view.dispose(),
		// The activity's first showing has the board, not an empty well: once, so that closing it is respected.
		visible: (shown) => {
			if (!shown || openedBoard || isPhone()) return;
			openedBoard = true;
			if (!ctx.ied.tabs.state().open.some((ref) => /^(tasks|task|scratch):/.test(ref))) ctx.ied.commands.run("ied.taskboard.show");
		},
	};
}

// The status bar's item: what the queue does, hidden while there is nothing to say.
export function TaskStatus(ctx) {
	const store = storeOf(ctx.ied, ctx.wsId);
	const render = coalesced(() => {
		const status = queueStatus(store.board);
		ctx.el.hidden = !status.text;
		ctx.el.title = "Task board: " + status.text + (store.board.queue.problem ? "\n" + store.board.queue.problem : "");
		if (status.text) replace(ctx.el, icon("project", status.attention ? "c-warn" : ""), h("span" + (status.attention ? ".c-warn" : ""), null, "Tasks: " + status.text));
	});
	ctx.el.hidden = true;
	const stop = store.on(render);
	return { dispose: () => {
		stop();
		render.cancel();
	} };
}
