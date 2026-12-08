# 07 - Settings and theming

## Purpose

Two things: the settings tier model (what lives where, who wins) and the visual language (dark, grayscale, color only with meaning). Features: `docs/features/14-settings.md`, `docs/features/02-shell-and-layout.md`.

## Settings tiers

| Tier | Location | Scope | Examples |
|---|---|---|---|
| **Shared** (read only) | `<app data>/shared/settings.json`: the master's mirror of the config server `configServer.url` names (`docs/35`) | every IED of the owner's that follows that server | the local models' profiles (`ai.models`, kept current by a server plugin), defaults the owner wants everywhere |
| **App** (User) | `%APPDATA%/IED/settings.json` (+ `keybindings.json`) | this owner, all workspaces | model profiles, the programs IED runs (`cpp.clangd.path`, `nuke.command`, `terminal.shell`), keybindings, the editor's look, Claude, web search and Tor, how long things idle |
| **Solution** | `<solution>/.ied/solution.json` (or `.ied/solutions/<Name>.json` when several solutions share a folder) - committed | this solution on every machine | the AI's defaults by use and default model, what AI edits do (format, diagnostics), sub-agents, which language servers run and clangd's arguments, git's pull mode, the profiler's target frame rate |
| **Project** | `<solution>/.ied/projects/<Name>.json` - committed | one project | MCP servers; a project-local plugin's settings |
| Workspace state | `<solution>/.ied/local/` - gitignored; for a folder or file workspace `<app data>/workspaces/<key>/` (opening a folder writes no state of this machine's into it, only its `.ied/skills/` - see "A workspace's `.ied/`" below; `key` the first 16 hex digits of the SHA-256 of the folder's path compared without separator kind, and without case on Windows - on Linux, whose names have case, the path as spelled; a folder's state an older Linux build kept under its case-folded key moves under its own when it opens). A workspace-relative path under `.ied/local/` names a file there wherever it is - the protocol (`fs.*`, `GET /w/<wsId>/files/`), plugins (`IED::WorkspaceFile`, `docs/26`), the AI and the clients use the one path. What an older server kept of IED's own in a plain folder's `.ied/local/` moves there when the folder opens (a folder holding a solution file keeps the solution's); a build's `lsp-options` stay. A folder made a solution (`docs/03` "Managing projects") keeps its app-data state while it stays open, and that state (chats, layouts, breakpoints, selections, the browser's, captures) moves into the solution's `.ied/local/` when it next opens, what the solution has already kept | this machine | layouts per device class, open documents, toolbar selections, startup project, breakpoints, bookmarks, chats and their media, the browser's pages and shots, GPU and profiler captures |

Rules:

- Every setting declares allowed tiers and a merge kind (replace / deep-merge object / append list) in its schema (`x-ied-tiers`, `x-ied-merge`). The effective value is computed per resource (the project owning a file).
- The **Shared** tier lies under the App tier (default < Shared < App < Solution < Project, 2026-11-13): it may set what the App tier may, except a setting whose schema says `"x-ied-shared": false` (where IED finds its config server, `configServer.*`); a key no plugin of this machine declares is no problem there (the config server serves every machine). It is never written by `settings.set`: the config server's own `settings.json`, and what its server plugins publish, are its source (`docs/35`).
- Security-relevant settings can only be *tightened* by repo tiers (a cloned repo cannot widen AI permissions or egress beyond the owner's app tier). Not built yet for any tier, the Shared one included.
- Validation is visible: invalid values show in the settings window and as Error List entries pointing at the JSON line; the previous valid value stays in effect.
- Settings files are watched (git pull, hand edits apply live) and written preserving comments.
- **Secrets never live in settings files**: settings reference `{ "secret": "<name>" }` (the master's secret store, DPAPI-encrypted, `docs/11` "Secrets") or `{ "env": "VAR" }` (the IED server's environment). As built (2026-11-21), `configServer.token` reads both (Settings > Environment > Config Server stores the token, `docs/35`); `ai.models` API keys and `mcp.servers` env and headers read only `{ "env": "VAR" }` yet.

### A workspace's `.ied/` (2026-11-13)

Owner, 2026-11-13: "opening IED in a folder should still create the .ied folder for skills and scratch pad." A folder or
a solution the owner opens gets `<root>/.ied/skills/` at once, made by its workspace server when it is missing
(`src/services/IedFolder.cf`; unit `server.iedfolder`; server checks `test_layouts`, `test_trust`, `test_servers`,
`test_watching` - made before the folder is watched, so no client hears of it as an outside change), so
the owner and the AI see where the workspace's own skills go (`docs/04` "Skills"). It is the committed part of `.ied/`
only: a folder's per-machine state still lives in the app data (the "Workspace state" row above), and trusting a folder
still writes nothing into it. A file opened on its own (its folder a hidden lightweight workspace) and a folder a plugin
opens (developer mode's IED source) are left as they are; a folder that cannot take it (read-only, or a file named
`.ied`) opens all the same, the reason in the IED output. The chat's scratchpad (`features/07` F-CHT-70, not built yet)
is the other thing the owner named: it keeps its notes in the workspace's `.ied/` when it is built.

### Which tier a setting belongs in (2026-11-11)

Owner, 2026-11-11: "because we have the ability to override settings per solution and project we should properly think
about what settings it even makes sense to override." A tier is allowed only where a value there means something and
cannot hurt; a setting with no `x-ied-tiers` could be set in every tier, so **every built-in setting names its tiers**
(`tools/schema-check` fails a built-in plugin whose settings schema leaves one out; a project-local plugin's settings,
which only the workspace's tiers know, keep the every-tier default).

- **User only** - what is about you or this machine:
  - *a program on this machine* - a path, a command, a folder of tools (`*.path`, `cpp.clangd.path`, `go.gopls.path`,
    `nuke.command`, `terminal.shell`, `browser.executable`, `tor.executable`, `webfetch.curl`, `websearch.python`,
    `gpu.nativeFolder`, `ai.claude.command`, `c4.toolchain`): it differs from machine to machine, and a repository that
    could set it would make IED run what the repository names;
  - *how IED looks and behaves for you* - the editor's view, keybindings, notifications, the chat panel's rows, snapping
    on a board, following a live capture, developer mode, which terminal profile New Terminal runs;
  - *your accounts, network and privacy* - model profiles and their endpoints (`ai.models`), Claude and its pacing, web
    search, fetch, Tor, permission rules (`ai.permissions`: a repository may only ever tighten them, not built yet);
  - *this machine's resources and your own budget* - how long a language server, MCP server, page, chat or Tor idles,
    how often packages are fetched, a turn's step budget, sending every tool, how long deleted chats are kept, resuming
    interrupted turns, the GPU replay's debug layer and timing repeats.
- **User or Solution** - what the codebase decides for everyone who opens it, the same for all its projects:
  the AI's defaults - `ai.defaultModel`, `ai.fallbackModel` and each use's model and effort (`docs/04` "Defaults by use";
  a model a machine does not have falls back to the default chain), sub-agents (`ai.agents`, merged by name) -; what an AI
  edit does (`ai.edits.*`); which language servers run (`*.languageServer`) and clangd's arguments; git's pull mode and
  how deep repositories are looked for; the profiler's target frame rate.
- **Solution only** (2026-11-19) - what a repository declares about itself: its privacy (`ai.privacy.noCloudModels`,
  `ai.privacy.hiddenChats`, `ai.privacy.noWeb`, `docs/04` "Three settings, each its own"), a floor every chat of it
  keeps and can only add to. Not the User tier: tiers replace, so a solution's `false` would undo a User `true` - a
  repository widening the owner's privacy, which this section's rule above forbids.
- **Project too** - only what IED reads per project (the project owning a file or a task): `mcp.servers`. A setting
  read per workspace would ignore a project's value, so it does not offer the tier.

| Setting | Tiers |
|---|---|
| `lsp.idleStopMinutes`, `keyboard.bindings` | User |
| `configServer.url`, `configServer.token`, `configServer.certificate` (`docs/35`) | User, never Shared |
| `ai.models`, `ai.permissions`, `ai.maxSteps`, `ai.resumeInterrupted`, `ai.tools.loadAll`, `ai.chats.keepDeletedDays`, `ai.chats.offloadAfterMinutes`, `ai.chats.notify`, `ai.chats.panelRows`, `ai.claude.*` | User |
| `ai.defaultModel`, `ai.fallbackModel`, `ai.agents`, `ai.chats.model`, `ai.chats.effort`, `ai.edits.*` | User, Solution |
| `ai.privacy.noCloudModels`, `ai.privacy.hiddenChats`, `ai.privacy.noWeb` | Solution |
| `board.snap` / `board.ai.model`, `board.ai.effort` | User / User, Solution |
| `browser.*`, `developer.enabled`, `editor.*`, `gpu.*`, `terminal.*`, `tor.*`, `webfetch.*`, `websearch.*` | User |
| `c4.toolchain`, `cpp.clangd.path`, `cpp.lldb.path`, `git.path`, `go.path`, `go.gopls.path`, `go.delve.path`, `rust.analyzer.path`, `rust.cargo.path`, `nuke.command`, `nuke.packages.fetchMinutes` | User |
| `c4.languageServer`, `cpp.languageServer`, `go.languageServer`, `rust.languageServer`, `cpp.clangd.arguments` | User, Solution |
| `git.scanDepth`, `git.pullMode` | User, Solution |
| `mcp.servers` / `mcp.idleMinutes` | User, Solution, Project / User |
| `profiler.port`, `profiler.followLive` / `profiler.targetFps`, `profiler.ai.model`, `profiler.ai.effort` | User / User, Solution |

Changed on 2026-11-11 from what was there: 26 settings that named no tier (every program path among them) became User or
User and Solution; `lsp.idleStopMinutes`, `mcp.idleMinutes`, `ai.maxSteps`, `ai.resumeInterrupted`, `ai.tools.loadAll`,
`ai.chats.keepDeletedDays`, `ai.chats.offloadAfterMinutes` and `ai.chats.panelRows` became User only (a machine's
resources, your budget, your view); `ai.agents` gained the Solution tier. No solution or project file of the owner's set
any of them.

### Settings on the wire (M1)

**Where settings are declared.** A plugin's `contributes.settings.schema` names a JSON Schema in the plugin. Each of that schema's top-level `properties` is one setting, keyed by its full dotted name (`"editor.tabSize"`). A property carries its own schema plus:

- `default`;
- `x-ied-tiers` (the tiers it may be set in; default all - a built-in setting always names them, "Which tier a setting belongs in");
- `x-ied-merge`: `replace` (the default), `merge` (objects are merged member by member, deeper tiers winning) or `append` (lists are concatenated, app first);
- `x-ied-shared: false` when a config server may not set it in the Shared tier (`docs/35`; default true).

A key claimed by two plugins belongs to the first one loaded; the second gets a plugin problem. The app tier knows the settings of global plugins (built-in and app). A workspace's tiers also know those of its loaded project-local plugins, so a repository's language plugin brings its settings with it once the workspace is trusted.

**Tier files.** Each is a JSONC object of `"<key>": value` members:

| Tier | File |
|---|---|
| `shared` | `<app data>/shared/settings.json`: written by the master's mirror of a config server only (`docs/35`) |
| `app` | `<app data>/settings.json` |
| `solution` | `<workspace root>/.ied/solution.json` (a folder workspace's tier too) |
| `project` | `<solution root>/.ied/projects/<Name>.json` (with solutions) |

**The effective value** of a key for a workspace starts from its `default`, then applies shared, app, solution and project in that order, each by the key's merge kind.

**Problems** are kept per tier file, each with its line:

- not JSONC;
- an unknown key;
- a key set in a tier its `x-ied-tiers` leaves out;
- a value its schema refuses.

An invalid value is ignored and the last valid value from the same file stays in effect. It is never silently defaulted.

**Live.** Tier files are watched: the app and shared files by the app data's watcher, a workspace's by the workspace's. A change re-reads the file, bumps its revision and publishes `settings.changed`.

**Writing** edits the file's text in place: a member's value is replaced, a new member goes after the last one, and a reset removes the member with its comma. The file's comments and layout survive. Writes are revision-checked: a write naming an old revision gets `conflict {revision}`.

| Method | Does |
|---|---|
| `settings.schema` | `{settings: {<key>: {plugin, schema, default, tiers, merge, page?}}}` |
| `settings.schema {wsId?}` | the same, for a workspace's catalog |
| `settings.get {wsId?, project?}` | the snapshot of `settings:<wsId>`, or `settings:app` without a `wsId`; with `project`, the values that project's files get (its tier last) |
| `settings.set {tier, wsId?, project?, key, value, expectedRevision?}` | `{revision}`; `tier` is `app`, `solution` or `project` (with `project`). `bad_request` for an unknown key, a tier the key does not allow, or a value its schema refuses. |
| `settings.reset {tier, wsId?, project?, key, expectedRevision?}` | `{revision}`: the member is removed from that tier's file |

Topics are `settings:app` and `settings:<wsId>`. The snapshot is:

```
{tiers: {shared, app, solution: {file, revision, problems: [{line, key?, message}]}},
 projects: {<Name>: <tier state>},
 values: {<key>: {value, source}}}
```

`source` is `default` or the tier that last set the key (`shared` included; the settings window says "Shared"). `settings.changed` carries the same. `settings.set` and `settings.reset` take no `shared` tier.

## The settings window

The bottom sidebar icon opens Settings **over the shell** (owner, 2026-11-11: "re work the settings to be an overlay rather then a tab in the text editor"; it was a docked view before), styled like Visual Studio's *Tools > Options*: a tree on the left (Environment, Keyboard, Text Editor > per language, Projects and Solutions, Build and Run, Debugging, AI > Models / Groups / Routing / Privacy / Prompts / Skills / MCP, Web and Egress, Source Control, Terminal, Sandbox, Profiler, Plugins, Accounts, Remote Access, Diagnostics), a tier selector (User / Solution / Project) at the top, search, and "edit as JSON" per tier. Every row shows the effective value, which tier set it, and override/reset actions. Pages render from plugin JSON Schemas; dedicated editors exist for model groups, keybindings, plugins and remote access.

### The settings window as built

Settings (the Manage menu's Settings, Tools > Settings, the phone's More sheet or the palette; Ctrl+, stays Visual Studio's Go To All in a workspace) is **an overlay over the whole shell** (`frontend/src/shell/settingsoverlay.js`), not a tab: a panel over a veil, the shell dimmed behind it, a full-screen sheet on a phone. Its title bar names the workspace whose tiers it edits and has Close. Changes apply as they are made - the server owns them, there is nothing to OK or Cancel - so Esc, Close or a click on the veil closes it and the focus goes back where it was; Tab stays inside it, and the shell's keys wait while it is up (its own work: Ctrl+E, the fields'). It opens on the page it was left on, per device (`localStorage` `ied.settings.page`), unless it is asked for another; showing another workspace closes it. A layout that kept a `shell:settings` or `shell:keys` tab from before opens the settings and lets the tab go. Inside it: search (Ctrl+E), **Modified only** (the settings set in some tier), Expand all and Collapse all, the tier being edited (User = app, Solution, Project with the project chosen), and the tree of pages, a branch with pages under it folding (its chevron, or Left and Right) and showing how many of its settings are set. A page is a settings contribution's `page`; the first slash nests (`"Text Editor/C/C++"` is C/C++ under Text Editor). **On a page the settings are in groups that fold** (owner, 2026-11-11: "we should also be able to colapse the groups"): a key's group is its schema's `"x-ied-group"` when it names one, else the key's middle part (`ai.chats.keepDeletedDays` is in Chats, `ai.claude.command` in Claude, a two-part key like `ai.maxSteps` in General, which comes first); each group's head says how many settings it has and how many are set, and a group folded stays folded on that device (`ied.settings.folded`). A page with one group shows its rows without a head. Search lists what it finds by page, each page's head opening it, and finds a page by its title too. A row set in some tier is marked at its left edge; its menu (the right button) copies its id or its value as JSON and resets it in the edited tier. Each row is a setting: its title from the key (`cpp.clangd.path` reads Clangd Path), the key, the description, a control from the schema (a checkbox for a boolean, a list for an enum, a field for a string or a number, a JSON box for the rest; Enter or leaving the field writes, Escape restores), the tier that set the value in effect, Reset when the edited tier sets it, the tiers it may be set in when that is not the edited one, and the tier files' problems for the key with their lines. A refused write shows the server's reason with the schema's problems ("-1 is less than minimum 0"). A key a plugin's own page edits (`settingsPages[].keys`) is found by the search but set on that page: its row there is a button that opens it, so the page decides whether and how it is shown (developer mode's switch only where IED is built from source, `docs/28`).

`shell.settings` takes `{page?, tier?, project?}`, and Solution Explorer's Settings... uses the last two to land on the row's tier (`ied.explorer.projectSettings`): a project's row the Project tier with that project picked, the solution's row the Solution tier. The window itself answers `show(page, tier, project)`; with nothing to change it is only shown. In a workspace it reads and writes its tiers through `settings:<wsId>` and `settings.schema {wsId}`.

**Without a workspace** (owner, 2026-10-26: "we should be able to edit user settings without haveing a project open"): Settings - the start page's own Settings button, Tools > Settings, the sidebar's Manage menu, Ctrl+, there - shows the same overlay over the start page. It edits the User tier, the only one there is: `settings:app`, `settings.schema {}` (every global plugin's settings), `settings.set`/`reset` with tier `app` and no `wsId`. The plugins' own pages are there too: the window reads `plugins.contributions {}` and imports the UI modules of those with `settingsPages` without activating them (a workspace's window activates the same module later), and a page factory brings its own stylesheet; a page that needs a workspace's state must work without one (Models' Test connection asks `ai.probe` with no `wsId`: the app tier's models). Opening a workspace closes it. e2e `settings_without_a_workspace` and `settings_overlay_groups` (desktop and phone), unit `settings.test.js` (groups, search by page) and `startpage.test.js`.

The shell's own pages are drawn the same way: Environment > Keyboard (`keyboard.bindings`), Environment > Config Server (`configServer.*`, always the User tier: the config server this IED follows, its token in the secret store, and what it shares live - `docs/35` "Settings > Environment > Config Server"), Environment > Machines (`machines.enabled`, `machines.projects` and the machines plugin's `machines.autoUpdate`, always the User tier: this machine's place among the owner's machines of that config server, the projects it exposes, and every machine with its IED build and Update - `docs/37` "Settings > Environment > Machines") and Languages > Tools, the workspace's language tools with their installs (`docs/26` "Language tools"; it edits no setting - a tool's path override is its plugin's setting under Text Editor, empty by default: `go.path`, `go.gopls.path`, `go.delve.path`, `rust.cargo.path`, `rust.analyzer.path`, `cpp.clangd.path`, `cpp.lldb.path`, each "Empty: the one IED finds"). The terminal's `terminal.defaultProfile` (Settings > Terminal, User tier; New Terminal's Default Profile submenu writes it) names the terminal profile New Terminal runs (`docs/05` "Terminal profiles").

A plugin draws its own editor for some keys with a `settingsPages` contribution (`docs/02`): it goes under its page, those keys leave the generic rows, and its view gets `ctx.settings` - `keys`, `schema(key)`, `value(key)` (`{value, source}`), `tier()`, `set(key, value, tier?)` (the error to show, or null), `reset(key, tier?)`, `row(key)` (the window's own row for a key, for a page that draws only some of its keys its own way; drawn again by the page on a change) and `onChange(fn)`. The chat plugin's Models is one (Model Groups went with model groups, 2026-11-11) (`docs/04` "As built"), and its Claude page draws `ai.claude.paceDays` (Every day / Work days only) and `ai.claude.workDays` (a toggle per day) its own way and the window's rows for `ai.claude.command` and `ai.claude.usageRefreshMinutes` (`docs/04` "The work week"), and Environment > Developer draws `developer.enabled` with `row` above its desktop build (`docs/28`). On a phone the overlay fills the screen and the tree is a row of pages above the page.

### MCP servers

The `ied.mcp` plugin's (`plugins/mcp/settings.schema.json`, Settings > AI > MCP Servers, `docs/04` "MCP"): `mcp.servers`
(app, solution and project tiers, merged member by member - a deeper tier's entry of a name replaces the one above it; each
`{command, args?, env?, cwd?}` or `{url, headers?}` with `enabled`, `permission` - ask, auto, read -, `preload`, `privacy`,
`timeoutSeconds`, `startSeconds` and `exclude`; a value of `env` or `headers` may be `{"env": "NAME"}`, read from IED's
environment, so no secret is written in the file) and `mcp.idleMinutes` (app, solution; 10). The page lists the workspace's
servers live with their state, tools, resources and output, and adds, edits, turns off and removes User-tier ones; a
solution's or project's servers are changed in their file, and a plugin's (`mcpServers`, `docs/02`) by an `mcp.servers`
entry of its name.

### Host settings

The host declares a few settings of its own next to the plugins': `shared/host-api/schemas/host-settings.v1.schema.json`, owner `ied`, page Environment, read from the install (`--home`) and listed first in `settings.schema`:

- `lsp.idleStopMinutes` (app tier - this machine's memory, "Which tier a setting belongs in" -, 10): a language server none of whose documents a window shows for this many minutes stops and gives its memory back; it starts again when one is shown or asked about; 0 keeps servers running (`docs/24` "Lifecycle").
- `workspaces.reopen` (app tier, true): a master that starts - a relaunch onto a new install, `ied stop`, a crash, the next sign-in - opens again every workspace that was open when it stopped, each with its own id, windows on it or not (`docs/10` "Workspaces"); off, only what a window or `ied` asks for opens.
- `keyboard.bindings` (app tier): the owner's keyboard shortcuts, `[{command, key?, when?, args?, remove?}]`. An entry with a `key` adds that key (or chord) to the command; one with `remove: true` takes the command's default `key` away, or every default key when it names none. The owner's bindings come after the shell's and the plugins' and so win; the shell applies them as the app tier changes (`settings:app`), in every window. Settings > Environment > **Keyboard** edits them (Help > Keyboard Shortcuts opens it): every command with its keys, searchable, "Only what I changed"; Add records a key or a two-key chord (Enter adds, Escape cancels; the commands that already have it are named) with a when-clause defaulting to the command's first default's - the commands named are those with the key under the same when-clause, or under one that holds wherever the other does (`whenCovers` in `frontend/src/shell/when.js`: an editor key's `(activeTabKind == 'doc' || embeddedEditorFocus) && !inlineChatFocus` meets a document's `activeTabKind == 'doc' && !inlineChatFocus`); a key's x takes it off (a default shows struck through until its command is reset); Reset drops everything the owner said about the command.

### The editor's settings

The editor plugin's (`plugins/editor/settings.schema.json`, Settings > Text Editor, app tier, applied to open editors as they change): `editor.renderWhitespace` (all by default - owner 2026-10-21; trailing, boundary, selection, none; View White Space, Ctrl+R, Ctrl+W, flips all/none), `editor.wordWrap` (off; Word Wrap, Ctrl+E, Ctrl+W, flips it), `editor.lineNumbers` (on, relative, off), `editor.minimap` (on; never on a phone), `editor.stickyScroll` (on), `editor.fontSize` (0: the theme's; Ctrl+Shift+. and Ctrl+Shift+, zoom for a while) and `editor.bracketPairColorization` (off: color in code carries a token's kind).

## Theme

**Dark only.** Grayscale base; color only where it carries meaning; every color is a token in `frontend/css/theme.css`, which is authoritative for the values below. Plugins must use tokens - raw hex values in plugin CSS or color contributions are rejected at validation (the `semanticTokenColors` contribution maps token types to `--syntax-*` names, never to colors). The values were checked on the M0 static mocks (`frontend/mocks/`, screenshots at 1920x1080, 1366x768 and 390x844); `frontend/mocks/00-tokens.html` shows every token with its live value.

### Grayscale ramp

| Token | Value | Use |
|---|---|---|
| `--bg-0` | `#0e0e0e` | app chrome background, sidebar |
| `--bg-1` | `#141414` | panels, tool windows, Solution Explorer |
| `--bg-2` | `#1a1a1a` | editor and document surfaces |
| `--bg-3` | `#222222` | hover, raised rows, input fields |
| `--bg-4` | `#2c2c2c` | inactive selection, pressed |
| `--border-0` | `#262626` | separators |
| `--border-1` | `#363636` | input borders, focused panel edges |
| `--text-0` | `#e8e8e8` | primary text |
| `--text-1` | `#b4b4b4` | secondary text, labels |
| `--text-2` | `#808080` | tertiary, line numbers, placeholders |
| `--text-3` | `#565656` | disabled |
| `--focus` | `#d0d0d0` | focus ring (grayscale; 1 px) |
| `--selection` | `#3a3a3a` | text selection background |
| `--selection-active` | `#474747` | selected row in the focused list |

### Semantic accents (the only UI colors)

| Token | Value | Meaning |
|---|---|---|
| `--accent-saved` | `#5aa65a` | changed and saved (margin), success, passed tests |
| `--accent-unsaved` | `#d4b13c` | unsaved changes (margin, tab dot) |
| `--accent-error` | `#d9534f` | errors, failed builds/tests/tool calls |
| `--accent-warn` | `#d08a3a` | warnings |
| `--accent-info` | `#4a8fd6` | information, links, "building" status |
| `--accent-ai` | `#9a85cf` | AI-originated content (AI edit markers, thinking headers), used sparingly |
| `--accent-debug` | `#c0679a` | debugging state (status bar while debugging, current-statement marker) |

Accents are used at low area (thin bars, dots, icons, 1-2 px markers), never as large fills, so the UI reads grayscale with meaning "delicately" highlighted as the plan asks. Derived backgrounds (`--tint-*`, diff backgrounds, status bar states) are `color-mix()` tints of the accents, never new hues. Primary buttons are inverted grayscale (`--inverse-bg` / `--inverse-text`), not blue.

### Syntax tokens

Syntax colors carry meaning (token kinds), so they are a sanctioned palette (`docs/99` #16). Every kind has a color token plus `-weight` and `-style` companions (`--syntax-keyword`, `--syntax-keyword-weight`, `--syntax-keyword-style`, ...), and `--syntax-plain` colors untokenized text.

Two palettes ship:

- **Visual Assist X** - the default (owner decision, 2026-10-19). Values are C4Assist's `c4-visual-assist-dark` theme, so C4 code looks the way it did with C4Assist:

| Token | Value | Kind |
|---|---|---|
| `--syntax-keyword` | `#569cd6` | keywords and built-in types (`int32`, `string`) |
| `--syntax-control` | `#d8a0df` | control flow (`if`, `for`, `return`) |
| `--syntax-type` | `#ffd700` | user types (class, struct, enum, type parameter) |
| `--syntax-function` | `#ff8000` | functions and methods |
| `--syntax-variable` | `#bdb76b` | variables |
| `--syntax-parameter` | `#bdb76b` | parameters |
| `--syntax-member` | `#bdb76b` | fields and properties |
| `--syntax-constant` | `#b8d7a3` | enum members, constants (VS dark value; C4Assist leaves it to the base theme) |
| `--syntax-namespace` | `#b5cea8` | namespaces |
| `--syntax-macro` | `#bd63c5` | macro names where defined and where used (`SOME_MACRO` in `#define SOME_MACRO`), C4 attributes |
| `--syntax-preprocessor` | `#9b9b9b` | directives: `#define`, `#include`, `#if`, C4's `include` (Visual Studio's preprocessor keyword gray; owner choice 2026-10-21); code a preprocessor condition leaves out |
| `--syntax-string` | `#d69d85` | strings |
| `--syntax-number` | `#b5cea8` | numbers |
| `--syntax-comment` | `#57a64a` | comments |
| `--syntax-operator`, `--syntax-plain` | `#b4b4b4` | operators, plain text |
| `--syntax-invalid` | `var(--accent-error)` | invalid tokens |

- **Grayscale** - luminance, weight and italics only; a per-user choice (`data-syntax="grayscale"` on the root or on any subtree).

Language plugins map their server's semantic token legend onto these names with `semanticTokenColors` (`docs/02`; the C4 plugin's in `plugins/c4/ied-plugin.json`, clangd's in `plugins/cpp`, rust-analyzer's in `plugins/rust`). Grammar (Monarch) tokens map by name: `keyword.directive` is the preprocessor gray, an `#include`'s path a string, a grammar's per-keyword control-flow names (`keyword.return`) the control color. Monaco's theme, the xterm/ANSI palette and the Output window are generated from the same tokens, so editor, terminal and chat cannot drift. Tokens a generator reads (syntax, ANSI, terminal) are plain hex or `var()` of plain hex; `color-mix()` is only for CSS-only tints.

### Prose

Markdown read at length - the chat's replies - is a third sanctioned palette (owner, 2026-10-22: "more color from the AI output like there is in Claude Code", pleasant in a dark room). Its colors mean which Markdown element: warm for structure (headings, list markers), cool for code, so a reply scans by shape. Body copy is softer than `--text-0` and set larger and looser than the dense UI; fenced code uses the syntax tokens (through the editor's colorizer).

| Token | Value | Use |
|---|---|---|
| `--prose-text` | `#d4d4d4` | body copy (VS Code's editor foreground: bright enough, no glare) |
| `--prose-strong` | `#f0f0f0` | bold, table headers |
| `--prose-heading` | `#e6c384` | headings (warm sand) |
| `--prose-marker` | `#c9a86a` | list bullets and numbers, task boxes |
| `--prose-code` / `--prose-code-bg` | `#b1b9f9` / its 9% tint | inline code (Claude Code's lavender) |
| `--prose-link` | `#7aaee6` | links (a lighter `--accent-info`, readable on the dark surface) |
| `--prose-quote` / `--prose-quote-bar` | `#a6a6a6` / the heading's 45% tint | block quotes |
| `--prose-rule` | `var(--border-1)` | horizontal rules |
| `--prose-font-size` / `--prose-line-height` | `14px` (15 px on a phone) / `1.6` | prose type |

### Other token groups

`frontend/css/theme.css` holds these too; the names are the contract, values are tuned there.

| Group | Tokens | Notes |
|---|---|---|
| Editor surfaces and markers | `--editor-bg`, `--gutter-bg`, `--line-number(-active)`, `--current-line(-border)`, `--indent-guide(-active)`, `--ref-highlight`, `--find-match(-border)`, `--ghost-text`, `--squiggle-error/warn/info/spell`, `--marker-saved/unsaved/ai/breakpoint/current` | breakpoints use `--accent-error` (VS convention), the current statement `--accent-debug`, AI-edited lines `--accent-ai` |
| Diff | `--diff-add-bg`, `--diff-del-bg`, `--diff-add-word`, `--diff-del-word`, `--diff-add-gutter`, `--diff-del-gutter`, `--diff-filler` | tints of saved and error |
| Terminal and Output | `--ansi-*` (16 colors), `--terminal-bg`, `--terminal-fg`, `--terminal-cursor` | red/green/yellow/blue are the accents; magenta and cyan are the only extra hues |
| Identity | `--hue-red/orange/amber/yellow/lime/green/teal/cyan/blue/indigo/violet/pink/gray`, `--series-1` .. `--series-8` | meaning = which thing (a file type or a project's language, a git lane, a profiler thread, a chart series); small areas only. Plugins name the hues in `fileIcons` and `projectIcons` (`docs/02`) |
| File glyphs | `--icon-line`, `--icon-tint`, `--icon-folder(-back)`, `--icon-project`, `--icon-solution` | the page, folder, project tile and solution of `shared/ui-kit/fileglyphs.js` (`docs/15` Icons); a tile is filled with only `--icon-tint` of its hue |
| Profiler | `--prof-zone-0..3` (grayscale by depth), `--prof-zone-border`, `--prof-rename-tint-a/b`, `--prof-rename-edge`, `--prof-frame-bar/over/spike`, `--prof-budget-line`, `--prof-selection`, `--prof-gc` | renamed thread segments are a neutral tint with the name at the boundary |
| Status bar | `--status-idle-bg`, `--status-building-bg`, `--status-debugging-bg`, `--status-failed-bg` | tints of the dark bar (F-SHL-6) |
| Surfaces | `--veil`, `--scroll-thumb(-hover)`, `--map-viewport`, `--inverse-bg`, `--inverse-text`, `--shadow-popup`, `--scrim`, `--link` | |
| Type, spacing, metrics | `--font-ui`, `--font-mono`, `--font-size-xs/sm/ui/lg/xl/code`, `--line-height-code`, `--space-1..8`, `--radius-1..3`, `--row-h`, `--tab-h`, `--sidebar-w`, `--menubar-h`, `--toolbar-h`, `--statusbar-h`, `--panel-header-h`, `--input-h`, `--icon-size`, `--motion-fast/normal` | one `max-width: 719px` block overrides sizes for phones |

### Typography and density

- UI: `system-ui` stack (Segoe UI on Windows, the platform font on phones); 13 px base desktop, 15 px phone.
- Code/terminal: a bundled monospace (Cascadia Mono, OFL) with fallbacks; 13 px default, owner-adjustable.
- Rows 22 px (desktop), 40 px touch targets (phone); 1 px borders; 2-4 px radii; shadows only on menus/popups; minimal animation (respect reduced motion).

## Layout conventions (VS parity)

Thin left activity sidebar; menu bar and project toolbar on top; VS-shaped editor activity (Solution Explorer left, document well center, tool windows docked bottom/right with auto-hide); always-present bottom terminal; status bar. Indentation guides on by default; tabs by default for new files (also a standing AI instruction). Context menus wherever a right-click lands; every command has a rebindable shortcut. Wireframes and the keymap: `docs/15`.

## Open items

- Owner sign-off on the M0 mocks (`frontend/mocks/index.html` lists the open look questions: inverted grayscale primary buttons, grayscale Start button, tinted status bar states, identity colors, wrapped lines in the phone editor). Ramp and accent values held through the mock review; the syntax palette is decided (Visual Assist X).
- Signature "explosion" identity moment (`docs/99` O9).
