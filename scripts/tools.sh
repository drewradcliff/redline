#!/bin/sh
# Installs the pinned development tools into ./.toolchain (nothing outside this repository changes).
# Each archive must match the SHA-256 recorded here, not one fetched next to the archive.
# `redline doctor` checks the installed files against src/toolchain.blood: change both together.
#
# usage: tools.sh [--repair]
# A tool that is already there is checked too. Without --repair, one that is not exactly the pinned
# files, or cannot be executed, is left alone and reported. With it, that tool is downloaded again
# and replaced.
set -eu

repair=no
case "${1:-}" in
  "") ;;
  --repair) repair=yes ;;
  *) echo "usage: tools.sh [--repair]" >&2; exit 2 ;;
esac

TYPESCRIPT_VERSION=7.1.2
NODE_VERSION=24.24.0
ESBUILD_VERSION=0.28.2

cd "$(dirname "$0")/.."
root=$(pwd)

case "$(uname -sm)" in
  "Darwin arm64")
    host=darwin-arm64 field=macos_arm64
    typescript=2b7fe05be9042551561fe37c9e5e9056d2dd44682593e236246a99c45698e673
    node=a729e07b7a04780eaf657544ab0a6d6c25a64a06f835cbc4caf50d9fe4126e14
    esbuild=1980cde09749094452b20d36ff267585ccb3f72749c7bc97291cd9996ccf5a2a ;;
  "Linux x86_64")
    host=linux-x64 field=linux_x86_64
    typescript=aebf2043dea481bfe914e5c5243c3cd988ab3b390a412340de0f96583938e866
    node=dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937
    esbuild=9573bb2233aab0f9ea7647d5cca9726113cc1768de61d66b17267f4db84488f6 ;;
  "Linux aarch64")
    host=linux-arm64 field=linux_arm64
    typescript=4a04ab4ee5df406b2de7fa09e8c32bdb6992d759cb7d646e176e19bbd8f2d7ea
    node=b6f6681e3560e4d61ffbcd6686e25640624276f4b6b28015647bbeee0fb9a5a8
    esbuild=a96dbfa41d3ef5dbd1ef22b1c10d5187be9267e86093a870f06402a7ec931596 ;;
  *) echo "tools: no pinned tools for $(uname -sm)" >&2; exit 1 ;;
esac

mkdir -p "$root/.toolchain"
tmp=$(mktemp -d "$root/.toolchain/tmp.XXXXXX")
trap 'rm -rf "$tmp"' EXIT

if command -v sha256sum >/dev/null 2>&1; then sha256=sha256sum; else sha256='shasum -a 256'; fi

# recorded NAME FIELD: that field of the tool in src/toolchain.blood.
recorded() {
  awk -v tool="${1%-*}" -v field="$2:" '
    $1 == "name:" { here = ($2 == "\"" tool "\",") }
    here && $1 == field { gsub(/[",]/, "", $2); print $2 }' "$root/src/toolchain.blood"
}

# intact NAME: whether the installed files are the ones src/toolchain.blood records, and the program
# may be executed. The digest is the one `redline.toolchain.digest` documents: it covers contents
# but not permissions.
intact() {
  want=$(recorded "$1" "$field") program=$(recorded "$1" program)
  [ ${#want} = 64 ] || { echo "tools: no recorded digest for $1" >&2; return 1; }
  cd "$root/.toolchain/$1" 2>/dev/null || return 1
  [ -z "$(find . ! -type f ! -type d)" ] || return 1
  [ -n "$program" ] && [ -x "$program" ] || return 1
  got=$(find . -type f | sed 's#^\./##' | LC_ALL=C sort | tr '\n' '\0' | xargs -0 $sha256 | $sha256 | cut -d' ' -f1)
  [ "$got" = "$want" ]
}

# install NAME SHA256 URL [MEMBER...]: the archive without its top directory, or only its MEMBERs.
install() {
  name=$1 sum=$2 url=$3; shift 3
  if [ -e "$root/.toolchain/$name" ] || [ -L "$root/.toolchain/$name" ]; then
    if (intact "$name"); then echo "$name already installed in .toolchain"; return; fi
    [ $repair = yes ] || { echo "tools: .toolchain/$name is not the pinned files, or cannot be executed: run \`make repair-tools\` to replace it" >&2; return 1; }
  fi
  echo "downloading $name"
  curl -fsSL --proto '=https' --retry 3 "$url" -o "$tmp/$name.tgz" || return 1
  got=$($sha256 "$tmp/$name.tgz" | cut -d' ' -f1)
  [ "$got" = "$sum" ] || { echo "tools: $name: checksum mismatch: got $got, want $sum" >&2; return 1; }
  mkdir "$tmp/$name" && tar -xzf "$tmp/$name.tgz" -C "$tmp/$name" --strip-components=1 "$@" || return 1
  # The old files go only once the new ones have been checked and unpacked.
  if [ -e "$root/.toolchain/$name" ] || [ -L "$root/.toolchain/$name" ]; then mv "$root/.toolchain/$name" "$tmp/$name.old" || return 1; fi
  mv "$tmp/$name" "$root/.toolchain/$name" || return 1
  echo "installed $name"
}

npm=https://registry.npmjs.org
release=node-v$NODE_VERSION-$host
install "typescript-$TYPESCRIPT_VERSION" $typescript "$npm/@typescript/typescript-$host/-/typescript-$host-$TYPESCRIPT_VERSION.tgz" & a=$!
install "node-$NODE_VERSION" $node "https://nodejs.org/dist/v$NODE_VERSION/$release.tar.gz" "$release/bin/node" "$release/LICENSE" & b=$!
install "esbuild-$ESBUILD_VERSION" $esbuild "$npm/@esbuild/$host/-/$host-$ESBUILD_VERSION.tgz" & c=$!
failed=0
for p in $a $b $c; do wait "$p" || failed=1; done
exit $failed
