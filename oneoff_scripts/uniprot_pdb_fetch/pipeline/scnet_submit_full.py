# -*- coding: utf-8 -*-
"""提交全流程(mode=0)数组作业：每任务 dcu:1（分区 QOS 强制），MSA+推理一气呵成。
先用 array=1-6 验证，加参数 full 跑全量 365。"""
import sys

import paramiko

from scnet_probe import HOST, PORT, USER

KEY = r"C:/Users/17711/.ssh/scnet_fstrain047"
H = "/public/home/fstrain047"
CASE = f"{H}/apprepo/alphafold/3-singularity_bw/case"
MODELS = f"{CASE}/models"
BATCH = f"{H}/af3_plantvirus/batch"
PARTITION = "hx1hdnormal"


def slurm(count):
    return f"""#!/bin/bash
#SBATCH -J af3_full
#SBATCH -N 1
#SBATCH --ntasks-per-node=1
#SBATCH -c 16
#SBATCH --gres=dcu:1
#SBATCH -t 3-00:00:00
#SBATCH -p {PARTITION}
#SBATCH --array=1-{count}
#SBATCH -o {BATCH}/full_logs/%a.out
#SBATCH -e {BATCH}/full_logs/%a.err

cd {CASE}
source ../scripts/env.sh
MOL=$(sed -n "${{SLURM_ARRAY_TASK_ID}}p" {BATCH}/msa_mols.txt)
echo "task ${{SLURM_ARRAY_TASK_ID}}/{count}: $MOL"
serial_run_af3_pipeline "$MOL" "{BATCH}/out" "{MODELS}" 0 16
echo "PIPELINE_EXIT=$?"
exit 0
"""


def main():
    count = 365 if (len(sys.argv) > 1 and sys.argv[1] == "full") else 6
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, port=PORT, username=USER, key_filename=KEY, timeout=25)
    sftp = c.open_sftp()
    _, o, e = c.exec_command(f"mkdir -p {BATCH}/full_logs {BATCH}/out", timeout=30)
    o.channel.recv_exit_status()
    with sftp.open(f"{BATCH}/full{count}.slurm", "w") as f:
        f.write(slurm(count))
    _, o, e = c.exec_command(f"sbatch {BATCH}/full{count}.slurm; sleep 3; "
                             f"squeue -u fstrain047 -h -o '%.10i %.14j %.8T %R' | head -12", timeout=60)
    print(o.read().decode(errors="replace"))
    err = e.read().decode(errors="replace").strip()
    if err:
        print("STDERR:", err[-400:])
    c.close()


if __name__ == "__main__":
    main()
