#!/bin/sh
# Checks the experimental TypeScript workload with the pinned tools. The tests in src/ cover tools
# that misbehave; this covers the real ones: that they give exactly the expected diagnostics, test
# outcomes and bundle, that the caller's environment does not reach them, and that an interrupt
# leaves nothing behind. It also repeats the edits without Redline, to show that the project's own
# tests and the bundle notice the defect, and that the related test files are the ones that load the
# edited module. It times nothing.
#
# usage: typescript.sh REDLINE GENERATE_PROJECT   (needs `make tools`)
set -eu
redline=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
generate=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
root=$(cd "$(dirname "$0")/.." && pwd -P)
node=$root/.toolchain/node-24.24.0/bin/node
esbuild=$root/.toolchain/esbuild-0.28.2/bin/esbuild
tmp=$(mktemp -d) && tmp=$(cd "$tmp" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
fail() { echo "FAIL typescript: $1" >&2; exit 1; }

# Everything this script runs itself, which must not follow its caller's variables either.
isolated() {
  env -i PATH="$PATH" HOME="$tmp" TMPDIR="$tmp" LC_ALL=C TZ=UTC GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null \
    GIT_CEILING_DIRECTORIES="$tmp" "$@"
}
# failed RESULT WHAT: ends the check, with the step and the reason that the result names.
failed() { fail "$2: $(isolated "$node" "$root/scripts/workload_failure.mjs" "$1" 2>/dev/null || echo "the result cannot be read")"; }
contents() { (cd "$1" && find . -type f -exec cksum {} + | sort && find . -type d | sort); }

# Another repository, settings that rewrite what Git checks out, and a module that Node.js loads first.
victim=$tmp/victim
mkdir "$victim" "$tmp/work"
isolated git -C "$victim" init -q --template=
echo keep >"$victim/file"
isolated git -C "$victim" add -A
isolated git -C "$victim" -c user.name=t -c user.email=t@example.invalid commit -q -m one
echo '* filter=planted' >"$tmp/attributes"
printf '[core]\n\tattributesFile = %s\n[filter "planted"]\n\tsmudge = "echo planted >>%s; cat"\n' "$tmp/attributes" "$tmp/ran" >"$tmp/gitconfig"
echo "require('node:fs').appendFileSync('$tmp/ran', 'node')" >"$tmp/planted.cjs"
hostile() {
  (export GIT_DIR="$victim/.git" GIT_COMMON_DIR="$victim/.git" GIT_WORK_TREE="$victim" \
    GIT_INDEX_FILE="$victim/.git/index" GIT_OBJECT_DIRECTORY="$victim/.git/objects" \
    GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_SYSTEM="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=0 \
    GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=include.path GIT_CONFIG_VALUE_0="$tmp/gitconfig" \
    NODE_OPTIONS="--require $tmp/planted.cjs" GOMAXPROCS=1 GOGC=1
    "$@")
}
hostile "$node" -e 0
[ -s "$tmp/ran" ] || fail "NODE_OPTIONS had no effect, so this test shows nothing"
rm "$tmp/ran"

cd "$root"
before=$(contents "$victim")
hostile "$redline" run --workload typescript -n 1 --warmup 1 --json --workdir "$tmp/work" >"$tmp/result" 2>"$tmp/err" || { cat "$tmp/err" >&2; failed "$tmp/result" "the workload failed"; }
[ "$before" = "$(contents "$victim")" ] || fail "the unrelated repository changed"
[ ! -e "$tmp/ran" ] || fail "the caller's settings reached a tool"
[ -z "$(ls -A "$tmp/work")" ] || fail "files were left behind"
if grep -q -e "$tmp" -e "$HOME" -e "$root" "$tmp/result"; then fail "a private path is in the result"; fi
# value KEY [RESULT]: of the only line in the result that has it.
value() { sed -n "s/^ *\"$1\": \"\{0,1\}\([^\",]*\)\"\{0,1\},\{0,1\}\$/\1/p" "${2:-$tmp/result}"; }
# limits RESULT MS: the time limit of every command is two minutes, and that of `test-related` is MS.
limits() {
  [ "$(value command_timeout_ms "$1")" = 120000 ] && [ "$(value test_related_timeout_ms "$1")" = "$2" ] || fail "not the expected time limits"
}
limits "$tmp/result" 120000
[ "$(value packages_sha256)" = "$(sed -n 's/.*PACKAGES_SHA256: str = "\(.*\)"/\1/p' src/project/project.blood)" ] &&
  [ "$(value commit)" = "$(sed -n 's/.* COMMIT: str = "\(.*\)"/\1/p' src/project/project.blood)" ] || fail "not the recorded project"
[ "$(value expected_diagnostics)" = 17 ] && [ "$(value one_cases)" = 30 ] && [ "$(value one_expected_failures)" = 3 ] &&
  [ "$(value loading_edited_module)" = 60 ] && grep -q "\"sha256\": \"$(sed -n 's/.*BUNDLE_SHA256: str = "\(.*\)"/\1/p' src/typescript.blood)\"" "$tmp/result" &&
   [ "$(value available_parallelism)" -gt 0 ] || fail "the result lacks what it should record"
# Both iterations and the summary have each step once.
for step in create-worktree find-code change-type typecheck-broken fix-type typecheck-fixed test-one-broken fix-logic test-one-fixed test-related build review-diff remove-worktree; do
  want=3; case $step in typecheck-*|test-*|build) want=4 ;; esac
  [ "$(grep -c "\"step\": \"$step\"" "$tmp/result")" = $want ] || fail "$step is not there once for each iteration"
