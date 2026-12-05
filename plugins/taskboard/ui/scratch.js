// scratch.js - the scratch pad (docs/36 "The scratch pad"): pages of Markdown, each a server document, so what is typed is
// on every device at once and an AI's edit shows as it is made; saved half a second after typing stops. Lines become
// tasks, and pictures and videos dropped or pasted in are kept beside the page.

import { h, icon, replace } from "/ui-kit/dom.js";
import { promptDialog } from "/ui-kit/dialog.js";
import { DocumentSync } from "/ui-kit/docsync.js";
import { applyChanges } from "/ui-kit/textedits.js";
import { isPhone, showMenu, TaskActions } from "./actions.js";
import { linkTitle, pickLink } from "./links.js";
import { changeBetween, coalesced, LINK_KINDS, offsetAt, sentence, storeOf, tasksFromLines } from "./model.js";
import { fileMarkdown, pathLink, Prose } from "./prose.js";
import { carriesFiles, filesIn, Uploads } from "./upload.js";

export const FIRST_PAGE = "Scratch Pad";
export const SCRATCH_FOLDER = ".ied/tasks/scratch";
const SAVE_AFTER_MS = 500;
const MODE_KEY = "ied.taskboard.scratchMode";
const MODES = [["write", "Write"], ["both", "Both"], ["read", "Preview"]];

export const pagePath = (name) => SCRATCH_FOLDER + "/" + name + ".md";

