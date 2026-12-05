# 02 - Plugin architecture

## Purpose

Define how IED is extended, because "the main parts of the project will be implemented as plugins" (IDEplan). The contract is frozen in `shared/host-api/schemas/plugin-manifest.v1.schema.json`; this doc explains the model behind it. Feature list: `docs/features/13-plugins.md`.

## A plugin is a package

Every feature is a plugin, and a plugin is a package: C4 code for its server logic (compiled and loaded by the server's C4 script host, built-ins compiled in), configuration, Python for its Nuke build driver, JavaScript UI modules for the browser, skills and system-message sections, and AI tool calls that are C4 functions or commands. The design, the plugin API, language plugins and the native-first build rules are in `docs/26`; it replaces the four runtimes (`builtin`, `declarative`, `js`, `process`) planned here before: the QuickJS-ng and `ied-plugin-rpc/1` runtimes are dropped.

Plugin *logic* always runs server-side (work continues with no browser open); UI modules (ES modules served by the server, executed in the browser) render activities, tool windows, viewers and status items using `shared/ui-kit` and theme tokens, and are only a view. A package with no code is a declarative plugin, which most of a language's support still is (its grammar, icons, LSP profile).

## Locations and trust

| Scope | Where | Loads when |
|---|---|---|
| Built-in | inside `ied-server` + `plugins/` assets in the install | always (disable-able) |
| App (global) | `%APPDATA%/IED/plugins/<id>/` | owner approved the plugin's content hash and permissions |
| Project-local | `.ied/plugins/<id>/` in the workspace (planned, `docs/26`), and paths the solution's `localPlugins` name | the workspace is **trusted** (`docs/11`) |

If ids clash: project-local (trusted) > app > built-in, with a visible "overridden by" note in Settings > Plugins. That is how a repo pins *its* version of a language plugin (a C4 workspace pins its toolchain's plugin, `toolchains/c4/<version>/ied`, over IED's built-in `c4`; a game engine can ship a shader-language or GPU-debugger plugin).

## Lifecycle

```
discover (built-ins, app dir, solution localPlugins)
 -> validate manifest (schema, ied.api range, permissions, dependency graph)
 -> trust/approval check
 -> register declarative contributions (always; cheap)
 -> activate code lazily on its activation events (onLanguage:c4, onCommand:..., onTool:..., onView:...)
 -> ready
disable/unload: unregister contributions, deactivate(), stop process, drop JS runtime; state persisted per tier
```

Validation failures appear in Settings > Plugins and the *IED* output source - never silent. Hot reload (non-built-ins) re-runs the lifecycle for one plugin without restarting the server.

## The host as built (M1)

`src/plugins/` loads `builtin`, `declarative` and `c4` plugins (`c4`: code the server's script host compiles, `docs/26`). The dropped `js` and `process` runtimes are not in the manifest schema, so such a manifest fails validation and the plugin's problem says why.

**Where plugins come from.**

- Built-ins live in `<home>/plugins/<folder>/ied-plugin.json`, where `<home>` is the install: the nearest folder above `ied-server.exe` that holds `shared/host-api/schemas/`, or `--home`.
- App plugins live in `<app data>/plugins/<folder>/` (`%APPDATA%\IED`, or `--app-data`). Changes there reload the plugins without a restart.
- Project-local plugins are a solution's `localPlugins`. They are read per workspace, are `untrusted` until the workspace is trusted, and fail when their manifest's id is not the one the solution names.

A folder without `ied-plugin.json` is not a plugin.

**Checks.** Each manifest is JSONC, validated against `plugin-manifest.v1.schema.json` with Bedrock's `Serialization::ValidateJson`; problems carry the JSON pointer. The host then checks:

- `ied.api` against the host API version (1.0.0) with semver ranges (`^`, `~`, `>=`, `1.x`, exact);
- the runtime kind: `builtin` only from the install;
- required dependencies: loaded and in range, with no cycles. A plugin whose dependency fails fails too.

Problems go to the server log; the IED output source comes later.

**States.** `loaded`, `disabled` (the owner's switch, or the solution's `enabled: false`), `failed` (with its problems), `needsApproval`, `untrusted` (a local plugin of an untrusted workspace), or `overridden` (another plugin with the id won; `overriddenBy` names its source).

**Approval.** An app plugin loads only once the owner approved the SHA-256 of its folder: every file's path and bytes, in name order. A changed file needs approval again, and approvals go to the security log.

**Precedence.** Of the plugins with one id, the one from the strongest source that can load wins: project, then app, then built-in. An app plugin that awaits approval therefore leaves the built-in serving.

**The owner's choices** (disabled ids, approved digests) are kept in `<app data>/plugins.json`, written atomically.

| Method | Does |
|---|---|
| `plugins.list {wsId?}` | `{plugins: [{id, name, version, kind, source, state, overriddenBy?, problems, permissions, contributes: [point names], code?}]}`, with a workspace's local plugins when `wsId` is given (without it, also the `plugins` topic's snapshot; `plugins.changed` carries the same). `code` is a c4 plugin's running code (`docs/26` section 2): `{state: idle\|compiling\|active\|failed, problem?, builds}`, `problem` its diagnostics, its fault, or a new build that did not compile while the previous one runs |
| `plugins.contributions {wsId?}` | `{plugins: [{id, source, contributes, ui?}]}` for the loaded ones, in load order, `ui` the URL of the plugin's UI module: what the web client builds menus, commands, keybindings and languages from. With `wsId`, a loaded local plugin replaces a global one of its id. Each array point holds the manifest's entries, then those the plugin's code computed for the workspace (`docs/26` section 3). |
| `plugins.setEnabled {id, enabled}` | the plugin's summary after the change |
| `plugins.approve {id}` | approves the app plugin's current content |
| `plugins.reload` | reads every plugin folder again; code whose files changed, and code that failed, builds again |
| `plugins.call {wsId?, name, args?}` | `{result}`: calls the server binding `name` (`docs/26` section 4) that a plugin's code provides - one loaded for the workspace, or a built-in or app plugin without `wsId` - and waits for its answer (30 s); `not_found` when none provides it, `plugin_error` with the reason when its code refused, faulted or did not answer |

`GET /plugins/<id>/<path>` serves a loaded plugin's files (grammars, icons, UI modules) to a signed-in client, never one outside the plugin's folder; `GET /w/<wsId>/plugins/<id>/<path>` serves the plugin loaded for a workspace, its project-local plugins included (only while the workspace is trusted). `runtime.ui` must name a file in the plugin's folder by a path a URL carries as it is (letters, digits, `.`, `_`, `-`, `/`), or the plugin fails.

### UI modules (host API v1, browser side)

A plugin's `runtime.ui` names an ES module in its folder; `plugins.contributions` gives a loaded plugin's module as `ui` (`/plugins/<id>/<path>`). The web client imports each module once per page, calls its `activate(ied)` export (when it has one) before rendering, and renders a contribution's `view` (activity, tool window, status bar item) by calling the module's export of that name: `view(ctx)` fills `ctx.el` and may return `{dispose(), focus(), visible(shown)}`, or a promise of it (the editor waits for Monaco) - one that arrives after its tab closed is disposed at once (2026-10-23: such editors stayed alive, each following its document); `visible` hears each time the view is shown or hidden - its tab chosen or another chosen in its group, its activity shown or left, its phone pane opened or closed - and when shown, it is on the page with its scroll places back (the shell keeps them, `docs/15` "Docking model"), so a view that places itself (a chat goes to its end) does it there. `ctx` is `{el, ied, ref, wsId, tab}`, with `ref` the tab's ref (`docs/15`) and `tab` its handle: `setTitle(text)`, `setDirty(bool)`, `pin()` (keep a preview tab), `close()`. A view that throws, or a module that fails to load, shows its error in place and in a notification.

| Member of `ied` | |
|---|---|
| `client` | the protocol client: `request(method, params, {opId, signal}) -> Promise`, `subscribe(topic, {snap, evt, gone}) -> unsubscribe` (resubscribed after a resume or gap, `snap` called again), `newOpId()`, `clientId` (this tab, as leases and `by` fields name it) |
| `commands.handle(id, fn)` | `fn(args)` runs a contributed command; `commands.run(id, args)` runs any command; `commands.define({id, title, category, icon})` makes a command the module computes (the terminal's command per profile) - gone when the contributions are read again, so a module defines its own in `contributions.on` |
| `tabs.kind(kind, {view, title(arg), icon(arg), resource(arg)})` | a tab kind: refs `<kind>:<arg>` render with the module's export `view`; `resource` names the workspace file a tab shows (the context keys `resourcePath`, `resourceExtname`). A view's `ctx.tab` has `setTitle`, `setDirty`, `setIcon(spec)` (a manifest icon, `$(name~spin)` turning: a tab that shows a state), `pin` and `close`. A tab menu sets `tabRef` and `tabKind` for its items' when-clauses |
| `tabs.onClose(kind, fn)` | `fn(ref)` when the person closes a tab of `kind` in this window (Close, Close All, Close Others); another window's view of it is only released (the Browser tab closes its server page this way) |
| `tabs.open(ref, {preview, activity, end})` | opens or focuses a tab: one open already is shown where it is (its activity shown), a new one opens in the current activity's well when that takes its kind, else in the dock host that names its kind in `documents`, else in the first that takes any; with `activity` it opens in that dock host, leaving another it was in ("Move to <activity>" on the tab menu). `preview` is the VS preview tab (replaced by the next preview, kept once edited or double-clicked; the tab that replaces it takes its tethers over). In a dock host it opens in the document group with the focus, else in the one used last (`docs/15` "Tethered tabs"), after that group's active tab, or with `end` at the end of its strip, beside its "+" (a new chat) |
| `tabs.close(ref)` | closes a tab wherever it is (on a phone: the pane, or out of the back stack) |
| `tabs.replace(from, to)`, `tabs.partners(ref)` | `from` becomes `to` in its place - its group and position, active or not, its tethers (a Markdown preview following another file); the tabs tethered with `ref` |
| `tabs.state()`, `tabs.onChange(fn)` | `{open: [ref], shown: [ref], groups: [{activity, well, tabs, active}]}`: the tabs open in this window's layout (every dock host, those docked to the device's other windows too, `docs/15` "Windows"; a phone's pane and back stack), those shown (each group's active one), and the groups (a phone's: none). `onChange` calls `fn(state)` each time that changes and returns the function that stops it (the Chats list groups the open chats first) |
| `tabs.openBeside(anchor, ref, {tether, closes, size})` | opens `ref` in a document group beside `anchor`'s (a new one to the right when there is none, taking `size` of the width - a share, half by default); `tether` tethers them, `closes` closes `ref` with `anchor` (docs/15 "Tethered tabs") |
| `tabs.tether(lead, follower, {closes})`, `tabs.untether(ref)` | tethers two open tabs, or drops every tether of `ref` |
| `activities.badge(activityId, badge)` | a badge on the sidebar button (a phone's bottom-nav button) of one of the plugin's own activities: `{count?, tone?: "info" \| "warn", title?}` - the count in the tone's color, a dot without one, `title` added to the button's tooltip - or `null` to take it off (the Chat activity shows its chats in a turn this way, the Boards activity its boards' chats); on a phone an activity under More badges More (the counts added, warn when any warns) and its row there (the title) |
| `context.set(key, value)`, `context.get(key)` | context keys for when-clauses |
| `contributions(point)` | every loaded plugin's entries of a contribution point, in load order: `[{plugin: {id, base}, value}]` (the editor reads `languages` this way); `contributions.on(fn)` calls `fn()` each time they are read again (a plugin loaded or unloaded, the workspace trusted) or cleared, once every UI module is activated, and returns the function that stops it (the editor registers the languages a plugin brings later with Monaco this way) |
| `menus.show(menuId, at, args, options?)` | shows a contributed menu (e.g. `explorer/context`, `editor/context`) at a mouse event, an element or `{x, y}`; its commands get `args`. `options.rows` are the plugin's own rows for this showing, `{label, run, icon?, keys?, enabled?}`, ahead of the contributed ones with a line between (the editor's language-server fixes where it was right-clicked) |
| `workspace` | `{wsId, name, kind, root, trusted}` of the shown workspace; `workspace.on(fn)` for changes |
| `notify(text, level)` | a notification for every device (`server.notify`) |
| `report(message, error)` | a failure for this person (a toast and the console), attributed to the plugin |
| `toast(text, {level, action})` | news for this person only, with an optional `action: {label, run}` button (Undo after a delete) |
| `plugin` | `{id, base}`: the plugin's id and the URL its files are served under |

Shared components (`shared/ui-kit/`, served at `/ui-kit/`) are imported by URL: `import { h, icon } from "/ui-kit/dom.js"`. Among them: `tree.js` (a virtualized tree with in-place naming), `dialog.js` (`confirmDialog`, the one modal question), `imageview.js` (`showImage`, an image at its size over the page), `hovercard.js` (`hoverCard(el, build)`: rich content where a `title` would be plain text, shown while the pointer rests on the element or it has keyboard focus, not for a touch), `menu.js`, `docsync.js`, `ansi.js`, `markdown.js` (GitHub-flavored Markdown to elements).

## Contribution points

Grouped; full shapes in the schema.

| Group | Points |
|---|---|
| Shell | `activities` (sidebar icons + views; one without a `view` is a dock host - a document well and its tool windows - whose `documents` names the tab kinds its well takes, any when absent, `emptyWell` the commands its empty well offers first, and `newTab` the command its document strips' "+" runs, with that group focused - the menu `tabs/new` is that command plus the other ways plugins have to open a tab there, its rows' when-clauses read of that group's active tab, `docs/15` "Docking"), `toolWindows` (`{id, title, icon, view, activity, when}`, `phoneNav: false` to take no slot in the phone's bottom nav and where the default layout puts it: `defaultDock` - left, right, bottom, document -, `dockGroup` - tool windows of one dock and group share a tab group, another group of the dock goes beside it -, `defaultSize` - the share of the width or height a new group for it takes -, `autoHide` - it starts auto-hidden -, `open: false` - not in the default layout, its menu item opens it -, and `modes: {<mode>: {dock, group, size, autoHide, open}}` for a layout mode's default; `docs/15` "Window layouts"), `layoutModes` (`{id, title, when}`: a window layout of its own while `when` holds, as VS's debugging layout), `commands`, `menus`, `keybindings`, `statusBarItems` (`{id, alignment, priority, view, command, when}`: its view draws it, its command makes it a button - and a view whose instance has `click(event)` takes the button's clicks itself, a popup of its own such as the Claude usage card, leaving the command to the palette), `toolbarItems` (a view rendered in the toolbar after its commands: the task toolbar's dropdowns and buttons), `panels` (`{id, title, icon, view}`: the full-width dock under every activity, collapsible to its view's header row - the terminal dock; the first loaded plugin's), `terminalProfiles` (`{id, title, icon, argv, env, cwd, when}`: a kind of terminal New Terminal's menu offers, `docs/05` "Terminal profiles"), `settingsPages` (`{id, page, title, view, keys}`: a view that edits some settings, under its page in the settings window instead of the generic rows - `docs/07` "The settings window as built"), `outputSources` |
| Editor | `languages` (extensions, comments, brackets, auto-close, indentation, Monarch grammar, task comments, Markdown `fences`, `controlKeywords`), `outputLinks` (`{id, regexp, file, line, column?}`: the places a language's tools print, which the Output window underlines), `companionTabs` (`{kind, languages}`: a tab opened beside a document of those languages opened from outside IED), `semanticTokenColors` (`{languageId, label, rules}`: a server's token selector - a type, or a type and modifiers, `class.deduced` - to a `--syntax-*` theme token, raw colors rejected; the editor maps every semantic token of the language through the rule naming its type and the most of its modifiers, over LSP's standard names, and leaves a token no rule names to the grammar's color), `fileIcons` (`{extensions | fileNames, label | icon, color}`: how a file looks in every file list - up to four characters drawn in `color`, a theme token's name such as `--hue-teal` (raw colors rejected), the files of a pair told apart by their labels (a header `h`); or `icon`, a codicon or the plugin's own SVG, in the color; a file's own name beats an extension, a longer extension a shorter, a later plugin a tie), `projectIcons` (`{languageId, label, color, presets, buildSystems, markers}`: a project's tile in the Solution Explorer, found by the `language` its `.iedproj` names, else a preset or build system it uses, else a marker file in its root folder - `Cargo.toml`, `*.csproj`), `fileViewers` (`{id, title, patterns, view, priority}`: a plugin's own tab for files - `view` is a tab kind its UI module registers (`ied.tabs.kind`), opened as `<view>:<path>`; `patterns` are globs, matched against the file's name, or its workspace-relative path when one holds a `/` (`*`, `**`, `?`; any case); a `default` viewer is what opening the file anywhere does - the Solution Explorer, Go To All, `ied open` - the last loaded plugin's winning, an `option` one is only offered by Open With..., which also offers the text editor; a viewer whose plugin's UI is not loaded is skipped. UI modules ask `ied.files.viewers(path)`, `refFor(path)`, `open(path, {view?})`; the planning board's `.iedboard`, `docs/32`; the built-in viewers of pictures, textures, sound, video, PDFs, fonts and hex are `ied.filetypes`'s, `docs/33`), `snippets`, `headerSourcePairs` (`{extensions, searchPaths, follow}`: Toggle Header / Code File's pairs; with `follow`, a counterpart tethered beside its file follows the file its partner's group shows, docs/15 "Tethered tabs"), `fileNesting`, `spellDictionaries`, `fileOpener` (`{command}`: the command the shell runs with `{path, line, col}`, 1-based, for a file a launch URL names; the last loaded plugin's wins) |
| Build / debug | `lspProfiles`, `dapProviders`, `tools` (the programs a language needs - compiler, language server, debugger: where to find each, how to read its version, where a workspace pins one, how to install it; `docs/26` "Language tools"), `problemMatchers`, `testProviders`, `projectTemplates` (`{id, title, description, language, tags, into, files, steps}`: New Project's templates, `docs/03` "New projects"), `projectSystems` (`{id, label, detect, generate, add, remove, delete, move}`: the build system that owns a solution's projects - its steps change the build system's manifests, then `generate` writes the IED files again; `docs/03` "Managing projects"), `taskPresets` (toolbar presets; `extends` another, `problemMatcher` for every step naming none - `docs/26`) |
| AI | `toolCalls` (a command, a C4 function or a binding; a function or binding tool's `plan` says on its approval card what a call will do; `group` names its tool group, the plugin's id when absent; `approval: "ask"` makes every call ask the owner, in any permission mode, until a rule allows it - `docs/11`), `toolGroups`, `skills`, `systemMessageSections`, `aiDocs`, `aiHints`, `agentModes`, `aiUses` (`{id, title, description?, model, effort}`: what the chats the plugin starts are for - `chat.create`'s `use` - with the two settings of its own holding the default model and effort a chat of it runs on when it names none; Settings > AI > Defaults lists every one - `docs/04` "Defaults by use"), `mcpServers` (an MCP server whose tools the AI gets where the plugin is loaded, as an `mcp.servers` entry of its `id`; `${pluginFolder}` in its command, arguments and folder - `docs/04` "MCP"), `modelProviders`, `chatSlashCommands` - `skills`, `systemMessageSections`, `toolCalls`, `mcpServers` and `aiUses` are built (`docs/26` section 8, `docs/04` "MCP") |
| Infra | `settings` (JSON Schema with tier hints), `bindings` (provides/consumes), `sandboxProviders`, `sourceControlProviders`, `profilerImporters` (a command that converts a tool's traces, `docs/16` "Importers of other plugins") |

LSP profiles carry the quirk switches a family's servers need (`launchMode: staged`, `positionEncoding: bytes`, `requestIds: integer`, `refetchOnDiagnostics`, `codeActionsNeedClientFilter`), so the host's LSP client stays generic and a server's quirks live in its plugin (the C4 plugin needs `launchMode`, `refetchOnDiagnostics` and `codeActionsNeedClientFilter` since C4LSP's L1 and L2, `docs/17`).

## Bindings - composing plugins on plugins

A binding is a **named, versioned, schema-typed function or event** that one plugin `provides` and others `consume`:

- `editor.openFile { path, line?, column?, split? }` - git, chat, profiler and the AI's `ide_open` all jump to code through it.
- `editor.applyEdit`, `editor.getSelection` - inline AI and refactor tools.
- `terminal.run { argv, cwd, title }` - tasks, AI shell tool and humans share one implementation.
- `chat.inject { chatId, text }` - "inject commands into the chat", usable by any plugin.
- `tasks.run { task, vars }`, event `tasks.status` - the profiler starts capturing when a run launches.
- `orc.createGoal { workspace, title, ... }` - cross-workspace handoff (`docs/features/16`).

Rules: a consumer never imports a provider's internals; a missing *required* binding is a load error, a missing *optional* one degrades the feature visibly; events flow through the same registry. Bindings marked `aiExposed` can surface as AI tools; any binding can be a task step (`{ "binding": "..." }`) and a command handler. This is how the C4 plugin, a game-engine plugin and IED's built-ins cooperate without knowing about each other.

### Client bindings as built

A binding with `side: "client"` lives in the browser: the providing plugin's UI module implements it, any plugin's UI module calls it. The plugin API (`ied` in `activate`, `ctx.ied` in a view) has `ied.bindings`:

- `provide(name, fn)`: `fn(args)` answers a call (a value or a promise). Only a name the plugin's manifest lists under `bindings.provides` with `side: "client"`; anything else throws.
- `call(name, args)`: a promise of the provider's answer. Only a name the caller's manifest lists under `bindings.consumes`; it rejects with `not provided` when no enabled plugin provides it (the caller degrades: an optional binding's feature goes without). When no UI module provides the name but a loaded plugin declares it as a server binding, the call goes to the server (`plugins.call`).
- `has(name)`: whether a provider is there now (a UI module's, or a server binding a loaded plugin declares).
- `emit(name, data)` and `on(name, fn) -> stop`: an event binding (`kind: "event"`): the plugin that declares it emits, each consumer listening gets `data` (not while its plugin is unloaded). The first one: `editor.scrolled {path, line}` (the top line shown, 0-based with the fraction scrolled past), which the Markdown preview follows.

The first one: `editor.colorize {languageId | path, lines}` -> `[html]`, from the editor plugin (Monaco's tokenizers and the theme's colors), consumed optionally by the git plugin's diffs, the Markdown preview's fenced code and the chat's replies (fenced code and change diffs). On a page where no editor has been made yet, it makes and drops one out of sight first, since Monaco writes the CSS of its token colors only for its first editor.

A client binding's arguments are the caller's own JavaScript values, so they may carry an element or a function. The chat plugin's Model menu for another plugin's chats (`plugins/chat/ui/modelmenu.js`, consumed optionally by the editor's inline chat, `docs/04` "Inline chat"): `chat.modelMenu {at, wsId?, use, model?, effort?, now?, defaultEffort?, onChange}` -> `{close}` shows the menu at the element `at` and gives the caller each pick, `{model}` (`""` its default; the menu closes) or `{effort}` (`""` the default), to keep on its chat (`chat.set`) or for the chat it will make (`chat.create`); `chat.modelLabel` (the same choice without `at` and `onChange`) -> `{model, effort, title}` is what the caller's button names. The editor plugin's text editor in another plugin's view (`plugins/editor/ui/embedded.js`, consumed optionally by the task board's scratch pad, `docs/36` "The scratch pad"): `editor.embed {el, wsId, ref, text, languageId?, path?, placeholder?, wordWrap?, label?, onEdit, onKey?, onSave?, menu?}` -> a handle. It is Monaco as a document tab has it - the workspace's editor settings (white space, line numbers, minimap, font; `wordWrap` when given wins over the setting), the editor's keys (`docs/15` "The editor's keys") and its right-click menu - on text the caller keeps: the caller's own `DocumentSync` (or none) feeds it with `setText(text)`, `applyRemote(changes)` and `setReadOnly(readOnly, reason?)`, and `onEdit(changes)` gets each edit typed, in the protocol's form (`docs/10`). The handle also has `text()`, `selection() -> {from, to, carets}` (the main caret's, as offsets in the text, and how many carets there are), `replace(from, to, text)` (as if typed: one undo step, the caret after it), `select(from, to)`, `indentLines()`, `focus()`, `hasFocus()` and `dispose()`. `onKey(event)` sees each key first and returns true for a key it took; `onSave()` is what Save (Ctrl+S) does while it has the focus; `menu()` gives rows for the top of its right-click menu. It knows no file: no language server, breakpoints or inline chat, and the right-click menu's rows that need them are not shown.

### Server bindings as built

A binding with `side: "server"` (the default) is answered by the providing plugin's C4 code (`PluginContext::Provide`, `docs/26` sections 2 and 4), on that plugin's thread. Another plugin's code calls it with `IED::CallBinding`, a UI module with `ied.bindings.call`, the owner through a command whose contribution names the `binding` (no UI handler needed: the command palette runs it through `plugins.call`), and the AI through a `toolCalls` entry with `binding`. Its answer is JSON; a provider that refuses, faults or takes more than 30 s answers `plugin_error`. An entry with `"master": true` is answered by the plugin's code in the master server, wherever the caller runs, and a workspace server asks the master for any binding its own plugins' code does not provide (`docs/26` "Servers", `docs/01` "Processes").

### Icons in the UI API

`ied.icons` draws what the plugins' `fileIcons` and `projectIcons` describe, so every file list looks the same and no UI module knows a language: `file(name)`, `fileSpec(name)` (for a tab kind's `icon`), `folder(open)`, `project(project, rootNames)`, `needsMarkers(project)` (whether its root folder's names decide it), `solution()`. Each returns an element sized like a codicon (`extraClass` "sm" or "lg" as for `icon()`).

## Skills and AI tools

- **Skills:** markdown `<name>/SKILL.md` with frontmatter (`name`, `description`, optional `keywords`, `triggers`, `tools`) - format in `shared/host-api/README.md`. Sources: `.ied/skills/` (committed), app-tier skills, plugin `skills` paths. The AI gets an index and searches/loads bodies on demand (`docs/04`).
- **Tool calls:** declared in the manifest with JSON schemas, class (read/write/exec/net/meta), group and a binding that implements them. The host runs permission checks and approvals (`docs/11`) and renders them live (`docs/13` for the built-in catalog).

## Permissions

Declared in the manifest (`fs.read`, `fs.write`, `fs.watch`, `process.spawn`, `terminal`, `net.egress`, `net.listen`, `ai.invoke`, `ai.tools`, `ai.context`, `lsp`, `dap`, `git`, `sandbox`, `profiler`, `secrets`, `settings.write`, `workspace.open`, `workspace.projects`, `server.relaunch`, `ui.notifications`, `ui.clipboard`, `ui.externalLinks`), shown before enabling, enforced at the plugin API (`src/api/`) for a plugin's C4 code (`docs/26` section 2: a courtesy, not a sandbox, since the code runs in the server). A permission increase on update requires re-approval. UI modules run with full client privileges, so they are exactly as trusted as their plugin; untrusted third-party UI uses the sandboxed iframe view kind (`docs/11`).

## Open items

- Freeze the manifest schema after owner review (M0).
- Typings generation (`ied.d.ts`) for UI modules from `shared/host-api` (M11).
- The package model, the C4 plugin API and the language plugins: `docs/26`.
