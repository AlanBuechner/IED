// prose.js - Markdown on a task or a scratch pad page (docs/36): its pictures and videos are the workspace's files, a link
// to a file opens it in IED, and T-12 is a link to that task.

import { h, replace } from "/ui-kit/dom.js";
import { showImage } from "/ui-kit/imageview.js";
import { renderMarkdown } from "/ui-kit/markdown.js";
import { fileLook, fileUrl } from "./model.js";

const SCHEME = /^[a-z][a-z0-9+.-]*:/i;

// A path of the workspace as Markdown has it: no spaces or brackets, which would end it.
export function pathLink(path) {
	return path.split("/").map((part) => encodeURIComponent(part).replace(/\(/g, "%28").replace(/\)/g, "%29")).join("/");
}

// The workspace path an address written in a page in `folder` ("" the workspace's own) names: one under .ied/ is from the
// workspace's folder, as the task board writes them. Null for a web address.
export function pathOfLink(address, folder) {
	if (!address || SCHEME.test(address) || address.startsWith("#")) return null;
	let path;
	try {
		path = decodeURIComponent(address.split("#")[0]);
	}
	catch {
		return null;
	}
	if (path.startsWith("/") || path.startsWith(".ied/")) return path.replace(/^\/+/, "");
	const parts = folder ? folder.split("/") : [];
	for (const part of path.split("/")) {
		if (part === "..") parts.pop();
		else if (part && part !== ".") parts.push(part);
	}
	return parts.join("/");
}

// What is put in a page for a file added to it.
export const fileMarkdown = (name, path) => (fileLook({ name }) === "file" ? "" : "!") + "[" + name.replace(/[\[\]]/g, "") + "](" + pathLink(path) + ")";

export class Prose {
	// context: {ied, wsId, folder, openTask(id)}
	constructor(context, className) {
		this.context = context;
		this.el = h("div.tk-prose" + (className ? "." + className : ""), { on: { click: (event) => this.clicked(event) } });
	}

	show(text) {
		replace(this.el, ...renderMarkdown(text, { code: (code, language) => this.colored(code, language) }));
		for (const image of this.el.querySelectorAll("img[src]")) this.locate(image);
		for (const box of this.el.querySelectorAll("input[data-task]")) box.disabled = true;
		this.linkTasks(this.el);
	}

	colored(code, language) {
		const element = h("code", null, code);
		const { ied } = this.context;
		const known = ied.contributions("languages").map((c) => c.value).find((l) => l.id === language || (l.fences || []).includes(language));
		if (known && ied.bindings.has("editor.colorize")) {
			ied.bindings.call("editor.colorize", { languageId: known.id, lines: code.split("\n") }).then((lines) => {
				element.innerHTML = lines.join("\n"); // the colorizer escapes the text it wraps
			}, () => {});
		}
		return element;
	}

	locate(image) {
		const path = pathOfLink(image.getAttribute("src"), this.context.folder);
		if (path === null) return;
		const url = fileUrl(this.context.wsId, path);
		const look = fileLook({ name: path });
		if (look === "video" || look === "audio") {
			image.replaceWith(h(look, { src: url, controls: true, preload: "metadata", title: image.getAttribute("alt") || path }));
			return;
		}
		image.setAttribute("src", url);
		image.dataset.path = path;
	}

	// The task ids in the text, as links.
	linkTasks(el) {
		const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, { acceptNode: (node) => (node.parentElement.closest("code, pre, a") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT) });
		const nodes = [];
		while (walker.nextNode()) if (/\bT-\d+\b/.test(walker.currentNode.data)) nodes.push(walker.currentNode);
		for (const node of nodes) {
			const parts = node.data.split(/\b(T-\d+)\b/);
			node.replaceWith(...parts.map((part, i) => (i % 2 ? h("a", { href: "#", dataset: { ticket: part } }, part) : document.createTextNode(part))));
		}
	}

	clicked(event) {
		const image = event.target.closest("img[data-path]");
		const link = event.target.closest("a[href]");
		if (link && link.dataset.ticket) {
			event.preventDefault();
			event.stopPropagation();
			this.context.openTask(link.dataset.ticket);
			return;
		}
		if (link) {
			event.stopPropagation();
			const path = pathOfLink(link.getAttribute("href"), this.context.folder);
			if (path === null) return;
			event.preventDefault();
			this.context.ied.files.open(path, { preview: false });
			return;
		}
		if (image) {
			event.stopPropagation();
			showImage({ src: image.getAttribute("src"), title: image.dataset.path });
		}
	}
}
