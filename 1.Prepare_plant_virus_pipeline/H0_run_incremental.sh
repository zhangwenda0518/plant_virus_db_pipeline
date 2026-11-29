#!/bin/bash
# H0_run_incremental.sh — 蛋白功能/结构域注释层「月度增量」总调度
#
# 顺序     H1 抓新增 CDS → H2 分 family → H3 结构域扫描 → H4 重建+delta → H5 体检
# 原则     每一步都独立降级：任何一步失败/跳过 → 记 WARN，继续下一步；
#          整个脚本**恒以 0 退出**（月度作业不能因为注释层而失败）。
#          不去 set -euo pipefail：这里要的恰恰是"出错不停"。
#
# 开关（默认全关 = 现有用户完全无感）
#   PROTEIN_ANN=1            或  <pipeline>/.enable_protein_ann 标记文件 → monthly_update.sh 才会调本脚本
#   PA_SKIP_FETCH=1          跳过 H1（用已有暂存）
#   PA_SKIP_SERVER=1         不 ssh（H2 只用 L1 基因组继承，H3 跳过）
#   PA_SKIP_BUILD=1          H4 不跑 Agent B 的 build_canonical.py，只做快照/delta
#   PA_ONLY="H1 H2"          只跑指定步骤
#   PA_PYTHON=...            指定解释器（默认 python3.8 → python3 → python）
#   PA_THREADS=24            服务器线程上限（>32 会被 H3 压回 32）
#   PA_STAGE / PA_REPORTS    产物目录覆盖
#
# 用法： bash H0_run_incremental.sh [--dry-run] [--since YYYY-MM-DD] [--acc-list FILE]
# 日志： <pipeline>/logs/H0_protein_ann_<ts>.log
set -u

SELF_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO="${REPO:-$(cd "$SELF_DIR/.." && pwd)}"
DATA="${PVDB_DATA:-$REPO/docs/data}"
STAGE="${PA_STAGE:-$SELF_DIR/stage}"
REPORTS="${PA_REPORTS:-$SELF_DIR/reports}"
LOGDIR="${PA_LOGDIR:-$SELF_DIR/logs}"
TS="$(date +%Y%m%d_%H%M%S)"
LOG="$LOGDIR/H0_protein_ann_${TS}.log"
ONLY="${PA_ONLY:-H1 H2 H3 H4 H5}"
DRY=0
SINCE=""
ACCLIST=""

while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY=1; shift ;;
        --since)   SINCE="$2"; shift 2 ;;
        --acc-list) ACCLIST="$2"; shift 2 ;;
        -h|--help) sed -n '2,26p' "$0"; exit 0 ;;
        *) echo "[H0] 忽略未知参数: $1" >&2; shift ;;
    esac
done

mkdir -p "$STAGE" "$REPORTS" "$LOGDIR" 2>/dev/null || true

log() { echo "[H0 $(date +%H:%M:%S)] $*" | tee -a "$LOG"; }
step_wanted() { case " $ONLY " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }

# ── 解释器解析（部署机可能是 3.8，本地是 3.12） ──────────
PY="${PA_PYTHON:-}"
if [ -z "$PY" ]; then
    for c in python3.8 python3 python; do
        if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
    done
fi
if [ -z "$PY" ]; then
    log "FAIL 找不到 python 解释器（设 PA_PYTHON 指定）"
    exit 0
fi
log "解释器=$PY  STAGE=$STAGE  REPORTS=$REPORTS  ONLY='$ONLY'  DRY=$DRY"

RESULT=""
mark() { RESULT="$RESULT$1=$2\n"; }   # 步骤=状态

