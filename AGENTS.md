# Working on Redline

These instructions are for every contributor and coding agent. `CLAUDE.md` only includes this file.

Redline is a benchmark. **A wrong number is worse than a missing one**, so measurement integrity comes before features, speed and polish.

## Commands

```sh
make setup     # once: the pinned Blood compiler, into .toolchain
make tools     # once: the pinned TypeScript, Node.js and esbuild, into .toolchain
make repair-tools  # only when `redline doctor` says a tool's files were changed
make test      # after each change
make verify    # before finishing: check, lint, tests, build, end-to-end
make check-typescript  # after changing src/typescript.blood or src/tap.blood: the workload with the pinned tools
make check-project  # after changing src/project: types, tests, bundling, and that all of its packages' code is used
make calibrate      # after changing src/project: compares it with two real projects (downloads them once). It stops if the counts are not the recorded ones
make count-scripts  # after changing what the tests load, calibration/loaded_scripts.py or its two .cjs programs: the counts, sizes and transformations alone, untimed
make installed-baselines  # only to make or repeat the pins of the references' installed packages (downloads them twice)
make held-out test-held-out  # after changing calibration/held_out.py or its pins: the held-out reference (downloads it once)
make test-validation check-validation  # after changing validation/ or a published set
make test-part-c check-part-c  # after changing validation/timing.py or anything it loads from calibration/ and validation/: stand-ins only. The check needs the whole Git history
make calibrate # only for the TypeScript fixture: downloads and measures its reference projects
```

## Blood

Redline is written in [Blood](https://blood-lang.org), which is pre-alpha and changes without backward compatibility.

- Do not write Blood from memory of Rust or Zig. Run `.toolchain/blood-0.0.22/blood guide list`, then `blood guide TOPIC`, or `blood map --sig 'std.path.*'` for exact signatures.
- The version is pinned in `package.blood`, `scripts/bootstrap.sh` (with checksums) and `Makefile`. Change all three together, then re-run a benchmark comparison: a compiler change can move timings.
- The development tools are pinned in `scripts/tools.sh` (archives) and `src/toolchain.blood` (installed files, for all three platforms). Change both together. Check a new archive against its publisher's own checksum before recording it.
- If Blood lacks something, record it in `docs/research.md` and use the narrowest workaround. Do not move the project to another language.

## Measurement rules

1. Time only the operation. Preparation, checks and cleanup stay outside the timed region.
2. Check every operation's result. A failure is reported as a failure and never becomes a sample.
3. Keep every raw sample in the JSON, and never drop outliers.
4. An unknown fact is null, never zero or a guess.
5. Changing the fixture, the steps, their order or what is timed needs a new `VERSION` in `src/worktree.blood`. The experimental TypeScript workload has no version yet. Results from different versions are not comparable. A step ID is never reused or given a new meaning, and no statistic is computed over a category.
6. Say what was observed. A slow operation does not show why it was slow.
7. Do not run benchmarks while anything else is running, tests included.
8. Never write a benchmark number that did not come from a real run.

9. Never change a calibration limit, a reference's commit or what a figure means to make the generated project pass. Bring the evidence to review.
10. Never tune the generator to the held-out reference, Tailwind CSS. Until the generator meets part C of `docs/design-test-cost.md`, do not collect or look at what its tests cost: time, memory, coverage, initialization or module counts.
11. Acceptance data comes only from the protocol in `docs/validation.md`, on an idle physical machine. Declare a change to it before measuring, publish every set, and never repeat a complete one because of its result.
12. Repeat `make calibrate-errors` whenever a reference's commit or the TypeScript version changes.
13. Record new counts of the generated project (`python3 calibration/calibrate.py accept-generated`) only for a deliberate, reviewed change of the generator, after checking the pinned tools and the build. The references' records have to stay exactly as they are.

## Safety rules

- Write only inside the workspace created by `runner.run`. The development tool `generate-project` writes only inside a directory that it has just created.
- Start programs only through `redline.exec`, which sets a time limit and a fixed environment. Start a pinned tool only after `redline.toolchain` finds its files intact. Never let Git inherit the caller's environment: a stray `GIT_DIR` would point it at a real repository.
- Results are published, so put in only what is known to be public. Never add a path or text another program printed: `redline.report.public_git` and `redline.exec.Failed.said` show how. Do not rely on removing known private strings.
- No network access, elevated privileges or uploads.

## Where things are

`docs/architecture.md` describes the modules. Tests sit beside the code as `src/*_tests.blood`; `scripts/e2e.sh` tests the built binary. `calibration/` is a separate development tool in Python, because Blood cannot yet report a child's CPU time: run `make test-calibrate` after changing it, and never move its limits to make a project pass. `validation/timing.py` measures part C's CPU times: never start `make part-c-session` without the maintainer's approval of that session. Failure tests use a real `git` wrapper that fails, hangs or lies (`src/testing_tests.blood`), not a mock.
