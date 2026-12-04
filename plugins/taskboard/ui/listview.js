// listview.js - a List view (docs/36 "In the UI"): a table, a row per task - id, title and labels, column, priority, due
// date, checklist, model, when it changed. A header's click sorts by it (again: the other way); the sort and the grouping
// are saved with the view. A row opens the task beside the list, its menu is a card's, the arrows walk the rows. A phone
// shows each row as two lines and puts Sort and Group in the view menu.

import { h, icon, replace } from "/ui-kit/dom.js";
import { isPhone, showMenu } from "./actions.js";
import { labelChip } from "./boardview.js";
import { agoText, dueState, dueText, GROUPS, groupTasks, isFiltering, priorityOf, progressOf, shownColumn, sortTasks, SORTS, tasksOf } from "./model.js";
import { ViewTab } from "./views.js";

// The table's columns: what a header says and the sort its click sets.
const FIELDS = [
	{ id: "id", label: "ID", sort: "id" },
	{ id: "title", label: "Title", sort: "title" },
	{ id: "column", label: "Column", sort: "column" },
	{ id: "priority", label: "Priority", sort: "priority" },
	{ id: "due", label: "Due", sort: "due" },
	{ id: "checks", label: "Checklist", sort: "" },
	{ id: "model", label: "Model", sort: "" },
	{ id: "updated", label: "Changed", sort: "updated" },
];

export class ListView extends ViewTab {
	constructor(ctx, viewId) {
		super(ctx, viewId);
		this.archived = false;
		this.folded = new Set();      // the groups shown closed
		this.adding = false;
		this.group = h("select.input-field.tk-group", { "aria-label": "Group by", title: "Group the rows", on: { change: () => {
			this.group.blur();
			this.change({ group: this.group.value });
		} } }, GROUPS.map((g) => h("option", { value: g.id }, g.id ? "Group: " + g.label : "No groups")));
		this.count = h("span.tk-status.muted");
		this.body = h("div.tk-table", { role: "grid", "aria-label": "Tasks" });
		this.el = h("div.tk-list-view", null,
			h("div.tk-toolbar", null, ...this.headTools(), h("span.grow"), this.count, this.group,
				h("button.ib", { title: "More", "aria-label": "More", on: { click: (event) => this.more(event.currentTarget) } }, icon("ellipsis"))),
			h("div.tk-table-scroll", null, this.body));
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
		const row = this.body.querySelector(".tk-trow");
		(row || this.filter).focus({ preventScroll: true });
	}

	get sort() {
		return this.view ? this.view.sort || "" : "";
	}

	// Sort by `field`; again: the other way.
	sortBy(field) {
		const now = this.sort;
		this.change({ sort: now === field ? "-" + field : now === "-" + field ? "" : field });
	}

	moreViewRows() {
		if (!isPhone()) return [];
		const sort = this.sort;
		return [
			...SORTS.map((s) => ({ label: "Sort: " + s.label, icon: sort.replace(/^-/, "") === s.id ? (sort.startsWith("-") ? "arrow-down" : "arrow-up") : "", run: () => (s.id ? this.sortBy(s.id) : this.change({ sort: "" })) })),
			{},
			...GROUPS.map((g) => ({ label: g.id ? "Group: " + g.label : "No Groups", icon: (this.view && this.view.group || "") === g.id ? "check" : "", run: () => this.change({ group: g.id }) })),
		];
	}

	more(at) {
		showMenu([
			{ label: this.archived ? "Hide Archived Tasks" : "Show Archived Tasks", icon: "archive", run: () => {
				this.archived = !this.archived;
				this.redraw();
			} },
			{ label: "Scratch Pad", icon: "notebook", run: () => this.ied.commands.run("ied.taskboard.scratch") },
			...this.draftRows(),
		], at);
	}

