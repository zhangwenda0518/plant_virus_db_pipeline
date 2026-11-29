#!/bin/bash
# DCU 异构卡 4 卡并行推理 worker：每卡领 premsa_json3 任务，顺序推理，跳已有 cif
export PATH=/opt/conda/bin:$PATH
export LD_LIBRARY_PATH=/opt/dtk/lib:/opt/hyhal/lib:$LD_LIBRARY_PATH
source /opt/dtk/bin/env 2>/dev/null || source /opt/dtk/env.sh 2>/dev/null
export JAX_COMPILATION_CACHE_DIR=/root/pv/jax_cache
G=$1
SHARD=$2
AF3SRC=/root/private_data/apprepo/model/20261006171803/alphafold3/alphafold3
cd $AF3SRC
mkdir -p /root/pv/ks_results /root/pv/shard_logs /root/pv/jax_cache

ls /root/pv/premsa_json3/*.json | sort > /root/pv/shard_all.txt
TOTAL=$(wc -l < /root/pv/shard_all.txt)
CHUNK=$(( (TOTAL + 3) / 4 ))
START=$(( SHARD * CHUNK + 1 ))
END=$(( START + CHUNK - 1 ))
[ $END -gt $TOTAL ] && END=$TOTAL
echo "[card$G shard$SHARD] tasks $START-$END / $TOTAL"

N=0
DONE=0
FAIL=0
for i in $(seq $START $END); do
  J=$(sed -n "${i}p" /root/pv/shard_all.txt)
  ACC=$(basename $J .json)
  [ -f /root/pv/ks_results/$ACC/${ACC}_model.cif ] && { DONE=$((DONE+1)); continue; }
  T0=$(date +%s)
  CUDA_VISIBLE_DEVICES=$G PYTHONPATH=$AF3SRC/src python run_alphafold.py \
    --json_path=$J --model_dir=/root/pv/models --output_dir=/root/pv/ks_results \
    --run_data_pipeline=false --run_inference=true \
    --flash_attention_implementation=xla > /root/pv/shard_logs/${ACC}.log 2>&1
  RC=$?
  T=$(( $(date +%s)-T0 ))
  if [ $RC -eq 0 ] && [ -f /root/pv/ks_results/$ACC/${ACC}_model.cif ]; then
    DONE=$((DONE+1)); echo "OK $ACC (${T}s) card$G"
  else
    FAIL=$((FAIL+1)); echo "FAIL $ACC rc=$RC (${T}s) card$G"
  fi
  N=$((N+1))
  [ $((N % 25)) -eq 0 ] && echo "[card$G shard$SHARD progress] done=$DONE fail=$FAIL at=$i/$CHUNK"
done
echo "[card$G shard$SHARD] FINISHED done=$DONE fail=$FAIL"
