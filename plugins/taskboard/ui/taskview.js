// taskview.js - a task's page (docs/36 "In the UI"): everything about it, edited in place and saved as it changes. What is
// being typed is never replaced by what arrives from the server; everything else follows it. New Task is this page too,
// for a draft: its header has Create, Create and Mark Ready and Discard instead of the queue's buttons.

import { h, icon, isTextInput, replace } from "/ui-kit/dom.js";
import { confirmDialog } from "/ui-kit/dialog.js";
import { forgetDraft, keepDraft } from "/ui-kit/drafts.js";
import { showImage } from "/ui-kit/imageview.js";
import { showMenu, TaskActions } from "./actions.js";
import { labelChip } from "./boardview.js";
import { linkIcon, linkTitle, openLink, pickLink, pickTask } from "./links.js";
import { agoText, coalesced, dueState, dueText, fileLook, fileUrl, labelsOf, LINK_KINDS, MODES, modeOf, modelText, PRIORITIES, priorityOf, progressOf, queueIndex, resultOf, runOf, shownColumn, sizeText, storeOf, tookText } from "./model.js";
import { fileMarkdown, Prose } from "./prose.js";
import { carriesFiles, filesIn, Uploads } from "./upload.js";

const SAVE_AFTER_MS = 600;
const RELOAD_AFTER_MS = 60;

// Each closed page's last save, so what is done once a page has closed (a draft thrown away when it is empty) waits for
// what the page was still sending.
const LAST_SAVES = new Map();
export const savedOf = (id) => LAST_SAVES.get(id) || Promise.resolve();

// The lines of pasted text, each without a list's mark ("- ", "1. ", "- [ ] "), blank ones left out.
function pastedLines(event) {
	return (event.clipboardData.getData("text/plain") || "").split("\n").map((line) => line.replace(/^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?/, "").trim()).filter(Boolean);
}

export class TaskView {
	constructor(ctx, id) {
		this.ctx = ctx;
		this.ied = ctx.ied;
		this.id = id;
		this.store = storeOf(ctx.ied, ctx.wsId);
		this.actions = new TaskActions(ctx.ied, this.store);
		this.task = null;
		this.pending = {};
		this.saveTimer = null;
		this.saving = 0;
		this.reloadTimer = null;
		this.loadNumber = 0;
		this.editing = false;         // the description is open for writing
		this.failed = "";
		this.uploads = new Uploads(this.store, () => this.renderFiles(), (text) => this.ied.toast(text, { level: "error" }));
		this.renderSoon = coalesced(() => this.renderAll());
		this.build();
		this.stop = this.store.on((kind, data) => this.event(kind, data));
		// The page hidden or closed: what is typed and waits for its save goes now (docs/15 "Never lose input").
		this.leaving = (event) => (event.type === "pagehide" || document.visibilityState === "hidden") && this.flush();
		window.addEventListener("pagehide", this.leaving);
		document.addEventListener("visibilitychange", this.leaving);
		this.load();
	}

	dispose() {
		this.stop();
		window.removeEventListener("pagehide", this.leaving);
		document.removeEventListener("visibilitychange", this.leaving);
		this.renderSoon.cancel();
		clearTimeout(this.reloadTimer);
		const id = this.id;
		const saved = Promise.resolve(this.flush()).then(() => this.inFlight).catch(() => {}).finally(() => {
			if (LAST_SAVES.get(id) === saved) LAST_SAVES.delete(id);
		});
		LAST_SAVES.set(id, saved);
	}

	focus() {
		this.el.focus({ preventScroll: true });
	}

	build() {
		this.head = h("div.tk-task-head");
		this.title = h("textarea.tk-title", { rows: "1", "aria-label": "Title", placeholder: "Title", spellcheck: "true", on: {
			input: () => {
				grow(this.title);
				this.save({ title: this.title.value.replace(/\n/g, " ") });
			},
			keydown: (event) => {
				if (event.key !== "Enter") return;
				event.preventDefault();
				this.title.blur();
			},
			blur: () => this.leftField("title"),
			paste: (event) => {
				const lines = pastedLines(event);
				if (lines.length < 2 || !this.blankDraft()) return;
				event.preventDefault();
				event.stopPropagation();
				this.createMany(lines);
			},
		} });
		this.description = h("div.tk-section");
		this.checklist = h("div.tk-section");
		this.links = h("div.tk-section");
		this.files = h("div.tk-section");
		this.activity = h("div.tk-section");
		this.side = h("aside.tk-side", { "aria-label": "Details" });
		// A narrow page (a phone, beside the board) folds the details under the title; a wide one shows them beside it.
		this.sideToggle = h("button.tk-side-toggle", { "aria-expanded": "false", on: { click: () => {
			const open = this.body.classList.toggle("details");
			this.sideToggle.setAttribute("aria-expanded", open ? "true" : "false");
		} } });
		this.picker = h("input", { type: "file", multiple: true, hidden: true, on: { change: () => {
			this.attach([...this.picker.files]);
			this.picker.value = "";
		} } });
		this.prose = new Prose({ ied: this.ied, wsId: this.ctx.wsId, folder: "", openTask: (id) => this.actions.open(id) });
		this.main = h("div.tk-main", null, this.description, this.checklist, this.files, this.links, this.activity);
		this.body = h("div.tk-task-body", null, h("div.tk-top", null, this.title, this.sideToggle), this.main, this.side);
		this.el = h("div.tk-task", { tabindex: "-1", on: {
			keydown: (event) => {
				if (!this.task || !this.task.draft || event.key !== "Enter" || !(event.ctrlKey || event.metaKey)) return;
				event.preventDefault();
				this.create(event.shiftKey);
			},
			paste: (event) => this.pasted(event),
			dragover: (event) => {
				if (!carriesFiles(event.dataTransfer)) return;
				event.preventDefault();
				event.dataTransfer.dropEffect = "copy";
				this.el.classList.add("drop-into");
			},
			dragleave: (event) => {
				if (!this.el.contains(event.relatedTarget)) this.el.classList.remove("drop-into");
			},
			drop: (event) => {
				this.el.classList.remove("drop-into");
				const files = filesIn(event.dataTransfer);
				if (!files.length) return;
				event.preventDefault();
				this.attach(files);
			},
		} }, this.head, this.body, this.picker);
		replace(this.ctx.el, this.el);
	}

