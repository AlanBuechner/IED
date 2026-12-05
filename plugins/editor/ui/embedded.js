// embedded.js - the editor's text editor in another plugin's view (editor.embed, docs/02 "Client bindings as built";
// the task board's scratch pad, docs/36): Monaco as a document tab has it - the workspace's editor settings, the editor's
// keys while it has the focus (the context key embeddedEditorFocus), its right-click menu - on text the caller keeps. It
// knows no file: no language server, breakpoints, inline chat or navigation history.

import { editorOptions } from "./editorview.js";

let made = 0;

// The open embedded editors: the one of a tab (its `ref`) is the one the editor's commands act on while that tab is
// active (index.js activeMonaco), and the status bar describes it.
export class Embeds {
	// `attach(editor)`: what every embedded editor gets (the settings, the right-click menu), returning its disposer;
	// `changed()`: the status bar's cue.
	constructor(ied, attach, changed) {
		this.ied = ied;
		this.attach = attach;
		this.changed = changed;
		this.open = new Set();
		this.focusedOne = null;
	}

	make(monaco, args) {
		const editor = new EmbeddedEditor(this, monaco, args);
		this.open.add(editor);
		editor.detach = this.attach(editor);
		return editor.handle();
	}

	byRef(ref) {
		if (!ref) return null;
		return [...this.open].reverse().find((editor) => editor.ctx.ref === ref) || null;
	}

	focused(editor, has) {
		if (has) this.focusedOne = editor;
		else if (this.focusedOne === editor) this.focusedOne = null;
		this.ied.context.set("embeddedEditorFocus", this.focusedOne ? true : undefined);
		this.changed();
	}

	closed(editor) {
		this.open.delete(editor);
		if (this.focusedOne === editor) this.focused(editor, false);
		else this.changed();
	}
}

export class EmbeddedEditor {
	constructor(embeds, monaco, args) {
		if (!args || !args.el || typeof args.onEdit !== "function") throw new Error("editor.embed needs {el, wsId, onEdit}");
		this.embeds = embeds;
		this.ied = embeds.ied;
		this.monaco = monaco;
		this.args = args;
		this.ctx = { wsId: args.wsId, ref: args.ref || null };
		this.features = null;   // no language server: the right-click menu has no fixes to offer
		// What wins over the workspace's editor settings (editorsettings.js): the caller's wrapping.
		this.overrides = args.wordWrap ? { wordWrap: args.wordWrap } : {};
		this.applying = false;
		this.disposed = false;
		this.detach = null;
		// editor.css: what an embedded editor shows unlike a document's (its placeholder wraps).
		args.el.classList.add("embedded-editor");
		// No completions pop up as words are typed: with no language server they would only offer the text's own words.
		this.editor = monaco.editor.create(args.el, Object.assign(editorOptions(monaco), this.overrides, {
			placeholder: args.placeholder || undefined,
			ariaLabel: args.label || "Text editor",
			quickSuggestions: false,
			suggestOnTriggerCharacters: false,
			wordBasedSuggestions: "off",
		}));
		const uri = monaco.Uri.from({ scheme: "ied-embed", authority: args.wsId || "page", path: "/" + (args.path || "text"), query: String(++made) });
		this.model = monaco.editor.createModel(args.text || "", args.languageId || "plaintext", uri);
		this.endingsOf(args.text || "");
		this.model.updateOptions({ bracketColorizationOptions: { enabled: false, independentColorPoolPerBracketType: false } });
		this.editor.setModel(this.model);
		this.listeners = [
			this.model.onDidChangeContent((event) => {
				if (this.applying) return;
				args.onEdit(event.changes.map((change) => ({ range: fromRange(change.range), text: change.text })));
			}),
			this.editor.onKeyDown((event) => {
				if (args.onKey && args.onKey(event.browserEvent)) {
					event.preventDefault();
					event.stopPropagation();
				}
			}),
			this.editor.onDidFocusEditorText(() => this.embeds.focused(this, true)),
			this.editor.onDidBlurEditorText(() => this.embeds.focused(this, false)),
			this.editor.onDidChangeCursorPosition(() => this.embeds.changed()),
		];
	}

	// What the caller holds.
	handle() {
		return {
			text: () => this.model.getValue(),
			setText: (text) => this.setText(text),
			applyRemote: (changes) => this.applyRemote(changes),
			setReadOnly: (readOnly, reason) => this.setReadOnly(readOnly, reason),
			selection: () => this.selection(),
			replace: (from, to, text) => this.replace(from, to, text),
			select: (from, to) => this.select(from, to),
			indentLines: () => this.editor.trigger("ied", "editor.action.indentLines", null),
			focus: () => this.editor.focus(),
			hasFocus: () => this.editor.hasTextFocus(),
			layout: () => this.editor.layout(),
			dispose: () => this.dispose(),
		};
	}

