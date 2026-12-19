#!/bin/bash
set -u
ROOT=/home/zhangwenda/mpact_plant42
run_one() {
  p=$1; th=$2
  d=$ROOT/runs/${p}_seq
  cd $d
  rm -f out/iqtree_dir/out.mldist out/iqtree_dir/out_mldist_matrix.csv out/iqtree_dir/out.treefile out/iqtree_dir/out_ordered.treefile out/iqtree_dir/out.contree out/iqtree_dir/out.bionj out/iqtree_dir/out.ckp.gz out/iqtree_dir/out.model.gz out/iqtree_dir/out.log out/iqtree_dir/out.iqtree
  tags=$(cut -f2 $ROOT/panels/$p/selection.tsv | tail -n +2 | sort -u | paste -sd, -)
  echo "[$(date)] ML START $p"
  python3 $ROOT/src/MPACT.py -i $ROOT/panels/$p/$p.faa -p 0,1,2 -o out -t "$tags" -f "--maxiterate 1000 --thread $th" -q "-m LG+F+R6 -bb 1000 -nt $th" > $ROOT/logs/${p}_seq_ml.log 2>&1
  echo "[$(date)] ML DONE $p rc=$?"
}
run_one cp 32 & run_one rdrp 32 & run_one replicase 24 & run_one rep 24 &
wait
echo "[$(date)] ML ALL DONE"
