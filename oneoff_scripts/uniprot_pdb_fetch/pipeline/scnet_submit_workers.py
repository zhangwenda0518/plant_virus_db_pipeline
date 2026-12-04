# -*- coding: utf-8 -*-
"""worker 池提交：6 个常驻 worker（占 6 个提交名额），mkdir 原子锁领任务，跑完 365 条为止。"""
import paramiko

from scnet_probe import HOST, PORT, USER

H = "/public/home/fstrain047"
CASE = f"{H}/apprepo/alphafold/3-singularity_bw/case"
MODELS = f"{CASE}/models"
BATCH = f"{H}/af3_plantvirus/batch"
MMSEQS = f"{H}/af3_plantvirus/bin/mmseqs/bin/mmseqs"
PARTITION = "hx1hdnormal"
N_WORKERS = 6

SLURM = f"""#!/bin/bash
#SBATCH -J af3_worker
#SBATCH -N 1
#SBATCH --ntasks-per-node=1
#SBATCH -c 16
#SBATCH --gres=dcu:1
#SBATCH -t 3-00:00:00
#SBATCH -p {PARTITION}
#SBATCH --array=1-{N_WORKERS}
#SBATCH -o {BATCH}/worker_logs/%a.out
#SBATCH -e {BATCH}/worker_logs/%a.err

cd {CASE}
source ../scripts/env.sh
mkdir -p {BATCH}/locks {BATCH}/res_s1 {BATCH}/res_s2

IDX=0
DONE=0
while true; do
    IDX=$((IDX+1))
    if [ $IDX -gt 365 ]; then break; fi
    LOCK={BATCH}/locks/$IDX
    mkdir "$LOCK" 2>/dev/null || continue   # 别的 worker 已领走
    MOL=$(sed -n "${{IDX}}p" {BATCH}/msa_mols.txt)
    ACC=$(basename "$MOL" .json)
    if find {BATCH}/res_s2/$ACC -name '*model.cif' 2>/dev/null | grep -q .; then
        continue
    fi
    T0=$(date +%s)
    echo "[worker ${{SLURM_ARRAY_TASK_ID}}] task $IDX/365: $ACC"

    singularity exec $BIND_OPTS "$AF3_IMAGE" bash -c \
      "$CONTAINER_INIT && export XLA_CLIENT_MEM_FRACTION=0.95 && python run_alphafold.py \
        --json_path='$MOL' --model_dir='{MODELS}' --output_dir='{BATCH}/res_s1' \
        --run_data_pipeline=true --run_inference=false \
        --db_dir='$DB_DIRS' --use_mmseqs=true \
        --mmseqs_binary_path='{MMSEQS}' \
        --mmseqs_db_dir='$MMSEQS_DB_DIRS' \
        --mmseqs_n_cpu=16" \
      > "{BATCH}/res_s1/pipeline_${{ACC}}_s1.log" 2>&1
    RC1=$?
    if [ $RC1 -ne 0 ]; then echo "STAGE1_FAIL $ACC rc=$RC1"; continue; fi

    singularity exec $BIND_OPTS "$AF3_IMAGE" bash -c \
      "$CONTAINER_INIT && export XLA_CLIENT_MEM_FRACTION=0.95 && python run_alphafold.py \
        --json_path='{BATCH}/res_s1/${{ACC}}/${{ACC}}_data.json' --model_dir='{MODELS}' --output_dir='{BATCH}/res_s2' \
        --run_data_pipeline=false --run_inference=true \
        --flash_attention_implementation=cutlass" \
      > "{BATCH}/res_s2/pipeline_${{ACC}}_s2.log" 2>&1
    RC2=$?
    T=$(( $(date +%s) - T0 ))
    if [ $RC2 -eq 0 ]; then DONE=$((DONE+1)); echo "OK $ACC (${{T}}s)"; else echo "STAGE2_FAIL $ACC rc=$RC2"; fi
done
echo "worker ${{SLURM_ARRAY_TASK_ID}} exiting, folded $DONE"
"""

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(HOST, port=PORT, username=USER,
          key_filename=r"C:/Users/17711/.ssh/scnet_fstrain047", timeout=25)


def run(cmd, timeout=120):
    _, o, e = c.exec_command(cmd, timeout=timeout)
    return o.read().decode(errors="replace"), e.read().decode(errors="replace")


# 释放名额：杀掉验证数组里 pending 的部分，保留正在跑的 task1 做端到端对照
out, _ = run("scancel '888764_[2-6]' 2>/dev/null; echo cancelled-pending")
print(out.strip())
run(f"mkdir -p {BATCH}/worker_logs")
sftp = c.open_sftp()
with sftp.open(f"{BATCH}/workers6.slurm", "w") as f:
    f.write(SLURM)
out, err = run(f"sbatch {BATCH}/workers6.slurm; sleep 3; "
               f"squeue -u fstrain047 -h -o '%.12i %.12j %.8T %R' | head -8; "
               f"echo '--- total:' $(squeue -u fstrain047 -h | wc -l)")
print(out)
if err.strip():
    print("STDERR:", err[-300:])
c.close()
