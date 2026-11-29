#!/bin/bash
# 4 卡并行推理 worker：每卡领 premsa_json 任务，xla 推理，断点续跑
export PATH=/opt/conda/bin:/usr/local/cuda/bin:$PATH
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:$LD_LIBRARY_PATH
export LIBCIFPP_DATA_DIR=/root/pv/fc/libcifpp/rsrc
export JAX_COMPILATION_CACHE_DIR=/root/pv/jax_cache
G=$1
mkdir -p /root/pv/ks_results /root/pv/locks_inf /root/pv/jax_cache /root/pv/w5_logs
AF3SRC=/root/private_data/apprepo/model/20261006171803/alphafold3/alphafold3
cd $AF3SRC
DONE=0
while true; do
  NEXT=""
  for j in /root/pv/premsa_json/*.json; do
    acc=$(basename $j .json)
    [ -f /root/pv/ks_results/$acc/${acc}_model.cif ] && continue
    LOCK=/root/pv/locks_inf/$acc
    mkdir "$LOCK" 2>/dev/null || continue
    NEXT=$j
    ACC=$acc
    break
  done
  [ -z "$NEXT" ] && break
  T0=$(date +%s)
  CUDA_VISIBLE_DEVICES=$G PYTHONPATH=$AF3SRC/src python run_alphafold.py \
    --json_path=$NEXT --model_dir=/root/pv/models --output_dir=/root/pv/ks_results \
    --run_data_pipeline=false --run_inference=true \
    --flash_attention_implementation=xla > /root/pv/w5_logs/inf_${ACC}.log 2>&1
  RC=$?
  T=$(( $(date +%s)-T0 ))
  if [ $RC -eq 0 ] && [ -f /root/pv/ks_results/$ACC/${ACC}_model.cif ]; then
    DONE=$((DONE+1)); echo "OK $ACC (${T}s) card$G"
  else
    echo "FAIL $ACC rc=$RC"; rm -rf /root/pv/locks_inf/$ACC
  fi
done
echo "worker card$G exiting, folded $DONE"