done
echo "ok   the pinned tools give exactly the expected results, whatever the caller's environment"

# Every number of related test files. The cases were counted in the generated project's source.
for want in 1:30 5:187 15:443 400:9311; do
  files=${want%:*}
  REDLINE_DEV_TEST_FILES=$files "$redline" run --workload typescript -n 1 --warmup 0 --json --workdir "$tmp/work" >"$tmp/result.$files" 2>"$tmp/err" || { cat "$tmp/err" >&2; failed "$tmp/result.$files" "the workload failed with $files test files"; }
  grep -q "\"files\": $files,\$" "$tmp/result.$files" && grep -q "\"cases\": ${want#*:},\$" "$tmp/result.$files" || fail "not the expected selection of $files test files"
  case $files in 400) limits "$tmp/result.$files" 1800000 ;; *) limits "$tmp/result.$files" 120000 ;; esac
done
status=0; REDLINE_DEV_TEST_FILES=7 "$redline" run --workload typescript --workdir "$tmp/work" >"$tmp/out" 2>"$tmp/err" || status=$?
[ $status = 2 ] && [ ! -s "$tmp/out" ] && grep -q '1, 5, 15, 60 or 400' "$tmp/err" || fail "an unknown number of test files was accepted"
echo "ok   it also passes with 1, 5, 15 and 400 related test files"

# interrupt SEEN: as soon as the command SEEN, given the workspace, succeeds.
interrupt() {
  "$redline" run --workload typescript -n 1000 --warmup 0 --workdir "$tmp/work" >"$tmp/out" 2>"$tmp/err" & pid=$!
  n=0; until "$1" "$tmp"/work/.redline* 2>/dev/null; do n=$((n+1)); [ $n -lt 1200 ] || { kill "$pid"; fail "$1 was never seen"; }; sleep 0.05; done
  kill -INT "$pid"; status=0; wait "$pid" || status=$?
  [ $status = 130 ] && grep -q Interrupted "$tmp/out" || fail "an interrupt when $1 ended with status $status"
  [ -z "$(ls -A "$tmp/work")" ] || fail "an interrupt when $1 left files behind"
}
created() { [ -e "$1/worktrees/agent-0/src/main.ts" ]; }
testing() { grep -q 'tagWeight = 1)' "$1/worktrees/agent-0/$(value edited_file)"; }
built() { [ -e "$1/builds/agent-0/app.mjs" ]; }
interrupt created
interrupt testing
# With one related test file, so that the wait for the bundle is not spent on the 60 default ones.
(export REDLINE_DEV_TEST_FILES=1; interrupt built)
echo "ok   an interrupt leaves nothing behind"

