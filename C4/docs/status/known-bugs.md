# Known bugs

Every open bug in the C4 compiler, runtime, Bedrock and tools. Add an entry when a bug is found;
delete it when the fix lands.

Next ID: **BUG-524**

## Rules for this file

- **One entry per bug.** If one root cause has several symptoms, list them in one entry.
- **IDs are permanent.** Take the "Next ID" above and bump it. Never renumber or reuse an ID, so
  commits, tests and code comments can refer to `BUG-012` safely.
- **Remove the entry when it is fixed**, in the same change as the fix. The fix must come with a test
  that would have caught it (see [../tools/05-test-suites.md](../tools/05-test-suites.md)). Also remove
  the matching "Current implementation" note on the feature's page. The commit message keeps the history.
- **Pre-existing is not a reason to keep a bug.** Per `AGENTS.md`, every known bug gets fixed.
- **Status** is `Open` (confirmed by a repro or by reading the code) or `Needs re-test` (reported
  earlier, may already be fixed; re-test, then fix or delete).
- **Severity:**
  - **High** - miscompiles, memory unsafety, compiler crash, or valid programs that cannot be written.
  - **Medium** - wrong behavior with a workaround, valid code rejected, a language rule not enforced.
  - **Low** - diagnostics quality, performance, tooling polish.
- Design questions that are not bugs go to [roadmap.md](roadmap.md). Unbuilt features go to the
  roadmap backlog, not here.

### Entry template

```text
### BUG-NNN Short title
- **Area:** Parser | Model | HIR | Codegen | Preprocessor | Runtime | Bedrock | Tools | Diagnostics | Tests
- **Severity:** High | Medium | Low
- **Status:** Open | Needs re-test
- **Found:** YYYY-MM-DD
- **Symptom:** what goes wrong, from the user's point of view
- **Repro:** smallest program or command (optional)
- **Where:** files / functions involved
- **Notes:** fix direction, related bugs, constraints (optional)
```

---

## Index

| ID | Title | Area | Severity |
|---|---|---|---|
| BUG-509 | The compiler crashed now and then splitting a whole-program module for code generation | Codegen | High |
| BUG-511 | A script's allow-list refuses an include a build of the same module accepts (a dependency's dependency) | Runtime | Medium |
| BUG-517 | A program hangs when worker threads `new` and `delete` many small heap objects as collections run | Runtime | High |
| BUG-518 | The dev compiler built 2026-12-05 16:52 UTC crashes in instruction selection on every Claymore program | Codegen | High |
| BUG-520 | `Reflection::Type::FindField`/`FindMethod` miss specific members of a large class that full iteration still finds | Runtime | Medium |
| BUG-521 | `search_text` names the files it skipped for size under a `%B%/` prefix that is not a folder | Tools | Low |
| BUG-523 | `MemoryGC/Bug491ExitDuringCollection` at `-O2` fails now and then: a child exits 0x80000001 | Runtime | Medium |

---

## Parser, lexer and preprocessor

## Model, templates and semantics

## Codegen

