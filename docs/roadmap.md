# Roadmap

The order matters: **a realistic workload comes before concurrency.** Running 20 agents on today's small Git workload could say something about the file system, and still mislead about how many agents a machine can handle.

## Done

- **1. First workload:** research, the pinned toolchain, `doctor`, `run`, one sequential Git workload, JSON results and tests.
- **1.1. Review fixes and CI:** whole-diff checks, relative paths, late interrupts and private paths. `make verify` runs on macOS ARM64, Linux x86-64 and Linux ARM64 for every pull request.

## Next: 2. Realistic development workloads

Today's fixture has 2,000 files, 3.7 MB of source and 16 edited files, with no dependencies, compilation or tests. Agents do run those: [checking their work](https://nilenso.github.io/swe-bench-pro-cost-token-time-analysis/reference.html) was 5% to 30% of their steps in one benchmark, depending on the model. They are a small share of the *time* agents spend, but they are what fills a machine's CPUs and memory. See [the evidence](research.md#what-agents-run).

- Add a workload that edits code, checks types, builds and runs tests, including a failing test that a second edit fixes. TypeScript is the first candidate: see [the proposed design](design-typescript-workload.md).
- Generate its project and calibrate it against a pinned real one, on type complexity and dependency structure as well as size.
- Pin its tools by version and checksum. Install them in a separate setup step, so that a run still needs no network.
- Check every result exactly, as the Git workload does.
- Keep the Git workload as its own benchmark, and add larger repositories to separate fixed costs from per-file costs.

This is **2.1**, done when it meets [the design's conditions](design-typescript-workload.md#done-when). All its steps are built. [Validation](validation.md) is incomplete: it needs tests that [load what real ones do](design-test-cost.md), which [the present ones do not](calibration.md#what-the-tests-load), and then sets from the Mac and from a physical Linux machine, which is ready. **2.2** adds offline package installation, before any concurrency. A Python workload follows, before any claim about agents in general.

A [separate proposal for a pinned TypeScript application](design-real-typescript.md) would add one real example alongside the generated project. The conditions for 2.1 stay in place.

## Then

- **3. Concurrent execution and scheduling.** `--agents N`, bounded by CPUs, memory and free space. Record start times, treat a round of agents as the unit of comparison, and measure Redline's own overhead: without these, a concurrent result cannot be trusted. Add an activity profile with idle periods, kept apart from the continuous workloads: they answer different questions.
- **4. Resource telemetry.** CPU time and peak memory for each command ([Blood does not report them yet](https://github.com/anomalyco/blood/issues/5068), and Linux's peak memory [needs care](research.md#limitations)), disk activity, thermal state, and whether the machine is a container or virtual. Then `redline compare`, which refuses different workload versions and reports uncertainty.
- **5. Saturation detection.** Find where throughput stops scaling, say which resource ran out, and test whether it holds in sustained runs.
- **6. Benchmark scoring.** A score needs results from many machines first. So this starts with a separate public result format that lists every field allowed in it, for people to share by hand after seeing exactly what it holds.
- **7. Terminal experience.** Live progress and clearer results, without affecting the timings.
- **8. Public leaderboard.** Submissions in the public format only, and only when someone chooses to send one.

## Open questions

- How can a build and test workload use the same tools on every machine without favoring one platform?
- Should macOS comparisons use Apple's Git launcher, or the Git behind it?
- Can one packaged Git build be used everywhere, so that results compare machines and not Git builds?
- How should cold caches be handled without elevated privileges?
