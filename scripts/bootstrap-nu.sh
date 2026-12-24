#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
version=0.118.0
asset="nu-${version}-x86_64-unknown-linux-gnu"
digest=914a5c3ba77a5c9395400247fd132de523b94026c16ff26921434a7ecd67c010
if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
    echo "Bootstrap supports Linux x86_64 GNU; use a separately installed pinned Nushell elsewhere." >&2
    exit 2
fi
mkdir -p "$root/.build"
archive="${NU_ARCHIVE:-$root/.build/$asset.tar.gz}"
if [[ ! -f "$archive" ]]; then
    if [[ -n "${NU_ARCHIVE:-}" ]]; then
        echo "Specified Nushell archive is missing." >&2
        exit 2
    fi
    curl --fail --location --retry 2 --continue-at - \
        "https://github.com/nushell/nushell/releases/download/$version/$asset.tar.gz" \
        -o "$archive.part"
    mv "$archive.part" "$archive"
fi
printf '%s  %s\n' "$digest" "$archive" | sha256sum -c
temp="$(mktemp "$root/.build/nu.XXXXXX")"
trap 'rm -f "$temp"' EXIT
tar -xOzf "$archive" "$asset/nu" > "$temp"
chmod 755 "$temp"
[[ "$("$temp" --version)" == "$version" ]]
mv "$temp" "$root/.build/nu"
