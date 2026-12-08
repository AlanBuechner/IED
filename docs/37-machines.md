# 37 - Machines: working across the owner's computers

## Purpose

Owner, 2026-12-07 (task T-5): "we should be able to access projects on other computers if they are connected to the same
IED config server and expose projects to the server. this also goes for spreading work on a single project across
multiple computers. for example an agent could send a project to another one of my computers to do some work like
testing that it works on another OS or testing performance on lower end hardware. this includes allowing chats to talk
to each other across computers or having a chat tunnel into another computer so things like claude will still work
across the computers without me needing to set them up on each computer. chats can move from computer to computer. this
also includes being able to keep all the computers up to date with the latest build of IED".

Every IED of the owner's already follows one config server (docs/35), the one place all of them reach: the NAS. So the
config server becomes the meeting point of the owner's **machines** as well: each IED that joins is listed there with
what it is (system, processor, memory, IED build) and the projects it exposes, and the config server relays work
between them. No machine needs to reach another directly - a laptop behind NAT, a desktop with no port open - and no new
credential exists: a machine is its reader token (docs/35, `reader <machine>`), which the config server already checks.

## Layers

```
 machine A (desktop)                 config server (NAS)                    machine B (Linux laptop)
 +- chat: machine_run(B, ...)        /config/v1/machines   the list          +- master: MachineLink
 |   -> ied.machines (workspace)     /config/v1/machine    a card, an inbox   |   inbox (waiting GET) -> handler
 |   -> master pipe                  /config/v1/machines/B/call  -> B's inbox |   -> ied.machines/run in a copy
 +- master: MachineLink  ---------> waits for B's reply <------------------- +- reply POST
```

1. **The relay** (host, `src/configserver/ConfigMachines.*` on the config server, `MachineLink.*` in each master): the
   list of machines with their cards, an inbox per machine that its master follows with one waiting request, calls
   that wait for the callee's reply, and a store of blobs (files on their way between machines). Generic: it knows
   machines, methods, JSON and bytes - nothing of chats, builds or Claude.
2. **The plugin API** (`src/api/Machines.ch`, `IED::Machines`, permission `machines`): a plugin calls a method on
   another machine, serves methods other machines call (in the master), adds its part to this machine's card, and moves
   files through the blob store. A workspace server's call goes through its master (the control pipe).
3. **Features**, each a plugin on that API (AGENTS.md hard rules 1 and 7):
   - `ied.machines` (`plugins/machines`): a project's files sent to another machine and commands run there - the
     workspace's copy, or a project that machine exposes - for the AI (`machine_list`, `machine_run`) and the owner
     (Settings > Environment > Machines); IED kept up to date on every machine.
   - `ied.chat`: Claude through another machine (the tunnel), chats on other machines (create, send, read) and a chat
     moved to another machine.

## Joining

App settings, all User settings a config server cannot set (`"x-ied-shared": false`, docs/07):

- `machines.enabled` (false): this machine joins the machines of the config server it follows. Off, it is not listed,
  follows no inbox, takes no work and calls no other machine. Turning it on is the owner's say that the other machines of
  that config server - each one holding a reader token the owner made - may run work here.
- `machines.projects` ([]): the projects this machine exposes, `[{path, name?}]` (a folder or a `.iedsln`; `name`
  defaults to the folder's name). Another machine can run commands in an exposed project, open chats in it and see it in
  the list; nothing else of this machine's disk is reachable, except the copies other machines send it (below), kept
  under this machine's data folder.

The master's `MachineLink` runs once `machines.enabled` is on and the config server is followed (`configServer.url`,
the same token and certificate as the mirror): it puts this machine's **card**, then follows its inbox with a waiting
request (25 s, then again); the inbox answer also says the version of the machine list, so the list is fetched again when
it changed and the `server` topic's `machines` field follows it (`machines.changed`). It tries again after 1 s, doubling
to 30 s, like the mirror; a change of the settings or of the secret store wakes it.

