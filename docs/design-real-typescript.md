# Editing and verifying a pinned TypeScript application

**Proposal for review.** Excalidraw is the candidate for a separate workload, provisionally `typescript-app`. It has not been accepted. Git stays the default. The [generated workload](design-typescript-workload.md), its references, twelve limits, [Part C](design-test-cost.md#part-c-provisional-limits) and published results stay as they are. This proposal does not complete milestone 2.1.

How long does one local edit and verification cycle take, and how much CPU and memory does it need? A real application preserves the developers' tool and dependency choices. Keeping it runnable costs maintenance, and the result describes only that application and task.

## Why start with an edit

An untimed check of [element-web at `61a61fea`](../calibration/references.json) reproduced the [recorded selection, counts and outcomes](../calibration/expected/scripts.json). All 727 cases passed in the first 60 unit test files ordered by the SHA-256 of their paths.

- **59 of 60 files** loaded the same package scripts at the same sizes with all their cases and with [none selected](design-test-cost.md#initialization). Setup, imports and test discovery can load most of the code before an assertion runs.
- **21 files** each loaded exactly the two medians, 2,563 scripts and 12,164,306 UTF-16 units, including the simulated browser. In those files, `lodash-es` contributed 640 scripts and 629,553 units. `react-dom` contributed six scripts and 1,205,007 units. The 300 scripts from `aria-query` came from two installed versions.

The exploratory breakdown groups [distinct V8 scripts](design-test-cost.md#what-is-counted) by package name in a verified disposable copy. The checked-in rows retain class totals only. Packaging can move the count without changing what a test detects. Neither loaded size nor script count tells us CPU time, peak memory or whether the edit was checked.

## Select before measuring

1. By source inspection, shortlist up to three maintained open-source TypeScript applications with a user-visible feature, typed callers, local unit tests and a production build. Require documented contributor commands that need no accounts, services, secrets or privileges. Prefer a small, self-contained application when two cover the same work.
2. Prefer MIT, BSD or Apache-2.0 projects. Review the exact license of the source, assets, dependencies and native tools. Record obligations and notices. Ship only a manifest and Redline's own instructions by default. Fetch from approved upstreams during explicit setup. Redistributing any source, patches, binaries or caches requires separate review. Reject unclear rights.
3. Publish the ordered shortlist, exclusions, feature, edit, test selection rule and commands before collecting counts or times. Try the first eligible candidate. Record any failed gate before considering the next. If none qualifies, stop for review. Never choose by speed or proximity to element-web's counts.

The [first screen](typescript-app-screen.md) led to an [asset review](excalidraw-replay.md). The [private Excalidraw fixture](excalidraw-local.md) applies the [local-only review](local-application-rights.md) to a distinct source tree. Approval covers an untimed feasibility check only.

## What must work

**Rebuild offline.** Pin the full commit and digests of the source, lockfile, package manager, runtime, compiler, runner, bundler and platform binaries. Verify downloads. From a verified local store, make two clean, frozen installs with networking and install scripts disabled. Require identical file trees per platform. Only the private Excalidraw feasibility check on macOS ARM64 may report a separate [field-level comparison](excalidraw-comparison.md) alongside raw differences. For different workspace paths, also require the [pinned location checks](excalidraw-locations.md). Check inputs before and after each run.

**Contain the application.** Tests execute third-party code. Require an unprivileged offline run with a fixed environment, writes confined to the disposable workspace and time limits on children. Reject any candidate that needs an exception. Publish only allowlisted metadata and digests.

**One iteration.** Verify a clean baseline first. Freeze the commands, input and output hashes, exit codes, diagnostics and case identities in review. Run these proposed steps in order.

| Steps | Required evidence |
|---|---|
| `app-open`, `app-find` | Fresh worktree at the pin and exact search matches |
| `app-edit`, `app-check-broken` | Change a typed interface and see only the expected caller errors |
| `app-adapt`, `app-check-fixed`, `app-test-broken` | Adapt callers with a deliberate behavior defect. Types pass and the named regression assertions fail |
| `app-repair`, `app-test-fixed`, `app-test-related` | Correct the behavior. Rerun the failing cases and the feature's affected suite. Require every expected outcome |
| `app-build`, `app-diff`, `app-remove` | Verify the production artifact, exact patch and removal of the worktree |

Use the project's normal tools. Select the owning feature suite by source and verify coverage of the changed behavior separately. A crash or missing case cannot satisfy an expected failure. Measure wall time for each listed operation. Keep installation, checks of the output and emergency cleanup outside it. Retain raw samples and failures. Never count a failed iteration.

## Review gates, one PR at a time

1. **Selection record.** Review the shortlist and freeze one candidate and edit. No measurements.
2. **Offline replay.** Demonstrate the exact sequence twice without timing on macOS ARM64 and Linux x86-64 and ARM64. Give each agent its own writable tree, cache, temporary files and outputs. Allow only verified read-only inputs in common. Require two isolated copies to agree and leave no surviving processes or changes after failure or interruption.
3. **Experimental runner.** Record source, build, fixture and configuration digests. Run tools back to back at their default parallelism to represent continuous demand. Use separate diagnostic runs for dependency loading with and without cases, worker counts, whole-tree user and system CPU, and peak memory from simultaneous process samples. Account for shared pages and missed short-lived children. Never sum individual process peaks. Verify detached-process accounting on macOS. Unknowns stay null and block capacity claims.
4. **Physical validation.** Before separately approved sessions, review an application-specific plan for the mix, cache state and machine pair. Apply the existing [conditions](validation.md#conditions) on idle physical macOS and Linux machines on mains power. Keep instrumentation out of timed runs. Investigate any step above [60% of the total](validation.md#mix-sets) before freezing the mix. CI checks correctness only.

On each host, use [five fresh runs](validation.md#repeat-sets) with three warmups and 20 measured iterations each. For the total and each step whose median of run medians is at least 100 ms, the range of those medians divided by their median must be at most 5%. Publish within-run median absolute deviations. Mark shorter steps above 5% unsuitable for machine comparisons. Retain every attempt under the [failure and publication rules](validation.md#failures). Never rerun a complete set for its result.

## What can be compared

Freeze version 1 only after those gates pass. Changes to pins, edits, steps, order, cache policy or timing boundaries require a new version and renewed validation. Never reuse a retired step ID. Retire an unreproducible pin and keep its evidence.

Compare only matching workload versions, inputs, profiles and protocols. A separate bounded profile must record requested limits and verify actual worker counts. Model idle periods separately from peak demand. Capacity claims must wait for [concurrency testing](roadmap.md#then) of throughput, memory pressure and interference as agents are added.
