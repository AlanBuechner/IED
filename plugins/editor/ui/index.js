// index.js - the editor plugin's UI module (docs/02 "UI modules"): the views its manifest names (SolutionExplorer,
// Output, EditorStatus), the "doc:<path>" tab kind (Monaco, or a read-only view when Monaco is not installed), and the
// handlers of its commands, which act on the view they came from (menu args) or the last one used.

import { h, replace } from "/ui-kit/dom.js";
import { Explorer } from "./explorer.js";
import { Output as OutputView, remember as rememberOutputSource } from "./output.js";
import { DocumentView } from "./document.js";
import { CodeEditor, editorEnvironment } from "./editorview.js";
import { isUntitled, newUntitled, untitledClosed } from "./untitled.js";
import { Editors } from "./editors.js";
import { loadMonaco, languagesChanged } from "./monaco.js";
import { colorize, languageOf } from "./colorize.js";
import { EditorSettings } from "./editorsettings.js";
import { Diagnostics } from "./diagnostics.js";
import { LanguageFeatures } from "./language.js";
import { ErrorList as ErrorListView } from "./errorlist.js";
import { FindInFiles as FindInFilesView } from "./findinfiles.js";
import { findCounterpart } from "./headersource.js";
import { followCounterparts } from "./counterpartfollow.js";
import { showGoToAll } from "./gotoall.js";
import { showPicker } from "/ui-kit/picker.js";
import { fileName } from "/ui-kit/fileuris.js";
import { TaskState, TaskToolbar as TaskToolbarView, TaskStatus as TaskStatusView } from "./tasks.js";
import { DebugState, BreakpointState, DebugToolbar as DebugToolbarView, framePath, hoverExpression } from "./debug.js";
import { BreakpointMargin } from "./breakpointmargin.js";
import { CallStack as CallStackView, Locals as LocalsView, Watch as WatchView, Threads as ThreadsView, BreakpointsWindow } from "./debugviews.js";
import { DiagnosticTools as DiagnosticToolsView } from "./diagtools.js";
import { InlineChats } from "./inlinechat.js";
import { attachEditorMenu } from "./editormenu.js";
import { Embeds } from "./embedded.js";

const explorers = new Set();
const outputs = new Set();
const errorLists = new Set();
const finders = new Set();
const editors = new Editors();
let embeds = null;   // the editor in other plugins' views (editor.embed)
let diagnostics = null;
let features = null;
let tasks = null;
let debug = null;
let breakpoints = null;

function last(set) {
	return [...set].pop() || null;
}

