# Calibration

The [TypeScript workload](design-typescript-workload.md) will generate its own project. That project must cost a machine what a real one does, so `make calibrate` measures two real ones first. They set the target **before** there is a generator to favor.

This is a development tool. `redline` never runs it, and `redline run` still uses no network.

## Reproduce it

```sh
make setup tools
make calibrate
make calibrate-errors    # optional: what the references' known compiler errors cost
```

The first run downloads the references: 40 s on the machine below, and 2.4 GB of disk. After that it takes about 30 s and needs no network. It waits for a load average below a quarter of the CPUs, for up to 10 minutes, and then writes `results/calibration.json` with every raw run. It needs Python 3.9 or newer, without packages. To remove it all, delete `.toolchain/calibration`.

| | [element-web](https://github.com/element-hq/element-web) (primary) | [Playwright](https://github.com/microsoft/playwright) (second opinion) |
|---|---|---|
| Version | v1.12.38 | v1.66.1 |
| Commit | `61a61fea4fe40a2286908069f552eba017a25519` | `4222ebe7f99e30789ee65f29b14ac9f29f7ff9bd` |
| Installed by | pnpm 12.25.1 | npm 11.21.3 |

- **Every download is pinned.** Git checks the commit. Both package managers are checked against SHA-256 hashes in `calibration/references.json`: the archive when it is downloaded, and every installed file each time before one starts. They check each package against the project's own lockfile.
- **No package code runs during installation.** Install scripts and pnpm's hook file are off, and the lockfile may not change.
- **Your settings are not used.** Git and the package managers get an empty home directory, so no registry token is read or sent.

**Nothing is timed unless the project is exactly the expected one.** `calibration/expected/` records, for each reference, a hash of every file the compiler reads, a hash of the import graph, the compiler's counts, and the place and code of each known error, repeated ones included. Any difference stops the calibration. CI requires the same facts on macOS ARM64, Linux x86-64 and Linux ARM64.

## Results

Apple M4 with 10 CPUs and 16 GB, macOS 27.2.1, TypeScript 7.1.2, 2026-12-25. The Mac was in normal use, with a load average of 2.4 at the start. Medians of five runs after one warmup, with the range in brackets.

| | element-web | Playwright |
|---|---|---|
| Files checked | 5,270 | 1,542 |
| Lines checked, libraries included | 938,183 | 593,263 |
| Types | 1,057,061 | 591,129 |
| Types per 1,000 lines | 1,127 | 996 |
| Type instantiations | 5,521,696 | 1,044,563 |
| Type instantiations per 1,000 lines | 5,886 | 1,761 |
| Known errors | 124 | 13 |

| Lines checked (files) | element-web | Playwright |
|---|---|---|
| Application source | 254,203 (1,812) | 157,354 (696) |
| Tests | 171,209 (862) | 1,860 (19) |
| Own declarations and JSON | 13,232 (35) | 153,355 (38) |
| Dependency declarations | 345,771 (2,262) | 220,376 (693) |
| Dependency source | 80,311 (233) | 0 (0) |
| TypeScript's standard library | 73,457 (66) | 60,318 (96) |

| | element-web | Playwright |
|---|---|---|
| Source / test files | 1,812 / 862 | 696 / 19 |
| Imports per source file, median / 90th / 99th | 3 / 11 / 32 | 3 / 12 / 28 |
| Files importing a source file, median / 90th / 99th | 2 / 10 / 80 | 2 / 10 / 46 |
| Files in import cycles | 30% | 34% |
| Largest cycle, files | 737 | 136 |
| Longest dependency chain | 36 | 36 |
| Files affected by changing one, median | 1,660 of 2,674 (62%) | 98 of 715 (14%) |

| | element-web | Playwright |
|---|---|---|
| CPU time | 6.68 s (6.66–7.11) | 2.45 s (2.38–2.54) |
| Wall time | 1.32 s (1.29–1.34) | 0.46 s (0.41–0.54) |
| CPUs kept busy | 5.1 | 5.3 |
| Compiler memory (live heap) | 1,069 MiB (1,068–1,069) | 499 MiB (498–499) |
| Peak resident memory | 1,385 MiB (1,343–1,388) | 641 MiB (628–651) |
| CPU time per 1,000 lines (diagnostic) | 7.12 ms | 4.13 ms |
| Compiler memory per 1,000 lines (diagnostic) | 1.14 MiB | 0.84 MiB |

Playwright against element-web, using the limits that the generated project must meet. Part A is complexity and topology, and part B is total resources; [the design](design-typescript-workload.md#what-must-match) says why both are needed.

| Part | | Playwright | element-web | Limit | Within |
|---|---|---|---|---|---|
| A | Types per 1,000 lines | 996 | 1,127 | factor of 1.5 | yes |
| A | Instantiations per 1,000 lines | 1,761 | 5,886 | factor of 1.5 | **no** |
| A | Imports, median | 3 | 3 | factor of 1.5, or 2 files | yes |
| A | Imports, 90th percentile | 12 | 11 | factor of 1.5, or 2 files | yes |
| A | Imports, 99th percentile | 28 | 32 | factor of 1.5, or 2 files | yes |
| A | Importers, median | 2 | 2 | factor of 1.5, or 2 files | yes |
| A | Importers, 90th percentile | 10 | 10 | factor of 1.5, or 2 files | yes |
| A | Importers, 99th percentile | 46 | 80 | factor of 1.5, or 2 files | **no** |
| A | Files in cycles | 34% | 30% | 10 points | yes |
| A | Files affected, median | 14% | 62% | 15 points | **no** |
| B | CPU time to check | 2.45 s | 6.68 s | factor of 1.5 | **no** |
| B | Compiler memory | 499 MiB | 1,069 MiB | factor of 1.5 | **no** |

Playwright's column does not decide anything. **It fails five of the twelve limits**, though it is a real project. So passing will mean "resembles element-web", not "is realistic".

A second set gave exactly the same counts and the same compiler memory. Its median CPU times were 7.21 s and 2.32 s, which is 8% higher and 5% lower. Every raw run is recorded: [first set](../calibration/results/2026-12-25-apple-m4-1.json), [second set](../calibration/results/2026-12-25-apple-m4-2.json).

## What the known errors cost

The references are checked as they are, with 124 and 13 known errors. `make calibrate-errors` corrects the cause of every one in the installed copy, times both versions in turn, and puts the files back. Every run must exit as its version should, 0 when corrected and 2 as calibrated, and report exactly the errors it should. Otherwise the experiment stops.

| | element-web, 124 errors | Corrected | Playwright, 13 errors | Corrected |
|---|---|---|---|---|
| Types | 1,057,061 | 1,058,370 (+0.1%) | 591,129 | 590,678 (−0.1%) |
| Type instantiations | 5,521,696 | 5,552,047 (+0.5%) | 1,044,563 | 1,037,293 (−0.7%) |
| Compiler memory | 1,069 MiB | 1,075 MiB (+0.5%) | 499 MiB | 497 MiB (−0.4%) |
| CPU time | 6.52 s (6.38–7.11) | 7.39 s (6.96–7.63) | 2.19 s (2.17–2.39) | 2.22 s (2.09–2.39) |
| CPU time, declaration check off | 6.90 s (6.56–7.11) | 6.83 s (6.45–7.03) | 2.20 s (2.16–2.38) | 2.21 s (2.08–2.39) |

Medians of eight runs each: [every raw run](../calibration/results/2026-12-25-apple-m4-known-errors.json).

- **The errors make element-web look cheaper, not dearer.** element-web asks the compiler to check that it could write declaration files. The compiler [does that only when it has found no errors](https://github.com/microsoft/TypeScript/blob/715a8bf8d11b6ffac48be74167ea8caefa09e7a7/tsc/internal/compiler/program.go#L2343), so today it skips it. With that check turned off, the two versions cost the same within the variation.
- **The size of that effect is uncertain:** 13% here, and 3% and 6% in two earlier trials. With errors present, turning the check off should change nothing, and still those two medians differ by 6%.
- **Reporting the errors themselves has no visible cost.**

Where they come from:

| Errors | Cause | From Redline's setup? |
|---|---|---|
| 114 | element-web's shared components are checked against the application's translation keys, which do not include their own | Yes: normally they are built separately |
| 4 | Files that only a build creates or defines, in element-web | Yes |
| 6 | element-web is written for TypeScript 7.0.2, which does not report them | Yes |
| 13 | Scripts that Playwright's build generates | Yes |

**The references stay as they are,** errors included, because correcting them means maintaining changes to somebody else's code. The generated project must have no errors in its passing check. It will leave the declaration check off, so that both do the same work. **Repeat this measurement whenever a reference's commit or the TypeScript version changes.** If the difference with the check off ever exceeds 10%, which is above the variation seen here, review the reference before using it.

## Where element-web's cost comes from

One trial, medians of four runs, with scripts that are not in the repository:

| Type-checked | Lines | CPU time | Compiler memory |
|---|---|---|---|
| Everything | 938,183 | 6.55 s | 1,068 MiB |
| Without its tests | 681,324 | 4.42 s | 676 MiB |
| Only the packages it imports, with nothing using them | 487,941 | 1.07 s | 212 MiB |

**Most of the cost is checking the project's own code, tests included.** Its packages are over half of the lines, and about a sixth to a fifth of the cost.

## What each figure means

### Cost

Each run starts `tsc` directly, alone, with a fixed environment, and with its output going to a file. CPU time, wall time and peak memory come from five plain runs, because asking the compiler for its statistics adds two garbage collections.

| Figure | Source | What it includes |
|---|---|---|
| CPU time | `wait4`, user plus system time | Every thread, garbage collection included, and any child processes. Not time spent waiting |
| Wall time | Monotonic clock, from before the start to after the exit | Starting the process too |
| Compiler memory | `Memory used` from `tsc --extendedDiagnostics` | Go's live heap at the end, after two forced garbage collections. **Not a peak**: no garbage, stacks or program code |
| Peak resident memory | `wait4`, `ru_maxrss` | The most physical memory held at once, garbage included |

The limits use compiler memory, as the design does. It hardly varies between runs (0.1%), while peak memory varied by up to 7%, because the peak depends on when garbage collection runs. **Peak memory is what other programs on the machine have to do without,** so it is always published too, as a [diagnostic](design-typescript-workload.md#peak-memory).

CPU time and memory per 1,000 lines are diagnostics, without a limit. They show whether a project reaches its totals through size or through complexity.

Limitations, by platform:

- **CPU time compares only runs on the same machine.** A second on an efficiency core does less work than one on a performance core, and macOS chooses the core. On x86-64 with hyper-threading, two busy threads can share one core and are both charged in full. The compiler's garbage collector also does more in parallel when there are more CPUs.
- **Peak memory does not compare between systems.** macOS reports bytes and Linux KiB, which the script converts. macOS can also compress memory, which then no longer counts as resident.
- **On Linux a child's peak starts from its parent's** ([measured earlier](research.md#limitations)). When the figure is no higher than the script's own peak, it is recorded as unknown.
- **Virtual machines** can lose time to their host without it showing. No timing from CI is used.

As a check, macOS's own `/usr/bin/time -l` ran alternately with the script, four times each. Its medians were 6.97 s of CPU time and 1,352 MiB of peak memory; the script's were 6.85 s and 1,356 MiB.

### Type complexity

The compiler's own counts, exactly the same in every run. It checks with four checkers whatever the number of CPUs, and each counts the types it creates, so **a different `--checkers` value gives different counts**. Lines include dependencies and TypeScript's libraries, as the compiler counts them. The result files split lines by where they come from.

### Dependency topology

The graph comes from `tsc --explainFiles`, which lists every file with the files that import it.

- **A file** is one of the project's own `.ts` or `.tsx` files that this configuration checks. Dependencies, `.d.ts` files and JSON are left out.
- **An import** is counted once per pair of files, type-only and dynamic imports included. A plain `require()` is not an import to the compiler: one such link is missing in each project.
- **A test** has `.test.` or `.spec.` in its name, or is in a directory named `test`, `tests`, `__tests__` or `e2e`. Per-file figures are for source files only, but tests count as importers and as affected files.
- **The longest chain** counts an import cycle as one step.
- **Files affected** by a change are all those that import a file directly or through others.
- **Percentiles** are always the value of a real file, rounded down in rank.

As a check, a separate script read the import statements itself. Of the 14,030 links between files that it found through relative paths, the compiler's graph had all but those two `require()` calls.

## Differences from the prototype

The [design's figures](design-typescript-workload.md#calibration) came from throwaway scripts. These replace them:

| element-web | Prototype | Now | Why |
|---|---|---|---|
| Files in the graph | 2,358 | 2,674 | The prototype wrongly dropped 316 files in the project's sibling packages |
| Files importing a source file, 99th percentile | 85 | 80 | The same |
| Files in import cycles | 32% | 30% | The same |
| Longest dependency chain | 20 | 36 | The same |
| Files affected by changing one, median | 1,660 (70%) | 1,660 (62%) | The same: more files in total |
| CPU time | 7.26 s | 6.68 s and 7.21 s | Variation between sets; single runs range from 6.7 to 7.4 s |
| Compiler memory | 1,067 MiB | 1,069 MiB | Variation |

Leaving those files out again gives the prototype's graph figures exactly. For Playwright, one file moved from tests to source, and the median number of affected files went from 94 to 98, because the prototype sampled 400 files and this counts all of them. Types, instantiations, lines and known errors are identical for both projects.

The installation differs too, without changing any count: the prototype used the machine's own npm and settings, and checked no hashes for the package managers.

## Questions for the design

The first calibration raised three. All are settled in [the design](design-typescript-workload.md#calibration), **with every approved limit unchanged**:

1. **The limits on totals conflicted with the planned size.** The plan had left out dependencies, and tests were not type-checked. With both, a trial project met all twelve limits.
2. **"Lines, libraries included" hid what the lines were.** They are now reported by origin.
3. **The known errors' effect was unknown.** It is measured above.

## Changing a reference

Edit `calibration/references.json`, delete `.toolchain/calibration`, run `make calibrate` (which will stop), then `python3 calibration/calibrate.py accept`. Review the change in `calibration/expected/` before committing it: that file is what later runs are held to.
