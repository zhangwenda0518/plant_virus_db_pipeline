#!/bin/bash

# =================================================================
# 1. 基础环境与路径配置
# =================================================================
SCRIPT_DIR=$(cd $(dirname "${BASH_SOURCE[0]}") >/dev/null && pwd)
export AF3_ROOT=$(cd "${SCRIPT_DIR}/.." && pwd)
# 加载 Singularity
module load apps/apptainer/1.2.4

# 镜像路径
export AF3_IMAGE="${AF3_ROOT}/app/ai4s-af3_dtk25042.sif"

# 数据库路径 (Stage 1 / MSA 专用)
#export DB_DIRS="/public/alphafold/alphafold3/database"
export DB_DIRS="/public/SothisAI/sharingCenter/data/alphafold3/database"
export MMSEQS_DB_DIRS="/public/SothisAI/sharingCenter/data/easyscience/mmseqsDB"
export BFD_PATH="/public/SothisAI/sharingCenter/data/easyscience/jackhmmer_split/bfd-first_non_consensus_sequences.fasta@64"
export MGY_PATH="/public/SothisAI/sharingCenter/data/easyscience/jackhmmer_split/mgy_clusters_2022_05.fa@512"
export UNIPROT_PATH="/public/SothisAI/sharingCenter/data/easyscience/jackhmmer_split/uniprot_cluster_annot_2021_04.fa@256"
export UNIREF90_PATH="/public/SothisAI/sharingCenter/data/easyscience/jackhmmer_split/uniref90_2022_05.fa@128"

# [cite_start]容器内环境初始化命令 [cite: 1]
CONTAINER_INIT="source /opt/dtk/env.sh && source /opt/dtk/.hyhal/hydm/hydmi_env.sh && source /opt/dtk/cuda/env.sh"

# 挂载路径: 包含系统库、公共数据和 AF3_ROOT (确保能访问 case 目录)
if [ -d "/opt/hyhal/lib" ]; then
    BIND_OPTS="-B /opt/hyhal/lib,/public,${AF3_ROOT}"
else
    BIND_OPTS="-B /public,${AF3_ROOT}"
