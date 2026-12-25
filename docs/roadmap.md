# Roadmap

## Done: phases 0 and 1

Research, the pinned toolchain, `doctor`, `run`, one sequential Git workload, JSON results and tests, on macOS ARM64.

## Next: phase 2, Linux and concurrency

1. **Finish Linux support.** `make verify` passes on ARM64 in a container, and a user reported that x86-64 works. Run `make verify` on x86-64 and on a machine that is not virtual, and add CI for tests. CI machines are too noisy for timings.
2. **Run several agents at once** with `--agents N`, bounded by CPUs, memory and free space. Record start times, treat a round of agents as the unit of comparison, and measure Redline's own overhead.
3. **Compare results** with `redline compare`: refuse different workload versions and report uncertainty.
4. **Record more about the machine:** child CPU time and peak memory ([Blood does not report them yet](https://github.com/anomalyco/blood/issues/5068), and Linux's peak memory [needs care](research.md#limitations)), thermal state, and whether it is a container or virtual machine.

Linux comes first because concurrency would build on it.

## Later

- A TypeScript workload with type checking, tests and a build. These probably account for much more agent time than Git does.
- More fixture sizes, to separate fixed costs from per-file costs.
- Simulated model delays, seeded and reported apart from work. Fixed delays can hide a fast machine's advantage.
- Finding the point where throughput stops scaling, sustained runs, and the other modes.
- Published results, and any score. A score needs data from many machines first. Before Redline accepts public submissions, it needs a separate format that lists every field allowed in it, and it must show people exactly what they would send.

## Open questions

- Should macOS comparisons use Apple's Git launcher, or the Git behind it?
- Can one packaged Git build be used everywhere, so that results compare machines and not Git builds?
- How should cold caches be handled without elevated privileges?
