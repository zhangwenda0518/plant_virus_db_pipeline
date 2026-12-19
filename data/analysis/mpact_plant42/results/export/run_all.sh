#!/bin/bash
set -u
ROOT=/home/zhangwenda/mpact_plant42
cd $ROOT
mkdir -p runs logs
run_seq() {
  p=$1; th=$2
  d=$ROOT/runs/${p}_seq; mkdir -p $d; cd $d
  tags=$(cut -f2 $ROOT/panels/$p/selection.tsv | tail -n +2 | sort -u | paste -sd, -)
  echo "[$(date)] START ${p}_seq tags=$tags"
  python3 $ROOT/src/MPACT.py -i $ROOT/panels/$p/$p.faa -p 0,1,2 -o out -t "$tags" -f "--maxiterate 1000 --thread $th" -q "-bb 1000 -nt $th" > $ROOT/logs/${p}_seq.log 2>&1
  echo "[$(date)] DONE ${p}_seq rc=$?"
}
run_struct() {
  p=$1
  d=$ROOT/runs/${p}_struct; mkdir -p $d; cd $d
  tags=$(awk -F"\t" "NR>1 && \$10==\"ok\"{print \$2}" $ROOT/panels/$p/selection.tsv | sort -u | paste -sd, -)
  if [ -z "$tags" ]; then echo "[$(date)] SKIP ${p}_struct (no pdb)"; return; fi
  echo "[$(date)] START ${p}_struct tags=$tags"
  python3 $ROOT/src/MPACT.py -s $ROOT/panels/$p/pdb -p 3 -o out -t "$tags" > $ROOT/logs/${p}_struct.log 2>&1
  echo "[$(date)] DONE ${p}_struct rc=$?"
}
run_seq cp 24 & run_seq rdrp 24 & run_seq replicase 16 & run_seq rep 16 &
run_struct cp & run_struct rdrp & run_struct replicase & run_struct rep &
wait
echo "[$(date)] ALL DONE"