export function activate(ied) {
	addStylesheet(ied.plugin.base + "ui/editor.css");
	diagnostics = new Diagnostics(ied);
	tasks = new TaskState(ied);
	debug = new DebugState(ied);
	breakpoints = new BreakpointState(ied);
	debug.onStop = (frame) => goTo(ied, { path: framePath(frame), line: frame.line, col: frame.column });
	const status = () => {
		ied.context.set("statusState", statusState(tasks, debug));
		ied.context.set("taskRunning", tasks.runs.size > 0 || undefined);
	};
	tasks.on(status);
	debug.on(status);
	const settings = new EditorSettings(ied, editorEnvironment);
	editors.attach((editor) => settings.bind(editor));
	editors.attach((editor) => {
		breakpoints.follow(editor.ctx.wsId);
		debug.follow(editor.ctx.wsId);
		const margin = new BreakpointMargin(editor, editor.monaco, breakpoints, debug);
		debugHover(editor.monaco, editor.model.getLanguageId());
		const relabeled = editor.model.onDidChangeLanguage((change) => debugHover(editor.monaco, change.newLanguage));
		return () => {
			margin.dispose();
			relabeled.dispose();
		};
	});
	const inline = new InlineChats(ied, editors);
	editors.attach((editor) => inline.attach(editor));
	editors.attach((editor) => attachEditorMenu(ied, editor));
	// The editor in another plugin's view (docs/02 "Client bindings as built"): the settings and the right-click menu,
	// as a document tab's; the status bar follows it as it follows them.
	embeds = new Embeds(ied, (editor) => {
		const unbind = settings.bind(editor);
		const unmenu = attachEditorMenu(ied, editor);
		return () => {
			unbind();
			unmenu();
		};
	}, () => editors.changed());
	ied.bindings.provide("editor.embed", async (args) => embeds.make(await loadMonaco(ied), args));
	ied.commands.handle("ied.editor.inlineChat", () => inline.start(currentEditor(ied)));
	ied.commands.handle("ied.editor.inlineChatAccept", () => inline.accept());
	ied.contributions.on(() => relabel(ied));
	followCounterparts(ied);
	ied.tabs.kind("doc", { view: "TextDocument", title: fileName, icon: (path) => ied.icons.fileSpec(fileName(path)), resource: (path) => path });
	const pathOf = (args) => (args && args.path !== undefined ? args.path : last(explorers) && last(explorers).selected() ? last(explorers).selected().path : null);
	ied.bindings.provide("editor.colorize", (args) => colorize(ied, args));
	ied.commands.handle("ied.editor.toggleWhitespace", () => settings.toggleWhitespace(ied.workspace.wsId));
	ied.commands.handle("ied.editor.toggleWordWrap", () => settings.toggleWordWrap(ied.workspace.wsId));
	for (const [command, action] of EDITOR_ACTIONS) ied.commands.handle(command, () => runEditorAction(ied, { id: action }));
	ied.commands.handle("ied.editor.cutLine", () => cutLine(ied));
	ied.commands.handle("ied.editor.toggleAllOutlining", () => toggleAllOutlining(ied));
	ied.commands.handle("ied.explorer.open", (args) => {
		const path = pathOf(args);
		if (path) ied.files.open(path, { preview: false });
	});
	ied.commands.handle("ied.explorer.openWith", (args) => openWith(ied, pathOf(args)));
	ied.commands.handle("ied.explorer.refresh", () => Promise.all([...explorers].map((e) => e.reload())));
	ied.commands.handle("ied.explorer.collapseAll", () => explorers.forEach((e) => e.tree.collapseAll()));
	ied.commands.handle("ied.explorer.copyPath", (args) => copy(fullPath(ied, pathOf(args))));
	ied.commands.handle("ied.explorer.copyRelativePath", (args) => copy(pathOf(args) || ""));
	ied.commands.handle("ied.explorer.projectSettings", (args) => openProjectSettings(ied, args));
	ied.commands.handle("ied.explorer.openInFileExplorer", (args) => revealPath(ied, args && args.kind === "solution" ? "" : pathOf(args)));
	ied.commands.handle("ied.explorer.openContainingFolder", (args) => revealPath(ied, pathOf(args)));
	ied.commands.handle("ied.explorer.search", () => ied.commands.run("shell.showView", { id: "ied.explorer" }).then(() => requestAnimationFrame(() => last(explorers) && last(explorers).focusSearch())));
	for (const [command, slot] of [["ied.explorer.buildProject", "build"], ["ied.explorer.rebuildProject", "rebuild"], ["ied.explorer.cleanProject", "clean"], ["ied.explorer.testProject", "test"]]) {
		ied.commands.handle(command, (args) => runProjectTask(ied, tasks, slot, args));
	}
	const explorer = () => last(explorers);
	ied.commands.handle("ied.explorer.newFile", () => explorer() && explorer().create("file"));
	ied.commands.handle("ied.explorer.newFolder", () => explorer() && explorer().create("folder"));
	ied.commands.handle("ied.explorer.rename", () => explorer() && explorer().rename(explorer().selected()));
	ied.commands.handle("ied.explorer.delete", () => explorer() && explorer().remove(explorer().selected()));
	ied.commands.handle("ied.explorer.addFolderAsProject", () => explorer() && explorer().addFolderAsProject(explorer().selected()));
	ied.commands.handle("ied.explorer.addExistingFolder", () => explorer() && explorer().addExistingFolder());
	ied.commands.handle("ied.explorer.moveProject", () => explorer() && explorer().moveProject(explorer().selected()));
	ied.commands.handle("ied.explorer.removeProject", () => explorer() && explorer().removeProject(explorer().selected()));
	ied.commands.handle("ied.output.clear", () => last(outputs) && last(outputs).clear());
	ied.commands.handle("ied.output.toggleWrap", () => last(outputs) && last(outputs).toggleWrap());
	ied.commands.handle("ied.editor.save", () => {
		const embedded = embeds.byRef(ied.context.get("activeTab"));
		if (embedded) return embedded.save();
		const editor = editors.byRef(ied.context.get("activeTab")) || editors.last();
		return editor ? editor.save() : undefined;
	});
	ied.commands.handle("ied.editor.saveAll", () => Promise.all(editors.all().filter((e) => e.sync.dirty).map((e) => e.save())));
	ied.commands.handle("ied.editor.newFile", () => newUntitled(ied));
	ied.tabs.onClose("doc", (ref) => isUntitled(ref.slice("doc:".length)) && untitledClosed(ied, ref));
	ied.commands.handle("ied.editor.goTo", (args) => goTo(ied, args));
	ied.commands.handle("ied.editor.open", (args) => openFromOutside(ied, args));
	ied.commands.handle("ied.task.build", () => tasks.run({ slot: "build" }));
	ied.commands.handle("ied.task.rebuild", () => tasks.run({ slot: "rebuild" }));
	ied.commands.handle("ied.task.clean", () => tasks.run({ slot: "clean" }));
	// VS's Build / Rebuild / Clean Solution: every project's task of the slot, one run on the server (docs/06).
	for (const [command, slot] of [["ied.task.buildSolution", "build"], ["ied.task.rebuildSolution", "rebuild"], ["ied.task.cleanSolution", "clean"]]) {
		ied.commands.handle(command, () => tasks.run({ slot, solution: true }));
	}
	ied.commands.handle("ied.task.pickStartup", () => pickStartup(ied));
	ied.commands.handle("ied.debug.start", () => debug.start());
	ied.commands.handle("ied.debug.stop", () => debug.stop());
	ied.commands.handle("ied.debug.restart", () => debug.restart());
	ied.commands.handle("ied.debug.pause", () => debug.control("pause"));
	ied.commands.handle("ied.debug.stepOver", () => debug.control("next"));
	ied.commands.handle("ied.debug.stepInto", () => debug.control("stepIn"));
	ied.commands.handle("ied.debug.stepOut", () => debug.control("stepOut"));
	ied.commands.handle("ied.debug.toggleBreakpoint", () => toggleBreakpoint());
	ied.commands.handle("ied.debug.windows", () => ied.commands.run("shell.showView", { id: "ied.breakpoints" }));
	ied.commands.handle("ied.task.start", () => tasks.run({ slot: "run" }));
	ied.commands.handle("ied.task.test", () => tasks.run({ slot: "test", solution: true }));
	ied.commands.handle("ied.task.cancel", () => tasks.cancelAll());
	ied.commands.handle("ied.task.stop", () => tasks.stopAll());
	ied.commands.handle("ied.task.restart", () => tasks.restart());
	ied.commands.handle("ied.task.setStartup", (args) => (args && args.name && args.kind !== "solution" ? tasks.setStartup(args.name) : pickStartup(ied)));
	ied.commands.handle("ied.task.showResult", () => (tasks.ended && tasks.ended.status === "failed" && !tasks.runs.size ? ied.commands.run("shell.showView", { id: "ied.errors" }) : ied.commands.run("shell.showView", { id: "ied.output" })));
	ied.commands.handle("ied.output.show", (args) => showOutput(ied, args && args.sourceId));
	ied.commands.handle("ied.find.inFiles", () => findInFiles(ied));
	ied.commands.handle("ied.editor.goToAll", () => showGoToAll(ied, (target) => goTo(ied, target)));
	ied.commands.handle("ied.editor.toggleHeader", () => toggleHeader(ied));
	ied.commands.handle("ied.editor.openCounterpartBeside", (args) => openCounterpartBeside(ied, args));
	ied.commands.handle("ied.editor.action", (args) => runEditorAction(ied, args));
	ied.commands.handle("ied.navigate.back", () => goTo(ied, editors.navigation.back()));
	ied.commands.handle("ied.navigate.forward", () => goTo(ied, editors.navigation.forward()));
}

