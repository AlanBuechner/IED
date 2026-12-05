// views.js - what every view of the tasks shares (docs/36 "In the UI"): a Board, a List or a Calendar is a tab
// "tasks:<view id>" whose toolbar starts with its view menu (the other views, New View..., Rename, Duplicate, Delete),
// New Task and the filter saved with the view. New View asks for the kind, a name and a filter.

import { h, icon, replace } from "/ui-kit/dom.js";
import { confirmDialog, promptDialog } from "/ui-kit/dialog.js";
import { keepDraft } from "/ui-kit/drafts.js";
import { isPhone, showMenu, TaskActions } from "./actions.js";
import { startTask } from "./newtask.js";
import { coalesced, draftsOf, freeViewName, newViewId, parseFilter, storeOf, VIEW_KINDS, viewKindOf, viewOf, viewsOf } from "./model.js";

const FILTER_SAVE_MS = 500;
const FILTER_HINT = "Filter: words, label:ui, priority:high, is:overdue";

export const viewRef = (id) => "tasks:" + id;

// The tab of view `id`: focused when it is open, else in place of `from` (a phone's pane, or the view menu's own tab).
export function showView(ied, id, from) {
	const ref = viewRef(id);
	if (ied.tabs.state().open.includes(ref) || !from || from === ref) return ied.tabs.open(ref, { preview: false });
	return ied.tabs.replace(from, ref);
}

// New View: the kind, a name and a filter; the new view's tab opens. `kind` is picked first when given.
export function newViewDialog(ied, store, { kind = "list", filter = "" } = {}) {
	return new Promise((resolve) => {
		const previous = document.activeElement;
		const views = viewsOf(store.board);
		let chosen = kind;
		let named = false;      // the name was typed: a change of kind leaves it
		const finish = (id) => {
			veil.remove();
			if (previous && previous.isConnected) previous.focus({ preventScroll: true });
			resolve(id);
		};
		const name = h("input.input-field", { type: "text", "aria-label": "Name", spellcheck: "false", on: { input: () => {
			named = true;
		} } });
		const filterField = h("input.input-field", { type: "text", "aria-label": "Filter", placeholder: FILTER_HINT + " (empty: every task)", spellcheck: "false", value: filter });
		const problem = h("div.dialog-problem.c-error");
		const kinds = h("div.tk-kinds", { role: "radiogroup", "aria-label": "Kind of view" });
		const showKinds = () => {
			replace(kinds, VIEW_KINDS.map((k) => h("button.tk-kind" + (k.id === chosen ? ".chosen" : ""), {
				role: "radio", "aria-checked": k.id === chosen ? "true" : "false", dataset: { kind: k.id },
				on: { click: () => {
					chosen = k.id;
					if (!named) name.value = freeViewName(views, k.label);
					showKinds();
				} },
			}, icon(k.icon), h("span.tk-kind-name", null, k.label), h("span.tk-kind-text.muted", null, k.text))));
		};
		const make = async () => {
			const text = name.value.trim();
			if (!text) {
				problem.textContent = "Give the view a name.";
				return name.focus();
			}
			const id = newViewId(views);
			try {
				await store.call("view", { id, set: { name: text, kind: chosen, filter: filterField.value.trim() } });
			}
			catch (e) {
				problem.textContent = e.message;
				return null;
			}
			kept.forEach((draft) => draft.clear());
			finish(id);
			return ied.tabs.open(viewRef(id), { preview: false });
		};
		const box = h("div.popup.dialog.tk-new-view" + (isPhone() ? ".sheet" : ""), {
			role: "dialog", "aria-modal": "true", "aria-label": "New View",
			on: { keydown: (event) => {
				event.stopPropagation();
				if (event.key === "Escape") finish(null);
				else if (event.key === "Enter" && event.target.tagName === "INPUT") make();
				else return;
				event.preventDefault();
			} },
		}, h("div.dialog-title", null, "New View"), kinds,
		h("label.tk-dialog-field", null, h("span", null, "Name"), name),
		h("label.tk-dialog-field", null, h("span", null, "Show only"), filterField), problem,
		h("div.dialog-buttons", null, h("button.btn", { on: { click: () => finish(null) } }, "Cancel"), h("span.grow"), h("button.btn.primary", { on: { click: make } }, "Create")));
		const veil = h("div.dialog-veil", { on: { mousedown: (event) => event.target === veil && finish(null) } }, box);
		name.value = freeViewName(views, viewKindOf(chosen).label);
		// What is typed is kept until the view is made (docs/15 "Never lose input"); a kept name counts as typed.
		const atEnd = (text) => name.setSelectionRange(text.length, text.length);
		const kept = [keepDraft(name, "taskboard.newView.name", { restored: atEnd }), keepDraft(filterField, "taskboard.newView.filter")];
		showKinds();
		document.body.append(veil);
		name.focus();
		name.select();
	});
}

