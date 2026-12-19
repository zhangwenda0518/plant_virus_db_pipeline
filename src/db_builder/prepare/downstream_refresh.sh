#!/bin/bash
# downstream_refresh.sh — 月度序列更新后的下游模块刷新
#
# 由 monthly_update.sh 的 Phase 10 在核心链路（U1 + merge_to_ref）成功后调用；
# 也可以单独执行：
#   bash src/db_builder/prepare/downstream_refresh.sh --dry-run
#
# 默认（轻量、本地、无网络）:
#   - 重启 virus-explorer（Explorer 在进程启动时加载 Full.Info/Full.fasta）
#   - src/knowledge/virus_profiles/build_profiles.py + build_related.py
#   - src/web/explore_hub/build_index.py            （脚本存在时）
#   - src/tools/wasm_consensus/build_refpanel.py      （脚本存在时）
#   - src/tools/phylo_synteny/build_refs.py           （脚本存在时，需 Biopython）
#
# 可选（较重，按需开启）:
#   PVDB_DOWNSTREAM_MAPS=1      src/tools/genome_maps/build_genome_maps.py（gbdraw，慢）
#   PVDB_DOWNSTREAM_OMICS=1     src/knowledge/virus_profiles/build_omics.py
#   PVDB_DOWNSTREAM_GLOBE=1     src/tools/virus_globe/build_globe.py（t-SNE，慢）
#   PVDB_DOWNSTREAM_ORFANN=1    src/db_builder/orf_annotation 参考库重建
#                               （要求 analysis/protein_annotation 已更新；不会改 Plant_Virus_proteins.faa）
#   PVDB_DOWNSTREAM_EXPLORER_RESTART=0  不重启 virus-explorer
#
# 任何一步失败只记 WARN，不改变 monthly_update.sh 的退出码；全部步骤幂等。
set -u

SELF_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO="${REPO:-$(cd "$SELF_DIR/.." && pwd)}"
DATA="${PVDB_DATA:-$REPO/data/site}"

PY="${PVDB_PYTHON:-}"
if [ -z "$PY" ]; then
    for c in python3.8 python3 python; do
        if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
    done
fi
if [ -z "$PY" ]; then
    echo "[downstream] FATAL: 找不到 python 解释器（设 PVDB_PYTHON 指定）" >&2
    exit 0
fi

DRY=0
ONLY=""
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY=1; shift ;;
        --only) ONLY="$2"; shift 2 ;;
        -h|--help) sed -n '2,32p' "$0"; exit 0 ;;
        *) echo "[downstream] 忽略未知参数: $1" >&2; shift ;;
    esac
done

log() { echo "[downstream $(date +%H:%M:%S)] $*"; }

wanted() {
    [ -z "$ONLY" ] && return 0
    case ",$ONLY," in *",$1,"*) return 0 ;; esac
    if [ "$1" = "orfann_lite" ]; then
        case ",$ONLY," in *",orfann,"*) return 0 ;; esac
    fi
    return 1
}

run_py() {
    name="$1"; shift
    rel="$1"; shift
    if ! wanted "$name"; then
        log "SKIP $name (not in --only)"; return 0
    fi
    if [ ! -f "$REPO/$rel" ]; then
        log "SKIP $name ($rel missing in this deployment)"
        return 0
    fi
    if [ "$DRY" = "1" ]; then
        log "[dry] $name: $PY $rel $*"
        return 0
    fi
    if [ -n "${PVDB_LOG:-}" ]; then
        ( cd "$REPO" && "$PY" "$rel" "$@" ) >> "$PVDB_LOG" 2>&1
    else
        ( cd "$REPO" && "$PY" "$rel" "$@" )
    fi
    rc=$?
    if [ "$rc" -eq 0 ]; then
        log "OK   $name"
    else
        log "WARN $name rc=$rc (non-fatal)"
    fi
    return 0
}

log "start repo=$REPO dry=$DRY python=$PY"

