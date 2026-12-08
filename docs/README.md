# IED planning docs

Planning for the implementing AI (and the owner). `IDEplan.md` at the repo root is the source of truth for intent; if a doc disagrees with the plan, the plan wins and the doc gets fixed. Frozen formats live in `shared/host-api/` (schemas); docs explain them.

## Reading order

1. `IDEplan.md` - the vision.
2. [08-user-stories](08-user-stories.md) - personas, core journeys J1-J14, stories by epic.
3. [09-feature-catalog](09-feature-catalog.md) - the full feature set (index + "surpass the predecessor" differentiators), then the area files in [features/](features/).
4. [18-roadmap](18-roadmap.md) - milestones M0-M11 and what can start before the compiler is ready.
5. The design docs below for whatever you are about to build.
6. [99-open-questions](99-open-questions.md) - decision record and what is still open.

## Design docs

| Doc | Contents |
|---|---|
| [01-architecture-overview](01-architecture-overview.md) | Server/client split, multi-workspace, server modules, plugin runtimes, storage |
| [02-plugin-architecture](02-plugin-architecture.md) | Four plugin runtimes, locations and trust, lifecycle, contribution points, bindings, permissions |
| [03-project-and-solution-model](03-project-and-solution-model.md) | Solution/project/federation files, folder and file modes, the `.ied/` folder |
| [04-ai-chat-design](04-ai-chat-design.md) | Providers, model groups and roles, scheduling/routing, privacy, Claude, context, skills, MCP, egress, persistence |
| [05-default-plugins](05-default-plugins.md) | The six built-in plugins and how they compose |
| [06-build-and-nuke-integration](06-build-and-nuke-integration.md) | Task model, `${var}` injection, output sources, problem matchers, tests, LSP/build sync, Nuke work items |
| [07-settings-and-theming](07-settings-and-theming.md) | Settings tiers and window, theme tokens (values in `frontend/css/theme.css`, checked on the M0 mocks), Visual Assist X + Grayscale syntax palettes, typography |
| [10-server-protocol](10-server-protocol.md) | WebSocket protocol v1: frames, topics, resume, backpressure, document editing, CLI pipe |
| [11-security-and-multi-client](11-security-and-multi-client.md) | Threat model, access defaults, trust layers, AI permissions, secrets, concurrency rules |
| [12-agent-runtime-and-reliability](12-agent-runtime-and-reliability.md) | Run state machine, loop, modes, **stall/stop protection**, tools execution, sub-agents, checkpoints, budgets |
| [13-ai-tool-catalog](13-ai-tool-catalog.md) | Every AI tool with shape, class, group; mode presets; result budgets |
| [14-system-prompt](14-system-prompt.md) | System message assembly and the shipped prompt texts (`plugins/chat/prompts/`) |
| [15-ui-shell-and-interaction](15-ui-shell-and-interaction.md) | Desktop/phone wireframes, docking, VS keymap, context menus, interaction rules |
| [16-profiler-and-trace-format](16-profiler-and-trace-format.md) | Profiler architecture and the ITP v1 trace protocol |
| [17-c4-readiness-and-cross-repo-work](17-c4-readiness-and-cross-repo-work.md) | What C4/Bedrock must provide, suspected C4 bugs, C4LSP/C4DAP/Nuke/C4 plugin/Bedrock/game-engine work items |
| [19-testing-strategy](19-testing-strategy.md) | Test layers, mock and fake-model servers, resume tests, screenshots, budgets, gates |
| [20-predecessor-parity-and-migration](20-predecessor-parity-and-migration.md) | Predecessor IDE parity floor, how IED surpasses each item, legacy-workspace importer |
| [21-distribution-and-bundled-services](21-distribution-and-bundled-services.md) | Install shape, on-disk layout, bundled vs detected components, SearXNG/tor packaging, first run |
| [22-gpu-debugger](22-gpu-debugger.md) | GPU debugger: PIX/RenderDoc/Nsight comparison, architecture, RenderDoc vs own (Flashbang) backend, views, capture flow, AI, phases |
| [23-nuke-build-system](23-nuke-build-system.md) | Nuke's design: TOML manifests, phases/steps/commands, the versioned toolchain store, the fix-and-continue loop; reference in `Nuke/README.md` |
| [24-language-servers](24-language-servers.md) | The LSP pool: profiles and selection, lifecycle (lazy, staged, restarts), document sync, position encodings, diagnostics, `lsp.*` methods and topics |
| [25-debug-adapters](25-debug-adapters.md) | The DAP pool: adapters from plugins, launch configurations, server-owned sessions with revision-checked controls, breakpoints per workspace, `dbg.*` / `bp.*` methods and topics |
| [26-plugin-packages-and-languages](26-plugin-packages-and-languages.md) | A plugin is a package (C4 code in the script host, configuration, a Python Nuke driver, browser UI, skills, prompts, tool calls); the plugin API; one plugin per language; builds native first, Nuke opt-in |
| [27-desktop-and-browser](27-desktop-and-browser.md) | The desktop app (`ied-desktop`, a C4 WebView2 window that starts the server) and the browser (`plugins/browser`): server-side pages in headless Edge over CDP, the Browser tab, the AI's browser tools |
| [28-developer-mode](28-developer-mode.md) | Developer mode: when IED runs from its source, a chat can fix the C4 compiler, Bedrock, Nuke or IED itself while it works (`ied:/` paths, always-asked writes, rebuild and gate tools) |
| [29-web-search-fetch-and-tor](29-web-search-fetch-and-tor.md) | Web search, web fetch and Tor as three plugins: SearXNG run by the server with its engines asked through Tor, new circuits when an exit is refused, `web_search` / `web_fetch`, HTML as Markdown in C4, Settings > Web |
| [30-owner-list-triage](30-owner-list-triage.md) | The owner's 37-item problem list, checked against the code: what was fixed, what was already fixed, what is left and why - with the evidence for each row |
| [31-nuke-packages](31-nuke-packages.md) | Nuke packages: versioned projects from git repositories (tags as versions, sub-packages, inferred dependencies, the lock), developing a package in place with the program that uses it, one writable copy, IED's read-only folders |
| [32-planning-board](32-planning-board.md) | The planning board (`plugins/board`): an infinite tiled, layered board to sketch software on; the AI's tools to see it, clean a sketch into a diagram, convert it to and from Mermaid, write the plan and build from it; how agents were evaluated on it and what that changed |
| [33-file-viewers](33-file-viewers.md) | File viewers (`plugins/filetypes`): pictures and game textures (DDS BC1-BC7, TGA, HDR), sound with its waveform, video, PDF, fonts and hex, wherever a file opens; the workspace's files over HTTP with byte ranges; a binary the text editor is asked for |
| [34-sandbox](34-sandbox.md) | Sandboxes (`plugins/sandbox`): the workspace's program built, tested and run on other operating systems and processors in Docker - a catalog of Linux distributions to download, QEMU-emulated arm64, riscv64 and more, committed definitions, a validation matrix, the Sandboxes window and the AI's `sandbox_*` tools |
| [35-config-server](35-config-server.md) | The config server: `ied-server --config-root` serving shared settings, client plugins and skills to every IED of the owner's over `/config/v1/` with tokens; server plugins that publish settings (`IED::Shared`); the client's mirror (the Shared tier, the shared plugin scope, shared skills); `deploy.py` |
| [37-machines](37-machines.md) | The owner's machines: every IED that follows one config server and joined is listed there with its card and the projects it exposes; calls relayed through the config server; `IED::Machines`; projects sent to another machine and commands run there (`machine_list`, `machine_run`); chats and Claude across machines; IED kept current on each |
| [36-task-board](36-task-board.md) | The task board (`plugins/taskboard`): tasks on columns with files, links, checklists and comments; the queue that has the AI do the ready ones in order, each on its own model; Review; the scratch pad; the AI's `ticket_*` tools |

## Doc conventions

- Numbered `NN-name.md`, one concern per doc; feature catalog areas in `features/NN-area.md`.
- Stable IDs: stories `US-<EPIC>-n`, journeys `J<n>`, features `F-<AREA>-n`, tools `T-<GROUP>-n`, C4-tree work items (`N1`, `L1`, `S1`, `P-1`). Never renumber; retire with a strike-through.
- ASCII only in new and touched docs (family convention).
- Decisions go into the owning doc and get a one-line record in `99-open-questions.md`.
- Update `WORK.md` when a doc materially changes what is next.