function nameTaken(store, text, id) {
	return viewsOf(store.board).some((v) => v.id !== id && v.name.toLowerCase() === text.toLowerCase()) ? "There is a view called that already." : "";
}

export async function renameView(store, view) {
	const name = await promptDialog({ title: "Rename View", value: view.name, confirm: "Rename", check: (text) => nameTaken(store, text, view.id) });
	if (name && name !== view.name) await store.attempt("view", { id: view.id, set: { name } });
}

export async function duplicateView(ied, store, view) {
	const views = viewsOf(store.board);
	const id = newViewId(views);
	const set = { name: freeViewName(views, view.name + " copy"), kind: view.kind, filter: view.filter || "", sort: view.sort || "", group: view.group || "" };
	if (await store.attempt("view", { id, set, before: views[views.indexOf(view) + 1] ? views[views.indexOf(view) + 1].id : "" })) ied.tabs.open(viewRef(id), { preview: false });
}

// Deletes a view after asking; its tab shows another view (or closes, when another one is open already).
export async function deleteView(ied, store, view) {
	const views = viewsOf(store.board);
	if (views.length < 2) return;
	if (!(await confirmDialog({ title: "Delete the view '" + view.name + "'", message: "Its tasks stay: only this way of looking at them goes.", confirm: "Delete", danger: true }))) return;
	if (!(await store.attempt("view", { id: view.id, remove: true }))) return;
	const ref = viewRef(view.id);
	const other = views.find((v) => v.id !== view.id);
	const open = ied.tabs.state().open;
	if (!open.includes(ref)) return;
	if (open.includes(viewRef(other.id))) ied.tabs.close(ref);
	else ied.tabs.replace(ref, viewRef(other.id));
}

// The rows of a view's menu: every view (this one checked), then what is done with this one. `more`: rows of the view's
// own after them (a phone's Sort and Group).
export function viewRows(ied, store, view, from, more = []) {
	const views = viewsOf(store.board);
	return [
		...views.map((v) => ({ label: v.name, icon: v.id === (view && view.id) ? "check" : viewKindOf(v.kind).icon, run: () => showView(ied, v.id, from) })),
		{},
		{ label: "New View...", icon: "add", run: () => newViewDialog(ied, store, { kind: view ? view.kind : "list" }) },
		...(view ? [
			{ label: "Rename View...", icon: "edit", run: () => renameView(store, view) },
			{ label: "Duplicate View", icon: "copy", run: () => duplicateView(ied, store, view) },
			{ label: "Delete View...", icon: "trash", enabled: views.length > 1, run: () => deleteView(ied, store, view) },
		] : []),
		...(more.length ? [{}, ...more] : []),
	];
}

