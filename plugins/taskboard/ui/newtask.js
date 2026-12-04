// newtask.js - New Task (docs/36): a title, what to do, where it goes, and files and links to begin with. Create puts it on
// the board; Create and Mark Ready puts it at the end of the queue too.

import { h, icon, replace } from "/ui-kit/dom.js";
import { isPhone, TaskActions } from "./actions.js";
import { linkIcon, linkTitle } from "./links.js";
import { MODES, modelText, PRIORITIES, sizeText, storeOf } from "./model.js";
import { carriesFiles, filesIn, nameOf, Uploads } from "./upload.js";

// `start`: {title, description, column, links}. Resolves to the new task's id, or null.
export function showNewTask(ied, start) {
	const store = storeOf(ied, ied.workspace.wsId);
	const actions = new TaskActions(ied, store);
	return new Promise((resolve) => {
		const previous = document.activeElement;
		const chosen = { links: (start.links || []).slice(), files: [], model: "", effort: "" };
		let busy = false;
		const finish = (id) => {
			veil.remove();
			stop();
			if (previous && previous.isConnected) previous.focus({ preventScroll: true });
			resolve(id);
		};
		const title = h("input.input-field", { type: "text", placeholder: "What should be done", "aria-label": "Title", spellcheck: "true", value: start.title || "" });
		const description = h("textarea.input-field.tk-dialog-text", { rows: "5", placeholder: "Details, in Markdown. Paste or drop pictures, videos and files here.", "aria-label": "Description", spellcheck: "true" });
		description.value = start.description || "";
		const column = h("select.input-field", { "aria-label": "Column" });
		const priority = h("select.input-field", { "aria-label": "Priority" }, PRIORITIES.map((p) => h("option", { value: p.id }, p.id === "none" ? "No priority" : p.label)));
		priority.value = "none";
		const mode = h("select.input-field", { "aria-label": "The AI should" }, MODES.map((m) => h("option", { value: m.id, title: m.title }, m.label)));
		const model = h("button.btn.tk-model", { title: "The model and effort the AI uses for this task", hidden: !ied.bindings.has("chat.modelMenu"), on: { click: () => pickModel() } });
		const picker = h("input", { type: "file", multiple: true, hidden: true, on: { change: () => {
			addFiles([...picker.files]);
			picker.value = "";
		} } });
		const extras = h("div.tk-new-extras");
		const problem = h("div.dialog-problem.c-error");
		const create = h("button.btn.primary", { title: "Ctrl+Enter", on: { click: () => make(false) } }, "Create");
		const ready = h("button.btn", { title: "Ctrl+Shift+Enter: the AI does it when its turn comes", on: { click: () => make(true) } }, icon("play"), "Create and Mark Ready");
		const cancel = h("button.btn", { on: { click: () => finish(null) } }, "Cancel");

		const columns = () => {
			const open = store.board.columns.filter((c) => c.kind === "open");
			const kept = column.value || start.column || "";
			replace(column, open.map((c) => h("option", { value: c.id }, c.title)));
			if (open.some((c) => c.id === kept)) column.value = kept;
		};
		const nameModel = () => {
			replace(model, icon("chip"), h("span.ellip", null, chosen.model || "Default model"));
			if (!ied.bindings.has("chat.modelLabel")) return;
			ied.bindings.call("chat.modelLabel", { wsId: store.wsId, use: "task", model: chosen.model, effort: chosen.effort, now: "" }).then((label) => {
				replace(model, icon("chip"), h("span.ellip", null, modelText(chosen.model, label)));
			}, () => {});
		};
		const pickModel = () => ied.bindings.call("chat.modelMenu", { at: model, wsId: store.wsId, use: "task", model: chosen.model, effort: chosen.effort, now: "", onChange: (change) => {
			Object.assign(chosen, change);
			nameModel();
		} }).catch((e) => {
			problem.textContent = e.message;
		});
		const addFiles = (files) => {
			chosen.files.push(...files);
			showExtras();
		};
		const showExtras = () => {
			const chip = (look, text, detail, remove) => h("span.chip.tk-extra", null, icon(look), h("span.ellip", null, text), detail ? h("span.muted", null, detail) : null,
				h("button.tk-label-x", { title: "Remove", "aria-label": "Remove " + text, on: { click: remove } }, icon("close")));
			replace(extras,
				chosen.links.map((link) => chip(linkIcon(link), linkTitle(link, store), "", () => {
					chosen.links = chosen.links.filter((l) => l !== link);
					showExtras();
				})),
				chosen.files.map((file) => chip(file.type.startsWith("video/") ? "device-camera-video" : file.type.startsWith("image/") ? "file-media" : "file", nameOf(file), sizeText(file.size), () => {
					chosen.files = chosen.files.filter((f) => f !== file);
					showExtras();
				})),
				h("button.btn.flat", { on: { click: () => picker.click() } }, icon("attach"), "Add Files"));
		};
		const make = async (thenReady) => {
			if (busy) return;
			if (!title.value.trim()) {
				problem.textContent = "Give it a title.";
				title.focus();
				return;
			}
			busy = true;
			create.disabled = true;
			ready.disabled = true;
			problem.textContent = "";
			try {
				const set = { title: title.value.trim(), description: description.value, priority: priority.value, mode: mode.value, model: chosen.model, effort: chosen.effort, links: chosen.links };
				const answer = await store.call("create", { set, column: column.value });
				// The task is there now: its files follow it, and a ready one is queued once the AI can see them.
				const uploads = new Uploads(store, (items) => {
					problem.className = "dialog-problem muted";
					problem.textContent = items.length ? "Adding " + items[0].name + " " + Math.round(items[0].share * 100) + "%" : "";
				}, (text) => ied.toast(text, { level: "error" }));
				if (chosen.files.length) await uploads.add({ id: answer.id }, chosen.files);
				if (thenReady) await actions.ready(answer.id);
				finish(answer.id);
			}
			catch (e) {
				busy = false;
				create.disabled = false;
				ready.disabled = false;
				problem.className = "dialog-problem c-error";
				problem.textContent = e.message;
			}
		};

		const box = h("div.popup.dialog.tk-new" + (isPhone() ? ".sheet" : ""), {
			role: "dialog", "aria-modal": "true", "aria-label": "New Task",
			on: {
				keydown: (event) => {
					event.stopPropagation();
					if (event.key === "Escape") finish(null);
					else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) make(event.shiftKey);
					else if (event.key === "Enter" && event.target === title) make(false);
					else return;
					event.preventDefault();
				},
				paste: (event) => {
					const files = filesIn(event.clipboardData);
					if (!files.length) return;
					event.preventDefault();
					addFiles(files);
				},
				dragover: (event) => {
					if (carriesFiles(event.dataTransfer)) event.preventDefault();
				},
				drop: (event) => {
					const files = filesIn(event.dataTransfer);
					if (!files.length) return;
					event.preventDefault();
					addFiles(files);
				},
			},
		}, h("div.dialog-title", null, "New Task"), title, description, extras,
		h("div.tk-new-row", null, column, priority, mode, model), problem,
		h("div.dialog-buttons", null, cancel, h("span.grow"), ready, create), picker);
		const veil = h("div.dialog-veil", { on: { mousedown: (event) => {
			// A click beside it closes it only while there is nothing to lose.
			if (event.target === veil && !title.value.trim() && !description.value.trim() && !chosen.files.length) finish(null);
		} } }, box);
		document.body.append(veil);
		// The columns come with the store's snapshot: at once while the board is open anywhere, else in a moment.
		const stop = store.on(() => columns());
		columns();
		nameModel();
		showExtras();
		title.focus();
		title.select();
	});
}