The card (`PUT /config/v1/machine`): `{host, os, arch, cpus, memoryMb, ied: {version, commit?, install}, projects: [{name,
path}], startedMs, plugins: {<plugin id>: <its part>}}` - `install` is `checkout` (an install whose `install.json` names a
source), `dist` (a release from the owner's Gitea, docs/21), or `source` (running from the checkout itself); a plugin
adds its part with `IED::Machines::SetCard` (the chat plugin says whether Claude is signed in here; `ied.machines` its
build and update, below).

### Settings > Environment > Machines

The shell's own page (`frontend/src/shell/machinespage.js`, its model `machinesmodel.js`), beside Config Server, edits
`machines.enabled`, `machines.projects` and `machines.autoUpdate`, always in the User tier whatever tier the window edits:

- **Status**, live from the `server` topic's `machines`: a dot and a word (Online green, Connecting blue, Cannot be
  reached / Refused red with the error, Not joined gray), the name the config server knows this machine by, Retry now
  (`machines.retry`) while it is in trouble or connecting; without a config server followed, a link to Config Server.
- **This machine**: Join (`machines.enabled`) and Update IED by itself (`machines.autoUpdate`), each a check box with what
  it allows.
- **Exposed projects**: each with its name (an input: empty is the folder's name, Enter or leaving it renames, Escape
  undoes), its path, and a trash button; a folder field (kept as a draft, docs/15 "Never lose input") with Add folder,
  and Add this workspace while the window shows one not exposed yet. Two projects of one name or one folder twice are
  refused under the list.
- **Machines**: this machine first, then by name, each a row - online or last seen and its host; system, cores and
  threads, memory; IED's version, its kind of install (Checkout, Release, Source), its commit or release, and Behind
  (another machine with the same kind of install announces a newer build: a later `buildMs`, another commit) or Newest;
  its update's progress (Updating: git pull / nuke install-ied / the release's installer, Up to date, Updated, Update
  failed: why); why it cannot update; the projects it exposes; Claude (the chat plugin's card part). **Update** asks that
  machine (`ied.machines/updateMachine`, below) and is offered while it is online, can update and no update runs there;
  **Update all (n)** asks every machine that is behind. A refusal shows under the list.
- At phone width the label column stacks, a project's path goes under its name, and each machine is two columns with its
  name and Update across.

The config server's own page (`/config/`, docs/35 "The web page") has a **Machines** section: each machine that joined
as a card - online or last seen, system, processor and memory, IED build (behind when another of its kind is newer), its
update, projects, Claude, when it started - followed with the waiting `GET machines?since=` request; the nav counts those
online.

## The config server's side (`/config/v1/`, every request with a token as in docs/35)

| Method | Path | Answers |
|---|---|---|
| GET | `machines[?since=<version>&wait=<s>]` | `{version, you, machines: [{name, online, lastSeenMs, card}]}`; with `since` it waits (at most 60 s) until the version differs |
| PUT | `machine` | the caller's card (a JSON object, at most 64 KiB): `{name, version}`; the caller is listed as the machine named by its token |
| DELETE | `machine` | the caller leaves the list (`machines.enabled` turned off) |
| GET | `machine/inbox?after=<seq>&wait=<s>&machines=<version>` | `{seq, machines, messages: [{seq, id, from, method, params}]}`: the calls after `after`, waiting (at most 60 s) for one or for a machine list version other than `machines`; the request is the machine's presence |
| POST | `machine/replies/<id>` | the callee's answer to call `id`: `{result}` or `{error: {code, message}}`; 404 for a call that is no longer waited for |
| POST | `machines/<name>/call` | `{method, params, timeoutMs}` (at most 120 000): the call put in `<name>`'s inbox, and the request waits for its reply: `{result}`, or the callee's `{error}` with 502; 409 `offline` for a machine that is not online, 504 `timeout` when no reply came in time |
| PUT | `blobs/<sha256>` | bytes (at most 16 MiB) whose SHA-256 must be the name: `{hash, size}` |
| GET | `blobs/<sha256>` | the bytes |
| POST | `blobs/missing` | `[hash]`: `{missing: [hash]}`, those the store does not hold |

- A machine is **online** while it has an inbox request open, or ended one less than 40 s ago; the list's version
  changes when a card changes or a machine comes online or goes offline (a sweep every 5 s sees the time out).
- A call carries `from`, the caller's token name, set by the server: a machine cannot speak for another. Calls are
  relayed, not queued: a call to a machine that is not online is refused at once, and a call whose caller gave up is
  dropped from the inbox (its reply is answered 404). An inbox holds at most 256 calls; a call's params at most 1 MiB.
- Blobs live in the config server's data folder (`<data>/machine-blobs/`, not the served config folder), each removed a
  day after it was last put or read. They carry what a call cannot: a project's files on their way to a copy, a chat's
  folder on its way to another machine.
- A restart of the config server keeps the list (`<data>/machines.json`: each machine's card and when it was last seen,
  offline until it is heard from again) but not the inboxes: a call under way fails (its caller says so), and each
  machine, refused its next inbox request (409, no card), puts its card again.
- The security log gets `machine-joined` and `machine-left` (the name); each call is a line in the config server's log
  (`machine call A -> B ied.machines/start`).

## The plugin API (`src/api/Machines.ch`)

```
include "api/Machines.ch"
// Another machine's answer, waiting at most 60 s.
Core::String result, problem;
if (!IED::Machines::Call(Core::StringView("laptop"), Core::StringView("ied.machines/start"), params.View(), 60000, result, problem)) ...
// In the master: methods other machines call, on a thread of the link's own.
IED::Machines::Serve(Core::StringView("ied.machines/start"), [](Core::StringView from, const Serialization::DomNode& params) -> IED::Result { ... });
```

- `StateJson()`: `{enabled, state, name?, error?, machines: [...]}` - this machine's link (`off`, `connecting`,
  `online`, `unreachable`, `refused`) and the list as the config server last gave it.
