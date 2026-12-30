#!/bin/sh
# Installs bff into ~/.local/bin, or into the directory that BFF_BIN names:
#   curl -fsSL https://raw.githubusercontent.com/arnnvv/bff/main/install.sh | sh
set -eu

base=${BFF_URL:-https://github.com/arnnvv/bff/releases/latest/download}

fail() {
  echo "bff: $*" >&2
  exit 1
}

fetch() {
  if command -v curl >/dev/null 2>&1; then curl -fsSL "$1" -o "$2"
  elif command -v wget >/dev/null 2>&1; then wget -qO "$2" "$1"
  else fail "needs curl or wget"
  fi
}

# In a function, so that nothing runs if the download of this script breaks off.
main() {
  bin=${BFF_BIN:-$HOME/.local/bin}
  case $(uname -s) in
    Darwin)
      os=macos
      [ "$(sw_vers -productVersion | cut -d. -f1)" -ge 15 ] || fail "needs macOS 15 or later"
      ;;
    Linux) os=linux ;;
    *) fail "there is no build for $(uname -s). On Windows, run this inside WSL." ;;
  esac
  case $(uname -m) in
    arm64 | aarch64) arch=arm64 ;;
    x86_64 | amd64) arch=x64 ;;
    *) fail "there is no build for $(uname -m)" ;;
  esac
  # A shell under Rosetta says x86_64 on Apple Silicon.
  if [ "$os" = macos ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" = 1 ]; then arch=arm64; fi

  name=bff-$os-$arch.tar.gz
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  fetch "$base/$name" "$tmp/$name" || fail "can't download $base/$name"
  fetch "$base/SHA256SUMS" "$tmp/SHA256SUMS" || fail "can't download $base/SHA256SUMS"
  want=$(awk -v name="$name" '$2 == name { print $1 }' "$tmp/SHA256SUMS")
  if command -v sha256sum >/dev/null 2>&1; then have=$(sha256sum "$tmp/$name" | cut -d' ' -f1)
  else have=$(shasum -a 256 "$tmp/$name" | cut -d' ' -f1)
  fi
  [ -n "$want" ] && [ "$want" = "$have" ] || fail "the download is damaged, so nothing was installed"

  tar -xzf "$tmp/$name" -C "$tmp"
  mkdir -p "$bin"
  # Moved into place, so that a running bff isn't overwritten.
  cp "$tmp/bff" "$bin/.bff.$$"
  chmod 755 "$bin/.bff.$$"
  mv -f "$bin/.bff.$$" "$bin/bff"
  echo "Installed bff in $bin"
  case :$PATH: in
    *":$bin:"*) ;;
    *) echo "To run it by name, add this to your shell config:"; echo "  export PATH=\"$bin:\$PATH\"" ;;
  esac
}

main
