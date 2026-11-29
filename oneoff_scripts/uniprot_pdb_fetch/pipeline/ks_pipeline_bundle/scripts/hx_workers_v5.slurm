#!/bin/bash
#SBATCH -J af3_w5
#SBATCH -N 1
#SBATCH --ntasks-per-node=1
#SBATCH -c 16
#SBATCH --gres=dcu:1
#SBATCH -t 3-00:00:00
#SBATCH -p hx1hdnormal
#SBATCH --array=1-6
#SBATCH -o /public/home/fstrain047/af3_plantvirus/batch/w5_logs/%a.out
#SBATCH -e /public/home/fstrain047/af3_plantvirus/batch/w5_logs/%a.err

cd /public/home/fstrain047/apprepo/alphafold/3-singularity_bw/case
source ../scripts/env.sh
mkdir -p /public/home/fstrain047/af3_plantvirus/batch/locks5 /public/home/fstrain047/af3_plantvirus/batch/res_s1 /public/home/fstrain047/af3_plantvirus/batch/res_s2 /public/home/fstrain047/af3_plantvirus/batch/jax_cache

# AlphaFast 优化②：JAX/XLA 编译缓存持久化（跨任务复用 kernel 编译）
export JAX_COMPILATION_CACHE_DIR=/public/home/fstrain047/af3_plantvirus/batch/jax_cache
export JAX_PERSISTENT_CACHE_MIN_COMPILE_TIME_SECS=1.0
export JAX_PERSISTENT_CACHE_MIN_ENTRY_SIZE_BYTES=0

IDX=0
DONE=0
while true; do
    IDX=$((IDX+1))
    if [ $IDX -gt 365 ]; then break; fi
    LOCK=/public/home/fstrain047/af3_plantvirus/batch/locks5/$IDX
    mkdir "$LOCK" 2>/dev/null || continue
    MOL=$(sed -n "${IDX}p" /public/home/fstrain047/af3_plantvirus/batch/mols_v2.txt)
    ACC=$(basename "$MOL" .json)
    if find /public/home/fstrain047/af3_plantvirus/batch/res_s2/$ACC -name '*model.cif' 2>/dev/null | grep -q .; then
        continue
    fi
    T0=$(date +%s)
    echo "[w${SLURM_ARRAY_TASK_ID}] task $IDX/365: $ACC"

    DATA_JSON=/public/home/fstrain047/af3_plantvirus/batch/res_s1/$ACC/${ACC}_data.json
    if [ ! -f "$DATA_JSON" ]; then
        singularity exec $BIND_OPTS "$AF3_IMAGE" bash -c           "$CONTAINER_INIT && export XLA_CLIENT_MEM_FRACTION=0.95 && python run_alphafold.py             --json_path='$MOL' --model_dir='/public/home/fstrain047/apprepo/alphafold/3-singularity_bw/case/models' --output_dir='/public/home/fstrain047/af3_plantvirus/batch/res_s1'             --run_data_pipeline=true --run_inference=false             --db_dir='$DB_DIRS' --use_mmseqs=true             --mmseqs_binary_path='/public/home/fstrain047/af3_plantvirus/bin/mmseqs/bin/mmseqs'             --mmseqs_db_dir='$MMSEQS_DB_DIRS'             --mmseqs_n_cpu=16"           > "/public/home/fstrain047/af3_plantvirus/batch/res_s1/pipeline_${ACC}_s1.log" 2>&1
        RC1=$?
        if [ $RC1 -ne 0 ]; then echo "STAGE1_FAIL $ACC rc=$RC1"; continue; fi
        echo "STAGE1_OK $ACC"
    else
        echo "reuse MSA $ACC"
    fi

    singularity exec $BIND_OPTS "$AF3_IMAGE" bash -c       "$CONTAINER_INIT && export XLA_CLIENT_MEM_FRACTION=0.95 && export JAX_COMPILATION_CACHE_DIR=/public/home/fstrain047/af3_plantvirus/batch/jax_cache && python run_alphafold.py         --json_path='$DATA_JSON' --model_dir='/public/home/fstrain047/apprepo/alphafold/3-singularity_bw/case/models' --output_dir='/public/home/fstrain047/af3_plantvirus/batch/res_s2'         --run_data_pipeline=false --run_inference=true         --flash_attention_implementation=triton"       > "/public/home/fstrain047/af3_plantvirus/batch/res_s2/pipeline_${ACC}_s2.log" 2>&1
    RC2=$?
    if [ $RC2 -ne 0 ] || ! find /public/home/fstrain047/af3_plantvirus/batch/res_s2/$ACC -name '*model.cif' 2>/dev/null | grep -q .; then
        echo "triton failed (rc=$RC2), retry cutlass..."
        singularity exec $BIND_OPTS "$AF3_IMAGE" bash -c           "$CONTAINER_INIT && export XLA_CLIENT_MEM_FRACTION=0.95 && export JAX_COMPILATION_CACHE_DIR=/public/home/fstrain047/af3_plantvirus/batch/jax_cache && python run_alphafold.py             --json_path='$DATA_JSON' --model_dir='/public/home/fstrain047/apprepo/alphafold/3-singularity_bw/case/models' --output_dir='/public/home/fstrain047/af3_plantvirus/batch/res_s2'             --run_data_pipeline=false --run_inference=true             --flash_attention_implementation=cutlass"           > "/public/home/fstrain047/af3_plantvirus/batch/res_s2/pipeline_${ACC}_s2b.log" 2>&1
        RC2=$?
    fi
    T=$(( $(date +%s) - T0 ))
    if [ $RC2 -eq 0 ] && find /public/home/fstrain047/af3_plantvirus/batch/res_s2/$ACC -name '*model.cif' 2>/dev/null | grep -q .; then
        DONE=$((DONE+1)); echo "OK $ACC (${T}s)"
    else
        echo "STAGE2_FAIL $ACC rc=$RC2"
    fi
done
echo "worker ${SLURM_ARRAY_TASK_ID} exiting, folded $DONE"
