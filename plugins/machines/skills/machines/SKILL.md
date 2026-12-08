---
name: machines
description: Working across the owner's computers - every IED that follows the same config server and joined is a machine - with machine_list and machine_run - sending this workspace to another machine and running its build, tests or program there (another operating system, slower or faster hardware, a long build off this machine), or running commands in a project another machine exposes; reading what came back and fixing the code here.
keywords: [machine, machines, computer, laptop, desktop, remote, other computer, another machine, low-end hardware, performance, linux, windows, cross-platform, config server]
triggers:
  - "on my laptop"
  - "on the other computer"
  - "on another machine"
  - "on my linux machine"
  - "on slower hardware"
  - "on lower end hardware"
  - "on the desktop"
  - "send it to"
---

# Machines

The owner's machines are the IEDs that follow the same config server (Settings > Environment > Config Server) and joined
it (`machines.enabled`, Settings > Environment > Machines). Each one is named by its reader token. A machine is real
hardware with its own system, processor and memory - unlike a sandbox (Docker on this machine), it tells you how the
program behaves on that computer: its speed, its GPU, its drivers, its operating system as installed.

## Workflow

1. `machine_list` - which machines there are, which are online, what each is (system, cores, memory, IED build), the
   projects each exposes, and whether Claude runs there. This machine is marked "(this one)". A machine that is offline
   cannot take work: say so, do not retry in a loop. If this machine has not joined, say what the owner turns on.
2. `machine_run(machine, command)` - this workspace is sent to that machine first (git's tracked and untracked files
   that are not ignored; only what that machine lacks moves, so the second run is quick) and the command runs in that
   copy. The copy keeps what commands made there (a build folder), so incremental builds stay incremental.
   - Write the command for that machine's shell: `cmd` on Windows, `sh` elsewhere (`machine_list` says the system).
     `&&` chains in both.
   - Uncommitted edits are sent as they are: no commit or push is needed.
   - `cwd` is relative to the copy; `timeout_s` (default 1200, at most 1750) counts the send too.
3. `machine_run(machine, project, command)` - runs in a project that machine exposes (its own checkout, as it is there,
   possibly at another commit): for its own state, or a program that only lives there. Nothing is sent.
4. Read the result: its first line says what was sent and where the copy is; then the exit code, the time and the end of
   the output. Fix what failed here, in this workspace, and run again.

## When to use another machine

- "Does it work on Linux / Windows?" with a machine of that system: build and test there.
- Performance on weaker or stronger hardware: run the benchmark or the program there and compare the numbers with this
  machine's (say both, and the cores and memory of each).
- A long build or test run that would hold this machine: run it there.
- Not for files of this machine: the copy is the workspace alone; nothing else of this disk is sent.

## Notes

- Line endings are the files' as they are here: a script checked out with CRLF on Windows runs with CRLF on Linux. When
  a shell script fails with `$'\r': command not found`, say so (a `.gitattributes` with `*.sh text eol=lf` fixes it).
- A command that waits for input never gets any: its input is empty.
- The owner sees what ran in the IED log of the machine it ran on.
