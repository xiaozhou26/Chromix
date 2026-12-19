#!/usr/bin/env bash
# Install the Homebrew tools a macOS build stage needs and the runner lacks.
#
# Homebrew has no Intel bottles for these formulae, so on x86_64 it builds them
# from source. Naming an outdated but installed formula would rebuild it and its
# build tools in every stage, so only missing ones are named. The GNU archives
# are fetched from mirrors first, because one unreachable GNU host fails the
# stage. Homebrew still checks every archive against the formula's SHA-256.
set -euo pipefail

export HOMEBREW_NO_INSTALL_CLEANUP=1
export HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK=1

seed_gnu_source() {
  local formula=$1 url path cache mirror
  url=$(brew info --json=v2 --formula "$formula" |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["formulae"][0]["urls"]["stable"]["url"])') || return 1
  case "$url" in
    https://ftpmirror.gnu.org/gnu/*) path=${url#https://ftpmirror.gnu.org/gnu/} ;;
    https://ftpmirror.gnu.org/*) path=${url#https://ftpmirror.gnu.org/} ;;
    https://ftp.gnu.org/gnu/*) path=${url#https://ftp.gnu.org/gnu/} ;;
    *) return 0 ;;
  esac
  cache=$(brew --cache --build-from-source "$formula") || return 1
  [ ! -s "$cache" ] || return 0
  mkdir -p "$(dirname "$cache")"
  for mirror in https://mirrors.kernel.org/gnu https://mirrors.ocf.berkeley.edu/gnu https://ftp.gnu.org/gnu; do
    if curl --fail --silent --show-error --location --connect-timeout 15 --max-time 120 \
        "$mirror/$path" -o "$cache.part"; then
      mv "$cache.part" "$cache"
      echo "Fetched $path from $mirror"
      return 0
    fi
    rm -f "$cache.part"
  done
  return 1
}

for formula in ninja coreutils gpatch zstd; do
  if brew list --versions "$formula"; then continue; fi
  for attempt in 1 2 3; do
    if [ "$(uname -m)" = x86_64 ]; then
      seed_gnu_source "$formula" || echo "::warning::No mirror copy of $formula; Homebrew downloads it"
    fi
    if brew install "$formula"; then break; fi
    if [ "$attempt" = 3 ]; then
      echo "::error::Unable to install $formula"
      exit 1
    fi
    sleep $((attempt * 20))
  done
done

for tool in ninja gsplit gtimeout gpatch zstd; do
  command -v "$tool" || { echo "::error::$tool is missing after installation"; exit 1; }
done
