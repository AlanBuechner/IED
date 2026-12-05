// scratchfield.js - where a scratch pad page is written (docs/36 "The scratch pad"): the Editor's text editor, lent by
// the editor plugin (editor.embed: line numbers, white space, indentation, carets on several lines, the editor's keys),
// or a plain text box when that plugin is off. Both are the same handle to the page: text(), setText, applyRemote,
// setReadOnly, selection() -> {from, to, carets}, replace, select, indentLines, focus, hasFocus, layout, dispose. And
// the keys a list has in either: Enter goes on with it, Tab indents an item.

import { h } from "/ui-kit/dom.js";
import { applyChanges } from "/ui-kit/textedits.js";
import { changeBetween, offsetAt } from "./model.js";

const LIST_ITEM = /^(\s*)([-*+]|\d{1,9}[.)])(\s+)(\[[ xX]\]\s+)?(.*)$/;
const ITEM_HEAD = /^(\s*)([-*+]|\d{1,9}[.)])(\s+)(\[[ xX]\]\s+)?/;

// The page's field in `el`: the editor when the editor plugin lends it, else a text box. `args`: {ied, wsId, ref, text,
// label, placeholder, onEdit(changes), onKey(event) -> taken, onSave(), menu() -> rows}.
export async function makeField(el, args) {
	const { ied } = args;
	if (ied.bindings.has("editor.embed")) {
		try {
			const field = await ied.bindings.call("editor.embed", {
				el, wsId: args.wsId, ref: args.ref, text: args.text, languageId: "markdown", path: args.path, placeholder: args.placeholder.replace(/\s*\n+\s*/g, " "),
				wordWrap: "on", label: args.label, onEdit: args.onEdit, onKey: args.onKey, onSave: args.onSave, menu: args.menu,
			});
			field.editor = true;
			return field;
		}
		catch (e) {
			ied.report("the scratch pad's editor did not load, so the page is a text box: " + e.message, e);
		}
	}
	return new TextBox(el, args);
}

// Where `offset` is in the text `changes` made of `text` (a cursor, kept where it was).
export function movedOffset(text, changes, offset) {
	let moved = offset;
	for (const change of changes) {
		const from = offsetAt(text, change.range.start);
		const to = offsetAt(text, change.range.end);
		if (to <= offset) moved += change.text.length - (to - from);
		else if (from < offset) moved += from + change.text.length - offset;
	}
	return moved;
}

// Enter at `at` on a list item's line: what goes in ({from, to, text}) - the next item's marker, or nothing in place of
// an empty item's (the list ends) - or null on any other line.
export function listEnter(text, at) {
	const from = text.lastIndexOf("\n", at - 1) + 1;
	const item = LIST_ITEM.exec(text.slice(from, at));
	if (!item) return null;
	if (!item[5]) return { from, to: at, text: "" };
	const mark = /\d/.test(item[2]) ? parseInt(item[2], 10) + 1 + item[2].slice(-1) : item[2];
	return { from: at, to: at, text: "\n" + item[1] + mark + item[3] + (item[4] ? "[ ] " : "") };
}

// Whether Tab at `at` indents the list item it is in: the caret is not past the start of the item's text.
export function tabIndentsItem(text, at) {
	const from = text.lastIndexOf("\n", at - 1) + 1;
	const next = text.indexOf("\n", at);
	const item = ITEM_HEAD.exec(text.slice(from, next < 0 ? text.length : next));
	return !!item && at - from <= item[0].length;
}

// The lines from `from` to `to` indented (a tab each) or outdented (a tab or up to four spaces each): {start, end, text}
// to put in place of start..end, and how far the first line moved.
export function indentedLines(text, from, to, outdent) {
	const start = text.lastIndexOf("\n", from - 1) + 1;
	const last = to > from && text[to - 1] === "\n" ? to - 1 : to;
	const next = text.indexOf("\n", last);
	const end = next < 0 ? text.length : next;
	const before = text.slice(start, end).split("\n");
	const lines = before.map((line) => (outdent ? line.replace(/^(\t| {1,4})/, "") : "\t" + line));
	return { start, end, text: lines.join("\n"), first: lines[0].length - before[0].length };
}

// The plain text box (no editor plugin): the same handle as the editor's.
class TextBox {
	constructor(el, args) {
		this.args = args;
		this.last = args.text || "";
		this.area = h("textarea.tk-scratch-text", { "aria-label": args.label, spellcheck: "true", placeholder: args.placeholder, readOnly: true, on: {
			input: () => this.typed(),
			keydown: (event) => this.key(event),
		} });
		this.area.value = this.last;
		el.append(this.area);
	}

	text() {
		return this.area.value;
	}

	typed() {
		const changes = changeBetween(this.last, this.area.value);
		if (!changes.length) return;
		this.last = this.area.value;
		this.args.onEdit(changes);
	}

	key(event) {
		if (this.args.onKey && this.args.onKey(event)) {
			event.preventDefault();
			event.stopPropagation();
			return;
		}
		if (event.key !== "Tab" || event.ctrlKey || event.altKey || event.metaKey || this.area.readOnly) return;
		event.preventDefault();
		this.indent(event.shiftKey);
	}

	// Tab and Shift+Tab: the selected lines (the caret's) in or out.
	indent(outdent) {
		const { selectionStart, selectionEnd, value } = this.area;
		const lines = indentedLines(value, selectionStart, selectionEnd, outdent);
		this.area.setRangeText(lines.text, lines.start, lines.end, "end");
		this.area.setSelectionRange(Math.max(lines.start, selectionStart + lines.first), Math.max(lines.start, selectionEnd + lines.text.length - (lines.end - lines.start)));
		this.typed();
	}

	indentLines() {
		this.indent(false);
	}

	setText(text) {
		if (text === this.area.value) return;
		const { selectionStart, selectionEnd, scrollTop } = this.area;
		this.last = text;
		this.area.value = text;
		if (this.hasFocus()) this.area.setSelectionRange(Math.min(selectionStart, text.length), Math.min(selectionEnd, text.length));
		this.area.scrollTop = scrollTop;
	}

	applyRemote(changes) {
		const before = this.area.value;
		const { selectionStart, selectionEnd, scrollTop } = this.area;
		this.last = applyChanges(before, changes);
		this.area.value = this.last;
		if (this.hasFocus()) this.area.setSelectionRange(movedOffset(before, changes, selectionStart), movedOffset(before, changes, selectionEnd));
		this.area.scrollTop = scrollTop;
	}

	setReadOnly(readOnly) {
		this.area.readOnly = !!readOnly;
	}

	selection() {
		return { from: this.area.selectionStart, to: this.area.selectionEnd, carets: 1 };
	}

	replace(from, to, text) {
		if (this.area.readOnly) return false;
		this.area.setRangeText(text, from, to, "end");
		this.typed();
		return true;
	}

	select(from, to) {
		this.area.setSelectionRange(from, to);
	}

	focus() {
		this.area.focus({ preventScroll: true });
	}

	hasFocus() {
		return document.activeElement === this.area;
	}

	layout() {}

	dispose() {
		this.area.remove();
	}
}
