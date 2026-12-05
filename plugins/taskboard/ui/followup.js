// followup.js - what the owner sends a task's chat after it ran (docs/36 "A task and its chat"): Request Changes' and
// Continue's words, with files as a chat's composer takes them - the paper clip, a paste, a drop - each a chip until it is
// sent. On Send the files go to the task's folder as follow-up files (attach with `loose`), a video's stills with it.
// With a draft key the words and the files are kept until they are sent (docs/15 "Never lose input"): each file goes to
// the draft as it is added, and the dialog asked again - after Cancel, on a reload, on another device - has them back.

import { h, icon, replace } from "/ui-kit/dom.js";
import { drafts, keepDraft } from "/ui-kit/drafts.js";
import { fileLook, sentence, sizeText } from "./model.js";
import { carriesFiles, filesIn, nameOf, sendFile, stillsOf } from "./upload.js";

export const MOST_FILES = 16;

// Puts follow-up files that will not be sent in the trash.
export async function dropFollowUpFiles(store, paths) {
	for (const path of paths) {
		try {
			await store.ied.client.request("fs.delete", { wsId: store.wsId, path });
		}
		catch {
			// gone already, or kept: nothing names it
		}
	}
}

// Uploads `files` as task `id`'s follow-up files: [{name, path, mime, bytes, frames?}], as `changes` and `continue` take
// them. `note(text)` says how far it is. A file that fails stops it: the ones sent go to the trash, and it throws.
export async function sendFollowUpFiles(store, id, files, note = () => {}) {
	const sent = [];
	const paths = [];
	try {
		for (let i = 0; i < files.length; i++) {
			const file = files[i];
			const name = nameOf(file);
			const counted = files.length > 1 ? " (" + (i + 1) + " of " + files.length + ")" : "";
			const answer = await sendFile(store, { id, loose: true }, file, { progress: (share) => note("Sending " + name + counted + ": " + Math.round(share * 100) + "%") });
			paths.push(answer.path);
			const entry = { name, path: answer.path, mime: file.type || "application/octet-stream", bytes: file.size };
			if (file.type.startsWith("video/")) {
				note("Taking stills of " + name + " for the AI");
				const base = name.replace(/\.[^.]*$/, "");
				const stills = await stillsOf(file);
				entry.frames = [];
				for (let n = 0; n < stills.length; n++) {
					const picture = new File([stills[n].blob], base + "-still-" + (n + 1) + ".jpg", { type: "image/jpeg" });
					const still = await sendFile(store, { id, loose: true }, picture);
					paths.push(still.path);
					entry.frames.push(still.path);
				}
			}
			sent.push(entry);
		}
	}
	catch (e) {
		await dropFollowUpFiles(store, paths);
		throw e;
	}
	return sent;
}

// The paths a follow-up's files took, stills too.
export const pathsOf = (sent) => sent.flatMap((file) => [file.path, ...(file.frames || [])]);