	// -----------------------------------------------------------------------------------------------------------------
	// From the server

	event(kind, data) {
		if (kind === "snap") this.load();
		else if (kind === "task" && data.id === this.id) this.reload();
		else if (kind === "task" || kind === "task.gone") {
			if (kind === "task.gone" && data.id === this.id) this.load();
			else this.renderSoon();
		}
		else if (kind === "queue" || kind === "board") this.renderSoon();
	}

	reload() {
		clearTimeout(this.reloadTimer);
		this.reloadTimer = setTimeout(() => this.load(), RELOAD_AFTER_MS);
	}

	async load() {
		const number = ++this.loadNumber;
		try {
			const answer = await this.store.call("read", { id: this.id });
			if (number === this.loadNumber) this.adopt(answer.task);
		}
		catch (e) {
			if (number !== this.loadNumber) return;
			this.task = null;
			this.failed = e.code === "not_found" ? this.id + " is not on the board any more." : "Cannot read " + this.id + ": " + e.message;
			this.renderAll();
		}
	}

	// The server's task, with what is typed here and not sent yet over it.
	adopt(task) {
		this.failed = "";
		this.task = Object.assign({}, task, this.pending);
		this.renderAll();
	}

	// -----------------------------------------------------------------------------------------------------------------
	// To the server

	save(set, now) {
		Object.assign(this.pending, set);
		if (this.task) Object.assign(this.task, set);
		clearTimeout(this.saveTimer);
		if (now) return this.flush();
		this.saveTimer = setTimeout(() => this.flush(), SAVE_AFTER_MS);
		this.renderState();
		return Promise.resolve();
	}

	async flush() {
		clearTimeout(this.saveTimer);
		const set = this.pending;
		if (!Object.keys(set).length) return;
		this.pending = {};
		if ("title" in set && !set.title.trim() && !(this.task && this.task.draft)) delete set.title;
		if (!Object.keys(set).length) return this.renderState();
		this.saving++;
		this.renderState();
		this.inFlight = this.store.attempt("update", { id: this.id, set });
		const answer = await this.inFlight;
		this.saving--;
		if (answer) this.adopt(answer.task);
		else this.load();
		this.renderState();
	}

	leftField() {
		if (!this.title.value.trim() && this.task && !this.task.draft) {
			delete this.pending.title;
			this.load();
		}
		this.flush();
	}

	attach(files) {
		if (!files.length) return Promise.resolve([]);
		return this.uploads.add({ id: this.id }, files);
	}

	pasted(event) {
		const files = filesIn(event.clipboardData);
		if (!files.length) return;
		const field = event.target.closest ? event.target.closest("textarea[data-prose]") : null;
		event.preventDefault();
		this.attach(files).then((answers) => {
			if (!field || !field.isConnected) return;
			const text = answers.filter(Boolean).map((a) => fileMarkdown(a.path.split("/").pop(), a.path)).join("\n");
			if (!text) return;
			field.setRangeText(text, field.selectionStart, field.selectionEnd, "end");
			field.dispatchEvent(new Event("input"));
		});
	}

	// -----------------------------------------------------------------------------------------------------------------
	// Drawing

	renderAll() {
		const gone = !this.task;
		this.body.hidden = gone;
		if (gone) {
			replace(this.head, h("span.tk-id", null, this.id), h("span.muted", null, this.failed || "Loading..."));
			return;
		}
		const draft = !!this.task.draft;
		this.el.classList.toggle("draft", draft);
		this.title.placeholder = draft ? "What should be done" : "Title";
		if (this.ctx.tab && this.tabDraft !== draft) {
			this.ctx.tab.setTitle(draft ? "New Task" : this.id);
			this.ctx.tab.setIcon(draft ? "$(add)" : "$(tasklist)");
			this.tabDraft = draft;
		}
		this.renderHead();
		// What is typed and not sent yet stays; a focus alone does not keep the title from coming. The server keeps a title
		// without its outer spaces: one being typed keeps the space before its next word.
		const typed = document.activeElement === this.title && this.title.value.replace(/\n/g, " ").trim() === this.task.title;
		if (!("title" in this.pending) && !typed && this.title.value !== this.task.title) this.title.value = this.task.title;
		grow(this.title);
		// A new task starts at its title.
		if (draft && !this.focusedOnce && !this.task.title) {
			this.focusedOnce = true;
			setTimeout(() => this.title.isConnected && document.activeElement !== this.title && this.title.focus({ preventScroll: true }), 0);
		}
		this.renderDescription();
		this.renderChecklist();
		this.renderFiles();
		this.renderLinks();
		this.renderActivity();
		this.renderSide();
	}

