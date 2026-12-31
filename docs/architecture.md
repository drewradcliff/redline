# Architecture

Redline is one Blood package with no third-party dependencies and no native helper.

```
main ─ cli ─┬─ doctor ─ toolchain ────┐
            └─ runner ─┬─ worktree ───┼─ exec ─ Git, pinned and system tools
                       ├─ typescript ─┤  (with tap, which reads test reports)
                       ├─ fixture ────┤
                       ├─ project ────┤
                       ├─ platform ───┘
                       └─ report, typescript_report ─ stats
```

| Module in `src/` | Responsibility |
|---|---|
| `main` | Entry point; turns the last errors into an exit status |
| `cli` | Arguments, limits on them, output, exit statuses |
| `doctor` | Describes the machine and names anything that would stop a run |
| `runner` | Owns the workspace, signals and the order of a run |
| `fixture` | Generates the repository and the answers the workload must produce |
| `project/` | Generates the TypeScript project: its import graph, modules, tests and packages. `kits/` holds the code of the packages that run. The TypeScript workload uses it |
| `generate` | A second program, `build/generate-project`, that writes that project to a new directory for `make calibrate` |
| `worktree` | The Git workload: five steps, each timed and then checked. Also the loop over steps that both workloads use |
| `typescript` | The experimental TypeScript workload: thirteen steps, the edits they make, which tests are related, and what every tool must give |
| `tap` | Reads the pinned Node.js's test report, and refuses anything but its exact form |
| `typescript_report` | That workload's own result document |
| `exec` | Starts one program with a fixed environment and time limit, and times it |
| `platform` | Every operating system difference: hardware, power, file system, Git |
| `stats` | Median, minimum, maximum and median absolute deviation |
| `toolchain` | The pinned TypeScript, Node.js and esbuild: which files they must be, and whether they are |
| `report` | The result document, warnings, what may be published, JSON and terminal text |

## Decisions

**Blood's process layer is used directly.** Its spawn-to-exit times matched a Python reference to within run-to-run noise, and it waits on kernel exit notifications. Its *batch* runner (`std.sys.run_batch`) sleeps for a millisecond or more between checks, so it must not be used for timing, including when concurrency is added.

**Every child leads its own process group.** Blood does this for any command with a time limit. A timeout therefore kills the child's descendants too, and Ctrl-C reaches only Redline, which finishes the current step, removes the workspace and reports an interrupted result. It checks before each step and once more after removing the workspace, so an interrupt during the last step counts too. The cost is that Ctrl-C waits for the step in progress.

**Cleanup is enforced by the compiler.** The workspace (`std.test.TempDir`) and the signal watcher are linear values: code that could return without releasing them does not compile. `TempDir` also refuses to delete anything it did not create.

**The workload supplies its own expected answers.** The fixture generator knows which lines the search must print and the whole patch the diff must show, so checks compare exact results instead of exit statuses.

**A tool is checked by its files, not its version.** A changed compiler can still report the right version. `make tools` checks each archive, and `doctor` then hashes every installed file on each call and starts a tool only if all of them match. On an Apple M4 the whole of `doctor` took 0.2 s of CPU time. `make tools` checks the installed files the same way, and never replaces changed ones by itself: `make repair-tools` does.

**A command that should fail must fail exactly as expected.** `exec.Tool.run_expecting` accepts one exit status and nothing else, so a type checker that wrongly passes, or crashes, is a failure. The status alone is not proof, so a workload must check the output too.

**System facts come from standard tools, `/proc` and `/sys`,** not foreign function calls. This keeps the package free of unsafe code, and the parsers are tested on both systems' output from either one. The reader of Linux's power settings takes the directory to read as an argument, for tests with made-up files. The program always passes `/sys`, and nothing at run time can change that.

**Failure stops the run.** The workload is deterministic, so a failure means something is broken; continuing would only produce more suspect samples. If cleaning up then fails too, the result says so in a warning, and the first failure stays the reason.

**Calibration is a separate program.** `make calibrate` downloads and measures two real projects for the [TypeScript fixture](calibration.md) to resemble. It is a Python script because Blood [cannot yet report](https://github.com/anomalyco/blood/issues/5068) a child's CPU time. It shares only `doctor` and the pinned tools with Redline, and nothing in `src/` refers to it. `calibration/provenance.py` records [where its results come from](calibration.md#where-a-result-comes-from), `calibration/loaded_scripts.py` counts [what the tests load](calibration.md#what-the-tests-load), before the first case and in all, what runs of it, what test files share and how often a module is transformed, with one small program that notes the texts of scripts and one that finds source map comments, and `calibration/baselines.py` finds out [which packages have to be installed](calibration.md#how-the-pins-are-made). `validation/timing.py` measures [the CPU time of the tests](calibration.md#the-cpu-time-of-the-tests) in a session of its own. It starts the same commands through `loaded_scripts.py`, and uses `validate.py`'s checks of the machine and its conditions.

## Adding concurrency

`worktree.run(fixture, slot, stop)` changes nothing but its own worktree directory, returns its samples and holds no global state. Running several agents means calling it with different slots from Blood tasks. Three things still need work: Git locks parts of the shared repository while adding and removing worktrees, `stop` consumes a signal so only one caller may poll it, and samples will need start times.

## Two workloads

`runner` calls each workload by name. There is no general workload interface: the two share functions, and nothing is registered or looked up.

- **Shared:** the workspace, signals and the order of a run (`runner`); stopping, failing and cleaning up between steps (`worktree.iterate`); creating and removing worktrees; summaries.
- **Separate:** the steps and their checks, the fixture, and the result document. The TypeScript workload is not validated, so its document has its own schema and the Git workload's could stay exactly as it was.
