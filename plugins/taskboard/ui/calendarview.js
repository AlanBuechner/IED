// calendarview.js - a Calendar view (docs/36 "In the UI"): a month, each task on the day it is due (an overdue one red, a
// finished one struck through). A task dragged to another day is due then; dragged to No due date it is due never, and
// one dragged from there gets the day. A day's "+" (or a double click on it) starts a new task due that day. A phone
// shows the month's days that have tasks, one under the other.

import { h, icon, replace } from "/ui-kit/dom.js";
import { isPhone, showMenu } from "./actions.js";
import { byDueDay, dayOf, dueText, isFiltering, monthDays, priorityOf, progressOf, shownColumn, tasksOf } from "./model.js";
import { ViewTab } from "./views.js";

const DRAG_TYPE = "application/x-ied-task";

export class CalendarView extends ViewTab {
	constructor(ctx, viewId) {
		super(ctx, viewId);
		const now = new Date();
		this.year = now.getFullYear();
		this.month = now.getMonth();
		this.dragged = "";
		this.title = h("span.tk-month");
		this.grid = h("div.tk-calendar");
		this.side = h("aside.tk-undated", { "aria-label": "No due date" });
		this.el = h("div.tk-calendar-view", null,
			h("div.tk-toolbar", null, ...this.headTools(), h("span.grow"),
				h("span.tk-month-nav", null,
					h("button.ib", { title: "The month before", "aria-label": "The month before", on: { click: () => this.step(-1) } }, icon("chevron-left")),
					this.title,
					h("button.ib", { title: "The month after", "aria-label": "The month after", on: { click: () => this.step(1) } }, icon("chevron-right")),
					h("button.btn", { title: "This month", on: { click: () => this.today() } }, "Today")),
				h("button.ib", { title: "More", "aria-label": "More", on: { click: (event) => this.more(event.currentTarget) } }, icon("ellipsis"))),
			h("div.tk-calendar-body", null, this.grid, this.side));
		this.dropZone(this.side, "");
		replace(ctx.el, this.el);
		this.media = window.matchMedia("(max-width: 719px)");
		this.onMedia = () => this.render();
		this.media.addEventListener("change", this.onMedia);
		this.follow();
	}

	dispose() {
		super.dispose();
		this.media.removeEventListener("change", this.onMedia);
	}

	focus() {
		const chip = this.grid.querySelector(".tk-chip-task");
		(chip || this.filter).focus({ preventScroll: true });
	}

	step(months) {
		const next = new Date(this.year, this.month + months, 1);
		this.year = next.getFullYear();
		this.month = next.getMonth();
		this.redraw();
	}

	today() {
		const now = new Date();
		this.year = now.getFullYear();
		this.month = now.getMonth();
		this.redraw();
	}

	more(at) {
		showMenu([
			{ label: "Scratch Pad", icon: "notebook", run: () => this.ied.commands.run("ied.taskboard.scratch") },
			...this.draftRows(),
		], at);
	}

	draw() {
		const board = this.store.board;
		if (this.ctx.el.firstChild !== this.el) replace(this.ctx.el, this.el);
		this.title.textContent = new Date(this.year, this.month, 1).toLocaleDateString(undefined, { month: "long", year: "numeric" });
		if (!board.loaded) return replace(this.grid, h("div.tk-empty.muted", null, "Loading the tasks..."));
		if (this.dragged) return;
		const filter = this.parsedFilter();
		const { days, none } = byDueDay(tasksOf(board, filter, false));
		const phone = isPhone();
		this.el.classList.toggle("phone", phone);
		if (phone) this.drawAgenda(days, none, filter);
		else this.drawMonth(days);
		replace(this.side, h("div.tk-undated-head", null, h("span.name", null, "No due date"), h("span.tk-count", null, String(none.length))),
			h("div.tk-undated-list", null, none.length ? none.map((task) => this.chip(task)) : h("div.muted.tk-hint", null, isFiltering(filter) ? "None that match." : "Every task has a date.")));
	}

