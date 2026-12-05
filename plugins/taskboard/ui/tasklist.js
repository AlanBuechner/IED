// tasklist.js - the Tasks tool window (docs/36 "In the UI"): what needs the owner, what runs, the queue in order (dragged to
// reorder), what waits for review, the drafts (new tasks not created yet), the views and the scratch pad's pages. Typing
// in its field finds any task instead.

import { h, icon, replace } from "/ui-kit/dom.js";
import { keepDraft } from "/ui-kit/drafts.js";
import { showMenu, TaskActions } from "./actions.js";
import { beforeAt, coalesced, columnOfKind, draftsOf, matches, parseFilter, priorityOf, progressOf, queueStatus, shownColumn, storeOf, taskNumber, viewKindOf, viewsOf } from "./model.js";
import { startTask } from "./newtask.js";
import { deletePage, FIRST_PAGE, newPage, openPage, renamePage } from "./scratch.js";
import { deleteView, duplicateView, renameView, viewRef } from "./views.js";

const DRAG_TYPE = "application/x-ied-task";
const MOST_FOUND = 200;

// The window's sections: [{id, title, tasks}], an empty one left out. Pure, for the tests.
export function listSections(board) {
	const tasks = [...board.tasks.values()].filter((t) => !t.archived && !t.draft);
	const of = (ids) => ids.map((id) => board.tasks.get(id)).filter(Boolean);
	const needs = of(board.queue.running.filter((r) => r.state === "needs").map((r) => r.id));
	const running = of(board.queue.running.filter((r) => r.state !== "needs").map((r) => r.id));
	const queued = of(board.queue.order.map((q) => q.id));
	const reviewColumn = columnOfKind(board, "review");
	const review = tasks.filter((t) => shownColumn(board, t) === reviewColumn).sort((a, b) => a.rank - b.rank);
	return [
		{ id: "needs", title: "Needs You", tasks: needs },
		{ id: "running", title: "Running", tasks: running },
		{ id: "queue", title: board.queue.paused ? "Queue (paused)" : "Queue", tasks: queued },
		{ id: "review", title: "To Review", tasks: review },
		{ id: "drafts", title: "Drafts", tasks: draftsOf(board) },
	].filter((section) => section.tasks.length);
}

export class TaskListView {
	constructor(ctx) {
		this.ctx = ctx;
		this.ied = ctx.ied;
		this.store = storeOf(ctx.ied, ctx.wsId);
		this.actions = new TaskActions(ctx.ied, this.store);
		this.dragged = "";
		this.render = coalesced(() => this.draw());
		this.search = h("input.input-field.tk-list-search", { type: "search", placeholder: "Find a task", "aria-label": "Find a task", spellcheck: "false", on: { input: () => this.draw() } });
		keepDraft(this.search, "taskboard.find");
		this.pauseButton = h("button.ib", { on: { click: () => this.actions.pause(!this.store.board.queue.paused) } });
		this.list = h("div.tk-list");
		ctx.el.classList.add("tk-list-window");
		replace(ctx.el,
			h("div.panel-tools", null, this.search,
				h("button.ib", { title: "New task (Ctrl+Alt+K)", "aria-label": "New task", on: { click: () => startTask(this.ied, {}) } }, icon("add")),
				this.pauseButton,
				h("button.ib", { title: "The board", "aria-label": "The board", on: { click: () => this.ied.commands.run("ied.taskboard.show") } }, icon("project"))),
			h("div.scroll", null, this.list));
		this.stop = this.store.on(() => this.render());
		this.draw();
	}

	dispose() {
		this.stop();
		this.render.cancel();
	}

