#!/usr/bin/env bash
# Build the public web build of shim: no shell, no file tools.
# Usage: bash build_public.sh /path/to/shim-src [out-binary]
set -euo pipefail

SRC="${1:?usage: build_public.sh SHIM_SRC_DIR [OUT]}"
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${2:-$HERE/shim_public_linux_amd64}"

patch -N -p1 -d "$SRC" < "$HERE/patches/restrict-tools.diff"
(cd "$SRC" && GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o "$OUT" ./cmd/shim)
ls -lh "$OUT"
