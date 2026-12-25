#!/bin/sh
# Installs the pinned development tools into ./.toolchain (nothing outside this repository changes).
# Each archive must match the SHA-256 recorded here, not one fetched next to the archive.
# `redline doctor` checks the installed files against src/toolchain.blood: change both together.
set -eu

TYPESCRIPT_VERSION=7.1.2
NODE_VERSION=24.24.0
ESBUILD_VERSION=0.28.2

cd "$(dirname "$0")/.."
root=$(pwd)

case "$(uname -sm)" in
  "Darwin arm64")
    host=darwin-arm64
    typescript=2b7fe05be9042551561fe37c9e5e9056d2dd44682593e236246a99c45698e673
    node=a729e07b7a04780eaf657544ab0a6d6c25a64a06f835cbc4caf50d9fe4126e14
    esbuild=1980cde09749094452b20d36ff267585ccb3f72749c7bc97291cd9996ccf5a2a ;;
  "Linux x86_64")
    host=linux-x64
    typescript=aebf2043dea481bfe914e5c5243c3cd988ab3b390a412340de0f96583938e866
    node=dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937
    esbuild=9573bb2233aab0f9ea7647d5cca9726113cc1768de61d66b17267f4db84488f6 ;;
  "Linux aarch64")
    host=linux-arm64
    typescript=4a04ab4ee5df406b2de7fa09e8c32bdb6992d759cb7d646e176e19bbd8f2d7ea
    node=b6f6681e3560e4d61ffbcd6686e25640624276f4b6b28015647bbeee0fb9a5a8
    esbuild=a96dbfa41d3ef5dbd1ef22b1c10d5187be9267e86093a870f06402a7ec931596 ;;
  *) echo "tools: no pinned tools for $(uname -sm)" >&2; exit 1 ;;
esac

mkdir -p "$root/.toolchain"
tmp=$(mktemp -d "$root/.toolchain/tmp.XXXXXX")
trap 'rm -rf "$tmp"' EXIT

# install NAME SHA256 URL [MEMBER...]: the archive without its top directory, or only its MEMBERs.
install() {
  name=$1 sum=$2 url=$3; shift 3
  if [ -e "$root/.toolchain/$name" ]; then echo "$name already installed in .toolchain"; return; fi
  echo "downloading $name"
  curl -fsSL --proto '=https' --retry 3 "$url" -o "$tmp/$name.tgz" || return 1
  if command -v sha256sum >/dev/null 2>&1; then got=$(sha256sum "$tmp/$name.tgz" | cut -d' ' -f1)
  else got=$(shasum -a 256 "$tmp/$name.tgz" | cut -d' ' -f1); fi
  [ "$got" = "$sum" ] || { echo "tools: $name: checksum mismatch: got $got, want $sum" >&2; return 1; }
  mkdir "$tmp/$name" && tar -xzf "$tmp/$name.tgz" -C "$tmp/$name" --strip-components=1 "$@" || return 1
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
