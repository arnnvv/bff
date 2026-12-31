#!/bin/sh
# Makes the release archives from finished builds:
#   ./package.sh BUILDS OUT
# BUILDS holds bff-macos-arm64, bff-macos-x64, bff-linux-arm64 and bff-linux-x64, or some of them.
# With a Linux build it must also hold musl-copyright.txt, the notice of the musl it was linked
# with (/usr/share/doc/musl-dev/copyright in Debian).
set -eu

fail() {
  echo "package.sh: $*" >&2
  exit 1
}

[ $# = 2 ] || fail "usage: ./package.sh BUILDS OUT"
root=$(cd "$(dirname "$0")" && pwd)
builds=$(cd "$1" && pwd)
mkdir -p "$2"
out=$(cd "$2" && pwd)
[ -z "$(ls -A "$out")" ] || fail "$out isn't empty"
version=$(sed -n 's/^pub const VERSION: str = "\(.*\)"$/\1/p' "$root/src/cli/version.blood")
[ -n "$version" ] || fail "no version in src/cli/version.blood"

section() {
  [ -s "$2" ] || fail "$2 is missing"
  printf '\n==== %s ====\n\n' "$1"
  cat "$2"
}

libraries() {
  echo "The licenses of the code and data in bff that come from other projects."
  echo "THIRD-PARTY-NOTICES.md says what is from where, and has fzf's license."
  section "Blood" "$root/licenses/blood/LICENSE"
  section "Blood's own third-party notices" "$root/licenses/blood/THIRD-PARTY-NOTICES.md"
  section "UNICODE-LICENSE.txt" "$root/licenses/blood/UNICODE-LICENSE.txt"
  section "memchr" "$root/licenses/memchr.txt"
  section "Go" "$root/licenses/go.txt"
  case $1 in
    linux-*) section "musl" "$builds/musl-copyright.txt" ;;
  esac
}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
made=0
for target in macos-arm64 macos-x64 linux-arm64 linux-x64; do
  [ -f "$builds/bff-$target" ] || continue
  LC_ALL=C grep -aqF "$version" "$builds/bff-$target" || fail "bff-$target isn't version $version"
  case $target in
    linux-*) grep -qs "Rich Felker" "$builds/musl-copyright.txt" || fail "bff-$target needs musl-copyright.txt" ;;
  esac
  rm -rf "$tmp/files" && mkdir "$tmp/files"
  cp "$builds/bff-$target" "$tmp/files/bff"
  cp "$root/LICENSE" "$root/THIRD-PARTY-NOTICES.md" "$tmp/files/"
  libraries "$target" > "$tmp/files/LICENSES-OF-LIBRARIES.txt"
  chmod 755 "$tmp/files/bff"
  chmod 644 "$tmp/files/LICENSE" "$tmp/files/"*.md "$tmp/files/"*.txt
  COPYFILE_DISABLE=1 tar --uid 0 --gid 0 --no-xattrs -C "$tmp/files" -czf "$out/bff-$target.tar.gz" \
    bff LICENSE THIRD-PARTY-NOTICES.md LICENSES-OF-LIBRARIES.txt
  made=$((made + 1))
done
[ "$made" -gt 0 ] || fail "no builds in $builds"
(cd "$out" && shasum -a 256 bff-*.tar.gz > SHA256SUMS)
echo "bff $version: $made of 4 archives in $out"
