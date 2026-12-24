#!/bin/sh
# Installs the pinned Blood compiler into ./.toolchain (nothing outside this repository changes).
# The archive must match the SHA-256 recorded here, not one fetched next to the archive.
set -eu

BLOOD_VERSION=0.0.22

cd "$(dirname "$0")/.."
root=$(pwd)
dest="$root/.toolchain/blood-$BLOOD_VERSION"

case "$(uname -sm)" in
  "Darwin arm64")  host=macos-arm64;  sum=c25990eff1787df0a1be04a66173f5f46c32d0c9c90766ec3b28a70d6f17d5c4 ;;
  "Linux x86_64")  host=linux-x86_64; sum=f2189452575967f00d754e8a9c67dc6a915f9d8e8110b65514dcf52547e20b7b ;;
  "Linux aarch64") host=linux-arm64;  sum=2a40114ff137097ea3910351f8859762712af567d5d4387ccf92ed15071da468 ;;
  *) echo "bootstrap: no prebuilt Blood $BLOOD_VERSION for $(uname -sm)" >&2; exit 1 ;;
esac

command -v "${BLOOD_CC:-clang}" >/dev/null 2>&1 || {
  echo "bootstrap: Blood needs Clang 16+ (macOS: xcode-select --install; Linux: your package manager)" >&2
  exit 1
}

if [ -x "$dest/blood" ]; then
  echo "blood $BLOOD_VERSION already installed in .toolchain"
  exit 0
fi

mkdir -p "$root/.toolchain"
tmp=$(mktemp -d "$root/.toolchain/tmp.XXXXXX")
trap 'chmod -R u+w "$tmp" 2>/dev/null || :; rm -rf "$tmp"' EXIT
archive="blood-$BLOOD_VERSION-$host.tar.gz"
echo "downloading $archive"
curl -fsSL "https://github.com/anomalyco/blood/releases/download/v$BLOOD_VERSION/$archive" -o "$tmp/$archive"

if command -v sha256sum >/dev/null 2>&1; then got=$(sha256sum "$tmp/$archive" | cut -d' ' -f1)
else got=$(shasum -a 256 "$tmp/$archive" | cut -d' ' -f1); fi
[ "$got" = "$sum" ] || { echo "bootstrap: checksum mismatch: got $got, want $sum" >&2; exit 1; }

mkdir "$tmp/install"
tar -xzf "$tmp/$archive" -C "$tmp/install"
mv "$tmp/install" "$dest"
"$dest/blood" --version
