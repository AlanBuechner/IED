// model.js - the task board as a client has it (docs/36 "Protocol"): one store per workspace that follows its topic, and
// what the views make of it - the column a task shows in, the order there, the filter, the words for its state. The
// functions are pure, for the tests (frontend/tests/taskboard.test.js).

export const PRIORITIES = [
	{ id: "urgent", label: "Urgent", tone: "c-error", icon: "flame" },
	{ id: "high", label: "High", tone: "c-warn", icon: "arrow-up" },
	{ id: "medium", label: "Medium", tone: "c-info", icon: "dash" },
	{ id: "low", label: "Low", tone: "muted", icon: "arrow-down" },
	{ id: "none", label: "None", tone: "muted", icon: "circle-slash" },
];

export const MODES = [
	{ id: "agent", label: "Do it", title: "The AI does the work" },
	{ id: "plan", label: "Plan it", title: "The AI writes a plan and changes nothing" },
	{ id: "ask", label: "Answer it", title: "The AI answers and changes nothing" },
];

export const LINK_KINDS = {
	board: { label: "Planning Board", icon: "edit" },
	file: { label: "File", icon: "file" },
	folder: { label: "Folder", icon: "folder" },
	chat: { label: "Chat", icon: "comment-discussion" },
	task: { label: "Task", icon: "project" },
	url: { label: "Web Page", icon: "globe" },
};

const LABEL_SERIES = 8;
const SOON_DAYS = 2;
const DAY_MS = 24 * 60 * 60 * 1000;

export const priorityOf = (id) => PRIORITIES.find((p) => p.id === id) || PRIORITIES[PRIORITIES.length - 1];
export const modeOf = (id) => MODES.find((m) => m.id === id) || MODES[0];
export const taskNumber = (id) => parseInt(String(id).replace(/^T-/i, ""), 10) || 0;

// The color of a label: the same for the same word everywhere, one of the theme's series colors.
export function labelColor(label) {
	let hash = 7;
	for (const char of label.toLowerCase()) hash = (hash * 31 + char.codePointAt(0)) % 100003;
	return "var(--series-" + (hash % LABEL_SERIES + 1) + ")";
}

export function fileUrl(wsId, path) {
	return "/w/" + encodeURIComponent(wsId) + "/files/" + path.split("/").map(encodeURIComponent).join("/");
}

