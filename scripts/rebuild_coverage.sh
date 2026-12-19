#!/bin/bash
# Rebuild the plant-virus coverage matrix, apply human overrides, refresh site JSON.
#
# Canonical entrypoint for /coverage/ data.  Do not run audit_coverage.py alone
# when overrides exist: the matrix would be rebuilt without them.
#
# Usage:
#   bash scripts/rebuild_coverage.sh
#   PYTHON=python bash scripts/rebuild_coverage.sh     # local dev (3.8+)
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-python3.8}"
cd "$REPO"

echo "==== coverage audit ===="
"$PY" src/tools/coverage_audit/audit_coverage.py

echo "==== apply data/overrides.json ===="
"$PY" scripts/apply_overrides.py --apply

echo "==== build /coverage/ + /evidence/ JSON ===="
"$PY" scripts/build_insight_pages.py

echo "==== done ===="
