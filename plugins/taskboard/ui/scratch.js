// scratch.js - the scratch pad (docs/36 "The scratch pad"): pages of Markdown, each a server document, so what is typed is
// on every device at once and an AI's edit shows as it is made; saved half a second after typing stops. A page is written
// in the Editor's text editor (scratchfield.js), beside its preview or instead of it. Lines become tasks, and pictures and
// videos dropped or pasted in are kept beside the page.

import { h, icon, replace } from "/ui-kit/dom.js";
import { promptDialog } from "/ui-kit/dialog.js";
import { DocumentSync } from "/ui-kit/docsync.js";
import { isPhone, showMenu, TaskActions } from "./actions.js";
import { linkTitle, pickLink } from "./links.js";
import { coalesced, LINK_KINDS, offsetAt, sentence, storeOf, tasksFromLines } from "./model.js";
import { fileMarkdown, pathLink, Prose } from "./prose.js";
import { listEnter, makeField, tabIndentsItem } from "./scratchfield.js";
import { carriesFiles, filesIn, Uploads } from "./upload.js";

export { movedOffset } from "./scratchfield.js";

export const FIRST_PAGE = "Scratch Pad";
export const SCRATCH_FOLDER = ".ied/tasks/scratch";
const SAVE_AFTER_MS = 500;
const MODE_KEY = "ied.taskboard.scratchMode";
const MODES = [["write", "Write"], ["both", "Both"], ["read", "Preview"]];
const PLACEHOLDER = "Plan freely: notes, lists, ideas. Markdown.\n\nPut the cursor on a line (or select several) and Make Tasks turns them into tasks on the board.";

export const pagePath = (name) => SCRATCH_FOLDER + "/" + name + ".md";