	renderHead() {
		const board = this.store.board;
		if (!board.loaded) return;
		const task = this.task;
		const column = shownColumn(board, task);
		const progress = progressOf(board, this.id);
		const run = runOf(board, this.id);
		const queued = queueIndex(board, this.id) >= 0;
		const button = (label, iconName, fn, primary, title) => h("button.btn" + (primary ? ".primary" : ""), { title: title || null, on: { click: fn } }, icon(iconName), h("span.lbl", null, label));
		const buttons = [];
		if (task.draft) {
			buttons.push(button("Discard", "trash", () => this.discard(), false, "Throw this new task away"));
			buttons.push(button("Create and Mark Ready", "play", () => this.create(true), false, "Ctrl+Shift+Enter: put it on the board and at the end of the queue"));
			buttons.push(button("Create", "check", () => this.create(false), true, "Ctrl+Enter: put it on the board"));
		}
		else if (task.archived) buttons.push(button("Bring Back", "archive", () => this.actions.archive(this.id, false), true));
		else if (run) {
			if (progress.needs) buttons.push(button("Open Chat", "comment-discussion", () => this.actions.openChat(run.chatId), true, "Answer it in its chat"));
			if (progress.needs && run.detail !== "approval" && run.detail !== "answer") buttons.push(button("Continue", "debug-continue", () => this.actions.goOn(this.id, true), false, "Send it a message and go on"));
			if (!progress.needs) buttons.push(button("Open Chat", "comment-discussion", () => this.actions.openChat(run.chatId), false, "Watch it work"));
			buttons.push(button("Stop", "debug-stop", () => this.actions.stop(this.id), false, "Stop, and put it back where it was"));
		}
		else if (queued) {
			buttons.push(button("Run Now", "play", () => this.withSaved(() => this.actions.runNow(this.id)), false, "Run it before the others"));
			buttons.push(button("Not Ready", "close", () => this.actions.stop(this.id), false, "Take it out of the queue"));
		}
		else if (column.kind === "review") {
			buttons.push(button("Accept", "check", () => this.actions.accept(this.id), true, "Move it to Done"));
			buttons.push(button("Request Changes", "comment", () => this.actions.changes(this.id), false, "Send it back to the AI with what should be different"));
		}
		else if (column.kind === "done") buttons.push(button("Reopen", "refresh", () => this.actions.reopen(this.id)));
		else {
			buttons.push(button("Mark Ready", "play", () => this.withSaved(() => this.actions.ready(this.id)), true, "Put it at the end of the queue: the AI does it when its turn comes"));
			buttons.push(button("Run Now", "run-all", () => this.withSaved(() => this.actions.runNow(this.id)), false, "Put it first and start it"));
		}
		this.state = h("span.tk-save-state.muted");
		const more = h("button.ib", { title: "More", "aria-label": "More", on: { click: () => this.actions.menu(this.id, more, { page: true, el: more }) } }, icon("ellipsis"));
		replace(this.head,
			h("button.ib.tk-to-board", { title: "The board", "aria-label": "The board", on: { click: () => this.ied.commands.run("ied.taskboard.show") } }, icon("project")),
			h("span.tk-id", null, this.id),
			task.draft ? h("span.chip.tk-stage.tk-draft-chip", { title: "Not on the board yet: Create puts it there" }, "New") : progress ? h("span.tk-progress." + progress.tone, null, icon(progress.icon, progress.spin ? "spin" : ""), h("span.ellip", null, progress.text)) : h("span.chip.tk-stage", null, task.archived ? "Archived" : column.title),
			this.state, h("span.grow"), ...buttons, more);
		this.renderState();
	}

	renderState() {
		if (this.state) this.state.textContent = this.saving || Object.keys(this.pending).length ? "Saving..." : "";
	}

	// A draft goes on the board, everything typed in it first; the page stays, now the task's.
	async create(ready) {
		if (this.creating || !this.task || !this.task.draft) return;
		if (!this.title.value.trim()) {
			this.ied.toast("Give the task a title first.", { level: "error" });
			this.title.focus();
			return;
		}
		this.creating = true;
		try {
			await this.flush();
			// A save already on its way lands first.
			while (this.saving) await this.inFlight;
			const answer = await this.actions.publish(this.id, ready);
			if (answer) {
				this.adopt(answer.task);
				this.ied.toast((ready ? "Made " + this.id + " and put it in the queue." : "Made " + this.id + "."));
			}
		}
		finally {
			this.creating = false;
		}
	}

	// Nothing typed, attached or linked in this draft yet (its details beside it aside).
	blankDraft() {
		return !!(this.task && this.task.draft) && !this.title.value.trim() && !(this.task.description || "").trim() && !(this.task.checklist || []).length && !(this.task.files || []).length && !(this.task.links || []).length;
	}