run_step() {  # $1=步骤名 $2...=命令
    local name="$1"; shift
    if ! step_wanted "$name"; then
        log "---- $name 跳过（PA_ONLY 未包含）"
        mark "$name" "SKIPPED_BY_FLAG"
        return 0
    fi
    log "---- $name 开始：$*"
    local t0; t0=$(date +%s)
    if "$@" >> "$LOG" 2>&1; then
        log "---- $name OK ($(( $(date +%s) - t0 ))s)"
        mark "$name" "OK"
    else
        local rc=$?
        log "---- $name WARN rc=$rc（非致命，继续）"
        mark "$name" "WARN_rc$rc"
    fi
    return 0
}

# ── H1 抓新增 CDS ─────────────────────────────────────
H1_ARGS=(--stage-dir "$STAGE")
[ -n "$SINCE" ]    && H1_ARGS+=(--since "$SINCE")
[ -n "$ACCLIST" ]  && H1_ARGS+=(--acc-list "$ACCLIST")
[ "$DRY" = "1" ] && H1_ARGS+=(--dry-run)
if [ "${PA_SKIP_FETCH:-0}" = "1" ]; then
    log "---- H1 跳过（PA_SKIP_FETCH=1，用已有暂存）"; mark H1 "SKIPPED_BY_FLAG"
else
    run_step H1 "$PY" -I "$SELF_DIR/H1_fetch_new_cds.py" "${H1_ARGS[@]}"
fi

# ── H2 分 family ──────────────────────────────────────
H2_ARGS=(--out "$STAGE/new_families.tsv" --tag "$TS")
[ "${PA_SKIP_SERVER:-0}" = "1" ] && H2_ARGS+=(--no-server)
if [ "$DRY" = "1" ]; then
    log "---- H2 跳过（dry-run）"; mark H2 "DRYRUN"
else
    run_step H2 "$PY" -I "$SELF_DIR/H2_assign_families.py" "${H2_ARGS[@]}"
fi

# ── H3 结构域扫描 ─────────────────────────────────────
H3_ARGS=(--tag "$TS")
[ "$DRY" = "1" ] && H3_ARGS+=(--dry-run)
if [ "${PA_SKIP_SERVER:-0}" = "1" ]; then
    log "---- H3 跳过（PA_SKIP_SERVER=1）"; mark H3 "SKIPPED_BY_FLAG"
else
    run_step H3 bash "$SELF_DIR/H3_domain_scan.sh" "${H3_ARGS[@]}"
fi

# ── H4 重建 + delta ───────────────────────────────────
H4_ARGS=()
[ "${PA_SKIP_BUILD:-0}" = "1" ] && H4_ARGS+=(--no-build)
[ "$DRY" = "1" ] && H4_ARGS+=(--no-build)
if [ "$DRY" = "1" ]; then
    log "---- H4 跳过（dry-run）"; mark H4 "DRYRUN"
else
    run_step H4 "$PY" -I "$SELF_DIR/H4_refresh_annotation.py" "${H4_ARGS[@]}"
fi

# ── H5 体检 ───────────────────────────────────────────
if [ "$DRY" = "1" ]; then
    log "---- H5 跳过（dry-run）"; mark H5 "DRYRUN"
else
    run_step H5 "$PY" -I "$SELF_DIR/H5_quality_report.py"
fi

# ── 汇总 ──────────────────────────────────────────────
printf "%b" "$RESULT" | tee -a "$LOG" | sed 's/^/[H0 汇总] /'
SUM="$STAGE/H0_summary_$(date +%Y%m%d).json"
{
    echo "{"
    echo "  \"date\": \"$(date +%Y%m%d)\","
    echo "  \"ts\": \"$TS\","
    echo "  \"dry_run\": $([ "$DRY" = "1" ] && echo true || echo false),"
    echo "  \"steps\": {$(printf "%b" "$RESULT" | awk -F= '{printf "%s\"%s\":\"%s\"", (NR>1?", ":""), $1, $2}')},"
    echo "  \"stage\": \"$STAGE\","
    echo "  \"reports\": \"$REPORTS\","
    echo "  \"log\": \"$LOG\""
    echo "}"
} > "$SUM" 2>/dev/null || true

log "完成（恒退出 0）；汇总 $SUM"
exit 0
