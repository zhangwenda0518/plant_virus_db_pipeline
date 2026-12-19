#!/bin/bash
# usage: bash run_all.sh [并行数] [worklist]
cd ~/plant_virus_db_homolog || exit 9
N=${1:-200}
WL=${2:-model_worklist.tsv}
mkdir -p work logs models
awk '{print NR, $1, $2}' "$WL" | tr -d '' |   xargs -P "$N" -n 3 -L 1 bash ~/plant_virus_db_homolog/runner.sh
echo ALL_DONE $(ls models/*.pdb 2>/dev/null | wc -l)
