// boardview.js - the board (docs/36 "In the UI"): the columns and their cards, live. A card is dragged between columns and
// up and down, opened with a click or Enter, and has its menu (right click, Shift+F10, or its button on a phone); files
// dropped on one are attached to it. Columns are renamed, added, reordered and deleted from their own menu. A phone shows
// one column at a time under a row of tabs.

import { h, icon, replace } from "/ui-kit/dom.js";
import { confirmDialog, promptDialog } from "/ui-kit/dialog.js";
import { isPhone, showMenu, TaskActions } from "./actions.js";
import { beforeAt, coalesced, columnsOf, dueState, dueText, fileUrl, isFiltering, labelColor, labelsOf, modeOf, parseFilter, priorityOf, progressOf, queueStatus, runOf, storeOf } from "./model.js";
import { carriesFiles, filesIn, Uploads } from "./upload.js";

const DRAG_TYPE = "application/x-ied-task";
const BOARD_DRAG_TYPE = "application/x-ied-board";   // the Boards window's rows (ied.board)
const COLUMN_KEY = "ied.taskboard.phoneColumn";
const EDGE_PX = 60;
const EDGE_STEP = 18;

function remembered(key) {
	try {
		return localStorage.getItem(key) || "";
	}
	catch {
		return "";
	}
}

function remember(key, value) {
	try {
		localStorage.setItem(key, value);
	}
	catch {
		// a private window: it lasts as long as the page
	}
}

// What a card says: {meta: [{icon, text, tone, title}]} under its title.
export function cardFacts(task, modelName = (model) => model) {
	const facts = [];
	const priority = priorityOf(task.priority);
	if (priority.id !== "none") facts.push({ icon: priority.icon, text: priority.label, tone: priority.tone, title: priority.label + " priority" });
	if (task.due) {
		const state = dueState(task.due);
		facts.push({ icon: "calendar", text: dueText(task.due), tone: state === "overdue" ? "c-error" : state === "today" || state === "soon" ? "c-warn" : "", title: state === "overdue" ? "Overdue" : "Due " + dueText(task.due) });
	}
	if (task.checks) facts.push({ icon: "checklist", text: task.checked + "/" + task.checks, tone: task.checked === task.checks ? "c-saved" : "", title: task.checked + " of " + task.checks + " checked off" });
	if (task.files) facts.push({ icon: "attach", text: String(task.files), tone: "", title: task.files + (task.files === 1 ? " file" : " files") });
	if (task.links) facts.push({ icon: "link", text: String(task.links), tone: "", title: task.links + (task.links === 1 ? " link" : " links") });
	if (task.comments) facts.push({ icon: "comment", text: String(task.comments), tone: "", title: task.comments + (task.comments === 1 ? " comment" : " comments") });
	if (task.mode && task.mode !== "agent") facts.push({ icon: "lightbulb", text: modeOf(task.mode).label, tone: "c-ai", title: modeOf(task.mode).title });
	const model = task.model ? modelName(task.model) : "";
	if (model) facts.push({ icon: "chip", text: model, tone: "c-ai", title: "Runs on " + model });
	return facts;
}

