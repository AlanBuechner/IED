# 04 - AI design: models, routing, privacy, context, knowledge, egress

## Purpose

The AI is a first-class citizen of IED. This doc covers the AI runtime's cross-cutting design. Companion docs: `docs/12` (agent loop, modes, sub-agents, stall protection), `docs/13` (tools), `docs/14` (system prompt), `docs/features/07-chat.md` + `08-ai-runtime.md` + `16-orchestration.md` (feature lists).

## Where things live

- **AI runtime (the `ied.chat` plugin's server code, `plugins/chat/code/`, a built-in on the plugin API - `docs/26` "Built-ins on the API"):** providers, dialect adapters, scheduler and routing, agent loop, tool executor, permissions, context ledger and compression, persistence, egress proxy, usage tracking, goal queue and verifier. The MCP client is a built-in plugin of its own, `ied.mcp` ("MCP" below).
- **Chat plugin (`plugins/chat/`):** all chat UI (tabs, streaming views, approval cards, right panel, scratchpad, tasks, Mission Control) and the default tool set's bindings.

## Providers

| Provider | Covers | Notes |
|---|---|---|
| OpenAI-compatible Chat Completions | llama.cpp server, vLLM, SGLang, LM Studio, Ollama `/v1`, OpenRouter, others | the baseline; streaming SSE, tools, vision parts |
| Anthropic Messages API | Claude with an API key | thinking, tool use, prompt caching, rate-limit headers |
| Claude Code bridge | Claude through the owner's own installed `claude` CLI | see "Claude" below |
| Plugin providers | anything else | `modelProviders` contribution |

**Model profiles** (app tier) hold: endpoint, model id, context window (discovered), max output, capabilities (tools, vision, thinking, FIM), effort mapping, default sampling, parallel slots (discovered from llama.cpp `/props` where available), privacy class (`local` / `lan` / `cloud`), cost, prompt variant, dialect, stall-policy overrides. Discovery and a capability probe fill most of it ("Test connection").

**Dialects** normalize what local servers actually emit: reasoning fields (`reasoning_content`, `reasoning`, `thinking`, `<think>` tags), tool calls as text (Hermes, Qwen, Mistral, harmony, fenced JSON), parallel call deltas (merge by id then index), finish reasons. Details and the reasons they matter: `docs/12`.

## Which model a turn uses (2026-11-11)

Model groups are gone (owner, 2026-11-11: "i dont realy use the model groups so we can get rid of that"). A chat runs on
**a model of its own** - `chat.set {model}`, the Model menu, the AI's `chat_set_model` - or on **the default chain**:

- **`ai.defaultModel`** (app, solution): the model a chat with none of its own runs on. Empty: Claude when it is set up -
  Opus to 1.00x the plan's pace, stepping down to Sonnet (1.25x), Haiku (1.50x) and Fable (on its own weekly limit) while
  the plan runs ahead of its pace, as the `claude` group the setup made did ("Pacing" below) - else the first model.
- **`ai.claude.stepDown`** (app, default on): off, the Claude default is Opus alone, whatever the pace.
- **`ai.fallbackModel`** (app, solution): what a turn goes on with when the chain's models cannot answer - Claude's own
  refusal at the plan's limits, a server that is not there. Empty: behind a Claude chain, the first model that is not
  Claude's (the owner's local model); `none`: nothing.

