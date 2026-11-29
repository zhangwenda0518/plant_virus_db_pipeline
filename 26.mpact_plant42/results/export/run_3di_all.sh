#!/bin/bash
set -u
ROOT=/home/zhangwenda/mpact_plant42
export PATH=$ROOT/envs/foldseek/bin:$PATH
for p in cp rdrp replicase rep; do
  d=$ROOT/runs/${p}_3di
  mkdir -p $d
  rm -rf $d/out
  cd $d
  cp $ROOT/src/3Di_matrix.txt .
  tags=$(awk -F"\t" "NR>1 && \$10==\"ok\"{print \$2}" $ROOT/panels/$p/selection.tsv | sort -u | paste -sd, -)
  if [ -z "$tags" ]; then echo "SKIP $p"; continue; fi
  echo "[$(date)] START ${p}_3di"
  python3 $ROOT/src/MPACT.py -s $ROOT/panels/$p/pdb -p 4 -o out -t "$tags" > $ROOT/logs/${p}_3di.log 2>&1
  echo "[$(date)] DONE ${p}_3di rc=$?"
done
echo "[$(date)] 3DI ALL DONE"
