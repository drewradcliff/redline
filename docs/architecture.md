# Architecture

Redline is one Blood package with no third-party dependencies and no native helper.

```
main ─ cli ─┬─ doctor ─────────────┐
            └─ runner ─┬─ worktree ─┼─ exec ─ Git and system tools
                       ├─ fixture ──┤
                       ├─ platform ─┘
                       └─ report ─ stats
```

| Module in `src/` | Responsibility |
|---|---|
| `main` | Entry point; turns the last errors into an exit status |
| `cli` | Arguments, limits on them, output, exit statuses |
| `doctor` | Describes the machine and names anything that would stop a run |
| `runner` | Owns the workspace, signals and the order of a run |
| `fixture` | Generates the repository and the answers the workload must produce |
| `worktree` | The workload: five operations, each timed and then checked |
| `exec` | Starts one program with a fixed environment and time limit, and times it |
| `platform` | Every operating system difference: hardware, power, file system, Git |
| `stats` | Median, minimum, maximum and median absolute deviation |
| `report` | The result document, warnings, what may be published, JSON and terminal text |

## Decisions

**Blood's process layer is used directly.** Its spawn-to-exit times matched a Python reference to within run-to-run noise, and it waits on kernel exit notifications. Its *batch* runner (`std.sys.run_batch`) sleeps for a millisecond or more between checks, so it must not be used for timing, including when concurrency is added.

**Every child leads its own process group.** Blood does this for any command with a time limit. A timeout therefore kills the child's descendants too, and Ctrl-C reaches only Redline, which finishes the current operation, removes the workspace and reports an interrupted result. It checks before each operation and once more after removing the workspace, so an interrupt during the last operation counts too. The cost is that Ctrl-C waits for the operation in progress.

**Cleanup is enforced by the compiler.** The workspace (`std.test.TempDir`) and the signal watcher are linear values: code that could return without releasing them does not compile. `TempDir` also refuses to delete anything it did not create.

**The workload supplies its own expected answers.** The fixture generator knows which lines the search must print and the whole patch the diff must show, so checks compare exact results instead of exit statuses.

**System facts come from standard tools and `/proc`,** not foreign function calls. This keeps the package free of unsafe code, and the parsers are tested on both systems' output from either one.

**Failure stops the run.** The workload is deterministic, so a failure means something is broken; continuing would only produce more suspect samples.

## Adding concurrency

`worktree.run(fixture, slot, stop)` changes nothing but its own worktree directory, returns its samples and holds no global state. Running several agents means calling it with different slots from Blood tasks. Three things still need work: Git locks parts of the shared repository while adding and removing worktrees, `stop` consumes a signal so only one caller may poll it, and samples will need start times.

No general workload interface exists yet. The second workload should decide its shape.