export class BoardView {
	constructor(ctx, newTask) {
		this.ctx = ctx;
		this.ied = ctx.ied;
		this.store = storeOf(ctx.ied, ctx.wsId);
		this.actions = new TaskActions(ctx.ied, this.store);
		this.newTask = newTask;
		this.archived = false;
		this.dragged = null;      // what is dragged: {id} a card, {column} a column's header
		this.dropAt = null;
		this.adding = null;       // the column whose quick add is open
		this.addText = "";
		this.phoneColumn = remembered(COLUMN_KEY);
		this.uploads = new Uploads(this.store, () => this.renderStatus(), (text) => this.ied.toast(text, { level: "error" }));
		this.render = coalesced(() => this.draw());

		this.filter = h("input.input-field.tk-filter", { type: "search", placeholder: "Filter: words, label:ui, priority:high, is:overdue", "aria-label": "Filter the tasks", spellcheck: "false", on: { input: () => this.draw() } });
		this.status = h("span.tk-status.muted");
		this.pauseButton = h("button.btn", { on: { click: () => this.actions.pause(!this.store.board.queue.paused) } });
		this.columns = h("div.tk-columns", { on: { dragover: (event) => this.edges(event) } });
		this.phoneTabs = h("div.tk-phone-tabs", { role: "tablist", "aria-label": "Columns" });
		this.el = h("div.tk-board", null,
			h("div.tk-toolbar", null,
				h("button.btn.primary", { title: "New task (Ctrl+Alt+K)", on: { click: () => this.newTask({}) } }, icon("add"), "New Task"),
				this.filter,
				h("span.grow"),
				this.status,
				this.pauseButton,
				h("button.ib", { title: "Scratch pad", "aria-label": "Scratch pad", on: { click: () => this.ied.commands.run("ied.taskboard.scratch") } }, icon("notebook")),
				h("button.ib", { title: "More", "aria-label": "More", on: { click: (event) => this.more(event.currentTarget) } }, icon("ellipsis"))),
			this.phoneTabs,
			this.columns);
		replace(ctx.el, this.el);
		this.media = window.matchMedia("(max-width: 719px)");
		this.onMedia = () => this.render();
		this.media.addEventListener("change", this.onMedia);
		this.stop = this.store.on(() => this.render());
		this.draw();
	}

	dispose() {
		this.stop();
		this.render.cancel();
		this.media.removeEventListener("change", this.onMedia);
	}

	focus() {
		const card = this.columns.querySelector(".tk-card");
		(card || this.filter).focus({ preventScroll: true });
	}

	// -----------------------------------------------------------------------------------------------------------------
	// Drawing

	draw() {
		if (this.dragged) return this.renderStatus();      // the drag's own source must stay: drawn when it ends
		this.renderStatus();
		const board = this.store.board;
		if (!board.loaded) return replace(this.columns, h("div.tk-empty.muted", null, "Loading the board..."));
		const filter = parseFilter(this.filter.value);
		const all = columnsOf(board, filter, this.archived);
		const phone = isPhone();
		if (phone && !all.some((c) => c.column.id === this.phoneColumn)) this.phoneColumn = all.length ? all[0].column.id : "";
		const focused = document.activeElement && this.columns.contains(document.activeElement) ? document.activeElement.closest(".tk-card") : null;
		const focusedId = focused ? focused.dataset.id : "";
		const typing = this.columns.querySelector(".tk-quick textarea");
		const caret = typing && document.activeElement === typing ? [typing.selectionStart, typing.selectionEnd] : null;
		const scrolls = new Map([...this.columns.querySelectorAll(".tk-cards")].map((el) => [el.dataset.column, el.scrollTop]));
		const across = this.columns.scrollLeft;
		replace(this.phoneTabs, phone ? all.map(({ column, tasks }) => h("button.tk-phone-tab", {
			role: "tab", "aria-selected": column.id === this.phoneColumn ? "true" : "false",
			on: { click: () => this.showPhoneColumn(column.id) },
		}, column.title, h("span.tk-count", null, String(tasks.length)))) : []);
		replace(this.columns, all.filter((c) => !phone || c.column.id === this.phoneColumn).map((c) => this.columnEl(c.column, c.tasks, filter)),
			phone ? null : h("button.tk-add-column", { title: "Add a column", on: { click: () => this.addColumn() } }, icon("add"), h("span", null, "Column")));
		this.columns.scrollLeft = across;
		for (const el of this.columns.querySelectorAll(".tk-cards")) el.scrollTop = scrolls.get(el.dataset.column) || 0;
		if (focusedId) {
			const again = this.cardEl(focusedId);
			if (again) again.focus({ preventScroll: true });
		}
		if (this.adding) {
			const field = this.columns.querySelector(".tk-quick textarea");
			if (field && !focusedId) field.focus({ preventScroll: true });
			if (field && caret) field.setSelectionRange(caret[0], caret[1]);
		}
	}

