# 10 - Server protocol v1 (client <-> server)

## Purpose

Resolve `docs/99` #2: the wire contract between the web client and `ied-server`. It must carry AI token streams, build/terminal output floods, LSP diagnostics and editor edits without dropping anything, and make "close the browser, come back tomorrow" seamless. Everything here is generic: no topic, method or payload names anything language- or engine-specific.

Status: **design v1, ready for implementation.** Machine-readable frame schema: `shared/host-api/protocol/frames.v1.schema.json`.

## Transport

| Channel | Used for |
|---|---|
| `GET /` and static paths | the web app (HTML/JS/CSS, plugin UI modules under `/plugins/<id>/ui/...`, Monaco, xterm) |
| `GET /ui-kit/<path>`, `GET /codicons/<name>.svg`, `GET /vendor/<library>/<path>` | the components shared by the shell and plugin UI modules (`shared/ui-kit/`), one codicon each (`third_party/codicons`; an alias in its `mapping.json` names its icon, so `run` draws `play` as `$(run)` does in VS Code), and the install's web libraries (`vendor/web/`: Monaco, xterm.js), cacheable for a day |
| `POST /api/auth/*` | login, logout, token exchange (`docs/11`) |
| `GET /api/blob/<id>` | large binary payloads (images, trace chunks, file downloads), referenced from frames by id |
| `GET /w/<wsId>/files/<path>[?download=1]` | a workspace's file for the file viewers and previews (`docs/33`): pictures, SVG, sound, video, PDF, fonts and plain text as their types, anything else as `application/octet-stream` and an attachment (`?download=1` makes any file one); one byte range at a time (`206`, at most 4 MiB a range, `416` past the end; never gzipped), a whole file up to 256 MiB, `ETag` with `If-None-Match` and `If-Range`. Sent with `X-Content-Type-Options: nosniff` and, for every type but PDF (Chromium's viewer refuses it), a sandboxing `Content-Security-Policy`, so a repository's HTML or SVG never runs script on IED's origin |
| `PUT /api/upload` | attachments and file uploads (streamed, returns a blob id; at most 64 MiB each, kept in memory, 256 MiB in all: past that the oldest are dropped and their ids answer 404) |
| `PUT /w/<wsId>/api/upload`, `GET /w/<wsId>/api/blob/<id>` | the same, kept by the workspace's server: what a chat attaches, what a workspace's plugin hands its UI |
| `GET /ws` | the master's WebSocket: one per browser tab ("Routing" below) |
| `GET /w/<wsId>/ws` | the shown workspace's WebSocket: one per tab and workspace server it talks to, passed by the master to that server ("Routing") |
| `/w/<ws>/port/<n>/...` | port-forward proxy (F-SRV-50) |

Every path above is the master's: it is the only process a browser reaches (`docs/01` "Processes"). It answers `/`, the web client's files, `/plugins/...`, `/ui-kit/`, `/codicons/`, `/vendor/`, `/api/auth/*`, `/healthz` and `/ws` itself, and passes every `/w/<wsId>/...` request - HTTP and the WebSocket - to the server of workspace `wsId` (`/w/<wsId>/ws` reaches it as `/ws`, `/w/<wsId>/api/...` as `/api/...`, the rest as it is), after its own Host, Origin and session checks; the answer comes back as the workspace server gave it. A workspace that is not open answers 404; one whose server is starting or restarting is waited for (15 s at most, then 503 `{"error": "unavailable"}`), so a client that reconnects at once gets the new server.

Every HTTP response with a text body (HTML, scripts, CSS, JSON, SVG, WebAssembly) of 1 KiB or more goes gzipped
to a client whose `Accept-Encoding` takes gzip, with `Vary: Accept-Encoding` (Bedrock's `Http::CompressResponse` at
the fastest level, in `Front::Handle`). It is for the phone over a network: Monaco's editor script goes as 730 KB instead
of 2.5 MB. On loopback it costs about nothing - that script answers in 15 ms either way, the 7 MB TypeScript worker in
57 ms instead of 25. Images and blobs of other types go as they are.

Rationale for sockets per tab (not per device): tabs can view different workspaces, and a tab is the unit that resumes. A server tracks a **client** = one socket identity (persisted id in `sessionStorage`, the same on every socket of the tab) belonging to a **device** (persisted id in `localStorage` + auth session).

### Routing: which server a frame goes to

A tab keeps two sockets: the master's (`/ws`) and the shown workspace's (`/w/<wsId>/ws`). Each is a whole protocol v1 session with its own `sessionEpoch`, cursors and resume - the master and a workspace server restart apart from each other, and each socket resumes from its own server's rings and disk as below. The client sends each request and subscription on one of them (`frontend/src/ws/router.js`):

1. A method or topic the master's `routes` name goes to the master. `routes` is in the `server` topic's snapshot, `{methods: [...], topics: [...]}`, and `routes.changed {routes}` follows it: the master's own methods (`server.*`, `ws.list`, `ws.openRecent`, `ws.setFavorite`, `ws.forgetRecent`, `ws.close`, `ws.restart`, `auth.*`, `plugins.setEnabled`, `plugins.approve`, `testhooks.mintToken`, `testhooks.relaunch`), its topics `server` and `drafts` (the boxes shown with no workspace, "Drafts" below), and the methods and topics the plugins' code in the master registers (`ai.usage`, `ai.claude.*`, `aiusage`; `websearch.*`; `ied.developer/*` - `docs/26` "Servers").
2. Else, a request whose params name a `wsId`, or a topic whose key holds one as a part (`settings:w2`, `layout:w2:phone`), goes to that workspace's server. A workspace a plugin opened inside a workspace server (`IED::OpenFolder`, developer mode's source) has the id `<wsId>.<n>` and is that server's.
3. Else it goes to the shown workspace's server (`chat:<chatId>`, `doc:<docId>`, `chat.send {chatId}`), and with no workspace shown, to the master.

The master's socket stays up while a workspace server restarts, so the shell keeps showing the workspaces, their servers' states and the restart action; requests for the workspace wait for its socket (and are sent again with their `opId`, as after any reconnect). A workspace server never sees a cookie: the master's proxy says which device the socket is ("Workspace servers" in `docs/11`).

Frames are JSON text messages, UTF-8. Binary WebSocket messages are reserved for v1.1 (terminal and trace bulk data) - v1 keeps everything JSON to simplify debugging; terminal output is base64 only when it contains invalid UTF-8.

## Frame types

Every frame is an object with a `t` (type) field.

```jsonc
// client -> server
{ "t": "hello",   "proto": 1, "clientId": "c-...", "deviceId": "d-...", "deviceClass": "desktop|tablet|phone",
                   "resume": { "sessionEpoch": "e-...", "cursors": { "<topicKey>": 1234, ... } } }
{ "t": "req",     "id": 17, "method": "fs.read", "params": { ... } }
{ "t": "cancel",  "id": 17 }                                   // cancels an in-flight req (or a stream it opened)
{ "t": "sub",     "id": 18, "topics": ["chat:<chatId>", "task:<taskId>"], "from": { "chat:<chatId>": 1200 } }
{ "t": "unsub",   "topics": ["..."] }
{ "t": "ack",     "cursors": { "<topicKey>": 1290 } }          // optional: lets the server trim per-client state
{ "t": "ping",    "ts": 1729350000000 }

// server -> client
{ "t": "welcome", "proto": 1, "serverVersion": "0.1.0", "sessionEpoch": "e-...", "clientId": "c-...",
                   "local": true,                              // the client is on the server's machine: its socket came from a
                                                               // loopback address (a workspace server is told by its master: local=1)
                   "resume": { "<topicKey>": "ok" | "snapshot" } }
{ "t": "res",     "id": 17, "ok": true,  "result": { ... } }
{ "t": "res",     "id": 17, "ok": false, "error": { "code": "conflict", "message": "...", "data": { ... } } }
{ "t": "evt",     "topic": "chat:<chatId>", "seq": 1291, "kind": "segment.delta", "data": { ... } }
{ "t": "snap",    "topic": "chat:<chatId>", "seq": 1291, "data": { ... } }  // full state of a topic at seq
{ "t": "gap",     "topic": "build:<runId>", "from": 800, "to": 950 }         // server could not deliver; client must re-snapshot
{ "t": "pong",    "ts": 1729350000000 }
{ "t": "bye",     "reason": "server-restart|auth-revoked|protocol-mismatch" }
```

- **Requests** (`req`/`res`) are for commands and queries. `id` is a client-chosen integer, unique per socket. A socket's requests start in the order they were sent and then run side by side, so their responses may overtake one another (keystrokes sent a request each still reach their target as typed). Every request can be cancelled. Long operations return quickly with a handle (e.g. `{ "runId": ... }`) and report progress on a topic.
- **Events** (`evt`) are ordered per **topic** with a monotonically increasing `seq`. The client tracks the last `seq` it has applied per topic.
- **Snapshots** (`snap`) carry a topic's full current state as of `seq`; events after that `seq` apply on top.

## Topics

A topic is a stream of state changes for one server object. Naming: `<kind>:<id>`.