	// Several lines pasted into a blank draft's title: a task each, made at once in the draft's column with its details
	// (due date, priority, labels, model, what the AI should do); the draft itself is then gone.
	async createMany(lines) {
		const column = this.store.board.columns.find((c) => c.id === this.task.column);
		const where = column ? " in " + column.title + (column.kind === "ready" ? ", in the queue" : "") : "";
		if (!(await confirmDialog({ title: "Add " + lines.length + " tasks", message: "Each line you pasted becomes a task" + where + ".", confirm: "Add" }))) return;
		if (this.creating || !this.blankDraft()) return;
		this.creating = true;
		try {
			await this.flush();
			while (this.saving) await this.inFlight;
			const set = {};
			for (const key of ["due", "priority", "labels", "mode", "model", "effort"]) {
				const value = this.task[key];
				if (value !== undefined && value !== "" && value !== null && !(Array.isArray(value) && !value.length)) set[key] = value;
			}
			const made = [];
			for (const line of lines) {
				const answer = await this.store.attempt("create", { set: Object.assign({}, set, { title: line.slice(0, 200) }), column: this.task.column || "" });
				if (!answer) break;
				made.push(answer.id);
			}
			if (!made.length) return;
			this.pending = {};
			clearTimeout(this.saveTimer);
			await this.actions.discard(this.id);
			this.ied.toast(made.length === 1 ? "Made " + made[0] + "." : "Made " + made.length + " tasks, " + made[0] + " to " + made[made.length - 1] + ".");
		}
		finally {
			this.creating = false;
		}
	}

	async discard() {
		if (!this.blankDraft() && !(await confirmDialog({ title: "Discard this new task", message: "What you put in it goes to IED's trash.", confirm: "Discard", danger: true }))) return;
		this.pending = {};
		clearTimeout(this.saveTimer);
		await this.actions.discard(this.id);
	}

	// What is typed is sent before the queue is given the task.
	async withSaved(fn) {
		await this.flush();
		return fn();
	}

	section(title, count, ...tools) {
		return h("div.tk-section-head", null, h("span.name", null, title), count ? h("span.tk-count", null, String(count)) : null, h("span.grow"), ...tools);
	}

	// --- The description -------------------------------------------------------------------------------------------------

	renderDescription() {
		if (this.editing) return;
		const text = this.task.description || "";
		// A new task is written into at once.
		if (this.task.draft && !text) return this.editDescription(false);
		const edit = () => this.editDescription();
		const body = text
			? h("div.tk-description", { tabindex: "0", title: "Click to edit", on: {
				click: (event) => {
					if (window.getSelection().toString() || event.target.closest("a, img, video, audio")) return;
					edit();
				},
				keydown: (event) => {
					if (event.key !== "Enter" || event.target.closest("a")) return;
					event.preventDefault();
					edit();
				},
			} }, this.prose.el)
			: h("button.tk-description-empty", { on: { click: edit } }, "Add a description: what should be done, where, and how to tell it works. Markdown; paste pictures right in.");
		if (text && this.shownText !== text) this.prose.show(text);
		this.shownText = text;
		replace(this.description, this.section("Description", 0, text ? h("button.btn.flat", { on: { click: edit } }, icon("edit"), "Edit") : null), body);
	}

	editDescription(focus = true) {
		this.editing = true;
		const done = () => {
			if (!this.editing) return;
			this.editing = false;
			this.flush();
			// A draft's empty field stays open; another click on the page would only open it again.
			if (!(this.task.draft && !field.value.trim())) this.renderDescription();
			else this.editing = true;
		};
		const field = h("textarea.input-field.tk-description-field", { "aria-label": "Description", dataset: { prose: "1" }, spellcheck: "true", placeholder: "Markdown. Paste or drop pictures, videos and files.", on: {
			input: () => {
				grow(field);
				this.save({ description: field.value });
			},
			keydown: (event) => {
				if (event.key === "Escape" || (event.key === "Enter" && (event.ctrlKey || event.metaKey))) {
					event.preventDefault();
					event.stopPropagation();
					done();
					// A draft's Ctrl+Enter creates it, as anywhere on its page.
					if (event.key === "Enter" && this.task && this.task.draft) this.create(event.shiftKey);
				}
			},
			blur: (event) => {
				// Off to the page's own file picker or another field of it; the text is saved either way.
				if (event.relatedTarget || document.hasFocus()) done();
			},
		} });
		field.value = this.task.description || "";
		replace(this.description, this.section("Description", 0, this.task.draft ? null : h("button.btn.flat", { title: "Ctrl+Enter", on: { click: done } }, icon("check"), "Done")), field);
		grow(field);
		if (focus) field.focus();
	}

	// --- The checklist ---------------------------------------------------------------------------------------------------

	renderChecklist() {
		const items = this.task.checklist || [];
		if (this.checklist.contains(document.activeElement) && isTextInput(document.activeElement)) {
			this.checkedStates();
			return;
		}
		const done = items.filter((i) => i.done).length;
		const add = h("input.input-field.tk-check-add", { type: "text", placeholder: "Add an entry", "aria-label": "Add a checklist entry", on: {
			keydown: (event) => {
				if (event.key !== "Enter") return;
				event.preventDefault();
				this.addEntries([add.value]);
			},
			paste: (event) => {
				const lines = (event.clipboardData.getData("text/plain") || "").split("\n").map((line) => line.replace(/^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?/, "").trim()).filter(Boolean);
				if (lines.length < 2 || add.value.trim()) return;
				event.preventDefault();
				this.addEntries(lines);
			},
			blur: () => add.value.trim() && this.addEntries([add.value]),
		} });
		// An entry typed and not added yet is kept (docs/15 "Never lose input") until it is on the list.
		keepDraft(add, "taskboard.checkAdd:" + this.id);
		replace(this.checklist, this.section("Checklist", items.length ? done + "/" + items.length : 0),
			items.length ? h("div.tk-bar", null, h("div.tk-bar-fill", { style: { width: Math.round(done / items.length * 100) + "%" } })) : null,
			h("div.tk-checks", null, items.map((entry, index) => this.entryEl(entry, index))), add);
	}

