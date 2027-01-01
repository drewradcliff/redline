# Validating the TypeScript workload

**Status: incomplete.** On one Mac the workload repeats well. Its tests cost far less than a real project's, which needs a decision. A physical Linux laptop is ready but has not been measured, and nor has any other second machine. **TypeScript stays experimental, and version 1 is not fixed.** See the [results](#results) and [what is left](#what-is-left).

The protocol was committed before the first set was started, and its rules have not changed since. [How the conditions are checked](#how-the-conditions-are-checked) was added on 2026-12-28, after a review found that the tool accepted sets that broke them. [How the source is checked](#how-the-source-is-checked) was added on 2026-12-29, before any new set, and Redline's own reading of power [became part of the evidence](#what-changed-with-each-schema) on 2026-12-31, also before one. So did [the time limits](#time-limits), on the same day. [How to run it](#how-to-run-it) and the results were added later too.

It asks three separate questions about the [TypeScript workload](design-typescript-workload.md). An answer to one says nothing about the others, and "no" is an acceptable answer to each.

| | Question | Answered by | Needs |
|---|---|---|---|
| 1 | Does it repeat on one machine? | [Repeat sets](#repeat-sets) | One idle physical machine per system |
| 2 | Is its mix like real agents' work? | [Mix sets](#mix-sets) and [testing costs](#testing-costs) | One machine, and the reference project |
| 3 | Do comparisons between machines depend on the number of test files? | [Mix sets on two machines](#comparing-two-machines) | Two different physical machines |

## Protocol

### Terms

- **Run:** one new `redline run` process, with its own fixture, warmups and measured iterations.
- **Set:** all runs of one experiment on one machine, in a fixed order. The order is on disk before the first run.
- **Run median** *m(r,s)*: the median of the measured times of step *s* in run *r*. The total counts as a step.
- **Center** *c(s)*: the median of the run medians.
- **Spread** *D(s)*: (largest run median − smallest run median) / *c(s)*.
- **Share:** a step's part of its iteration's total. The median within each run, then across runs.

### Conditions

1. A physical machine. No virtual machine, container, WSL or CI machine: the tool looks for each and refuses.
2. Mains power, and no low-power mode, checked before and after every run.
3. No other active work. The operator sees to that.
4. Before every run, the one-minute load average must be below a quarter of the logical CPUs. After 10 minutes without that, the set ends.
5. The source is committed. The set records the commit, the tree of `src`, the compiler, and a digest of the program.

The tool also records how much CPU time other programs used during each run, and any throttling the system reports. **These decide nothing.** No limit was approved for them, and one set afterwards would be a way to discard unwelcome results.

### How the conditions are checked

From what the set recorded, by `check`, `import`, `report` and `compare` alike. **What is missing or contradicts itself counts as broken.** The runner asks the same after every run and ends the set as void, so a set that broke a condition is kept and published, and never counts.

| Condition | Evidence that every run needs |
|---|---|
| Mains power, no low-power mode | Both read before and after the run. The mode must be one of two known ones, `normal` or `high_power`: any other word is refused, like a missing one. Redline's own reading in the result agrees |
| Load | Below a quarter of the logical CPUs. The tool works the limit out from the machine and does not trust the set's copy of it. Redline's own reading in the result agrees |
| At most 10 minutes of waiting | The recorded wait, which must also be the time between the end of one run and the start of the next, to within 5 s. A machine that slept, or a clock that was set, shows here |
| The run itself | Start and end fit the measured duration. Redline's result was started in between. From that start to the end of the attempt there was time for making the fixture and for every iteration, warmups included, to within 5 s. It used no more CPU time than there was |
| Void | The reason follows from the runs. A finished set that kept to the conditions cannot be called void |

**On Linux** the governor alone does not show a low-power mode, because what it means depends on the driver. So the set records the driver, governor, energy preference and platform profile, and the mode has to follow from them. The first line that applies decides:

| | Low-power | Not low-power | Unknown, so refused |
|---|---|---|---|
| 1. **The platform profile,** whatever the driver says | `low-power`, `quiet` or `cool` | Never by itself: with none, `balanced`, `balanced-performance` or `performance`, the driver's line decides | Any other profile |
| 2. **The drivers `intel_pstate` and `amd-pstate-epp`.** They let the processor choose its speed, and `powersave` is their ordinary governor. The energy preference decides | Preference `power` or `balance_power` | Preference `balance_performance` or `performance` | Any other preference or none, and any other governor than `powersave` and `performance` |
| 3. **Every other driver.** The governor decides, and `powersave` holds the lowest speed. An energy preference is recorded and not used | Governor `powersave` | Governor `schedutil`, `ondemand`, `conservative` or `performance` | Any other governor |

Whatever differs between CPUs or cannot be read is recorded as null, and so is everything when a CPU runs without these settings. **A driver is a single name,** of letters, digits, `-` and `_`, that begins with a letter and ends with a letter or digit. Any other text is null too, and not another driver. Without a driver the mode is unknown, unless the profile is a low one.

A platform profile is optional, so a machine without one is judged by the rest. One that is there and cannot be read, or holds anything but a few plain words, is not a missing one: it is recorded as null with `platform_profile_unreadable: true`, and the mode is unknown.

The power source comes from the mains adapter's own entry, and from USB only where there is no such adapter:

| Reading | What follows |
|---|---|
| An adapter says that it is online | `ac`, also beside another one that is not. Nothing else ever gives `ac` |
| Every adapter says that it is offline, and there is a battery | `battery` |
| A supply that is no battery, mains adapter or USB port, that names no type, or whose type or scope is malformed or cannot be read | It could be anything. No fallback to USB, no `battery`, and nobody can say that there is no battery |
| A battery slot that says it is empty (`present` is 0) | No evidence of a battery, nor that the machine never has one |
| A mains adapter that is offline, or an adapter that does not say, and no battery | A contradiction, because the machine runs. The source is unknown. A USB port that is offline is none, since desktops have those |
| The battery of a mouse or a headset, whose scope is the device | Left out |

`--mains`, the operator's word, counts only where Linux names no source **and** shows for certain that there is no battery. In the third, fourth and fifth row it does not.

**Redline reads the same files itself, by the same rules,** and says only `ac` or `battery` and `normal`, `low_power` or `high_power`, or null. What Linux wrote stays in the set's evidence. Both readers are tested with one list of made-up machines, [`linux-power.json`](../validation/testdata/linux-power.json). In a set from Linux they have to agree, about null too:

- `redline doctor`, asked before the set, with the tool's reading just after it. Otherwise no set is made.
- The same doctor with the reading before the first run. **So a change between two good modes while the tool waits for run 1 makes the set void.**
- Every run's result with the reading after that run.

#### What changed with each schema

New sets are `redline.validation/5`, and hold only results of `redline.experimental.typescript/2`. Since `redline.experimental.typescript/1`, `power_mode` means the same on both systems. Before, Redline called Linux's governor the mode and named no source there.

| Set | Results in it | Redline's own reading on Linux | Generated project | [Time limits](#time-limits) |
|---|---|---|---|---|
| `redline.validation/1` | `redline.experimental.typescript/0` only | No place for Linux's settings, so none from Linux can be valid | The first, whose tests load little | One for every command. Its value is not checked |
| `redline.validation/2` | `redline.experimental.typescript/0` only | The governor as the mode, and no source | The first | The same |
| `redline.validation/3` | `redline.experimental.typescript/1` only | As above: normalized, and it has to agree | The first | The same |
| `redline.validation/4` | `redline.experimental.typescript/1` only | The same | The one that this source generates | One for every command, which has to be 120 s |
| `redline.validation/5` | `redline.experimental.typescript/2` only | The same | The one that this source generates | Two, and the second depends on the number of test files |

The first three are read exactly as before. `redline.validation/4` is too, but for one new check: its one limit has to be 120 s. Nothing makes any of these four anew. **The schema alone says which project a set is about**, and `validate.py` keeps the pins of the first one as history, apart from the present ones. A set with results of the other project is refused, whole or in part. No set passes under another schema than its own. An old and a new set are never compared, because their sources and workloads differ. Apart from the project and the limits, the checks of sets from a Mac are the same in all five.

The three sets of 2026-12-26 were checked again this way, unchanged, and pass.

#### Time limits

Redline stops a command that runs too long, and the step fails. Each result says in its `configuration` how long that is:

| Test files | `command_timeout_ms`, for every command but the next | `test_related_timeout_ms`, for `test-related` |
|---|---|---|
| 1, 5, 15 or 60 | 120000 | 120000 |
| 400 | 120000 | 1800000 |

**A `redline.validation/5` set is refused unless every result in it has exactly the pair for its planned number of test files,** as whole numbers. That includes results of failed and interrupted runs, which had the same limits. Older sets have only the first field, and a second one is refused:

- In `redline.validation/4` it has to be 120000, also in results of failed and interrupted runs.
- In `redline.validation/1` to `/3` it may be any whole number, as before this check existed. All three published sets have 120000.

Completed runs of one size in a set need the same limits, and so do two sets that are compared. A limit is no part of any measured time. [Why 400 files have their own](design-test-cost.md#400-files-and-the-thinkpad).

### How the source is checked

Only by the runner, while it makes an acceptance set. `git status` still has to show no change. But Git can be told to overlook one, so the files on disk are also compared with the commit itself, without Git's index:

| | |
|---|---|
| **Which files** | `src`, `scripts`, `Makefile`, `package.blood` and `validation/validate.py`. Changes anywhere else do not matter |
| **What must agree** | Every byte, whether a file is executable, and the exact names. Refused are missing files, added ones even if Git ignores them, links (also in place of a directory above), special files, and whatever cannot be read |
| **When** | Before a set is created: if it fails, nothing is written. Then before each run, after the wait, and after each run, also the last. Never while a run is timed |
| **What must stay the same** | All of the above, the commit, the tree of `src`, the compiler's version and the digest of `build/redline`. That program has to be a regular file too, not a link or below one, and this is checked before it is started for the first time |

**If that changes during a set, or cannot be checked, the set ends and can never be used,** also when the checkout is put back:

- Its manifest says `changed_files: true` and is void, with the reason. `check`, `import`, `report` and `compare` refuse it. `changed_files` is set also when only the commit or the program changed.
- What was run stays in `results/validation`. Do not delete it. It keeps its number, and every later set of its kind from that machine names it. **So `make check-validation` fails for those later sets, and review has to decide what happens.** The tool has no way around this, and another machine label is not one.
- An ordinary void set, such as after a failed run or an interrupt, is published as before.

Finder can add a `.DS_Store` to a directory that it shows. In `src` or `scripts` that counts as an added file, so do not open them there during a set.

**Not covered:**
- A change that is put back between two checks is not noticed.
- That `build/redline` was made from these files rests on `make`, which builds it just before. Nothing proves it.
- Python, its modules and Git itself are not recorded.
- The three sets of 2026-12-26 had only `git status`, before the first run. Nothing can add the rest now. They stay valid, and reading a set never looks at the present checkout.

### Repeat sets

For the approved [repeatability](design-typescript-workload.md#repeatability) requirement: 5 runs, each with 3 warmups and 20 measured iterations.

**The set passes when *D(s)* is at most 5% for the total and for every step with *c(s)* of at least 100 ms.** Shorter steps are published, and marked unsuitable for comparing machines above 5%. The median absolute deviation within each run is published too.

### Mix sets

Sizes 1, 5, 15, 60 and 400, in 5 rounds of one run each, each run with 2 warmups and 6 measured iterations. Every size is once in every round and once in every position, so that heat and time affect them alike:

| Round | 1st | 2nd | 3rd | 4th | 5th |
|---|---|---|---|---|---|
| 1 | 1 | 5 | 400 | 15 | 60 |
| 2 | 5 | 15 | 1 | 60 | 400 |
| 3 | 15 | 60 | 5 | 400 | 1 |
| 4 | 60 | 400 | 15 | 1 | 5 |
| 5 | 400 | 1 | 60 | 5 | 15 |

This balances position, but not which size comes before which. Waiting for a low load average before each run reduces what one run can leave for the next.

**A step whose share exceeds 60% at some size** has to be investigated, and the mix reviewed, before version 1.

### Comparing two machines

Needs one complete mix set from each machine, of the same source tree and compiler. For each size *n*, *R(n)* = *c(total)* on the first machine / *c(total)* on the second.

**Variation = largest *R(n)* / smallest *R(n)* − 1.** It is the same whichever machine comes first. **Above 10%, the total must not be used to rank machines.** If some *R(n)* are above 1 and others below, the order of the machines reverses, and that is reported whatever the variation.

**At or below 10%, only this criterion is met: the ratio hardly depends on the number of test files.** That does not make a ranking by the total valid. Two machines, one workload and one mix cannot show it, and [the mix itself](#2-is-the-mix-realistic-not-shown-and-partly-contradicted) is not confirmed. The tool therefore reports the sensitivity and any reversal, each on its own, and never says that machines may be ranked. (Corrected on 2026-12-28. It used to say so.)

**The tool compares only two complete acceptance mix sets that show all of this,** and otherwise says why not:

- No rehearsal, and no void, incomplete or repeat set.
- No run and no iteration in common, by file, by start and by its times. So a copy is found also after it was relabelled, re-dated or partly edited.
- Different machine labels, and hardware that differs in model, processor, CPUs or memory. **Two machines of one model are refused too,** because the sets cannot show that they are two.
- The same source tree, compiler, protocol and plan. Within and between the sets also the same configuration, fixture, test selection, expected results, bundle and tools.

Publishing finds copies as well. A set's name has to follow from its date, machine and kind, and it has to name every earlier set of that kind.

### Failures

- A run that fails or is interrupted ends the set and makes it **void**. So do changed power conditions and a machine that does not become quiet.
- **So does a run that succeeds, but gives a result that is malformed or of another schema.** Nothing more is run, because Redline's own reading cannot be compared. Such a set is kept in `results/validation`, but it can never be used or published, as after [a changed source](#how-the-source-is-checked), and later sets name it all the same.
- Any other void set is kept and published. Its replacement is a new, whole set.
- **A complete set is never repeated because of its result.** Each set names the earlier ones of its kind from the same machine, and `make check-validation` fails if one of those is missing.

### Choosing the number of test files

Decided before measuring, so that the number is not chosen for its result:

1. A size with a step over 60% is out, unless review decides otherwise.
2. A size that does not run all 4 test files that call the edited module is out: it leaves out part of the verification that the edit needs. The fourth is at position 8, so 1 and 5 are out as `test-related`.
3. Repeatability, and the comparison of two machines, must hold for what is left.
4. **If several sizes are left, their timings do not choose between them.** Only evidence about how many test files agents run can, and without it the recommendation is provisional and says so.

### Testing costs

`validation/costs.py`, exploratory. It compares running the generated tests with running [element-web](calibration.md#reproduce-it)'s own, at the pinned commit, and splits the generated ones into parts. **No limit was approved for this.** A ratio beyond the factor of 1.5 that calibration uses is brought to review.

- **element-web's sample is fixed in advance:** its unit test files in the order of the SHA-256 of their paths, the first 5, 15 and 60. A file that fails stays in the sample and is reported.
- Each command runs once as a warmup and then 5 times, all commands in turn, in the opposite order every other round.
- Wall time and CPU time come from separate runs without any instrument. Counting processes and memory needs sampling, which has its own runs.

### Never

- Coverage, sampling or any other instrument during a repeat or mix set.
- A total of memory made by adding up peaks, or one worker's peak times the number of workers.
- A claim about how many agents fit on a machine.

## How to run it

```sh
make setup tools
make validate-rehearsal                                             # a minute: does the tooling work here?
make validate-mix MACHINE=mac-m4                                    # about 75 minutes
make validate-repeat MACHINE=mac-m4 FILES=60                        # about 25 minutes
make check-validation                                               # are the published sets whole and unchanged?
python3 -B validation/validate.py report validation/results/*       # every figure again, from the raw results
python3 -B validation/validate.py compare SET_A SET_B
```

`MACHINE` is published. Make up a name, and do not use the machine's own. Most of the time goes to waiting for the load average to fall. A set takes under 2 MB, and each run needs about 500 MB for its fixture while it lasts. Sets are written to `results/validation`, which Git ignores. `validate.py import SET` checks one and copies it to `validation/results`.

### On Linux

**Nothing has been measured on physical Linux yet, so this part of the validation is open.** A ThinkPad is ready for it: Intel i5-6200U with 4 logical CPUs, 8 GB, Ubuntu 24.04. On 2026-12-28 the tool read from it mains power, a mode that is not low-power (`intel_pstate`, `powersave`, `balance_performance`), no virtual machine and a load of 0.0 against its limit of 1.0. That was only a reading, without a run. **No set is started there, or repeated on the Mac, before the cost of the tests is decided.**

Anybody with another machine can follow the same steps, but **sets from outside the project are not accepted yet:** [the privacy checks](#follow-ups-for-the-tooling) have to be stronger first. It needs a desktop, laptop or server that runs Linux directly on x86-64 or ARM64, with 8 GB of memory or more, 5 GB of free disk, Git, Clang, `curl`, `make` and Python 3.9 or newer. A virtual machine, a container, WSL or a rented cloud instance does not count. Nothing here needs root.

1. Get the exact source, and the pinned tools. Both `make` commands check every download against a recorded hash:

   ```sh
   git clone https://github.com/drewradcliff/redline && cd redline
   git rev-parse HEAD:src     # must start with 090ec6c8992f, or the sets cannot be compared
   make setup tools
   make build && build/redline doctor
   ```

   `doctor` must call TypeScript, Node.js and esbuild ready. If the source tree is another one, check out the commit that a published set names.
2. Close everything else. Keep the machine on mains power and do not use it until the end. Logging in over SSH is fine. A laptop must not suspend: keep its lid open, and check that it does not sleep when idle.
3. Try the tooling, then measure. The tool names what is missing if the machine does not qualify, and it reads the power source and mode itself. `redline doctor` has to show the same. Add `VALIDATE=--mains` only when the tool asks for it, on a desktop that is on mains power:

   ```sh
   make validate-rehearsal
   make validate-mix MACHINE=linux-desktop
   make validate-repeat MACHINE=linux-desktop FILES=60
   ```

4. **Send every set, also a void one or one that did not pass.** Check and copy each, and read the files before you propose to publish them:

   ```sh
   python3 -B validation/validate.py import results/validation/SET
   make check-validation
   ```

   For the project's own machines, a pull request follows, and CI repeats the check. Whoever reviews it compares the machines with `validate.py compare`, under [these rules](#comparing-two-machines).

A set holds a manifest and each run's untouched JSON. Every field in both must be a known one with a plain value, so a path has no place to hide. A name could still be in the note or the label. Import refuses the user and host name of the machine it runs on, and [no others](#follow-ups-for-the-tooling). What a failed tool printed stays in `results/validation-logs`, which is never imported.

## Results

**Confirmed** results come from complete sets that follow the protocol. **Exploratory** ones have no approved limit and settle nothing alone. All of them are from one Mac mini: Apple M4 with 10 CPUs and 16 GB, macOS 27.2.1, 2026-12-26 (UTC), source tree `090ec6c8992f`.

Nobody used the Mac meanwhile, but a terminal and an idle coding agent stayed open, and macOS did its own work. Other programs used 3.1% to 7.4% of all CPU time during the runs.

| Set | Runs | Outcome |
|---|---|---|
| [`mac-m4-mix-1`](../validation/results/2026-12-26-mac-m4-mix-1/manifest.json) | 25 of 25 | Complete |
| [`mac-m4-repeat-1`](../validation/results/2026-12-26-mac-m4-repeat-1/manifest.json), 60 files | 5 of 5 | **Pass** |
| [`mac-m4-repeat-2`](../validation/results/2026-12-26-mac-m4-repeat-2/manifest.json), 15 files | 5 of 5 | **Pass** |

These are all the measuring sets that were started. None failed, was interrupted or was repeated. A rehearsal of two short runs came before them, to try the tooling. Its times mean nothing, so it is not published. Two sizes were left after the mix set, so both got a repeat set.

### 1. Does it repeat? Confirmed on this Mac

| Step | 60 files: center | Spread | 15 files: center | Spread | Limit |
|---|---|---|---|---|---|
| `create-worktree` | 186.7 ms | 0.6% | 185.5 ms | 0.6% | pass |
| `typecheck-broken` | 1,189.7 ms | 2.7% | 1,193.6 ms | 2.8% | pass |
| `typecheck-fixed` | 1,180.0 ms | 2.7% | 1,185.1 ms | 2.9% | pass |
| `test-one-broken` | 113.1 ms | 1.7% | 111.9 ms | 1.0% | pass |
| `test-one-fixed` | 110.5 ms | 0.4% | 109.5 ms | 0.7% | pass |
| `test-related` | 1,625.2 ms | 0.5% | 416.2 ms | 0.6% | pass |
| `remove-worktree` | 121.3 ms | 0.8% | 120.2 ms | 0.7% | pass |
| **Total** | **4,663.3 ms** | **0.8%** | **3,442.5 ms** | **0.9%** | **pass** |
| `build` | 87.7 ms | 0.7% | 87.7 ms | 0.9% | short step |
| `find-code` | 36.2 ms | 0.6% | 36.0 ms | 1.1% | short step |
| `review-diff` | 11.4 ms | 2.2% | 11.1 ms | 0.3% | short step |
| `fix-type` | 0.2 ms | 3.2% | 0.2 ms | 4.8% | short step |
| `fix-logic` | 0.2 ms | 2.1% | 0.2 ms | 1.3% | short step |
| `change-type` | 0.1 ms | 6.1% | 0.1 ms | 7.2% | short step, **unsuitable for comparing machines** |

`validate.py report` also gives every run median and the deviation within each run. This shows that one machine agrees with itself over about 20 minutes. It does not show how large a difference between machines has to be to matter.

### 2. Is the mix realistic? Not shown, and partly contradicted

**The distribution, confirmed on this Mac.** Centers in milliseconds, with shares of the total:

| Step | 1 file | 5 files | 15 files | 60 files | 400 files |
|---|---|---|---|---|---|
| `test-related` | 108 (3.5%) | 170 (5.4%) | 415 (12.2%) | 1,619 (34.9%) | 9,465 (**75.7%**) |
| `typecheck-broken` | 1,168 (38.0%) | 1,167 (37.1%) | 1,180 (34.5%) | 1,178 (25.4%) | 1,195 (9.6%) |
| `typecheck-fixed` | 1,170 (37.6%) | 1,178 (37.0%) | 1,170 (34.3%) | 1,169 (25.4%) | 1,180 (9.4%) |
| `create-worktree` | 178 (5.7%) | 179 (5.7%) | 178 (5.2%) | 181 (3.9%) | 185 (1.5%) |
| `remove-worktree` | 116 (3.7%) | 117 (3.7%) | 117 (3.5%) | 119 (2.6%) | 123 (1.0%) |
| `test-one-broken` | 110 (3.5%) | 110 (3.5%) | 110 (3.2%) | 111 (2.4%) | 115 (0.9%) |
| `test-one-fixed` | 107 (3.5%) | 107 (3.4%) | 108 (3.2%) | 108 (2.3%) | 111 (0.9%) |
| `build` | 87 (2.8%) | 87 (2.8%) | 87 (2.5%) | 88 (1.9%) | 89 (0.7%) |
| `find-code` | 36 (1.2%) | 36 (1.1%) | 36 (1.1%) | 36 (0.8%) | 36 (0.3%) |
| `review-diff` | 11 (0.4%) | 11 (0.3%) | 11 (0.3%) | 11 (0.2%) | 12 (0.1%) |
| Edits, all three | under 1 | under 1 | under 1 | under 1 | under 1 |
| **Total** | **3,081** | **3,161** | **3,420** | **4,631** | **12,512** |
| Spread of the total | 1.3% | 0.9% | 1.0% | 1.7% | 2.1% |

With 400 files `test-related` is over 60%, so that size is out. No step is over it at the other sizes.

**Which tests notice the edit, confirmed** with Node.js's V8 coverage (`make validation-coverage`), in the first generated project. [The present one's](design-typescript-workload.md#which-tests-are-related) selections are others:

| Files | Cases | Load the edited module | Call its functions |
|---|---|---|---|
| 1 | 44 | 1 | 1 |
| 5 | 159 | 5 | 3 |
| 15 | 473 | 15 | 4 |
| 60 | 1,434 | 60 | 4 |
| 400 | 7,791 | 85 | 4 |

The 400 files leave out the entry-point test, and 315 of them have nothing to do with the edited module. The 45 files between 15 and 60 add loading and processes, and no further check of the edit.

**The generated tests cost about a fifth of element-web's, exploratory.** Sixty files of each, medians of five runs:

| | Generated, Node's runner | element-web, Vitest | Ratio |
|---|---|---|---|
| CPU time | 15.0 s | 78.1 s | **5.2** |
| Wall time | 1.6 s | 8.9 s | **5.5** |
| CPU time for each file | 0.25 s | 1.30 s | 5.2 |
| CPUs kept busy | 9.3 | 8.8 | |
| Memory of all processes at one moment, highest seen | 559 MiB | 2,680 MiB | 4.8 |

That is far beyond the factor of 1.5 that brings it to review. element-web's tests show components in a simulated browser, which the generated ones do not, so another real project could cost less. All 60 of its sampled files passed, with the same outcomes in every run. It ran with a JSON reporter and with its network blocked, and what those two cost was not measured.

**Where the generated tests' time goes, exploratory.** CPU time for 60 files, from differences between medians:

| Part | CPU time | Share |
|---|---|---|
| Removing types, which Node.js repeats in every process | 9.8 s | 65% |
| Running the test cases | 0.9 s | 6% |
| The rest: starting 61 processes, and loading JavaScript | 4.4 s | 29% |

Starting Node.js alone takes 21 ms of CPU time, so the 61 starts account for about 1.3 s of that rest. This is an estimate. One file at a time took 10.6 s of CPU time instead of 15.0 s, so running nine at once also makes each one more expensive. In element-web, running the cases was 11% of the CPU time.

**The build step is small too, exploratory.** Medians of three runs. This comparison was added after the protocol was declared:

| | Wall | CPU time |
|---|---|---|
| Generated project with esbuild, as in `build` | 0.11 s | 0.5 s |
| element-web's scripts with the same esbuild | 0.52 s | 1.9 s |
| element-web's own production build, with webpack | 23.8 s | 109.7 s |

Only the second is the same kind of work. The third also makes styles and themes and minifies them. But it is what somebody building that project waits for.

**How many tests depend on a file, exploratory.** From the compiler's import graph:

| | Test files | Import the median source file | Reach the median source file |
|---|---|---|---|
| element-web | 862 | 1 | 694 (81%) |
| Generated | 401 | 0 | 261 (65%) |

Files that only help tests count as test files here, and so do type-only imports.

So "the related tests" of a real change are either about one file or most of the suite. **Neither 15 nor 60 is a number that a real project's structure produces.**

### 3. Do comparisons depend on the number of test files? Not answered

That takes a second physical machine. `validate.py compare` is ready and tested, and `mac-m4-mix-1` is its first half.

### Workers and memory, exploratory

Sampled every 20 ms in runs of their own, so the highest values are lower bounds:

| Command | Processes at once, highest | Mean | Memory at one moment, highest |
|---|---|---|---|
| Type check | 1 | 1.0 | 1,663 MiB |
| 1 test file | 2 | 1.7 | 71 MiB |
| 5 test files | 6 | 5.0 | 268 MiB |
| 15 test files | 10 | 8.0 | 517 MiB |
| 60 test files | 10 | 9.3 | 559 MiB |
| 400 test files | 10 | 9.9 | 595 MiB |
| Build | 1 | 1.0 | 264 MiB |

One of the test processes starts the others. So Node.js ran nine files at once, which is the limit that Redline derives from its documentation. The compiler, esbuild and Vitest work in threads of one process, which this cannot count. Memory is each process's physical footprint, added up at the same moment. Redline's own results still say null for observed workers, CPU time and memory, because Redline itself does not measure them.

**None of this says how many agents fit on a machine.**

The raw exploratory data is in [`validation/costs`](../validation/costs), and `make validation-coverage validation-costs` repeats it. The first attempt at the test costs stopped without a result: the tool expected no passing test when no case is selected, while Node.js reports each file as one. That check was corrected before the attempt shown here.

**Which code made this data is only partly recorded.** Each file names a commit and says whether files had changed, but that check never looked at `validation/costs.py`, the program that measured. All five files name `d1dcde4`. What is known otherwise:

| File | Made by `costs.py` | Is that version in the history? |
|---|---|---|
| `coverage`, `graph`, `processes` | As in `d1dcde4` | Yes, but the files do not prove it |
| `tests` | `d1dcde4` with the corrected check. **The file says that nothing had changed, which is wrong** | No. `25b2ae4` has the same correction, together with later additions |
| `bundles` | With the `bundles` experiment added | It should be `25b2ae4`, but no digest was taken |

Nor do they record a digest of `calibration/calibrate.py`, which starts and times every command. Only `tests` names element-web's commit and its sample. **So this data stays exploratory, and no decision may rest on it alone.** It is not measured again to repair this, and the tool says so whenever it shows one of these files. The repeat and mix sets are not affected: they record the commit, the source tree, the program's digest, and whether `validate.py` had changed, as far as `git status` showed it.

### Where a new result comes from

Since 2026-12-29 `costs.py` writes nothing without this. No new result has been made yet.

| Recorded | How |
|---|---|
| The files that measure | SHA-256 of `costs.py`, `validate.py`, `calibrate.py`, `references.json` and element-web's compiler settings. For `validate.py` and `calibrate.py` it is the digest of the very bytes that ran: each is loaded from its own path, so another module or package of that name is never used. If any other file of this repository runs as a program, there is no result |
| That nothing changes meanwhile | The contents of all these files and of Redline's own source are read before and after, whether committed, changed or added. Any difference means no result, also in a file that differed from the commit all along |
| Changes that are not committed | The name of every changed file among these and Redline's own source. Each is compared with the commit byte by byte, because Git's index can be told to overlook a change. Added files are found too, without their names, and also when Git ignores them |
| The projects | The commit of each that the experiment used, and element-web's lockfile, noted after its files were checked |
| The test files | For every selection that was given to a command: how many files, and the digest of their paths in order |

A file that already differs from the commit does not stop an experiment. The result says so, in the data and when it is shown. A link among Redline's files does, because what it leads to could change unseen. Python's compiled copies of these programs are never used, since an old one could run in place of the file.

**Not covered:**
- element-web's installed packages come from its lockfile, but are not hashed again before a measurement, as those of [the held-out reference](calibration.md#the-held-out-reference) are.
- Python and its own modules are not recorded.
- A file that changes and is put back before the end is not noticed.

### How processes and memory are read

Since 2026-12-30, by `costs.py processes`. No new result has been made with it. **A process that runs and cannot be read ends the experiment, and nothing is written.** It is never left out of a sum.

| | Linux | macOS |
|---|---|---|
| Children | The list of every thread, because each has its own. A list that is missing, unreadable or malformed ends the experiment. If a thread ends meanwhile, all are read again, since its children go to another thread | A failure is told apart from an empty list, and a list that does not fit is read again with more room |
| Memory | `Pss` in `smaps_rollup`. Missing, malformed or 0 is not a figure | The physical footprint. A failure or 0 is not a figure |
| Ended | The system no longer knows the process, or all its threads are dead or exiting. That a file is missing is not enough | The system no longer knows the process, or calls it a zombie or exiting |

Only a process that has ended is left out. One failed look ends the command and everything in its process group, also after good looks. A command that fails, or that was never seen running, leaves no result either.

**What a look cannot show:**
- It is many reads one after another, not one moment. Processes start, end and change their memory in between, and the time between looks is 20 ms plus the look itself.
- When a process ends before its children were listed, they get another parent, and this look and later ones miss them. The same goes for a process that leaves the tree on purpose.
- Linux can leave children out of a list while others of the same list end, and does not say so.
- On Linux, a process that is just being started can share all its memory with its parent for a moment, and then both count it. So there a highest value could, rarely, be too high.
- If a process ends and its number is given to another one within a look, the other one is read.

The published file of 2026-12-26 was made before this and stays as it is. The program then also counted processes that were exiting or not yet collected, with a memory of 0, and would have left out one that it could not read. Whether either happened is not recorded.

## Recommendation

**Keep 60 as the provisional number, and do not fix version 1.**

- By the rules set beforehand, 1 and 5 miss tests that call the edited module, and 400 breaks the 60% limit. **15 and 60 are left, and both repeat.**
- Nothing measured here favors 60 over 15. 60 stays only because it is the present default and no evidence supports changing it.
- **The larger problem is the cost of a test, not the number of files.** 60 generated files use about as much CPU time as 13 of element-web's would (interpolated, so an estimate).
- The two are linked. If 60 files cost what element-web's do, `test-related` would be about 75% of the total, over the limit. With 15 it would be about 44%. Both are estimates from this Mac.

## What is left

| Needed | Why | Who can do it |
|---|---|---|
| A decision on what tests cost | They are 5 times cheaper than the reference's. Either the workload says that it stands for light tests, or the generator makes heavier ones and is calibrated again. [The direction is approved](design-test-cost.md): heavier ones. [A candidate](design-test-cost.md#the-candidate) loads far more of the project's own modules, now too many, and still far too few packages, so review has to decide again | Review |
| Sets from the ThinkPad | Repeatability on Linux. See [the procedure](#on-linux) | Waits for the decision above |
| A mix set from each of the two machines, of one source | [Redline's reading of power](#what-changed-with-each-schema) changed `src` since the sets here, so none of them can be compared with a new one. Whether their comparison depends on the number of test files, and whether their order reverses. Not whether the total can rank machines | As above |
| Evidence of how many test files agents run | Choosing between 15 and 60 | Open |
| A second real project's test costs | element-web is one project, and heavy on user interface. Playwright's own tests need browsers. [Tailwind CSS](calibration.md#the-held-out-reference) is installed and held out. Its costs stay unknown until the generator is finished | Later |
| The CPU time of the tests, for part C | [The tool is built](calibration.md#the-cpu-time-of-the-tests), and no session has been run | An approved session on the Mac |

### Follow-ups for the tooling

Found in review. All are done but number 3, which names what has to wait for it.

| | Today | Needed | Before |
|---|---|---|---|
| 1. **Origin of exploratory data** | **Done** for `costs.py`, [as described above](#where-a-new-result-comes-from). A test alters each file and requires it to show | | Any new cost, coverage or process measurement |
| 2. **Process trees on Linux** | **Done**, on macOS too, [as described below](#how-processes-and-memory-are-read). Tests include a missing and an unreadable list | | Any process or memory figure from Linux |
| 3. **Privacy of contributed sets** | Unknown fields and paths are refused. But names are looked for only at import, and only the user name and host name **of the machine that imports.** A contributor's own names are not known there, and `--note` and the machine's label are free words | The check happens where a set is made, before anything is written, with that machine's names: user, full name, host and Git identity. The note becomes a choice from a list or is dropped. Import checks again, and does not count as the only check. A person reads every contributed file before it is published | Accepting sets from anybody outside the project |
| 4. **Origin of calibration results** | **Done** for `calibrate.py` and `known_errors.py`, [with more than number 1](calibration.md#where-a-result-comes-from): the build, the tools and every installed package too, which has to be [the pinned one](calibration.md#the-references-installed-packages) for its platform. The published results stay without it | | Any new published calibration, and part C of [the design](design-test-cost.md#part-c-provisional-limits) |
| 5. **Changes that Git overlooks, in acceptance sets** | **Done**, [as described above](#how-the-source-is-checked). Tests run the real commands in a small repository, with a stand-in for Redline | | Any new acceptance set |

Until number 3 is done, the only sets published are from the project's own machines.

### Milestone 2.1's conditions

| [Condition](design-typescript-workload.md#done-when) | State |
|---|---|
| 1. The generator passes calibration | **Met by the first project:** all twelve limits. The present one [meets ten](calibration.md#the-present-project), and the two about cost are not measured. They cover type-checking, not the cost of tests |
| 2. Repeatable on macOS and on Linux | **Half met:** macOS passes, Linux is pending |
| 3. The mix is validated and its distribution published | **Not met:** published for one machine. The comparison of two is pending, and the cost of tests is under review |
| 4. The same errors, test results and bundle on all three platforms | **Met:** CI requires it for every change |
| 5. Every check has a test in which a tool lies | **Met** |

**Milestone 2.1 is not complete.**