	draw() {
		const board = this.store.board;
		if (this.ctx.el.firstChild !== this.el) replace(this.ctx.el, this.el);
		if (!board.loaded) return replace(this.body, h("div.tk-empty.muted", null, "Loading the tasks..."));
		const view = this.view;
		const phone = isPhone();
		this.group.value = view.group || "";
		this.group.hidden = phone;
		const filter = this.parsedFilter();
		const tasks = sortTasks(board, tasksOf(board, filter, this.archived), view.sort || "");
		const groups = groupTasks(board, tasks, view.group || "");
		this.count.textContent = tasks.length === 1 ? "1 task" : tasks.length + " tasks";
		const focused = document.activeElement && this.body.contains(document.activeElement) && document.activeElement.closest(".tk-trow");
		const focusedId = focused ? focused.dataset.id : "";
		const typing = this.body.querySelector(".tk-tquick input");
		const typed = typing ? typing.value : "";
		const typingNow = typing && document.activeElement === typing;
		this.body.classList.toggle("phone", phone);
		replace(this.body,
			phone ? null : this.headRow(),
			tasks.length ? groups.map((group) => this.groupEl(group)) : h("div.tk-empty.muted", null, isFiltering(filter) ? "No task matches the filter." : "No tasks yet: New Task adds one."),
			this.quickAdd(typed));
		if (focusedId) {
			const again = this.body.querySelector(".tk-trow[data-id='" + CSS.escape(focusedId) + "']");
			if (again) again.focus({ preventScroll: true });
		}
		if (typingNow) {
			const field = this.body.querySelector(".tk-tquick input");
			if (field) field.focus({ preventScroll: true });
		}
	}

	headRow() {
		const sort = this.sort;
		return h("div.tk-thead", { role: "row" }, FIELDS.map((field) => {
			const on = sort.replace(/^-/, "") === field.sort && field.sort;
			return field.sort
				? h("button.tk-th" + (on ? ".sorted" : ""), { role: "columnheader", dataset: { field: field.id }, "aria-sort": on ? (sort.startsWith("-") ? "descending" : "ascending") : "none", title: "Sort by " + field.label.toLowerCase(), on: { click: () => this.sortBy(field.sort) } },
					h("span", null, field.label), on ? icon(sort.startsWith("-") ? "arrow-down" : "arrow-up") : null)
				: h("div.tk-th", { role: "columnheader", dataset: { field: field.id } }, field.label);
		}));
	}

	groupEl(group) {
		const rows = group.tasks.map((task) => this.row(task));
		if (!group.title) return rows;
		const folded = this.folded.has(group.id);
		return [h("button.tk-tgroup", { "aria-expanded": folded ? "false" : "true", on: { click: () => {
			if (folded) this.folded.delete(group.id);
			else this.folded.add(group.id);
			this.redraw();
		} } }, icon(folded ? "chevron-right" : "chevron-down"), h("span.name", null, group.title), h("span.tk-count", null, String(group.tasks.length))), folded ? [] : rows];
	}

