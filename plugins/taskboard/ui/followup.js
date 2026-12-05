// followup.js - what the owner sends a task's chat after it ran (docs/36 "A task and its chat"): Request Changes' and
// Continue's words, with files as a chat's composer takes them - the paper clip, a paste, a drop - each a chip until it is
// sent. On Send the files go to the task's folder as follow-up files (attach with `loose`), a video's stills with it.

import { h, icon, replace } from "/ui-kit/dom.js";
import { keepDraft } from "/ui-kit/drafts.js";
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

// A follow-up's words and files. `send(text, files, note)` sends them - `files` the File objects, `note(text)` saying how
// far it is - and answers what it sent, or null to keep the dialog open (it said why itself); a throw is shown in the
// dialog. Resolves to that answer, or null when cancelled. Ctrl+Enter sends. With `draft` (a key, /ui-kit/drafts.js) the
// words are kept until they are sent: a dialog cancelled or lost has them back when asked again (docs/15 "Never lose input").
export function followUpDialog({ title, message = "", placeholder = "", confirm = "Send", optional = false, sheet = false, draft = "", send }) {
	return new Promise((resolve) => {
		const previous = document.activeElement;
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
			for (const item of items) if (item.url) URL.revokeObjectURL(item.url);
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
			replace(chips, items.map((item) => h("span.tk-followup-file", { title: item.name + " (" + sizeText(item.file.size) + ")" },
				item.url ? h("img", { src: item.url, alt: "" }) : icon(item.look === "video" ? "device-camera-video" : "file"),
				h("span.ellip", null, item.name), h("span.muted", null, sizeText(item.file.size)),
				h("button.ib", { title: "Take it off", "aria-label": "Take " + item.name + " off", disabled: busy, on: { click: () => {
					items.splice(items.indexOf(item), 1);
					if (item.url) URL.revokeObjectURL(item.url);
					draw();
					field.focus();
				} } }, icon("close")))));
		};
		const add = (files) => {
			let over = 0;
			for (const file of files) {
				if (items.length >= MOST_FILES) {
					over++;
					continue;
				}
				items.push({ file, name: nameOf(file), look: fileLook({ mime: file.type, name: file.name }), url: file.type.startsWith("image/") ? URL.createObjectURL(file) : "" });
			}
			draw();
			say(over ? "At most " + MOST_FILES + " files go with a message." : "", !!over);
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
		document.body.append(veil);
		field.focus();
	});
}
