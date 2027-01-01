# Calibration

The [TypeScript workload](design-typescript-workload.md) generates its own project. That project must cost a machine what a real one does, so `make calibrate` measures it next to two real ones. The limits were set before there was a generator to favor. **The first generated project met all twelve. The present one, [a candidate](design-test-cost.md#the-candidate), meets the ten that need no timing.** The other two are open until it is measured on an idle physical machine.

This is a development tool. `redline` never runs it, and `redline run` still uses no network.

## Reproduce it

```sh
make setup tools
make calibrate
make calibrate-errors    # optional: what the references' known compiler errors cost
make count-scripts       # optional: only what the tests load, without timing anything
make test-calibrate      # tests of the tools: no network, and only stand-ins are measured
make test-part-c         # the same for the tool that will time the tests
```

The first run downloads the references: 40 s on the machine below, and 2.4 GB of disk. After that it takes about a minute, the time to read every installed file twice and the time to [count what the tests load](#what-the-tests-load), and needs no network. It fails if the generated project misses a limit. It waits for a load average below a quarter of the CPUs, for up to 10 minutes, and then writes `results/calibration.json` with every raw run. It needs Python 3.9 or newer, without packages. To remove it all, delete `.toolchain/calibration`. While it counts what the tests load, it also needs up to 1.7 GB for copies [in `/var/tmp`](#the-place-of-the-copies), which it removes again.

| | [element-web](https://github.com/element-hq/element-web) (primary) | [Playwright](https://github.com/microsoft/playwright) (second opinion) |
|---|---|---|
| Version | v1.12.38 | v1.66.1 |
| Commit | `61a61fea4fe40a2286908069f552eba017a25519` | `4222ebe7f99e30789ee65f29b14ac9f29f7ff9bd` |
| Installed by | pnpm 12.25.1 | npm 11.21.3 |

- **Every download is pinned.** Git checks the commit. Both package managers are checked against SHA-256 hashes in `calibration/references.json`: the archive when it is downloaded, and every installed file each time before one starts. They check each package against the project's own lockfile. What they installed is then compared with [digests made from separate installations](#the-references-installed-packages).
- **No package code runs during installation.** Install scripts and pnpm's hook file are off, and the lockfile may not change.
- **Your settings are not used.** Git and the package managers get an empty home directory, so no registry token is read or sent.

**Nothing is timed unless the project is exactly the expected one.** `calibration/expected/` records, for each project, a hash of every file the compiler reads, a hash of the import graph, the compiler's counts, and the place and code of each known error, repeated ones included. Any difference stops the calibration. CI requires the same facts on macOS ARM64, Linux x86-64 and Linux ARM64.

## Where a result comes from

The results below, of 2026-12-25, do not say which commit of Redline or which programs measured them, and nothing can tell now. They stay as they are, and `show` says so. Since 2026-12-29 the tools write nothing without this record. No new result has been published yet.

| Recorded | How |
|---|---|
| Redline | The commit and the tree of `src`. Changed files are named, whatever Git's index says. That files were added is said without their names |
| The programs that measure | SHA-256 of the very bytes that ran, and of the pins, Redline's compiler settings and the expected facts that they read. If another file of this repository runs as a program, there is no result |
| The build | `make calibrate` notes the sources and the Blood compiler before it builds, and that they were the same afterwards. **A plain `make build` does not, and then the result says that the build is unknown.** Another compiler than the pinned one is said, without its path |
| The tools | SHA-256 of `build/redline`, `build/generate-project` and `tsc`, and of all of TypeScript's and Node.js's files |
| The projects | Commit, lockfile, and every compiler configuration from the one that is used to the last that it extends. For the generated project its commit and packages, and for the known errors which files were corrected, and to what |
| The settings | Rounds, warmups, time limits, the compiler's arguments, and whether it waited for a quiet machine |

**All of it is read again after the last run, outside the timed part.** If anything differs, in contents or permissions, there is no result and an older one stays. That includes files that already differed from the commit, ignored files, and Redline's commit itself. `calibrate-errors` also looks before each time it puts the references back, which would hide any other change. A missed limit is not such a failure: the result is written with every run, and then the command fails. `calibrate.py show` and `known_errors.py show` refuse a new result that is not whole or whose figures do not follow from its runs.

### The references' installed packages

Both references are covered in full: Playwright's one `node_modules` and element-web's fourteen, of which twelve are neither at its root nor in `apps/web`. Packages may only be where the pinned lockfile lists one of the project's own packages. A link that leads out of the project, a file that is neither the commit's nor a package's, or anything unreadable stops the measurement. The result has the places, the number of files and links, and a digest that leaves out what pnpm [writes differently each time](#what-is-pinned).

**That digest has to be the pinned one, before anything is timed and again after the last run.** `installed_sha256` in `calibration/references.json` has it for each reference and each of macOS ARM64, Linux x86-64 and Linux ARM64 with glibc. Packages that were wrong all along are refused too, and so is a pin that is missing, malformed or for another platform. `accept` checks the same. The stamp that an installation leaves only says whether to download again. A result then says `"basis": "pinned"` and for which platform.

**`host` is what `redline doctor` said, so on Linux the meaning of its power mode follows from the Redline that was built, and not from the date or the schema of the result.** The recorded commit shows which that was: if its `src/doctor.blood` names `redline.doctor/2`, the mode is `normal`, `low_power`, `high_power` or null, and there is a power source where one is known. If it names `redline.doctor/1`, the mode is the governor and the source is always null, so a missing warning about low power says nothing. A result that does not record where it comes from does not show which it is. No schema here changed for that, because every published result is from the Mac, where both mean what they did.

Results of the schemas `redline.calibration/3` and `redline.known-errors/2` say `"basis": "observed"`: their packages did not change during the measurement, but were not compared with any pin. They can still be shown, and `show` says so. `redline.calibration/4` has pinned packages, but not [what the tests load](#what-the-tests-load). `redline.calibration/5` has how many scripts they load, but not their size or what runs of them. It is still shown, with "missing evidence" for the size. `redline.calibration/6` has the sizes, but not [the runs without a case](#before-the-first-case), what test files share and the transformations. Part C is the same in it, because no limit is about those. None of these has been published.

#### How the pins are made

```sh
make setup tools
make installed-baselines    # needs the network; measures nothing
```

This installs both references and [the held-out one](#the-held-out-reference) **from nothing, twice each.** Every installation has a new directory with its own copy of the project, package manager, home, cache and package store. It uses the pinned commit, lockfile, package manager and arguments, like `make calibrate`, and runs no code from a package. What is installed already is neither read nor changed. Each copy is removed afterwards, but one that was stopped with `SIGKILL` leaves a `.toolchain/baseline-*` directory that can be deleted.

- **Only two installations with the same packages give a digest.** Otherwise it names files that differ, and there is nothing to pin.
- **It writes no pin.** It prints each digest and whether it is the pinned one, and fails unless all are. Someone has to add a new one to `references.json` and review it against that output.
- **A pin comes from its own platform,** never from another one or from an installation that was used to measure.
- **The held-out reference is only installed and compared** with the record it already had. None of its tests run.

The present pins are from 2026-12-30, made at commit `07382ccadb10783dfb39166187b980f25a813e14`. Every pair agreed, none with [what pnpm can leave over](#what-pnpm-leaves-over-on-macos), and the held-out reference gave the digest that it already had on each platform:

| Platform | Where the pairs were installed |
|---|---|
| Linux x86-64, Linux ARM64 | One pair each on GitHub's machines, in [this CI run](https://github.com/drewradcliff/redline/actions/runs/52783289301) |
| macOS ARM64 | Two pairs outside CI, by separate runs in separate checkouts, which agreed with each other. GitHub had no macOS machine free for that run |

#### What pnpm leaves over on macOS

pnpm 12.25.1 puts some files of a package there under the name `FILE_pacquet-stage_PROCESS_TIME_NUMBER` and then renames them. **On macOS a copy with that name sometimes stays beside the renamed file.** On 2026-12-30 it did in 11 of 14 new installations of element-web that `fetch` made on a Mac, two at a time, with up to six copies each. Those whose names were noted were beside `package.json`, `LICENSE` and files in `lib`. Nothing else differed: without the copies, every one was the pinned packages, and so was the one that was looked at [on CI's Mac](https://github.com/drewradcliff/redline/actions/runs/52797428158). The names are others every time, so such an installation never has the pinned digest. Which step fails to remove them is not known.

So on macOS, `fetch` and `installed-baselines` remove them from element-web as soon as pnpm has finished, and say how many there were. Only a file with exactly such a name counts, inside a package below `node_modules/.pnpm`, if it and the file that it is named after are regular files with the same bytes, side by side. If that fails, the installation is not used. **The pin and what it covers are the same as without this:** every other file or link that is too much is still refused, and so is such a copy that appears later.

#### What a pin covers

The path and SHA-256 of every installed file, and the path and exact target of every link, in every `node_modules` of the project and its sibling packages. As for the held-out reference, that leaves out:

- **`.bin`, `.modules.yaml` and `.pnpm-workspace-state-v1.json`,** wherever they are. pnpm writes the place or time of the installation in them. A change to one during a measurement is still noticed.
- **Permissions.** They too must stay the same during a measurement.
- **Whether the packages are harmless.** A pin says that they are what the lockfile gave on that day, not that anybody read them.
- **Independence from the registry and the package manager.** All installations used the same ones. What both got wrong each time would be pinned.

[The cost experiments](validation.md#where-a-new-result-comes-from) in `validation/costs.py` do not compare the packages with the pins.

### Not covered

- Python, its own modules, Git, Clang and the operating system are not recorded, apart from Python's version and the system's.
- A file that changes and is put back between two looks is not noticed.
- `make calibrate` cannot show that the compiler used only the sources it was given. It shows that they did not change meanwhile.

## Results

**About the first generated project,** `9a2144a5f2c59d815f6ec2c11dbed3d5530e156e`, but for [the counts of the present one](#the-present-project). They stay as they were measured.

Apple M4 with 10 CPUs and 16 GB, macOS 27.2.1, TypeScript 7.1.2, 2026-12-25. The Mac was in normal use, with a load average below 2.5 at the start. Medians of five runs after one warmup, with the range in brackets. The projects took turns, in the opposite order every other round, so that heat and other work affected them alike.

### The limits

| Part | | Generated | element-web | Limit | Within |
|---|---|---|---|---|---|
| A | Types per 1,000 lines | 855 | 1,127 | factor of 1.5 | yes |
| A | Instantiations per 1,000 lines | 4,573 | 5,886 | factor of 1.5 | yes |
| A | Imports, median | 3 | 3 | factor of 1.5, or 2 files | yes |
| A | Imports, 90th percentile | 12 | 11 | factor of 1.5, or 2 files | yes |
| A | Imports, 99th percentile | 28 | 32 | factor of 1.5, or 2 files | yes |
| A | Importers, median | 2 | 2 | factor of 1.5, or 2 files | yes |
| A | Importers, 90th percentile | 9 | 10 | factor of 1.5, or 2 files | yes |
| A | Importers, 99th percentile | 65 | 80 | factor of 1.5, or 2 files | yes |
| A | Files in cycles | 28% | 30% | 10 points | yes |
| A | Files affected, median | 65% | 62% | 15 points | yes |
| B | CPU time to check | 6.51 s | 7.16 s | factor of 1.5 | yes |
| B | Compiler memory | 1,346 MiB | 1,069 MiB | factor of 1.5 | yes |

Part A is complexity and topology, and part B is total resources; [the design](design-typescript-workload.md#what-must-match) says why both are needed.

### The present project

Project `08408e0a52dc0d3e9efd61bc356372a9cff520bf`. **Counted by the compiler on 2026-12-31, macOS ARM64, and not timed.** Its tests load [more](#what-the-tests-load) than the first one's. [The project before it](design-test-cost.md#the-step-before) is in the history.

| Part | | Generated | element-web | Limit | Within |
|---|---|---|---|---|---|
| A | Types per 1,000 lines | 878 | 1,127 | factor of 1.5 | yes |
| A | Instantiations per 1,000 lines | 4,319 | 5,886 | factor of 1.5 | yes |
| A | Imports, median, 90th and 99th percentile | 3 / 12 / 28 | 3 / 11 / 32 | factor of 1.5, or 2 files | yes |
| A | Importers, median, 90th and 99th percentile | 2 / 9 / 66 | 2 / 10 / 80 | factor of 1.5, or 2 files | yes |
| A | Files in cycles | 28% | 30% | 10 points | yes |
| A | Files affected, median | 65% | 62% | 15 points | yes |
| B | CPU time to check | | | factor of 1.5 | **not measured** |
| B | Compiler memory | | | factor of 1.5 | **not measured** |

It has 5,165 files with 964,925 lines, 847,326 types and 4,167,487 instantiations, and no error. 318,674 lines are application source, in 2,026 files. 155,637 are tests, in 401 test files and one that prepares the page.

### Everything measured

| | element-web | Generated | Playwright |
|---|---|---|---|
| Files checked | 5,270 | 5,158 | 1,542 |
| Lines checked, libraries included | 938,183 | 879,780 | 593,263 |
| Types | 1,057,061 | 751,934 | 591,129 |
| Type instantiations | 5,521,696 | 4,023,513 | 1,044,563 |
| Known errors | 124 | 0 | 13 |

| Lines checked (files) | element-web | Generated | Playwright |
|---|---|---|---|
| Application source | 254,203 (1,812) | 298,958 (2,026) | 157,354 (696) |
| Tests | 171,209 (862) | 91,038 (401) | 1,860 (19) |
| Own declarations and JSON | 13,232 (35) | 0 (0) | 153,355 (38) |
| Dependency declarations | 345,771 (2,262) | 356,945 (2,414) | 220,376 (693) |
| Dependency source | 80,311 (233) | 74,899 (246) | 0 (0) |
| TypeScript's standard library | 73,457 (66) | 57,940 (71) | 60,318 (96) |

| | element-web | Generated | Playwright |
|---|---|---|---|
| Largest cycle, files | 737 | 680 | 136 |
| Longest dependency chain | 36 | 40 | 36 |
| Files affected by changing one, median | 1,660 of 2,674 | 1,586 of 2,427 | 98 of 715 |

| | element-web | Generated | Playwright |
|---|---|---|---|
| CPU time | 7.16 s (6.58–7.51) | 6.51 s (6.19–6.99) | 2.49 s (2.22–2.55) |
| Wall time | 1.38 s (1.35–1.41) | 1.20 s (1.18–1.23) | 0.44 s (0.41–0.44) |
| CPUs kept busy | 5.2 | 5.4 | 5.7 |
| Compiler memory (live heap) | 1,069 MiB (1,069–1,069) | 1,346 MiB (1,346–1,346) | 498 MiB (498–499) |
| Peak resident memory (diagnostic) | 1,411 MiB (1,343–1,455) | 1,681 MiB (1,675–1,755) | 631 MiB (627–650) |
| CPU time per 1,000 lines (diagnostic) | 7.64 ms | 7.40 ms | 4.20 ms |
| Compiler memory per 1,000 lines (diagnostic) | 1.14 MiB | 1.53 MiB | 0.84 MiB |

The generated project's peak memory is 1.19 times element-web's, inside the factor of 1.5 beyond which it would be investigated.

A second set gave the same counts. Its medians were 6.70 s, 6.54 s and 2.24 s of CPU time, the same compiler memory within 1 MiB, and 1.20 times element-web's peak. Every raw run is recorded: [first set](../calibration/results/2026-12-25-apple-m4-generated-1.json), [second set](../calibration/results/2026-12-25-apple-m4-generated-2.json). Two [earlier](../calibration/results/2026-12-25-apple-m4-1.json) [sets](../calibration/results/2026-12-25-apple-m4-2.json) have the references alone.

**Making the project** takes 2.32 s, 2.23 s of CPU time and at most 69 MiB, for 5,395 files and 32 MB. That includes committing it to Git and reading the packages back to check them. It is preparation, and is never timed as part of a workload.

### Against Playwright

Playwright was not used for tuning. It misses five of the twelve limits itself, though it is a real project. **So passing means "resembles element-web", not "is realistic".**

| | Playwright | Generated | element-web |
|---|---|---|---|
| Instantiations per 1,000 lines | 1,761 | 4,573 | 5,886 |
| Importers, 99th percentile | 46 | 65 | 80 |
| Files affected, median | 14% | 65% | 62% |
| CPU time to check | 2.49 s | 6.51 s | 7.16 s |
| Compiler memory | 498 MiB | 1,346 MiB | 1,069 MiB |

In the first three the generated project is between the two or close to element-web. It stands for a large application with many views, and not for a smaller tool such as Playwright, which costs a machine about a third as much.

### Remaining differences

- **It needs 26% more compiler memory than element-web, and 2% to 9% less CPU time.** Its views accept about 130 properties each, for every type of item, which the compiler keeps track of. In a trial with one event per view instead of 126, it had 2.0 million symbols instead of 3.6 million, and needed 1,046 MiB. element-web has 2.0 million. For compiler memory on its own this may err on the safe side. **It does not show that the whole workload does.** How many agents fit also depends on testing, bundling, Git, peak rather than live memory, and what runs at the same time, and none of that has been compared with a real project.
- **It has 24% fewer types and 22% fewer instantiations per 1,000 lines.** Closing that would have meant code whose only purpose is to be slow to check.
- **It has about half as many test lines,** and the present one about nine tenths, because the number of test files comes from the median of nine projects, and element-web has twice as many.
- **Its code is more uniform than real code.** Modules are built from eleven kinds of operation, with different names, fields and numbers. Anything that gains from repetition, such as compression, may gain more here.
- **It was tuned to element-web.** The import counts follow that project's distribution. The share of views was raised once, after a first version had too few instantiations: about half of element-web's source lines are in files with views.
- **Only type-checking has been compared.** Whether testing and bundling cost what they do in a real project is not known yet.

## What the tests load

Whether the generated tests load what real ones do, by [part C of the design](design-test-cost.md#part-c-provisional-limits). **They do not: two of the seven lines that can be judged "would pass", and together it says "would fail".** They load too few packages, and now too many modules of the project itself. [The design](design-test-cost.md#the-candidate) says what was built and why it falls short. Part C is in evaluation mode. `make calibrate` works it out, prints every line and writes it to the result with `"enforced": false`, and only the twelve limits above decide whether it succeeds.

**[The first project's counts](https://github.com/drewradcliff/redline/blob/118e9731574d43361710541405f50ac1c95f497c/docs/calibration.md#what-the-tests-load), of 2026-12-30, and [each of its test files'](https://github.com/drewradcliff/redline/blob/118e9731574d43361710541405f50ac1c95f497c/calibration/expected/scripts.json) are in the history.** So are those of [the project before linked records](https://github.com/drewradcliff/redline/blob/4ee3b774ffb25a1bc9209d5ca777f39caa9f77e4/docs/calibration.md#what-the-tests-load), and [its test files'](https://github.com/drewradcliff/redline/blob/4ee3b774ffb25a1bc9209d5ca777f39caa9f77e4/calibration/expected/scripts.json), with [a comparison](design-test-cost.md#the-candidate). Everything in this section is about the present one.

Counted on 2026-12-31, macOS ARM64. element-web gave exactly the counts of 2026-12-30 again, and what was executed in it is still from that day. 60 test files of each project, in the order of the SHA-256 of their paths:

| | Generated | element-web | Limit | |
|---|---|---|---|---|
| Own modules, median | 1,297 | 748 | factor of 1.5 | would fail |
| Own modules, 90th percentile | 1,298 | 767 | factor of 1.5 | would fail |
| Package scripts, median | 138 | 2,563 | factor of 1.5 | would fail |
| Package scripts, 90th percentile | 138 | 2,586 | factor of 1.5 | would fail |
| Loaded size of own modules, median | 8,824,134 | 6,309,040 | factor of 1.5 | would pass |
| Loaded size of package scripts, median | 78,869 | 12,164,306 | factor of 1.5 | would fail |
| Share of light tests | 14 of 60 (23%) | 10 of 60 (17%) | 10 points | would pass |
| CPU time of 5, of 15 and of 60 test files | | | factor of 1.5 | **missing evidence** |

**The last three of the ten lines [have not been measured](#the-cpu-time-of-the-tests), so part C cannot pass yet,** whatever the counts say. Once it is enforced, a line without evidence stops a calibration like one that fails.

| 10th / 25th / 50th / 75th / 90th percentile | element-web | Generated | Generated, the workload's own 60 |
|---|---|---|---|
| Own modules | 12 / 110 / 748 / 753 / 767 | 24 / 1,297 / 1,297 / 1,298 / 1,298 | 28 / 1,297 / 1,297 / 1,298 / 1,298 |
| Packages, with the simulated browser | 1,563 / 2,063 / 2,563 / 2,563 / 2,586 | 133 / 133 / 138 / 138 / 138 | 133 / 138 / 138 / 138 / 138 |
| The simulated browser alone | 0 / 468 / 468 / 468 / 468 | 40 at each percentile | 40 at each percentile |
| Test support | 10 / 11 / 27 / 27 / 28 | 1 at each percentile | 1 at each percentile |
| Test runner | 40 for every file | 0 | 0 |
| Light tests | 10 of 60 | 14 of 60 | 11 of 60 |
| Tests that passed | 727 | 1,314 | 1,505 |

Sizes are in [UTF-16 units](#size-and-what-runs), in thousands here:

| 10th / 25th / 50th / 75th / 90th percentile | element-web | Generated | Generated, the workload's own 60 |
|---|---|---|---|
| Loaded: own modules | 1,405 / 2,013 / 6,309 / 6,361 / 6,454 | 155 / 8,824 / 8,824 / 8,831 / 8,840 | 203 / 8,824 / 8,824 / 8,837 / 8,848 |
| Loaded: packages, with the simulated browser | 7,397 / 10,328 / 12,164 / 12,164 / 12,344 | 77 / 77 / 79 / 79 / 79 | 77 / 79 / 79 / 79 / 79 |
| Executed: own modules | 783 / 1,160 / 3,068 / 3,106 / 3,214 | 73 / 4,050 / 4,056 / 4,061 / 4,070 | 102 / 4,051 / 4,057 / 4,067 / 4,072 |
| Executed: packages, with the simulated browser | 2,384 / 3,601 / 4,680 / 4,937 / 5,233 | 47 / 61 / 67 / 70 / 75 | 59 / 65 / 67 / 71 / 75 |
| Functions that ran, not in thousands: own modules | 361 / 733 / 1,646 / 1,764 / 1,886 | 18 / 27 / 46 / 76 / 143 | 22 / 32 / 59 / 107 / 154 |
| Functions that ran, not in thousands: packages, with the simulated browser | 1,240 / 1,702 / 2,290 / 2,803 / 3,274 | 147 / 254 / 321 / 349 / 405 | 253 / 289 / 327 / 363 / 404 |

`make count-scripts` prints the exact figures, and those of the other classes. It also compares what the compiler counts in the generated project. After a deliberate and reviewed change of the generator, `python3 calibration/calibrate.py accept-generated` records both anew without timing anything. The references' records stay as they are. It writes nothing if element-web does not load exactly what is recorded, if a selection is missing, new or in another place, or if the generated project has a compiler error. **What was executed in element-web is one observation:** [it is not the same in every run](#what-is-not-the-same-in-every-run), and no limit or check uses it.

Every file's own row is in `calibration/expected/scripts.json`. It has the counts and sizes, how many tests passed and were not run, and a digest of every test's name and outcome. For the run [without a case](#before-the-first-case) it has the counts, the sizes and how many cases were found, but no digest, as no case has an outcome. For both it has what the files [share](#what-test-files-share) and how often a module was [transformed](#transformations). **Each calibration has to find exactly those, or it writes no result.** Another outcome with the same total is a difference too. CI requires it on all three platforms. Only what was executed in element-web is not in that file.

### Before the first case

**Nearly everything is loaded before any case runs.** Each selection runs a second time with no case selected, by the pattern `(?!)`, which matches no name. That is [initialization](design-test-cost.md#initialization): starting the process, making JavaScript of the source, evaluating modules, the setup files and the simulated page. What the cases add is the first run minus the second, for each file, with its sign. No limit is about either.

| Added by the cases, in 60 files | element-web | Generated | Generated, the workload's own 60 |
|---|---|---|---|
| Own modules | 0 in every file | 0 in every file | 0 in every file |
| Packages, with the simulated browser | 4 in one file, 104,484 units | 0 in every file | 0 in every file |
| Test support | 1 in 17 files, the test's own snapshot, 147,847 units in all | 0 | 0 |

They do add to what runs. 10th / 25th / 50th / 75th / 90th percentile, sizes in thousands of units:

| | element-web, observed | Generated | Generated, the workload's own 60 |
|---|---|---|---|
| Executed without a case: own modules | 782 / 1,153 / 3,055 / 3,074 / 3,125 | 68 / 4,046 / 4,046 / 4,049 / 4,052 | 84 / 4,046 / 4,046 / 4,051 / 4,055 |
| Added by the cases | 0.6 / 2.3 / 13 / 30 / 82 | 4.7 / 6.2 / 8.0 / 13 / 23 | 5.5 / 7.4 / 10 / 21 / 24 |
| Executed without a case: packages, with the simulated browser | 2,380 / 3,594 / 4,669 / 4,671 / 4,710 | 35 / 35 / 36 / 36 / 36 | 35 / 36 / 36 / 36 / 36 |
| Added by the cases | 4.9 / 7.7 / 188 / 405 / 529 | 11 / 26 / 32 / 34 / 39 | 23 / 29 / 32 / 35 / 39 |
| Functions that ran without a case, not in thousands: own modules | 357 / 672 / 1,618 / 1,625 / 1,641 | 0 for every file | 0 for every file |
| Added by the cases | 4 / 16 / 63 / 152 / 225 | 18 / 27 / 46 / 76 / 143 | 22 / 32 / 59 / 107 / 154 |

**None of the generated project's own functions run before the first case.** In element-web's median file 1,618 do. These are percentiles of the differences, which are not the differences of the percentiles. The sign is kept, as nothing rules out a negative one.

**The run without a case has to show that none ran, and that the same files were loaded:**

- **Vitest finds every case and skips it.** All 727 names have to be those of the first run, each skipped or planned, every file skipped, and nothing failed.
- **Node.js's runner says nothing about a case whose name does not match,** so how many there were is not known, and the result says `null`. It reports each file as one passed test with the file's path as its name, exactly as it would report a case of that name. Only the summary of the file's own process tells them apart: every number in it has to be 0. In the first run it has to be the number of cases that were reported.
- **What hooks do is not treated alike.** Neither runner calls the hooks of a group without a selected case. Vitest calls none of a file either, but Node.js calls a `before` outside of any group. The only hook in the generated project cleans the page after a case, so this changes none of these figures.

**Nothing is kept from one run to the next.** Each has a new home and a new directory for temporary files. Vitest writes every transformed module to `node_modules/.vitest-cache` and would use it again, so that directory may not exist before a run and is removed after it, when the files have been compared.

### What test files share

Different scripts that the 60 files load together, how many of them every file loads, at least 30, and one alone. In brackets, how often one is evaluated on average: evaluations in all 60 files, divided by different scripts.

| | element-web | Generated | Generated, the workload's own 60 |
|---|---|---|---|
| Own modules | 1,007 / 11 / 751 / 157 (29.1) | 1,328 / 0 / 1,297 / 27 (45.2) | 1,331 / 21 / 1,297 / 31 (48.1) |
| Packages, with the simulated browser | 2,692 / 1,162 / 2,563 / 16 (52.2) | 138 / 76 / 138 / 0 (57.8) | 138 / 76 / 138 / 0 (57.9) |
| The simulated browser alone | 468 / 0 / 468 / 0 (54.0) | 40 / 0 / 40 / 0 (56.0) | 40 / 0 / 40 / 0 (56.0) |
| Test support | 47 / 10 / 27 / 19 (25.9) | 1 / 0 / 1 / 0 (56.0) | 1 / 0 / 1 / 0 (56.0) |

- **Without a case it is almost the same.** Only element-web's differ, by 4 package scripts and 17 of test support, each loaded by one file.
- **The same script** is the same file, and the same query if Vite made something else of it. The two kinds [without a name](#what-the-definitions-leave-open) go by what made them. The text may differ: that of 5 of element-web's scripts does, because [Vite transformed them twice](#transformations).
- **An average above 1 is no repetition within a process.** Each file has its own process or worker, which evaluates everything again. Only 1 evaluation of the 173,413 in element-web's 60 files was a second one in the same worker.
- **The result has the whole distribution,** `loaded_by`: how many scripts exactly 1, 2, up to 60 files load. The figures above follow from it, and it has to add up to the rows of the files. Which scripts they are is not in it. Node.js's own modules are left out, as their evaluations are not known.

### Transformations

How often a tool made JavaScript of a module, as V8 counted the calls:

| | element-web, by Vitest | Generated, by Node.js | Generated, the workload's own 60 |
|---|---|---|---|
| Transformations | 1,621 | 60,183 | 64,087 |
| Different scripts among those that were loaded | 1,291 | 1,389 | 1,392 |
| How often a test file loaded one | 40,408 | 60,183 | 64,087 |

The runs without a case have the same figures. **Vitest shares a transformed module between the test files that use the same Vite environment.** In this pinned setup of element-web there are two: the 54 test files with a simulated browser use one, and the 6 without use the other. 330 modules were needed in both and transformed twice. Another project or version can have other environments.

- **Node.js:** the calls of the function that removes types, in each process. The three functions that every text goes through there have to agree. **V8's coverage can miss calls of a function that V8 has optimized:** in processes that removed types from more than about 400 modules, two of the three had fewer calls than the third, which had exactly one for each module. So `loaded_scripts.py` starts Node.js with `--no-opt --no-maglev` when it counts the generated project. In 184 processes compared, all three then agreed. No command that is timed gets these arguments, and element-web's do not either. It can be more often than there are scripts: without a `type` in `package.json`, Node.js does it again to find out what kind of module it has. The generated project has one. The result has the number for each file.
- **Vitest:** the calls of Vite's `loadAndTransform` in the process that starts the workers. Vite calls it only when it does not have the result yet. The function is known by its file, which is a pinned one, its name and its whole first line. Vitest also keeps a file for each transformed module, with a note that says which it is. Each has to be a real file, and to name one in its own place in the copy. **There have to be as many as calls,** and every transformed module that a test file loaded has to be among them. One is Redline's own reporter, which is not counted. No worker may have removed types besides.
- **Whether a script was transformed** is seen from its text: Node.js adds the script's URL, and Vitest its note. A text with only half of such a mark stops the count.
- **Not counted:** what Vite does to read the project's own settings files before the tests, and packages that Node.js loads as they are.

### How they are counted

`calibration/loaded_scripts.py` runs each selection twice, with its cases and [without one](#before-the-first-case), after the last timed run, with Node.js's V8 coverage. **It reads no clock and no resource usage.** The tests have no network, as [those of the held-out reference](#how-the-tests-run), and nothing of that reference is run or counted here. The tests of both projects run in copies. element-web needs one anyway, because three of its sibling packages have to be built first.

**The files that the tests use are checked, not only those that they were copied from.** Before anything in the copy runs, it has to hold exactly the files that were compared with the pins. After each run, all of those have to be unchanged, permissions included. Besides them there may only be three links to the TypeScript that the lockfile installs, what the three builds made, unchanged since, and Vitest's own `node_modules/.vitest-cache`, which did not exist before. The copy of the generated project has to be the same as the original before the tests, and both have to be unchanged after each run. `calibrate.py accept` and `accept-generated` check all this too, before they record anything. A file that a test changes and puts back is not noticed.

- **A script is a file that V8 compiled,** once for each test file that loads it. Its class is the first that fits in [the design's table](design-test-cost.md#classes-of-modules). An image that Vite turns into a component counts apart from the same image as a file.
- **An evaluation is each time that a script ran from its top.** V8 lists a script once and counts this at its top. In element-web's 60 files only one script was evaluated twice, a helper. For Node.js's own modules it is not known, because some run before coverage starts.
- **What is not certain stops the count:** a script that fits no class or is not a file in its own place, a process that ran two test files, a test file without coverage or with two, a process too many, and any test that fails.
- **The generated project is counted before the workload's edits,** which change no import. The workload's own files are worked out again from its imports, and have to have the digest that `validation/validate.py` records.

### Size and what runs

**Sizes come from the text that V8 compiled,** and never from a file on the disk. `calibration/script-texts.cjs` runs first in every process and worker, and asks Node.js's inspector for the text of each script. A text belongs to a script of the coverage only if the process, the worker, the script's number, its URL and its length all agree. Its SHA-256 is checked when it is read. Anything else stops the count. The texts are deleted with the copies and no part of one is published.

- **Loaded size** is the length of that text in UTF-16 units, as V8 counts it, once for each different script. An emoji has two.
- **Only a source map comment at the end is left out:** `sourceMappingURL` as [ECMA-426](https://tc39.es/ecma426/) defines it, in a line or block comment, inline or not, if nothing but whitespace and comments follows. In a module that Vitest puts into a function, the two braces that close it may follow as well. `calibration/source-map-comments.cjs` finds them, and V8 decides whether the characters are a comment there or part of a string, a template, a regular expression or another comment. The end of the line stays. In element-web's median file this takes out 31,698 units, all from packages.
- **Everything else that a tool adds counts,** because V8 is given it and it is no source map: the function around each module, `sourceURL` from Node.js, and `vitestCache` from Vitest. **`vitestCache` alone is 647,168 of the 6,309,040 units of own modules in element-web's median file, 10%.** It holds Vitest's notes about the module, in Base64.
- **Executed size** is the part of the loaded size in functions or blocks that ran at least once. Of the ranges that V8 gives for a character, the innermost decides. A function that ran inside code that did not run counts, and so does the code after a branch that was not taken. V8's ranges for the static and the other fields of a class can overlap: there it is enough that one ran. Any other overlap stops the count.
- **A function counts once** for each test file if it ran at all, with or without a name. The top of a script is not a function. What V8 lists as one counts: the function that Vitest puts around a module, and those that set up the fields of a class.
- **A script that is evaluated twice** has its size once. What ran is what any evaluation ran. Two different texts for one script would stop the count.
- **Node.js's own modules have no size here,** because what ran of them before coverage starts is not known. WebAssembly has none either: V8's coverage does not list it. Nor does it list a script that was compiled and never run.

### The place of the copies

**The length of the project's path is part of these sizes.** Node.js writes the whole path into every script that it removes types from, and Vitest writes several into each module. A path that is 10 characters longer makes element-web's median of own modules 38,580 units bigger (0.6%), and made the first generated project's 270 (0.2%).

So both projects are copied to a new directory below `/var/tmp`, whose real path has 32 characters on every system, for example `/private/var/tmp/redline________`. Only its own user can open it. The result records that length as `root_units`. Checkouts with other paths gave the same sizes.

- **Nothing above that directory may change what the tests load.** Node.js and the tools look for packages and settings in every directory above a file, and other users can write to `/var/tmp`. If one of those directories has a `node_modules`, a `package.json` or the settings file of a tool in use, in upper or lower case, there is no count. This is checked before and after. A script from outside of the copy stops the count in any case.
- **It is removed when the count ends,** also when it fails. One that was stopped with `SIGKILL` stays and can be deleted.

### What is not the same in every run

**What element-web's tests execute differs a little between runs of the same files.** Four complete runs on 2026-12-30 on one Mac, three of them while another one ran:

| Class | Executed size: files that differed, most | Functions that ran: files that differed, most |
|---|---|---|
| Own modules | 2 of 60, 1,435 units (0.04% of that file's) | 1, 12 functions |
| Packages | 30, 3,465 units (0.08%) | 12, 4 functions |
| Simulated browser | 2, 158 units (0.01%) | None |
| Test files, test support | None | None |
| Runner | 36, 378 units (0.1%) | 31, 2 functions |

Without a case, three runs differed only in the runner: 10 of 60 files, at most 275 units and 1 function. The counts and loaded sizes were the same in all of them.

The medians were the same in all four, and one 90th percentile was not. Why it differs was not examined. **So these two figures of element-web are published for every file as they were observed, and are not compared with a record.** The result says so with `"observed_only"`, and there is no tolerance. Everything else was the same every time: the loaded size of every class in every file of both projects, and what was executed in the generated one. Those have to be exactly the recorded ones.

### What the definitions leave open

It was decided like this:

- **The runner is `vitest`, `@vitest/*` and `vite`,** as the design says. Four packages that only these load, with 8 scripts in every test file, therefore count as packages: 0.3% of the median.
- **Images and style sheets that a module imports are own modules,** since they are tracked source and V8 compiles what Vite makes of them. The median test file loads 18.
- **Two kinds of script have no name,** because a program made them from text. V8's coverage tells only their length, which other text can have too. So their [text](#size-and-what-runs) decides. Every character has to agree with one of two: the snapshot file of the test itself, which is test support, or one line of happy-dom, which counts with the simulated browser. Any other stops the count, and so does one whose text is not known.
- **Node.js's own modules are published in a result, but not compared** with a recorded number. What notes the texts adds some of them, the inspector above all. It is itself left out, and changed no other count.
- **The share of light tests is compared by the counts,** so that exactly 10 points apart is within the limit: 6 of 60 files.

The [first count](design-test-cost.md#the-finding) had 775 own modules, with test support among them, and 2,560 package scripts. In 6 of the 60 sampled files of element-web no simulated browser is loaded. The design, from reading the source, says that all have one.

### Not measured yet

Any time, that of initialization included. The tool for part C's three lines about CPU time is built, and is described next. **No session has been run, and `validation/part-c/` does not exist yet.**

## The CPU time of the tests

`validation/timing.py` does what [the design declares](design-test-cost.md#how-the-times-are-measured), and nothing else does. No calibration, benchmark or CI job starts a session.

```sh
make part-c-session MACHINE=mac-m4      # one whole session, only after it was approved
make check-part-c                       # every published session, worked out again from its samples
python3 validation/timing.py check SESSION.json      # the same for any session
python3 validation/timing.py report SESSION.json     # every sample, and the medians of a complete session
python3 validation/timing.py import SESSION.json     # check it, then copy it to validation/part-c
python3 validation/timing.py evaluate SESSION.json   # the ten lines of part C, with its times
make test-part-c                        # tests of the tool: only stand-ins run
```

Of the references it needs only element-web, which an earlier `make calibrate` or `make count-scripts` has installed.

### What a session does

- **Six commands, 42 times:** 5, 15 and 60 test files of each project, in one warmup round and six measured ones. For element-web they are the first ones by the SHA-256 of their paths, and for the generated project the workload's own. Within the measured rounds every command is once in every position and follows every other one once. The warmup has the order of the last round.
- **The generated project is as the workload leaves it:** a new worktree after the last edit, whose module must be the one that the workload makes.
- **Nothing starts with other inputs than the pinned ones.** The tools are compared with their pins first. Of the generated project every file is read, its packages included, because the generator's own report is not enough. Both projects are compared again when everything is prepared, and nothing that the tests would look for may lie beside or above them.
- **The figure** is user plus system time from `wait4`, of the command and of every process that was waited for. A command's figure is the mean of the middle two of its six samples. Part C judges the ratio of two such figures, and exactly 1.5 is within the limit.
- **Every command starts cold.** It gets a new, empty home and temporary directory. Vitest keeps transformed modules in `node_modules/.vitest-cache` even with `--no-cache`, so this is deleted after every command. Nothing is done about the operating system's own file cache.
- **After every command** all of it is compared again: Redline's files, commit and programs, Node.js, the copy of element-web and the generated project. The outcome of every test file has to be the [recorded one](#how-they-are-counted).
- **The conditions are those of a [validation set](validation.md#conditions),** checked by the same code: a declared physical machine, mains power, and a load below a quarter of the CPUs before each command, for which it waits up to 10 minutes. There is no option to skip any of this.
- **Times are shown only at the end,** so that nobody can stop a session because of them.

**The cold cache is a choice that the design does not make.** An agent's second run would find Vitest's cache warm. What that changes has not been measured. The choice has to be approved before the first session.

### What ends a session

A wrong outcome, a command that takes over 10 minutes, a changed file, a condition that no longer holds, a process that outlives its command, Ctrl-C, `SIGTERM` or `SIGHUP`. So does a program from the preparation that has not ended before a command, waiting and looking at the files for more than 10 minutes before one, and a reading that fails. **The session is then void.** It keeps every command that ran, says why it ended, and has no median. A CPU time or condition that is not known is null. If the tool itself is killed, the file stays as "in progress", which is no evidence either. If that happens when all 42 commands had run, nobody can tell whether the session was complete: it is not sound, and no other one starts until a person has looked at it.

No session replaces another, nothing is written through a link, and a complete session of the same machine, commit of each project, packages, tools and test files is never repeated. The next session names all earlier ones, and `make check-part-c` fails if one of them is not published. What a failed command printed stays in `results/part-c-logs`, and is never published.

### From a session to part C

`check` trusts no summary. It works out the plan, the outcomes, the order of events, the conditions, the medians and the verdicts again from the samples. Then it compares the session with **the commit that it names:** the programs that measured, what Redline was built from, and the packages, tools, compiler, test files and outcomes that were pinned there. What this checkout pins now does not matter, so an old session stays sound, and `check` only says that it is not about the present projects. One that its own commit contradicts is refused everywhere.

**This needs the commit.** In a checkout without the whole history `check` fails and says so, and CI therefore fetches all of it. `import` and `evaluate` refuse such a session as well.

`evaluate` also requires that the session is complete, is the Mac's, is the only complete one of its kind, and is about the projects, packages, tools and outcomes that are pinned now. Its commit must be in the history of this checkout. Every earlier session has to be here, and no other file of the same name may differ. **Otherwise the three lines stay "missing evidence".** It prints the ten lines and enforces none: `make calibrate` does not read sessions, and enforcement still comes [with the heavier tests](design-test-cost.md#evaluation-mode-first).

The ThinkPad's session is only for review, and `evaluate` refuses it. On Linux a session uses [the validation tool's own reading of power](validation.md#how-the-conditions-are-checked). Redline's has to agree with it before the session and before the first command, and the session is refused when a fact about power cannot be read. It lists no processes there, so it does not depend on that either.

### What a session cannot show

- **A process that nobody waited for.** Its CPU time is in no figure. On Linux every such process is found: it becomes a child of the tool, which makes sure that it has none before each command. On macOS one is found while it is in the command's group, or while it still runs from Node.js or the copies. One that left the group and ended before the command did is missed.
- **A file that was changed and put back** during a command.
- **Forgery.** Each attempt has a digest over everything before it, and so has the end of the session. This finds accidents and careless edits. It is not a signature: whoever makes new digests can also shorten a session or call it void.
- **What the compiler and the built programs were.** The compiler's version is compared with the commit. Its digest, those of the built programs and that of what element-web's build made are only recorded, because no commit holds them.
- **Why a command cost what it did.** Both runners write their outcomes through a small reporter, which is part of the cost.
- **That it was this ThinkPad:** only its processor, number of CPUs and system are declared. Its model and memory are recorded, not required.

### What was not tried

The tool has only ever run stand-ins: small programs in place of the package manager, Vitest and Node.js's runner. It has not run on the ThinkPad at all. So it is not known how long a session takes, or whether every one of the 42 real commands passes. The outcomes recorded for the generated project are from before the workload's edits. The edited module has the same tests, but if one behaved otherwise, the first command would end the session as void.

**Two diagnostics need tools of their own.** The time of initialization needs separate runs without instruments, like these: the counts [before the first case](#before-the-first-case) say nothing about time. Memory needs runs in which processes are listed, and no time from such a run is ever used.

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

## The held-out reference

[Tailwind CSS](https://github.com/tailwindlabs/tailwindcss) v4.3.5 is kept apart, to show later [how far a result carries](design-test-cost.md#references) beyond element-web. The generator is never tuned to it. **So nothing about what its tests cost is collected, by anyone, until the generator meets part C:** no time, memory, coverage, initialization or count of modules.

```sh
make setup tools
make held-out         # installs it once, then runs its tests without a network
make test-held-out    # tests of the tool itself, some with real defects in a copy
```

It has pins (`calibration/held-out.json`) and a program (`calibration/held_out.py`) of its own, because `make calibrate` measures every project in `references.json`. The program reads no clock or resource usage. Vitest's own reporters show durations, so a small one passes on names and outcomes only, and a report with any other field is refused. Vitest's cache of durations is off.

**The tests do the same on macOS ARM64, Linux x86-64 and Linux ARM64.** CI requires it.

| Selection | Tests that pass | Not run | SHA-256 of the paths |
|---|---|---|---|
| 5 files | 1,947 | 0 | `2a29fe4c…` |
| 15 files | 3,927 | 1 | `66728b7e…` |
| All 44 files | 5,211 | 1 | `e684c983…` |

`calibration/expected/tailwindcss.json` has the whole hashes, and for each file the number of tests and a hash of every test's name and outcome. The test that does not run is skipped by the project itself.

### What is pinned

- **The project:** its commit, its lockfile and pnpm 11.9.0, the version that the project itself asks for. Another version would try to download that one and start it unchecked. Every file is compared with the commit's own contents, not only through `git status`: Git's index can mark a file so that a change to it is overlooked. The references that `make calibrate` measures are checked in the same way.
- **The record of outcomes:** it names the commit that it was made from, and is refused for any other.
- **The installation:** exactly the lockfile, with install scripts and pnpm's hook file off, and only what the package and the root need. Every file and link is hashed before and after the tests, and the hash is recorded for each platform. Two installations in different places gave the same one. File permissions are not covered, and neither are three things that pnpm writes differently each time and nothing here reads: `.bin`, `.modules.yaml` and `.pnpm-workspace-state-v1.json`.
- **The selections:** the unit test files of `packages/tailwindcss` in the order of the SHA-256 of their path below it, as for element-web. The first 5, the first 15, and all 44. Vitest has to find the same 44. Only `tests/ui.spec.ts` is left out, which needs a browser.

### How the tests run

- **Without a network.** macOS's `sandbox-exec` denies it. On Linux a kernel filter refuses to make any socket, which needs no privileges. Each check first shows that a server on the same machine can be reached without the restriction, and not with it.
- **With the project's own Vitest settings,** except that a test may take 5 minutes instead of 5 s where the project sets no limit itself. An outcome should not depend on how fast the machine is. One file sets its own limit of 25 s, which stays.
- **Snapshots are never written.** A missing or different one is a failure.

### Differences between platforms

- **Native programs differ, outcomes do not.** Vitest 4 uses Vite 8, which transforms every file with Rolldown. Some tests format CSS with `lightningcss`, which the project patches to choose its program differently. Both are ready-made in the lockfile for each platform. This is why each has its own hash.
- **The hashes for Linux come from CI.** Installing for Linux on a Mac gave the same ones, once the packages for musl, another C library, were removed. pnpm adds those there because it cannot tell which library is meant.
- **Nothing in Rust has to be built.** Only two benchmark files use the project's own scanner, and no test does.
- **Only Linux with glibc** is recorded, as for Redline's other tools.

### Limitations

- **The 5 files are uneven:** one of them, `canonicalize-candidates.test.ts`, has 1,897 of the 1,947 tests. The order was fixed before that was known, and stays.
- **Some tests shuffle their input at random.** They passed in every run so far, but that is no proof for every order.
- **The first installation needs GitHub and the npm registry.** pnpm also asks the registry whether each version in the lockfile is still acceptable, so it could one day refuse a version that these hashes accept.
- **How long the CI job takes can be seen on GitHub.** It must not be used.

## Changing a reference

Edit `calibration/references.json` and remove the reference's `installed_sha256`. Run `make installed-baselines` on each of the three platforms and add the digests; for those without a machine, add it for a while as a step of the CI job that calibrates, before anything is measured. Then delete `.toolchain/calibration`, run `make calibrate` (which will stop), then `python3 calibration/calibrate.py accept`. Review the change in `calibration/expected/` before committing it: those files are what later runs are held to.

The held-out reference is replaced only if it cannot be installed or its tests cannot pass, only after review, and only before any of its costs is known. Its record is made with `python3 calibration/held_out.py accept`, once on each platform.
