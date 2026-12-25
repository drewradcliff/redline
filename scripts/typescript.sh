#!/bin/sh
# Checks the experimental TypeScript workload with the pinned tools. The tests in src/ cover tools
# that misbehave; this covers the real ones: that they give exactly the expected diagnostics, that
# the caller's environment does not reach them, and that an interrupt leaves nothing behind. It also
# shows that the project's own tests notice the defect the workload leaves. It times nothing.
#
# usage: typescript.sh REDLINE GENERATE_PROJECT   (needs `make tools`)
set -eu
redline=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
generate=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
root=$(cd "$(dirname "$0")/.." && pwd -P)
node=$root/.toolchain/node-24.24.0/bin/node
tmp=$(mktemp -d) && tmp=$(cd "$tmp" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
fail() { echo "FAIL typescript: $1" >&2; exit 1; }

# Everything this script runs itself, which must not follow its caller's variables either.
isolated() {
  env -i PATH="$PATH" HOME="$tmp" TMPDIR="$tmp" LC_ALL=C TZ=UTC GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null \
    GIT_CEILING_DIRECTORIES="$tmp" "$@"
}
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
hostile "$redline" run --workload typescript -n 1 --warmup 1 --json --workdir "$tmp/work" >"$tmp/result" 2>"$tmp/err" || { cat "$tmp/err" >&2; fail "the workload failed"; }
[ "$before" = "$(contents "$victim")" ] || fail "the unrelated repository changed"
[ ! -e "$tmp/ran" ] || fail "the caller's settings reached a tool"
[ -z "$(ls -A "$tmp/work")" ] || fail "files were left behind"
if grep -q -e "$tmp" -e "$HOME" -e "$root" "$tmp/result"; then fail "a private path is in the result"; fi
# value KEY: of the only line in the result that has it.
value() { sed -n "s/^ *\"$1\": \"\{0,1\}\([^\",]*\)\"\{0,1\},\{0,1\}\$/\1/p" "$tmp/result"; }
[ "$(value packages_sha256)" = "$(sed -n 's/.*PACKAGES_SHA256: str = "\(.*\)"/\1/p' src/project/project.blood)" ] &&
  [ "$(value commit)" = "$(sed -n 's/.* COMMIT: str = "\(.*\)"/\1/p' src/project/project.blood)" ] || fail "not the recorded project"
[ "$(value expected_diagnostics)" = 18 ] && [ "$(value available_parallelism)" -gt 0 ] || fail "the result lacks what it should record"
# Both iterations and the summary have each step once.
for step in create-worktree find-code change-type typecheck-broken fix-type typecheck-fixed remove-worktree; do
  want=3; case $step in typecheck-*) want=4 ;; esac
  [ "$(grep -c "\"step\": \"$step\"" "$tmp/result")" = $want ] || fail "$step is not there once for each iteration"
done
echo "ok   the pinned compiler gives exactly the expected diagnostics, whatever the caller's environment"

"$redline" run --workload typescript -n 1000 --warmup 0 --workdir "$tmp/work" >"$tmp/out" 2>"$tmp/err" & pid=$!
n=0; until ls "$tmp"/work/.redline*/worktrees/agent-0/src/main.ts >/dev/null 2>&1; do n=$((n+1)); [ $n -lt 600 ] || { kill "$pid"; fail "it never started"; }; sleep 0.1; done
sleep 0.5; kill -INT "$pid"; status=0; wait "$pid" || status=$?
[ $status = 130 ] && grep -q Interrupted "$tmp/out" || fail "an interrupt ended with status $status"
[ -z "$(ls -A "$tmp/work")" ] || fail "an interrupt left files behind"
echo "ok   an interrupt leaves nothing behind"

# The same edits, made here with sed: the blob IDs show that they give the files the workload had.
isolated "$generate" "$tmp/project" >/dev/null || fail "no project"
cd "$tmp/project/repo"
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
[ "$(grep -E '^# (tests|pass|fail|cancelled|skipped) ' "$tmp/tests" | tr '\n' ' ')" = '# tests 44 # pass 36 # fail 8 # cancelled 0 # skipped 0 ' ] || { cat "$tmp/tests" >&2; fail "not the expected failing tests"; }
grep -q '^    not ok 2 - costs what it and its links cost$' "$tmp/tests" || fail "another test noticed the defect"
edit 's/tagWeight = 0)/tagWeight = 1)/'
tests || fail "the tests fail without the defect too"
[ "$(sed -n 's/^# pass //p' "$tmp/tests")" = 44 ] || fail "not every test ran"
echo "ok   the project's own tests notice the defect, and only that"
