#!/bin/bash
set -u
ROOT=/home/zhangwenda/mpact_plant42
for p in cp rdrp replicase rep; do
  d=$ROOT/runs/${p}_struct
  mkdir -p $d
  rm -rf $d/out
  cd $d
  tags=$(awk -F"\t" "NR>1 && \$10==\"ok\"{print \$2}" $ROOT/panels/$p/selection.tsv | sort -u | paste -sd, -)
  if [ -z "$tags" ]; then echo "SKIP $p"; continue; fi
  echo "[$(date)] START ${p}_struct"
  python3 $ROOT/src/MPACT.py -s $ROOT/panels/$p/pdb -p 3 -o out -t "$tags" > $ROOT/logs/${p}_struct.log 2>&1
  echo "[$(date)] DONE ${p}_struct rc=$?"
done
echo "[$(date)] STRUCT ALL DONE"
