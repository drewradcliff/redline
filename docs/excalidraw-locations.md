# Excalidraw in two workspaces

This check is for the [private Mac ARM64 fixture](excalidraw-local.md) only. The [same-path comparison](excalidraw-comparison.md) still rejects changes to embedded source. Keep that entry point and all prior results. The question here is whether two fresh locations produce the exact expected files, including the paths each tool would write at that location.

## Where paths come from

Changing the application, pnpm configuration or build flags would change what the edit exercises. Keep the screened commands and every file. Use the actual location of each run as an input to verification.

| File | Expected location information |
|---|---|
| `sw.js.map` | Ten absolute Workbox 7.3.0 imports in the single source at `sourcesContent[0]` |
| Main index map | One relative path at `sources[10]`, checked against the depth of the asset directory |
| `.git` | One pointer to the worktree registration under the private repository |
| 250 pnpm launchers under `.bin` | Seven per file, three in each of two `NODE_PATH` assignments and one in the target comment |
| `node_modules/.modules.yaml` | One store directory |
| `node_modules/.pnpm-workspace-state-v1.json` | Thirteen project keys, one store directory and one lockfile key |

The same-path captures retained the service-worker map and pnpm metadata. They retained only hashes for the launchers and Git pointer. One separate frozen offline install supplied those bytes. In memory, substituting each earlier directory at the observed positions reproduced the original sizes and SHA-256 values for all 251 files in all eight prior installs. None of the original records changed.

The baseline and edited service-worker maps differ in generated asset references and the page revision. Check each against its own reference. A replacement in source text, an import from another package or a change to the mappings must fail, even if both new runs agree.

## How to verify a pair

