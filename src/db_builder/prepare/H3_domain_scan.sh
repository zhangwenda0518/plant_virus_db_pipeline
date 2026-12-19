#!/bin/bash
# H3_domain_scan.sh — 新增蛋白结构域扫描（只扫本轮新增，不重扫历史 29k CDS）
#
# 可用 DB（都在计算服务器上；pvdb_annotate 侧另有 virbot/rdrpcatch/rvdbp 精简层）：
#   VOG   ~/hyp_annot_20261029/work/db/vog_all.hmm            (VOGDB r237, B3 现成)
#   RVDB  ~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.hmm  (病毒蛋白 HMM)
#   Pfam  ~/database/pfam-v35/Pfam-A.hmm                     (Pfam-A v35)
#   VirBot      ~/biosoft/VirBot/ref/VirBot.hmm              (426MB, taxon 特异; VIRBOT_HMM 可覆盖)
#   RdRpCatch   ~/biosoft/RdRpCatch/db/RdRp.hmm              (RdRp 专项; RDRPCATCH_HMM 可覆盖)
#   rvdbp       ~/database/virus-db/RVDB-v31/plant/U-RVDBv31.0-prot-plant.hmm
#               (RVDB 植物宿主子集; RVDBP_HMM 可覆盖)
#
# 服务器礼仪（共享机，202.119.189.246，256 核）：
#   nice -n 10、--cpu ${PA_THREADS:-24}（上限 32）、独特 tag、只动自己的文件；
#   绝不 kill 别人的进程（清理只匹配 [H]3_<tag> 的本轮残留）。
#
# 降级：ssh 不可达 / DB 缺失 / /home 用量 ≥ PA_DISK_MAX% / 无新增蛋白
#       → 写 STAGE/domain_scan_status.json 记 SKIP，退出 0（月度作业继续）。
#
# 产出：STAGE/domains_{vog,rvdb,pfam}.domtbl（--domtblout 汇总）
#       STAGE/domain_scan_status.json
#
# 用法：
#   bash H3_domain_scan.sh                        # 扫 data/site/new_cds_stage.faa
#   bash H3_domain_scan.sh --faa X.faa --dbs vog,pfam --dry-run
set -u

SELF_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO="${REPO:-$(cd "$SELF_DIR/.." && pwd)}"
DATA="${PVDB_DATA:-$REPO/data/site}"
STAGE="${PA_STAGE:-$SELF_DIR/stage}"
FAA="${PA_STAGE_FAA:-$DATA/new_cds_stage.faa}"
THR="${PA_THREADS:-24}"
SSH_ALIAS="${PA_SSH:-success}"
REMOTE_DIR="${PA_REMOTE_DIR:-hyp_annot_20261029}"
DBS="${PA_DBS:-vog rvdb pfam}"
BATCH="${PA_BATCH:-4000}"
DISK_MAX="${PA_DISK_MAX:-92}"
TAG="$(date +%Y%m%d_%H%M%S)"
DRY=0

while [ $# -gt 0 ]; do
    case "$1" in
        --faa)      FAA="$2"; shift 2 ;;
        --dbs)      DBS="$(echo "$2" | tr ',' ' ')"; shift 2 ;;
        --tag)      TAG="$2"; shift 2 ;;
        --threads)  THR="$2"; shift 2 ;;
        --batch)    BATCH="$2"; shift 2 ;;
        --dry-run)  DRY=1; shift ;;
        -h|--help)  sed -n '2,30p' "$0"; exit 0 ;;
        *) echo "[H3] 未知参数: $1" >&2; shift ;;
    esac
done

mkdir -p "$STAGE" 2>/dev/null || true
LOG="$STAGE/H3_domain_scan_${TAG}.log"
STATUS="$STAGE/domain_scan_status.json"

log() { echo "[H3 $(date +%H:%M:%S)] $*" | tee -a "$LOG" >&2; }
skip() {  # $1=reason
    log "SKIP $1"
    cat > "$STATUS" <<EOF
{"date":"$(date +%Y%m%d)","tag":"$TAG","status":"SKIP","reason":"$1",
 "faa":"$FAA","threads":$THR,"dbs":"$DBS"}
EOF
    exit 0
}

