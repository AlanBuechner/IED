// actions.js - what can be done with a task from anywhere it is shown (docs/36 "In the UI"): the views' cards and rows, the
// Tasks tool window's rows and the task's own page share one menu and one set of calls.

import { h } from "/ui-kit/dom.js";
import { MenuHost } from "/ui-kit/menu.js";
import { confirmDialog } from "/ui-kit/dialog.js";
import { forgetDraft, keepDraft } from "/ui-kit/drafts.js";
import { columnOfKind, modeOf, MODES, PRIORITIES, progressOf, queueIndex, runOf, sentence, shownColumn } from "./model.js";

const PHONE = "(max-width: 719px)";
const TASK_SHARE = 0.45;
const menus = new MenuHost();
const modelNames = new Map();

export const isPhone = () => window.matchMedia(PHONE).matches;

// A question answered with a text of several lines: the text, trimmed, or null. Ctrl+Enter answers. With `draft` (a
// key, /ui-kit/drafts.js) what is typed is kept, a cancelled or lost dialog asked again having it back, until the
// caller has used the answer and calls forgetDraft(draft).
export function textDialog({ title, message = "", value = "", placeholder = "", confirm = "OK", optional = false, draft = "" }) {
	return new Promise((resolve) => {
		const previous = document.activeElement;
		const finish = (answer) => {
			veil.remove();
			if (previous && previous.isConnected) previous.focus({ preventScroll: true });
			resolve(answer);
		};
		const field = h("textarea.input-field.tk-dialog-text", { placeholder, "aria-label": title, rows: "5" });
		field.value = value;
		if (draft) keepDraft(field, draft, { restored: (text) => field.setSelectionRange(text.length, text.length) });
		const answer = () => {
			const text = field.value.trim();
			if (text || optional) finish(text);
			else field.focus();
		};
		const box = h("div.popup.dialog" + (isPhone() ? ".sheet" : ""), {
			role: "dialog", "aria-modal": "true", "aria-label": title,
			on: { keydown: (event) => {
				event.stopPropagation();
				if (event.key === "Escape") finish(null);
				else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) answer();
				else return;
				event.preventDefault();
			} },
		}, h("div.dialog-title", null, title), message ? h("div.dialog-message", null, message) : null, field,
		h("div.dialog-buttons", null, h("button.btn.primary", { on: { click: answer } }, confirm), h("button.btn", { on: { click: () => finish(null) } }, "Cancel")));
		const veil = h("div.dialog-veil", { on: { mousedown: (event) => event.target === veil && finish(null) } }, box);
		document.body.append(veil);
		field.focus();
	});
}

export class TaskActions {
	constructor(ied, store) {
		this.ied = ied;
		this.store = store;
	}

	get board() {
		return this.store.board;
	}

	// The task's page: beside the view it is opened `from` (a view's tab) - in place of the task shown there, so one page
	// follows the cards, unless that one is a draft - else as a tab.
	open(id, { from = "" } = {}) {
		const ref = "task:" + id;
		const state = this.ied.tabs.state();
		if (!from || isPhone() || state.open.includes(ref) || !state.open.includes(from)) return this.ied.tabs.open(ref, { preview: false });
		const home = (state.groups || []).find((g) => (g.tabs || []).includes(from));
		const beside = (state.groups || []).find((g) => g !== home && home && g.activity === home.activity && /^task:/.test(g.active || ""));
		if (beside && !this.isDraft(beside.active.slice("task:".length))) return this.ied.tabs.replace(beside.active, ref);
		return this.ied.tabs.openBeside(from, ref, { size: TASK_SHARE });
	}

	isDraft(id) {
		const task = this.store.task(id);
		return !!(task && task.draft);
	}

	// A draft goes on the board (`ready`: and in the queue): the task's whole state, or null (said in a toast).
	publish(id, ready) {
		return this.store.attempt("publish", { id, ready: !!ready });
	}

	// A draft thrown away: a blank one is gone, another goes to the trash, with Undo.
	async discard(id) {
		const answer = await this.store.attempt("discard", { id });
		if (!answer) return false;
		const ref = "task:" + id;
		if (this.ied.tabs.state().open.includes(ref)) this.ied.tabs.close(ref);
		if (answer.trash && answer.trash.length) this.ied.toast("Discarded the draft " + id + ".", { action: { label: "Undo", run: () => this.restore(answer.trash, id) } });
		return true;
	}

	openChat(chatId) {
		if (chatId) this.ied.tabs.open("chat:" + chatId, { preview: false });
	}

	move(id, column, before) {
		return this.store.attempt("move", { id, column, before: before || "" });
	}

	toKind(id, kind, before) {
		const column = columnOfKind(this.board, kind);
		return column ? this.move(id, column.id, before) : null;
	}

	ready(id, before) {
		return this.toKind(id, "ready", before);
	}

	accept(id) {
		return this.toKind(id, "done");
	}