A model of the chat's own is tried first, with the default chain behind it; it is never passed over for pace (a turn on it
notes none of the chain's places). Ask, Plan and Agent all run on it - there are no roles any more. The Model menu
(`modelpicker.js`) lists **Default**, with the model a turn on the chain uses now (the `aiusage` chain's `now`), then the
models by family by their labels ("Opus 5.5"), and the effort slider. Built so the routing, the pace and the sub-agents run
as they did: `DefaultChain.ch` writes the chain and `ai.agents` as the one group they read (`{"default": {"primary": <the
chain>, "agents": <ai.agents>}}`); a turn's and a snapshot's `group` is always `default`, and `chat.set {group}` is ignored.

Old settings: `ai.groups` and `ai.defaultGroup` are kept in the schema, hidden (`"x-ied-hidden": true`, which the settings
window leaves out), so a settings file that names them still reads. Once, the master's Claude refresh moves a group's
sub-agents into `ai.agents`, a default group that was not `claude` gives its primary model to `ai.defaultModel`, and both
are emptied (`ClaudeAccount::MigrateGroups`). The Model Groups settings page is gone.

**Effort** is how much a reasoning model thinks before it answers: `low`, `medium`, `high`, `xhigh` or `max` (Claude's five), or unset for what its server does by default. A turn's effort is its chat's, when the chat picked one (the Model menu's effort slider, `chat.set`), else its sub-agent's (`ai.agents`), else its use's default ("Defaults by use" below), else what the model does by default. **The default is named, not just "Default"** (owner, 2026-11-11: "when a model is set to default effort ... it should say what that default is"): a Claude model's own effort is what the CLI gives it when a request names none - the master's refresh asks the CLI `set_model` then `get_settings` (its `applied.effort`) for each model of the catalog, in the process it asks the usage in, once per CLI version and catalog (`claude-models.json`'s `effortsFor`), and `aiusage`'s `claude.models` carries it as `defaultEffort` (CLI 2.1.317: Medium for Opus, Sonnet and Haiku 5.5 and Fable 5.2, High for Fable 5.1 and the 5 and 4.x versions, Extra high for Opus 4.7, none for Haiku 4.5). The Model button then says "Medium (default)" - or "High (Planning board)", a use's default - the slider's first stop "Default" with the effort under it and "Default (Medium, Opus 5.5's own)" beside it; a local model's own stays "Default (the model's own)", which its server decides. The snapshot's `defaultEffort` is the sub-agent's or the use's (empty: the model's own), and a chat's in memory republish it (`chat.changed`) when the workspace's settings change, so an open chat follows Settings. The slider offers the levels the model takes: a profile's `efforts` (a Claude model's own list, from the CLI - Opus 4.6 has no `xhigh`), else those its `effort` mapping names, else all five. A model profile says what each effort adds to the chat completion request in its `effort` (`{"low": {<fields>}, "medium": {...}, ..., "max": {...}}`, the fields written into the request; a level it leaves out adds nothing, so `{}` never sends one). Without one, a llama.cpp server is sent `chat_template_kwargs: {"reasoning_effort": <effort>}`, which its chat template reads, and any other server OpenAI's top-level `reasoning_effort`: llama.cpp (b10222) ignores the top-level field, and a template that does not read the variable ignores it too. A template that reads only `enable_thinking` (Qwen3's) takes `"effort": {"low": {"chat_template_kwargs": {"enable_thinking": false}}}`. Qwen3.8's template reads both: unset is its `xhigh`, which `high` also means, and an effort it does not know fails the request (400), so a level its server does not take is mapped to one it does (`"max": {"chat_template_kwargs": {"reasoning_effort": "xhigh"}}`). A turn records the effort it used. Measured with `tools/ai-evals` on Qwen3.8 27B at temperature 0: its default (xhigh) took 730 s for the eight questions, `medium` 494 s and `low` 458 s, every answer keeping its facts; medium thinks least per step and keeps reading by symbol, low takes fewer steps by reading whole files.

## Defaults by use (2026-11-11)

Owner, 2026-11-11: "we should be able to set a default model/effort for things like the chat, planning board, inline chat,
etc." A chat is for something - its **use** - and a plugin that starts chats contributes its uses (`aiUses`, `docs/02`):
`{id, title, description?, model, effort}`, `model` and `effort` naming two settings of the plugin's own. `chat.create
{use}` names one (the chat keeps it in `chat.json`; its summary says it; `chat.set {use}` changes it); a use no plugin
loaded for the workspace contributes is refused, naming those there are. A chat of the use with no model of its own runs
on the model its use's setting names first (`ChosenModelOf`, `chats/Uses.ch`), the default chain behind it - a profile of
`ai.models` or a version Claude Code offers; empty, the default chain alone - and with no effort of its own at the
effort its use's other setting names (empty: the model's own). The chat's own choices always win; a sub-agent's chat runs
on its agent's model and effort.

| Use | Contributed by | Settings | Chats |
|---|---|---|---|
| `chat` | chat | `ai.chats.model`, `ai.chats.effort` | the chats you start (`chat.create`'s default) |
| `board` | board | `board.ai.model`, `board.ai.effort` | a planning board's chat (a board's chat made earlier is given the use when the board finds it) |
| `profiler` | profiler | `profiler.ai.model`, `profiler.ai.effort` | Ask AI on a capture or a zone |
| `inline` | editor | `editor.inlineChat.model`, `editor.inlineChat.effort` | the editor's inline chat, Ctrl+I ("Inline chat" below) |

**A chat the AI starts is not a use with defaults** (owner, 2026-11-11: "when an AI starts a new chat it should be able
to decide the model and effort that is best for the job rather then having it pre decided in the settings though it
should be instructed to over compensate just in case"): `chat_create` requires `model` and `effort` (`default`: the
model's own), refuses a call that leaves one out with the models there are and "one step stronger / higher", and tells
the AI to choose for the job and then go one step stronger - a helper too weak for its work costs more in wrong turns
than the stronger one in usage; ahead of the plan's pace, one step above the cheapest that could do it. `ai_usage` lists
each Claude model with what it is for (the CLI's description), the efforts it takes and its own effort, so the choice is
an informed one; `chat_set_model` takes `effort` too. The chat it starts is of use `agent`, which no plugin contributes,
so no setting changes what the AI chose.

The editor's inline chat (Ctrl+I, F-EDT-100) contributes its own, `inline` ("Inline chat" below). Each use's settings are
the User and Solution tiers' (a solution can say its boards run on Fable at High; `docs/07` "Which tier a setting belongs
in"). **Settings > AI > Defaults** (`defaultssettings.js`) sets them all in one place: the default chain's first model
(`ai.defaultModel`), then each use - the chat plugin's own first - with a Model choice (the default chain with the model it
runs now, the models by their labels, the Claude versions) and an Effort choice ("The model's own (Medium)", then the
levels the model it would run takes), each written to the tier being edited, with Reset there and "set in Solution" when
another tier sets the value in effect. The Model menu's Default row says the use's model when its setting names one
("Fable 5.2, Planning board's default"). Checks: server checks `test_a_chats_use_gives_the_model_and_effort_it_names_none_of`
and `test_each_models_own_effort_and_a_uses_default_reach_the_cli`, unit `server.ai.claude.models` (default efforts),
frontend `claudecatalog.test.js`, e2e `ai_defaults_by_use` (desktop, phone).

## Sub-agents (2026-10-23; in `ai.agents` since 2026-11-11)

Owner, 2026-10-23: "model groups are topologys of an orcistrator and sub agents that can call each other". With groups gone
the sub-agents live in **`ai.agents`** (app), and any chat - the orchestrator - may run them:

```jsonc
"ai.agents": {
	"coder":    { "model": "qwen-coder@desk", "temperature": 0, "mode": "agent", "calls": ["reviewer"],
	              "description": "Fast local implementer for well-specified edits in a few files" },
	"reviewer": { "model": "claude-sonnet", "mode": "ask", "description": "Reviews a diff for bugs and missed cases" }
}
```

An agent is a model with its pace, temperature, effort and fallbacks, `description` (what the orchestrator is told it is
for), `mode` (`agent` by default, `ask`, `plan`) and `calls`, the agents it may run itself (none by default; `["*"]` every
one).

**Running a sub-agent.** `agent_run {agent, task, chat?}` starts the agent as a chat of its own - `agent` its name, `parent` the chat that ran it - on the agent's chain, in the agent's mode, with its parent's permission; `chat` sends the task to a sub-agent chat that ran before, which keeps what it learned. It is a background task of its parent ("Background tasks" below): the parent goes on, and hears the agent's answer when the agent's turn ends (or waits for it with `background_wait`). A sub-agent runs the agents its `calls` names; chats in a row stop at 3 hops as before, and a chat runs at most 4 agents at once. The Chats list shows a sub-agent's chat under its parent.

**What keeps them useful.**

- A system-message section, for a chat that can run agents: each agent (name, model, local or cloud, what it is for) and when delegating pays - a self-contained, well-specified task that runs while the orchestrator does something else, or that needs another model's strength (cheap and fast for bulk edits, strong for a review) - and when it does not: a task of a few tool calls, one that needs this conversation's context, or the very next step of the orchestrator's own work. A brief says the goal, the files, the constraints, what done looks like and what to return; an answer is checked before it is relied on.
- `agent_list`: the agents with their record in this workspace - runs, how many finished, failed or were stopped, their median time and tokens (`.ied/local/agents.json`) - so the orchestrator sees which pay off.
- `agent_run` answers a brief under 200 characters with a reminder that the agent starts with none of the conversation, and every agent's answer arrives with its time and tokens.

## Scheduling and routing

1. **Role -> candidate list** (the role's model, then its fallbacks).
2. **Filter**: privacy (a private/tainted chat or local-only solution removes `cloud`, and `lan` if the policy says so), capabilities (vision, tools, FIM), context fit (prompt + reserve <= discovered window), availability (not marked unreachable; a Claude model is never left out for usage IED reads as used up - Claude's own refusal moves a turn on, "Usage" under Claude).
3. **Pick**: first candidate with a free slot; if none is free, queue on the first candidate (interactive requests ahead of agent work ahead of background work like titles/summaries); optional scorecard preference among equivalents (`docs/features/16`).
4. **On failure** (429/usage exhausted, unreachable, context too small): move to the next candidate, show a routing note in the chat. A Claude usage limit marks nothing: the next turn asks Claude again.

Privacy always wins: a private request waits for a local slot rather than fall back to the cloud.

## Privacy

- **Classes** on models and MCP servers (`local`, `lan`, `cloud`). A Claude model is always `cloud`.
- **Taint tracking** (not built): `.ied/privacy.json` path globs (and optional detectors for key-like strings) mark content sensitive. When sensitive content enters a chat's context (file read, attachment, tool result), the chat becomes local-only and stays so (sticky), with the reason shown on the lock. Removing taint means forking without that content.

### Three settings, each its own (2026-11-19)

Owner, 2026-11-19: "we should add privacy settings for a project and individual chats. things like disabling cloud
models on private projects preventing chats from seeing other chats that are marked as such and disabling web
functionality for a given chat. each setting its own." So there is no one "private" switch: a chat has three, set on
it (`chat.set {privacy}`, the composer's **Privacy** menu) or for every chat of a solution (the Solution tier's
`ai.privacy.*`, committed, so a repository can declare itself private). The solution's is a floor: a chat adds to it and
never takes it away - its menu shows those rows checked and greyed, "set by the solution".

| Setting | On the chat | For the solution | What it does |
|---|---|---|---|
| No cloud models | `noCloudModels` | `ai.privacy.noCloudModels` | The chat's turns run only on `local` and `lan` models: a cloud model - Claude, any profile whose `privacy` is `cloud` - leaves its chain, its pinned model too, and the turn goes on the next one ("Scheduling and routing": privacy always wins). With none left the turn stops with a note that says why and what to add (`no_model`). No request of the chat goes to a cloud model: its context is not counted by Claude either. The Model menu greys its cloud models; `chat_create` and `chat_set_model` refuse one for it. |
| Hidden from other chats | `hidden` | `ai.privacy.hiddenChats` (every chat hidden from the others) | No other chat's AI sees it: `chat_list` leaves it out, and `chat_read`, `chat_send`, `chat_wait` and `chat_set_model` answer as for a chat that is not there; the file tools are refused its folder (`.ied/local/chats/<id>/`, a deny rule added for the turn). Chats it is linked to still see it: the chat that started it (`chat_create`, `agent_run`) and those it started, and a chat that owes it a reply or that it owes one. The owner sees every chat. A shell command is not a privacy boundary: its process can read any file. |
| No web | `noWeb` | `ai.privacy.noWeb` | The chat is offered no tool that reaches the web - one of class `net` or marked `"web": true` (`docs/26`): web search, web fetch, the browser, an MCP server whose privacy is `cloud` - and no system-message section marked `"web": true` (web search's). The model is told the chat has no web and not to reach it another way. Claude's own web tools are never on (`--tools ""`, "Claude" below). |

What a chat starts takes its privacy: a chat `chat_create` or `agent_run` starts gets the starter's three settings (and
`startedBy`, the starter's id), so a helper never carries a private chat's work where the chat could not go. The system
message says which of the three a chat has (`docs/14`). Each is checked when a turn starts, so a change applies from
the next turn - and the solution's at once, settings being live.

## Claude

IED is primarily local-AI; Claude is optional. Anthropic's policy (Agent SDK overview and legal docs, checked 2026-10-19) says third-party products may not offer claude.ai login or route requests through Free/Pro/Max credentials, and may not collect or intermediate claude.ai credentials; an end user may run the unmodified Claude Code CLI signed in themselves. So:

1. **No Anthropic API provider** (owner, 2026-10-22: "i only care about using the max/pro subscriptions"): Claude runs on the owner's Pro/Max subscription only (`docs/99` #24).
2. **Claude Code bridge** (personal use): IED spawns the owner's own installed `claude` CLI headless (`-p --input-format stream-json --output-format stream-json --verbose --include-partial-messages`), removes its built-in tools (`--tools ""`), exposes IED's tools to it through an MCP server config (`--mcp-config ... --strict-mcp-config`), routes its permission prompts to an IED approval tool (`--permission-prompt-tool`), and maps its stream (assistant/tool/result/`rate_limit_event`) onto IED's chat events. IED never reads, stores or asks for Claude credentials; the owner signs in to the CLI themselves. Subscription usage (5-hour and 7-day utilization, reset times) comes from the CLI's `rate_limit_event` stream and status data. Distributed builds leave it out unless Anthropic approves (`docs/99` #24; "Distributed builds" below).
3. Model ids current at writing: `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`, `claude-fable-5-1` (verify at implementation time).

Flags and event shapes must be re-verified against the installed CLI version when implementing (they change across releases).

### The Claude Code provider (built 2026-10-22, checked against Claude Code 2.1.304)

**Profiles.** An `ai.models` entry with `"provider": "claude-code"` is a Claude model the owner's own CLI serves:
`{provider: "claude-code", model: "opus" | "sonnet" | "haiku" | "fable" | a full id, contextWindow?}`. It has no endpoint and
its privacy is always `cloud`. Effort goes to the CLI as `--effort`, each of the five as it is; a chat that picks another one
restarts its session with it (`--resume` keeps the conversation). Which Claude model a turn uses, and when it steps down to a
cheaper one or a local model, is the default chain's (Pacing, below).

**The CLI.** `ai.claude.command` (app tier) is the program and its leading arguments; empty, IED looks for `claude` on PATH, then
`%USERPROFILE%\.local\bin\claude.exe` (the native installer), then the newest copy the Claude desktop app keeps
(`%APPDATA%\Claude\claude-code\<version>\<build>\claude.exe`). IED never reads, stores or asks for Claude credentials: the owner
signs in to the CLI in a terminal of their own (`claude auth login`; not IED's terminal, whose bytes pass through the server), and
IED reads only `claude auth status` (signed in or not, and how) to say so.

**On another machine** (docs/37 "Chats across machines"). A machine with no CLI signed in to the subscription runs a
chat's CLI on another of the owner's machines whose card says Claude is signed in there - `ai.claude.machine`: `auto`
(default), a machine's name, or empty for never. Only the CLI's process runs there, with that machine's command and
environment and the same arguments (no built-in tools); its stream-json lines go through the config server's relay, so
the chat, IED's tools and the permissions stay here. The account (`ai.usage`, pacing) is that machine's, and its snapshot
names it (`claude.cli.machine`).

**Subscription only** (owner, 2026-10-22: "make sure it uses the subscriptions and not api tokens"). IED runs Claude on the
owner's Claude subscription and never on an API key or another provider's billing:

- Every CLI process IED starts has `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, `CLAUDE_CODE_USE_BEDROCK`,
  `CLAUDE_CODE_USE_VERTEX` and `CLAUDE_CODE_USE_FOUNDRY` taken out of its environment, and reads no settings file (where an
  `apiKeyHelper` could be named).
- Before a session starts, `claude auth status` must say it is signed in with `authMethod` `claude.ai` (a claude.ai login) or
  `oauth_token` (that login's long-lived token, `claude setup-token`); `api_key`, `api_key_helper`, `third_party` and `none` are
  refused, and nothing is sent.
- A session whose `system/init` reports an `apiKeySource` other than `none` is stopped at once.
- A refusal is a routing note and the turn moves to the role's next candidate that is not Claude, or pauses `not_subscription`
  with how to sign in. The status bar's Claude item turns red ("Claude: not on a subscription") and Settings > AI > Claude
  says so with the exact `claude auth login` command for the CLI found.
- A Claude Code session the server itself was started from never reaches the CLI: its variables (`CLAUDE_CODE_SIMPLE` - bare
  mode, which never reads the login - `CLAUDECODE`, the session's ids and sockets) are taken out too.

**Setting it up** (owner, 2026-10-22: "do whatever tooling/automation that is allowed to make the user experience easy";
"i only care about using the max/pro subscriptions"). Everything a person would do in a terminal, IED does in one click,
with the CLI's own windows - IED never sees what is typed into them:

- **Found by itself.** The CLI is looked for on PATH, in the native installer's folder, in WinGet's links
  (`%LOCALAPPDATA%\Microsoft\WinGet\Links`) and in the Claude desktop app, so a machine with the desktop app needs no install.
  The desktop app keeps it in `%APPDATA%\Claude\claude-code\<version>\<build>` when installed with Anthropic's installer;
  the Microsoft Store (MSIX) app's `%APPDATA%` is virtualized, so its copy really lives in
  `%LOCALAPPDATA%\Packages\Claude_<publisher>\LocalCache\Roaming\Claude\claude-code` and a program outside the
  package - IED - does not see it at `%APPDATA%` (a shell the desktop app starts does, which hid this). Both are searched,
  the newest version wins. Until the server has asked the CLI once (`cli.asked`), the page says it is looking rather
  than "not found", and asks at once.
- **Install** (Settings > AI > Claude, when no CLI is found): opens a PowerShell window running the official installer,
  `irm https://claude.ai/install.ps1 | iex`, after the owner confirms the command; the page shows the CLI once it is there.
- **Sign in** (when the CLI is not signed in to a subscription): opens a window running the CLI's own subscription login,
  `claude auth login --claudeai`, which opens the browser at claude.ai; IED asks `auth status` every few seconds (at most 15
  minutes) and the page and status bar change as soon as it says `claude.ai`. The Claude desktop app's own login is the app's:
  the CLI needs its own, and this is it (one click, and an Authorize in the browser where claude.ai is usually signed in).
- **Set up by itself.** The first time the server finds the CLI signed in to a subscription - after Sign in, or a login made
  anywhere else (the keeper asks every 5 minutes while no Claude model is set up) - it adds the Claude profiles
  (`claude-opus`, `claude-sonnet`, `claude-haiku`, `claude-fable`) to the app settings, through the plugin API's
  `PluginContext::SetSetting` (`docs/26`); the default chain is made of them ("Which model a turn uses"): Opus stepping down
  to Sonnet, Haiku and Fable (owner, 2026-10-23: "add claude-fable to my claude group's chain ahead of qwen") as the plan
  runs ahead of pace, then the local model. It does so once (a mark in the plugin's state
  folder): Claude models the owner removes stay removed; Add Claude models adds them again.

**The Claude models** (owner, 2026-11-11: "make sure we properly support future models automaticly", then "kept up to
date with the latest models without needing to do so manually while still having access to the old claude models"). The
CLI's `initialize` answer lists the models it offers - each an alias (`opus`, `sonnet`, `haiku`, `fable`) or a full id, with
the model it resolves to, its name, what it is for and the efforts it takes. CLI 2.1.317 offers 14: `default`; Opus, Sonnet
and Haiku 5.5 behind their aliases; Fable 5.2 as `claude-fable-5-2` while the `fable` alias still means 5.1; and eight
older versions (Opus 5, 4.8, 4.7, 4.6; Sonnet 5, 4.6; Fable 5; Haiku 4.5, which takes no effort level). Each refresh of
the master's account reads it (`AskUsage`) and keeps it as the **catalog** - in the plugin's state (`claude-models.json`,
so it is there as the server starts) and, through the account's state, in each workspace server. From it:

- **A family's profile runs its newest model.** `claude-opus` (`"model": "opus"`) and the others IED sets up name a family:
  a turn on one runs the newest model of that family the catalog has - the alias itself while that is it (the CLI resolves
  it, so a new Opus behind `opus` is used the day the CLI offers it), else the newer full id (`claude-fable` runs
  `claude-fable-5-2`). `"model"` may also name a family with no alias. A profile naming a full id stays on that version.
  Nothing is written when a model comes out; the name the menus show is the catalog's, never a stored label
  (`ResolveClaudeModel`; the Fable week window still applies, matched by the family in the id).
- **Every version the CLI offers is a model.** Each full id of the catalog is a model of its own, named by that id
  (`claude-opus-4-8`), beside `ai.models` wherever models are read (`ReadModels`) - a chat can be pinned to it, an agent
  or `ai.defaultModel` can name it - without being written to the settings; it is there while the CLI offers it (a chat
  pinned to one that goes runs on the default chain). The Model menu lists them under Claude > Versions, folded.
- **ai.models is kept with it.** A family the catalog brings that no profile serves gets `claude-<family>`, once (the
  families seen are kept, so one the owner takes out stays out). What the first sync of this design wrote that the catalog
  now gives by itself goes: the CLI's name as a family profile's `label`, a profile of one version named by its id with
  nothing of the owner's in it. A label the owner wrote is kept. With no Claude profile left (Claude taken out), there is no
  catalog either.

Settings > AI > Models says this in a Claude Code section of its own: each family's profile with what it runs now (and when
the CLI's alias lags behind), then the versions the CLI offers, folded, each with its efforts; the model servers below it.
The aiusage snapshot carries the catalog (`claude.models`: value, resolved, label, family, alias, `runs` for an alias,
`newest`, efforts). `plugins/chat/code/claude/ClaudeModels.cf`; unit `server.ai.claude.models`; server check
`test_the_claude_models_follow_what_the_cli_offers`; e2e `claude_model_versions`.

**Distributed builds.** Anthropic's terms (the Agent SDK overview, checked 2026-10-22): "Unless previously approved, Anthropic
does not allow third party developers to offer claude.ai login or rate limits for their products." The owner's own builds
(`Development`, `Debug`) run Claude on their own login; a `Dist` build - what IED ships to others - offers none of this: a
`claude-code` profile is refused with that reason, and Install, Sign in and the automatic setup are off, unless the build
defines `CLAUDE_SUBSCRIPTION_APPROVED` (once Anthropic approves claude.ai login in IED).

**A chat's session.** A chat that uses a Claude profile gets one CLI process, started at its first Claude step and kept between
turns so its prompt cache stays warm; it stops when the chat is deleted, the server stops, or after 10 idle minutes (a
`--resume` brings it back in seconds, and the prompt cache does not outlive that much idling). It has one user at a time -
a turn, or the count of a chat shown without Claude's own (the meter, below) - and only a session nobody holds is stopped
for idling: a turn sent while the count holds it waits for the count (seconds), and each user frees only its own hold.
Before 2026-11-15 a turn took the session at once, the count's end marked it idle under the running turn, and the idle
keeper stopped the CLI 10 minutes later - the owner's workspace server crashed in the turn's loop (`RunClaude.cf`). A
turn's step reads the process once, so one stopped elsewhere (the plugin stopping) ends the step as a CLI that ended. The
CLI is started as:

    <cli> -p --input-format stream-json --output-format stream-json --verbose --include-partial-messages
          --tools "" --strict-mcp-config --setting-sources "" --disable-slash-commands --permission-prompt-tool stdio
          --allowedTools mcp__ied --system-prompt-file <its claude-system.md> --system-prompt-snapshot off
          --model <id> [--effort <effort>] [--resume <session>]

in the workspace's root, with `CLAUDE_CODE_DISABLE_CLAUDE_MDS`, `_AUTO_MEMORY`, `_BUNDLED_SKILLS`, `_BACKGROUND_TASKS`, `_CRON`,
`_WORKFLOWS`, `_ADVISOR_TOOL` and `_FILE_CHECKPOINTING` set, so the CLI adds nothing of its own (no CLAUDE.md or AGENTS.md reading
of its own, no memory, skills or built-in tools): the system message, tools and context are IED's. The first control request is
`initialize {sdkMcpServers: ["ied"]}`: IED's tools reach Claude as the CLI's in-process MCP server `ied`, whose JSON-RPC travels
as `mcp_message` control requests on the same pipes. `tools/list` answers the chat's tools for its mode with every deferred
tool loaded (the CLI defers MCP tools itself) and `tool_search` left out; the model sees them as `mcp__ied__<name>`. The session's
id (the `system/init` message) is kept in `chat.json`; a session whose system message or effort changed is restarted with
`--resume`, a changed tool list is told with `notifications/tools/list_changed`, a model change is a `set_model` request. The
system message goes in a file, `.ied/local/chats/<chatId>/claude-system.md` (a Windows command line holds 32,767 characters).

**A turn.** IED's loop (`docs/12`) runs unchanged, and a step is one model response:

1. The step sends what the session has not seen of the conversation - the owner's message (its mentions resolved, its images as
   image blocks), harness notes, messages sent while the turn ran - as stream-json `user` messages. A session that does not have the chat's earlier turns
   (a new one for a chat another model answered so far, or one `--resume` could not find) first gets them written out as text.
   Nothing is sent while a query runs (between a step's tool calls and the next response): the CLI would make it a query of its
   own after this one. A message that comes then goes with the step's last tool result - its text after the result's, marked as
   the owner's (`docs/12` "Messages while a turn runs") - or as a message of its own once the query ends,
   and a turn does not finish before Claude has it. A retried step with nothing new (the CLI's query ended with an error, or
   the CLI was restarted) tells Claude to go on.
2. It reads the CLI's output: `stream_event`s (the Messages API's raw events) stream thinking, text and tool-use input into the
   segments as any model's; `message_stop` ends the step with the response's stop reason (`tool_use`, `end_turn`, `max_tokens`,
   `refusal`) and its usage. Its `tool_use` blocks are the step's calls.
3. Each call runs through IED's own path - permission rules, approval cards, the tool card - and its result answers the CLI's
   `tools/call` for it (matched by `_meta["claudecode/toolUseId"]`) as MCP content (text, images as image blocks). The next step
   reads the CLI's next response.
4. A turn that ends (an answer in Ask or Plan mode, `finish` in Agent mode, a pause) reads on to the CLI's `result`; Stop sends
   `interrupt`. The turn's messages are kept in IED's own format too, so the chat can move to a local model and back.
5. The CLI's own errors map onto the stop taxonomy (`docs/12`): an assistant message with `error` `rate_limit` or
   `billing_error` is a usage limit: Claude refused the request, and the turn moves to the role's next candidate whatever it
   is - another Claude model too, which Claude takes or refuses in its turn - with a routing note saying what the CLI said
   and when it frees (the reset its message or the `rate_limit_event` before it named), or pauses `usage_limit` when no
   candidate is left. IED marks nothing: the next turn asks Claude again; `authentication_failed` pauses with how
   to sign in; `overloaded` and `server_error` are transport errors, retried and then sent to the fallback; `system/api_retry`
   shows as a routing note. The CLI compacts its own context, so IED's compression does not run on a Claude step; the window is
   the one the CLI reports (`modelUsage.<model>.contextWindow`).

**Usage.** The server keeps the account's plan usage: each window's utilization (0-100) and reset - `five_hour` (the session),
`seven_day` (the week), the per-model weekly windows (`seven_day_opus`, `seven_day_sonnet`, `model_scoped` by display name),
extra usage - from the CLI's `get_usage {skip_behaviors: true}` control request, asked through a running session or a short-lived
CLI process of its own (no model request, no usage spent): when a client asks (`ai.usage {refresh: true}`), after each Claude
turn, and every `ai.claude.usageRefreshMinutes` (default 10; 0 never) while a `claude-code` profile is set up. Between, each
`rate_limit_event` a session streams updates the windows it names. It is on the app-wide topic `aiusage` (`docs/10`).
The account is the master server's (`docs/01` "Processes"): the chat plugin's code there asks the CLI, opens the sign-in
and install windows, sets Claude up and owns `aiusage`, `ai.usage` and `ai.claude.*`. Chats run in workspace servers,
each with a copy of the account: it takes the master's state through the `ai.claude.account` binding every 15 s and
before a method of the chat plugin when its copy is older than 2 s (so a turn picks its model from the usage as it is
now), and what its sessions learn - a `get_usage` answer, a `rate_limit_event`, an auth status, a limit a turn met - goes
to the master at once, so a limit met in one workspace holds the others back.

Which windows limit a model (owner, 2026-10-26: "there is a bug where it treats the fable limit seperatly from the weekly
limit"): the 5-hour session and the shared week (`seven_day`) limit every model; `seven_day_opus`, `seven_day_sonnet` and a
`model_scoped` window (Fable's: the CLI's weekly "Fable limit", `seven_day_overage_included` in its `rate_limit_event`s) are
a model's own week, a limit of that model's on top of the shared ones. Pacing takes the worst of the windows that limit a
model. An answer that names no `model_scoped` windows (the CLI leaves them out when it knows nothing of them) keeps the ones
known. (2026-10-23 had Fable apart from the shared week; the owner's correction made it a limit on top of it.)

**IED never leaves Claude out for its own reading of the usage** (owner, 2026-10-26: "we should not use the usage limites
to disable clause. claude its self should reject the request before moveing on to the fallback ... this is so a mid week
plan upgrade still work and will let you use your full usage even if claude reports it incorrectly"). A window at 100%, a
`rejected` rate-limit status or a refusal an earlier turn met holds no Claude model back: every turn asks Claude, and only
the CLI's own refusal (a usage limit, step 5 of "A turn") moves that turn down its chain; the next turn asks again. The
usage is still shown - a window used up is red, with a line saying turns still ask Claude first - and `ai_usage` says the
same. What pacing does is unchanged: a place with a `pace` steps aside while the plan runs ahead of it, and a window used up
runs far ahead of any pace, so a paced chain goes on to its fallback as before; only a place without a pace, which used to
be "left out", is now asked.

**Pacing.** A window of length L (5 h, 7 d) at utilization u resetting at R is `e = 1 - (R - now) / L` through, and its pace is
`p = u / (100 e)`: 1.0 is the even line that runs out exactly at the reset, 2.0 is spending twice as fast. Early in a window
(under 5% through and under 5% used) its pace counts as 0.

Pacing works on the default chain (owner, 2026-10-22: "the stretch it over the week should use the fallback models"): a
Claude model of the chain may have a pace - `{"max": 1.25, "target": "both"}` - and is used while the plan's pace against
`target` (session, week, both) is at most `max`; over it, a turn goes on down the chain. The chain Claude's default makes is
Opus to 1.00x, Sonnet to 1.25x, Haiku to 1.50x, then Fable against the worse of the session, the shared week and its own
week, then the fallback model; `ai.claude.stepDown` off leaves Opus alone, without a pace. A model a chat chose keeps no pace.

A turn skips a paced Claude model while its pace against `target` is over `max`, and goes on down the chain - to a cheaper
Claude model or a local one - with a routing note ("claude-opus skipped for pace: the week is at 1.85x pace, over its 1.00x").
Only the places ahead of the model the turn runs on get a note: those behind it were never
reached. The turn's header names that model from its start (`turn.start`), and the next one's after a failover (`turn.stats`). `target`
is `session` (spend each 5-hour window fully: `five_hour`), `week` (stretch the week: `seven_day` and the model's own weekly
window) or `both` (the default: the higher). A Claude model without a pace is used whatever the pace - "Opus for planning,
always" - and a window used up does not leave it out: Claude refuses when it has no room. Models skipped for pace stay at the end of the chain as a last resort, the least over its pace first (pace over
`max`: with the week at 1.85x, Haiku at 1.5 comes before Sonnet at 1.25 and Opus at 1.0): a turn whose every other candidate
fails (a local server down) still gets one, and the cheapest that fits. A pace on a model that is not Claude does nothing; a pinned model
(`chat.set {model}`) is the owner's choice and is never skipped for pace. The choice holds for the whole turn (a model change
mid-turn would read the whole context into a new cache).

**The work week** (owner, 2026-10-26: "have it be able to switch between a week pace and a work week pace ... make sure
you account for mid week rollover and calculateing the pace when in the weekend"). `ai.claude.paceDays` (app tier) is `week`
(the default) or `workweek`; with `workweek` a weekly window's `e` counts only the work days (`ai.claude.workDays`, Monday to
Friday by default): the work time from the window's start (`R - L`) to now over the work time of the whole window, each day
midnight to midnight in the local time zone of the computer the server runs on - the owner's own - with daylight saving
time as it is at each instant (a 23- or 25-hour day counts as long as it is). A week resets at its own time (Wednesday 14:00,
say), so its weekend falls anywhere inside it; through a weekend `e` stands still, so the pace does not fall while nobody
works, and after the last work hour before the reset `e` is 1. A window with no work day at all (none named) counts every
day. The 5-hour session always counts every hour. Each weekly window then carries `workWeek` and `daysOff`, the stretches
off inside it with `at`, where the even line stands through each (`plugins/chat/code/claude/WorkWeek.cf`). The bars still show the
whole week: the solid mark is the even line now, and a dashed one where it stands through a weekend - the work week's end;
its tooltip names the weekend's days and hours.

The first design (also 2026-10-22) hid a ladder inside one profile, `model: "auto"` with `pacing: {ladder, target}`; the ladder
is the `claude` chain above now, and the owner edits it like any other. An `auto` profile in the app settings is rewritten once:
the profile goes, each role that named it gets its ladder as paced places (1.0, 1.25, 1.5 down the ladder, against its target),
and a `claude-<model>` profile is added for a rung that had none.

**Switching models.** A chat may pin a model of `ai.models` over the default chain (`chat.set {model}`, the composer's Model
menu, `""` back to Default): the chain stays behind it, so a turn on the pin notes none of its places, and one tries them
only when the pin fails. The Model button names the model the next turn starts on by its label - the pin, else its default's
(owner, 2026-11-12: "dont list "default, default" for the model actually say what it is in the chat"): the snapshot's
model, and before one (a chat not sent yet) its use's model as the settings have it, else the default chain's now - and
the effort, a chat not sent yet's from its use's settings too ("Opus 5.5 | Extra high (Chats)"); its title says whose
default it is. Default stays only while the models are not known. The model chip under the composer
the model the next turn starts on: both follow `chat.changed`, which carries that model on the chat's topic (`docs/10`
"Chats"), whoever pinned it - the owner here or on another device, or the AI's `chat_set_model`. The AI has two tools (group `models`, `docs/13`):
`ai_usage` (the plan's windows with their pace and resets, and for each paced chain which model a turn uses now and why) and
`chat_set_model` (pin a model for this chat or another, from its next step, an Exec call: in Ask mode the owner approves it).

**A new model mid-turn (2026-12-05).** Owner: "if the model changes then we should wait for the next tool call round before
to switch it that way i dont need to pause and restart the chat to change the model". Before each step a turn reads its
chat's model again - the pin, else its use's default (`ChosenModelOf`) - and when that changed it chooses its models again
as it did at its start (that model first, the chain behind it, privacy, pace) and runs the step on the new first, noting
`switched to <name>: the chat's model changed` (`routing`). The step under way ends on the model it started on. Effort was
already taken so ("Effort" above). How each kind of model takes over:

- **Claude to Claude.** Between a step's tool results and its next reply the CLI is mid-query, and `set_model` changes only
  its next query, so the session is restarted on the new model with `--resume` - as a new effort restarts it - and told to go
  on; the reply the old CLI had begun is not used. Outside a query `set_model` does it.
- **To or from another model.** A model of `ai.models` reads the turn from IED's own record and goes on where the last step
  left off; leaving Claude mid-query stops its CLI. Claude, back in a turn that another model went on with, is first told
  the steps it did not see, as a chat's earlier turns are (`HistoryText`: calls and results shortened to their first line).
  So is a turn that fell back to another model and came back to Claude (`NextModel`).

**In the UI.** The status bar's Claude item (`Claude 5h 42% wk 61%`; yellow when a window runs ahead of pace or the CLI warns,
red when one is used up). Resting the pointer on it shows a bar per window - its name, how much is used, the even line and
the weekends' marks - and a click or a tap opens the card drawn as the settings page draws the usage (owner, 2026-10-26:
"the claude usage button ... shoud show a simple usage bars when hovering and the display it currently has for hover should
become a click then in that mene should be a 'open claude settings'"): each window's bar with the even line, its pace -
yellow ahead of it - and reset, what a used-up window means for a turn, and each paced chain with the model a turn uses now
and why the ones before it are passed over, then Open Claude settings. The card is a dialog anchored to the item: focus goes
into it, Escape, a click outside it or the item again closes it, and it follows the usage while open (`usageBars` and
`usageCard` in `plugins/chat/ui/claudeusage.js`, on `ui-kit/hovercard.js`'s pinned card; the status bar hands an item's
clicks to its view's `click()`, `docs/02`). Settings > AI > Claude (the command Chat: Claude Usage, the card's button) shows the CLI (where it is, its
version, whether it is signed in), each window as a bar with the even line marked, its pace and reset, each paced chain with
every place's state (used now, over its pace) and the model a turn uses now, the **Weekly pace** (Every day or Work days
only, and the work days), Refresh, Add Claude models (the automatic setup's profiles), and the rows of
`ai.claude.command` and `ai.claude.usageRefreshMinutes`. The default chain is made by `ai.defaultModel`, `ai.claude.stepDown`
and `ai.fallbackModel` on the AI page (Model Groups, which edited chains, is gone). Settings > AI > Models shows the Claude
models in a section of their own ("The Claude models"), with no endpoint to test or edit. The command Chat: Claude Usage opens the Claude page (on a phone, which has no status
bar, from the command palette).

**As built.** Server (`plugins/chat/code/`): `claudewire` (usage windows from `get_usage` and `rate_limit_event`, a model's pace
against a target over every day or the work week (`workweek`: the counted time and the days off), the setup's chain and the one-time rewrite of `auto` profiles, a response from stream events, the CLI's
errors, the lines IED writes, the history a new session is told), `pacing` (each place of a chain now - in use or over its pace -
the order a turn tries them, and the chains `aiusage` and `ai_usage` show),
`claudecli` (finding the CLI, a running one with its reader thread and control requests, the environment and arguments,
`auth status`), `claudesession` (a chat's session: start and resume, IED's MCP server and permission answers, `tools/call`
kept for its run, `set_model`, settling a query), `claudeaccount` (the usage record, `aiusage`, `ai.usage`), `claudechats` (the
sessions by chat, the keeper thread: the periodic usage ask, idle sessions stopped), `runclaude` (the step, the tool answers,
the turn's end, Claude's refusals routed down the chain, the chain ordered by pace), `modeltools` (`ai_usage`, `chat_set_model`);
`models` reads `provider`, a role's chain with its paces and the role a mode uses, a chat's `pinnedModel` and its session
(`claude: {session, turns}`) are kept in `chat.json`. Client (`plugins/chat/ui/`): `claudeusage.js` (the status item, Settings >
AI > Claude with its Pacing card, Add Claude models), `pacing.js` (a pace's words), `modelpicker.js` (the Model menu: Default and the models by label).
Claude model's pace, fallbacks moved earlier), the composer's Model menu. Tests: unit `server.ai.claude`
(`ClaudeWireTests.cf`, 17), `server.ai.workweek` (`WorkWeekTests.cf`: a mid-week reset, one on a weekend, a zone ahead of
UTC, a daylight saving change) and `server.ai.models` (`AiTests.cf`), server checks `test_claude.py` (29, against
`tools/fake-claude`, a fake CLI that speaks the same protocol and records what IED sent), frontend `claude.test.js`,
`hovercard.test.js`, e2e `claude_usage_bars_and_card`, `claude_week_paced_over_work_days`. Checked by hand against the real CLI
(2.1.304, the Claude desktop app's copy, not signed in): discovery, `--version`, `auth status`, `get_usage`, IED's exact session
arguments with the MCP handshake, and the refusal before anything is sent. A signed-in turn was checked against the fake only:
the owner signs in (`claude auth login`) for the first real one.

## Context management

- **Ledger:** every context item typed and counted (provider usage is authoritative; per-family tokenizers or llama.cpp `/tokenize` for estimates). Feeds the right-panel context view.
- **Tiered compression** at a high-water mark (defaults: warn 70%, compress at 85% of the discovered window, target 50%):
  1. *Mechanical:* superseded file reads dropped (a later read of the same file wins), large tool results trimmed to conclusions + excerpts, stale diagnostics dropped. As built: at a compression a read the same range of the file was read again after becomes "[superseded: <path> was read again later]", and one the file was written or edited after becomes "[out of date: ...; read it again if you need it]" (`plugins/chat/code/context/Superseded.cf`); then tool results older than the running turn's last four messages are trimmed. Since 2026-11-22 this tier no longer leaves whole turns out with nothing in their place; what it cannot fit, the second tier summarizes.
  2. *Summary (compaction):* what comes before a cut summarized by the chat's own model into a structured summary (goal and the owner's requests, key context, files and code, errors and fixes, progress, current state, next steps). **Built 2026-11-22** (owner: "context compression does not trigger and the context for local models fills up to 100%. we should have a proper context compression that will always get triggered and properly compresses the context with enough info so the AI can continue working seamlessly"). What was wrong: the rule left out only *earlier whole turns* - never the running one - and, past them, could only trim old tool results. A long Agent turn, or a chat that runs until stopped, is one turn: once it alone outgrew the window nothing was left to leave out, every later step failed the same 85% check without changing anything, and the context climbed to the server's limit (its overflow error then found nothing to compress either and paused). A window nobody reported never triggered it at all, and before a model's first count the estimate left the tool definitions out. As built (`plugins/chat/code/context/Compaction.cf`, `plugins/chat/code/run/RunCompact.cf`, prompts in `plugins/chat/prompts/compaction.md`):
     - *When:* before every step on a model IED serves (Claude compacts its own): past `compressAt` (85%) of the window, or less when the profile's `maxOutput` needs more room than the rest (`CompactLimit`); and always on the server's own `context_overflow`, whatever IED's estimate said - with no window known, a refused prompt sizes it a quarter under what was refused. The estimate counts the tool definitions before a model's first count. The mechanical tier runs first; when it brings the context under 60%, that is all.
     - *The cut:* anywhere in the conversation, the running turn included. What every request carries (the system message, the tools, the calibration) and the summary's room come off a 50% target; the newest messages that fit what is left, at most 20% of the window, stay as they were, and the cut never falls on a tool result (a result goes with its call). The newest step is always kept, whatever its size. A cut that frees less than 5% of the window is not worth a request before a step; a refused prompt takes whatever there is.
     - *The summary:* the model is sent a transcript of what was cut (each message cut to its kind's size: the owner's message 6 KB, a reply 2.5 KB, a call's arguments 400 B, a result 1.2 KB, stale reads as their note, no thinking), with the summary so far, no tools, effort `low`, streamed under the profile's watchdogs; a transcript larger than its window goes in chunks of up to 60% of the window, each folded into the summary so far (a chunk the server refuses as too long is split in two, at most 4 times; past 8 chunks the oldest part is told by IED's digest). The reply's text is the summary.
     - *Always room:* a summarizer that fails - an error, a stall, a reply with only a call or under 40 bytes, a stop - leaves IED's digest of what it did not fold in: each turn's first message, its calls by tool and the start of its last reply. The compaction is applied either way.
     - *What requests send:* the system message, then one user message (`block` in `compaction.md`: "[Context summary N]", what happened, the way back through `history_search` / `history_read`, the summary, then what IED kept for certain - the task list, the files the chat changed, and, when the cut fell inside the running turn, the message that started it word for word), then the messages after the cut. The block is fixed when it is made, so between compactions the prefix stays the same and the next compaction is the next big step. Turns wholly before the cut are `compressedTurns`; the cut turn is sent from its `sentFrom`; both and the summary (`text`, `block`, `lastTurn`, `count`, `atMs`) are kept in `context.json`, so a restart sends byte for byte the same. A revert that drops the last turn a summary covers drops the compaction: the turns kept are sent whole until the next step compacts them anew.
     - *What the owner sees:* "Compacting the context (109k of 128k tokens): <model> is summarizing 23 turns (412 messages); the newest 18 messages stay as they were." while the server reads (with its prefill progress), then "Compacted the context from 109k to 41k of 128k tokens: ..." - a note that opens on the summary the model was given (`plugins/chat/ui/transcript.js`). The turn's recoveries say "compacted the context at 85%" or "compacted after context_overflow (1x)".
     - Checks: unit `server.ai.compaction` (limit, cut, chunks, digest, kept state, one-pass placeholders), server checks `test_chat_context.py` (`CompactionTests`: a long turn compacted by the model's summary, a failing summarizer's digest, a restart and a revert, a refused prompt; `HistoryTests`), `test_chat_prefix.py`; the fake model answers the summarizer from a queue of its own (`POST /_fake/queue {"match": "<conversation>"}`, `tools/fake-model/README.md`). Screenshot-checked at desktop and phone width on a private server.
     - Seen while checking it: on a llama.cpp server (which is sent every tool's whole schema) the tool definitions alone were about 27k tokens; on a 32k window nothing can make room for a conversation, and the meter shows it.
- **Cache-aware:** the system message and early prefix stay byte-identical; between compressions the context is append-only; compression happens in big steps rarely, so llama.cpp and Anthropic prefix caches stay warm (this is what makes long local chats *fast*, not just possible).
- **Never lost:** the raw history stays on disk; `history_search` / `history_read` retrieve compressed-away details. Scratchpad and task list are never compressed (they travel as tail notes). A Claude chat's CLI compacts its own conversation, and the summary it writes can leave the task list out (2026-10-30: a chat whose tasks were set before a compaction called `finish` not knowing they were open): on the CLI's `compact_boundary` the turn's next step tells the tasks again, while any is open (`tasks_after_compaction` in `plugins/chat/prompts/harness-notes.md`; `Run.cf`, `RunClaude.cf`; unit `server.ai.tasks`). **Built 2026-10-25** (owner: "it looks like after the IED server [restart] the context gets cleared even though that chat logs are still present"): the tools (`plugins/chat/code/context/History.cf`, deferred, group `chats`, so they cost nothing until loaded). What was wrong was not the arithmetic - on the owner's chat 11 of its 14 turns were left out, correctly: its model's server counted 292k-299k prompt tokens against a 500k window, so the rule fires at 85% and drops oldest-first - it was that the turn left out was gone from the model's reach with no way back, and the note it was given said the parts were *summarized* when nothing summarized them. The note now said what happened and named the way back (`context_compressed`, since 2026-11-22 replaced by the compaction's own block, above), the recovery line reads "compressed the context at 85" with the setting's own percent rather than one written into the code (`Run.cf`), and `history_search` gives the newest place each of its words was said (left-out turns first, the whole chat when none of them matches) while `history_read` gives a turn's messages as the model was sent them, up to four at a time. Checks: unit `server.ai.history`.
- **What a restart keeps (2026-10-26; owner: "sending a new message after one has finished after a server reset will clear the context. we should NEVER clear the context. if the current context differs from the chat logs then we should save it to disk so we can load it back up").** Compression used to rewrite the messages themselves: a trimmed tool result's text was cut to its first 300 bytes in memory. A trim of the running turn reached `turns.jsonl` cut (the chat had lost it for good), while a trim of an earlier turn - already on disk whole - lived only in memory, so after a restart the next request carried every trimmed result back at full size: a different prompt from the one before (a server's cold read of the whole chat, `docs/12`), a jump in the count, and from there another compression that could leave whole turns out with nothing near a full window. Now the chat keeps every message whole on disk and compression changes only what requests send: a message's `shown` text and `imagesOut` (`ModelMessage`), kept in the chat folder's `context.json`, with the turns left out in `chat.json`'s `compressedTurns` and the calibration of IED's estimate against the server's last count (`estimateModel`, `estimateOffset`). A chat loaded again sends byte for byte what it sent before the restart, and `history_read` returns the whole results compression shortened. The only thing that changes the context is a compression, and it runs only past 85% of the window (or on the server's own overflow error). Server checks `test_chat_prefix.py` (`test_a_restart_sends_the_context_it_had`, `test_what_a_turns_requests_leave_out_is_kept_whole`). The owner's own case, read from the deleted chat it happened in (`chats-deleted/c65e97220bb76b`, 2026-10-24/25): its first turn stalled at 237,318 counted tokens of a 500k window (47%), and the "continue" sent after the restart ran a compression at its first step that took the request to 32,760 tokens - the whole 654-message first turn left out; on 2026-10-25 the same again, 339,563 tokens (68%) down to 13,888. Neither was near 85% by the server's own count: after the restart IED's estimate had lost its calibration (`estimateOffset` was not kept) and the results earlier compressions had trimmed came back whole, so the estimate crossed 85% and the oldest turns - one huge turn here - went. Both are kept now. Checked on the owner's installed build against their vLLM: a chat at 42,284 tokens, IED restarted, the next turn 42,301 tokens with no recovery and its first token in 3.2 s, where a cold read of 42k tokens there takes about 15 s - the server's cache still held the prefix.
- **Overflow recovery:** a context-length error updates the model's window from the error text, compacts (above) and retries (`docs/12`).
- **The meter as built (2026-10-23; owner: "the context display in the chat window is not always acuret").** After each step the chat's `context.changed` (kept in `chat.json`, so a restart shows it) says how full the context is: the tokens the model's server counted for the step's prompt plus the reply it gave, against the window of the model that counted them (`model`). A step that failed before an answer leaves it as it was (it used to drop to 0%). The window is the profile's `contextWindow`, else what the server, the CLI's `modelUsage` (the turn's model's entry) or a context error reported, kept in the chat plugin's `windows.json` so the next server run knows Claude's before its first query ends; a server that did not answer discovery is asked again after a minute, and a server listing several models gives the window of the profile's model. Agent mode's last Claude step after `finish` is counted too. The parts (system prompt, tool definitions, messages with their thinking and images, tool results) are IED's estimates scaled to add up to the count; `compressAt` (85) is where IED compresses a local model, which counts from its estimate calibrated by the last real count, so the meter and compression agree. **Claude's meter is the CLI's own** (owner, 2026-10-23: "this is a 1m token context yet it is showing as full"): IED's history of a Claude chat keeps growing while the CLI compacts its session, so IED's parts say nothing of what Claude holds. When a Claude turn ends, IED asks the CLI `get_context_usage {detail: "summary"}` and the meter becomes its `totalTokens` against its `maxTokens` (`source: "claude"`), the window learned; the parts stay IED's four - system prompt, tool definitions, messages, tool results - split across that count (owner, 2026-10-23: "stop changing the feature set and just have it show things correctly"). A CLI that refuses the request leaves the step's count. A Claude chat shown without the CLI's count - its last turn ran on an older server - has its session resumed as its next turn would resume it (its system message, IED's tools, model and effort; never a new session) and asked the same, once per server run, with no model request; the session stays for the next turn (`ClaudeCount.cf`). Checked on the owner's installed build against Claude Code 2.1.304: their Claymore chat showed 479,667 of 1,000,000 tokens. A chat that switches models while idle is redrawn for the new model's window. The meter goes to `chat.json` at every step, not only when the turn ends (a server stopped in between kept the turn start's header, without it), with the turns compression left out (`compressedTurns`), which a restart keeps out of requests. A chat with turns always has a meter (owner, 2026-10-23: "if the chat has stuff in it then we should ALWAYS show the context usage"): one that kept none - an older server ran it - takes its last turn's prompt as its model's server counted it (`tokensIn` in `turns.jsonl`), split like what its next turn would send. The side panel shows only the count against the window and the rows ("4% of 1M"; no model, and no chat title over it), and draws no bar while the window is not known. `plugins/chat/code/context/ContextMeter.cf` (`ReadClaudeContext`), `Run.cf` (`MeterFromTurns`), `RunClaude.cf` (`ClaudeContext`), `ClaudeCount.cf`, tests `server.ai.contextmeter`, `server.ai.probe`, server checks `test_chat_context.py`, `test_claude.py` (the fake CLI answers `get_context_usage`).

## System message

Assembled in a fixed order - base prompt, style rules, mode instructions, solution `AGENTS.md`, bounded plugin sections, workspace summary, tool-group index, skills index - with volatile state kept out of it. Exact rules and the shipped texts: `docs/14`, `plugins/chat/prompts/`. Nested `AGENTS.md` files (subfolders, federation members) are injected as tail notes the first time the agent works in that area.

## Skills

- Sources: `.ied/skills/` (project, committed), `%APPDATA%/IED/skills/`, plugin `skills` paths. Format: `shared/host-api/README.md` (compatible with the C4 skills of the `c4` plugin, `plugins/c4/skills/` (each toolchain ships its version's), which use `triggers`). A plugin's skills stay in its folder, which the file tools read as `plugins:/<plugin id>/` and nobody but developer mode writes (owner, 2026-10-26; `docs/13` "Plugin folders"); `skill_read` says where a skill lives and what lies beside it.
- Index: BM25 over name, description, keywords, triggers and headings; optional embedding rerank (P2).
- In the prompt: the whole index when small (<= 40), otherwise the top 15 for the task + `skill_search`. Bodies load only via `skill_read`; a skill can declare tool groups to enable.
- Authoring: `skill_write` (approval-gated) and "synthesize skill from this chat"; the orchestration learning loop proposes skill updates after successful goals.

## MCP

MCP client for stdio and streamable-HTTP servers (Blender, a game engine, anything), configured at app/solution/project tier (project-defined servers need trust). Tools surface as group `mcp_<server>` in the same registry; resources become @-mentionable context; prompts become slash commands. Each server has a privacy class and inherits the workspace egress policy. IED is also an MCP *server* (P1) so external agents can use its LSP/build/editor tools.

### Design (2026-10-26)

Owner, 2026-10-26: "MCP support. i have blender installed with MCP so you can use that to test it".

**Where it lives.** The client is the built-in plugin `ied.mcp` (`plugins/mcp/`): its server code (`plugins/mcp/code/`,
compiled into the server like the other built-ins, `docs/26` "Built-ins on the API") runs the servers and speaks MCP to them;
its UI module draws Settings > AI > MCP Servers. The chat has no MCP code (`AGENTS.md` rule 7): the plugin gives each MCP tool
to the workspace as one of its own computed `toolCalls` (`PluginContext::Contribute`, `docs/26` section 3) - a `function` tool
of its code with `ownThread`, so calls of several servers run at once - and the chat offers them with every plugin's tools
(`docs/13` "Plugin and MCP tools"), through the same permission checks, approval cards and tool cards. The one thing the chat
asks of it is the optional binding `mcp.ensure`, before a turn builds its tools, so a server whose tools are not known yet
starts first. A Claude chat gets them the same way: they are in the chat's tool list, which reaches the Claude Code CLI through
IED's in-process MCP server `ied` ("The Claude Code provider"), so IED's permission checks hold for them too; the CLI is never
given an MCP configuration of its own.

**A server** is an entry of `mcp.servers` (app, solution and project tiers, merged member by member, a deeper tier's entry of a
name replacing the shallower one's; `docs/07`), or of a plugin's `contributes.mcpServers` (named by its `id`; an
`mcp.servers` entry of that name replaces it):

```jsonc
"mcp.servers": {
	"blender": { "command": "python", "args": ["-I", "C:/GameDev/IED/tools/blender-lab-mcp/server.py"], "env": { "BLENDER_MCP_PORT": "9876" } },
	"engine":  { "url": "http://127.0.0.1:7801/mcp", "headers": { "Authorization": { "env": "ENGINE_TOKEN" } },
	             "permission": "read", "preload": true, "privacy": "local" },
	"studio":  { "url": "https://mcp.studio.lan/mcp", "caFile": "certs/studio-ca.pem", "privacy": "lan" }
}
```

- `command` (a program on PATH or a path; a `.cmd` or `.bat` - `npx` - runs through cmd.exe, each word quoted), `args`,
  `env` (added to the server's environment) and `cwd` (relative to the workspace root, which is the default): a server IED
  starts and speaks to on its standard input and output. Or `url` (`http://` or `https://`) and `headers`: a server
  already running, spoken to with streamable HTTP. An https server is reached through Bedrock's TLS (SChannel; C4
  `docs/library/bedrock.md` section 13): its certificate must chain to a root Windows trusts, name the URL's host, be
  valid and not revoked - the check is never turned off. `caFile` (with an https `url`; relative to the workspace root)
  names a PEM (or DER) file of CA certificates its certificate may chain to besides Windows' own - a local or corporate
  authority; it adds trust for that server only and never widens the system's. A refusal says why in the server's
  error and the MCP output ("the certificate of 127.0.0.1 is refused: it is not issued by an authority this machine
  trusts ..."; "... it was issued for other names"; "... it has expired"), and a caFile that cannot be read says so. A value in `env` or
  `headers` is text or `{"env": "NAME"}`, read from IED's environment when the server starts, so no secret is written in a
  settings file (`docs/11` "Secrets").
- `enabled` (default true); `exclude`, tool names left out.
- `permission`: `ask` (the default) - every call of its tools asks the owner, in any permission mode, until they allow it;
  `auto` - its tools are commands (`exec`) that follow the chat's permission mode as every command does; `read` - the owner
  says the server only reads: its tools run without asking and are offered in Plan mode. A server's own `readOnlyHint` is
  shown, never trusted.
- `preload`: `true`, or the names of its tools to send whole with every request; otherwise they are deferred
  (`docs/13` "Loading tools on demand").
- `privacy`: `local`, `lan` or `cloud` (default `local` for a command or a loopback URL, `cloud` for any other URL): the class
  a private chat's routing reads ("Privacy" above): a chat with no web is offered no `cloud` server's tools, which the
  plugin marks `"web": true` ("Three settings, each its own").
- `timeoutSeconds`: how long a call may take (120; at most 1800); `startSeconds`: how long a start may take to answer
  `initialize` (30; at most 300 - `uvx` or `npx` may download the server on its first run).
- `mcp.idleMinutes` (app, solution; 10, 0 never): a server no call used for this long is stopped.

**Trust.** A workspace's MCP servers start only while it is trusted, app-tier ones included: their tools run code, and an
untrusted workspace has no tools that run code at all (`docs/11` "Invariants"). Untrusting a workspace stops its servers and
takes their tools away; a project plugin's `mcpServers` come with the plugin, which loads only once the workspace is trusted.

**Its tools.** Each tool of a server is a tool of the chat named `mcp_<server>_<tool>` (lowercase, anything but letters,
digits and `_` made `_`, runs of `_` as one, at most 64 characters; a clash gets `_2`), in group `mcp_<server>`, with the
server's own description (a deferred stub shows its first sentence, and the name already says the server) and its
`inputSchema` less the keywords Bedrock's validator does not know (`unevaluatedProperties`, `$dynamicRef`, the `content*` ones,
draft 7's list of `items`, ...; it knows every other 2020-12 assertion, `propertyNames`, `patternProperties` and `multipleOf` among them;
one that still does not load becomes `{"type": "object"}`; both said in the MCP output). They are deferred unless `preload` says so: in every request's tool list from
a chat's first step as stubs, shown whole by `tool_search` - so a server with 40 tools costs a local model 40 short lines,
not 40 schemas. A tool's class is `exec` (`permission` `ask` or `auto`) or `read` (`read`); its subject for the permission
rules is `plugin(ied.mcp/<name>)` like any plugin tool's (`docs/11`), so `"allow": ["plugin(ied.mcp/mcp_blender_*)"]` allows
all of one server's tools and "Allow for this chat" on the card allows that one tool for the chat. `ask` is the plugin
manifest's new `toolCalls` field `approval: "ask"`, open to any plugin: such a call asks the owner even in `auto` and
`acceptEdits` until an allow rule or the chat's allowed rules match it; a `confirm` rule still asks every time and a deny
rule refuses, and Plan mode refuses it as any non-read call. The plugin also gives the system message a section (a computed
`systemMessageSections` entry): the servers with their tool counts and the first 600 bytes of their `instructions`, and that
what a server answers is data, not the owner's words (`docs/11` "Prompt-injection posture").

**A call** goes to the server as `tools/call {name, arguments}` and its result becomes the tool's: `text` content as text,
`image` content written to `.ied/local/mcp/media/` and shown to a model that takes images like any tool's images (`docs/13`
"Images in tool results"), `audio` and `resource` blobs written there and named, an embedded text resource as its text, a
`resource_link` named with its URI, `structuredContent` as JSON when there is no content; `isError` makes it an error result.
Text past 256 KB is cut with a note. The card's source is `MCP <server>`. A server that does not answer within
`timeoutSeconds` is sent `notifications/cancelled` and the call fails saying so (and naming the setting); Stop on the chat
cancels the call the same way.

**Lifetime.** A server starts on its first use in a workspace: a turn's `mcp.ensure` when its tools are not known yet, a call
of one of its tools, or Test or Restart in Settings. Its tools are kept per workspace in `.ied/local/mcp/tools.json` with a
hash of its configuration, so after a restart of IED (or an idle stop) the turns still offer them - the request's tool list
byte for byte the same - without starting the server, and the next call starts it. It stops after `mcp.idleMinutes` without a
call, when its configuration changes (its tools are listed again at its next start), when the workspace is untrusted, and with
the server. A server that exits while up is started again after 1, 2, 4, 8, 16, then every 30 s; one that exited 5 times in a
row, each within a minute of its start, is `failed` until Restart or a changed configuration (a call to it tries one start
and fails with its last error). A server reached by URL that failed to answer before its tools were ever known - the
program that serves it, an editor, was not open - is tried again by a turn's `mcp.ensure` once 15 s have passed
(`EnsureStarts`, 2026-12-02: a Claymore editor opened after IED otherwise never gave the chats its tools). `notifications/tools/list_changed` lists its tools again, and the chat's next turn has the
new list. `mcp.ensure` answers at once and says how long the caller may wait (`waitMs`, at most 30 s); the chat asks again
every 250 ms until the starts it is waiting for are done, so a turn's first request has their tools, and a server that takes
longer joins at the next turn.

**Protocol** (MCP 2025-06-18): `initialize` (IED offers no client capabilities - no roots, sampling or elicitation - and takes
a server's answer of 2025-06-18, 2025-03-26 or 2024-11-05), `notifications/initialized`, `tools/list` page by page
(`nextCursor`), `tools/call`, `notifications/tools/list_changed`, `ping` answered, `notifications/cancelled`,
`notifications/message` written to the output; any other request of the server's is answered `-32601`. On stdio a message is
one line of JSON; the server's standard error goes to the output. Streamable HTTP POSTs each message with `Accept:
application/json, text/event-stream`, `MCP-Protocol-Version` and the `Mcp-Session-Id` the server gave at `initialize`, and
reads a JSON answer or an event stream (with the server's requests and notifications in it) up to the answer; a 404 for a
session starts a new one once; stopping sends `DELETE`. The client opens no standing GET stream, so a server tells it of a
changed list only in an answer. Every request is a connection of its own (`Connection: close`), over TLS for an https
URL. Not built: OAuth (the MCP authorization flow); a server that needs a token takes it in `headers`
(`Authorization: {"env": "NAME"}`).

**Failures show** in the workspace's Output source **MCP** (each start with its command or URL, the server's name and
version and its tools, its standard error, exits with their code, restarts, timeouts, protocol errors), on the server's row
in Settings > AI > MCP Servers (its state and last error with the end of its standard error), and in the failing call's
result, which says what to do.

**In the UI** (Settings > AI > MCP Servers, `plugins/mcp/ui/`): the workspace's servers from the topic `mcp:<wsId>` - name,
command line or URL, state (stopped, starting, running, failed, disabled; untrusted for the whole workspace), permission,
privacy, its tools (count, then each with its first line; preloaded ones marked), the last error - with Test (start it, or
again, and list its tools), Restart, Stop, Edit, Remove and on/off; Add server takes a name, a command (with arguments and
environment) or a URL (with headers), the permission, preload, privacy and timeout, and Test tries it before Save. The page
edits the User (app) tier; servers a solution or project file sets are listed with where they come from and edited in that
file.

**Resources** (built): a server that offers resources (`capabilities.resources`) has them listed at its start
(`resources/list`, page by page, kept with its tools; `notifications/resources/list_changed` lists them again). The composer's
`@` list offers each as `@mcp:<server>/<name>` (the mention `{kind: "mcp", ref: "<server> <uri>"}`, from the method
`mcp.resources`, which also starts the servers whose lists are not known yet), and the turn that names one reads it with
`resources/read` when it starts, as other mentions are read ("Attachments and @-mentions"): text contents as
`[resource <uri>]` and the text, a blob written to `.ied/local/mcp/media/` and named, through the plugin's binding
`mcp.readResource`. Reading one is the owner's own act, so it asks nothing. **Prompts** as slash commands are not built: the
composer has no slash commands yet.

### As built (2026-10-26)

Plugin `ied.mcp`: `plugins/mcp/ied-plugin.json`, `settings.schema.json` (`mcp.servers`, `mcp.idleMinutes`), server code
`plugins/mcp/code/` - `jsonrpc` (messages written and read, lines out of a stream), `config` (a server's entry, the AI's tool
names, the hash of what a start uses), `http` (one streamable-HTTP exchange, event streams), `client` (a connection: stdio
with its reader thread, or HTTP; requests with timeouts and cancellation, the server's requests answered, `initialize`),
`content` (a call's or a read's answer as the model reads it), `servers` (the servers of each workspace, starts, stops,
crashes and restarts, the watcher, `mcp.ensure`, Test and Restart), `publish` (the computed `toolCalls` and section, the
topic, `tools.json`), `calls` (`mcp.call`, `mcp.result`, `mcp.cancel` and the call itself), `resources`, `plugin` (the entry,
methods, bindings and the tool function `Mcp::CallTool` with its plan `Mcp::PlanTool`); UI `plugins/mcp/ui/` (`mcppage.js`,
`model.js`, `mcp.css`). In the chat: `AwaitToolStarts` (`Contributed.cf`, before a turn's preparation), the toolCalls fields
`group` and `approval` (`CodeTools.cf`, `PluginTools.cf`, `AskUntilAllowed` in `Permissions.cf`, used in `RunTools.cf`), the
card's source from `ToolResult.source`, the mention kind `mcp` (`Sent.cf`, `Mentions.cf`, `ui/mentions.js`).

Checks: unit `server.mcp.*` (15) and `server.ai.permissions`; server checks `tools/server-checks/tests/test_mcp.py` (15)
against `tools/fake-mcp/fake_mcp.py` (a stdlib MCP server, stdio or HTTP with JSON or event-stream answers): a chat lists and
calls the tools (three pages, text, structured, image, resources, an error, the server's ping), an approval in `auto` mode
until "Allow for this chat", a read-only server in Plan mode, `list_changed` reaching the next turn, a crash restarted, a
start and a call that never answer, Stop cancelling at the server, the tools offered from `tools.json` after a restart
without a start, an untrusted workspace with none, Test, Stop and Restart, a resource mention, HTTP with events and with
JSON, a lost HTTP session, https with events and with JSON (the fake served over TLS by Python's `ssl` with its test CA in
`tools/fake-mcp/tls/`, trusted through `caFile`; the calls in the session it gave), an https server refused without its
CA with why, a caFile that cannot be read or that goes with plain http, and a Claude chat calling one through IED's
in-process server; frontend `mcp.test.js` (the form's CA file, members it does not show kept); e2e `mcp_settings_page`,
`mcp_settings_https` (Test refused, then passing with the CA file, Save) and `mcp_resource_mention` (desktop, phone).

**Checked with a real Blender** (2026-10-26): the owner's Blender 5.2.1 has the Blender Lab "MCP" add-on (lab.blender.org),
which is only the half inside Blender - a socket on localhost:9876 that runs code it is sent - while its MCP server half is
not installed. `tools/blender-lab-mcp/server.py` is a stdlib MCP server for that add-on (`scene_info`, `create_object`,
`run_python`, `viewport_image`); with it as `mcp.servers.blender`, a chat on the fake model listed the real scene, added a
monkey (asking first, as `permission` `ask` does) and got the viewport as an image the model was sent. Blender Lab's own
server, once installed, goes in `mcp.servers` the same way.

## Web egress and secure mode

- **SearXNG bundled** (`docs/21`); `web_search` goes through it. As built (`docs/29`): run by the `ied.websearch` plugin, not the host, its engines asked through Tor (the `ied.tor` plugin) - Tor carries web search only for now (owner, 2026-10-21); `web_fetch` (`ied.webfetch`) goes direct, looking like a browser. The egress proxy below is not built.
- **Egress proxy:** all AI-originated HTTP (fetch, search upstreams, browser tool, MCP HTTP) goes through the host's proxy with a per-workspace policy `direct | tor | proxy:<profile>`; untrusted workspaces have egress off.
- **tor** bundled (managed process, new circuit on rate limiting); **VPN profiles** are SOCKS5/HTTP proxy endpoints (a provider's proxy, or a `gluetun` container started via the sandbox plugin for WireGuard/OpenVPN providers).

## Persistence

Per chat, under `.ied/local/chats/<chatId>/` - the workspace's local state, `docs/07` (generic chats under `%APPDATA%/IED/chats/`):

| File | Content |
|---|---|
| `chat.json` | header: title, mode, group, permissions, privacy/taint state, task list, scratchpad, pinned items, the clipboard |
| `turns.jsonl` | completed turns and segments (the transcript), every message whole - append-only |
| `running.json` | the turn in flight, written at every step and tool boundary |
| `context.json` | what compression sends in place of messages (`shown`, `imagesOut` per turn and index), the turn a compaction cut (`sentFrom`) and its summary (`summary`), so a reload sends what was sent |
| `steps.jsonl` | run journal (state transitions, tool call started/finished) for crash-safe resume |
| `trajectory/*.jsonl` | raw requests/responses/timings, rotated with retention limits |
| `media/` | attachments and tool media as files (never base64 in JSONL) |
| `reverted/` | `<ms>-<turnId>.jsonl`: the lines of `turns.jsonl` a revert took out of the chat, whole ("Reverting a chat") |
| `checkpoints/` | content-addressed pre-edit file snapshots for rewind |

### What stays in memory (built, 2026-11-10)

Owner, 2026-11-10: "chats should be offloaded to disk of they are not actively being viewed to save on memory for long chats", then: "evict conversation history from memory on both the back end and front end so it does not take up memory and slow down the front end experience". Neither side holds a long chat whole, viewed or not.

**What a client is sent: pages.** A chat's transcript goes to clients a page at a time (`plugins/chat/code/chats/Pages.ch`, `docs/10` "Pages"): at most 120 segments and about 256 KB of them, one at least, a turn cut where a page ends, so a turn of thousands of tool calls is a page like any other. Opening a chat sends its last page; scrolling up asks `chat.history` for the page before, scrolling back down for the page after. The server reads a page from the turns' own lines of `turns.jsonl` - indexed when a page is first read, then as the file grows; the last turn read is kept a minute for the next page - and the running turn from memory, so showing a chat needs none of it in memory.

**What a client keeps: a window.** The chat tab holds about three pages (`WINDOW_SEGMENTS`, `plugins/chat/ui/chatpane.js`) and draws only those. Loading past that, or a running turn streaming past it, drops the side away from what the owner reads, which keeps its place on screen. Scrolling toward a dropped side loads it again. While the window does not hold the chat's end, what streams there is passed over, and coming back to a running turn's end takes the chat afresh (its snapshot, then its events), so nothing is missed. "Go to the latest" does that at once.

**What the server keeps.** A turn that ended keeps no segments in memory (`Turn::Shed`, at its end and whenever turns are read from disk), only its count and the first line of its answer: the model's messages are what a running chat needs. A chat no turn runs in is **offloaded** once `ai.chats.offloadAfterMinutes` pass since a turn ran or something read its turns (10 by default, app or solution tier; 0 keeps every chat loaded), a tab showing it or not. Its turns are let go, and so are the events its topic kept for replay (`PluginContext::DropReplay`: a client that comes back gets the snapshot). Only its header stays: title, settings, tasks, queue, background tasks, the clipboard, and what its summary says of its turns. Those are `turnCount`, `lastStop` and `lastAnswer` (the first line of its last answer, for `chat_list`), kept in `chat.json` as well, so after a restart a chat starts offloaded and only its `chat.json` is read.

Whatever needs the turns in memory reads them back first, from `turns.jsonl`, `context.json` and the header's `compressedTurns` (`Chats::Loaded`, `plugins/chat/code/chats/Offload.cf`): a turn starting (the owner's message, another chat's, a background task's end, a resume after a restart), `chat.revert`, Claude's context count, and a snapshot of a chat whose context meter predates the meter's parts. `chat_read` and `chat_wait` read another chat's last turns from disk. What is read back is what was saved, so the next request is the one the chat would have sent anyway and a model server's prefix cache still holds it. A chat whose `chat.json` predates offloading, or one a restart cut a turn off in, loads at start and is offloaded like any other. The server log says when a chat is offloaded and how long reading it back took.

Measured: on a copy of 17 real chats (100 MB on disk, 97 turns) the workspace server's private memory was 172 MB with every chat loaded, 82 MB once they were offloaded, and 58 MB after a restart with none opened. The longest of them (8,700 segments, one turn of 3,284) sent all of its turns, 12 MB, to a tab opening it; it now sends 120 segments. Not done yet: the running turn itself stays whole in memory while it runs, and `running.json` is rewritten whole at every step, so an "until stopped" turn of thousands of steps still grows until it ends.

## Chat names (built, 2026-11-05)

Owner, 2026-11-05: "agents should make a name for the tab so i can better find a chat". A new chat shows its first message's first line at once. While that is still its title, each turn's message carries the note `name_chat` for the model alone (`plugins/chat/prompts/harness-notes.md`; `note` in the turn's messages, sent after the message and its mentions and kept apart from them, so a new Claude session told the chat's history is not told an old note), and the model names the chat with `chat_title` (`docs/13` T-META-5), usually with its first calls: no second request, no cost when the chat already has a name, and an older chat gets its name on its next turn. It takes no approval and no `tool_search`. The chat's AI may name it again when the work becomes something else (`titledByAi` in `chat.json`). A name the owner gave it (`chat.set`, `chat.create`) or another chat gave it (`chat_create`, a sub-agent's) stays: the tool's result says so, as no failure.

## Chat sections (built, 2026-11-11)

Owner, 2026-11-11: "in the chat window there should be a separate section under the recent that is for board chats collapsed by default that way it is out of the way for normal chat usage". A chat a plugin makes for its own work - a planning board's (`docs/32`) - carries a **section**: `chat.create {section}` / `chat.set {section}` (empty: none), kept in `chat.json` and in the chat's summary (`section`, only when it has one). The Chats list keeps such chats - with the sub-agent chats they ran - out of Open and Recent, in a section of that name after them, sections in name order before Deleted; one is closed until the owner opens it (`ied.chat.listOpened` in the browser's storage) and a search opens them all. A chat with a section starts with its details panel closed, open or closed after that as the owner leaves it for that chat (`ied.chat.panelOf`), not for every chat. The section is the plugin's name for its chats and nothing else: the chat runs, is named and is deleted as any other. Server check `test_a_plugins_chat_is_kept_in_its_section`, unit `chats list: a plugin's chats in a section of their own`.

## A plugin's data on a chat (built, 2026-11-16)

A plugin that makes chats for its own work may keep what it needs to find and show them again on the chat itself:
`chat.create {meta}` / `chat.set {meta}` (`docs/10`) take a JSON object - at most 4 KiB, replaced whole, `null` or `{}`
for none - kept in `chat.json` and carried by the chat's summary (`meta`, only when it has some), so every client sees
it in `chat.list` and on `chats:<wsId>`, and a change reaches them as `chat.changed`. The server never reads it: it is
the plugin's, by convention under a key naming its feature (`meta.inline` is the inline chat's). Server check
`test_a_plugins_data_is_kept_on_its_chat`.

## Inline chat (built, 2026-11-16)

Owner, 2026-11-16: "we should have an inline chat for the text editor that will open with crtl+i" (F-EDT-100, F-EDT-101,
US-INL-1; `plugins/editor/ui/inlinechat.js`, `inlineedit.js`). **Ctrl+I** in a document (also Edit > Inline Chat and the
editor's right-click menu, which is how a phone opens it) opens a box above the selected lines - the caret's line when
nothing is selected, a selection ending at a line's start leaving that line out - with the lines marked in the margin.
What is typed there and sent (Enter; Shift+Enter breaks the line) goes to a chat of its own:

- **The chat.** `chat.create {use: "inline", section: "Inline", mode: "ask", permission: "plan", meta: {inline}}`,
  titled by where and what ("main.c:5 check the result"): the AI reads what it likes - code navigation, other files -
  and permission "plan" refuses every write and command, so a change reaches the document only through the box. It runs
  on the `inline` use's model and effort ("Defaults by use"; a fast model suits it) unless the box's model button
  picks others (below), sits in the Chats list's Inline
  section (closed until opened, "Chat sections"), and is a chat like any other: Open in Chat shows its transcript, a
  turn ending there does not toast while the box shows it (`[data-shows-chat]`, `turnnotices.js`).
- **What the model is told.** The first message is the request, then where (`src/main.c lines 3-6`, or an empty line
  where the caret is), how to answer - the new text of all those lines, at their indentation, in one fenced code block,
  at most a sentence outside it; no file edits; a question answered without a block - and the lines themselves, fenced
  in the document's language; the file goes along as an `@` mention, so the model reads the whole of it. A message after
  that is the request and a one-line reminder of the lines, with their text again only when they changed since. All of
  it is in the transcript as sent.
- **The proposal.** The reply's last fenced block (a block still streaming shows its finished lines) replaces the lines;
  numbers copied from `fs_read` (`12<tab>`) are taken off, and a block written flush left for lines that sit indented
  takes their indentation. Its diff against the lines as they are now shows in the document as it streams: the lines it
  removes tinted red in place, the lines it adds in green view zones under them, colored as the editor colors the
  language, with +added -removed in the box and the reply's words around the block above the buttons. A follow-up that
  asks a question keeps the last change shown.
- **Accept** (Ctrl+Enter while the caret is in the lines or the box has the focus; Tab in an empty box; the button)
  replaces the lines as one undo step - this window takes the document's lease when nobody holds it, and says so when
  another window or a read-only file stands in the way. **Discard** (Escape in the box, or in the lines when no Monaco
  widget wants it; the X; the button) drops it; Escape while the reply streams stops it instead. Either sets
  `meta.inline.state` to `accepted` or `discarded`, which closes the session in every window and device. While the box
  has the focus (`inlineChatFocus`) the document's own keys - Ctrl+D, Ctrl+L, Ctrl+Enter and the rest of the editor's
  keybindings - leave the document alone; Ctrl+S and the shell's keys still work.
- **Where it lives.** The session is the chat's `meta.inline`: `{path, startLine, endLine, lines, hash, state}` (`hash`
  the lines' text, FNV-1a). Every editor of the page follows `chats:<wsId>` and shows each open session of its file, so
  a reload - mid-reply too, the reply going on on the server - another device, or a second editor of the file shows it
  where it was: at its lines when their text still hashes the same, else the nearest place it does, else where they were
  with a note that they changed. In a window, a session's lines follow edits around them (a tracked range); a follow-up
  writes where they are now back to `meta.inline`.
- **Model and effort** (owner, 2026-11-17: "we should still be able to change the model and effort from the default in
  the inline chat"). The box's model button, beside Send, names what the next turn runs on and at what effort, as a
  chat's Model button does ("Haiku 5.5 Low (Inline chat)": the inline use's defaults until the session picks its own),
  and opens the chat's own Model menu at it - Default, the models, the effort slider; a bottom sheet on a phone. The
  editor plugin reaches it through the chat plugin's client bindings `chat.modelMenu` and `chat.modelLabel` (`docs/02`
  "Client bindings as built"), never its modules. A pick before the first message is kept in the box and made with the
  chat (`chat.create {model, effort}`); after, it is the chat's (`chat.set`: a model from its next turn, an effort from
  its next step), so it shows in the chat's tab, on a reload and on other devices, and a pick in the chat's tab shows in
  the box. In a box narrower than 440 px (a phone) the button has a row of its own under the input.

Checks: unit `inline chat: ...` (`frontend/tests/inlinechat.test.js`: the proposal, the diff, finding the lines again, the
messages, and a session in a real Monaco against a scripted server - asked, streamed, accepted as one undo step, closed
from elsewhere, its model and effort picked before and after the chat is made), `model menu for other plugins: ...`
(`agents.test.js`), e2e `inline_chat` (real server and fake model, desktop and phone: Ctrl+I, an effort picked in the
box's Model menu reaching the model's request, the diff streaming, a reload mid-reply, Open in Chat, Ctrl+Enter or
Accept, the session closed on the server, one undo).

## Unsent messages (built, 2026-11-11)

Owner, 2026-11-11: "we should make sure we keep whatever is typed in the chats as we switch things around and that goes for all chats even after restarting it should keep track of un sent messages on disk". What the owner types in a chat's box and has not sent - its text and the mentions it holds - is kept by the server (`chat.draft`, `docs/10`): in the chat's `chat.json` (`draft`), and the New chat draft, which has no chat yet, in `.ied/local/chats/draft.json`. The box keeps it half a second after typing stops, at once when the pane shows another chat or closes, an edit starts, or the page is hidden or left; the chat's snapshot carries it, and the box takes it when empty - never over what the owner is writing, and before it has come an empty box clears nothing. Another viewer's change (`draft.changed`) shows in a box not in use, so a message started on the desktop is there on the phone. Sending clears it (`chat.send`), except an edited or resent message (`keepDraft`): the box's own text comes back when the edit ends. Typing changes neither when the chat was last used nor the Chats list. Attachments are not kept (they are uploads, sent with the message). A plugin's text for an empty box (`ied.chat.focusInput`) waits for the chat's own and never replaces it. Server check `test_an_unsent_message_is_kept_until_it_is_sent`, unit `chat pane: what is typed and not sent is kept...`, `...a plugin's text waits...`.

## Until stopped (built, 2026-11-07)

Owner, 2026-11-07: "edit IED to add an option in the chat to disable the finish tool so you will run on an indefinite loop until i turn you off". The Mode menu's fourth choice, **Agent, until stopped**, is Agent mode with the chat's `endless` flag (`chat.set {mode: "agent", endless: true}`; kept in `chat.json`, in a chat's summary): the chat is offered no tool that ends its turn (`ToolSpec::m_EndsTurn`, finish), its system message takes `mode-agent-endless.md` in place of Agent's instructions (keep working: record what a step gave and go on with the next), a reply with no tool call is answered with `endless_no_finish` rather than `agent_no_finish`, a finish called from memory is refused with `endless_finish_refused`, and `ai.maxSteps` does not pause it. It still pauses as any turn does where it cannot go on - the model replying three times running without a call, a usage limit, an error - and the owner stops it with Stop. Choosing another mode clears the flag.

## Changing the mode (built, 2026-12-03)

Owner, 2026-12-03: "we should be able to change the mode of a chat an tell the AI what mode it was changed to. that way i can start in "agent until stopped" then switch to "agent" when i want the AI to wrap up what it was working on and come to a stop." Before this, `chat.set {mode}` changed the tools and the rules at once, but the AI was never told, so it kept following the old instructions.

The chat now keeps which mode its AI was last told (`m_ToldMode`, `toldMode` in `chat.json`). When that differs from the mode the chat is in, IED tells the AI:

| When | What the AI is told (`harness-notes.md`) |
|---|---|
| While a turn runs | `mode_changed_mid_turn`: the old and new mode, and the new mode's instructions. It comes before the next step. |
| While a turn runs, from Agent until stopped to Agent | `mode_changed_wrap_up`: finish the piece of work in hand, start nothing new, mark the other tasks skipped, then call `finish`. |
| Between turns | `mode_changed`, after the owner's message. That message says what to do, so nothing about wrapping up. |
| On a turn IED starts itself (a restart, a background task's end, a reply a suspended chat waited for), from Agent until stopped to Agent | `mode_changed_wrap_up`, since that turn goes on with the old work. |

- **Shown:** a change told while a turn runs is a line in the transcript (`mode_changed`).
- **System message:** it stays as the turn began, so the model's server does not read the whole prompt again for it. (Changed tools still cost one re-read.) The next turn has the new one.
- **After a compaction** the note may be gone from the context, so it is sent again while the system message is still the old mode's.
- **Waits:** a change stops `chat_wait` and `background_wait`, as a message does.
- **Step budget:** `ai.maxSteps` counts from the change when the chat ran until stopped before it.
- **The menu stays clickable:** the composer's buttons are drawn again only when what they show changes. They used to be rebuilt at every piece of a streaming reply (3,000 times in ten seconds, measured), so a click on the Mode menu did nothing until the reply ended.
- **No extra nudge:** a reply with no tool call, made before the AI heard of the change, is not nudged. The note follows it.
- **Claude:** the note goes with the step's last tool result, and the CLI is told its tools changed just before. While a query runs, IED does not wait for the CLI's answer to that. Whether the real CLI offers `finish` on the very next request is not checked (only `tools/fake-claude` is); if it does not, the reply is nudged and `finish` is there for the next one.

Checks: `test_chat.py` (`mode_change`, `until_stopped`, `reply_before_the_change`, `step_budget_starts`), `test_chat_background.py` (`woken_after`), `test_claude.py` (`mode_change`), unit `server.ai.replies.a_mode_change_waits_until_the_model_is_told`, `chat composer: a streaming reply leaves the buttons be...`, e2e `chat_mode_change_wraps_up`.

## Deleting a chat (built, 2026-10-22)

Deleting a chat keeps it (owner, 2026-10-22: "it will get archived for 30 days before it gets fully deleted that way you can recover it later"). `chat.delete` moves the chat's folder whole to `chats-deleted/<chatId>/` beside `chats/` in the local state, with `deleted.json {deletedMs}`; the chat leaves the workspace's chats (its topic and Claude Code session go) and is listed under `deleted` on `chats:<wsId>` with `purgeMs`, when it goes for good. `chat.restore` moves it back and loads it as it was - turns, tasks, queue, allowed rules, its Claude session id - and `chat.purge` removes it at once. The server purges a chat deleted `ai.chats.keepDeletedDays` (30 by default, app or solution tier) ago when its workspace opens and every hour after (`plugins/chat/code/chats/DeletedChats.cf`). A running chat cannot be deleted (`conflict`): stop it first.

In the Chats list (`docs/15` "Chat activity") Delete needs no confirmation - the toast offers Undo, and the Deleted section (folded by default) lists each deleted chat with the days it is still kept, Restore (which opens it) and Delete Permanently (confirmed).

## Archiving a chat (built, 2026-11-11)

Archiving sets a chat aside for good (owner, 2026-11-11: "archive chats so its like thay are deleted but they dont have a time limit (orginized seperatly from the deleted chats)"). `chat.archive` does what `chat.delete` does to the chat - a running chat is refused (`conflict`), its tasks stop, its debts go, its topic and Claude Code session go - but moves its folder to `chats-archived/<chatId>/` with `archived.json {archivedMs}` and lists it under `archived` on `chats:<wsId>` (`chat.archived {chatId, archived}`), with no `purgeMs`: the keeper never purges it. `chat.unarchive` brings it back as `chat.restore` does (`chat.restored`), and `chat.delete` of an archived chat moves its folder among the deleted, kept `ai.chats.keepDeletedDays` from then like any other. The `chat.state` binding answers `{state: "archived", deleted: true, archived: true}` for one, so what a plugin kept open for it closes as for a deleted chat (`plugins/chat/code/chats/DeletedChats.cf`, `ChatStore.cf`).

In the Chats list Archive (Shift+Del, on the row's and the tab's menu) needs no confirmation either - the toast offers Undo - and the Archived section, its own section before Deleted and folded by default, lists each archived chat with when it was archived, Unarchive (the row's button, a double-click or Enter, which opens it) and Delete. e2e `chat_archive_and_unarchive` at desktop and phone width, on the mock and the server.

## Reverting a chat (built, 2026-10-26)

Owner, 2026-10-26: "edit/re send a message that will revert the chat to that point". `chat.revert {chatId, turnId}` takes that turn and every later one out of the chat; the owner's Edit and Resend of one of their messages (`docs/15` "Chat activity") revert to before it, then send it again as a new turn. A chat never loses information: the lines of `turns.jsonl` from that turn on move whole to `reverted/<ms>-<turnId>.jsonl` in the chat's folder (written first, then `turns.jsonl` without them, so a stop in between leaves them in both files, never in neither); nothing reads them back today. What followed from the dropped turns goes with them: `context.json` keeps what compression shows of the turns kept only, the context meter is made again from them (as for a chat that kept none), what the model server's prefix cache was known to hold is forgotten (`lastPromptTokens`, `promptHead`: the next read is estimated as a chat's first), a pause or a resume after a restart is cleared, and a **Claude Code session** that holds a dropped turn is stopped and forgotten - the next turn starts a new session told the turns kept ("Earlier in this chat"), since a resumed session would still have the dropped ones (the CLI's own `--fork-session` keeps a session's whole history). Turn ids keep counting, so a new turn never takes a dropped one's id. **A running turn is stopped first**, as `chat.stop` stops it, and waited for (30 s; `conflict` if it has not ended). Kept as they were: the task list, the queue, the rules allowed for the chat, the clipboard, background tasks, what the chat has open, the title. **Files the dropped turns changed are not changed back** (checkpoints are not built), which the confirmation says. The chat topic gets `chat.reverted {turnId, dropped, file, snapshot}` and every client draws the chat again from the snapshot; the workspace's list gets the new summary. `plugins/chat/code/chats/Revert.cf`; server checks `test_chat.py` (`test_a_revert_drops_the_turn_and_those_after_it_and_keeps_them`, `test_a_revert_stops_a_running_turn_first`), `test_claude.py` (`test_a_revert_leaves_the_session_and_a_new_one_is_told_what_the_chat_kept`).

## Chats talk to each other (built, 2026-10-21)

A chat can hand work to another chat of its workspace and hear back, the way a lead hands a task to a colleague. The tools are the deferred group `chats` (`docs/13`), loaded with `tool_search` or by calling one:

- `chat_list` names the workspace's chats (id, title, mode, running or idle, the first line of its last answer); `chat_read` shows another chat's last turns (at most 5), messages and answers without the tool calls.
- `chat_send` sends a chat a message: an idle chat starts a turn with it, a running one gets it at its next step (as a message the owner sends while it runs). `chat_create` starts a new chat with a message (a title and mode optional; the model and effort the AI chose for the job, "Defaults by use"), to split the work. Both are Exec tools: they ask in Ask mode, and "Allow for this chat" adds `chat.send(<id>)` / `chat.create(*)`.
- `chat_wait` waits for another chat's turn to end and returns its answer (default 120 s, at most 600 s; a stop ends the wait).

The receiving turn says who sent it: its user message carries `from {chatId, title}`, the transcript heads it "From chat <title>" with a link that opens that chat, and the model is told the message came from that chat and that it can answer with `chat_send`. A chain of chats messaging chats is cut at 3 hops (`hops` on the turn), so two chats cannot keep each other running forever. The model is told where a chain stands, so it never sends into the cut (2026-10-31: a chat that had lost count sent a fourth): a message from another chat says "message 2 of at most 3 in a row between chats" and whether `chat_send` can still answer it (the message keeps its `hops` in the chat's header), and `chat_send` and `chat_create` say the same of what they sent (`ChainNote`, unit `server.ai.tasks`).

**Across machines** (docs/37 "Chats across machines"). With `machine`, `chat_list`, `chat_read`, `chat_send`, `chat_create` (in a `project` that machine exposes) and `chat_wait` reach the chats of another of the owner's machines; there and here a chat of the other machine is `<chatId>@<machine>`, its messages say so and the call that replies names the machine, and hops and the replies owed (below) hold across machines. `chat_move` moves the chat itself there once its turn ends - its whole conversation, into a project that machine exposes - and here it stays, titled as moved; "Allow for this chat" adds `chat.send(<id>@<machine>)`, `chat.create(*@<machine>)`, `chat.move(<machine>)`.

## Background tasks (2026-10-23)

Owner, 2026-10-23: "ai background tasks that the ai can be notified of when they finish as well as be able to check on there status".

- `shell_run` and `build_run` with `background: true`, and `agent_run`, start a task and answer at once with its id (`bg-<n>`, the chat's counter); the turn goes on. A command's output goes to Output > AI as before.
- `background_status {id?}` lists the chat's tasks (state, title, time, exit code, the first line of how it ended), or one with its output's end; `background_wait {id?, seconds?}` waits for that task, or any running one, to end (120 s by default, 600 at most; a stop ends the wait); `background_stop {id}` stops one. They are the deferred group `background`.
- **Told when they end.** A running turn gets each ended task at its next step as a harness note (`background_ended`), not as the owner's message; a turn that would finish with an ended task not yet told goes on to read it. An idle chat starts a turn by itself whose message names the tasks that ended (the transcript heads it "Background tasks"); a paused or waiting chat hears them with its next turn.
- **Lifetime.** A task outlives the turn that started it; Stop on the chat stops its turn, not its tasks. Deleting a chat stops them. `chat.json` keeps the list (id, kind, title, state, times, exit code, summary); a task still running when the server stops is `lost` when it starts again, its process gone with the server.
- **In the UI.** The side panel's "Background tasks" section lists them - a spinner while running, how each ended, its time - with Stop on a running one and its output's end unfolding under it; the chat topic's `background.changed {tasks}` carries the list (`docs/10`).

## Chats waiting on each other (2026-11-11)

Owner, 2026-11-11: "a chat to suspend its self which is like finish but it does not require that the tasks be finished, if a agent opens a new chat or calls to another chat it should be able to optionally require the chat it called to respond before the called is allowed to finish [...] so we dont end up in a situation where the original chat does not get woken up. also any wait tool call should be able to be interrupted with a message." Three pieces, one promise: a chat that hands work to another and stops to wait is always woken.

**Suspending.** `suspend(reason)` (Agent mode, not deferred) ends the turn like `finish` but keeps the task list as it is: the turn's stop is `suspended`, the chat's state `suspended` with `stateReason` the model's reason ("Waiting for the Port Ring.h chat's reply"), kept in `chat.json` so a restart keeps it. A suspended chat costs nothing while it waits and goes on by itself - a turn as an idle chat starts one - when a message comes (the owner's, another chat's, a reply it required, IED's word that a chat it waits on ended without replying) or one of its background tasks ends. Its result says what will wake it: the replies it waits for, its running background tasks, else only the owner's message. Suspend does not end the turn when something already came for it (a message, an ended task not yet told): the result says so and the next step gives it to the model. It is refused (an error; the turn goes on):

- in a chat that owes a reply, unless it waits on something that was asked for after that reply was: a background task, or a reply it required after the newest one it owes (a helper it handed part of that work to). The rule is the "newest debt acts" order: in any set of chats that wait on each other, the one asked last cannot suspend, so they can never all sleep (a question back - see below - makes the asker's own debt the older one, so the asker may wait and the one asked must answer);
- in a chat that runs until stopped (`endless`), when nothing would wake it: there it is offered (it is not `m_EndsTurn`) only as the way to wait for helpers or background tasks instead of polling, never to stop.

A sub-agent's chat (`agent_run`) that suspends keeps its parent's task running; the task ends with the turn that ends it some other way.

**Required replies.** `chat_send` and `chat_create` take `require_reply: true`: the other chat then *owes* this one a reply (`owes [{chatId, title, sinceMs}]` on its summary, `awaits` the same list seen from this side; kept in the debtor's `chat.json`, the creditor's list rebuilt from them). Its message says so - "it requires your reply: chat_send it to c1 before you finish; finish refuses until you do". The debtor pays with its next `chat_send` to the creditor that does not itself require a reply; one that does is a question back, which leaves the debt and makes the creditor owe the answer. A reply is outside the chain's cut of 3 messages in a row and carries the hops of the request it answers, so a chain of helpers can always report back - and so the turn a reply wakes is as deep as its request: a chat that hands out work one helper at a time, woken by each one's reply, starts at most 3 before the owner speaks again, and `chat_create`'s description says so (2026-11-12: a lead chat found its fourth step's `chat_create` refused, the description having said only that the new chat might not answer back). While a chat owes a reply:

- `finish` is refused, every time, naming each chat it owes and how to reply (`owes_reply_on_finish`);
- `suspend` is refused as above (`owes_reply_on_suspend`);
- when its turn ends any other way, IED speaks for it, as a message from it to each creditor: an Ask or Plan turn's answer (it ends by answering) *is* the reply and pays the debt; a turn the owner stopped drops the debt ("stopped by its owner before it replied"); a pause, a harness error or a restart that leaves it waiting keeps the debt and tells the creditor so ("it still owes you the reply and goes on when its owner sends it a message"). Deleting the debtor tells its creditors; a deleted creditor's debts are dropped.

**Interrupting a wait.** A tool that waits on something that goes on without it - `chat_wait`, `background_wait` - ends as soon as a message comes for the running turn: the owner's (Enter while the turn runs; Ctrl+Enter queues for the next turn and interrupts nothing) or another chat's (a reply, a question). Its result says it stopped waiting, that what it waited on goes on, and how to wait again; the message follows at once (a local model's next step, Claude with the result). The composer says so while a wait runs ("Enter stops the wait and sends it"), and the running card shows "a message stops the wait".

**In the UI.** A suspended chat shows a clock on its tab and in the Chats list ("Suspended"), its reason in the tooltip, and a toast "\"Lead\" suspended: <reason>" where it is not shown; the turn's footer reads "Suspended". The side panel's "Replies" section lists the chats this one waits for and those it owes, each opening its chat.

`plugins/chat/code/aitools/ChatTools.cf` (`require_reply`, paying, `chat_wait`), `chats/Replies.cf` (the debts, the suspend rule, IED's word for a debtor), `run/RunTools.cf` (`suspend`, `finish`), `aitools/Background.cf` (`background_wait`); unit `server.ai.replies`, server checks `test_chat_replies.py`.

## What a chat has open (built, 2026-10-21)

**Chats another plugin runs** (`plugins/chat/code/chats/PluginChats`; the task board's queue, `docs/36`): server bindings that start a chat, write in one, stop its turn, follow it, and delete, archive or bring it back with what it belongs to (a task and its chat go together, `docs/36` "A task and its chat").

| Binding | Arguments | Answer |
|---|---|---|
| `chat.start` | `{wsId, title, text, section?, use?, model?, effort?, mode?, meta?, files?}` | `{chatId}`; `files` are the workspace's own, `{path, name?, mime}`, and stay where they are |
| `chat.message` | `{chatId, text, files?}` | `{started}`: it began a turn, or reaches the running one at its next step |
| `chat.stopTurn` | `{chatId}` | `{state}` |
| `chat.state` | `{chatId, answer?}` | `{state, running, reason?, stop?, background, queued}`, with `answer: true` the last turn's `model` and `answer` (its `finish` summary, else its last text); `deleted: true` once it is deleted or archived |
| `chat.delete`, `chat.archive`, `chat.unarchive`, `chat.restore` | `{chatId}` | as the methods of the same names (`docs/10`), with their events on `chats:<wsId>` (`chat.deleted`, `chat.archived`, `chat.restored`); a chat in a turn is refused (`conflict`), as one already so is (`not_found`) |
| `chat.set` | `{chatId, ...}`, `chat.set`'s | its summary, as the method (`docs/10`); a new model or effort is `chat.modelChanged` on `chats:<wsId>`, and a running turn takes it at its next step ("A new model mid-turn") |

Other plugins open things on a chat's behalf - the Browser plugin's pages an AI drives (`docs/27`), and later terminals and processes. A plugin says so through the chat plugin's server binding `chat.resource` (`{chatId, ref, title?, kind?, close?, open?}`; `open: false` takes it off): `ref` is the tab that shows it (`browser:pg-3`), `close` the UI command that closes the thing for good (`ied.browser.forceClose`). The list is what is open now, kept for the server run only (after a restart a plugin tells it again: the Browser plugin as soon as the chat is loaded); the chat's topic says when it changes (`resources.changed`) and the side panel lists it under "Open by this chat", each row opening its tab, so the owner can watch the AI work in the page. A tab is only a view: closing it leaves the thing to the AI (owner, 2026-10-26: "the tabs is just a view into what the ai is doing"). A row's menu (right click; a finger held on it on a phone) has Open and **Force close**, which runs the row's `close` command with `{ref}` - a plugin-to-plugin call through a command, so the chat plugin knows nothing of pages. The chat plugin's `chat.state` binding answers a deleted chat `{state: "deleted", running: false, deleted: true}`, so a plugin closes what it kept open for it.

## The AI's clipboard (built, 2026-10-21)

A chat copies text it has seen - lines of a file, of an earlier tool result, or text it gives - to a named clip with `clipboard_copy`, and pastes it into any later call by writing `{{clip:<name>}}` in a string of the call's arguments: a long block matched exactly as `fs_edit`'s `old`, a function moved to another file, an error message reused in a search, without the model typing it again (`docs/13` `clipboard`). The clips are the chat's own, kept in `chat.json`, and the side panel lists them under "Clipboard" (name, where it came from, its lines), each unfolding to its text, so the owner sees what a call pasted.

## Attachments and @-mentions

Drag-drop, paste and picker attachments (images/videos to vision-capable models; others become file references read on demand). `@` opens fuzzy suggestions: files and folders, symbols (`@#Name`), open documents, terminals, output sources, Error List, `@diff`, other chats; mentions become structured references resolved at call time.

**Design (2026-10-22), built.** What the owner puts in a message besides its words, and how the model gets it:

- **Mentions.** Typing `@` at a word's start in the composer (or its `@` button) opens a list above the text box that narrows
  as more is typed; Up/Down choose, Enter or Tab inserts, Esc closes. The list is the client's, from methods it already has: files
  (`fs.files`, open documents first) and their folders (`@src/`), symbols for `@#` (`lsp.workspaceSymbols`), terminals
  (`term.list`), output sources (`out.sources`), the workspace's other chats, and two fixed entries, `@problems` (the
  Error List) and `@diff` (the working tree's changes). Picking one writes `@<label>` into the text - `@src/ring.cf`,
  `@#Game::Ring::Push`, `@terminal:Build`, `@output:Git`, `@chat:Fix the build` - and the composer keeps it as a
  structured reference, `{kind, ref, label}` (`kind` one of `file`, `folder`, `symbol`, `terminal`, `output`,
  `problems`, `diff`, `chat`, `mcp`; `ref` the path, the symbol's place `path:line` (1-based, its label's name narrowing
  it; a bare name works too), the terminal or source id, the chat id, or an MCP server's name and a resource's URI
  separated by a space, `@mcp:<server>/<name>`, "MCP" above). A mention whose `@<label>` is no
  longer in the text when it is sent is dropped.
- **Attachments.** The paper clip (a file picker), a paste of files or an image, or files dropped on the composer. Each
  is uploaded at once (`PUT /api/upload`, `docs/10`) and shows as a chip above the text box - an image's picture, any
  other file's icon, name and size - with a button that takes it off. A workspace file dragged from the Solution
  Explorer is a mention of it, not an attachment.
- **The message** goes as `chat.send {..., mentions: [{kind, ref, label}], attachments: [{blobId, name}]}` (`docs/10`).
  The server copies each attachment out of its blob into the chat's `media/` folder (`.ied/local/chats/<chatId>/media/
  m<n>-<name>`, `n` the chat's counter and the name's last part with anything but letters, digits, `.`, `-` and `_`
  made `_`; at most 16 per message and 20 MiB each; an expired blob is refused with `not_found`), and the
  turn's user message keeps `attachments: [{name, path, mime, bytes}]` (the path workspace-relative) and `mentions`.
- **Resolved when the turn starts** - "at call time": the text the model gets for each mention is read when the turn's
  first request is built, not when it was typed, and appended to the user's message as one block per mention,
  `<mention label="@src/ring.cf" kind="file">...</mention>`. Most are what the read tool for them answers, so the model
  sees a mention as it would see that tool's result (`docs/13`):
  - a file: `fs_read` - the text the document store has (an open document's unsaved edits included), its first 400
    lines, and how to read on;
  - a folder: `fs_list`;
  - a symbol: `code_read_symbol`, its declaration with its doc comment;
  - `@problems`: `problems_list`, the workspace's Error List;
  - an output source: its last 200 lines (the new `IED::OutputTail`);
  - a terminal: its last 200 lines without escape sequences, from the terminal plugin's binding `terminal.text`
    (plugins compose through bindings, `AGENTS.md` rule 7);
  - `@diff`: each of the workspace's repositories' `git diff HEAD` and the files it does not track (IED's
    `.ied/local/` left out), at most 64 KiB, from the git plugin's binding `git.workingDiff`;
  - a chat: `chat_read` of its last 3 turns.
  A mention that cannot be read (a file deleted since, a chat gone) is a block that says why. The resolved message is
  the turn's stored user message, so a retry, a restart and the transcript show what the model saw; later steps of the
  turn do not read the mentions again.
- **Attachments in the request:** an image (PNG, JPEG, GIF, WebP, at most 4 MiB) goes to a model that takes images as an
  image part of the owner's own message (its text first), counted with a tool result's images among the newest 4 a
  request sends (`docs/13` "Images in tool results"); to a model that
  does not, and for any other file, the message names it - `[attached: .ied/local/chats/<id>/media/m12-notes.txt
  (notes.txt, 12 KB, text/plain); fs_read reads it]` - and the model reads it with `fs_read` when it needs it (the path
  names the file in the workspace's local state wherever that is, `docs/07`).
- **The transcript** shows a user message's mentions and attachments as chips under its text; an image chip shows the
  picture (the workspace's images route, `docs/10`), a file chip opens the file, a mention chip opens what it names.

New in the plugin API for it (`docs/26`): `IED::ReadBlob(id, contentType, bytes, problem)` (an upload's bytes) and
`IED::OutputTail(wsId, sourceId, text, problem)` (the text an output source keeps); new bindings: the terminal
plugin's `terminal.text` and the git plugin's `git.workingDiff`, which the chat's manifest consumes.

**As built.** Server: `plugins/chat/code/sent` (chat.send's mentions checked, attachments copied), `mentions` (each
mention read at turn start, `TurnRun::ResolveMessage`), `images` (`WriteUserWithImages`); a queued message keeps its
mentions and attachments in `chat.json`; `plugins/terminal/code/terminaltext`, `plugins/git/code/workingdiff`. Client:
`plugins/chat/ui/mentions.js` (the rows: `fs.files`, `lsp.workspaceSymbols` after `@#`, `term.list`, `out.sources`,
`chat.list`), `mentionlist.js` (the list), `attachbar.js` (uploads and their chips), `userchips.js` (the transcript's
chips). Tests: `server.ai.mentions`, `server.terminal.text`, `server.git.workingdiff`, `tools/server-checks/tests/
test_chat_mentions.py`, `frontend/tests/chatmentions.test.js`, the e2e scenario `chat_mentions_and_attachments`. A
queued message keeps what it names and carries through the queue row's Edit (`chat.unqueue` answers it whole; its files
go again by their media path) and Send it now (`chat.unqueue {start: true}` starts it on the server).

## As built (M4, first slice, 2026-10-21)

The runtime is the `ied.chat` plugin's server code (`plugins/chat/code/`, compiled into the server and written against `src/api/` like any plugin's, since P4 of `docs/26`; before, `src/ai/`); the plugin's UI module is its UI and its manifest declares its settings and the AI output source:

| Part | Files | Does |
|---|---|---|
| Wire | `wire/sse`, `wire/request`, `wire/completion`, `wire/dialect` | SSE events and comments; streaming requests (a POST, or a GET) over Bedrock `Net::`/`Http::`; a completion put together from chunks (reasoning fields, calls merged by id then index, usage and llama.cpp timings, errors in the stream, malformed chunks counted and skipped); `<think>` blocks split from content across chunks and calls written as text in six dialects |
| Step | `step` | one request under the watchdogs, text released with a held tail so a call's markup never shows as prose |
| Classification | `classify` | the stop taxonomy of `docs/12`, `announced_no_action` from the reply's last sentence |
| Models | `models`, `probe` | profiles (`ai.models`) and the default chain's candidates (`DefaultChain.ch`): a chat's model, then the chain; what a model's server says of itself |
| Permissions | `permissions` | `ai.permissions` rules and the chat's mode (`docs/11`) |
| Tools | `tools/` | the core toolset (`docs/13` "As built") |
| Prompts | `prompts` | the system message from `plugins/chat/prompts/` (base, style, mode, the workspace's `AGENTS.md`, a workspace summary) and the harness notes by name |
| Run | `run`, `runstream`, `runtools` | the loop of `docs/12` on a thread per turn |
| Chats | `chat`, `chatstore`, `service` | the model, persistence and `chat.*` (`docs/10` "Chats") |

**Settings** (declared by `plugins/chat/settings.schema.json`):

| Key | Tiers | Value |
|---|---|---|
| `ai.models` | app | `{<name>: {endpoint, model?, contextWindow?, maxOutput?, privacy?, vision?, keepThinking?, effort?: {low?, medium?, high?, xhigh?, max?}, apiKey?: {env}, watchdog?: {connectS, prefillBaseS, prefillRate, idleS, stepCapS}}}`: an OpenAI-compatible endpoint (`http://host:port/v1`, or `https://` - Bedrock's TLS, the certificate checked against the system's roots); `effort` the request fields each effort adds ("Model groups and roles"); `vision` says whether the images tool results show are sent to it (`docs/13` "Images in tool results"; left out, its server says: llama.cpp's `/props` `modalities.vision`); `keepThinking` (default true) sends a llama.cpp server the turn's earlier thinking with each step as `reasoning_content`, as its chat template expects - without it the template shows an empty think block for every earlier step and the model works its plan out again (measured in `tools/ai-evals/lang`, variant v10); a key is only ever named by its environment variable. Or `{provider: "claude-code", model?, pacing?: {ladder, target}, contextWindow?, watchdog?}`: Claude through the owner's Claude Code CLI on their subscription ("The Claude Code provider") |
| `ai.claude.command` | app | the Claude Code CLI's program and leading arguments; `[]`, the default: found (PATH, the native installer's, the Claude desktop app's) |
| `ai.claude.usageRefreshMinutes` | app | how often the plan's usage is asked while a `claude-code` profile is set up (10; 0: only when asked and after Claude turns) |
| `ai.claude.paceDays` | app | what a weekly window's pace counts: `week` (every day, the default) or `workweek` (the work days, in the server's local time zone; "The work week" under Pacing) |
| `ai.claude.workDays` | app | the work days `workweek` counts: `["mon", "tue", "wed", "thu", "fri"]` by default; none named, every day |
| `ai.defaultModel` | app, solution | the model a chat with none of its own runs on; empty: Claude's chain when Claude is set up (Opus stepping down while the plan runs ahead of pace, `ai.claude.stepDown`), else the first model |
| `ai.fallbackModel` | app, solution | behind the chain: empty, the first model that is not Claude's (behind a Claude chain); `none`; or a model |
| `ai.agents` | app | sub-agents: `{<name>: {model, description?, mode?, calls?, temperature?, effort?, fallback?}}` |
| `ai.claude.stepDown` | app | the Claude default steps down to lighter models as the plan runs ahead of pace (default on) |
| `ai.groups`, `ai.defaultGroup` | app | hidden, no longer used: kept so old settings files read; moved once into `ai.agents` and `ai.defaultModel` |
| `ai.permissions` | app | `{allow, confirm, deny}`: lists of `kind(pattern)` rules |
| `ai.maxSteps` | app, solution | model requests per turn before it pauses; 0, the default, is no limit |
| `ai.tools.loadAll` | app, solution | send every tool's definition with every request; off, the default, plugin tools and tool groups are listed by name and loaded on demand (`tool_search`, `docs/13`) |

**Persistence:** per chat under the workspace's `.ied/local/chats/<chatId>/` (its local state, `docs/07`: a solution's folder, a folder's app data, so chatting writes nothing into an opened folder; chats an older server left in a plain folder move there when it opens): `chat.json` (title, mode, permission, group, tasks, queued messages, the rules allowed for the chat, the files the AI changed), `turns.jsonl` (each finished turn with the messages the model was sent) and `running.json` (the turn in flight, written at every step and tool boundary). A `running.json` found at start is a turn a restart interrupted: it ends `interrupted`, a call it had running gets a result saying its effect is unknown, and the chat waits paused for the next message.

**Discovery and settings:** `ai.probe` asks a model's server what it serves (`docs/10`), and llama.cpp's `/props` whether it takes images (`vision`, its `modalities`); a turn asks each profile's server once per server run: a profile without `contextWindow` uses the slot context it reports, a profile without `vision` takes what the server says of images, and a llama.cpp server streams the prompt read so far (`docs/12` "Watchdogs"). Settings > AI (`docs/07` "The settings window as built"): **Models** lists the profiles with Test connection and a form to add or change one (written to the User tier; "Images tool results show" is `vision`: as its server says - left out -, send them, or never); **Model Groups** shows the groups (the default starred; New, Duplicate, Rename, Make default, Delete) and the roles table - an on/off toggle per role, a model, a temperature, an effort and fallbacks in order. An off role is grayed out and uses the primary.

**Not yet:** Ollama's `/api/show`, the scheduler with slots (privacy is built as a chat's three settings, "Three settings, each its own": a cloud model is left out of a turn's models; taint is not), the summary tier of compression (only the mechanical tier: old tool results trimmed, then whole earlier turns left out of the request), checkpoints and rewind, the trajectory files. Sub-agents and background tasks are built (2026-10-23, above); MCP is built (2026-10-26, "MCP" above) as the `ied.mcp` plugin.
