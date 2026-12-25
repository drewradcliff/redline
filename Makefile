# Uses the compiler scripts/bootstrap.sh installs in .toolchain; override with `make BLOOD=...`.
BLOOD ?= .toolchain/blood-0.0.22/blood

.PHONY: setup tools build check test e2e verify clean

setup:
	./scripts/bootstrap.sh

# The pinned TypeScript, Node.js and esbuild, for development workloads.
tools:
	./scripts/tools.sh

build:
	@mkdir -p build
	$(BLOOD) build redline.main -o build/redline

check:
	$(BLOOD) check
	$(BLOOD) lint

test:
	$(BLOOD) test

e2e: build
	./scripts/e2e.sh build/redline

verify: check test e2e

clean:
	rm -rf build .blood