# ── 1. virus-explorer 进程重启（启动时加载 Full.Info/Full.fasta）────────────
if [ "${PVDB_DOWNSTREAM_EXPLORER_RESTART:-1}" = "1" ] && wanted explorer; then
    if [ "$DRY" = "1" ]; then
        log "[dry] restart virus-explorer (if systemd unit exists)"
    elif command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet virus-explorer 2>/dev/null; then
        if systemctl restart virus-explorer 2>/dev/null; then
            log "OK   virus-explorer restarted"
        else
            log "WARN virus-explorer restart failed (non-fatal)"
        fi
    else
        log "SKIP virus-explorer restart (no active systemd unit; local/dev host)"
    fi
fi

# ── 2. 静态页/档案数据（读 data/site 的月度共享表，默认轻量重建）─────────────
run_py profiles    "src/knowledge/virus_profiles/build_profiles.py" --quiet
run_py related     "src/knowledge/virus_profiles/build_related.py"
run_py explore     "src/web/explore_hub/build_index.py"
run_py refpanel    "src/tools/wasm_consensus/build_refpanel.py"
run_py phylo_refs  "src/tools/phylo_synteny/build_refs.py" \
    --fasta "$DATA/Plant_Virus_Ref.fasta" \
    --info  "$DATA/Plant_Virus_Ref.Info.tsv" \
    --out   "$REPO/src/tools/phylo_synteny/web/refs"

# ── 3. 可选重步骤 ──────────────────────────────────────────────────────────
if [ "${PVDB_DOWNSTREAM_OMICS:-0}" = "1" ]; then
    run_py omics "src/knowledge/virus_profiles/build_omics.py"
fi
if [ "${PVDB_DOWNSTREAM_MAPS:-0}" = "1" ]; then
    run_py maps "src/tools/genome_maps/build_genome_maps.py" --jobs "${PVDB_MAPS_JOBS:-4}"
fi
if [ "${PVDB_DOWNSTREAM_GLOBE:-0}" = "1" ]; then
    run_py globe "src/tools/virus_globe/build_globe.py"
fi

# ── 4. 可选：src/db_builder/orf_annotation 参考库重建（需要 analysis/protein_annotation 已更新）────
if [ "${PVDB_DOWNSTREAM_ORFANN:-0}" = "1" ] && wanted orfann; then
    if [ "$DRY" = "1" ]; then
        log "[dry] rebuild src/db_builder/orf_annotation static_data (reference_cds.tsv/reference_meta.json/dark_matter.json + lite ref)"
    elif [ ! -f "$REPO/analysis/protein_annotation/cds_annot.tsv" ] || [ ! -f "$REPO/analysis/protein_annotation/cds_annot_plant.tsv" ]; then
        log "WARN orfann skipped: analysis/protein_annotation/cds_annot*.tsv missing"
    else
        if [ -n "${PVDB_LOG:-}" ]; then
            ( cd "$REPO/analysis/protein_annotation" && "$PY" -I build_reference_web.py \
                --out "$REPO/src/db_builder/orf_annotation/static_data/reference_cds.tsv" \
                --out-meta "$REPO/src/db_builder/orf_annotation/static_data/reference_meta.json" \
                --vmap "$REPO/analysis/protein_annotation/ref_all_vmap.tsv" ) \
                >> "$PVDB_LOG" 2>&1
        else
            ( cd "$REPO/analysis/protein_annotation" && "$PY" -I build_reference_web.py \
                --out "$REPO/src/db_builder/orf_annotation/static_data/reference_cds.tsv" \
                --out-meta "$REPO/src/db_builder/orf_annotation/static_data/reference_meta.json" \
                --vmap "$REPO/analysis/protein_annotation/ref_all_vmap.tsv" )
        fi
        if [ $? -eq 0 ]; then
            log "OK   orfann reference web tables rebuilt"
        else
            log "WARN orfann reference web rebuild failed (non-fatal)"
        fi
        if [ -f "$REPO/analysis/protein_annotation/dark_matter.json" ]; then
            cp -p "$REPO/analysis/protein_annotation/dark_matter.json" \
                  "$REPO/src/db_builder/orf_annotation/static_data/dark_matter.json" \
                && log "OK   dark_matter.json copied to src/db_builder/orf_annotation/static_data" \
                || log "WARN dark_matter.json copy failed"
        fi
        run_py orfann_lite "src/db_builder/orf_annotation/build_lite_ref.py"
    fi
fi

log "done"
exit 0