# The same edits, made here with sed: the blob IDs show that they give the files the workload had.
isolated "$generate" "$tmp/project" >/dev/null || fail "no project"
# A worktree where Redline puts its own: the bundle names packages by their path from the source.
isolated git -C "$tmp/project/repo" worktree add -q --detach "$tmp/project/worktrees/check" || fail "no worktree"
cd "$tmp/project/worktrees/check"
file=$(value edited_file)
blob() { isolated git hash-object "$file"; }
edit() { sed "$1" "$file" >"$tmp/edited" && cat "$tmp/edited" >"$file"; }
file_test=test/$(echo "${file#src/}" | sed 's/\.ts$/.test.ts/')
tests() { isolated "$node" --test --test-reporter=tap "$file_test" >"$tmp/tests"; }
edit 's/^\(export function costOfImportedAlbum(.*depth = 1\)/\1, tagWeight: number/; s/let cost = item\.tags\.length +/let cost = item.tags.length * tagWeight +/'
[ "$(blob)" = "$(value broken_blob)" ] || fail "not the workload's broken file"
edit 's/tagWeight: number)/tagWeight = 0)/'
[ "$(blob)" = "$(value fixed_blob)" ] || fail "not the workload's fixed file"
if tests; then fail "the project's own tests do not notice the defect"; fi
bundle() {
  isolated "$esbuild" src/main.ts --bundle --format=esm --platform=neutral --main-fields=main --log-level=warning --outfile="$tmp/app.mjs"
  isolated "$node" -p 'crypto.createHash("sha256").update(fs.readFileSync(process.argv[1])).digest("hex")' "$tmp/app.mjs"
}
[ "$(grep -E '^# (tests|pass|fail|cancelled|skipped) ' "$tmp/tests" | tr '\n' ' ')" = '# tests 30 # pass 27 # fail 3 # cancelled 0 # skipped 0 ' ] || { cat "$tmp/tests" >&2; fail "not the expected failing tests"; }
grep -q '^    not ok 3 - costs what it and its links cost$' "$tmp/tests" || fail "another test noticed the defect"
broken_bundle=$(bundle)
edit 's/tagWeight = 0)/tagWeight = 1)/'
[ "$(blob)" = "$(value corrected_blob)" ] || fail "not the workload's corrected file"
tests || fail "the tests fail without the defect too"
[ "$(sed -n 's/^# pass //p' "$tmp/tests")" = 30 ] || fail "not every test ran"
good_bundle=$(bundle)
grep -q "\"sha256\": \"$good_bundle\"" "$tmp/result" && [ "$broken_bundle" != "$good_bundle" ] || fail "the bundle does not show whether the defect is there"
echo "ok   the project's own tests and the bundle notice the defect, and only that"

# The edited module now writes down which test file loaded it. Each test file has its own process.
printf 'import { appendFileSync } from "node:fs";\nappendFileSync("%s", process.argv[1] + "\\n");\n' "$tmp/loaded" >>"$file"
isolated "$node" --test --test-reporter=tap $(find test -name '*.test.ts') >"$tmp/tests" || fail "a test fails when the module writes down who loads it"
sed "s|^$PWD/||" "$tmp/loaded" | sort >"$tmp/loaded.sorted"
sed -n 's/^ *"\(test\/.*\.test\.ts\)",\{0,1\}$/\1/p' "$tmp/result.400" >"$tmp/paths"
{ echo test/main.test.ts; head -n "$(sed -n 's/^ *"loading_edited_module": \([0-9]*\),$/\1/p' "$tmp/result.400")" "$tmp/paths"; } | sort >"$tmp/expected"
[ "$(wc -l <"$tmp/expected" | tr -d ' ')" = 297 ] && cmp -s "$tmp/expected" "$tmp/loaded.sorted" || { diff "$tmp/expected" "$tmp/loaded.sorted" >&2; fail "the related test files are not the ones that load the edited module"; }
echo "ok   the related test files are exactly those that load the edited module"