// What the views share: the tab, the store, the toolbar's first part and the filter saved with the view. A view
// `draw()`s itself; `drawGone()` says its view was deleted.
export class ViewTab {
	constructor(ctx, viewId) {
		this.ctx = ctx;
		this.ied = ctx.ied;
		this.viewId = viewId;
		this.ref = ctx.ref || viewRef(viewId);
		this.store = storeOf(ctx.ied, ctx.wsId);
		this.actions = new TaskActions(ctx.ied, this.store);
		this.render = coalesced(() => this.redraw());
		this.typedFilter = null;      // typed and not saved yet
		this.saveTimer = null;
		this.menuButton = h("button.btn.tk-view-menu", { title: "Views", "aria-haspopup": "menu", on: { click: () => this.viewMenu(this.menuButton) } });
		this.filter = h("input.input-field.tk-filter", { type: "search", placeholder: FILTER_HINT, "aria-label": "Filter the tasks", spellcheck: "false", on: {
			input: () => {
				this.typedFilter = this.filter.value;
				clearTimeout(this.saveTimer);
				this.saveTimer = setTimeout(() => this.saveFilter(), FILTER_SAVE_MS);
				this.redraw();
			},
			blur: () => this.saveFilter(),
		} });
		this.newButton = h("button.btn.primary", { title: "New task (Ctrl+Alt+K)", on: { click: () => this.newTask({}) } }, icon("add"), h("span.lbl", null, "New Task"));
		this.gone = h("div.tk-view-gone", { hidden: true });
	}

	get view() {
		return viewOf(this.store.board, this.viewId);
	}

	// The tools every view starts with.
	headTools() {
		return [this.menuButton, this.newButton, this.filter];
	}

	follow() {
		this.stop = this.store.on(() => this.render());
		this.redraw();
	}

	dispose() {
		if (this.stop) this.stop();
		this.render.cancel();
		this.saveFilter();
	}

	newTask(start) {
		return startTask(this.ied, start, this.ref);
	}

	filterText() {
		return this.typedFilter !== null ? this.typedFilter : this.view ? this.view.filter || "" : "";
	}

	parsedFilter() {
		return parseFilter(this.filterText());
	}

	setFilter(text) {
		this.filter.value = text;
		this.typedFilter = text;
		this.saveFilter();
		this.redraw();
	}

	async saveFilter() {
		clearTimeout(this.saveTimer);
		const view = this.view;
		if (this.typedFilter === null || !view) return;
		const filter = this.typedFilter.trim();
		if (filter === (view.filter || "")) {
			this.typedFilter = null;
			return;
		}
		const answer = await this.store.attempt("view", { id: view.id, set: { filter } });
		// What was typed meanwhile is the next save's.
		if (answer && this.typedFilter !== null && this.typedFilter.trim() === filter) this.typedFilter = null;
	}

	// The view's own changes: `set` saved on the server (sort, group).
	change(set) {
		return this.store.attempt("view", { id: this.viewId, set });
	}

	viewMenu(at, more) {
		showMenu(viewRows(this.ied, this.store, this.view, this.ref, more || this.moreViewRows()), at);
	}

	// A view's own rows for its view menu (the List's Sort and Group on a phone).
	moreViewRows() {
		return [];
	}

	// The drafts (new tasks not created yet), for the end of a view's More menu: a phone has no Tasks window to list them.
	draftRows() {
		const drafts = draftsOf(this.store.board);
		if (!drafts.length) return [];
		return [{}, ...drafts.map((task) => ({ label: "Draft " + task.id + ": " + (task.title || "(no title)"), icon: "edit", run: () => this.actions.open(task.id, { from: this.ref }) }))];
	}

	redraw() {
		const board = this.store.board;
		const view = this.view;
		if (board.loaded && !view) return this.drawGone();
		this.gone.hidden = true;
		const kind = viewKindOf(view ? view.kind : "board");
		replace(this.menuButton, icon(kind.icon), h("span.ellip", null, view ? view.name : kind.label), icon("chevron-down", "tk-chevron"));
		if (view && this.ctx.tab) {
			if (this.shownName !== view.name) this.ctx.tab.setTitle(view.name);
			if (this.shownKind !== view.kind) this.ctx.tab.setIcon("$(" + kind.icon + ")");
			this.shownName = view.name;
			this.shownKind = view.kind;
		}
		if (document.activeElement !== this.filter && this.typedFilter === null && this.filter.value !== (view ? view.filter || "" : "")) this.filter.value = view ? view.filter || "" : "";
		return this.draw();
	}

	drawGone() {
		const first = viewsOf(this.store.board)[0];
		this.gone.hidden = false;
		replace(this.gone, h("div.muted", null, "This view was deleted."), first ? h("button.btn", { on: { click: () => showView(this.ied, first.id, this.ref) } }, "Open " + first.name) : null);
		if (this.el) replace(this.ctx.el, this.gone);
	}
}
