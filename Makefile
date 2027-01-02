# Uses the compiler scripts/bootstrap.sh installs in .toolchain; override with `make BLOOD=...`.
BLOOD ?= .toolchain/blood-0.0.22/blood

.PHONY: setup tools repair-tools build check test e2e verify clean

setup:
	./scripts/bootstrap.sh

# The pinned TypeScript, Node.js and esbuild, for development workloads.
tools:
	./scripts/tools.sh

# Replaces any of those tools whose installed files are not the pinned ones.
repair-tools:
	./scripts/tools.sh --repair

build:
	@mkdir -p build
	@rm -f build/built-from.json
	$(BLOOD) build redline.main -o build/redline
	$(BLOOD) build redline.generate.main -o build/generate-project

check:
	$(BLOOD) check
	$(BLOOD) lint

test:
	$(BLOOD) test

e2e: build
	./scripts/e2e.sh build/redline

verify: check test e2e

# Measures the reference projects that the TypeScript fixture must resemble. Never part of a
# benchmark. Downloads them the first time; see docs/calibration.md. CALIBRATE=--allow-busy
# measures without waiting for a quiet machine.
.PHONY: calibrate calibrate-errors test-calibrate noted-build
calibrate: noted-build
	python3 -I calibration/calibrate.py fetch
	python3 -I calibration/calibrate.py measure $(CALIBRATE)

# The same build, with a note of what it was made from. A result refuses other sources than those.
noted-build:
	BLOOD='$(BLOOD)' python3 -I -B calibration/calibrate.py building
	$(MAKE) build
	BLOOD='$(BLOOD)' python3 -I -B calibration/calibrate.py built

# Only what the test files of element-web and of the generated project load, compared with what is
# recorded. Nothing is timed and no result is written. See docs/calibration.md.
.PHONY: count-scripts
count-scripts: noted-build
	python3 -I calibration/calibrate.py fetch
	python3 -I -B calibration/calibrate.py count

# How much the references' known compiler errors change the result. Run `make calibrate` first.
calibrate-errors: noted-build
	python3 -I -B calibration/known_errors.py $(CALIBRATE)

# What the references' installed packages have to be here: installs each twice from nothing, measures
# nothing and writes no pin. Only to make or repeat the pins; see docs/calibration.md.
.PHONY: installed-baselines
installed-baselines: build
	python3 -I -B calibration/baselines.py

test-calibrate:
	python3 -B calibration/test_calibrate.py
	python3 -B calibration/test_loaded_scripts.py
	python3 -B calibration/test_provenance.py

# The held-out reference, Tailwind CSS: installs it once, then runs its tests without a network and
# requires the recorded outcomes. Never times or measures anything; see docs/calibration.md.
.PHONY: held-out test-held-out
held-out: build
	python3 -B calibration/held_out.py fetch
	python3 -B calibration/held_out.py check

# Run `make held-out` first.
test-held-out:
	python3 -B calibration/test_held_out.py

# Checks the generated TypeScript project with the pinned tools: types, tests and bundling. Then
# does it again for a caller whose environment points Git at another repository.
.PHONY: check-project
check-project: build
	./scripts/project.sh build/generate-project
	./scripts/project_isolation.sh build/generate-project

# Runs the experimental TypeScript workload with the pinned tools, for a caller with a hostile
# environment too, and shows that the project's own tests notice the defect it leaves.
.PHONY: check-typescript
check-typescript: build
	./scripts/typescript.sh build/redline build/generate-project

# Physical-machine validation of the TypeScript workload: see docs/validation.md. MACHINE is a
# made-up name that is published. VALIDATE adds options, such as --mains.
.PHONY: validate-mix validate-repeat validate-rehearsal check-validation test-validation
validate-mix: build
	python3 -B validation/validate.py run mix --machine $(MACHINE) $(VALIDATE)

validate-repeat: build
	python3 -B validation/validate.py run repeat --files $(FILES) --machine $(MACHINE) $(VALIDATE)

# Tries the tooling. Its times mean nothing.
validate-rehearsal: build
	python3 -B validation/validate.py run mix --machine rehearsal --rehearsal

# Every published set must be whole, unchanged and safe to publish, with no set left out.
check-validation:
	python3 -B validation/validate.py check

test-validation:
	python3 -B validation/test_validate.py
	python3 -B validation/test_costs.py

# Exploratory: what the generated tests cost, and what element-web's do. Needs `make calibrate` once.
.PHONY: validation-coverage validation-costs
validation-coverage: build
	python3 -B validation/costs.py coverage

validation-costs: build
	python3 -B validation/costs.py graph
	python3 -B validation/costs.py tests
	python3 -B validation/costs.py bundles
	python3 -B validation/costs.py processes

# The CPU time of the tests, for part C of docs/design-test-cost.md. A session only starts on a declared
# physical machine: MACHINE is mac-m4 or thinkpad. Start one only after it was approved.
# See docs/calibration.md. No other target starts one.
.PHONY: part-c-session check-part-c test-part-c
part-c-session: noted-build
	python3 -I -B validation/timing.py run --machine $(MACHINE)

check-part-c:
	python3 -I -B validation/timing.py check

# Only stand-ins run, and no time of theirs means anything.
test-part-c:
	python3 -B validation/test_timing.py

# The comparator of the private replays in docs/excalidraw-local.md, with made-up files only.
.PHONY: test-excalidraw
test-excalidraw:
	python3 -B validation/excalidraw/test_compare.py

clean:
	rm -rf build .blood
