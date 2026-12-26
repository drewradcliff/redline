#!/bin/sh
# Checks the built binary from the outside: exit statuses, clean stdout, signals, isolation from
# the caller's Git environment, and that nothing is left behind. The checks are independent and
# run at the same time, each in its own temporary directory.
set -u
# This script's own Git commands must not follow its caller's variables. Git sets GIT_DIR for hooks,
# and `git init` then uses that repository instead of making the one a test needs.
for name in $(env | sed -n 's/^\(GIT_[A-Z0-9_]*\)=.*/\1/p'); do unset "$name"; done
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
  git init -q victim && [ -d victim/.git ] && echo keep >victim/file || { echo "FAIL isolation: no repository to protect"; return 1; }
  before=$(find victim -type f -exec cksum {} + | sort)
  GIT_DIR="$tmp/isolation/victim/.git" GIT_WORK_TREE="$tmp/isolation/victim" GIT_COMMON_DIR="$tmp/isolation/victim/.git" \
    GIT_INDEX_FILE="$tmp/isolation/victim/.git/index" GIT_OBJECT_DIRECTORY="$tmp/isolation/victim/.git/objects" \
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
# Relative paths start from the caller's directory. A caller whose home is a symbolic link must not
# have its real location published by that.
relative() {
  begin relative
  mkdir real_home && ln -s real_home home && export HOME="$tmp/relative/home" || return 1
  printf '#!/bin/sh\nexec git "$@"\n' >real_home/fakegit && chmod +x real_home/fakegit && cp real_home/fakegit . || return 1
  try() { "$bin" run -n 1 --warmup 0 --json "$@" >"$tmp/relative/out" 2>"$tmp/relative/err" || { echo "FAIL relative: $*: $(tail -n 1 "$tmp/relative/err")"; return 1; }; }
  try --workdir work --git ./fakegit || return 1
  cd work && try --workdir . --git ../fakegit && try --workdir ../work --git git || return 1
  ! grep -q '"program": "git"' ../out || { echo "FAIL relative: --git git does not record which Git ran"; return 1; }
  cd ../real_home && try --workdir ../work --git ./fakegit || return 1
  if grep -q real_home ../out; then echo "FAIL relative: the home directory is in the result"; return 1; fi
  "$bin" run --git fakegit >../out 2>../err; rc=$?
  grep -q '\./fakegit' ../err || { echo "FAIL relative: no hint for a bare name that is not on PATH"; return 1; }
  expect relative 2 $rc
}
# interrupt NAME SIGNAL: sent once iterations are under way.
interrupt() {
  begin "$1"
  : >err # The loop below may read it before the shell in the background has created it.
  "$bin" run -n 1000 --workdir "$tmp/$1/work" >out 2>err & pid=$!
  n=0; until grep -q measured err; do n=$((n+1)); [ $n -gt 300 ] && { kill "$pid"; echo "FAIL $1: never started"; return 1; }; sleep 0.1; done
  sleep 0.5; kill "-$2" "$pid"; wait "$pid"; rc=$?
  grep -q Interrupted out || { echo "FAIL $1: the result does not say so"; return 1; }
  expect "$1" 130 $rc
}
# Nothing runs after the last removal, so an interrupt during it must be noticed at the end.
last_sigint() {
  begin last_sigint
  printf '#!/bin/sh\nif [ "$1 $2" = "worktree remove" ]; then kill -INT $PPID; fi\nexec git "$@"\n' >git && chmod +x git || return 1
  "$bin" run -n 1 --warmup 0 --json --workdir work --git ./git >out 2>err; rc=$?
  grep -q '^  "status": "interrupted"' out || { echo "FAIL last_sigint: the result does not say so"; return 1; }
  expect last_sigint 130 $rc
}
# A custom Git's location, version and error text can hold anything. None of it may be published,
# but the person at the terminal still needs it.
private() {
  begin private
  mkdir acme && printf '#!/bin/sh\ncase "$1" in\n--version) echo "git version 2.54.0 built in /srv/acme"; exit ;;\n"$(cat "$(dirname "$0")/broken")") echo "cannot read /srv/acme" >&2; exit 9 ;;\nesac\nexec git "$@"\n' >acme/acme-git && chmod +x acme/acme-git || return 1
  for broken in none diff; do
    for json in --json ""; do
      echo $broken >acme/broken
      "$bin" run -n 1 --warmup 0 $json --workdir work --git acme/acme-git >out 2>err; rc=$?
      [ $broken = none ] && want=0 || want=1
      [ $rc = $want ] || { echo "FAIL private: status $rc, want $want"; return 1; }
      if grep -q acme out; then echo "FAIL private: $(grep -m 1 acme out)"; return 1; fi
      grep -q '<custom>' out && grep -q '2\.54\.0' out || { echo "FAIL private: the result does not describe Git"; return 1; }
      grep -q "$tmp/private/acme/acme-git" err || { echo "FAIL private: the terminal does not name the Git used"; return 1; }
    done
  done
  grep -q 'cannot read /srv/acme' err || { echo "FAIL private: the terminal does not show Git's error"; return 1; }
  expect private 1 $rc
}

