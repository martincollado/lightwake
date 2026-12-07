#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copy a BtbN/FFmpeg-Builds autobuild into this repository's own GitHub Releases and pin the worker
# Dockerfile to it (ADR-028). BtbN deletes its autobuild releases after about two weeks, so building
# the worker straight from BtbN breaks as soon as the pinned tag is pruned. The copy lives in the
# Release `vendor-ffmpeg-<autobuild tag>` (prerelease, never "latest"); the Dockerfile still checks
# the sha256 of each architecture.
#
# Usage: scripts/mirror_ffmpeg.sh <autobuild tag> <build name> [series]
#   e.g. scripts/mirror_ffmpeg.sh autobuild-2026-11-27-12-42 ffmpeg-n9.0.2-982-g836df4e858 9.0
# Take the tag and the build name from https://github.com/BtbN/FFmpeg-Builds/releases (the file
# `<name>-linux64-gpl-<series>.tar.xz`). Re-running with the same tag is safe: an existing copy is
# verified against BtbN's files instead of being replaced.
#
# Environment: REPO (default martincollado/lightwake), DRY_RUN=1 to download and hash only.
set -euo pipefail

tag="${1:?autobuild tag, e.g. autobuild-2026-11-27-12-42}"
name="${2:?build name, e.g. ffmpeg-n9.0.2-982-g836df4e858}"
series="${3:-9.0}"
repo="${REPO:-martincollado/lightwake}"
release="vendor-ffmpeg-$tag"
root="$(git rev-parse --show-toplevel)"
dockerfile="$root/apps/worker/Dockerfile"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# Portable to macOS (bash 3.2, no sha256sum): no associative arrays.
sum_linux64="" sum_linuxarm64=""
sha() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }
sum_of() { if [[ "$1" == linux64 ]]; then echo "$sum_linux64"; else echo "$sum_linuxarm64"; fi; }

for arch in linux64 linuxarm64; do
  file="$name-$arch-gpl-$series.tar.xz"
  echo "downloading $file"
  curl -fsSL -o "$work/$file" "https://github.com/BtbN/FFmpeg-Builds/releases/download/$tag/$file"
  printf -v "sum_$arch" '%s' "$(sha "$work/$file")"
  echo "  sha256 $(sum_of "$arch")"
done

if [[ "${DRY_RUN:-}" == "1" ]]; then
  echo "DRY_RUN: no Release, no Dockerfile change"
  exit 0
fi

commit="${name##*-g}"
if gh release view "$release" --repo "$repo" >/dev/null 2>&1; then
  echo "Release $release exists; checking its files"
  for arch in linux64 linuxarm64; do
    file="$name-$arch-gpl-$series.tar.xz"
    gh release download "$release" --repo "$repo" --pattern "$file" --dir "$work/existing" --clobber
    have="$(sha "$work/existing/$file")"
    [[ "$have" == "$(sum_of "$arch")" ]] || { echo "::error::$file in $release differs from BtbN" >&2; exit 1; }
  done
else
  notes="$work/notes.md"
  cat >"$notes" <<EOF
Copy of [BtbN/FFmpeg-Builds \`$tag\`](https://github.com/BtbN/FFmpeg-Builds/releases/tag/$tag), the static FFmpeg the worker image ships (ADR-028). BtbN prunes its autobuilds after about two weeks; this copy keeps the worker build reproducible.

| File | sha256 |
| --- | --- |
| \`$name-linux64-gpl-$series.tar.xz\` | \`$sum_linux64\` |
| \`$name-linuxarm64-gpl-$series.tar.xz\` | \`$sum_linuxarm64\` |

FFmpeg is GPL here (built with libx264 and other GPL parts). Corresponding source: FFmpeg commit [\`$commit\`](https://github.com/FFmpeg/FFmpeg/commit/$commit) and the build scripts of [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds), which fetch every library at the pinned versions.

Made by \`scripts/mirror_ffmpeg.sh\`.
EOF
  gh release create "$release" --repo "$repo" --target develop --prerelease --latest=false \
    --title "FFmpeg $name (vendored)" --notes-file "$notes" \
    "$work/$name-linux64-gpl-$series.tar.xz" "$work/$name-linuxarm64-gpl-$series.tar.xz"
fi

sed -i.bak \
  -e "s/^ARG FFMPEG_TAG=.*/ARG FFMPEG_TAG=$tag/" \
  -e "s/^ARG FFMPEG_NAME=.*/ARG FFMPEG_NAME=$name/" \
  -e "s/^ARG FFMPEG_SERIES=.*/ARG FFMPEG_SERIES=$series/" \
  -e "s/^ARG FFMPEG_SHA256_AMD64=.*/ARG FFMPEG_SHA256_AMD64=$sum_linux64/" \
  -e "s/^ARG FFMPEG_SHA256_ARM64=.*/ARG FFMPEG_SHA256_ARM64=$sum_linuxarm64/" \
  "$dockerfile"
rm -f "$dockerfile.bak"
echo "pinned apps/worker/Dockerfile to $release; update the FFmpeg line of ADR-028 and open a PR"