// Why `name` cannot be a page's, or "".
export function pageProblem(name, pages, own) {
	if (/[<>:"|?*\\/]/.test(name) || /^[.\s]|[.\s]$/.test(name)) return "A page's name has none of < > : \" | ? * / \\ and does not begin or end with a dot";
	if (name.length > 80) return "That is too long";
	return pages.some((p) => p !== own && p.toLowerCase() === name.toLowerCase()) ? "There is a page called that already" : "";
}

// A page's own link to a file beside it: relative, so other Markdown viewers follow it too.
export const besideLink = (path) => (path.startsWith(SCRATCH_FOLDER + "/") ? path.slice(SCRATCH_FOLDER.length + 1) : path);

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
		this.field = null;   // scratchfield.js: the editor, or a text box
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
		this.ready = makeField(this.fieldHost, {
			ied: this.ied, wsId: ctx.wsId, ref: ctx.ref, path: pagePath(name), text: "", label: name, placeholder: PLACEHOLDER,
			onEdit: (changes) => this.typed(changes), onKey: (event) => this.key(event), onSave: () => this.save(), menu: () => this.menuRows(),
		}).then((field) => {
			this.field = field;
			this.fieldHost.classList.toggle("editor", !!field.editor);
			this.setReadOnly(this.readOnly);
			if (this.disposed) field.dispose();
		});
		this.ready.then(() => this.disposed || this.open());
	}

	dispose() {
		this.disposed = true;
		this.stop();
		this.renderSoon.cancel();
		clearTimeout(this.saveTimer);
		const done = () => {
			this.sync.dispose();
			if (this.field) this.field.dispose();
		};
		if (this.opened && this.sync.dirty && this.sync.holdsLease) this.sync.save().then(done, done);
		else done();
	}

	focus() {
		if (!isPhone() && this.field) this.field.focus();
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
		// The editor (or the text box) fills it; files pasted into it are taken before the editor sees the paste.
		this.fieldHost = h("div.tk-scratch-field", { "aria-readonly": "true" });
		this.fieldHost.addEventListener("paste", (event) => this.filesCome(event, event.clipboardData), true);
		this.picker = h("input", { type: "file", multiple: true, hidden: true, on: { change: () => {
			this.add([...this.picker.files]);
			this.picker.value = "";
		} } });
		this.panes = h("div.tk-scratch-panes", null, this.fieldHost, this.prose.el);
		this.el = h("div.tk-scratch", null, this.bar, this.note, this.panes, this.picker);
		// Files dragged in are the page's, before the editor would take them as text.
		this.el.addEventListener("dragover", (event) => {
			if (!carriesFiles(event.dataTransfer) || this.readOnly) return;
			event.preventDefault();
			event.stopPropagation();
			event.dataTransfer.dropEffect = "copy";
			this.el.classList.add("drop-into");
		}, true);
		this.el.addEventListener("dragleave", (event) => {
			if (!this.el.contains(event.relatedTarget)) this.el.classList.remove("drop-into");
		});
		this.el.addEventListener("drop", (event) => {
			this.el.classList.remove("drop-into");
			this.filesCome(event, event.dataTransfer);
		}, true);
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
		this.field.setText(text);
		this.text = this.field.text();
		this.preview();
	}

	applyRemote(changes) {
		this.field.applyRemote(changes);
		this.text = this.field.text();
		this.preview();
	}

	setReadOnly(readOnly) {
		this.readOnly = readOnly;
		if (this.field) this.field.setReadOnly(readOnly, this.sync.readOnly ? this.sync.readOnlyReason || "This page is read-only." : "This page is being written on another device or in another window: Write Here takes it.");
		this.fieldHost.setAttribute("aria-readonly", readOnly ? "true" : "false");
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

	// What was typed (or put in), in the protocol's form.
	typed(changes) {
		if (!changes.length) return;
		this.text = this.field.text();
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
		if (this.readOnly || !this.field) return;
		this.field.replace(from, to, text);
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
		this.linkButton = h("button.ib", { disabled: !writing, title: "Link a planning board, a file or a task", "aria-label": "Insert a link", on: { click: (event) => this.linkMenu(event.currentTarget) } }, icon("link"));
		replace(this.bar,
			icon("notebook"), pick,
			h("button.ib", { title: "New page", "aria-label": "New page", on: { click: () => newPage(this.ied) } }, icon("add")),
			h("div.tk-modes", { role: "group", "aria-label": "View" }, MODES.filter(([id]) => id !== "both" || !isPhone()).map(([id, label]) => h("button.btn.flat", { "aria-pressed": this.mode === id ? "true" : "false", on: { click: () => this.setMode(id) } }, label))),
			h("button.btn", { disabled: !writing, title: "The selected lines, or the line the cursor is on, as tasks in the Backlog", on: { mousedown: (event) => event.preventDefault(), click: () => this.makeTasks() } }, icon("project"), "Make Tasks"),
			this.linkButton,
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
			if (this.field) this.field.focus();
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

	// A key in the field, before the field sees it: true when it is taken here. Enter goes on with a list (an empty item
	// ends it) and Tab with the caret before an item's text indents the item - with one caret; Ctrl+S saves. Everything
	// else is the field's own (the editor's keys, or the text box's Tab).
	key(event) {
		if (event.key === "s" && (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey) {
			this.save();
			return true;
		}
		if (this.readOnly || event.ctrlKey || event.altKey || event.metaKey) return false;
		const { from, to, carets } = this.field.selection();
		if (carets !== 1 || from !== to) return false;
		const text = this.field.text();
		if (event.key === "Enter" && !event.shiftKey) {
			const put = listEnter(text, from);
			if (!put) return false;
			this.insert(put.text, put.from, put.to);
			return true;
		}
		if (event.key === "Tab" && !event.shiftKey && tabIndentsItem(text, from)) {
			this.field.indentLines();
			return true;
		}
		return false;
	}

	// The right-click menu's top: what the toolbar offers for the text.
	menuRows() {
		if (this.readOnly || this.mode === "read") return [];
		return [
			{ label: "Make Tasks", icon: "$(project)", run: () => this.makeTasks() },
			{ label: "Insert a Link...", icon: "$(link)", run: () => this.linkMenu(this.linkButton) },
			{ label: "Add Files...", icon: "$(attach)", run: () => this.picker.click() },
		];
	}

	// The selected lines (the cursor's) as tasks, and each line marked with its task.
	async makeTasks() {
		if (!this.field) return;
		const { from: selectionStart, to: selectionEnd } = this.field.selection();
		const value = this.field.text();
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
		const value = this.field.text();
		const at = offsetAt(value, { line: task.line, col: 0 });
		const end = value.indexOf("\n", at) < 0 ? value.length : value.indexOf("\n", at);
		const line = value.slice(at, end);
		if (!line.includes(task.title)) return;
		const { from, to } = this.field.selection();
		const trimmed = line.replace(/\s+$/, "");
		const text = " (" + id + ")";
		this.insert(text, at + trimmed.length, end);
		const shift = (offset) => (offset > at + trimmed.length ? offset + text.length - (line.length - trimmed.length) : offset);
		this.field.select(shift(from), shift(to));
	}

	linkMenu(at) {
		if (!this.field) return;
		const { from: selectionStart, to: selectionEnd } = this.field.selection();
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
		event.stopPropagation();
		this.add(files);
	}

	async add(files) {
		const answers = (await this.uploads.add({ scratch: true }, files)).filter(Boolean);
		if (!answers.length) return;
		const text = answers.map((answer) => fileMarkdown(answer.path.split("/").pop(), besideLink(answer.path))).join("\n");
		const at = this.field.selection().to;
		const value = this.field.text();
		// A paragraph of its own: right under a list it would be read as the last item's text.
		const before = !at || /\n\s*\n$/.test(value.slice(0, at)) ? "" : value[at - 1] === "\n" ? "\n" : "\n\n";
		this.insert(before + text + "\n", at, at);
	}
}
