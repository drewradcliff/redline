# Design: a TypeScript edit-and-verify workload

**Status: approved. Built so far: step IDs, pinned tools, calibration, the project generator, and [all thirteen steps](#the-edit), which are experimental until they are validated. [Validation has started](validation.md) and is incomplete.** The calibration requirements were approved in two parts, [complexity and total resources](#two-separate-requirements), with their limits unchanged. Figures marked *prototype* come from throwaway scripts on one Apple M4 with 10 CPUs, not from Redline.

## Decisions

| Question | Decision |
|---|---|
| Language | TypeScript first. Python follows, before any claim about agents in general |
| Package installation | Milestone 2.2, before concurrent agents |
| Tool parallelism | Each tool's defaults. A bounded profile comes later and is [designed for now](#parallelism) |
| Step names | Every step has a [stable ID](#steps), separate from its category |
| Fixture realism | [Calibrated](#calibration) against a pinned real project, on complexity **and** on total CPU time and memory |
| Repeatability | A [defined limit](#repeatability) of 5% over five runs |

## What it measures

The local work that loads a machine when an agent changes code: checking types, running tests and building, around the Git operations Redline already times.

**It measures peak computational throughput, not agent activity.** Steps run back to back. A real agent [waits much of the time](research.md#what-agents-run) for a model or a person, and its machine is idle meanwhile. So:

- Results carry `activity: "continuous"`. Milestone 3 adds a separate activity profile with idle periods, and the two are never merged or compared.
- A future concurrent result from this workload may say "8 continuously working agents", never just "8 agents".
- A machine could support many more real agents than continuous ones. By how much is a question for the activity profile.

## Steps

One iteration, in a new worktree:

| # | Step ID | Category | What happens | How it is checked |
|---|---|---|---|---|
| 1 | `create-worktree` | `worktree_add` | As in the Git workload | As in the Git workload |
| 2 | `find-code` | `search` | Find the function to change | Exact output |
| 3 | `change-type` | `edit` | Change a type other modules use | File changed |
| 4 | `typecheck-broken` | `typecheck` | **Fails** | Exit status and exact errors |
| 5 | `fix-type` | `edit` | Fix the type, leaving a logic bug | File changed |
| 6 | `typecheck-fixed` | `typecheck` | Passes | Exit status and no output |
| 7 | `test-one-broken` | `test` | One test file **fails** | Exact passing and failing tests |
| 8 | `fix-logic` | `edit` | Fix the bug | File changed |
| 9 | `test-one-fixed` | `test` | Passes | As above |
| 10 | `test-related` | `test` | [60 test files](#which-tests-are-related) pass | As above |
| 11 | `build` | `build` | Bundle the project | SHA-256 of the output |
| 12 | `review-diff` | `diff` | As in the Git workload | The whole patch |
| 13 | `remove-worktree` | `worktree_remove` | As in the Git workload | As in the Git workload |

Rules for step IDs:

- An ID is unique within a workload. Samples and summaries are kept per ID, so failing and passing type checks are never pooled.
- An ID never changes meaning and is never reused. Changing what a step does needs a new ID and a new workload version.
- The category only groups steps for reading. No statistic pools steps by category.

This changes the result format, so the schema becomes `redline.result/2`, with `step` and `category` instead of `operation`. The Git workload's IDs are its present operation names. What it times does not change, so its version stays at 1.

### The edit

`src/typescript.blood`. The agent changes `costOfImportedAlbum` in `src/shared/album/imported-album.ts`, which the generator makes.

| Step | Change | Effect |
|---|---|---|
| `change-type` | Adds a required parameter, `tagWeight: number`, and multiplies the number of tags by it | 17 errors in 15 files, all TS2554: `Expected 3 arguments, but got 2.` or `1.` |
| `fix-type` | Makes it optional: `tagWeight = 0` | No errors. But existing calls now ignore tags |
| `fix-logic` | `tagWeight = 1` | Existing calls give their old results |

- **Why this module:** 22 source files import it, 18 of them as a value, and 5 test files import it too. 297 of the 401 test files load it when they run, enough for the comparisons with 1 to 60 test files. *It was chosen in the first generated project,* where only two other modules with a test of their own and 6 to 40 importers reached 60 test files. That is no longer so, and the choice was not made again. The 400-file run goes [beyond the related tests](#which-tests-are-related).
- **The logic defect is real.** The module's own test has 30 cases, and 3 of them fail after `fix-type`. `make check-typescript` also shows this without Redline.
- **The 17 errors are stored in the source,** and the output must match them byte for byte. With the first generated project, three runs with the default four checkers and one with `--singleThreaded` printed the same.
- **The search must print 32 exact lines,** worked out from the generated files without Git.

After each edit the file must hold exactly the expected text, and Git must report no other change. After the last iteration the repository and the packages must still have their IDs.

### Test outcomes

Node.js prints its report as TAP, and `src/tap.blood` accepts only the exact form Node.js 24 gives. Every suite and case must be there once, in order, with its expected outcome. The expected names come from the generated source, not from a run. The 3 failures are stored in the source, each with its kind of error, the comparison that failed, and what it expected and got. So a missing, repeated, skipped, unfinished or canceled test fails the step, and so does a test that fails for another reason. Durations, file locations and stack traces are ignored, because they vary.

### Which tests are related

Redline follows the `import` and `export … from` lines of the generated source, without `import type`, which is gone when the code runs. A test file is related when they lead from it to the edited module. What prepares the tests, `test/setup/page.ts`, is no test file and never selected. The order is the module's own test, then the fewest imports in between, then the path. **A selection is the first N, so each one contains the smaller ones.**

- **296 test files about modules are related,** and so is `test/main.test.ts`, which tests the entry point and is never selected. `make check-typescript` makes the module write down who loads it, runs all 401 files with the pinned Node.js, and requires exactly these 297.
- **Loading is not testing.** Only 6 of the 296 call a function of the edited module. They are at positions 1 to 5 and 14. 4 of them fail while the defect is there, at 1, 3, 4 and 14. The other two only make an item and open it. The others load the module as part of a larger one, as an agent running "everything that depends on this file" would.
- **400 is every test file about a module:** the 296, then the other 104 by path. It is not the whole suite, which has 401.

| Files | 1 | 5 | 15 | 60 | 400 |
|---|---|---|---|---|---|
| Cases | 30 | 187 | 443 | 1,505 | 9,311 |

60 is the default only so that there is one. For investigation, `REDLINE_DEV_TEST_FILES` accepts these five numbers and no others. It is not an option of `redline run`, and it will go when the number is decided. The result records the number of files and cases, every path, and a digest of the paths.

### The build

esbuild bundles `src/main.ts`, which reaches every feature. The bundle must have one SHA-256 on every platform, stored in the source. It shows the repair too: with `tagWeight = 0` the digest differs.

- The bundle goes to a directory outside the worktree that must not exist before the step, so an old bundle cannot pass and Git does not see the new one. That directory must hold nothing else, and esbuild must print nothing.
- Comments in the bundle name each package by its path from the worktree, so the digest also depends on where worktrees are inside the workspace. It does not depend on where the workspace is.

### The review

The patch is compared with the original commit, not with the index. Redline works out the expected one from the two versions of the file, without Git, and a test holds it in full. Then `git status` must show that one unstaged change and nothing else, because a diff does not show staged or new files as such.

### Experimental results

`redline run --workload typescript` writes `redline.experimental.typescript/2`, not `redline.result/3`, with a null version. Nothing can take it for a finished benchmark, and the Git workload's results stay as they are. The format may change without notice until version 1 of the workload. The number after the slash only tells formats apart: in `/0`, the power mode on Linux [was the governor](methodology.md#steps), and `/0` and `/1` lack `test_related_timeout_ms`.

**Every command may run for 120 s, and `test-related` for 30 minutes when it runs 400 files.** `configuration` has both limits: `command_timeout_ms`, and `test_related_timeout_ms` for that step. Redline takes the second from the same place for the step and for the result, by the number of test files that it really selected. With 400 files, Ctrl-C can therefore wait for up to 30 minutes, because Redline finishes the step in progress.

## Where the time goes

*Prototype*, with 2,000 source files, 279,000 lines and 400 test files. The median of five runs of six iterations:

| Step | Median | Share |
|---|---|---|
| `test-related` | 2,778 ms | **74%** |
| Type checks, both | 381 ms | 10% |
| Worktree, both | 271 ms | 7% |
| `test-one`, both | 189 ms | 5% |
| `review-diff`, `build` and `find-code` | 119 ms | 3% |
| Edits, all three | 1 ms | 0% |

**The total is mostly a measure of running tests, and this distribution is expected to change.** The prototype's code is too easy to type-check. If type checks cost what they do in the reference project (1.36 s each) and nothing else changed, an iteration would take about 6 s: 46% `test-related` and 45% type checks. Tests should also get slower once modules import each other as much as real ones do. **[Trials since then](#test-files-per-run) confirm that:** the test step took 7.0 s.

### Why this mix

- **Both narrow and wide test runs appear.** In [the SWE-bench Pro analysis](https://nilenso.github.io/swe-bench-pro-cost-token-time-analysis/reference.html), commands naming a specific test were outnumbered by other test commands for all four models. Those others include both whole suites and single files, so the source does not say how many files agents usually run.
- **60 files is therefore a compromise, not a measured value.** In the reference project, the median source file is imported directly by one test file and reached indirectly by 694 of 862. One would ignore broad runs. At the prototype's rate, all 400 would take about 18 s and leave little else visible.
- **One round of failing and passing** sits inside the observed range, from under one to about six rounds of editing and checking per task.

### How the mix will be validated

1. **Per-step results come first.** The total is labeled as the time for this fixed script, never as a score.
2. **Measure it at 1, 5, 15, 60 and 400 test files** on at least two different machines. If the ratio between two machines' totals moves by more than 10% across them, the total must not be used to compare machines. For each number of files, record:
   - CPU time and wall time, and how much of them is starting processes and loading modules;
   - how many workers really run at once;
   - the memory of all processes together, where it can be measured;
   - whether two machines change places.
3. **Compare the cost per test file** with the reference project's own tests. This has not been measured yet, and it is the largest unknown. It includes whether Node's test runner costs about what a production one such as Vitest does. That is an experiment for calibration: Redline does not come to depend on Vitest.
4. **Publish the distribution again** after calibration. If one step still exceeds 60%, review the mix before version 1 is fixed.

## Tools

| Tool | Version | Why |
|---|---|---|
| [TypeScript](https://devblogs.microsoft.com/typescript/announcing-typescript-7-0/) | 7.1.2 | One native program per platform |
| [Node.js](https://nodejs.org) | 24.24.0 | Long-term support, with a built-in test runner that needs no packages |
| [esbuild](https://esbuild.github.io) | 0.28.2 | One native program per platform |

All three publish builds for macOS ARM64, Linux x86-64 and Linux ARM64. `make tools` downloads them into `.toolchain` and checks them against hashes stored in this repository, as `make setup` does for Blood. The `redline` program itself never uses the network.

## Parallelism

The primary profile, `default`, passes no parallelism options, because that is how agents run these tools. **One agent can then nearly fill a machine.** *Prototype:*

| Command | Setting | Wall | CPU | CPUs kept busy |
|---|---|---|---|---|
| Type-check the reference project | default (4 checkers) | 1.36 s | 7.26 s | 5.3 |
| | `--checkers 8` | 1.34 s | 10.19 s | 7.6 |
| | `--checkers 1` | 2.40 s | 5.05 s | 2.1 |
| | `--singleThreaded` | 2.75 s | 3.64 s | 1.3 |
| | `GOMAXPROCS=1` | 5.15 s | 5.15 s | 1.0 |
| 60 test files | default (9 at once) | 2.78 s | 25.75 s | 9.3 |
| | `--test-concurrency=4` | 3.07 s | 22.59 s | 7.3 |
| | `--test-concurrency=1` | 8.71 s | 16.32 s | 1.9 |

A later `bounded` profile will limit each tool to a set number of CPUs. The table shows why flags alone cannot do that: one checker, or one test file at a time, still used two CPUs. Runtime settings such as `GOMAXPROCS` can, but one CPU then took almost twice as long as `--singleThreaded`. The profile must confirm its limit by measuring it. Results from different profiles are never compared.

Every result records:

| Field | Source |
|---|---|
| `profile` | `default` or, later, `bounded` |
| Logical, performance and efficiency CPUs | As today |
| CPUs available to the process | Node's `os.availableParallelism()`, which can be lower than the machine's count |
| Requested workers per tool | The option passed, or null for the default |
| Most workers per tool | The tool's documented rule applied to this machine, marked `derived`: 4 checkers; [one fewer test file at a time](https://nodejs.org/docs/latest-v24.x/api/cli.html#--test-concurrency) than available CPUs, and never more than there are files. Null for esbuild, which says it uses every CPU it can but gives no number |
| Workers seen running | Null. Nothing measures it yet, and the documented rule is not an observation |
| CPUs kept busy per step | CPU time divided by wall time, marked `measured`. Null until [Blood reports CPU time](https://github.com/anomalyco/blood/issues/5068) |

## The project

Its size comes from nine projects used by published agent benchmarks:

| | Median of nine | Fixture |
|---|---|---|
| Source files | 2,126 | 2,026 |
| Source lines | 290,000 | 299,000 |
| Test files | 391 | 401 |

A type check reads much more than that. So the fixture also has what the reference project has around its source, [measured by calibration](calibration.md#results):

| Lines type-checked | element-web | Fixture | Why |
|---|---|---|---|
| Application source | 254,000 | 299,000 | The median of nine, above |
| Tests | 171,000 | 91,000 | 401 files, of 227 lines on average. element-web's have 199 |
| Dependency declarations (`.d.ts`) | 346,000 | 357,000 | As element-web |
| Dependency source | 80,000 | 75,000 | As element-web |
| TypeScript's standard library | 73,000 | 58,000 | Whatever the pinned compiler reads |
| **Total, with element-web's other files** | **938,000** | **880,000** | |

They range from 31 to 15,424 source files, so 250-file and 8,000-file versions should follow. The generator is written in Blood, with a fixed seed and an expected commit ID, like the Git fixture.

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

Counts cover `.ts`, `.tsx`, `.mts` and `.cts` files in the whole repository, without `.d.ts` files. Test files are recognized by name, so the split is approximate. The benchmarks are SWE-bench Pro, SWE-PolyBench and Multi-SWE-bench.

</details>

## Calibration

Matching file and line counts is not enough. The prototype roughly did, and its type check took 1.17 s of CPU time where element-web takes about 7 s. Real projects have a few very widely imported files, large import cycles, heavy generic types, and hundreds of packages. [Calibration](calibration.md) has the measured figures, which replace the prototype's.

### Two separate requirements

The generated project must meet both. Neither stands in for the other.

- **A. Complexity and topology:** is each line as hard to check, and are the files connected in the same way? These are rates and shapes, whatever the size.
- **B. Total resources:** does the whole check need as much CPU time and memory as a real project's? **This decides how many agents fit on a machine.** A fixture with realistic lines but a third of the memory would let Redline claim far more agents than a machine can really run.

CPU time and memory per 1,000 lines are published too, as diagnostics without a limit. They show whether a project reaches its totals through size or through complexity.

### References

| | Project | Version | Commit |
|---|---|---|---|
| Primary | [element-web](https://github.com/element-hq/element-web) | v1.12.38 | `61a61fea4fe40a2286908069f552eba017a25519` |
| Second opinion | [Playwright](https://github.com/microsoft/playwright) | v1.66.1 | `4222ebe7f99e30789ee65f29b14ac9f29f7ff9bd` |

element-web is the median project above by source files and lines, and is used by SWE-bench Pro. Playwright is one of the projects Microsoft uses to benchmark TypeScript 7. The generator is tuned to element-web only. Playwright shows whether it has been fitted too closely to one project.

### Procedure

`make calibrate` will do this. It needs the network, so it is never part of a benchmark run or of `make verify`.

1. Fetch each reference at its exact commit, into a directory that Git ignores. Nothing from them is copied into Redline.
2. Install packages from the project's own lockfile, with a pinned package manager and **install scripts disabled**.
3. Check types with the pinned TypeScript, using a Redline configuration file that points element-web's sibling packages at their source. Without it they would need building first.
4. Require the exact known list of errors: 124 for element-web and 13 for Playwright. A different list means a different setup, and stops the comparison. [What they cost](calibration.md#what-the-known-errors-cost) has been measured: they make element-web look somewhat cheaper than it is, because the compiler then skips a check. The fixture's passing type check has no errors and leaves that check off, so that both do the same work.
5. Collect type counts from `tsc --extendedDiagnostics`, the import graph from `tsc --explainFiles`, and CPU time and wall time as medians of five runs after one warmup.
6. Write one report covering all three projects, with versions, commits and the machine.

### What must match

The generator passes when every line below holds, against element-web on the same machine. These twelve limits are approved, and both parts must pass.

**A. Complexity and topology**

- types and instantiations per 1,000 lines are each within a factor of 1.5;
- the median, 90th and 99th percentiles of imports and importers are each within a factor of 1.5, or within 2 files;
- the share of files in cycles is within 10 percentage points;
- the median share of files affected by a change is within 15 percentage points.

**B. Total resources**

- CPU time to check is within a factor of 1.5;
- compiler memory is within a factor of 1.5.

**Published without a limit:** CPU time and memory per 1,000 lines, [peak resident memory](#peak-memory), wall time, and lines by origin.

The same figures against Playwright are published, but do not decide the result. If the generator cannot meet a limit, the design comes back for review. The limit is not quietly relaxed.

**A factor of 1.5 still allows a fixture with two thirds of element-web's memory,** which would overestimate capacity by up to half. So the generator should aim for element-web's totals or slightly more, and any shortfall is stated next to every result about capacity.

### Can the gap be closed?

**Yes, in a trial.** A throwaway script added one ingredient at a time. *Trial figures*, on the machine used for calibration, medians of four or five runs:

| | Lines | Types per 1,000 | Instantiations per 1,000 | CPU time | Compiler memory |
|---|---|---|---|---|---|
| *Must be within* | | *751–1,690* | *3,924–8,828* | *4.6–10.3 s* | *713–1,603 MiB* |
| Source only, like the prototype | 352,000 | **487** | **359** | **1.10 s** | **269 MiB** |
| + tests, type-checked | 433,000 | 1,085 | **1,601** | **2.27 s** | **558 MiB** |
| + 300 packages of plain declarations | 755,000 | **650** | **1,107** | **3.21 s** | 786 MiB |
| + generic interfaces, used across packages | 759,000 | 1,236 | **2,715** | 5.42 s | 1,180 MiB |
| + dependency source | 840,000 | 1,296 | **2,654** | 6.09 s | 1,341 MiB |
| + element-web's import graph and generic component properties | 840,000 | 1,325 | 4,756 | 6.88 s | 1,439 MiB |
| *element-web, same session* | *938,000* | *1,127* | *5,886* | *6.87 s* | *1,069 MiB* |

Bold is outside a limit. **The last trial met all twelve limits:** 3 / 11 / 33 imports, 2 / 8 / 64 importers, 28% of files in cycles and 65% affected.

- **Declarations alone do not close it.** They add memory, but plain ones are easy to check, so the figures per 1,000 lines fall. They help once the project's own code uses their generic types.
- **Two sources of cost were simply missing.** The prototype did not type-check its tests, and had no packages.
- **Instantiations came from one pattern:** components whose properties include 120 generic event handlers, as in React, whose types declare 168.
- **It was tuned by hand to one project.** That shows the limits can be met together, not that the result is realistic in ways nobody measured. Its peak memory was 1.3 times element-web's.

### The generator

`src/project/`, in Blood, with a fixed seed. **The first project that it made met all twelve limits:** see [the results](calibration.md#the-limits), and [where it still differed](calibration.md#remaining-differences). The present one, whose tests load more, [meets the ten that need no timing](calibration.md#the-present-project).

1. **Packages:** 309. The compiler alone reads 300, a few large and most small, importing one another. Most are declarations, with plain and generic types; six are TypeScript source. The other nine are libraries that also have the JavaScript that the project and its tests run: a simulated page, a view library, a store, a scheduler, validation, text, data, addresses and a history for linked records, and helpers for tests ([why](design-test-cost.md#the-candidate)). They are in `node_modules` **next to** the repository and its worktrees, where both TypeScript and Node find them. So no worktree has to copy or install them, which stays the subject of milestone 2.2.
2. **Import graph first, then code.** 35% of modules are a foundation, 34% form one import cycle, and the rest are features that use both. The number of imports per module follows element-web's measured distribution. No code or name from a reference is used.
3. **Every module is about one kind of item,** such as an archived invoice, and has some of twelve operations for it: checking input, grouping, sorting, a store, a state reducer, loading, selecting, reporting, showing it in a view, filling in a form. A person can open what an item is linked to and go back. Every service leads on from there, and so does everything else with a view of its items.
4. **Tests check values** that the generator works out itself, so they fail if an operation is wrong. Tests of views show them on the simulated page, use them and look at the result. They are type-checked too, as in both references.
5. **An entry point** imports every feature, for the bundling step.
6. **Two IDs identify it:** the commit for the repository, and a digest for the packages, which are outside Git. The generator recomputes both from what is on disk.

`make check-project` type-checks it, packages included, runs every test in a Git worktree, and bundles and runs it. It requires exactly 9,312 tests, all passing, in 401 suites, with none skipped, cancelled or left to do. Then it does all of this again for a caller whose environment points Git at an unrelated repository, which must stay unchanged. Last, `scripts/project_checks.sh` requires that [the packages' code does something](design-test-cost.md#dependencies-have-to-do-something): no import of a value that nothing uses, a function of every package module that runs in the whole suite, no two package modules that are the same but for their names, and a failing test for each of 30 wrong results. CI does all this on all three platforms and requires the same IDs, compiler counts and import graph.

Changing the generator needs new IDs and a new calibration.

### Peak memory

**Compiler memory, the live heap, is the requirement. Peak resident memory is a diagnostic for now.** A peak more than a factor of 1.5 from element-web's is flagged for investigation, and does not fail calibration. An unknown peak stays null.

Before it can become a requirement:

1. **Know what each system counts.** Compare `ru_maxrss` with a second source on each platform: the peak memory footprint on macOS, which includes compressed memory, and the peak of a control group on Linux. Use programs that allocate a known amount.
2. **Remove the parent's share on Linux,** where a child's peak [starts from its parent's](research.md#limitations). Starting the compiler from a very small process would do that. Today a peak too low to trust is null.
3. **Know how much it varies.** Between two calibration sets the median hardly moved, but single runs differed by up to 7%, because the peak depends on when garbage is collected.
4. **Know what memory pressure does.** The collector and macOS's memory compression behave differently on a full machine, which is exactly when capacity is decided.

**The memory of all test processes together is not known,** and matters more for capacity than the compiler's. It must be measured, not estimated: one worker's peak multiplied by the number of workers is wrong, because they do not peak together and they share memory. Until it is measured, Redline makes no claim about capacity.

### Test files per run

**The 60-file step is available for investigation, and is not yet part of the standard workload.** In the trial it took 7.0 s and 62 s of CPU time, against 1.1 s for a type check, because a typical test file loaded 1,340 modules. That is above the 60% share that calls for a review.

**[Validation](validation.md#results) has since measured it with the calibrated project:** 1.6 s, 35% of the total. It also found that these tests cost a fifth of element-web's.

[Validation of the mix](#how-the-mix-will-be-validated) decides the number of files, before version 1 is fixed. Until then no result with this step is final.

## Repeatability

For five runs *r*, each with *n* = 20 measured iterations *i*, let *x(r,i,s)* be the time of step *s*. The total counts as a step.

- Run median: *m(r,s)* = median over *i* of *x(r,i,s)*
- Center: *c(s)* = median over *r* of *m(r,s)*
- **Spread: *D(s)* = (max over *r* of *m(r,s)* − min over *r* of *m(r,s)*) / *c(s)***

The workload is repeatable on a machine when *D(s)* ≤ 0.05 for the total **and** for every step with *c(s)* ≥ 100 ms. Shorter steps have *D(s)* published and are marked unsuitable for comparing machines when it exceeds 0.05. The spread within a run is reported as the median absolute deviation, as today.

*Prototype*, with *n* = 6, on a machine in normal use, so not following the protocol below: the total had *D* = 1.2% and `test-related` 1.1%. **The two type checks had 6.5% and 6.4%, and would fail.** They took 190 ms each, and should become longer and steadier after calibration. If they do not, the limit has done its job.

### Protocol

1. Use a physical machine on mains power, with no other work running. Shared CI machines do not count.
2. Before each run, wait until the one-minute load average is below a quarter of the logical CPUs. Stop if that takes over 10 minutes.
3. Start five separate `redline run` processes one after another, each creating its own fixture and doing 3 warmup and 20 measured iterations.
4. Keep every run. If one fails or is interrupted, the set is void: say so, and start a new set of five.
5. Do not repeat sets until one passes. Publish every set attempted, with its run medians in order, so that drift from heat shows.
6. Do this once on macOS and once on Linux.

This shows that one machine agrees with itself. It does not show how large a difference between two machines must be to matter.

## Changes to Redline

- `redline run --workload git|typescript`. Git stays the default until this workload is validated.
- Steps belong to a workload, instead of one fixed list.
- `redline.exec` accepts an expected nonzero exit status.
- `doctor` reports whether the tools are installed and match their hashes.

## Limits

- **One language.** In TraceLab's sessions, mostly Python, TypeScript tools hardly appear. TypeScript comes first because its tools can be pinned identically on every platform, not because agents use it most.
- **No package installation** until milestone 2.2, though a new worktree has no `node_modules` and installing them could cost more than anything here.
- **Node's test runner**, not Vitest or Jest, which many projects use.
- **Synthetic code**, however well calibrated.

## Done when

1. The generator passes [calibration](#what-must-match).
2. The workload passes [repeatability](#repeatability) on macOS and on Linux.
3. The [mix](#how-the-mix-will-be-validated) has been validated and its distribution published.
4. All three platforms produce the same type errors, test results and bundle.
5. Every check has a test in which the tool gives a wrong answer and Redline notices.

## Implementation, in small pull requests

| PR | Contents | Why in this order |
|---|---|---|
| 1 | Step IDs and categories, and schema 2, for the Git workload only | Changes the format before a second workload depends on it |
| 2 | `make tools`, tool checks in `doctor`, expected exit statuses | Small, and needed by everything after |
| 3 | `make calibrate`, a report on the two references, and what their errors cost | Fixes the target before there is a generator to favor |
| 4 | [The project generator](#the-generator), until it passes both parts of calibration | The riskiest part. If it fails, little has been built on it |
| 5a | `--workload`, the steps up to `typecheck-fixed`, parallelism metadata, and tests with tools that lie | The first complete slice, small enough to review |
| 5b | The test, repair, build and diff steps | Needs 5a |
| 6 | Repeatability and mix results on macOS and Linux | Decides whether version 1 is fixed |

Milestone 2.2, offline package installation, gets its own design afterwards.
