# IED

IED is an IDE and AI workbench modeled on **Visual Studio** (not VS Code), with first-class **local and Claude AI**.
It is a **split server + web client**: a server written in C4 owns all state - plugins, language servers and
debuggers, AI chats and agents, builds, terminals - and the UI is a web app for any browser, desktop or phone, or the
`ied-desktop` app. Close the window and the server keeps working; reopen it anywhere and everything resumes.

This repository holds everything IED is built from:

| Part | What it is | Where |
|---|---|---|
| **IED** | The IDE: server, web client, desktop app, CLI, built-in plugins, the host API contracts | `src/`, `frontend/`, `desktop/`, `cli/`, `launcher/`, `plugins/`, `shared/` |
| **C4** | The language IED is written in: compiler, LSP, DAP, runtime, the Bedrock library, tests and language docs | [`C4/`](C4/) |
| **Nuke** | The build system and package manager for C4 (and C/C++) workspaces, with versioned C4 toolchains | [`Nuke/`](Nuke/README.md) |

Because the language and the build system live here, a compiler or build bug found while working on IED is fixed at
the source, rebuilt and tested here (see [`AGENTS.md`](AGENTS.md)).

## Install

### Prebuilt (Windows or Linux, from the owner's Gitea)

Released builds are published to the owner's self-hosted Gitea on the LAN, never to GitHub
([`docs/21`](docs/21-distribution-and-bundled-services.md) "Prebuilt releases"). Nothing needs to be installed first:

```powershell
irm <server>/api/packages/<owner>/generic/ied/latest/install.ps1 | iex          # Windows PowerShell
```

```sh
curl -fsSL <server>/api/packages/<owner>/generic/ied/latest/install.sh | sh     # Linux (glibc 2.36+: Debian 12, Ubuntu 24.04)
```

Windows installs into `%LOCALAPPDATA%\Programs\IED`, Linux into `~/.local/opt/ied`; both put `ied` and `nuke` on the
PATH and register the desktop app. Run the same command again (or `ied-update`) to update. Releases are made with
`python -I tools/dist/ied_release.py` from a checkout.

### From source in one command (Windows 10/11 x64)

```powershell
irm https://raw.githubusercontent.com/AlanBuechner/IED/main/install.ps1 | iex
```

[`install.ps1`](install.ps1) gets git when the machine has none (portable MinGit), clones into `%USERPROFILE%\IED`
(`IED_DIR` changes it, `IED_BRANCH` the branch), runs `setup.bat`, builds the C4 compiler and IED, and installs IED.
Expect about 10 minutes on a fast connection and 11 GB of disk, mostly LLVM and the build. Re-running it updates and
continues where it stopped.

### From source, step by step (Windows x64)

Prerequisite: git. `setup.bat` downloads everything else, pinned by SHA-256 in
[`tools/setup/deps.toml`](tools/setup/deps.toml): a private Python, LLVM, the MSVC runtime and Windows SDK (no Visual
Studio needed), the web libraries and the web search services. Nothing it installs (`vendor/`, `toolchains/`) is
committed.

```bat
git clone --recurse-submodules https://github.com/AlanBuechner/IED.git
cd IED
setup.bat                 :: everything the build needs; offers to put bin\ on PATH (or pass --add-to-path)
nuke build                :: the C4 compiler and tools, and the "dev" C4 toolchain
nuke install-ied          :: build the server, CLI and desktop app; install into %LOCALAPPDATA%\Programs\IED
```

