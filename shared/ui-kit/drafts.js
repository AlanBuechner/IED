// drafts.js - what is typed in a box and not used yet, kept by the server (docs/15 "Never lose input", docs/10
// "Drafts"). A box given a key here keeps its text in the shown workspace's drafts (the master's when none is shown)
// half a second after typing stops, and at once when it loses the focus or the page is hidden; a box made again with
// that key gets the text back - after it closed, after going elsewhere, on a reload, on another device, after a
// restart. Using the text (sending it, answering, committing) forgets it: clear(). Another viewer's change shows in a
// box that is not in use. A box's own `input` handlers run when a text is put in it, as if it were typed.
//     const draft = keepDraft(field, "git.commit:" + repoId);
//     ... once committed: draft.clear();
// Keys name the box and what it is about ("taskboard.comment:T-12"); the views' keys are listed in docs/15.

const SAVE_MS = 500;
const RETRY_MS = 5000;

export class DraftStore {
	// options (tests): {setTimeout, clearTimeout}
	constructor(options) {
		const timers = options || {};
		this.setTimeout = timers.setTimeout || ((fn, ms) => setTimeout(fn, ms));
		this.clearTimeout = timers.clearTimeout || ((id) => clearTimeout(id));
		this.client = null;
		this.wsId = null;
		this.texts = new Map();     // key -> text, as kept (what is typed here first)
		this.pending = new Map();   // key -> text typed here and not sent yet
		this.loaded = false;        // the topic's snapshot came
		this.boxes = new Set();     // WeakRef of each box kept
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
		this.loaded = false;
		this.listen();
		this.unsubscribe = client.subscribe(scope ? "drafts:" + scope : "drafts", {
			snap: (data) => this.received(data && data.drafts),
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

	// Keeps what `field` (an input or a textarea) holds under `key`; see the file's head. options:
	//   restored(text): after a kept text was put in the box (a section to open, a size to fit);
	//   loaded(text): once, when the kept drafts are known - `text` the box's, "" when none (to bring one in from
	//   elsewhere).
	// Returns {clear(), changed(), flush(), text}: clear() forgets it (the text was used); changed() keeps what the
	// field holds now when code put it there (a message the AI drafted).
	keep(field, key, options) {
		const opts = options || {};
		const box = { field, key: String(key), initial: field.value, restored: opts.restored || null, loaded: opts.loaded || null, putting: false };
		box.ref = typeof WeakRef === "function" ? new WeakRef(box) : { deref: () => box };
		this.boxes.add(box.ref);
		field.addEventListener("input", () => {
			if (!box.putting) this.typed(box.key, field.value);
		});
		field.addEventListener("blur", () => this.flush());
		// After the code making the box has finished (its handlers may need what it makes after this call), and before
		// the page is painted.
		if (this.loaded) queueMicrotask(() => {
			// Nothing can have been typed in it yet, focused or not. What is typed elsewhere and not sent yet counts: a box
			// made again while its text is on its way gets it.
			if (this.texts.has(box.key)) this.put(box, this.texts.get(box.key));
			this.tellLoaded(box);
		});
		return {
			clear: () => this.forget(box.key),
			changed: () => this.typed(box.key, field.value),
			flush: () => this.flush(),
			get text() {
				return field.value;
			},
		};
	}

	// `text` in the box, its `input` handlers told; none of it is kept again.
	put(box, text) {
		const { field } = box;
		if (field.value === text) return;
		field.value = text;
		box.putting = true;
		try {
			field.dispatchEvent(new Event("input", { bubbles: true }));
		}
		finally {
			box.putting = false;
		}
		if (box.restored) box.restored(text);
	}

	typed(key, text) {
		if (text) this.texts.set(key, text);
		else this.texts.delete(key);
		this.pending.set(key, text);
		this.schedule(SAVE_MS);
	}

	forget(key) {
		this.typed(key, "");
		this.flush();
	}

	schedule(ms) {
		this.clearTimeout(this.timer);
		this.timer = this.setTimeout(() => this.flush(), ms);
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
	received(drafts) {
		const kept = new Map(Object.entries(drafts && typeof drafts === "object" ? drafts : {}).filter(([, text]) => typeof text === "string" && text));
		for (const [key, text] of this.pending) {
			if (text) kept.set(key, text);
			else kept.delete(key);
		}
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
	}

	tellLoaded(box) {
		const loaded = box.loaded;
		box.loaded = null;
		if (loaded) loaded(this.text(box.key));
	}

	// Another viewer changed a draft: shown in the boxes not in use.
	changed(data) {
		if (!data || typeof data.key !== "string" || (this.client && data.by === this.client.clientId)) return;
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
		const doc = box.field.ownerDocument;
		return Boolean(doc) && doc.activeElement === box.field;
	}

	liveBoxes() {
		const live = [];
		for (const ref of this.boxes) {
			const box = ref.deref();
			if (box) live.push(box);
			else this.boxes.delete(ref);
		}
		return live;
	}
}

// The page's store: the shell connects it, every view keeps its boxes in it.
export const drafts = new DraftStore();

export function keepDraft(field, key, options) {
	return drafts.keep(field, key, options);
}

// Forgets `key`'s text once it was used, when the box that held it is gone (a dialog that answered with it).
export function forgetDraft(key) {
	drafts.forget(String(key));
}