	entryEl(entry, index) {
		const box = h("input", { type: "checkbox", "aria-label": entry.text, on: { change: () => this.check(entry, box.checked) } });
		box.checked = !!entry.done;
		const text = h("textarea.tk-check-text", { rows: "1", "aria-label": "Checklist entry", on: {
			input: () => {
				grow(text);
				entry.text = text.value.replace(/\n/g, " ");
				this.saveEntries();
			},
			keydown: (event) => this.entryKey(event, entry, index, text),
			blur: () => {
				if (!text.value.trim()) this.removeEntry(entry);
				else this.flush();
				setTimeout(() => this.task && this.renderChecklist(), 0);
			},
		} });
		text.value = entry.text;
		setTimeout(() => grow(text), 0);
		return h("div.tk-check" + (entry.done ? ".done" : ""), { dataset: { item: entry.id || "" } }, box, text,
			h("button.ib.tk-check-x", { title: "Remove", "aria-label": "Remove " + entry.text, on: { click: () => this.removeEntry(entry) } }, icon("close")));
	}

	entryKey(event, entry, index, text) {
		const items = this.task.checklist;
		if (event.key === "Enter") {
			event.preventDefault();
			this.checklist.querySelector(".tk-check-add").focus();
		}
		else if (event.key === "Backspace" && !text.value) {
			event.preventDefault();
			this.removeEntry(entry);
		}
		else if (event.altKey && (event.key === "ArrowUp" || event.key === "ArrowDown")) {
			event.preventDefault();
			const to = index + (event.key === "ArrowUp" ? -1 : 1);
			if (to < 0 || to >= items.length) return;
			items.splice(index, 1);
			items.splice(to, 0, entry);
			this.saveEntries();
			text.blur();
			setTimeout(() => {
				this.renderChecklist();
				const moved = this.checklist.querySelectorAll(".tk-check-text")[to];
				if (moved) moved.focus();
			}, 0);
		}
	}

	// The boxes follow the server while an entry is being typed in.
	checkedStates() {
		const items = new Map((this.task.checklist || []).map((i) => [i.id, i]));
		for (const el of this.checklist.querySelectorAll(".tk-check")) {
			const entry = items.get(el.dataset.item);
			if (!entry) continue;
			el.classList.toggle("done", !!entry.done);
			el.querySelector("input[type=checkbox]").checked = !!entry.done;
		}
	}

	saveEntries(now) {
		return this.save({ checklist: (this.task.checklist || []).filter((i) => i.text.trim()).map((i) => (i.id ? { id: i.id, text: i.text.trim(), done: !!i.done } : { text: i.text.trim(), done: !!i.done })) }, now);
	}

	async addEntries(lines) {
		const add = this.checklist.querySelector(".tk-check-add");
		const texts = lines.map((line) => line.trim()).filter(Boolean);
		if (!texts.length) return;
		add.value = "";
		forgetDraft("taskboard.checkAdd:" + this.id);
		this.task.checklist = (this.task.checklist || []).concat(texts.map((text) => ({ text, done: false })));
		const focused = document.activeElement === add;
		await this.saveEntries(true);
		if (!focused || !this.task) return;
		add.blur();
		this.renderChecklist();
		const again = this.checklist.querySelector(".tk-check-add");
		if (again) again.focus();
	}

	removeEntry(entry) {
		if (!(this.task.checklist || []).includes(entry)) return;
		this.task.checklist = this.task.checklist.filter((i) => i !== entry);
		if (this.checklist.contains(document.activeElement)) document.activeElement.blur();
		this.saveEntries(true);
		this.renderChecklist();
	}

	async check(entry, done) {
		entry.done = done;
		if (!entry.id) return this.saveEntries(true);
		await this.store.attempt("check", { id: this.id, item: entry.id, done });
	}

	// --- Files -----------------------------------------------------------------------------------------------------------

	renderFiles() {
		if (!this.task) return;
		const files = this.task.files || [];
		const playing = [...this.files.querySelectorAll("video, audio")].some((media) => !media.paused && !media.ended);
		const key = JSON.stringify(files) + this.uploads.items.length;
		if (playing && key === this.filesKey) return;       // what plays goes on playing
		const sending = this.uploads.items.map((item) => h("div.tk-file.sending", null, h("div.tk-file-look", null, icon("cloud-upload")),
			h("div.tk-file-name", null, h("span.ellip", null, item.name), h("span.muted", null, item.note || Math.round(item.share * 100) + "%")),
			h("div.tk-bar", null, h("div.tk-bar-fill", { style: { width: Math.round(item.share * 100) + "%" } }))));
		if (key !== this.filesKey || sending.length || !this.files.childNodes.length) {
			replace(this.files,
				this.section("Files", files.length, h("button.btn.flat", { title: "Images, videos, anything: or drop or paste them on this page", on: { click: () => this.picker.click() } }, icon("attach"), "Add Files")),
				files.length || sending.length ? h("div.tk-files", null, files.map((file) => this.fileEl(file)), sending) : h("div.tk-hint.muted", null, "Drop, paste or pick images, videos and any other files."));
		}
		this.filesKey = key;
	}

