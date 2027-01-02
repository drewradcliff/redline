# Comparing private Excalidraw replays

This is an untimed feasibility check for the [private Mac fixture](excalidraw-local.md). The original byte-for-byte comparison failed. Its missing Vitest cache bytes prevent applying this check retrospectively. Keep the original finding.

## What has to match

Use the same [pinned source, notices, tools, setup and sandbox](excalidraw-local.md#preparation-and-isolation). Make two fresh copies at the same absolute path, one at a time. Keep inputs and raw evidence private. Require the [exact edit and outcomes](excalidraw-local.md#results-in-both-completed-replays) independently of file comparisons. A matching pair of wrong results still fails.

Take a [raw manifest](excalidraw-local.md#why-reproducibility-failed) after installation, of the production build, and of the final worktree before removal. Capture the files below at each applicable stage. Retain the original bytes and hashes before comparing. Compare baseline to baseline and edited to edited. Require matching paths, types, modes, link targets and contents. Verify captured bytes against the size and digest in their own manifest.

| File | Only values allowed to differ |
|---|---|
| `node_modules/.modules.yaml` | The top-level `prunedAt` GMT date, with the correct weekday and pnpm 11.28.12 |
| `node_modules/.pnpm-workspace-state-v1.json` | Top-level `lastValidatedTimestamp` (13 decimal digits), `validation.recordedAtNs` and the single pinned lockfile's `mtimeNs` and `ctimeNs` in `validation.files` (19 digits each) |
| `sitemap.xml` in the build | One `lastmod` UTC timestamp with milliseconds |
| `sw.js.map` in the build | The 32 lowercase hexadecimal characters in `../../tmp/<id>/sw.js` at `sources[0]` |
| `node_modules/.vite/results.json` after tests | Durations from zero through the 900-second command limit in the four passing Vitest 3.0.6 entries for pixelSnap, pan, newLinearElementRender and scroll |

Check the structure and values on both sides. Compare every other byte, including whitespace, key and file order, lockfile content, source text and mappings. Reject malformed or missing evidence, changed case outcomes or extra cache entries. Preserve raw differences even when the comparison passes.

## Check a captured pair

While each worktree still exists and the command has stopped, call `compare.capture(stage, tree, destination)` from [compare.py](../validation/excalidraw/compare.py). Use a fresh private destination outside the worktree. For `installed` and `tested`, capture the worktree root. For `build`, capture its `excalidraw-app/build` directory. Check the returned SHA-256 against the independently recorded raw manifest. Keep that record with the command outcomes.

From the repository root run the following once for each of the three stages on each of the two tracks. Supply the two capture directories and the absolute path originally used for the worktree.

```sh
python3 -I -B validation/excalidraw/compare.py "$stage" "$first" "$second" "$worktree"
```

Require six successful comparisons. Exit 0 reports manifest digests and which fields varied. Exit 1 rejects the pair and exit 2 indicates incorrect usage. An exception, missing comparison or any other nonzero status also blocks the replay.

## Verify cleanup on the Mac

Use [Guard](../validation/excalidraw/guard.py) for each offline command, in the main thread of the private launcher. Supply the reviewed default-deny profile and fixed environment. A profile is trusted input. The guard checks process identity and cleanup. It cannot verify the profile's network or filesystem restrictions. Repeat the containment probes before running application code.

```python
with Guard(profile) as command:
    command.start(argv, cwd=worktree, env=environment)
    result = command.wait(timeout=limit)
```

Retain the result privately. Reject any exception, unexpected exit, timeout, interruption, excess output or leftover, even if cleanup succeeded. Apply this to expected test failures too. Keep the 600-second install and 900-second command limits. Never fall back to an unsupervised launch.

A helper shell inside the command's sandbox can signal only that sandbox's processes. The launcher can stop its own unreaped child. It never signals a PID from a scan. The guard checks two random sandbox permissions in a fixed order and checks process identity on both sides of the query. For each candidate the helper checks signal permission before requesting termination. The kernel enforces the sandbox boundary again at delivery. This also covers a grandchild that starts another session or closes its pipes.

Before each command the guard tests the boundary with two children it owns. Only the one inside may be stopped by the helper. It repeats process scans during cleanup and rejects unresolved observations. This relies on undocumented macOS interfaces, including `sandbox_check`. Loss of the helper can prevent cleanup. Killing the launcher itself with SIGKILL can leave processes behind. In either case stop for inspection. This procedure establishes no CPU or memory accounting.

`make test-validation` uses invented captures and a simulated process table. The private Mac check also exercised seven stand-ins with known PIDs across three groups. They covered a successful and a failing parent leaving children, inherited pipes, a detached orphan, two timeouts and launcher interruption. The independent PID checks found no survivors and an unrelated control stayed alive.