# `doctor` looks for the pinned tools in the current directory. Being without them does not stop the
# Git benchmark, and a file that is not the pinned one is never started.
tools() {
  begin tools
  "$bin" doctor --json >out 2>err; rc=$?
  [ $rc = 0 ] && [ "$(grep -c '"state": "missing"' out)" = 3 ] || { echo "FAIL tools: missing tools are not reported, or stop the benchmark"; return 1; }
  mkdir -p .toolchain/node-24.24.0/bin && printf '#!/bin/sh\n: >started\necho v24.24.0\n' >.toolchain/node-24.24.0/bin/node && chmod +x .toolchain/node-24.24.0/bin/node || return 1
  "$bin" doctor --json >out 2>err; rc=$?
  [ "$(grep -c '"state": "modified"' out)" = 1 ] && [ ! -e started ] || { echo "FAIL tools: a changed tool was accepted or started"; return 1; }
  if grep -q "$tmp" out; then echo "FAIL tools: private text in the report"; return 1; fi
  expect tools 0 $rc
}

# The TypeScript workload needs the pinned tools, and never uses others or downloads them.
typescript() {
  begin typescript
  "$bin" run --workload python >out 2>err; [ $? = 2 ] && grep -q 'git or typescript' err || { echo "FAIL typescript: an unknown workload was accepted"; return 1; }
  "$bin" run --workload typescript --workdir work >out 2>err; rc=$?
  [ ! -s out ] && grep -q 'make tools' err || { echo "FAIL typescript: no explanation"; return 1; }
  expect typescript 2 $rc
}

usage >"$tmp/1" 2>&1 & a=$!
json >"$tmp/2" 2>&1 & b=$!
isolation >"$tmp/3" 2>&1 & c=$!
no_git >"$tmp/4" 2>&1 & d=$!
interrupt sigint INT >"$tmp/5" 2>&1 & e=$!
interrupt sigterm TERM >"$tmp/6" 2>&1 & f=$!
relative >"$tmp/7" 2>&1 & g=$!
last_sigint >"$tmp/8" 2>&1 & h=$!
private >"$tmp/9" 2>&1 & i=$!
tools >"$tmp/10" 2>&1 & j=$!
typescript >"$tmp/11" 2>&1 & k=$!
failed=0
for p in $a $b $c $d $e $f $g $h $i $j $k; do wait "$p" || failed=1; done
cat "$tmp/1" "$tmp/2" "$tmp/3" "$tmp/4" "$tmp/5" "$tmp/6" "$tmp/7" "$tmp/8" "$tmp/9" "$tmp/10" "$tmp/11"
exit $failed