- `Call(machine, method, paramsJson, timeoutMs, result, problem)`: any thread, master or workspace server.
- `Serve(method, handler, problem)`: the master's copy of a plugin only; `method` is `<plugin id>/<name>`; the handler
  runs on a thread of its own per call (it may wait: a long job answers at once and is followed with further calls) and
  is dropped when the plugin unloads. A call of a method nothing serves is answered `not_found`.
- `SetCard(partJson, problem)`: the plugin's part of the card (the master only).
- `PutFile(path, hash, problem)`, `GetFile(hash, path, problem)`, `Missing(hashesJson, missingJson, problem)`: a file
  of this machine into the blob store and out of it (any server; a workspace server's go through its master, by path).

## Projects on other machines (`ied.machines`)

- **Run in a copy of this workspace** (`machine_run(machine, command)` without `project`): the workspace's files - git's
  tracked and untracked-but-not-ignored files in a repository (`git ls-files -co --exclude-standard`), else every file
  the workspace's ignore rules keep - are listed with their SHA-256 (cached by size and time); the other machine says
  which it lacks (`ied.machines/plan`); those go to the blob store in packs of up to 8 MiB; it writes them into its copy
  (`<data>/plugins/ied.machines/copies/<from>/<workspace key>/`) and removes what the list no longer has
  (`ied.machines/apply`). The first send of a large repository moves all of it once; each later one moves what changed.
  `.git` is not sent: the copy is the working tree, not the history.
- **Run in an exposed project** (`project: "<name>"`): the command runs in that machine's own checkout, as it is there.
- A command is a job (`ied.machines/start` -> `{job}`, `ied.machines/wait` with the output since an offset, `ied.machines/stop`),
  run by the machine's shell (`cmd /c` on Windows, `sh -lc` elsewhere), so a 20-minute build is a series of short
  calls and its output arrives as it is made. The tool waits for the end (or its `timeout_s`) and answers the exit code,
  the time and the output's end; stopping the chat stops the job.
- The AI's tools (deferred group `machines`): `machine_list` (each machine: online, system, processor, cores, memory,
  IED build, exposed projects, Claude) and `machine_run`. The `machines` skill says when to use another machine:
  another operating system, slower hardware, a long build off this machine.

## Chats across machines (`ied.chat`)

### Claude through another machine