| Topic kind | Examples of event kinds | Snapshot contains |
|---|---|---|
| `server` (the master's) | `workspace.opened`, `workspace.changed` (an open workspace's summary changed: a folder became a solution, `docs/03` "Managing projects"; its server's state changed), `workspace.closed {wsId}`, `recent.changed {recent}`, `routes.changed {routes}`, `notification`, `device.connected`, `configServer.changed` (the config server followed, `docs/35` "The client"), `machines.changed` (this machine among the owner's machines, `docs/37`; the master methods `machines.state` and `machines.retry`), `secrets.changed` (the secret store's names, `docs/11` "Secrets") | open workspaces with their servers, the recent projects ("Workspaces" below), the master's `routes` ("Routing" above), notifications (unread), devices, `master: {pid, startedMs}`, `configServer: {state, url, error?, version?, syncedMs?, plugins, skills, served}`, `machines: {enabled, state, name?, error?, version?, machines: [{name, online, lastSeenMs, card}]}`, `secrets: {available, problem?, secrets: [{name, setMs}]}` |
| `ws:<wsId>` | `tree.changed`, `trust.changed`, `solution.changed {solution, kind, name}` (the workspace's kind and name with it: a folder made a solution changes both), `plugins.changed` (its `.ied/plugins/` changed, a project plugin's code changed state, or code computed new contributions for it: read the contributions again, `docs/26`), `readonly.changed {readOnly}` ("Read-only folders" below) | workspace summary (`kind` folder, file or solution), trust, the solution model (`docs/03`), `readOnly: [{path, reason}]` |
| `settings:app`, `settings:<wsId>` | `settings.changed` | tier files (revision, problems) and every setting's effective value with its source (`docs/07`) |
| `plugins` | `plugins.changed` (also when a built-in or app plugin's code changes state) | every plugin's summary and state, with its code's (`docs/02`) |
| `layout:<wsId>:<deviceClass>` | `layout.changed {revision, layout, by}` | `{revision, layout}`: the layout document the client last stored for the workspace and device class (`docs/15`), verbatim; revision 0 with `layout: null` until one is. `layout.set {wsId, deviceClass, layout, expectedRevision}` stores one (an object up to 256 KB, or null to forget it) and answers `{revision}`; an old `expectedRevision` gets `conflict {revision}`. Kept in `.ied/local/layout/<deviceClass>.json` of a solution, and for a folder or a file in `<app data>/workspaces/<key>/layout/`, `key` the first 16 hex digits of the SHA-256 of the workspace folder's canonical path |
| `drafts:<wsId>`, `drafts` (the master's) | `draft.changed {key, text, files, by}` (`text` empty and no files: forgotten) | `{drafts: {<key>: <text>}, files: {<key>: [file]}}`: what is put in the web client's boxes and not used yet ("Drafts" below) |
| `doc:<docId>` | `doc.edit`, `doc.saved`, `doc.lease`, `doc.diskChanged`, `doc.renamed`, `doc.language`, `doc.readOnly {docId, readOnly, reason}` | text + version + lease holder + dirty + `readOnly` (and `readOnlyReason`) |
| `diag:<wsId>` | `diag.set {path, source, items}` (LSP diagnostics, UTF-16 ranges; `docs/24`) | all current diagnostics, `{files: {<path>: {<source>: [diagnostic]}}}` |
| `chat:<chatId>` | `turn.start`, `turn.progress`, `segment.start`, `segment.delta`, `segment.end`, `tool.state`, `approval.request`, `tasks.changed`, `scratch.changed`, `turn.end`, `context.changed` | chat header + its last page of turns (others via `chat.history`) |
| `run:<runId>` | `step.start`, `output` (source, text), `step.end`, `run.end` | task run state + output tail |
| `out:<wsId>:<sourceId>` | `append {text}` (coalescible), `clear` | `{sourceId, label, tail}`: the last 64 KB, cut at a line start. Every workspace has the `build`, `run`, `test` and `debug` sources of its tasks (`docs/06`), the `tools` source (Language Tools: what an install of language tools did, `docs/26`), the `ai` source (the AI's `shell_run` commands and their output, `docs/13`), the `git` source (the git commands that change something, with what git said, "Git" below) and the `ied` source, the server's own log with each line stamped `[hh:mm:ss]`; `out.sources {wsId}` lists a workspace's sources and `out.clear {wsId, sourceId}` empties one |
| `terms:<wsId>` | `term.added`, `term.changed`, `term.removed` (a terminal's summary) | `{terminals: [summary]}`: the workspace's terminals, in the order they were made; a summary is `{termId, wsId, title, kind, profile, alive, exitCode, holder}` |
| `tools:<wsId>` | `tools.changed` (the whole snapshot) | the workspace's language tools: `{trusted, detected, detecting, install, busy, dismissed, tools: [status]}`; `tools.status`, `tools.detect`, `tools.install {wsId, tools?, allowUserScope?}`, `tools.cancel`, `tools.dismiss` (`docs/26` "Language tools") |
| `term:<termId>` | `data {data}` (coalescible), `resize {cols, rows}`, `exit {code}`, `lease {holder}` | `{terminal: summary, cols, rows, scrollback}`: `scrollback` is the last 256 KB of output, replayed by a client to rebuild the screen |
| `dbg:<wsId>`, `dbg:<wsId>:<sessionId>`, `bp:<wsId>` | the debugger's (`docs/25` "The server as built") | the workspace's debug sessions, one session's stop, the breakpoints |
| `prof:<captureId>` | `stats`, `progress` | capture summary (timeline data is fetched via requests/blobs) |
| `git:<repoId>` | `status.changed`, `refs.changed`, `op.progress`, `op.end` | head, changes, refs and the running operation ("Git" below) |

Plugins add topics under their own prefix (`<pluginId>/<kind>:<id>`); the hub is generic.

**Files changed on disk.** The server watches each workspace folder, so changes made by anything else (a git checkout, another editor, a build) arrive like its own:

- `tree.changed {changes: [{path, change: created|changed|deleted}], overflow?: true}`. Changes are gathered until the folder has been quiet for 100 ms, at most a second, and folded per path: created then deleted is nothing, a rename is a delete and a create. `overflow` means the system dropped changes, so the client lists the folder again. A repository folder (`.git`, at any depth) is not reported.
- The server's own writes are reported once, by the method that made them; a change from outside moves the file's revision, so a write based on the old revision gets `conflict`.
- An open document whose file changes reloads when it is clean (a `doc.edit` with origin `disk`) and gets `doc.diskChanged {docId, revision}` when it is dirty. When its file is deleted it gets `doc.diskChanged` with revision 0 and keeps its text.
- `fs.rename` moves open documents with their files (a folder's too): the document keeps its docId, text, version and lease, and gets `doc.renamed {docId, path}`; clients show it under the new path (`doc.open` of the new path answers the same docId). `fs.delete` takes a folder only with `recursive: true`, and documents open under it get `doc.diskChanged` with revision 0.

## Resume

Each socket resumes on its own ("Routing" above): the master's after the master restarts, a workspace's after its server restarts.

1. On connect the client sends `hello` with the `sessionEpoch` it last saw and its per-topic cursors.
2. If the server's `sessionEpoch` differs (server restarted), every topic resumes by **snapshot**: in-memory ring buffers are gone, but all durable state (chats, docs, layouts, run results) is reloaded from disk.
3. Otherwise, for each topic: if the ring buffer still holds `cursor+1`, the server replays events from there (`"ok"`); if not, it sends a `snap` (`"snapshot"`).
4. After resume, live events flow. The client never shows duplicate tokens: events with `seq <= cursor` are ignored.

**Ring buffers:** per topic, bounded by count and bytes (defaults: chat 20k events / 8 MB, run 50k lines / 16 MB, terminal 5 MB, others 2k events). Chat token deltas are **coalesced into persisted segments** at segment end, so an old chat never needs its deltas replayed - the snapshot holds completed segments, and only the in-flight segment's deltas live in the ring. A topic's owner may also empty its ring (a chat offloaded while nobody watches it, `docs/04` "Offloading idle chats"): a client resuming it then gets the snapshot.

## Backpressure and floods

- The server keeps a per-client outbound queue with a byte budget (default 4 MB). Producers never block on a slow client.
- When a client's queue for a **coalescible** topic (`out:*`, `run:*`, `term:*`, `chat:*`) passes a threshold, the server merges pending growing-text events (`append`, `data`, a segment's `segment.delta`) into one larger event (fewer frames, same bytes).
- When the budget is exceeded, the server drops that client's pending events for the heaviest topic and sends a `gap`; the client re-subscribes with a snapshot request. Nothing is silently lost.
- Clients subscribe only to what is visible (plus the always-on `server`/`ws` topics); hidden panes unsubscribe after a grace period. Phones therefore never receive terminal floods for a collapsed drawer.

## Requests: conventions

- Method names: `<area>.<verb>` (`fs.read`, `doc.edit`, `chat.send`, `task.run`, `git.stage`). Plugin methods: `<pluginId>/<method>`.
- Params and results are JSON objects; schemas live in `shared/host-api/` and are versioned with the protocol.
- Error codes (string, stable): `bad_request`, `not_found`, `forbidden`, `untrusted`, `conflict` (revision mismatch - `data` carries the current revision), `busy`, `cancelled`, `timeout`, `unavailable`, `internal`, `plugin_error`.
- **Mutations carry the revision they were based on** (`baseVersion`, `expectedRevision`) wherever the target can be contended. The server rejects stale writes with `conflict`; the UI shows a resolve choice.
- **Idempotency:** mutations that may be retried after a reconnect carry a client-generated `opId`; the server remembers recent `opId`s per client for 10 minutes and returns the original result for duplicates (so a "send message" retried during a flaky connection is not sent twice).

## Workspaces

A workspace is a folder, a solution (its `.iedsln`'s folder) or the folder of a file opened alone, open until it is closed (`ws.close`). Paths name folders as the system's names do (`src/fs/PathCase.ch`): either separator and a trailing slash are one folder everywhere, and so is any case on Windows; on Linux case counts, so `Game` and `game` are two workspaces, each trusted on its own (searching - globs, Find in Files, Go to All - ignores case on both). Its `wsId` (`w1`, `w2`, ...) is the master's and is its folder's for good: the master keeps each folder's id in `<data>/workspaces.json` and gives it back whenever the folder opens again - after a relaunch, `ied stop`, a crash or a reboot, in whatever order windows ask (the desktop app opens its windows' folders at once) - and never gives an id to another folder, so an address's `?ws=`, a device's stored choices and a layout's tab refs keep naming that folder (before 2026-11-15 ids went by the order of opening, and a restart could swap two projects under their open pages). A workspace server that restarts keeps it too. The master also keeps which workspaces the owner has open (`open` in that file: a solution's `.iedsln`, else the folder) and, when it starts, opens them again after the ones it was given (`--workspace`), windows on them or not, so their pages find them and their chats go on (`docs/12` "Restart behavior"); the app setting `workspaces.reopen` (true) turns that off. A folder is one workspace at a time: opening another `.iedsln` of a folder open as a solution is refused (`conflict`), since both would keep their state in the one `.ied/local/`. A page keeps the folder it shows (`sessionStorage`) and never takes an id that names another folder for it (`frontend/src/shell/shownworkspace.js`). A summary is `{wsId, name, kind ("folder" | "solution" | "file"), root, trusted, server}`, `server` its workspace server: `{state, pid, startedMs, restarts, exitCode?, problem?, log}` - `state` `starting`, `ready`, `restarting` (asked, or after an exit nobody asked for), `stopping` or `failed` (it exited three times within a minute: `problem` says how it ended last, `log` is its log file), `restarts` how many times the master started it again, `exitCode` how its last run ended.

| Method | Result |
|---|---|
| `ws.list` | `{workspaces: [summary]}` |
| `ws.close {wsId}` | `{}`: the workspace closes - its server is told to stop (chats, terminals and documents end as at `ied stop`: what is durable stays on disk), ended after 10 s if it has not; `workspace.closed {wsId}` on `server`. The recent projects keep it. A client asks first what closing would lose - its server's `doc.unsaved` and `task.runs` (Close Workspace, `docs/15`) |
| `ws.restart {wsId}` | the summary: its server stopped as for `ws.close` and started again with the same `wsId`; its tabs reconnect and resume by snapshot, its chats go on as after any restart (`docs/12` "Restart behavior"). Also what a `failed` server's Restart does |
| `ws.setTrust {wsId, trusted}` | `{trusted}`; `trust.changed` on `ws:<wsId>` (`docs/11` "Trust layers"); the workspace's server answers it and the master records it |
| `ws.openRecent {path}` | `{workspace: summary}`: a project of the recent list opened again (or the workspace that holds it); `not_found` for a path that is not listed, or not there any more |
| `ws.setFavorite {path, favorite}` | `{}`; a listed project made a favorite, or not |
| `ws.forgetRecent {path}` | `{}`; a listed project taken off the list |

**The recent projects** are the server's: every workspace opened (`ied <path>`, the desktop app's Open Folder, `--workspace`, `ws.openRecent`) goes first in a list kept in the data folder's `recent.json` (machine-local: the paths are this machine's), newest first; past 20, the oldest that are not favorites drop off, and favorites stay. The `server` topic's snapshot carries it as `recent: [{path, name, kind, opened, favorite, exists}]` - `path` is what opens it again (a folder, or a solution's `.iedsln`), `opened` unix ms, `exists` whether the path is still there - and every change publishes the whole list as `recent.changed {recent}`. A client opens again only what is listed: a path the owner never opened on the machine still comes from the machine (`docs/11` "Trust layers").

**Projects** (`docs/03` "New projects", "Managing projects"); each change reads the solution again at once (`solution.changed`):

| Method | Result |
|---|---|
| `project.templates {wsId?}` | `{templates: [{key: "<plugin>/<id>", plugin, id, title, description, language, languageName, tags, canAdd}], icons: [{plugin: {id, base}, value}], location}`: every template the loaded plugins give (the global ones' and each trusted open workspace's own), `canAdd` when `wsId`'s trusted solution folder holds one of the template's `into` files; `icons` are those plugins' `projectIcons`, which the dialog draws tiles from; `location` is where a new project goes unless the person says (beside the project opened last, else their home folder) |
| `project.create {template, name, location}` or `{template, name, wsId}` | `{workspace: summary, path, log}`: a new workspace at `<location>/<name>`, opened and trusted, or a project added to `wsId`'s solution; `bad_request` for a name that is not letters, digits, `_`, `.` and `-` (64 at most), a location that is not a full path, or a template that cannot add to it; `conflict` when the folder is there; `forbidden` for an untrusted solution; `not_found` for no such template; `unavailable` when a step fails or a file cannot be written (the message says why, with the step's output) |
| `project.import {path, name?, kind?, language?}` | `{workspace, path, project, notes, log}`: the folder at the full path `path` made an IED solution (`docs/03` "Managing projects"): the solution file already in the folder (a generator wrote it), else a project system's `generate`, else a solution and a project of the folder IED writes (`notes` say what it found: the language, the task preset or that none matched, or the solution that was there); an open folder workspace there becomes the solution in place (`solution.changed` with its new kind, `workspace.changed`), else it opens; `conflict` when the workspace there is open as a solution already, `not_found` for no folder, `forbidden` when a project system would run in an untrusted folder, `unavailable` when a step fails |
| `project.add {wsId, folder, name?, kind?, language?}` | the same, for a folder of the workspace (workspace-relative, not its root) made a project of its solution - a folder workspace becoming a solution first; `conflict` when a project has that root, `bad_request` for a solution whose `generator` no project system runs |
| `project.remove {wsId, project, deleteFiles?}` | `{..., trashId?}`: the project out of the solution and its build, its folder kept or moved to the trash; `conflict` while another project's `references` name it, `not_found` (listing the projects) for no such project, `bad_request` for deleting a folder that is the workspace's own or outside it |
| `project.move {wsId, project, to}` | the project's folder moved to `to` (workspace-relative), open documents following it (`doc.renamed`); `conflict` when `to` is there, `bad_request` into its own folder or for the workspace's own folder, `unavailable` when something holds a file in it open or a step fails (the folder put back) |

