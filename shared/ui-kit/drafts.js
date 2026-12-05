// drafts.js - what the owner put in a box and has not used yet, kept by the server (docs/15 "Never lose input", docs/10
// "Drafts"). A box given a key here keeps what it holds in the shown workspace's drafts (the master's when none is
// shown) half a second after typing stops, and at once when it loses the focus or the page is hidden; a box made again
// with that key gets it back - after it closed, after going elsewhere, on a reload, on another device, after a restart.
// Using it (sending it, answering, committing) forgets it: clear(). Another viewer's change shows in a box that is not
// in use. A box's own `input` (a text) or `change` (a checkbox, a select) handlers run when its value is put back, as if
// the owner had typed or chosen it.
//     const draft = keepDraft(field, "git.commit:" + repoId);
//     ... once committed: draft.clear();
// A draft keeps files too, uploaded as they are attached (keepFile) and given back as KeptFile - File-like, with a URL
// and parts as blobs for a method that takes uploads - and state of a view's own (keepState: a JSON text it writes).
// Keys name the box and what it is about ("taskboard.comment:T-12"); the views' keys are listed in docs/15.

const SAVE_MS = 500;
const RETRY_MS = 5000;
export const PART_BYTES = 32 * 1024 * 1024;

// A file a draft keeps on the server, as a File is used: name, type, size; `url` serves it (a picture's chip, a video's
// stills) and blobOf(offset, end) gives those bytes as a blob for a method that takes uploads.
export class KeptFile {
	constructor(store, key, kept) {
		this.store = store;
		this.key = key;
		this.id = kept.id;
		this.name = kept.name || "file";
		this.type = kept.mime || "application/octet-stream";
		this.size = Number(kept.bytes) || 0;
		this.kept = true;
	}

	get url() {
		return this.store.fileUrl(this.id);
	}

	async blobOf(offset = 0, end = this.size) {
		return this.store.fileBlob(this.key, this.id, offset, end - offset);
	}
}

export class DraftStore {
	// options (tests): {setTimeout, clearTimeout, fetch}
	constructor(options) {
		const timers = options || {};
		this.setTimeout = timers.setTimeout || ((fn, ms) => setTimeout(fn, ms));
		this.clearTimeout = timers.clearTimeout || ((id) => clearTimeout(id));
		this.fetch = timers.fetch || ((url, init) => fetch(url, init));
		this.client = null;
		this.wsId = null;
		this.texts = new Map();     // key -> text, as kept (what is typed here first)
		this.pending = new Map();   // key -> text typed here and not sent yet
		this.fileLists = new Map(); // key -> [{id, name, mime, bytes}], as kept
		this.watchers = new Set();  // {key, changed(files)}: views showing a draft's files
		this.generations = new Map(); // key -> times forgotten here: a file kept after it was forgotten is dropped
		this.loaded = false;        // the topic's snapshot came
		this.boxes = new Set();     // WeakRef of each box kept
		this.fieldBoxes = new WeakMap(); // field -> its box: a field kept again (another key) leaves its old one
		this.timer = 0;
		this.unsubscribe = null;
		this.listening = false;
	}

	// The shell, when it shows a workspace (null: none): the drafts are that workspace's from now on.
	connect(client, wsId) {
		const scope = wsId || null;
		if (this.client === client && this.wsId === scope && this.unsubscribe) return;
		this.flush();
		if (this.unsubscribe) this.unsubscribe();
		this.client = client;
		this.wsId = scope;
		this.texts = new Map();
		this.fileLists = new Map();
		this.loaded = false;
		this.listen();
		this.unsubscribe = client.subscribe(scope ? "drafts:" + scope : "drafts", {
			snap: (data) => this.received(data),
			evt: (kind, data) => {
				if (kind === "draft.changed") this.changed(data);
			},
			gone: () => {},
		});
	}

	listen() {
		if (this.listening || typeof window === "undefined") return;
		this.listening = true;
		window.addEventListener("pagehide", () => this.flush());
		document.addEventListener("visibilitychange", () => document.visibilityState === "hidden" && this.flush());
	}

	// The kept text of `key`, "" when none.
	text(key) {
		return this.texts.get(key) || "";
	}