	renderStatus() {
		const board = this.store.board;
		const status = queueStatus(board);
		const sending = this.uploads.items.length;
		replace(this.status, sending ? "Adding " + this.uploads.items[0].name + "..." : board.queue.problem ? board.queue.problem : status.text);
		this.status.className = "tk-status " + (board.queue.problem || status.attention ? "c-warn" : "muted");
		replace(this.pauseButton, icon(board.queue.paused ? "play" : "debug-pause"), h("span.lbl", null, board.queue.paused ? "Resume Queue" : "Pause Queue"));
		this.pauseButton.title = board.queue.paused ? "The queue is paused: no task is started. Click to go on." : "Start no more tasks (what runs goes on)";
		this.pauseButton.classList.toggle("c-warn", board.queue.paused && board.queue.order.length > 0);
	}

	showPhoneColumn(id) {
		this.phoneColumn = id;
		remember(COLUMN_KEY, id);
		this.draw();
		const tab = this.phoneTabs.querySelector("[aria-selected='true']");
		if (tab) tab.scrollIntoView({ block: "nearest", inline: "nearest" });
	}

	columnEl(column, tasks, filter) {
		const board = this.store.board;
		const cards = h("div.tk-cards", { dataset: { column: column.id }, role: "list", "aria-label": column.title, on: {
			dragover: (event) => this.over(event, column, tasks, cards),
			dragleave: (event) => {
				if (!cards.contains(event.relatedTarget)) this.clearDrop();
			},
			drop: (event) => this.dropped(event, column, tasks),
		} }, tasks.map((task) => this.card(task)), tasks.length ? null : this.emptyNote(column, filter));
		const header = h("div.tk-column-head", { draggable: "true", on: {
			dragstart: (event) => {
				if (event.target !== header) return;
				event.dataTransfer.setData(DRAG_TYPE + "-column", column.id);
				event.dataTransfer.effectAllowed = "move";
				this.dragged = { column: column.id };
			},
			dragend: () => this.dragEnded(),
			dragover: (event) => {
				if (!this.dragged || !this.dragged.column || this.dragged.column === column.id) return;
				event.preventDefault();
			},
			drop: (event) => {
				if (!this.dragged || !this.dragged.column) return;
				event.preventDefault();
				this.moveColumn(this.dragged.column, column.id);
			},
			dblclick: () => this.renameColumn(column),
			contextmenu: (event) => {
				event.preventDefault();
				this.columnMenu(column, event);
			},
		} },
		column.kind === "ready" ? icon("list-ordered", "c-info") : column.kind === "active" ? icon("sync", "c-info") : column.kind === "review" ? icon("eye", "c-unsaved") : column.kind === "done" ? icon("pass", "c-saved") : null,
		h("span.name", null, column.title), h("span.tk-count", null, String(tasks.length)),
		column.kind === "ready" && board.queue.paused ? h("span.chip.warn", null, "Paused") : null,
		h("span.grow"),
		h("button.ib", { title: "Add a task to " + column.title, "aria-label": "Add a task to " + column.title, hidden: column.kind === "active" || column.kind === "review" || column.kind === "done", on: { click: () => this.startAdd(column.id) } }, icon("add")),
		h("button.ib", { title: "Column menu", "aria-label": column.title + " column menu", on: { click: (event) => this.columnMenu(column, event.currentTarget) } }, icon("ellipsis")));
		return h("section.tk-column", { dataset: { column: column.id, kind: column.kind }, "aria-label": column.title }, header, cards, this.quickAdd(column));
	}