	draw() {
		const board = this.store.board;
		const paused = board.queue.paused;
		replace(this.pauseButton, icon(paused ? "play" : "debug-pause"));
		this.pauseButton.title = paused ? "Resume the queue" : "Pause the queue (what runs goes on)";
		this.pauseButton.setAttribute("aria-label", this.pauseButton.title);
		if (this.dragged) return;
		if (!board.loaded) return replace(this.list, h("div.muted.tk-list-empty", null, "Loading..."));
		const query = this.search.value.trim();
		if (query) return this.drawFound(query);
		const sections = listSections(board);
		const working = sections.filter((s) => s.id !== "drafts");
		const drafts = sections.filter((s) => s.id === "drafts");
		const status = queueStatus(board);
		const sectionEl = (section) => h("section.tk-list-section", null, h("div.tk-list-head", null, h("span", null, section.title), h("span.tk-count", null, String(section.tasks.length))),
			section.tasks.map((task, index) => this.row(task, section, index)));
		replace(this.list,
			board.queue.problem ? h("div.tk-list-problem.c-warn", null, icon("warning"), board.queue.problem) : null,
			working.map(sectionEl),
			working.length ? null : h("div.muted.tk-list-empty", null, status.text || "Nothing is queued. Mark a task ready on the board and the AI does it here, in order."),
			drafts.map(sectionEl),
			h("section.tk-list-section", null,
				h("div.tk-list-head", null, h("span", null, "Views"), h("span.grow"), h("button.ib", { title: "New view", "aria-label": "New view", on: { click: () => this.ied.commands.run("ied.taskboard.newView") } }, icon("add"))),
				viewsOf(board).map((view) => this.viewRow(view))),
			h("section.tk-list-section", null,
				h("div.tk-list-head", null, h("span", null, "Scratch Pad"), h("span.grow"), h("button.ib", { title: "New page", "aria-label": "New page", on: { click: () => newPage(this.ied) } }, icon("add"))),
				(board.pages.length ? board.pages : [FIRST_PAGE]).map((page) => this.pageRow(page))));
	}

	drawFound(query) {
		const board = this.store.board;
		const filter = parseFilter(query);
		const found = [...board.tasks.values()].filter((t) => !t.draft && matches(t, filter)).sort((a, b) => taskNumber(b.id) - taskNumber(a.id)).slice(0, MOST_FOUND);
		replace(this.list, found.length ? found.map((task) => this.row(task, { id: "found" }, 0)) : h("div.muted.tk-list-empty", null, "No task matches."));
	}

	row(task, section, index) {
		const board = this.store.board;
		const progress = progressOf(board, task.id);
		const queue = section.id === "queue";
		const draft = section.id === "drafts";
		const priority = priorityOf(task.priority);
		const el = h("div.row.tk-row", {
			tabindex: "0", role: "button", title: task.id + " " + task.title + (progress ? "\n" + progress.text : ""), draggable: queue ? "true" : null, dataset: { id: task.id },
			on: {
				click: () => this.actions.open(task.id),
				keydown: (event) => {
					if (event.target !== el || (event.key !== "Enter" && event.key !== " ")) return;
					event.preventDefault();
					this.actions.open(task.id);
				},
				contextmenu: (event) => {
					event.preventDefault();
					this.actions.menu(task.id, event, { el });
				},
				dragstart: (event) => {
					event.dataTransfer.setData(DRAG_TYPE, task.id);
					event.dataTransfer.effectAllowed = "move";
					this.dragged = task.id;
				},
				dragend: () => this.dragEnded(),
				dragover: (event) => {
					if (!queue || !this.dragged) return;
					event.preventDefault();
					this.mark(el, after(event, el));
				},
				drop: (event) => {
					if (!queue || !this.dragged) return;
					event.preventDefault();
					const id = this.dragged;
					const before = beforeAt(section.tasks, index + (after(event, el) ? 1 : 0), id);
					this.dragEnded();
					this.actions.ready(id, before);
				},
			},
		},
		progress && !queue ? icon(progress.icon, (progress.spin ? "spin " : "") + progress.tone) : queue ? h("span.tk-queue-number", null, String(index + 1)) : draft ? icon("edit", "muted") : icon(section.id === "review" ? "eye" : "circle-outline", section.id === "review" ? "c-unsaved" : "muted"),
		h("span.tk-id", null, task.id), h("span.name" + (task.title ? "" : ".muted"), null, task.title || "(no title)"),
		priority.id === "urgent" || priority.id === "high" ? icon(priority.icon, priority.tone) : null,
		h("span.meta", null, section.id === "found" ? shownColumn(board, task).title : queue && progress && progress.tone === "muted" ? "waits" : ""),
		section.id === "review" ? h("button.ib", { title: "Accept", "aria-label": "Accept " + task.id, on: { click: (event) => {
			event.stopPropagation();
			this.actions.accept(task.id);
		} } }, icon("check")) : null,
		h("button.ib.tk-row-menu", { title: "Task menu", "aria-label": task.id + " menu", on: { click: (event) => {
			event.stopPropagation();
			this.actions.menu(task.id, event.currentTarget, { el });
		} } }, icon("ellipsis")));
		return el;
	}

