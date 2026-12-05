// editorview.js - a server document in Monaco ("doc:<path>" tabs; F-EDT-1, docs/10): DocumentSync keeps the text with
// the server, the lease decides who types (a bar offers "Edit Here" to the others), typing pins a preview tab, the tab
// shows unsaved changes, and Ctrl+S saves (an untitled file asks where to, untitled.js; until then it is saved where it
// is as it is typed). Language features come from the language servers (language.js), and the links written in the text
// open on a middle click or a Ctrl+click (editorlinks.js); Ctrl held over the code keeps underlining the symbols that
// have a definition as the pointer moves (definitionlinks.js), and the hovers let the pointer through meanwhile
// (hoverpassthrough.js). A file
// mixing line endings opens read-only: Monaco would make them one kind and the positions it reports would no longer be
// the server's.

import { h, icon, replace } from "/ui-kit/dom.js";
import { DocumentSync } from "/ui-kit/docsync.js";
import { themeName } from "./monaco.js";
import { optionsOf } from "./editorsettings.js";
import { ChangeMargin } from "./changemargin.js";
import { displayPath, isFileUri } from "/ui-kit/fileuris.js";
import { isUntitled, saveUntitledAs } from "./untitled.js";
import { keepDefinitionLinksAsking } from "./definitionlinks.js";
import { letHoversPassWhileLinking } from "./hoverpassthrough.js";

const NOTICE_MS = 8000;
// An untitled file is saved this long after its last edit (untitled.js): it lives in the local state, not the workspace.
const UNTITLED_SAVE_MS = 1000;
// Narrower than this an editor is not laid out yet (a hidden or just-opened tab).
const MIN_REVEAL_WIDTH = 40;

export class CodeEditor {
	// `editors`: the page's open editors (editors.js); `features`: the language servers' (language.js).
	constructor(ctx, path, monaco, editors, features) {
		this.ctx = ctx;
		this.ied = ctx.ied;
		this.path = path;
		this.monaco = monaco;
		this.editors = editors;
		this.features = features;
		this.detach = null;
		this.attachments = [];    // what Editors.attach added, disposed with the editor
		this.model = null;
		this.applying = false;
		this.mixedEndings = false;
		this.untitled = isUntitled(path);
		this.untitledTimer = 0;
		this.bar = h("div.ed-bar", { hidden: true });
		this.host = h("div.ed-fill.code-host");
		ctx.el.append(this.bar, this.host);
		this.editor = monaco.editor.create(this.host, editorOptions(monaco));
		keepDefinitionLinksAsking(this.editor);
		this.stopHoverPassing = letHoversPassWhileLinking(this.editor);
		this.margin =new ChangeMargin(this.editor, this.ied.client, (message, e) => this.ied.report(message, e));
		this.editor.onDidFocusEditorText(() => this.focused());
		this.editor.onDidScrollChange((event) => {
			if (event.scrollTopChanged) this.scrolled();
		});
		this.editor.onDidChangeCursorPosition((event) => {
			this.changed();
			if (event.source !== "modelChange" && this.editor.hasTextFocus()) this.editors.visited(this);
		});
		this.sync = new DocumentSync(this.ied.client, this.target(), { onState: (state) => this.stateChanged(state) });
		editors.add(this);
		this.sync.open(ctx.wsId, path).catch((e) => this.openFailed(e));
	}

	openFailed(e) {
		if (e.data && e.data.reason === "binary") return this.binary(e.data.size);
		return this.problem(e.code === "not_found" ? "There is no file " + this.path + "." : "The document could not be opened: " + e.message);
	}

	// A binary file is not loaded as text (docs/10 "doc.open"): the viewers plugins have for it are offered in its place
	// (the hex view of any file), or its text read-only.
	binary(size) {
		const views = new Set(["doc"]);
		const viewers = this.ied.files.viewers(this.path).reverse().filter((v) => !views.has(v.view) && views.add(v.view));
		const openIn = (view) => {
			this.ied.files.open(this.path, { preview: false, view });
			this.ctx.tab.close();
		};
		const overlay = h("div.ed-binary", { role: "status" },
			h("div", null, (isFileUri(this.path) ? displayPath(this.path) : this.path) + " is a binary file" + (size >= 0 ? " (" + sizeText(size) + ")" : "") + "; the text editor shows text."),
			h("div.ed-binary-buttons", null,
				viewers.map((v, i) => h("button.btn" + (i === 0 ? ".primary" : ""), { on: { click: () => openIn(v.view) } }, "Open in " + v.title)),
				h("button.btn", {
					on: {
						click: () => {
							overlay.remove();
							this.sync.open(this.ctx.wsId, this.path, { binary: true }).catch((err) => this.openFailed(err));
						},
					},
				}, "Show Its Text, Read-only")));
		this.host.append(overlay);
	}