Without `bin\` on the PATH, use `nuke.bat` in the checkout. After `nuke install-ied`, IED is in the Start menu
("IED"), and in a new terminal:

```bat
ied C:\path\to\project    :: open a folder in IED (or File > Open Folder in its window)
ied status                :: is the server running, and where
ied stop                  :: stop the server
```

An IED installed from a checkout can rebuild and relaunch itself from the checkout (Rebuild and relaunch in its
settings, [`docs/28`](docs/28-developer-mode.md)). Linux builds from source run in the builder container of
[`tools/linux/`](tools/linux/).

## Setting it up

- **AI models.** Settings > AI (Claude, Models, Defaults): Claude through the signed-in Claude Code CLI, and local models through any
  OpenAI-compatible server (llama.cpp, vLLM, LM Studio). See [`docs/04`](docs/04-ai-chat-design.md) and
  [`docs/12`](docs/12-agent-runtime-and-reliability.md).
- **Several machines.** Machines that follow the same config server share settings and can run work and chats on each
  other: [`docs/35`](docs/35-config-server.md) (the config server, deployable with
  [`docker/config-server/`](docker/config-server/)) and [`docs/37`](docs/37-machines.md).
- **A project of your own.** Any folder opens as a workspace. For a new C4 program:

  ```bat
  mkdir MyGame && cd MyGame
  nuke init                 :: nuke.toml, src/main.cf, .gitignore, AI skills in .ied/skills
  nuke build run            :: compile with the pinned toolchain and run
  ```

  `nuke init --ied` also writes IED solution files. Other languages (C/C++, Rust, Go, Python, C#, Java, Lua, web)
  come through the built-in plugins ([`plugins/README.md`](plugins/README.md)).

## Working on IED

```bat
nuke build                :: the C4 compiler and tools (refreshes the dev toolchain)
nuke gates                :: every C4 test suite
nuke test ied-server      :: the server's unit tests
nuke conformance          :: schema checks and the server checks against a real server
python -m unittest discover -s Nuke/tests    :: Nuke's tests
```

Read, in this order:

1. [`IDEplan.md`](IDEplan.md) - the vision (owner-maintained).
2. [`AGENTS.md`](AGENTS.md) - the working agreements and hard rules for anyone, human or AI.
3. [`docs/README.md`](docs/README.md) - the numbered design docs and their reading order.
4. [`WORK.md`](WORK.md) - current state, decisions and what is next.
5. For the language: [`C4/docs/README.md`](C4/docs/README.md), [`C4/AGENTS.md`](C4/AGENTS.md), [`C4/WORK.md`](C4/WORK.md).

## Repository map

```
IED/
+- IDEplan.md, AGENTS.md, WORK.md   vision, working agreements, living state
+- install.ps1           one-command install from source (Windows)
+- setup.bat             installs what is not committed (tools/setup/deps.toml pins it)
+- nuke.toml, nuke.bat, bin/        this repository as a Nuke workspace; the nuke launcher
+- IED.iedsln            IED's own solution file
+- src/                  the IED server (C4): workspaces, documents, tasks, language servers, the plugin API (src/api/)
+- frontend/             the web client (html/css/js): shell, docking, theme tokens, WS client
+- desktop/              ied-desktop: the web client in native windows (WebView2 on Windows, WebKitGTK on Linux)
+- cli/, launcher/       ied, the command line, and what it shares with the desktop app
+- plugins/              built-in plugins: languages (c4, cpp, rust, go, python, ...) and features (chat, editor, git,
|                        terminal, browser, board, taskboard, machines, profiler, gpu, sandbox, ...)
+- shared/               host-api/ (the contract: JSON Schemas, protocol, skill format) and ui-kit/ (shared web components)
+- C4/                   the C4 language: compiler, Bedrock, runtime, LSP, DAP, tests, docs
+- Nuke/                 the build system (Python, stdlib only) and its tests
+- docs/                 numbered design docs, features/ (the feature catalog)
+- design/               planning boards (.iedboard)
+- docker/               container definitions for services (the config server)
+- tests/                e2e: the web client in Playwright against the mock and the real server, desktop and phone
+- tools/                setup, install, dist (releases), linux builder, mock server, conformance, server checks,
|                        fake model and Claude servers, schema check, soak
+- third_party/          git submodules
+- .ied/                 IED's committed workspace folder: skills, task board (tasks/); .ied/local/ is per machine
+- vendor/, toolchains/, build/      made by setup and builds; gitignored
```

## Key conventions

- **The server owns all state**, even unsaved buffers; the browser is disposable and works at phone width.
- **The host stays generic**: languages and engines come through plugins, LSP, DAP and MCP, never special cases in `src/`.
- **Visual Studio parity**: menus, keymap, Error List, Output, debugger windows, toolbar tasks.
- **Builds are driven by Nuke** (or the build system a plugin configures), never reimplemented in the IDE.
- **`.ied/` is committed** (settings, skills, tasks); `.ied/local/` is per machine.
- **Theme**: dark, grayscale base, color only where it carries meaning, tokens only.
