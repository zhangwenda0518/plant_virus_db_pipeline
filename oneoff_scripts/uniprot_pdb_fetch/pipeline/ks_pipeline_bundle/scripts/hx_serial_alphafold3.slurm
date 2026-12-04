#!/bin/bash
#SBATCH -J alphafold3
#SBATCH -N 1
#SBATCH --ntasks-per-node=1
#SBATCH -c 16
#SBATCH --gres=dcu:1
#SBATCH -t 3-00:00:00
#SBATCH -p hx1hdnormal

# ================= 用户配置区 =================
# 运行模式: 0=全流程, 1=仅搜索(MSA), 2=仅推理
RUN_MODE=2

# 搜索阶段CPU核数，可选(4, 8, 16, 32)
CPU_NUMBER=16

# 输入目录 (输入文件json 名请与json文件内复合物名称保持一致, 例如: example_input.json；json内 "name": "example_input")
INPUT_PATH="./example_s1_outputs"

# 模型目录 (存放 .bin 模型参数)
MODEL_PATH="./models"

# 输出目录
OUTPUT_PATH="./s2_output"
# ============================================

#source /work/home/accs_1103/apprepo/alphafold/3-singularity_bw/scripts/env.sh
source /public/home/fstrain047/apprepo/alphafold/3-singularity_bw/scripts/env.sh

# 一键运行 pipeline
# 参数顺序: 输入目录 输出目录 模型目录 运行模式
serial_run_af3_pipeline "$INPUT_PATH" "$OUTPUT_PATH" "$MODEL_PATH" "$RUN_MODE" "$CPU_NUMBER"
if [ "$?" -eq 0  ];then
    echo "All jobs finished."
fi