// The status bar's color (docs/15): blue while a task runs, the debugging color while a session lives, red after a
// failed run, else plain.
function statusState(tasks, debug) {
	if (tasks.runs.size) return "building";
	if (debug.live()) return "debugging";
	return tasks.ended && tasks.ended.status === "failed" ? "failed" : "idle";
}

// While the program is stopped, a hover shows the value of the expression under it (VS DataTips), beside the language
// server's hover. One provider per language.
const hoverLanguages = new Set();
// The plugins' contributions changed: a language a plugin brought (the workspace trusted) reaches Monaco, and each open
// editor takes the language its document has now (doc.language).
async function relabel(ied) {
	try {
		if (await languagesChanged(ied)) for (const editor of editors.all()) editor.applyLanguage();
	}
	catch (e) {
		ied.report("the plugins' languages did not reach the editors: " + e.message, e);
	}
}

function debugHover(monaco, language) {
	if (hoverLanguages.has(language)) return;
	hoverLanguages.add(language);
	monaco.languages.registerHoverProvider(language, {
		provideHover: async (model, position) => {
			if (!debug.stopped()) return null;
			const expression = hoverExpression(model.getLineContent(position.lineNumber), position.column - 1);
			if (!expression) return null;
			const value = await debug.evaluate(expression.text, "hover");
			if (value.error || value.result === undefined) return null;
			return {
				range: new monaco.Range(position.lineNumber, expression.start + 1, position.lineNumber, expression.end + 1),
				contents: [{ value: "```\n" + expression.text + " = " + value.result + (value.type ? "  (" + value.type + ")" : "") + "\n```" }],
			};
		},
	});
}

