// attachbar.js - the files a message will carry (docs/04 "Attachments and @-mentions"): each uploaded as soon as it is
// added (the paper clip, a paste, a drop) and shown as a chip above the text box - an image's picture, any other file's
// icon, name and size - with a button that takes it off. Bound to a draft key (bind), the files are kept with the
// draft as they come and back as chips when the chat is shown again - after a reload, on another device - until the
// message is sent (docs/15 "Never lose input"); a message being edited is bound to none.

import { h, icon, replace } from "/ui-kit/dom.js";
import { drafts } from "/ui-kit/drafts.js";

export const MOST_ATTACHMENTS = 16;
export const MOST_ATTACHMENT_BYTES = 20 * 1024 * 1024;

export function sizeText(bytes) {
	if (bytes < 1024) return bytes + " B";
	if (bytes < 1024 * 1024) return Math.ceil(bytes / 1024) + " KB";
	return (bytes / (1024 * 1024)).toFixed(1) + " MB";
}

// upload(file) -> Promise<{blobId} | null>; fileUrl(path): a workspace file's URL; changed(): the chips changed;
// refused(text): a file that cannot go.
// An item: {name, bytes, mime, blobId (uploaded here), path (the chat keeps it), kept (the KeptFile the draft keeps), id
// (the kept file's), failed, url, local (its url is this page's), done (a promise while it is on its way), removed (taken
// off by the owner)}.
export class AttachBar {
	constructor(upload, fileUrl, changed, refused) {
		this.upload = upload;
		this.fileUrl = fileUrl;
		this.changed = changed;
		this.refused = refused;
		this.items = [];
		this.key = null;
		this.unwatch = null;
		this.el = h("div.chat-attached", { hidden: true });
	}

	get count() {
		return this.items.length;
	}

	// The draft the chips are kept with from now on (null: none), its files shown; the same key again changes nothing.
	bind(key) {
		if (key === this.key) return;
		if (this.unwatch) this.unwatch();
		this.unwatch = null;
		this.clear();
		this.key = key;
		if (!key) return;
		this.unwatch = drafts.watchFiles(key, (files) => this.match(files));
		this.match(drafts.files(key));
	}

	// The draft's files as the server has them: the ones this bar does not show yet come, the ones gone (sent or taken off
	// elsewhere) go; those on their way stay.
	match(files) {
		const ids = new Set(files.map((file) => file.id));
		const before = this.items.length;
		this.items = this.items.filter((item) => !item.id || ids.has(item.id));
		let added = false;
		for (const file of files) {
			if (this.items.some((item) => item.id === file.id)) continue;
			this.items.push({ name: file.name, bytes: file.size, mime: file.type, kept: file, id: file.id, done: Promise.resolve(), url: file.type.startsWith("image/") ? file.url : null, local: false });
			added = true;
		}
		if (added || before !== this.items.length) this.render();
	}

	add(files) {
		for (const file of files) {
			if (this.items.length >= MOST_ATTACHMENTS) return this.refused("A message carries at most " + MOST_ATTACHMENTS + " files.");
			if (file.size > MOST_ATTACHMENT_BYTES) {
				this.refused(file.name + " is larger than 20 MB.");
				continue;
			}
			const item = { name: file.name || "pasted", bytes: file.size, mime: file.type || "application/octet-stream", blobId: null, failed: false, url: file.type.startsWith("image/") ? URL.createObjectURL(file) : null, local: true };
			const key = this.key;
			item.done = this.upload(file).then((answer) => {
				if (answer) item.blobId = answer.blobId;
				else item.failed = true;
				this.render();
				// Kept with the draft from the blob the server has now: nothing is sent twice.
				if (answer && key) return this.keepWith(key, item, () => drafts.keepBlob(key, answer.blobId, item.name, item.mime, { kept: (file) => this.kept(key, item, file) }));
				return null;
			});
			this.items.push(item);
		}
		this.render();
	}

	// Files the chat keeps already (a queued message's, back in the box): sent again by their path, and kept with the
	// draft as copies.
	keep(attachments) {
		const key = this.key;
		for (const attachment of attachments) {
			const item = { name: attachment.name, bytes: attachment.bytes, path: attachment.path, mime: attachment.mime, done: Promise.resolve(),
				url: attachment.mime.startsWith("image/") ? this.fileUrl(attachment.path) : null, local: false };
			if (key) item.done = this.keepWith(key, item, () => drafts.keepPath(key, attachment.path, attachment.name, attachment.mime, { kept: (file) => this.kept(key, item, file) }));
			this.items.push(item);
		}
		this.render();
	}

	// `keeping()` keeps the item's file with draft `key`; one the draft cannot keep is still sent from here.
	keepWith(key, item, keeping) {
		return keeping().catch((e) => {
			if (!item.removed) console.warn("IED: " + item.name + " was not kept with the draft:", e.message);
		});
	}

	// The draft keeps the item's file now (told before the views watching the draft are); one taken off meanwhile goes.
	kept(key, item, file) {
		if (item.removed) return drafts.dropFile(key, file.id);
		item.kept = file;
		item.id = file.id;
		return null;
	}

	remove(item) {
		this.items = this.items.filter((each) => each !== item);
		item.removed = true;
		if (item.local && item.url) URL.revokeObjectURL(item.url);
		if (item.id && this.key) drafts.dropFile(this.key, item.id);
		this.render();
	}

	// What chat.send carries once every upload is done; the failed ones are left out. A file only the draft has (kept
	// before a reload) goes as a blob of its copy.
	async sent() {
		await Promise.all(this.items.map((item) => item.done));
		const going = this.items.filter((item) => item.blobId || item.path || item.kept);
		return Promise.all(going.map(async (item) => {
			if (item.path) return { path: item.path, name: item.name, mime: item.mime };
			if (item.blobId) return { blobId: item.blobId, name: item.name };
			return { blobId: await item.kept.blobOf(), name: item.name };
		}));
	}

	// The chips taken away (the draft keeps its files).
	clear() {
		for (const item of this.items) if (item.local && item.url) URL.revokeObjectURL(item.url);
		this.items = [];
		this.render();
	}

	// The message went with draft `key`'s files: forgotten, and its chips gone when they are still shown.
	used(key) {
		if (key) drafts.forget(key);
		if (key === this.key) this.clear();
	}

	render() {
		this.el.hidden = !this.items.length;
		replace(this.el, ...this.items.map((item) => {
			const ready = item.blobId || item.path || item.kept;
			const state = item.failed ? ".failed" : ready ? "" : ".uploading";
			const picture = item.url ? h("img", { src: item.url, alt: "" }) : icon("file");
			const why = item.failed ? "The upload failed: remove it and add it again" : ready ? item.name : "Uploading " + item.name;
			return h("span.chat-attach" + state, { title: why }, picture, h("span.ellip", null, item.name), h("span.muted", null, sizeText(item.bytes)),
				h("button.ib", { title: "Remove", "aria-label": "Remove " + item.name, on: { click: () => this.remove(item) } }, icon("close")));
		}));
		this.changed();
	}
}
