# Excalidraw without the example avatars

**Both offline replays reproduced the regression and repair. The file trees differed.** On macOS 27.2.1 ARM64, one agent ran the [screened edit and commands](typescript-app-screen.md#proposed-excalidraw-iteration) offline without benchmarking. The [full checkout](excalidraw-replay.md) remains on hold. The generated fixture and its calibration are independent.

## Identify the fixture before fetching files

Read the recursive tree of [commit `65d0ecd9010eb5aaba3e504ca7c5bf851e36489e`](https://github.com/excalidraw/excalidraw/commit/65d0ecd9010eb5aaba3e504ca7c5bf851e36489e). Require an untruncated response. Reconstruct the Git tree objects from the listed names, modes and object IDs and check the root against the commit.

| Object | Git ID |
|---|---|
| Upstream tree | `7e5793eadbac0cb19f5a46389f6f85055dcd34df` |
| Omit every occurrence of `doremon.png` | `36208a4665fb89e44247292e92a1143a52cdf38c` |
| Omit every occurrence of `pika.jpeg` | `455ed52a638a0b060fba54892835e8923d671bfd` |
| Expected private tree | `64370f72462511192ed27a782bd6f3001c8c6414` |

Select by blob ID before downloading content. The only differences must be those two files under each of `dev-docs/static/img`, `examples/with-nextjs/public/images` and `examples/with-script-in-browser/public/images`. Omit empty directories as Git does. Verify 1,477 files, 1,459 distinct blobs, three executables. The remaining manifest hashes to `96219b7d19b327731f0aca3875981ab122e0d6ac856c2d0af9ac0e948efec4ae` (SHA-256 of UTF-8 rows in path order, each with mode, space, blob ID, tab, path and LF).

This preserves workspace manifests, lockfile, renderer, tests and build configuration. Git creates and removes fewer files. Never compare it as the original checkout.

For the private root commit `86ace970c1bc4842ebab26fd628beab6c3108d64`, use `git commit-tree` with author and committer `Local Fixture <fixture@invalid> 1798382184 +0000`. The message is `Private local fixture of excalidraw <pin> without two avatar images (six paths)` followed by LF. Substitute the full upstream commit ID for `<pin>`.

## Local copying

Apply the [local-only limits](local-application-rights.md#where-the-boundary-falls). Preserve the MIT and third-party notices privately. Publish only original instructions, upstream references and sanitized evidence. Keep raw evidence private for this review only. Remove disposable copies after verification.

Keep the [original Liberation Sans file](excalidraw-replay.md#what-stopped-the-replay). Mac and Windows records in the name table identify Ascender's Liberation Sans 1.05 and refer to the Liberation agreement. The WOFF2 has no additional metadata or private block. [Upstream identifies the legacy terms](https://github.com/liberationfonts/liberation-1.7-fonts/blob/6cc4767aaec06038eda690ce599130e3b5cc8a49/README.rst#L19-L24). [Red Hat's grant](https://github.com/liberationfonts/liberation-1.7-fonts/blob/6cc4767aaec06038eda690ce599130e3b5cc8a49/License.txt#L4-L12) covers copying and use regardless of delivery mechanism. Keep it with [GPLv2](https://github.com/liberationfonts/liberation-1.7-fonts/blob/6cc4767aaec06038eda690ce599130e3b5cc8a49/COPYING). The converter is unknown. No conflicting conversion terms were found. This supports unchanged private use only for this review. No font substitution or redistribution is approved.

## Preparation and isolation

The lockfile, Node 24.24.0, signed pnpm 11.28.12 archive and 1,207 Darwin package archives matched the [setup digests](excalidraw-replay.md#setup-evidence). Each package matched its locked SHA-512. The archives and prepared package store had the same 41,248 distinct file content hashes. Review covered declared licenses, native binaries and top-level notices. For 99 packages only declarations were available at that level. All four builds preserved the font digest. Neither excluded image appeared in the local Git objects or by filename or content digest in the checked trees.

1. Create a local repository without a remote. Disable hooks, protocols and lazy fetching. During online setup only, run `pnpm fetch --ignore-scripts` on copies of the lockfile and workspace YAML. Save both store and metadata cache.
2. For each replay copy the private repository, store and cache afresh. Use a fixed environment, private home and temporary directory, UTC, offline pnpm, update notifications off and both `pm_on_fail` and `verify_deps_before_run` set to `error`. Use separate detached baseline and edit worktrees sequentially at the same path. In each worktree run `pnpm install --frozen-lockfile --offline --ignore-scripts` across all 13 projects. All four installs in the completed pair passed. Tools and prepared inputs matched before and after.
3. Apply a default-deny `sandbox-exec` profile to each command and descendants. Confine writes to the disposable area. Limit installs to 600 seconds and other commands to 900. The first attempt stopped at the baseline target because Vite could not resolve localhost. Allowing reads of `/etc/hosts` fixed lookup. Containment probes ran again before a clean restart. External DNS, outbound and loopback connections, Unix sockets and access to an outside canary remained blocked.

## Results in both completed replays

The [screen](typescript-app-screen.md#proposed-excalidraw-iteration) gives the commands in order. The installed tools included TypeScript 5.9.3, Vitest 3.0.6 and Vite 5.4.21. Each test command ran again with `--reporter=json --outputFile=<private-file>` to compare case identities. Exit codes agreed.

| Step | Observed |
|---|---|
| Clean baseline | Typecheck, target, related tests and production build exited 0 |
| `app-open`, `app-find` | Clean tree, ten matches including five calls |
| `app-edit`, `app-check-broken` | Exit 2, only TS2345 at interactiveScene line 1666, renderNewElementScene 32, staticScene 420 and pixelSnap 305 and 312 |
| `app-adapt`, `app-check-fixed`, `app-test-broken` | Typecheck exited 0. Target exited 1 at line 308 with X = 10.5 instead of 10. Fourteen skipped |
| `app-repair`, `app-test-fixed` | Restoring zoom passed the one target with fourteen skipped, matching baseline. Numerical inputs and assertions unchanged |
| `app-test-related` | Same 41 cases passed as at baseline across pixelSnap (15), scroll (3), pan (10) and newLinearElementRender (13) |
| `app-build`, `app-diff`, `app-remove` | Build exited 0. Static checks found no missing local HTML assets or relative chunk imports. Exactly five files changed. Worktree removed and unregistered |

Both `git diff --binary HEAD` results with Apple Git 2.54.0 had SHA-256 `057ffe151181c6032d709f389df12ae5f59376a38f1b65c9dbf157ca7164576c`. This establishes behavior for this tree only. No full-checkout comparison ran.

## Why reproducibility failed

Compare like stages across replays. Hash every manifest with SHA-256. Walk depth first in byte order within each directory. Each UTF-8 row contains a type (`F`, `D` or `L`), mode like `0o644` and payload separated by spaces, then tab, relative path and LF. Payload is decimal size and SHA-256 separated by a space for files, `-` for directories or the literal link target. Local paths affect these digests.

| Manifest | Replay 1 | Replay 2 |
|---|---|---|
| Baseline install | `e39572c8dc9feed247241b876d80bf982c4edfb5af25a829c94f52f26db508da` | `57032df84dad05a3923512c4b6b78358a4dc3db10047c0f8928fd3ab17a98ffa` |
| Edit install | `a60f95f13dac15dc66ddca457c03fd248a787be2ab2c70ff310492eec8022610` | `faecf5413bf0332d8f3bbbaa05a7408ae48b3f93bb8c28372e009d9665305822` |
| Baseline build | `5cd8c19a485032dcd4d4bb43b362304cad766e404a1531849aa21247e11a5802` | `b27a8f1bd67eab200f679c6f8e93e5f98281ca31826c4cdd90df7eaaf84d9489` |
| Repaired build | `a8bf0b3f078251647942cc556bc20d711462925347e9ae965f3f89b613a982f2` | `166b52a902e6179212fff32ec98bca4fce7d5bc8fa665435e57838fdd626d5bd` |

- **Installed tree.** Two of 68,274 entries differed under `node_modules`. In `.modules.yaml` only `prunedAt` changed. In `.pnpm-workspace-state-v1.json` only `lastValidatedTimestamp`, `validation.recordedAtNs` and the lockfile's recorded `mtimeNs` and `ctimeNs` changed.
- **Build.** Two of 556 entries differed. Only `lastmod` changed in `sitemap.xml` and only a temporary directory in `sources[0]` changed in `sw.js.map`.
- **After tests.** The additional difference was `node_modules/.vite/results.json`. Only hashes survived cleanup. Two separate four-file runs in a fresh worktree differed only in four duration fields. The cause in the original pair remains unverified.

## Cleanup and next decision

Across both replays the checks detected no timeouts or survivors in 66 commands. Two separate SIGINT checks during typechecking stopped pnpm and left identical worktree manifests and no observed survivors. Both disproved the single-group assumption. The second captured a process table showing four processes in three groups. The original group and path checks could miss a helper.

**The fixture remains ineligible.** Review a field-by-field comparison before any new replay. Preserve raw hashes, validate each variable value and its location, and reject every other change, including altered lockfile or source-map content. Never skip entire files. Capture the original cache bytes next time. Verify descendant cleanup beyond a single group, including forced stops and interrupted installs, tests and builds. Other paths, installation without the metadata cache, cache expiry, Linux, performance and capacity remain untested.