	row(task) {
		const board = this.store.board;
		const column = shownColumn(board, task);
		const progress = progressOf(board, task.id);
		const priority = priorityOf(task.priority);
		const state = dueState(task.due);
		const finished = column.kind === "done" || column.kind === "review";
		const model = task.model ? this.actions.modelName(task.model, this.render) : "";
		const el = h("div.tk-trow" + (finished ? ".finished" : ""), {
			role: "row", tabindex: "0", dataset: { id: task.id }, "aria-label": task.id + " " + task.title + (progress ? ", " + progress.text : ""),
			on: {
				click: (event) => {
					if (!event.target.closest("button")) this.actions.open(task.id, { from: this.ref });
				},
				keydown: (event) => this.key(event, task, el),
				contextmenu: (event) => {
					event.preventDefault();
					this.actions.menu(task.id, event, { from: this.ref, el });
				},
			},
		});
		const dueCell = task.due ? h("span" + (state === "overdue" && !finished ? ".c-error" : state === "today" || state === "soon" ? ".c-warn" : ""), { title: state === "overdue" ? "Overdue" : "" }, dueText(task.due)) : h("span.muted", null, "-");
		const checks = task.checks ? h("span" + (task.checked === task.checks ? ".c-saved" : ""), null, task.checked + "/" + task.checks) : null;
		const title = h("span.tk-ttitle", null,
			progress ? icon(progress.icon, progress.tone + (progress.spin ? " spin" : "")) : null,
			h("span.ellip", { title: task.title }, task.title),
			(task.labels || []).map((label) => labelChip(label)));
		if (isPhone()) {
			replace(el, h("div.tk-trow-line", null, title),
				h("div.tk-trow-line.muted", null, h("span.tk-id", null, task.id), h("span.chip.tk-stage", null, column.title),
					priority.id !== "none" ? h("span." + priority.tone, null, icon(priority.icon), priority.label) : null,
					task.due ? h("span", null, icon("calendar"), dueCell) : null, checks ? h("span", null, icon("checklist"), checks) : null));
			return el;
		}
		replace(el,
			h("span.tk-td.tk-id", null, task.id),
			h("span.tk-td", null, title),
			h("span.tk-td", { title: progress ? progress.text : "" }, h("span.chip.tk-stage", null, column.title)),
			h("span.tk-td" + (priority.id === "none" ? ".muted" : "." + priority.tone), null, priority.id === "none" ? "-" : [icon(priority.icon), priority.label]),
			h("span.tk-td", null, dueCell),
			h("span.tk-td", null, checks || h("span.muted", null, "-")),
			h("span.tk-td.ellip" + (model ? ".c-ai" : ".muted"), { title: model ? "Runs on " + model : "The default model" }, model || "Default"),
			h("span.tk-td.muted", { title: task.updatedMs ? new Date(task.updatedMs).toLocaleString() : "" }, task.updatedMs ? agoText(task.updatedMs) : ""));
		return el;
	}

	key(event, task, el) {
		if (event.target !== el) return;
		const rows = [...this.body.querySelectorAll(".tk-trow")];
		const at = rows.indexOf(el);
		if (event.key === "ArrowDown" && rows[at + 1]) rows[at + 1].focus();
		else if (event.key === "ArrowUp" && rows[at - 1]) rows[at - 1].focus();
		else if (event.key === "Home" && rows.length) rows[0].focus();
		else if (event.key === "End" && rows.length) rows[rows.length - 1].focus();
		else if (event.key === "Enter") this.actions.open(task.id, { from: this.ref });
		else if (event.key === "Delete") this.actions.remove(task.id);
		else if ((event.key === "F10" && event.shiftKey) || event.key === "ContextMenu") this.actions.menu(task.id, el, { from: this.ref, el });
		else return;
		event.preventDefault();
	}

	// "Add a task" at the foot: one title after another, into the first open column.
	quickAdd(typed) {
		if (!this.adding) return h("button.tk-quick-open.tk-tquick-open", { on: { click: () => {
			this.adding = true;
			this.redraw();
			const field = this.body.querySelector(".tk-tquick input");
			if (field) field.focus();
		} } }, icon("add"), "Add a task");
		const close = () => {
			this.adding = false;
			this.redraw();
		};
		const field = h("input.input-field", { type: "text", placeholder: "What should be done (Enter adds it)", "aria-label": "Title of the new task", value: typed, on: {
			keydown: async (event) => {
				event.stopPropagation();
				if (event.key === "Escape") return close();
				if (event.key !== "Enter") return;
				event.preventDefault();
				const title = field.value.trim();
				if (!title) return;
				field.value = "";
				if (!(await this.store.attempt("create", { set: { title } }))) field.value = title;
			},
		} });
		return h("div.tk-tquick", null, icon("add"), field,
			h("button.btn.flat", { title: "Description, files, model and the rest", on: { click: () => {
				const title = field.value.trim();
				this.adding = false;
				this.newTask({ title });
			} } }, "More..."),
			h("button.btn.flat", { on: { click: close } }, "Close"));
	}
}
