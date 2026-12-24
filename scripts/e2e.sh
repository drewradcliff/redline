#!/bin/sh
# Checks the built binary from the outside: exit statuses, clean stdout, signals, isolation from
# the caller's Git environment, and that nothing is left behind. The checks are independent and
# run at the same time, each in its own temporary directory.
set -u
bin=${1:-build/redline}
case "$bin" in /*) ;; *) bin="$(pwd)/$bin" ;; esac
[ -x "$bin" ] || { echo "e2e: $bin is not built" >&2; exit 1; }
tmp=$(mktemp -d) && tmp=$(cd "$tmp" && pwd -P) || exit 1
trap 'rm -rf "$tmp"' EXIT

# expect NAME WANT_STATUS GOT_STATUS: also requires an empty work directory.
expect() {
  if [ "$3" != "$2" ]; then echo "FAIL $1: status $3, want $2"; return 1; fi
  if [ -n "$(ls -A "$tmp/$1/work")" ]; then echo "FAIL $1: left files behind"; return 1; fi
  echo "ok   $1"
}
begin() { mkdir -p "$tmp/$1/work"; cd "$tmp/$1" || exit 1; }

usage() {
  begin usage
  "$bin" --help >out 2>err; [ $? = 0 ] && grep -q doctor out && [ ! -s err ] || { echo "FAIL usage: --help"; return 1; }
  "$bin" --version >out 2>err; [ $? = 0 ] && grep -q '0\.1\.0' out || { echo "FAIL usage: --version"; return 1; }
  "$bin" run -n 0 >out 2>err; rc=$?
  [ ! -s out ] && [ -s err ] || { echo "FAIL usage: a refusal belongs on stderr"; return 1; }
  expect usage 2 $rc
}
json() {
  begin json
  "$bin" run -n 1 --warmup 0 --json --workdir "$tmp/json/work" >out 2>err; rc=$?
  [ "$(head -c 1 out)" = "{" ] && [ "$(tail -n 1 out)" = "}" ] || { echo "FAIL json: stdout is not one object"; return 1; }
  if grep -q -e "$tmp" -e "$HOME" -e "$(hostname)" out; then echo "FAIL json: private text in the result"; return 1; fi
  expect json 0 $rc
}
# A caller's GIT_DIR must not steer the benchmark into the caller's repository.
isolation() {
  begin isolation
  git init -q victim && echo keep >victim/file || return 1
  before=$(find victim -type f -exec cksum {} + | sort)
  GIT_DIR="$tmp/isolation/victim/.git" GIT_WORK_TREE="$tmp/isolation/victim" \
    "$bin" run -n 1 --warmup 0 --workdir "$tmp/isolation/work" >out 2>err; rc=$?
  [ "$before" = "$(find victim -type f -exec cksum {} + | sort)" ] || { echo "FAIL isolation: the caller's repository changed"; return 1; }
  expect isolation 0 $rc
}
no_git() {
  begin no_git
  PATH=/nonexistent "$bin" run --workdir "$tmp/no_git/work" >out 2>err; rc=$?
  grep -q 'no working Git' err || { echo "FAIL no_git: no explanation"; return 1; }
  expect no_git 2 $rc
}
# interrupt NAME SIGNAL: sent once iterations are under way.
interrupt() {
  begin "$1"
  "$bin" run -n 1000 --workdir "$tmp/$1/work" >out 2>err & pid=$!
  n=0; until grep -q measured err; do n=$((n+1)); [ $n -gt 300 ] && { kill "$pid"; echo "FAIL $1: never started"; return 1; }; sleep 0.1; done
  sleep 0.5; kill "-$2" "$pid"; wait "$pid"; rc=$?
  grep -q Interrupted out || { echo "FAIL $1: the result does not say so"; return 1; }
  expect "$1" 130 $rc
}

usage >"$tmp/1" 2>&1 & a=$!
json >"$tmp/2" 2>&1 & b=$!
isolation >"$tmp/3" 2>&1 & c=$!
no_git >"$tmp/4" 2>&1 & d=$!
interrupt sigint INT >"$tmp/5" 2>&1 & e=$!
interrupt sigterm TERM >"$tmp/6" 2>&1 & f=$!
failed=0
for p in $a $b $c $d $e $f; do wait "$p" || failed=1; done
cat "$tmp/1" "$tmp/2" "$tmp/3" "$tmp/4" "$tmp/5" "$tmp/6"
exit $failed
