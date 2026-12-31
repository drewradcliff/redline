#!/bin/sh
# Checks that the code in the generated project's packages, and every import, is there because
# something uses it. scripts/project_checks.mjs says what is checked, and is tested first. Nothing is
# timed. The tests run once more here than in scripts/project.sh, because coverage is slow.
#
# usage: project_checks.sh GENERATE_PROJECT   (needs `make tools`)
set -eu
generate=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
here=$(cd "$(dirname "$0")" && pwd -P)
root=$(dirname "$here")
node=$root/.toolchain/node-24.24.0/bin/node
esbuild=$root/.toolchain/esbuild-0.28.2/bin/esbuild
tmp=$(mktemp -d) && tmp=$(cd "$tmp" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
fail() { echo "FAIL $1" >&2; exit 1; }
isolated() { env -i PATH=/usr/bin:/bin HOME="$tmp" TMPDIR="$tmp" LC_ALL=C TZ=UTC "$@"; }

isolated ESBUILD="$esbuild" "$node" --test --test-reporter=tap "$here/project_checks_test.mjs" >"$tmp/own" 2>&1 || { grep -A 12 '^ *not ok' "$tmp/own" | head -n 60 >&2; fail "the checks do not refuse what they have to"; }
echo "ok   the checks themselves"

"$generate" "$tmp/one" >"$tmp/one.json" || fail "the project is not the recorded one"
mkdir "$tmp/work"
cd "$tmp/one/repo"
isolated NODE_V8_COVERAGE="$tmp/coverage" "$node" --test --test-reporter=tap 'test/**/*.test.ts' >"$tmp/tests" 2>&1 || { grep -m 5 -A 12 '^ *not ok' "$tmp/tests" >&2; fail "failing tests"; }
check() { isolated "$node" "$here/project_checks.mjs" "$@"; }
check imports "$tmp/one" "$esbuild"
check copies "$tmp/one"
check modules "$tmp/one" "$tmp/coverage"
check behavior "$tmp/one" "$tmp/work"