// F9: a breakpoint on the current editor's line comes or goes.
function toggleBreakpoint() {
	const editor = editors.last();
	const at = editor ? editor.position() : null;
	if (at && !/^[a-z]+:/i.test(editor.path)) breakpoints.toggle(editor.path, at.line - 1);
}

function currentEditor(ied) {
	return editors.byRef(ied.context.get("activeTab")) || editors.last();
}

// The Monaco editor the editor's text commands act on: the one another plugin's active tab shows (editor.embed), else
// the current document's.
function activeMonaco(ied) {
	return (embeds && embeds.byRef(ied.context.get("activeTab"))) || currentEditor(ied);
}

// A Monaco action on the current editor ({id}): the shell takes Ctrl+K as a chord's first key, so the editor's own
// Ctrl+K chords come back through here.
// Visual Studio's editor commands (docs/15 "The editor's keys") as Monaco's actions; their keys are the manifest's.
const EDITOR_ACTIONS = [
	["ied.editor.commentSelection", "editor.action.addCommentLine"],
	["ied.editor.uncommentSelection", "editor.action.removeCommentLine"],
	["ied.editor.toggleLineComment", "editor.action.commentLine"],
	["ied.editor.toggleBlockComment", "editor.action.blockComment"],
	["ied.editor.formatDocument", "editor.action.formatDocument"],
	["ied.editor.formatSelection", "editor.action.formatSelection"],
	["ied.editor.trimTrailingWhitespace", "editor.action.trimTrailingWhitespace"],
	["ied.editor.duplicate", "editor.action.copyLinesDownAction"],
	["ied.editor.deleteLine", "editor.action.deleteLines"],
	["ied.editor.moveLinesUp", "editor.action.moveLinesUpAction"],
	["ied.editor.moveLinesDown", "editor.action.moveLinesDownAction"],
	["ied.editor.insertLineAbove", "editor.action.insertLineBefore"],
	["ied.editor.insertLineBelow", "editor.action.insertLineAfter"],
	["ied.editor.makeLowercase", "editor.action.transformToLowercase"],
	["ied.editor.makeUppercase", "editor.action.transformToUppercase"],
	["ied.editor.joinLines", "editor.action.joinLines"],
	["ied.editor.sortLines", "editor.action.sortLinesAscending"],
	["ied.editor.expandSelection", "editor.action.smartSelect.expand"],
	["ied.editor.contractSelection", "editor.action.smartSelect.shrink"],
	["ied.editor.insertNextMatchingCaret", "editor.action.addSelectionToNextFindMatch"],
	["ied.editor.insertAllMatchingCarets", "editor.action.selectHighlights"],
	["ied.editor.insertCaretAbove", "editor.action.insertCursorAbove"],
	["ied.editor.insertCaretBelow", "editor.action.insertCursorBelow"],
	["ied.editor.boxSelectUp", "cursorColumnSelectUp"],
	["ied.editor.boxSelectDown", "cursorColumnSelectDown"],
	["ied.editor.boxSelectLeft", "cursorColumnSelectLeft"],
	["ied.editor.boxSelectRight", "cursorColumnSelectRight"],
	["ied.editor.goToBrace", "editor.action.jumpToBracket"],
	["ied.editor.selectToBrace", "editor.action.selectToBracket"],
	["ied.editor.goToLine", "editor.action.gotoLine"],
	["ied.editor.find", "actions.find"],
	["ied.editor.replace", "editor.action.startFindReplaceAction"],
	["ied.editor.findNext", "editor.action.nextMatchFindAction"],
	["ied.editor.findPrevious", "editor.action.previousMatchFindAction"],
	["ied.editor.findNextSelected", "editor.action.nextSelectionMatchFindAction"],
	["ied.editor.completeWord", "editor.action.triggerSuggest"],
	["ied.editor.parameterInfo", "editor.action.triggerParameterHints"],
	["ied.editor.quickInfo", "editor.action.showHover"],
	["ied.editor.quickActions", "editor.action.quickFix"],
	["ied.editor.rename", "editor.action.rename"],
	["ied.editor.goToDefinition", "editor.action.revealDefinition"],
	["ied.editor.goToDeclaration", "editor.action.revealDeclaration"],
	["ied.editor.peekDefinition", "editor.action.peekDefinition"],
	["ied.editor.cut", "editor.action.clipboardCutAction"],
	["ied.editor.copy", "editor.action.clipboardCopyAction"],
	["ied.editor.paste", "editor.action.clipboardPasteAction"],
	["ied.editor.goToImplementation", "editor.action.goToImplementation"],
	["ied.editor.findAllReferences", "editor.action.goToReferences"],
	["ied.editor.toggleOutlining", "editor.toggleFold"],
	["ied.editor.collapseToDefinitions", "editor.foldAll"],
	["ied.editor.stopOutlining", "editor.unfoldAll"],
	["ied.editor.zoomIn", "editor.action.fontZoomIn"],
	["ied.editor.zoomOut", "editor.action.fontZoomOut"],
	["ied.editor.zoomReset", "editor.action.fontZoomReset"],
];