	reopen(id) {
		return this.toKind(id, "open");
	}

	async stop(id) {
		const run = runOf(this.board, id);
		if (run && run.state !== "needs" && !(await confirmDialog({ title: "Stop " + id, message: "The AI stops working on it. What it has changed so far stays.", confirm: "Stop" }))) return null;
		return this.store.attempt("stop", { id });
	}

	runNow(id) {
		return this.store.attempt("run", { id });
	}

	// What is typed in these dialogs is kept until the server has it (docs/15 "Never lose input").
	async goOn(id, ask) {
		const draft = "taskboard.continue:" + id;
		const text = ask ? await textDialog({ title: "Continue " + id, message: "Sent to its chat. Leave it empty to just go on.", placeholder: "What the AI should know or do", confirm: "Continue", optional: true, draft }) : "";
		if (text === null) return null;
		const done = await this.store.attempt("continue", { id, text });
		if (done && ask) forgetDraft(draft);
		return done;
	}

	async changes(id) {
		const draft = "taskboard.changes:" + id;
		const text = await textDialog({ title: "Request changes to " + id, message: "The task goes to the front of the queue, and the same chat gets this.", placeholder: "What should be different", confirm: "Send Back", draft });
		if (!text) return null;
		const done = await this.store.attempt("changes", { id, text });
		if (done) forgetDraft(draft);
		return done;
	}

	archive(id, archived) {
		return this.store.attempt("archive", { id, archived });
	}

	update(id, set) {
		return this.store.attempt("update", { id, set });
	}

	async duplicate(id) {
		const task = await this.store.attempt("read", { id });
		if (!task) return null;
		const whole = task.task || task;
		const set = {};
		for (const field of ["title", "description", "priority", "labels", "model", "effort", "mode"]) if (whole[field]) set[field] = whole[field];
		set.checklist = (whole.checklist || []).map((c) => ({ text: c.text, done: false }));
		set.links = whole.links || [];
		const column = shownColumn(this.board, whole);
		return this.store.attempt("create", { set, column: column.kind === "open" ? column.id : "" });
	}

	async remove(id) {
		const task = this.store.task(id);
		const deleted = await this.store.attempt("delete", { id });
		if (!deleted) return;
		if (this.ied.tabs.state().open.includes("task:" + id)) this.ied.tabs.close("task:" + id);
		this.ied.toast("Deleted " + id + (task ? " '" + task.title + "'" : "") + ".", { action: { label: "Undo", run: () => this.restore(deleted.trash, id) } });
	}

	async restore(trash, what) {
		for (const trashId of trash || []) {
			try {
				await this.ied.client.request("trash.restore", { id: trashId });
			}
			catch (e) {
				this.ied.toast(e.code === "conflict" ? what + " was not restored: something is in its place now." : "Cannot restore " + what + ": " + sentence(e.message), { level: "error" });
				return;
			}
		}
	}

	pause(paused) {
		return this.store.attempt("queue", { paused });
	}

	archiveDone() {
		return this.store.attempt("archiveDone").then((answer) => {
			if (answer) this.ied.toast(answer.archived ? "Archived " + answer.archived + (answer.archived === 1 ? " task." : " tasks.") : "There was nothing to archive.");
		});
	}

	// A model's label ("Opus 5.5"), its own name until it is known; `known` is called once it is.
	modelName(model, known) {
		if (modelNames.has(model)) return modelNames.get(model);
		modelNames.set(model, model);
		if (this.ied.bindings.has("chat.modelLabel")) {
			this.ied.bindings.call("chat.modelLabel", { wsId: this.store.wsId, use: "task", model, effort: "", now: "" }).then((label) => {
				modelNames.set(model, label.model || model);
				known();
			}, () => modelNames.delete(model));
		}
		return model;
	}

	// The model and effort a task runs with, picked in the chat's own Model menu.
	async pickModel(id, at) {
		const task = this.store.task(id);
		if (!task) return;
		if (!this.ied.bindings.has("chat.modelMenu")) {
			this.ied.toast("The chat plugin is off, so there are no models to pick from.", { level: "error" });
			return;
		}
		try {
			await this.ied.bindings.call("chat.modelMenu", { at, wsId: this.store.wsId, use: "task", model: task.model || "", effort: task.effort || "", now: "", onChange: (change) => {
				this.update(id, change);
			} });
		}
		catch (e) {
			this.ied.toast("Cannot show the models: " + sentence(e.message), { level: "error" });
		}
	}

	// -----------------------------------------------------------------------------------------------------------------
	// The menu

