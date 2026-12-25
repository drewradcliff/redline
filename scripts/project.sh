#!/bin/sh
# Checks that the generated TypeScript project is what it claims to be: it type-checks without an
# error, its declarations too, every one of its tests passes, and it can be bundled and run. The
# last two are done in a Git worktree, which must find the packages without installing anything.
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

"$generate" "$tmp/one" >"$tmp/one.json" || fail "the project is not the recorded one"
if "$generate" "$tmp/one" >/dev/null 2>&1; then fail "an existing directory was accepted"; fi
echo "ok   recorded project"

cd "$tmp/one/repo"
"$tsc" -p . --pretty false >"$tmp/types" || { head -n 5 "$tmp/types" >&2; fail "type errors in the project"; }
[ ! -s "$tmp/types" ] || fail "the type check printed something"
"$tsc" -p . --pretty false --skipLibCheck false >"$tmp/types" || { head -n 5 "$tmp/types" >&2; fail "type errors in the packages"; }
echo "ok   type check, packages included"

git -c core.hooksPath=/dev/null worktree add -q --detach ../worktrees/check
cd ../worktrees/check
"$node" --test --test-reporter=tap 'test/**/*.test.ts' >"$tmp/tests" 2>&1 || { grep -m 5 -A 12 '^ *not ok' "$tmp/tests" >&2; fail "failing tests"; }
grep -q '^# suites 401$' "$tmp/tests" && grep -q '^# skipped 0$' "$tmp/tests" || fail "not every test file ran"
echo "ok   $(sed -n 's/^# pass //p' "$tmp/tests") tests in a worktree"

"$esbuild" src/main.ts --bundle --format=esm --platform=neutral --main-fields=main --log-level=warning --outfile="$tmp/bundle.mjs" >"$tmp/bundled" 2>&1 || { cat "$tmp/bundled" >&2; fail "bundling"; }
[ ! -s "$tmp/bundled" ] || { cat "$tmp/bundled" >&2; fail "bundling printed a warning"; }
[ "$("$node" -e 'import(process.argv[1]).then((m) => console.log(m.featureNames().length))' "$tmp/bundle.mjs")" = 25 ] || fail "the bundle does not run"
echo "ok   bundle"
