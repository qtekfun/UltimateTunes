#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# tools/install-ipod.sh: version spelling, refusals, dry run and uninstall, against a local
# "release" served through file:// (no network).
set -uo pipefail
source "$(dirname "$0")/lib.sh"
script="$TOOLS/install-ipod.sh"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export UT_IPOD_BIN_DIR="$tmp/bin" UT_IPOD_APP_DIR="$tmp/app"
export UT_RELEASES_URL="file://$tmp/releases"

expect_out "rc spelling" "1.0.0rc25" bash -c "UT_INSTALL_SOURCE_ONLY=1 . '$script'; pep440 1.0.0-rc.25"
expect_out "final spelling" "1.2.3" bash -c "UT_INSTALL_SOURCE_ONLY=1 . '$script'; pep440 1.2.3"

expect_fail "unknown option" "unknown option" sh "$script" --bogus
expect_fail "version needs a value" "needs a value" sh "$script" --version
expect_fail "not a version" "not a version" sh "$script" --version "1.0/../x"
expect_fail "not a version (word)" "not a version" sh "$script" --version latest

# A release whose wheel does not match its SHA-256 installs nothing.
release="$tmp/releases/v1.0.0-rc.25"
mkdir -p "$release"
wheel=ultimatetunes_ipod-1.0.0rc25-py3-none-any.whl
printf 'not really a wheel' > "$release/$wheel"
printf '%064d  ./%s\n' 0 "$wheel" > "$release/$wheel.sha256"
expect_fail "checksum mismatch" "does not match" sh "$script" --version v1.0.0-rc.25
[[ ! -e "$tmp/app" && ! -e "$tmp/bin/ultimatetunes-ipod" ]] \
  && passes=$((passes + 1)) || { echo "FAIL: a refused download left files behind"; failures=$((failures + 1)); }

# A missing release.
expect_fail "missing release" "cannot download" sh "$script" --version 9.9.9

# Dry run names what it would do and writes nothing.
expect_out "dry run" "would link $tmp/bin/ultimatetunes-ipod" \
  bash -c "sh '$script' --version 1.0.0-rc.25 --dry-run | tail -n 1"

# Uninstall removes the command and the app folder, nothing else.
mkdir -p "$tmp/app/venv" "$tmp/bin" "$tmp/state"
touch "$tmp/bin/ultimatetunes-ipod" "$tmp/state/keep"
sh "$script" --uninstall >/dev/null
[[ ! -e "$tmp/app" && ! -e "$tmp/bin/ultimatetunes-ipod" && -e "$tmp/state/keep" ]] \
  && passes=$((passes + 1)) || { echo "FAIL: uninstall"; failures=$((failures + 1)); }

finish