	// The text the server has: a snapshot of what is shown already changes nothing (the carets and undo stay).
	setText(text) {
		if (this.model.getValue() === text) return;
		const { from, to } = this.selection();
		this.applying = true;
		this.model.setValue(text);
		this.endingsOf(text);
		this.applying = false;
		this.select(Math.min(from, text.length), Math.min(to, text.length), false);
	}

	// The text's own line endings, LF when it has none: Monaco would make a new line CRLF on Windows, and the text would
	// no longer be the server's.
	endingsOf(text) {
		const crlf = /\r\n/.test(text);
		const eol = this.monaco.editor.EndOfLineSequence;
		const was = this.applying;
		this.applying = true;
		this.model.setEOL(crlf ? eol.CRLF : eol.LF);
		this.applying = was;
	}

	applyRemote(changes) {
		this.applying = true;
		this.model.applyEdits(changes.map((change) => ({ range: toRange(this.monaco, change.range), text: change.text })));
		this.applying = false;
	}

	setReadOnly(readOnly, reason) {
		this.editor.updateOptions({ readOnly: !!readOnly, readOnlyMessage: { value: reason || "Read-only." } });
		this.embeds.changed();
	}

	// The main caret's selection as offsets in the text, the earlier first, and how many carets there are.
	selection() {
		const selection = this.editor.getSelection();
		if (!selection) return { from: 0, to: 0, carets: 0 };
		return { from: this.model.getOffsetAt(selection.getStartPosition()), to: this.model.getOffsetAt(selection.getEndPosition()), carets: this.editor.getSelections().length };
	}

	// As if typed: one undo step, the caret after the new text.
	replace(from, to, text) {
		if (this.editor.getOption(this.monaco.editor.EditorOption.readOnly)) return false;
		const range = this.rangeOf(from, to);
		this.editor.pushUndoStop();
		// The caret after the new text as the model has it (its line endings may differ from the text's).
		this.editor.executeEdits("ied", [{ range, text, forceMoveMarkers: true }], (inverse) => {
			const put = inverse[0].range;
			return [new this.monaco.Selection(put.endLineNumber, put.endColumn, put.endLineNumber, put.endColumn)];
		});
		this.editor.pushUndoStop();
		this.editor.revealPositionInCenterIfOutsideViewport(this.editor.getPosition());
		return true;
	}

	select(from, to, reveal = true) {
		const range = this.rangeOf(from, to);
		this.editor.setSelection(range);
		if (reveal) this.editor.revealRangeInCenterIfOutsideViewport(range);
	}

	rangeOf(from, to) {
		const start = this.model.getPositionAt(Math.max(0, from));
		const end = this.model.getPositionAt(Math.max(0, to));
		return new this.monaco.Range(start.lineNumber, start.column, end.lineNumber, end.column);
	}

	save() {
		return this.args.onSave ? this.args.onSave() : undefined;
	}

	// The rows the caller puts at the top of the right-click menu (editormenu.js).
	menuRows() {
		return this.args.menu ? this.args.menu() || [] : [];
	}

	// For the status bar, as a document tab's editor says it (editorview.js describe).
	describe() {
		const at = this.editor.getPosition();
		const options = this.model.getOptions();
		return {
			position: at ? { line: at.lineNumber, col: at.column } : null,
			eol: this.model.getEOL() === "\r\n" ? "CRLF" : "LF",
			indent: options.insertSpaces ? "Spaces: " + options.tabSize : "Tabs",
			language: this.model.getLanguageId(),
			readOnly: this.editor.getOption(this.monaco.editor.EditorOption.readOnly),
		};
	}

	dispose() {
		if (this.disposed) return;
		this.disposed = true;
		for (const listener of this.listeners) listener.dispose();
		if (typeof this.detach === "function") this.detach();
		this.embeds.closed(this);
		this.editor.dispose();
		this.model.dispose();
		this.args.el.classList.remove("embedded-editor");
	}
}

function toRange(monaco, range) {
	return new monaco.Range(range.start.line + 1, range.start.col + 1, range.end.line + 1, range.end.col + 1);
}

function fromRange(range) {
	return { start: { line: range.startLineNumber - 1, col: range.startColumn - 1 }, end: { line: range.endLineNumber - 1, col: range.endColumn - 1 } };
}