The chat plugin's master asks this machine's Claude Code CLI soon after it starts and then as the usage keeper does
(docs/04 "Usage"), and its part of the card says what it answered: `plugins["ied.chat"] = {claude: {installed, version,
signedIn, subscription}}` - `subscription` when it is signed in with the Claude subscription, the only sign-in IED runs.

`ai.claude.machine` (app, not shared: each machine its own) says where a chat's CLI runs:

- `auto` (default): this machine's own when it is installed and signed in to the subscription; else the first online
  machine, by name, whose card says so (`ClaudeMachine.ch` PickClaudeMachine).
- a machine's name: that machine's always (its own name: this machine's).
- empty: this machine's only.

Through another machine, only the CLI's process runs there: the chat, its turn loop, its tools (the CLI's tools/call
control requests come back here as with a local CLI) and its permissions stay here. `ClaudeProcess` (ClaudeCli.ch) is the
same to the session either way; a relayed one speaks to the provider's master (`ClaudeRelay.ch`) through these methods:

| Method | Params -> answer | |
|---|---|---|
| `ied.chat/claude.start` | `{arguments, system?}` -> `{channel}` | refused when Claude is not installed or signed in to the subscription there |
| `ied.chat/claude.write` | `{channel, seq, text}` -> `{}` | the CLI's input in parts of at most 256 KiB, numbered: a part taken already is skipped |
| `ied.chat/claude.read` | `{channel, after, waitMs}` -> `{text, next, ended}` | its output after byte `after`, waiting at most `waitMs` (20 s) for some |
| `ied.chat/claude.stop` | `{channel}` -> `{}` | |
| `ied.chat/claude.account` | `{refresh?, force?}` -> the account | the provider's Claude account, asked of its own CLI (`RefreshHere`) |

- The provider runs its own CLI (`ai.claude.command` there, else FindClaude), with its own environment
  (ClaudeEnvironment) and `ClaudeBaseArguments` - `--tools ""`, no built-in tools - plus only the session's own flags
  the asker sends (`--permission-prompt-tool`, `--allowedTools`, `--system-prompt-snapshot`, `--system-prompt-file`,
  `--model`, `--effort`, `--resume`, `--no-session-persistence`; anything else is refused). The system message comes in
  `system` and is written beside the channel; the CLI runs in `<data>/plugins/ied.chat/relay/<asker>/`, one folder per
  asking machine, so `--resume` finds the session there again.
- Output is kept until the asker reads past it, so a read whose answer was lost is answered again; a channel no read
  came for in 2 minutes is stopped (the asker is gone). The asker's reader gives up after 60 s without an answer, and the
  session then ends as a local CLI that died does (a new one is started at the next step, resuming).
- A session that moves between machines (the setting changed, a machine went offline) cannot resume there: it starts
  anew and is told the chat so far, as after any failed resume (docs/04).
- The asking machine's Claude account (`ai.usage`, the aiusage topic, pacing) is the provider's: the master's refresh asks
  `ied.chat/claude.account` there and takes its state, and the snapshot's `claude.cli.machine` names the machine (the
  Claude settings page shows "on laptop"). Rate-limit events and get_usage answers of the relayed sessions reach the
  asking machine's account as a local session's do. A machine that runs Claude for another sets up the Claude models
  there too (Setup), once that machine is signed in.
- A turn says which machine it runs Claude on (a routing note); with no machine to run it, it waits for Claude as one
  with a signed-out CLI does (docs/04).
- The master's account keeper looks every 15 s whether the machine it would pick is another than the one it uses -
  this machine joined and a machine with Claude is online, the machine it ran on went offline, `ai.claude.machine`
  changed - and asks again at once when it is, rather than at its next usage refresh (2026-12-08: the owner's laptop,
  joined after its first look, waited 5 minutes). And the card's part is put at the first ask whatever the usage's
  freshness: the chats' own sessions keep the usage fresh while they run, which had kept the desktop's card without
  it.

### Chats talk across machines