// A follow-up's words and files. `send(text, files, note)` sends them - `files` File objects, or KeptFile for those the
// draft keeps (sendFile takes both), `note(text)` saying how far it is - and answers what it sent, or null to keep the
// dialog open (it said why itself); a throw is shown in the dialog. Resolves to that answer, or null when cancelled.
// Ctrl+Enter sends. With `draft` (a key, /ui-kit/drafts.js) the words and the files are kept until they are sent: a dialog
// cancelled or lost has them back when asked again (docs/15 "Never lose input").
export function followUpDialog({ title, message = "", placeholder = "", confirm = "Send", optional = false, sheet = false, draft = "", send }) {
	return new Promise((resolve) => {
		const previous = document.activeElement;
		// {file (a File, or the KeptFile once the draft keeps it), name, look, url, id (the kept file's), share (how much of
		// it is kept so far), keeping (a promise while it goes to the draft), stop (its AbortController), gone (taken off)}
		const items = [];
		let busy = false;
		const field = h("textarea.input-field.tk-dialog-text", { placeholder, "aria-label": title, rows: "5" });
		const kept = draft ? keepDraft(field, draft, { restored: (text) => field.setSelectionRange(text.length, text.length) }) : null;
		const chips = h("div.tk-followup-files", { hidden: true });
		const status = h("div.tk-followup-status", { role: "status", hidden: true });
		const picker = h("input", { type: "file", multiple: true, hidden: true, on: { change: () => {
			add([...picker.files]);
			picker.value = "";
		} } });
		const clip = h("button.btn.flat.tk-followup-attach", { title: "Attach files (or paste or drop them here)", on: { click: () => picker.click() } }, icon("attach"), "Attach Files");
		const sendButton = h("button.btn.primary", { on: { click: () => answer() } }, confirm);
		const cancel = h("button.btn", { on: { click: () => !busy && finish(null) } }, "Cancel");
		const finish = (result) => {
			veil.remove();
			if (unwatch) unwatch();
			for (const item of items) if (item.url && !item.id) URL.revokeObjectURL(item.url);
			if (previous && previous.isConnected) previous.focus({ preventScroll: true });
			resolve(result);
		};
		const say = (text, error) => {
			status.hidden = !text;
			status.textContent = text || "";
			status.classList.toggle("error", !!error);
		};
		const draw = () => {
			chips.hidden = !items.length;
			replace(chips, items.map((item) => {
				const keeping = !!item.keeping && !item.id;
				const size = sizeText(item.file.size);
				return h("span.tk-followup-file" + (keeping ? ".keeping" : ""), { title: item.name + " (" + size + ")" + (keeping ? ": keeping it with the draft, " + Math.round(item.share * 100) + "%" : "") },
					item.url ? h("img", { src: item.url, alt: "" }) : icon(item.look === "video" ? "device-camera-video" : "file"),
					h("span.ellip", null, item.name), h("span.muted", null, keeping ? Math.round(item.share * 100) + "%" : size),
					h("button.ib", { title: "Take it off", "aria-label": "Take " + item.name + " off", disabled: busy, on: { click: () => {
						takeOff(item);
						field.focus();
					} } }, icon("close")));
			}));
		};
		const takeOff = (item) => {
			items.splice(items.indexOf(item), 1);
			item.gone = true;
			if (item.url && !item.id) URL.revokeObjectURL(item.url);
			if (item.id) drafts.dropFile(draft, item.id);
			else if (item.stop) item.stop.abort();
			draw();
		};
		// A file the draft keeps, as a chip.
		const keptItem = (file) => ({ file, id: file.id, name: file.name, look: fileLook({ mime: file.type, name: file.name }), url: file.type.startsWith("image/") ? file.url : "" });
		// The draft's files, as the server has them: the ones it has and this dialog does not are shown, the ones it no longer
		// has (sent or taken off elsewhere) go; those still on their way stay.
		const match = (files) => {
			if (busy) return;
			const ids = new Set(files.map((file) => file.id));
			for (const item of [...items]) {
				if (item.id && !ids.has(item.id)) {
					items.splice(items.indexOf(item), 1);
					item.gone = true;
				}
			}
			for (const file of files) if (!items.some((item) => item.id === file.id)) items.push(keptItem(file));
			draw();
		};
		const add = (files) => {
			let over = 0;
			for (const file of files) {
				if (items.length >= MOST_FILES) {
					over++;
					continue;
				}
				const item = { file, name: nameOf(file), look: fileLook({ mime: file.type, name: file.name }), url: file.type.startsWith("image/") ? URL.createObjectURL(file) : "", share: 0 };
				items.push(item);
				if (draft) keep(item);
			}
			draw();
			say(over ? "At most " + MOST_FILES + " files go with a message." : "", !!over);
		};
		// The file goes to the draft as it is added, so a dialog closed or lost has it back. One the draft cannot keep is
		// still sent from here.
		const keep = (item) => {
			item.stop = new AbortController();
			const file = item.file;
			const local = item.url;
			item.keeping = drafts.keepFile(draft, file, {
				name: item.name,
				signal: item.stop.signal,
				progress: (share) => {
					item.share = share;
					if (!item.gone) draw();
				},
				kept: (keptFile) => {
					if (item.gone) {
						drafts.dropFile(draft, keptFile.id);
						return;
					}
					item.file = keptFile;
					item.id = keptFile.id;
					if (local) {
						URL.revokeObjectURL(local);
						item.url = keptFile.url;
					}
				},
			}).then(() => {
				if (!item.gone) draw();
			}, (e) => {
				if (item.gone) return;
				console.warn("IED: " + item.name + " was not kept with the draft:", e.message);
				item.keeping = null;
				draw();
			});
		};
		const enable = (on) => {
			for (const el of [field, clip, sendButton, cancel]) el.disabled = !on;
		};
		const answer = async () => {
			if (busy) return;
			const text = field.value.trim();
			if (!text && !optional) {
				field.focus();
				return;
			}
			busy = true;
			enable(false);
			draw();
			say(items.length ? "Sending..." : "");
			try {
				// A file still on its way to the draft goes from there once it is kept.
				await Promise.all(items.map((item) => item.keeping));
				const sent = await send(text, items.map((item) => item.file), (note) => say(note));
				if (sent) {
					if (kept) kept.clear();
					finish(sent);
					return;
				}
				say("");
			}
			catch (e) {
				say(sentence(e.message), true);
			}
			busy = false;
			enable(true);
			draw();
			field.focus();
		};
		field.addEventListener("paste", (event) => {
			const pasted = filesIn(event.clipboardData);
			if (!pasted.length || busy) return;
			event.preventDefault();
			add(pasted);
		});
		const box = h("div.popup.dialog.tk-followup" + (sheet ? ".sheet" : ""), {
			role: "dialog", "aria-modal": "true", "aria-label": title,
			on: {
				keydown: (event) => {
					event.stopPropagation();
					if (event.key === "Escape") {
						if (!busy) finish(null);
					}
					else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) answer();
					else return;
					event.preventDefault();
				},
				dragover: (event) => {
					if (busy || !carriesFiles(event.dataTransfer)) return;
					event.preventDefault();
					box.classList.add("drop-here");
				},
				dragleave: (event) => {
					if (!box.contains(event.relatedTarget)) box.classList.remove("drop-here");
				},
				drop: (event) => {
					box.classList.remove("drop-here");
					const dropped = filesIn(event.dataTransfer);
					if (!dropped.length || busy) return;
					event.preventDefault();
					add(dropped);
				},
			},
		}, h("div.dialog-title", null, title), message ? h("div.dialog-message", null, message) : null, field,
		h("div.tk-followup-bar", null, clip), chips, status,
		h("div.dialog-buttons", null, sendButton, cancel), picker);
		const veil = h("div.dialog-veil", { on: { mousedown: (event) => event.target === veil && !busy && finish(null) } }, box);
		const unwatch = draft ? drafts.watchFiles(draft, match) : null;
		if (draft) match(drafts.files(draft));
		document.body.append(veil);
		field.focus();
	});
}
