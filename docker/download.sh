#!/bin/sh
# Verify both the release checksum manifest and the pinned asset digest.
set -eu
arch="${1:?usage: download.sh amd64|arm64 destination}"
destination="${2:?missing destination}"
case "$arch" in
    amd64)
        version=159.0.8154.58
        asset=chromix-linux-x64.zip
        manifest=SHA256SUMS
        digest=a56d134ddd3c442d306d1003c0b608fc98a853a5759f9a2bfc968a42cfb2d1d2
        ;;
    arm64)
        version=159.0.8154.58
        asset=chromix-linux-arm64.zip
        manifest=SHA256SUMS-linux-arm64
        digest=ef80d3b6f4d18ba8a0a48c58f062f118c9dd1a045bacf457302c38933e4d6779
        ;;
    *) echo "Unsupported architecture: $arch" >&2; exit 2 ;;
esac
base="https://github.com/xiaozhou26/Chromix/releases/download/v$version"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT HUP INT TERM
curl --fail --location --retry 5 --connect-timeout 30 --max-time 1800 \
    "$base/$asset" -o "$work/$asset"
curl --fail --location --retry 5 --connect-timeout 30 --max-time 120 \
    "$base/$manifest" -o "$work/$manifest"
expected="$(awk -v asset="$asset" '$2 == asset {print $1}' "$work/$manifest")"
if [ "$expected" != "$digest" ]; then
    echo "Release checksum manifest does not match pinned digest for $asset" >&2
    exit 1
fi
(cd "$work" && printf '%s  %s\n' "$digest" "$asset" | sha256sum --check --strict -)
mkdir -p "$destination"
unzip -q "$work/$asset" -d "$destination"
for name in chromix chrome chrome-sandbox chrome_crashpad_handler; do
    test -f "$destination/chromix/$name"
done