export function sizeText(bytes) {
	if (bytes < 1024) return bytes + " B";
	if (bytes < 1024 * 1024) return Math.ceil(bytes / 1024) + " KB";
	if (bytes < 1024 * 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + " MB";
	return (bytes / (1024 * 1024 * 1024)).toFixed(2) + " GB";
}

// How a file of a task is shown, by its mime type or else its name's ending.
export function fileLook(file) {
	const mime = file.mime || "";
	const name = (file.name || "").toLowerCase();
	if (mime.startsWith("image/") || /\.(png|jpe?g|gif|webp|bmp|svg|avif)$/.test(name)) return "image";
	if (mime.startsWith("video/") || /\.(mp4|webm|mov|m4v|mkv|ogv)$/.test(name)) return "video";
	if (mime.startsWith("audio/") || /\.(mp3|wav|ogg|m4a|flac)$/.test(name)) return "audio";
	return "file";
}

// ---------------------------------------------------------------------------------------------------------------------
// Columns

export const columnOfKind = (board, kind) => board.columns.find((c) => c.kind === kind) || null;
export const runOf = (board, id) => board.queue.running.find((r) => r.id === id) || null;
export const queueIndex = (board, id) => board.queue.order.findIndex((q) => q.id === id);

// The column a task is shown in: what runs is in In Progress and what is queued in Ready, whatever its file says
// (docs/36 "Columns and stages"); a column that is gone, or Ready without a place in the queue, is the first open one.
export function shownColumn(board, task) {
	const first = board.columns.find((c) => c.kind === "open") || board.columns[0];
	if (runOf(board, task.id)) return columnOfKind(board, "active") || first;
	if (queueIndex(board, task.id) >= 0) return columnOfKind(board, "ready") || first;
	const own = board.columns.find((c) => c.id === task.column);
	return own && own.kind !== "ready" ? own : first;
}

// [{column, tasks}]: every column with its tasks in order - Ready in the queue's, what runs before the rest of In
// Progress, Done newest first, the others by rank. `filter`: what parseFilter made; `archived`: the archived ones too.
export function columnsOf(board, filter, archived) {
	const shown = [...board.tasks.values()].filter((task) => (archived || !task.archived) && matches(task, filter));
	return board.columns.map((column) => {
		const tasks = shown.filter((task) => shownColumn(board, task) === column);
		const running = (task) => (runOf(board, task.id) ? 0 : 1);
		if (column.kind === "ready") tasks.sort((a, b) => queueIndex(board, a.id) - queueIndex(board, b.id));
		else tasks.sort((a, b) => running(a) - running(b) || a.rank - b.rank || taskNumber(a.id) - taskNumber(b.id));
		return { column, tasks };
	});
}

// The task a dropped one goes before when it is put at `index` of `tasks` (which may hold it already); "" at the end.
export function beforeAt(tasks, index, id) {
	for (let i = index; i < tasks.length; i++) if (tasks[i].id !== id) return tasks[i].id;
	return "";
}

// ---------------------------------------------------------------------------------------------------------------------
// The filter

// "menu label:ui priority:high" -> {words, labels, priorities, is}.
export function parseFilter(text) {
	const filter = { words: [], labels: [], priorities: [], is: [] };
	for (const part of (text || "").toLowerCase().split(/\s+/).filter(Boolean)) {
		const named = /^(label|priority|is):(.+)$/.exec(part);
		if (!named) filter.words.push(part);
		else if (named[1] === "label") filter.labels.push(named[2]);
		else if (named[1] === "priority") filter.priorities.push(named[2]);
		else filter.is.push(named[2]);
	}
	return filter;
}

export const isFiltering = (filter) => !!filter && filter.words.length + filter.labels.length + filter.priorities.length + filter.is.length > 0;

export function matches(task, filter, today) {
	if (!filter) return true;
	const labels = (task.labels || []).map((l) => l.toLowerCase());
	const text = (task.id + " " + task.title + " " + labels.join(" ")).toLowerCase();
	if (!filter.words.every((word) => text.includes(word))) return false;
	if (!filter.labels.every((label) => labels.some((l) => l.replace(/\s+/g, "-") === label || l.includes(label)))) return false;
	if (filter.priorities.length && !filter.priorities.includes(task.priority || "none")) return false;
	return filter.is.every((word) => (word === "overdue" ? dueState(task.due, today) === "overdue" : word === "due" ? !!task.due : word === "archived" ? !!task.archived : true));
}

// Every label in use, the most used first.
export function labelsOf(board) {
	const counts = new Map();
	for (const task of board.tasks.values()) for (const label of task.labels || []) counts.set(label, (counts.get(label) || 0) + 1);
	return [...counts.keys()].sort((a, b) => counts.get(b) - counts.get(a) || a.localeCompare(b));
}

// ---------------------------------------------------------------------------------------------------------------------
// Dates and words

export function dayOf(date) {
	return date.getFullYear() + "-" + String(date.getMonth() + 1).padStart(2, "0") + "-" + String(date.getDate()).padStart(2, "0");
}

// "overdue", "today", "soon" (the next two days), "later", or "" without a date.
export function dueState(due, today) {
	if (!due) return "";
	const now = today || dayOf(new Date());
	if (due < now) return "overdue";
	if (due === now) return "today";
	return Date.parse(due) - Date.parse(now) <= SOON_DAYS * DAY_MS ? "soon" : "later";
}

export function dueText(due) {
	const date = new Date(due + "T12:00:00");
	if (Number.isNaN(date.getTime())) return due;
	const options = { month: "short", day: "numeric" };
	if (date.getFullYear() !== new Date().getFullYear()) options.year = "numeric";
	return date.toLocaleDateString(undefined, options);
}

export function agoText(ms, nowMs) {
	const seconds = Math.max(0, Math.round(((nowMs || Date.now()) - ms) / 1000));
	if (seconds < 60) return "just now";
	if (seconds < 3600) return Math.floor(seconds / 60) + " min ago";
	if (seconds < 86400) return Math.floor(seconds / 3600) + " h ago";
	const days = Math.floor(seconds / 86400);
	return days === 1 ? "yesterday" : days < 14 ? days + " days ago" : new Date(ms).toLocaleDateString();
}

export function tookText(ms) {
	const minutes = Math.round(ms / 60000);
	if (minutes < 1) return "under a minute";
	return minutes < 90 ? minutes + " min" : (ms / 3600000).toFixed(1) + " h";
}

const NEEDS = {
	approval: "Needs your approval",
	answer: "Asks you something",
	stopped: "Stopped: continue or take it back",
	interrupted: "Cut off: continue or take it back",
};

// What is said of a task that is queued or running: {text, tone, icon, spin, needs}; null for any other.
export function progressOf(board, id) {
	const run = runOf(board, id);
	if (run) {
		if (run.state === "needs") return { text: NEEDS[run.detail] || "Paused: " + run.detail.replace(/_/g, " "), tone: "c-warn", icon: run.detail === "approval" ? "shield" : run.detail === "answer" ? "question" : "warning", spin: false, needs: true };
		if (run.state === "waiting") return { text: "Waits for " + (run.detail ? run.detail.replace(/_/g, " ") : "a background job"), tone: "c-info", icon: "watch", spin: false, needs: false };
		return { text: run.state === "starting" ? "Starting" : "The AI is working", tone: "c-info", icon: "loading", spin: true, needs: false };
	}
	const at = queueIndex(board, id);
	if (at < 0) return null;
	const entry = board.queue.order[at];
	const waits = waitsOf(entry);
	if (waits.length) return { text: "#" + (at + 1) + ", after " + waits.join(", "), tone: "muted", icon: "watch", spin: false, needs: false };
	return { text: entry.now ? "Next" : "#" + (at + 1) + " in the queue", tone: "c-info", icon: "list-ordered", spin: false, needs: false };
}

function waitsOf(entry) {
	if (Array.isArray(entry.waits)) return entry.waits;
	return entry.waits ? [entry.waits] : [];
}

const RESULTS = {
	finished: { text: "Finished", tone: "c-saved", icon: "pass" },
	stopped: { text: "Stopped", tone: "c-warn", icon: "debug-stop" },
	gone: { text: "Chat deleted", tone: "muted", icon: "trash" },
};

export const resultOf = (result) => RESULTS[result] || { text: result || "Ended", tone: "muted", icon: "circle" };

// What the queue is doing, for the toolbar, the status bar and the badge: {running, needs, waiting, review, text,
// attention}.
export function queueStatus(board) {
	const needs = board.queue.running.filter((r) => r.state === "needs").length;
	const running = board.queue.running.length - needs;
	const waiting = board.queue.order.length;
	const reviewColumn = columnOfKind(board, "review");
	const review = [...board.tasks.values()].filter((t) => !t.archived && shownColumn(board, t) === reviewColumn).length;
	const parts = [];
	if (needs) parts.push(needs + (needs === 1 ? " needs you" : " need you"));
	if (running) parts.push(running + " running");
	if (waiting) parts.push(waiting + " queued");
	if (review) parts.push(review + " to review");
	if (board.queue.paused && (waiting || running)) parts.push("paused");
	return { running, needs, waiting, review, text: parts.join(", "), attention: needs > 0 };
}

// The Tasks activity's badge: null while there is nothing to see to.
export function badgeOf(board) {
	const status = queueStatus(board);
	const attention = status.needs + status.review;
	if (attention) return { count: attention, tone: status.needs ? "warn" : "info", title: "Tasks: " + status.text };
	return status.running ? { count: status.running, tone: "info", title: "Tasks: " + status.text } : null;
}

// The lines of a scratch pad selection as tasks: [{title, checklist, line}]. A list item, a heading or a plain line is a
// task; an item indented under one is an entry of its checklist. Lines already marked with a task's id are passed over.
export function tasksFromLines(lines, firstLine) {
	const out = [];
	let base = null;
	lines.forEach((raw, index) => {
		if (!raw.trim()) return;
		const item = /^(\s*)(?:[-*+]|\d{1,9}[.)])\s+(?:\[[ xX]\]\s+)?(.*)$/.exec(raw);
		const heading = /^\s*#{1,6}\s+(.*?)\s*#*\s*$/.exec(raw);
		const indent = item ? item[1].replace(/\t/g, "    ").length : 0;
		const text = (item ? item[2] : heading ? heading[1] : raw).trim();
		if (!text || /\(T-\d+\)\s*$/.test(text)) return;
		if (item && base !== null && indent > base && out.length) {
			out[out.length - 1].checklist.push(text);
			return;
		}
		base = item ? indent : null;
		out.push({ title: text.slice(0, 200), checklist: [], line: firstLine + index });
	});
	return out;
}

