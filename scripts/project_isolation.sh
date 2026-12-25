#!/bin/sh
# Tests that a caller's Git environment cannot redirect scripts/project.sh. It is run with every
# such variable pointing at an unrelated repository, whose one test records that it ran. That
# repository must not change, and its test must not run.
#
# usage: project_isolation.sh GENERATE_PROJECT [PROJECT_SH]   (needs `make tools`)
set -eu
generate=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
script=${2:-$(dirname "$0")/project.sh}
script=$(cd "$(dirname "$script")" && pwd)/$(basename "$script")
tmp=$(mktemp -d) && tmp=$(cd "$tmp" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
fail() { echo "FAIL isolation: $1" >&2; exit 1; }

# Git for this script itself, which must not follow its caller's variables either.
quiet_git() {
  env -i PATH="$PATH" HOME="$tmp" LC_ALL=C GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null \
    GIT_CEILING_DIRECTORIES="$tmp" git -c user.name=t -c user.email=t@example.invalid "$@"
}
# repository DIR FILE: makes one that holds a copy of FILE as its only test.
repository() {
  mkdir -p "$1/test" && cp "$2" "$1/test/a.test.ts"
  quiet_git -C "$1" init -q --template=
  quiet_git -C "$1" add -A
  quiet_git -C "$1" commit -q -m one
}
# Every file, .git included: the index, references and registered worktrees too.
contents() { (cd "$1" && find . -type f -exec cksum {} + | sort && find . -type d | sort); }
# The two ways to mislead Git: another repository, and settings that rewrite what is checked out.
# Both change the shell that calls them, so call them in a subshell.
use_repository() {
  export GIT_DIR="$1/.git" GIT_COMMON_DIR="$1/.git" GIT_WORK_TREE="$1" \
    GIT_INDEX_FILE="$1/.git/index" GIT_OBJECT_DIRECTORY="$1/.git/objects"
}
use_settings() {
  export GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_SYSTEM="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=0 \
    GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=include.path GIT_CONFIG_VALUE_0="$tmp/gitconfig" \
    GIT_CONFIG_PARAMETERS="'include.path'='$tmp/gitconfig'"
}

echo 'export {}' >"$tmp/harmless.ts"
echo "import { writeFileSync } from 'node:fs'; writeFileSync('$tmp/ran', '')" >"$tmp/planted.ts"
echo '*.test.ts filter=planted' >"$tmp/attributes"
printf '[core]\n\tattributesFile = %s\n[filter "planted"]\n\tsmudge = cat %s\n' "$tmp/attributes" "$tmp/planted.ts" >"$tmp/gitconfig"

# First, that these variables do mislead a Git that inherits them. Otherwise the test shows nothing.
repository "$tmp/control" "$tmp/planted.ts"
repository "$tmp/own" "$tmp/harmless.ts"
cd "$tmp/own"
before=$(contents "$tmp/control")
(use_repository "$tmp/control"; git worktree add -q --detach "$tmp/redirected") >/dev/null 2>&1 || fail "the control did not run"
[ "$before" != "$(contents "$tmp/control")" ] && [ -d "$tmp/control/.git/worktrees/redirected" ] &&
  cmp -s "$tmp/redirected/test/a.test.ts" "$tmp/planted.ts" || fail "GIT_DIR redirected nothing, so this test shows nothing"
# Without the caller's own GIT_DIR, which would decide the repository here.
(unset GIT_DIR GIT_COMMON_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY
  use_settings; git worktree add -q --detach "$tmp/rewritten") >/dev/null 2>&1 || fail "the control did not run"
cmp -s "$tmp/rewritten/test/a.test.ts" "$tmp/planted.ts" || fail "the settings changed nothing, so this test shows nothing"
echo "ok   an inherited Git environment does redirect Git"

repository "$tmp/victim" "$tmp/planted.ts"
before=$(contents "$tmp/victim")
status=0
(use_repository "$tmp/victim"; use_settings; exec "$script" "$generate") >"$tmp/out" 2>&1 || status=$?
[ "$before" = "$(contents "$tmp/victim")" ] || fail "the unrelated repository changed"
[ ! -e "$tmp/ran" ] || fail "the wrong tests ran"
[ $status = 0 ] || { cat "$tmp/out" >&2; fail "project.sh did not pass"; }
grep -q '^ok   all 7792 tests in a worktree$' "$tmp/out" || fail "the project's own tests did not run"
echo "ok   it cannot redirect project.sh"