	dispose() {
		cancelAnimationFrame(this.scrollFrame);
		if (this.untitledTimer) {
			clearTimeout(this.untitledTimer);
			this.sync.save().catch(() => {});
		}
		this.editors.delete(this);
		if (this.detach) this.detach();
		for (const dispose of this.attachments) if (typeof dispose === "function") dispose();
		this.margin.dispose();
		this.sync.dispose();
		this.stopHoverPassing();
		this.editor.dispose();
		if (this.model) this.model.dispose();
	}

	focus() {
		this.editor.focus();
	}

	// The top line shown, once a frame, for the views that follow this editor (editor.scrolled: a Markdown preview).
	scrolled() {
		if (this.scrollFrame) return;
		this.scrollFrame = requestAnimationFrame(() => {
			this.scrollFrame = 0;
			const ranges = this.editor.getVisibleRanges();
			if (!ranges.length) return;
			const first = ranges[0].startLineNumber;
			const top = this.editor.getTopForLineNumber(first);
			const next = this.editor.getTopForLineNumber(first + 1);
			const part = next > top ? Math.min(1, Math.max(0, (this.editor.getScrollTop() - top) / (next - top))) : 0;
			this.ied.bindings.emit("editor.scrolled", { path: this.path, line: first - 1 + part });
		});
	}

	// ---------------------------------------------------------------------------------------------------------------
	// What DocumentSync drives

	target() {
		return {
			setText: (text) => this.setText(text),
			applyRemote: (changes) => this.applyRemote(changes),
			setReadOnly: (readOnly) => this.setReadOnly(readOnly),
		};
	}

	// A snapshot of the text this editor shows already (another view of the document subscribed, and the server sent the
	// topic's snapshot again) leaves the model as it is: setting it would lose the cursor and the undo history.
	setText(text) {
		this.mixedEndings = /\r\n/.test(text) && /(^|[^\r])\n/.test(text);
		this.applying = true;
		const first = !this.model;
		if (first) this.model = this.takeModel(text);
		else if (this.model.getValue() !== text) this.model.setValue(text);
		this.applying = false;
		this.setReadOnly(!this.sync.holdsLease);
		if (!first) return;
		this.detach = this.features.attach(this);
		this.editors.ready(this);
	}

	// The document's model: a new one, or the one a peek made of the file (language.js).
	takeModel(text) {
		const uri = isFileUri(this.path) ? this.monaco.Uri.parse(this.path) : this.monaco.Uri.from({ scheme: "ied", authority: this.ctx.wsId, path: "/" + this.path });
		let model = this.monaco.editor.getModel(uri);
		if (model) {
			model.setValue(text);
			this.monaco.editor.setModelLanguage(model, this.sync.languageId);
		}
		else model = this.monaco.editor.createModel(text, this.sync.languageId, uri);
		model.updateOptions({ bracketColorizationOptions: { enabled: false, independentColorPoolPerBracketType: false } });
		model.onDidChangeContent((event) => this.edited(event));
		this.editor.setModel(model);
		return model;
	}

	// Shows a place: a position or a range (Monaco's), centered when it is out of view. An editor not laid out yet (a
	// tab just opened) would scroll sideways to fit the place into no width, so it shows the place again once it has one.
	reveal(selection) {
		if (!selection) return;
		const range = selection.startLineNumber !== undefined ? selection
			: { startLineNumber: selection.lineNumber, startColumn: selection.column, endLineNumber: selection.lineNumber, endColumn: selection.column };
		this.editor.setSelection({ selectionStartLineNumber: range.startLineNumber, selectionStartColumn: range.startColumn, positionLineNumber: range.startLineNumber, positionColumn: range.startColumn });
		this.editor.layout();
		if (this.editor.getLayoutInfo().contentWidth > MIN_REVEAL_WIDTH) this.editor.revealRangeInCenterIfOutsideViewport(range);
		else this.revealOnLayout(range);
		this.editor.focus();
	}

