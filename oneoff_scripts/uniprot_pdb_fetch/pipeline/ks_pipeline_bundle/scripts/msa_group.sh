#!/bin/bash
# $1 = 组号, $2 = CUDA_VISIBLE_DEVICES, 其后为库名列表
G=$1; export CUDA_VISIBLE_DEVICES=$2; shift 2
export PATH=/opt/conda/bin:$PATH
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:$LD_LIBRARY_PATH
MM=/root/pv/mmseqs/bin/mmseqs
cd /root/pv
mkdir -p msa_out
for lib in "$@"; do
  [ -f msa_out/msa_$lib.a3m.done ] && { echo "[$(date +%H:%M)] G$G skip $lib"; continue; }
  echo "[$(date +%H:%M)] G$G search $lib"
  $MM search qdb11k /root/pv/dbs/$lib res_$lib$G /root/pv/tmp_${lib}_$G --gpu 1 --threads 32 2>&1 | tail -1
  echo "[$(date +%H:%M)] G$G result2msa $lib"
  $MM result2msa qdb11k /root/pv/dbs/$lib res_$lib$G msa_$lib$G --msa-format-mode 5 --filter-msa 1 --filter-min-enable 1000 --diff 3000 --qid 0.0,0.2,0.4,0.6,0.8,1.0 --qsc 0 --max-seq-id 0.95 --threads 32 2>&1 | tail -1
  $MM result2flat qdb11k /root/pv/dbs/$lib msa_$lib$G msa_out/msa_$lib.a3m
  touch msa_out/msa_$lib.a3m.done
  echo "[$(date +%H:%M)] G$G $lib DONE"
done
echo "G$G-ALL-DONE"