fi
# =================================================================
# 2. 核心运行函数
# =================================================================
# 用法: serial_run_af3_pipeline "输入目录" "输出目录" "模型目录" "运行模式(0/1/2)"
SPLIT_DB_ARGS=""
serial_run_af3_pipeline() {
    local INPUT_DIR="$1"
    local OUTPUT_DIR="$2"
    local MODEL_DIR="$3"
    local MODE="$4"  # 0=全流程, 1=仅Data, 2=仅Infer
    local CPU_NUMBER="$5" #搜索阶段CPU核数

    # 检查目录是否存在
    if [ ! -d "$INPUT_DIR" ]; then echo "Error: Input dir $INPUT_DIR not found"; return 1; fi
	
	# 获取分区名称，如果是西安、乌镇或昆山，推理阶段FlashAttentionImplementation赋值为xla
    default_partition=$(sinfo -h -o "%P" | grep '\*' | sed 's/\*//')
    if [ -z "$default_partition" ]; then
        default_partition=$(sinfo -h -o "%P" | head -n 1)
    fi

    if echo "$default_partition" | grep -qE "(xa|wz|ks)"; then
        FlashAttentionImplementation="xla"
    else
        FlashAttentionImplementation="triton"
    fi
    #数据库分片代码
    SPLIT_DB_ARGS="--small_bfd_database_path='${BFD_PATH}' \
            --small_bfd_z_value=65928866 \
            --mgnify_database_path='${MGY_PATH}' \
            --mgnify_z_value=623796864 \
            --uniprot_cluster_annot_database_path='${UNIPROT_PATH}' \
            --uniprot_cluster_annot_z_value=225619586 \
            --uniref90_database_path='${UNIREF90_PATH}' \
            --uniref90_z_value=153742194"
    
    # 根据CPU核数配置对应数值
    if [ "$CPU_NUMBER" -eq 4 ]; then
        JACKHMMER_N_CPU="1"
        JACKHMMER_MAX_SHARDS="1"
        NHMMER_N_CPU="1"
        NHMMER_MAX_SHARDS="1"
    elif [ "$CPU_NUMBER" -eq 8 ]; then
        JACKHMMER_N_CPU="2"
        JACKHMMER_MAX_SHARDS="1"
        NHMMER_N_CPU="2"
        NHMMER_MAX_SHARDS="1"
    elif [ "$CPU_NUMBER" -eq 16 ]; then
        JACKHMMER_N_CPU="2"
        JACKHMMER_MAX_SHARDS="2"
        NHMMER_N_CPU="2"
        NHMMER_MAX_SHARDS="2"
    elif [ "$CPU_NUMBER" -eq 32 ]; then
        JACKHMMER_N_CPU="2"
        JACKHMMER_MAX_SHARDS="4"
        NHMMER_N_CPU="2"
        NHMMER_MAX_SHARDS="4"
    else
        # 非法输入提示，建议将错误信息输出到标准错误流 >&2
        echo "Error: Invalid CPU number ($CPU_NUMBER). Only 4, 8, 16, and 32 are supported."
        exit 1
    fi

    # 遍历 JSON 文件
    find "${INPUT_DIR}" -type f -name "*.json" -print0 | while IFS= read -r -d '' FILE; do
        FILENAME=$(basename "$FILE" .json)
        echo "=================================================="
        echo "Processing: $FILENAME | Mode: $MODE"
        echo "=================================================="

        # --- 准备 Stage 1 命令 (Data Pipeline) ---
        # 对应原始脚本 time.bw.msa.split.8.triton.sh
        CMD_STAGE1="python run_alphafold.py \
            --json_path='${FILE}' \
            --model_dir='${MODEL_DIR}' \
            --output_dir='${OUTPUT_DIR}' \
            --run_data_pipeline=true \
            --run_inference=false \
            --db_dir='${DB_DIRS}' \
            --use_mmseqs=false \
            --use_mmseqs_gpu=false \
            ${SPLIT_DB_ARGS} \
            --jackhmmer_n_cpu='${JACKHMMER_N_CPU}' \
            --jackhmmer_max_parallel_shards='${JACKHMMER_MAX_SHARDS}' \
            --nhmmer_n_cpu='${NHMMER_N_CPU}' \
            --nhmmer_max_parallel_shards='${NHMMER_MAX_SHARDS}'"

        # --- 准备 Stage 2 命令 (Inference) ---
        # 对应原始脚本 time.bw.infer.triton.sh
        CMD_STAGE2="python run_alphafold.py \
            --json_path='${FILE}' \
            --model_dir='${MODEL_DIR}' \
            --output_dir='${OUTPUT_DIR}' \
            --run_data_pipeline=false \
            --run_inference=true \
            --flash_attention_implementation=$FlashAttentionImplementation"

        CMD_STAGE01="python run_alphafold.py \
            --json_path='${FILE}' \
            --model_dir='${MODEL_DIR}' \
            --output_dir='${OUTPUT_DIR}_s1' \
            --run_data_pipeline=true \
            --run_inference=false \
            --flash_attention_implementation=xla \
            --db_dir='${DB_DIRS}' \
            --mmseqs_db_dir='${MMSEQS_DB_DIRS}' \
            --use_mmseqs=false \
            --use_mmseqs_gpu=false \
            ${SPLIT_DB_ARGS} \
            --jackhmmer_n_cpu='${JACKHMMER_N_CPU}' \
            --jackhmmer_max_parallel_shards='${JACKHMMER_MAX_SHARDS}' \
            --nhmmer_n_cpu='${NHMMER_N_CPU}' \
            --nhmmer_max_parallel_shards='${NHMMER_MAX_SHARDS}'"

         CMD_STAGE02="python run_alphafold.py \
            --json_path='${OUTPUT_DIR}_s1'/${FILENAME}/${FILENAME}_data.json  \
            --model_dir='${MODEL_DIR}' \
            --output_dir='${OUTPUT_DIR}_s2' \
            --run_data_pipeline=false \
            --run_inference=true \
            --flash_attention_implementation=$FlashAttentionImplementation"



        # --- 执行逻辑 ---
        # 显存控制和设备绑定
        EXPORT_VARS="export XLA_CLIENT_MEM_FRACTION=0.95"

        # 运行 Stage 1
        if [ "$MODE" -eq 1 ] ; then
            mkdir -p "${OUTPUT_DIR}"
            echo "--> Running Stage 1 (MSA)..."
            singularity exec ${BIND_OPTS} "${AF3_IMAGE}" bash -c \
                "${CONTAINER_INIT} && ${EXPORT_VARS} && { time ${CMD_STAGE1} > '${OUTPUT_DIR}/pipeline_${FILENAME}_s1.log' 2>&1 ; } 2>> '${OUTPUT_DIR}/time_${FILENAME}_s1.log'"
        fi

        # 运行 Stage 2
        if [ "$MODE" -eq 2 ] ; then
            mkdir -p "${OUTPUT_DIR}"
            echo "--> Running Stage 2 (Inference)..."
            singularity exec ${BIND_OPTS} "${AF3_IMAGE}" bash -c \
                "${CONTAINER_INIT} && ${EXPORT_VARS} && { time ${CMD_STAGE2} > '${OUTPUT_DIR}/pipeline_${FILENAME}_s2.log' 2>&1 ; } 2>> '${OUTPUT_DIR}/time_${FILENAME}_s2.log'"
        fi

        # 运行 Stage 0
        if [ "$MODE" -eq 0 ]; then
            mkdir -p "${OUTPUT_DIR}_s1" "${OUTPUT_DIR}_s2"
            echo "--> Running Stage 1 (MSA)..."
            singularity exec ${BIND_OPTS} "${AF3_IMAGE}" bash -c \
                "${CONTAINER_INIT} && ${EXPORT_VARS} && { time ${CMD_STAGE01} > '${OUTPUT_DIR}_s1/pipeline_${FILENAME}_s1.log' 2>&1 ; } 2>> '${OUTPUT_DIR}_s1/time_${FILENAME}_s1.log'"

            echo "--> Running Stage 2 (Inference)..."
            singularity exec ${BIND_OPTS} "${AF3_IMAGE}" bash -c \
                "${CONTAINER_INIT} && ${EXPORT_VARS} && { time ${CMD_STAGE02} > '${OUTPUT_DIR}_s2/pipeline_${FILENAME}_s2.log' 2>&1 ; } 2>> '${OUTPUT_DIR}_s2/time_${FILENAME}_s2.log'"
        fi
    done
}