	// Keeps what `field` holds under `key` - an input's or a textarea's text, a checkbox's or a radio's tick, a select's
	// choice (kept while it differs from what the box was made with); see the file's head. options:
	//   restored(text): after a kept value was put in the box (a section to open, a size to fit);
	//   loaded(text): once, when the kept drafts are known - `text` the box's, "" when none (to bring one in from
	//   elsewhere).
	// Returns {clear(), changed(), flush(), text}: clear() forgets it (it was used); changed() keeps what the field holds
	// now when code put it there (a message the AI drafted).
	keep(field, key, options) {
		const opts = options || {};
		const choice = isChoice(field);
		const read = choice ? () => choiceOf(field) : () => field.value;
		const initial = read();
		const box = {
			field, key: String(key), restored: opts.restored || null, loaded: opts.loaded || null, putting: false, initial,
			read,
			// What is kept of it: a choice only while it is not the one it was made with.
			value: choice ? () => (read() === initial ? "" : read()) : read,
			write: choice ? (text) => setChoice(field, text) : (text) => { field.value = text; },
			event: choice ? "change" : "input",
		};
		box.ref = typeof WeakRef === "function" ? new WeakRef(box) : { deref: () => box };
		this.boxes.add(box.ref);
		const before = this.fieldBoxes.get(field);
		if (before) before.dead = true;
		this.fieldBoxes.set(field, box);
		field.addEventListener(box.event, () => {
			if (!box.putting && !box.dead) this.typed(box.key, box.value());
		});
		field.addEventListener("blur", () => !box.dead && this.flush());
		this.restoreSoon(box);
		return {
			clear: () => this.forget(box.key),
			changed: () => this.typed(box.key, box.value()),
			flush: () => this.flush(),
			get text() {
				return read();
			},
		};
	}

	// Keeps a view's own state under `key`, as a text it makes (JSON): put(text) gives it back - when the drafts are
	// known, when another viewer changed it ("" when it was forgotten: the view's own start). Returns {set(text),
	// clear(), text}: set() keeps a new state ("" forgets it), clear() forgets it once used.
	keepState(key, { put, loaded } = {}) {
		const box = {
			field: null, key: String(key), restored: null, loaded: loaded || null, putting: false, initial: "",
			current: "",
			read: () => box.current,
			value: () => box.current,
			write: (text) => {
				box.current = text;
				if (put) put(text);
			},
			event: null,
		};
		box.ref = typeof WeakRef === "function" ? new WeakRef(box) : { deref: () => box };
		this.boxes.add(box.ref);
		this.restoreSoon(box);
		return {
			set: (text) => {
				box.current = String(text || "");
				this.typed(box.key, box.current);
			},
			clear: () => {
				box.current = "";
				this.forget(box.key);
			},
			box,
			get text() {
				return box.current;
			},
		};
	}

	// After the code making the box has finished (its handlers may need what it makes after this call), and before the
	// page is painted.
	restoreSoon(box) {
		if (!this.loaded) return;
		queueMicrotask(() => {
			if (box.dead) return;
			// Nothing can have been typed in it yet, focused or not. What is typed elsewhere and not sent yet counts: a box
			// made again while its text is on its way gets it.
			if (this.texts.has(box.key)) this.put(box, this.texts.get(box.key));
			this.tellLoaded(box);
		});
	}

	// `text` in the box, its own handlers told; none of it is kept again.
	put(box, text) {
		if (box.read() === text) return;
		box.write(text);
		if (box.event) {
			box.putting = true;
			try {
				box.field.dispatchEvent(new Event(box.event, { bubbles: true }));
			}
			finally {
				box.putting = false;
			}
		}
		if (box.restored) box.restored(text);
	}

	typed(key, text) {
		if (text) this.texts.set(key, text);
		else this.texts.delete(key);
		this.pending.set(key, text);
		this.schedule(SAVE_MS);
	}

	// `key` used: its text and its files forgotten, at once.
	forget(key) {
		this.texts.delete(key);
		this.pending.delete(key);
		const had = this.fileLists.delete(key);
		this.generations.set(key, (this.generations.get(key) || 0) + 1);
		this.send({ key, forget: true });
		if (had) this.tellWatchers(key);
	}

	schedule(ms) {
		this.clearTimeout(this.timer);
		this.timer = this.setTimeout(() => this.flush(), ms);
	}

	// draft.set with `params` (the scope added); one lost on its way is sent again a moment later.
	send(params) {
		if (!this.client) return;
		const client = this.client;
		const scope = this.wsId;
		client.request("draft.set", scope ? Object.assign({ wsId: scope }, params) : params).catch((e) => {
			if (e && e.code === "bad_request") return console.warn("IED: a draft was not kept:", e.message);
			if (client !== this.client || scope !== this.wsId) return;
			this.setTimeout(() => {
				if (client === this.client && scope === this.wsId) this.send(params);
			}, RETRY_MS);
		});
	}