Use the [same inputs and offline procedure](excalidraw-local.md#preparation-and-isolation) and [guard and containment checks](excalidraw-comparison.md#verify-cleanup-on-the-mac). Keep all notices and both avatar exclusions. Use fresh private copies in two separate physical directories of different depths and lengths. Use plain ASCII letters, digits, dots, hyphens and underscores in path components. No aliases, links, dot segments or nested roots. Run sequentially. Record each absolute root in the launcher before starting the worktree at `ROOT/wt`. Check every command, case, patch and removal as before. Compare the writable store with its prepared copy. Require exactly one new link in `v11/projects`, named with the first 32 lowercase hex digits of SHA-256 of the absolute worktree path, pointing to that worktree.

After commands have stopped, call `relocate.capture(stage, tree, destination)` from [relocate.py](../validation/excalidraw/relocate.py). Capture the worktree for `installed` and `tested`, and its `excalidraw-app/build` directory for `build`. Use a new private destination outside the run directory named `TRACK-STAGE` under the replay's evidence directory. Compare the raw manifest with a separate walk. Retain both and the original bytes of each file subject to comparison by field. Capture checks the physical path and Git pointer and records the worktree path, device and inode. Require the same identity across stages and distinct identities across locations. This relies on a trusted private launcher and intact local records. Hashes alone cannot authenticate who made a capture.

Supply the two evidence directories and both roots from the launch records, in matching order.

```sh
python3 -I -B validation/excalidraw/relocate.py baseline "$first" "$second" "$first_root" "$second_root"
python3 -I -B validation/excalidraw/relocate.py app "$first" "$second" "$first_root" "$second_root"
```

Both commands must exit 0 and report three stages each. Check the reported raw SHA-256 values against the launch records. Each replay must preserve the complete build in the tested tree and both pnpm state files from installation.

The verifier binds retained files to their raw rows. For comparison in memory, substitute byte 1 at each [previously validated field](excalidraw-comparison.md#what-has-to-match) and byte 0 for the exact absolute root at the positions above. For the relative path, restore only the verified climb count to the eight levels of the original reference. Reject either byte in those input files. Recompute their sizes and SHA-256 values. Keep all other manifest bytes. Hash the resulting manifest using SHA-256. Each digest must match the pin derived from both prior same-path captures before the new replay. This fixes all import suffixes, other source text, mappings, modes, links and ordinary files, even if the same unexpected change occurs twice. The two installation pins coincide because the edit follows installation.

## First cross-location attempt

**Both comparisons failed at the build** with `ce7bd8194f804bb3b34a0abaebeff430c6fd39d3`. The roots were 51 and 76 characters long, five and six directories deep. Both replays completed the expected [edit, failure, repair and build](excalidraw-local.md#results-in-both-completed-replays). All 68 guarded commands had the expected exits and clean final scans. The private evidence manifest has SHA-256 `c31c3315e472c0d3c46626900ea1ca9d24e196dd759ba95a76f09d3bd574a86f`. It covers the command records and captures. The retained trees were verified separately.

The two older pairs used different names at the same depth. Changing depth exposed one more relative path in the index map. The baseline file is `assets/index-CGHvoZ1r.js.map` and the edited file is `assets/index-SVXNe0il.js.map`. From `ROOT/wt/excalidraw-app/build/assets` to the virtual module `/@vite-plugin-pwa/virtual:pwa-register`, the path climbs four levels plus the depth of ROOT. The maps contained nine and ten climbs. Restoring eight in that one string reproduced the exact earlier file size and SHA-256 on both tracks, with every other byte intact. This diagnosis leaves the original failures in place.

For a fresh check, require the exact unescaped relative path at that index in the track's own map. Retain the raw map at build and after tests. Use the original pins. Any other difference blocks the check.

## Fresh Mac ARM64 pair on 2027-01-02

**All six comparisons passed. All six raw manifest pairs differed.** The fresh pair used `ab428d1d5cf97d45b15f5d0581a2551fea41d137`. The two new roots were 55 and 72 characters long, seven and nine directories deep. Both tracks had the predicted 11 and 13 climbs. The private evidence manifest has SHA-256 `8ee4268383bf83af11c59300442c70ce32cc75eb9120ec89d5b49927cbbd99c3`.

Each location passed 20 containment probes before use. The 68 guarded commands across both replays had the expected exits, with no timeout, interruption, excess output, leftover or unresolved final scan. All four frozen offline installs and production builds passed. Each edit produced the same five TS2345 errors. Adapting the callers cleared the errors and exposed the intended X assertion failure at line 308 (10.5 instead of 10). Repair passed the target with 14 skipped, then all 41 related cases. Case identities and the [five-file patch digest](excalidraw-local.md#results-in-both-completed-replays) matched. Each worktree was removed and unregistered. Each copied store gained only the expected project link.

All 12 raw captures matched separate manifest walks. On each track, 253 of 68,274 installed entries differed (Git pointer, launchers and pnpm files), three of 556 build entries differed (sitemap and both maps), and 257 of 68,833 final entries differed (all of those and the Vitest cache). The table gives raw manifest SHA-256 values.

| Stage | Replay 1 | Replay 2 |
|---|---|---|
| Baseline, installed | `ff8488d63c1f1d67efecb1c0a75d8d61c8f4f7cad9b6fc36c2024ef66a726b72` | `a8623e0dadcb74171df3228a59a5de2d8959f833cd935a6e22ace83543855651` |
| Baseline, build | `358d544bcf91b7b85251bb21ca9ac1f472c557889fd748c71de56ea627b4d656` | `fb6b0e9f184582328195922ea3c64dd702a4bf5fc20e0db3e632e72075255412` |
| Baseline, tested | `175a2bebd2efef9089551fdcf9c147f9f18864903f0d65e1c6edbcb61af3e8d8` | `abd50451267e494d9c72ea1835677dcf864a33a240a209306531ea636c691e7e` |
| Edit, installed | `e7909e12d738964b675d531c4f3bb57fe627dcfc8be2d1158039e5b053abc282` | `7cbab082085e15f03034a6433e1069e50944ec03f5c8a2b55b8f539ad367f07c` |
| Edit, build | `fa982c785b029679ebdb6c37c62a393a3c813d4e168ecc9113b9f5e615b79a2f` | `4836eda5b66bf230231a5d40397fdb8be1faa6754c277ecd3bcbad6a0e61db6c` |
| Edit, tested | `6c506e605fb1a3cd273ffbba4dded5594d13817de6f497224ca2013c6b0cd529` | `9250e5edf3d376132d88aaaf193c50350415f1eebf118f5970d0d409c1d12625` |

**Scope and next gate.** This covers sequential runs under one private parent with one read-only tool location on one Mac. It establishes no performance or capacity result. Moving tools, cache expiry, concurrent agents and other filesystems remain untested. No real command needed forced cleanup. That evidence still comes from the [guard stand-ins](excalidraw-comparison.md#verify-cleanup-on-the-mac).

Before a Linux replay, review an unprivileged isolation and descendant-cleanup check with stand-ins. Verify platform binaries, notices and offline preparation separately for x86-64 and ARM64. After approval, start with one agent and two fresh locations on x86-64. Require the same edit and outcomes, preserve raw differences and review Linux-specific paths and pins before confirmation. Repeat separately for ARM64. The Mac pins apply only to this fixture on Mac ARM64.