	rows(id, context) {
		const task = this.store.task(id);
		if (!task) return { rows: [], act: {} };
		if (task.draft) return this.draftRows(id, context);
		const board = this.board;
		const column = shownColumn(board, task);
		const progress = progressOf(board, id);
		const run = runOf(board, id);
		const queued = queueIndex(board, id) >= 0;
		const rows = [];
		const act = {};
		const item = (key, label, fn, iconName, enabled = true) => {
			rows.push({ kind: "item", id: key, label, enabled, icon: iconName ? "$(" + iconName + ")" : undefined });
			act[key] = fn;
		};
		const line = () => {
			if (rows.length && rows[rows.length - 1].kind !== "separator") rows.push({ kind: "separator" });
		};
		if (!context.page) item("open", "Open", () => this.open(id, { from: context.from || "" }), "go-to-file");
		if (run) item("chat", "Open Its Chat", () => this.openChat(run.chatId), "comment-discussion", !!run.chatId);
		line();
		if (progress && progress.needs) item("continue", "Continue...", () => this.goOn(id, true), "debug-continue");
		if (run) item("stop", "Stop", () => this.stop(id), "debug-stop");
		else if (queued) {
			item("runNow", "Run Now", () => this.runNow(id), "play");
			item("unready", "Take Out of the Queue", () => this.stop(id), "close");
		}
		else if (column.kind === "review") {
			item("accept", "Accept", () => this.accept(id), "check");
			item("changes", "Request Changes...", () => this.changes(id), "comment");
		}
		else {
			item("ready", "Mark Ready", () => this.ready(id), "play");
			item("runNow", "Run Now", () => this.runNow(id), "run-all");
		}
		line();
		if (!run) rows.push({ kind: "submenu", label: "Move To", menuId: "move" });
		rows.push({ kind: "submenu", label: "Priority", menuId: "priority" });
		rows.push({ kind: "submenu", label: "The AI Should", menuId: "mode" });
		if (context.el) item("model", "Model...", () => this.pickModel(id, context.el), "chip");
		line();
		item("duplicate", "Duplicate", () => this.duplicate(id), "copy");
		item("archive", task.archived ? "Bring Back From the Archive" : "Archive", () => this.archive(id, !task.archived), "archive", !run);
		item("delete", "Delete", () => this.remove(id), "trash", !run);
		return { rows, act };
	}

	// A draft's menu: open it, create it, or throw it away.
	draftRows(id, context) {
		const rows = [];
		const act = {};
		const item = (key, label, fn, iconName) => {
			rows.push({ kind: "item", id: key, label, enabled: true, icon: "$(" + iconName + ")" });
			act[key] = fn;
		};
		if (!context.page) item("open", "Open", () => this.open(id, { from: context.from || "" }), "go-to-file");
		item("publish", "Create", () => this.publish(id, false), "check");
		item("publishReady", "Create and Mark Ready", () => this.publish(id, true), "play");
		rows.push({ kind: "separator" });
		item("discard", "Discard", () => this.discard(id), "trash");
		return { rows, act };
	}

	submenu(id, menuId, act) {
		const task = this.store.task(id);
		if (!task) return [];
		const rows = [];
		const item = (key, label, fn, iconName) => {
			rows.push({ kind: "item", id: key, label, enabled: true, icon: iconName ? "$(" + iconName + ")" : undefined });
			act[key] = fn;
		};
		if (menuId === "move") {
			const here = shownColumn(this.board, task);
			for (const column of this.board.columns) if (column !== here) item("move:" + column.id, column.title, () => this.move(id, column.id));
			const peers = [...this.board.tasks.values()].filter((t) => t.id !== id && !t.archived && shownColumn(this.board, t) === here);
			if (here.kind !== "active" && peers.length) {
				const first = here.kind === "ready" ? this.board.queue.order.find((q) => q.id !== id).id : peers.reduce((a, b) => (b.rank < a.rank ? b : a)).id;
				rows.push({ kind: "separator" });
				item("top", "To the Top", () => this.move(id, here.id, first));
				item("bottom", "To the Bottom", () => this.move(id, here.id, ""));
			}
		}
		if (menuId === "priority") for (const p of PRIORITIES) item("priority:" + p.id, p.label, () => this.update(id, { priority: p.id }), (task.priority || "none") === p.id ? "check" : "");
		if (menuId === "mode") for (const m of MODES) item("mode:" + m.id, m.label, () => this.update(id, { mode: m.id }), modeOf(task.mode) === m ? "check" : "");
		return rows;
	}

	// The task's menu at `at` (an event, an element). `context`: {from - the view's tab it is shown in, page, el - what a
	// popup of it is put at}.
	menu(id, at, context = {}) {
		const { rows, act } = this.rows(id, context);
		if (!rows.length) return;
		menus.show({ rows, at, pick: (row) => act[row.id] && act[row.id](), submenu: (menuId) => this.submenu(id, menuId, act) });
	}
}

export function showMenu(rows, at) {
	menus.show({ rows: rows.map((row, i) => (row.run ? { kind: "item", id: String(i), label: row.label, enabled: row.enabled !== false, icon: row.icon ? "$(" + row.icon + ")" : undefined } : { kind: "separator" })), at, pick: (row) => rows[Number(row.id)].run() });
}