`chat_list`, `chat_read`, `chat_send`, `chat_create` and `chat_wait` take `machine`; `chat_list` and `chat_create` a
`project` that machine exposes (the only one when it exposes one). Here a chat of another machine is named
`<chatId>@<machine>` - in the messages it sends (`from`), the replies owed it and those it owes - so what chats talking to
each other keep holds across machines (docs/04 "Chats waiting on each other"):

- A message carries the sender's chat, title and hop count; the receiving chat is told `Message from chat "Lead"
  (c1@desktop)` and the call that replies, `chat_send({"machine": "desktop", "chat": "c1", ...})`.
- `require_reply` across machines: the debtor (there) keeps the debt naming `c1@desktop`; the creditor (here) keeps the
  reply it awaits from `c2@laptop` in its own awaits and chat.json (`awaitsRemote`) - no debtor here to make it from - so
  it may suspend and is woken by the reply. Paying, a question back, a turn that ended without the reply (its answer is the
  reply, or IED's notice) and a deleted debtor work as between chats of one machine: the message says what the sender's
  own debts did (`paid`, `paidQuestion`, `owe`, `question`) and the other side follows.
- A new chat on another machine keeps its starter's privacy (docs/04 "Three settings, each its own"), runs on the model
  and effort chosen for it (a model of that machine's `ai.models`) and works in that machine's own checkout of the project.

The master serves the other machines' requests and hands each to the workspace server of the chat's project
(`IED::CallInWorkspace`, docs/26: the project opened there as `ied <path>` opens it when it is not open), through the
binding `chat.machine`:

| Method | Params -> answer |
|---|---|
| `ied.chat/chat.create` | `{project, title?, text, mode?, model, effort, hops, requireReply, privacy, from}` -> `{chatId, title, said}` |
| `ied.chat/chat.send` | `{chat, text, hops, reply, owe, question, paid, paidQuestion, from}` -> `{started, title, said}` |
| `ied.chat/chat.read` | `{chat, turns, from}` -> `{text, title}` |
| `ied.chat/chat.state` | `{chat, from}` -> `{running, said, stop?, answer?, reason?}` (chat_wait asks it every 2 s) |
| `ied.chat/chat.list` | `{project?}` -> `{text, project}` (hidden chats left out) |
| `ied.chat/chat.receive` | `{project, chat, files: [{path, parts: [hash]}], awaits, text, from}` -> `{chatId, project}` |

`from` is the sending chat (`{chat, title}`); its machine is the one the config server says called. A chat is reached by
its id only where its machine's master knows its workspace (`chat-routes.json` in the plugin's state): a chat that
messaged another machine (the master binding `chat.route`, which its workspace server calls before it sends), or one
another machine started or moved there. Nothing else of a machine is reachable but the projects it exposes; a hidden chat
is read only by the chats linked to it.

### A chat moves

`chat_move({machine, project?, text?})` marks the chat to move once its turn ends (end the turn after calling it; a chat
that runs until stopped, or a sub-agent's, does not move). Then, on a thread of its own:

1. The chat's folder - chat.json, turns.jsonl, context.json, media - goes into the blobs, a file larger than 15 MiB in
   parts; the chats here it owes or is owed replies by are routed, so its messages from there reach them.
2. The other machine fetches the files into `chats-incoming/`, moves them among the project's chats and loads the chat:
   the ids in its debts are named as that machine names them (`c1` here is `c1@desktop` there, `c2@laptop` is `c2`), the
   chats there that it owed or that owed it name it as theirs again, and a turn starts: "This chat moved here from the
   machine desktop ... Go on with the work here", then `text`.
3. Here the chat stays, titled "(moved to laptop)", its summary's `movedTo` `<chatId>@laptop`; the owner's message and
   another chat's chat_send to it are refused with where it is now, and so is another machine's request. The chats here
   that it owed or that owed it name it `<chatId>@laptop` from now on.

A move that fails (the machine offline, the project not exposed, a blob not stored) leaves the chat here, and a turn
tells it why. The project there is that machine's own checkout: what the chat changed here is not in it unless it was
pushed or sent (`machine_run`). A Claude session does not move: there it starts anew and is told the chat so far.

## IED on every machine (`ied.machines`)

Each card says its IED build; Settings > Environment > Machines shows them side by side and which are behind the newest,
with Update (one machine) and Update all. An update runs on the machine itself as its install allows - a release from
the owner's Gitea (`dist`: the installer the release made, docs/21), or a checkout (`git pull --ff-only`, then
`nuke install-ied`) - and relaunches it (docs/27 "Relaunch"); chats, builds and terminals resume from disk (docs/12).
`machines.autoUpdate` (off) updates this machine by itself, when nothing runs, once another machine of the same kind of
install announces a newer build.

As built (`plugins/machines/code/MachineUpdates.*`, the master's copy of `ied.machines`):

- **The card's part** `plugins["ied.machines"].update`: `{install, commit?, buildMs?, version?, can, why?, auto, job?}` -
  `buildMs` is when the build was made: a checkout's or a source's commit time (`git show -s --format=%ct`), a release's
  `built` (its `install.json`); `can` false with `why` for an install that cannot update itself (one that runs from its
  checkout, whose programs it holds open; no `install.json`; a release with no server; a checkout that went away);
  `auto` is `machines.autoUpdate`; `job` the last update, `{id, from, state: running|succeeded|current|failed, step,
  message?, startedMs, endedMs?}`. The part is put again at each step, so every machine's list follows an update.
  "Newer" compares machines of the same kind of install only (a release's time and a commit's are not comparable), and
  the same commit is never newer.
- **`ied.machines/update`** `{dryRun?}` (served to the other machines) answers at once: `{job, started}` (a run already
  going is answered as it is, `started: false`), `{plan: [{kind, title, argv?, cwd?, env?}]}` with `dryRun`, or the
  refusal "this machine cannot update its IED: <why>". Its steps, on a thread of its own:
  - a checkout: `git pull --ff-only` in the source; when HEAD is then the installed commit it ends `current` ("already
    up to date") and installs nothing; else developer mode's install build (the `ied.developer.install` binding,
    docs/28 - one at a time, shown on the Developer page and the status bar); a build that fails ends `failed`,
    nothing installed;
  - a release: first the server's `latest/release.json` (the step `check`): when the release it names is not newer
    than this one - the same version or commit, or built no later - the job ends `current` and nothing is installed, so
    a machine running a newer release than `latest` (a test release) is never taken back to it; else its installer
    from the server `install.json` names, `irm <server>/api/packages/<owner>/generic/<product>/latest/install.ps1 | iex`
    (`curl -fsSL .../install.sh | sh` on Linux) with `DIST_DIR` this install's folder and `DIST_VERSION` the release the
    check found (latest moving meanwhile changes nothing); when `install.json` then names the same version and commit,
    `current`;
  - then `IED::RelaunchServer`: the job, `succeeded`, is kept in the plugin's state folder (`update-job.json`), so the
    relaunched IED's card still says how its update went.
- **`ied.machines/updateState`** `{}` -> `{build: {install, commit, buildMs, version, source, can, why, auto, autoWhy?},
  job?, log}` (the last 200 lines the steps printed).
- **The page's methods** (the master's, through `plugins` routing): `ied.machines/updateMachine` `{machine, dryRun?}` -
  this machine's update at once, another's through the relay (`IED::Machines::Call`, 30 s) - and
  `ied.machines/updateInfo` `{}`, this machine's `updateState`.
- **`machines.autoUpdate`** (the plugin's setting, User tier, not shared): 10 s after start, then every minute, it
  looks whether another machine of the same kind of install announces a newer build and nothing runs here - no
  workspace is open in the master (a workspace's chats, builds and terminals run in its server, and nothing in the plugin
  API says whether a turn runs in it yet), and for a checkout no nuke run holds the checkout (`ied.developer.nuke:<checkout>`,
  docs/28) - then updates as Update does, its job's `from` "auto (<machine> has a newer build)". It tries a given
  newer build once: a checkout whose pull brings nothing (the other machine's commit is not pushed) does not loop.
  `updateState`'s `autoWhy` says why it did not, at its last look.
- Checks: unit `server.machines.updates` (installs read from `install.json`, plans, ISO times, the newer build of a
  kind); server checks `test_machine_updates.py` (a machine that cannot update refused with why, also through the page's
  `updateMachine`; a release's plan and its build time; a checkout's real `git pull` - nothing newer ends `current`, a
  pushed commit is pulled and the fake checkout's install build fails with nothing installed and no relaunch; autoUpdate
  following a newer build announced by another checkout install); frontend `machines.test.js` and `configpage.test.js`.

## As built (2026-12-07)

- **The relay** (config server): `src/configserver/ConfigMachines.*` (the list, presence, inboxes, calls and replies, the
  sweep, `machines.json` in the data folder, blobs in `<data>/machine-blobs/`), routed from `ConfigApi::Machines`
  (`IsMachinesPath`). `ConfigOutcome` moved to `ConfigPackages.ch`, which both share.
- **The link** (each master): `src/configserver/MachineLink.*` - the card (`CardJson`; `MachineHostName`, `MachineOs`,
  `MachineArch`, `MachineInstall`, `MachineProjectsJson`), the thread that puts it and follows the inbox (`Run`, `Turn`,
  `AskInbox` abandoned when a wake finds another server, token or card), calls dispatched on threads of their own
  (`Dispatch`), the list fetched when its version changes (`FetchList`), outgoing calls, served methods (the host's own
  `machine.ping`: `{pong, from, atMs, echo, card}`), card parts and blobs. `ConfigServerTarget` (the mirror's URL, token
  and certificate, now shared). The `server` topic's `machines` (`src/services/Presence.cf`), `machines.state` and
  `machines.retry`, the settings' and secrets' wakes, `master.machines.*` on the control pipe (`Control::MachinesCall`)
  for workspace servers, a plugin's methods dropped when it unloads (`CodeRuntime::Unregister`).
- **The API**: `src/api/Machines.*`; the permission `machines` in the manifest schema; `machines.enabled` and
  `machines.projects` in the host settings schema.
- **`ied.machines`** (`plugins/machines`): `MachineFiles` (listing with git, hashing with a cache, manifests, packs of
  8 MiB with files in segments), `MachineCopies` (`plan`, `apply` on a thread of the plugin's own, `applied`; the
  record beside each copy), `MachineJobs` (`start`, `wait`, `stop`; the system's shell, output kept to its last 4 MiB,
  a time limit), `MachineTools` (`machine_list`, `machine_run`; the cache and outgoing packs in the plugin's state
  folder), the `machines` skill.
- **Checks**: unit `server.machines` (presence, names, cards, a call and its reply, a timeout, offline, a restart,
  blobs, the card's projects and install) and `server.machines.plugin` (copy paths and keys, packs across segments with
  an empty file and a duplicate, a copy applied twice - kept, written, removed, a move from bytes it held, a command's
  output left, an edited file sent again - output slices, tails, exposed projects); server checks `test_machines.py`
  (two machines joined and listed with their cards and the `server` topic; `machine.ping` relayed with its caller's
  name, a method nothing serves, an unknown machine; a machine that turns `machines.enabled` off leaves and comes back;
  one not joined, one refused; a config server restarted on its port gets every card again; blobs) and
  `test_machine_run.py` (a chat on one machine lists them and runs commands on the other in a sent copy - everything
  the first time, nothing when nothing changed, a change, a new file and a removed one the next, a command's output
  kept - and in an exposed project with `cwd`; a failing command, a time limit, an unknown machine and project).

## Open items

- Direct connections between machines (a stream not relayed by the config server) for large transfers.
- A browser on one machine showing another's workspace (the web client through the relay).
- `chat_create`/`chat_move` without a project: into the copy of this workspace `machine_run` keeps there (sent first).
- An exposed project a machine opens for a chat is not trusted by itself: its chats run commands once the owner trusts
  it on that machine.
- The copy is the sender's working tree byte for byte: line endings as checked out there (the skill says how a CRLF
  script fails on Linux).
- A file larger than a pack goes in segments; a whole send of a large repository the first time moves all of it through
  the config server (later sends move what changed).