### BUG-518 The dev compiler built 2026-12-05 16:52 UTC crashes in instruction selection on every Claymore program
- **Area:** Codegen
- **Severity:** High
- **Status:** Open
- **Found:** 2026-12-05
- **Symptom:** `nuke build LSEditor` (LS) and `nuke test PhysicsEditor` (Claymore) fail at once in Phase 3 with exit code
  0xC0000005 and nothing on the compiler's output; the build server dies the same way ("did not answer; compiling
  one-shot"). Windows' log has the same fault every time: `C4.exe+0x225c21`, which `llvm-symbolizer --relative-address`
  names `llvm::SmallVectorImpl<llvm::SDValue>::append<llvm::SDUse *>` - SelectionDAG building a node's operand list. The
  same sources (LS's editor, 83 projects) compile and link with the compiler it replaced, kept beside it as
  `toolchains/c4/dev/C4.exe.1796489563066.old`.
- **Repro:** in C:/GameDev/LS, `nuke build LSEditor` with the dev toolchain of commit f239b77b3c built 2026-12-05T16:52:43Z.
- **Where:** the working tree it was built from had uncommitted changes in `C4Lib/src/Compiler/StackMaps.cpp` (BUG-512:
  `ReturnsSplitVector` in `StaysLeaf`) and `ToolProcessWindows.cpp`; a crash in DAG operand building fits a statepoint
  lowered with operands it cannot take - the StackMaps change is the first suspect.
- **Notes:** reproduce with `--emit-llvm` of one module, then `llc` on it; check the statepoints the new `StaysLeaf` lets
  through against the old compiler's. Until it is fixed, a program builds with the old compiler run with nuke's own arguments
  (`nuke build --verbose` prints them).
  2026-12-05 (T-40's chat): every `nuke build` and `nuke test` in LS failed this way, IED's Run included, so the dev
  toolchain's `C4.exe` is now the previous compiler again (a copy of `C4.exe.1796489563066.old`); the crashing one is kept
  as `toolchains/c4/dev/C4.exe.bug518-crashes` to reproduce with. The next dev build from `C4/` replaces `C4.exe`.

## Interop, runtime and Bedrock

### BUG-523 `MemoryGC/Bug491ExitDuringCollection` at `-O2` fails now and then: a child exits 0x80000001
- **Area:** Runtime
- **Severity:** Medium
- **Status:** Open
- **Found:** 2026-12-06
- **Symptom:** `nuke gates`' step `isolated-O2` failed once with `MemoryGC/Bug491ExitDuringCollection  run exit 1: child 26:
  exit 2147483649` (0x80000001, `STATUS_GUARD_PAGE_VIOLATION`): one of the test's children ended by an exception instead
  of its exit code while the program exited during a collection. The same gates passed it twice that day, and the test
  alone (`assets/IsolatedTest/RunTests.ps1 -Filter Bug491ExitDuringCollection -O2`) passed four runs in a row after it.
  The machine was loaded at the time (another workspace's `-O3` builds of Claymore's client and editor).
- **Repro:** run the test alone in a loop under load until a child fails; none yet on demand.
- **Where:** BUG-491's exit-during-collection path (the GC's exit handling, `C4Runtime/GC`), the test in
  `assets/IsolatedTest/MemoryGC/Bug491ExitDuringCollection`.
- **Notes:** a guard-page violation fits a thread touching a stack guard page (another thread's, or its own grown stack)
  while the collector still scans it as the process exits. Found by T-75's chat while gating BUG-522's fix (process
  start), which this test does not reach: its children start normally.

### BUG-520 `Reflection::Type::FindField`/`FindMethod` miss specific members of a large class that full iteration still finds
- **Area:** Runtime
- **Severity:** Medium
- **Status:** Open
- **Found:** 2026-12-06
- **Symptom:** in Claymore's `Editor` package, adding two `Core::Array<NewKindRow>` fields (`m_SceneNewKinds`, `m_UiNewKinds`)
  and one `bool` method (`HasUiNewKinds`) to `Claymore::Editor::ContentBrowser` (already ~73 fields, ~127 methods) made
  `Template`'s `Binder::BindMember` (`@Template/src/Template/Expr/Binder.cf`) report `"Claymore::Editor::ContentBrowser has
  no field or method 'sceneNewKinds'"` (and the same for `uiNewKinds`, `HasUiNewKinds`) for every test that loads
  `Editor.html`, even though a `[test]` that walked `Reflection::FindType("Claymore::Editor::ContentBrowser")` with a
  range-for over its fields and `.Methods()` printed all three names right there in the list - so the type *is*
  registered with them; `Reflection::Field Type::FindField(const char*)` and `Reflection::Method Type::FindMethod(const
  char*)` (the by-name lookups `Template::FindFieldOf`/`FindMethodOf` use, @Template/src/Template/Expr/Binder.cf:53-67)
  just do not find them by name. Renaming the three members (`m_SceneKinds`, `m_UiKinds`, `HasUiKinds` - nothing else
  changed) made every lookup of them succeed at once. Looks like a collision in whatever index `FindField`/`FindMethod`
  build (a name hash, most likely) on a type with this many members, not anything about these names being new.
- **Repro:** not reduced to a small program yet. In Claymore (`C:/GameDev/Claymore`), add the three members above (exact
  names) to `ContentBrowser` (`src/Editor/src/Editor/Content/ContentBrowser.ch`) and reference `browser.sceneNewKinds`
  from `Editor.html`; `nuke test Editor` and any headless test that opens the content browser's menu fails to bind it.
  A reduction to try: a C4Testing case that makes a class reflect ~70 fields and ~130 methods (same mix of plain types
  and one generic `Core::Array<T>` repeated several times, matching `ContentBrowser`), adds a couple more past that, and
  calls `FindField`/`FindMethod` by their exact names.
- **Where:** `Reflection::Type::FindField` / `FindMethod` (Bedrock wrapper) and whatever native registry lookup they call
  (C4Runtime's `reflect_type`/`ReflectRuntimeC.c` per docs/runtime/02-reflection.md) - a hash table sized or probed wrong
  for a type with many members is the leading suspect, not file/method position (the two failing fields sit at indices
  10-11 of ~73, not the end).
- **Notes:** found in LS (T-86, the content browser's New submenu) while adding grouped New-item fields to
  `ContentBrowser`; worked around there by using the renamed members instead of chasing this further. Needs someone who
  can read `ReflectRuntimeC.c`'s field/method lookup to confirm whether it is a hash collision and fix it; until then,
  a member whose name a template cannot find should be suspected and tried under another name before anything else.

### BUG-517 A program hangs when worker threads `new` and `delete` many small heap objects as collections run
- **Area:** Runtime
- **Severity:** High
- **Status:** Open
- **Found:** 2026-12-04
- **Symptom:** LS's client (Claymore: 15 job workers bake the scene's `.cmesh` meshes as it loads) froze at load in about one
  run of three once each bake made a heap object per flat patch (`new TopologyPatch()`, a class holding Bedrock `Array`s and a
  `HashMap`, every one `delete`d by its owner's `[operator("delete")]` when the bake ends). IED's profiler (capture
  w2:492e843d06278128) shows a collection at 1714 ms pausing 17.7 ms, every worker just out of `BuildRenderMesh` (in that
  code), then no event on any thread again; markers on stderr showed 8-10 workers inside the loop that does the `new` at once;
  the frozen process used one core for 10 minutes (590 s of CPU in 600 s). The same bake with the patches held by value in
  one `Core::Array<TopologyPatch>` - no `new`, no `delete` - ran 8 times of 8, the bake turned off 5 of 5. Claymore's
  Modeling tests froze the same way (`claymore.tabs.a_double_click_on_a_cmesh_opens_its_tab`, 50 minutes).
- **Repro:** not reduced. Claymore with T-31's `Geometry/RenderTopology` holding `TopologyPass::m_Patches` as
  `Core::Array<TopologyPatch*>` (`GrowFrom`: `new TopologyPatch()`; the pass's `[operator("delete")]`: `delete` each), LS's
  `LSClient --frames 240` a few times. A reduction to try: 16 threads each looping `new T()` (T holding Arrays and a HashMap)
  into an Array, then `delete` each, with more than 16 MiB live so cycles run concurrently.
- **Where:** unconfirmed - no stack of the stuck threads was taken (no debugger on the machine). Candidates: `GC/GCThreads.c`
  `stop` (it resumes and retries a thread `inAllocator` or `noStop` forever, holding the collector's lock), the concurrent
  cycle's final stop (`GC/GCConcurrent.c`), an explicit `delete` racing the marking of the object it frees (`GC/GCFinalize.c`).
- **Notes:** one core busy and the rest idle fits a collector spinning in `stop` on a thread that waits for the collector's
  lock. First step: the reduction above as a C4Testing MemoryGC case under `C4_GC_VERIFY=1`, the threads' stacks when it hangs.

### BUG-511 A script's allow-list refuses an include a build of the same module accepts (a dependency's dependency)
- **Area:** Runtime
- **Severity:** Medium
- **Status:** Open - for the owner: which way to make them agree is a design choice (Notes)
- **Found:** 2026-11-28
- **Symptom:** a module that includes a header of a project it depends on only through another dependency builds with
  `nuke build` / `nuke test`, but compiled as a script with `onlyAllowed` (an editor's script host handing each package its
  manifest's `[dependencies]`, Claymore D-238) it fails: `a script may not include 'Console/SwitchWords.ch': it is not on the
  allow-list`. docs/runtime/04 section 4.5 promises the opposite - "the error the same include gives in a build" - and the
  language lets a project include files of the projects it depends on "directly or not" (docs/language/15 rule 3.3). Seen
  twice in Claymore on 2026-11-27/28: `PhysicsEditor` including `Console/SwitchWords.ch` (Console reached through Editor),
  `AnimeRendering` including `Assets/AssetRef.ch`; both passed every build and test and failed only when an editor opened
  AnimeShowcase, so nothing before a manual run catches it.
- **Repro:** a host with projects A -> B -> C; a script whose allow-list is [A, B] with `onlyAllowed` includes a file of C.
  `C4 --projects` building a module of the same dependencies accepts the include.
- **Where:** `C4Lib/src/Script/ScriptCompiler.cpp` `IncludeAllowed` ("a file whose project is named on the list"), against
  `Compiler/Projects` / `SourceManager::ResolveInclude` (rule 3.3) and `Script/ScriptReach` (which already reaches the
  list's projects and what they depend on).
- **Notes:** two ways to make them agree. (a) The script compiler follows the language: a file of any project the list's
  projects reach is allowed (`IncludeAllowed` asks `ScriptReach`'s reached projects) - consistent, but nothing then checks
  Claymore's rule that a module names every package it uses (its AGENTS.md). (b) The language narrows rule 3.3 to direct
  dependencies for files a module includes itself (still resolving a dependency's own includes through its dependencies) -
  builds then catch a missing manifest entry, but every project that leans on a dependency's dependency must name it. Either
  needs a C4Testing case (`Script.Compiler` or `Projects`) with A -> B -> C.

### BUG-509 The compiler crashed now and then splitting a whole-program module for code generation
- **Area:** Codegen
- **Severity:** High
- **Status:** Open - for the owner: the evidence (2026-11-25, below) points at the machine, not the code
- **Found:** 2026-11-24
- **Symptom:** `nuke gates`' step `script-debug-O2` (ScriptTest `Templates`' host, `--script-host -O2 -g`) failed once
  with `internal compiler error: exception 0xc0000005`. Symbolized (the compiler of HEAD c5af6cb8 with X's -O0
  stack-map change, whose code runs only after this point): `llvm::Value::~Value` <- `llvm::Function::~Function` <-
  `Module` function list `erase` <- `llvm::Module::~Module` <- the `Expected<unique_ptr<Module>>` of
  `BuildShare` (`Compiler/ModulePartitions.cpp:397`, the end of a split thread's share) <- `SplitModuleToBitcode`'s
  worker thread. 42 rebuilds of the same host right after (30 with stack maps, 6 with, 6 without) did not crash.
- **Repro:** none yet: `C4.exe <ScriptTest Templates host> -o host.exe --script-host -O2 -g` in a loop, maybe under load.
- **Where:** `C4Lib/src/Compiler/ModulePartitions.cpp` `BuildShare`: each thread reads its own lazy copy of the module's
  bitcode into an `LLVMContext` of its own, makes partitions from it, and destroys the copy - a value still used (by
  metadata, a value handle or another module's value) when its function is deleted would crash there.
- **Notes:** recorded by X; not reproduced, so not fixed. A race in the split (shared state between the threads' copies)
  or a partition module outliving what it refers to are the first suspects. Likely seen again 2026-11-25 (not symbolized, so
  not certainly the same): `nuke test` in LS (the dev compiler built 05:38 UTC from b8c33ea708, modified; NUKE_JOBS=4 at low
  priority) crashed compiling the ClaymoreScriptHost test harness with `exception 0xc0000005 at C4.exe+0x16b0efd`; its sources
  unchanged, `nuke test ClaymoreScriptHost` right after compiled it and its 16 tests passed. Perhaps related, seen by X
  2026-11-25 (the compiler of c5af6cb8 with X's change; `nuke test` in Claymore under a full machine): compiling WindEditor's
  test harness crashed in `llvm::ValueEnumerator::enumerateMetadataImpl` <- `ValueEnumerator` <- `WriteBitcodeToFile` <-
  `ModuleBitcode` <- `PartitionBitcode` <- `WriteCachedObjects`' `ParallelFor` worker (`ObjectEmission.cpp:446`) - again a
  thread's own copy of a split module, again no stack-map code in the path; the next run compiled it (all 84 harnesses
  passed). The change since X's clean runs is f6b4f6af.
  The machine is a suspect too: Windows logged a fatal hardware error (WHEA-Logger, 2026-11-22) and four unexpected
  shutdowns (Kernel-Power 41: 11-22 twice, 11-24 at 22:09 and 23:26), and since the last one every Edge and WebView2 start
  dies with 0xc000001d at the same offset of msedge_elf.dll, whose bytes there are an ordinary `js`.
  Seen again 2026-11-28 (the dev compiler of 90cf7fd721, modified, built 15:56 UTC; not symbolized): the first `nuke test Editor`
  in a fresh git worktree of Claymore crashed compiling the Editor test harness at `C4.exe+0x1f1d0c3` (<- `+0x1f1c8e1` <-
  `+0x1f19b27` <- `+0x8397dd`); the same sources compiled cleanly seven times after, a cold cache included. And again the same
  day, another exception: the root `nuke test` in a fresh git worktree of Claymore (at d7162fbb, other compiles
  and GPU tests running on the machine) died compiling the Sculpting test harness with `internal compiler error: exception
  0xc0000094` (an integer division by zero) at `C4.exe+0x1b3d801` (<- `+0x1b3c986` <- `+0x3fa2cf` <- `+0x298717`); `nuke test
  Sculpting` in the same worktree a few minutes later (Sculpting's sources unchanged) compiled it and its 28 tests passed.
- **Investigated 2026-11-25 (chat AA; scripts and logs in `.ied/local/aa/`):**
  - *Not reproduced, on three paths.* A copy of the dev compiler (842ffb8d): the Templates host `--script-host -O2 -g`
    whole-program (BuildShare) 30 times alone and 20 times with three more compiles beside it; incremental
    (PartitionBitcode on the output's threads) 200 alone and 100 with three beside; Claymore's WindEditor harness as Nuke
    compiles it 15 alone and 10 with two beside - 0 failures in 755 compiles, and every run kept the same objects (65, 7,
    260: identical code each time). The compiler built for Linux in Docker (the tree at 14:50): the same host 30 + 20x4
    whole-program and 30 + 20x4 incremental, 0 failures. C4Testing's Compiler.* under ThreadSanitizer (154 cases, among
    them ModulePartitions' split on 3 and 8 threads and ObjectCache's parallel WriteCachedObjects): no report.
  - *Code read.* BuildShare's threads share nothing writable: each reads the same const bitcode string into an
    LLVMContext of its own and writes its own slots of `out`. Each partition PartitionBitcode writes owns its context
    (`PartitionEmitter::m_Context`); the keyed modules (reflection image, host table) are built from data in a context of
    their own.
  - *The machine.* Kernel bugchecks 0x1A MEMORY_MANAGEMENT five times (11-15 0x61948, 11-17 0x41790, 11-22 0x41792, 11-24
    22:09 0x41790, 11-24 23:26 0x5100) and 0x133 once (11-22): corrupted page tables and PFN lists in the kernel, which no
    user program can cause. The fatal WHEA record (WHEA-Logger 1, 11-22 17:09 UTC) is an NMI (notify type
    5BAD89FF-B7E6-42C9-814A-CF2485D6E98A) with a processor-generic section of unknown error type on an AMD family 19h
    model 61h (Ryzen 7 7800X3D) and an NMI section with port 61h = 0x2C (no parity or I/O-check bit: the firmware did not
    name the source). 11-25 00:35: Memory-Diagnostic-Task-Handler 1001, "Windows removed bad memory regions from this PC".
    C4LSP.exe died with 0xc000001d (illegal instruction) twice at different offsets (11-24 21:35, 21:46) among ten access
    violations from 20:56 to 22:01, just before the 22:09 bugcheck; Edge and WebView2 (139 reports since 11-24 23:38) fault
    at msedge_elf.dll+0x133cac, a `js` that is the same in the file and in its mapped image (both installed copies, same
    SHA-256): not a bad page of the file - the processor, or code written there at run time. BUG-435 (closed) was seen on
    11-15, the day of the first bugcheck. Board: Gigabyte B650 GAMING X AX, BIOS F31 (2024-08-13); memory 2x G.Skill
    F5-6400J3239G32G at 4800 MT/s, 1.10 V (JEDEC, not EXPO). C:\Windows\MEMORY.DMP (11-24 23:26) needs an administrator.
  - *For the owner:* MemTest86 from USB (4 passes, both DIMMs, then each alone) or Windows Memory Diagnostic set to
    Extended; the latest BIOS for the board (F31 is old: newer AGESA and microcode), optimized defaults, no PBO/Curve
    Optimizer offset or EXPO while testing; HWiNFO64 during a long build for CPU temperature (the 7800X3D's limit is 89 C),
    SoC voltage and WHEA errors; a per-core CPU test (OCCT, or Core Cycler with Prime95/y-cruncher), since an illegal
    instruction on valid code is typical of one unstable core; WinDbg `!analyze -v` on MEMORY.DMP; then `sfc /scannow`.
    Close this entry if the crashes stop on sound hardware; reopen the code side only with a crash that repeats there.

## Tools

### BUG-521 `search_text` names the files it skipped for size under a `%B%/` prefix that is not a folder
- **Area:** Tools (the AI file tools)
- **Severity:** Low - it misleads an agent about the repository's layout
- **Status:** Open - the string is not in the current source, so the running build is the first suspect (Notes)
- **Symptom:** in the Claymore workspace, a `search_text` that matches nothing but skips large files answers, every time:
  `no matches in the files searched; 43 files were not searched, over 4 MB: %B%/Projects/References/Game/Content/Refs/
  GlassSmoke/Textures/brass_candleholders_01_Color.png, ...`. The rest of the line is a real workspace-relative path; only
  the `%B%/` prefix is invented. `search_text` with one of those files as `path` names it plainly (`no matches ... 1 file was
  not searched, over 4 MB: Projects/References/...`), so it is the scope's *shown* prefix, not the file's own path. An agent
  reading it can only conclude the repository has a folder named `%B%`, or that a variable went unexpanded, and may go
  looking for one.
- **Repro:** `search_text({"pattern": "zzqq nothing matches this pattern qqzz", "glob": "**/*.png"})` in Claymore (its sample
  content holds reference PNGs over 4 MB).
- **Where:** `plugins/chat/code/aitools/Work.cf` - `RunSearch` builds each skipped name as `shown + large`, where `shown` is
  `ShownOf(call, scope)`, and for the call's own root that is `call.m_RootShown`. Neither HEAD nor the working tree of this
  repository contains the bytes `%B%` (`git log -S` over `--all` finds it only in two screenshot PNGs), and neither does the
  installed `ied-server.exe` nor anything under `%LOCALAPPDATA%/Programs/IED`, so no current source prints it - the build
  answering is older than this file (it predates `RepositoryScopeOf`, which names those paths from the given path instead).
- **Notes:** reproduce on a build from before the tree's current `Work.cf` and fix `ShownOf`/`m_RootShown` there; if it cannot
  be reproduced on any build, look for whatever shortens a shown root between the tool and the model. Until then the tool's
  answer should say the root by a path the file tools accept, so a reader can pass it back.

