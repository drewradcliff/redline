#!/bin/sh
# Checks that the generated TypeScript project is what it claims to be: it type-checks without an
# error, its declarations too, every one of its tests passes, and it can be bundled and run. The
# last two are done in a Git worktree, which must find the packages without installing anything.
# scripts/project_isolation.sh tests that the caller's environment cannot redirect any of it.
#
# usage: project.sh GENERATE_PROJECT   (needs `make tools`)
set -eu
generate=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
root=$(cd "$(dirname "$0")/.." && pwd -P)
tsc=$root/.toolchain/typescript-7.1.2/lib/tsc
node=$root/.toolchain/node-24.24.0/bin/node
esbuild=$root/.toolchain/esbuild-0.28.2/bin/esbuild
tmp=$(mktemp -d) && tmp=$(cd "$tmp" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
fail() { echo "FAIL $1" >&2; exit 1; }

# Runs a program with this as its whole environment, like `git_env` in src/fixture.blood, and with
# the Git configuration the generator wrote. Nothing of the caller's but PATH is inherited: a stray
# GIT_DIR, which Git sets for its own hooks, would point these commands at a real repository.
isolated() {
  env -i PATH="$PATH" HOME="$tmp/one/home" TMPDIR="$tmp" LC_ALL=C TZ=UTC \
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL="$tmp/one/gitconfig" GIT_CEILING_DIRECTORIES="$tmp/one" \
    GIT_TERMINAL_PROMPT=0 GIT_PAGER=cat "$@"
}

"$generate" "$tmp/one" >"$tmp/one.json" || fail "the project is not the recorded one"
if "$generate" "$tmp/one" >/dev/null 2>&1; then fail "an existing directory was accepted"; fi
echo "ok   recorded project"

cd "$tmp/one/repo"
isolated "$tsc" -p . --pretty false >"$tmp/types" || { head -n 5 "$tmp/types" >&2; fail "type errors in the project"; }
[ ! -s "$tmp/types" ] || fail "the type check printed something"
isolated "$tsc" -p . --pretty false --skipLibCheck false >"$tmp/types" || { head -n 5 "$tmp/types" >&2; fail "type errors in the packages"; }
echo "ok   type check, packages included"

check=$tmp/one/worktrees/check
isolated git worktree add -q --detach "$check" || fail "no worktree"
cd "$check"
commit=$(sed -n 's/^  "commit": "\([0-9a-f]*\)",$/\1/p' "$tmp/one.json")
[ -n "$commit" ] && [ "$(isolated git rev-parse --show-toplevel HEAD)" = "$check
$commit" ] && [ -z "$(isolated git status --porcelain)" ] || fail "the worktree does not hold the recorded project"
isolated "$node" --test --test-reporter=tap 'test/**/*.test.ts' >"$tmp/tests" 2>&1 || { grep -m 5 -A 12 '^ *not ok' "$tmp/tests" >&2; fail "failing tests"; }
# Success alone would also mean fewer tests, or skipped ones.
expected='# tests 7792
# suites 401
# pass 7792
# fail 0
# cancelled 0
# skipped 0
# todo 0'
counts=$(grep -E '^# (tests|suites|pass|fail|cancelled|skipped|todo) ' "$tmp/tests" || true)
[ "$counts" = "$expected" ] || { echo "$counts" >&2; fail "not exactly the expected test result"; }
echo "ok   all 7792 tests in a worktree"

isolated "$esbuild" src/main.ts --bundle --format=esm --platform=neutral --main-fields=main --log-level=warning --outfile="$tmp/bundle.mjs" >"$tmp/bundled" 2>&1 || { cat "$tmp/bundled" >&2; fail "bundling"; }
[ ! -s "$tmp/bundled" ] || { cat "$tmp/bundled" >&2; fail "bundling printed a warning"; }
[ "$(isolated "$node" -e 'import(process.argv[1]).then((m) => console.log(m.featureNames().length))' "$tmp/bundle.mjs")" = 25 ] || fail "the bundle does not run"
echo "ok   bundle"
