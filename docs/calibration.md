# Calibration

The [TypeScript workload](design-typescript-workload.md) will generate its own project. That project must cost a machine what a real one does, so `make calibrate` measures two real ones first. They set the target **before** there is a generator to favor.

This is a development tool. `redline` never runs it, and `redline run` still uses no network.

## Reproduce it

```sh
make setup tools
make calibrate
```

The first run downloads the references: 40 s on the machine below, and 2.4 GB of disk. After that it takes about 30 s and needs no network. It waits for a load average below a quarter of the CPUs, for up to 10 minutes, and then writes `results/calibration.json` with every raw run. It needs Python 3.9 or newer, without packages. To remove it all, delete `.toolchain/calibration`.

| | [element-web](https://github.com/element-hq/element-web) (primary) | [Playwright](https://github.com/microsoft/playwright) (second opinion) |
|---|---|---|
| Version | v1.12.38 | v1.66.1 |
| Commit | `61a61fea4fe40a2286908069f552eba017a25519` | `4222ebe7f99e30789ee65f29b14ac9f29f7ff9bd` |
| Installed by | pnpm 12.25.1 | npm 11.21.3 |

- **Every download is pinned.** Git checks the commit. Both package managers are checked against SHA-256 hashes in `calibration/references.json`, and check each package against the project's own lockfile.
- **No package code runs during installation.** Install scripts and pnpm's hook file are off, and the lockfile may not change.
- **Your settings are not used.** Git and the package managers get an empty home directory, so no registry token is read or sent.

**Nothing is timed unless the project is exactly the expected one.** `calibration/expected/` records, for each reference, a hash of every file the compiler reads, a hash of the import graph, the compiler's counts, and the place and code of each known error. Any difference stops the calibration. CI requires the same facts on macOS ARM64, Linux x86-64 and Linux ARM64.

## Results

Apple M4 with 10 CPUs and 16 GB, macOS 27.2.1, TypeScript 7.1.2, 2026-12-25. The Mac was in normal use, with a load average of 2.4 at the start. Medians of five runs after one warmup, with the range in brackets. A second set gave the same counts, and medians within 3%: [first set](../calibration/results/2026-12-25-apple-m4-1.json), [second set](../calibration/results/2026-12-25-apple-m4-2.json).

| | element-web | Playwright |
|---|---|---|
| Files checked | 5,270 | 1,542 |
| Lines checked, libraries included | 938,183 | 593,263 |
| Lines of the project's own source and tests | 425,412 | 159,214 |
| Types | 1,057,061 | 591,129 |
| Types per 1,000 lines | 1,127 | 996 |
| Type instantiations | 5,521,696 | 1,044,563 |
| Type instantiations per 1,000 lines | 5,886 | 1,761 |
| Known errors | 124 | 13 |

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
| CPU time | 6.93 s (6.41–7.12) | 2.22 s (2.10–2.45) |
| Wall time | 1.32 s (1.30–1.34) | 0.41 s (0.39–0.42) |
| CPUs kept busy | 5.3 | 5.4 |
| Compiler memory (live heap) | 1,069 MiB (1,068–1,070) | 499 MiB (498–499) |
| Peak resident memory | 1,351 MiB (1,346–1,439) | 647 MiB (631–653) |

Playwright against element-web, using the limits that the generated project must meet:

| | Playwright | element-web | Limit | Within |
|---|---|---|---|---|
| Types per 1,000 lines | 996 | 1,127 | factor of 1.5 | yes |
| Instantiations per 1,000 lines | 1,761 | 5,886 | factor of 1.5 | **no** |
| CPU time to check | 2.22 s | 6.93 s | factor of 1.5 | **no** |
| Compiler memory | 499 MiB | 1,069 MiB | factor of 1.5 | **no** |
| Imports, median | 3 | 3 | factor of 1.5, or 2 files | yes |
| Imports, 90th percentile | 12 | 11 | factor of 1.5, or 2 files | yes |
| Imports, 99th percentile | 28 | 32 | factor of 1.5, or 2 files | yes |
| Importers, median | 2 | 2 | factor of 1.5, or 2 files | yes |
| Importers, 90th percentile | 10 | 10 | factor of 1.5, or 2 files | yes |
| Importers, 99th percentile | 46 | 80 | factor of 1.5, or 2 files | **no** |
| Files in cycles | 34% | 30% | 10 points | yes |
| Files affected, median | 14% | 62% | 15 points | **no** |

Playwright's column does not decide anything. **It fails five of the twelve limits**, though it is a real project. So passing will mean "resembles element-web", not "is realistic".

## What each figure means

### Cost

Each run starts `tsc` directly, alone, with a fixed environment, and with its output going to a file. CPU time, wall time and peak memory come from five plain runs, because asking the compiler for its statistics adds two garbage collections.

| Figure | Source | What it includes |
|---|---|---|
| CPU time | `wait4`, user plus system time | Every thread, garbage collection included, and any child processes. Not time spent waiting |
| Wall time | Monotonic clock, from before the start to after the exit | Starting the process too |
| Compiler memory | `Memory used` from `tsc --extendedDiagnostics` | Go's live heap at the end, after two forced garbage collections. **Not a peak**: no garbage, stacks or program code |
| Peak resident memory | `wait4`, `ru_maxrss` | The most physical memory held at once, garbage included |

The limits use compiler memory, as the design does. It varied by 0.2% between runs, and peak memory by 7%, because the peak depends on when garbage collection runs.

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
| CPU time | 7.26 s | 6.93 s | Run-to-run variation; single runs range from 6.4 to 7.1 s |
| Compiler memory | 1,067 MiB | 1,069 MiB | Variation |

Leaving those files out again gives the prototype's graph figures exactly. For Playwright, one file moved from tests to source, and the median number of affected files went from 94 to 98, because the prototype sampled 400 files and this counts all of them. Types, instantiations, lines and known errors are identical for both projects.

The installation differs too, without changing any count: the prototype used the machine's own npm and settings, and checked no hashes for the package managers.

## Questions for the design

Calibration showed three problems. **Nothing has been changed because of them**: the limits in `calibration/calibrate.py` are the approved ones.

1. **Two limits conflict with the fixture's size, and need a decision before the generator is built.** Types and instantiations are limited *per line*, but CPU time and memory are limited *in total*. element-web has 938,183 lines to check, and the fixture was planned at about 339,000. To come within 1.5 times of element-web's totals, each fixture line would need about 1.85 times the CPU time and memory of an element-web line, while having at most 1.5 times the types. In the prototype and in element-web alike, CPU time was close to 7 µs per type, so that would reach about 3.8 s where 4.6 s is needed.
   *Suggestion:* compare CPU time and memory per 1,000 lines as well, still within a factor of 1.5. The alternative is a fixture of roughly twice the lines, which would no longer match the median project's size.
2. **"Lines, libraries included" hides a difference.** Only 45% of element-web's lines are its own; most of the rest are declaration files, which are read but not checked. The fixture will be mostly its own code.
   *Suggestion:* publish the split for the fixture too, without a limit.
3. **Some known errors come from Redline's configuration.** element-web's sibling packages are checked against the application's translation keys, which do not include their own. This is part of what is timed, and it is the same on every machine. How much it adds has not been measured.

## Changing a reference

Edit `calibration/references.json`, delete `.toolchain/calibration`, run `make calibrate` (which will stop), then `python3 calibration/calibrate.py accept`. Review the change in `calibration/expected/` before committing it: that file is what later runs are held to.
