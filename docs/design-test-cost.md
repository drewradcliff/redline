# Proposal: tests that load what real tests load

**Status: proposed, not approved. Nothing here is built, and no limit or rule in force has changed.** It answers the [open question](validation.md#what-is-left) of what the tests of the [TypeScript workload](design-typescript-workload.md) should cost. The figures marked *trial* come from throwaway scripts, on a Mac in normal use. They show whether the idea works, and are not results.

## The finding

Sixty generated test files use 15.0 s of CPU time. Sixty of element-web's use 78.1 s, [5.2 times as much](validation.md#2-is-the-mix-realistic-not-shown-and-partly-contradicted). Its cases themselves are only 11% of that. The rest is getting ready to run them, so the difference should be in what a test file loads. Node.js's V8 coverage shows it, for the same 60 files of each. Counts do not depend on how busy the machine is:

| Loaded by one test file | element-web: 10th percentile, median, 90th | Generated |
|---|---|---|
| The project's own modules | 23 / **775** / 794 | 23 / **35** / 75 |
| Their size, MB of JavaScript | 1.4 / **6.5** / 6.7 | 0.1 / **0.2** / 0.5 |
| Scripts from packages | 1,561 / **2,560** / 2,583 | **3** |
| Their size, MB | 7.4 / **12.2** / 12.4 | under 0.01 |

The runner's own scripts are left out. Of element-web's package scripts, 467 are its simulated browser, and 1,160 are loaded by every one of the 60 files.

**The generated tests are cheap because they load almost nothing.** The generated project has 300 packages, but for the compiler only: three of them have code that runs. Its modules mostly refer to each other with `import type`, which is gone when the code runs.

## The proposal

**Match what is loaded, and let the cost come out as it does.** No loop that burns time, no repeated work, and no number that is turned until the ratio fits.

1. **Packages with code that runs.** A simulated page, a view library and their dependencies, generated like the rest: about 2,560 scripts and 12 MB for a typical test file. Nothing is copied from a real package.
2. **A setup file for the tests,** as most projects with views have. It loads the simulated page and the scripts that every test needs. It loads none of the project's own modules, because otherwise every test would depend on the edited one.
3. **More imports that remain when the code runs.** Some `import type` lines become ordinary imports, so that a typical test file loads about 775 of the project's modules, and a tenth of them few. The import graph that calibration measures counts both kinds alike, so it should not move. That is checked, not assumed.

### Does it work?

*Trial*: the present project, with a setup file that loads modules and package scripts up to element-web's median counts. The commands took turns with element-web's own. Medians of two to five runs after a warmup, CPU time:

| Test files | Generated today | Trial | element-web | element-web / trial |
|---|---|---|---|---|
| 1 | 0.2 s | 0.9 s | 1.1 s | 1.2 |
| 5 | | 6.1 s | 5.2 s | 0.9 |
| 15 | | 22.2 s | 17.4 s | 0.8 |
| 60 | 15.0 s | 92.6 s | 76.9 s | **0.8**, from 5.1 |

Packages alone gave 61.0 s for 60 files, and own modules alone 47.0 s. **Nothing was adjusted after seeing a time.** The counts were set first, and the cost then landed within 30% of element-web's at every size.

What the trial does not show:

- **The parts differ although the sum is close.** Node.js removes types again in every process. Vitest does it once for all files. The generated project pays for that and saves elsewhere.
- It loaded 743 modules of 4.6 MB instead of 775 of 6.5 MB, 2,012 larger package scripts instead of 2,560, and ran about a third to a half as many functions while loading.
- It loaded the modules from the setup file, not through the graph as proposed. Memory was not measured.

## Limits, to be approved before anything is built

The twelve approved limits stay as they are, and have to hold again. **This adds a part C,** against element-web on the same machine, with calibration's factor of 1.5:

| | Limit |
|---|---|
| Own modules, and package scripts, loaded by a test file: median and 90th percentile | factor of 1.5 |
| Their size: median | factor of 1.5 |
| CPU time of 5, 15 and 60 test files, each | factor of 1.5 |

**Published without a limit:** the 10th percentile, wall time, memory of all processes at one moment, the share of the cases, and the cost of removing types. Memory beyond a factor of 1.5 is brought to review, as peak memory is today.

- The counts are met first and the times are looked at after. If the counts hold and a time does not, **the design comes back for review.** Nothing is added only to spend time.
- `make calibrate` measures all of this and fails on it, and CI requires the exact counts on all three platforms.
- element-web's sample stays the one [declared before](validation.md#testing-costs).

## 15 or 60 files

**The [declared rules](validation.md#choosing-the-number-of-test-files) decide, unchanged.** They were written before any measurement, and changing them now would be choosing the result. What they will probably say is written here, so that it can be held against them:

*Estimate* for the Mac, from the repeat set's other steps and the trial's times. The two steps with one test file grow too, from 0.11 s to about 0.64 s:

| Test files | 1 | 5 | 15 | 60 |
|---|---|---|---|---|
| `test-related`, share of the total | 14% | 19% | 38% | **71%** |

- **60 would exceed 60% and be out by rule 1,** unless review decides otherwise. 1 and 5 stay out by rule 2. That would leave 15.
- **15 is not safe either on a machine with few cores.** There the time follows the CPU time more closely, and 15 files take 22.2 s of it, against about 13.0 s for both type checks. By CPU time that is 60% of the tests and type checks together. So the ThinkPad may put 15 over the limit too.
- **If no size is left, that is the result.** The mix is then reviewed, with the limit where it is. The honest reading might be that verifying a change in such a project mostly is running tests.
- Neither number is what a real project's structure gives: there, a change is tested directly by about one file, or reached by most of the suite. Only evidence about how many files agents run can settle that, and there is none yet.

## Measuring it on the ThinkPad

It has 4 logical CPUs, and the M4 has 10 faster ones.

- **400 files cannot finish there today.** They would use about 617 s of CPU time at the M4's speed, so at least 154 s on 4 CPUs of that speed, and longer on slower ones. Redline stops a command after 120 s.
- **Proposed: raise the time limit for `test-related` to 30 minutes, and keep the 400.** The limit only stops a program that hangs, and is never part of a time. Dropping 400 would be easier, but the comparison of two machines would then cover fewer sizes and pass more easily.
- A mix set there would take many hours. One run of 400 files says how many, before the set is declared.

## Order of work

Each is a pull request of its own, and each waits for review:

1. **Counting and part C in `make calibrate`,** with the limits above. The present project must fail it.
2. **Redline's reading of power on Linux:** the source, and `powersave` under `intel_pstate`, which results now call a reduced-power mode. It changes `src`, so it belongs here and not with the published sets.
3. **The generator:** packages, setup file and imports. New project IDs, all twelve old limits and part C, and the errors, tests, selections and bundle recorded again.
4. **The protocol, declared again** for the new source, and only then one mix set on each machine, and a repeat set for what the rules leave.

The three sets of 2026-12-26 stay published. They describe the light tests and cannot be compared with anything newer.

## Instead of this

| | Why not |
|---|---|
| Keep the light tests and say so | Honest and free. But testing is the largest thing this workload claims to stand for, and it would understate it by five times. **This is the fallback if part C cannot be met** |
| More test files | The count then stands for cost. 60 files would become about 300, of which most have nothing to do with the edit |
| More imports only | The trial reached 47.0 s that way, 61% of element-web's, mostly by removing types again in every process, which Vitest does not do |
| Slower test cases | They are 11% of the cost in element-web, and it would be work for its own sake |
| Vitest in Redline | Hundreds of packages to pin, and no longer one tool per platform |

## Decisions needed

1. **Heavier tests as above, or the present ones, labeled as light?** Recommended: heavier.
2. **Part C's limits.** Recommended: as above.
3. **The time limit for 400 files.** Recommended: 30 minutes.
4. **A second project's tests as a check, not for tuning?** element-web is heavy on views, and Playwright's tests need browsers. Recommended: yes, with one of the [nine projects](design-typescript-workload.md#the-project) that has few views, chosen before its tests are measured. It would show how far element-web is from others. It does not hold up steps 1 to 3.

**Not part of this:** the build step. It [costs a quarter](validation.md#2-is-the-mix-realistic-not-shown-and-partly-contradicted) of what the same tool needs for element-web's scripts, and far less than that project's own production build. That stays open.