	revealOnLayout(range) {
		const waiting = this.editor.onDidLayoutChange((layout) => {
			if (layout.contentWidth <= MIN_REVEAL_WIDTH) return;
			waiting.dispose();
			this.editor.setScrollLeft(0);
			this.editor.revealRangeInCenterIfOutsideViewport(range);
		});
	}

	applyRemote(changes) {
		this.applying = true;
		this.model.applyEdits(changes.map((change) => ({ range: toRange(this.monaco, change.range), text: change.text })));
		this.applying = false;
		this.changed();
		this.margin.changed();
	}

	setReadOnly(readOnly) {
		this.editor.updateOptions({ readOnly: readOnly || this.mixedEndings, readOnlyMessage: { value: this.readOnlyReason() } });
		this.showBar();
		this.changed();   // the status bar's "Read-only" follows the lease too
	}

	// The person typed: Monaco's changes refer to the text before them, as the protocol's do.
	edited(event) {
		if (this.applying) return;
		this.sync.localEdit(event.changes.map((change) => ({ range: fromRange(change.range), text: change.text })));
		this.ctx.tab.pin();
		this.changed();
		this.margin.changed();
		if (this.untitled) {
			clearTimeout(this.untitledTimer);
			this.untitledTimer = setTimeout(() => {
				this.untitledTimer = 0;
				this.sync.save().catch(() => {});
			}, UNTITLED_SAVE_MS);
		}
	}

	// ---------------------------------------------------------------------------------------------------------------
	// The lease, the bar, saving

	focused() {
		this.ied.context.set("editorLanguage", this.sync.languageId);
		this.editors.touch(this);
		this.editors.visited(this);
		if (this.sync.docId && this.sync.holder === null && !this.sync.readOnly) this.sync.takeLease().catch((e) => this.ied.report("the lease: " + e.message, e));
		this.changed();
	}

	readOnlyReason() {
		if (this.sync.readOnly) return this.sync.readOnlyReason || "This file is outside the workspace; IED shows it read-only.";
		if (this.mixedEndings) return "This file mixes line endings (CRLF and LF); it opens read-only until they are one kind.";
		return "Another window is editing this document. Use Edit Here to take over.";
	}

	// The document's language as the server names it now, once Monaco knows it: a language a plugin brings later is
	// registered when the contributions are read again, and applied then (index.js).
	applyLanguage() {
		const model = this.model;
		if (!model || model.isDisposed() || model.getLanguageId() === this.sync.languageId) return;
		if (!this.monaco.languages.getLanguages().some((language) => language.id === this.sync.languageId)) return;
		this.monaco.editor.setModelLanguage(model, this.sync.languageId);
		if (this.editors.last() === this) this.ied.context.set("editorLanguage", this.sync.languageId);
		this.features.prepare(this);
		this.changed();
	}

	stateChanged(state) {
		if (state.language) this.applyLanguage();
		if (state.renamed && state.renamed !== this.path) this.moveTo(state.renamed);
		if (state.baselineMoved) this.margin.refresh(this.sync.docId);
		this.ctx.tab.setDirty(state.dirty);
		if (state.notice) this.notice(state.notice);
		if (state.error) this.problem(state.error);
		this.showBar();
	}

	showBar() {
		if (this.noticeText) return;
		const sync = this.sync;
		if (sync.readOnly) this.setBar("lock", sync.readOnlyReason ? "Read-only: " + sync.readOnlyReason : "Read-only: " + displayPath(this.path) + " is outside the workspace.", null);
		else if (this.mixedEndings) this.setBar("warning", "This file mixes line endings (CRLF and LF), so it is read-only here.", null);
		else if (sync.docId && sync.holder && !sync.holdsLease) this.setBar("lock", "Read-only: another window is editing this document.", h("button.btn", { on: { click: () => this.takeOver() } }, "Edit Here"));
		else if (sync.diskChanged) this.setBar("warning", sync.diskChanged === "deleted" ? "The file was deleted on disk; saving writes it again." : "The file changed on disk while you edit it here; saving replaces it.", null);
		else this.bar.hidden = true;
	}

