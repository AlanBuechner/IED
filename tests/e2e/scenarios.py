"""The shell's interactions, end to end (docs/15, docs/19): each scenario drives the page the way a person does and
screenshots the states that matter. Both servers run every scenario unless it names one."""

import base64
import json
import os
import signal
import shutil
import struct
import sys
import time
import zlib

from harness import check

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools", "server-checks"))
from fake_tools import FileServer, tool_zip, version_script  # noqa: E402

SCENARIOS = []
DESKTOPS = ("desktop", "laptop")


def scenario(viewports=DESKTOPS, targets=("mock", "real")):
	def register(fn):
		SCENARIOS.append((fn.__name__, fn, viewports, targets))
		return fn
	return register


def tab_names(run, cls=".tab"):
	return run.texts(".dock-host:not([hidden]) .dock-group.well " + cls + " .name")


def show_output(page):
	"""Shows the Output window: auto-hidden by default, it slides out (docs/15 "Window layouts")."""
	page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.output' })")
	page.wait_for_selector("select[aria-label='Show output from']")


def drag(page, start, end, steps=12):
	page.mouse.move(*start)
	page.mouse.down()
	page.mouse.move(start[0] + 15, start[1] + 15, steps=3)
	page.mouse.move(*end, steps=steps)
	time.sleep(0.2)
	page.mouse.up()
	time.sleep(0.6)


# ---------------------------------------------------------------------------------------------------------------
# Desktop and tablet

@scenario(viewports=("desktop", "laptop", "tablet"))
def shell_chrome(run):
	page = run.open()
	check(page.is_visible(".sidebar .sb-ws"), "the workspace switcher")
	check(page.is_visible('.sb-act[data-activity="ied.editor"].on'), "the editor activity, shown")
	check(run.texts(".menubar .mi")[:3] == ["File", "Edit", "View"], "the menu bar in VS order: %s" % run.texts(".menubar .mi"))
	if run.viewport == "tablet":
		check(run.texts(".dock-host:not([hidden]) .ah-left .ah-tab") == ["Solution Explorer"], "a tablet starts with its tool windows auto-hidden: %s" % run.texts(".dock-host:not([hidden]) .ah-left .ah-tab"))
		page.click(".dock-host:not([hidden]) .ah-left .ah-tab:has-text('Solution Explorer')")
		page.wait_for_selector(".dock-host:not([hidden]) .ah-flyout .tree-row:has-text('README.md')")
	else:
		page.wait_for_selector(".tree-row:has-text('README.md')")
		check(run.texts(".dock-host:not([hidden]) .dock .panel-title") == ["Solution Explorer"], "Solution Explorer docked: %s" % run.texts(".dock-host:not([hidden]) .dock .panel-title"))
	check(run.texts(".dock-host:not([hidden]) .ah-right .ah-tab") == ["Output"], "Output auto-hidden on the right: %s" % run.texts(".dock-host:not([hidden]) .ah-tab"))
	check(run.texts(".dock-host:not([hidden]) .ah-bottom .ah-tab") == ["Error List", "Find in Files"], "Error List and Find in Files at the bottom: %s" % run.texts(".dock-host:not([hidden]) .ah-tab"))
	check(run.texts(".statusbar .conn-state") == ["Ready"], "the status bar says Ready")
	check(page.is_visible(".menubar .conn.live"), "the title says live")
	run.shot("loaded")


@scenario()
def preview_and_pinned_tabs(run):
	page = run.open()
	page.click(".tree-row:has-text('README.md')")
	page.wait_for_selector(".tab.preview:has-text('README.md')")
	run.wait_text(".monaco-editor .view-lines", "workspace" if run.target.kind == "real" else "fixture", timeout=30000)
	page.click(".tree-row:has-text('src')")
	page.wait_for_selector(".tree-row:has-text('main.c')")
	page.click(".tree-row:has-text('main.c')")
	page.wait_for_selector(".tab.preview:has-text('main.c')")
	check(tab_names(run) == ["main.c"], "the preview tab was replaced: %s" % tab_names(run))
	page.dblclick(".tab:has-text('main.c')")
	page.wait_for_selector(".tab:not(.preview):has-text('main.c')")
	page.click(".tree-row:has-text('README.md')")
	page.wait_for_selector(".tab.preview:has-text('README.md')")
	check(tab_names(run) == ["main.c", "README.md"], "a pinned tab stays: %s" % tab_names(run))
	run.shot("two-tabs")
	page.hover(".tab:has-text('main.c')")
	page.click(".tab:has-text('main.c') .x")
	page.wait_for_selector(".tab:has-text('main.c')", state="detached")
	check(tab_names(run) == ["README.md"], "closed")


@scenario()
def menus_and_palette(run):
	page = run.open()
	page.click("button.mi:has-text('View')")
	page.wait_for_selector(".menu")
	labels = run.texts(".menu .menu-item .label")
	for wanted in ("Command Palette...", "Solution Explorer", "Output", "Editor", "Notifications"):
		check(wanted in labels, "View has %s: %s" % (wanted, labels))
	check("Ctrl+Alt+O" in run.texts(".menu .menu-item .kbd"), "menu items show their keys")
	run.shot("view-menu")
	page.keyboard.press("ArrowDown")
	page.keyboard.press("Escape")
	page.wait_for_selector(".menu", state="detached")
	page.keyboard.press("Control+Shift+P")
	page.wait_for_selector(".palette-input")
	page.keyboard.type("keyboard")
	time.sleep(0.2)
	run.shot("palette")
	page.keyboard.press("Enter")
	page.wait_for_selector(".kb-row")
	rows = run.texts(".kb-row .kb-label")
	check("View: Command Palette..." in rows and "View: Output" in rows, "Settings > Environment > Keyboard: %s" % rows[:20])
	run.shot("shortcuts")


@scenario()
def docking_persists(run):
	page = run.open()
	page.click(".tree-row:has-text('README.md')")
	page.wait_for_selector(".tab:has-text('README.md')")
	page.keyboard.press("Control+Shift+P")
	page.keyboard.type("about")
	page.keyboard.press("Enter")
	page.wait_for_selector(".tab:has-text('About IED')")
	tab = page.locator(".tab:has-text('About IED')").bounding_box()
	well = page.locator(".dock-host:not([hidden]) .dock-group.well").first.bounding_box()
	drag(page, (tab["x"] + 30, tab["y"] + 12), (well["x"] + well["width"] - 20, well["y"] + well["height"] / 2))
	check(len(page.query_selector_all(".dock-host:not([hidden]) .dock-group.well")) == 2, "the tab made a second document group")
	run.shot("split")
	time.sleep(0.8)
	run.reload()
	check(len(page.query_selector_all(".dock-host:not([hidden]) .dock-group.well")) == 2, "the split is kept by the server")
	check(page.is_visible(".tab:has-text('About IED')"), "with its tab")
	run.shot("reloaded")


def read_file(run, path):
	return run.page.evaluate("(p) => ied_shell.client.request('fs.read', { wsId: ied_shell.wsId, path: p }).then(r => r.text, () => null)", path)


@scenario(viewports=("desktop",))
def tabs_like_a_browser(run):
	"""Tabs as in a web browser (docs/15 "Docking"): a tab dragged along its strip slides into a new place, kept by the
	server; "+" opens Untitled-1.txt, kept as it is typed (.ied/local/untitled/) and saved into the workspace with Ctrl+S;
	in the Chat activity "+" opens a new chat; the right button of "+" is the menu of other ways to open a tab there."""
	page = run.open()
	for path in ("README.md", "src/main.c"):
		page.evaluate("(p) => ied_shell.commands.run('ied.editor.goTo', { path: p })", path)
		page.wait_for_selector(".dock-host:not([hidden]) .tab:has-text('%s')" % path.split("/")[-1])
	check(tab_names(run) == ["README.md", "main.c"], "opened in order: %s" % tab_names(run))
	tabs = ".dock-host:not([hidden]) .dock-group.well .tabs .tab"
	first = page.locator(tabs).first.bounding_box()
	last = page.locator(tabs).last.bounding_box()
	drag(page, (first["x"] + 20, first["y"] + 8), (last["x"] + last["width"] - 4, first["y"] + 8))
	check(tab_names(run) == ["main.c", "README.md"], "dragged past main.c: %s" % tab_names(run))
	time.sleep(0.8)
	run.reload()
	check(tab_names(run) == ["main.c", "README.md"], "the order is kept by the server: %s" % tab_names(run))
	page.click(".dock-host:not([hidden]) .tab:has-text('README.md')", button="right")
	page.click(".menu .menu-item:has-text('Move to New Group Right')")
	page.wait_for_function("document.querySelectorAll('.dock-host:not([hidden]) .dock-group.well').length === 2")
	moved = page.locator(".dock-host:not([hidden]) .tab:has-text('README.md')").bounding_box()
	strip = page.locator(".dock-host:not([hidden]) .dock-group.well").first.locator(".tabs").bounding_box()
	drag(page, (moved["x"] + 20, moved["y"] + 8), (strip["x"] + 6, strip["y"] + 3))
	check(len(page.query_selector_all(".dock-host:not([hidden]) .dock-group.well")) == 1, "dropped on the other group's strip at the dock's top edge, it joined that group")
	check(tab_names(run) == ["README.md", "main.c"], "before main.c, where the mark was: %s" % tab_names(run))
	page.click(".dock-host:not([hidden]) .tabs-new")
	page.wait_for_selector(".tab.on:has-text('Untitled-1.txt')")
	view = ".view[data-ref='doc:.ied/local/untitled/Untitled-1.txt']"
	page.wait_for_selector(view + " .monaco-editor .view-lines", timeout=30000)
	page.click(view + " .monaco-editor .view-lines")
	page.keyboard.type("remember the milk")
	page.wait_for_function("() => ied_shell.client.request('fs.read', { wsId: ied_shell.wsId, path: '.ied/local/untitled/Untitled-1.txt' }).then(r => r.text === 'remember the milk', () => false)", polling=300, timeout=10000)
	run.shot("untitled")
	page.keyboard.press("Control+s")
	page.wait_for_selector(".dialog input")
	page.fill(".dialog input", "notes/todo.txt")
	page.keyboard.press("Enter")
	page.wait_for_selector(".tab.on:has-text('todo.txt')", timeout=10000)
	page.wait_for_function("() => ied_shell.client.request('fs.read', { wsId: ied_shell.wsId, path: 'notes/todo.txt' }).then(r => r.text === 'remember the milk', () => false)", polling=300, timeout=10000)
	check(read_file(run, ".ied/local/untitled/Untitled-1.txt") is None, "the untitled file moved into the workspace")
	run.show_activity("ied.chat")
	page.click(".dock-host:not([hidden]) .tabs-new")
	page.wait_for_selector(".tab.on[data-ref='chat:new']")
	run.shot("new-chat")
	run.show_activity("ied.editor")
	before = tab_names(run)
	page.click(".dock-host:not([hidden]) .tabs-new", button="right")
	page.wait_for_selector(".menu")
	plus = page.locator(".dock-host:not([hidden]) .tabs-new").bounding_box()
	menu = page.locator(".menu").bounding_box()
	check(menu["x"] >= plus["x"] - 4 and menu["y"] >= plus["y"] + plus["height"] - 2, "the menu hangs under the +: %s over %s" % (menu, plus))
	labels = run.texts(".menu .menu-item .label")
	for wanted in ("New File", "Web Browser", "Go To All"):
		check(wanted in labels, "the + menu has %s: %s" % (wanted, labels))
	run.shot("plus-menu")
	page.keyboard.press("Escape")
	page.wait_for_selector(".menu", state="detached")
	check(tab_names(run) == before, "its menu opened nothing: %s" % tab_names(run))
	page.click(".dock-host:not([hidden]) .tabs-new", button="right")
	page.click(".menu .menu-item:has-text('New File')")
	page.wait_for_selector(".tab.on:has-text('Untitled-')")
	check(len(tab_names(run)) == len(before) + 1, "a picked row opens its tab in this group: %s" % tab_names(run))
	page.click(".tab.on:has-text('Untitled-') .x")
	page.wait_for_selector(".tab.on:has-text('Untitled-')", state="detached")


@scenario()
def tab_context_menu(run):
	page = run.open()
	for name in ("README.md", ".gitignore" if run.target.kind == "mock" else "docs"):
		page.click(".tree-row:has-text('%s')" % name)
	if run.target.kind == "real":
		page.wait_for_selector(".tree-row:has-text('notes.md')")
		page.dblclick(".tree-row:has-text('notes.md')")
	else:
		page.dblclick(".tree-row:has-text('.gitignore')")
	page.dblclick(".tree-row:has-text('README.md')")
	time.sleep(0.4)
	before = tab_names(run)
	check(len(before) == 2, "two tabs open: %s" % before)
	page.click(".tab:has-text('README.md')", button="right")
	page.wait_for_selector(".menu")
	labels = run.texts(".menu .menu-item .label")
	check(labels[:3] == ["Close", "Close All But This", "Close All"], "the tab menu: %s" % labels)
	run.shot("menu")
	page.click(".menu .menu-item:has-text('Close All But This')")
	page.wait_for_function("document.querySelectorAll('.dock-host:not([hidden]) .dock-group.well .tab').length === 1")
	check(tab_names(run) == ["README.md"], "only README.md is left: %s" % tab_names(run))


@scenario(viewports=("desktop",))
def editor_context_menu(run):
	"""The editor's right-click menu is IED's, Visual Studio's rows (docs/15 "Editor as built": Quick Actions, Rename, Go To,
	the clipboard) with the theme's background - not Monaco's own menu, which its shadow root would hold."""
	page = run.open()
	page.dblclick(".tree-row:has-text('README.md')")
	page.wait_for_selector(".dock-host:not([hidden]) .dock-body .monaco-editor .view-lines", timeout=30000)
	page.click(".dock-host:not([hidden]) .dock-body .monaco-editor .view-lines", button="right")
	page.wait_for_selector(".popup.menu", timeout=10000)
	rows = page.evaluate("[...document.querySelectorAll('.popup.menu .menu-item .label')].map((l) => l.textContent)")
	for wanted in ("Quick Actions and Refactorings...", "Rename...", "Go To Definition", "Find All References", "Cut", "Copy", "Paste"):
		check(wanted in rows, "the menu has %s: %s" % (wanted, rows))
	monaco_menu = "(() => { const host = document.querySelector('.shadow-root-host'); return !!(host && host.shadowRoot && host.shadowRoot.querySelector('.monaco-menu-container')); })()"
	check(not page.evaluate(monaco_menu), "Monaco's own menu is not shown")
	background = page.evaluate("getComputedStyle(document.querySelector('.popup.menu')).backgroundColor")
	check(background not in ("", "transparent", "rgba(0, 0, 0, 0)"), "the menu has a background: %s" % background)
	run.shot("menu")
	page.keyboard.press("Escape")


@scenario()
def tool_windows_close_and_come_back(run):
	"""A closed tool window comes back where the layout's default puts it: Solution Explorer docked and focused, Output
	auto-hidden and slid out."""
	page = run.open()
	page.click(".dock-host:not([hidden]) .dock-group.tool:has(.panel-title:has-text('Solution Explorer')) .panel-title button[aria-label='Close Solution Explorer']")
	page.wait_for_selector(".panel-title:has-text('Solution Explorer')", state="detached")
	page.click(".dock-host:not([hidden]) .ah-right .ah-tab:has-text('Output')")
	page.click(".dock-host:not([hidden]) .ah-flyout .panel-title button[aria-label='Close Output']")
	page.wait_for_selector(".dock-host:not([hidden]) .ah-tab:has-text('Output')", state="detached")
	run.shot("closed")
	page.click(".dock-host:not([hidden]) .dock-group.well")
	page.keyboard.press("Control+Alt+O")
	page.wait_for_selector(".dock-host:not([hidden]) .ah-flyout .panel-title:has-text('Output')")
	check(run.texts(".dock-host:not([hidden]) .ah-right .ah-tab") == ["Output"], "back on the right edge: %s" % run.texts(".dock-host:not([hidden]) .ah-tab"))
	page.keyboard.press("Control+Alt+L")
	page.wait_for_selector(".dock-host:not([hidden]) .dock .panel-title:has-text('Solution Explorer')")
	page.wait_for_function("document.activeElement.closest('.view') && document.activeElement.closest('.view').dataset.ref === 'ied.explorer'", timeout=5000)
	page.wait_for_selector(".dock-host:not([hidden]) .ah-flyout", state="detached")
	run.shot("back")


@scenario()
def tool_windows_auto_hide(run):
	"""VS auto-hide, one tool window at a time (docs/15 "Auto-hide"): a strip tab slides its window out over the
	documents until a click elsewhere or Escape; Dock puts it into the layout; the pin on a docked window's title hides
	that window alone, its group's others staying docked; a group with nothing docked gives its room to the documents;
	the server keeps it all; Auto Hide All, and Reset Window Layout back to the default."""
	page = run.open()
	group = ".dock-host:not([hidden]) .dock .dock-group.tool:has(.panel-title:has-text('%s'))"
	page.wait_for_selector(".dock-host:not([hidden]) .ah-right .ah-tab:has-text('Output')")
	well = page.locator(".dock-host:not([hidden]) .dock-group.well").first.bounding_box()
	page.click(".dock-host:not([hidden]) .ah-right .ah-tab:has-text('Output')")
	page.wait_for_selector(".dock-host:not([hidden]) .ah-flyout .panel-title:has-text('Output')")
	time.sleep(0.3)
	flyout = page.locator(".dock-host:not([hidden]) .ah-flyout").bounding_box()
	check(flyout["x"] > well["x"] + 100 and flyout["x"] + flyout["width"] >= well["x"] + well["width"] - 1, "from the right, over the documents: %s" % flyout)
	check(abs(page.locator(".dock-host:not([hidden]) .dock-group.well").first.bounding_box()["width"] - well["width"]) < 2, "over them, not beside them")
	run.shot("slid-out")
	page.click(".dock-host:not([hidden]) .dock-group.well .dock-body", position={"x": 40, "y": 40})
	page.wait_for_selector(".dock-host:not([hidden]) .ah-flyout", state="detached")
	for name in ("Error List", "Find in Files"):
		page.click(".dock-host:not([hidden]) .ah-bottom .ah-tab:has-text('%s')" % name)
		page.click(".dock-host:not([hidden]) .ah-flyout .panel-title button[aria-label='Dock %s']" % name)
		page.wait_for_selector(".dock-host:not([hidden]) .ah-flyout", state="detached")
	page.wait_for_function("[...document.querySelectorAll('.dock-host:not([hidden]) .dock .tw-tab')].map((t) => t.textContent).join() === 'Error List,Find in Files'")
	check(page.locator(".dock-host:not([hidden]) .dock-group.well").first.bounding_box()["height"] < well["height"] - 100, "docked, they take room")
	page.click(group % "Find in Files" + " .panel-title button[aria-label='Auto Hide Find in Files']")
	page.wait_for_selector(".dock-host:not([hidden]) .ah-bottom .ah-tab:has-text('Find in Files')")
	page.wait_for_selector(group % "Error List")
	check(run.texts(".dock-host:not([hidden]) .ah-tab") == ["Find in Files", "Output"], "only Find in Files is hidden: %s" % run.texts(".dock-host:not([hidden]) .ah-tab"))
	run.shot("one-hidden")
	page.click(group % "Solution Explorer" + " .panel-title button[aria-label='Auto Hide Solution Explorer']")
	page.wait_for_selector(".dock-host:not([hidden]) .ah-left .ah-tab:has-text('Solution Explorer')")
	check(page.locator(".dock-host:not([hidden]) .dock-group.well").first.bounding_box()["width"] > well["width"] + 100, "the documents took its room")
	page.click(".dock-host:not([hidden]) .ah-left .ah-tab:has-text('Solution Explorer')")
	page.wait_for_selector(".dock-host:not([hidden]) .ah-flyout .tree-row:has-text('README.md')")
	page.keyboard.press("Escape")
	page.wait_for_selector(".dock-host:not([hidden]) .ah-flyout", state="detached")
	time.sleep(0.8)
	run.reload()
	page.wait_for_selector(".dock-host:not([hidden]) .ah-left .ah-tab:has-text('Solution Explorer')")
	check(run.texts(".dock-host:not([hidden]) .ah-tab") == ["Solution Explorer", "Find in Files", "Output"], "the server kept it: %s" % run.texts(".dock-host:not([hidden]) .ah-tab"))
	page.click(".dock-host:not([hidden]) .dock-group.well .dock-body", position={"x": 40, "y": 40})
	page.keyboard.press("Control+Alt+O")
	page.wait_for_selector(".dock-host:not([hidden]) .ah-flyout .panel-title:has-text('Output')")
	page.click(".dock-host:not([hidden]) .ah-flyout .panel-title button[aria-label='Dock Output']")
	page.wait_for_selector(group % "Output")
	page.click("button.mi:has-text('Window')")
	page.click(".menu .menu-item:has-text('Auto Hide All')")
	page.wait_for_selector(".dock-host:not([hidden]) .ah-right .ah-tab:has-text('Output')")
	check(run.texts(".dock-host:not([hidden]) .ah-tab") == ["Solution Explorer", "Error List", "Find in Files", "Output"], "every tool window: %s" % run.texts(".dock-host:not([hidden]) .ah-tab"))
	run.shot("all-hidden")
	page.click("button.mi:has-text('Window')")
	page.click(".menu .menu-item:has-text('Reset Window Layout')")
	page.wait_for_selector(group % "Solution Explorer")
	check(run.texts(".dock-host:not([hidden]) .ah-tab") == ["Error List", "Find in Files", "Output"], "the default again: %s" % run.texts(".dock-host:not([hidden]) .ah-tab"))


@scenario(targets=("mock",))
def window_layouts_for_editing_and_debugging(run):
	"""VS's editing and debugging layouts (docs/15 "Window layouts"): a debug session shows the debugging layout - Output
	docked at the bottom beside the variables, Diagnostic Tools on the right - with the documents as they were; a change made while debugging is there
	at the next session; stopping brings the editing layout back."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	run.request("bp.set", {"wsId": ws, "path": "src/main.c", "breakpoints": [{"line": 5}]})
	try:
		open_main_c(run, page)
		page.evaluate("ied_shell.commands.run('ied.debug.start')")
		page.wait_for_selector(".statusbar[data-state='debugging']")
		page.wait_for_selector(".dock-host:not([hidden]) .dock .panel-title:has-text('Locals')")
		titles = run.texts(".dock-host:not([hidden]) .dock .panel-title")
		check(titles == ["Solution Explorer", "Output", "Locals", "Diagnostic Tools"], "the debugging layout: %s" % titles)
		check(run.texts(".dock-host:not([hidden]) .dock .tw-tab") == ["Output", "Error List", "Call Stack", "Breakpoints", "Locals", "Watch", "Threads"], "its groups: %s" % run.texts(".dock-host:not([hidden]) .dock .tw-tab"))
		check(tab_names(run) == ["main.c"], "the document came along: %s" % tab_names(run))
		check(run.texts(".dock-host:not([hidden]) .ah-tab") == ["Find in Files"], "Find in Files hidden: %s" % run.texts(".dock-host:not([hidden]) .ah-tab"))
		run.shot("debugging")
		page.click(".dock-host:not([hidden]) .dock .dock-group.tool:has(.panel-title:has-text('Locals')) .panel-title button[aria-label='Auto Hide Locals']")
		page.wait_for_selector(".dock-host:not([hidden]) .ah-bottom .ah-tab:has-text('Locals')")
		page.evaluate("ied_shell.commands.run('ied.debug.stop')")
		page.wait_for_selector(".statusbar[data-state='debugging']", state="detached", timeout=10000)
		page.wait_for_selector(".dock-host:not([hidden]) .ah-right .ah-tab:has-text('Output')")
		check(run.texts(".dock-host:not([hidden]) .dock .panel-title") == ["Solution Explorer"], "editing again: %s" % run.texts(".dock-host:not([hidden]) .dock .panel-title"))
		check(tab_names(run) == ["main.c"], "with the document: %s" % tab_names(run))
		page.evaluate("ied_shell.commands.run('ied.debug.start')")
		page.wait_for_selector(".statusbar[data-state='debugging']")
		page.wait_for_selector(".dock-host:not([hidden]) .ah-bottom .ah-tab:has-text('Locals')")
		check(page.query_selector(".dock-host:not([hidden]) .dock .panel-title:has-text('Locals')") is None, "the debugging layout kept the change")
		page.evaluate("ied_shell.commands.run('ied.debug.stop')")
		page.wait_for_selector(".statusbar[data-state='debugging']", state="detached", timeout=10000)
	finally:
		run.request("bp.set", {"wsId": ws, "path": "src/main.c", "breakpoints": []})


@scenario()
def splitter_resizes(run):
	page = run.open()
	sash = page.locator(".dock-host:not([hidden]) .dock > .dock-split > .dock-sash").first.bounding_box()
	before = page.locator(".dock-host:not([hidden]) .dock-group.tool:has(.panel-title:has-text('Solution Explorer'))").bounding_box()["width"]
	drag(page, (sash["x"] + sash["width"] / 2, sash["y"] + 200), (sash["x"] + 120, sash["y"] + 200), steps=6)
	after = page.locator(".dock-host:not([hidden]) .dock-group.tool:has(.panel-title:has-text('Solution Explorer'))").bounding_box()["width"]
	check(abs(after - before - 120) < 6, "Solution Explorer grew by the drag: %d -> %d" % (before, after))
	time.sleep(0.8)
	run.reload()
	kept = page.locator(".dock-host:not([hidden]) .dock-group.tool:has(.panel-title:has-text('Solution Explorer'))").bounding_box()["width"]
	check(abs(kept - after) < 3, "the size is kept: %d vs %d" % (kept, after))


@scenario(viewports=("desktop", "laptop", "phone"))
def notifications(run):
	page = run.open()
	run.request("server.notify", {"text": "Build finished: 0 errors", "level": "info"})
	page.wait_for_selector(".toast:has-text('Build finished')")
	selector = ".phone-head .badge" if run.phone else ".sidebar .badge"
	page.wait_for_selector(selector)
	check(run.texts(selector) == ["1"], "the bell counts one: %s" % run.texts(selector))
	run.shot("toast")
	page.click(".phone-head button[aria-label^='Notifications']" if run.phone else ".sidebar .sb-bell")
	page.wait_for_selector(".notification-center .nc-item:has-text('Build finished')")
	run.shot("center")
	page.click(".notification-center .nc-item button")
	page.wait_for_selector(".notification-center .nc-empty")
	page.wait_for_selector(selector, state="detached")


@scenario()
def output_streams(run):
	page = run.open()
	show_output(page)
	if run.target.kind == "mock":
		page.select_option("select[aria-label='Show output from']", "build")
		run.request("task.run", {"wsId": "w1", "task": "build"})
		run.wait_text(".output-text .line", "Build succeeded", timeout=20000)
		check(page.query_selector(".output-text .a-yellow, .output-text .a-byellow, .output-text .a-green, .output-text .a-bgreen") is not None, "ANSI colors became runs")
	else:
		page.select_option("select[aria-label='Show output from']", "ied")
		run.wait_text(".output-text .line", "opened w1")
	run.shot("output")


@scenario()
def resume_after_server_restart(run):
	page = run.open()
	page.click(".tree-row:has-text('README.md')")
	page.wait_for_selector(".tab:has-text('README.md')")
	time.sleep(0.6)
	# The shown workspace's server restarts (testhooks.restart goes to it, docs/10 "Routing"): its socket's epoch moves.
	shown_epoch = "ied_shell.client.workspaceClient(ied_shell.wsId).epoch"
	epoch = page.evaluate(shown_epoch)
	page.evaluate("ied_shell.client.request('testhooks.restart', {}).catch(() => {})")
	page.wait_for_function("ied_shell.client.state !== 'live'", timeout=10000)
	run.shot("reconnecting")
	page.wait_for_function("ied_shell.client.state === 'live'", timeout=20000)
	page.wait_for_selector(".banner[data-banner='connection']", state="detached")
	check(page.evaluate(shown_epoch) != epoch, "a new epoch")
	check(page.is_visible(".tab:has-text('README.md')"), "the tab is still there")
	run.wait_text(".monaco-editor .view-lines", "workspace" if run.target.kind == "real" else "fixture", timeout=30000)
	run.shot("resumed")


@scenario(targets=("mock",))
def reopen_mid_stream(run):
	page = run.open()
	show_output(page)
	page.select_option("select[aria-label='Show output from']", "build")
	run.request("task.run", {"wsId": "w1", "task": "flood", "params": {"lines": 3000}})
	run.wait_text(".output-text .line", "line")
	page.context.close()
	time.sleep(1.0)
	page = run.open(fresh=False)
	show_output(page)
	page.select_option("select[aria-label='Show output from']", "build")
	page.wait_for_function("[...document.querySelectorAll('.output-text .line')].some(l => /3000/.test(l.textContent))", timeout=30000)
	run.shot("reopened")


@scenario()
def trust_banner(run):
	page = run.open()
	run.request("ws.setTrust", {"wsId": page.evaluate("ied_shell.wsId"), "trusted": False})
	page.wait_for_selector(".banner[data-banner='trust']")
	run.shot("untrusted")
	page.click(".banner[data-banner='trust'] button:has-text('Trust Workspace')")
	page.wait_for_selector(".banner[data-banner='trust']", state="detached")


FANCY_PLUGIN = {
	"manifestVersion": 1, "id": "fancy", "name": "Fancy", "version": "1.0.0", "ied": {"api": "^1"}, "runtime": {"kind": "declarative"},
	"contributes": {"languages": [{"id": "fancy", "extensions": [".fy"], "lineComment": "//", "grammar": "fancy.json"}]},
}
FANCY_GRAMMAR = {"tokenizer": {"root": [[r"\bfancy\b", "keyword"], [r"//.*$", "comment"]]}}


@scenario(viewports=("desktop", "phone"), targets=("real",))
def a_language_trust_brings_reaches_open_tabs(run):
	"""A tab open while the workspace is untrusted takes the language its project plugin brings once the owner trusts
	it, without a reload: the server tells the document (doc.language, docs/10) and the editor registers the language
	with Monaco when the contributions are read again (contributions.on, docs/02)."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	trusted = page.evaluate("ied_shell.workspace.trusted")
	path = "notes-%s.fy" % run.viewport
	model = "ied_shell.views.entries.get('doc:' + path).instance.model"
	try:
		run.request("ws.setTrust", {"wsId": ws, "trusted": False})
		page.wait_for_selector(".banner[data-banner='trust']")
		run.request("fs.write", {"wsId": ws, "path": ".ied/plugins/fancy/ied-plugin.json", "text": json.dumps(FANCY_PLUGIN)})
		run.request("fs.write", {"wsId": ws, "path": ".ied/plugins/fancy/fancy.json", "text": json.dumps(FANCY_GRAMMAR)})
		run.request("fs.write", {"wsId": ws, "path": path, "text": "fancy words // and a comment\n"})
		page.evaluate("(path) => ied_shell.openTab('doc:' + path)", path)
		page.wait_for_function("(path) => { const e = ied_shell.views.entries.get('doc:' + path); return !!(e && e.instance && e.instance.model); }", arg=path, timeout=20000)
		check(page.evaluate("(path) => " + model + ".getLanguageId()", path) == "plaintext", "no plugin knows .fy while untrusted")
		run.shot("untrusted")
		page.click(".banner[data-banner='trust'] button:has-text('Trust Workspace')")
		page.wait_for_function("(path) => " + model + ".getLanguageId() === 'fancy'", arg=path, timeout=15000)
		if run.viewport != "phone":
			run.wait_text(".statusbar [data-item='ied.editor.status']", "fancy")
		run.shot("trusted")
	finally:
		run.request("ws.setTrust", {"wsId": ws, "trusted": trusted})
		run.request("fs.delete", {"wsId": ws, "path": ".ied/plugins/fancy", "recursive": True})
		run.request("fs.delete", {"wsId": ws, "path": path})


def fake_tools_plugin(files):
	"""A project plugin naming fake language tools (docs/26 "Language tools"): Fake Format found in the workspace's sdk/,
	Fake C downloaded from `files` (a loopback server) and Fake LS installed by Fake C, as `go install` installs gopls."""
	data, digest = tool_zip("fakec", "1.4.0")
	files.files["/fakec-1.4.0.zip"] = data
	return {
		"manifestVersion": 1, "id": "e2e.tools", "name": "Fake language", "version": "1.0.0", "ied": {"api": "^1"}, "runtime": {"kind": "declarative"},
		"contributes": {"tools": [
			{"id": "fakefmt", "title": "Fake Format", "kind": "other", "program": "fakefmt", "searchPaths": ["${workspaceDir}/sdk"], "detect": {"args": ["--version"], "pattern": "version (\\S+)"}},
			{"id": "fakec", "title": "Fake C", "kind": "compiler", "program": "fakec", "onPath": True, "detect": {"args": ["--version"], "pattern": "version (\\S+)"},
				"install": {"version": "1.4.0", "bin": "bin", "windows": [{"label": "Fake C archive", "download": files.url("/fakec-${version}.zip"), "sha256": digest, "extract": "zip", "strip": 1}]}},
			{"id": "fakels", "title": "Fake LS", "kind": "languageServer", "program": "fakels", "requires": ["fakec"], "detect": {"args": ["--version"], "pattern": "version (\\S+)"},
				"install": {"version": "2.0.1", "windows": [{"label": "fakec install", "run": ["${tool:fakec}", "install", "fakels@v${version}"], "env": {"GOBIN": "${installDir}"}}]}},
		]},
	}


@scenario(viewports=("desktop", "phone"))
def language_tools(run):
	"""The tools a workspace's languages need (docs/26 "Language tools"): a banner names what is missing, Details opens
	Settings > Languages > Tools with each tool's state, version and where it was found, and Install Missing installs
	them - on the real server a project plugin's fake tools, downloaded from a loopback server, checked, unpacked and run
	into IED's tools folder; on the mock its scripted CodeLLDB and Delve. The banner goes once nothing is missing."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	trusted = page.evaluate("ied_shell.workspace.trusted")
	files = FileServer({}) if run.target.kind == "real" else None
	try:
		if files:
			shutil.rmtree(os.path.join(run.target.root, "data", "tools"), ignore_errors=True)
			run.request("fs.write", {"wsId": ws, "path": ".ied/plugins/e2e.tools/ied-plugin.json", "text": json.dumps(fake_tools_plugin(files))})
			run.request("fs.write", {"wsId": ws, "path": "sdk/fakefmt.cmd", "text": version_script("fakefmt", "3.1.0")})
			run.request("ws.setTrust", {"wsId": ws, "trusted": True})
		else:
			run.request("tools.detect", {"wsId": ws})
		page.wait_for_selector(".banner[data-banner='tools']", timeout=30000)
		check("not installed" in page.inner_text(".banner[data-banner='tools']"), "the banner says what is missing")
		run.shot("banner")
		page.click(".banner[data-banner='tools'] button:has-text('Details')")
		page.wait_for_selector(".lt-page .lt-row[data-state='missing']")
		check(page.query_selector(".lt-row[data-state='found']") is not None, "a tool that is there shows as found")
		run.shot("page")
		page.click(".lt-tools button:has-text('Install Missing')")
		page.wait_for_function("() => document.querySelectorAll('.lt-row[data-state=\"missing\"], .lt-row[data-state=\"installing\"], .lt-row[data-state=\"queued\"]').length === 0", timeout=60000)
		check(page.query_selector(".lt-row[data-state='failed']") is None, "every install worked")
		page.wait_for_selector(".banner[data-banner='tools']", state="detached", timeout=10000)
		run.shot("installed")
	finally:
		if files:
			run.request("ws.setTrust", {"wsId": ws, "trusted": trusted})
			run.request("fs.delete", {"wsId": ws, "path": ".ied/plugins/e2e.tools", "recursive": True})
			run.request("fs.delete", {"wsId": ws, "path": "sdk", "recursive": True})
			files.stop()


@scenario()
def plugins_page(run):
	page = run.open()
	page.click("button.mi:has-text('Extensions')")
	page.click(".menu .menu-item:has-text('Manage Plugins')")
	page.wait_for_selector(".plugin-card[data-plugin='ied.editor']")
	check("loaded" in run.texts(".plugin-card[data-plugin='ied.editor'] .chip"), "the editor plugin is loaded")
	run.shot("plugins")


@scenario(viewports=("desktop",))
def disable_and_enable_a_plugin(run):
	page = run.open()
	try:
		page.click("button.mi:has-text('Extensions')")
		page.click(".menu .menu-item:has-text('Manage Plugins')")
		page.wait_for_selector(".plugin-card[data-plugin='ied.editor'] button:has-text('Disable')")
		page.click(".plugin-card[data-plugin='ied.editor'] button:has-text('Disable')")
		page.wait_for_selector('.sb-act[data-activity="ied.editor"]', state="detached")
		# Another dock host keeps documents a home (the Profiler activity is one); with none left the shell adds Home.
		page.wait_for_selector('.sb-act[data-activity="shell.home"], .sb-act[data-activity="ied.profiler"]')
		page.wait_for_selector('.sb-act[data-activity="ied.chat"].on')
		page.wait_for_selector(".panel-title:has-text('Solution Explorer')", state="hidden")
		run.shot("disabled")
		page.click("button.mi:has-text('Extensions')")
		page.click(".menu .menu-item:has-text('Manage Plugins')")
		page.wait_for_selector(".plugin-card[data-plugin='ied.editor'] button:has-text('Enable')")
		page.click(".plugin-card[data-plugin='ied.editor'] button:has-text('Enable')")
		page.wait_for_selector('.sb-act[data-activity="ied.editor"]')
		page.wait_for_selector('.sb-act[data-activity="shell.home"]', state="detached")
		page.click('.sb-act[data-activity="ied.editor"]')
		page.wait_for_selector(".panel-title:has-text('Solution Explorer')")
		page.wait_for_selector(".tree-row:has-text('README.md')")
		run.shot("enabled")
	finally:
		# A failure part-way must not leave the editor disabled for the scenarios after this one.
		run.request("plugins.setEnabled", {"id": "ied.editor", "enabled": True})


# ---------------------------------------------------------------------------------------------------------------
# Solution Explorer file operations

def exists(run, path):
	try:
		run.request("fs.read", {"wsId": run.page.evaluate("ied_shell.wsId"), "path": path})
		return True
	except Exception:
		return False


@scenario(viewports=("desktop", "phone"))
def solution_explorer_search(run):
	"""Solution Explorer's search box (owner, 2026-10-26: "a search box at the top of the solution explorer like in visual
	studio"; Ctrl+; as in VS): what is typed keeps the files and folders whose names hold it - in folders never opened
	too, from the server's file list - with the folders above them opened and the text marked; Escape gives the tree back
	as it was, its open folders open again (docs/15 "Solution Explorer search")."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	needle = "needle-%s" % run.viewport
	folder = "src/hay-%s" % run.viewport
	run.request("fs.write", {"wsId": ws, "path": folder + "/deep/" + needle + ".c", "text": "int needle;\n"})
	if run.phone:
		page.evaluate("() => ied_shell.showView('ied.explorer')")
	rows = ".explorer .tree-row"

	def wait_rows(wanted, message):
		for _ in range(50):
			if wanted(run.texts(rows + " .name")) and not page.query_selector(rows + ".muted"):
				return
			time.sleep(0.1)
		check(False, "%s: %s" % (message, run.texts(rows + " .name")))

	page.wait_for_selector(rows + ":has-text('README.md')")
	page.click(rows + ":has-text('docs')")
	wait_rows(lambda names: len(names) > 3 and names.index("docs") + 1 < len(names) and names[names.index("docs") + 1].endswith(".md"), "docs opened")
	before = run.texts(rows + " .name")
	if run.phone:
		page.click(".ex-search-field")
	else:
		page.keyboard.press("Control+;")
		page.wait_for_function("() => document.activeElement.classList.contains('ex-search-field')", timeout=3000)
	page.keyboard.type(needle)
	wait_rows(lambda names: names == ["src", "hay-" + run.viewport, "deep", needle + ".c"], "the file in folders never opened, and the folders that lead to it")
	check(run.texts(rows + " mark.ex-hit") == [needle], "its name marked")
	check(run.texts(".ex-search-note") == ["1 result"], "the box says how many: %s" % run.texts(".ex-search-note"))
	run.shot("found")
	page.fill(".ex-search-field", "hay-" + run.viewport)
	wait_rows(lambda names: names == ["src", "hay-" + run.viewport], "a folder by its name")
	check(page.get_attribute(rows + ":has-text('hay-%s')" % run.viewport, "aria-expanded") == "false", "a folder that matches by its name shows closed: opening it shows all it holds")
	page.focus(".ex-search-field")
	page.keyboard.press("Escape")
	wait_rows(lambda names: names == before, "Escape gives the tree back as it was (%s)" % before)
	check([t for t in run.texts(".ex-search-note") if t] == [], "the note goes with the query")
	run.shot("restored")
	run.request("fs.delete", {"wsId": ws, "path": folder, "recursive": True})


@scenario(viewports=("desktop",))
def explorer_menus_reach_outside(run):
	"""Solution Explorer's menus (owner, 2026-10-26: "better right click menu options ... open in file explorer etc"),
	grouped as Visual Studio groups them: a folder has Open Folder in File Explorer beside Open in Terminal, a file Open
	Containing Folder; they ask the server (fs.reveal), which shows the place in its own machine's file manager - one
	with test hooks starts nothing (docs/10 "Files")."""
	page = run.open()
	page.evaluate("""() => {
		window.ied_revealed = [];
		const request = ied_shell.client.request.bind(ied_shell.client);
		ied_shell.client.request = (method, params, options) => {
			if (method === 'fs.reveal') window.ied_revealed.push(params.path);
			return request(method, params, options);
		};
	}""")
	rows = ".explorer .tree-row"
	page.click(rows + ":has-text('src')", button="right")
	page.wait_for_selector(".menu")
	labels = run.texts(".menu .menu-item .label")
	check(labels.index("Open Folder in File Explorer") + 1 == labels.index("Open in Terminal"), "File Explorer and the terminal together: %s" % labels)
	run.shot("folder-menu")
	page.click(".menu-item:has-text('Open Folder in File Explorer')")
	page.wait_for_function("() => window.ied_revealed.length === 1", timeout=5000)
	page.click(rows + ":has-text('src')")
	page.wait_for_selector(rows + ":has-text('main.c')")
	page.click(rows + ":has-text('main.c')", button="right")
	page.wait_for_selector(".menu")
	labels = run.texts(".menu .menu-item .label")
	check("Open Containing Folder" in labels and "Open in Terminal" in labels, "a file's menu: %s" % labels)
	run.shot("file-menu")
	page.click(".menu-item:has-text('Open Containing Folder')")
	page.wait_for_function("() => window.ied_revealed.length === 2", timeout=5000)
	check(page.evaluate("() => window.ied_revealed") == ["src", "src/main.c"], "the folder, then the file: %s" % page.evaluate("() => window.ied_revealed"))
	time.sleep(0.3)
	check(page.query_selector(".toast.error, .toast:has-text('did not open')") is None, "no error")


@scenario()
def explorer_file_operations(run):
	page = run.open()
	name = "made-" + run.viewport
	page.click(".tree-row:has-text('src')", button="right")
	page.click(".menu-item:has-text('New File...')")
	page.wait_for_selector(".tree-edit")
	run.shot("naming")
	page.keyboard.type(name + ".c")
	page.keyboard.press("Enter")
	page.wait_for_selector(".tree-row:has-text('%s.c')" % name)
	page.wait_for_selector(".tab:has-text('%s.c')" % name)
	check(exists(run, "src/%s.c" % name), "the new file is on disk")
	page.click(".tree-row:has-text('%s.c')" % name)
	page.keyboard.press("F2")
	page.wait_for_selector(".tree-edit")
	check(page.evaluate("(() => { const i = document.querySelector('.tree-edit'); return [i.selectionStart, i.selectionEnd]; })()") == [0, len(name)], "the name is selected, not its extension")
	page.keyboard.type(name + "-renamed")
	page.keyboard.press("Enter")
	page.wait_for_selector(".tree-row:has-text('%s-renamed.c')" % name)
	check(exists(run, "src/%s-renamed.c" % name) and not exists(run, "src/%s.c" % name), "renamed on disk")
	page.click(".tree-row:has-text('%s-renamed.c')" % name)
	page.keyboard.press("Delete")
	page.wait_for_selector(".popup.dialog")
	run.shot("confirm-delete")
	page.keyboard.press("Escape")
	page.wait_for_selector(".popup.dialog", state="detached")
	check(exists(run, "src/%s-renamed.c" % name), "Escape keeps the file")
	page.keyboard.press("Delete")
	page.click(".popup.dialog button:has-text('Delete')")
	page.wait_for_selector(".tree-row:has-text('%s-renamed.c')" % name, state="detached")
	check(not exists(run, "src/%s-renamed.c" % name), "deleted on disk")
	page.click(".toast button:has-text('Undo')")
	page.wait_for_selector(".tree-row:has-text('%s-renamed.c')" % name)
	check(exists(run, "src/%s-renamed.c" % name), "Undo brought it back from the trash")
	page.click(".tree-row:has-text('%s-renamed.c')" % name)
	page.keyboard.press("Delete")
	page.click(".popup.dialog button:has-text('Delete')")
	page.wait_for_selector(".tree-row:has-text('%s-renamed.c')" % name, state="detached")
	page.click(".tree-row:has-text('src')", button="right")
	page.click(".menu-item:has-text('New Folder')")
	page.keyboard.type(name + "-dir")
	page.keyboard.press("Escape")
	page.wait_for_selector(".tree-edit", state="detached")
	check(not page.is_visible(".tree-row:has-text('%s-dir')" % name), "Escape makes nothing")
	page.click(".tree-row:has-text('src')", button="right")
	page.click(".menu-item:has-text('New Folder')")
	page.keyboard.type(name + "-dir")
	page.keyboard.press("Enter")
	page.wait_for_selector(".tree-row:has-text('%s-dir')" % name)
	run.shot("folder")
	page.click(".tree-row:has-text('%s-dir')" % name)
	page.keyboard.press("F2")
	page.keyboard.type(name + "-moved")
	page.keyboard.press("Enter")
	page.wait_for_selector(".tree-row:has-text('%s-moved')" % name)
	page.click(".tree-row:has-text('%s-moved')" % name)
	page.keyboard.press("Delete")
	check("everything in it" in page.text_content(".popup.dialog"), "a folder's delete says it takes its contents")
	page.click(".popup.dialog button:has-text('Delete')")
	page.wait_for_selector(".tree-row:has-text('%s-moved')" % name, state="detached")


@scenario()
def find_in_files(run):
	"""Ctrl+Shift+F, a query, the results by file, and a match opened at its place (docs/10 fs.search)."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	token = "findme_%s_%d" % (run.viewport, int(time.time()))
	run.request("fs.write", {"wsId": ws, "path": "src/find-%s.c" % run.viewport, "text": "int other;\n\tint %s = 1;\n" % token})
	page.click(".tree-row:has-text('README.md')")
	page.keyboard.press("Control+Shift+F")
	page.wait_for_selector(".fif-query")
	page.wait_for_function("document.activeElement && document.activeElement.classList.contains('fif-query')")
	page.keyboard.type(token)
	page.keyboard.press("Enter")
	page.wait_for_selector(".fif-results .tree-row:has-text('find-%s.c')" % run.viewport)
	check("1 match in 1 file" in page.text_content(".fif-status"), "the count: %s" % page.text_content(".fif-status"))
	run.shot("results")
	page.dblclick(".fif-results .tree-row:has-text('%s')" % token)
	page.wait_for_selector(".tab:has-text('find-%s.c')" % run.viewport)
	page.wait_for_function("document.querySelector('.statusbar') && document.querySelector('.statusbar').textContent.includes('Ln 2, Col 6')", timeout=20000)
	run.request("fs.delete", {"wsId": ws, "path": "src/find-%s.c" % run.viewport})


@scenario()
def go_to_all(run):
	"""Ctrl+, finds a file by a few letters of its name and opens it (docs/10 fs.files); Escape closes the picker."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	name = "gotoall%s%d.c" % (run.viewport, int(time.time()))
	run.request("fs.write", {"wsId": ws, "path": "src/deep/%s" % name, "text": "int x;\n"})
	page.click(".tree-row:has-text('README.md')")
	page.keyboard.press("Control+Comma")
	page.wait_for_selector(".picker .palette-input")
	page.keyboard.press("Escape")
	page.wait_for_selector(".picker", state="detached")
	page.keyboard.press("Control+Comma")
	page.wait_for_selector(".picker .palette-input")
	page.keyboard.type("gtall" + name[7:-2])
	page.wait_for_selector(".picker .menu-item.sel:has-text('%s')" % name)
	check("src/deep" in page.text_content(".picker .menu-item.sel"), "the folder beside the name")
	run.shot("picker")
	page.keyboard.press("Enter")
	page.wait_for_selector(".tab:has-text('%s')" % name)
	check(page.query_selector(".picker") is None, "the picker closes on a pick")
	run.request("fs.delete", {"wsId": ws, "path": "src/deep/%s" % name})


def active_tab(page):
	return page.evaluate("ied_shell.context.get('activeTab')")


@scenario(viewports=("desktop",))
def navigate_back_and_forward(run):
	"""Ctrl+- goes back to where the cursor was before a jump to another document, Ctrl+Shift+- forward again."""
	page = run.open()
	open_main_c(run, page)
	page.click(".monaco-editor .view-lines")
	page.evaluate("ied_shell.commands.run('ied.editor.goTo', { path: 'README.md', line: 0, col: 0 })")
	page.wait_for_function("ied_shell.context.get('activeTab') === 'doc:README.md'", timeout=20000)
	page.wait_for_function("ied_shell.views.entries.get('doc:README.md').instance.editor.hasTextFocus()", timeout=20000)
	page.keyboard.press("Control+Minus")
	page.wait_for_function("ied_shell.context.get('activeTab') === 'doc:src/main.c'", timeout=20000)
	page.keyboard.press("Control+Shift+Minus")
	page.wait_for_function("ied_shell.context.get('activeTab') === 'doc:README.md'", timeout=20000)
	check(active_tab(page) == "doc:README.md", "forward again")


@scenario(viewports=("desktop",))
def toggle_header_and_code(run):
	"""Ctrl+K, Ctrl+O between a C file and its header (the languages plugin's headerSourcePairs)."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	for name in ("pair.c", "pair.h"):
		run.request("fs.write", {"wsId": ws, "path": "src/" + name, "text": "int pair;\n"})
	page.evaluate("ied_shell.commands.run('ied.editor.goTo', { path: 'src/pair.c', line: 0 })")
	page.wait_for_function("ied_shell.views.entries.get('doc:src/pair.c') && ied_shell.views.entries.get('doc:src/pair.c').instance.editor.hasTextFocus()", timeout=20000)
	page.keyboard.press("Control+K")
	page.keyboard.press("Control+O")
	page.wait_for_function("ied_shell.context.get('activeTab') === 'doc:src/pair.h'", timeout=20000)
	header = "ied_shell.views.entries.get('doc:src/pair.h').instance"
	page.wait_for_function("%s && %s.model && %s.sync.holdsLease && %s.editor.hasTextFocus()" % (header, header, header, header), timeout=20000)
	page.keyboard.press("Control+K")
	page.keyboard.press("Control+C")
	page.wait_for_function("%s.model.getValue().startsWith('//')" % header, timeout=10000)
	check(True, "Ctrl+K, Ctrl+C still comments the line")
	for name in ("pair.c", "pair.h"):
		run.request("fs.delete", {"wsId": ws, "path": "src/" + name})


@scenario(viewports=("desktop",))
def renamed_document_follows(run):
	"""A file renamed while it is open: its tab moves to the new name with the unsaved text (docs/10)."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	run.request("fs.write", {"wsId": ws, "path": "src/follow.c", "text": "int x;\n", "expectedRevision": 0})
	page.click(".tree-row:has-text('src')")
	page.wait_for_selector(".tree-row:has-text('follow.c')")
	page.dblclick(".tree-row:has-text('follow.c')")
	page.wait_for_function("ied_shell.views.entries.get('doc:src/follow.c') && ied_shell.views.entries.get('doc:src/follow.c').instance && ied_shell.views.entries.get('doc:src/follow.c').instance.model", timeout=30000)
	page.click(".monaco-editor .view-lines")
	page.keyboard.press("Control+End")
	page.keyboard.type("int y;")
	page.wait_for_selector(".tab:has-text('follow.c') .dirty")
	page.wait_for_function("ied_shell.views.entries.get('doc:src/follow.c').instance.sync.pending === 0", timeout=10000)
	run.request("fs.rename", {"wsId": ws, "from": "src/follow.c", "to": "src/followed.c"})
	page.wait_for_selector(".tab:has-text('followed.c')")
	page.wait_for_selector(".tab:has-text('follow.c')", state="detached")
	page.wait_for_function("ied_shell.views.entries.get('doc:src/followed.c') && ied_shell.views.entries.get('doc:src/followed.c').instance && ied_shell.views.entries.get('doc:src/followed.c').instance.model", timeout=30000)
	text = page.evaluate("ied_shell.views.entries.get('doc:src/followed.c').instance.model.getValue()")
	check(text == "int x;\nint y;", "the unsaved text came along: %r" % text)
	page.wait_for_selector(".tab:has-text('followed.c') .dirty")
	run.shot("followed")
	page.keyboard.press("Control+S")
	page.wait_for_selector(".tab:has-text('followed.c') .dirty", state="detached")
	check(run.request("fs.read", {"wsId": ws, "path": "src/followed.c"})["text"] == "int x;\nint y;", "saved under the new name")
	check(not exists(run, "src/follow.c"), "nothing written back to the old name")
	run.request("fs.delete", {"wsId": ws, "path": "src/followed.c"})


# ---------------------------------------------------------------------------------------------------------------
# Editing (Monaco on server documents)

def open_main_c(run, page):
	page.click(".tree-row:has-text('src')")
	page.wait_for_selector(".tree-row:has-text('main.c')")
	page.dblclick(".tree-row:has-text('main.c')")
	page.wait_for_selector(".monaco-editor .view-lines", timeout=30000)
	page.wait_for_function("ied_shell.views.entries.get('doc:src/main.c') && ied_shell.views.entries.get('doc:src/main.c').instance && ied_shell.views.entries.get('doc:src/main.c').instance.sync.version > 0", timeout=20000)


def take_over(page):
	"""Edit Here, when a window of an earlier scenario still holds the lease (it lasts until two minutes idle, docs/11)."""
	if page.is_visible(".ed-bar button:has-text('Edit Here')"):
		page.click(".ed-bar button:has-text('Edit Here')")
		page.wait_for_selector(".ed-bar", state="hidden")


def editor_text(page):
	return page.evaluate("ied_shell.views.entries.get('doc:src/main.c').instance.model.getValue()")


def server_text(run):
	return run.request("fs.read", {"wsId": run.page.evaluate("ied_shell.wsId"), "path": "src/main.c"})["text"]


def settled(page):
	page.wait_for_function("ied_shell.views.entries.get('doc:src/main.c').instance.sync.pending === 0", timeout=10000)


@scenario()
def edit_and_save(run):
	page = run.open()
	open_main_c(run, page)
	take_over(page)
	page.click(".monaco-editor .view-lines")
	page.keyboard.press("Control+Home")
	page.keyboard.type("// edited in IED\n")
	page.wait_for_selector(".tab:has-text('main.c') .dirty")
	run.shot("typed")
	page.keyboard.press("Control+S")
	page.wait_for_selector(".tab:has-text('main.c') .dirty", state="detached")
	check(server_text(run).startswith("// edited in IED\n"), "saved to disk: %r" % server_text(run)[:40])
	check("Ln 2, Col 1" in run.texts(".statusbar [data-item='ied.editor.status']")[0], "the status bar has the cursor: %s" % run.texts(".statusbar .st"))
	run.reload()
	open_main_c(run, page)
	take_over(page)
	check(editor_text(page).startswith("// edited in IED\n"), "the saved text after a reload")
	page.click(".monaco-editor .view-lines")
	page.keyboard.press("Control+Home")
	for _ in range(len("// edited in IED\n")):
		page.keyboard.press("Delete")
	settled(page)
	page.keyboard.press("Control+S")
	page.wait_for_selector(".tab:has-text('main.c') .dirty", state="detached")
	check(not server_text(run).startswith("// edited"), "the file is as it was")


@scenario(viewports=("desktop",))
def undo_to_saved_is_clean(run):
	"""Typing marks the tab unsaved; undoing back to the file's text clears the mark (docs/10 "dirty")."""
	page = run.open()
	open_main_c(run, page)
	take_over(page)
	before = server_text(run)
	page.click(".monaco-editor .view-lines")
	page.keyboard.press("Control+Home")
	page.keyboard.type("xy")
	page.wait_for_selector(".tab:has-text('main.c') .dirty")
	page.keyboard.press("Control+Z")
	page.wait_for_selector(".tab:has-text('main.c') .dirty", state="detached")
	check(editor_text(page) == before and server_text(run) == before, "the text is the file's, which was not written")


@scenario(viewports=("desktop",))
def track_changes_margin(run):
	"""A typed line is marked unsaved, then saved once saved; undone and saved again, the file is as it was and
	nothing is marked (docs/10 doc.baseline)."""
	page = run.open()
	open_main_c(run, page)
	take_over(page)
	before = editor_text(page)
	page.click(".monaco-editor .view-lines")
	page.keyboard.press("Control+Home")
	page.keyboard.type("// margin\n")
	page.wait_for_selector(".monaco-editor .tc-unsaved")
	run.shot("unsaved")
	page.keyboard.press("Control+S")
	# Earlier scenarios may have saved main.c already, so saved marks alone do not say this save landed.
	page.wait_for_selector(".monaco-editor .tc-unsaved", state="detached", timeout=10000)
	check(page.query_selector(".monaco-editor .tc-saved") is not None, "saved: the edited line is marked saved")
	run.shot("saved")
	for _ in range(20):
		if editor_text(page) == before:
			break
		page.keyboard.press("Control+Z")
	settled(page)
	page.keyboard.press("Control+S")
	page.wait_for_selector(".monaco-editor .tc-saved", state="detached")
	check(page.query_selector(".monaco-editor .tc-unsaved") is None and server_text(run) == before, "the file is as it was")


@scenario(viewports=("desktop",))
def file_outside_the_workspace(run):
	"""A file a language server named outside the workspace opens read-only at its place, its tab named by the file,
	the bar saying where it is (docs/10 "Files outside the workspace")."""
	page = run.open()
	name = "outside%d.h" % int(time.time())
	uri = run.request("testhooks.external", {"name": name, "text": "int outside;\n"})["uri"]
	page.evaluate("(uri) => ied_shell.commands.run('ied.editor.goTo', { path: uri, line: 0, col: 4 })", uri)
	page.wait_for_selector(".tab:has-text('%s')" % name)
	page.wait_for_selector(".ed-bar:has-text('outside the workspace')")
	model = "ied_shell.views.entries.get('doc:' + uri).instance.model"
	page.wait_for_function("(uri) => { const e = ied_shell.views.entries.get('doc:' + uri); return !!(e && e.instance && e.instance.model); }", arg=uri, timeout=20000)
	run.shot("external")
	page.keyboard.type("x")
	check(page.evaluate("(uri) => " + model + ".getValue()", uri) == "int outside;\n", "read-only: typing changes nothing")
	check("Ln 1, Col 5" in run.texts(".statusbar [data-item='ied.editor.status']")[0], "at its place: %s" % run.texts(".statusbar .st"))


@scenario(viewports=("desktop", "phone"))
def markdown_preview_ticks_a_task(run):
	"""The preview of a Markdown file shows its tasks, tables and code; ticking a box writes "[x]" into the document
	(J10, F-EDT-91/92)."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	path = "docs/tasks-%s.md" % run.viewport
	run.request("fs.write", {"wsId": ws, "path": path, "text": "# Tasks\n\n- [ ] write the preview\n- [x] test it\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```c\nint x;\n```\n"})
	page.evaluate("(path) => ied_shell.commands.run('ied.markdown.preview', { path })", path)
	page.wait_for_selector(".md-preview input[data-task='2']")
	check(page.query_selector(".md-preview table td") is not None and page.query_selector(".md-preview pre") is not None, "the table and the code block")
	run.shot("preview")
	page.click(".md-preview input[data-task='2']")
	doc = "ied_shell.views.entries.get('mdpreview:' + path).instance.sync"
	page.wait_for_function("(path) => " + doc + ".pending === 0 && " + doc + ".dirty", arg=path, timeout=10000)
	page.wait_for_selector(".md-preview input[data-task='2'][checked]")
	page.evaluate("(path) => " + doc + ".save()", path)
	check("- [x] write the preview" in run.request("fs.read", {"wsId": ws, "path": path})["text"], "the box is ticked in the file")
	run.request("fs.delete", {"wsId": ws, "path": path})


@scenario()
def markdown_preview_beside_is_tethered(run):
	"""Open Preview to the Side opens the preview in a group beside its file, tethered (docs/15 "Tethered tabs"): it
	scrolls with the editor, both tabs carry the link, and closing the file closes the preview. The editor keeps its
	cursor: the preview's subscription brings the document's snapshot again, and the same text leaves the model alone."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	path = "docs/tether-%s.md" % run.viewport
	run.request("fs.write", {"wsId": ws, "path": path, "text": "".join("## Section %d\n\nText %d.\n\n" % (i, i) for i in range(60))})
	page.evaluate("(path) => ied_shell.commands.run('ied.editor.goTo', { path })", path)
	editor = "ied_shell.views.entries.get('doc:' + path).instance"
	page.wait_for_function("(path) => { const e = ied_shell.views.entries.get('doc:' + path); return !!(e && e.instance && e.instance.model); }", arg=path, timeout=20000)
	page.evaluate("(path) => " + editor + ".editor.setPosition({ lineNumber: 30, column: 3 })", path)
	page.evaluate("(path) => ied_shell.commands.run('ied.markdown.previewBeside', { path })", path)
	page.wait_for_selector(".md-preview h2")
	check(page.evaluate("(path) => " + editor + ".editor.getPosition().lineNumber", path) == 30, "the editor's cursor stays where it was")
	check(len(page.query_selector_all(".dock-host:not([hidden]) .dock-group.well")) == 2, "the preview is in a group of its own")
	check(len(page.query_selector_all(".dock-host:not([hidden]) .dock-group.well .tab .tether")) == 2, "both tabs show the tether")
	page.evaluate("(path) => " + editor + ".editor.setScrollTop(600)", path)
	page.wait_for_function("document.querySelector('.md-preview').scrollTop > 100", timeout=5000)
	run.shot("beside")
	page.evaluate("(path) => ied_shell.closeTab('doc:' + path)", path)
	page.wait_for_function("!document.querySelector('.md-preview')", timeout=5000)
	check(len(page.query_selector_all(".dock-host:not([hidden]) .dock-group.well")) == 1, "its group went with it")
	run.request("fs.delete", {"wsId": ws, "path": path})


@scenario(viewports=("desktop",))
def markdown_preview_follows_its_group(run):
	"""A Markdown file's tab strip has Open Preview to the Side beside its Open documents list (the "tab/title" menu),
	and the preview follows the Markdown file its group shows, as VS Code's does: another .md made active there takes
	its place; a file of another kind leaves it on the last one (docs/15 "Tethered tabs")."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	other = "docs/follow-%s.md" % run.viewport
	run.request("fs.write", {"wsId": ws, "path": other, "text": "# Followed\n"})
	for path in ("src/main.c", other, "README.md"):
		page.evaluate("(path) => ied_shell.commands.run('ied.editor.goTo', { path })", path)
		page.wait_for_selector(".dock-host:not([hidden]) .tab:has-text('%s')" % path.split("/")[-1])
	button = ".dock-host:not([hidden]) .tabs-tail .tabs-action[data-command='ied.markdown.previewBeside']"
	page.click(button)
	page.wait_for_selector(".dock-host:not([hidden]) .tab:has-text('Preview README.md')")
	check(len(page.query_selector_all(".dock-host:not([hidden]) .dock-group.well")) == 2, "the preview is in a group beside")
	page.click(".dock-host:not([hidden]) .tab:has-text('%s')" % other.split("/")[-1])
	page.wait_for_selector(".dock-host:not([hidden]) .tab:has-text('Preview %s')" % other.split("/")[-1], timeout=5000)
	page.wait_for_selector(".md-preview h1:has-text('Followed')")
	check(page.query_selector(".dock-host:not([hidden]) .tab:has-text('Preview README.md')") is None, "in its place, not beside it")
	run.shot("followed")
	page.click(".dock-host:not([hidden]) .tab:has-text('main.c')")
	time.sleep(0.6)
	check(page.is_visible(".dock-host:not([hidden]) .tab:has-text('Preview %s')" % other.split("/")[-1]), "a C file leaves it on the last Markdown file")
	check(not page.is_visible(button), "no preview button for a C file")
	run.request("fs.delete", {"wsId": ws, "path": other})


@scenario(viewports=("desktop",))
def markdown_preview_follows_the_explorer(run):
	"""The owner's case (2026-10-26, "i will open a .md file preview then i will open a new .md file from the file
	explorer but the preview tab will not update"): a Markdown file opened from Solution Explorer (its group's preview
	tab), its preview beside it, then another .md clicked there - it takes the first one's place and its tethers, so the
	preview shows it. With the focus in the preview's group, a file from Solution Explorer still goes to the group the
	preview follows (docs/15 "Tethered tabs")."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	names = ["explore-%d-%s.md" % (i, run.viewport) for i in range(3)]
	for i, name in enumerate(names):
		run.request("fs.write", {"wsId": ws, "path": "docs/" + name, "text": "# Explored %d\n" % i})
	host = ".dock-host:not([hidden]) "
	page.click(host + ".tree-row:has-text('docs')")
	page.wait_for_selector(host + ".tree-row:has-text('%s')" % names[0])
	page.click(host + ".tree-row:has-text('%s')" % names[0])
	page.wait_for_selector(host + ".tab.preview:has-text('%s')" % names[0])
	page.click(host + ".tabs-tail .tabs-action[data-command='ied.markdown.previewBeside']")
	page.wait_for_selector(".md-preview h1:has-text('Explored 0')")
	page.click(host + ".tree-row:has-text('%s')" % names[1])
	page.wait_for_selector(".md-preview h1:has-text('Explored 1')", timeout=5000)
	check(page.query_selector(host + ".tab:has-text('Preview %s')" % names[0]) is None, "the preview tab followed, no second one")
	lead, follower = "doc:docs/" + names[1], "mdpreview:docs/" + names[1]
	check(page.evaluate("ied_shell.doc.tethers") == [{"lead": lead, "follower": follower, "closes": True}], "tethered to the file it shows: %s" % page.evaluate("ied_shell.doc.tethers"))
	run.shot("followed")
	page.click(".md-preview h1")
	page.click(host + ".tree-row:has-text('%s')" % names[2])
	page.wait_for_selector(".md-preview h1:has-text('Explored 2')", timeout=5000)
	wells = page.evaluate("ied_shell.tabsState().groups.filter((g) => g.well && g.activity === 'ied.editor').map((g) => g.tabs)")
	check(wells == [["doc:docs/" + names[2]], ["mdpreview:docs/" + names[2]]], "opened in the followed group, the preview beside: %s" % wells)
	run.shot("from-the-preview")
	page.evaluate("(ref) => ied_shell.closeTab(ref)", "doc:docs/" + names[2])
	page.wait_for_function("!document.querySelector('.md-preview')", timeout=5000)
	for name in names:
		run.request("fs.delete", {"wsId": ws, "path": "docs/" + name})


@scenario(viewports=("desktop",))
def browsing_markdown_leaves_no_editor_behind(run):
	"""Markdown files browsed one after another in the preview tab, a preview beside the first (owner, 2026-10-23: the
	app's memory kept rising while browsing .md files): no tether names a file the preview tab no longer shows - each
	file in its place takes the tether over and the preview follows it (owner, 2026-10-26) - and no editor outlives its
	tab: the tether's tooltip made the gone file's editor again on every render, and a view that arrived after its tab
	was released was never disposed."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	paths = ["docs/browse-%d-%s.md" % (i, run.viewport) for i in range(6)]
	for i, path in enumerate(paths):
		run.request("fs.write", {"wsId": ws, "path": path, "text": "# Page %d\n" % i})
	ready = "(path) => { const e = ied_shell.views.entries.get('doc:' + path); return !!(e && e.instance && e.instance.model); }"
	page.evaluate("(path) => ied_shell.openTab('doc:' + path, { preview: true })", paths[0])
	page.wait_for_function(ready, arg=paths[0], timeout=20000)
	page.evaluate("(path) => ied_shell.commands.run('ied.markdown.previewBeside', { path })", paths[0])
	page.wait_for_selector(".md-preview h1")
	for path in paths[1:]:
		page.evaluate("(path) => ied_shell.openTab('doc:' + path, { preview: true })", path)
		page.wait_for_function(ready, arg=path, timeout=10000)
	page.wait_for_selector(".md-preview h1:has-text('Page 5')", timeout=5000)
	time.sleep(0.5)
	tethers = page.evaluate("ied_shell.doc.tethers || []")
	check(tethers == [{"lead": "doc:" + paths[-1], "follower": "mdpreview:" + paths[-1], "closes": True}], "one tether, the shown file's with its preview: %s" % tethers)
	check(page.evaluate("monaco.editor.getEditors().length") == 1, "one editor, the open tab's: %s" % page.evaluate("monaco.editor.getEditors().map((e) => e.getModel() && e.getModel().uri.path)"))
	page.evaluate("(path) => ied_shell.closeTab('doc:' + path)", paths[-1])
	page.wait_for_function("!document.querySelector('.md-preview')", timeout=5000)
	for path in paths:
		run.request("fs.delete", {"wsId": ws, "path": path})


@scenario(viewports=("desktop",))
def counterpart_follows_its_group(run):
	"""A C file's tab strip has Open Header / Code File to the Side (the C/C++ plugin's "tab/title" item), and the header
	follows the file its group shows, as a Markdown preview does, because the plugin's headerSourcePairs say `follow`:
	another C file's header takes its place, a file without one leaves it, and a header shown on the right brings its
	code file to the left (docs/15 "Tethered tabs")."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	made = ["src/tether_one.c", "src/tether_one.h", "src/tether_two.c", "src/tether_two.h", "src/tether_lone.c"]
	for path in made:
		run.request("fs.write", {"wsId": ws, "path": path, "text": "int %s;\n" % path.split("/")[-1].replace(".", "_")})
	host = ".dock-host:not([hidden]) "
	for path in ("src/tether_two.c", "src/tether_lone.c", "src/tether_one.c"):
		page.evaluate("(path) => ied_shell.commands.run('ied.editor.goTo', { path })", path)
		page.wait_for_selector(host + ".tab:has-text('%s')" % path.split("/")[-1])
	page.click(host + ".tabs-tail .tabs-action[data-command='ied.editor.openCounterpartBeside']")
	page.wait_for_selector(host + ".tab:has-text('tether_one.h')", timeout=10000)
	check(len(page.query_selector_all(host + ".dock-group.well")) == 2, "the header is in a group beside")
	page.click(host + ".tab:has-text('tether_two.c')")
	page.wait_for_selector(host + ".tab:has-text('tether_two.h')", timeout=10000)
	page.wait_for_selector(host + ".tab:has-text('tether_one.h')", state="detached", timeout=5000)
	check(page.evaluate("ied_shell.tetheredWith('doc:src/tether_two.c')") == ["doc:src/tether_two.h"], "tethered to the file it follows")
	run.shot("followed")
	page.click(host + ".tab:has-text('tether_lone.c')")
	time.sleep(0.8)
	check(page.is_visible(host + ".tab.on:has-text('tether_two.h')"), "a file without a header leaves it on the last one")
	page.click(host + ".tab:has-text('tether_two.h')")
	page.evaluate("ied_shell.commands.run('ied.editor.goTo', { path: 'src/tether_one.h' })")
	page.wait_for_selector(host + ".tab.on:has-text('tether_one.c')", timeout=10000)
	check(page.evaluate("ied_shell.tetheredWith('doc:src/tether_one.h')") == ["doc:src/tether_one.c"], "a header shown on the right brings its code file to the left")
	run.shot("reverse")
	for path in made:
		page.evaluate("(path) => ied_shell.closeTab('doc:' + path)", path)
		run.request("fs.delete", {"wsId": ws, "path": path})


@scenario(viewports=("desktop", "phone"), targets=("mock",))
def markdown_image_opens_in_the_viewer(run):
	"""A workspace image in a Markdown preview (`/w/<wsId>/files/`) shows at its size when clicked (imageview.js); Escape
	ends it. The mock serves shots/screen.png (the real server any image of the workspace, a server check)."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	path = "docs/pictures-%s.md" % run.viewport
	run.request("fs.write", {"wsId": ws, "path": path, "text": "# Pictures\n\n![the screen](../shots/screen.png)\n"})
	page.evaluate("(path) => ied_shell.commands.run('ied.markdown.preview', { path })", path)
	page.wait_for_function("(() => { const i = document.querySelector('.md-preview img[data-path]'); return i && i.complete && i.naturalWidth === 320; })()", timeout=10000)
	page.click(".md-preview img[data-path]")
	page.wait_for_selector(".image-view img")
	check(run.texts(".image-view-head .mono") == ["shots/screen.png"], "the viewer names the workspace path")
	run.shot("viewer")
	page.keyboard.press("Escape")
	page.wait_for_selector(".image-view", state="detached")
	run.request("fs.delete", {"wsId": ws, "path": path})


@scenario(viewports=("desktop", "phone"), targets=("real",))
def files_open_in_their_viewers(run):
	"""Files that are not text open in their viewers (docs/33): a TGA in the image viewer, its size and format in the
	toolbar and the texel under a tap in the status line; a binary the text editor is asked for offers the hex view in
	its place, which shows its bytes (the server's byte ranges, docs/10)."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	picture = "art/tiny-%s.tga" % run.viewport
	blob = "data/blob-%s.xyz" % run.viewport
	# A 2 x 2 top-down 24-bit TGA whose bytes are all ASCII, so fs.write's text carries them as they are.
	tga = [0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 0, 2, 0, 24, 32, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120]
	run.request("fs.write", {"wsId": ws, "path": picture, "text": "".join(chr(b) for b in tga)})
	run.request("fs.write", {"wsId": ws, "path": blob, "text": "head\u0000tail"})
	page.wait_for_function("ied_shell.views.kinds.has('image') && ied_shell.views.kinds.has('hex')", timeout=20000)
	check(page.evaluate("(p) => ied_shell.fileRef(p)", picture) == "image:" + picture, "a TGA opens in the image viewer")
	page.evaluate("(p) => ied_shell.openTab(ied_shell.fileRef(p), { preview: false })", picture)
	view = "div.view[data-ref='image:%s']" % picture
	page.wait_for_function("(v) => (document.querySelector(v + ' .ft-info') || {}).textContent === '2 x 2TGA 24-bit30 B'", arg=view, timeout=20000)
	stage = page.query_selector(view + " .ft-stage")
	stage.focus()
	page.keyboard.press("+", delay=10)
	for _ in range(9):
		page.keyboard.press("+")
	page.wait_for_function("(v) => document.querySelector(v + ' .ft-zoom').textContent === '3200%'", arg=view, timeout=5000)
	box = stage.bounding_box()
	page.mouse.click(box["x"] + box["width"] / 2 + 16, box["y"] + box["height"] / 2 + 16)
	page.wait_for_function("(v) => document.querySelector(v + ' .ft-readout').textContent.startsWith('X 1  Y 1   R 120  G 110  B 100')", arg=view, timeout=5000)
	run.shot("image")
	page.evaluate("(p) => ied_shell.openTab(ied_shell.fileRef(p), { preview: false })", blob)
	page.wait_for_selector("div.view[data-ref='doc:%s'] .ed-binary" % blob, timeout=20000)
	run.shot("binary")
	page.click("div.view[data-ref='doc:%s'] .ed-binary button:has-text('Open in Hex Viewer')" % blob)
	row = "div.view[data-ref='hex:%s'] .ft-hex-row .ft-hx" % blob
	page.wait_for_selector(row, timeout=20000)
	check("".join(run.texts(row)[:2]).replace(" ", "").startswith("68656164007461696C"), "the hex view shows the file's bytes: %r" % run.texts(row)[:2])
	check(not page.query_selector("div.view[data-ref='doc:%s']" % blob), "the text editor's tab gave way to the hex view")
	run.shot("hex")
	for ref in ("image:" + picture, "hex:" + blob):
		page.evaluate("(r) => ied_shell.closeTab(r)", ref)
	for path in (picture, blob):
		run.request("fs.delete", {"wsId": ws, "path": path})


@scenario(viewports=("desktop",))
def launched_markdown_opens_with_its_preview(run):
	"""A launch URL's #open= (what `ied open notes.md` gives, docs/10): the file opens at its place with its preview
	beside it, where a box is ticked into the file (J10)."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	path = "docs/launched.md"
	run.request("fs.write", {"wsId": ws, "path": path, "text": "# Notes\n\n- [ ] call back\n"})
	page.goto(run.target.url + "/#open=" + ws + "/" + path + ":3")
	run.reload()
	page.wait_for_selector(".tab:has-text('Preview launched.md')")
	page.wait_for_function("(path) => { const e = ied_shell.views.entries.get('doc:' + path); return !!(e && e.instance && e.instance.model); }", arg=path, timeout=20000)
	check(page.evaluate("location.hash") == "", "the fragment is read once")
	page.click(".tab:has-text('Preview launched.md')")
	page.click(".md-preview input[data-task='2']")
	sync = "ied_shell.views.entries.get('mdpreview:' + path).instance.sync"
	page.wait_for_function("(path) => " + sync + ".pending === 0 && " + sync + ".dirty", arg=path, timeout=10000)
	page.evaluate("(path) => " + sync + ".save()", path)
	check(run.request("fs.read", {"wsId": ws, "path": path})["text"] == "# Notes\n\n- [x] call back\n", "ticked in the file")
	run.request("fs.delete", {"wsId": ws, "path": path})


@scenario(viewports=("desktop",), targets=("mock",))
def build_from_the_toolbar(run):
	"""The startup project's toolbar (docs/06): its configuration dropdown shared by every window, Ctrl+Shift+B building
	with the status bar counting and the Output showing the build, and a failed build turning the status bar red - still
	red after a reload - a click on it opening the Error List."""
	page = run.open()
	page.wait_for_selector(".toolbar .tb-item select[aria-label='Configuration']")
	check(page.query_selector(".toolbar .tb-item button[aria-label='Build']") is not None, "the build button")
	page.select_option(".toolbar select[aria-label='Configuration']", "Debug")
	other = run.open(fresh=False)
	other.wait_for_function("document.querySelector(\".toolbar select[aria-label='Configuration']\") && document.querySelector(\".toolbar select[aria-label='Configuration']\").value === 'Debug'", timeout=10000)
	run.page = page
	page.bring_to_front()
	page.click(".dock-host:not([hidden]) .dock-group")
	page.keyboard.press("Control+Shift+B")
	page.wait_for_selector(".statusbar[data-state='building']")
	run.wait_text(".statusbar", "Build demo", timeout=10000)
	run.wait_text(".output-text .line", "Build demo | Debug | x64", timeout=10000)
	check(page.is_visible(".dock-host:not([hidden]) .ah-flyout .panel-title:has-text('Output')"), "the auto-hidden Output slid out with the build")
	run.shot("building")
	page.wait_for_function("document.querySelector(\"select[aria-label='Show output from']\") && document.querySelector(\"select[aria-label='Show output from']\").value === 'build'", timeout=10000)
	run.wait_text(".statusbar", "Build succeeded", timeout=20000)
	check(page.query_selector(".statusbar[data-state='building']") is None, "the status bar is plain again")
	run.request("task.run", {"wsId": "w1", "task": "build-broken"})
	page.wait_for_selector(".statusbar[data-state='failed']", timeout=20000)
	run.wait_text(".statusbar", "Build (with an error) failed", timeout=5000)
	run.shot("failed")
	run.reload()
	page.wait_for_selector(".statusbar[data-state='failed']", timeout=10000)
	run.wait_text(".statusbar", "Build (with an error) failed", timeout=5000)
	page.click(".statusbar [data-item='ied.tasks.status']")
	page.wait_for_selector(".tab.active:has-text('Error List'), .dock-tab.active:has-text('Error List'), [role='tab'][aria-selected='true']:has-text('Error List')", timeout=10000)


EDITOR = "ied_shell.views.entries.get('doc:src/main.c').instance.editor"


def current_line(page):
	"""The 1-based line the current-statement decoration is on, or None."""
	return page.evaluate("(() => { const e = " + EDITOR + "; const d = e.getModel().getAllDecorations().find((d) => d.options.className === 'dbg-current-line'); return d ? d.range.startLineNumber : null; })()")


@scenario(viewports=("desktop",), targets=("mock",))
def debug_a_program(run):
	"""F9 sets a breakpoint, F5 starts the startup project's configuration and stops there - the current statement shown
	in the editor, the Call Stack and Locals filled, the status bar in the debugging color - F10 steps, another window
	shows the same stop, and Shift+F5 ends the session (docs/25)."""
	page = run.open()
	open_main_c(run, page)
	page.evaluate(EDITOR + ".setPosition({ lineNumber: 6, column: 2 })")
	page.evaluate(EDITOR + ".focus()")
	page.keyboard.press("F9")
	page.wait_for_selector(".monaco-editor .bp-glyph.bp-set")
	page.wait_for_selector(".toolbar button[aria-label='Start Debugging']")
	page.keyboard.press("F5")
	page.wait_for_function("(() => { const e = " + EDITOR + "; return e.getModel().getAllDecorations().some((d) => d.options.className === 'dbg-current-line'); })()", timeout=10000)
	check(current_line(page) == 6, "stopped at the breakpoint: line %s" % current_line(page))
	page.wait_for_selector(".statusbar[data-state='debugging']")
	page.wait_for_selector(".toolbar button[aria-label='Step Over (F10)']:not([disabled])")
	page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.callStack' })")
	run.wait_text(".cs-row", "main.c, line 6")
	check(len(page.query_selector_all("[aria-label='Call Stack'] .cs-row")) == 2, "two frames")
	run.shot("stopped")
	page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.locals' })")
	run.wait_text(".tree-row", "renderer")
	page.click(".tree-row:has-text('player') .tw")
	page.wait_for_function("[...document.querySelectorAll('.tree-row .lv-name')].some((e) => e.textContent === 'position')", timeout=10000)
	run.shot("locals")
	page.evaluate(EDITOR + ".focus()")
	page.keyboard.press("F10")
	page.wait_for_function("(() => { const e = " + EDITOR + "; const d = e.getModel().getAllDecorations().find((d) => d.options.className === 'dbg-current-line'); return d && d.range.startLineNumber === 7; })()", timeout=10000)
	other = run.open(fresh=False)
	open_main_c(run, other)
	other.wait_for_function("(() => { const e = " + EDITOR + "; const d = e.getModel().getAllDecorations().find((d) => d.options.className === 'dbg-current-line'); return d && d.range.startLineNumber === 7; })()", timeout=10000)
	run.page = page
	page.bring_to_front()
	page.evaluate(EDITOR + ".focus()")
	page.keyboard.press("Shift+F5")
	page.wait_for_selector(".statusbar[data-state='debugging']", state="detached", timeout=10000)
	check(current_line(page) is None, "the current statement is gone with the session")
	page.evaluate(EDITOR + ".setPosition({ lineNumber: 6, column: 2 })")
	page.keyboard.press("F9")
	page.wait_for_selector(".monaco-editor .bp-glyph", state="detached")


@scenario(viewports=("desktop",), targets=("mock",))
def debug_windows(run):
	"""Watch evaluates the workspace's expressions at each stop, a hover shows a value (DataTips), Threads lists the
	program's threads, and the Breakpoints window disables one (docs/25)."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	run.request("bp.set", {"wsId": ws, "path": "src/main.c", "breakpoints": [{"line": 5}]})
	run.request("watch.set", {"wsId": ws, "expressions": []})
	open_main_c(run, page)
	page.evaluate("ied_shell.commands.run('ied.debug.start')")
	page.wait_for_selector(".statusbar[data-state='debugging']")
	page.wait_for_function("(() => { const e = " + EDITOR + "; return e.getModel().getAllDecorations().some((d) => d.options.className === 'dbg-current-line'); })()", timeout=10000)
	page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.watch' })")
	page.fill(".watch-add", "renderer")
	page.press(".watch-add", "Enter")
	page.wait_for_function("[...document.querySelectorAll('.tree-row')].some((r) => r.textContent.includes('renderer') && r.textContent.includes('0x000001f4a2b0e000'))", timeout=10000)
	page.fill(".watch-add", "nonsense")
	page.press(".watch-add", "Enter")
	page.wait_for_selector(".tree-row .lv-value.c-error", timeout=10000)
	run.shot("watch")
	box = page.evaluate("(() => { const e = " + EDITOR + "; const p = e.getScrolledVisiblePosition({ lineNumber: 6, column: 11 }); const r = e.getDomNode().getBoundingClientRect(); return { x: r.left + p.left + 4, y: r.top + p.top + p.height / 2 }; })()")
	page.mouse.move(box["x"], box["y"])
	page.wait_for_selector(".monaco-hover:has-text('player = ')", timeout=10000)
	run.shot("hover")
	page.mouse.move(5, 5)
	page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.threads' })")
	run.wait_text(".cs-row", "main")
	page.keyboard.press("Control+Alt+B")
	page.wait_for_selector(".bp-grid.cs-row:has-text('main.c, line 6')")
	page.click(".bp-grid.cs-row input[type='checkbox']")
	page.wait_for_selector(".monaco-editor .bp-glyph.bp-disabled", timeout=10000)
	run.shot("breakpoints")
	page.evaluate("ied_shell.commands.run('ied.debug.stop')")
	page.wait_for_selector(".statusbar[data-state='debugging']", state="detached", timeout=10000)
	run.request("bp.set", {"wsId": ws, "path": "src/main.c", "breakpoints": []})
	run.request("watch.set", {"wsId": ws, "expressions": []})


@scenario(targets=("mock",))
def diagnostic_tools_while_debugging(run):
	"""Diagnostic Tools (F-DBG-52, docs/25): the debugging layout shows it on the right; it names the program's process
	and graphs its memory and CPU as the server samples them, busy while it runs and idle at a breakpoint; the samples
	stay to look at after the session ends."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	run.request("bp.set", {"wsId": ws, "path": "src/main.c", "breakpoints": [{"line": 9}]})
	try:
		open_main_c(run, page)
		page.evaluate("ied_shell.commands.run('ied.debug.start')")
		page.wait_for_selector(".statusbar[data-state='debugging']")
		page.wait_for_selector(".dock-host:not([hidden]) .dock .panel-title:has-text('Diagnostic Tools')")
		run.wait_text(".dt-head", "demo.exe (4242)", timeout=10000)
		page.wait_for_function("ied_shell.views.entries.get('ied.diagnosticTools').instance.usage.samples.length >= 4", timeout=10000)
		check("MB private" in run.texts(".dt-value")[0], "the memory now: %s" % run.texts(".dt-value"))
		box = page.locator(".dock-host:not([hidden]) .dock-group.tool:has(.panel-title:has-text('Diagnostic Tools'))").bounding_box()
		well = page.locator(".dock-host:not([hidden]) .dock-group.well").first.bounding_box()
		check(box["x"] > well["x"] + well["width"] - 2, "on the right of the documents: %s" % box)
		drawn = page.evaluate("[...document.querySelectorAll('.dt-graph')].map((c) => c.getContext('2d').getImageData(0, 0, c.width, c.height).data.some((v, i) => i % 4 === 3 && v > 0))")
		check(drawn == [True, True], "both graphs drawn: %s" % drawn)
		run.shot("graphs")
		page.click(".dock-host:not([hidden]) .dock-group.well .monaco-editor .view-lines")
		page.keyboard.press("Control+Alt+F2")
		page.wait_for_function("document.activeElement.closest('.view') && document.activeElement.closest('.view').dataset.ref === 'ied.diagnosticTools'", timeout=5000)
		page.evaluate("ied_shell.commands.run('ied.debug.stop')")
		page.wait_for_selector(".statusbar[data-state='debugging']", state="detached", timeout=10000)
		page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.diagnosticTools' })")
		page.wait_for_selector(".dock-host:not([hidden]) .ah-flyout .dt-graphs:not([hidden])")
		check(run.texts(".dt-head")[0].startswith("Diagnostics session"), "the ended session's samples are still there")
		time.sleep(0.3)
		run.shot("after")
	finally:
		run.request("bp.set", {"wsId": ws, "path": "src/main.c", "breakpoints": []})


@scenario(viewports=("phone",), targets=("mock",))
def debug_on_a_phone(run):
	"""On a phone the run controls are in the toolbar strip: Start Debugging stops at the breakpoint with the statement
	shown in the editor, Step Over moves it, the Call Stack is a pane, and Stop ends the session."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	run.request("bp.set", {"wsId": ws, "path": "src/main.c", "breakpoints": [{"line": 5}]})
	page.evaluate("ied_shell.commands.run('ied.editor.goTo', { path: 'src/main.c', line: 5 })")
	page.wait_for_selector(".monaco-editor .bp-glyph.bp-set", timeout=20000)
	page.tap(".phone-toolbar button[aria-label='Start Debugging']")
	page.wait_for_selector(".phone-toolbar[data-state='debugging']")
	page.wait_for_function("(() => { const e = " + EDITOR + "; const d = e.getModel().getAllDecorations().find((d) => d.options.className === 'dbg-current-line'); return d && d.range.startLineNumber === 6; })()", timeout=10000)
	page.wait_for_selector(".phone-toolbar button[aria-label='Step Over (F10)']:not([disabled])")
	run.shot("stopped")
	page.tap(".phone-toolbar button[aria-label='Step Over (F10)']")
	page.wait_for_function("(() => { const e = " + EDITOR + "; const d = e.getModel().getAllDecorations().find((d) => d.options.className === 'dbg-current-line'); return d && d.range.startLineNumber === 7; })()", timeout=10000)
	page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.callStack' })")
	run.wait_text(".cs-row", "main.c, line 7")
	run.shot("call-stack")
	page.tap(".phone-toolbar button[aria-label='Stop Debugging (Shift+F5)']")
	page.wait_for_selector(".phone-toolbar[data-state='debugging']", state="detached", timeout=10000)
	run.request("bp.set", {"wsId": ws, "path": "src/main.c", "breakpoints": []})


def latest_runs(run):
	"""The workspace's runs, the latest started first (the mock lists them oldest first)."""
	return sorted(run.request("task.runs", {"wsId": "w1"})["runs"], key=lambda r: -r["startedMs"])


@scenario(viewports=("desktop", "phone"), targets=("mock",))
def run_stop_and_restart(run):
	"""A run without the debugger (Ctrl+F5, the toolbar's Run) gets VS's Stop and Restart beside Start Debugging while it
	goes on: Restart cancels it and runs the task again, Stop cancels it, and both go once nothing runs."""
	page = run.open()
	bar = ".phone-toolbar" if run.phone else ".toolbar"
	run.request("task.run", {"wsId": "w1", "task": "run"})
	stop = bar + " button.tb-stop"
	page.wait_for_selector(stop, timeout=10000)
	label = page.get_attribute(stop, "aria-label")
	check(label.startswith("Stop Run "), "Stop names the run: %r" % label)
	check(page.is_visible(bar + " button.tb-restart"), "Restart shows too")
	run.shot("running")
	runs = latest_runs(run)
	before = runs[0]["runId"]
	(page.tap if run.phone else page.click)(bar + " button.tb-restart")
	deadline = time.monotonic() + 10
	while time.monotonic() < deadline:
		runs = latest_runs(run)
		if runs[0]["runId"] != before and runs[0]["status"] == "running":
			break
		time.sleep(0.2)
	check(runs[0]["runId"] != before and runs[0]["status"] == "running", "Restart ran the task again: %r" % runs)
	check(any(r["runId"] == before and r["status"] == "cancelled" for r in runs), "the first run was cancelled")
	page.wait_for_selector(stop, timeout=10000)
	(page.tap if run.phone else page.click)(stop)
	page.wait_for_selector(stop, state="detached", timeout=10000)
	check(latest_runs(run)[0]["status"] == "cancelled", "Stop cancelled the run")
	run.shot("stopped")


def terminal_text(page):
	"""What the shown terminal's screen says (xterm's rows)."""
	return page.evaluate("[...document.querySelectorAll('.term-view:not([hidden]) .xterm-rows > div')].map((r) => r.textContent).join('\n')")


def type_in_terminal(page, text):
	page.click(".term-view:not([hidden]) .xterm-screen")
	page.keyboard.type(text)
	page.keyboard.press("Enter")


@scenario(viewports=("desktop",))
def terminal_dock(run):
	"""The terminal dock under every activity (docs/15): New Terminal opens it with a shell on the server, typed commands
	run, another window shows the same screen and takes over typing, Ctrl+` collapses it to its header, Kill ends it."""
	page = run.open()
	page.wait_for_selector(".panel-dock .term-head")
	check(page.query_selector(".panel-dock.collapsed") is not None, "collapsed to its header at first")
	page.click(".term-head button[aria-label='New Terminal']")
	page.wait_for_selector(".panel-dock:not(.collapsed) .term-tab.on")
	page.wait_for_selector(".term-view:not([hidden]) .xterm-screen")
	marker = "ied-e2e-" + run.viewport
	type_in_terminal(page, "echo " + marker)
	page.wait_for_function("(m) => [...document.querySelectorAll('.term-view:not([hidden]) .xterm-rows > div')].filter((r) => r.textContent.includes(m)).length >= 2", arg=marker, timeout=30000)
	run.shot("typed")
	other = run.open(fresh=False)
	other.wait_for_selector(".term-tab")
	other.click(".term-tab")
	other.wait_for_function("(m) => [...document.querySelectorAll('.term-view:not([hidden]) .xterm-rows > div')].some((r) => r.textContent.includes(m))", arg=marker, timeout=20000)
	other.wait_for_selector(".term-view:not([hidden]) .term-bar:not([hidden])")
	other.click(".term-view:not([hidden]) .term-bar button")
	other.wait_for_selector(".term-view:not([hidden]) .term-bar", state="hidden")
	page.wait_for_selector(".term-view:not([hidden]) .term-bar:not([hidden])", timeout=10000)
	run.page = page
	page.bring_to_front()
	page.click(".term-head")
	page.keyboard.press("Control+`")
	page.wait_for_selector(".panel-dock.collapsed")
	page.keyboard.press("Control+`")
	page.wait_for_selector(".panel-dock:not(.collapsed)")
	page.click(".term-head button[aria-label='Kill Terminal']")
	page.wait_for_selector(".term-tab", state="detached", timeout=10000)
	check(page.is_visible(".term-empty"), "says how to open one")


@scenario(viewports=("phone",), targets=("mock",))
def terminal_on_a_phone(run):
	"""On a phone the terminal is a slide-up drawer from More, with a row of the keys a phone keyboard lacks."""
	page = run.open()
	page.tap(".phone-nav button[aria-label='More']")
	page.tap(".menu [role='menuitem']:has-text('Terminal')")
	page.wait_for_selector(".panel-dock.drawer.shown")
	page.tap(".term-head button[aria-label='New Terminal']")
	page.wait_for_selector(".term-view:not([hidden]) .xterm-screen")
	page.wait_for_selector(".term-keys button:has-text('Tab')")
	type_in_terminal(page, "echo from-the-phone")
	page.wait_for_function("[...document.querySelectorAll('.term-view:not([hidden]) .xterm-rows > div')].filter((r) => r.textContent.includes('from-the-phone')).length >= 2", timeout=20000)
	run.shot("drawer")
	page.tap(".term-head button[aria-label='Kill Terminal']")
	page.wait_for_selector(".term-tab", state="detached", timeout=10000)
	page.tap(".term-head button[aria-label='Hide the panel']")
	page.wait_for_selector(".panel-dock.drawer.shown", state="detached")


def open_terminal_dock(run, page):
	"""The terminal dock open: on a phone the drawer from More, on a desktop its header (collapsed at first)."""
	if run.phone:
		page.tap(".phone-nav button[aria-label='More']")
		page.tap(".menu [role='menuitem']:has-text('Terminal')")
		page.wait_for_selector(".panel-dock.drawer.shown")
	else:
		page.wait_for_selector(".panel-dock .term-head")


@scenario(viewports=("desktop", "phone"))
def terminal_profiles(run):
	"""New Terminal's menu (docs/05 "Terminal profiles"): the shells and the Python plugin's Python, one that cannot start
	greyed out (the mock's Git Bash), the default marked; Python opens a Python terminal - on the real server IED's own
	Python, which answers 6*7 - and its tab shows its icon; the Default Profile submenu sets what New Terminal runs."""
	page = run.open()
	open_terminal_dock(run, page)
	page.click(".term-head button[aria-label='New Terminal with Profile']")
	page.wait_for_selector(".menu [role='menuitem']:has-text('Python')")
	check(page.is_visible(".menu [role='menuitem']:has-text('Command Prompt')"), "the terminal's own shells are offered")
	check("Default" in page.inner_text(".menu"), "the default is marked")
	if run.target.kind == "mock":
		check(page.query_selector(".menu .menu-item.dis:has-text('Git Bash (not found)')") is not None, "one that cannot start is greyed out")
	run.shot("menu")
	page.click(".menu [role='menuitem']:has-text('Python')")
	page.wait_for_selector(".term-tab.on:has-text('Python')", timeout=20000)
	page.wait_for_selector(".term-view:not([hidden]) .xterm-screen")
	if run.target.kind == "real":
		page.wait_for_function("[...document.querySelectorAll('.term-view:not([hidden]) .xterm-rows > div')].some((r) => r.textContent.includes(\"IED's own Python\"))", timeout=30000)
		type_in_terminal(page, "6*7")
		page.wait_for_function("[...document.querySelectorAll('.term-view:not([hidden]) .xterm-rows > div')].some((r) => r.textContent.trim() === '42')", timeout=20000)
	run.shot("python")
	if not run.phone:
		page.click(".term-head button[aria-label='New Terminal with Profile']")
		page.hover(".menu [role='menuitem']:has-text('Default Profile')")
		page.click(".menu [role='menuitem']:has-text('Default Profile')")
		page.wait_for_selector(".menu >> nth=1")
		run.shot("default-submenu")
		page.locator(".menu").nth(1).locator("[role='menuitem']:has-text('Python')").click()
		page.wait_for_function("() => document.querySelectorAll('.menu').length === 0")
		page.click(".term-head button[aria-label='New Terminal']")
		page.wait_for_function("[...document.querySelectorAll('.term-tab')].filter((t) => t.textContent.includes('Python')).length === 2", timeout=20000)
		run.request("settings.set", {"tier": "app", "key": "terminal.defaultProfile", "value": ""})
	while page.query_selector(".term-tab"):
		count = len(page.query_selector_all(".term-tab"))
		page.click(".term-head button[aria-label='Kill Terminal']")
		page.wait_for_function("(n) => document.querySelectorAll('.term-tab').length < n", arg=count, timeout=10000)


@scenario(viewports=("desktop",), targets=("mock",))
def output_links_open_places(run):
	"""A place an Output line names is underlined and a click opens it (VS): a compiler's error opens its file at the line."""
	page = run.open()
	run.request("task.run", {"wsId": "w1", "task": "build-broken"})
	page.evaluate("ied_shell.commands.run('ied.output.show', { sourceId: 'build' })")
	page.wait_for_selector(".output-text .out-loc:has-text('player.c(11,61)')", timeout=20000)
	run.shot("links")
	page.click(".output-text .out-loc:has-text('player.c(11,61)')")
	page.wait_for_function("(() => { const e = ied_shell.views.entries.get('doc:src/game/player.c'); return !!(e && e.instance && e.instance.editor && e.instance.editor.getPosition() && e.instance.editor.getPosition().lineNumber === 11); })()", timeout=20000)


@scenario(viewports=("phone",), targets=("mock",))
def build_from_the_phone_strip(run):
	"""On a phone the toolbar views sit in a strip above the bottom nav (docs/15 "Phone"), colored like the status bar:
	a tap on Build shows the build's output, the strip is blue while it runs and red after a failed build; More offers
	the Command Palette for everything else."""
	page = run.open()
	page.wait_for_selector(".phone-toolbar select[aria-label='Configuration']")
	config = page.eval_on_selector(".phone-toolbar select[aria-label='Configuration']", "el => el.value")
	page.tap(".phone-toolbar button[aria-label='Build']")
	page.wait_for_selector(".phone-toolbar[data-state='building']")
	run.wait_text(".output-text .line", "Build demo | %s | x64" % config, timeout=10000)
	run.shot("building")
	page.wait_for_selector(".phone-toolbar[data-state='idle']", timeout=20000)
	run.request("task.run", {"wsId": "w1", "task": "build-broken"})
	page.wait_for_selector(".phone-toolbar[data-state='failed']", timeout=20000)
	run.shot("failed")
	page.tap(".phone-nav button[aria-label='More']")
	page.wait_for_selector(".menu [role='menuitem']:has-text('Command Palette'), .sheet :text('Command Palette')", timeout=5000)
	run.shot("more")


def restore(run, page, original):
	"""Puts main.c back as it was (through the server, so every window follows) and saves it."""
	sync = "ied_shell.views.entries.get('doc:src/main.c').instance.sync"
	settled(page)
	current = editor_text(page)
	lines = current.split("\n")
	whole = {"range": {"start": {"line": 0, "col": 0}, "end": {"line": len(lines) - 1, "col": len(lines[-1])}}, "text": original}
	run.request("testhooks.serverEdit", {"docId": page.evaluate(sync + ".docId"), "changes": [whole]})
	page.wait_for_function("ied_shell.views.entries.get('doc:src/main.c').instance.model.getValue() === " + json.dumps(original), timeout=10000)
	page.evaluate(sync + ".save()")
	check(server_text(run) == original, "main.c is back as it was")


def sidebar_of(page):
	return page.eval_on_selector_all(".sidebar .sb-act[data-activity]", "els => els.map(e => e.dataset.activity)")


def shown_activity(page):
	return page.evaluate("ied_shell.currentActivity()")


def written(page):
	page.wait_for_function("!ied_shell.layout.dirty && !ied_shell.layout.saving", timeout=10000)


def move_to_new_window(run, page, activity):
	"""The sidebar tab's menu: Move to New Window, the page of the window that opens."""
	page.click('.sb-act[data-activity="%s"]' % activity, button="right")
	with page.context.expect_page() as opened:
		page.click(".popup .row:has-text('Move to New Window'), .popup [role=menuitem]:has-text('Move to New Window')")
	other = opened.value
	other.on("pageerror", lambda e: run.errors.append("page error: %s" % e))
	other.on("console", lambda m: run.errors.append("console %s: %s (%s)" % (m.type, m.text, m.location.get("url", ""))) if m.type == "error" else None)
	other.wait_for_function("document.documentElement.dataset.ready === '1' && window.ied_shell && ied_shell.layout && ied_shell.layout.doc && ied_shell.client.state === 'live'", timeout=20000)
	other.wait_for_selector('.sb-act[data-activity="%s"]' % activity, timeout=10000)
	return other


def drop_activity(source, target, activity):
	"""A sidebar tab dragged from `source` and dropped on `target`, by the events the browser sends: the two are separate
	pages, which Playwright's mouse cannot cross (the real drag was checked on ied-desktop, docs/15 "Windows")."""
	data = source.evaluate("""(activity) => {
		const transfer = new DataTransfer();
		const button = document.querySelector('.sb-act[data-activity="' + activity + '"]');
		button.dispatchEvent(new DragEvent("dragstart", { bubbles: true, cancelable: true, dataTransfer: transfer }));
		return Object.fromEntries([...transfer.types].map((type) => [type, transfer.getData(type)]));
	}""", activity)
	target.evaluate("""(data) => {
		const transfer = new DataTransfer();
		for (const [type, value] of Object.entries(data)) transfer.setData(type, value);
		const send = (el, type) => el.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: transfer }));
		send(document.querySelector(".menubar"), "dragenter");
		const zone = document.querySelector(".window-drop");
		if (zone.hidden) throw new Error("the window does not offer itself as a drop target");
		send(zone, "dragover");
		send(zone, "drop");
	}""", data)
	source.evaluate("""(activity) => {
		const transfer = new DataTransfer();
		transfer.dropEffect = "move";
		const button = document.querySelector('.sb-act[data-activity="' + activity + '"]');
		button.dispatchEvent(new DragEvent("dragend", { bubbles: true, dataTransfer: transfer, clientX: 5, clientY: 5 }));
	}""", activity)


@scenario(viewports=("desktop",))
def sidebar_tab_docks_to_another_window(run):
	main = run.open()
	all_tabs = sidebar_of(main)
	check("ied.chat" in all_tabs and "ied.git" in all_tabs, "the sidebar lists the activities: %s" % all_tabs)
	open_main_c(run, main)
	check(shown_activity(main) == "ied.editor", "the editor shows")
	run.shot("before")

	# Chat goes to a window of its own: one monitor for the chat, one for the code.
	chat = move_to_new_window(run, main, "ied.chat")
	main.wait_for_selector('.sb-act[data-activity="ied.chat"]', state="detached", timeout=10000)
	check("ied.chat" not in sidebar_of(main), "the chat left this window's sidebar: %s" % sidebar_of(main))
	check(sidebar_of(chat) == ["ied.chat"], "and is the new window's: %s" % sidebar_of(chat))
	check(shown_activity(chat) == "ied.chat", "which shows it")
	check(shown_activity(main) == "ied.editor", "the code stays where it was")
	check(chat.is_visible(".dock-group:visible"), "the chat is on the new window's page")
	check("win=" in chat.url and "ws=" in chat.url, "its address says which window it is: %s" % chat.url)
	check(chat.title().startswith("Chat - "), "its title says which: %s" % chat.title())
	check(chat.evaluate("ied_shell.deviceClass") == "desktop", "at any width it keeps the layout it left")
	check(main.evaluate("ied_shell.windows.id") is None, "the first window stays the main one")
	# Narrow, either stays in the layout that says who holds what (a tablet's would show the chat here too).
	wide = main.viewport_size
	main.set_viewport_size({"width": 900, "height": wide["height"]})
	main.wait_for_timeout(500)
	check(main.evaluate("ied_shell.deviceClass") == "desktop" and "ied.chat" not in sidebar_of(main), "the main window, narrowed: %s" % sidebar_of(main))
	main.set_viewport_size(wide)
	run.shot("main-without-chat")
	run.page = chat
	run.shot("chat-window")
	run.page = main

	# Each shows what it wants, and neither moves the other.
	main.click('.sb-act[data-activity="ied.git"]')
	main.wait_for_selector(".git-act", timeout=10000)
	check(shown_activity(chat) == "ied.chat", "git in one window leaves the chat in the other")
	main.click('.sb-act[data-activity="ied.editor"]')
	written(main)
	chat.wait_for_timeout(500)
	check(shown_activity(chat) == "ied.chat", "and the editor")

	# A tab opened from the chat's window shows in the window holding the editor.
	chat.evaluate("ied_shell.openTab('doc:README.md')")
	main.wait_for_function("ied_shell.tabsState().shown.includes('doc:README.md') && document.querySelector('.view[data-ref=\"doc:README.md\"]') !== null", timeout=10000)
	check(chat.evaluate("document.querySelector('.view[data-ref=\"doc:README.md\"]') === null"), "its view is there, not here")
	check(main.is_visible('.view[data-ref="doc:README.md"]'), "shown there")
	written(chat)

	# Two windows changing the layout at once keep each other's changes.
	chat.evaluate("ied_shell.layout.update((doc) => Object.assign({}, doc, { mark: 'chat' }))")
	main.evaluate("ied_shell.layout.update((doc) => Object.assign({}, doc, { other: 'main' }))")
	main.wait_for_function("ied_shell.doc.mark === 'chat' && ied_shell.doc.other === 'main'", timeout=10000)
	chat.wait_for_function("ied_shell.doc.mark === 'chat' && ied_shell.doc.other === 'main'", timeout=10000)

	# A panel is its window's.
	chat.evaluate("ied_shell.chrome.panel.setOpen(true)")
	written(chat)
	main.wait_for_timeout(500)
	check(main.evaluate("ied_shell.chrome.panel.isOpen()") is False, "opening the chat window's panel leaves the main window's")
	chat.evaluate("ied_shell.chrome.panel.setOpen(false)")

	# Dragged to the other window: git joins the chat, and each window's menu names the other.
	drop_activity(main, chat, "ied.git")
	chat.wait_for_selector('.sb-act[data-activity="ied.git"]', timeout=10000)
	main.wait_for_selector('.sb-act[data-activity="ied.git"]', state="detached", timeout=10000)
	chat.wait_for_selector(".git-act", timeout=10000)
	check(sidebar_of(chat) == ["ied.chat", "ied.git"], "git is docked to the chat's window: %s" % sidebar_of(chat))
	run.page = chat
	run.shot("two-in-the-window")
	chat.click('.sb-act[data-activity="ied.git"]', button="right")
	chat.wait_for_selector(".popup")
	menu = run.texts(".popup [role=menuitem], .popup .row")
	check(any("Move to New Window" in m for m in menu) and any("Move to Main Window" in m for m in menu), "the tab's menu: %s" % menu)
	run.shot("tab-menu")
	chat.click(".popup [role=menuitem]:has-text('Move to Main Window'), .popup .row:has-text('Move to Main Window')")
	main.wait_for_selector('.sb-act[data-activity="ied.git"]', timeout=10000)
	chat.wait_for_selector('.sb-act[data-activity="ied.git"]', state="detached", timeout=10000)
	run.page = main

	# Reloaded, each is the window it was, and the main window opens nothing again.
	pages = len(main.context.pages)
	chat.reload()
	chat.wait_for_function("window.ied_shell && ied_shell.layout && ied_shell.layout.doc && ied_shell.client.state === 'live'", timeout=20000)
	chat.wait_for_selector('.sb-act[data-activity="ied.chat"]', timeout=10000)
	check(sidebar_of(chat) == ["ied.chat"], "the chat's window, reloaded: %s" % sidebar_of(chat))
	main.reload()
	main.wait_for_function("window.ied_shell && ied_shell.layout && ied_shell.layout.doc && ied_shell.client.state === 'live'", timeout=20000)
	main.wait_for_timeout(4000)
	check(len(main.context.pages) == pages, "a live window is not opened again")
	check("ied.chat" not in sidebar_of(main), "and the main window, reloaded, still lacks the chat: %s" % sidebar_of(main))

	# The address the desktop app brings it back by after a server restart: sign-in keeps the fragment.
	chat.goto(run.target.url + "/#open=" + chat.evaluate("ied_shell.wsId") + "/?win=w-ied.chat")
	chat.wait_for_function("window.ied_shell && ied_shell.layout && ied_shell.layout.doc && ied_shell.client.state === 'live'", timeout=20000)
	chat.wait_for_selector('.sb-act[data-activity="ied.chat"]', timeout=10000)
	check("win=w-ied.chat" in chat.url and sidebar_of(chat) == ["ied.chat"], "the same window: %s" % chat.url)

	# A second page claiming to be that window (a bookmark): the one that is, stays that; the other is a main window.
	twin = main.context.new_page()
	twin.goto(chat.url)
	twin.wait_for_function("window.ied_shell && ied_shell.layout && ied_shell.layout.doc && ied_shell.client.state === 'live'", timeout=20000)
	check(twin.evaluate("ied_shell.windows.id") is None and "win=" not in twin.url, "a bookmark of it is no second one: %s" % twin.url)
	twin.close()

	# Closed, what it held comes back.
	chat.close()
	main.wait_for_selector('.sb-act[data-activity="ied.chat"]', timeout=15000)
	check(sidebar_of(main) == all_tabs, "every tab is back: %s" % sidebar_of(main))
	written(main)
	check(main.evaluate("(ied_shell.doc.windows || []).length") == 0, "and the window is forgotten")
	narrow = main.viewport_size
	main.set_viewport_size({"width": 900, "height": narrow["height"]})
	main.wait_for_function("ied_shell.deviceClass === 'tablet'", timeout=10000)
	main.set_viewport_size(narrow)
	main.wait_for_function("ied_shell.deviceClass === 'desktop' && ied_shell.layout", timeout=10000)
	# The next scenario starts on what this one leaves shown: Git, moved back, has no dock group to wait for.
	run.show_activity("ied.editor")
	run.shot("back-together")


@scenario(viewports=("desktop",))
def window_closed_at_once_gives_its_tab_back(run):
	main = run.open()
	chat = move_to_new_window(run, main, "ied.chat")
	chat.close()
	main.wait_for_selector('.sb-act[data-activity="ied.chat"]', timeout=15000)
	main.wait_for_function("!(ied_shell.doc.windows || []).length", timeout=10000)


@scenario(viewports=("desktop",))
def window_with_nothing_offers_every_activity(run):
	main = run.open()
	with main.context.expect_page() as opened:
		main.evaluate("ied_shell.commands.run('shell.newWindow')")
	other = opened.value
	other.wait_for_selector(".empty-window", timeout=20000)
	run.page = other
	run.shot("empty")
	check(other.is_visible(".empty-window button[data-bring='ied.chat']"), "it offers the chat")
	check(sidebar_of(other) == [], "its sidebar has nothing yet")
	other.click(".empty-window button[data-bring='ied.chat']")
	other.wait_for_selector('.sb-act[data-activity="ied.chat"]', timeout=10000)
	main.wait_for_selector('.sb-act[data-activity="ied.chat"]', state="detached", timeout=10000)
	check(other.locator(".empty-window").count() == 0, "and has it now")
	run.page = main
	# Giving away its last, it closes by itself.
	main.click('.sb-act[data-activity="ied.editor"]', button="right")
	main.keyboard.press("Escape")
	other.evaluate("ied_shell.commands.run('shell.moveActivityToWindow', { id: 'ied.chat', window: null })")
	main.wait_for_selector('.sb-act[data-activity="ied.chat"]', timeout=10000)
	deadline = time.time() + 10
	while not other.is_closed() and time.time() < deadline:
		time.sleep(0.1)
	check(other.is_closed(), "a window that gave away its last activity closes")
	main.wait_for_function("!(ied_shell.doc.windows || []).length", timeout=10000)


@scenario(viewports=("desktop",))
def windows_of_the_last_session_come_back(run):
	main = run.open()
	chat = move_to_new_window(run, main, "ied.chat")
	url = chat.url
	# The whole session ends with both open: nothing is left to take the chat back, so its window is still in the layout.
	context = main.context
	main.evaluate("ied_shell.windows.clientLeft = () => {}")
	written(chat)
	written(main)
	main.close()
	chat.close()
	again = context.new_page()
	again.on("pageerror", lambda e: run.errors.append("page error: %s" % e))
	run.page = again
	# Opening windows without a person's act is refused by a browser: Chromium here lets a test open them, so both paths
	# are covered - opened again when allowed, and given back when refused.
	with context.expect_page(timeout=15000) as opened:
		again.goto(run.target.url + "/")
		again.wait_for_function("window.ied_shell && ied_shell.layout && ied_shell.layout.doc && ied_shell.client.state === 'live'", timeout=20000)
	reopened = opened.value
	reopened.wait_for_selector('.sb-act[data-activity="ied.chat"]', timeout=20000)
	check(reopened.url.split("?")[1] == url.split("?")[1], "the same window: %s" % reopened.url)
	check("ied.chat" not in sidebar_of(again), "the main window still lacks the chat")


@scenario(viewports=("phone",))
def a_phone_has_no_windows_of_its_own(run):
	page = run.open()
	page.wait_for_selector(".phone-nav .pn")
	check(page.locator("[draggable=true]").count() == 0, "nothing to drag")
	enabled = page.evaluate("ied_shell.commands.isEnabled('shell.moveActivityToNewWindow')")
	check(enabled is False, "and the commands say no")


@scenario(viewports=("desktop",))
def two_windows_share_a_document(run):
	first = run.open()
	open_main_c(run, first)
	take_over(first)
	original = editor_text(first)
	first.click(".monaco-editor .view-lines")
	first.keyboard.press("Control+Home")
	first.keyboard.type("A")
	second = run.open(fresh=False)
	open_main_c(run, second)
	second.wait_for_selector(".ed-bar:has-text('another window is editing')")
	run.shot("read-only")
	first.keyboard.type("B")
	second.wait_for_function("ied_shell.views.entries.get('doc:src/main.c').instance.model.getValue().startsWith('AB')", timeout=10000)
	second.click(".ed-bar button:has-text('Edit Here')")
	second.wait_for_selector(".ed-bar", state="hidden")
	first.wait_for_selector(".ed-bar:has-text('another window is editing')")
	second.click(".monaco-editor .view-lines")
	second.keyboard.press("Control+Home")
	second.keyboard.press("End")
	second.keyboard.type("C")
	first.wait_for_function("ied_shell.views.entries.get('doc:src/main.c').instance.model.getValue().split('\\n')[0].endsWith('C')", timeout=10000)
	run.page = first
	run.shot("mirrored")
	settled(second)
	check(editor_text(first) == editor_text(second), "both windows show the same text")
	restore(run, second, original)


@scenario(viewports=("desktop",))
def a_closed_windows_lease_passes_on(run):
	"""The owner, 2026-11-18: "Read-only: another window is editing this document" with no other window open - the
	lease stayed with a window that had closed. Now the window left following the document takes it."""
	first = run.open()
	open_main_c(run, first)
	take_over(first)
	original = editor_text(first)
	second = run.open(fresh=False)
	open_main_c(run, second)
	second.wait_for_selector(".ed-bar:has-text('another window is editing')")
	second.wait_for_function("[...document.querySelectorAll('.st-part')].some((e) => e.textContent === 'Read-only')")
	first.close()
	second.wait_for_selector(".ed-bar", state="hidden", timeout=10000)
	second.wait_for_function("![...document.querySelectorAll('.st-part')].some((e) => e.textContent === 'Read-only')", timeout=5000)
	run.page = second
	run.shot("lease-passed")
	second.click(".monaco-editor .view-lines")
	second.keyboard.press("Control+Home")
	second.keyboard.type("Z")
	second.wait_for_function("ied_shell.views.entries.get('doc:src/main.c').instance.model.getValue().startsWith('Z')", timeout=10000)
	settled(second)
	restore(run, second, original)


@scenario(viewports=("desktop",))
def server_edits_while_typing(run):
	page = run.open()
	open_main_c(run, page)
	take_over(page)
	original = editor_text(page)
	doc_id = page.evaluate("ied_shell.views.entries.get('doc:src/main.c').instance.sync.docId")
	page.click(".monaco-editor .view-lines")
	page.keyboard.press("Control+End")
	for word in ("one ", "two ", "three "):
		page.keyboard.type(word)
		run.request("testhooks.serverEdit", {"docId": doc_id, "changes": [{"range": {"start": {"line": 0, "col": 0}, "end": {"line": 0, "col": 0}}, "text": "// ai\n"}]})
	settled(page)
	time.sleep(0.5)
	text = editor_text(page)
	check(text.count("// ai\n") == 3 and text.rstrip().endswith("one two three"), "both writers' text: %r" % text[-80:])
	page.keyboard.press("Control+S")
	page.wait_for_selector(".tab:has-text('main.c') .dirty", state="detached")
	check(server_text(run) == editor_text(page), "the editor and the server agree")
	run.shot("merged")
	restore(run, page, original)


# ---------------------------------------------------------------------------------------------------------------
# Phone

@scenario(viewports=("phone",))
def phone_panes(run):
	page = run.open()
	slots = run.texts(".phone-nav .pn > span:not(.ci)")
	check(slots[:4] == ["Chat", "Editor", "Git", "Solution Explorer"] and slots[-1] == "More", "the slots: %s" % slots)
	page.click(".phone-nav .pn[data-pane='ied.explorer']")
	page.wait_for_selector(".phone-pane .tree-row:has-text('README.md')")
	run.shot("explorer")
	page.click(".phone-nav .pn[aria-label='More']")
	page.click(".menu.sheet .menu-item:has-text('Output')")
	page.wait_for_selector(".phone-pane .output-text")
	run.shot("output")
	page.click(".phone-nav .pn[data-pane='ied.explorer']")
	page.click(".phone-pane .tree-row:has-text('README.md')")
	page.wait_for_selector(".phone-pane .monaco-editor .view-lines", timeout=30000)
	check(page.is_visible(".phone-head button[aria-label='Back']"), "a back button")
	check("README.md" in run.texts(".phone-head .t b"), "the pane title")
	run.shot("document")
	page.click(".phone-head button[aria-label='Back']")
	page.wait_for_selector(".phone-pane .tree-row")
	page.click(".phone-nav .pn[aria-label='More']")
	page.wait_for_selector(".menu.sheet")
	more = run.texts(".menu.sheet .menu-item .label")
	check("Keyboard Shortcuts" in more and "Settings" in more, "More lists the rest, Settings among it (no gear on a phone)")
	run.shot("more")


# ---------------------------------------------------------------------------------------------------------------
# Chat (docs/10 "Chats"): the mock plays its scripted turns; the real server talks to tools/fake-model.

def model_script(*steps):
	return {"description": "e2e", "stopClass": "none", "harness": "-", "responses": [{"chunkDelayMs": 20, "steps": [{"role": "assistant"}] + list(steps) + [{"usage": True}, {"done": True}]}]}


def open_chat(run):
	"""The Chat activity on a new Ask chat (`run.chat_id`), opened from the Chats list; on the real server with the fake
	model."""
	page = run.open()
	if run.target.kind == "real":
		run.request("settings.set", {"tier": "app", "key": "ai.models", "value": {"fake": {"endpoint": run.target.model_url + "/v1", "watchdog": {"prefillRate": 1000000}}}})
	ws_id = page.evaluate("ied_shell.wsId")
	run.chat_id = run.request("chat.create", {"wsId": ws_id, "mode": "ask", "permission": "ask"})["chatId"]
	show_chat(run)
	return page


def show_chat(run):
	"""`run.chat_id` shown from the Chats list (the Chat activity's tool window; on a phone its pane)."""
	run.show_activity("ied.chat")
	run.page.click(".chats-row[data-chat='%s']" % run.chat_id)
	run.page.wait_for_selector(".view[data-ref='chat:%s'] .chat-input" % run.chat_id)
	run.page.wait_for_function("!ied_shell.layout.dirty && !ied_shell.layout.saving", timeout=10000)


def streaming(page):
	page.wait_for_function("(document.querySelector('.chat-turn:last-child .chat-text') || {textContent: ''}).textContent.length > 40", timeout=20000)


def send(page, text):
	page.fill(".chat-input", text)
	page.press(".chat-input", "Enter")


@scenario(viewports=("desktop", "phone"))
def chat_turn_with_approval(run):
	page = open_chat(run)
	if run.target.kind == "real":
		edit = {"path": "src/main.c", "edits": [{"old": "int main(void)", "new": "/* the entry point */\nint main(void)"}]}
		run.target.queue_model(
			model_script({"text": "I'll document the entry point:", "chunk": 6}, {"toolCall": {"name": "fs_edit", "arguments": edit}}, {"finish": "tool_calls"}),
			model_script({"text": "Done: `main` is documented.", "chunk": 6}, {"finish": "stop"}))
	send(page, "clamp the velocity")
	page.wait_for_selector(".chat-approval .chat-diff .dl.add", timeout=20000)
	if not run.phone:
		page.wait_for_selector(".tab[data-ref='chat:%s'][data-icon*='shield']" % run.chat_id)
		check(page.is_visible(".chats-row.attn[data-chat='%s']" % run.chat_id), "the tab and the Chats list say the chat waits on its owner")
	run.shot("approval")
	page.click(".chat-approval .btn.primary")
	page.wait_for_selector(".chat-foot:has-text('Finished')", timeout=30000)
	states = page.eval_on_selector_all(".chat-tool, .chat-finish", "els => els.map(e => e.dataset.state || 'finish')")
	check("ok" in states and "awaiting_approval" not in states, "the edit ran: %s" % states)
	if not run.phone:
		check(page.is_visible(".chat-panel .chat-sec-row.file"), "the changed file is listed in the panel")
	run.shot("finished")


@scenario(viewports=("desktop", "phone"), targets=("real",))
def chat_clipboard(run):
	"""The AI copies lines of a file and pastes them into a later call (docs/13 `clipboard`): the cards say what was
	copied and where it was pasted, and the details panel lists the clip, which unfolds to its text. The file tools'
	side (fs_edit, fs_write, an unknown clip, a restart) is a server check (test_chat)."""
	page = open_chat(run)
	entry = {"name": "entry", "path": "src/main.c", "from": "int main", "to": "}"}
	call = {"name": "call", "path": "src/main.c", "from": "core_run", "to": "("}
	run.target.queue_model(
		model_script({"text": "Copying the entry point:", "chunk": 6}, {"toolCall": {"name": "clipboard_copy", "arguments": entry}}, {"finish": "tool_calls"}),
		model_script({"toolCall": {"name": "clipboard_copy", "arguments": call}}, {"finish": "tool_calls"}),
		model_script({"toolCall": {"name": "search_text", "arguments": {"pattern": "{{clip:call}}"}}}, {"finish": "tool_calls"}),
		model_script({"text": "`core_run` is called from `main`.", "chunk": 6}, {"finish": "stop"}))
	send(page, "who calls core_run?")
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)
	states = page.eval_on_selector_all(".chat-turn:last-child .chat-tool", "els => els.map(e => e.dataset.state)")
	check(states == ["ok", "ok", "ok"], "the copies and the search ran: %s" % states)
	check("entry: src/main.c" in run.texts(".chat-turn:last-child .chat-tool")[0], "the copy's card names the clip and the file")
	page.click(".chat-turn:last-child .chat-tool >> nth=2 >> .chat-tool-head")
	run.wait_text(".chat-turn:last-child .chat-tool-out", "matches")
	found = run.texts(".chat-turn:last-child .chat-tool-out")[0]
	matches = found[found.rindex("}") + 1:].split(" ")[0]
	check("{{clip:call}}" in found and int(matches) > 0, "the card keeps the token; the search found the pasted text: %s" % found)
	run.shot("pasted")
	if run.phone:
		page.click("button[aria-label='Chat details']")
	page.wait_for_selector(".chat-panel .chat-sec[data-section='clips'] .chat-sec-row.clip[data-clip='entry']")
	page.click(".chat-sec-row.clip[data-clip='entry']")
	page.wait_for_selector(".chat-panel .chat-clip")
	check(run.texts(".chat-panel .chat-clip")[0].startswith("int main(void)\n{"), "the clip unfolds to the text it holds")
	run.shot("clipboard")


def inline_session(page):
	return page.evaluate("(() => { const s = document.querySelector('.ic-widget'); return s ? {shows: s.dataset.showsChat || '', status: (s.querySelector('.ic-status') || {}).textContent || ''} : null; })()")


@scenario(viewports=("desktop", "phone"), targets=("real",))
def inline_chat(run):
	"""Ctrl+I in the editor (F-EDT-100, docs/04 "Inline chat"): a box above the caret's line; what is asked goes to an
	inline chat whose reply streams in as a diff over the line - the box and the diff come back after a reload mid-reply -
	and Ctrl+Enter (Accept on a phone) puts the change in the document as one undo step, closing the session on the
	server. A phone opens the box from the Edit menu's command. The box's model button opens the chat's Model menu: an
	effort picked there before asking is the chat's and goes with its request."""
	page = run.open()
	run.request("settings.set", {"tier": "app", "key": "ai.models", "value": {"fake": {"endpoint": run.target.model_url + "/v1", "watchdog": {"prefillRate": 1000000}}}})
	ws = page.evaluate("ied_shell.wsId")
	for left in run.request("chat.list", {"wsId": ws})["chats"]:
		if left.get("use") == "inline" and left.get("meta", {}).get("inline", {}).get("state") == "open":
			run.request("chat.set", {"chatId": left["chatId"], "meta": {"inline": dict(left["meta"]["inline"], state="discarded")}})
	open_main_c(run, page)
	take_over(page)
	before = editor_text(page)
	# Earlier scenarios may have changed main.c (an AI's comment above main): the line is found by its text.
	line = before.split("\n").index("\treturn core_run();") + 1
	caret_in_line = "(line) => { const e = ied_shell.views.entries.get('doc:src/main.c').instance.editor; e.setPosition({lineNumber: line, column: 2}); e.focus(); }"
	page.evaluate(caret_in_line, line)
	if run.phone:
		page.evaluate("ied_shell.commands.run('ied.editor.inlineChat')")
	else:
		page.keyboard.press("Control+I")
	page.wait_for_selector(".ic-widget .ic-input", timeout=10000)
	page.wait_for_function("document.activeElement && document.activeElement.classList.contains('ic-input')", timeout=5000)
	if not run.phone:
		page.keyboard.press("Control+D")
		page.keyboard.press("Control+Enter")
		check(editor_text(page) == before, "the editor's keys leave the document alone while the box has the focus")
	run.shot("asking")
	# The model button (owner, 2026-11-17): the inline use's default - the default chain's model here - and the chat's own
	# Model menu at it; an effort picked before asking is the chat's, and goes with its request.
	run.wait_text(".ic-widget .ic-pick-model", "fake")
	run.wait_text(".ic-widget .ic-pick-effort", "Default")
	pick = page.evaluate("(() => { const r = (s) => document.querySelector('.ic-widget ' + s).getBoundingClientRect(); return {under: r('.ic-pick').top >= r('.ic-input').bottom - 1, input: r('.ic-input').width, box: r('.ic-head').width}; })()")
	check(pick["under"] == run.phone, "a phone's narrow box has the model button under the input: %s" % pick)
	check(pick["input"] >= 0.6 * pick["box"], "and the input keeps its room: %s" % pick)
	page.click(".ic-widget .ic-pick")
	page.wait_for_selector(".chat-picker" + (".sheet" if run.phone else "") + " .chat-picker-effort .chat-effort-slider", timeout=10000)
	check(run.texts(".chat-picker .chat-picker-row.grp .sub") == ["now fake"], "Default: the default chain's model: %r" % run.texts(".chat-picker .chat-picker-row.grp .sub"))
	page.click(".chat-picker .chat-effort-tick[data-effort='high']")
	run.wait_text(".ic-widget .ic-pick-effort", "High")
	run.shot("model")
	page.keyboard.press("Escape")
	page.wait_for_selector(".chat-picker", state="detached")
	check(page.evaluate("document.activeElement && document.activeElement.classList.contains('ic-pick')"), "Esc closes the menu, back on the button")
	check(page.is_visible(".ic-widget"), "and leaves the box open")
	reply = ("Checks what `core_run` returns:\n\n```c\n\tint result = core_run();\n\tif (result != 0)\n\t\treturn result;\n\treturn 0;\n```\n\n"
		"A failure of `core_run` now reaches whoever started the program; otherwise `main` returns 0 as before. Nothing else in "
		"`main` changes, and `core_run` is still called once, before anything else runs.")
	# 29 chunks, 0.3 s apart (the fake model runs at 0.05 of its delays), the server holding back the last 48 bytes as
	# it streams: the first changed line shows about 3 s in, the reply ends about 6 s later, and the reload lands between.
	run.target.queue_model({"description": "e2e", "stopClass": "none", "harness": "-", "responses": [{"chunkDelayMs": 6000, "steps": [{"role": "assistant"}, {"text": reply, "chunk": 12}, {"finish": "stop"}, {"usage": True}, {"done": True}]}]})
	page.fill(".ic-input", "check the result")
	page.press(".ic-input", "Enter")
	page.wait_for_selector(".monaco-editor .ic-added .ic-line", timeout=20000)
	page.wait_for_selector(".monaco-editor .ic-removed")
	run.shot("streaming")
	chat_id = inline_session(page)["shows"]
	check(chat_id, "the box shows its chat")
	summary = [c for c in run.request("chat.list", {"wsId": ws})["chats"] if c["chatId"] == chat_id][0]
	check(summary["use"] == "inline" and summary["section"] == "Inline" and summary["meta"]["inline"]["startLine"] == line, "an inline chat about line %d: %s" % (line, summary))
	check(summary["mode"] == "ask" and summary["permission"] == "plan", "it reads and never writes")
	check(summary["effort"] == "high" and summary["pinnedModel"] == "", "made with the effort picked in the box, on its default model: %s" % summary)
	check(summary["state"] == "running", "still replying as the page goes: %s, %s" % (summary["state"], summary.get("lastStop")))
	# The browser is disposable: the reply goes on on the server, and the session comes back where it was.
	run.reload()
	if run.phone:
		page.evaluate("ied_shell.commands.run('ied.editor.goTo', {path: 'src/main.c', line: 4})")
		page.wait_for_function("ied_shell.views.entries.get('doc:src/main.c') && ied_shell.views.entries.get('doc:src/main.c').instance && ied_shell.views.entries.get('doc:src/main.c').instance.sync.version > 0", timeout=20000)
	else:
		open_main_c(run, page)
	take_over(page)
	page.wait_for_selector(".ic-widget[data-shows-chat='%s']" % chat_id, timeout=20000)
	if page.is_visible(".ic-widget.running"):
		run.shot("resumed")
	page.wait_for_selector(".ic-widget .ic-accept:not([hidden])", timeout=30000)
	page.wait_for_function("document.querySelectorAll('.monaco-editor .ic-added .ic-line').length === 4", timeout=10000)
	check("core_run" in run.texts(".ic-widget .ic-answer")[0], "the words around the block: %s" % run.texts(".ic-widget .ic-answer"))
	run.shot("proposed")
	sent = run.target.model_requests()[-1]
	first = [m for m in sent["body"]["messages"] if m["role"] == "user"][-1]
	content = first["content"] if isinstance(first["content"], str) else " ".join(p.get("text", "") for p in first["content"])
	check("Inline edit in the editor: src/main.c line %d" % line in content and "return core_run();" in content, "the model got the line and the file: %s" % content[:300])
	check(sent["body"].get("chat_template_kwargs") == {"reasoning_effort": "high"}, "at the effort picked: %s" % sent["body"].get("chat_template_kwargs"))
	run.wait_text(".ic-widget .ic-pick-effort", "High")
	if not run.phone:
		# The session is a chat like any other: Open in Chat shows its transcript, kept in the Chats list's Inline section.
		page.click(".ic-widget .ic-link:has-text('Open in Chat')")
		page.wait_for_selector(".view[data-ref='chat:%s'] .chat-turn" % chat_id, timeout=20000)
		run.wait_text(".view[data-ref='chat:%s'] .chat-turn" % chat_id, "returns 0 as before")
		run.shot("in-chat")
		run.show_activity("ied.editor")
		page.wait_for_selector(".ic-widget[data-shows-chat='%s'] .ic-accept:not([hidden])" % chat_id, timeout=10000)
	if run.phone:
		page.click(".ic-widget .ic-accept")
	else:
		page.evaluate(caret_in_line, line)
		page.wait_for_function("ied_shell.context.get('inlineChatProposal') === true", timeout=5000)
		page.keyboard.press("Control+Enter")
	page.wait_for_selector(".ic-widget", state="detached", timeout=10000)
	text = editor_text(page)
	check("\tint result = core_run();\n\tif (result != 0)\n\t\treturn result;\n\treturn 0;\n}" in text, "accepted into the document: %r" % text)
	run.shot("accepted")
	for _ in range(50):
		summary = [c for c in run.request("chat.list", {"wsId": ws})["chats"] if c["chatId"] == chat_id][0]
		if summary["meta"]["inline"]["state"] == "accepted":
			break
		time.sleep(0.1)
	check(summary["meta"]["inline"]["state"] == "accepted", "the session is closed on the server: %s" % summary["meta"])
	page.evaluate("(() => { const e = ied_shell.views.entries.get('doc:src/main.c').instance.editor; e.focus(); e.trigger('e2e', 'undo', null); })()")
	settled(page)
	check(editor_text(page) == before, "one undo takes it back")
	run.request("settings.reset", {"tier": "app", "key": "ai.models"})


@scenario(viewports=("desktop", "phone"))
def chat_effort(run):
	"""A chat's effort in the Model menu (owner, 2026-10-26: "move the effort from the dropdown and put it into the model
	selection with a slider at the bottom"): Default - the default chain, ai.defaultModel here - says the model a turn
	uses now; the slider starts on the model's own default and its pick goes with the next request (the fake model is a
	llama.cpp server, so as its chat template reads it); a model chosen shows its own levels. Model groups are gone
	(owner, 2026-11-11). At phone width the menu is a bottom sheet."""
	page = open_chat(run)
	model = "fake" if run.target.kind == "real" else "mock-model@local"
	models = {"fake": {"endpoint": run.target.model_url + "/v1", "watchdog": {"prefillRate": 1000000}}} if run.target.kind == "real" else {model: {"endpoint": "http://127.0.0.1:8080/v1"}}
	models["small"] = {"endpoint": "http://127.0.0.1:9/v1", "effort": {"low": {"chat_template_kwargs": {"enable_thinking": False}}, "high": {}}}
	run.request("settings.set", {"tier": "app", "key": "ai.models", "value": models})
	run.request("settings.set", {"tier": "app", "key": "ai.defaultModel", "value": model})
	try:
		run.reload()
		show_chat(run)
		run.wait_text(".chat-selectors .chat-model-dd .chat-dd-effort", "Default")
		check(page.query_selector(".chat-selectors .chat-dd[title='Effort']") is None, "no Effort dropdown beside the Model menu")
		page.click(".chat-selectors .chat-model-dd")
		page.wait_for_selector(".chat-picker" + (".sheet" if run.phone else "") + " .chat-picker-effort .chat-effort-slider")
		check(run.texts(".chat-picker .chat-picker-row.grp .sub") == ["now %s" % model], "Default: the model a turn on the default chain uses now: %r" % run.texts(".chat-picker .chat-picker-row.grp .sub"))
		check(page.query_selector(".chat-picker .chat-picker-head:has-text('Groups')") is None, "no groups")
		check(run.texts(".chat-picker .chat-effort-tick") == ["Default", "Low", "Med", "High", "XHigh", "Max"], "the model's own default, then the levels")
		check(run.texts(".chat-picker .chat-effort-value") == ["Default (the model's own)"], "the slider starts on the model's own default")
		run.shot("menu")
		page.click(".chat-picker .chat-effort-tick[data-effort='max']")
		run.wait_text(".chat-selectors .chat-model-dd .chat-dd-effort", "Max")
		check(page.query_selector(".chat-picker") is not None, "the menu stays open for a model to pick")
		page.focus(".chat-picker .chat-effort-slider")
		page.keyboard.press("ArrowLeft")
		run.wait_text(".chat-selectors .chat-model-dd .chat-dd-effort", "Extra high")
		page.keyboard.press("ArrowRight")
		run.wait_text(".chat-selectors .chat-model-dd .chat-dd-effort", "Max")
		run.shot("max")
		page.keyboard.press("Escape")
		page.wait_for_selector(".chat-picker", state="detached")
		if run.target.kind == "real":
			run.target.queue_model(model_script({"text": "Quick.", "chunk": 6}, {"finish": "stop"}))
			send(page, "hi")
			page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)
			sent = run.target.model_requests()[-1]["body"].get("chat_template_kwargs")
			check(sent == {"reasoning_effort": "max"}, "the chat's pick was sent: %s" % sent)
			run.shot("sent")
		page.click(".chat-selectors .chat-model-dd")
		page.click(".chat-picker .chat-picker-row:has-text('small')")
		run.wait_text(".chat-selectors .chat-model-dd", "small")
		page.click(".chat-selectors .chat-model-dd")
		page.wait_for_selector(".chat-picker .chat-effort-tick")
		check(run.texts(".chat-picker .chat-effort-tick") == ["Default", "Low", "High", "Max"], "a model chosen: its own levels, the chat's pick kept: %s" % run.texts(".chat-picker .chat-effort-tick"))
		run.shot("single")
		page.keyboard.press("Escape")
	finally:
		run.request("settings.reset", {"tier": "app", "key": "ai.models"})
		run.request("settings.reset", {"tier": "app", "key": "ai.defaultModel"})


@scenario(viewports=("desktop", "phone"), targets=("mock",))
def chat_shows_the_prompt_read(run):
	"""While the model's server reads a long prompt the turn shows how far (llama.cpp's progress, turn.progress), and
	the bar goes once the reply streams. The real server's side is a server check (test_chat)."""
	page = open_chat(run)
	send(page, "read this big prompt")
	page.wait_for_selector(".chat-turn:last-child .chat-prefill:not([hidden]) .chat-bar", timeout=20000)
	check("Reading the prompt" in run.texts(".chat-turn:last-child .chat-prefill")[0], "it says what is happening")
	run.shot("prefill")
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)
	check(page.is_hidden(".chat-turn:last-child .chat-prefill"), "gone once the reply came")


@scenario(viewports=("desktop",), targets=("mock",))
def chat_shows_an_estimated_read(run):
	"""A server that does not report its reading (not llama.cpp): the turn shows the estimate, its bar moving with the
	clock."""
	page = open_chat(run)
	send(page, "ask the slow server")
	page.wait_for_selector(".chat-turn:last-child .chat-prefill:not([hidden]) .chat-bar", timeout=20000)
	check("(estimated)" in run.texts(".chat-turn:last-child .chat-prefill")[0], "it says it is an estimate")
	bar = "document.querySelector('.chat-turn:last-child .chat-prefill .chat-bar i').style.width"
	first = page.evaluate(bar)
	page.wait_for_function("(w) => " + bar + " !== w", arg=first, timeout=5000)
	run.shot("estimate")
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)


@scenario(viewports=("desktop", "phone"), targets=("mock",))
def chat_tool_image(run):
	"""A tool's result shows an image (docs/13 "Images in tool results"): the card shows it, open or closed. The real
	server's side is a server check (test_chat), which needs a plugin with code."""
	page = open_chat(run)
	send(page, "what is on the screen?")
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=20000)
	page.wait_for_function("(() => { const i = document.querySelector('.chat-tool-images img'); return i && i.complete && i.naturalWidth === 320; })()", timeout=10000)
	check(page.get_attribute(".chat-tool-images a", "title") == "shots/screen.png", "the image's path on hover")
	run.shot("image")
	page.click(".chat-tool-images a")
	page.wait_for_function("(() => { const i = document.querySelector('.image-view img'); return i && i.complete && i.naturalWidth === 320; })()", timeout=10000)
	check(run.texts(".image-view-head .mono") == ["shots/screen.png"], "the viewer names it")
	run.shot("viewer")
	page.keyboard.press("Escape")
	page.wait_for_selector(".image-view", state="detached")


@scenario(viewports=("desktop",))
def chat_tabs_dock(run):
	"""Chats are dockable tabs (docs/15 "Chat activity"): a second chat splits beside the first, and a chat moves to the
	Editor's well from its tab's menu, titled by the chat, where a turn runs from its own composer; the Chats list
	still counts it open."""
	page = open_chat(run)
	chat_id = run.chat_id
	other = run.request("chat.create", {"wsId": page.evaluate("ied_shell.wsId"), "mode": "ask", "title": "Second"})["chatId"]
	page.click(".chats-row[data-chat='%s']" % other)
	page.click(".tab[data-ref='chat:%s']" % other, button="right")
	page.click(".menu .menu-item:has-text('Move to New Group Right')")
	page.wait_for_function("document.querySelectorAll(\".dock-host[data-activity='ied.chat'] .dock-group.well\").length === 2")
	check(len(page.query_selector_all(".chats-sec[data-section='open'] .chats-row.shown")) == 2, "both chats show, each in its group")
	run.shot("split")
	if run.target.kind == "real":
		run.target.queue_model(model_script({"text": "Answered in the tab.", "chunk": 6}, {"finish": "stop"}))
	page.click(".tab[data-ref='chat:%s']" % chat_id, button="right")
	page.click(".menu .menu-item:has-text('Move to Editor')")
	tab = ".dock-host[data-activity='ied.editor'] .dock-group.well .tab[data-ref='chat:%s']" % chat_id
	page.wait_for_selector(tab)
	view = ".view[data-ref='chat:%s']" % chat_id
	page.fill(view + " .chat-input", "answer here")
	page.press(view + " .chat-input", "Enter")
	page.wait_for_selector(view + " .chat-foot:has-text('Finished')", timeout=30000)
	check(page.inner_text(tab + " .name") not in ("", "Chat"), "the tab is titled by the chat: %s" % page.inner_text(tab + " .name"))
	run.shot("tab")
	run.show_activity("ied.chat")
	check(page.is_visible(".chats-sec[data-section='open'] .chats-row[data-chat='%s']" % chat_id), "the Chats list counts a chat open in another activity")


@scenario(viewports=("desktop",))
def chat_list_keeps_its_width(run):
	"""A chat dragged to the side of its group and back leaves the Chats list as wide as it was: the room of a group that
	empties goes to the documents beside it, never to a tool window (docs/15 "Docking"; the owner saw the list grow)."""
	page = open_chat(run)
	other = run.request("chat.create", {"wsId": page.evaluate("ied_shell.wsId"), "mode": "ask", "title": "Beside"})["chatId"]
	page.click(".chats-row[data-chat='%s']" % other)
	host = ".dock-host[data-activity='ied.chat'] "
	page.wait_for_selector(host + ".dock-group.well .tab[data-ref='chat:%s']" % other)
	width = lambda: page.eval_on_selector(host + ".dock-group:not(.well)", "el => el.getBoundingClientRect().width")
	box = lambda selector: page.eval_on_selector(selector, "el => { const r = el.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }")
	before = width()
	tab, well = box(host + ".tab[data-ref='chat:%s']" % other), box(host + ".dock-group.well")
	drag(page, (tab[0] + tab[2] / 2, tab[1] + tab[3] / 2), (well[0] + well[2] - 30, well[1] + well[3] / 2))
	page.wait_for_function("document.querySelectorAll(\"%s.dock-group.well\").length === 2" % host)
	tab, strip = box(host + ".tab[data-ref='chat:%s']" % other), box(host + ".dock-group.well .tabs")
	drag(page, (tab[0] + tab[2] / 2, tab[1] + tab[3] / 2), (strip[0] + strip[2] - 60, strip[1] + strip[3] / 2))
	page.wait_for_function("document.querySelectorAll(\"%s.dock-group.well\").length === 1" % host)
	check(abs(width() - before) < 2, "the Chats list kept its width: %.0f px, was %.0f" % (width(), before))
	run.shot("back")


@scenario(viewports=("desktop", "phone"))
def chat_delete_and_restore(run):
	"""Deleting a chat keeps it (docs/04 "Deleting a chat"): it moves under Deleted in the Chats list with how long it is
	kept, its tab closes and the toast offers Undo; Restore brings it back with its turns and opens it."""
	page = open_chat(run)
	chat_id = run.chat_id
	run.request("chat.set", {"chatId": chat_id, "title": "Doomed"})
	run.show_activity("ied.chat")
	row = ".chats-row[data-chat='%s']" % chat_id
	page.click(row + ":not(.deleted)", button="right")
	page.click(".menu .menu-item:has-text('Delete')")
	page.wait_for_selector(".toast:has-text('Doomed') .toast-action:has-text('Undo')")
	page.wait_for_selector(".tab[data-ref='chat:%s']" % chat_id, state="detached")
	if not page.is_visible(row + ".deleted"):
		page.click(".chats-sec-head:has-text('Deleted')")
	page.wait_for_selector(row + ".deleted:has-text('30 days left')")
	run.shot("deleted")
	page.hover(row + ".deleted")
	page.click(row + ".deleted .chats-restore")
	page.wait_for_selector(".view[data-ref='chat:%s'] .chat-input" % chat_id)
	run.show_activity("ied.chat")
	check(not page.is_visible(row + ".deleted"), "restored: no longer under Deleted")
	run.shot("restored")


@scenario(viewports=("desktop", "phone"), targets=("real",))
def board_groups(run):
	"""The Boards window groups boards (owner, 2026-11-11: "grouping boards in the planer"): a group is a folding section
	of the list, in the order the owner keeps, kept in the workspace's .ied/boards.json; a board dragged onto a group (or
	moved from its menu on a phone) goes into it, and the boards in no group come last."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	for path in ("plans/alpha", "plans/beta", "plans/gamma"):
		try:
			run.request("ied.board/create", {"wsId": ws, "path": path})
		except Exception:
			pass   # left by the other viewport's run
	run.request("ied.board/groups", {"wsId": ws, "groups": [{"name": "Sprint 3", "boards": ["plans/alpha.iedboard"]}, {"name": "Later", "boards": []}]})
	run.show_activity("ied.board")
	if run.phone:
		page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.board.list' })")
	page.wait_for_selector(".board-set[data-group='Sprint 3'] .board-list-row[data-path='plans/alpha.iedboard']", timeout=20000)
	heads = run.texts(".board-set-head span.grow")
	check(heads == ["Sprint 3", "Later", "Ungrouped"], "groups in order, then the ungrouped: %r" % heads)
	beta = ".board-list-row[data-path='plans/beta.iedboard']"
	if run.phone:
		page.evaluate("document.querySelector(\"%s\").dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 40, clientY: 200}))" % beta.replace('"', '\\"'))
		page.click(".menu .menu-item:has-text('Move to Group')")
		page.click(".menu .menu-item:has-text('Later')")
	else:
		page.drag_and_drop(beta, ".board-set-head[data-group='Later']")
	page.wait_for_selector(".board-set[data-group='Later'] " + beta, timeout=10000)
	listed = run.request("ied.board/list", {"wsId": ws})
	check(listed["groups"][1] == {"name": "Later", "boards": ["plans/beta.iedboard"]}, "moved into Later: %r" % listed["groups"])
	run.shot("grouped")
	page.click(".board-set-head[data-group='Sprint 3']")
	page.wait_for_selector(".board-set.closed[data-group='Sprint 3']")
	check(not page.is_visible(".board-list-row[data-path='plans/alpha.iedboard']"), "a folded group hides its boards")
	run.shot("folded")
	page.click(".board-set-head[data-group='Sprint 3']")
	run.request("ied.board/groups", {"wsId": ws, "groups": []})


@scenario(viewports=("desktop", "phone"), targets=("real",))
def board_new_and_delete(run):
	"""New board asks the board's name and its folder apart (owner, 2026-11-15: "when we create a new board we should be
	able to select the folder separately from the name"): the folder field offers the workspace's folders, a level at a
	time, a folder not there yet is made with the board, and the board opens. A board's menu deletes it (the same day:
	"we should be able to delete boards"): confirmed, it goes to the trash and its tab closes; Undo brings it back into its
	group."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	try:
		run.request("ied.board/create", {"wsId": ws, "path": "sketches/seed"})
	except Exception:
		pass   # left by the other viewport's run
	name = "checkout-phone" if run.phone else "checkout-desk"
	flows = "flows-phone" if run.phone else "flows-desk"   # a folder not there yet in either run
	path = "sketches/%s/%s.iedboard" % (flows, name)
	run.show_activity("ied.board")
	if run.phone:
		page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.board.list' })")
	page.click(".board-list-window button[aria-label='New board']")
	page.wait_for_selector(".board-new")
	page.fill(".board-new input[aria-label='Board name']", name)
	folder = ".board-new input[aria-label='Folder']"
	page.fill(folder, "sk")
	page.wait_for_selector(".board-new-folder-row[data-folder='sketches']")
	run.shot("folder-suggestions")
	page.click(".board-new-folder-row[data-folder='sketches']")
	check(page.input_value(folder) == "sketches", "a suggested folder goes in the field: %r" % page.input_value(folder))
	page.type(folder, "/" + flows)
	page.wait_for_selector(".board-new-where:has-text('(a new folder)')", timeout=10000)
	where = page.inner_text(".board-new-where")
	check(where.startswith(path), "the file the board will be: %r" % where)
	run.shot("new-board")
	page.click(".board-new .btn.primary:has-text('Create')")
	page.wait_for_selector(".view[data-ref='board:%s']" % path, timeout=20000)
	check(not page.is_visible(".board-new"), "the dialog closed")
	run.request("ied.board/groups", {"wsId": ws, "groups": [{"name": "Flows", "boards": [path]}]})
	run.show_activity("ied.board")
	if run.phone:
		page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.board.list' })")
	row = ".board-set[data-group='Flows'] .board-list-row[data-path='%s']" % path
	page.wait_for_selector(row, timeout=10000)
	if run.phone:
		page.evaluate("document.querySelector(\"%s\").dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 40, clientY: 200}))" % row.replace('"', '\\"'))
	else:
		page.click(row, button="right")
	page.click(".menu .menu-item:has-text('Delete')")
	page.wait_for_selector(".dialog[aria-label='Delete board']")
	run.shot("delete-confirm")
	page.click(".dialog .btn.danger")
	page.wait_for_selector(".view[data-ref='board:%s']" % path, state="detached", timeout=10000)
	page.wait_for_selector(".board-list-row[data-path='%s']" % path, state="detached", timeout=10000)
	listed = run.request("ied.board/list", {"wsId": ws})
	check(path not in [b["path"] for b in listed["boards"]], "the board is gone from the list")
	page.wait_for_selector(".toast:has-text('Deleted') .toast-action:has-text('Undo')")
	run.shot("deleted")
	page.click(".toast:has-text('Deleted') .toast-action:has-text('Undo')")
	page.wait_for_selector(row + ", .toast.error", timeout=10000)
	check(not page.is_visible(".toast.error"), "Undo failed: %r" % run.texts(".toast.error .text"))
	run.shot("restored")
	deleted = run.request("ied.board/delete", {"wsId": ws, "path": path})
	for trash_id in deleted["trashIds"]:
		run.request("trash.purge", {"id": trash_id})
	run.request("ied.board/groups", {"wsId": ws, "groups": []})


@scenario(viewports=("desktop", "phone"), targets=("real",))
def board_context_menus(run):
	"""The right button on the planner's lists (owner, 2026-11-16: "right clicking on the empty space of the boards list
	and the boards layers should have a right click menu like making a group or making a layer etc."): the Boards list's
	empty space makes a group, a layer's row has the layer's actions, the Layers list's empty space makes a layer and
	shows every layer again. A phone's long press is the same contextmenu event."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	suffix = "phone" if run.phone else "desk"
	path = "menus/board-%s.iedboard" % suffix
	group = "Menus " + suffix
	try:
		run.request("ied.board/create", {"wsId": ws, "path": path})
	except Exception:
		pass   # left by an earlier run
	run.request("ied.board/groups", {"wsId": ws, "groups": []})

	def right_click(selector, bottom=False):
		box = page.locator(selector).first.bounding_box()
		x, y = box["x"] + 30, box["y"] + (box["height"] - 10 if bottom else box["height"] / 2)
		if run.phone:
			page.evaluate("([s, x, y]) => document.querySelector(s).dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: x, clientY: y}))", [selector, x, y])
		else:
			page.mouse.click(x, y, button="right")
		page.wait_for_selector(".menu .menu-item")

	run.show_activity("ied.board")
	if run.phone:
		page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.board.list' })")
	page.wait_for_selector(".board-list-row[data-path='%s']" % path, timeout=20000)
	right_click(".board-list-window .scroll", bottom=True)
	check(run.texts(".menu .menu-item .label")[:2] == ["New Board…", "New Group…"], "the list's menu: %r" % run.texts(".menu .menu-item .label"))
	run.shot("list-menu")
	page.click(".menu .menu-item:has-text('New Group')")
	page.fill(".dialog input.input-field", group)
	page.keyboard.press("Enter")
	page.wait_for_selector(".board-set[data-group='%s']" % group, timeout=10000)

	row = ".board-list-row[data-path='%s']" % path
	if run.phone:
		page.evaluate("document.querySelector(\"%s\").click()" % row.replace('"', '\\"'))
	else:
		page.click(row)
	view = ".view[data-ref='board:%s']" % path
	page.wait_for_selector(view + " .board-toolbar", timeout=20000)
	if run.phone:
		page.click(view + " .board-panel-toggle")
		panel = view + " .board-sheet"
	else:
		page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.board.panel' })")
		panel = ".board-panel-window"
	page.click(panel + " .board-panel-tab[data-panel='layers']")
	layers = panel + " .board-layer"
	page.wait_for_selector(layers + "[data-layer='L1']", timeout=10000)

	right_click(layers + "[data-layer='L1']")
	check(page.is_visible(".menu .menu-item:has-text('Visible') .ci:not(.blank)"), "Visible is checked")
	check(page.is_visible(".menu .menu-item.dis:has-text('Delete Layer')"), "the only layer is never deleted")
	run.shot("layer-menu")
	page.click(".menu .menu-item:has-text('New Layer Above')")
	page.wait_for_function("document.querySelectorAll(\"%s\").length === 2" % layers.replace('"', '\\"'), timeout=10000)

	right_click(layers + "[data-layer='L1']")
	page.click(".menu .menu-item:has-text('Visible')")
	page.wait_for_function("ied_shell && document.querySelector(\"%s\").querySelector('[aria-label=\"Show layer\"]')" % (layers + "[data-layer='L1']").replace('"', '\\"'), timeout=10000)
	right_click(panel + " .board-layers", bottom=True)
	check(not page.is_visible(".menu .menu-item.dis:has-text('Show All Layers')"), "a hidden layer: Show All Layers is on")
	run.shot("layers-menu")
	page.click(".menu .menu-item:has-text('Show All Layers')")
	page.wait_for_function("document.querySelector(\"%s\").querySelector('[aria-label=\"Hide layer\"]')" % (layers + "[data-layer='L1']").replace('"', '\\"'), timeout=10000)
	right_click(panel + " .board-layers", bottom=True)
	page.click(".menu .menu-item:has-text('New Layer')")
	page.wait_for_function("document.querySelectorAll(\"%s\").length === 3" % layers.replace('"', '\\"'), timeout=10000)

	deleted = run.request("ied.board/delete", {"wsId": ws, "path": path})
	for trash_id in deleted["trashIds"]:
		run.request("trash.purge", {"id": trash_id})
	run.request("ied.board/groups", {"wsId": ws, "groups": []})


@scenario(viewports=("desktop", "phone"), targets=("real",))
def board_readable_zoomed_out(run):
	"""Board text at every zoom (owner, 2026-11-16: "it can be hard to read things when zoomed out and i need to zoom in to
	much to read things"): zoomed out, labels grow as far as their boxes allow and frame titles within their band; far out
	the frames' titles are plates over everything. Shots at 100%, 50% and 30%."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	path = "plans/readable-%s.iedboard" % ("phone" if run.phone else "desk")
	made = run.request("ied.board/create", {"wsId": ws, "path": path, "title": "Engine"})
	node = lambda ref, kind, text, x, y: {"op": "add", "ref": ref, "type": kind, "text": text, "x": x, "y": y, "w": 160, "h": 56}
	link = lambda a, b, text: {"op": "add", "type": "connector", "from": "@" + a, "to": "@" + b, "text": text}
	run.request("ied.board/edit", {"boardId": made["boardId"], "ops": [
		{"op": "add", "type": "text", "text": "Engine architecture", "x": 0, "y": -120, "fontSize": 40},
		node("ui", "rect", "Editor UI", 0, 0), node("vp", "rect", "Viewport", 0, 160),
		node("ecs", "round", "ECS World", 420, 0), node("sim", "rect", "Simulation", 420, 160), node("rnd", "rect", "Renderer", 420, 320),
		node("rhi", "hexagon", "RHI (DX12)", 840, 160), node("assets", "cylinder", "Asset cache", 840, 320),
		{"op": "add", "type": "frame", "text": "Editor", "around": ["@ui", "@vp"]},
		{"op": "add", "type": "frame", "text": "Runtime", "around": ["@ecs", "@sim", "@rnd"]},
		{"op": "add", "type": "frame", "text": "Platform", "around": ["@rhi", "@assets"]},
		link("ui", "ecs", "edits"), link("vp", "rnd", "draws"), link("sim", "ecs", "updates"), link("rnd", "rhi", "commands"), link("assets", "rnd", "textures"),
		{"op": "add", "type": "note", "text": "One frame: simulate, snapshot the world, record and submit.", "x": 0, "y": 320, "w": 240, "h": 90},
	]})
	run.show_activity("ied.board")
	page.evaluate("(p) => ied_shell.commands.run('ied.board.open', { path: p })", path)
	view = ".view[data-ref='board:%s']" % path
	page.wait_for_selector(view + " canvas.board-canvas", timeout=20000)
	page.wait_for_function("(v) => { const b = document.querySelector(v); return b && b.boardView && b.boardView.model.loaded && b.boardView.model.all().length > 10; }", arg=view, timeout=20000)
	for zoom in (1, 0.5, 0.3):
		page.evaluate("""([v, z]) => { const c = document.querySelector(v).boardView.canvas; c.fit(); const box = c.model.all().reduce((b, el) => { const e = c.model.boundsOf(el);
			return { x0: Math.min(b.x0, e.x0), y0: Math.min(b.y0, e.y0), x1: Math.max(b.x1, e.x1), y1: Math.max(b.y1, e.y1) }; }, { x0: 1e9, y0: 1e9, x1: -1e9, y1: -1e9 });
			c.camera = { zoom: z, x: (box.x0 + box.x1) / 2 - c.width / 2 / z, y: z === 1 ? box.y0 - 40 : (box.y0 + box.y1) / 2 - c.height / 2 / z }; c.zoomedAt = 0; c.invalidateAll(); }""", [view, zoom])
		time.sleep(0.4)
		run.shot("zoom-%d" % round(zoom * 100))
	deleted = run.request("ied.board/delete", {"wsId": ws, "path": path})
	for trash_id in deleted["trashIds"]:
		run.request("trash.purge", {"id": trash_id})


@scenario(viewports=("desktop", "phone"), targets=("real",))
def board_busy_chats(run):
	"""The Boards activity shows its chats in a turn as the Chat activity does (owner, 2026-11-16: "it would be nice if the
	planning board would show active chats like the chat tab does"): in the Boards window a board whose chat runs has the
	chat's spinner in place of its icon, one waiting on an approval says so; the activity's button carries the count (on a
	phone where Boards is under More, More does, and Boards' row there); the turn's end takes both off."""
	page = run.open()
	run.request("settings.set", {"tier": "app", "key": "ai.models", "value": {"fake": {"endpoint": run.target.model_url + "/v1", "watchdog": {"prefillRate": 1000000}}}})
	ws = page.evaluate("ied_shell.wsId")
	path = "plans/busy-%s.iedboard" % ("phone" if run.phone else "desk")
	opened = run.request("ied.board/create", {"wsId": ws, "path": path, "title": "Checkout"})
	chat_id = run.request("chat.create", {"wsId": ws, "title": "Board: Checkout", "section": "Boards", "use": "board", "mode": "ask", "permission": "ask"})["chatId"]
	run.request("ied.board/local", {"boardId": opened["boardId"], "set": {"chatId": chat_id}})
	run.show_activity("ied.board")
	if run.phone:
		page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.board.list' })")
	row = ".board-list-row[data-path='%s']" % path
	page.wait_for_selector(row + "[data-chat='']", timeout=20000)
	badge = ".pn[data-pane='activity:ied.board'] .activity-badge, .pn[data-pane='more'] .activity-badge" if run.phone else ".sb-act[data-activity='ied.board'] .activity-badge"
	check(page.query_selector(badge) is None, "no badge while the board's chat rests")
	edit = {"path": "src/main.c", "edits": [{"old": "int main(void)", "new": "/* the entry point */\nint main(void)"}]}
	# One request: the turn is stopped at the approval (a second script would be left for the next run to take).
	run.target.queue_model(model_script({"text": "Reading the board.", "chunk": 6}, {"stall": 120, "keepalive": 10}, {"toolCall": {"name": "fs_edit", "arguments": edit}}, {"finish": "tool_calls"}))
	run.request("chat.send", {"chatId": chat_id, "text": "document the entry point"})
	page.wait_for_selector(row + "[data-chat='Running'] .board-chat-state.spin", timeout=20000)
	page.wait_for_selector(badge.replace(".activity-badge", ".activity-badge.info"), timeout=10000)
	check(run.texts(badge) == ["1"], "one board chat running: %r" % run.texts(badge))
	run.shot("running")
	page.wait_for_selector(row + "[data-chat='Needs approval'] .board-chat-flag", timeout=30000)
	page.wait_for_selector(badge.replace(".activity-badge", ".activity-badge.warn"), timeout=10000)
	run.shot("approval")
	if run.phone and page.query_selector(".pn[data-pane='more'] .activity-badge"):
		page.click(".pn[data-pane='more']")
		page.wait_for_selector(".menu .menu-item:has-text('Boards') .kbd:has-text('1 needs you')")
		run.shot("more")
		page.keyboard.press("Escape")
	run.request("chat.stop", {"chatId": chat_id})
	page.wait_for_selector(row + "[data-chat='']", timeout=20000)
	page.wait_for_selector(badge, state="detached", timeout=10000)
	run.request("chat.delete", {"chatId": chat_id})
	deleted = run.request("ied.board/delete", {"wsId": ws, "path": path})
	for trash_id in deleted["trashIds"]:
		run.request("trash.purge", {"id": trash_id})


@scenario(viewports=("desktop", "phone"))
def chat_archive_and_unarchive(run):
	"""Archiving a chat sets it aside like deleting it, but for good (owner, 2026-11-11: "like they are deleted but they
	don't have a time limit, organized separately from the deleted chats"): its tab closes, it moves under Archived - its
	own section, before Deleted, with no time left on it - and the toast offers Undo. Unarchive brings it back and opens
	it; Delete on an archived chat moves it under Deleted, kept its 30 days."""
	page = open_chat(run)
	chat_id = run.chat_id
	run.request("chat.set", {"chatId": chat_id, "title": "Shelved"})
	run.show_activity("ied.chat")
	row = ".chats-row[data-chat='%s']" % chat_id
	page.click(row + ":not(.archived)", button="right")
	page.click(".menu .menu-item:has-text('Archive')")
	page.wait_for_selector(".toast:has-text('Shelved') .toast-action:has-text('Undo')")
	page.wait_for_selector(".tab[data-ref='chat:%s']" % chat_id, state="detached")
	if not page.is_visible(row + ".archived"):
		page.click(".chats-sec-head:has-text('Archived')")
	page.wait_for_selector(row + ".archived")
	sections = page.evaluate("[...document.querySelectorAll('.chats-sec')].map((s) => s.dataset.section)")
	check("archived" in sections and ("deleted" not in sections or sections.index("archived") < sections.index("deleted")), "Archived is its own section, before Deleted: %r" % sections)
	check("left" not in page.inner_text(row + ".archived"), "an archived chat has no time limit")
	listed = run.request("chat.list", {"wsId": page.evaluate("ied_shell.wsId")})
	check(any(a["chatId"] == chat_id for a in listed.get("archived", [])) and not any(d["chatId"] == chat_id for d in listed["deleted"]), "listed as archived, not deleted")
	run.shot("archived")
	page.hover(row + ".archived")
	page.click(row + ".archived .chats-restore")
	page.wait_for_selector(".view[data-ref='chat:%s'] .chat-input" % chat_id)
	run.show_activity("ied.chat")
	check(not page.is_visible(row + ".archived"), "unarchived: no longer under Archived")
	run.request("chat.archive", {"chatId": chat_id})
	run.request("chat.delete", {"chatId": chat_id})
	listed = run.request("chat.list", {"wsId": page.evaluate("ied_shell.wsId")})
	check(not listed["archived"] and any(d["chatId"] == chat_id for d in listed["deleted"]), "an archived chat deleted is kept under Deleted")
	run.request("chat.restore", {"chatId": chat_id})
	run.shot("restored")


@scenario(viewports=("desktop",), targets=("mock",))
def claude_usage_bars_and_card(run):
	"""The status bar's Claude usage (owner, 2026-10-26): resting the pointer on it shows a simple bar per window; a click
	opens the card Settings > AI > Claude draws - each window's bar with the even line, its pace (yellow ahead of it) and
	reset, the chain with the model a turn uses now and why Opus is passed over - which Escape closes, and whose Open Claude
	settings opens the page. The mock sets Claude up when ai.models names a claude-code model (a phone has no status bar:
	claude_week_paced_over_work_days opens the page from the palette there)."""
	page = run.open()
	run.request("settings.set", {"tier": "app", "key": "ai.models", "value": {"claude-sonnet": {"provider": "claude-code", "model": "sonnet"}}})
	try:
		run.reload()
		item = ".statusbar [data-item='ied.chat.claude']"
		page.wait_for_selector(item + ":not([hidden])")
		check(page.get_attribute(item, "title") is None, "no plain tooltip beside the card")
		page.hover(item)
		page.wait_for_selector(".hover-card .claude-bars")
		check(run.texts(".hover-card .claude-bars-row .claude-label") == ["Session (5 h)", "Week", "Opus week"], "a bar per window")
		check(run.texts(".hover-card .claude-bars-row .claude-num") == ["68%", "41%", "12%"], "how much of each is used")
		check(len(page.query_selector_all(".hover-card .claude-bar .even")) == 3 and page.query_selector(".hover-card .claude-place") is None, "each bar marks the even pace; the chains are the click's")
		run.shot("bars")
		page.click(item)
		page.wait_for_selector(".hover-card.pinned .claude-hover-window")
		check(len(page.query_selector_all(".hover-card")) == 1, "the bars went for the card")
		check(run.texts(".hover-card.pinned .claude-pace.c-warn") == ["pace 1.36x"], "the session runs ahead of pace")
		check(run.texts(".hover-card.pinned .claude-place.warn") == ["claude-opus"] and run.texts(".hover-card.pinned .claude-place.info") == ["> claude-sonnet"], "the chain as pacing has it")
		check(page.evaluate("document.activeElement.textContent") == "Open Claude settings", "focus in the card, on its way to the settings")
		run.shot("card")
		page.keyboard.press("Escape")
		page.wait_for_selector(".hover-card.pinned", state="detached")
		check(page.evaluate("document.activeElement.dataset.item") == "ied.chat.claude", "Escape gives the focus back to the item")
		page.click(item)
		page.wait_for_selector(".hover-card.pinned")
		page.mouse.click(600, 300)
		page.wait_for_selector(".hover-card.pinned", state="detached")
		page.click(item)
		page.click(".hover-card.pinned .claude-open-settings")
		page.wait_for_selector(".claude-page .claude-windows")
		time.sleep(0.6)
		check(page.query_selector(".hover-card") is None, "the card went with the click")
		run.shot("settings")
	finally:
		run.request("settings.reset", {"tier": "app", "key": "ai.models"})


@scenario(viewports=("desktop", "phone"), targets=("mock",))
def claude_week_paced_over_work_days(run):
	"""Settings > AI > Claude's Weekly pace (owner, 2026-10-26: "switch between a week pace and a work week pace"): Work
	days only shows the days; the bars still show the whole week, now with a dashed mark where the even line stands through
	the weekend, on the page and in the status item's bars and card. The server's math is a unit test (server.ai.workweek)
	and a server check (test_claude test_a_weeks_pace_over_the_work_week)."""
	page = run.open()
	run.request("settings.set", {"tier": "app", "key": "ai.models", "value": {"claude-sonnet": {"provider": "claude-code", "model": "sonnet"}}})
	try:
		run.reload()
		page.evaluate("ied_shell.commands.run('ied.chat.claudeUsage')")
		page.wait_for_selector(".claude-page .claude-pace-days .claude-segs")
		check(run.texts(".claude-segs button.on") == ["Every day"] and page.query_selector(".claude-page .claude-bar .off") is None, "every day by default: no marks")
		page.click(".claude-segs button[data-days='workweek']")
		page.wait_for_selector(".claude-page .claude-bar .off")
		check(run.texts(".claude-segs button.on") == ["Work days only"], "the choice shows")
		check(run.texts(".claude-days .claude-day.on") == ["Mon", "Tue", "Wed", "Thu", "Fri"], "Monday to Friday by default")
		check(len(page.query_selector_all(".claude-page .claude-window .claude-bar .off")) == 2, "the weekly windows mark their weekend, the session does not")
		page.click(".claude-days .claude-day[data-day='sat']")
		page.wait_for_selector(".claude-days .claude-day.on[data-day='sat']")
		page.click(".claude-days .claude-day[data-day='sat']")
		page.wait_for_selector(".claude-days .claude-day[data-day='sat']:not(.on)")
		page.locator(".claude-pace-days").scroll_into_view_if_needed()
		run.shot("page")
		if not run.phone:
			# Settings is over the shell (docs/07): closed, the status bar is there again.
			page.click(".settings-overlay-close")
			page.wait_for_selector(".settings-overlay", state="detached")
			item = ".statusbar [data-item='ied.chat.claude']"
			page.hover(item)
			page.wait_for_selector(".hover-card .claude-bars .claude-bar .off")
			run.shot("bars")
			page.click(item)
			page.wait_for_selector(".hover-card.pinned .claude-bar .off")
			check("dashed one is where it stands through a weekend" in run.texts(".hover-card.pinned .claude-hover-foot")[0], "the card says what the dashed mark is")
			run.shot("card")
			page.keyboard.press("Escape")
	finally:
		run.request("settings.reset", {"tier": "app", "key": "ai.claude.workDays"})
		run.request("settings.reset", {"tier": "app", "key": "ai.claude.paceDays"})
		run.request("settings.reset", {"tier": "app", "key": "ai.models"})


@scenario(viewports=("desktop",))
def chat_reload_mid_turn(run):
	page = open_chat(run)
	text = " ".join("Sentence %d of a long answer." % i for i in range(1, 301))
	if run.target.kind == "real":
		run.target.queue_model(model_script({"text": text, "chunk": 8, "delayMs": 15}, {"finish": "stop"}))
	send(page, "write a long essay")
	streaming(page)
	page.reload()
	run.wait_ready()
	page.wait_for_selector(".chat-act", timeout=20000)
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=60000)
	if run.target.kind == "real":
		run.wait_text(".chat-turn:last-child .chat-text", "Sentence 300 of a long answer.")
	else:
		page.wait_for_function("document.querySelectorAll('.chat-turn:last-child .chat-text li').length === 40", timeout=10000)
	run.shot("finished")


@scenario(viewports=("desktop",))
def chat_stop_and_queue(run):
	page = open_chat(run)
	if run.target.kind == "real":
		run.target.queue_model(model_script({"text": "word " * 2000, "chunk": 5, "delayMs": 20}, {"finish": "stop"}), model_script({"text": "The queued answer.", "chunk": 6}, {"finish": "stop"}))
	send(page, "write a long essay")
	streaming(page)
	page.fill(".chat-input", "and then summarize it")
	page.press(".chat-input", "Control+Enter")
	page.wait_for_selector(".chat-queued:not(.pending):has-text('and then summarize it')")
	run.shot("queued")
	page.click(".chat-row2 .btn:has-text('Stop')")
	page.wait_for_selector(".chat-foot:has-text('Stopped')", timeout=20000)
	check(page.is_visible(".chat-queued"), "a stopped turn leaves the queue for the owner")
	run.shot("stopped")
	page.click(".chat-queued button[aria-label='Send the queued message now']")
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)
	check(not page.is_visible(".chat-queued") and "and then summarize it" in run.texts(".chat-turn:last-child .chat-user"), "the queued message was sent")


@scenario(viewports=("desktop", "phone"))
def chat_message_joins_the_running_turn(run):
	"""A message sent while a turn runs waits above the composer, then shows as the owner's message where the turn took
	it - after the tool round it came in - and the same turn answers it (docs/12 "Messages while a turn runs")."""
	page = open_chat(run)
	if run.target.kind == "real":
		run.target.queue_model(model_script({"text": "word " * 600, "chunk": 5, "delayMs": 20}, {"toolCall": {"name": "fs_list", "arguments": {"path": "."}}}, {"finish": "tool_calls"}),
			model_script({"text": "Using tabs from now on.", "chunk": 6}, {"finish": "stop"}))
	send(page, "write a long essay")
	streaming(page)
	send(page, "use tabs")
	page.wait_for_selector(".chat-queued.pending:has-text('use tabs')")
	run.shot("pending")
	page.wait_for_selector(".chat-turn:last-child .chat-seg[data-type='message'] .chat-user:has-text('use tabs')", timeout=30000)
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=60000)
	check(len(run.texts(".chat-turn")) == 1, "the running turn took it: no turn of its own")
	check(not page.is_visible(".chat-queued"), "it left the composer once the turn took it")
	run.shot("joined")


@scenario(viewports=("desktop", "phone"), targets=("real",))
def chat_mode_change_wraps_up(run):
	"""The owner picks Agent in the Mode menu of a chat that runs until stopped, while its turn runs: the transcript says
	the AI was told to wrap up, and the turn comes to an end (docs/04 "Changing the mode")."""
	page = run.open()
	# A model of its own with room for every tool: an Agent chat is sent about 27k tokens of them, and a compaction would
	# take the scripted replies.
	run.target.configure_model(nCtx=262144)
	run.request("settings.set", {"tier": "app", "key": "ai.models", "value": {"roomy": {"endpoint": run.target.model_url + "/v1", "watchdog": {"prefillRate": 1000000}}}})
	run.chat_id = run.request("chat.create", {"wsId": page.evaluate("ied_shell.wsId"), "mode": "agent", "endless": True, "permission": "auto", "model": "roomy"})["chatId"]
	show_chat(run)
	mode = ".view[data-ref='chat:%s'] .chat-selectors .chat-dd[title='Mode']" % run.chat_id
	run.wait_text(mode, "Agent, until stopped")
	run.target.queue_model(model_script({"text": "word " * 600, "chunk": 5, "delayMs": 300}, {"toolCall": {"name": "fs_list", "arguments": {"path": "."}}}, {"finish": "tool_calls"}),
		model_script({"text": "Wrapping up.", "chunk": 6}, {"toolCall": {"name": "finish", "arguments": {"summary": "Stopped at a clean point", "verification": "Looked at the files"}}}, {"finish": "tool_calls"}))
	send(page, "keep improving it")
	streaming(page)
	page.click(mode)
	page.wait_for_selector(".menu .menu-item:has-text('Agent, until stopped')")
	run.shot("menu")
	page.locator(".menu .menu-item").get_by_text("Agent", exact=True).click()
	run.wait_text(".chat-harness", "The mode changed to Agent; the AI was told to wrap up and finish", timeout=30000)
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=60000)
	check("Agent, until stopped" not in page.text_content(mode), "the Mode menu shows Agent")
	run.shot("wrapped-up")
	# The browser closed and opened again: the note and the mode are the server's.
	run.reload()
	if run.phone or not page.is_visible(mode):
		show_chat(run)
	run.wait_text(".chat-harness", "the AI was told to wrap up and finish")
	run.shot("reopened")
	run.target.configure_model(nCtx=32768)


THOUGHT_LINES = [
	"The loop reads input, steps the simulation and renders; the question is where the fixed step comes from.",
	"main sets dt to 1/60 and never changes it, so every frame advances the player by the same amount, whatever the frame actually took - "
	"which is fine for a demo but means a slow frame slows the game down instead of skipping ahead, and a fast machine runs no faster.",
	"Check render_frame next.",
	"It counts frames and returns 0 after 600 of them.",
	"So the demo is ten seconds long only at 60 fps; on a machine that cannot keep up it is longer, because nothing measures wall time anywhere in the loop, "
	"and the player's position after the demo is the same on every machine, which is what the replay tests rely on.",
	"Then the answer: explain the fixed step, why it keeps replays deterministic, and what an accumulator would add.",
]


@scenario(viewports=("desktop", "phone"))
def chat_thinking_preview(run):
	"""The streaming thinking's preview is a box four lines tall whatever it holds, its whole last lines wrapping and
	sitting at its bottom (owner, 2026-10-26: text "should NEVER change its position horizontoly"), and its header opens
	it while it streams (owner: "i am un able to upen the thinking message while it is still straminging")."""
	page = open_chat(run)
	if run.target.kind == "real":
		run.target.queue_model(model_script({"reasoning": "\n".join(THOUGHT_LINES), "chunk": 10, "delayMs": 500}, {"text": "The step is fixed at 1/60 s.", "chunk": 6}, {"finish": "stop"}))
	send(page, "think hard about the loop")
	tail = ".chat-turn:last-child .chat-think-tail:not([hidden])"
	page.wait_for_selector(tail, timeout=20000)
	sizes = set()
	for i in range(12):
		box = page.locator(tail).bounding_box()
		sizes.add((round(box["width"]), round(box["height"])))
		if i == 6:
			run.shot("preview")
		time.sleep(0.15)
	check(len(sizes) == 1, "the preview keeps one size as it streams: %s" % sizes)
	check(page.eval_on_selector(tail + " .chat-think-lines", "el => el.scrollWidth <= el.parentElement.clientWidth + 1"), "long lines wrap inside it")
	page.click(".chat-turn:last-child button.chat-think")
	page.wait_for_selector(".chat-turn:last-child .chat-think-body:not([hidden])", timeout=5000)
	check(page.get_attribute(".chat-turn:last-child button.chat-think", "aria-expanded") == "true", "opened by a click mid-stream")
	check(not page.is_visible(".chat-turn:last-child .chat-foot:has-text('Finished')"), "while it still streams")
	before = len(run.texts(".chat-turn:last-child .chat-think-body")[0])
	page.wait_for_function("(n) => document.querySelector('.chat-turn:last-child .chat-think-body').textContent.length > n", arg=before, timeout=10000)
	run.shot("opened")
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=60000)
	check(THOUGHT_LINES[-1] in run.texts(".chat-turn:last-child .chat-think-body")[0], "the open body streamed to its end")


@scenario(viewports=("desktop", "phone"))
def chat_edit_and_resend(run):
	"""The owner's messages have Copy, Edit and Resend, a reply Copy (owner, 2026-10-26: "edit/re send a message that will
	revert the chat to that point"): Edit puts the message in the composer, and sending it asks, reverts the chat to before
	it and sends it as a new turn; Resend does the same with the message as it was."""
	page = open_chat(run)
	if run.target.kind == "real":
		run.target.queue_model(*[model_script({"text": "Answer %d." % i, "chunk": 6}, {"finish": "stop"}) for i in range(1, 5)])
	for question in ("Where is the entry point?", "How many frames does it run?"):
		send(page, question)
		page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)
	first = ".chat-turn:first-child"
	page.hover(first + " .chat-user")
	check(page.is_visible(first + " .chat-head button[aria-label='Edit']"), "the message's buttons show on it")
	run.shot("buttons")
	page.click(first + " .chat-head button[aria-label='Copy the message']")
	page.wait_for_selector(".toast:has-text('Copied the message'), .toast:has-text('clipboard')", timeout=5000)
	page.click(first + " .chat-head button[aria-label='Edit']")
	page.wait_for_selector(".chat-editing:not([hidden])")
	check(page.input_value(".chat-input") == "Where is the entry point?", "the message is in the box: %r" % page.input_value(".chat-input"))
	page.fill(".chat-input", "Where does the program start?")
	run.shot("editing")
	page.press(".chat-input", "Enter")
	page.wait_for_selector(".popup.dialog")
	check("not changed back" in run.texts(".popup.dialog")[0], "the confirmation says files stay as they are")
	run.shot("confirm")
	page.click(".popup.dialog .btn.primary")
	page.wait_for_function("document.querySelectorAll('.chat-turn').length === 1 && document.querySelector('.chat-turn .chat-user').textContent.startsWith('Where does the program start?')", timeout=20000)
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)
	check(page.is_hidden(".chat-editing"), "no longer editing")
	run.shot("edited")
	old = page.get_attribute(".chat-turn", "data-turn")
	page.hover(".chat-turn:last-child .chat-user")
	page.click(".chat-turn:last-child .chat-head button[aria-label='Resend']")
	page.click(".popup.dialog .btn.primary")
	page.wait_for_function("(old) => { const turns = document.querySelectorAll('.chat-turn'); return turns.length === 1 && turns[0].dataset.turn !== old && !turns[0].querySelector('.chat-foot').hidden; }", arg=old, timeout=30000)
	check(run.texts(".chat-turn .chat-user")[0].startswith("Where does the program start?"), "the same message, sent again")
	run.shot("resent")
	if run.target.kind == "real":
		sent = [m["content"] for m in run.target.model_requests()[-1]["body"]["messages"] if m["role"] == "user"]
		check(sent == ["Where does the program start?"], "the model got only the message sent again: %s" % sent)


@scenario(viewports=("desktop", "phone"))
def chat_turn_toasts(run):
	"""A chat's turn that ends where the owner is not looking is a toast naming the chat, whose Open shows it (owner,
	2026-10-26: "toasts when the AI has finished or needs user input. clicking on it should open it"); the chat shown
	tells nothing."""
	page = open_chat(run)
	other = run.request("chat.create", {"wsId": page.evaluate("ied_shell.wsId"), "mode": "ask", "permission": "ask", "title": "Background work"})["chatId"]
	if run.target.kind == "real":
		run.target.queue_model(model_script({"text": "Done in the background.", "chunk": 6}, {"finish": "stop"}), model_script({"text": "Done here.", "chunk": 6}, {"finish": "stop"}))
	run.request("chat.send", {"chatId": other, "text": "Where is the entry point?"})
	toast = ".toast:has-text('Background work')"
	page.wait_for_selector(toast + " .toast-action:has-text('Open')", timeout=30000)
	check("finished" in run.texts(toast)[0], "it says what happened: %s" % run.texts(toast))
	run.shot("toast")
	page.click(toast + " .toast-action")
	page.wait_for_selector(".view[data-ref='chat:%s'] .chat-input:visible" % other, timeout=10000)
	run.shot("opened")
	page.fill(".view[data-ref='chat:%s'] .chat-input" % other, "And the frame count?")
	page.press(".view[data-ref='chat:%s'] .chat-input" % other, "Enter")
	page.wait_for_selector(".view[data-ref='chat:%s'] .chat-turn:nth-child(2) .chat-foot:has-text('Finished')" % other, timeout=30000)
	time.sleep(0.5)
	check(page.query_selector(toast) is None, "the chat shown tells nothing")


@scenario(viewports=("desktop", "phone"))
def chat_composer_chips_and_plain_paste(run):
	"""@-mentions in the composer show as chips, a folder's apart from a file's (owner: "better styling for files using
	@some/path/file.txt or @some/folder"), and text pasted from a formatted page goes in plain (owner: "if i copy and past
	formated text into the chat box it should remove the formating")."""
	page = open_chat(run)
	page.click(".chat-input")
	page.keyboard.type("Look at @src/mai")
	page.wait_for_selector(".chat-mention-list:not([hidden]) .chat-mention-row.on:has-text('@src/main.c')", timeout=10000)
	page.keyboard.press("Enter")
	page.keyboard.type("and @sr")
	folder = "[...document.querySelectorAll('.chat-mention-row')].find((row) => row.offsetParent && row.textContent.trim() === '@src/')"
	page.wait_for_function("() => !!" + folder, timeout=10000)
	page.evaluate("() => " + folder + ".click()")
	marks = page.eval_on_selector_all(".chat-input-marks .chat-mark", "els => els.filter(e => e.offsetParent).map(e => [e.dataset.kind, e.textContent])")
	check(marks == [["file", "@src/main.c"], ["folder", "@src/"]], "a chip for each, a folder's apart: %s" % marks)
	page.evaluate("""() => {
		const input = document.querySelector('.chat-input');
		const data = new DataTransfer();
		data.setData('text/html', '<p style="color:red"><b>Bold</b>&nbsp;and <i>italic</i></p>');
		data.setData('text/plain', 'Bold\\u00a0and italic\\r\\n\\tindented\\u200b');
		input.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
	}""")
	value = page.input_value(".chat-input")
	check(value.endswith("Bold and italic\n\tindented"), "pasted as plain text: %r" % value)
	run.shot("chips")


def noise_png(width, height):
	"""A gray PNG of random noise: large, and slow to load and decode, as a page's screenshot is."""
	def chunk(kind, data):
		return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
	rows = b"".join(b"\x00" + os.urandom(width) for _ in range(height))
	return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def transcript_gap(page):
	"""How far the shown chat's transcript is from its end, in pixels."""
	return page.evaluate("(() => { const s = [...document.querySelectorAll('.chat-transcript')].find((e) => e.offsetParent); return s.scrollHeight - s.scrollTop - s.clientHeight; })()")


@scenario(viewports=("desktop", "phone"))
def chat_follows_its_end_past_images(run):
	"""Tool results that show images, and a reply streaming after them, keep the transcript at its end; only the owner's
	wheel up stops it following (owner, 2026-10-23: "no tool calls should stop the auto scroll only the user scrolling
	up can")."""
	page = open_chat(run)
	images = 1
	if run.target.kind == "real":
		images = 5
		os.makedirs(os.path.join(run.target.workspace, "shots"), exist_ok=True)
		views = []
		for i in range(images):
			name = "shots/%s-%d.png" % (run.viewport, i)
			with open(os.path.join(run.target.workspace, name), "wb") as f:
				f.write(noise_png(600, 900))
			views.append(model_script({"text": "Looking at the page. " * 20, "chunk": 4, "delayMs": 200}, {"toolCall": {"name": "image_view", "arguments": {"path": name}}}, {"finish": "tool_calls"}))
		run.target.queue_model(*views, model_script({"text": "word " * 3000, "chunk": 5, "delayMs": 300}, {"finish": "stop"}))
	send(page, "show me the screen")
	try:
		page.wait_for_function("(n) => [...document.querySelectorAll('.chat-turn:last-child .chat-tool-images img')].filter((i) => i.complete && i.naturalHeight > 0).length >= n", arg=images, timeout=30000)
		if run.target.kind == "real":
			page.wait_for_function("(document.querySelector('.chat-turn:last-child .chat-seg[data-type=text]:last-child .chat-text') || {textContent: ''}).textContent.length > 600", timeout=30000)
		else:
			page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)
		time.sleep(0.3)
		check(transcript_gap(page) <= 2, "at the end past the images: %d px from it" % transcript_gap(page))
		run.shot("following")
		if run.target.kind != "real" or run.phone:
			return
		box = page.locator(".chat-transcript:visible").bounding_box()
		page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
		page.mouse.wheel(0, -500)
		time.sleep(0.5)
		top = page.evaluate("[...document.querySelectorAll('.chat-transcript')].find((e) => e.offsetParent).scrollTop")
		time.sleep(1.0)
		check(not page.is_visible(".chat-turn:last-child .chat-foot:has-text('Finished')"), "the reply still streams")
		now = page.evaluate("[...document.querySelectorAll('.chat-transcript')].find((e) => e.offsetParent).scrollTop")
		check(now == top and transcript_gap(page) > 100, "scrolled up by the owner's wheel, it stays there: %d then %d" % (top, now))
		run.shot("scrolled-up")
	finally:
		if run.target.kind == "real":
			run.request("chat.stop", {"chatId": run.chat_id})
			page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Stopped'), .chat-turn:last-child .chat-foot:has-text('Finished')", timeout=20000)


PIXEL_PNG = bytes.fromhex(
	"89504e470d0a1a0a0000000d494844520000001000000010080200000090916836000001964944415478da15d151154421084551231881"
	"084630021188608413c1084620021188400422cc1bbfd9accb758cc11cc8600df640073638030677f0063e88410e6ad083312673229335"
	"d9139dd8e44c98dcc99bf8242639a949cf0f08531061095b50c18423205ce1092e849042092d1f58cc852cd6622f74618bb36071176fe1"
	"8b58e4a216bd3eb0991bd9accddee8c63667c3e66edec637b1c94d6d7a7f40998a284bd98a2aa61c05e52a4f712594544a69fd80310d31"
	"96b10d35cc3806c6359ee146186994d1f681c33cc8611df6410f7638070ef7f00e7e88431eead0e703ff02bf4abe23bfd85f906ff537fc"
	"7f171e38042414f4f73de3322f7259977dd18b5dcefd8fdfcbbbf8252e79a94bdf0f3ce6431eebb11ffab0c779ffe5f7f11efe88473eea"
	"d1ef03ce74c459ce76d431e7f83fca759ee34e38e994d3fe81600612ac60071a5870e21ffc062ff020820c2ae8f84032134956b2134d2c"
	"39f93ff3262ff124924c2ae9fc40310b2956b10b2dac38f52fe516aff0228a2caae8fa40331b6956b31b6dac39fdaff036aff1269a6caa"
	"e9e607880270100b735fc00000000049454e44ae426082")


@scenario(viewports=("desktop", "phone"))
def chat_mentions_and_attachments(run):
	"""@ in the composer lists the workspace's files and more (docs/04 "Attachments and @-mentions"): Enter writes the
	mention; a picture attached shows as a chip; the sent message shows both under its text, and the model was given
	the file's text and the picture."""
	page = open_chat(run)
	if run.target.kind == "real":
		run.target.queue_model(model_script({"text": "I read src/main.c and looked at the picture.", "chunk": 6}, {"finish": "stop"}))
	page.click(".chat-input")
	page.keyboard.type("Look at @src/mai")
	page.wait_for_selector(".chat-mention-list:not([hidden]) .chat-mention-row.on:has-text('@src/main.c')", timeout=10000)
	run.shot("mention-list")
	page.keyboard.press("Enter")
	check(page.input_value(".chat-input") == "Look at @src/main.c ", "the mention is written: %r" % page.input_value(".chat-input"))
	check(page.is_hidden(".chat-mention-list"), "the list closes")
	page.set_input_files(".chat-composer input[type=file]", files=[{"name": "shot.png", "mimeType": "image/png", "buffer": PIXEL_PNG}])
	page.wait_for_selector(".chat-attached .chat-attach:not(.uploading) img", timeout=10000)
	page.keyboard.type("and this picture")
	run.shot("composer")
	page.keyboard.press("Enter")
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)
	chips = run.texts(".chat-turn:last-child .chat-chips .chat-chip")
	check(len(chips) == 2 and "@src/main.c" in chips[0] and "shot.png" in chips[1], "the message shows what it named and carried: %s" % chips)
	page.wait_for_function("(() => { const i = document.querySelector('.chat-turn:last-child .chat-chip.image img'); return i && i.complete && i.naturalWidth === 16; })()", timeout=10000)
	check(page.is_hidden(".chat-attached"), "the composer's chips are gone once sent")
	if run.target.kind == "real":
		user = [m for m in run.target.model_requests()[-1]["body"]["messages"] if m["role"] == "user"][0]
		parts = user["content"] if isinstance(user["content"], list) else [{"type": "text", "text": user["content"]}]
		check('<mention label="@src/main.c" kind="file">' in parts[0]["text"] and "int main" in parts[0]["text"], "the model got the file's text")
	run.shot("sent")


# ---------------------------------------------------------------------------------------------------------------
# Settings (docs/07 "The settings window as built")

def open_settings(run, page):
	if run.phone:
		page.evaluate("ied_shell.commands.run('shell.settings')")
	else:
		page.click(".sidebar button[aria-label='Manage']")
		page.click(".menu .menu-item:has-text('Settings')")
	page.wait_for_selector(".settings-window .set-node")


@scenario(viewports=("desktop", "phone"))
def settings_window(run):
	page = run.open()
	open_settings(run, page)
	page.click(".set-node[data-page='page:AI']")
	field = ".set-row[data-key='ai.maxSteps'] input"
	page.fill(field, "120")
	page.press(field, "Enter")
	page.wait_for_selector(".set-row[data-key='ai.maxSteps'] .set-source.set:has-text('User')")
	page.fill(field, "-1")
	page.press(field, "Enter")
	run.wait_text(".set-row[data-key='ai.maxSteps'] .set-message", "less than minimum")
	run.shot("refused")
	page.click(".set-row[data-key='ai.maxSteps'] button:has-text('Reset')")
	page.wait_for_selector(".set-row[data-key='ai.maxSteps'] .set-source:not(.set):has-text('Default')")
	page.fill(".set-search", "clangd")
	page.wait_for_selector(".set-row[data-key='cpp.clangd.path']")
	check(not page.is_visible(".set-row[data-key='ai.maxSteps']"), "search keeps only what matches")
	run.shot("search")


@scenario(viewports=("desktop", "phone"), targets=("real",))
def ai_edit_settings(run):
	"""AI > the three ai.edits.* rows (docs/24 "After an AI edit"): formatting and diagnostics after an AI write, each on
	by default and turned off at the user tier, and the wait refused past its maximum. Reset then works at once: the
	refused value's field no longer sends it again when it loses focus, which redrew the rows under the click."""
	page = run.open()
	open_settings(run, page)
	page.fill(".set-search", "ai.edits")
	for key in ("ai.edits.formatOnWrite", "ai.edits.diagnosticsOnWrite", "ai.edits.diagnosticsWaitMs"):
		page.wait_for_selector(".set-row[data-key='%s']" % key)
	check(page.is_checked(".set-row[data-key='ai.edits.formatOnWrite'] input[type='checkbox']"), "formatting is on by default")
	run.shot("rows")
	page.click(".set-row[data-key='ai.edits.formatOnWrite'] input[type='checkbox']")
	page.wait_for_selector(".set-row[data-key='ai.edits.formatOnWrite'] .set-source.set:has-text('User')")
	field = ".set-row[data-key='ai.edits.diagnosticsWaitMs'] input"
	page.fill(field, "20000")
	page.press(field, "Enter")
	run.wait_text(".set-row[data-key='ai.edits.diagnosticsWaitMs'] .set-message", "greater than maximum")
	run.shot("changed")
	page.click(".set-row[data-key='ai.edits.formatOnWrite'] button:has-text('Reset')")
	page.wait_for_selector(".set-row[data-key='ai.edits.formatOnWrite'] .set-source:not(.set):has-text('Default')")


@scenario(viewports=("desktop", "phone"), targets=("real",))
def developer_settings_page(run):
	"""Environment > Developer (docs/28): the setting drawn as every row, the checkout the server is built from, and
	Rebuild; a browser is offered no relaunch. Nothing is built: Rebuild would install this checkout."""
	page = run.open()
	open_settings(run, page)
	page.click(".set-node[data-page='custom:ied.developer']")
	page.wait_for_selector(".set-custom[data-page='custom:ied.developer'] .set-row[data-key='developer.enabled']")
	run.wait_text(".dev-rows", "Source checkout")
	run.wait_text(".dev-rows", "HEAD ")
	check(page.is_visible(".dev-actions button:has-text('Rebuild')"), "a checkout can be rebuilt")
	check(not page.is_visible(".dev-actions button:has-text('Rebuild and relaunch')"), "a browser cannot relaunch")
	run.shot("developer")


@scenario(viewports=("desktop", "phone"), targets=("real",))
def web_search_settings_page(run):
	"""Web > Search (docs/29): SearXNG's and Tor's state from their topics, the engines with SearXNG's categories, Test
	engines, and the window's own rows for the other keys; Web > Tor's generic rows. Nothing is searched: that needs the
	network and Tor."""
	page = run.open()
	open_settings(run, page)
	page.click(".set-node[data-page='custom:ied.websearch.search']")
	pane = ".set-custom[data-page='custom:ied.websearch.search']"
	run.wait_text(pane + " .ws-state", "next search starts it")
	check(page.locator(pane + " .ws-engine").count() == 7, "the default engines")
	if not run.phone:
		page.wait_for_selector(pane + " .ws-engine[data-engine='wikipedia'] .ws-engine-cats:has-text('general')")
	check(page.is_visible(pane + " button:has-text('Test engines')"), "engines can be tested")
	page.wait_for_selector(pane + " .set-row[data-key='websearch.useTor'] input[type='checkbox']")
	check(not page.is_visible(pane + " .set-row[data-key='websearch.engines']"), "the engines are drawn by the page, not as a row")
	run.shot("search")
	page.click(".set-node[data-page='page:Web/Tor']")
	page.wait_for_selector(".set-row[data-key='tor.exitCountries']")
	run.shot("tor")


@scenario(viewports=("desktop",))
def model_settings(run):
	page = run.open()
	open_settings(run, page)
	page.click(".set-node[data-page='custom:ied.chat.models']")
	page.click(".set-bar button:has-text('Add model')")
	endpoint = run.target.model_url + "/v1" if run.target.kind == "real" else "http://127.0.0.1:8080/v1"
	page.fill(".set-model.editing input[aria-label='Name']", "local-test")
	page.fill(".set-model.editing input[aria-label='Endpoint']", endpoint)
	page.fill(".set-model.editing input[aria-label='Model id']", "fake-model")
	page.click(".set-model.editing button:has-text('Test connection')")
	page.wait_for_selector(".set-model.editing .set-probe.ok", timeout=15000)
	run.shot("tested")
	page.click(".set-model.editing button:has-text('Save')")
	page.wait_for_selector(".set-model[data-model='local-test']:not(.editing)")
	# A chat's Default (no Model Groups any more, owner 2026-11-11): ai.defaultModel on AI > Defaults.
	check(page.query_selector(".set-node[data-page='custom:ied.chat.groups']") is None, "no Model Groups page")
	page.click(".set-node[data-page='custom:ied.chat.defaults']")
	page.select_option(".set-default[data-use='default'] select[data-key='ai.defaultModel']", "local-test")
	page.wait_for_selector(".set-default[data-use='default'] .set-default-reset")
	values = run.request("settings.get", {"wsId": page.evaluate("ied_shell.wsId")})["values"]
	check(values["ai.defaultModel"]["value"] == "local-test", "written to the User tier: %s" % values["ai.defaultModel"])
	run.shot("default-model")
	run.request("settings.reset", {"tier": "app", "key": "ai.defaultModel"})


@scenario(viewports=("desktop", "phone"), targets=("mock",))
def ai_defaults_by_use(run):
	"""Defaults by use (owner, 2026-11-11: "we should be able to set a default model/effort for things like the chat,
	planning board, inline chat, etc. when a model is set to default effort ... it should say what that default is"): a
	chat with no effort of its own says the model's own (Opus 5.5: Medium) on its Model button and slider; Settings > AI >
	Defaults lists the default chain and each use with its model and effort, the model's own effort named; a use's
	effort chosen there is what the button then says. The server's side is a server check (test_chat, test_claude)."""
	page = open_chat(run)
	claude = {"claude-opus": {"provider": "claude-code", "model": "opus"}, "claude-fable": {"provider": "claude-code", "model": "fable"}}
	run.request("settings.set", {"tier": "app", "key": "ai.models", "value": dict(claude, **{"mock-model@local": {"endpoint": "http://127.0.0.1:8080/v1"}})})
	run.request("settings.set", {"tier": "app", "key": "ai.defaultModel", "value": "claude-opus"})
	try:
		run.reload()
		show_chat(run)
		run.wait_text(".chat-selectors .chat-model-dd .chat-dd-effort", "Medium (default)")
		# The model it runs on by name, never "Default" (owner, 2026-11-12: "dont list "default, default" for the model").
		check(run.texts(".chat-selectors .chat-model-dd > span:first-child") == ["Opus 5.5"], "the button names the model: %r" % run.texts(".chat-selectors .chat-model-dd > span:first-child"))
		page.click(".chat-selectors .chat-model-dd")
		run.wait_text(".chat-picker .chat-effort-value", "Default (Medium, Opus 5.5's own)")
		check(run.texts(".chat-picker .chat-effort-tick")[0] == "DefaultMed", "the first tick names it: %r" % run.texts(".chat-picker .chat-effort-tick")[:2])
		run.shot("model-own")
		page.keyboard.press("Escape")
		open_settings(run, page)
		page.click(".set-node[data-page='custom:ied.chat.defaults']")
		page.wait_for_selector(".set-default[data-use='board']")
		uses = page.eval_on_selector_all(".set-default", "rows => rows.map(r => r.dataset.use)")
		check(uses[:2] == ["default", "chat"] and "board" in uses and "profiler" in uses and "agent" not in uses, "the default chain, then every use - none for the chats the AI starts: %r" % uses)
		run.wait_text(".set-default[data-use='chat'] select[data-key='ai.chats.effort'] option", "The model's own (Medium)")
		page.select_option(".set-default[data-use='chat'] select[data-key='ai.chats.effort']", "high")
		page.wait_for_selector(".set-default[data-use='chat'] .set-default-reset")
		values = run.request("settings.get", {"wsId": page.evaluate("ied_shell.wsId")})["values"]
		check(values["ai.chats.effort"] == {"value": "high", "source": "app"}, "written to the User tier: %s" % values["ai.chats.effort"])
		if not run.phone:
			# Model and Effort in two columns that line up in a card and from card to card, a Reset on its choice's
			# name line or not (owner, 2026-11-16: the Reset under one select pushed the other out of line).
			fields = page.eval_on_selector_all(".set-default .set-default-field select", "els => els.map(e => [e.dataset.key, Math.round(e.getBoundingClientRect().left), Math.round(e.getBoundingClientRect().top)])")
			columns = {}
			for key, left, _ in fields:
				columns.setdefault("effort" if key.endswith("effort") else "model", set()).add(left)
			check(sorted(columns) == ["effort", "model"] and all(len(lefts) == 1 for lefts in columns.values()), "one column for Model, one for Effort: %r" % fields)
			tops = dict((key, top) for key, _, top in fields)
			check(tops["ai.chats.model"] == tops["ai.chats.effort"] and tops["board.ai.model"] == tops["board.ai.effort"], "a card's selects on one line: %r" % tops)
		run.shot("defaults")
		page.click(".settings-overlay-close")
		run.wait_text(".chat-selectors .chat-model-dd .chat-dd-effort", "High (Chats)")
		run.shot("use-effort")
		# A board's chat: its Model menu's Default is the Planning board's default model (owner, 2026-11-16: it said the
		# Chats' one, the summary having dropped what the chat is for).
		run.request("settings.set", {"tier": "app", "key": "board.ai.model", "value": "claude-fable"})
		run.request("chat.set", {"chatId": run.chat_id, "use": "board"})
		run.wait_text(".chat-selectors .chat-model-dd > span:first-child", "Fable 5.2")
		page.click(".chat-selectors .chat-model-dd")
		run.wait_text(".chat-picker .chat-picker-row.grp .sub", "Fable 5.2, Planning board's default")
		run.shot("board-default")
		page.keyboard.press("Escape")
		run.request("chat.set", {"chatId": run.chat_id, "use": "chat"})
		if not run.phone:
			# A chat not sent yet has no snapshot: it names what it will start on from the Chats use's settings.
			run.request("settings.set", {"tier": "app", "key": "ai.chats.model", "value": "claude-fable"})
			page.click(".dock-host:not([hidden]) .tabs-new")
			draft = ".view[data-ref='chat:new'] .chat-selectors .chat-model-dd"
			run.wait_text(draft + " > span:first-child", "Fable 5.2")
			run.wait_text(draft + " .chat-dd-effort", "High (Chats)")
			run.shot("new-chat")
	finally:
		for key in ("ai.models", "ai.defaultModel", "ai.chats.model", "ai.chats.effort", "board.ai.model"):
			run.request("settings.reset", {"tier": "app", "key": key})


@scenario(viewports=("desktop", "phone"), targets=("real",))
def chat_privacy(run):
	"""A chat's privacy (docs/04 "Three settings, each its own"; owner, 2026-11-19: "privacy settings for a project and
	individual chats ... each setting its own"): the composer's Privacy menu turns each of no cloud models, hidden from
	other chats and no web on or off by itself; a chat with no cloud models has its cloud models greyed in the Model menu;
	what the solution turns on (ai.privacy.*) shows checked, greyed and "solution"; the Chats list marks a chat with a
	privacy of its own. What each setting does is a server check (test_chat_privacy)."""
	page = open_chat(run)
	ws_id = page.evaluate("ied_shell.wsId")
	fake = {"endpoint": run.target.model_url + "/v1", "watchdog": {"prefillRate": 1000000}}
	run.request("settings.set", {"tier": "app", "key": "ai.models", "value": {"fake": fake, "cloudy": dict(fake, privacy="cloud")}})
	button = ".view[data-ref='chat:%s'] .chat-selectors .chat-privacy-dd" % run.chat_id
	try:
		run.wait_text(button + " > span", "None")
		page.click(button)
		page.wait_for_selector(".menu-item")
		check(run.texts(".menu-item .label") == ["No cloud models", "Hidden from other chats", "No web"], "a row per setting: %r" % run.texts(".menu-item .label"))
		run.shot("menu")
		page.click(".menu-item:has-text('No cloud models')")
		run.wait_text(button + " > span", "Local only")
		check(page.query_selector(button + " .ci") is not None, "a lock while one is on")
		run.shot("button")
		summary = [c for c in run.request("chat.list", {"wsId": ws_id})["chats"] if c["chatId"] == run.chat_id][0]
		check(summary["privacy"] == {"noCloudModels": True}, "the chat's own: %r" % summary["privacy"])
		page.click(".view[data-ref='chat:%s'] .chat-selectors .chat-model-dd" % run.chat_id)
		page.wait_for_selector(".chat-picker")
		greyed = page.eval_on_selector_all(".chat-picker-row:disabled .name", "els => els.map(e => e.textContent)")
		check(greyed == ["cloudy"], "the cloud model is greyed: %r" % greyed)
		run.wait_text(".chat-picker-row:disabled .meta", "cloud: not for this chat")
		run.shot("models")
		page.keyboard.press("Escape")
		page.wait_for_selector(".chat-picker", state="detached")
		# The solution's setting: checked, greyed and said to be the solution's; the chat's own stays as it was.
		run.request("settings.set", {"tier": "solution", "wsId": ws_id, "key": "ai.privacy.noWeb", "value": True})
		run.wait_text(button + " > span", "Local only, No web")
		page.click(button)
		page.wait_for_selector(".menu-item")
		forced = page.eval_on_selector_all(".menu-item.dis", "els => els.map(e => e.textContent.trim())")
		check(forced == ["No websolution"], "the solution's row is greyed: %r" % forced)
		run.shot("solution")
		page.keyboard.press("Escape")
		if not run.phone:
			check(page.query_selector(".chats-row[data-chat='%s'] .chats-private" % run.chat_id) is not None, "the Chats list marks it")
			run.shot("list")
	finally:
		run.request("settings.reset", {"tier": "solution", "wsId": ws_id, "key": "ai.privacy.noWeb"})
		run.request("chat.set", {"chatId": run.chat_id, "privacy": {}})
		run.request("settings.reset", {"tier": "app", "key": "ai.models"})


@scenario(viewports=("desktop", "phone"), targets=("mock",))
def claude_model_versions(run):
	"""The Claude models the CLI offers (docs/04 "The Claude models"; owner, 2026-11-11: "kept up to date with the latest
	models without needing to do so manually while still having access to the old claude models"): a family's profile is
	labelled by the model it runs now (claude-fable: Fable 5.2, the fable alias still at 5.1); Claude > Versions in the
	Model menu holds every version the CLI offers, one picked keeps the chat on it; Settings > AI > Models says how they
	stay current. The server's side is a server check (test_claude)."""
	page = open_chat(run)
	claude = {"claude-opus": {"provider": "claude-code", "model": "opus"}, "claude-fable": {"provider": "claude-code", "model": "fable"}}
	run.request("settings.set", {"tier": "app", "key": "ai.models", "value": dict(claude, **{"mock-model@local": {"endpoint": "http://127.0.0.1:8080/v1"}})})
	try:
		run.reload()
		show_chat(run)
		page.click(".chat-selectors .chat-model-dd")
		picker = ".chat-picker" + (".sheet" if run.phone else "")
		page.wait_for_selector(picker + " .chat-picker-row.fam.sub")
		claude_rows = run.texts(".chat-picker .chat-picker-family:not(.sub) > .chat-picker-row:not(.fam) .name")
		check(claude_rows[:2] == ["Opus 5.5", "Fable 5.2"], "each family by the model it runs now: %r" % claude_rows)
		check(page.get_attribute(".chat-picker .chat-picker-row.fam.sub", "aria-expanded") == "false", "Versions folded")
		page.click(".chat-picker .chat-picker-row.fam.sub")
		versions = run.texts(".chat-picker .chat-picker-family.sub .chat-picker-row .name")
		check(versions == ["Fable 5.2", "Haiku 4.5", "Opus 4.8", "Opus 4.6"], "every version the CLI offers: %r" % versions)
		run.shot("versions")
		page.click(".chat-picker .chat-picker-family.sub .chat-picker-row:has-text('Opus 4.8')")
		run.wait_text(".chat-selectors .chat-model-dd", "Opus 4.8")
		page.click(".chat-selectors .chat-model-dd")
		page.wait_for_selector(picker + " .chat-picker-family.sub:not([hidden]) .chat-picker-row.on:has-text('Opus 4.8')")
		check(run.texts(".chat-picker .chat-effort-tick") == ["DefaultHigh", "Low", "Med", "High", "XHigh", "Max"], "Opus 4.8's levels, its own (High) named: %r" % run.texts(".chat-picker .chat-effort-tick"))
		page.click(".chat-picker .chat-picker-family.sub .chat-picker-row:has-text('Haiku 4.5')")
		run.wait_text(".chat-selectors .chat-model-dd", "Haiku 4.5")
		page.click(".chat-selectors .chat-model-dd")
		run.wait_text(".chat-picker .chat-picker-effort", "takes no effort level")
		run.shot("no-effort")
		page.keyboard.press("Escape")
		open_settings(run, page)
		page.click(".set-node[data-page='custom:ied.chat.models']")
		run.wait_text(".set-claude-models .set-model[data-model='claude-fable'] .set-model-facts", "the newest Fable")
		facts = run.texts(".set-claude-models .set-model[data-model='claude-fable'] .set-model-facts span")
		check(facts[:2] == ["runs the newest Fable: Fable 5.2 (claude-fable-5-2)", "Claude Code's fable alias is still Fable 5.1"], "what the fable family runs: %r" % facts)
		check(page.query_selector(".set-claude-models .set-model[data-model='mock-model@local']") is None, "a model server is not among Claude's")
		page.click(".set-claude-versions > summary")
		page.wait_for_selector(".set-claude-version[data-model='claude-haiku-4-5-20251001']")
		check(run.texts(".set-claude-version[data-model='claude-haiku-4-5-20251001'] .muted")[-1] == "no effort levels", "Haiku 4.5 takes none")
		run.shot("settings")
	finally:
		run.request("settings.reset", {"tier": "app", "key": "ai.models"})


FAKE_MCP = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools", "fake-mcp", "fake_mcp.py")
FAKE_CA = os.path.join(os.path.dirname(FAKE_MCP), "tls", "ca.pem")


@scenario(viewports=("desktop", "phone"), targets=("real",))
def mcp_settings_page(run):
	"""Settings > AI > MCP Servers (docs/04 "MCP"): Add server with a command, Test before Save, Save to the User tier,
	then the server's card: Start, its tools, Stop. Against tools/fake-mcp."""
	import sys
	page = run.open()
	run.request("ws.setTrust", {"wsId": page.evaluate("ied_shell.wsId"), "trusted": True})
	open_settings(run, page)
	page.click(".set-node[data-page='custom:ied.mcp.servers']")
	pane = ".set-custom[data-page='custom:ied.mcp.servers']"
	page.wait_for_selector(pane + " button[data-act='add']")
	page.click(pane + " button[data-act='add']")
	form = pane + " .mcp-server.editing"
	page.fill(form + " input[aria-label='Name']", "fake")
	page.fill(form + " input[aria-label='Command']", sys.executable)
	page.fill(form + " input[aria-label='Arguments']", "-I \"%s\"" % FAKE_MCP.replace("\\", "/"))
	check(not page.is_visible(form + " input[aria-label='URL']"), "a command's fields, not a URL's")
	page.click(form + " button[data-act='try']")
	page.wait_for_selector(form + " .mcp-test .mcp-line.mcp-ok", timeout=20000)
	run.wait_text(form + " .mcp-test", "10 tools")
	run.shot("tested")
	page.click(form + " button[data-act='save']")
	card = pane + " .mcp-server[data-server='fake']:not(.editing)"
	page.wait_for_selector(card)
	deadline = time.time() + 10
	while True:
		servers = run.request("settings.get", {})["values"]["mcp.servers"]["value"]
		if "fake" in servers or time.time() > deadline:
			break
		time.sleep(0.1)
	check(servers.get("fake", {}).get("command") == sys.executable and servers["fake"]["args"][-1].endswith("fake_mcp.py"), "written to the User tier: %s" % servers)
	page.click(card + " button[data-act='start']")
	page.wait_for_selector(pane + " .mcp-server[data-server='fake'][data-state='running']", timeout=20000)
	run.wait_text(card + " .mcp-line", "Running: fake-mcp 1.2.3")
	page.click(card + " .mcp-tools summary")
	page.wait_for_selector(card + " .mcp-tool[data-tool='echo'] .mcp-tool-name:has-text('mcp_fake_echo')")
	run.shot("running")
	page.click(card + " button[data-act='stop']")
	page.wait_for_selector(pane + " .mcp-server[data-server='fake'][data-state='stopped']", timeout=20000)
	run.wait_text(card + " .mcp-line", "stay offered")
	run.shot("stopped")
	run.request("settings.set", {"tier": "app", "key": "mcp.servers", "value": {}})


@scenario(viewports=("desktop", "phone"), targets=("real",))
def mcp_settings_https(run):
	"""An https MCP server in Settings > AI > MCP Servers (docs/04 "MCP"): its URL alone is refused with why (the test
	CA is no root Windows trusts), then Test with the CA file passes and Save writes caFile. Against tools/fake-mcp
	served over TLS (--tls)."""
	import subprocess
	import sys
	served = subprocess.Popen([sys.executable, "-I", FAKE_MCP, "--http", "0", "--tls"], stdout=subprocess.PIPE, text=True)
	try:
		url = served.stdout.readline().split()[1]
		page = run.open()
		run.request("ws.setTrust", {"wsId": page.evaluate("ied_shell.wsId"), "trusted": True})
		open_settings(run, page)
		page.click(".set-node[data-page='custom:ied.mcp.servers']")
		pane = ".set-custom[data-page='custom:ied.mcp.servers']"
		page.wait_for_selector(pane + " button[data-act='add']")
		page.click(pane + " button[data-act='add']")
		form = pane + " .mcp-server.editing"
		page.fill(form + " input[aria-label='Name']", "secure")
		page.select_option(form + " select[aria-label='Kind']", "url")
		check(page.is_visible(form + " input[aria-label='CA file']") and not page.is_visible(form + " input[aria-label='Command']"), "a URL's fields, with its CA file")
		page.fill(form + " input[aria-label='URL']", url)
		page.click(form + " button[data-act='try']")
		page.wait_for_selector(form + " .mcp-test .mcp-line.mcp-bad", timeout=20000)
		run.wait_text(form + " .mcp-test", "not issued by an authority this machine trusts")
		run.shot("untrusted")
		page.fill(form + " input[aria-label='CA file']", FAKE_CA.replace("\\", "/"))
		page.click(form + " button[data-act='try']")
		page.wait_for_selector(form + " .mcp-test .mcp-line.mcp-ok", timeout=20000)
		run.wait_text(form + " .mcp-test", "10 tools")
		run.shot("trusted")
		page.click(form + " button[data-act='save']")
		page.wait_for_selector(pane + " .mcp-server[data-server='secure']:not(.editing)")
		deadline = time.time() + 10
		while True:
			servers = run.request("settings.get", {})["values"]["mcp.servers"]["value"]
			if "secure" in servers or time.time() > deadline:
				break
			time.sleep(0.1)
		check(servers.get("secure", {}) == {"url": url, "caFile": FAKE_CA.replace("\\", "/")}, "written to the User tier: %s" % servers)
		run.shot("saved")
	finally:
		run.request("settings.set", {"tier": "app", "key": "mcp.servers", "value": {}})
		served.kill()
		served.wait(10)
		served.stdout.close()


@scenario(viewports=("desktop", "phone"), targets=("real",))
def mcp_resource_mention(run):
	"""An MCP server's resources in the composer's @ list (docs/04 "MCP" Resources): picked like a file, read with
	resources/read when the turn starts, shown as a chip under the sent message. Against tools/fake-mcp."""
	import sys
	page = open_chat(run)
	ws_id = page.evaluate("ied_shell.wsId")
	run.request("ws.setTrust", {"wsId": ws_id, "trusted": True})
	run.request("settings.set", {"tier": "app", "key": "mcp.servers", "value": {"fake": {"command": sys.executable, "args": ["-I", FAKE_MCP], "permission": "auto"}}})
	deadline = time.time() + 20
	while not run.request("mcp.resources", {"wsId": ws_id})["resources"] and time.time() < deadline:
		time.sleep(0.2)
	run.target.queue_model(model_script({"text": "The note says to ship it.", "chunk": 6}, {"finish": "stop"}))
	page.click(".chat-input")
	page.keyboard.type("What does @mcp:fake/fi")
	page.wait_for_selector(".chat-mention-list:not([hidden]) .chat-mention-row.on:has-text('@mcp:fake/first-note')", timeout=10000)
	run.shot("mention-list")
	page.keyboard.press("Enter")
	check(page.input_value(".chat-input") == "What does @mcp:fake/first-note ", "the mention is written: %r" % page.input_value(".chat-input"))
	page.keyboard.type("say?")
	page.keyboard.press("Enter")
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)
	chips = run.texts(".chat-turn:last-child .chat-chips .chat-chip")
	check(len(chips) == 1 and "@mcp:fake/first-note" in chips[0], "the message shows the resource it named: %s" % chips)
	user = [m for m in run.target.model_requests()[-1]["body"]["messages"] if m["role"] == "user"][0]
	text = user["content"] if isinstance(user["content"], str) else user["content"][0]["text"]
	check('<mention label="@mcp:fake/first-note" kind="mcp">' in text and "ship it" in text, "the model got the resource's text: %r" % text[-300:])
	run.shot("sent")
	run.request("settings.set", {"tier": "app", "key": "mcp.servers", "value": {}})


# ---------------------------------------------------------------------------------------------------------------
# Git (docs/10 "Git", mockup 05): the mock's canned repository; the real server's is the fixture made a repository
# (targets.make_repository).

def open_git(run):
	page = run.open()
	if run.target.kind == "real":
		run.request("ws.setTrust", {"wsId": page.evaluate("ied_shell.wsId"), "trusted": True})
	run.show_activity("ied.git")
	if run.phone:
		page.click(".phone-nav .pn[data-pane='activity:ied.git']")
	page.wait_for_selector(".git-row:not(.local)", timeout=20000)
	return page


@scenario(viewports=("desktop",))
def git_stage_commit_branch_search(run):
	page = open_git(run)
	real = run.target.kind == "real"
	path = "src/e2e-notes.txt" if real else "src/game/player.c"
	if real:
		with open(os.path.join(run.target.workspace, "src", "e2e-notes.txt"), "w", encoding="utf-8") as f:
			f.write("from the e2e run" + chr(10))
	page.wait_for_selector(".git-row.local")
	check("main" in run.texts(".git-row .ref.head") if real else "port/logging" in run.texts(".git-row .ref.head"), "HEAD's branch labels its commit")
	run.shot("graph")
	page.click(".git-row.local")
	row = ".git-changes .git-file[data-path='%s']" % path
	page.hover(row)
	page.click(row + " button[aria-label='Stage %s']" % path)
	page.wait_for_selector(row + " button[aria-label='Unstage %s']" % path, state="attached")
	page.click(row)
	page.wait_for_selector(".git-diff .dl.add")
	run.shot("staged")
	page.fill(".git-message", "e2e: a commit")
	page.click(".git-composer button:has-text('Commit')")
	page.wait_for_selector(".git-row:has-text('e2e: a commit')")
	page.click(".git-row:has-text('e2e: a commit')")
	page.wait_for_selector(".cmeta .subject:has-text('e2e: a commit')")
	page.wait_for_selector(".cfiles .git-file[data-path='%s']" % path)
	page.wait_for_selector(".git-diff .dl")
	run.shot("details")
	page.click(".git-bar button:has-text('Branch')")
	page.fill(".dialog input", "e2e/branch")
	page.press(".dialog input", "Enter")
	page.wait_for_selector(".git-refs .row.sel-dim:has-text('e2e/branch')")
	page.fill(".git-search", "Fixture" if real else "Ring")
	page.wait_for_function("document.querySelectorAll('.git-row').length === 1")
	run.shot("search")
	repo = run.request("git.repos", {"wsId": page.evaluate("ied_shell.wsId")})["repos"][0]["repoId"]
	run.request("git.checkout", {"repoId": repo, "branch": "main" if real else "port/logging"})


@scenario(viewports=("phone",))
def git_on_a_phone(run):
	page = open_git(run)
	run.shot("graph")
	page.click(".git-row:not(.local) >> nth=0")
	page.wait_for_selector(".git-act.detail-open .cmeta .subject")
	run.shot("details")
	page.click(".git-back")
	page.wait_for_selector(".git-row:not(.local)")


# ---------------------------------------------------------------------------------------------------------------
# White space (editor.renderWhitespace, on by default): View White Space (Ctrl+R, Ctrl+W) turns it off in every open
# editor and records it in the User tier.

@scenario(viewports=("desktop",))
def view_white_space(run):
	page = run.open()
	page.click(".tree-row:has-text('README.md')")
	run.wait_text(".monaco-editor .view-lines", "workspace" if run.target.kind == "real" else "fixture", timeout=30000)
	shown = "monaco.editor.getEditors().filter((e) => e.getModel()).map((e) => e.getOption(monaco.editor.EditorOption.renderWhitespace))"
	check(page.evaluate(shown) == ["all"], "white space shows by default: %s" % page.evaluate(shown))
	run.shot("shown")
	page.click(".monaco-editor .view-lines")
	page.keyboard.press("Control+r")
	page.keyboard.press("Control+w")
	page.wait_for_function(shown + ".every((option) => option === 'none')")
	values = run.request("settings.get", {"wsId": page.evaluate("ied_shell.wsId")})["values"]
	check(values["editor.renderWhitespace"] == {"value": "none", "source": "app"}, "recorded in the User tier: %s" % values["editor.renderWhitespace"])
	run.shot("hidden")
	run.request("settings.reset", {"tier": "app", "key": "editor.renderWhitespace"})
	page.wait_for_function(shown + ".every((option) => option === 'all')")


# ---------------------------------------------------------------------------------------------------------------
# Keyboard (docs/15 "The editor's keys", docs/07 "Host settings"): Visual Studio's editor keys, and the owner's own
# shortcuts from Settings > Environment > Keyboard, which win and can take a default away.

def take_lease(page):
	"""Edit Here when another window (an earlier scenario's) holds the document."""
	if page.is_visible(".ed-bar button:has-text('Edit Here')"):
		page.click(".ed-bar button:has-text('Edit Here')")
		page.wait_for_selector(".ed-bar button:has-text('Edit Here')", state="hidden")


def badge(page, name):
	"""The class, label and hue of a file's glyph in the Solution Explorer."""
	return page.evaluate("""(name) => {
		const row = [...document.querySelectorAll('.tree-row')].find((r) => r.querySelector('.name') && r.querySelector('.name').textContent === name);
		const svg = row && row.querySelector('svg.fg');
		return svg ? [svg.getAttribute('class'), svg.querySelector('text') ? svg.querySelector('text').textContent : null, svg.style.getPropertyValue('--fg-hue')] : null;
	}""", name)


def expand(page, name):
	"""Opens a folder of the Solution Explorer (its glyph says whether it is)."""
	row = ".tree-row:has(.name:text-is('%s'))" % name
	page.wait_for_selector(row + " svg.fg")
	if page.query_selector(row + " svg.fg-folder"):
		page.click(row)
	page.wait_for_selector(row + " svg.fg-folder-open")


@scenario(viewports=("desktop", "phone"))
def file_icons_from_plugins(run):
	"""Files, folders and tabs show the icons the language plugins describe (docs/15 "Icons"): a C source "C", its
	header "h", Markdown gray, a picture's own codicon in its hue, folders tan; the shell knows none of them."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	made = ["docs/icons-%s.%s" % (run.viewport, ext) for ext in ("c", "h", "png")]
	for path in made:
		run.request("fs.write", {"wsId": ws, "path": path, "text": ""})
	source, header, picture = (path.split("/")[1] for path in made)
	if run.phone:
		page.evaluate("ied_shell.showView('ied.explorer')")
	page.wait_for_selector(".tree-row:has(.name:text-is('README.md')) svg.fg-file")
	check(badge(page, "README.md")[1:] == ["MD", "var(--hue-gray)"], "Markdown: %s" % badge(page, "README.md"))
	expand(page, "docs")
	page.wait_for_selector(".tree-row:has(.name:text-is('%s')) svg.fg-file" % header)
	check(badge(page, source)[1:] == ["C", "var(--hue-blue)"], "a C source: %s" % badge(page, source))
	check(badge(page, header)[1:] == ["h", "var(--hue-violet)"], "its header: %s" % badge(page, header))
	color = page.evaluate("(name) => [...document.querySelectorAll('.tree-row')].find((r) => r.textContent.includes(name)).querySelector('.ci').style.color", picture)
	check(color == "var(--hue-teal)", "a picture: the plugin's codicon in its hue, %s" % color)
	run.shot("explorer")
	page.dblclick(".tree-row:has(.name:text-is('%s'))" % source)
	page.wait_for_selector(".phone-head svg.fg-file" if run.phone else ".tab:has-text('%s') svg.fg-file text:text-is('C')" % source)
	run.shot("tab")
	for path in made:
		run.request("fs.delete", {"wsId": ws, "path": path})


def line_count(page):
	return page.evaluate("monaco.editor.getEditors().find((e) => e.getModel() && e.getModel().uri.toString().endsWith('README.md')).getModel().getLineCount()")


@scenario(viewports=("desktop",))
def editor_keys_and_keyboard_page(run):
	page = run.open()
	page.click(".tree-row:has-text('README.md')")
	run.wait_text(".monaco-editor .view-lines", "workspace" if run.target.kind == "real" else "fixture", timeout=30000)
	page.click(".monaco-editor .view-lines")
	page.evaluate("ied_shell.commands.run('ied.editor.goTo', { path: 'README.md', line: 0, col: 0 })")
	take_lease(page)
	page.click(".monaco-editor .view-lines")
	before = line_count(page)
	page.keyboard.press("Control+d")
	page.wait_for_function("(n) => monaco.editor.getEditors().some((e) => e.getModel() && e.getModel().getLineCount() === n)", arg=before + 1)
	page.keyboard.press("Control+Shift+l")
	page.wait_for_function("(n) => monaco.editor.getEditors().some((e) => e.getModel() && e.getModel().getLineCount() === n)", arg=before)
	page.keyboard.press("Control+z")
	page.keyboard.press("Control+z")
	page.evaluate("ied_shell.commands.run('shell.keyboardShortcuts')")
	page.wait_for_selector(".kb-row")
	page.fill(".kb-search", "duplicate")
	page.click(".kb-row[data-command='ied.editor.duplicate'] .kb-key[data-chord='ctrl+d'] button")
	page.wait_for_selector(".kb-row[data-command='ied.editor.duplicate'] .kb-key.removed")
	page.click(".kb-row[data-command='ied.editor.duplicate'] button:has-text('Add')")
	page.wait_for_selector(".kb-dialog")
	page.keyboard.press("Control+k")
	page.keyboard.press("Control+d")
	run.wait_text(".kb-dialog .kb-recorded", "Ctrl+K, Ctrl+D")
	check("Edit: Format Document" in page.inner_text(".kb-dialog .kb-clash"), "the dialog names the command that has the key")
	run.shot("record")
	page.keyboard.press("Escape")
	page.wait_for_selector(".kb-dialog", state="detached")
	page.click(".kb-row[data-command='ied.editor.duplicate'] button:has-text('Add')")
	page.keyboard.press("Control+Shift+d")
	page.keyboard.press("Enter")
	page.wait_for_selector(".kb-row[data-command='ied.editor.duplicate'] .kb-key.user[data-chord='ctrl+shift+d']")
	run.shot("changed")
	values = run.request("settings.get", {})["values"]["keyboard.bindings"]["value"]
	check(values == [{"command": "ied.editor.duplicate", "key": "ctrl+d", "remove": True}, {"command": "ied.editor.duplicate", "key": "ctrl+shift+d", "when": "(activeTabKind == 'doc' || embeddedEditorFocus) && !inlineChatFocus"}], "keyboard.bindings: %s" % values)
	# Settings is over the shell (docs/07): closed, the editor is there again.
	page.click(".settings-overlay-close")
	page.wait_for_selector(".settings-overlay", state="detached")
	page.click(".tab:has-text('README.md')")
	take_lease(page)
	page.click(".monaco-editor .view-lines")
	before = line_count(page)
	page.keyboard.press("Control+Shift+d")
	page.wait_for_function("(n) => monaco.editor.getEditors().some((e) => e.getModel() && e.getModel().getLineCount() === n)", arg=before + 1)
	page.keyboard.press("Control+z")
	page.evaluate("ied_shell.commands.run('shell.keyboardShortcuts')")
	page.fill(".kb-search", "duplicate")
	page.click(".kb-row[data-command='ied.editor.duplicate'] button:has-text('Reset')")
	page.wait_for_function("ied_shell.keybindings.labelFor('ied.editor.duplicate') === 'Ctrl+D'")


# ---------------------------------------------------------------------------------------------------------------
# The browser (docs/27)

BROWSER_DEMO = """<!doctype html>
<html><head><title>E2E page</title></head>
<body style="margin:0;font:16px sans-serif">
<input id="field" aria-label="Field" style="position:absolute;left:20px;top:60px;width:200px;height:30px">
<button id="go" style="position:absolute;left:20px;top:120px;width:120px;height:40px" onclick="document.title = 'Went ' + document.getElementById('field').value">Go</button>
<script>
	document.getElementById('field').addEventListener('keydown', (e) => { if (e.key === 'Enter') document.title = 'Got ' + e.target.value; });
	console.error('e2e boom');
</script>
</body></html>
"""


@scenario(viewports=("desktop", "phone"), targets=("real",))
def browser_tab(run):
	"""A web page that lives on the server, in a Browser tab (docs/27): View in Browser shows a workspace file, a click and
	typed keys reach the page, its console lists the page's error, and what the AI does in the page is drawn over it."""
	site = os.path.join(run.target.workspace, "site")
	os.makedirs(site, exist_ok=True)
	with open(os.path.join(site, "demo.html"), "w", encoding="utf-8") as f:
		f.write(BROWSER_DEMO)
	page = run.open()
	page.evaluate("() => ied_shell.commands.run('ied.browser.openFile', { path: 'site/demo.html' })")
	page.wait_for_selector(".browser-view .browser-frame:not([hidden])", timeout=30000)
	titles = ".phone-head" if run.phone else ".tab .name"
	run.wait_text(titles, "E2E page", timeout=30000)
	frame = page.query_selector(".browser-frame").bounding_box()
	page.mouse.click(frame["x"] + 60, frame["y"] + 75)
	page.keyboard.type("hello")
	page.keyboard.press("Enter")
	run.wait_text(titles, "Got hello", timeout=20000)
	run.shot("typed")
	page.click(".browser-toolbar button[aria-label='Console']")
	run.wait_text(".browser-console-list", "e2e boom", timeout=20000)
	run.shot("console")
	ws = page.evaluate("() => ied_shell.wsId")
	tab = page.evaluate("() => ied_shell.context.get('activeTab')") or ""
	pages = run.request("browser.pages", {"wsId": ws})["pages"]
	demo = [p["pageId"] for p in pages if "browser:" + p["pageId"] == tab and p["url"].endswith("/site/demo.html")]
	check(len(demo) == 1, "the tab's page (%s) is the workspace's: %s" % (tab, pages))
	tree = run.request("plugins.call", {"name": "browser.snapshot", "args": {"wsId": ws, "args": {"page": demo[0]}}})["result"]["text"]
	go = [line for line in tree.splitlines() if 'button "Go"' in line]
	check(go and "[ref=" in go[0], "the snapshot names the button with a ref: %s" % tree)
	ref = go[0].split("[ref=")[1].rstrip("]")
	run.request("plugins.call", {"name": "browser.act", "args": {"wsId": ws, "args": {"page": demo[0], "action": "click", "ref": ref}}})
	page.wait_for_selector(".browser-box:not([hidden])", timeout=10000)
	run.wait_text(".browser-caption", 'AI: click button "Go"')
	run.shot("ai-action")
	run.wait_text(titles, "Went hello", timeout=20000)


@scenario(viewports=("desktop", "phone"), targets=("real",))
def chat_ai_page_kept_and_force_closed(run):
	"""A Browser tab is a view of a page (owner, 2026-10-26: "the tabs is just a view into what the ai is doing"): closing
	the tab of a page the AI opened leaves the page to the AI - a toast says so and how to close it - and the chat's
	"Open by this chat" row's menu (right click; press and hold on a phone) has Force close, which closes it for good."""
	site = os.path.join(run.target.workspace, "site")
	os.makedirs(site, exist_ok=True)
	with open(os.path.join(site, "demo.html"), "w", encoding="utf-8") as f:
		f.write(BROWSER_DEMO)
	page = open_chat(run)
	ws = page.evaluate("ied_shell.wsId")
	run.request("ws.setTrust", {"wsId": ws, "trusted": True})   # the AI's plugin tools run in a trusted workspace only
	try:
		ai_page_kept_and_force_closed(run, page, ws, site)
	finally:
		run.request("ws.setTrust", {"wsId": ws, "trusted": False})


def ai_page_kept_and_force_closed(run, page, ws, site):
	run.request("chat.set", {"chatId": run.chat_id, "permission": "auto"})
	url = "file:///" + os.path.join(site, "demo.html").replace("\\", "/")
	run.target.queue_model(model_script({"toolCall": {"name": "browser_open", "arguments": {"url": url}}}, {"finish": "tool_calls"}),
		model_script({"text": "The demo page is open.", "chunk": 6}, {"finish": "stop"}))
	every = lambda: [p["pageId"] for p in run.request("browser.pages", {"wsId": ws})["pages"]]
	# the workspace keeps the pages of earlier scenarios (browser_tab's): this one looks at the pages it opens
	before = set(every())
	pages = lambda: [p for p in every() if p not in before]
	send(page, "open the demo page")
	page.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=60000)
	opened = pages()
	if len(opened) != 1:
		tools = [s for s in run.request("chat.history", {"chatId": run.chat_id})["turns"][-1]["segments"] if s["type"] == "tool"]
		check(False, "the AI's page: %s; its call: %s" % (opened, [t.get("result") for t in tools]))
	ref = "browser:" + opened[0]
	row = ".chat-panel .chat-sec[data-section='open'] .chat-sec-row[data-ref='%s']" % ref
	if run.phone:
		page.click("button[aria-label='Chat details']")
	page.wait_for_selector(row, timeout=20000)
	page.click(row)
	page.wait_for_selector(".view[data-ref='%s'] .browser-frame:not([hidden])" % ref, timeout=30000)
	run.shot("page")
	if run.phone:
		# a phone's pane goes back, the page kept in its stack: nothing is closed
		page.evaluate("(ref) => ied_shell.commands.run('shell.closeTab', { ref })", ref)
	else:
		page.click(".tab[data-ref='%s'] .x" % ref)
		page.wait_for_selector(".toast:has-text('keeps this page open')", timeout=10000)
		check("Force close" in run.texts(".toast:has-text('keeps this page open')")[0], "the toast says how to close it for good")
		run.shot("kept")
	time.sleep(1.5)
	check(pages() == opened, "the page goes on for the AI: %s" % pages())
	if run.phone:
		show_chat(run)
		page.click("button[aria-label='Chat details']")
		page.wait_for_selector(row, timeout=10000)
		page.evaluate("""(sel) => {
			const el = document.querySelector(sel);
			const box = el.getBoundingClientRect();
			el.dispatchEvent(new PointerEvent('pointerdown', { pointerType: 'touch', clientX: box.x + 20, clientY: box.y + 10, bubbles: true }));
		}""", row)
		page.wait_for_selector(".popup.menu.sheet", timeout=5000)
	else:
		page.click(row, button="right")
		page.wait_for_selector(".popup.menu", timeout=5000)
	check(run.texts(".popup.menu .menu-item") == ["Open", "Force close"], "Open and Force close: %s" % run.texts(".popup.menu .menu-item"))
	run.shot("menu")
	page.click(".popup.menu .menu-item:has-text('Force close')")
	page.wait_for_selector(row, state="detached", timeout=20000)
	check(pages() == [], "closed for good: %s" % pages())
	run.shot("closed")


@scenario(viewports=("desktop",), targets=("real",))
def browser_tab_opens_where_the_person_is(run):
	"""A page opens in the activity you are in (docs/15 "Docking", docs/27 "The Browser tab"; the owner, 2026-10-26:
	"when opening the web browser in the chats it should open it in the chats window and when opening it in the text
	editor it should open it in the text editor"): Web Browser from the chat strip's + puts its tab in the chats' well,
	and from the Editor's strip with the documents'."""

	seen = []

	def opened_in(activity):
		"""The activity whose group holds the pages opened since it was last called, which fails when none went to
		`activity` or one went elsewhere (a page kept from the other activity stays where it was)."""
		nonlocal seen
		groups = page.evaluate("() => ied_shell.tabsState().groups.filter((g) => g.well).map((g) => [g.activity, g.tabs.filter((ref) => ref.startsWith('browser:'))])")
		pages = [ref for _, tabs in groups for ref in tabs]
		fresh = [ref for ref in pages if ref not in seen]
		seen = pages
		mine = [a for a, tabs in groups if any(ref in fresh for ref in tabs)]
		check(len(fresh) == 1, "one page opened: %s" % fresh)
		check(mine == [activity], "%s is %s's tab, of %s" % (fresh[0], activity, groups))

	page = open_chat(run)
	page.click(".dock-host:not([hidden]) .tabs-new", button="right")
	page.click(".menu .menu-item:has-text('Web Browser')")
	page.wait_for_selector(".dock-host[data-activity='ied.chat'] .tab[data-ref^='browser:']", timeout=20000)
	opened_in("ied.chat")
	run.shot("in-chat")

	run.show_activity("ied.editor")
	page.click(".dock-host:not([hidden]) .tabs-new", button="right")
	page.click(".menu .menu-item:has-text('Web Browser')")
	page.wait_for_selector(".dock-host[data-activity='ied.editor'] .tab[data-ref^='browser:']", timeout=20000)
	opened_in("ied.editor")
	run.shot("in-editor")


# The place of a character of a document's editor, in page coordinates, or why the editor is not to be clicked in.
EDITOR_POINT = """([path, line, column]) => {
	const view = ied_shell.views.entries.get('doc:' + path);
	const ed = view && view.instance && view.instance.editor;
	if (!ed) return { why: 'no editor for ' + path };
	ed.layout();
	const host = ed.getContainerDomNode();
	const box = host.getBoundingClientRect();
	const at = ed.getScrolledVisiblePosition({ lineNumber: line, column });
	if (!box.width || !at) return { why: 'not shown: ' + JSON.stringify({ box: box.width, shown: ied_shell.tabsState().shown }) };
	const x = box.left + at.left + 2, y = box.top + at.top + 2;
	const under = document.elementFromPoint(x, y);
	return under && host.contains(under) ? { x, y } : { why: (under ? String(under.className || under.tagName) : 'nothing') + ' over the editor at ' + Math.round(x) + ',' + Math.round(y) };
}"""


@scenario(viewports=("desktop", "phone"), targets=("real",))
def document_links_open_on_middle_click(run):
	"""The links written in a document's text (F-EDT-92, docs/15 "Links", owner 2026-10-25): Monaco underlines a web
	address and a path that names a file of the workspace, and leaves a member access, a version and a folder plain. A
	middle click opens the address in a Browser tab and the file in a document tab of its own - the two ways the owner
	asked for (a page or a file opened in another tab by the middle button, as in a web browser). A link of an answer
	opens its file too, without the IDE's own page going anywhere."""
	url = run.target.url + "/login.html"        # the server's own sign-in page: a web address, and it answers unauthenticated
	path = "docs/links-%s.md" % run.viewport
	TEXT = "# Links\n\nSee ../README.md and %s here.\n\nx.y and 1.5 and docs/ are plain.\n"
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	run.request("fs.write", {"wsId": ws, "path": path, "text": TEXT % url})
	page.evaluate("(path) => ied_shell.commands.run('ied.editor.goTo', { path })", path)
	page.wait_for_function("(path) => { const e = ied_shell.views.entries.get('doc:' + path); return !!(e && e.instance && e.instance.model); }", arg=path, timeout=20000)
	page.wait_for_selector(".view-lines .detected-link", timeout=20000)
	found = page.eval_on_selector_all(".view-lines .detected-link", "els => els.map(e => e.textContent)")
	check("../README.md" in found, "a path that names a file of the workspace is a link: %s" % found)
	check(any(t.startswith("http") for t in found), "a web address is a link: %s" % found)
	check(not any(t in ("x.y", "1.5", "docs/") for t in found), "a member, a version and a folder stay plain: %s" % found)
	run.shot("underlined")

	def middle_click(line, column):
		"""The middle button on the character at a place, as a mouse gives it, and the tabs after (docs/15). The editor is
		shown first, and its place taken only when the editor is what stands under it: a view that was hidden keeps its last
		layout until it is measured again, and on a phone the tab shows as the pane."""
		page.evaluate("(ref) => ied_shell.openTab(ref)", "doc:" + path)
		point = {}
		for _ in range(20):
			point = page.evaluate(EDITOR_POINT, [path, line, column])
			if "x" in point:
				break
			page.wait_for_timeout(250)
		check("x" in point, "the editor was not shown to click in: %s" % point.get("why"))
		page.mouse.move(point["x"], point["y"])
		page.wait_for_timeout(700)
		page.mouse.click(point["x"], point["y"], button="middle")
		page.wait_for_timeout(800)
		return page.evaluate("() => ied_shell.tabsState().open")

	titles = ".phone-head" if run.phone else ".tab .name"
	tabs = middle_click(3, 28)                 # "See ../README.md and " is 23 characters: the address begins at 24
	check(any(t.startswith("browser:") for t in tabs), "the middle click on the address opened a Browser tab: %s" % tabs)
	run.wait_text(titles, "IED - sign in", timeout=30000)
	run.shot("web-page")

	tabs = middle_click(3, 7)
	check("doc:README.md" in tabs, "the middle click on the path opened that file's tab: %s" % tabs)
	run.wait_text(titles, "README.md", timeout=20000)
	run.shot("file-tab")

	# A link in a reply opens its file, and the page itself does not go anywhere.
	chat = open_chat(run)
	run.target.queue_model(model_script({"text": "Read [the notes](docs/notes.md) now.", "chunk": 12}, {"finish": "stop"}))
	send(chat, "where are the notes?")
	chat.wait_for_selector(".chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)
	before = chat.evaluate("() => location.href")
	chat.click(".chat-turn:last-child .chat-text a[href='docs/notes.md']")
	chat.wait_for_function("(ref) => ied_shell.tabsState().open.includes(ref)", arg="doc:docs/notes.md", timeout=20000)
	check(chat.evaluate("() => location.href") == before, "the page did not follow the link itself")
	run.shot("answer-link")
	for ref in ("doc:docs/notes.md", "mdpreview:docs/notes.md"):   # the file and its preview beside: on a phone, the chat is the pane again
		chat.evaluate("(ref) => ied_shell.closeTab(ref)", ref)
	if not run.phone:
		chat.evaluate("() => ied_shell.showActivity('ied.chat')")
	windows = len(chat.context.pages)
	chat.click(".chat-turn:last-child .chat-text a[href='docs/notes.md']", button="middle")
	chat.wait_for_function("(ref) => ied_shell.tabsState().open.includes(ref)", arg="doc:docs/notes.md", timeout=20000)
	check(len(chat.context.pages) == windows and chat.evaluate("() => location.href") == before, "a middle click opens the file as a tab of this window, no window of its own")
	run.request("fs.delete", {"wsId": ws, "path": path})
	chat.close()


@scenario(viewports=("desktop", "phone"), targets=("real",))
def preview_links_open_on_middle_click(run):
	"""A Markdown preview's links, middle-clicked (owner, 2026-10-26: "currently when i click on a link to a .md file
	preview it will take me there but a middle click will open a new window rather then open a new tab in the current
	ied session"): a link to another .md opens that file in a tab of this window, a web address a Browser tab, a place
	in the page nothing - never a window, and the page itself never leaves (docs/15 "Links")."""
	page = run.open()
	ws = page.evaluate("ied_shell.wsId")
	url = run.target.url + "/login.html"
	name = "linked-other-%s.md" % run.viewport
	path = "docs/linked-%s.md" % run.viewport
	run.request("fs.write", {"wsId": ws, "path": "docs/" + name, "text": "# Other\n"})
	run.request("fs.write", {"wsId": ws, "path": path, "text": "# Linked\n\nSee [the other](%s), [the site](%s) and [the top](#top).\n" % (name, url)})
	page.evaluate("(path) => ied_shell.commands.run('ied.markdown.preview', { path })", path)
	page.wait_for_selector(".md-preview a[href='%s']" % name, timeout=20000)
	before, windows = page.url, len(page.context.pages)
	page.click(".md-preview a[href='%s']" % name, button="middle")
	page.wait_for_function("(ref) => ied_shell.tabsState().open.includes(ref)", arg="doc:docs/" + name, timeout=20000)
	check(len(page.context.pages) == windows and page.url == before, "the file opened as a tab of this window: %d pages, %s" % (len(page.context.pages), page.url))
	run.shot("file-tab")
	page.evaluate("(ref) => ied_shell.openTab(ref)", "mdpreview:" + path)
	page.click(".md-preview a[href='%s']" % url, button="middle")
	page.wait_for_function("() => ied_shell.tabsState().open.some((ref) => ref.startsWith('browser:'))", timeout=20000)
	check(len(page.context.pages) == windows and page.url == before, "the address opened as a Browser tab, no window")
	run.shot("web-tab")
	page.evaluate("(ref) => ied_shell.openTab(ref)", "mdpreview:" + path)
	page.wait_for_selector(".md-preview a[href='#top']")
	open_before = page.evaluate("() => ied_shell.tabsState().open.length")
	page.click(".md-preview a[href='#top']", button="middle")
	page.click(".md-preview a[href='#top']")
	time.sleep(0.4)
	check(page.url == before and page.evaluate("() => ied_shell.tabsState().open.length") == open_before, "a place in the page opens nothing")
	for ref in ("mdpreview:" + path, "doc:docs/" + name):
		page.evaluate("(ref) => ied_shell.closeTab(ref)", ref)
	run.request("fs.delete", {"wsId": ws, "path": path})
	run.request("fs.delete", {"wsId": ws, "path": "docs/" + name})


# ---------------------------------------------------------------------------------------------------------------
# The task board (docs/36): the board, a task's page (a new task's too), the queue, the views and the scratch pad.

TASKS_STATE = """async () => {
	const m = await import('/plugins/ied.taskboard/ui/model.js');
	const board = m.storeOf(null, ied_shell.wsId).board;
	return Object.fromEntries(m.columnsOf(board, null, false).map((c) => [c.column.title, c.tasks.map((t) => t.title)]));
}"""
TASK_PICTURE = """() => { const c = document.createElement('canvas'); c.width = 320; c.height = 180; const x = c.getContext('2d');
	x.fillStyle = '#2a4a6a'; x.fillRect(0, 0, 320, 180); x.fillStyle = '#ddd'; x.font = '24px sans-serif'; x.fillText('Mockup', 110, 95);
	return c.toDataURL('image/png').split(',')[1]; }"""
TASK_VIDEO = """async () => { const c = document.createElement('canvas'); c.width = 160; c.height = 90; const x = c.getContext('2d');
	const r = new MediaRecorder(c.captureStream(25), { mimeType: 'video/webm' }); const parts = []; r.ondataavailable = (e) => parts.push(e.data);
	r.start(); const from = performance.now();
	await new Promise((done) => { const t = setInterval(() => { const s = (performance.now() - from) / 1000; x.fillStyle = 'hsl(' + s * 120 + ',50%,40%)'; x.fillRect(0, 0, 160, 90); if (s > 1.5) { clearInterval(t); done(); } }, 40); });
	await new Promise((done) => { r.onstop = done; r.stop(); });
	return await new Promise((done) => { const f = new FileReader(); f.onload = () => done(f.result.split(',')[1]); f.readAsDataURL(new Blob(parts)); }); }"""


VIEWS_STATE = """async () => {
	const m = await import('/plugins/ied.taskboard/ui/model.js');
	return m.viewsOf(m.storeOf(null, ied_shell.wsId).board);
}"""
DRAFTS_STATE = """async () => {
	const m = await import('/plugins/ied.taskboard/ui/model.js');
	return m.draftsOf(m.storeOf(null, ied_shell.wsId).board).map((t) => t.title);
}"""
DEFAULT_VIEWS = (("board", "Board", "board"), ("list", "List", "list"), ("calendar", "Calendar", "calendar"))


def tasks_call(run, method, **params):
	return run.request("ied.taskboard/" + method, dict({"wsId": run.page.evaluate("ied_shell.wsId")}, **params))


def reset_views(run):
	"""The views every board starts with, as they start; any other one deleted."""
	have = [v["id"] for v in run.page.evaluate(VIEWS_STATE)]
	for view, name, kind in DEFAULT_VIEWS:
		tasks_call(run, "view", id=view, set={"name": name, "filter": "", "sort": "", "group": ""} if view in have else {"name": name, "kind": kind})
	for view in have:
		if view not in [v[0] for v in DEFAULT_VIEWS]:
			tasks_call(run, "view", id=view, remove=True)


def open_tasks(run):
	"""The board, empty and with the queue paused, on the fake model."""
	page = run.open()
	run.request("settings.set", {"tier": "app", "key": "ai.models", "value": {"fake": {"endpoint": run.target.model_url + "/v1", "label": "Fake 7B", "watchdog": {"prefillRate": 1000000}}, "other": {"endpoint": run.target.model_url + "/v1", "label": "Other 70B", "watchdog": {"prefillRate": 1000000}}}})
	run.request("ws.setTrust", {"wsId": page.evaluate("ied_shell.wsId"), "trusted": True})
	show_tasks(run)
	tasks_call(run, "queue", paused=True)
	state = page.evaluate("async () => { const m = await import('/plugins/ied.taskboard/ui/model.js'); const b = m.storeOf(null, ied_shell.wsId).board; return { running: b.queue.running.map((r) => r.id), tasks: [...b.tasks.keys()] }; }")
	for task in state["running"]:
		tasks_call(run, "stop", id=task)
	for task in state["tasks"]:
		tasks_call(run, "delete", id=task)
	reset_views(run)
	page.wait_for_function("document.querySelectorAll('.tk-card').length === 0")
	return page


def show_tasks(run):
	run.show_activity("ied.taskboard")
	run.page.evaluate("void ied_shell.commands.run('ied.taskboard.show')")
	run.page.wait_for_selector(".tk-board .tk-column", timeout=20000)


def show_column(run, title):
	if run.phone:
		run.page.click(".tk-phone-tab:has-text('%s')" % title)


def make_task(run, title, column="backlog", **set):
	return tasks_call(run, "create", set=dict({"title": title}, **set), column=column)["id"]


def finish_call(summary, call_id="f1"):
	return {"toolCall": {"name": "finish", "arguments": {"summary": summary, "verification": "none"}, "id": call_id}}


def wait_column(run, title, tasks, timeout=15000):
	"""The tasks of a column are these, in this order."""
	deadline = time.monotonic() + timeout / 1000
	while True:
		found = run.page.evaluate(TASKS_STATE).get(title)
		if found == tasks:
			return
		check(time.monotonic() < deadline, "%s has %r, not %r" % (title, found, tasks))
		time.sleep(0.1)


def drag_task(run, source, target, position=None):
	"""A real drag with the mouse, in steps as a hand makes it."""
	page = run.page
	box = page.locator(source).bounding_box()
	page.mouse.move(box["x"] + 30, box["y"] + min(14, box["height"] / 2))
	page.mouse.down()
	there = page.locator(target).bounding_box()
	x = there["x"] + (position[0] if position else there["width"] / 2)
	y = there["y"] + (position[1] if position else there["height"] / 2)
	page.mouse.move(box["x"] + 40, box["y"] + 24, steps=3)
	page.mouse.move(x, y, steps=8)
	page.mouse.move(x + 1, y + 1)
	page.mouse.up()


def task_menu(run, title, *labels):
	"""A card's menu, from its button (a phone) or the right mouse button, and what is picked in it."""
	page = run.page
	card = ".tk-card:has-text('%s')" % title
	if run.phone:
		page.click(card + " .tk-card-menu")
	else:
		page.click(card, button="right")
	for label in labels:
		page.click(".menu-item:has-text('%s')" % label)


DROP = """([selector, name, data, board]) => {
	const at = document.querySelector(selector);
	const carried = new DataTransfer();
	if (board) carried.setData('application/x-ied-board', board);
	else carried.items.add(new File([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], name, { type: 'image/png' }));
	const box = at.getBoundingClientRect();
	const where = { bubbles: true, cancelable: true, dataTransfer: carried, clientX: box.left + 20, clientY: box.top + 10 };
	at.dispatchEvent(new DragEvent('dragover', where));
	const marked = at.classList.contains('drop-into');
	at.dispatchEvent(new DragEvent('drop', where));
	return marked;
}"""
PASTE_TEXT = """([selector, text]) => {
	const carried = new DataTransfer();
	carried.setData('text/plain', text);
	const el = document.querySelector(selector);
	el.focus();
	el.dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: carried }));
}"""

PASTE = """([selector, name, data]) => {
	const carried = new DataTransfer();
	carried.items.add(new File([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], name, { type: 'image/png' }));
	document.querySelector(selector).dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: carried }));
}"""


def column_menu(run, title):
	"""A column's menu: from its header, on a phone from the board's More menu."""
	if run.phone:
		run.page.click(".tk-toolbar button[aria-label='More']")
		run.page.click(".menu-item:has-text(\"Column '%s'\")" % title)
	else:
		run.page.click("button[aria-label='%s column menu']" % title)


@scenario(viewports=("desktop", "phone"), targets=("real",))
def task_board(run):
	"""Tasks made on the board and with New Task (on the task page, with a picture), moved by hand, keyboard and menu,
	filtered, deleted and brought back; columns added, renamed and deleted."""
	page = open_tasks(run)
	show_column(run, "Backlog")
	# A column's Add a task is New Task in that column; lines pasted into its empty title are a task each.
	draft = ".tk-task.draft"
	page.click(".tk-column[data-column='backlog'] .tk-quick-open")
	page.wait_for_selector(draft + " .tk-title")
	page.wait_for_function("document.activeElement && document.activeElement.matches('.tk-task.draft .tk-title')")
	if page.is_visible(draft + " .tk-side-toggle"):
		page.click(draft + " .tk-side-toggle")
	check(page.eval_on_selector(draft + " .tk-side select[aria-label='Column']", "el => el.value") == "backlog", "the draft is in the column it was started from")
	page.evaluate(PASTE_TEXT, [draft + " .tk-title", "- Pause menu\n- Settings page\n"])
	page.click(".popup.dialog .btn.primary:has-text('Add')")
	page.wait_for_selector(draft, state="detached")
	if run.phone:
		show_tasks(run)
	wait_column(run, "Backlog", ["Pause menu", "Settings page"])
	for _ in range(50):
		if not page.evaluate(DRAFTS_STATE):
			break
		page.wait_for_timeout(100)
	check(page.evaluate(DRAFTS_STATE) == [], "the draft the lines were pasted in is gone: %r" % page.evaluate(DRAFTS_STATE))

	# New Task is a task's page, for a draft: it starts at the title and is on no column until Create. A title typed
	# across its saves keeps each space (the server keeps it without its outer ones).
	page.click(".tk-board .tk-toolbar .btn.primary:has-text('New Task')")
	page.wait_for_selector(draft + " .tk-title")
	page.wait_for_function("document.activeElement && document.activeElement.matches('.tk-task.draft .tk-title')")
	page.keyboard.type("Fix the ")
	for _ in range(50):
		if page.evaluate(DRAFTS_STATE) == ["Fix the"]:
			break
		page.wait_for_timeout(100)
	check(page.evaluate(DRAFTS_STATE) == ["Fix the"], "the title's first words saved: %r" % page.evaluate(DRAFTS_STATE))
	page.wait_for_timeout(400)
	page.keyboard.type("resize crash")
	check(page.input_value(draft + " .tk-title") == "Fix the resize crash", "the space stayed: %r" % page.input_value(draft + " .tk-title"))
	page.fill(draft + " .tk-description-field", "It dies at zero height.")
	if page.is_visible(draft + " .tk-side-toggle"):
		page.click(draft + " .tk-side-toggle")
	page.select_option(draft + " .tk-side select[aria-label='Priority']", "urgent")
	page.set_input_files(draft + " input[type=file]", [{"name": "mock up.png", "mimeType": "image/png", "buffer": base64.b64decode(page.evaluate(TASK_PICTURE))}])
	page.wait_for_function("(document.querySelector('.tk-task.draft .tk-file.image img') || {}).naturalWidth === 320")
	check(page.evaluate(DRAFTS_STATE) == ["Fix the resize crash"], "a draft until Create: %r" % page.evaluate(DRAFTS_STATE))
	wait_column(run, "Backlog", ["Pause menu", "Settings page"])
	run.shot("new")
	page.click(draft + " .tk-task-head .btn.primary:has-text('Create')")
	page.wait_for_selector(draft, state="detached")
	page.wait_for_selector(".tk-task .tk-task-head .tk-stage:has-text('Backlog')")
	if run.phone:
		show_tasks(run)
	page.wait_for_selector(".tk-card:has-text('Fix the resize crash') img.tk-cover")
	page.wait_for_function("document.querySelector('img.tk-cover').naturalWidth === 320")
	wait_column(run, "Backlog", ["Pause menu", "Settings page", "Fix the resize crash"])

	if run.phone:
		task_menu(run, "Settings page", "Move To", "To Do")
	else:
		drag_task(run, ".tk-card:has-text('Settings page')", ".tk-cards[data-column='todo']")
	wait_column(run, "To Do", ["Settings page"])
	if run.phone:
		task_menu(run, "Fix the resize crash", "Move To", "To the Top")
	else:
		drag_task(run, ".tk-card:has-text('Fix the resize crash')", ".tk-card:has-text('Pause menu')", (60, 4))
	wait_column(run, "Backlog", ["Fix the resize crash", "Pause menu"])
	run.shot("moved")
	if not run.phone:
		page.focus(".tk-card:has-text('Pause menu')")
		page.keyboard.press("Control+ArrowRight")
		wait_column(run, "To Do", ["Settings page", "Pause menu"])
		page.wait_for_function("document.activeElement.matches('.tk-card') && document.activeElement.textContent.includes('Pause menu')")
		page.keyboard.press("Control+ArrowUp")
		wait_column(run, "To Do", ["Pause menu", "Settings page"])
		page.keyboard.press("Control+ArrowLeft")
		wait_column(run, "Backlog", ["Fix the resize crash", "Pause menu"])
		# Dragged to another column, a card goes to its bottom wherever it is let go; between cards only in its own.
		drag_task(run, ".tk-card:has-text('Pause menu')", ".tk-card:has-text('Settings page')", (60, 4))
		wait_column(run, "To Do", ["Settings page", "Pause menu"])
		drag_task(run, ".tk-card:has-text('Pause menu')", ".tk-card:has-text('Fix the resize crash')", (60, 4))
		wait_column(run, "Backlog", ["Fix the resize crash", "Pause menu"])
		wait_column(run, "To Do", ["Settings page"])

	# A picture from the desktop and a planning board dropped on a card are the task's.
	picture = page.evaluate(TASK_PICTURE)
	card = ".tk-card[data-id='%s']" % page.get_attribute(".tk-card:has-text('Pause menu')", "data-id")
	check(page.evaluate(DROP, [card, "dropped.png", picture, ""]), "the card says it takes the file")
	page.wait_for_selector(card + " img.tk-cover")
	check(page.evaluate(DROP, [card, "", "", "design/flow.iedboard"]), "the card says it takes the board")
	page.wait_for_selector(card + " .tk-fact[title='1 link']")

	page.fill(".tk-filter", "priority:urgent")
	page.wait_for_function("document.querySelectorAll('.tk-card').length === 1")
	page.fill(".tk-filter", "nothing like this")
	page.wait_for_selector(".tk-column-empty:has-text('Nothing here matches')")
	page.fill(".tk-filter", "")

	show_column(run, "Backlog")
	task_menu(run, "Pause menu", "Delete")
	page.wait_for_selector(".tk-card:has-text('Pause menu')", state="detached")
	page.click(".toast button:has-text('Undo')")
	page.wait_for_selector(".tk-card:has-text('Pause menu')")
	task_menu(run, "Pause menu", "Archive")
	page.wait_for_selector(".tk-card:has-text('Pause menu')", state="detached")
	page.click(".tk-toolbar button[aria-label='More']")
	page.click(".menu-item:has-text('Show Archived Tasks')")
	page.wait_for_selector(".tk-card:has-text('Pause menu') .tk-fact:has-text('Archived')")
	task_menu(run, "Pause menu", "Bring Back From the Archive")
	wait_column(run, "Backlog", ["Fix the resize crash", "Pause menu"])

	column_menu(run, "Backlog")
	page.click(".menu-item:has-text('Add a Column...')")
	page.fill(".dialog input", "Ideas")
	page.click(".dialog .btn.primary")
	page.wait_for_function("[...document.querySelectorAll('.tk-column, .tk-phone-tab')].some((e) => e.textContent.includes('Ideas'))")
	show_column(run, "Ideas")
	if not run.phone:
		drag_task(run, ".tk-column[data-column='ideas'] .tk-column-head", ".tk-column[data-column='backlog'] .tk-column-head")
		page.wait_for_function("document.querySelector('.tk-column').dataset.column === 'ideas'")
		run.shot("columns")
	column_menu(run, "Ideas")
	page.click(".menu-item:has-text('Rename...')")
	page.fill(".dialog input", "Someday")
	page.click(".dialog .btn.primary")
	page.wait_for_function("[...document.querySelectorAll('.tk-column-head .name, .tk-phone-tab')].some((e) => e.textContent.includes('Someday'))")
	column_menu(run, "Someday")
	page.click(".menu-item:has-text('Delete Column...')")
	page.click(".dialog .btn.danger")
	page.wait_for_selector(".tk-column[data-column='ideas']", state="detached")
	wait_column(run, "Backlog", ["Fix the resize crash", "Pause menu"])


@scenario(viewports=("desktop", "phone"), targets=("real",))
def task_page(run):
	"""Everything about a task, edited in place: the title, the description, the checklist, labels, the due date, what it
	waits for, a picture, a video and a file, a planning board and a web page, comments. A second window follows it."""
	page = open_tasks(run)
	other = make_task(run, "Settings page")
	task = make_task(run, "Pause menu")
	show_column(run, "Backlog")
	page.click(".tk-card:has-text('Pause menu')")
	page.wait_for_selector(".view[data-ref='task:%s'] .tk-title" % task)
	page.wait_for_function("document.querySelector('.tk-title').value === 'Pause menu'")
	if run.phone:
		check(page.locator(".view[data-ref='task:%s']" % task).bounding_box()["width"] > 380, "the page has the whole phone")

	page.fill(".tk-title", "Pause menu with settings")
	page.click(".tk-description-empty")
	page.keyboard.type("Open it with **Esc**. See %s.\n\n- the game stops\n" % other)
	page.click(".tk-section-head .btn:has-text('Done')")
	page.wait_for_selector(".tk-description strong:has-text('Esc')")
	page.wait_for_selector(".tk-description a:has-text('%s')" % other)
	for entry in ("Resume button", "Quit asks first"):
		page.click(".tk-check-add")
		page.keyboard.type(entry)
		page.keyboard.press("Enter")
		page.wait_for_function("(text) => [...document.querySelectorAll('.tk-check-text')].some((e) => e.value === text)", arg=entry)
	check(page.evaluate("document.activeElement.matches('.tk-check-add')"), "the next entry can be typed at once")
	page.click(".tk-check:first-child input[type=checkbox]")
	page.wait_for_selector(".tk-section-head:has-text('1/2')")

	if page.is_visible(".tk-side-toggle"):
		page.click(".tk-side-toggle")
	page.select_option(".tk-side select[aria-label='Priority']", "high")
	page.fill(".tk-side input[type=date]", "2031-05-06")
	page.click(".tk-label-input")
	page.keyboard.type("ui")
	page.keyboard.press("Enter")
	page.wait_for_selector(".tk-side .tk-label:has-text('ui')")
	page.keyboard.type("gameplay")
	page.keyboard.press("Enter")
	page.wait_for_selector(".tk-side .tk-label:has-text('gameplay')")
	page.click(".tk-after .btn:has-text('Wait for a Task')")
	page.wait_for_selector(".picker .palette-input")
	page.keyboard.type("settings page")
	page.click(".picker .menu-item:has-text('Settings page')")
	page.wait_for_selector(".tk-after-row:has-text('%s')" % other)
	run.shot("edited")

	page.set_input_files(".tk-task input[type=file]", [
		{"name": "mock.png", "mimeType": "image/png", "buffer": base64.b64decode(page.evaluate(TASK_PICTURE))},
		{"name": "how it plays.webm", "mimeType": "video/webm", "buffer": base64.b64decode(page.evaluate(TASK_VIDEO))},
		{"name": "notes.txt", "mimeType": "text/plain", "buffer": b"hello"}])
	page.wait_for_selector(".tk-file.video video", timeout=30000)
	page.wait_for_selector(".tk-file:has-text('notes.txt')")
	page.wait_for_function("document.querySelector('.tk-file.image img').naturalWidth === 320")
	page.wait_for_function("(() => { const v = document.querySelector('.tk-file.video video'); return v.readyState >= 1 && v.videoWidth === 160; })()", timeout=20000)
	whole = tasks_call(run, "read", id=task)["task"]
	check([f["name"] for f in whole["files"]] == ["mock.png", "how it plays.webm", "notes.txt"], "the files are the task's: %r" % whole["files"])
	check(len(whole["files"][1].get("frames") or []) >= 1, "stills of the video for the AI")
	page.click(".tk-file.image .tk-file-look")
	page.wait_for_selector(".image-view img")
	page.keyboard.press("Escape")
	page.click(".tk-file:has-text('notes.txt') button[aria-label='notes.txt menu']")
	page.click(".menu-item:has-text('Remove...')")
	page.click(".dialog .btn.danger")
	page.wait_for_selector(".tk-file:has-text('notes.txt')", state="detached")
	page.click(".tk-file.image button[aria-label='mock.png menu']")
	page.click(".menu-item:has-text('Put in the Description')")
	page.wait_for_function("(document.querySelector('.tk-description img') || {}).naturalWidth === 320")

	page.click(".tk-section-head .btn:has-text('Add Link')")
	page.click(".menu-item:has-text('New Planning Board...')")
	page.wait_for_selector(".dialog")
	page.fill(".dialog input >> nth=0", "menus-" + run.viewport)
	page.click(".dialog .btn.primary")
	page.wait_for_selector(".view[data-ref^='board:'][data-ref*='menus-']", timeout=20000)
	page.evaluate("(id) => void ied_shell.commands.run('ied.taskboard.open', { id })", task)
	page.wait_for_selector(".tk-link:has-text('menus')")
	page.click(".tk-section-head .btn:has-text('Add Link')")
	page.click(".menu-item:has-text('Web Page...')")
	page.fill(".dialog input", "https://example.com/menus")
	page.click(".dialog .btn.primary")
	page.wait_for_selector(".tk-link:has-text('example.com')")
	# A pasted picture; one over the committed limit stays on this machine and shows all the same.
	run.request("settings.set", {"tier": "app", "key": "taskboard.attachments.committedMaxMB", "value": 0})
	page.evaluate(PASTE, [".tk-task", "image.png", page.evaluate(TASK_PICTURE)])
	page.wait_for_selector(".tk-file.image:has-text('on this machine only')")
	page.wait_for_function("[...document.querySelectorAll('.tk-file.image img')].length === 2 && [...document.querySelectorAll('.tk-file.image img')].every((i) => i.naturalWidth === 320)")
	run.request("settings.reset", {"tier": "app", "key": "taskboard.attachments.committedMaxMB"})
	page.click(".tk-side .tk-model")
	page.click(".chat-picker .chat-picker-row:has-text('Other 70B')")
	page.wait_for_selector(".tk-side .tk-model:has-text('Other 70B')")
	check(tasks_call(run, "read", id=task)["task"]["model"] == "other", "the model is the task's")
	page.keyboard.press("Escape")
	page.fill(".tk-comment-field", "Keep the buttons big.")
	page.click(".tk-comment-new .btn")
	page.wait_for_selector(".tk-entry:has-text('Keep the buttons big.')")
	run.shot("whole")

	# A second window follows what is typed here, and it is all there after a reload.
	first = page
	page = run.open(fresh=False)
	page.evaluate("(id) => void ied_shell.commands.run('ied.taskboard.open', { id })", task)
	page.wait_for_selector(".tk-check")
	first.bring_to_front()
	first.fill(".tk-title", "Pause menu, done well")
	page.wait_for_function("document.querySelector('.tk-title').value === 'Pause menu, done well'")
	whole = tasks_call(run, "read", id=task)["task"]
	check(whole["priority"] == "high" and whole["due"] == "2031-05-06" and whole["labels"] == ["ui", "gameplay"] and whole["after"] == [other], "the details are saved: %r" % whole)
	check([(c["text"], c["done"]) for c in whole["checklist"]] == [("Resume button", True), ("Quit asks first", False)], "the checklist is saved: %r" % whole["checklist"])
	check([link["kind"] for link in whole["links"]] == ["board", "url"], "the links are saved: %r" % whole["links"])


@scenario(viewports=("desktop", "phone"), targets=("real",))
def task_queue(run):
	"""Two tasks marked ready are done in order, with the browser closed meanwhile; the first is sent back with changes
	and then accepted; one that asks first waits for its owner."""
	page = open_tasks(run)
	first = make_task(run, "Write the greeting", description="Say hello.")
	second = make_task(run, "Write the goodbye", "todo")
	show_column(run, "Backlog")
	page.click(".tk-card:has-text('Write the greeting')")
	page.click(".view[data-ref='task:%s'] .btn.primary:has-text('Mark Ready')" % first)
	page.wait_for_selector(".tk-task-head .tk-progress:has-text('#1 in the queue')")
	page.evaluate("void ied_shell.commands.run('ied.taskboard.show')")
	show_column(run, "To Do")
	task_menu(run, "Write the goodbye", "Mark Ready")
	wait_column(run, "Ready", ["Write the greeting", "Write the goodbye"])
	show_column(run, "Ready")
	run.shot("ready")
	run.target.queue_model(
		{"description": "e2e", "stopClass": "none", "harness": "-", "responses": [{"chunkDelayMs": 100, "steps": [{"role": "assistant"}, {"text": "Working on the greeting. ", "chunk": 6}, {"stall": 80}, finish_call("The greeting is written."), {"finish": "tool_calls"}, {"usage": True}, {"done": True}]}]},
		model_script(finish_call("The goodbye is written."), {"finish": "tool_calls"}))
	page.click(".tk-toolbar .btn:has-text('Resume Queue')")
	wait_column(run, "In Progress", ["Write the greeting"])
	show_column(run, "In Progress")
	page.wait_for_selector(".tk-card .tk-progress:has-text('The AI is working')")
	run.shot("running")

	# Nothing is open while the AI works.
	page.context.close()
	time.sleep(1.0)
	page = run.open(fresh=False)
	show_tasks(run)
	wait_review(run, {"Write the greeting", "Write the goodbye"})
	show_column(run, "Review")
	run.shot("review")
	page.click(".tk-card:has-text('Write the greeting')")
	page.wait_for_selector(".tk-entry.run:has-text('Finished')")
	run.target.queue_model(model_script(finish_call("The greeting is warmer now.", "f2"), {"finish": "tool_calls"}))
	page.click(".tk-task-head .btn:has-text('Request Changes')")
	page.fill(".tk-dialog-text", "Make it warmer.")
	# Files go with the changes as with a chat's message: chips until sent, one taken off again.
	page.set_input_files(".tk-followup input[type=file]", [
		{"name": "warm.png", "mimeType": "image/png", "buffer": base64.b64decode(page.evaluate(TASK_PICTURE))},
		{"name": "notes.txt", "mimeType": "text/plain", "buffer": b"Warmer, like a friend.\n"}])
	page.wait_for_function("document.querySelectorAll('.tk-followup-file').length === 2")
	page.wait_for_selector(".tk-followup-file:has-text('warm.png') img")
	run.shot("changes-with-files")
	page.click(".tk-followup-file:has-text('notes.txt') .ib")
	page.wait_for_function("document.querySelectorAll('.tk-followup-file').length === 1")
	page.click(".dialog .btn.primary")
	page.wait_for_selector(".tk-followup", state="detached", timeout=30000)
	page.wait_for_function("document.querySelectorAll('.tk-entry.run').length === 2", timeout=30000)
	page.wait_for_selector(".tk-task-head .btn.primary:has-text('Accept')")
	page.wait_for_selector(".tk-comment-files .tk-comment-file:has-text('warm.png') img")
	run.shot("sent-back")
	whole = tasks_call(run, "read", id=first)["task"]
	sent = [f["name"] for f in whole["comments"][0].get("files", [])] if whole.get("comments") else []
	check(sent == ["warm.png"], "the changes keep the file sent with them: %r" % whole.get("comments"))
	check(not whole.get("files"), "a follow-up's file is not one of the task's: %r" % whole.get("files"))
	page.click(".tk-task-head .btn.primary:has-text('Accept')")
	page.wait_for_selector(".tk-task-head .tk-stage:has-text('Done')")
	whole = tasks_call(run, "read", id=first)["task"]
	check(whole["runs"][0]["chatId"] == whole["runs"][1]["chatId"], "the changes were asked of the same chat")
	chat = ".view[data-ref='chat:%s']" % whole["runs"][0]["chatId"]
	page.click(".tk-entry.run .btn:has-text('Chat') >> nth=0")
	page.wait_for_selector(chat + " .chat-turn")
	run.wait_text(chat, "Make it warmer.")
	page.wait_for_selector(chat + " .chat-chip.image:has-text('warm.png')")
	run.shot("chat")

	# A message in the task's chat works on the task again: In Progress, then Review when the AI says it is done.
	# Its model, changed in the chat while the AI works, is the task's, and the AI's next step is on it (owner, 2026-12-05).
	run.target.queue_model(
		{"description": "e2e", "stopClass": "none", "harness": "-", "responses": [{"chunkDelayMs": 100, "steps": [{"role": "assistant"}, {"text": "Warmer still. ", "chunk": 6}, {"stall": 160}, {"toolCall": {"name": "fs_read", "arguments": {"path": "README.md"}, "id": "r3"}}, {"finish": "tool_calls"}, {"usage": True}, {"done": True}]}]},
		model_script(finish_call("Warmer still.", "f3"), {"finish": "tool_calls"}))
	page.fill(chat + " .chat-input", "A little warmer still, please.")
	page.press(chat + " .chat-input", "Enter")
	wait_column(run, "In Progress", ["Write the greeting"])
	page.click(chat + " .chat-model-dd")
	page.click(".chat-picker .chat-picker-row:has-text('Other 70B')")
	run.wait_text(chat + " .chat-model-dd", "Other 70B")
	run.wait_text(chat, "switched to other")
	check(tasks_call(run, "read", id=first)["task"]["model"] == "other", "the chat's model is the task's")
	run.shot("model-switched")
	wait_review(run, {"Write the greeting", "Write the goodbye"})
	whole = tasks_call(run, "read", id=first)["task"]
	check(len(whole["runs"]) == 3 and whole["runs"][2]["chatId"] == whole["runs"][0]["chatId"], "the owner's turn is the task's third run, in its chat: %r" % whole["runs"])
	check(whole["runs"][2]["model"] == "other", "its last step was on the new model: %r" % whole["runs"][2])
	# The task's Model button says the same; its pick goes back to the chat.
	page.evaluate("(id) => void ied_shell.commands.run('ied.taskboard.open', { id })", first)
	task_page = ".view[data-ref='task:%s']" % first
	page.wait_for_selector(task_page + " .tk-model", state="attached")
	if page.is_visible(task_page + " .tk-side-toggle"):   # a phone folds the details under the title
		page.click(task_page + " .tk-side-toggle")
	page.wait_for_selector(task_page + " .tk-model:has-text('Other 70B')")
	page.click(task_page + " .tk-model")
	# Fake 7B itself, not Default (which names it as what it runs now).
	page.click(".chat-picker .chat-picker-row:not(.grp):has-text('Fake 7B')")
	page.wait_for_selector(task_page + " .tk-model:has-text('Fake 7B'):not(:has-text('Default'))")
	chat_id = whole["runs"][0]["chatId"]
	ws_id = page.evaluate("ied_shell.wsId")
	pinned = lambda: next(c for c in run.request("chat.list", {"wsId": ws_id})["chats"] if c["chatId"] == chat_id).get("pinnedModel", "")
	for _ in range(100):
		if pinned() == "fake":
			break
		time.sleep(0.1)
	check(pinned() == "fake", "the task's model is its chat's")
	run.shot("task-model")
	page.evaluate("void ied_shell.commands.run('ied.taskboard.show')")
	page.wait_for_selector(".tk-board .tk-column")
	show_column(run, "Review")
	run.shot("back-in-review")
	task_menu(run, "Write the greeting", "Accept")
	wait_review(run, {"Write the goodbye"})

	# New Task About This... (a draft that links the file) > Create and Mark Ready; Stop puts it back where it was.
	page.evaluate("void ied_shell.commands.run('ied.taskboard.newAbout', { path: 'README.md', kind: 'file' })")
	page.wait_for_selector(".tk-task.draft .tk-link:has-text('README.md')")
	page.fill(".tk-task.draft .tk-title", "Explain the readme")
	run.target.queue_model({"description": "e2e", "stopClass": "none", "harness": "-", "responses": [{"steps": [{"role": "assistant"}, {"text": "Reading it. ", "chunk": 6}, {"stall": 200}, {"finish": "stop"}, {"usage": True}, {"done": True}]}]})
	page.click(".tk-task.draft .tk-task-head .btn:has-text('Create and Mark Ready')")
	page.wait_for_selector(".tk-task.draft", state="detached")
	wait_column(run, "In Progress", ["Explain the readme"])
	page.evaluate("void ied_shell.commands.run('ied.taskboard.show')")
	page.wait_for_selector(".tk-board .tk-column")
	show_column(run, "In Progress")
	page.wait_for_selector(".tk-card .tk-progress:has-text('The AI is working')")
	task_menu(run, "Explain the readme", "Stop")
	page.click(".dialog .btn.primary:has-text('Stop')")
	wait_column(run, "Backlog", ["Explain the readme"])
	show_column(run, "Backlog")
	page.click(".tk-card:has-text('Explain the readme')")
	page.wait_for_selector(".tk-entry.run:has-text('Stopped')")
	page.wait_for_selector(".tk-link:has-text('README.md')")

	# A run that asks something waits, and says so.
	edit = {"path": "src/main.c", "edits": [{"old": "int main(void)", "new": "/* the entry point */\nint main(void)"}]}
	run.request("settings.set", {"tier": "app", "key": "ai.permissions", "value": {"confirm": ["fs.write(src/**)"]}})
	third = make_task(run, "Document main")
	run.target.queue_model(
		model_script({"toolCall": {"name": "fs_edit", "arguments": edit}}, {"finish": "tool_calls"}),
		model_script(finish_call("Documented."), {"finish": "tool_calls"}))
	page.evaluate("void ied_shell.commands.run('ied.taskboard.show')")
	page.wait_for_selector(".tk-board .tk-column")
	show_column(run, "Backlog")
	task_menu(run, "Document main", "Run Now")
	show_column(run, "In Progress")
	page.wait_for_selector(".tk-card .tk-progress:has-text('Needs your approval')", timeout=30000)
	run.shot("needs-you")
	page.click(".tk-card:has-text('Document main')")
	page.click(".tk-task-head .btn.primary:has-text('Open Chat')")
	page.wait_for_selector(".chat-approval .btn.primary", timeout=20000)
	page.click(".chat-approval .btn.primary")
	wait_review(run, {"Write the goodbye", "Document main"})
	run.request("settings.reset", {"tier": "app", "key": "ai.permissions"})
	check(tasks_call(run, "read", id=third)["task"]["runs"][0]["result"] == "finished", "it finished once approved")


def view_menu(run, label):
	"""The view menu of the view shown, and what is picked in it."""
	run.page.click(".tk-view-menu:visible")
	run.page.click(".menu-item:has-text(\"%s\")" % label)


def list_rows(run):
	return run.texts(".tk-list-view:visible .tk-trow .tk-ttitle > .ellip")


def close_tab(run, ref):
	"""A tab closed as its person closes it: its x, on a phone the shell's own close."""
	if run.phone:
		run.page.evaluate("(ref) => ied_shell.closeTab(ref)", ref)
	else:
		run.page.click(".tab[data-ref='%s'] .x" % ref)


# ---------------------------------------------------------------------------------------------------------------
# Drafts (docs/15 "Never lose input", docs/10 "Drafts"): what is typed in a box and not used yet is kept by the server.

DRAFTS_SENT = "async () => { const d = (await import('/ui-kit/drafts.js')).drafts; return d.loaded && d.pending.size === 0 && !d.timer; }"
KEPT_DRAFTS = "async () => Object.fromEntries((await import('/ui-kit/drafts.js')).drafts.texts)"
KEPT_FILES = "async () => Object.fromEntries([...(await import('/ui-kit/drafts.js')).drafts.fileLists].map(([key, list]) => [key, list.map((f) => f.name)]))"


def drafts_sent(run):
	"""What was typed has gone to the server (half a second after typing stops)."""
	deadline = time.monotonic() + 10
	while not run.page.evaluate(DRAFTS_SENT):
		check(time.monotonic() < deadline, "the drafts were not sent")
		time.sleep(0.1)
	time.sleep(0.3)


def wait_value(run, selector, text):
	run.page.wait_for_function("([sel, text]) => { const e = document.querySelector(sel); return Boolean(e) && e.value === text; }", arg=[selector, text], timeout=10000)


def files_kept(run, key, names):
	"""`key`'s draft keeps files of these names (none: it keeps none)."""
	deadline = time.monotonic() + 10
	while run.page.evaluate(KEPT_FILES).get(key, []) != names:
		check(time.monotonic() < deadline, "the draft %s keeps %r, not %r" % (key, run.page.evaluate(KEPT_FILES).get(key), names))
		time.sleep(0.1)


def picture_shown(run, selector, width):
	run.page.wait_for_function("([sel, width]) => { const i = document.querySelector(sel); return Boolean(i) && i.complete && i.naturalWidth === width; }", arg=[selector, width], timeout=10000)


@scenario(viewports=("desktop", "phone"), targets=("real",))
def drafts_kept(run):
	"""The answer to a chat's question, a file attached to a chat's message, and the task board's Request Changes with
	its file come back after the box closed and after the page was closed, and are forgotten once used; the git commit
	message and its Amend tick survive a reload. A restart of the server is a server check (test_drafts)."""
	page = open_chat(run)
	run.target.queue_model(
		model_script({"toolCall": {"name": "ask_user", "arguments": {"question": "Which greeting should it print?"}}}, {"finish": "tool_calls"}),
		model_script({"text": "Printing it.", "chunk": 6}, {"finish": "stop"}))
	send(page, "write the greeting")
	chat = ".view[data-ref='chat:%s']" % run.chat_id
	answer = chat + " .chat-question input"
	page.wait_for_selector(answer, timeout=20000)
	page.fill(answer, "Hello there, and welcome")
	drafts_sent(run)
	run.shot("answer-typed")
	page.context.close()
	page = run.open(fresh=False)
	show_chat(run)
	wait_value(run, answer, "Hello there, and welcome")
	run.shot("answer-kept")
	page.click(chat + " .chat-question .btn.primary")
	page.wait_for_selector(chat + " .chat-foot:has-text('Finished')", timeout=30000)
	drafts_sent(run)
	check(not [key for key in page.evaluate(KEPT_DRAFTS) if key.startswith("chat.answer:")], "the answer sent is forgotten: %r" % page.evaluate(KEPT_DRAFTS))

	# A file attached to a message and not sent: back after the page was closed, forgotten once sent.
	attached = chat + " .chat-attached .chat-attach"
	page.set_input_files(chat + " .chat-composer input[type=file]", files=[{"name": "shot.png", "mimeType": "image/png", "buffer": PIXEL_PNG}])
	page.wait_for_selector(attached + ":not(.uploading) img", timeout=10000)
	files_kept(run, "chat.files:" + run.chat_id, ["shot.png"])
	page.context.close()
	page = run.open(fresh=False)
	show_chat(run)
	page.wait_for_selector(attached + ":has-text('shot.png')", timeout=10000)
	picture_shown(run, attached + " img", 16)
	run.shot("attachment-kept")
	turns = page.evaluate("(sel) => document.querySelectorAll(sel).length", chat + " .chat-turn")
	run.target.queue_model(model_script({"text": "I looked at the picture.", "chunk": 6}, {"finish": "stop"}))
	page.fill(chat + " .chat-input", "and this picture")
	page.press(chat + " .chat-input", "Enter")
	page.wait_for_function("([sel, n]) => document.querySelectorAll(sel).length > n", arg=[chat + " .chat-turn", turns], timeout=20000)
	page.wait_for_selector(chat + " .chat-turn:last-child .chat-foot:has-text('Finished')", timeout=30000)
	page.wait_for_selector(chat + " .chat-turn:last-child .chat-chip.image:has-text('shot.png')")
	check(page.is_hidden(chat + " .chat-attached"), "the composer's chips are gone once sent")
	files_kept(run, "chat.files:" + run.chat_id, [])

	# Request Changes: closed with Escape and asked again, then the page closed; sending it forgets it.
	page = open_tasks(run)
	task = make_task(run, "Write the greeting", description="Say hello.")
	tasks_call(run, "move", id=task, column="ready", before="")
	run.target.queue_model(model_script(finish_call("The greeting is written."), {"finish": "tool_calls"}))
	tasks_call(run, "queue", paused=False)
	wait_review(run, {"Write the greeting"})
	show_column(run, "Review")
	page.click(".tk-card:has-text('Write the greeting')")
	page.wait_for_selector(".tk-entry.run:has-text('Finished')")
	changes = ".tk-task-head .btn:has-text('Request Changes')"
	text = "Make it warmer." + chr(10) + "And name the player."
	page.click(changes)
	page.fill(".tk-dialog-text", text)
	page.set_input_files(".tk-followup input[type=file]", [{"name": "warm.png", "mimeType": "image/png", "buffer": base64.b64decode(page.evaluate(TASK_PICTURE))}])
	page.wait_for_selector(".tk-followup-file:not(.keeping):has-text('warm.png') img")
	files_kept(run, "taskboard.changes:" + task, ["warm.png"])
	page.keyboard.press("Escape")
	page.wait_for_selector(".tk-dialog-text", state="detached")
	page.click(changes)
	wait_value(run, ".tk-dialog-text", text)
	picture_shown(run, ".tk-followup-file img", 320)
	run.shot("changes-asked-again")
	page.keyboard.press("Escape")
	drafts_sent(run)
	page.context.close()
	page = run.open(fresh=False)
	show_tasks(run)
	show_column(run, "Review")
	page.click(".tk-card:has-text('Write the greeting')")
	page.click(changes)
	wait_value(run, ".tk-dialog-text", text)
	picture_shown(run, ".tk-followup-file img", 320)
	check(len(page.query_selector_all(".tk-followup-file")) == 1, "the file once")
	run.shot("changes-kept")
	run.target.queue_model(model_script(finish_call("The greeting is warmer now.", "f2"), {"finish": "tool_calls"}))
	page.click(".dialog .btn.primary")
	page.wait_for_function("document.querySelectorAll('.tk-entry.run').length === 2", timeout=30000)
	page.wait_for_selector(".tk-comment-files .tk-comment-file:has-text('warm.png') img")
	whole = tasks_call(run, "read", id=task)["task"]
	sent = [f["name"] for f in whole["comments"][0].get("files", [])] if whole.get("comments") else []
	check(sent == ["warm.png"], "the kept file went with the changes: %r" % whole.get("comments"))
	drafts_sent(run)
	check("taskboard.changes:" + task not in page.evaluate(KEPT_DRAFTS), "the changes sent are forgotten")
	files_kept(run, "taskboard.changes:" + task, [])
	page.click(changes)
	wait_value(run, ".tk-dialog-text", "")
	check(not page.query_selector_all(".tk-followup-file"), "no files left in it")
	page.keyboard.press("Escape")
	tasks_call(run, "queue", paused=True)
	if run.phone:
		return

	# The commit message, through a reload; emptied, it is forgotten.
	page = open_git(run)
	notes = os.path.join(run.target.workspace, "src", "e2e-drafts.txt")
	with open(notes, "w", encoding="utf-8") as f:
		f.write("kept" + chr(10))
	try:
		page.wait_for_selector(".git-row.local")
		page.click(".git-row.local")
		message = "Say hello" + chr(10) + chr(10) + "The greeting is warmer."
		page.fill(".git-message", message)
		page.check(".git-amend input")
		drafts_sent(run)
		page.reload()
		page.wait_for_function("document.documentElement.dataset.ready === '1' && window.ied_shell && ied_shell.client.state === 'live'", timeout=20000)
		page.wait_for_selector(".git-row.local", timeout=20000)
		page.click(".git-row.local")
		wait_value(run, ".git-message", message)
		page.wait_for_function("document.querySelector('.git-amend input').checked", timeout=10000)
		run.shot("commit-message-kept")
		page.fill(".git-message", "")
		page.uncheck(".git-amend input")
		drafts_sent(run)
		kept = page.evaluate(KEPT_DRAFTS)
		check("git.commit" not in kept and "git.amend" not in kept, "an emptied message and an untouched tick are forgotten: %r" % kept)
	finally:
		os.remove(notes)


@scenario(viewports=("desktop", "phone"), targets=("real",))
def task_views(run):
	"""Views as Jira has them: a List made with New View (filtered, sorted and grouped, all of it kept with the board), a
	Calendar whose days take dragged tasks and start new ones, a view renamed and deleted. A new task is a draft until
	Create: its page closed empty, it is gone; closed with a title, it is kept, and reopened and discarded."""
	import datetime
	page = open_tasks(run)
	today = datetime.date.today()
	other_day = today.replace(day=15 if today.day != 15 else 16).isoformat()
	make_task(run, "Crash on resize", priority="urgent", labels=["bug"], due=today.isoformat())
	make_task(run, "Save slots", "todo", labels=["feature"])
	wrong = make_task(run, "Wrong font", priority="low", labels=["bug", "ui"])

	# New View: the strip's "+" (a phone: the view menu), a List of the bugs.
	if run.phone:
		view_menu(run, "New View...")
	else:
		page.click(".dock-host:not([hidden]) .tabs-new")
	page.wait_for_selector(".tk-new-view")
	page.click(".tk-new-view .tk-kind[data-kind='list']")
	page.fill(".tk-new-view .tk-dialog-field input >> nth=0", "Bugs")
	page.fill(".tk-new-view .tk-dialog-field input >> nth=1", "label:bug")
	run.shot("new-view")
	page.click(".tk-new-view .btn.primary:has-text('Create')")
	page.wait_for_selector(".tk-new-view", state="detached")
	page.wait_for_function("document.querySelectorAll('.tk-list-view .tk-trow').length === 2")
	bugs = [v for v in page.evaluate(VIEWS_STATE) if v["name"] == "Bugs"]
	check(len(bugs) == 1 and bugs[0]["kind"] == "list" and bugs[0]["filter"] == "label:bug", "the view is the board's: %r" % bugs)
	ref = "tasks:" + bugs[0]["id"]
	if not run.phone:
		page.wait_for_selector(".tab.on[data-ref='%s']:has-text('Bugs')" % ref)

	# Sorted by priority, the other way, and grouped by label.
	if run.phone:
		view_menu(run, "Sort: Priority")
		view_menu(run, "Sort: Priority")
		view_menu(run, "Group: Label")
	else:
		page.click(".tk-th[data-field='priority']")
		page.wait_for_selector(".tk-th[data-field='priority'][aria-sort='ascending']")
		page.click(".tk-th[data-field='priority']")
		page.wait_for_selector(".tk-th[data-field='priority'][aria-sort='descending']")
		page.select_option(".tk-group", "label")
	page.wait_for_function("document.querySelectorAll('.tk-tgroup').length === 2")
	check(run.texts(".tk-tgroup .name") == ["bug", "ui"], "a group for each label: %r" % run.texts(".tk-tgroup .name"))
	check(list_rows(run)[:2] == ["Wrong font", "Crash on resize"], "the lowest priority first: %r" % list_rows(run))
	run.shot("list")
	# All of it is the view's: it is there after a reload.
	time.sleep(0.8)
	run.reload()
	page.wait_for_selector(".tk-list-view .tk-tgroup", timeout=20000)
	check(list_rows(run)[:2] == ["Wrong font", "Crash on resize"], "kept: %r" % list_rows(run))

	# The Calendar: a task on the day it is due; one dragged from No due date to a day is due then.
	view_menu(run, "Calendar")
	page.wait_for_selector(".tk-calendar-view .tk-month")
	day = "[data-day='%s']" % today.isoformat()
	page.wait_for_selector(".tk-calendar " + day + " .tk-chip-task:has-text('Crash on resize')")
	page.wait_for_selector(".tk-undated .tk-chip-task:has-text('Save slots')")
	if not run.phone:
		drag_task(run, ".tk-undated .tk-chip-task:has-text('Wrong font')", ".tk-day[data-day='%s']" % other_day)
		page.wait_for_selector(".tk-day[data-day='%s'] .tk-chip-task:has-text('Wrong font')" % other_day)
		check(tasks_call(run, "read", id=wrong)["task"]["due"] == other_day, "due on the day it was dropped on")
	run.shot("calendar")

	# A day's "+" starts a task due that day; Ctrl+Enter creates it.
	if run.phone:
		page.click(".tk-agenda-day" + day + " .tk-day-head button")
	else:
		page.click(".tk-day" + day + " .tk-day-add")
	page.wait_for_function("document.activeElement && document.activeElement.matches('.tk-task.draft .tk-title')")
	check(page.evaluate("document.querySelector('.tk-task.draft .tk-side input[type=date]').value") == today.isoformat(), "due that day")
	page.keyboard.type("Ship the demo")
	page.keyboard.press("Control+Enter")
	page.wait_for_selector(".tk-task.draft", state="detached")
	page.wait_for_selector(".toast:has-text('Made')")
	if run.phone:
		page.evaluate("void ied_shell.commands.run('ied.taskboard.show')")
		page.wait_for_selector(".tk-board .tk-column")
		view_menu(run, "Calendar")
	page.wait_for_selector(".tk-calendar " + day + " .tk-chip-task:has-text('Ship the demo')")

	# A new task's page closed with nothing in it: no task. Closed with a title: kept as a draft, reopened, discarded.
	before = len(page.evaluate("async () => { const m = await import('/plugins/ied.taskboard/ui/model.js'); return [...m.storeOf(null, ied_shell.wsId).board.tasks.keys()]; }"))
	page.click(".tk-calendar-view .tk-toolbar .btn.primary:has-text('New Task')")
	page.wait_for_selector(".tk-task.draft .tk-title")
	draft_ref = page.get_attribute(".view:has(.tk-task.draft)", "data-ref")
	close_tab(run, draft_ref)
	page.wait_for_function("async (n) => { const m = await import('/plugins/ied.taskboard/ui/model.js'); const b = m.storeOf(null, ied_shell.wsId).board; return b.tasks.size === n && !m.draftsOf(b).length; }", arg=before)
	gone = page.evaluate("(id) => ied_shell.client.request('ied.taskboard/read', { wsId: ied_shell.wsId, id }).then(() => 'there', (e) => e.code)", draft_ref[len("task:"):])
	check(gone == "not_found", "the empty draft is gone from the server: %s" % gone)
	if run.phone:
		page.evaluate("void ied_shell.commands.run('ied.taskboard.new')")
	else:
		page.click(".tk-calendar-view .tk-toolbar .btn.primary:has-text('New Task')")
	page.wait_for_selector(".tk-task.draft .tk-title")
	draft_ref = page.get_attribute(".view:has(.tk-task.draft)", "data-ref")
	page.keyboard.type("Half an idea")
	run.shot("draft")
	close_tab(run, draft_ref)
	page.wait_for_selector(".toast:has-text('as a draft')")
	check(page.evaluate(DRAFTS_STATE) == ["Half an idea"], "kept, with what was typed: %r" % page.evaluate(DRAFTS_STATE))
	if not run.phone:
		page.wait_for_selector(".tk-list-window .tk-list-section:has-text('Drafts') .tk-row:has-text('Half an idea')")
		run.shot("drafts-window")
	page.click(".toast:has-text('as a draft') button:has-text('Reopen')")
	page.wait_for_function("(document.querySelector('.tk-task.draft .tk-title') || {}).value === 'Half an idea'")
	page.click(".tk-task.draft .tk-task-head .btn:has-text('Discard')")
	page.click(".dialog .btn.danger")
	page.wait_for_selector(".tk-task.draft", state="detached")
	page.wait_for_function("async () => { const m = await import('/plugins/ied.taskboard/ui/model.js'); return m.draftsOf(m.storeOf(null, ied_shell.wsId).board).length === 0; }")

	# The Bugs view renamed, then deleted: its tab shows another view.
	page.evaluate("(ref) => void ied_shell.openTab(ref, { preview: false })", ref)
	page.wait_for_selector(".tk-list-view .tk-tgroup")
	view_menu(run, "Rename View...")
	page.fill(".dialog input", "Open bugs")
	page.click(".dialog .btn.primary")
	page.wait_for_selector(".tk-view-menu:visible:has-text('Open bugs')")
	view_menu(run, "Delete View...")
	page.click(".dialog .btn.danger")
	page.wait_for_function("async () => { const m = await import('/plugins/ied.taskboard/ui/model.js'); return !m.viewsOf(m.storeOf(null, ied_shell.wsId).board).some((v) => v.name === 'Open bugs'); }")
	page.wait_for_selector(".view[data-ref='%s']" % ref, state="detached")


def wait_review(run, titles):
	deadline = time.monotonic() + 60
	while True:
		found = run.page.evaluate(TASKS_STATE).get("Review")
		if set(found) == titles:
			return
		check(time.monotonic() < deadline, "Review has %r, not %r" % (found, titles))
		time.sleep(0.2)


# The scratch pad page's editor (editor.embed): the Monaco editor inside `scope`'s .tk-scratch-field.
SCRATCH_EDITOR = "(scope) => monaco.editor.getEditors().find((e) => { const host = document.querySelector(scope + ' .tk-scratch-field'); return !!host && host.contains(e.getDomNode()); })"
SCRATCH_WRITABLE = " .tk-scratch-field[aria-readonly='false'] .monaco-editor"


def scratch_eval(page, body, scope="", arg=None):
	return page.evaluate("([scope, arg]) => { const e = (%s)(scope); %s }" % (SCRATCH_EDITOR, body), [scope, arg])


def scratch_text(page, scope=""):
	return scratch_eval(page, "return e ? e.getValue() : null;", scope)


def scratch_put(page, text, scope=""):
	"""The whole page's text replaced, as if typed."""
	scratch_eval(page, "e.focus(); e.executeEdits('e2e', [{ range: e.getModel().getFullModelRange(), text: arg }]);", scope, text)


def scratch_select(page, start, end, scope=""):
	scratch_eval(page, "const m = e.getModel(); const a = m.getPositionAt(arg[0]); const b = m.getPositionAt(arg[1]); e.focus(); e.setSelection(new monaco.Range(a.lineNumber, a.column, b.lineNumber, b.column));", scope, [start, end])


def scratch_has(page, text, scope=""):
	page.wait_for_function("([scope, text]) => { const e = (%s)(scope); return !!e && e.getValue().includes(text); }" % SCRATCH_EDITOR, arg=[scope, text])


@scenario(viewports=("desktop", "phone"), targets=("real",))
def scratch_pad(run):
	"""Notes typed on the scratch pad become tasks, hold pictures and links, and are on every device; pages are made,
	renamed, deleted and brought back. A page is written in the Editor's text editor (owner, 2026-12-05: indentation,
	white space, line numbers, carets on several lines), its lines wrapped, beside the preview or instead of it."""
	page = open_tasks(run)
	run.request("settings.set", {"tier": "app", "key": "editor.wordWrap", "value": "off"})
	page.evaluate("void ied_shell.commands.run('ied.taskboard.scratch')")
	page.wait_for_selector(SCRATCH_WRITABLE)
	scratch_put(page, "")
	page.click(".tk-scratch-field .view-lines")
	page.keyboard.type("# Next version\n\n- Sound options\n")
	page.keyboard.press("Tab")
	page.keyboard.type("volume")
	page.keyboard.press("Enter")
	page.keyboard.press("Shift+Tab")
	page.keyboard.type("Photo mode")
	text = scratch_text(page)
	check(text == "# Next version\n\n- Sound options\n\t- volume\n- Photo mode", "Enter and Tab go on with the list: %r" % text)

	# The editor's: line numbers, white space shown, lines wrapped whatever the setting says, its keys.
	options = scratch_eval(page, "const o = monaco.editor.EditorOption; return { numbers: e.getOption(o.lineNumbers).renderType, whitespace: e.getOption(o.renderWhitespace), wrap: e.getOption(o.wordWrap), language: e.getModel().getLanguageId() };")
	check(options == {"numbers": 1, "whitespace": "all", "wrap": "on", "language": "markdown"}, "the editor's options: %r" % options)
	check(page.locator(".tk-scratch-field .line-numbers").count() >= 5, "line numbers")
	run.request("settings.set", {"tier": "app", "key": "editor.renderWhitespace", "value": "none"})
	page.wait_for_function("() => (%s)('').getOption(monaco.editor.EditorOption.renderWhitespace) === 'none'" % SCRATCH_EDITOR)
	run.request("settings.set", {"tier": "app", "key": "editor.renderWhitespace", "value": "all"})
	page.wait_for_function("() => (%s)('').getOption(monaco.editor.EditorOption.renderWhitespace) === 'all'" % SCRATCH_EDITOR)
	# Carets on two lines (the editor's Ctrl+Alt+Down), typed into at once, then undone.
	scratch_select(page, text.index("- Sound"), text.index("- Sound"))
	page.keyboard.press("Control+Alt+ArrowDown")
	check(scratch_eval(page, "return e.getSelections().length;") == 2, "two carets")
	page.keyboard.type("> ")
	check(scratch_text(page) == "# Next version\n\n> - Sound options\n> \t- volume\n- Photo mode", "both lines typed into: %r" % scratch_text(page))
	# The editor's undo goes a word at a time: the space, then the ">".
	page.keyboard.press("Control+z")
	page.keyboard.press("Control+z")
	page.keyboard.press("Escape")
	check(scratch_text(page) == text, "undone: %r" % scratch_text(page))
	# Lines indented and back (Tab and Shift+Tab on a selection).
	scratch_select(page, text.index("- Sound"), len(text))
	page.keyboard.press("Tab")
	check(scratch_text(page) == "# Next version\n\n\t- Sound options\n\t\t- volume\n\t- Photo mode", "the lines indented: %r" % scratch_text(page))
	page.keyboard.press("Shift+Tab")
	check(scratch_text(page) == text, "and back: %r" % scratch_text(page))
	if not run.phone:
		scratch_select(page, text.index("- Sound"), text.index("- Sound"))
		page.wait_for_selector(".statusbar .st-part:has-text('Ln 3, Col 1')")
		page.click(".tk-scratch-field .view-lines", button="right")
		page.wait_for_selector(".menu-item:has-text('Make Tasks')")
		rows = page.eval_on_selector_all(".menu-item", "els => els.map((e) => e.textContent.trim())")
		check(any("Copy" in r for r in rows) and not any("Definition" in r or "Breakpoint" in r for r in rows), "the editor's right-click menu, for text: %r" % rows)
		run.shot("menu")
		page.keyboard.press("Escape")

	scratch_select(page, text.index("- Sound"), len(text))
	page.click(".tk-scratch .btn:has-text('Make Tasks')")
	page.wait_for_selector(".toast:has-text('Made 2 tasks')")
	text = scratch_text(page)
	check(text.count("(T-") == 2 and "volume (T-" not in text, "the lines say what they became: %r" % text)
	wait_column(run, "Backlog", ["Sound options", "Photo mode"])
	scratch_select(page, len(text), len(text))
	page.set_input_files(".tk-scratch input[type=file]", [{"name": "idea.png", "mimeType": "image/png", "buffer": base64.b64decode(page.evaluate(TASK_PICTURE))}])
	scratch_has(page, "idea")
	# A long line wraps.
	scratch_select(page, len(scratch_text(page)), len(scratch_text(page)))
	page.keyboard.type("\n" + "A long line that goes on and on about the photo mode and the sound options until it has to wrap at the edge of the page. " * 3)
	page.wait_for_selector(".tk-scratch .tk-save-state:has-text('Saved')")
	check(scratch_eval(page, "return e._getViewModel ? e._getViewModel().getLineCount() > e.getModel().getLineCount() : true;"), "the long line wraps")
	run.shot("write")
	page.click(".tk-modes .btn:has-text('Preview')" if run.phone else ".tk-modes .btn:has-text('Both')")
	page.wait_for_function("(document.querySelector('.tk-scratch-read img') || {}).naturalWidth === 320")
	page.wait_for_selector(".tk-scratch-read a:has-text('T-')")
	if not run.phone:
		check(page.is_visible(".tk-scratch-field .monaco-editor") and page.is_visible(".tk-scratch-read"), "the editor beside the preview")
	run.shot("preview")

	# Another window shows it, live; what was typed is there after the browser is closed.
	first = page
	second = run.open(fresh=False)
	second.evaluate("void ied_shell.commands.run('ied.taskboard.scratch')")
	scratch_has(second, "Photo mode")
	check(second.is_visible(".tk-notice:has-text('another')"), "it says where it is written")
	first.bring_to_front()
	if run.phone:
		first.click(".tk-modes .btn:has-text('Write')")
	end = len(scratch_text(first))
	scratch_select(first, end, end)
	first.keyboard.type("Typed elsewhere")
	scratch_has(second, "Typed elsewhere")
	first.wait_for_selector(".tk-scratch .tk-save-state:has-text('Saved')")
	first.context.close()
	second.wait_for_selector(".tk-scratch-field[aria-readonly='false'], .tk-notice:not([hidden]) button:has-text('Write Here')")
	run.page = page = second
	if page.is_visible(".tk-notice button:has-text('Write Here')"):
		page.click(".tk-notice button:has-text('Write Here')")
	page.wait_for_selector(".tk-scratch-field[aria-readonly='false']")

	# Pages
	page.click(".tk-scratch button[aria-label='New page']")
	page.fill(".dialog input", "Later")
	page.click(".dialog .btn.primary")
	later = ".view[data-ref='scratch:Later']"
	page.wait_for_selector(later + SCRATCH_WRITABLE, state="attached")
	# An empty page's hint is all there, wrapped where the page is narrow (Monaco keeps a placeholder to one line).
	page.wait_for_selector(later + " .editorPlaceholder:visible")
	hint = page.eval_on_selector(later + " .editorPlaceholder", "e => ({ text: e.textContent, whole: e.scrollWidth <= e.clientWidth + 1 && e.scrollHeight <= e.clientHeight + 1, lines: Math.round(e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight)) })")
	check("Make Tasks" in hint["text"] and hint["whole"] and (hint["lines"] > 1 or not run.phone), "the empty page's hint, whole: %r" % hint)
	scratch_put(page, "Not now.", later)
	page.wait_for_selector(later + " .tk-save-state:has-text('Saved')")
	page.click(later + " button[aria-label='More']")
	page.click(".menu-item:has-text('Rename Page...')")
	page.fill(".dialog input", "Much later")
	page.click(".dialog .btn.primary")
	much = ".view[data-ref='scratch:Much later']"
	page.wait_for_selector(much + SCRATCH_WRITABLE, state="attached")
	scratch_has(page, "Not now.", much)
	check(scratch_text(page, much) == "Not now.", "the page kept its text")
	page.click(much + " button[aria-label='More']")
	page.click(".menu-item:has-text('Delete Page')")
	page.wait_for_selector(much, state="detached")
	page.click(".toast button:has-text('Undo')")
	page.wait_for_function("async () => { const m = await import('/plugins/ied.taskboard/ui/model.js'); return m.storeOf(null, ied_shell.wsId).board.pages.includes('Much later'); }")
	for name in ("Much later", "Scratch Pad"):
		run.request("fs.delete", {"wsId": page.evaluate("ied_shell.wsId"), "path": ".ied/tasks/scratch/%s.md" % name})
	run.request("settings.reset", {"tier": "app", "key": "editor.wordWrap"})


import profiler_scenarios  # noqa: E402,F401  (the profiler's scenarios register themselves)


@scenario(viewports=("desktop", "phone"))
def settings_without_a_workspace(run):
	"""The User settings with no project open (owner, 2026-10-26: "we should be able to edit user settings without
	haveing a project open"): the start page's Settings shows the settings over it, on the User tier alone, with the
	plugins' own pages (AI > Models, its module imported though no workspace activated it); a value set there is the app
	tier's, Reset takes it away, and Close goes back. Ctrl+, opens it there too, where Go To All has nothing to go to
	(docs/07 "The settings window")."""
	page = run.open()
	page.goto(run.target.url + "/#start")
	page.wait_for_function("window.ied_shell && ied_shell.client && ied_shell.client.state === 'live' && document.querySelector('.start-page .sp-settings')", timeout=20000)
	page.click(".sp-settings")
	overlay = ".settings-overlay"
	page.wait_for_selector(overlay + " .settings-window .set-node")
	check(run.texts(overlay + " .set-seg button") == ["User"], "the User tier alone: %s" % run.texts(overlay + " .set-seg button"))
	pages = run.texts(overlay + " .set-node .name")
	check("Text Editor" in pages and "Models" in pages and "Keyboard" in pages, "the schema's pages and the plugins' own: %s" % pages)
	page.click(overlay + " .set-node:has-text('Text Editor')")
	page.select_option(overlay + " select[aria-label='editor.wordWrap']", label="on")
	page.wait_for_function("() => ied_shell.client.request('settings.get', {}).then((s) => s.values['editor.wordWrap'].value === 'on' && s.values['editor.wordWrap'].source === 'app')", timeout=10000)
	page.wait_for_selector(overlay + " .set-row[data-key='editor.wordWrap'] button:has-text('Reset')")
	run.shot("user-tier")
	page.click(overlay + " .set-row[data-key='editor.wordWrap'] button:has-text('Reset')")
	page.wait_for_function("() => ied_shell.client.request('settings.get', {}).then((s) => s.values['editor.wordWrap'].source === 'default')", timeout=10000)
	page.click(overlay + " .set-node:has-text('Models')")
	page.wait_for_selector(overlay + " .set-custom h1:has-text('Models')")
	check(page.query_selector("link[href$='ui/chat.css']") is not None, "the page's own styles came with it")
	run.shot("models")
	page.click(overlay + " .settings-overlay-close")
	page.wait_for_selector(".start-page .sp-settings")
	check(page.query_selector(".settings-window") is None, "the settings went with it")
	if not run.phone:
		page.keyboard.press("Control+,")
	else:
		page.click(".sp-settings")
	page.wait_for_selector(overlay + " .set-node.sel:has-text('Models')", timeout=10000)   # it opens again on the page it was left on
	page.evaluate("() => ied_shell.showWorkspace(ied_shell.server.workspaces[0].wsId)")
	page.wait_for_selector(overlay, state="detached", timeout=10000)
	check(page.evaluate("() => ied_shell.settingsViews.size") == 0, "opening a workspace closes the start page's settings")
	page.goto(run.target.url + "/")
	run.wait_ready()


@scenario(viewports=("desktop", "phone"))
def settings_overlay_groups(run):
	"""Settings is shown over the shell (owner, 2026-11-11: "re work the settings to be an overlay rather then a tab in
	the text editor. we should also be able to colapse the groups"): no tab opens for it, a page's settings are in groups
	that fold (and stay folded on this device), Expand all and Collapse all fold every group, the tree's branches fold,
	Modified only leaves the settings set in some tier, search lists its finds by page, and Esc closes it with the focus
	back where it was."""
	page = run.open()
	tabs = page.evaluate("[...document.querySelectorAll('.tab')].length")
	open_settings(run, page)
	overlay = ".settings-overlay"
	page.wait_for_selector(overlay + " .set-node")
	check(page.evaluate("[...document.querySelectorAll('.tab')].length") == tabs and page.query_selector(".tab[data-ref='shell:settings']") is None, "no tab opened for Settings")
	page.click(overlay + " .set-node[data-page='page:AI']")
	page.wait_for_selector(overlay + " .set-sec[data-group='chats'] .set-row[data-key='ai.chats.keepDeletedDays']")
	groups = run.texts(overlay + " .set-sec-title")
	check(groups[0] == "General" and "Chats" in groups and "Claude" in groups, "the AI page's settings in groups, General first: %r" % groups)
	run.shot("groups")
	page.click(overlay + " .set-sec[data-group='chats'] .set-sec-head")
	page.wait_for_selector(overlay + " .set-sec.folded[data-group='chats']")
	check(page.query_selector(overlay + " .set-row[data-key='ai.chats.keepDeletedDays']") is None, "a folded group hides its settings")
	page.click(overlay + " button[aria-label='Expand all groups']" if not run.phone else overlay + " .set-sec[data-group='chats'] .set-sec-head")
	page.wait_for_selector(overlay + " .set-row[data-key='ai.chats.keepDeletedDays']")
	if not run.phone:
		page.click(overlay + " button[aria-label='Collapse all groups']")
		check(page.query_selector(overlay + " .set-row") is None, "Collapse all folds every group")
		page.click(overlay + " button[aria-label='Expand all groups']")
	run.request("settings.set", {"tier": "app", "key": "ai.maxSteps", "value": 77})
	try:
		page.wait_for_selector(overlay + " .set-row.modified[data-key='ai.maxSteps']")
		page.click(overlay + " .set-modified-only")
		page.wait_for_function("(sel) => [...document.querySelectorAll(sel + ' .set-row')].map((r) => r.dataset.key).join() === 'ai.maxSteps'", arg=overlay)
		run.shot("modified-only")
		page.click(overlay + " .set-modified-only")
		page.fill(overlay + " .set-search", "keep deleted")
		page.wait_for_selector(overlay + " .set-found[data-page='page:AI'] .set-row[data-key='ai.chats.keepDeletedDays']")
		check(run.texts(overlay + " .set-found-head")[0].startswith("AI"), "finds by page: %r" % run.texts(overlay + " .set-found-head"))
		page.fill(overlay + " .set-search", "")
	finally:
		run.request("settings.reset", {"tier": "app", "key": "ai.maxSteps"})
	page.keyboard.press("Escape")
	page.wait_for_selector(overlay, state="detached", timeout=5000)
	check(page.evaluate("() => ied_shell.settingsViews.size") == 0, "closed")


@scenario(viewports=("desktop", "phone"), targets=("mock",))
def start_page_and_recent_projects(run):
	"""IED's start page (`#start`, what the desktop app opens without a path; docs/15 "Start page"): the open workspaces,
	the favorites and the recent projects; a star moves a project between them, a click opens one, File > Start Page
	comes back, and the workspace switcher lists the same. The mock's list: demo (open), Tools, Shooter (a favorite) and
	Prototype (gone). Each viewport leaves it as it found it, but for Tools, which stays open."""
	page = run.open()
	page.goto(run.target.url + "/#start")
	page.wait_for_function("window.ied_shell && ied_shell.client && ied_shell.client.state === 'live' && document.querySelectorAll('.start-page .sp-row').length >= 4", timeout=20000)

	def names(section):
		return page.eval_on_selector_all(".sp-section", "(els, title) => { const s = els.find(e => e.querySelector('h3').textContent === title); return s ? [...s.querySelectorAll('.sp-name')].map(n => n.textContent) : []; }", section)

	def row(path):
		return ".sp-row[data-path='%s']" % path

	check("demo" in names("Open"), "the open workspace")
	check(names("Favorites") == ["Shooter"], "the favorite")
	check(page.eval_on_selector(row("C:/mock/Prototype"), "e => e.classList.contains('gone') && e.querySelector('.sp-when').textContent") == "not found", "a gone folder says so")
	run.shot("start")
	page.click(row("C:/mock/Shooter") + " button[aria-label='Remove from Favorites']")
	page.wait_for_function("() => [...document.querySelectorAll('.sp-section')].some(s => s.querySelector('h3').textContent === 'Recent' && s.textContent.includes('Shooter'))")
	page.hover(row("C:/mock/Shooter"))
	page.click(row("C:/mock/Shooter") + " button[aria-label='Add to Favorites']")
	page.wait_for_function("() => [...document.querySelectorAll('.sp-section')].some(s => s.querySelector('h3').textContent === 'Favorites' && s.textContent.includes('Shooter'))")
	tools = row("C:/mock/Tools/Tools.iedsln") if page.query_selector(row("C:/mock/Tools/Tools.iedsln")) else row("C:/mock/Tools")
	page.click(tools)
	page.wait_for_function("document.title === 'Tools - IED' && !document.querySelector('.start-page')", timeout=20000)
	check(page.evaluate("location.hash") == "", "a project chosen, the start page is no longer asked for")
	page.click("button[aria-label='Switch workspace']")
	page.wait_for_selector(".menu .menu-item:has-text('Start Page')")
	labels = run.texts(".menu .menu-item .label")
	check("Shooter" in labels and "demo" in labels and "Prototype" in labels, "the switcher lists the same projects: %r" % labels)
	run.shot("switcher")
	page.click(".menu .menu-item:has-text('Start Page')")
	page.wait_for_function("() => location.hash === '#start' && [...document.querySelectorAll('.sp-section')].some(s => s.querySelector('h3').textContent === 'Open' && s.textContent.includes('Tools'))", timeout=10000)


@scenario(viewports=("desktop",), targets=("mock",))
def startup_project_runs(run):
	"""Pick the startup project and Run builds and runs it (docs/06 "Protocol and state"): Solution Explorer draws it in
	bold, as VS does; the toolbar's Startup project list and Set as Startup Project (the project's menu, or the palette,
	which asks which) offer only the projects that run - not the Core library, which the server refuses too, nor the Lang
	plugin, which has no Build either - and Run runs the one picked. The mock's recent solution Tools has the programs
	Tool and Viewer, the library Core and the IED plugin Lang."""
	page = run.open()
	ws = run.request("ws.openRecent", {"path": "C:/mock/Tools/Tools.iedsln"})["workspace"]["wsId"]
	page.evaluate("(id) => ied_shell.showWorkspace(id)", ws)
	page.wait_for_function("document.title === 'Tools - IED' && ied_shell.layout", timeout=20000)
	run.show_activity("ied.editor")
	page.click(".explorer .tree-row:has-text(\"Solution 'Tools'\")")
	page.keyboard.press("ArrowRight")
	page.wait_for_selector(".explorer .tree-row:has-text('Viewer')")
	page.wait_for_selector(".explorer .tree-row.startup:has-text('Tool')")
	check(run.texts(".explorer .tree-row.startup") == ["Tool"], "the startup project in bold: %r" % run.texts(".explorer .tree-row.startup"))
	startup = ".toolbar select[aria-label='Startup project']"
	check(page.eval_on_selector(startup, "el => [...el.options].map(o => o.value)") == ["Tool", "Viewer"], "the toolbar offers the programs, not the library")
	page.click(".explorer .tree-row:has-text('Core')", button="right")
	page.wait_for_selector(".menu")
	check(not page.is_visible(".menu .menu-item:has-text('Set as Startup Project')"), "a library has no Set as Startup Project")
	check(page.is_visible(".menu .menu-item:has-text('Build Project')"), "but it builds")
	page.keyboard.press("Escape")
	page.click(".explorer .tree-row:has-text('Lang')", button="right")
	page.wait_for_selector(".menu .menu-item:has-text('New File...')")
	labels = run.texts(".menu .menu-item .label")
	check(not any(word in label for label in labels for word in ("Startup", "Build", "Rebuild", "Clean", "Tests")), "an IED plugin neither starts nor builds: %r" % labels)
	run.shot("plugin")
	page.keyboard.press("Escape")
	refused = None
	try:
		run.request("task.setStartup", {"wsId": ws, "project": "Core"})
	except Exception as e:
		refused = str(e)
	check(refused is not None and "not a program to run" in refused, "the server refuses a library: %r" % refused)
	page.click(".explorer .tree-row:has-text('Viewer')", button="right")
	page.click(".menu .menu-item:has-text('Set as Startup Project')")
	page.wait_for_selector(".explorer .tree-row.startup:has-text('Viewer')")
	check(page.eval_on_selector(startup, "el => el.value") == "Viewer", "the toolbar follows")
	run.shot("viewer")
	page.evaluate("ied_shell.commands.run('ied.task.setStartup')")
	page.wait_for_selector(".picker .palette-list")
	page.wait_for_selector(".picker .palette-list .menu-item .label")
	check(run.texts(".picker .palette-list .menu-item .label") == ["Tool", "Viewer"], "the palette asks which: %r" % run.texts(".picker .palette-list .menu-item .label"))
	page.keyboard.type("Tool")
	page.keyboard.press("Enter")
	page.wait_for_selector(".explorer .tree-row.startup:has-text('Tool')")
	page.click(".toolbar button[aria-label='Run']")
	page.wait_for_function("(id) => ied_shell.client.request('task.runs', { wsId: id }).then(r => r.runs.some(x => x.task === 'run'))", arg=ws, timeout=10000)
	runs = run.request("task.runs", {"wsId": ws})["runs"]
	check([r["project"] for r in runs if r["task"] == "run"][-1:] == ["Tool"], "Run ran the startup project: %r" % runs)
	run.shot("ran")


@scenario(viewports=("desktop", "phone"), targets=("mock",))
def new_project_from_a_template(run):
	"""New Project (docs/15 "New Project"): the start page's button shows the language plugins' templates (the C/C++
	and Go plugins' on the mock; C4's come with its toolchain), a search narrows them, and the chosen one, named, makes a
	new solution that the window then shows. On a desktop, the new solution's menu in Solution Explorer adds a project to
	it: it has the nuke.toml the templates add to (the mock's Tools solution stays as other scenarios know it)."""
	page = run.open()
	page.evaluate("ied_shell.showStartPage()")
	page.wait_for_selector(".start-page .sp-start button:has-text('New Project...')")
	page.click(".start-page .sp-start button:has-text('New Project...')")
	page.wait_for_selector(".new-project .np-row")
	titles = run.texts(".new-project .np-row .np-title")
	check({"Console App", "Static Library"} <= set(titles) and len(titles) >= 4, "the plugins' templates: %r" % titles)
	check(page.query_selector(".new-project .np-row .np-tile") is not None, "drawn with their language's tile")
	run.shot("templates")
	page.fill(".new-project .np-search", "go console")
	page.wait_for_function("document.querySelectorAll('.new-project .np-row').length === 1")
	check(page.get_attribute(".new-project .np-row", "data-template") == "ied.go/console", "the search keeps Go's")
	page.press(".new-project .np-search", "Enter")
	page.wait_for_selector(".new-project input[aria-label='Project name']")
	check(page.input_value(".new-project input[aria-label='Project name']") == "ConsoleApp1", "a name to start from")
	page.fill(".new-project input[aria-label='Project name']", "bad name")
	check(page.is_disabled(".new-project button:has-text('Create')"), "a bad name cannot be made")
	name = "Hello" + run.viewport.capitalize()
	page.fill(".new-project input[aria-label='Project name']", name)
	check(page.inner_text(".new-project .np-where").endswith("C:/mock/" + name), "where it goes: %s" % page.inner_text(".new-project .np-where"))
	run.shot("configure")
	page.click(".new-project button:has-text('Create')")
	page.wait_for_function("(n) => document.title === n + ' - IED'", arg=name, timeout=10000)
	check(page.query_selector(".new-project") is None, "the dialog closed")
	page.wait_for_selector(".toast:has-text('Created %s')" % name)
	if run.phone:
		return
	run.show_activity("ied.editor")
	page.wait_for_selector(".explorer .tree-row:has-text(\"Solution '%s' (1 project)\")" % name)
	page.click(".explorer .tree-row:has-text(\"Solution '%s'\")" % name, button="right")
	page.click(".menu .menu-item:has-text('New Project...')")
	page.wait_for_selector(".new-project .np-row[data-template='ied.cpp/library']")
	page.click(".new-project .np-row[data-template='ied.cpp/library']")
	page.click(".new-project button:has-text('Next')")
	page.wait_for_selector(".new-project select[aria-label='Solution']")
	check(page.input_value(".new-project select[aria-label='Solution']") == "add", "added to the solution it was asked from")
	check(page.is_disabled(".new-project input[aria-label='Location']"), "the solution's folder, not another")
	page.fill(".new-project input[aria-label='Project name']", "Engine")
	page.click(".new-project button:has-text('Create')")
	page.wait_for_selector(".toast:has-text('Added the project Engine')")
	page.wait_for_selector(".explorer .tree-row:has-text(\"Solution '%s' (2 projects)\")" % name)
	run.shot("added")


@scenario(viewports=("desktop", "phone"), targets=("mock",))
def solution_explorer_switches_views(run):
	"""The Solution Explorer's Switch Views (docs/15): a solution shows its projects and Solution Items, or its folder,
	and back. The mock's recent solution Tools opens as a solution with four projects."""
	page = run.open()
	ws = run.request("ws.openRecent", {"path": "C:/mock/Tools/Tools.iedsln"})["workspace"]["wsId"]
	page.evaluate("(id) => ied_shell.showWorkspace(id)", ws)
	page.wait_for_function("document.title === 'Tools - IED' && ied_shell.layout", timeout=20000)
	run.show_activity("ied.editor")
	if run.phone:
		page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.explorer' })")
	page.wait_for_selector(".explorer .tree-row:has-text(\"Solution 'Tools' (4 projects)\")")
	page.click(".explorer .tree-row:has-text(\"Solution 'Tools'\")")
	page.keyboard.press("ArrowRight")
	page.wait_for_selector(".explorer .tree-row:has-text('Solution Items')")
	run.shot("solution")
	page.click("button[aria-label='Switch to Folder View']")
	page.wait_for_selector(".explorer .tree-row:has-text('Tools.iedsln')")
	check(not page.query_selector(".explorer .tree-row:has-text(\"Solution 'Tools'\")"), "the folder instead of the solution")
	rows = run.texts(".explorer .tree-row")
	check(all(any(name in row for row in rows) for name in ("src", "README.md", "Tools.iedsln")), "the folder's entries: %r" % rows)
	run.shot("folder")
	page.click("button[aria-label='Switch to Solution View']")
	page.wait_for_selector(".explorer .tree-row:has-text(\"Solution 'Tools' (4 projects)\")")


@scenario(viewports=("desktop", "phone"), targets=("mock",))
def solution_explorer_manages_projects(run):
	"""Managing projects from the Solution Explorer (docs/03 "Managing projects", docs/15): a solution's menu adds an
	existing folder as a project, a project's moves it and removes it (Remove keeps its files, Delete trashes its
	folder; the Delete key asks the same), and in the folder view a folder's menu adds it as a project - each change in
	the open tree at once. A solution of its own (the mock's Tools stays as other scenarios know it)."""
	page = run.open()
	name = "Manage" + run.viewport.capitalize()
	ws = run.request("project.create", {"template": "ied.cpp/console", "name": name, "location": "C:/mock"})["workspace"]["wsId"]
	run.request("fs.write", {"wsId": ws, "path": "tools/packer/pack.c", "text": "int main(void) { return 0; }\n"})
	page.evaluate("(id) => ied_shell.showWorkspace(id)", ws)
	page.wait_for_function("(n) => document.title === n + ' - IED' && ied_shell.layout", arg=name, timeout=20000)
	run.show_activity("ied.editor")
	if run.phone:
		page.evaluate("ied_shell.commands.run('shell.showView', { id: 'ied.explorer' })")
	solution = ".explorer .tree-row:has-text(\"Solution '%s'\")" % name
	page.wait_for_selector(".explorer .tree-row:has-text(\"Solution '%s' (1 project)\")" % name)
	page.click(solution, button="right")
	page.click(".menu .menu-item:has-text('Add Existing Folder as Project...')")
	page.wait_for_selector(".popup.dialog input.input-field")
	page.fill(".popup.dialog input.input-field", "tools/packer")
	run.shot("add-existing-folder")
	page.click(".popup.dialog button:has-text('Add')")
	page.wait_for_selector(".toast:has-text('Added the project packer.')")
	page.wait_for_selector(".explorer .tree-row:has-text(\"Solution '%s' (2 projects)\")" % name)
	page.click(solution)
	page.keyboard.press("ArrowRight")
	packer = ".explorer .tree-row:has-text('packer')"
	page.click(packer, button="right")
	page.click(".menu .menu-item:has-text('Move Project...')")
	page.wait_for_selector(".popup.dialog input.input-field")
	check(page.input_value(".popup.dialog input.input-field") == "tools/packer", "it starts from where the project is")
	page.fill(".popup.dialog input.input-field", "libs/packer")
	page.click(".popup.dialog button:has-text('Move')")
	page.wait_for_selector(".toast:has-text('Moved packer to libs/packer.')")
	check(exists(run, "libs/packer/pack.c") and not exists(run, "tools/packer/pack.c"), "its files moved")
	page.click(packer, button="right")
	page.click(".menu .menu-item:has-text('Remove')")
	page.wait_for_selector(".popup.dialog button:has-text('Delete')")
	run.shot("remove")
	page.click(".popup.dialog button:has-text('Remove')")
	page.wait_for_selector(".explorer .tree-row:has-text(\"Solution '%s' (1 project)\")" % name)
	check(exists(run, "libs/packer/pack.c"), "Remove keeps the files")
	page.click("button[aria-label='Switch to Folder View']")
	page.click(".explorer .tree-row:has-text('libs')")
	page.keyboard.press("ArrowRight")
	page.click(".explorer .tree-row:has-text('packer')", button="right")
	page.click(".menu .menu-item:has-text('Add Folder as Project')")
	page.wait_for_selector(".toast:has-text('Added the project packer.')")
	page.click("button[aria-label='Switch to Solution View']")
	page.wait_for_selector(".explorer .tree-row:has-text(\"Solution '%s' (2 projects)\")" % name)
	page.click(solution)
	page.keyboard.press("ArrowRight")
	page.click(packer)
	page.keyboard.press("Delete")
	page.click(".popup.dialog button:has-text('Delete')")
	page.wait_for_selector(".explorer .tree-row:has-text(\"Solution '%s' (1 project)\")" % name)
	check(not exists(run, "libs/packer/pack.c"), "Delete trashes the folder")
	run.shot("deleted")


@scenario(viewports=("desktop", "phone"), targets=("real",))
def two_workspace_servers(run):
	"""Two workspaces, each in a server of its own (docs/01 "Processes"): the switcher lists both and the status bar names
	the shown one's server; killing that server shows the restarting banner while the master's socket stays up, and the
	page comes back by itself on the new server; View > Workspace Servers lists the master and both."""
	page = run.open()
	second = run.target.open_folder("tools-" + run.viewport)
	page.wait_for_function("(id) => ied_shell.server.workspaces.some(w => w.wsId === id && w.server && w.server.state === 'ready')", arg=second, timeout=60000)
	if not run.phone:
		check(page.is_visible(".statusbar .st-server[data-state='ready']"), "the status bar names the shown workspace's server")
		page.click(".sb-ws")
		page.wait_for_selector(".popup.menu .menu-item:has-text('tools-desktop')")
		run.shot("switcher")
		page.keyboard.press("Escape")
	page.evaluate("(id) => ied_shell.showWorkspace(id)", second)
	page.wait_for_function("(id) => ied_shell.workspace.wsId === id && ied_shell.layout && ied_shell.client.state === 'live'", arg=second, timeout=30000)
	run.show_activity("ied.editor")
	if not run.phone:
		page.wait_for_selector(".tree-row:has-text('README.md')", timeout=20000)
	first_pid = page.evaluate("ied_shell.workspaceServer('w1').pid")
	shown = page.evaluate("ied_shell.workspaceServer()")
	check(shown["pid"] != first_pid, "the second workspace runs in another process")
	run.shot("second-workspace")
	os.kill(shown["pid"], signal.SIGTERM)
	page.wait_for_selector(".banner[data-banner='server']", timeout=20000)
	check(page.evaluate("ied_shell.client.master.state") == "live", "the master's socket stays up")
	check(not page.is_visible(".banner[data-banner='connection']"), "no 'connection lost' banner")
	run.shot("restarting")
	page.wait_for_selector(".banner[data-banner='server']", state="detached", timeout=60000)
	page.wait_for_function("ied_shell.client.state === 'live'", timeout=30000)
	back = page.evaluate("ied_shell.workspaceServer()")
	check(back["restarts"] == 1 and back["pid"] != shown["pid"], "started again: %r" % back)
	check(page.evaluate("ied_shell.workspaceServer('w1').pid") == first_pid, "the first workspace's server never noticed")
	if not run.phone:
		page.wait_for_selector(".tree-row:has-text('README.md')", timeout=20000)
	run.shot("back")
	page.evaluate("ied_shell.commands.run('shell.workspaceServers')")
	page.wait_for_selector(".servers-table tr[data-ws='%s']" % second, timeout=20000)
	check(page.eval_on_selector_all(".servers-table tbody tr", "rows => rows.length") >= 2, "both workspaces' servers are listed")
	run.shot("servers")
	run.request("ws.close", {"wsId": second})
	page.wait_for_function("(id) => !ied_shell.server.workspaces.some(w => w.wsId === id)", arg=second, timeout=30000)


@scenario(viewports=("desktop", "phone"), targets=("real",))
def close_workspace_from_start_page(run):
	"""Close a project that is open, to free what its server holds (owner, 2026-11-20: "a way to close a project that is
	open so it is not taking up resources on things like the LSP"; docs/15 "Start page"): an open workspace's X on the
	start page asks first - its unsaved file listed, Save writes it - then its server stops and the project moves from
	Open to Recent; a clean one asks Close or Cancel; on the desktop the workspace switcher's Close Workspace submenu
	closes one that is not shown."""
	page = run.open()
	name = "close-" + run.viewport
	edited = run.target.open_folder(name)
	ready = "(id) => ied_shell.server.workspaces.some(w => w.wsId === id && w.server && w.server.state === 'ready')"
	gone = "(id) => !ied_shell.server.workspaces.some(w => w.wsId === id)"
	page.wait_for_function(ready, arg=edited, timeout=60000)
	page.evaluate("(id) => ied_shell.showWorkspace(id)", edited)
	page.wait_for_function("(id) => ied_shell.workspace.wsId === id && ied_shell.layout && ied_shell.client.state === 'live'", arg=edited, timeout=30000)
	doc = run.request("doc.open", {"wsId": edited, "path": "README.md"})["docId"]
	run.request("doc.edit", {"docId": doc, "baseVersion": 1, "changes": [{"range": {"start": {"line": 0, "col": 0}, "end": {"line": 0, "col": 0}}, "text": "Saved on close. "}]})
	page.evaluate("ied_shell.showStartPage()")
	row = ".sp-row:has(.sp-name:text-is('%s'))"
	page.wait_for_selector(row % name, timeout=20000)
	if not run.phone:
		page.hover(row % name)
	page.click((row % name) + " button[aria-label='Close Workspace']")
	page.wait_for_selector(".popup.dialog .close-files li:has-text('README.md')", timeout=10000)
	check(page.is_visible(".popup.dialog button:text-is('Don\\'t Save')"), "Save, Don't Save or Cancel")
	run.shot("unsaved")
	page.click(".popup.dialog button:text-is('Save')")
	page.wait_for_function(gone, arg=edited, timeout=30000)
	with open(os.path.join(run.target.root, name, "README.md"), encoding="utf-8") as f:
		check(f.read().startswith("Saved on close. # " + name), "Save wrote the edit before the server stopped")
	page.wait_for_function("(name) => [...document.querySelectorAll('.sp-section')].some(s => s.querySelector('h3').textContent === 'Recent' && [...s.querySelectorAll('.sp-name')].some(n => n.textContent === name))", arg=name, timeout=10000)
	run.shot("closed")
	clean = run.target.open_folder(name + "-clean")
	page.wait_for_function(ready, arg=clean, timeout=60000)
	page.wait_for_selector(row % (name + "-clean"), timeout=20000)
	if not run.phone:
		page.hover(row % (name + "-clean"))
		page.wait_for_selector((row % (name + "-clean")) + " button[aria-label='Close Workspace']", state="visible")
		run.shot("row")
	page.click((row % (name + "-clean")) + " button[aria-label='Close Workspace']")
	page.wait_for_selector(".popup.dialog button:text-is('Close')", timeout=10000)
	check(not page.is_visible(".popup.dialog .close-files"), "nothing unsaved, no list")
	run.shot("confirm")
	page.click(".popup.dialog button:text-is('Cancel')")
	page.wait_for_selector(".popup.dialog", state="detached")
	check(page.evaluate(ready, clean), "Cancel keeps it open")
	if run.phone:
		page.click((row % (name + "-clean")) + " button[aria-label='Close Workspace']")
	else:
		page.evaluate("ied_shell.showWorkspace('w1')")
		page.wait_for_function("ied_shell.workspace.wsId === 'w1' && ied_shell.layout && ied_shell.client.state === 'live'", timeout=30000)
		page.click(".sb-ws")
		page.click(".popup.menu .menu-item:has-text('Close Workspace')")
		page.wait_for_selector(".popup.menu .menu-item:has-text('%s-clean')" % name, timeout=10000)
		run.shot("switcher")
		page.locator(".popup.menu").last.locator(".menu-item:has-text('%s-clean')" % name).click()
	page.click(".popup.dialog button:text-is('Close')")
	page.wait_for_function(gone, arg=clean, timeout=30000)
	check(page.evaluate("ied_shell.server.workspaces.some(w => w.wsId === 'w1')"), "the other workspace stays open")


@scenario(viewports=("desktop", "phone"), targets=("real",))
def config_server_page(run):
	"""Settings > Environment > Config Server (owner, 2026-11-21: "we should have some ui in the settings to set the config
	server so settings like the local models will auto sync"; docs/35): a config server of the scenario's own shares two
	model profiles. A wrong token is Refused with the server's why, and the status bar's warning opens the page; the right
	one is stored (the field gives it up and never shows it), Following lists the profiles, and they are the client's
	Shared ai.models; Disconnect stops following and keeps them; Remove deletes the token."""
	import subprocess
	import tempfile
	exe = run.target.executable
	root = tempfile.mkdtemp(prefix="ied-e2e-config-")
	config = os.path.join(root, "config")
	made = subprocess.run([exe, "--config-root", config, "--config-token", "reader", "e2e", "--data", os.path.join(root, "token-data")], capture_output=True, text=True, timeout=60)
	check(made.returncode == 0, "a reader token: %s" % made.stderr)
	reader = made.stdout.strip()
	profile = {"endpoint": "http://127.0.0.1:9/v1", "privacy": "lan"}
	with open(os.path.join(config, "settings.json"), "w", encoding="utf-8") as f:
		json.dump({"ai.models": {"e2e-a@lan": dict(profile, model="e2e-a", label="E2E A (Spark)"), "e2e-b@lan": dict(profile, model="e2e-b", label="E2E B (Spark)")}}, f)
	server = subprocess.Popen([exe, "--host", "127.0.0.1", "--port", "0", "--config-root", config, "--data", os.path.join(root, "data"), "--app-data", os.path.join(root, "app"),
		"--control", "ied-e2e-config-%d" % os.getpid(), "--test-hooks", "--quiet"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
	url = server.stdout.readline().strip().split(" ", 1)[1]
	cs = ".settings-overlay .set-custom[data-page='custom:shell.configServer']"
	try:
		page = run.open()
		page.evaluate("ied_shell.commands.run('shell.settings', { page: 'custom:shell.configServer' })")
		page.wait_for_selector(cs + " .cs-state")
		run.wait_text(cs + " .cs-state-label", "Not following")
		page.fill(cs + " #cs-url", url.replace("http://", ""))
		page.fill(cs + " #cs-token", "0" * 64)
		page.click(cs + " button.btn.primary")
		run.wait_text(cs + " .cs-state-label", "Refused", 20000)
		run.wait_text(cs + " .cs-line.c-error", "HTTP 401")
		check(page.input_value(cs + " #cs-token") == "", "the field gives a stored token up")
		check(page.input_value(cs + " #cs-url") == url.rstrip("/") + "/", "a bare host is http, the URL ends with '/'")
		run.shot("refused")
		if not run.phone:
			page.click(".settings-overlay-close")
			page.click(".statusbar .st-config")
			page.wait_for_selector(cs + " .cs-state")
		page.fill(cs + " #cs-token", reader)
		page.click(cs + " button.btn.primary")
		run.wait_text(cs + " .cs-state-label", "Following", 20000)
		run.wait_text(cs + " .cs-served-row[data-kind='settings']", "e2e-b@lan")
		check(page.get_attribute(cs + " #cs-token", "placeholder").startswith("Stored on this machine"), "the field says where the token is")
		check(reader not in page.content(), "the token is nowhere in the page")
		page.wait_for_function("() => ied_shell.client.request('settings.get', {}).then((s) => s.values['ai.models'].source === 'shared' && 'e2e-a@lan' in s.values['ai.models'].value)", timeout=15000)
		run.shot("following")
		page.click(cs + " button:has-text('Disconnect')")
		run.wait_text(cs + " .cs-state-label", "Not following")
		run.wait_text(cs, "IED keeps what it mirrored last")
		run.shot("disconnected")
		page.click(cs + " button:has-text('Remove')")
		page.wait_for_function("() => ied_shell.server.secrets && ied_shell.server.secrets.secrets.length === 0", timeout=10000)
		page.wait_for_function("() => ied_shell.client.request('settings.get', {}).then((s) => s.values['configServer.token'].source === 'default')", timeout=10000)
	finally:
		for key in ("configServer.url", "configServer.token"):
			try:
				run.request("settings.reset", {"tier": "app", "key": key})
			except Exception:  # noqa: BLE001 - not set
				pass
		server.terminate()
		server.wait(10)
		server.stdout.close()
		# The mirror would otherwise give the next scenarios its profiles.
		shutil.rmtree(os.path.join(run.target.root, "data", "app", "shared"), ignore_errors=True)
		shutil.rmtree(root, ignore_errors=True)


@scenario(viewports=("desktop", "phone"), targets=("real",))
def config_server_web_page(run):
	"""The config server's own page (docs/35 "The web page"): a reader token cannot sign in, an admin token can; a token
	name being typed survives the page drawing itself again (owner, 2026-11-21: "im trying to make a new token for my
	laptop but the name field keeps getting cleared" - every change the page heard redrew the form), with its focus and
	caret; Enter makes the token, shown once, and it works at once; Sign out ends it."""
	import subprocess
	import tempfile
	import urllib.request
	from harness import VIEWPORTS
	exe = run.target.executable
	root = tempfile.mkdtemp(prefix="ied-e2e-config-page-")
	config = os.path.join(root, "config")
	tokens = {}
	for role, name in (("admin", "deploy"), ("reader", "desktop")):
		made = subprocess.run([exe, "--config-root", config, "--config-token", role, name, "--data", os.path.join(root, "token-data")], capture_output=True, text=True, timeout=60)
		check(made.returncode == 0, "a %s token: %s" % (role, made.stderr))
		tokens[role] = made.stdout.strip()
	with open(os.path.join(config, "settings.json"), "w", encoding="utf-8") as f:
		f.write('{"editor.fontSize": 13}\n')
	server = subprocess.Popen([exe, "--host", "127.0.0.1", "--port", "0", "--config-root", config, "--data", os.path.join(root, "data"), "--app-data", os.path.join(root, "app"),
		"--control", "ied-e2e-config-page-%d" % os.getpid(), "--test-hooks", "--quiet"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
	base = server.stdout.readline().strip().split(" ", 1)[1].rstrip("/")
	context = run.browser.new_context(bypass_csp=True, **VIEWPORTS[run.viewport])
	run.contexts.append(context)
	try:
		page = context.new_page()
		page.on("pageerror", lambda e: run.errors.append("page error: %s" % e))
		page.on("dialog", lambda d: d.accept())
		run.page = page
		page.goto(base + "/config/")
		page.fill("#cfg-admin", tokens["reader"])
		page.click("button[type=submit]")
		run.wait_text(".cfg-message", "reads only")
		page.fill("#cfg-admin", tokens["admin"])
		page.click("button[type=submit]")
		page.wait_for_selector(".cfg-nav")
		page.click(".cfg-tab[data-section=tokens]")
		page.click("#cfg-new-name")
		page.keyboard.type("lapto")
		page.evaluate("document.querySelector('#cfg-new-name').dataset.drawn = 'before'")
		# A change the page hears (a hand edit of settings.json) draws it again while the name is half typed.
		with open(os.path.join(config, "settings.json"), "w", encoding="utf-8") as f:
			f.write('{"editor.fontSize": 14}\n')
		page.wait_for_function("() => document.querySelector('#cfg-new-name') && !document.querySelector('#cfg-new-name').dataset.drawn", timeout=20000)
		kept = page.evaluate("() => { const f = document.querySelector('#cfg-new-name'); return [f.value, document.activeElement === f, f.selectionStart]; }")
		check(kept == ["lapto", True, 5], "the half-typed name, its focus and caret survive the redraw: %r" % kept)
		page.keyboard.type("p")
		run.shot("typing")
		page.keyboard.press("Enter")
		page.wait_for_selector(".cfg-once")
		made = page.input_value(".cfg-secret")
		check(len(made) == 64, "the token is shown once")
		check(page.input_value("#cfg-new-name") == "", "the form is ready for the next one")
		check(page.eval_on_selector_all(".cfg-token-row", "rows => rows.map(r => r.dataset.name)").count("laptop") == 1, "listed")
		with urllib.request.urlopen(urllib.request.Request(base + "/config/v1/state", headers={"Authorization": "Bearer " + made}), timeout=10) as answer:
			check(answer.status == 200, "the new token reads at once")
		run.shot("made")
		page.click("button:has-text('Sign out')")
		page.wait_for_selector("#cfg-admin")
	finally:
		server.terminate()
		server.wait(10)
		server.stdout.close()
		shutil.rmtree(root, ignore_errors=True)