	drawMonth(days) {
		const today = dayOf(new Date());
		const first = new Date(this.year, this.month, 1);
		const names = monthDays(this.year, this.month).slice(0, 7).map((day) => new Date(day + "T12:00:00").toLocaleDateString(undefined, { weekday: "short" }));
		replace(this.grid,
			names.map((name) => h("div.tk-weekday", null, name)),
			monthDays(this.year, this.month).map((day) => {
				const date = new Date(day + "T12:00:00");
				const tasks = days.get(day) || [];
				const cell = h("div.tk-day" + (date.getMonth() !== first.getMonth() ? ".other" : "") + (day === today ? ".today" : ""), {
					dataset: { day }, role: "group", "aria-label": date.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" }),
					on: { dblclick: (event) => {
						if (event.target === cell || event.target.classList.contains("tk-day-tasks")) this.newTask({ due: day });
					} },
				},
				h("div.tk-day-head", null, h("span.tk-day-number", null, String(date.getDate())), h("span.grow"),
					h("button.ib.tk-day-add", { title: "New task due " + dueText(day), "aria-label": "New task due " + dueText(day), on: { click: () => this.newTask({ due: day }) } }, icon("add"))),
				h("div.tk-day-tasks", null, tasks.map((task) => this.chip(task))));
				this.dropZone(cell, day);
				return cell;
			}));
	}

	drawAgenda(days, none, filter) {
		const today = dayOf(new Date());
		const month = String(this.year) + "-" + String(this.month + 1).padStart(2, "0");
		const shown = [...days.keys()].filter((day) => day.startsWith(month)).sort();
		replace(this.grid, shown.length ? shown.map((day) => h("section.tk-agenda-day" + (day === today ? ".today" : ""), { dataset: { day } },
			h("div.tk-day-head", null, h("span.name", null, new Date(day + "T12:00:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })), h("span.grow"),
				h("button.ib", { title: "New task due " + dueText(day), "aria-label": "New task due " + dueText(day), on: { click: () => this.newTask({ due: day }) } }, icon("add"))),
			days.get(day).map((task) => this.chip(task))))
			: h("div.tk-empty.muted", null, isFiltering(filter) ? "No task due this month matches the filter." : "No task is due this month."));
	}

	chip(task) {
		const board = this.store.board;
		const column = shownColumn(board, task);
		const finished = column.kind === "done" || column.kind === "review";
		const overdue = !finished && task.due && task.due < dayOf(new Date());
		const priority = priorityOf(task.priority);
		const progress = progressOf(board, task.id);
		const el = h("button.tk-chip-task" + (finished ? ".finished" : "") + (overdue ? ".overdue" : ""), {
			draggable: "true", dataset: { id: task.id },
			title: task.id + " " + task.title + "\n" + column.title + (task.due ? ", due " + dueText(task.due) : "") + (progress ? "\n" + progress.text : ""),
			on: {
				click: () => this.actions.open(task.id, { from: this.ref }),
				contextmenu: (event) => {
					event.preventDefault();
					this.actions.menu(task.id, event, { from: this.ref, el });
				},
				keydown: (event) => {
					if (event.key === "Delete") this.actions.remove(task.id);
					else if ((event.key === "F10" && event.shiftKey) || event.key === "ContextMenu") this.actions.menu(task.id, el, { from: this.ref, el });
					else return;
					event.preventDefault();
				},
				dragstart: (event) => {
					event.dataTransfer.setData(DRAG_TYPE, task.id);
					event.dataTransfer.setData("text/plain", task.id + " " + task.title);
					event.dataTransfer.effectAllowed = "move";
					this.dragged = task.id;
					el.classList.add("dragging");
				},
				dragend: () => this.dragEnded(),
			},
		},
		progress ? icon(progress.icon, progress.tone + (progress.spin ? " spin" : "")) : finished ? icon("pass", "c-saved") : priority.id !== "none" ? icon(priority.icon, priority.tone) : null,
		h("span.tk-id", null, task.id), h("span.ellip", null, task.title));
		return el;
	}

	// `el` takes a dragged task: it is due on `day` then ("" for never).
	dropZone(el, day) {
		el.addEventListener("dragover", (event) => {
			if (!this.dragged) return;
			event.preventDefault();
			event.dataTransfer.dropEffect = "move";
			el.classList.add("drop-here");
		});
		el.addEventListener("dragleave", (event) => {
			if (!el.contains(event.relatedTarget)) el.classList.remove("drop-here");
		});
		el.addEventListener("drop", (event) => {
			if (!this.dragged) return;
			event.preventDefault();
			const id = this.dragged;
			this.dragEnded();
			const task = this.store.task(id);
			if (task && (task.due || "") !== day) this.actions.update(id, { due: day });
		});
	}

	dragEnded() {
		this.dragged = "";
		for (const el of this.el.querySelectorAll(".drop-here, .dragging")) el.classList.remove("drop-here", "dragging");
		this.render();
	}
}