// Cut Line (Ctrl+L): the whole lines the selection touches.
function cutLine(ied) {
	const editor = activeMonaco(ied);
	if (!editor) return;
	const ed = editor.editor;
	const selection = ed.getSelection();
	const last = ed.getModel().getLineCount();
	const end = selection.endLineNumber < last ? { line: selection.endLineNumber + 1, column: 1 } : { line: last, column: ed.getModel().getLineMaxColumn(last) };
	ed.setSelection(new editor.monaco.Selection(selection.startLineNumber, 1, end.line, end.column));
	ed.focus();
	ed.trigger("ied", "editor.action.clipboardCutAction", null);
}

// Toggle All Outlining (Ctrl+M, Ctrl+L): everything folded, or nothing, flipping each time.
function toggleAllOutlining(ied) {
	const editor = activeMonaco(ied);
	if (!editor) return;
	editor.allFolded = !editor.allFolded;
	runEditorAction(ied, { id: editor.allFolded ? "editor.foldAll" : "editor.unfoldAll" });
}

function runEditorAction(ied, args) {
	const editor = activeMonaco(ied);
	if (!editor || !args || !args.id) return undefined;
	editor.editor.focus();
	return editor.editor.getAction(args.id) ? editor.editor.getAction(args.id).run() : editor.editor.trigger("ied", args.id, null);
}