	viewRow(view) {
		const kind = viewKindOf(view.kind);
		const open = () => this.ied.tabs.open(viewRef(view.id), { preview: false });
		const several = viewsOf(this.store.board).length > 1;
		const menu = (at) => showMenu([
			{ label: "Open", icon: kind.icon, run: open },
			{ label: "Rename...", icon: "edit", run: () => renameView(this.store, view) },
			{ label: "Duplicate", icon: "copy", run: () => duplicateView(this.ied, this.store, view) },
			{ label: "Delete...", icon: "trash", enabled: several, run: () => deleteView(this.ied, this.store, view) },
		], at);
		return h("div.row.tk-row", { tabindex: "0", role: "button", title: view.name + (view.filter ? "\nShows only: " + view.filter : ""), dataset: { view: view.id }, on: {
			click: open,
			keydown: (event) => {
				if (event.key === "Enter") open();
			},
			contextmenu: (event) => {
				event.preventDefault();
				menu(event);
			},
		} }, icon(kind.icon), h("span.name", null, view.name), h("span.meta", null, kind.label), h("button.ib.tk-row-menu", { title: "View menu", "aria-label": view.name + " menu", on: { click: (event) => {
			event.stopPropagation();
			menu(event.currentTarget);
		} } }, icon("ellipsis")));
	}

	pageRow(page) {
		const menu = (at) => showMenu([
			{ label: "Open", icon: "notebook", run: () => openPage(this.ied, page) },
			{ label: "Rename...", icon: "edit", enabled: this.store.board.pages.includes(page), run: () => renamePage(this.ied, page) },
			{ label: "Delete", icon: "trash", enabled: this.store.board.pages.includes(page), run: () => deletePage(this.ied, page) },
		], at);
		return h("div.row.tk-row", { tabindex: "0", role: "button", on: {
			click: () => openPage(this.ied, page),
			keydown: (event) => {
				if (event.key === "Enter") openPage(this.ied, page);
			},
			contextmenu: (event) => {
				event.preventDefault();
				menu(event);
			},
		} }, icon("notebook"), h("span.name", null, page), h("span.meta"), h("button.ib.tk-row-menu", { title: "Page menu", "aria-label": page + " menu", on: { click: (event) => {
			event.stopPropagation();
			menu(event.currentTarget);
		} } }, icon("ellipsis")));
	}

	mark(el, below) {
		this.unmark();
		el.classList.add(below ? "drop-after" : "drop-before");
	}

	unmark() {
		for (const el of this.list.querySelectorAll(".drop-after, .drop-before")) el.classList.remove("drop-after", "drop-before");
	}

	dragEnded() {
		this.dragged = "";
		this.unmark();
		this.render();
	}
}

function after(event, el) {
	const box = el.getBoundingClientRect();
	return event.clientY > box.top + box.height / 2;
}
