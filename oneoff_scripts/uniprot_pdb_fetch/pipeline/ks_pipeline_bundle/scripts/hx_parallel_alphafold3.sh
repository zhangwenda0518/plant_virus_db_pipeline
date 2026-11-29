#!/bin/bash
# ===============================================================
# AlphaFold3 批量推理
# ===============================================================
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# ================= 用户配置区 =================
RUN_MODE=1 # 1=仅搜索(MSA), 2=仅推理
CPU_NUMBER=16 # 搜索阶段CPU核数 (4, 8, 16, 32)
INPUT_PATH="./inputs"
MODEL_PATH="./models"
OUTPUT_PATH="./s11_outputs"
FlashAttentionImplementation="triton" # 推理阶段推理模式，可选(xla,cudnn,triton,cutlass)
# ==============================================

source "../scripts/env.sh" # 加载环境配置（包含 FlashAttention 自动检测）

# 获取可用分区
av_partitions=($(whichpartition | awk 'NR>1 {print $1}'))

# 通用处理函数
process_stage() {
    local stage_mode=$1    # 1 for MSA, 2 for Inference
    local stage=$2
    local partition_key=$3 # 分区关键词 (hcnormal for MSA, hdnormal for Infer)
    local cpu_cores=$4
    local gpu_req=$5       # GPU 请求参数 (空或 --gres=dcu:1)

    # 1. 环境准备与分区选择
    local partition=""
    for tmp_partition in "${av_partitions[@]}"; do
        if [[ "$tmp_partition" == *"$partition_key"* ]]; then
            partition="${tmp_partition%%$partition_key*}$partition_key"
            break
        fi
    done
    
    if [ -z "$partition" ]; then
        echo "Error: 未找到包含 '$partition_key' 的可用分区。"
        return 1
    fi

    # 2. 目录与文件列表准备
    local log_dir="${OUTPUT_PATH}/${stage}_slurm_logs"
    mkdir -p "$log_dir" "${stage}_slurm_scripts"
    
    local mols_file="$log_dir/${stage}_mols.txt"
    find "$INPUT_PATH" -name '*.json' | sort > "$mols_file"
    
    local mol_count=$(wc -l < "$mols_file")
    if [ "$mol_count" -eq 0 ]; then
        echo "警告: 在 $INPUT_PATH 下未找到 JSON 文件，跳过 $stage。"
        return 0
    fi

    # 3. 生成映射文件
    cat -n "$mols_file" | sed 's/^[[:space:]]*//;s/[[:space:]]/ -> /' > "${stage}_slurm_scripts/${stage}.map"

    # 4. 生成 SLURM 脚本
    local slurm_file="${stage}_slurm_scripts/${stage}.slurm"
    cat > "$slurm_file" <<EOF
#!/bin/bash
#SBATCH -J af3_${stage}
#SBATCH -N 1
#SBATCH -c $cpu_cores
$gpu_req
#SBATCH -p $partition
#SBATCH --array=1-$mol_count
#SBATCH -o $log_dir/%a.out
#SBATCH -e $log_dir/%a.err

source "../scripts/env.sh"

# 定位输入文件
MOL_JSON_PATH=\$(sed -n "\${SLURM_ARRAY_TASK_ID}p" "$mols_file")
CASE_OUTPUT_DIR="${OUTPUT_PATH}/${stage}"
mkdir -p "\$CASE_OUTPUT_DIR"

echo "=========================================================="
echo "处理任务: \$MOL_JSON_PATH"
echo "模式: $stage"
echo "=========================================================="

# 执行核心任务
parallel_run_af3_pipeline "\$MOL_JSON_PATH" "\$CASE_OUTPUT_DIR" "$MODEL_PATH" "$stage_mode" "$CPU_NUMBER" "$FlashAttentionImplementation"

RET=\$?


if [ "$stage_mode" -eq 1 ]; then
    FILENAME=\$(basename "\$MOL_JSON_PATH" .json)
elif [ "$stage_mode" -eq 2 ]; then
    temp=\$(basename "\$MOL_JSON_PATH")
    FILENAME=\${temp%_data.json}
fi

# 结果检查
if [ \$RET -eq 0 ]; then
    if [ "$stage_mode" -eq 1 ] && [ -f "\$CASE_OUTPUT_DIR/\$FILENAME/\${FILENAME}_data.json" ]; then
        echo "MSA 任务完成时间: \$(date)"
    elif [ "$stage_mode" -eq 2 ] && [ -f "\$CASE_OUTPUT_DIR/\$FILENAME/\${FILENAME}_ranking_scores.csv" ]; then
        echo "推理任务完成时间: \$(date)"
    else
        echo "任务输出文件缺失，请检查日志。"
        exit 1
    fi
else
    echo "任务执行异常，返回码: \$RET"
    exit 1
fi
EOF

    chmod +x "$slurm_file"
    sbatch "$slurm_file"
    echo "已提交作业数组: $stage (任务数: $mol_count)"
}

# --- 执行流程 ---
case $RUN_MODE in
    1)
        echo "启动 Stage 1: 仅搜索 (MSA)"
        process_stage 1 "msa" "hcnormal" 32 ""
        ;;
    2)
        echo "启动 Stage 2: 仅推理"
        process_stage 2 "infer" "hdnormal" 8 "#SBATCH --gres=dcu:1"
        ;;
    0)
        echo "并行方式暂时不支持全流程模式: 请直接使用 1 或 2 分步运行"
        exit 1
        ;;
    *)
        echo "错误: 未知的 RUN_MODE: $RUN_MODE"
        exit 1
        ;;
esac