async function toggleHeader(ied) {
	const editor = currentEditor(ied);
	if (!editor) return;
	const pairs = ied.contributions("headerSourcePairs").map((c) => c.value);
	const found = await findCounterpart(ied.client, editor.ctx.wsId, editor.path, pairs);
	if (found) {
		ied.tabs.open("doc:" + found, { preview: false });
		(await editors.whenReady("doc:" + found)).focus();
	}
	else ied.toast("There is no header or code file for " + editor.path.slice(editor.path.lastIndexOf("/") + 1) + ".");
}

// The header or code file of the file a tab strip's button names, or the editor's, in the group beside and tethered
// (docs/15 "Tethered tabs"): showing either shows the other, and where its pair says `follow`, it follows the file the
// other group shows (counterpartfollow.js).
async function openCounterpartBeside(ied, args) {
	const editor = currentEditor(ied);
	const path = args && args.path ? args.path : editor ? editor.path : null;
	if (!path) return;
	const pairs = ied.contributions("headerSourcePairs").map((c) => c.value);
	const found = await findCounterpart(ied.client, args && args.path ? ied.workspace.wsId : editor.ctx.wsId, path, pairs);
	if (!found) {
		ied.toast("There is no header or code file for " + path.slice(path.lastIndexOf("/") + 1) + ".");
		return;
	}
	ied.tabs.openBeside("doc:" + path, "doc:" + found, { tether: true });
}

// Open With... (VS): the file in the text editor or in a viewer a plugin has for it; the one a plain open uses is marked.
function openWith(ied, path) {
	if (!path) return;
	const viewers = ied.files.viewers(path);
	const usual = ied.files.refFor(path);
	const views = new Set(["doc"]);
	const choices = [{ label: "Text Editor", view: "doc" }].concat(viewers.slice().reverse().filter((v) => !views.has(v.view) && views.add(v.view)).map((v) => ({ label: v.title, view: v.view })));
	for (const choice of choices) choice.detail = choice.view + ":" + path === usual ? "the default" : "";
	showPicker({
		placeholder: "Open " + fileName(path) + " with",
		provide: async (text) => choices.filter((c) => c.label.toLowerCase().includes(text.toLowerCase())),
		pick: (choice) => ied.files.open(path, { preview: false, view: choice.view }),
	});
}

// Set as Startup Project from the palette: which project, of those that can run.
function pickStartup(ied) {
	const offer = tasks.offer;
	const names = offer ? offer.projects : [];
	if (!names.length) {
		ied.toast("No project of this workspace can be the startup project: libraries and plugins do not run.", { level: "info" });
		return;
	}
	showPicker({
		placeholder: "Set as Startup Project",
		provide: async (text) => names.filter((name) => name.toLowerCase().includes(text.toLowerCase())).map((name) => ({ label: name, detail: name === offer.startupProject ? "the startup project now" : "", name })),
		pick: (item) => tasks.setStartup(item.name),
	});
}