# ── 0. 输入检查 ─────────────────────────────────────────
[ -s "$FAA" ] || skip "staged faa missing/empty ($FAA)"
NSEQ=$(grep -c '^>' "$FAA" 2>/dev/null || echo 0)
[ "${NSEQ:-0}" -gt 0 ] || skip "staged faa has no sequences"
[ "$THR" -gt 32 ] && THR=32
# 小批量降线程：hmmscan 每个 worker 都要读 HMM 库，20 条序列配 24 线程会白读 2.7GB×N 次
SMALL_CAP="${PA_SMALL_CPU_CAP:-8}"
if [ "$NSEQ" -lt 1000 ] && [ "$THR" -gt "$SMALL_CAP" ]; then
    log "小批量（$NSEQ 条）：线程 $THR→$SMALL_CAP（避免每 worker 重读 HMM 库）"
    THR="$SMALL_CAP"
fi
log "input=$FAA seqs=$NSEQ dbs='$DBS' threads=$THR batch=$BATCH"

# ── 1. 运行位置判定：本机（部署在服务器时）优先，否则 ssh ──
LOCAL_RUN=0
if [ -d "$HOME/$REMOTE_DIR" ] && command -v hmmscan >/dev/null 2>&1; then
    LOCAL_RUN=1
    log "本机即计算服务器（$HOME/$REMOTE_DIR 存在且 hmmscan 可用）"
else
    if ! ssh -o BatchMode=yes -o ConnectTimeout=20 "$SSH_ALIAS" 'echo H3_OK' 2>/dev/null | grep -q H3_OK; then
        skip "compute server unreachable (ssh $SSH_ALIAS)"
    fi
    log "远程模式：ssh $SSH_ALIAS"
fi

# ── 2. 磁盘余量（/home 87% 红线，≥ PA_DISK_MAX 就本轮不跑） ──
if [ "$LOCAL_RUN" = "1" ]; then
    USED=$(df -P "$HOME" 2>/dev/null | awk 'NR==2{print $5}' | tr -d '%')
else
    USED=$(ssh -o BatchMode=yes -o ConnectTimeout=20 "$SSH_ALIAS" \
        'df -P ~ 2>/dev/null | awk "NR==2{print \$5}"' 2>/dev/null | tr -d '%')
fi
USED=${USED:-0}
case "$USED" in ''|*[!0-9]*) USED=0 ;; esac
log "/home used=${USED}% (上限 ${DISK_MAX}%)"
[ "$USED" -ge "$DISK_MAX" ] && skip "/home ${USED}% >= ${DISK_MAX}% disk guard"

