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

## Mac ARM64 replay on 2027-01-02

**All six same-path comparisons passed. All six raw manifest pairs differed.** The two runs used the guard and comparator from `3dc93df5e365eb4507bd7f504e20acea2c5762da`. The [original replay](excalidraw-local.md) remains a failed byte-for-byte check.

An initial setup quoting error led to unpacking pnpm before verification. Nothing ran from that copy. It was discarded and setup restarted with the verified archive. The new fixture, notices, lockfile, tools and 1,207 package archives matched the previous pins. The guard launches through a shell, which can add environment variables. Setup and local capture checks ran separately from the offline commands.

One containment check before the pair passed 20 probes. Both runs used the same private path sequentially, fresh inputs and the same extra case reports as before. Each ran 33 commands. The guard also covered the containment probe and online store fetch. No timeout, interruption, excess output, leftover or unresolved final scan was recorded. No real application process needed forced cleanup.

All four offline installs passed. Both baselines passed. Each edit produced exactly the five expected TS2345 errors (exit 2). After adapting the callers the typecheck passed and only the selected X assertion failed (10.5 against 10, exit 1). Repair passed the target with 14 skipped. All 41 related case identities and outcomes matched baseline. All four production builds passed. Both patches matched the [five-file digest](excalidraw-local.md#results-in-both-completed-replays).

The twelve captures matched a separate manifest walk. Each installed pair differed in the two pnpm files out of 68,274 entries. Each build pair differed in the sitemap and service-worker map out of 556. Each final worktree pair differed in those four files plus the Vitest cache out of 68,833. The fresh caches confirmed only four durations varied. The table gives raw manifest SHA-256 values.

| Stage | Replay 1 | Replay 2 |
|---|---|---|
| Baseline, installed | `c0da21fdb3aff8b120aefb92766239a8ff1eef731a5e500210ef038f6544b2a9` | `cbb9c028f2d764ce543eb3f824229c65e911d53b88d9c2d05458b34429e8510c` |
| Baseline, build | `2f4d2f0dfe3cc0a3e9560b53a2b4bcfcb7109451c5e5f06f25a7f4bcd0ee489f` | `e86a684f165fd78efc070e8c1027bab3083db26508eca1cded15893a42283633` |
| Baseline, tested | `1755b2044bd7f04827ea15ce1e6fde8de3cfd17f73579fc6c73edb8b396178c2` | `02e9698654b4db7fac086ee8f2c414fbd7b34dc23868e11d5c224fc39b3d2d92` |
| Edit, installed | `8ad8fc64bf9609ca119cad516b4d916f4ea20b6ae4be086453d904a7c0134226` | `725e68987480a9483bba38a1cd25f6e5048dde9233fb46a86db94ed8ba234e4a` |
| Edit, build | `094f914c364058c44a66a1a32ee213896e60014d8aabdfac220fc3ee6bf3df95` | `30a9503f33d51020334bf436b3a46297255ee24bfc8eaf2401c83c80b382622d` |
| Edit, tested | `019e1f6ff0bd7b35a057063a788d0f9f7e1c32bfe1d2924e94070a068e5d4a3c` | `adc83a8593ce97ed40761e64cc61af9729dab689bd7b2f902d8847fd71b99950` |

**Location still matters.** The source map contains the workspace directory ten times in `sourcesContent`. A different root from the original replay changed those bytes. The comparator rejected changing that text or a cached failure flag in copies of the new captures, even with updated hashes. Keep those checks. Review how to give isolated agents stable paths before testing across locations. Linux, simultaneous agents, cache expiry, resource accounting and physical validation remain open.
