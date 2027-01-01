# Design: tests that load what real tests load

**Status: approved in review. Steps 1 to 3 of the [order of work](#order-of-work) are built, but for the times. Of step 4 there is [a candidate](#the-candidate), which does not meet part C.** No time has been measured, and part C is not enforced. Approved are heavier, meaningful dependencies that run, a test setup, and more imports at run time, with the pinned Node.js kept as the test runner. It answers the [open question](validation.md#what-is-left) of what the tests of the [TypeScript workload](design-typescript-workload.md) should cost.

No limit or rule in force changes. All twelve [calibration limits](design-typescript-workload.md#what-must-match) stay and have to hold again.

## The finding

*About the first generated project, before step 4. [Its detailed counts](https://github.com/drewradcliff/redline/blob/118e9731574d43361710541405f50ac1c95f497c/docs/calibration.md#what-the-tests-load), and [every test file's](https://github.com/drewradcliff/redline/blob/118e9731574d43361710541405f50ac1c95f497c/calibration/expected/scripts.json), are in the history.*

Sixty generated test files use 15.0 s of CPU time. Sixty of element-web's use 78.1 s, [5.2 times as much](validation.md#2-is-the-mix-realistic-not-shown-and-partly-contradicted), and only 11% of that is running the cases. The rest is getting ready to run them. A first count with Node.js's V8 coverage, of the same 60 files of each, shows why:

| Loaded by one test file | element-web: 10th percentile, median, 90th | Generated |
|---|---|---|
| The project's own modules | 23 / **775** / 794 | 23 / **35** / 75 |
| Their size, million characters | 1.4 / **6.5** / 6.7 | 0.1 / **0.2** / 0.5 |
| Scripts from packages | 1,561 / **2,560** / 2,583 | **3** |
| Their size, million characters | 7.4 / **12.2** / 12.4 | under 0.01 |

**The generated tests are cheap because they load almost nothing.** Of the project's 300 packages, only three have code that runs. Its modules mostly refer to each other with `import type`, which is gone when the code runs.

*Exploratory.* These counts came from a throwaway script, before [the definitions below](#what-is-counted). They count test helpers as own modules. The sizes are what V8 was given, which may include source maps that Vitest appends. They will be counted again, and may change.

## What will be built

**Match what is loaded, and let the cost come out as it does.** Pinned Node.js stays the runner, and Vitest never becomes part of Redline.

1. **Packages with code that runs,** generated like the rest: a simulated page, a view library, and what such libraries need. Nothing is copied from a real package.
2. **A setup file for the tests** that prepares the simulated page. It loads none of the project's own modules, because otherwise every test would depend on the edited one.
3. **More imports that remain at run time.** Where a module really uses another, `import type` becomes an ordinary import.

### Dependencies have to do something

A count can be reached by padding, and then it means nothing. So:

- **Every generated package module has a purpose that a test can see.** The page has elements, attributes, selectors, events and text output. The view library renders, updates and cleans up. Others parse, format, validate, store and schedule.
- **Forbidden:** padding, loops or repeated work that only take time, imports that nothing uses, comments or data that only add size, and copies of a module under another name.
- **A module may be loaded by a test that does not call it,** because its package's index brings it in. That is normal in real packages. But some test in the whole suite must call it, and depend on what it returns.

| Check, in `make check-project` | What fails it |
|---|---|
| Unused imports | An imported name that is not used as a value, in the project or a package |
| Unused modules | A package module of which no function runs in the whole suite, by coverage |
| Behavior | A fixed sample of package modules, one of each kind at least, each given a wrong result in turn. Each must make a test fail |
| Copies | Two modules that are the same after their names are made alike |

**If honest code does not reach the counts, the shortfall is reported and comes back for review.** It is not filled up.

### The candidate

Built as described here, and **not enough for part C.** Counted without timing, on 60 files of each project by SHA-256 ([all counts](calibration.md#what-the-tests-load)). Linked records were added in a second step, and the column before it is what [the commit before that step](#the-step-before) recorded:

| Part C | First project | Before linked records | Candidate | element-web | Limit | |
|---|---|---|---|---|---|---|
| Own modules, median | 26 | 77 | 1,297 | 748 | factor of 1.5 | would fail, **now above** |
| Own modules, 90th percentile | 48 | 727 | 1,298 | 767 | factor of 1.5 | would fail, **and would have passed before** |
| Package scripts, median | 3 | 126 | 138 | 2,563 | factor of 1.5 | would fail |
| Package scripts, 90th percentile | 3 | 126 | 138 | 2,586 | factor of 1.5 | would fail |
| Loaded size of own modules, median | 161,789 | 484,681 | 8,824,134 | 6,309,040 | factor of 1.5 | **would pass** |
| Loaded size of package scripts, median | 3,881 | 72,848 | 78,869 | 12,164,306 | factor of 1.5 | would fail |
| Share of light tests | 59 of 60 | 33 of 60 | 14 of 60 | 10 of 60 | 10 points | **would pass** |
| CPU time of 5 test files | | | | | factor of 1.5 | **missing evidence** |
| CPU time of 15 test files | | | | | factor of 1.5 | **missing evidence** |
| CPU time of 60 test files | | | | | factor of 1.5 | **missing evidence** |

So two of the seven lines that can be judged would pass instead of one, but they are others. The ten calibration limits that need no timing [still hold](calibration.md#the-present-project).

**What was built:**

- **Nine packages with code that runs,** in 138 modules: `page-kit` simulates the page, `view-kit` renders, updates and cleans up, `route-kit` opens linked records, and the others hold data, stores, scheduling, validation, text and the tests' own helpers. The other 300 packages, of 309, are only read by the compiler.
- **`test/setup/page.ts`** opens the page and cleans it after each case. It imports no module of the project. Tests without a view do not load it.
- **A link is loaded where it is used.** A module that describes, reports or shows an item also shows what it is linked to, so it imports a function of each of those modules. Other modules keep `import type` for their later links, but for services.
- **People can open what an item is linked to,** go on from there, and go back and forward. An address that leads nowhere says so, also when the last link is gone. A card shows this, and every service has a page that leads on, with or without a card of its own.

**Why it misses part C:**

- **Own modules: nearly every test loads all services.** The 680 services form one import cycle. Each one's page needs the modules it is linked to at run time, so whoever reaches one service loads all 680, and 617 shared modules with them. 46 of the 60 files do, which are those about services and features. The other 14 are about shared data and load at most 54. **Nothing lies in between.** In element-web 14 of 60 load between 100 and 700.
- **Packages.** Nine libraries written for this project are not the hundreds that an application installs. Nothing was added to fill the gap. The number of scripts and the amount of code are two different shortfalls:

  | Median of a test file | Candidate | At least, for the limit | |
  |---|---|---|---|
  | Package scripts | 138 | 1,709 | 12.4 times as many |
  | Their loaded size | 78,869 | 8,109,538 | 103 times as much |

  The 90th percentile needs 1,724 scripts.

**What the service pages are worth, and what they cost.** Without them, a service that has no card would be a dead end, and 463 of the 680 have none. So people can go on from each, and the tests follow such links. The price is the cycle above, which is loaded at once because ordinary imports are. Loading a page only when somebody opens it would avoid that, but would make opening a record asynchronous, which was not wanted here. Review chose to keep the pages and report the overshoot.

**What still leads nowhere:** features and shared data without a card have no page of their own. They can be opened, but not followed further. Of the 208 links that go from a feature with a card to another feature, 146 end at one like that.

**Recommendation: keep this a draft, and do not enforce part C or time it for acceptance yet.** The counts come first, and five of seven miss. Two things need a decision, and neither should be settled by adjusting the generator until the numbers fit:

1. **Whether one cycle that is loaded as a whole stands for an application.** It resembles element-web's [in the compiler's view](calibration.md#the-present-project), but not in what a test loads.
2. **Whether the gap in packages can be closed at all** with code that does something. Honest additions have moved it from 126 to 138 of at least 1,709. If not, the claim has to change: either part C's package lines are reviewed for what they are meant to protect, or the [fallback](#not-chosen) applies, and results say what their tests do not stand for.

#### The step before

Commit `4ee3b774ffb25a1bc9209d5ca777f39caa9f77e4` has the project before linked records, `3b5136fdd378f9cc3d32a54708f9649395442b98`, and everything recorded about it: [what its tests load](https://github.com/drewradcliff/redline/blob/4ee3b774ffb25a1bc9209d5ca777f39caa9f77e4/docs/calibration.md#what-the-tests-load), [every test file's row](https://github.com/drewradcliff/redline/blob/4ee3b774ffb25a1bc9209d5ca777f39caa9f77e4/calibration/expected/scripts.json), [its compiler counts](https://github.com/drewradcliff/redline/blob/4ee3b774ffb25a1bc9209d5ca777f39caa9f77e4/calibration/expected/generated.json) and [its selections](https://github.com/drewradcliff/redline/blob/4ee3b774ffb25a1bc9209d5ca777f39caa9f77e4/docs/design-typescript-workload.md#which-tests-are-related). To make that project again, or count it, check out that commit and use its own tools:

```sh
git show 4ee3b774ffb25a1bc9209d5ca777f39caa9f77e4:calibration/expected/scripts.json    # only to read it
make setup tools count-scripts    # in a checkout of that commit
```

**The 60 files by SHA-256 are the same ones in both,** and so are the paths of all 401 test files. The workload's own 60 are not: 37 are in both, because more files load the edited module.

## What is counted

From V8 coverage of each test file's own process or worker, in runs that are never timed. The same program counts every project.

### Classes of modules

The first that fits. A script that fits none stops the count.

| Class | What | Part C |
|---|---|---|
| Built in | `node:` modules | No, published |
| Runner | The test runner and its tools, by a list of package names for each project. For element-web and Tailwind CSS that is Vitest and Vite. Node.js's own runner is built in | No, published |
| Test | The test file itself | No, published |
| Test support | Setup files, helpers and mocks in the project's test directories | No, published. The first count had these among the own modules |
| Environment | The package that simulates the browser | Counted with packages, and published apart |
| Own | The project's tracked source, and what its build makes from it, sibling packages included | Yes |
| Package | Everything else under `node_modules` | Yes |

### Sizes

- **Loaded size:** the length of the script as V8 compiled it, after types were removed or code was transformed, **without a source map comment at its end.** V8 counts UTF-16 units, so these are characters, and not bytes on disk.
- **Executed size:** the part of that in functions or blocks that ran at least once.
- Both, and the number of functions that ran, are given for each class. A script evaluated twice in one process counts once as a script and twice as an evaluation.

### Initialization

**Everything before the first case starts:** starting the process, removing types, evaluating modules, the setup file and creating the page. It is measured as a run in which no case is selected. What the cases add is the full run minus that one, for counts and for CPU time.

### Shared dependencies

For a selection of test files: how many different scripts they load together, how many of these are loaded by every file, by at least half, and by one alone, and how often a script is evaluated on average. In the first count, 1,160 of 2,689 package scripts were loaded by all 60 files.

**What is shared differs between runners.** Node.js starts a process for each file, which shares nothing and removes types again. Vitest transforms modules in one process, and the test files share the results. So the number of transformations is published for each. *Counted since:* a result is shared by the files that use the same Vite environment. In the pinned setup of element-web there are two, so [some modules are transformed twice](calibration.md#transformations), however many files load them. This difference stays, because Node.js stays, and it is a reason not to expect equal parts even where sums agree.

### Distributions, light tests included

A median hides that real suites have small tests too. In element-web's 60 files, 10 load fewer than 100 own modules.

- Published for every count: the 10th, 25th, 50th, 75th and 90th percentile, and every file's own row.
- **A light test loads fewer than 100 own modules.** Their share is part of part C, so that heavy tests alone cannot meet it.
- Both projects are sampled alike, in the order of the SHA-256 of their paths. The workload's own selection is counted as well and published next to it, because its files are chosen for being close to the edit.

## References

| | Project | Version | Commit | Role |
|---|---|---|---|---|
| Primary | [element-web](https://github.com/element-hq/element-web) | v1.12.38 | `61a61fea4fe40a2286908069f552eba017a25519` | Part C is judged against it |
| Held out | [Tailwind CSS](https://github.com/tailwindlabs/tailwindcss) | v4.3.5 | `9b2c925c19aae46ff4f9cf54a2fa6d2dbac7fa19` | **Never tuned against.** Shows how far the result carries |

**The held-out project is chosen and pinned before the generator changes.** Tailwind CSS was the candidate. This is from reading its source at that commit, before anything was run:

| | element-web | Tailwind CSS, `packages/tailwindcss` |
|---|---|---|
| Kind | Application with many views | Library: a compiler for style sheets |
| Test files that qualify | 830 | **44,** after leaving out one that needs a browser |
| Simulated browser | In all 60 sampled files | None |
| Own modules reached by a test file, median | 775 loaded | 58, following imports in the source |
| Test files with at most 5 own modules | Not counted | 13 |
| Runner | Vitest | Vitest |
| License | AGPL-3.0 or commercial | MIT |

It is one of the [nine projects](design-typescript-workload.md#the-project) behind the workload's size, has a pnpm lockfile, and is about as unlike element-web as a TypeScript project with ordinary unit tests gets.

- **It has no 60 files.** It is compared at 5, 15 and all 44, and nothing is said about it at 60.
- **One of its files has 31,755 lines of tests.** Results are therefore given for each file too, and the sample's order is fixed by hash like element-web's.
- 14 of the 44 load `lightningcss`, a native program that comes ready-made for all three platforms in the lockfile, with a patch by the project. The tests in its other packages, some of which need a Rust build, are left out.

**It meets the conditions set for it,** [without anything being timed](calibration.md#the-held-out-reference): it installs from its lockfile with scripts off, using a pinned pnpm, and all 44 files pass without a network and with the same outcomes on all three platforms. **It can be replaced only if that stops being so, and only before any of its costs is known.**

How it is used:

- Its counts and costs are published next to the others, and no limit applies.
- They are looked at only after the generator meets part C against element-web. The generator is not changed because of them.
- **What may be claimed is fixed now.** If the generated tests are within a factor of 1.5 of Tailwind's CPU time for each file as well, the workload may be said to resemble both. If not, every result says that its tests stand for an application with many views, and that a library's cost less or more by the measured factor.

## Part C: provisional limits

Against element-web on the same machine, with calibration's factor of 1.5. **Provisional:** they are fixed before the generator is changed, and only review can change them.

| | Limit |
|---|---|
| Own modules, and package scripts, loaded by a test file: median and 90th percentile | factor of 1.5 |
| Their loaded size: median | factor of 1.5 |
| Share of light tests | 10 percentage points |
| CPU time of 5, 15 and 60 test files, each | factor of 1.5 |

**Published without a limit:** the other percentiles, executed size, functions that ran, sharing, transformations, the parts of the CPU time, wall time, and the memory of all processes at one moment. Memory beyond a factor of 1.5 is brought to review, as peak memory is today.

**The counts come first and the times after.** If the counts hold and a time does not, the design comes back for review. Nothing is added only to spend time.

### How the times are measured

Declared here, before anything is measured. [The tool that does it](calibration.md#the-cpu-time-of-the-tests) is built, and no session has been run:

1. **Conditions** as for a [validation set](validation.md#conditions): physical, idle, mains power, load below a quarter of the CPUs before each command.
2. **Six commands:** 5, 15 and 60 test files, of each project. For the generated one these are the workload's own selections.
3. **One warmup round and then six measured rounds,** in a balanced order: every command is once in every position, and follows every other one equally often.
4. **CPU time** is that of the whole process tree, from the system when it ends. The figure is the median of the six. The ratio of the two medians is judged.
5. **Every raw sample is published,** in order, with load and power before and after each command, the digests of the programs that measured, and the outcomes of every test. A wrong outcome ends the session.
6. **No instrument runs in a timed command.** Coverage, process lists and memory have separate runs, which are marked as such and never give a time.
7. **A complete session is not repeated because of its result.** Failed and interrupted ones are published as void.
8. The Mac's session decides. The ThinkPad's is published, and a ratio beyond 1.5 there is brought to review.

The [origin of exploratory data](validation.md#where-a-new-result-comes-from) is now recorded by `costs.py`. `validation/timing.py`, which measures part C, records the same. Process trees on Linux have to be recorded before any memory figure from there.

### Evaluation mode first

The generated project fails part C, and `main` must not have a calibration that always fails. So part C arrives **in evaluation mode:**

- `make calibrate` works it out, prints each line as "would pass" or "would fail", and writes it to the result with `"enforced": false`. Its exit status depends on the twelve old limits only.
- CI requires the exact counts, which are the same everywhere, and never the times. What element-web's tests execute [is not the same in every run](calibration.md#what-is-not-the-same-in-every-run), so it is published and not required. No limit uses it.
- **The pull request that makes the tests heavier turns enforcement on,** when all of part C is met and reviewed. [The candidate](#the-candidate) does not meet it, so it turns nothing on. Tests cover both modes. Turning it off again needs review, like any limit.

## The trial

**Exploratory, and it cannot be reproduced from this pull request.** The script was thrown away, its raw output was not kept as a file, and the Mac was in normal use. It showed that the idea is worth building, and no limit, count or recommendation rests on it.

It gave the present project a setup file that loaded modules and package scripts up to roughly element-web's median counts. The commands took turns with element-web's own, in the opposite order every other round. These are all the samples after the warmup:

| Test files | | CPU time, s | Wall time, s |
|---|---|---|---|
| 1 | Trial | 0.9 (five times) | 0.64, 0.65, 0.64, 0.64, 0.64 |
| | element-web | 1.1 (five times) | 0.82 (five times) |
| 5 | Trial | 6.1 (five times) | 0.94, 0.93, 0.94, 0.93, 0.93 |
| | element-web | 5.2 (five times) | 1.22, 1.22, 1.23, 1.20, 1.22 |
| 15 | Trial | 22.1, 22.2 | 2.54, 2.54 |
| | element-web | 17.4, 17.4 | 2.54, 2.29 |
| 60 | Generated today | 15.0, 14.9 | 1.60, 1.62 |
| | Trial, packages only | 60.9, 61.0 | 6.64, 6.70 |
| | Trial, own modules only | 47.4, 46.6 | 5.12, 4.96 |
| | **Trial, both** | **92.5, 92.8** | 10.00, 9.99 |
| | **element-web** | **76.6, 77.2** | 8.92, 8.70 |

So 92.6 against 76.9 s of CPU time for 60 files, a factor of 1.2 instead of 5.1.

**It broke the rules above.** Its package scripts were the project's own modules without their types, loaded under two names, and nothing used them. That is padding. It also loaded 743 own modules of 4.6 million characters instead of 775 of 6.5, and 2,012 package scripts instead of 2,560, from the setup file and not through imports. It ran a third to a half as many functions while loading. Memory was not measured. Real code may cost more or less.

## 15 or 60 files

**60 stays the provisional default.** 15 is a candidate. The [declared rules](validation.md#choosing-the-number-of-test-files) decide after the generator is built and measured, and they do not change. No number is chosen here.

What they might say is written down now, so that it can be held against them. *Estimate* for the Mac:

| Input | Wall time | From |
|---|---|---|
| All steps without the three test steps | 2,814.5 ms | [`mac-m4-repeat-1`](../validation/results/2026-12-26-mac-m4-repeat-1/manifest.json), centers: 4,663.3 − 1,625.2 − 113.1 − 110.5. An idle Mac |
| Each of the two steps with one test file | 640 ms | The trial, 1 file. A Mac in use |
| `test-related` with 1, 5, 15 and 60 files | 640, 935, 2,540 and 9,990 ms | The trial, rounded. A Mac in use |

Share of `test-related` = its time / (2,814.5 + 2 × 640 + its time):

| Test files | 1 | 5 | 15 | 60 |
|---|---|---|---|---|
| Estimated total | 4.7 s | 5.0 s | 6.6 s | 14.1 s |
| Estimated share | 14% | 19% | 38% | **71%** |

The inputs come from different days and conditions, and two of the three from the trial. Taken as they are, **60 would exceed 60%** and be out by rule 1, unless review decides otherwise.

**15 may exceed it too on a machine with few cores,** where wall time follows CPU time more closely: 22.2 s for 15 files, against about 13.0 s for both type checks and 1.8 s for the two single test files. That is 60% of the three together. If no size is left, that is the result, and the mix is reviewed with the limit where it is.

Neither number is what a real project's structure gives. There, a change is tested directly by about one file, or reached by most of the suite. Only evidence about how many files agents run can settle that, and there is none yet.

## Everything that has to be worked out again

More imports at run time change which tests load the edited module, so nothing known about the selections carried over. All of it was worked out again for [the candidate](#the-candidate), without timing:

| | First project | Before linked records | Candidate | Where it is recorded |
|---|---|---|---|---|
| Test files that load the edited module | 85, and the entry-point test | 245, and the same | 296, and the same | `scripts/typescript.sh`, `validate.py`, documents |
| Test files that fail with the defect | Not recorded | 4 | 4, at positions 1, 3, 4 and 14 | Worked out for this table with the whole suite |
| Test files that call its functions | 4, at positions 1, 2, 3 and 8 | 4, at the same positions | 6, at positions 1 to 5 and 14 | `validation/costs.py`, documents. `make validation-coverage` requires exactly these files and positions |
| Order of the related files, and the digest of every selection | 1, 5, 15, 60, 400 | All new, but for the first file | The same | Worked out in `src/typescript.blood`; digests in `validate.py` |
| Cases in each selection, and in the suite | 44 / 159 / 473 / 1,434 / 7,791, of 7,792 | 34 / 202 / 485 / 1,347 / 8,485, of 8,486 | 30 / 187 / 443 / 1,505 / 9,311, of 9,312 | The same |
| Errors after the type change, search matches, failing cases | 18, 33 and 8 | 17, 32 and 4 | 17, 32 and 3 | `src/typescript.blood` |
| Project commit, packages digest, bundle digest | | New | New | `src/project/project.blood`, `src/typescript.blood`, `validate.py` |
| Compiler counts and import graph | | New | New | `calibration/expected` |

- **Rule 2 is applied to the new positions.** If the last test file that calls the edited module comes after position 15, 15 is out as well. **It comes at position 14, so rule 2 does not rule out 15,** but only just: it was at 8 before linked records. Rules 1 and 3 need times.
- Coverage is run again on all three platforms, and has to agree. So far the present one ran on macOS ARM64 only.
- The three sets of 2026-12-26 stay published. They describe the light tests, and the tool does not compare them with anything newer.

## 400 files, and the ThinkPad

**400 stays in the mix sets.** It is out as a default, but without it the comparison of two machines would cover fewer sizes and pass more easily.

**By an estimate, 120 s are too short for it on the ThinkPad. Nothing has been run on that machine.** At the rate of the trial, which ran on the M4, it needs about 617 s of CPU time there. That would be at least 154 s on 4 CPUs of that speed, and longer on slower ones. Redline stopped every command after 120 s.

**[Built](validation.md#time-limits). Whether 30 minutes are enough on that machine is not known:**

- **The limit is 30 minutes for `test-related`, only when `REDLINE_DEV_TEST_FILES` is 400.** Every other command and size keeps 120 s, so that a hang is still found soon. A time limit is no part of any measured time.
- **The result says so.** `configuration.command_timeout_ms` stays, and `test_related_timeout_ms` is next to it. In new sets, the validation tool requires exactly the expected pair for each size, and refuses to compare sets whose limits differ.

### A pilot before the long sets

A mix set there might take many hours, or not be possible with 8 GB. So one pilot comes first. **It needs its own approval, like everything on that machine.**

- One run with 400 files, no warmup and one iteration, and one with 60. Marked `pilot`, a purpose of its own that `import`, `report` and `compare` refuse.
- It records how long the runs took, the lowest free memory, whether the machine swapped, and any throttling.
- **It decides only whether the set is possible, and says how long it would take.** Its times are not evidence for the mix, the share or the number of files.
- Declared now: if the 400 files take more than 15 minutes, if the machine swaps, or if the whole mix set would take more than 10 hours, the plan comes back for review before a set is started.

## Order of work

Each is a pull request of its own and waits for review.

1. **The held-out reference:** pinned, installed and shown to pass on all three platforms, without timing. [Built](calibration.md#the-held-out-reference).
2. **Counting, and part C in evaluation mode,** with the origin of the data recorded. The first project had to show "would fail". Built so far: the record of origin, for [`costs.py`](validation.md#where-a-new-result-comes-from) and for [the calibration](calibration.md#where-a-result-comes-from), [the number of scripts and evaluations, their size and what runs of them](calibration.md#what-the-tests-load) for each test file, the same [before the first case](calibration.md#before-the-first-case), and what test files [share](calibration.md#what-test-files-share) and [how often a module is transformed](calibration.md#transformations). By these counts the first project would fail. Also built: [the tool for the CPU times](calibration.md#the-cpu-time-of-the-tests), tested with stand-ins only. **Still missing:** every time, which needs an approved session, and the separate diagnostics of memory and initialization. Part C calls its three lines about CPU time "missing evidence" until then.
3. **Redline's reading of power on Linux:** the source, and `powersave` under `intel_pstate`, which results called a reduced-power mode. [Built](validation.md#what-changed-with-each-schema), and tested with made-up files only.
4. **The generator:** packages, setup file and imports, with everything [worked out again](#everything-that-has-to-be-worked-out-again), all twelve old limits and part C, which is then enforced. **[A candidate](#the-candidate) is built and stays a draft.** Open: the decision about its shortfall, `make calibrate` on an idle physical Mac for the two of the twelve limits that are about cost, [the session](#how-the-times-are-measured) for part C's three times, which includes approving [the cold cache](calibration.md#what-a-session-does), processes that leave their group on macOS [unseen](calibration.md#what-a-session-cannot-show), and the separate diagnostics of memory and initialization.
5. **The time limit for 400 files,** which is [built](validation.md#time-limits). **Still missing: the pilot, and the protocol declared again** for the new source. Only then the sets on both machines.

## Not chosen

| | Why |
|---|---|
| Keep the light tests and say so | Testing is much of what this workload claims to stand for, and it would understate it by five times. **This is the fallback if part C cannot be met honestly** |
| More test files | The count would stand for cost. It would take about 300 light files, most of them unrelated to the edit |
| More imports only | Far fewer packages than real tests load, and more work removing types in every process |
| Slower test cases | They are 11% of the cost in element-web |
| Vitest in Redline | Hundreds of packages to pin. Node.js stays |

## Reviewed

1. The definitions, above all of light tests, and test support as a class of its own.
2. Tailwind CSS as the held-out project, with 44 files and not 60, and what may be claimed from it.
3. Part C's limits and the way they are measured.
4. The pilot's limits: 15 minutes, no swapping, 10 hours.

**Not part of this:** the build step. It uses [about a quarter](validation.md#2-is-the-mix-realistic-not-shown-and-partly-contradicted) of the CPU time that the same tool needs for element-web's scripts. That stays open.