	// Sends at once what is typed and not kept yet.
	flush() {
		this.clearTimeout(this.timer);
		this.timer = 0;
		if (!this.client || !this.pending.size) return;
		const client = this.client;
		const scope = this.wsId;
		for (const [key, text] of this.pending) {
			const params = scope ? { wsId: scope, key, text } : { key, text };
			client.request("draft.set", params).catch((e) => {
				if (e && e.code === "bad_request") return console.warn("IED: a draft was not kept:", e.message);
				// Lost on its way: sent again a moment later, unless something newer was typed meanwhile.
				if (client !== this.client || scope !== this.wsId || this.pending.has(key)) return;
				this.pending.set(key, this.texts.get(key) || "");
				this.schedule(RETRY_MS);
			});
		}
		this.pending.clear();
	}

	// The topic's snapshot: the first, or one after a reconnect. What is typed here and not sent yet stays.
	received(data) {
		const drafts = data && data.drafts;
		const kept = new Map(Object.entries(drafts && typeof drafts === "object" ? drafts : {}).filter(([, text]) => typeof text === "string" && text));
		for (const [key, text] of this.pending) {
			if (text) kept.set(key, text);
			else kept.delete(key);
		}
		const files = data && data.files && typeof data.files === "object" ? data.files : {};
		this.fileLists = new Map(Object.entries(files).filter(([, list]) => Array.isArray(list) && list.length));
		const first = !this.loaded;
		this.texts = kept;
		this.loaded = true;
		for (const box of this.liveBoxes()) {
			if (!this.inUse(box)) {
				if (kept.has(box.key)) this.put(box, kept.get(box.key));
				else if (!first) this.put(box, box.initial);
			}
			this.tellLoaded(box);
		}
		for (const watcher of [...this.watchers]) watcher.changed(this.files(watcher.key));
	}

	tellLoaded(box) {
		const loaded = box.loaded;
		box.loaded = null;
		if (loaded) loaded(this.text(box.key));
	}

	// Another viewer changed a draft: shown in the boxes not in use.
	changed(data) {
		if (!data || typeof data.key !== "string" || (this.client && data.by === this.client.clientId)) return;
		if (Array.isArray(data.files)) {
			if (data.files.length) this.fileLists.set(data.key, data.files);
			else this.fileLists.delete(data.key);
			this.tellWatchers(data.key);
		}
		const text = typeof data.text === "string" ? data.text : "";
		if (this.pending.has(data.key)) return;
		if (text) this.texts.set(data.key, text);
		else this.texts.delete(data.key);
		for (const box of this.liveBoxes()) {
			if (box.key === data.key && !this.inUse(box)) this.put(box, text || box.initial);
		}
	}

	// A box is in use while it has the focus or holds what is not sent yet.
	inUse(box) {
		return this.focused(box) || this.pending.has(box.key);
	}

	focused(box) {
		const doc = box.field && box.field.ownerDocument;
		return Boolean(doc) && doc.activeElement === box.field;
	}

	liveBoxes() {
		const live = [];
		for (const ref of this.boxes) {
			const box = ref.deref();
			if (box && !box.dead) live.push(box);
			else this.boxes.delete(ref);
		}
		return live;
	}

	// --- Files -------------------------------------------------------------------------------------------------------

	// The files `key`'s draft keeps, as KeptFile.
	files(key) {
		return (this.fileLists.get(String(key)) || []).map((kept) => new KeptFile(this, String(key), kept));
	}

	// `changed(files)` (KeptFile) whenever the drafts come and when another viewer changes `key`'s files. Returns the
	// function that stops it.
	watchFiles(key, changed) {
		const watcher = { key: String(key), changed };
		this.watchers.add(watcher);
		return () => this.watchers.delete(watcher);
	}

	// Where a kept file is served (docs/10 "Drafts").
	fileUrl(id) {
		return (this.wsId ? "/w/" + encodeURIComponent(this.wsId) : "") + "/drafts/" + encodeURIComponent(id);
	}

	uploadUrl() {
		return (this.wsId ? "/w/" + encodeURIComponent(this.wsId) : "") + "/api/upload";
	}

	params(params) {
		return this.wsId ? Object.assign({ wsId: this.wsId }, params) : params;
	}

