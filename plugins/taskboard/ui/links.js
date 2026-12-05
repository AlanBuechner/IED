// links.js - what a task is about (docs/36): planning boards, files, folders, chats, other tasks and web pages, each found
// with a picker and opened where it belongs.

import { icon } from "/ui-kit/dom.js";
import { promptDialog } from "/ui-kit/dialog.js";
import { showPicker } from "/ui-kit/picker.js";
import { LINK_KINDS, sentence, shownColumn } from "./model.js";

const MOST_FOUND = 100;

const nameOf = (path) => path.split("/").pop();
const boardName = (path) => nameOf(path).replace(/\.iedboard$/, "");

export function linkTitle(link, store) {
	if (link.title) return link.title;
	if (link.kind === "task") {
		const task = store.task(link.ref);
		return task ? link.ref + " " + task.title : link.ref;
	}
	if (link.kind === "board") return boardName(link.ref);
	if (link.kind === "file" || link.kind === "folder") return nameOf(link.ref) || link.ref;
	return link.ref;
}

export const linkIcon = (link) => (LINK_KINDS[link.kind] || LINK_KINDS.file).icon;

// What a path of the workspace is linked as.
export const linkOfPath = (path) => (/\.iedboard$/i.test(path) ? { kind: "board", ref: path, title: boardName(path) } : { kind: "file", ref: path });

// A tab's link: a document, a planning board, a chat or another task; null for any other.
export function linkOfTab(ref, title) {
	const at = ref.indexOf(":");
	const kind = ref.slice(0, at);
	const rest = ref.slice(at + 1);
	if (kind === "board") return { kind: "board", ref: rest, title: boardName(rest) };
	if (kind === "chat") return rest === "new" ? null : { kind: "chat", ref: rest, title: title || "Chat" };
	if (kind === "task") return { kind: "task", ref: rest };
	if (kind === "doc" || kind === "image" || kind === "mdpreview") return /^file:/i.test(rest) ? null : linkOfPath(rest);
	return null;
}

export function openLink(ied, link) {
	if (link.kind === "board") ied.tabs.open("board:" + link.ref, { preview: false });
	else if (link.kind === "file") ied.files.open(link.ref, { preview: false });
	else if (link.kind === "folder") ied.commands.run("ied.explorer.openInFileExplorer", { path: link.ref, kind: "folder" });
	else if (link.kind === "chat") ied.tabs.open("chat:" + link.ref, { preview: false });
	else if (link.kind === "task") ied.tabs.open("task:" + link.ref, { preview: false });
	else window.open(link.ref, "_blank", "noopener,noreferrer");
}

const has = (text, query) => query.toLowerCase().split(/\s+/).filter(Boolean).every((word) => text.toLowerCase().includes(word));

async function filesMatching(ied, wsId, query, signal) {
	return (await ied.client.request("fs.files", { wsId, query, maxResults: MOST_FOUND }, { signal })).files.map((f) => f.path);
}

// The folders of the files found, each once, those named like the query first.
export function foldersOf(paths, query) {
	const folders = new Set();
	for (const path of paths) {
		const parts = path.split("/").slice(0, -1);
		for (let i = parts.length; i > 0; i--) folders.add(parts.slice(0, i).join("/"));
	}
	const score = (folder) => (nameOf(folder).toLowerCase().includes(query.toLowerCase()) ? 0 : 1);
	return [...folders].sort((a, b) => score(a) - score(b) || a.length - b.length);
}

function pickFrom(placeholder, provide) {
	return new Promise((resolve) => showPicker({ placeholder, provide, pick: (item) => resolve(item.link) }));
}

// Asks for a link of `kind`; calls `add(link)` with what is chosen.
export async function pickLink(ied, store, kind, exceptId, add) {
	const wsId = store.wsId;
	const item = (link, label, detail) => ({ label, detail, icon: icon(linkIcon(link)), link });
	let link = null;
	try {
		if (kind === "board") {
			const boards = (await ied.client.request("ied.board/list", { wsId })).boards || [];
			link = await pickFrom("Planning board", async (text) => boards.filter((b) => has((b.title || boardName(b.path)) + " " + b.path, text)).map((b) => item({ kind: "board" }, b.title || boardName(b.path), b.path)).map((row) => Object.assign(row, { link: { kind: "board", ref: row.detail, title: row.label } })));
		}
		else if (kind === "file") {
			link = await pickFrom("File", async (text, signal) => (text.trim() ? await filesMatching(ied, wsId, text.trim(), signal) : []).map((path) => Object.assign(item({ kind: "file" }, nameOf(path), path), { link: linkOfPath(path) })));
		}
		else if (kind === "folder") {
			link = await pickFrom("Folder", async (text, signal) => (text.trim() ? foldersOf(await filesMatching(ied, wsId, text.trim(), signal), text.trim()) : []).map((path) => Object.assign(item({ kind: "folder" }, nameOf(path), path), { link: { kind: "folder", ref: path } })));
		}
		else if (kind === "chat") {
			const chats = (await ied.client.request("chat.list", { wsId })).chats || [];
			link = await pickFrom("Chat", async (text) => chats.filter((c) => has((c.title || "Chat") + " " + (c.section || ""), text)).map((c) => Object.assign(item({ kind: "chat" }, c.title || "Chat", c.section || ""), { link: { kind: "chat", ref: c.chatId, title: c.title || "Chat" } })));
		}
		else if (kind === "task") link = await pickTask(store, exceptId, "Task");
		else {
			const url = await promptDialog({ title: "Link a Web Page", placeholder: "https://", confirm: "Link", check: (text) => (/^https?:\/\/\S+$/i.test(text) ? "" : "An address that begins with http:// or https://"), draft: "taskboard.linkPage" });
			link = url ? { kind: "url", ref: url } : null;
		}
	}
	catch (e) {
		ied.toast("Cannot list them: " + sentence(e.message), { level: "error" });
		return;
	}
	if (link) add(link);
}

export function pickTask(store, exceptId, placeholder) {
	return pickFrom(placeholder, async (text) => [...store.board.tasks.values()].filter((t) => t.id !== exceptId && !t.archived && has(t.id + " " + t.title, text)).map((t) => ({
		label: t.id + " " + t.title, detail: shownColumn(store.board, t).title, icon: icon("project"), link: { kind: "task", ref: t.id },
	})));
}