// The one change that turns `before` into `after` ([{range, text}] as the document protocol has it; none when they are
// the same).
export function changeBetween(before, after) {
	if (before === after) return [];
	const most = Math.min(before.length, after.length);
	let start = 0;
	while (start < most && before[start] === after[start]) start++;
	let end = 0;
	while (end < most - start && before[before.length - 1 - end] === after[after.length - 1 - end]) end++;
	return [{ range: { start: positionAt(before, start), end: positionAt(before, before.length - end) }, text: after.slice(start, after.length - end) }];
}

export function positionAt(text, offset) {
	const head = text.slice(0, offset);
	const line = head.split("\n").length - 1;
	return { line, col: offset - (head.lastIndexOf("\n") + 1) };
}

export function offsetAt(text, position) {
	let at = 0;
	for (let line = 0; line < position.line; line++) {
		const next = text.indexOf("\n", at);
		if (next < 0) return text.length;
		at = next + 1;
	}
	const end = text.indexOf("\n", at);
	return Math.min(at + position.col, end < 0 ? text.length : end);
}

// ---------------------------------------------------------------------------------------------------------------------
// The store

const stores = new Map();

// The workspace's board, followed while anything listens.
export function storeOf(ied, wsId) {
	if (!stores.has(wsId)) stores.set(wsId, new Store(ied, wsId));
	return stores.get(wsId);
}