// Why `name` cannot be a page's, or "".
export function pageProblem(name, pages, own) {
	if (/[<>:"|?*\\/]/.test(name) || /^[.\s]|[.\s]$/.test(name)) return "A page's name has none of < > : \" | ? * / \\ and does not begin or end with a dot";
	if (name.length > 80) return "That is too long";
	return pages.some((p) => p !== own && p.toLowerCase() === name.toLowerCase()) ? "There is a page called that already" : "";
}

// A page's own link to a file beside it: relative, so other Markdown viewers follow it too.
export const besideLink = (path) => (path.startsWith(SCRATCH_FOLDER + "/") ? path.slice(SCRATCH_FOLDER.length + 1) : path);

// Where `offset` is in the text `changes` made of `text` (a cursor, kept where it was).
export function movedOffset(text, changes, offset) {
	let moved = offset;
	for (const change of changes) {
		const from = offsetAt(text, change.range.start);
		const to = offsetAt(text, change.range.end);
		if (to <= offset) moved += change.text.length - (to - from);
		else if (from < offset) moved += from + change.text.length - offset;
	}
	return moved;
}

// Makes the page (nothing when it is there) and opens it.
export async function openPage(ied, name) {
	const store = storeOf(ied, ied.workspace.wsId);
	const page = name || FIRST_PAGE;
	if (await store.attempt("page", { name: page })) ied.tabs.open("scratch:" + page, { preview: false });
}

export async function newPage(ied) {
	const store = storeOf(ied, ied.workspace.wsId);
	const name = await promptDialog({ title: "New Page", placeholder: "Ideas for the next version", confirm: "Create", check: (text) => pageProblem(text, store.board.pages), draft: "taskboard.newPage" });
	if (name) await openPage(ied, name);
}

export async function renamePage(ied, name) {
	const store = storeOf(ied, ied.workspace.wsId);
	const to = await promptDialog({ title: "Rename Page", value: name, confirm: "Rename", check: (text) => pageProblem(text, store.board.pages, name) });
	if (!to || to === name) return;
	try {
		await ied.client.request("fs.rename", { wsId: store.wsId, from: pagePath(name), to: pagePath(to) });
		ied.tabs.replace("scratch:" + name, "scratch:" + to);
	}
	catch (e) {
		ied.toast("Cannot rename the page: " + sentence(e.message), { level: "error" });
	}
}

export async function deletePage(ied, name) {
	const store = storeOf(ied, ied.workspace.wsId);
	const actions = new TaskActions(ied, store);
	try {
		const deleted = await ied.client.request("fs.delete", { wsId: store.wsId, path: pagePath(name) });
		if (ied.tabs.state().open.includes("scratch:" + name)) ied.tabs.close("scratch:" + name);
		ied.toast("Deleted the page '" + name + "'.", { action: { label: "Undo", run: () => actions.restore(deleted.trashIds || [deleted.trashId], "'" + name + "'") } });
	}
	catch (e) {
		ied.toast("Cannot delete the page: " + sentence(e.message), { level: "error" });
	}
}

export class ScratchView {
	constructor(ctx, name) {
		this.ctx = ctx;
		this.ied = ctx.ied;
		this.name = name;
		this.store = storeOf(ctx.ied, ctx.wsId);
		this.actions = new TaskActions(ctx.ied, this.store);
		this.text = "";
		this.opened = false;
		this.readOnly = true;
		this.saveTimer = null;
		this.mode = this.keptMode();
		this.uploads = new Uploads(this.store, () => this.renderState(), (text) => this.ied.toast(text, { level: "error" }));
		this.prose = new Prose({ ied: this.ied, wsId: ctx.wsId, folder: SCRATCH_FOLDER, openTask: (id) => this.actions.open(id) }, "tk-scratch-read");
		this.renderSoon = coalesced(() => this.renderBar());
		this.build();
		this.stop = this.store.on((kind) => {
			if (kind === "snap" || kind === "pages") this.renderSoon();
		});
		this.sync = new DocumentSync(this.ied.client, this, { onState: (state) => this.state(state) });
		this.open();
	}

	dispose() {
		this.stop();
		this.renderSoon.cancel();
		clearTimeout(this.saveTimer);
		const done = () => this.sync.dispose();
		if (this.opened && this.sync.dirty && this.sync.holdsLease) this.sync.save().then(done, done);
		else done();
	}

	focus() {
		if (!isPhone()) this.field.focus({ preventScroll: true });
	}

	keptMode() {
		let kept = "";
		try {
			kept = localStorage.getItem(MODE_KEY) || "";
		}
		catch {
			// a private window
		}
		return MODES.some(([id]) => id === kept) ? kept : "write";
	}

	setMode(mode) {
		this.mode = mode;
		try {
			localStorage.setItem(MODE_KEY, mode);
		}
		catch {
			// a private window
		}
		this.renderBar();
		this.renderMode();
	}

	build() {
		this.bar = h("div.tk-toolbar");
		this.note = h("div.tk-notice", { hidden: true });
		this.field = h("textarea.tk-scratch-field", { "aria-label": this.name, spellcheck: "true", placeholder: "Plan freely: notes, lists, ideas. Markdown.\n\nPut the cursor on a line (or select several) and Make Tasks turns them into tasks on the board.", on: {
			input: () => this.typed(),
			keydown: (event) => this.key(event),
			paste: (event) => this.filesCome(event, event.clipboardData),
		} });
		this.picker = h("input", { type: "file", multiple: true, hidden: true, on: { change: () => {
			this.add([...this.picker.files]);
			this.picker.value = "";
		} } });
		this.panes = h("div.tk-scratch-panes", null, this.field, this.prose.el);
		this.el = h("div.tk-scratch", { on: {
			dragover: (event) => {
				if (!carriesFiles(event.dataTransfer) || this.readOnly) return;
				event.preventDefault();
				event.dataTransfer.dropEffect = "copy";
				this.el.classList.add("drop-into");
			},
			dragleave: (event) => {
				if (!this.el.contains(event.relatedTarget)) this.el.classList.remove("drop-into");
			},
			drop: (event) => {
				this.el.classList.remove("drop-into");
				this.filesCome(event, event.dataTransfer);
			},
		} }, this.bar, this.note, this.panes, this.picker);
		replace(this.ctx.el, this.el);
		this.renderBar();
		this.renderMode();
	}

	// -----------------------------------------------------------------------------------------------------------------
	// The document (docsync.js's target)

	async open() {
		try {
			await this.sync.open(this.ctx.wsId, pagePath(this.name));
			this.opened = true;
			if (!this.sync.holdsLease && !this.sync.holder) await this.sync.takeLease();
		}
		catch (e) {
			if (this.sync.disposed) return;
			this.missing(e);
		}
		this.renderState();
	}

	missing(error) {
		this.panes.hidden = true;
		this.note.hidden = false;
		replace(this.note, h("span", null, error.code === "not_found" ? "There is no page '" + this.name + "'." : "Cannot open the page: " + sentence(error.message)),
			error.code === "not_found" ? h("button.btn", { on: { click: async () => {
				if (!(await this.store.attempt("page", { name: this.name }))) return;
				this.panes.hidden = false;
				this.note.hidden = true;
				this.open();
			} } }, "Make It") : null);
	}

	setText(text) {
		const { selectionStart, selectionEnd, scrollTop } = this.field;
		this.text = text;
		this.field.value = text;
		if (document.activeElement === this.field) this.field.setSelectionRange(Math.min(selectionStart, text.length), Math.min(selectionEnd, text.length));
		this.field.scrollTop = scrollTop;
		this.preview();
	}

	applyRemote(changes) {
		const before = this.text;
		const { selectionStart, selectionEnd, scrollTop } = this.field;
		this.text = applyChanges(before, changes);
		this.field.value = this.text;
		if (document.activeElement === this.field) this.field.setSelectionRange(movedOffset(before, changes, selectionStart), movedOffset(before, changes, selectionEnd));
		this.field.scrollTop = scrollTop;
		this.preview();
	}

	setReadOnly(readOnly) {
		this.readOnly = readOnly;
		this.field.readOnly = readOnly;
		this.renderState();
		this.renderBar();
	}

	state(state) {
		if (state.notice) this.ied.toast(state.notice, { level: "warn" });
		if (state.renamed) {
			const name = state.renamed.split("/").pop().replace(/\.md$/, "");
			if (state.renamed === pagePath(name)) this.ied.tabs.replace("scratch:" + this.name, "scratch:" + name);
		}
		if (state.error) {
			this.note.hidden = false;
			replace(this.note, state.error);
		}
		this.renderState();
	}

	typed() {
		const changes = changeBetween(this.text, this.field.value);
		if (!changes.length) return;
		this.text = this.field.value;
		this.sync.localEdit(changes);
		clearTimeout(this.saveTimer);
		this.saveTimer = setTimeout(() => this.save(), SAVE_AFTER_MS);
		this.preview();
	}

	async save() {
		clearTimeout(this.saveTimer);
		if (!this.opened || !this.sync.holdsLease) return;
		try {
			await this.sync.save();
		}
		catch (e) {
			this.ied.toast("The page was not saved: " + sentence(e.message), { level: "error" });
		}
		this.renderState();
	}

	// The text in the field replaced from `from` to `to`, as if typed.
	insert(text, from, to) {
		if (this.readOnly) return;
		this.field.setRangeText(text, from, to, "end");
		this.typed();
	}

	// -----------------------------------------------------------------------------------------------------------------
	// Drawing

	renderBar() {
		const pages = this.store.board.pages.length ? this.store.board.pages : [this.name];
		const pick = h("select.input-field.tk-page-pick", { "aria-label": "Page", title: "The scratch pad's pages", on: { change: () => {
			const name = pick.value;
			pick.value = this.name;
			if (this.ied.tabs.state().open.includes("scratch:" + name)) this.ied.tabs.open("scratch:" + name, { preview: false });
			else this.ied.tabs.replace("scratch:" + this.name, "scratch:" + name);
		} } }, (pages.includes(this.name) ? pages : [this.name, ...pages]).map((page) => h("option", { value: page }, page)));
		pick.value = this.name;
		const more = h("button.ib", { title: "More", "aria-label": "More", on: { click: () => this.more(more) } }, icon("ellipsis"));
		const writing = this.mode !== "read" && !this.readOnly;
		this.stateEl = h("span.tk-save-state.muted");
		replace(this.bar,
			icon("notebook"), pick,
			h("button.ib", { title: "New page", "aria-label": "New page", on: { click: () => newPage(this.ied) } }, icon("add")),
			h("div.tk-modes", { role: "group", "aria-label": "View" }, MODES.filter(([id]) => id !== "both" || !isPhone()).map(([id, label]) => h("button.btn.flat", { "aria-pressed": this.mode === id ? "true" : "false", on: { click: () => this.setMode(id) } }, label))),
			h("button.btn", { disabled: !writing, title: "The selected lines, or the line the cursor is on, as tasks in the Backlog", on: { mousedown: (event) => event.preventDefault(), click: () => this.makeTasks() } }, icon("project"), "Make Tasks"),
			h("button.ib", { disabled: !writing, title: "Link a planning board, a file or a task", "aria-label": "Insert a link", on: { click: (event) => this.linkMenu(event.currentTarget) } }, icon("link")),
			h("button.ib", { disabled: !writing, title: "Add pictures, videos or files", "aria-label": "Add files", on: { click: () => this.picker.click() } }, icon("attach")),
			h("span.grow"), this.stateEl, more);
		this.renderState();
	}

	renderMode() {
		const mode = this.mode === "both" && isPhone() ? "write" : this.mode;
		this.panes.dataset.mode = mode;
		this.preview();
	}

	renderState() {
		if (this.stateEl) {
			const sending = this.uploads.items[0];
			this.stateEl.textContent = sending ? "Adding " + sending.name + " " + Math.round(sending.share * 100) + "%" : !this.opened ? "" : this.sync.dirty ? "Saving..." : "Saved";
		}
		if (!this.opened) return;
		const elsewhere = this.readOnly && this.sync.holder && !this.sync.holdsLease;
		const changed = this.sync.diskChanged;
		this.note.hidden = !elsewhere && !this.sync.readOnly && !changed;
		if (this.sync.readOnly) replace(this.note, this.sync.readOnlyReason || "This page is read-only.");
		else if (elsewhere) replace(this.note, h("span", null, "This page is being written on another device or in another window."), h("button.btn", { on: { click: () => this.take() } }, "Write Here"));
		else if (changed) replace(this.note, h("span", null, changed === "deleted" ? "The page's file was deleted." : "The page's file changed on disk while there are unsaved changes here."), h("button.btn", { on: { click: () => this.save() } }, "Keep This"));
	}

	async take() {
		try {
			await this.sync.takeLease();
			this.field.focus();
		}
		catch (e) {
			this.ied.toast(sentence(e.message), { level: "error" });
		}
	}

	preview() {
		if (this.panes.dataset.mode !== "write") this.prose.show(this.text || "*Nothing here yet.*");
	}

	more(at) {
		showMenu([
			{ label: "Rename Page...", icon: "edit", run: () => renamePage(this.ied, this.name) },
			{ label: "Delete Page", icon: "trash", run: () => deletePage(this.ied, this.name) },
			{},
			{ label: "Open as a File", icon: "go-to-file", run: () => this.ied.files.open(pagePath(this.name), { view: "doc", preview: false }) },
			{ label: "The Board", icon: "project", run: () => this.ied.commands.run("ied.taskboard.show") },
		], at);
	}

	// -----------------------------------------------------------------------------------------------------------------
	// Doing

	// Tab indents a list, Enter goes on with it.
	key(event) {
		if (this.readOnly) return;
		const { selectionStart, selectionEnd, value } = this.field;
		const from = value.lastIndexOf("\n", selectionStart - 1) + 1;
		if (event.key === "Tab" && !event.ctrlKey && !event.altKey) {
			event.preventDefault();
			const to = value.indexOf("\n", selectionEnd) < 0 ? value.length : value.indexOf("\n", selectionEnd);
			const lines = value.slice(from, to).split("\n").map((line) => (event.shiftKey ? line.replace(/^(\t| {1,4})/, "") : "\t" + line));
			const text = lines.join("\n");
			const first = lines[0].length - value.slice(from, to).split("\n")[0].length;
			this.field.setRangeText(text, from, to, "end");
			this.field.setSelectionRange(Math.max(from, selectionStart + first), Math.max(from, selectionEnd + text.length - (to - from)));
			this.typed();
		}
		else if (event.key === "Enter" && !event.ctrlKey && !event.shiftKey && selectionStart === selectionEnd) {
			const line = value.slice(from, selectionStart);
			const item = /^(\s*)([-*+]|\d{1,9}[.)])(\s+)(\[[ xX]\]\s+)?(.*)$/.exec(line);
			if (!item) return;
			event.preventDefault();
			if (!item[5]) return this.insert("", from, selectionStart);
			const mark = /\d/.test(item[2]) ? parseInt(item[2], 10) + 1 + item[2].slice(-1) : item[2];
			this.insert("\n" + item[1] + mark + item[3] + (item[4] ? "[ ] " : ""), selectionStart, selectionEnd);
		}
		else if (event.key === "s" && (event.ctrlKey || event.metaKey)) {
			event.preventDefault();
			event.stopPropagation();
			this.save();
		}
	}

	// The selected lines (the cursor's) as tasks, and each line marked with its task.
	async makeTasks() {
		const { selectionStart, selectionEnd, value } = this.field;
		const from = value.lastIndexOf("\n", selectionStart - 1) + 1;
		const last = selectionEnd > selectionStart && value[selectionEnd - 1] === "\n" ? selectionEnd - 1 : selectionEnd;
		const to = value.indexOf("\n", last) < 0 ? value.length : value.indexOf("\n", last);
		const firstLine = value.slice(0, from).split("\n").length - 1;
		const tasks = tasksFromLines(value.slice(from, to).split("\n"), firstLine);
		if (!tasks.length) {
			this.ied.toast("There is nothing on this line to make a task of. Put the cursor on a line, or select some.");
			return;
		}
		const made = [];
		for (const task of tasks) {
			const answer = await this.store.attempt("create", { set: { title: task.title, checklist: task.checklist.map((text) => ({ text, done: false })) } });
			if (!answer) break;
			made.push(answer.id);
			this.mark(task, answer.id);
		}
		if (made.length) this.ied.toast("Made " + (made.length === 1 ? made[0] : made.length + " tasks, " + made[0] + " to " + made[made.length - 1]) + ".", { action: { label: made.length === 1 ? "Open" : "Show", run: () => (made.length === 1 ? this.actions.open(made[0]) : this.ied.commands.run("ied.taskboard.show")) } });
	}

	// " (T-12)" at the end of the line, unless the line moved meanwhile.
	mark(task, id) {
		const at = offsetAt(this.field.value, { line: task.line, col: 0 });
		const end = this.field.value.indexOf("\n", at) < 0 ? this.field.value.length : this.field.value.indexOf("\n", at);
		const line = this.field.value.slice(at, end);
		if (!line.includes(task.title)) return;
		const { selectionStart, selectionEnd } = this.field;
		const trimmed = line.replace(/\s+$/, "");
		const text = " (" + id + ")";
		this.insert(text, at + trimmed.length, end);
		const shift = (offset) => (offset > at + trimmed.length ? offset + text.length - (line.length - trimmed.length) : offset);
		this.field.setSelectionRange(shift(selectionStart), shift(selectionEnd));
	}

	linkMenu(at) {
		const { selectionStart, selectionEnd } = this.field;
		const rows = ["board", "file", "folder", "task", "url"].map((kind) => ({ label: LINK_KINDS[kind].label + "...", icon: LINK_KINDS[kind].icon, run: () => pickLink(this.ied, this.store, kind, "", (link) => {
			const text = link.kind === "task" ? link.ref : link.kind === "url" ? link.ref : "[" + linkTitle(link, this.store).replace(/[\[\]]/g, "") + "](/" + pathLink(link.ref) + ")";
			this.insert(text, selectionStart, selectionEnd);
			this.field.focus();
		}) }));
		showMenu(rows, at);
	}

	filesCome(event, transfer) {
		const files = filesIn(transfer);
		if (!files.length || this.readOnly) return;
		event.preventDefault();
		this.add(files);
	}

	async add(files) {
		const answers = (await this.uploads.add({ scratch: true }, files)).filter(Boolean);
		if (!answers.length) return;
		const text = answers.map((answer) => fileMarkdown(answer.path.split("/").pop(), besideLink(answer.path))).join("\n");
		const at = this.field.selectionEnd;
		// A paragraph of its own: right under a list it would be read as the last item's text.
		const before = !at || /\n\s*\n$/.test(this.field.value.slice(0, at)) ? "" : this.field.value[at - 1] === "\n" ? "\n" : "\n\n";
		this.insert(before + text + "\n", at, at);
	}
}
