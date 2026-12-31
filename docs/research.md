# Research

Findings from December 2026: first Blood, then existing benchmarks.

## Blood 0.0.22

Tested on macOS 27.2.1, Apple M4. "Works" means Redline or a probe exercised it on that machine. "Read" means it was only seen in Blood's source or documentation.

| Capability | State | Detail |
|---|---|---|
| Running programs | Works | `std.sys.Process.run_status`: arguments, directory, environment, captured output, exit code or signal |
| Time limits | Works | The child's whole process group is killed. The error is `TimedOut` |
| Timing | Works | `std.sys.Clock.now` is monotonic and in nanoseconds. Start-to-exit times matched Python's |
| Signals | Works | `std.sys.Signals` turns SIGINT and SIGTERM into values the program polls |
| Files | Works | Reading, writing, timestamps, tree removal and safe temporary directories |
| JSON | Works | `@derive(std.Json)`, including reading a result back |
| Arguments | Works | `@derive(cli.Command)` provides subcommands, help, version and errors |
| Tests | Works | Property tests, replaceable services and cached results |
| CPU count, memory, power | Partial | No single API. Redline reads `sysctl`, `pmset`, `/proc` and `/sys` |
| Child CPU time and memory | Read | `std.perf.wait4_rusage` exists, but `run_status` does not report either. Requested in [#5068](https://github.com/anomalyco/blood/issues/5068) |
| Concurrency | Read | `scope`, `fork`, `race` and `PoolTasks`, for milestone 3 |
| Building on Linux | Works | All checks pass on Ubuntu 24.04, x86-64 and ARM64. A user also reported x86-64 working with Clang 19 |
| Building for Linux on a Mac | Partial | Both architectures compiled, but linking failed because Apple's linker cannot produce Linux programs |
| CI | Works | Prebuilt compilers run on GitHub's macOS ARM64, Linux x86-64 and Linux ARM64 machines |

### Limitations

- **Pre-alpha.** Nothing is stable before 1.0, and 0.0.21 and 0.0.22 were released on consecutive days. The version is pinned.
- **The ownership checker has gaps.** Blood's security policy says that it still accepts some unsafe programs.
- **Batch running is unsuitable for timing.** `std.sys.run_batch` sleeps between checks for finished children. Redline does not use it.
- **`std.sys.Fs.write` is not a plain write.** It also flushes to disk and renames. Redline opens and writes the file itself.
- **`std.sys.cwd` needs C-level access** that only `main` has. Redline resolves `.` with `std.sys.Fs.resolve` instead. `std.os.self_path`, which would let the program find files next to itself, needs the same access, so `doctor` looks for the pinned tools in the current directory.
- **`defer` does not run after a trap**, such as an out-of-range index, so a Redline bug of that kind would leave the workspace behind.
- **`TempDir` is part of Blood's test library.** Redline relies on it in production because it checks more before deleting than a local version would.
- **Peak memory from `wait4` is misleading on Linux.** It includes memory inherited from the process that started the child. A tiny `grep` that peaked at about 1.5 MiB was reported as 1.6 MiB from a small parent and 415 MiB from one holding 381 MiB. A C program showed the same, so Linux causes it, not Blood. macOS reported 912 KiB for a tiny child either way. Redline must not compare this figure between systems.

No limitation needed a native helper.

## Existing work

No tool was found that compares ordinary machines, across operating systems, on the development operations agents run. Benchmarking agents' work without a model is not new, though, and Redline should not claim it is.

| Project | What it does | What Redline takes from it | How Redline differs |
|---|---|---|---|
| [Intel AgentSysPerf](https://github.com/intel/agentsysperf) | Replays recorded agent sessions and finds where a server CPU saturates | Reject runs that diverge; say what was not measured | Real Git work on developers' machines, not Linux servers |
| [Metrum Agentic Bench](https://docs.metrum.ai/metrum-ai-bench/v4.2.0/docs/agentic-bench-methodology) | Counts the live agents a GPU server sustains | Count only verified work; validate one agent before many | No model or GPU |
| [TraceLab](https://github.com/uw-syfi/TraceLab) | Traces of real coding agent sessions | Evidence for choosing later workloads and delays | TraceLab is a data set, not a benchmark |
| [Replica](https://github.com/gabrielvfonseca/replica) | Times ways to create workspaces on APFS | Untimed preparation, a pinned fixture, a load check | More than creation, and not tied to one file system |
| [Hyperfine](https://github.com/sharkdp/hyperfine) | Times whole commands | Warmups, no shell, raw samples in JSON | Times and checks each step of a sequence |
| [pnpm-worktree-benchmark](https://github.com/krishhgg/pnpm-worktree-benchmark) | Worktree, install and build at 1, 4 and 8 at once on macOS | Compare rounds of agents, not single worktrees | Several operating systems |
| [Docker's worktree check](https://docs.docker.com/desktop/features/vmm/performance-checks/git-worktree/) | Times worktree creation in a 47,000-file repository | Check the checkout outside the timed region | A full sequence on a generated repository |

Blood's own `bbench` also compares commands, with careful statistics. Its interleaved ordering is a good model for `redline compare`.

[fio](https://github.com/axboe/fio), [fs_mark](https://github.com/josefbacik/fs_mark) and [mdtest](https://github.com/hpc/ior) measure storage and metadata directly. They could help explain a Redline result, but they do not replace real work.

### What agents run

Two sources, which disagree in useful ways:

- **[TraceLab](https://github.com/uw-syfi/TraceLab)** records 51 people's real sessions. In its v0.0.2 data, 3.3% of tool calls took over a minute and made up 83% of tool time. **That time is mostly not builds:** 35% of it was waiting for a person to answer a question or approve a plan, and about 2% was calls that included a recognizable build, test or lint tool. Such calls were 3.4% of shell calls and 4.6% of shell time. Tests started through a plain `python` command or a script are not recognized, so these are low estimates. The projects are mostly Python; TypeScript tools hardly appear.
- **[An analysis of SWE-bench Pro runs](https://nilenso.github.io/swe-bench-pro-cost-token-time-analysis/reference.html)** covers four models working alone on set tasks. Running tests, compiling or otherwise checking work was 30%, 26%, 8% and 5% of their steps.

So long calls are not evidence that builds dominate agents' time. Builds and tests matter to Redline because they load the machine, while waiting does not.

### macOS and Linux

**No controlled comparison of worktree or metadata speed on the same hardware was found.** APFS being slower than Linux file systems remains a hypothesis:

- [A 2018 profile](https://gregoryszorc.com/blog/2018/10/29/global-kernel-locks-in-apfs/) blamed a global APFS lock for slow parallel directory reads. It used an old macOS version and different Linux hardware.
- [Theo Browne's video](https://www.youtube.com/watch?v=9tGrhrVKCrE) describes a move to Linux machines. No transcript was available, so no figure from it is used here.

### Not read

Intel's catalog page did not render, so its public repository was used. Phoronix's [macOS and Linux comparison on an M4](https://www.phoronix.com/review/macos-gravity-linux-m4) refused automated access and is worth reading by hand. The Metrum page was read through a summarizing tool.