	emptyNote(column, filter) {
		const text = isFiltering(filter) ? "Nothing here matches the filter."
			: column.kind === "ready" ? "Drag a task here, or mark it ready: the AI does the tasks here from the top down."
				: column.kind === "active" ? "What the AI is working on shows here."
					: column.kind === "review" ? "Tasks the AI finished wait here for you to look at." : "No tasks.";
		return h("div.tk-column-empty.muted", null, text);
	}

	quickAdd(column) {
		if (column.kind === "active" || column.kind === "review" || column.kind === "done") return null;
		if (this.adding !== column.id) return h("button.tk-quick-open", { on: { click: () => this.startAdd(column.id) } }, icon("add"), column.kind === "ready" ? "Add a ready task" : "Add a task");
		const field = h("textarea.input-field", { rows: "2", placeholder: "What should be done (Enter adds it)", "aria-label": "Title of the new task", on: {
			input: () => {
				this.addText = field.value;
			},
			keydown: (event) => {
				if (event.key === "Enter" && !event.shiftKey) {
					event.preventDefault();
					this.add(column.id, field);
				}
				else if (event.key === "Escape") this.endAdd();
				event.stopPropagation();
			},
			paste: (event) => {
				const lines = (event.clipboardData.getData("text/plain") || "").split("\n").map((line) => line.trim()).filter(Boolean);
				if (lines.length < 2 || field.value.trim()) return;
				event.preventDefault();
				this.addMany(column.id, lines);
			},
		} });
		field.value = this.addText;
		return h("div.tk-quick", null, field, h("div.tk-quick-row", null,
			h("button.btn.primary", { on: { click: () => this.add(column.id, field) } }, "Add"),
			h("button.btn.flat", { on: { click: () => this.endAdd() } }, "Close"),
			h("span.grow"),
			h("button.btn.flat", { title: "Description, files, model and the rest", on: { click: () => {
				const title = field.value.trim();
				this.endAdd();
				this.newTask({ column: column.id, title });
			} } }, "More...")));
	}

	card(task) {
		const progress = progressOf(this.store.board, task.id);
		const facts = cardFacts(task, (model) => this.actions.modelName(model, this.render));
		const el = h("article.tk-card", {
			tabindex: "0", role: "listitem", draggable: "true", dataset: { id: task.id, priority: task.priority || "none" },
			"aria-label": task.id + " " + task.title + (progress ? ", " + progress.text : ""),
			on: {
				click: () => this.actions.open(task.id, { fromBoard: true }),
				keydown: (event) => this.key(event, task, el),
				contextmenu: (event) => {
					event.preventDefault();
					this.actions.menu(task.id, event, { fromBoard: true, el });
				},
				dragstart: (event) => {
					event.stopPropagation();
					event.dataTransfer.setData(DRAG_TYPE, task.id);
					event.dataTransfer.setData("text/plain", task.id + " " + task.title);
					event.dataTransfer.effectAllowed = "copyMove";
					this.dragged = { id: task.id };
					el.classList.add("dragging");
				},
				dragend: () => this.dragEnded(),
			},
		},
		task.cover ? h("img.tk-cover", { src: fileUrl(this.ctx.wsId, task.cover), alt: "", loading: "lazy", draggable: "false" }) : null,
		(task.labels || []).length ? h("div.tk-labels", null, task.labels.map((label) => labelChip(label))) : null,
		h("div.tk-card-title", null, task.title),
		progress ? h("div.tk-progress." + progress.tone, null, icon(progress.icon, progress.spin ? "spin" : ""), h("span.ellip", null, progress.text)) : null,
		h("div.tk-facts", null, h("span.tk-id", null, task.id), task.archived ? h("span.tk-fact", null, icon("archive"), "Archived") : null,
			facts.map((fact) => h("span.tk-fact" + (fact.tone ? "." + fact.tone : ""), { title: fact.title }, icon(fact.icon), h("span", null, fact.text)))),
		h("button.ib.tk-card-menu", { title: "Task menu", "aria-label": task.id + " menu", on: { click: (event) => {
			event.stopPropagation();
			this.actions.menu(task.id, event.currentTarget, { fromBoard: true, el });
		} } }, icon("ellipsis")));
		return el;
	}