A launch URL's `#open=<wsId>/<path>[:<line>[:<col>]]` (the control channel's `open`) shows that workspace, and the file when `path` is not empty; the web client's own `#start` shows its start page (`docs/15`).

## Drafts

What the owner put in a box of the web client and has not used yet - a question's answer, Request Changes and the files
attached to it, a chat message's files, a commit message and its Amend tick, a search, a choice in a form - is the
server's, by key (`docs/15` "Never lose input"): it comes back after the box closed, on a reload, on another device and
after a restart. A draft is a text (a box's text, a choice's value, a view's own state as JSON) and files.

| Method | Result |
|---|---|
| `draft.set {wsId?, key, text?, drop?, forget?}` | `{}`. `text`: the draft's text from now on (empty: none; its files stay); `drop: [id]`: those files taken off; `forget: true`: the text and every file gone (the box's input was used). A draft with neither text nor files is forgotten. `draft.changed {key, text, files, by}` on the topic when it changed. `bad_request` for a key that is not 1 to 256 bytes, none of the three, or a text past 256 KiB |
| `draft.file {wsId?, key, blobId, name, mime, offset, done, upload?}` | A part of a file for the draft: the blob (`PUT /api/upload`) appended at `offset` of the upload `upload` names (none at offset 0: a new one, `name` and `mime` from this first part). `{upload, bytes}`, and with `done` `{file: {id, name, mime, bytes}}` once it joined the draft (`draft.changed`). `conflict` for a part not where its upload is, `not_found` for a blob not there, `bad_request` past 32 files a draft or 2 GiB |
| `draft.file {wsId, key, path, name?, mime?}` | A workspace file copied into the draft (a chat's attachment put back in the box): `{upload, bytes, file}`. `bad_request` for a path out of the workspace or no `wsId` |
| `draft.blob {wsId?, key, id, offset?, bytes?}` | `{blobId, size, bytes}`: those bytes of the draft's file (all of it by default, at most 64 MiB) as a blob, for a method that takes uploads (`chat.send`, `taskboard.attach`); `bytes` the whole file's size. `not_found` when `key`'s draft has no such file |
| `GET /w/<wsId>/drafts/<id>` (`/drafts/<id>` on the master) | The file, as a workspace file is served (`GET /w/<wsId>/files/...`): its type by its extension, a byte range when one is asked for, sandboxed. 404 for an id no draft of the set has |

- **Where.** A workspace's drafts (`drafts:<wsId>`, `wsId` given) are its workspace server's, in `drafts.json` of its
  local state (a solution's `.ied/local/`, a folder's `<app data>/workspaces/<key>/`), their files beside it in
  `draft-files/`; with no workspace shown the client sends no `wsId` and they are the master's (`drafts`, in its data
  folder's `drafts.json` and `draft-files/`). A workspace server refuses a request without `wsId` (`bad_request`). The
  file is `{"v": 1, "drafts": [{key, text, ms, files?: [{id, name, mime, bytes}]}]}`, newest first, and is removed when
  none is left; one that does not read is logged and ignored (the next change writes it anew). A file's id is `f`, 16
  hex digits and its name's extension (lowercase, 1 to 10 letters and digits), its name in `draft-files/`; a file
  there that no draft names (an upload that stopped, a draft forgotten while IED was not running) is removed when the
  set is read.
- **The snapshot** is `{drafts: {key: text}, files: {key: [file]}}`, the drafts with a text and those with files.
- **Limits.** 500 drafts, 4 MiB of text and 2 GiB of files per set; past any the oldest drafts are forgotten, their
  files too. 32 files a draft.
- **Keys** name the box and what it is about (`taskboard.changes:T-3`, `chat.answer:q1:c4`, `chat.files:c4`,
  `git.commit`); the client's keys are listed in `docs/15`. The server does not read them.
- **The client** (`shared/ui-kit/drafts.js`) sends a box's text half a second after typing stops (a checkbox's or a
  select's choice when it changes), and at once when the box loses the focus or the page is hidden; it subscribes to
  the shown workspace's topic and puts a kept value in a box made again, never over a box in use (focused, or holding
  text not sent yet). A file goes to the draft as it is attached, in 32 MiB parts; a kept file is a `KeptFile` (a
  File's name, type and size, its URL, its parts as blobs), so a box sends it from the server's copy without the
  browser sending it again.

## Files

Paths are workspace-relative with `/` separators. Every file has a `revision` (1 when the server first sees it, then one more per write, the server's or anyone else's).

| Method | Params | Result |
|---|---|---|
| `fs.list` | `wsId, path` | `{path, entries: [{name, path, kind: file\|dir, size?, revision?}]}`; a repository's `.git` folder (at any depth) is not listed, as it is not reported in `tree.changed` |
| `fs.read` | `wsId, path` | `{path, text, revision}` |
| `fs.write` | `wsId, path, text, expectedRevision?` (0: must not exist) | `{path, revision}`; folders are made |
| `fs.mkdir` | `wsId, path` | `{path}` |
| `fs.rename` | `wsId, from, to` (a file or a folder) | `{path, revision?}`; open documents follow (`doc.renamed`) |
| `fs.reveal` | `wsId, path` (`""` the workspace's folder) | `{path, folder, opened}`: shows the place in the file manager of the server's machine (Solution Explorer's Open Folder in File Explorer and Open Containing Folder) - a folder opens, a file shows selected in its folder (`explorer.exe /select,`, never a file to open: nothing can be started this way). `path` is workspace-relative without `..` (`bad_request`; a `.` part is the folder it is in); a place that is not there is `not_found`, and one outside the workspace's folder once links are followed `forbidden`, as is a client on another device (`welcome.local` false: it would open a window on a desktop its person is not at). A server with test hooks starts nothing (`opened: false`) |
| `fs.delete` | `wsId, path, expectedRevision?, recursive?` (a folder needs `recursive`) | `{trashId}`: the file or folder is moved to the trash |
| `fs.search` | `wsId, query, regex?, caseSensitive?, include?, exclude?, useIgnoreFiles?, maxResults?` | `{matches: [{path, line, col, preview}], truncated}`: the first match of each line, `col` in UTF-16 units, `preview` the line trimmed to 200 characters; `include` / `exclude` are globs on the path (without `exclude`: `.git`, `node_modules`, `build`, `bin`, `bin-int`, `toolchains`, `vendor`, `third_party`, `__pycache__`); what `.gitignore` files ignore is skipped unless `useIgnoreFiles` is false, and a folder one of them re-includes with a `!` rule (a tracked source folder named `Build`, `!**/src/**/Build/`) is searched although its name is in the default excludes (`.git` and `node_modules` stay skipped); binary files (a NUL in the first 8000 bytes) and files over 4 MB are skipped |
| `fs.files` | `wsId, query, maxResults?` (50; at most 500) | `{files: [{path, score}]}`: the files whose paths hold the query's characters in order (any case), best first - a match in the file's own name, runs and word starts score higher, shorter paths win ties; skips what `fs.search` skips |
| `trash.list` | `wsId?` (only that workspace's) | `{entries: [{id, root, path, kind, deletedMs, bytes}], bytes}`, newest first |
| `trash.restore` | `id` | `{wsId?, path}`: moved back where it was (`conflict` when something is there now) |
| `trash.purge` | `id` or `all: true` | `{}`: deleted for good |

**Files outside the workspace** are shown read-only: a library's or a toolchain's sources, system headers, the standard library of a language - wherever go to definition, references, Go To All or a debugger's stack leads. `doc.open {wsId, uri}` with a `file:` URI opens one as a document like any other (`{docId, version, holder: null, readOnly: true}`; its snapshot has `readOnly: true` and the URI as `path`), on the language server that named it, so its own hover and navigation work. Only a file a process of the workspace named can be opened this way: the host keeps, per workspace, every `file:` URI outside the workspace that a language server or debug adapter put in a result it passed to a client (`forbidden` for any other; `docs/11`). Such a document takes no lease and no edit (`doc.edit` answers `forbidden` with reason `read_only`), is never saved, and is not watched: opening it again after it was closed reads it again.

**Read-only folders** (2026-10-27, `docs/31` section 6): folders and files of the workspace that nobody writes through IED - a person, the AI, a plugin - each with the reason and the way out. Any tool names them in a file of its own, `.ied/local/readonly/<writer>.json` (`{"paths": [{"path": "<workspace-relative>", "reason": "..."}]}`), in the workspace's folder (also a folder workspace's, whose other per-machine state is in the app data) or its local state; Nuke names each locked package there, and a package clone behind its remote. The server reads them when the workspace opens and again when one changes (the watcher): the workspace's snapshot carries `readOnly: [{path, reason}]`, `readonly.changed {readOnly}` says when they changed, and each open document whose state changed gets `doc.readOnly {docId, readOnly, reason}` - one that became read-only loses its lease first (`doc.lease` with holder null). A document there opens with `readOnly: true` and `readOnlyReason`, takes no lease, edit or save (`forbidden`, reason `read_only`, the message `read-only: <reason>`), and `fs.write`, `fs.mkdir`, `fs.rename` (from or to) and `fs.delete` refuse it the same way - for a folder, also when something under it is read-only - and so do the AI's writes (`IED::WriteThrough`). The editor shows the reason in its bar, and the Solution Explorer marks the rows with a lock and the reason. Checked by `tools/server-checks/tests/test_readonly.py`.

**Trash** (F-OPS-13): nothing a person or an AI deletes through the server is lost at once. A deleted file or folder moves to `<data>/trash/<id>/` (the server's data folder, `%LOCALAPPDATA%/IED/` by default) with an `entry.json` saying where it came from; `trash.restore` puts it back, `trash.purge` removes it. When the trash holds more than 4 GB the oldest entries are purged. Watchers see a trash move as a delete and a restore as a create, like any change.

## Terminals

A terminal is a shell (or any program) under a pseudo console on the server (ConPTY), so it outlives the browser: closing every tab leaves it running, and any device reopens it with its screen rebuilt from the scrollback.

| Method | Params | Answer |
|---|---|---|
| `term.create` | `wsId, cols?, rows?, title?, cwd?` (a workspace path), `argv?` or `profile?` (a terminal profile's id, `docs/05` "Terminal profiles"; with neither, the default profile - `terminal.defaultProfile`, else the `terminal.shell` setting's program, else PowerShell 7, Windows PowerShell or `cmd`) | the summary; the caller holds the lease. `not_found` for an unknown profile, `unavailable` for one that cannot start |
| `term.profiles` | `wsId` | `{profiles: [{id, title, icon, plugin, available, problem}], default, setting}`: the workspace's terminal profiles (the terminal plugin's first), the one New Terminal runs, and the `terminal.defaultProfile` setting |
| `term.list` | `wsId` | `{terminals: [summary]}` |
| `term.input` | `termId, data` | `{}`; only the lease holder types (`forbidden` with reason `lease` and the holder otherwise) |
| `term.takeLease` | `termId` | `{holder}`: this client types from now on (the others see the `lease` event) |
| `term.resize` | `termId, cols, rows` | `{}`; the lease holder's size wins (a client that does not hold it is ignored) |
| `term.rename` | `termId, title` | the summary |
| `term.close` | `termId` | `{}`: the program's tree is ended; the terminal leaves the list |

A terminal's program runs in the workspace folder (or `cwd`, or its profile's folder) with the server's environment, its profile's `env`, the tools PATH (`docs/26` "Language tools") and `TERM_PROGRAM=IED`. When it exits the terminal stays in the list, `alive: false` with its `exitCode`, until closed. An untrusted workspace still gets terminals: the person typing is the one deciding what runs (`docs/11`).

## Document editing protocol

Server-owned buffers (F-EDT-1) with a simple, sufficient scheme:

- Each `doc` has an integer `version`. The **lease holder** sends `doc.edit { docId, baseVersion, changes: [ {range, text} ... ], opId }`.
- If `baseVersion == version`, the server applies, increments, and broadcasts `doc.edit` to all subscribers (including the sender, who uses it as the ack).
- A document is **dirty** while its text differs from its file's as last read, saved, or seen changed on disk: every `doc.edit` event carries `dirty`, so undoing back to the saved text makes it clean again (as VS does). Clients take it when none of their own edits are still on the way.
- `doc.baseline {docId}` answers `{version, opened, saved}`: the text when the server opened the document and the file's text as last read, saved or seen changed on disk. The track-changes margin marks lines that differ from `saved` (unsaved, yellow) and those that differ only from `opened` (saved since, green); a client asks again after `doc.saved` and after an edit with origin `disk`.
- `doc.unsaved {wsId}` answers `{documents: [{docId, path}]}`, the workspace's dirty documents that can be saved (not read-only), and `doc.saveAll {wsId}` saves them (`doc.saved` on each) and answers `{saved}`: what Close Workspace asks about and does before `ws.close` (`docs/15`), since a document's unsaved text ends with its server.
- If not (an AI edit or file reload slipped in), the server **rebases** the client's changes over the intervening changes (operational transform on line/column ranges - only one concurrent writer class at a time makes this cheap), applies, and broadcasts. If rebase is ambiguous (overlapping ranges), it returns `conflict` and the client re-syncs.
- Non-holders are read-only replicas. `doc.takeLease` transfers the lease (the previous holder's pending edits are flushed first).
- A lease outlives no window (2026-11-18; the owner saw "another window is editing this document" with no other window open): when the holder's session ends (its socket closed, or silent past the idle timeout, 60 s) and no other session of that client is connected, each lease it held passes to another client following the document (the one that subscribed last) with `doc.lease`. With none following, the lease stays the client's, so a reconnecting tab keeps its documents, and the next `doc.open` of another client takes it: a lease whose holder has no session is free.
- A binary file (a NUL among its first 8000 bytes) is not opened as text: `doc.open {wsId, path}` answers `bad_request` with data `{reason: "binary", size}`, and the client offers its viewers (`docs/33`). With `binary: true` it opens read-only, `readOnlyReason` "a binary file: its text is only shown": text never round-trips a binary's bytes, so it takes no lease, edit or save.
- Server-side writers (AI tools, refactors, replace-in-files, file reload) apply as the server itself and are broadcast like any edit, tagged with `origin` (`ai:<chatId>`, `lsp`, `disk`, `user:<clientId>`) for margin coloring and undo grouping.

Language servers receive changes from the server's document store (the server is the LSP client), so every device sees the same diagnostics.

**The client side as built** (`shared/ui-kit/docsync.js`, unit-tested against a model of the server with seeded random interleavings):

- The holder sends one `doc.edit` at a time, so the server applies its edits in order; edits made meanwhile wait in a queue. An edit is acknowledged by its own `doc.edit` event (matched by `opId`), never by the response: events come in order, so no other writer's edit can be passed over.
- Another writer's edit arrives in the server's coordinates, before this client's pending edits. The client moves it over them with the mirror of the server's rule (where both insert at one point, the server's edit goes first; overlapping ranges cannot be placed) and applies it; the pending edits move over it with the server's rule. The edit in flight is rebased by the server, and its moved form stays the client's reference for the next remote edit.
- When an edit cannot be placed (overlap, `conflict`, a lost lease), the client subscribes again and starts over from the snapshot, passing over events until it arrives, and tells the person.
- A view that opens a document passes over its topic's events until its first snapshot too: when another view of this page follows the document already (a Markdown preview beside its editor), events are on their way when it joins, and the snapshot holds them (2026-10-23: they reached an editor with no text yet, and the exception stopped them reaching the other views). The server answers the new `sub` with the topic's snapshot for the whole session, so every view of the document hears it again; an editor whose text is the snapshot's keeps its model as it is - its cursor and undo history (`plugins/editor/ui/editorview.js`). A view closed while its `doc.open` is on its way never subscribes.
- The languageId of a snapshot comes from the loaded plugins' `languages` contributions (file names, then extensions; the plugin loaded last wins), else `plaintext`: the host knows no language itself. When the plugins loaded for the workspace change (a plugin enabled, disabled or reloaded, the workspace trusted or no longer, its own plugins edited), an open document whose language is another now gets `doc.language {docId, languageId}`, so a tab open before its language's plugin loaded takes the language without a reload.

## Chat streaming detail

```jsonc
{ "t":"evt","topic":"chat:42","seq":1001,"kind":"turn.start","data":{"turnId":"u7","mode":"agent","group":"plan-claude/impl-local","model":"qwen3.8-27b@spark","user":{"text":"Port the logger"},"startedMs":1792585000000} }
{ "t":"evt","topic":"chat:42","seq":1002,"kind":"segment.start","data":{"turnId":"u7","segId":"s1","type":"thinking","done":false,"model":"qwen3.8-27b@spark","text":""} }
{ "t":"evt","topic":"chat:42","seq":1003,"kind":"segment.delta","data":{"segId":"s1","text":"Let me look at"} }
{ "t":"evt","topic":"chat:42","seq":1040,"kind":"segment.end","data":{"segId":"s1","tokens":212,"ms":4100} }
{ "t":"evt","topic":"chat:42","seq":1041,"kind":"segment.start","data":{"turnId":"u7","segId":"s2","type":"tool","done":false,"tool":"fs_read","callId":"k1","argsText":"","state":"streaming"} }
{ "t":"evt","topic":"chat:42","seq":1042,"kind":"segment.delta","data":{"segId":"s2","argsText":"{\"path\":\"src/Ri"} }
{ "t":"evt","topic":"chat:42","seq":1050,"kind":"tool.state","data":{"callId":"k1","state":"running"} }
{ "t":"evt","topic":"chat:42","seq":1051,"kind":"tool.state","data":{"callId":"k1","state":"ok","ms":38,"source":"built-in","result":{"preview":"src/Ring.ch (120 lines)","isError":false}} }
{ "t":"evt","topic":"chat:42","seq":1099,"kind":"turn.end","data":{"turnId":"u7","stop":"finished","recoveries":[],"tokensIn":18233,"tokensOut":911,"ttftMs":1400,"genMs":23800,"endedMs":1792586000000} }
```

- `turn.progress {turnId, prefill}`: while a llama.cpp server reads the prompt, how far (`prefill` its `prompt_progress`: `{total, cache, processed, time_ms}`; at most every 250 ms) - another server's read, estimated, once (`{estimated: true, total, estimatedMs, startedMs}`, when it should take 3 s or more) - and `prefill: null` once the reply starts or the request ends; a running turn in a snapshot carries the latest as `prefill` (`docs/12` "Watchdogs").
- A tool's `result` may carry `images` (`[{mime, path}]`, files in the workspace a tool showed the model, `docs/13` "Images in tool results"); the card shows them from `GET /w/<wsId>/files/<path>`.
- Deltas go out as the model server streams them; a client that falls behind gets a segment's queued deltas merged into one (`chat:*` is coalescible, "Backpressure" above), so a phone on a slow link gets fewer, larger frames.
- `stop` is `finished`, `suspended`, `user_cancelled`, `no_model`, `interrupted` or the stop reason that paused the chat (`docs/12` taxonomy); the recoveries say what the harness did on the way ("Chats" below).

## Chats

A chat belongs to a workspace and to the server: a turn runs on the server until it ends, whatever the browsers do, and every device sees the same chat (`docs/12`). The runtime is `plugins/chat/code/` (`docs/04` "As built"); its model settings come from `ai.models` and `ai.groups`.

| Method | Params | Answer |
|---|---|---|
| `chat.list` | `wsId` | `{chats: [summary]}`: a summary is `{chatId, wsId, title, mode, permission, group, effort, pinnedModel, state, stateReason?, turnCount, updatedMs, tasksDone, tasksTotal, approvalsWaiting}`; `state` is `idle`, `running`, `awaiting_approval`, `awaiting_answer`, `paused` (`stateReason` says why: a stop reason, or `interrupted`) or `suspended` (its AI called `suspend`; `stateReason` is its reason); `owes` and `awaits` are the replies it owes other chats and those they owe it, `[{chatId, title, sinceMs, hops?, question?}]` (`docs/04` "Chats waiting on each other"); `lastStop` how its last turn ended (a turn's `stop`; none while the first runs); `group` is the chat's own choice, empty for the default; `pinnedModel` a model of `ai.models` the chat runs on over its group's primary, empty for the group's (`docs/04` "Switching models"); `backgroundRunning` how many of its background tasks run; a sub-agent's chat adds `agent` and `parentChatId` (`docs/04` "A group is a topology"); `privacy` the chat's own privacy settings, `{noCloudModels?, hidden?, noWeb?}`, each only when on (its solution's are the settings' `ai.privacy.*`, `docs/04` "Three settings, each its own"); `startedBy` the chat whose `chat_create` or `agent_run` started it |
| `chat.create` | `wsId, title?, mode?` (`ask`, `plan`, `agent`; default `agent`), `permission?` (`plan`, `ask`, `acceptEdits`, `auto`; default `plan` in Plan mode, else `auto`), `group?`, `effort?` (`low`, `medium`, `high`, `xhigh`, `max`; empty: the role's), `model?` (the pinned model), `section?` (the Chats list's section a plugin keeps its chats in, `docs/04` "Chat sections"; `chat.set` takes it too), `use?` (what the chat is for, a use a plugin contributes - `chat`, `agent`, `board`, `profiler`, ...; default `chat`; it gives the chat the model and effort it names none of, `docs/04` "Defaults by use"; `chat.set` takes it too; `bad_request` for one no plugin contributes), `meta?` (what the plugin that makes the chat keeps on it - the inline chat's file, lines and state - a JSON object of at most 4 KiB, replaced whole, `null` or `{}` for none, `docs/04` "A plugin's data on a chat"; `chat.set` takes it too; `bad_request` for anything else) | the summary (with `use`, and `meta` when the chat has some). A chat titled "New chat" takes its first message's first line as its title, until its AI names it (`docs/04` "Chat names"); `bad_request` for a `model` `ai.models` does not name |
| `chat.set` | `chatId`, any of `title, mode, permission, group, effort, model, section, use, meta, privacy` (`privacy`: `{noCloudModels?, hidden?, noWeb?}`, booleans, replacing the chat's own whole and applying from the next turn; `chat.create` takes it too; `bad_request` for another member or a value that is not a boolean, `docs/04` "Three settings, each its own") | the summary (a mode, permission, group or effort change applies from the next step, and the AI is told of a new mode, `docs/04` "Changing the mode", and a `model` too, `docs/04` "A new model mid-turn"; `""` unpins; a new model or effort is `chat.modelChanged` on `chats:<wsId>`). A chat runs on a group or on one model (`docs/04` "One choice per chat"): `group` without `model` clears the chat's model, a non-empty `model` without `group` its group |
| `chat.stopTask` | `chatId, taskId` | `{state}`: one of the chat's background tasks asked to stop (`docs/04` "Background tasks"); `not_found` for a task it does not have |
| `chat.draft` | `chatId` or `wsId` (the New chat draft), `text?`, `mentions?` (as `chat.send`'s) | `{text, mentions}`: with `text`, the owner's unsent message kept (empty: none; in `chat.json`, the New chat draft in `.ied/local/chats/draft.json`) and `draft.changed {text, mentions}` on the chat's topic; without, the one kept. Neither `updatedMs` nor the Chats list changes (`docs/04` "Unsent messages"). `bad_request` past 256 KiB or for a mention `chat.send` refuses |
| `chat.send` | `chatId, text, as?` (`message` default, `queue`), `keepDraft?` (an edited or resent message: the chat's unsent message stays; otherwise sending clears it), `mentions?: [{kind, ref, label}]`, `attachments?: [{blobId, name} | {path, name, mime?}]` (`docs/04` "Attachments and @-mentions": `kind` is `file`, `folder`, `symbol`, `terminal`, `output`, `problems`, `diff` or `chat`, `ref` empty only for `problems` and `diff`; at most 16 attachments of 20 MiB each) | `{turnId}` when it starts a turn (from `idle` or `paused`); while a turn runs, `message` joins it at its next step (`{pending: n}`, the messages waiting for that step; `queue.changed`; its mentions are read and its files attached when the turn takes it, `docs/12` "Messages while a turn runs") and `queue` holds it for the next turn (`{queued: n}`, `queue.changed`; the queue keeps its mentions and attachments, the wire shows its texts). A turn that ends before taking a pending message leaves it queued. A turn that ends `finished` starts the first queued message as the next turn. `bad_request` for a mention of no known kind or without its ref, past 16 attachments or 20 MiB; `not_found` for an upload the server no longer keeps |
| `chat.unqueue` | `chatId, index, start?` | `{queued, message: {text, mentions?, attachments?}}`: the queued message at `index` taken off the queue, whole (to edit it: its attachments go back with `chat.send`'s `attachments: [{path, name, mime?}]`, a file the chat's media folder keeps; or to drop it); `start: true` starts it as the next turn (`{..., turnId}`; `conflict` while a turn runs) |
| `chat.stop` | `chatId` | `{state}`; the turn ends with `user_cancelled` (a running shell command is killed) |
| `chat.approve` | `chatId, approvalId, decision` (`allow`, `deny`, `chat`), `message?` (a denial's reason, given to the model) | `{decision}`. `chat` allows the call and adds the approval's `subject` rule to the chat's own allow rules ("Allow for this chat"). "Always allow" is the client's: it adds the rule to `ai.permissions.allow` with `settings.set` (app tier), then answers `allow`. `conflict {decision, by}` when another device answered first, `not_found` when the approval is gone |
| `chat.answer` | `chatId, questionId, answer` | `{}`: the `ask_user` question's answer; `conflict` when answered already |
| `chat.history` | `chatId, before?, beforeSeg?, after?, afterSeg?` | `{turns, hasMore, hasNewer}`: a page of the transcript read from the server's disk - the one ending before segment `beforeSeg` (0: the turn's start) of turn `before`, the one beginning at segment `afterSeg` of turn `after`, or the last; `hasMore` / `hasNewer` whether there is more before / after it. A page holds at most 120 segments and about 256 KB of them, one at least; its first and last turns may be parts ("Pages" below) |
| `chat.revert` | `chatId, turnId` | `{turnId, dropped, file}`: that turn and every later one taken out of the chat (`docs/04` "Reverting a chat"), their lines of `turns.jsonl` kept whole in `file` (`reverted/<ms>-<turnId>.jsonl` in the chat's folder); a running turn is stopped first and waited for (`conflict` when it has not ended in 30 s); the chat is idle after it. The chat topic gets `chat.reverted {turnId, dropped, file, snapshot}` (the chat's snapshot as it is now), the workspace's `chat.changed`. Files the dropped turns changed stay as they are; `not_found` for a turn the chat does not have |
| `ai.probe` | `wsId?, model` (an `ai.models` name: the workspace's, or without `wsId` - Settings on the start page - the User tier's) or `wsId?, profile` (an entry not saved yet) | `{ok, error?, server, models, modelServed, contextWindow, trainContext, slots, vision, ms}`: what the model's server says of itself - `GET <endpoint>/models` (the ids; vLLM's `max_model_len`, llama.cpp's `meta.n_ctx`) and `GET <root>/props` (llama.cpp: the slot context, the slots and whether it takes images, `modalities.vision`; `server` "llama.cpp"). A saved model's window is kept for its turns (`docs/12` "Truth about the model's context window") |
| `chat.delete` | `chatId` | `{chatId, deleted}`: the chat is kept, not removed (`docs/04` "Deleting a chat"): its folder moves to `chats-deleted/<chatId>/` of the workspace's local state, it leaves `chats` for `deleted` (`deleted` is that entry) and its Claude Code session stops; `conflict` while a turn runs |
| `chat.restore` | `chatId` (a deleted chat) | the summary: the chat back whole, its turns, tasks and Claude session id; `not_found` for a chat not among the deleted |
| `chat.archive` | `chatId` | `{chatId, archived: {chatId, wsId, title, updatedMs, archivedMs, turnCount}}`: the chat set aside as `chat.delete` does, among the archived, kept until it is unarchived or deleted (`docs/04` "Archiving a chat"); `conflict` while it runs a turn |
| `chat.unarchive` | `chatId` (an archived chat) | the chat's summary, back among the chats with all it had; `not_found` for a chat not among the archived. `chat.delete` of an archived chat moves it among the deleted |
| `chat.purge` | `chatId` (a deleted chat) | `{}`: its folder removed for good; `not_found` for a chat not among the deleted. The server purges by itself a chat deleted `ai.chats.keepDeletedDays` (30) ago, when its workspace opens and every hour |
| `ai.usage` | `refresh?` | the `aiusage` snapshot; `refresh: true` asks the Claude Code CLI first (`--version`, `auth status`, `get_usage`: no model request, no usage spent). An `ai.probe` of a `claude-code` profile asks the same and answers `{ok, error?, server: "Claude Code <version>", models}` - `ok` only on a subscription sign-in |
| `ai.claude.signIn` | - | opens Claude Code's own login (`claude auth login --claudeai`) in a console window of its own on the computer the server runs on, then watches `auth status` every 2 s for up to 15 min; answers the `aiusage` snapshot at once (`cli.signingIn`). Once signed in to a subscription it sets Claude up as `ai.claude.setup` does. IED never sees what is typed there (`docs/04` "Setting it up"). Refused when `offered` is false |
| `ai.claude.install` | - | runs Anthropic's installer (`irm https://claude.ai/install.ps1 \| iex`) in a PowerShell window of its own, then watches for the CLI the same way (`cli.installing`); refused when a CLI is found or `offered` is false |
| `ai.claude.setup` | - | adds the Claude profiles missing from the app's `ai.models` (`claude-opus`, `claude-sonnet`, `claude-haiku`, `claude-fable`) and a `claude` group to `ai.groups` unless one is there (its primary chain `claude-opus` pace 1.0, `claude-sonnet` 1.25, `claude-haiku` 1.5, then the default group's non-Claude primary; `docs/04` "Pacing"), keeping every entry already there; answers the snapshot. The server does it by itself once, the first time it finds a CLI signed in to a subscription |

| Topic | Events | Snapshot |
|---|---|---|
| `aiusage` | `usage.changed` (the whole snapshot) | the app's, not a workspace's (`docs/04` "Usage"): `{claude: {configured, offered, cli: {asked, path, version, signIn, authMethod, subscription, signingIn, installing}, refreshing, nowMs, chains: [{group, role, now, places: [{model, claude, pace?: {max, target}, state, why?}]}], usage: {known, available, plan, status, limitedBy, limitResetsAtMs, extraEnabled, extraUtilization?, updatedMs, error?, paceDays, windows: [{id, label, model?, separate?, utilization, resetsAtMs, lengthMs, through, pace, usedUp, workWeek?, daysOff?: [{startMs, endMs, at}]}]}}}`. `configured`: `ai.models` names a `claude-code` profile; `offered` false in a distributed build without Anthropic's approval (`docs/04` "Distributed builds"); `asked` false until the server first looked for the CLI and asked it (the page asks then; before, an empty `path` means nothing); `signingIn`/`installing` while `ai.claude.signIn`/`ai.claude.install` wait on their window; `signIn` is `signed_in`, `signed_out` or empty before the CLI was asked, `subscription` whether it signs in with the Claude subscription (`claude.ai` or `oauth_token`) - Claude turns are refused otherwise; nothing in it holds a Claude model back - a window `usedUp` is shown, and only the CLI's own refusal moves a turn on (`docs/04` "Usage"); a `separate` window is a model's own `model_scoped` week (Fable's), a limit on top of the session and the shared week; `chains` each group role whose chain has a Claude model, as pacing has it now (`docs/04` "Pacing"): its places in order, each `use` or `over` (its pace) with why, and `now` the model a turn of it uses; a window's `utilization` is percent used, `through` how far through it is (0-1), `pace` its use against the even line (1.0 runs out at the reset); `paceDays` is `ai.claude.paceDays` (`week`, `workweek`), and with `workweek` a weekly window has `workWeek: true`, its `through` and `pace` count only its work days, and `daysOff` the stretches off inside it, each with `at` (0-1) where the even line stands through it (`docs/04` "The work week"). It is published again whenever the settings change |
| `chats:<wsId>` | `chat.created`, `chat.changed`, `chat.restored` (a summary), `chat.deleted {chatId, deleted}`, `chat.archived {chatId, archived}`, `chat.purged {chatId}` (an unarchived chat comes back with `chat.restored`), `chat.modelChanged {chatId, model, effort}` (its pinned model or its effort changed - `chat.set`, the AI's `chat_set_model` - `""` its default) | `{chats: [summary], deleted: [{chatId, wsId, title, updatedMs, deletedMs, purgeMs, turnCount}], archived: [{chatId, wsId, title, updatedMs, archivedMs, turnCount}]}`: the deleted and the archived chats the latest first, `purgeMs` when the server removes a deleted one for good |
| `chat:<chatId>` | `turn.start`, `turn.progress`, `segment.start`, `segment.delta`, `segment.end`, `tool.state`, `approval.request`, `approval.resolved`, `question.request`, `question.resolved`, `tasks.changed`, `queue.changed`, `files.changed`, `resources.changed`, `clips.changed`, `background.changed`, `context.changed`, `turn.stats`, `turn.end`, `chat.changed`, `chat.reverted`, `draft.changed` | `{...summary, model, groupInUse, defaultEffort, draft?: {text, mentions}, tasks, queued, pending, modified, resources, clips, background, context, hasMore, turns: [its last page], pendingApprovals, pendingQuestion}`: `model` and `groupInUse` are what a turn would use now (a pinned model first, else its use's default model), `defaultEffort` the effort a turn gets when the chat names none - its sub-agent's, else its use's default (`docs/04` "Defaults by use"); empty: the model's own |

A turn is `{turnId, user: {text, from?, resumed?, mentions?, attachments?}, hops?, mode, model, group, segments, stop, recoveries, tokensIn, tokensOut, ttftMs, genMs, startedMs, endedMs}`: `from` is `{chatId, title, reply?}` - `reply` `required` (the receiver owes it a reply), `answer` (the reply the receiver required) or `notice` (IED's word that the sender's turn ended without the reply it owes, `docs/04` "Chats waiting on each other"), the same on a `message` segment - `mentions` are `{kind, ref, label}` as sent and `attachments` `{name, path, mime, bytes}` (`path` workspace-relative, in the chat's `media/` folder); `stop` is null while it runs; `tokensIn` is the last request's prompt, `tokensOut` every request's completion, `ttftMs` the last time to first token and `genMs` the time spent generating after it (tokens per second = `tokensOut / genMs`).

**Pages** (`plugins/chat/code/chats/Pages.ch`, `docs/04` "What stays in memory"): a client never gets a long chat whole. The snapshot's `turns` are its last page and `chat.history` gives the others. A turn of a page may be a part of it, its segments from `firstSeg` of `segmentCount` (both absent for a whole turn): the first turn of a page can begin after its message, the last can end before its stop. A client holds a few pages, drops the side away from what is read and asks for it again when it scrolls back there (`plugins/chat/ui/chatpane.js`); while it does not hold the chat's end it passes over the `turn.start` and `segment.start` there, and takes the chat afresh when it comes back to a running turn's end.

A segment is `{segId, type, done, model?, tokens?}` plus by type:

- `text`, `thinking`: `text`. Thinking comes from the reasoning fields and `<think>` blocks (`docs/12` "Dialect normalization"); a tool call a model wrote as text never shows as prose.
- `tool`: `tool`, `callId`, `argsText` (streamed), and once known `state` (`streaming`, `awaiting_approval`, `awaiting_answer`, `running`, `ok`, `error`, `denied`, `interrupted`), `ms` (the run, without the wait for an approval), `plus` / `minus` (lines a write added and removed), `source` (`built-in`, `Output: AI`, `Output: Build`) and `result {preview, isError}`. A write's preview is its unified diff.
- `harness`: `text` and `kind` - a note IED gave the model (`continue_after_max_tokens`, `empty`, `agent_no_finish`, ...), or one it shows only (`paused`, `routing`, `no_model`): `docs/12` "Transparency".
- `message`: `text`, `atMs` (when the model got it), and `from?`, `mentions?`, `attachments?` as a turn's `user` has them: a message sent while the turn ran, where the model got it (`docs/12` "Messages while a turn runs"). Chats from before 2026-10-23 have `steering` segments (`text`) instead, shown the same way.

Events:

| Event | Data |
|---|---|
| `turn.start` | `{turnId, mode, group, model, user: {text, from?, resumed?, origin?, mentions?, attachments?}, startedMs}` (`resumed`: IED started the turn after a restart, `relaunch` or `interrupted`, `docs/12` "Restart behavior"; `origin` `background`: IED started it to tell of background tasks that ended, `docs/04`): `model` the one the turn starts on, a pinned model or the first its chain's pace order keeps (`docs/04` "Pacing") |
| `segment.start` | `{turnId, ...the segment as it starts}` (a note's text, a tool's name and call) |
| `segment.delta` | `{segId, text}` or `{segId, argsText}`: text to append |
| `segment.end` | `{segId, tokens, ms}` |
| `tool.state` | `{callId, state, ms?, plus?, minus?, source?, result?}` |
| `approval.request` | `{approvalId, callId, tool, args, summary, why, subject, diff?, plus?, minus?}`: `why` names the mode and rule that asked; `subject` is the rule "Allow for this chat" would add (`fs.write(src/core/**)`, `shell(nuke *)`); `diff` is a unified diff, one file's hunks or several files under `---`/`+++` lines (a plugin tool's plan, `docs/26` section 8) |
| `approval.resolved` | `{approvalId, decision, by?}`; `withdrawn` when the turn ended first |
| `question.request` / `question.resolved` | `{questionId, callId, question, options, allowText}` / `{questionId, answer, by}` |
| `tasks.changed` | `{items: [{id, title, status, note?}]}`; `status` is `pending`, `in_progress`, `done`, `skipped` |
| `queue.changed` | `{queued: [text], pending: [text]}`: the messages for the next turn, and those sent to the running turn waiting for its next step |
| `files.changed` | `{files: [{path, plus, minus}]}`: what the AI wrote in this chat |
| `resources.changed` | `{resources: [{ref, title, kind, close?}]}`: the tabs plugins opened for this chat, `close` the UI command that closes one for good (`docs/04` "What a chat has open") |
| `clips.changed` | `{clips: [{name, source, lines, bytes, text}]}`: the AI's clipboard, oldest first (`docs/13` `clipboard`); `text` is the first 2 KB of the clip |
| `background.changed` | `{tasks: [{taskId, kind, title, state, startedMs, endedMs?, exitCode?, summary, chatId?, told?, output}]}`: the chat's background tasks, oldest first (`docs/04` "Background tasks"); `kind` `command`, `task` or `agent` (`chatId` the agent's chat), `state` `running`, `done`, `failed`, `stopped` or `lost`, `output` the end of its output or the agent's answer |
| `context.changed` | `{window, used, parts: [{name, tokens}]}`: the last request's prompt by part against the model's window (0 when unknown) |
| `turn.stats` | `{turnId, model, tokensIn, tokensOut, ttftMs, genMs}` after each request; `model` the one that answered (a failover moves the turn to the next model of its chain) |
| `turn.end` | `{turnId, stop, recoveries, tokensIn, tokensOut, ttftMs, genMs, endedMs}`: `stop` is `finished`, `suspended`, `user_cancelled`, `no_model`, `interrupted` or the stop reason that paused the chat (`docs/12` taxonomy; Claude adds `usage_limit` when the CLI refused the turn and no candidate is left, `not_subscription` and `no_claude_cli` when no candidate but Claude is left, `docs/04`); `recoveries` the recovery actions taken, in order ("retried after http_error 503 (1x)") |
| `chat.changed` | `{...summary, model, groupInUse, defaultEffort}`: the summary with what a turn would use now, as the snapshot has them; a client takes them when the chat's `pinnedModel`, `group`, `mode` or `use` changed, or - while no turn runs - when it says `settingsChanged: true` (the workspace's settings changed, which each chat in memory publishes then); otherwise a turn's end keeps the model it ran on (a running turn's `turn.start` names its own). The `chats:<wsId>` topic's `chat.changed` is the summary alone |

## Git

The `ied.git` plugin's server code (`plugins/git/code/`, a built-in on the plugin API, `docs/26` "Built-ins on the API") runs the **git CLI** (`docs/99` #14) in the repository without the server lock, with no optional locks (`GIT_OPTIONAL_LOCKS=0`: a status never rewrites the index and wakes the watcher), `-c core.quotepath=off`, `GIT_TERMINAL_PROMPT=0`, `LC_ALL=C`, `GIT_EDITOR=:` and machine formats (`status --porcelain=v2 -z`, `log` and `for-each-ref` with unit-separator fields). A command that changes something goes to the workspace's `git` Output source with what git said. A workspace without git on `PATH` (or the `git.path` setting) has no repositories, and `git.repos` says why. Git never runs in an untrusted workspace: a repository's configuration (`core.fsmonitor`, hooks) runs programs, so `gitrepos:<wsId>` says `untrusted` and its repositories come back when it is trusted.

**Repositories.** A workspace's repositories are the one its folder is in (`rev-parse --show-toplevel`, which may be above it) and those found in its folders down to `git.scanDepth` (2) levels, `build`-like folders skipped (the `fs.search` default excludes); a submodule is one too. A thread of the git service finds them when the workspace opens (or is trusted) and lists them on `gitrepos:<wsId>`, and finds them again when a `.git` that no listed repository has changes (one made since: `git init`, a clone; at most every 10 s for the same folder, so a `.git` deeper than `git.scanDepth` or no repository's does not make every change a search) or a listed one's `.git` is deleted. Each gets a `repoId` for this server run (`r1`, `r2`, ...); finding them again gives new ones. A change under a repository's folder or its git dir (the workspace watcher, "Files changed on disk"; a git dir outside the workspace folder gets a watcher of its own) reads its status again after 150 ms of quiet, at most once a second while changes keep coming; a change in the git dir reads its refs too. What git and its helpers write while they only read changes nothing and reads nothing again: `objects/`, `logs/` (but the stash's), lock files, `lfs/` (git-lfs's clean filter writes `lfs/tmp/` in every status that hashes a changed LFS file, which once read the status again every second, five processes each, for as long as the file stayed changed) and `fsmonitor--daemon/`, in a submodule's or a worktree's git dir (`modules/<name>/`, `worktrees/<name>/`) too. Nor does a change git ignores: the status read lists what is ignored in the same walk (`--ignored=matching`: an ignored folder whole, a folder holding a tracked file never), and a change at such a path or in such a folder - a build's outputs, `.ied/local/` - reads nothing again, where it once read the status every second for as long as a build or a chat wrote; a path the last read did not list (a folder made since) reads it once, and that read lists it. A method that changes something reads both before it answers.

| Method | Params | Answer |
|---|---|---|
| `git.repos` | `wsId` | `{repos: [{repoId, root, name, kind}], error, discovering}`: `root` workspace-relative (`""` the folder itself; `..` when the repository is above it), `kind` `repo` or `submodule`; `error` is `untrusted`, or why git cannot run; `discovering` while the repositories are being found. The same as `gitrepos:<wsId>`'s snapshot |
| `git.log` | `repoId, skip?, limit?` (200, at most 2000), `query?` | `{commits: [commit], more}`, newest first in date order over every ref (`--all --date-order`), the stashes left out. `commit` is `{oid, parents, author, email, authorMs, subject}`. `query` keeps the commits whose message, author or email has it (ASCII letters in any case) or whose hash starts with it; `skip` and `limit` then count matches |
| `git.show` | `repoId, oid` | `{oid, parents, author, email, authorMs, committer, committerEmail, commitMs, subject, body, files: [{path, oldPath?, status, added, removed, binary}]}`: `status` `A`, `M`, `D`, `R`, `C`, `T`; the files against the first parent (a root commit: against nothing) |
| `git.diff` | `repoId, path`, and `oid` (a commit's change to the file) or `staged` (true: index against HEAD; false: the work tree against the index), `context?` (3) | `{path, oldPath?, binary, hunks: [{oldStart, oldLines, newStart, newLines, header, lines}], truncated}`: `lines` start with `+`, `-` or a space; a diff over 2 MB is cut (`truncated`) |
| `git.fileAt` | `repoId, path, rev` (a commit, `:` the index, `""` the work tree) | `{text, binary, missing, truncated}` (4 MB at most): a side of a side-by-side diff |
| `git.stage` / `git.unstage` | `repoId, paths` | `{}`: `add --` / `restore --staged --` (a new repository: `rm --cached`) |
| `git.stagePatch` | `repoId, path, staged, hunk, header, lines?` | `{}`: hunk `hunk` of the file's `git.diff` (with `staged` false, the work tree's diff; true, the staged one), or the line indexes `lines` of it, staged (or unstaged); the patch is built here (`plugins/git/code/patch`: the lines not chosen are left out or kept as context) and applied with `apply --cached --recount` (`-R` to unstage). `header` is the hunk's header as the caller saw it: `conflict` when the diff has changed since |
| `git.discardPatch` | `repoId, path, hunk, header, lines?` | `{}`: the same for the work tree's diff, taken out of the work tree (`apply -R --recount`) |
| `git.discard` | `repoId, paths` | `{}`: tracked files back to the index (`restore --`); untracked ones to the IED trash (`docs/10` "Files") |
| `git.commit` | `repoId, message, amend?, signoff?` | `{oid}`; `bad_request` when nothing is staged (and not `amend`) or the message is empty |
| `git.lastMessage` | `repoId` | `{message}`: HEAD's, for amend |
| `git.checkout` | `repoId, branch, remote?` | `{}`: `switch` to a local branch; with `remote`, `branch` is a remote one (`origin/x`) and a local branch tracking it is made. Local changes go along when they can; when the checkout would overwrite them: `conflict` with `data.files`, and the client offers to stash them first |
| `git.branch` | `repoId, name, from?` (HEAD), `checkout?` | `{}` |
| `git.branchDelete` | `repoId, name, force?` | `{}`; an unmerged branch without `force`: `conflict` with git's words |
| `git.branchRename` | `repoId, name, to` | `{}` |
| `git.stash` | `repoId, message?, untracked?, keepIndex?` | `{}` |
| `git.stashApply` | `repoId, index, pop?` | `{}`; `conflict` with git's words when it does not apply cleanly |
| `git.stashDrop` | `repoId, index` | `{}` |
| `git.fetch` | `repoId, remote?` (all), `prune?` | `{opId}` |
| `git.pull` | `repoId, mode?` (`git.pullMode`: `merge`, `rebase`, `ffOnly`) | `{opId}` |
| `git.push` | `repoId, remote?, branch?` (the current), `setUpstream?`, `forceWithLease?` | `{opId}`; never a plain force |

Fetch, pull and push are **operations**: one at a time per repository (`busy` otherwise), run with `--progress`, their lines streamed as `op.progress` and their end as `op.end`. They never ask for credentials on a terminal; Git Credential Manager may show its own window on the server's desktop (F-GIT-25 puts its prompts in the UI later).

The AI's git tools (`docs/13` "git") are the plugin's too: its `git.query` server binding (`{wsId, tool, args} -> {text}`, `plugins.call`) answers each from these repositories as text, and the tools that change one run as these methods do - logged to the Git output, the repository read again before they answer.

| Topic | Events | Snapshot |
|---|---|---|
| `gitrepos:<wsId>` | `repos.changed` (the snapshot again) | `{repos, error, discovering}` (`git.repos`) |
| `git:<repoId>` | `status.changed {head, changes}`, `refs.changed {refs}`, `op.progress {opId, kind, line, percent?}`, `op.end {opId, kind, ok, error?}` | `{repoId, root, head, changes, refs, op}` |

- `head`: `{branch, oid, detached, upstream, ahead, behind, state}`; `branch` empty when detached or before the first commit, `state` `""`, `merging`, `rebasing`, `cherryPicking`, `reverting` or `bisecting`.
- `changes`: `{staged, unstaged, untracked, conflicted}`, each a list of `{path, oldPath?, status}` (`status` as in `git.show`; `?` untracked; a conflict's `status` is its two letters, `UU`, `AA`, ...). At most 5000 a list (`truncated: true`).
- `refs`: `{branches: [{name, oid, upstream, ahead, behind, current, gone}], remotes: [{name, url, branches: [{name, oid}]}], tags: [{name, oid}], stashes: [{index, message, oid}], worktrees: [{path, branch, oid, current, locked}], submodules: [{path, oid, state}]}`; the oids are full, `gone` an upstream that no longer exists.
- `op`: the running operation `{opId, kind, title, lines}` (its last 20 lines), or null.

The commit graph's lanes are laid out by the client from the commits' parents (`plugins/git`), so paging only appends.

## Profiler

The `ied.profiler` plugin's server code (`plugins/profiler/code/`, a built-in on the plugin API) owns the profiler's methods and topics; `docs/16` "As built" has their shapes. Methods: `prof.captures`, `prof.open`, `prof.import`, `prof.stop`, `prof.close`, `prof.delete`, `prof.timeline`, `prof.stats`, `prof.findZone`, `prof.zone`, `prof.flame`, `prof.frames`, `prof.frame`, `prof.memory`, `prof.leaks`, `prof.messages`, `prof.allocations`, `prof.memoryTrend`, `prof.plots`, `prof.hitches`, `prof.threads`, `prof.window`, `prof.locks`, `prof.lockHold`, `prof.annotations`, `prof.annotate`, `prof.updateAnnotation`, `prof.deleteAnnotation`, `prof.summary`, `prof.compare`, `prof.processes` and `prof.attach` (Attach to Process, `docs/16` "Attaching to a running program") - every query names a `captureId` (`<wsId>:<16 hex digits>`, stable for a file across restarts) and answers in nanoseconds since the capture started; a capture not in memory is read from its file first (`unavailable` when it cannot be). Topics, pushed by the plugin: `profs:<wsId>` (the workspace's capture library and how a program connects; event `captures.changed`) and `prof:<captureId>` (a capture's status; events `stats` while it records, `ended`, and `annotations` - every note - when one is added, changed or deleted). Instrumented programs do not use this protocol: they stream the IED Trace Protocol (`docs/16`) to the plugin's own loopback listener.

## MCP

The `ied.mcp` plugin's server code (`plugins/mcp/code/`, a built-in) owns the MCP servers of each workspace (`docs/04` "MCP"). Topic `mcp:<wsId>`, pushed by the plugin, event `servers.changed` with the whole snapshot: `{wsId, trusted, problems: [text], servers: [{name, source ("settings" or "plugin <id>"), transport (stdio, http), target (its command line or URL), enabled, permission, privacy, preload, timeoutSeconds, startSeconds, state (stopped, starting, running, failed), error?, log: [its last lines: standard error, "[IED] ..." notes], toolsKnown, tools: [{name, aiName, title?, description (its first line), preloaded, readOnlyHint}], resources (a count), serverName?, serverVersion?, protocolVersion?, instructions?, pid?, upMs?, restarts, restartInMs?, calls}]}`. Methods: `mcp.status {wsId}` (the snapshot), `mcp.test {wsId, name, server?}` (the server `name` started again, or with `server` a configuration not saved yet tried apart and stopped: `{ok, ms, serverName?, serverVersion?, protocolVersion?, instructions?, tools: [{name, aiName, description}], error?, log}`), `mcp.restart {wsId, name}` and `mcp.stop {wsId, name}` (the snapshot; `not_found` for a name the workspace has none of), `mcp.resources {wsId}` (`{resources: [{server, uri, name, title?, description?, mimeType?}]}`, starting the servers whose lists are not known yet). Each workspace has the output source `mcp` ("MCP").

## Liveness

- Client pings every 20 s; the server closes sockets silent for 60 s. The server also pings (WebSocket ping frames) to keep proxies alive.
- The client reconnects with jittered exponential backoff (0.5 s -> 15 s cap) and shows the reconnecting banner (F-SHL-34). Input typed while disconnected stays in the UI and is sent (with its `opId`) after resume.

## Versioning

- `proto` is an integer. The server supports the current and previous version during upgrades; a mismatch beyond that sends `bye { reason: "protocol-mismatch" }` and the client reloads to fetch the matching frontend from the server (the server always serves its own matching client, so this only happens across a server update).
- Additive changes (new topics, new event kinds, new optional fields) do not bump `proto`. Clients ignore unknown event kinds.

## Local control channel (CLI <-> server)

The `ied` CLI and the second-instance handoff (F-SRV-2) use a named pipe `\\.\pipe\ied-<user-sid>` with newline-delimited JSON-RPC 2.0. The pipe's only access entry is the current user and remote clients are refused (Bedrock `Net::LocalListener`). A client refuses a pipe whose server runs as another user, which defeats a squatted name. The CLI never talks HTTP, so it works even when the HTTP bind is LAN-only.

The pipe name is the single-instance lock: the server claims it before anything else, and a second server exits with code 3 ("another ied-server runs for this user").

| Method | Result |
|---|---|
| `url` | `{url}`: `http://<host>:<port>/?t=<launch token>`, which signs a browser in once (`docs/11`) |
| `open {path, line?, col?, in?, reveal?}` | `{wsId, path, url, revealed?}`. `path` is absolute. A folder becomes a workspace unless one is open on that folder already - one inside an open workspace too (the folder of a file opened alone, a project's subfolder), with `path` empty: Open Folder opens the folder picked, as in Visual Studio, and never names it as a path in the workspace that holds it, which the web client would open as a file. A file opens in the solution nearest above it, else in the workspace that holds it, else its folder becomes one (`docs/03` "Opening"); `path` in the result is workspace-relative (a linked project's file: `@<project>/...`), and the server topic gets `workspace.opened`. `in` (absolute) names the workspace to open it in instead: a solution file, or a folder - its one solution, else the folder itself, never a workspace above it that holds it (a game's editor opens a package's script in the game's solution, which links the package, though the package's checkout has a solution of its own above the file). The file is named by its path there, in the folder or under a project the solution links to (the solution read again first when its model links none: `nuke init --ied` may have written it since it opened), whether or not the workspace is trusted - reading a linked file of an untrusted one fails with `untrusted`, saying to trust it; an `in` that is neither a solution nor a folder is bad params, and a file the workspace does not hold is refused. With `reveal`, a client that has the workspace open is asked to show the file instead of the caller opening a window: its server publishes `workspace.reveal {id, path, line, col}` on `ws:<wsId>`, the first client to claim it (`ws.claimReveal {wsId, id}` -> `{claimed}`) shows the file and brings its window to the front (the desktop app's `focus`), and `revealed` says whether one could; false when the workspace's server is not ready or no client has it open. The `ied` CLI asks with `reveal` and opens a window only when nothing was revealed, so `ied <file>` for a workspace open already goes to its window. The URL ends in `#open=<wsId>/<path>[:<line>[:<col>]]`, which the web client reads once it has signed in: it shows that workspace and, once its layout is in place, runs the `fileOpener` command (`docs/02`), the editor's showing the file at the place and a Markdown file's preview beside it. |
| `status` | `{serverVersion, pid, url (without a token), workspaces, clients, relaunch}`: `workspaces` the summaries with their servers (above), `relaunch` true while the server asks the desktop app watching it to relaunch it (`docs/27` "Relaunch") |
| `relaunch.claim` | `{claimed}`: the desktop app takes the relaunch `status` shows, and the server leaves it to the app; false when none is shown |
| `stop` | `{}`, then every workspace server is stopped, every socket gets `bye {reason: "shutdown"}`, the pipe closes and the process ends |
| (later) `open {wait: true}` | blocks until the document closes (git's editor) |

The pipe is the master's. Its workspace servers use it too, with methods only they call (`params.wsId` their workspace):

| Method | Does |
|---|---|
| `master.workspace {wsId, summary, solutionFile?}` | the workspace's name, kind or trust changed (a folder made a solution: the recent projects take the solution file); `workspace.changed` on `server` |
| `master.settings {key, value}` | writes `key` in the app tier as `settings.set` does (`value` null removes it); the master is the one writer of `settings.json`, re-reading it first |
| `master.trust {root, trusted}` | records a trust choice in `trust.json` and the audit log |
| `master.open {path}` | `{workspace: summary}`: a folder or solution a workspace server's method made (`project.create`, `project.import`) opened in a server of its own |
| `master.binding {name, args}` | `{result}`: a server binding the master's plugins answer (`docs/26` "Servers") |
| `master.relaunch {reason}` | `IED::RelaunchServer` from a workspace server's plugin: the master's relaunch (`docs/27`) |
| `master.notify {level, text}` | a notification a workspace server's host raises (a language tools install ending, `docs/26` "Language tools"): the master's `server.notify` |

Each workspace server has a pipe of its own, `<master's pipe>-<wsId>`, which the master's supervisor alone uses: `status` (`{wsId, pid, port, sessionEpoch, workspaces, clients}`; the server is ready once it answers with its own pid and a port, which it opens once its plugins' code has started - at most 10 s), `stop` (as the master's, for its workspace), and `settings.changed` / `choices.changed`: the master wrote `settings.json` / `plugins.json`, and each workspace server reads it again before the master answers whoever asked for the write (a client that asks its workspace server next sees the change; their file watchers would take a moment). `binding {wsId, name, args, waitMs}` -> `{result}`: a master plugin's `IED::CallInWorkspace` (`docs/26`) - the server binding `name` of this server's plugins for that workspace, called with `args` and `wsId`.

Errors are JSON-RPC 2.0's: -32700 not JSON, -32600 not a request, -32601 no such method, -32602 bad params, and -32000 for anything a method refuses (a path that does not exist).

**The CLI** (`cli/`, `ied.exe`) follows `ied [--in <workspace>] [<path>[:<line>[:<col>]]]`, `ied status`, `ied url` and `ied stop`; `--in` is `open`'s `in`, handed on to the desktop app when it opens the window. When no server runs, it starts `ied-server.exe` from beside itself (the installed layout) or the sibling build folder. That server has no shared streams, so it gets a hidden console of its own and outlives the terminal. It is started with `--static` set to the nearest `frontend/` folder, and falls back to a free port when 8765 is taken. The CLI then opens the browser at the returned URL. `ied stop` returns once the pipe has closed.

## Open items

- Binary frames for terminal/profiler bulk (v1.1) - measure first.
- Whether `doc` rebase needs to support two simultaneous human writers (current answer: no, lease model).
