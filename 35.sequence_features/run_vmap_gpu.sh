#!/usr/bin/env bash
# ViralMap GPU inference runner (execute on the GPU host, e.g. success/246).
# Usage: bash run_vmap_gpu.sh [targets.fasta]
set -euo pipefail
FA="${1:-targets.fasta}"
OUTDIR="vmap_run_out"
# 1) env: python>=3.11,<3.13 + CUDA torch (see https://pytorch.org for the right CUDA tag)
python - <<'PY'
import sys
assert (3, 11) <= sys.version_info[:2] <= (3, 13), "need python 3.11-3.12"
PY
pip install "torch" --index-url https://download.pytorch.org/whl/cu121
pip install .
# 2) weights: auto-download from HuggingFace (~20GB cache) on first vmap call
vmap -id plant_glyco_20261116 -i "$FA" -o "$OUTDIR"
echo "outputs in $OUTDIR/plant_glyco_20261116_vmap_out/"
ls "$OUTDIR/plant_glyco_20261116_vmap_out/" | head