# ── 3. DB 路径解析 ──────────────────────────────────────
db_path() {  # $1=db 名 → stdout=路径（空=不可用）
    case "$1" in
        vog)
            if [ "$LOCAL_RUN" = "1" ]; then
                for c in "$HOME/$REMOTE_DIR/work/db/vog_all.hmm" "${VOG_HMM:-}"; do
                    [ -n "$c" ] && [ -s "$c" ] && { echo "$c"; return; }
                done
            else
                ssh -o BatchMode=yes -o ConnectTimeout=20 "$SSH_ALIAS" \
                    "for c in ~/$REMOTE_DIR/work/db/vog_all.hmm; do [ -s \$c ] && echo \$c && break; done" 2>/dev/null \
                    | head -1
            fi ;;
        rvdb)
            if [ "$LOCAL_RUN" = "1" ]; then
                for c in "$HOME/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.hmm" "${RVDB_HMM:-}"; do
                    [ -n "$c" ] && [ -s "$c" ] && { echo "$c"; return; }
                done
            else
                ssh -o BatchMode=yes -o ConnectTimeout=20 "$SSH_ALIAS" \
                    'for c in ~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.hmm; do [ -s $c ] && echo $c && break; done' 2>/dev/null | head -1
            fi ;;
        pfam)
            if [ "$LOCAL_RUN" = "1" ]; then
                for c in "$HOME/database/pfam-v35/Pfam-A.hmm" "${PFAM_HMM:-}"; do
                    [ -n "$c" ] && [ -s "$c" ] && { echo "$c"; return; }
                done
            else
                ssh -o BatchMode=yes -o ConnectTimeout=20 "$SSH_ALIAS" \
                    'for c in ~/database/pfam-v35/Pfam-A.hmm; do [ -s $c ] && echo $c && break; done' 2>/dev/null | head -1
            fi ;;
        virbot)
            if [ "$LOCAL_RUN" = "1" ]; then
                for c in "${VIRBOT_HMM:-}" "$HOME/biosoft/VirBot/ref/VirBot.hmm"; do
                    [ -n "$c" ] && [ -s "$c" ] && { echo "$c"; return; }
                done
            else
                ssh -o BatchMode=yes -o ConnectTimeout=20 "$SSH_ALIAS" \
                    'for c in ~/biosoft/VirBot/ref/VirBot.hmm; do [ -s $c ] && echo $c && break; done' 2>/dev/null | head -1
            fi ;;
        rdrpcatch)
            if [ "$LOCAL_RUN" = "1" ]; then
                for c in "${RDRPCATCH_HMM:-}" "$HOME/biosoft/RdRpCatch/db/RdRp.hmm" \
                         "$HOME/biosoft/RdRpCatch/RdRp.hmm"; do
                    [ -n "$c" ] && [ -s "$c" ] && { echo "$c"; return; }
                done
            else
                ssh -o BatchMode=yes -o ConnectTimeout=20 "$SSH_ALIAS" \
                    'for c in ~/biosoft/RdRpCatch/db/RdRp.hmm ~/biosoft/RdRpCatch/RdRp.hmm; do [ -s $c ] && echo $c && break; done' 2>/dev/null | head -1
            fi ;;
        rvdbp)
            # RVDB-prot 植物宿主子集（src/db_builder/build_databases/pvdb_build/prune_extra_hmm.py --layer rvdbp 产物，
            # 或手动裁剪产物；env RVDBP_HMM 可覆盖）。
            if [ "$LOCAL_RUN" = "1" ]; then
                for c in "${RVDBP_HMM:-}" \
                         "$HOME/database/virus-db/RVDB-v31/plant/U-RVDBv31.0-prot-plant.hmm" \
                         "$HOME/database/virus-db/RVDB-v31/U-RVDBv31.0-prot-plant.hmm"; do
                    [ -n "$c" ] && [ -s "$c" ] && { echo "$c"; return; }
                done
            else
                ssh -o BatchMode=yes -o ConnectTimeout=20 "$SSH_ALIAS" \
                    'for c in ~/database/virus-db/RVDB-v31/plant/U-RVDBv31.0-prot-plant.hmm ~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot-plant.hmm; do [ -s $c ] && echo $c && break; done' 2>/dev/null | head -1
            fi ;;
    esac
}

USABLE=""
for d in $DBS; do
    p="$(db_path "$d")"
    if [ -n "$p" ]; then
        log "DB $d = $p"
        USABLE="$USABLE $d"
    else
        log "WARN DB $d 不可用，跳过"
    fi
done
[ -n "$USABLE" ] || skip "no HMM database available"
DBS="$USABLE"

if [ "$DRY" = "1" ]; then
    log "DRY-RUN 将扫描 dbs='$DBS' seqs=$NSEQ (batch=$BATCH), 不落盘"
    skip "dry-run"
fi

# ── 4. 分批（小批量跑，单批失败不拖垮整轮） ──────────────
WORK="$STAGE/h3_work_$TAG"
mkdir -p "$WORK" || skip "cannot create work dir $WORK"
if [ "$NSEQ" -gt "$BATCH" ]; then
    awk -v n="$BATCH" -v pre="$WORK/split_" '
        /^>/ { k++; idx=int((k-1)/n)+1; if (idx!=cur) { if (OUT) close(OUT); OUT=sprintf("%s%03d.faa", pre, idx); cur=idx } }
        { if (OUT) print > OUT }' "$FAA"
else
    cp "$FAA" "$WORK/split_001.faa"
fi
NB=$(ls "$WORK"/split_*.faa 2>/dev/null | wc -l | tr -d ' ')
[ "${NB:-0}" -gt 0 ] || skip "batch split produced no files"
log "分 $NB 批（每批 ≤$BATCH 条）"

# ── 5. 远程目录 + 上传 ─────────────────────────────────
if [ "$LOCAL_RUN" = "1" ]; then
    RD="$HOME/$REMOTE_DIR"
    RIN="$RD/input"; ROUT="$RD/out"; RLOG="$RD/logs"
    mkdir -p "$RIN" "$ROUT" "$RLOG" 2>/dev/null
    cp "$WORK"/split_*.faa "$RIN"/ 2>/dev/null
    log "本地服务器：输入拷入 $RIN"