export function emptyBoard() {
	return { loaded: false, columns: [], tasks: new Map(), queue: { paused: false, order: [], running: [] }, pages: [] };
}

// One event of the topic folded into the board; whether it was one of its kinds.
export function foldEvent(board, kind, data) {
	if (kind === "task") board.tasks.set(data.id, data);
	else if (kind === "task.gone") board.tasks.delete(data.id);
	else if (kind === "board") board.columns = data.columns || [];
	else if (kind === "queue") board.queue = { paused: !!data.paused, problem: data.problem ? sentence(data.problem) : "", order: data.order || [], running: data.running || [] };
	else if (kind === "pages") board.pages = data.pages || [];
	else return false;
	return true;
}

export function boardFrom(snapshot) {
	const board = emptyBoard();
	board.loaded = true;
	board.columns = snapshot.columns || [];
	for (const task of snapshot.tasks || []) board.tasks.set(task.id, task);
	foldEvent(board, "queue", snapshot.queue || {});
	board.pages = snapshot.pages || [];
	return board;
}

class Store {
	constructor(ied, wsId) {
		this.ied = ied;
		this.wsId = wsId;
		this.board = emptyBoard();
		this.listeners = new Set();
		this.unsubscribe = null;
	}

	// `fn(kind, data)` after the snapshot ("snap") and each event; returns the function that stops it.
	on(fn) {
		this.listeners.add(fn);
		if (!this.unsubscribe) this.follow();
		else if (this.board.loaded) fn("snap", null);
		return () => {
			this.listeners.delete(fn);
			if (this.listeners.size || !this.unsubscribe) return;
			this.unsubscribe();
			this.unsubscribe = null;
			this.board = emptyBoard();
		};
	}

	follow() {
		this.unsubscribe = this.ied.client.subscribe("ied.taskboard/ws:" + this.wsId, {
			snap: (data) => {
				this.board = boardFrom(data);
				this.tell("snap", null);
			},
			evt: (kind, data) => {
				if (foldEvent(this.board, kind, data)) this.tell(kind, data);
			},
		});
	}

	tell(kind, data) {
		for (const fn of [...this.listeners]) fn(kind, data);
	}

	call(method, params) {
		return this.ied.client.request("ied.taskboard/" + method, Object.assign({ wsId: this.wsId }, params || {}));
	}

	// The call, its failure said in a toast (null then).
	async attempt(method, params) {
		try {
			return await this.call(method, params);
		}
		catch (e) {
			this.ied.toast(sentence(e.message), { level: "error" });
			return null;
		}
	}

	task(id) {
		return this.board.tasks.get(id) || null;
	}
}

export function sentence(text) {
	const words = String(text || "Something went wrong");
	const start = /^T-\d/.test(words) ? words : words[0].toUpperCase() + words.slice(1);
	return /[.!?]$/.test(start) ? start : start + ".";
}

// What a Model button says of a choice, by chat.modelLabel's answer: "Default: Opus 5.5, High".
export function modelText(model, label) {
	const effort = label.effort && label.effort !== "..." && label.effort !== "Default" ? ", " + label.effort : "";
	return (model ? "" : "Default: ") + label.model + effort;
}

// `fn` once for any number of calls in this turn of the event loop (a timer, not a frame: a hidden page has none).
export function coalesced(fn) {
	let timer = null;
	const call = () => {
		if (timer === null) {
			timer = setTimeout(() => {
				timer = null;
				fn();
			}, 0);
		}
	};
	call.cancel = () => {
		clearTimeout(timer);
		timer = null;
	};
	return call;
}