// Shows Find in Files with the editor's selection (one line of it) as the query.
async function findInFiles(ied) {
	const editor = editors.last();
	const selection = editor && editor.model ? editor.editor.getSelection() : null;
	const text = selection && !selection.isEmpty() && selection.startLineNumber === selection.endLineNumber ? editor.model.getValueInRange(selection) : "";
	await ied.commands.run("shell.showView", { id: "ied.find" });
	requestAnimationFrame(() => {
		const finder = last(finders);
		if (finder) finder.start(text);
	});
}

// The Output window with `sourceId` shown (a run's, as VS shows the build's output when it starts).
async function showOutput(ied, sourceId) {
	if (sourceId) rememberOutputSource(sourceId);
	await ied.commands.run("shell.showView", { id: "ied.output" });
	const output = last(outputs);
	if (output && sourceId && output.sourceId !== sourceId) output.show(sourceId);
}

// A file opened from outside IED (`ied open`, the shell's fileOpener): {path, line, col}, 1-based and 0 when absent. The
// tabs plugins name for its language open beside it, tethered to close with it (`companionTabs`: a Markdown file's
// preview, J10; docs/15 "Tethered tabs").
async function openFromOutside(ied, args) {
	if (!args || !args.path) return;
	if (!ied.files.refFor(args.path).startsWith("doc:")) {
		ied.files.open(args.path, { preview: false });
		return;
	}
	await goTo(ied, { path: args.path, line: args.line > 0 ? args.line - 1 : undefined, col: args.col > 0 ? args.col - 1 : 0 });
	const language = languageOf(ied.contributions("languages").map((c) => c.value), args.path);
	for (const { value } of ied.contributions("companionTabs")) {
		if (language && (value.languages || []).includes(language)) ied.tabs.openBeside("doc:" + args.path, value.kind + ":" + args.path, { tether: true, closes: true });
	}
}

// Opens a document at a place: {path, line, col} (0-based, UTF-16). A file with no place opens in its viewer, when a
// plugin has one for it (a board), else as text.
async function goTo(ied, args) {
	if (!args || !args.path) return;
	if (args.line === undefined && !ied.files.refFor(args.path).startsWith("doc:")) {
		ied.files.open(args.path, { preview: false });
		return;
	}
	const ref = "doc:" + args.path;
	ied.tabs.open(ref, { preview: false });
	const editor = await editors.whenReady(ref);
	if (args.line !== undefined) editor.reveal({ lineNumber: args.line + 1, column: (args.col || 0) + 1 });
}

export function SolutionExplorer(ctx) {
	return new Explorer(ctx, explorers, tasks);
}

export function Output(ctx) {
	return new OutputView(ctx, outputs);
}

export function TaskToolbar(ctx) {
	return TaskToolbarView(ctx, tasks);
}

export function TaskStatus(ctx) {
	return TaskStatusView(ctx, tasks);
}

export function DebugToolbar(ctx) {
	return DebugToolbarView(ctx, debug, tasks);
}

export function CallStack(ctx) {
	return new CallStackView(ctx, debug, (target) => goTo(ctx.ied, target));
}

export function Locals(ctx) {
	return new LocalsView(ctx, debug);
}

export function Watch(ctx) {
	return new WatchView(ctx, debug, breakpoints);
}

export function Threads(ctx) {
	return new ThreadsView(ctx, debug);
}

export function DiagnosticTools(ctx) {
	return new DiagnosticToolsView(ctx, debug);
}

export function Breakpoints(ctx) {
	return new BreakpointsWindow(ctx, debug, breakpoints, (target) => goTo(ctx.ied, target));
}

export function ErrorList(ctx) {
	return new ErrorListView(ctx, diagnostics, errorLists);
}

export function FindInFiles(ctx) {
	return new FindInFilesView(ctx, finders);
}

// Monaco when it loads; otherwise the read-only view, saying why.
export async function TextDocument(ctx) {
	const path = ctx.ref.slice("doc:".length);
	try {
		const monaco = await loadMonaco(ctx.ied);
		if (!features) features = new LanguageFeatures(ctx.ied, monaco, editors, diagnostics);
		return new CodeEditor(ctx, path, monaco, editors, features);
	}
	catch (e) {
		ctx.ied.report("the code editor is not available, so " + path + " opens read-only: " + e.message, e);
		return new DocumentView(ctx, path);
	}
}

