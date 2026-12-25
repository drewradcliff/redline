# Design: a TypeScript edit-and-verify workload

**Status: proposal. Nothing here is built.** The prototype figures come from throwaway scripts on one Mac, not from Redline.

## Goal

Measure the local work that loads a machine when an agent changes code: checking types, running tests and building, around the Git operations Redline already times.

It will not show how much time agents save on a faster machine. Much of an agent's time is [spent waiting](research.md#what-agents-run) for a model or a person.

## The workload

One iteration, in a new worktree:

| # | Operation | What happens | How it is checked |
|---|---|---|---|
| 1 | `worktree_add` | As in the Git workload | As in the Git workload |
| 2 | `search` | Find the function to change | Exact output |
| 3 | `edit` | Change a type that other modules use | Files changed |
| 4 | `typecheck` | **Fails** | Exit status and exact list of errors |
| 5 | `edit` | Fix the types, leaving a logic bug | Files changed |
| 6 | `typecheck` | Passes | No output |
| 7 | `test_one` | One test file **fails** | Exact names of passing and failing tests |
| 8 | `edit` | Fix the bug | Files changed |
| 9 | `test_one` | Passes | As above |
| 10 | `test_related` | 60 test files pass | As above |
| 11 | `build` | Bundle the project | SHA-256 of the output |
| 12 | `diff` | As in the Git workload | The whole patch |
| 13 | `worktree_remove` | As in the Git workload | As in the Git workload |

The failures are deliberate: agents run failing checks, and a tool that wrongly passes must be caught. The number of edit-and-check rounds is a choice. Models ranged from under one to about six per task.

## Tools

| Tool | Version | Why |
|---|---|---|
| [TypeScript](https://devblogs.microsoft.com/typescript/announcing-typescript-7-0/) | 7.1.2 | One native program per platform |
| [Node.js](https://nodejs.org) | 24.24.0 | Long-term support release, with a built-in test runner that needs no packages |
| [esbuild](https://esbuild.github.io) | 0.28.2 | One native program per platform |

All three publish builds for macOS ARM64, Linux x86-64 and Linux ARM64. `make tools` would download them into `.toolchain` and check them against hashes stored in this repository, as `make setup` does for Blood. The `redline` program itself still never uses the network.

**Tools run with their default settings**, because that is how agents run them. TypeScript uses four checkers, and Node runs about one test file per CPU. The settings and CPU count go in the result.

## The project

Sizes come from the nine projects measured below. Each appears in a published agent benchmark that includes TypeScript.

| | Median of nine projects | Proposed fixture |
|---|---|---|
| Source files | 2,126 | 2,000 |
| Source lines | 290,000 | 290,000 |
| Test files | 391 | 400 |
| Imports per file | 5.1 | 5 |

A 250-file and an 8,000-file version would follow, because the projects range from 31 to 15,424 source files and no single size represents them.

<details><summary>The nine projects, measured 2026-12-24</summary>

| Project | Source files | Source lines | Test files | Imports per file |
|---|---|---|---|---|
| coder/code-server | 31 | 5,205 | 57 | 5.1 |
| tailwindlabs/tailwindcss | 200 | 45,039 | 130 | 3.7 |
| darkreader/darkreader | 228 | 25,639 | 45 | 3.9 |
| tutao/tutanota | 1,570 | 379,285 | 372 | 9.7 |
| element-hq/element-web | 2,126 | 289,913 | 1,274 | 6.4 |
| mui/material-ui | 3,660 | 203,022 | 391 | 3.6 |
| angular/angular | 3,764 | 531,125 | 2,096 | 3.5 |
| microsoft/vscode | 10,601 | 3,193,575 | 5,353 | 12.2 |
| ProtonMail/WebClients | 15,424 | 1,469,559 | 4,393 | 7.1 |

Counts cover `.ts`, `.tsx`, `.mts` and `.cts` files, without `.d.ts` files. Test files are recognized by name, so the split is approximate. The benchmarks are SWE-bench Pro, SWE-PolyBench and Multi-SWE-bench.

</details>

The generator stays in Blood, with a fixed seed and an expected commit ID, like the Git fixture.

## What the prototype showed

A generated project of 2,000 files and 161,000 lines, on an Apple M4 with 10 CPUs:

| Step | Wall time | CPU time | Peak memory, largest process |
|---|---|---|---|
| Type check | 0.15 s | 0.94 s | 270 MiB |
| Type check, single-threaded | 0.36 s | 0.59 s | 242 MiB |
| One test file | 0.16 s | 0.29 s | 115 MiB |
| 60 test files | 2.38 s | 22.22 s | 123 MiB |
| Bundle | 0.02 s | 0.14 s | 96 MiB |

These are single runs, except the default type check, which ran twice.

- **One agent can already fill the machine.** The 60 test files kept about nine CPUs busy, so a concurrent result will depend heavily on how much testing each agent does.
- **Exact checking is possible.** The type errors were identical in 12 default runs and with 1 or 8 checkers or one thread, and the bundle was identical in 3 runs. Not yet compared between platforms.
- **An iteration should take about 4 seconds**, so 20 take under two minutes.
- **Generated code is probably too easy to check.** TypeScript took about half as long per line as Microsoft reports for VS Code. That compares different machines, so it is only a hint.

## Changes to Redline

- `redline run --workload git|typescript`. Git stays the default until this one is validated.
- Operations belong to a workload instead of one fixed list. The new workload gets its own name and version; Git results stay comparable.
- `redline.exec` accepts an expected nonzero exit status, for the failing checks.
- `doctor` reports whether the tools are installed and match their hashes.

## Limits

- **One language.** In TraceLab's sessions, mostly Python, TypeScript tools hardly appear. TypeScript comes first because its tools are easy to pin and identical on every platform, not because agents use it most. A second language, probably Python, should follow before any claim about agents in general.
- **No package installation.** A new worktree has no `node_modules`, and installing can cost more than anything here. It should be the next step, using a real package manager offline.
- **Node's test runner, not Vitest or Jest**, which many projects use but which bring many packages to pin.
- **Synthetic code**, however carefully sized.

## Done when

1. Five runs on the same machine have medians within 5% of each other, on macOS and on Linux.
2. All three platforms produce the same type errors, test results and bundle.
3. Type-check time and memory per line are within a factor of 1.5 of a real project of similar size on the same machine. Otherwise the generator changes.
4. Every check has a test in which the tool lies and Redline notices.

## Decisions needed

1. **TypeScript first, then Python?** Recommended. Starting with Python fits the traces better, but Python and its packages are harder to pin identically on every platform.
2. **Leave package installation for a second step?** Recommended, because it keeps the first version small enough to validate.
3. **Default tool settings, not one thread each?** Recommended. It matches real use, but results then depend on how each tool scales with CPUs.