	fileEl(file) {
		const url = fileUrl(this.ctx.wsId, file.path);
		const look = fileLook(file);
		const openIt = () => (look === "image" ? showImage({ src: url, title: file.name }) : this.ied.files.open(file.path, { preview: false }));
		const shown = look === "image" ? h("button.tk-file-look", { title: "Show larger", on: { click: openIt } }, h("img", { src: url, alt: file.name, loading: "lazy" }))
			: look === "video" ? h("div.tk-file-look", null, h("video", { src: url, controls: true, preload: "metadata", playsinline: true }))
				: look === "audio" ? h("div.tk-file-look.audio", null, h("audio", { src: url, controls: true, preload: "metadata" }))
					: h("button.tk-file-look", { title: "Open", on: { click: openIt } }, this.ied.icons.file(file.name) || icon("file"));
		const more = h("button.ib", { title: "File menu", "aria-label": file.name + " menu", on: { click: () => this.fileMenu(file, url, look, more) } }, icon("ellipsis"));
		const note = sizeText(file.bytes) + (file.path.startsWith(".ied/local/") ? ", on this machine only" : "") + (file.frames && file.frames.length ? ", " + file.frames.length + " stills for the AI" : "");
		return h("div.tk-file." + look, { on: { contextmenu: (event) => {
			event.preventDefault();
			this.fileMenu(file, url, look, event);
		} } }, shown, h("div.tk-file-name", { title: file.path }, h("span.ellip", null, file.name), h("span.muted", null, note)), more);
	}

	fileMenu(file, url, look, at) {
		const rows = [];
		if (look === "image") rows.push({ label: "Show Larger", icon: "zoom-in", run: () => showImage({ src: url, title: file.name }) });
		rows.push({ label: "Open in a Tab", icon: "go-to-file", run: () => this.ied.files.open(file.path, { preview: false }) });
		rows.push({ label: "Download", icon: "desktop-download", run: () => h("a", { href: url, download: file.name }).click() });
		rows.push({ label: "Put in the Description", icon: "insert", run: () => {
			const text = (this.task.description || "").replace(/\s+$/, "");
			this.save({ description: (text ? text + "\n\n" : "") + fileMarkdown(file.name, file.path) + "\n" }, true);
		} });
		rows.push({}, { label: "Remove...", icon: "trash", run: () => this.removeFile(file) });
		showMenu(rows, at);
	}

	async removeFile(file) {
		if (await confirmDialog({ title: "Remove " + file.name, message: "It goes to IED's trash.", confirm: "Remove", danger: true })) await this.store.attempt("detach", { id: this.id, fileId: file.id });
	}

	// --- Links -----------------------------------------------------------------------------------------------------------

	renderLinks() {
		const links = this.task.links || [];
		const add = h("button.btn.flat", { on: { click: () => this.linkMenu(add) } }, icon("link"), "Add Link");
		replace(this.links, this.section("Links", links.length, add),
			links.length ? h("div.tk-links", null, links.map((link) => h("div.tk-link", null,
				h("button.tk-link-open", { title: link.ref, on: { click: () => openLink(this.ied, link) } }, icon(linkIcon(link)), h("span.ellip", null, linkTitle(link, this.store)), h("span.muted.ellip.tk-link-ref", null, (LINK_KINDS[link.kind] || { label: "" }).label)),
				h("button.ib", { title: "Remove the link", "aria-label": "Remove the link to " + linkTitle(link, this.store), on: { click: () => this.save({ links: links.filter((l) => l !== link) }, true) } }, icon("close")))))
				: h("div.tk-hint.muted", null, "Planning boards, files, chats, other tasks and web pages it is about."));
	}

	linkMenu(at) {
		const rows = Object.entries(LINK_KINDS).map(([kind, look]) => ({ label: look.label + "...", icon: look.icon, run: () => pickLink(this.ied, this.store, kind, this.id, (link) => this.addLink(link)) }));
		rows.push({}, { label: "New Planning Board...", icon: "new-file", run: async () => {
			const path = await this.ied.commands.run("ied.board.new", {});
			if (path) this.addLink({ kind: "board", ref: path, title: path.split("/").pop().replace(/\.iedboard$/, "") });
		} });
		showMenu(rows, at);
	}

	addLink(link) {
		const links = (this.task.links || []).filter((l) => l.kind !== link.kind || l.ref !== link.ref);
		return this.save({ links: [...links, link] }, true);
	}

	// --- What happened ---------------------------------------------------------------------------------------------------