// Ln, Col, indentation, line endings and language of the last focused editor, or of the editor the active tab of
// another plugin shows (editor.embed) (F-SHL-5).
export function EditorStatus(ctx) {
	const render = (last) => {
		const editor = (embeds && embeds.byRef(ctx.ied.context.get("activeTab"))) || last;
		const facts = editor ? editor.describe() : null;
		ctx.el.hidden = !facts;
		if (!facts) return;
		replace(ctx.el,
			facts.position ? h("span.st-part", null, "Ln " + facts.position.line + ", Col " + facts.position.col) : null,
			h("span.st-part", null, facts.indent), h("span.st-part", null, facts.eol), h("span.st-part", null, facts.language),
			facts.readOnly ? h("span.st-part", null, "Read-only") : null);
	};
	render(editors.last());
	return { dispose: editors.onChange(render) };
}

function fullPath(ied, path) {
	const root = ied.workspace.root.replace(/[\\/]+$/, "");
	const separator = root.includes("\\") ? "\\" : "/";
	return path ? root + separator + path.split("/").join(separator) : root;
}

// The project a command was asked for: a menu on a project's row names it (`explorer.js`), the palette and a menu used
// on anything else mean the row selected here, and a folder's path names its project when the solution has one.
function projectName(ied, args) {
	if (args && args.project) return args.project;
	const node = last(explorers) && last(explorers).selected();
	if (node && node.kind === "project") return node.project.name;
	const path = args && args.path !== undefined ? args.path : node && node.path;
	const solution = ied.workspace.solution;
	if (!solution || !path) return null;
	const root = folder(path);
	const project = solution.projects.find((p) => folder(p.root || "") === root);
	return project ? project.name : null;
}

// A folder path as the one that names a project's root is compared: '/' separators, no trailing one, any case.
function folder(path) {
	return path.replace(/[\\/]+$/, "").replace(/\\/g, "/").toLowerCase();
}

// A task of the project the menu was used on (`project` empty: the startup project), run for that one project alone.
async function runProjectTask(ied, tasks, slot, args) {
	const project = projectName(ied, args);
	if (!project) {
		ied.toast("Choose a project to run its " + slot + " task.", { level: "info" });
		return null;
	}
	return tasks.run({ slot, project });
}

// Settings on the tier of the row the menu was used on (docs/07 "The settings window"): a solution's own tier, else the
// Project tier with that project picked.
function openProjectSettings(ied, args) {
	const node = last(explorers) && last(explorers).selected();
	const solution = args && args.kind ? args.kind === "solution" : Boolean(node && node.kind === "solution");
	if (solution) ied.commands.run("shell.settings", { tier: "solution" });
	else ied.commands.run("shell.settings", { tier: "project", project: projectName(ied, args) || undefined });
}

// A file or folder of the workspace in the server machine's file manager (fs.reveal, docs/10 "Files"): a folder opens,
// a file shows selected in its folder. `path` "" is the workspace's folder; null is a row outside it.
async function revealPath(ied, path) {
	if (path === null || path === undefined) {
		ied.toast("That item is outside the workspace's folder, so File Explorer cannot show it from here.", { level: "info" });
		return;
	}
	try {
		await ied.client.request("fs.reveal", { wsId: ied.workspace.wsId, path });
	}
	catch (e) {
		ied.report("File Explorer did not open " + (path || "the workspace's folder") + ": " + e.message, e);
	}
}

async function copy(text) {
	await navigator.clipboard.writeText(text);
}

function addStylesheet(href) {
	if (document.querySelector('link[href="' + href + '"]')) return;
	document.head.append(Object.assign(document.createElement("link"), { rel: "stylesheet", href }));
}
