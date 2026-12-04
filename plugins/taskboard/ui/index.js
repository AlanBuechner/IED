// index.js - the task board's UI module (docs/36): the views ("tasks:<view id>" - a Board, a List or a Calendar), a task
// ("task:T-12", a draft's too) and the scratch pad's pages ("scratch:<page>") as documents, the Tasks tool window, the
// status bar's item, the activity's badge, and the commands.

import { h, icon, replace } from "/ui-kit/dom.js";
import { isPhone, TaskActions } from "./actions.js";
import { BoardView } from "./boardview.js";
import { CalendarView } from "./calendarview.js";
import { linkOfPath, linkOfTab } from "./links.js";
import { ListView } from "./listview.js";
import { badgeOf, coalesced, DEFAULT_VIEWS, queueStatus, storeOf, viewKindOf, viewOf, viewsOf } from "./model.js";
import { startTask } from "./newtask.js";
import { openPage, ScratchView } from "./scratch.js";
import { TaskListView } from "./tasklist.js";
import { savedOf, TaskView } from "./taskview.js";
import { newViewDialog, viewRef } from "./views.js";

const VIEWS = { board: BoardView, list: ListView, calendar: CalendarView };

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

// The view a tab "tasks:<id>" shows, from the board when it is read, else from the views every board starts with.
function viewNamed(ied, id) {
	const board = ied.workspace.wsId ? storeOf(ied, ied.workspace.wsId).board : null;
	return (board && board.loaded ? viewOf(board, id) : null) || DEFAULT_VIEWS.find((v) => v.id === id) || null;
}

// The Task Board: the Board view, else the first view there is.
function showBoard(ied) {
	const store = storeOf(ied, ied.workspace.wsId);
	const views = viewsOf(store.board);
	const view = views.find((v) => v.id === "board") || views[0];
	return ied.tabs.open(viewRef(view ? view.id : "board"), { preview: false });
}

// A new task's page is the draft's: leaving it with nothing in it throws it away; with something in it, it is kept as a
// draft (the Tasks tool window and the views' More menus list it) and a toast can open it again. A desktop leaves a page
// by closing its tab; a phone has no tabs, so going back from it leaves it.
function followDrafts(ied) {
	const left = (ref, wsId) => {
		const id = ref.slice("task:".length);
		if (!wsId) return;
		const store = storeOf(ied, wsId);
		// A draft whose news has not come yet is asked about all the same: the server refuses a task on the board.
		const task = store.task(id);
		if (task && !task.draft) return;
		// After the page's own last save, which its closing sends.
		setTimeout(async () => {
			await savedOf(id);
			let answer = null;
			try {
				answer = await store.call("discard", { id, ifEmpty: true });
			}
			catch {
				return;      // gone already: Discard, or another window
			}
			if (answer && answer.gone === false) ied.toast("Kept " + id + " as a draft.", { action: { label: "Reopen", run: () => ied.tabs.open(ref, { preview: false }) } });
		}, 0);
	};
	ied.tabs.onClose("task", (ref) => {
		if (!isPhone()) left(ref, ied.workspace.wsId);
	});
	let open = new Set();
	let openIn = "";
	ied.tabs.onChange((state) => {
		const wsId = ied.workspace.wsId;
		const now = new Set((state.open || []).filter((ref) => ref.startsWith("task:")));
		if (isPhone() && wsId && wsId === openIn) for (const ref of open) if (!now.has(ref)) left(ref, wsId);
		open = now;
		openIn = wsId;
	});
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
	ied.tabs.kind("tasks", {
		view: "TasksDocument",
		title: (id) => (viewNamed(ied, id) || { name: "Tasks" }).name,
		icon: (id) => "$(" + viewKindOf((viewNamed(ied, id) || { kind: "board" }).kind).icon + ")",
	});
	ied.tabs.kind("task", { view: "TaskDocument", title: (id) => id, icon: () => "$(tasklist)" });
	ied.tabs.kind("scratch", { view: "ScratchDocument", title: (page) => page, icon: () => "$(notebook)" });
	ied.commands.handle("ied.taskboard.show", () => showBoard(ied));
	ied.commands.handle("ied.taskboard.new", (args) => startTask(ied, args || {}));
	ied.commands.handle("ied.taskboard.newAbout", (args) => {
		const link = aboutOf(ied, args);
		return startTask(ied, { links: link ? [link] : [] });
	});
	ied.commands.handle("ied.taskboard.newView", (args) => newViewDialog(ied, storeOf(ied, ied.workspace.wsId), args || {}));
	ied.commands.handle("ied.taskboard.open", (args) => {
		if (args && args.id) ied.tabs.open("task:" + args.id, { preview: false });
	});
	ied.commands.handle("ied.taskboard.scratch", (args) => openPage(ied, args && args.page));
	ied.commands.handle("ied.taskboard.pause", () => {
		const store = storeOf(ied, ied.workspace.wsId);
		return new TaskActions(ied, store).pause(!store.board.queue.paused);
	});
	followDrafts(ied);
	badge(ied);
}

// A view's tab: its kind is the view's, known once the board is read. A view that is not there (deleted) is a Board's
// tab, which says so.
export function TasksDocument(ctx) {
	const id = ctx.ref.slice("tasks:".length);
	const store = storeOf(ctx.ied, ctx.wsId);
	let view = null;
	let stop = null;
	let wantFocus = false;
	const make = () => {
		const known = viewOf(store.board, id);
		const Kind = VIEWS[known ? known.kind : "board"] || BoardView;
		view = new Kind(ctx, id);
		// For the e2e checks and the browser's console: the view behind the tab.
		ctx.el.taskView = view;
		if (wantFocus) view.focus();
	};
	if (store.board.loaded) make();
	else {
		replace(ctx.el, h("div.tk-empty.muted", null, "Loading the tasks..."));
		stop = store.on(() => {
			if (!store.board.loaded || view) return;
			stop();
			stop = null;
			make();
		});
	}
	return {
		dispose: () => {
			if (stop) stop();
			if (view) view.dispose();
		},
		focus: () => {
			if (view) view.focus();
			else wantFocus = true;
		},
	};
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
	const view = new TaskListView(ctx);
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
