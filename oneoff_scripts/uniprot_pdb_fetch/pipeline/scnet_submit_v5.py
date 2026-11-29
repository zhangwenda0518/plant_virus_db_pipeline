# -*- coding: utf-8 -*-
"""worker v5：v4 + JAX 编译缓存（AlphaFast 优化②），每条推理省重复编译时间。"""
import paramiko

from scnet_probe import HOST, PORT, USER

H = "/public/home/fstrain047"
CASE = f"{H}/apprepo/alphafold/3-singularity_bw/case"
MODELS = f"{CASE}/models"
B = f"{H}/af3_plantvirus/batch"
MMSEQS = f"{H}/af3_plantvirus/bin/mmseqs/bin/mmseqs"
PARTITION = "hx1hdnormal"
N_WORKERS = 6

SLURM = f"""#!/bin/bash
#SBATCH -J af3_w5
#SBATCH -N 1
#SBATCH --ntasks-per-node=1
#SBATCH -c 16
#SBATCH --gres=dcu:1
#SBATCH -t 3-00:00:00
#SBATCH -p {PARTITION}
#SBATCH --array=1-{N_WORKERS}
#SBATCH -o {B}/w5_logs/%a.out
#SBATCH -e {B}/w5_logs/%a.err

cd {CASE}
source ../scripts/env.sh
mkdir -p {B}/locks5 {B}/res_s1 {B}/res_s2 {B}/jax_cache

# AlphaFast 优化②：JAX/XLA 编译缓存持久化（跨任务复用 kernel 编译）
export JAX_COMPILATION_CACHE_DIR={B}/jax_cache
export JAX_PERSISTENT_CACHE_MIN_COMPILE_TIME_SECS=1.0
export JAX_PERSISTENT_CACHE_MIN_ENTRY_SIZE_BYTES=0

IDX=0
DONE=0
while true; do
    IDX=$((IDX+1))
    if [ $IDX -gt 365 ]; then break; fi
    LOCK={B}/locks5/$IDX
    mkdir "$LOCK" 2>/dev/null || continue
    MOL=$(sed -n "${{IDX}}p" {B}/mols_v2.txt)
    ACC=$(basename "$MOL" .json)
    if find {B}/res_s2/$ACC -name '*model.cif' 2>/dev/null | grep -q .; then
        continue
    fi
    T0=$(date +%s)
    echo "[w${{SLURM_ARRAY_TASK_ID}}] task $IDX/365: $ACC"

    DATA_JSON={B}/res_s1/$ACC/${{ACC}}_data.json
    if [ ! -f "$DATA_JSON" ]; then
        singularity exec $BIND_OPTS "$AF3_IMAGE" bash -c \
          "$CONTAINER_INIT && export XLA_CLIENT_MEM_FRACTION=0.95 && python run_alphafold.py \
            --json_path='$MOL' --model_dir='{MODELS}' --output_dir='{B}/res_s1' \
            --run_data_pipeline=true --run_inference=false \
            --db_dir='$DB_DIRS' --use_mmseqs=true \
            --mmseqs_binary_path='{MMSEQS}' \
            --mmseqs_db_dir='$MMSEQS_DB_DIRS' \
            --mmseqs_n_cpu=16" \
          > "{B}/res_s1/pipeline_${{ACC}}_s1.log" 2>&1
        RC1=$?
        if [ $RC1 -ne 0 ]; then echo "STAGE1_FAIL $ACC rc=$RC1"; continue; fi
        echo "STAGE1_OK $ACC"
    else
        echo "reuse MSA $ACC"
    fi

    singularity exec $BIND_OPTS "$AF3_IMAGE" bash -c \
      "$CONTAINER_INIT && export XLA_CLIENT_MEM_FRACTION=0.95 && export JAX_COMPILATION_CACHE_DIR={B}/jax_cache && python run_alphafold.py \
        --json_path='$DATA_JSON' --model_dir='{MODELS}' --output_dir='{B}/res_s2' \
        --run_data_pipeline=false --run_inference=true \
        --flash_attention_implementation=triton" \
      > "{B}/res_s2/pipeline_${{ACC}}_s2.log" 2>&1
    RC2=$?
    if [ $RC2 -ne 0 ] || ! find {B}/res_s2/$ACC -name '*model.cif' 2>/dev/null | grep -q .; then
        echo "triton failed (rc=$RC2), retry cutlass..."
        singularity exec $BIND_OPTS "$AF3_IMAGE" bash -c \
          "$CONTAINER_INIT && export XLA_CLIENT_MEM_FRACTION=0.95 && export JAX_COMPILATION_CACHE_DIR={B}/jax_cache && python run_alphafold.py \
            --json_path='$DATA_JSON' --model_dir='{MODELS}' --output_dir='{B}/res_s2' \
            --run_data_pipeline=false --run_inference=true \
            --flash_attention_implementation=cutlass" \
          > "{B}/res_s2/pipeline_${{ACC}}_s2b.log" 2>&1
        RC2=$?
    fi
    T=$(( $(date +%s) - T0 ))
    if [ $RC2 -eq 0 ] && find {B}/res_s2/$ACC -name '*model.cif' 2>/dev/null | grep -q .; then
        DONE=$((DONE+1)); echo "OK $ACC (${{T}}s)"
    else
        echo "STAGE2_FAIL $ACC rc=$RC2"
    fi
done
echo "worker ${{SLURM_ARRAY_TASK_ID}} exiting, folded $DONE"
"""

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(HOST, port=PORT, username=USER,
          key_filename=r"C:/Users/17711/.ssh/scnet_fstrain047", timeout=25)


def run(cmd, timeout=180):
    _, o, e = c.exec_command(cmd, timeout=timeout)
    return o.read().decode(errors="replace"), e.read().decode(errors="replace")


run(f"scancel 889334 2>/dev/null; rm -rf {B}/locks5; mkdir -p {B}/w5_logs; echo cleaned")
sftp = c.open_sftp()
with sftp.open(f"{B}/workers_v5.slurm", "w") as f:
    f.write(SLURM)
out, err = run(f"sbatch {B}/workers_v5.slurm; sleep 4; squeue -u fstrain047 -h -o '%.12i %.10j %.8T %R' | head -4")
print(out.strip(), err.strip()[:150])
c.close()