	renderActivity() {
		const task = this.task;
		// A draft has no history yet: comments come once it is on the board.
		this.activity.hidden = !!task.draft;
		if (task.draft) return;
		const field = this.activity.querySelector("textarea");
		const typed = field ? field.value : "";
		const focused = field && document.activeElement === field;
		const key = JSON.stringify([task.comments, task.runs]);
		if (key === this.activityKey && field) return;
		this.activityKey = key;
		const entries = [
			...(task.comments || []).map((c) => ({ time: c.timeMs, el: () => this.commentEl(c) })),
			...(task.runs || []).map((r) => ({ time: r.endedMs, el: () => this.runEl(r) })),
		].sort((a, b) => a.time - b.time);
		const box = h("textarea.input-field.tk-comment-field", { rows: "2", placeholder: "Write a comment (the AI reads it too)", "aria-label": "Comment", dataset: { prose: "1" }, on: {
			input: () => {
				grow(box);
				send.disabled = !box.value.trim();
			},
			keydown: (event) => {
				if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey)) return;
				event.preventDefault();
				this.comment(box, send);
			},
		} });
		const send = h("button.btn", { title: "Ctrl+Enter", on: { click: () => this.comment(box, send) } }, "Comment");
		box.value = typed;
		send.disabled = !typed.trim();
		// A comment typed and not sent is kept until it is (docs/15 "Never lose input").
		keepDraft(box, "taskboard.comment:" + this.id);
		replace(this.activity, this.section("Activity", entries.length), h("div.tk-activity", null, entries.map((e) => e.el())), h("div.tk-comment-new", null, box, send));
		if (typed) grow(box);
		if (focused) box.focus({ preventScroll: true });
	}

	async comment(box, send) {
		const text = box.value.trim();
		if (!text) return;
		send.disabled = true;
		if (await this.store.attempt("comment", { id: this.id, text })) {
			box.value = "";
			forgetDraft("taskboard.comment:" + this.id);
			grow(box);
		}
		else send.disabled = false;
	}

	written(text) {
		const prose = new Prose({ ied: this.ied, wsId: this.ctx.wsId, folder: "", openTask: (id) => this.actions.open(id) });
		prose.show(text);
		return prose.el;
	}

	commentEl(comment) {
		const ai = comment.by !== "owner";
		return h("div.tk-entry" + (ai ? ".ai" : ""), null,
			h("div.tk-entry-head", null, icon(ai ? "sparkle" : "account", ai ? "c-ai" : ""), h("span.name", null, ai ? "AI" : "You"), h("span.muted", { title: new Date(comment.timeMs).toLocaleString() }, agoText(comment.timeMs)),
				comment.chatId ? h("button.btn.flat", { on: { click: () => this.actions.openChat(comment.chatId) } }, "Chat") : null,
				h("span.grow"),
				h("button.ib", { title: "Delete the comment", "aria-label": "Delete the comment", on: { click: () => this.uncomment(comment) } }, icon("trash"))),
			this.written(comment.text),
			comment.files && comment.files.length ? h("div.tk-comment-files", null, comment.files.map((file) => this.commentFileEl(file))) : null);
	}

	// A file sent with a comment (Request Changes): a picture shows, anything else opens.
	commentFileEl(file) {
		const url = fileUrl(this.ctx.wsId, file.path);
		const look = fileLook(file);
		const title = file.name + " (" + sizeText(file.bytes) + ")" + (file.frames && file.frames.length ? ", " + file.frames.length + " stills for the AI" : "");
		if (look === "image") return h("button.tk-comment-file.image", { title: "Show larger: " + title, on: { click: () => showImage({ src: url, title: file.name }) } }, h("img", { src: url, alt: file.name, loading: "lazy" }), h("span.ellip", null, file.name));
		return h("button.tk-comment-file", { title: "Open " + title, on: { click: () => this.ied.files.open(file.path, { preview: false }) } },
			this.ied.icons.file(file.name) || icon(look === "video" ? "device-camera-video" : "file"), h("span.ellip", null, file.name), h("span.muted", null, sizeText(file.bytes)));
	}

	async uncomment(comment) {
		const files = comment.files && comment.files.length ? " Its files go to IED's trash." : "";
		if (await confirmDialog({ title: "Delete the comment", message: "It cannot be brought back." + files, confirm: "Delete", danger: true })) await this.store.attempt("uncomment", { id: this.id, commentId: comment.id });
	}

	runEl(run) {
		const result = resultOf(run.result);
		return h("div.tk-entry.run", null,
			h("div.tk-entry-head", null, icon(result.icon, result.tone), h("span.name", null, result.text), run.model ? h("span.chip.tk-model-chip", null, run.model) : null,
				h("span.muted", { title: new Date(run.startedMs).toLocaleString() + " to " + new Date(run.endedMs).toLocaleString() }, agoText(run.endedMs) + ", took " + tookText(run.endedMs - run.startedMs)),
				h("span.grow"), h("button.btn.flat", { on: { click: () => this.actions.openChat(run.chatId) } }, icon("comment-discussion"), "Chat")),
			run.summary ? this.written(run.summary) : null);
	}

	// --- The details -----------------------------------------------------------------------------------------------------

	renderSide() {
		const board = this.store.board;
		const task = this.task;
		if (!board.loaded) return;
		if (this.side.contains(document.activeElement) && isTextInput(document.activeElement)) return;
		const key = JSON.stringify([task.draft, task.column, task.priority, task.due, task.labels, task.model, task.effort, task.mode, task.after, task.archived, task.createdMs, task.updatedMs, shownColumn(board, task).id, board.columns, (task.after || []).map((id) => [this.store.task(id) && this.store.task(id).title, this.afterState(id)])]);
		if (key === this.sideKey) return;
		this.sideKey = key;
		const run = runOf(board, this.id);
		replace(this.sideToggle, icon("chevron-right", "tk-side-chevron"), h("span.ellip", null, this.detailsText()));
		// A draft's column is where Create puts it.
		const stage = h("select.input-field", { "aria-label": "Column", title: task.draft ? "Where Create puts it" : "", disabled: !!run, on: { change: () => (task.draft ? this.pick({ column: stage.value }, stage) : this.withSaved(() => this.actions.move(this.id, stage.value)).then(() => stage.blur())) } },
			board.columns.map((column) => h("option", { value: column.id }, column.title)));
		stage.value = shownColumn(board, task).id;
		const priority = h("select.input-field", { "aria-label": "Priority", on: { change: () => this.pick({ priority: priority.value }, priority) } }, PRIORITIES.map((p) => h("option", { value: p.id }, p.label)));
		priority.value = task.priority || "none";
		const due = h("input.input-field", { type: "date", "aria-label": "Due", on: { change: () => this.save({ due: due.value }, true), blur: () => setTimeout(() => this.task && this.renderSide(), 0) } });
		due.value = task.due || "";
		due.classList.toggle("c-error", dueState(task.due) === "overdue");
		const mode = h("select.input-field", { "aria-label": "The AI should", title: modeOf(task.mode).title, on: { change: () => this.pick({ mode: mode.value }, mode) } }, MODES.map((m) => h("option", { value: m.id, title: m.title }, m.label)));
		mode.value = task.mode || "agent";
		const model = h("button.btn.tk-model", { title: "The model and effort the AI uses for this task", on: { click: () => this.actions.pickModel(this.id, model) } }, icon("chip"), h("span.ellip", null, task.model || "Default"));
		this.nameModel(model);
		replace(this.side,
			field("Column", stage), field("Priority", priority), field("Due", due), field("Labels", this.labelsEl()),
			h("div.tk-side-head", null, "When the AI does it"),
			field("Model", model), field("It should", mode), field("After", this.afterEl()),
			h("div.tk-dates.muted", null, task.draft ? "Not on the board yet." : "Made " + agoText(task.createdMs) + (task.updatedMs > task.createdMs + 60000 ? ", changed " + agoText(task.updatedMs) : "")));
	}

	// The details in a line, for the fold.
	detailsText() {
		const task = this.task;
		const parts = [];
		if (task.priority && task.priority !== "none") parts.push(priorityOf(task.priority).label);
		if (task.due) parts.push("due " + dueText(task.due));
		parts.push(...(task.labels || []));
		parts.push(task.model ? this.actions.modelName(task.model, () => {
			this.sideKey = "";
			this.renderSoon();
		}) : "Default model");
		if (task.mode && task.mode !== "agent") parts.push(modeOf(task.mode).label);
		if ((task.after || []).length) parts.push("after " + task.after.join(", "));
		return "Details: " + parts.join(", ");
	}

	pick(set, select) {
		select.blur();
		return this.save(set, true);
	}

	// The button says what the task's next run uses, as a chat's Model button does.
	nameModel(button) {
		const task = this.task;
		if (!this.ied.bindings.has("chat.modelLabel")) return;
		this.ied.bindings.call("chat.modelLabel", { wsId: this.ctx.wsId, use: "task", model: task.model || "", effort: task.effort || "", now: "" }).then((label) => {
			replace(button, icon("chip"), h("span.ellip", null, modelText(task.model, label)));
		}, () => {});
	}

	labelsEl() {
		const labels = this.task.labels || [];
		const listId = "tk-labels-" + this.id;
		const add = (text) => {
			const label = text.trim().slice(0, 60);
			input.value = "";
			forgetDraft("taskboard.label:" + this.id);
			if (label && !labels.some((l) => l.toLowerCase() === label.toLowerCase())) {
				input.blur();
				this.save({ labels: [...labels, label] }, true).then(() => {
					const again = this.side.querySelector(".tk-label-input");
					if (again) again.focus();
				});
			}
		};
		const input = h("input.input-field.tk-label-input", { type: "text", list: listId, placeholder: "Add a label", "aria-label": "Add a label", on: {
			keydown: (event) => {
				if (event.key === "Enter" || event.key === ",") {
					event.preventDefault();
					add(input.value);
				}
				else if (event.key === "Backspace" && !input.value && labels.length) {
					input.blur();
					this.save({ labels: labels.slice(0, -1) }, true);
				}
			},
			change: () => add(input.value),
			blur: () => setTimeout(() => this.task && this.renderSide(), 0),
		} });
		keepDraft(input, "taskboard.label:" + this.id);
		return h("div.tk-label-field", null, labels.map((label) => labelChip(label, () => this.save({ labels: labels.filter((l) => l !== label) }, true))), input,
			h("datalist", { id: listId }, labelsOf(this.store.board).filter((l) => !labels.includes(l)).map((l) => h("option", { value: l }))));
	}

	afterState(id) {
		const board = this.store.board;
		const task = this.store.task(id);
		if (!task) return "gone";
		const kind = shownColumn(board, task).kind;
		return kind === "done" || kind === "review" ? "done" : "open";
	}

	afterEl() {
		const after = this.task.after || [];
		return h("div.tk-after", null, after.map((id) => {
			const task = this.store.task(id);
			const state = this.afterState(id);
			return h("div.tk-after-row", null, h("button.tk-link-open", { title: task ? task.title : "Not on the board any more", on: { click: () => this.actions.open(id) } },
				icon(state === "done" ? "pass" : "watch", state === "done" ? "c-saved" : "muted"), h("span.tk-id", null, id), h("span.ellip", null, task ? task.title : "")),
			h("button.ib", { title: "Do not wait for it", "aria-label": "Do not wait for " + id, on: { click: () => this.save({ after: after.filter((a) => a !== id) }, true) } }, icon("close")));
		}), h("button.btn.flat", { title: "This task waits until another is finished", on: { click: async () => {
			const link = await pickTask(this.store, this.id, "Wait for which task?");
			if (link && !after.includes(link.ref)) this.save({ after: [...after, link.ref] }, true);
		} } }, icon("add"), "Wait for a Task"));
	}
}

function field(label, control) {
	// Only one control takes a label's click: with several, its words would press the first.
	return h((isTextInput(control) ? "label" : "div") + ".tk-field", null, h("span.tk-field-name", null, label), control);
}

// A text box as tall as its text.
export function grow(area) {
	area.style.height = "auto";
	if (area.scrollHeight) area.style.height = area.scrollHeight + 2 + "px";
}