parallel_run_af3_pipeline() {
    local INPUT_JSON="$1"   # 直接接收生成的临时 JSON 路径
    local OUTPUT_DIR="$2"
    local MODEL_DIR="$3"
    local MODE="$4"  # 0=全流程, 1=仅Data, 2=仅Infer
    local CPU_NUMBER="$5" #搜索阶段CPU核数
    local FlashAttentionImplementation="$6" # 推理阶段推理模式选择

    # 根据CPU核数配置对应数值
    if [ "$CPU_NUMBER" -eq 4 ]; then
        JACKHMMER_N_CPU="1"
        JACKHMMER_MAX_SHARDS="1"
        NHMMER_N_CPU="1"
        NHMMER_MAX_SHARDS="1"
    elif [ "$CPU_NUMBER" -eq 8 ]; then
        JACKHMMER_N_CPU="2"
        JACKHMMER_MAX_SHARDS="1"
        NHMMER_N_CPU="2"
        NHMMER_MAX_SHARDS="1"
    elif [ "$CPU_NUMBER" -eq 16 ]; then
        JACKHMMER_N_CPU="4"
        JACKHMMER_MAX_SHARDS="1"
        NHMMER_N_CPU="4"
        NHMMER_MAX_SHARDS="1"
    elif [ "$CPU_NUMBER" -eq 32 ]; then
        JACKHMMER_N_CPU="8"
        JACKHMMER_MAX_SHARDS="1"
        NHMMER_N_CPU="8"
        NHMMER_MAX_SHARDS="1"
    else
        # 非法输入提示，建议将错误信息输出到标准错误流 >&2
        echo "Error: Invalid CPU number ($CPU_NUMBER). Only 4, 8, 16, and 32 are supported."
        exit 1
    fi
    
    # 获取文件名（不含路径和后缀）用于日志
    FILENAME=$(basename "$INPUT_JSON" .json)
    #FILENAME=$(basename "$INPUT_JSON" *.json)
    # --- 准备 Stage 1 命令 (Data Pipeline) ---
    CMD_STAGE1="python run_alphafold.py \
            --json_path='${INPUT_JSON}' \
            --model_dir='${MODEL_DIR}' \
            --output_dir='${OUTPUT_DIR}' \
            --run_data_pipeline=true \
            --run_inference=false \
            --db_dir='${DB_DIRS}' \
            --use_mmseqs=false \
            --use_mmseqs_gpu=false \
            ${SPLIT_DB_ARGS} \
            --jackhmmer_n_cpu='${JACKHMMER_N_CPU}' \
            --jackhmmer_max_parallel_shards='${JACKHMMER_MAX_SHARDS}' \
            --nhmmer_n_cpu='${NHMMER_N_CPU}' \
            --nhmmer_max_parallel_shards='${NHMMER_MAX_SHARDS}'"

    # --- 准备推理命令 (仅 Stage 2) ---
    CMD_STAGE2="python run_alphafold.py \
        --json_path='${INPUT_JSON}' \
        --model_dir='${MODEL_DIR}' \
        --output_dir='${OUTPUT_DIR}' \
        --run_data_pipeline=false \
        --run_inference=true \
        --flash_attention_implementation=$FlashAttentionImplementation"

    EXPORT_VARS="export XLA_CLIENT_MEM_FRACTION=0.95 && \
        export TRITON_ENABLE_GLOBAL_TO_LOCAL=1 && \
        export TRITON_USE_MAKE_BLOCK_PTR=1 && \
        export TRITON_DEFAULT_ENABLE_NUM_VGPRS512=1 && \
        export FA_SO_PATH=/opt/ && \
        export HIP_VISIBLE_DEVICES=0"

    mkdir -p "${OUTPUT_DIR}"
    echo "--> Running Inference for ${FILENAME}..."

    # --- 执行逻辑 ---
    # 显存控制和设备绑定
    EXPORT_VARS="export XLA_CLIENT_MEM_FRACTION=0.95"

    # 运行 Stage 1
    if [ "$MODE" -eq 1 ] ; then
        mkdir -p "${OUTPUT_DIR}"
        echo "--> Running Stage 1 (MSA)..."
        singularity exec ${BIND_OPTS} "${AF3_IMAGE}" bash -c \
            "${CONTAINER_INIT} && ${EXPORT_VARS} && { time ${CMD_STAGE1} > '${OUTPUT_DIR}/pipeline_${FILENAME}_s1.log' 2>&1 ; } 2>> '${OUTPUT_DIR}/time_${FILENAME}_s1.log'"
    fi

    # 运行 Stage 2
    if [ "$MODE" -eq 2 ] ; then
        mkdir -p "${OUTPUT_DIR}"
        echo "--> Running Stage 2 (Inference)..."
        singularity exec ${BIND_OPTS} "${AF3_IMAGE}" bash -c \
            "${CONTAINER_INIT} && ${EXPORT_VARS} && { time ${CMD_STAGE2} > '${OUTPUT_DIR}/pipeline_${FILENAME}_s2.log' 2>&1 ; } 2>> '${OUTPUT_DIR}/time_${FILENAME}_s2.log'"
    fi

    # 运行 Stage 0
    if [ "$MODE" -eq 0 ]; then
        mkdir -p "${OUTPUT_DIR}_s1" "${OUTPUT_DIR}_s2"
        echo "--> Running Stage 1 (MSA)..."
        singularity exec ${BIND_OPTS} "${AF3_IMAGE}" bash -c \
            "${CONTAINER_INIT} && ${EXPORT_VARS} && { time ${CMD_STAGE01} > '${OUTPUT_DIR}_s1/pipeline_${FILENAME}_s1.log' 2>&1 ; } 2>> '${OUTPUT_DIR}_s1/time_${FILENAME}_s1.log'"

        echo "--> Running Stage 2 (Inference)..."
        singularity exec ${BIND_OPTS} "${AF3_IMAGE}" bash -c \
            "${CONTAINER_INIT} && ${EXPORT_VARS} && { time ${CMD_STAGE02} > '${OUTPUT_DIR}_s2/pipeline_${FILENAME}_s2.log' 2>&1 ; } 2>> '${OUTPUT_DIR}_s2/time_${FILENAME}_s2.log'"
    fi

    # 执行推理并记录日志
    #singularity exec ${BIND_OPTS} "${AF3_IMAGE}" bash -c \
    #    "${CONTAINER_INIT} && ${EXPORT_VARS} && { time ${CMD_STAGE2} > '${OUTPUT_DIR}/pipeline_${FILENAME}_s2.log' 2>&1 ; } 2>> '${OUTPUT_DIR}/time_${FILENAME}_s2.log'"

    return $?
}

#if [ -n "$SLURM_JOBID" ]; then
#    echo "${SLURM_JOBID}:/public/home/accs_1103/apprepo/alphafold/3-singularity_bw" >> /public/software/apprepo/user_joblist 2>/dev/null
#fi

if [ -n "$SLURM_JOBID" ]; then
    echo "${SLURM_JOBID}:/public/home/fstrain047/apprepo/alphafold/3-singularity_bw" >> /public/software/apprepo/user_joblist 2>/dev/null
fi