	setBar(glyph, text, action) {
		replace(this.bar, icon(glyph), h("span", null, text), action);
		this.bar.hidden = false;
	}

	notice(text) {
		this.noticeText = text;
		this.setBar("info", text, null);
		setTimeout(() => {
			this.noticeText = null;
			this.showBar();
		}, NOTICE_MS);
	}

	// The file was renamed: the document now lives at `path`, so its tab does - once this editor's edits are on the
	// server, so the new tab's snapshot has them.
	moveTo(path) {
		this.sync.settled().then(() => {
			this.ied.tabs.open("doc:" + path, { preview: false });
			this.ctx.tab.close();
		});
	}

	takeOver() {
		this.sync.takeLease().then(() => this.editor.focus(), (e) => this.ied.report("taking over the document: " + e.message, e));
	}

	// Ctrl+S; an untitled file asks where it goes in the workspace first.
	save() {
		const write = () => this.sync.save().catch((e) => this.ied.report("saving " + this.path + ": " + e.message, e));
		if (!this.untitled) return write();
		clearTimeout(this.untitledTimer);
		this.untitledTimer = 0;
		return saveUntitledAs(this.ied, this.path, write).then((moved) => {
			if (moved) this.untitled = false;
		});
	}

	problem(message) {
		replace(this.host, h("div.ed-problem", null, message));
	}

	// ---------------------------------------------------------------------------------------------------------------
	// For the status bar

	position() {
		const at = this.editor.getPosition();
		return at ? { line: at.lineNumber, col: at.column } : null;
	}

	describe() {
		const model = this.model;
		if (!model) return null;
		const options = model.getOptions();
		return {
			position: this.position(),
			eol: model.getEOL() === "\r\n" ? "CRLF" : "LF",
			indent: options.insertSpaces ? "Spaces: " + options.tabSize : "Tabs",
			language: this.sync.languageId,
			readOnly: this.editor.getOption(this.monaco.editor.EditorOption.readOnly),
		};
	}

	changed() {
		this.editors.changed();
	}
}

function toRange(monaco, range) {
	return new monaco.Range(range.start.line + 1, range.start.col + 1, range.end.line + 1, range.end.col + 1);
}

function fromRange(range) {
	return { start: { line: range.startLineNumber - 1, col: range.startColumn - 1 }, end: { line: range.endLineNumber - 1, col: range.endColumn - 1 } };
}

function sizeText(bytes) {
	if (bytes < 1024) return bytes + " bytes";
	const mb = bytes / (1024 * 1024);
	return mb < 1 ? Math.round(bytes / 1024) + " KB" : (mb < 100 ? mb.toFixed(1) : Math.round(mb)) + " MB";
}

// The theme's code font and whether the page is a phone's (the settings' defaults in editorsettings.js).
export function editorEnvironment() {
	const style = getComputedStyle(document.documentElement);
	return {
		fontSize: parseInt(style.getPropertyValue("--font-size-code"), 10) || 13,
		lineHeight: parseInt(style.getPropertyValue("--line-height-code"), 10) || 18,
		phone: window.matchMedia("(max-width: 719px)").matches,
	};
}

// VS defaults (docs/15, F-EDT-30): tabs, indentation guides; the editor settings' defaults until the workspace's arrive
// (editorsettings.js); fonts from the theme tokens. The right-click menu is IED's (editormenu.js), not Monaco's. An
// embedded editor starts from them too (embedded.js).
export function editorOptions(monaco) {
	const style = getComputedStyle(document.documentElement);
	return Object.assign({
		theme: themeName(),
		automaticLayout: true,
		fixedOverflowWidgets: true,
		fontFamily: style.getPropertyValue("--font-mono").trim(),
		insertSpaces: false,
		detectIndentation: true,
		tabSize: 4,
		guides: { indentation: true },
		scrollBeyondLastLine: false,
		smoothScrolling: false,
		readOnly: true,
		"semanticHighlighting.enabled": true,
		mouseMiddleClickAction: "openLink",
		contextmenu: false,
	}, optionsOf(null, editorEnvironment()));
}
