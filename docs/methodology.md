# Methodology

This describes `git-worktree-lifecycle` version 1 and result schema `redline.result/1`.

## Fixture

`src/fixture.blood` generates 2,000 TypeScript-like files (3.7 MB) in 100 directories. Contents, author and dates are fixed, so every machine must produce commit `013dc582ef35fbdbbf00906768953370f5c2e332`. Redline refuses to run on any other. The repository is packed, as a clone would be. None of this is timed.

## Operations

| Operation | Timed | Then checked, untimed |
|---|---|---|
| `worktree_add` | `git worktree add --detach` | The worktree exists |
| `search` | `git grep -n --fixed-strings` for one identifier | Output equals the 50 expected lines |
| `edit` | Read, change and rewrite 16 files inside Redline | Every file changed |
| `diff` | `git diff` | The whole patch equals the expected one, computed without Git: every path, line and blob ID. Git may shorten the IDs |
| `worktree_remove` | `git worktree remove --force` | The directory is gone |

`total` is the sum of the five. It leaves out checks and Redline's own work between operations. After the last iteration, Redline confirms that the main repository is unchanged.

Each Git time runs from just before the process is created until it has exited, on a monotonic clock that stops during sleep on macOS (`CLOCK_UPTIME_RAW`; `CLOCK_MONOTONIC` on Linux). It therefore includes starting Git. `git_start` reports that floor separately as the time of `git --version`, and it is never subtracted.

`edit` writes in place without `fsync`. No operation measures durable storage.

## Controls

- Git reads only Redline's configuration. Hooks, the file system monitor, automatic maintenance and signing are off, and `checkout.workers` is 1, Git's default.
- Git's environment is a fixed list, plus the caller's `PATH`.
- `git grep` is used so that every machine runs the same search code. Agents often use ripgrep, which would add a dependency.
- `--force` is needed because the worktree has been edited. It also skips the status check that an unforced removal makes.

### Index timestamps

Git compares file times in whole seconds and rereads every file that is not older than its index. In early runs `diff` took from 13 to 50 ms depending on where within a clock second the checkout landed. A separate test confirmed the cause: with 265 files sharing the index's second it took 13 ms, and with all 2,000 it took 35 ms.

Redline now dates the new index two seconds ahead, untimed. This matches what any later index refresh leaves behind. The range fell to 9.7–11.3 ms over 60 iterations. A real agent's first `git diff` straight after a checkout can be slower than reported here.

## Statistics

Redline reports the median, minimum, maximum and median absolute deviation of measured iterations that completed. Warmups are recorded but not summarized. No outlier is removed and there is no score. With 20 samples, a 95th percentile would rest on one value, so none is reported.

These figures describe one run. Two runs should be compared only with the same workload version, and preferably after several alternating repeats: differences between runs can be larger than the spread within one.

## Conditions

| Condition | Handling |
|---|---|
| Caches | Warm and not controlled; recorded as `warm_uncontrolled`. Clearing them needs elevated privileges |
| Background load | Load average recorded before and after; noted above a quarter of the logical CPUs |
| Power | Power source and mode recorded where readable; battery and low-power modes noted |
| File system | Type and free space of the working directory recorded; in-memory file systems noted |
| Git | Version recorded, and the path when it is a standard install location; otherwise `<custom>` |
| Heat | **Not measured.** Look for drift across the iterations |
| Spotlight, antivirus, containers and virtual machines | **Not detected** |

On many Linux systems `/tmp` is held in memory. Use `--workdir` to measure a disk.

### Git on macOS

`/usr/bin/git` is Apple's launcher, which finds the real Git on every call. On the development machine it took about 6 ms to start, against 3 ms for the Git it launches. Redline measures it by default because that is what agents run, notes it in the result, and offers `--git` to separate the launcher from the rest.

## What the results do not show

- **How many agents a machine can run.** Only one runs at a time.
- **Overall agent performance.** These are frequent operations but probably a small part of agents' tool time. In [TraceLab's data](https://arxiv.org/html/2606.30560), calls over a minute were 4% of calls and 85% of tool time. Builds, tests and installs are not here yet.
- **File system speed.** `worktree_add` combines process creation, decompression and file creation.
- **Why one machine is slower than another.** Hardware, operating system, file system and Git build all differ at once.
