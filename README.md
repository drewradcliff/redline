# Redline

An open-source benchmark for how well a machine runs the development work coding agents do.

**Status: early.** Redline has one finished workload, runs one simulated agent at a time and is developed on macOS on Apple silicon. A second workload, which edits, type-checks, tests and builds a TypeScript project, is experimental. Redline does not yet say how many agents a machine can handle.

Redline needs no API key, account or network access to run, and it never uploads anything.

## Set up

You need Git 2.32 or newer, `make`, `curl` and Clang 16 or newer. On macOS 15+, `xcode-select --install` provides all of them.

```sh
make setup    # installs the pinned Blood compiler into .toolchain, checked against a SHA-256 in this repository
make build    # writes build/redline
```

`make tools` also installs pinned versions of TypeScript, Node.js and esbuild into `.toolchain`: a 68 MB download that takes about 160 MB of disk. **Only the experimental [TypeScript workload](docs/design-typescript-workload.md) needs them,** [measuring the real projects](docs/calibration.md) it must resemble, and [validating it](docs/validation.md).

Linux works too, on x86-64 and ARM64. `make verify` runs there and on macOS for every pull request.

## Use

```sh
build/redline doctor            # what this machine is, whether the benchmark can run, and whether the pinned tools are intact
build/redline run               # 3 warmup and 20 measured iterations, about 8 seconds
build/redline run --json > result.json
```

| `run` option | Meaning |
|---|---|
| `--workload NAME` | `git` (the default), or `typescript`, which is **experimental and not validated: do not compare or publish its timings**. It needs `make tools`, and must be started from the repository's root |
| `-n`, `--iterations N` | Measured iterations, 1 to 1000 (default 20) |
| `--warmup N` | Unmeasured iterations first, 0 to 100 (default 3) |
| `--workdir DIR` | Where the temporary workspace goes. This chooses the disk and file system being measured |
| `--git PATH` | Benchmark this Git instead of the first on `PATH`. A name without a slash is looked up on `PATH`, so use `./git` for a file in the current directory |
| `--json` | Print the whole result, raw samples included |

Progress goes to stderr and results to stdout. Exit statuses are 0 for a valid result, 1 when the workload failed, 2 when the arguments are wrong or the machine cannot run it, and 130 when interrupted.

## What it measures

Redline generates a 2,000-file Git repository in a temporary directory. Each iteration then creates a worktree, searches it, edits 16 files, reads the diff and removes the worktree. Every step is timed separately and its result is checked. A failed step stops the run and is never counted as a timing.

[docs/methodology.md](docs/methodology.md) says exactly what is timed, and what the numbers do not show.

## Safety

- Redline works only in a new temporary directory and removes it afterwards, including after Ctrl-C.
- Git and the pinned tools run with their own configuration and environment, so they cannot reach your repositories.
- Results leave out hostnames, usernames and private paths. A Git outside the standard install locations is recorded as `<custom>`, and what a failed command printed is shown only on the terminal.
- It needs no elevated privileges, and every program it starts has a time limit.

If Redline itself is killed with `SIGKILL` or crashes, a directory named `.redline.blood-tmp-*` can stay in the temporary directory. It is safe to delete.

## Develop

`make verify` runs the type checker, linter, tests and end-to-end checks. See [AGENTS.md](AGENTS.md) for the working rules, and [architecture](docs/architecture.md), [research](docs/research.md) and [roadmap](docs/roadmap.md) for the rest.

## License

[MIT](LICENSE)