	// Keeps `file` (a File or a Blob with a name) with `key`'s draft, sent in parts: the KeptFile once it is whole.
	// `name` is kept for it (its own by default); `progress(share)` as it goes; `signal` stops it; `kept(keptFile)` is told
	// before the views watching the draft are. Throws when it could not be kept.
	async keepFile(key, file, { name = "", progress = () => {}, signal, kept } = {}) {
		key = String(key);
		if (!this.client) throw new Error("not connected to the server");
		const started = this.generations.get(key) || 0;
		const type = file.type || "application/octet-stream";
		let upload = "";
		let answer = null;
		for (let offset = 0; offset < file.size || offset === 0; offset += PART_BYTES) {
			const end = Math.min(file.size, offset + PART_BYTES);
			const reply = await this.fetch(this.uploadUrl(), { method: "PUT", body: file.slice(offset, end, type), headers: { "Content-Type": type }, credentials: "same-origin", signal });
			if (reply.status !== 201) throw new Error((await reply.text()).trim() || "the server answered " + reply.status);
			const blobId = (await reply.json()).blobId;
			answer = await this.client.request("draft.file", this.params({ key, blobId, name: name || file.name || "file", mime: type, offset, done: end >= file.size, upload }));
			upload = answer.upload;
			progress(file.size ? end / file.size : 1);
			if (end >= file.size) break;
		}
		return this.joined(key, started, answer.file, kept);
	}

	// Keeps a blob the server has already (an upload) with `key`'s draft: the KeptFile.
	async keepBlob(key, blobId, name, mime, { kept } = {}) {
		key = String(key);
		const started = this.generations.get(key) || 0;
		const answer = await this.client.request("draft.file", this.params({ key, blobId, name: name || "file", mime: mime || "application/octet-stream", offset: 0, done: true }));
		return this.joined(key, started, answer.file, kept);
	}

	// Keeps a copy of a workspace file (a chat's attachment) with `key`'s draft: the KeptFile.
	async keepPath(key, path, name, mime, { kept } = {}) {
		key = String(key);
		const started = this.generations.get(key) || 0;
		const params = { key, path };
		if (name) params.name = name;
		if (mime) params.mime = mime;
		const answer = await this.client.request("draft.file", this.params(params));
		return this.joined(key, started, answer.file, kept);
	}

	// A file kept: in `key`'s list, the one that kept it told, then the views watching it - unless the draft was used
	// meanwhile, when it goes again.
	joined(key, started, kept, told) {
		if ((this.generations.get(key) || 0) !== started) {
			this.send({ key, drop: [kept.id] });
			throw new Error("the draft was used meanwhile");
		}
		const list = (this.fileLists.get(key) || []).filter((each) => each.id !== kept.id);
		list.push(kept);
		this.fileLists.set(key, list);
		const file = new KeptFile(this, key, kept);
		if (told) told(file);
		this.tellWatchers(key);
		return file;
	}

	tellWatchers(key) {
		for (const watcher of [...this.watchers]) if (watcher.key === key) watcher.changed(this.files(key));
	}

	// A kept file taken off `key`'s draft.
	dropFile(key, id) {
		key = String(key);
		const list = (this.fileLists.get(key) || []).filter((each) => each.id !== id);
		if (list.length) this.fileLists.set(key, list);
		else this.fileLists.delete(key);
		this.send({ key, drop: [id] });
		this.tellWatchers(key);
	}

	// Bytes of a kept file as a blob of the server's (at most 64 MiB): its id.
	async fileBlob(key, id, offset, bytes) {
		const answer = await this.client.request("draft.blob", this.params({ key: String(key), id, offset, bytes }));
		return answer.blobId;
	}
}

// Whether a box holds a choice rather than a text: a checkbox, a radio, a select.
function isChoice(field) {
	const tag = (field.tagName || "").toLowerCase();
	return tag === "select" || (tag === "input" && (field.type === "checkbox" || field.type === "radio"));
}

function choiceOf(field) {
	if ((field.tagName || "").toLowerCase() === "select") return field.multiple ? JSON.stringify([...field.selectedOptions].map((o) => o.value)) : field.value;
	return field.checked ? "on" : "off";
}

// A kept choice back in its box; "" (none kept) is the box's own.
function setChoice(field, text) {
	if ((field.tagName || "").toLowerCase() === "select") {
		if (field.multiple) {
			let values = [];
			try {
				values = JSON.parse(text || "[]");
			}
			catch {
				values = [];
			}
			for (const option of field.options) option.selected = values.includes(option.value);
		}
		// A choice the select no longer offers leaves it as it is.
		else if ([...field.options].some((option) => option.value === text)) field.value = text;
		return;
	}
	field.checked = text === "on";
}

// The page's store: the shell connects it, every view keeps its boxes in it.
export const drafts = new DraftStore();

export function keepDraft(field, key, options) {
	return drafts.keep(field, key, options);
}

// A view's own state kept under `key` (see DraftStore.keepState).
export function keepState(key, options) {
	return drafts.keepState(key, options);
}

// Forgets `key`'s draft once it was used, when the box that held it is gone (a dialog that answered with it).
export function forgetDraft(key) {
	drafts.forget(String(key));
}
