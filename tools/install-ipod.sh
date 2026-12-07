#!/bin/sh
# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Installs the iPod helper (`ultimatetunes-ipod`) from a release of UltimateTunes. No root, no
# pipx: it makes its own virtual environment and links the command into ~/.local/bin.
#
#   curl -fsSL https://raw.githubusercontent.com/qtekfun/UltimateTunes/v1.0.0-rc.25/tools/install-ipod.sh | sh
#   ... | sh -s -- --version 1.0.0-rc.25      # a given release (default: the newest one)
#   ... | sh -s -- --uninstall                # remove it (the backups are never touched)
#
# The wheel is downloaded from the GitHub release and checked against the SHA-256 published next
# to it. That catches a corrupted or truncated download, not a compromised release: to trust the
# source, read this script and the code first (it is a small standard-library package).
#
# Environment: UT_IPOD_BIN_DIR (default ~/.local/bin), UT_IPOD_APP_DIR (default
# $XDG_DATA_HOME/ultimatetunes-ipod-app), UT_RELEASES_URL (default the GitHub release downloads,
# a file:// URL works for tests), UT_API_URL (default the GitHub API).
set -eu

REPO="qtekfun/UltimateTunes"
RELEASES_URL="${UT_RELEASES_URL:-https://github.com/$REPO/releases/download}"
API_URL="${UT_API_URL:-https://api.github.com/repos/$REPO/releases?per_page=10}"
BIN_DIR="${UT_IPOD_BIN_DIR:-$HOME/.local/bin}"
APP_DIR="${UT_IPOD_APP_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/ultimatetunes-ipod-app}"
COMMAND="ultimatetunes-ipod"

say() { printf '%s\n' "$*"; }
fail() { printf 'error: %s\n' "$*" >&2; exit 1; }

usage() {
  say "usage: install-ipod.sh [--version X.Y.Z[-rc.N]] [--uninstall] [--dry-run] [--help]"
}

# 1.0.0-rc.25 -> 1.0.0rc25 (the spelling of a Python wheel name).
pep440() { printf '%s' "$1" | sed 's/-rc\./rc/'; }

fetch() { # url, destination
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --retry 2 -o "$2" "$1"
  elif command -v wget >/dev/null 2>&1; then
    wget -q -O "$2" "$1"
  else
    fail "curl or wget is needed"
  fi
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | cut -d' ' -f1
  else
    fail "sha256sum or shasum is needed"
  fi
}

# The newest release that has the helper wheel, as a version without the leading v.
newest_version() {
  tmp="$1/releases.json"
  fetch "$API_URL" "$tmp" || fail "cannot list the releases; pass --version X.Y.Z"
  # Releases come newest first; the first tag is the one to take. No JSON parser is assumed.
  tag=$(grep -o '"tag_name"[[:space:]]*:[[:space:]]*"v[^"]*"' "$tmp" | head -n 1 | sed 's/.*"v\([^"]*\)"$/\1/')
  [ -n "$tag" ] || fail "no release found; pass --version X.Y.Z"
  printf '%s' "$tag"
}

# A Python of 3.13 or newer, or nothing.
find_python() {
  for candidate in python3.15 python3.14 python3.13 python3; do
    if command -v "$candidate" >/dev/null 2>&1 \
      && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 13) else 1)' 2>/dev/null; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

uninstall() {
  rm -f "$BIN_DIR/$COMMAND"
  rm -rf "$APP_DIR"
  say "removed $COMMAND (backups and state in ~/.local/share/ultimatetunes-ipod are kept)"
}

install() { # version, dry_run
  version="$1"
  dry="$2"
  pep=$(pep440 "$version")
  wheel="ultimatetunes_ipod-$pep-py3-none-any.whl"
  base="$RELEASES_URL/v$version"
  python=$(find_python) || fail "Python 3.13 or newer is needed (Fedora: dnf install python3; Debian/Ubuntu: apt install python3 python3-venv)"
  say "UltimateTunes iPod helper $version, with $python"
  if [ "$dry" = 1 ]; then
    say "would download $base/$wheel, check its SHA-256 and install it into $APP_DIR"
    say "would link $BIN_DIR/$COMMAND"
    return 0
  fi
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT INT TERM
  fetch "$base/$wheel" "$work/$wheel" || fail "cannot download $base/$wheel (is $version a release with the helper?)"
  fetch "$base/$wheel.sha256" "$work/$wheel.sha256" || fail "cannot download the SHA-256 of the wheel"
  expected=$(cut -d' ' -f1 "$work/$wheel.sha256")
  actual=$(sha256_of "$work/$wheel")
  [ -n "$expected" ] && [ "$expected" = "$actual" ] || fail "the SHA-256 of the download does not match; nothing was installed"
  say "SHA-256 ok"
  rm -rf "$APP_DIR"
  mkdir -p "$APP_DIR" "$BIN_DIR"
  "$python" -m venv "$APP_DIR/venv" || fail "cannot create a virtual environment (Debian/Ubuntu: apt install python3-venv)"
  "$APP_DIR/venv/bin/python" -m pip install --quiet --disable-pip-version-check "$work/$wheel" \
    || fail "pip could not install the wheel"
  ln -sf "$APP_DIR/venv/bin/$COMMAND" "$BIN_DIR/$COMMAND"
  say "installed: $BIN_DIR/$COMMAND"
  case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) say "note: $BIN_DIR is not in your PATH; add it (export PATH=\"$BIN_DIR:\$PATH\")" ;;
  esac
  command -v ffmpeg >/dev/null 2>&1 || say "note: ffmpeg is not installed; the helper needs it for the covers (dnf install ffmpeg-free / apt install ffmpeg)"
  say "next: $COMMAND scan    (guide: docs/ipod-guide.md)"
}

main() {
  version=""
  dry=0
  action=install
  while [ $# -gt 0 ]; do
    case "$1" in
      --version) [ $# -ge 2 ] || fail "--version needs a value"; version="${2#v}"; shift 2 ;;
      --uninstall) action=uninstall; shift ;;
      --dry-run) dry=1; shift ;;
      -h | --help) usage; return 0 ;;
      *) usage >&2; fail "unknown option: $1" ;;
    esac
  done
  if [ "$action" = uninstall ]; then
    uninstall
    return 0
  fi
  if [ -z "$version" ]; then
    lookup=$(mktemp -d)
    version=$(newest_version "$lookup")
    rm -rf "$lookup"
  fi
  printf '%s' "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+(-rc\.[0-9]+)?$' || fail "not a version: $version"
  install "$version" "$dry"
}

# Tests source this file for its functions.
if [ -z "${UT_INSTALL_SOURCE_ONLY:-}" ]; then
  main "$@"
fi