	cardEl(id) {
		return this.columns.querySelector(".tk-card[data-id='" + CSS.escape(id) + "']");
	}

	// -----------------------------------------------------------------------------------------------------------------
	// Keys

	key(event, task, el) {
		if (event.target !== el) return;
		const cards = [...el.parentElement.querySelectorAll(".tk-card")];
		const at = cards.indexOf(el);
		const columns = [...this.columns.querySelectorAll(".tk-cards")];
		const column = columns.indexOf(el.parentElement);
		const go = (card) => {
			if (card) card.focus();
		};
		if (event.ctrlKey && ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) this.keyMove(event.key, task, cards, at, columns, column);
		else if (event.key === "Enter") this.actions.open(task.id, { fromBoard: true });
		else if (event.key === "ArrowDown") go(cards[at + 1]);
		else if (event.key === "ArrowUp") go(cards[at - 1]);
		else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
			const step = event.key === "ArrowRight" ? 1 : -1;
			for (let i = column + step; i >= 0 && i < columns.length; i += step) {
				const there = [...columns[i].querySelectorAll(".tk-card")];
				if (!there.length) continue;
				go(there[Math.min(at, there.length - 1)]);
				break;
			}
		}
		else if (event.key === "Delete") this.actions.remove(task.id);
		else if (event.key === "F10" && event.shiftKey) this.actions.menu(task.id, el, { fromBoard: true, el });
		else return;
		event.preventDefault();
	}

	// Ctrl+arrows move the card itself.
	keyMove(key, task, cards, at, columns, column) {
		if (key === "ArrowUp" && at > 0) return this.actions.move(task.id, columns[column].dataset.column, cards[at - 1].dataset.id);
		if (key === "ArrowDown" && at < cards.length - 1) return this.actions.move(task.id, columns[column].dataset.column, cards[at + 2] ? cards[at + 2].dataset.id : "");
		const to = columns[column + (key === "ArrowRight" ? 1 : key === "ArrowLeft" ? -1 : NaN)];
		return to ? this.actions.move(task.id, to.dataset.column, "") : null;
	}

	// -----------------------------------------------------------------------------------------------------------------
	// Drag and drop

	over(event, column, tasks, cards) {
		const card = event.target.closest ? event.target.closest(".tk-card") : null;
		if (carriesFiles(event.dataTransfer) || event.dataTransfer.types.includes(BOARD_DRAG_TYPE)) {
			if (!card) return;
			event.preventDefault();
			event.dataTransfer.dropEffect = "copy";
			this.markInto(card);
			return;
		}
		if (!this.dragged || !this.dragged.id) return;
		event.preventDefault();
		event.dataTransfer.dropEffect = "move";
		const all = [...cards.querySelectorAll(".tk-card")];
		let index = all.findIndex((el) => {
			const box = el.getBoundingClientRect();
			return event.clientY < box.top + box.height / 2;
		});
		if (index < 0) index = all.length;
		this.markDrop(cards, all, index, column.id);
	}

	markInto(card) {
		this.clearDrop();
		card.classList.add("drop-into");
		this.dropAt = { card: card.dataset.id };
	}

	markDrop(cards, all, index, column) {
		if (this.dropAt && this.dropAt.column === column && this.dropAt.index === index) return;
		this.clearDrop();
		this.dropAt = { column, index };
		const mark = h("div.tk-drop-mark");
		if (all[index]) cards.insertBefore(mark, all[index]);
		else cards.append(mark);
		cards.classList.add("drop-here");
	}

	clearDrop() {
		this.dropAt = null;
		for (const el of this.columns.querySelectorAll(".tk-drop-mark")) el.remove();
		for (const el of this.columns.querySelectorAll(".drop-into, .drop-here")) el.classList.remove("drop-into", "drop-here");
	}

	dropped(event, column, tasks) {
		const at = this.dropAt;
		const board = event.dataTransfer.getData(BOARD_DRAG_TYPE);
		const files = filesIn(event.dataTransfer);
		this.clearDrop();
		if (at && at.card && files.length) {
			event.preventDefault();
			this.uploads.add({ id: at.card }, files);
		}
		else if (at && at.card && board) {
			event.preventDefault();
			this.link(at.card, { kind: "board", ref: board });
		}
		else if (at && at.column && this.dragged && this.dragged.id) {
			event.preventDefault();
			const id = this.dragged.id;
			const before = beforeAt(tasks, at.index, id);
			const own = tasks.findIndex((t) => t.id === id);
			this.dragEnded();
			if (own < 0 || (at.index !== own && at.index !== own + 1)) this.actions.move(id, column.id, before);
		}
	}

	dragEnded() {
		this.dragged = null;
		this.clearDrop();
		for (const el of this.columns.querySelectorAll(".dragging")) el.classList.remove("dragging");
		this.render();
	}

	// The columns scroll while something is dragged along their edge.
	edges(event) {
		const box = this.columns.getBoundingClientRect();
		if (event.clientX > box.right - EDGE_PX) this.columns.scrollLeft += EDGE_STEP;
		else if (event.clientX < box.left + EDGE_PX) this.columns.scrollLeft -= EDGE_STEP;
	}

	async link(id, link) {
		const whole = await this.store.attempt("read", { id });
		if (!whole) return;
		const links = (whole.task.links || []).filter((l) => l.kind !== link.kind || l.ref !== link.ref);
		await this.actions.update(id, { links: [...links, link] });
	}

	// -----------------------------------------------------------------------------------------------------------------
	// Adding

	startAdd(column) {
		this.adding = column;
		this.addText = "";
		this.draw();
		const field = this.columns.querySelector(".tk-quick textarea");
		if (field) field.focus();
	}

	endAdd() {
		this.adding = null;
		this.addText = "";
		this.draw();
	}

	async add(column, field) {
		const title = field.value.trim();
		if (!title) return field.focus();
		this.addText = "";
		field.value = "";
		field.focus();
		if (!(await this.store.attempt("create", { set: { title }, column }))) this.addText = title;
	}

	async addMany(column, lines) {
		if (!(await confirmDialog({ title: "Add " + lines.length + " tasks", message: "Each line you pasted becomes a task.", confirm: "Add" }))) return;
		for (const line of lines) if (!(await this.store.attempt("create", { set: { title: line.slice(0, 200) }, column }))) return;
	}

	// -----------------------------------------------------------------------------------------------------------------
	// Columns

	setColumns(columns) {
		return this.store.attempt("columns", { columns });
	}

	async addColumn() {
		const title = await promptDialog({ title: "New Column", placeholder: "Ideas", confirm: "Add", check: (text) => this.titleTaken(text, "") });
		if (!title) return;
		const columns = this.store.board.columns.slice();
		const ready = columns.findIndex((c) => c.kind === "ready");
		columns.splice(ready < 0 ? columns.length : ready, 0, { id: columnId(title, columns), title, kind: "open" });
		await this.setColumns(columns);
	}

	titleTaken(title, id) {
		return this.store.board.columns.some((c) => c.id !== id && c.title.toLowerCase() === title.toLowerCase()) ? "There is a column called that already." : "";
	}

	async renameColumn(column) {
		const title = await promptDialog({ title: "Rename Column", value: column.title, confirm: "Rename", check: (text) => this.titleTaken(text, column.id) });
		if (title && title !== column.title) await this.setColumns(this.store.board.columns.map((c) => (c.id === column.id ? { id: c.id, title, kind: c.kind } : c)));
	}

	async deleteColumn(column) {
		const first = this.store.board.columns.find((c) => c.kind === "open" && c.id !== column.id);
		const count = columnsOf(this.store.board, null, true).find((c) => c.column.id === column.id).tasks.length;
		const message = count ? (count === 1 ? "Its task moves" : "Its " + count + " tasks move") + " to " + first.title + "." : "It has no tasks.";
		if (await confirmDialog({ title: "Delete the column '" + column.title + "'", message, confirm: "Delete", danger: true })) await this.setColumns(this.store.board.columns.filter((c) => c.id !== column.id));
	}

	moveColumn(id, before) {
		const columns = this.store.board.columns.slice();
		const from = columns.findIndex((c) => c.id === id);
		const to = columns.findIndex((c) => c.id === before);
		this.dragEnded();
		if (from < 0 || to < 0 || from === to) return;
		const [column] = columns.splice(from, 1);
		columns.splice(to, 0, column);
		this.setColumns(columns);
	}

	columnMenu(column, at) {
		const columns = this.store.board.columns;
		const index = columns.findIndex((c) => c.id === column.id);
		const open = columns.filter((c) => c.kind === "open").length;
		const rows = [{ label: "Rename...", icon: "edit", run: () => this.renameColumn(column) }];
		rows.push({ label: "Move Left", icon: "arrow-left", enabled: index > 0, run: () => this.moveColumn(column.id, columns[index - 1].id) });
		rows.push({ label: "Move Right", icon: "arrow-right", enabled: index < columns.length - 1, run: () => this.moveColumn(column.id, columns[index + 1].id) });
		rows.push({}, { label: "Add a Column...", icon: "add", run: () => this.addColumn() });
		if (column.kind === "done") rows.push({ label: "Archive Every Task Here", icon: "archive", run: () => this.actions.archiveDone() });
		if (column.kind === "open") rows.push({ label: "Delete Column...", icon: "trash", enabled: open > 1, run: () => this.deleteColumn(column) });
		showMenu(rows, at);
	}

	more(at) {
		const board = this.store.board;
		const shown = isPhone() ? board.columns.find((c) => c.id === this.phoneColumn) : null;      // a phone's column has no header of its own
		const rows = [
			{ label: "Scratch Pad", icon: "notebook", run: () => this.ied.commands.run("ied.taskboard.scratch") },
			{ label: "Add a Column...", icon: "add", run: () => this.addColumn() },
			...(shown ? [{ label: "Column '" + shown.title + "'...", icon: "list-flat", run: () => this.columnMenu(shown, at) }] : []),
			{},
			{ label: this.archived ? "Hide Archived Tasks" : "Show Archived Tasks", icon: "archive", run: () => {
				this.archived = !this.archived;
				this.draw();
			} },
			{ label: "Archive Every Done Task", icon: "archive", run: () => this.actions.archiveDone() },
		];
		const labels = labelsOf(board).slice(0, 12);
		if (labels.length) rows.push({}, ...labels.map((label) => ({ label: "Only '" + label + "'", icon: "tag", run: () => this.setFilter("label:" + label.toLowerCase().replace(/\s+/g, "-")) })));
		showMenu(rows, at);
	}

	setFilter(text) {
		this.filter.value = text;
		this.draw();
	}
}

export function labelChip(label, onRemove) {
	return h("span.tk-label", { style: { "--label": labelColor(label) } }, h("span.tk-label-dot"), h("span.ellip", null, label),
		onRemove ? h("button.tk-label-x", { title: "Remove", "aria-label": "Remove the label " + label, on: { click: onRemove } }, icon("close")) : null);
}

// A new column's id, from its title: "Next Release" is "next-release", a number after it when that is taken.
export function columnId(title, columns) {
	const base = title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40) || "column";
	let id = base;
	for (let number = 2; columns.some((c) => c.id === id); number++) id = base + "-" + number;
	return id;
}

// Whether a run of the task is open on the board now (the task page's buttons).
export const isRunning = (board, id) => !!runOf(board, id);