else
    RD="~/$REMOTE_DIR"
    ssh -o BatchMode=yes -o ConnectTimeout=20 "$SSH_ALIAS" "mkdir -p $RD/input $RD/out $RD/logs" 2>/dev/null \
        || skip "remote mkdir failed"
    if ! scp -q -o BatchMode=yes -o ConnectTimeout=20 "$WORK"/split_*.faa "$SSH_ALIAS:$RD/input/" 2>/dev/null; then
        skip "upload of split faa failed"
    fi
    log "已上传 $NB 个分片 → $RD/input/"
fi

# ── 6. 逐 DB 扫描（每批独立 timeout；失败只记 WARN） ─────
FETCHED=0
for d in $DBS; do
    p="$(db_path "$d")"
    [ -n "$p" ] || continue
    RDB="$p"
    ROD="$RD/out/H3_${TAG}_${d}.domtbl"
    RLO="$RD/logs/H3_${TAG}_${d}.log"
    if [ "$LOCAL_RUN" = "1" ]; then
        rm -f "$ROD" 2>/dev/null
        for f in "$RIN"/split_*.faa; do
            timeout 7200 nice -n 10 hmmscan --cpu "$THR" -E 1e-5 --domE 1e-5 \
                --domtblout "$f.$d.tbl" "$RDB" "$f" > /dev/null 2>> "$RLO" \
                && cat "$f.$d.tbl" >> "$ROD" \
                || log "WARN $d $(basename "$f") 扫描失败/超时"
            rm -f "$f.$d.tbl" 2>/dev/null
        done
    else
        ssh -o BatchMode=yes -o ConnectTimeout=20 "$SSH_ALIAS" "
            set -u
            : > $RLO
            rm -f $ROD
            for f in $RD/input/split_*.faa; do
                timeout 7200 nice -n 10 \$(command -v hmmscan) --cpu $THR -E 1e-5 --domE 1e-5 \
                    --domtblout \$f.$d.tbl $RDB \$f > /dev/null 2>> $RLO \
                    && cat \$f.$d.tbl >> $ROD \
                    || echo \"WARN $d \$f failed\" >> $RLO
                rm -f \$f.$d.tbl
            done
            wc -l $ROD 2>/dev/null | awk '{print \$1}'
        " 2>/dev/null | tail -1
    fi
    # 取回 domtbl
    OUTL="$STAGE/domains_${d}.domtbl"
    if [ "$LOCAL_RUN" = "1" ]; then
        [ -s "$ROD" ] && cp "$ROD" "$OUTL"
    else
        scp -q -o BatchMode=yes -o ConnectTimeout=20 "$SSH_ALIAS:$ROD" "$OUTL" 2>/dev/null
    fi
    if [ -s "$OUTL" ]; then
        N=$({ grep -vc '^#' "$OUTL" 2>/dev/null || echo 0; } | tr -d ' ')
        log "OK $d → $(basename "$OUTL") ($N 条 domain 命中)"
        FETCHED=$((FETCHED+1))
    else
        log "WARN $d 无 domtbl 产出（DB 或输入异常），继续"
    fi
done

# ── 7. 状态汇总 ────────────────────────────────────────
NDBS=0; for _d in $DBS; do NDBS=$((NDBS+1)); done
if [ "$FETCHED" -gt 0 ]; then
    ST="OK"
elif [ "$NDBS" -gt 0 ]; then
    ST="PARTIAL"
else
    ST="SKIP"
fi
cat > "$STATUS" <<EOF
{"date":"$(date +%Y%m%d)","tag":"$TAG","status":"$ST","faa":"$FAA",
 "seqs":$NSEQ,"threads":$THR,"batches":$NB,"dbs_done":$FETCHED,"dbs_total":$NDBS,"dbs":"$DBS",
 "outputs":$(ls "$STAGE"/domains_*.domtbl 2>/dev/null | wc -l | tr -d ' ')}
EOF
log "完成 status=$ST dbs_done=$FETCHED/$NDBS （$NB 批，≤$BATCH 条/批）；产出在 $STAGE/domains_*.domtbl"
exit 0
