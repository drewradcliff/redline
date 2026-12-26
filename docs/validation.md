# Validating the TypeScript workload

**Status: the protocol is declared and nothing has been measured with it yet.** This section was committed before the first set was started. Results are added below it, and the protocol above them is not edited to fit.

It asks three separate questions about the [TypeScript workload](design-typescript-workload.md). An answer to one says nothing about the others, and "no" is an acceptable answer to each.

| | Question | Answered by | Needs |
|---|---|---|---|
| 1 | Does it repeat on one machine? | [Repeat sets](#repeat-sets) | One idle physical machine per system |
| 2 | Is its mix like real agents' work? | [Mix sets](#mix-sets) and [testing costs](#testing-costs) | One machine, and the reference project |
| 3 | Do comparisons between machines depend on the number of test files? | [Mix sets on two machines](#comparing-two-machines) | Two different physical machines |

## Protocol

### Terms

- **Run:** one new `redline run` process, with its own fixture, warmups and measured iterations.
- **Set:** all runs of one experiment on one machine, in a fixed order. The order is on disk before the first run.
- **Run median** *m(r,s)*: the median of the measured times of step *s* in run *r*. The total counts as a step.
- **Center** *c(s)*: the median of the run medians.
- **Spread** *D(s)*: (largest run median − smallest run median) / *c(s)*.
- **Share:** a step's part of its iteration's total. The median within each run, then across runs.

### Conditions

1. A physical machine. No virtual machine, container, WSL or CI machine: the tool looks for each and refuses.
2. Mains power, and no low-power mode, checked before and after every run.
3. No other active work. The operator sees to that.
4. Before every run, the one-minute load average must be below a quarter of the logical CPUs. After 10 minutes without that, the set ends.
5. The source is committed. The set records the commit, the tree of `src`, the compiler, and a digest of the program.

The tool also records how much CPU time other programs used during each run, and any throttling the system reports. **These decide nothing.** No limit was approved for them, and one set afterwards would be a way to discard unwelcome results.

### Repeat sets

For the approved [repeatability](design-typescript-workload.md#repeatability) requirement: 5 runs, each with 3 warmups and 20 measured iterations.

**The set passes when *D(s)* is at most 5% for the total and for every step with *c(s)* of at least 100 ms.** Shorter steps are published, and marked unsuitable for comparing machines above 5%. The median absolute deviation within each run is published too.

### Mix sets

Sizes 1, 5, 15, 60 and 400, in 5 rounds of one run each, each run with 2 warmups and 6 measured iterations. Every size is once in every round and once in every position, so that heat and time affect them alike:

| Round | 1st | 2nd | 3rd | 4th | 5th |
|---|---|---|---|---|---|
| 1 | 1 | 5 | 400 | 15 | 60 |
| 2 | 5 | 15 | 1 | 60 | 400 |
| 3 | 15 | 60 | 5 | 400 | 1 |
| 4 | 60 | 400 | 15 | 1 | 5 |
| 5 | 400 | 1 | 60 | 5 | 15 |

This balances position, but not which size comes before which. Waiting for a low load average before each run reduces what one run can leave for the next.

**A step whose share exceeds 60% at some size** has to be investigated, and the mix reviewed, before version 1.

### Comparing two machines

Needs one complete mix set from each machine, of the same source tree and compiler. For each size *n*, *R(n)* = *c(total)* on the first machine / *c(total)* on the second.

**Variation = largest *R(n)* / smallest *R(n)* − 1.** It is the same whichever machine comes first. **Above 10%, the total must not be used to rank machines.** If some *R(n)* are above 1 and others below, the order of the machines reverses, and that is reported whatever the variation.

### Failures

- A run that fails or is interrupted ends the set and makes it **void**. So do changed power conditions and a machine that does not become quiet.
- A void set is kept and published. Its replacement is a new, whole set.
- **A complete set is never repeated because of its result.** Each set names the earlier ones of its kind from the same machine, and `make check-validation` fails if one of those is missing.

### Choosing the number of test files

Decided before measuring, so that the number is not chosen for its result:

1. A size with a step over 60% is out, unless review decides otherwise.
2. A size that does not run all 4 test files that call the edited module is out: it leaves out part of the verification that the edit needs. The fourth is at position 8, so 1 and 5 are out as `test-related`.
3. Repeatability, and the comparison of two machines, must hold for what is left.
4. **If several sizes are left, their timings do not choose between them.** Only evidence about how many test files agents run can, and without it the recommendation is provisional and says so.

### Testing costs

`validation/costs.py`, exploratory. It compares running the generated tests with running [element-web](calibration.md#reproduce-it)'s own, at the pinned commit, and splits the generated ones into parts. **No limit was approved for this.** A ratio beyond the factor of 1.5 that calibration uses is brought to review.

- **element-web's sample is fixed in advance:** its unit test files in the order of the SHA-256 of their paths, the first 5, 15 and 60. A file that fails stays in the sample and is reported.
- Each command runs once as a warmup and then 5 times, all commands in turn, in the opposite order every other round.
- Wall time and CPU time come from separate runs without any instrument. Counting processes and memory needs sampling, which has its own runs.

### Never

- Coverage, sampling or any other instrument during a repeat or mix set.
- A total of memory made by adding up peaks, or one worker's peak times the number of workers.
- A claim about how many agents fit on a machine.

## How to run it

```sh
make setup tools
make validate-rehearsal                                             # a minute: does the tooling work here?
make validate-mix MACHINE=mac-m4                                    # about 75 minutes
make validate-repeat MACHINE=mac-m4 FILES=60                        # about 25 minutes
make check-validation                                               # are the published sets whole and unchanged?
python3 -B validation/validate.py report validation/results/*       # every figure again, from the raw results
python3 -B validation/validate.py compare SET_A SET_B
```

`MACHINE` is published. Make up a name, and do not use the machine's own. Most of the time goes to waiting for the load average to fall. A set takes under 2 MB, and each run needs about 500 MB for its fixture while it lasts. Sets are written to `results/validation`, which Git ignores. `validate.py import SET` checks one and copies it to `validation/results`.

### On Linux

**No physical Linux machine has been available, so this part of the validation is open.** Anybody with one can do it. It needs a desktop, laptop or server that runs Linux directly on x86-64 or ARM64, with 8 GB of memory or more, 5 GB of free disk, Git, Clang, `curl`, `make` and Python 3.9 or newer. A virtual machine, a container, WSL or a rented cloud instance does not count. Nothing here needs root.

1. Get the exact source, and the pinned tools. Both `make` commands check every download against a recorded hash:

   ```sh
   git clone https://github.com/drewradcliff/redline && cd redline
   git checkout COMMIT        # the commit named in the results below
   make setup tools
   make build && build/redline doctor
   ```

   `doctor` must call TypeScript, Node.js and esbuild intact.
2. Close everything else. Keep the machine on mains power and do not use it until the end. Logging in over SSH is fine.
3. Try the tooling, then measure. The tool names what is missing if the machine does not qualify. Add `VALIDATE=--mains` when it cannot tell that a desktop is on mains power:

   ```sh
   make validate-rehearsal
   make validate-mix MACHINE=linux-desktop
   make validate-repeat MACHINE=linux-desktop FILES=60
   ```

4. **Send every set, also a void one or one that did not pass.** Check and copy each, read the files, and open a pull request with them:

   ```sh
   python3 -B validation/validate.py import results/validation/SET
   make check-validation
   ```

   CI repeats the check. Whoever reviews it compares the machines with `validate.py compare`, which refuses sets of different source or compiler.

A set holds a manifest and each run's untouched JSON. Every field in both must be a known one with a plain value, so a path or a name has no place to hide, and import also refuses this machine's and user's names. What a failed tool printed stays in `results/validation-logs`, which is never imported.
