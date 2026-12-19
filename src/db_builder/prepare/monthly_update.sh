#!/bin/bash
# PlantVirusDB Monthly Update Runner（合并版：路径自动推导 + 完整 7 阶段）
# 用法: bash monthly_update.sh [YYYY-MM-DD]  (默认: 自动从上次同步日期开始)
# Cron: 0 3 1 * * bash /opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/prepare/monthly_update.sh >> /var/log/monthly_update.log 2>&1

set -e
# 2026-11-21: U1 经 `| tee` 输出，仅 set -e 时管道退出码取 tee（恒 0），
# 2026-11-01 事故即由此发生：U1 因 Python 3.8 注解 TypeError 秒退，脚本仍继续
# merge_to_ref 并推进 last_sync_date，页面却仍显示「全部完成」。
# 这里不改全局 pipefail（merge_to_ref 的自检非零退出需交给 Phase 4.5 修复接管），
# 只对 U1 取 PIPESTATUS[0]：失败时仍合并已成功入库的行，但不写月卡、
# 不推进 last_sync（窗口留待下轮重扫）。

# 路径全部由脚本自身位置推导（不硬编码部署位置）：
#   REPO=<仓库根>；PVDB_PIPELINE_DIR / PVDB_DATA / PVDB_LOG / PVDB_BLAST_DB /
#   PVDB_MAKEBLASTDB / PVDB_IDENTIFY_REBUILD / PVDB_PAMIRDB_DIR / PVDB_PAMIRDB_LOG 可覆盖
REPO="${REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
DIR="${PVDB_PIPELINE_DIR:-$REPO/src/db_builder/prepare}"
DATA="${PVDB_DATA:-$REPO/data/site}"
LOG="${PVDB_LOG:-$DIR/archive/incremental_update.log}"
mkdir -p "$(dirname "$LOG")"

# 解释器可配置（2026-11-23 审查修复）：硬编码 "$PYTHON" 在无该解释器的环境直接 127，
# 且与 pixi.toml（>=3.10,<3.13）矛盾。默认保持 python3.8，不改变现有 cron 行为。
PYTHON="${PVDB_PYTHON:-python3.8}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "FATAL: 解释器 $PYTHON 不存在（设 PVDB_PYTHON=/path/to/python 覆盖）。" | tee -a "$LOG" >&2
    exit 1
fi

# 2026-11-29 P0: 全局互斥锁 —— cron 与手工补跑并行时会双写 Full.Info/Ref 并
# 相互覆盖仅一代的 .bak 回滚点（运维审查 P0）。cron 手工同时跑会命中此锁直接退出。
exec 9>/var/lock/pvdb_monthly_update.lock
if ! flock -n 9; then
    echo "FATAL: 上一次月更仍在运行（/var/lock/pvdb_monthly_update.lock 被占用），本次退出以避免双写。" \
         | tee -a "$LOG" >&2
    exit 1
fi

# 确定更新范围
if [ -n "$1" ]; then
    SINCE="$1"
else
    SINCE=$("$PYTHON" -c "
import json, os
s = json.load(open('$DATA/incremental_status.json'))
print(s.get('last_sync_date', '2026-07-29'))
" 2>/dev/null || echo "2026-07-29")
fi

UNTIL="${PVDB_UNTIL:-$(date +%Y-%m-%d)}"
LABEL="$(date +%Y年%m月)"

echo "==== $(date) Monthly Update: $SINCE -> $UNTIL ====" | tee -a "$LOG"

# 磁盘预检 (2026-11-16): 可用 < 4G 时中止——Identify 重建峰值需 swap_build(2-4G)+新库(~1G)，
# 空间不足曾把根分区写满导致建库失败 + 日志 tee 报错（见 20261116 事故）
AVAIL_KB=$(df -Pk / | awk 'NR==2{print $4}')
if [ "${PVDB_SKIP_DISKCHECK:-0}" != "1" ] && [ -n "$AVAIL_KB" ] && [ "$AVAIL_KB" -lt 4194304 ]; then
    echo "FATAL: 根分区可用空间 $(($AVAIL_KB / 1024))MB < 4G，月更中止。" \
         "清理磁盘或设 PVDB_SKIP_DISKCHECK=1 强行继续。" | tee -a "$LOG" >&2
    exit 1
fi

# Phase 1-3: 增量获取 + 宿主判定 + 数据库合并 (含QC过滤)
# 2026-11-15: 输出同时 tee 到临时文件，供状态卡片解析（植物病毒命中/去重后）
cd "$DIR"
U1_OUT="$(mktemp)"
"$PYTHON" U1_incremental_update.py \
    --since "$SINCE" --until "$UNTIL" \
    --chunk-months 1 2>&1 | tee "$U1_OUT" | tee -a "$LOG"
U1_RC=${PIPESTATUS[0]}
if [ "$U1_RC" -ne 0 ]; then
    echo "ERROR: U1 退出码 $U1_RC（窗口 $SINCE → $UNTIL 未完整处理）。" \
         "已入库的行继续 merge，但不写月卡、last_sync 保持 $SINCE；下轮自动重扫。" | tee -a "$LOG" >&2
    FAILED=1
fi

# ── Phase 3.5: 分类与规范层回填 (2026-11-12 新增) ────────────────────
# 背景: U1 直接 append 到 Plant_Virus_Full.Info.tsv，不写 Category / Segment_std
# (全量重建路径的 F2_classify_segmented.py + lib/build_segment_canonical.py
#  在 run_all.sh 里，月度增量路径从未调用)。后果：
#   - 新增行 Category 为空 → merge_to_ref 的节段补段/基线排除逻辑对其失效
#   - Segment_std 缺失 → 段级聚合与「全段检出」判定失效
# 2026-11-12 体检在 Ref 中查出 265 条 Category 空 + 122 条缺 Segment_std，
# 全部来自此路径。此处在入库第一步就地补齐，避免缺陷进入 Ref。
echo "==== $(date) 分类/规范层回填 ====" | tee -a "$LOG"
if [ -f "$DIR/audit/repair_ref_info.py" ]; then
    "$PYTHON" "$DIR/audit/repair_ref_info.py" \
        --info "$DATA/Plant_Virus_Full.Info.tsv" --apply --inplace 2>&1 | tee -a "$LOG" \
        || echo "WARNING: 分类回填失败 (Full)，Ref 层自检将拦截" | tee -a "$LOG"
else
    echo "WARNING: audit/repair_ref_info.py 缺失，跳过分类回填" | tee -a "$LOG"
fi

# Full 层字段规范（节段名属内统一 + 分子类型归一），使增量行与全量重建同口径
if [ -f "$DIR/lib/normalize_fields.py" ]; then
    "$PYTHON" "$DIR/lib/normalize_fields.py" --info "$DATA/Plant_Virus_Full.Info.tsv" --apply 2>&1 | tee -a "$LOG" \
        || echo "WARNING: 字段规范失败 (Full)" | tee -a "$LOG"
fi

# ── Phase 3.6: 完整度字段双向矫正 (2026-12-07 新增) ─────────────────
# 背景: R1 只修「complete → 降级」方向，且只在字段为空时升级；增量与全量重建
# 会重新带回上游 NCBI 的误标（partial 但标题 complete sequence / complete 但
# nearly 或长度截短）。R2 按标题 + 长度一致性双向矫正，幂等，只改
# Nuc_Completeness 一列；放在 merge 之前，保证 Ref 选代表时读到的字段已正确。
if [ -f "$DIR/R2_repair_completeness.py" ]; then
    "$PYTHON" "$DIR/R2_repair_completeness.py" --apply --data-dir "$DATA" \
        --files Plant_Virus_Full.Info.tsv >> "$LOG" 2>&1 \
        && echo "completeness field repaired (R2, Full)" | tee -a "$LOG" \
        || echo "WARNING: R2 completeness repair failed (non-fatal)" | tee -a "$LOG"
fi

# Phase 4: 合并到 Ref 参考集
echo "==== $(date) Merging to Ref ====" | tee -a "$LOG"
MERGE_OUT="$(mktemp)"
"$PYTHON" "$DIR/merge_to_ref.py" 2>&1 | tee "$MERGE_OUT" | tee -a "$LOG"
# 2026-11-23 审查修复：本脚本未开 pipefail，tee 会吃掉退出码，必须取 PIPESTATUS[0]；
# merge 失败时 Ref 未更新，状态卡片与 last_sync 一律不推进（此前只门控 U1_RC）。
MERGE_RC=${PIPESTATUS[0]}
if [ "$MERGE_RC" -ne 0 ]; then
    echo "ERROR: merge_to_ref 退出码 $MERGE_RC（Ref 未更新；本轮状态卡片与 last_sync 不推进）。" \
         | tee -a "$LOG" >&2
    FAILED=1
fi

# ── Phase 4.5: Ref 层复核 + 派生表重算 (2026-11-12 新增) ─────────────
# merge_to_ref 只在「新记录」路径补 Category，已存在的空值行原样保留，
# 故 Ref 层需再跑一次（幂等，无缺陷时零改动）。
echo "==== $(date) Ref 层复核 ====" | tee -a "$LOG"
if [ -f "$DIR/audit/repair_ref_info.py" ]; then
    "$PYTHON" "$DIR/audit/repair_ref_info.py" \
        --info "$DATA/Plant_Virus_Ref.Info.tsv" --apply --inplace 2>&1 | tee -a "$LOG" \
        || echo "WARNING: Ref 层复核失败" | tee -a "$LOG"
fi
# 字段规范（节段名属内统一 + 分子类型归一；只改 Segment_std / Molecule_Type2）
if [ -f "$DIR/lib/normalize_fields.py" ]; then
    "$PYTHON" "$DIR/lib/normalize_fields.py" --info "$DATA/Plant_Virus_Ref.Info.tsv" --apply 2>&1 | tee -a "$LOG" \
        || echo "WARNING: 字段规范层失败" | tee -a "$LOG"
fi
# crosswalk 三计数列重算（口径: Complete_records 含 Segmented_Complete）
if [ -f "$DIR/audit/fix_crosswalk_counts.py" ]; then
    "$PYTHON" "$DIR/audit/fix_crosswalk_counts.py" --apply 2>&1 | tee -a "$LOG" \
        || echo "WARNING: crosswalk 计数重算失败" | tee -a "$LOG"
fi
# 属长汇总重算（依赖 Ref.Info 的 Category 与 Segment_std）
if [ -f "$REPO/oneoff_scripts/genus_length_v3.py" ]; then
    (cd "$REPO" && "$PYTHON" oneoff_scripts/genus_length_v3.py) 2>&1 | tee -a "$LOG" \
        || echo "WARNING: 属长汇总重算失败" | tee -a "$LOG"
fi

# 更新状态 (2026-11-15 重写: 追加当月状态卡片 + 汇总重算)
#   根因修复: 旧实现只推进 last_sync_date/updated_at，months 数组由 legacy_monthly/run_v3.sh
#   写入后即冻结（页面月卡停在 2026-07）。现在每轮月更解析 U1/merge_to_ref 输出，
#   把当月统计追加为一张卡片；全部月份保留，前端横向滚动浏览（最新在最左）。
#   解析标记: U1「植物病毒命中:」「去重后:」 / merge_to_ref「NEW_REF_TAXIDS:」
#   new_taxids 解析失败时写 null，前端对回填/未知值显示「—」。
echo "==== $(date) Update incremental_status cards ====" | tee -a "$LOG"
# 2026-11-23 审查修复：merge 失败时同样不写月卡、不推进 last_sync（此前只看 U1_RC）
if [ "$U1_RC" -eq 0 ] && [ "$MERGE_RC" -eq 0 ]; then
NEW_PLANT=$(grep "植物病毒命中:" "$U1_OUT" | tail -1 | grep -oE '[0-9][0-9,]*' | head -1 | tr -d , || true)
SCANNED=$(grep "去重后:" "$U1_OUT" | tail -1 | grep -oE '[0-9][0-9,]*' | head -1 | tr -d , || true)
NEW_TAXIDS=$(grep "NEW_REF_TAXIDS:" "$MERGE_OUT" | tail -1 | grep -oE '[0-9]+' | head -1 || true)
PVDB_DATA="$DATA" "$PYTHON" - "$SINCE" "$UNTIL" "${NEW_PLANT:-}" "${SCANNED:-}" "${NEW_TAXIDS:-}" <<'PYEOF'
import datetime, json, os, sys

since, until, new_plant, scanned, new_taxids = sys.argv[1:6]
path = os.environ["PVDB_DATA"] + "/incremental_status.json"
s = json.load(open(path, encoding="utf-8"))

# 当月卡片（幂等: 同 since 已存在则替换），窗口为空时跳过（同日重跑不再插卡）
if since < until:
    months = [m for m in s.get('months', []) if m.get('since') != since]
    months.append({
        'label': datetime.datetime.strptime(since, '%Y-%m-%d').strftime('%b'),
        'since': since, 'until': until,
        'scanned': int(scanned or 0),
        'new_plant_sequences': int(new_plant or 0),
        'new_taxids': int(new_taxids) if new_taxids else None,
        'status': 'done',
    })
    months.sort(key=lambda m: m.get('since', ''))
    s['months'] = months

s['total_months'] = len(s['months'])
s['completed_months'] = len(s['months'])
s['status'] = 'complete'
if s['months']:
    s['started_at'] = s['months'][0].get('since', s.get('started_at'))
s['last_sync_date'] = until
s['updated_at'] = datetime.datetime.now().astimezone().isoformat(timespec='seconds')

# 汇总重算 = 卡片求和；removed_*/ref_* 等历史键保留不动
summ = s.get('summary', {})
summ['total_scanned'] = sum(m.get('scanned') or 0 for m in s['months'])
summ['total_new_plant_sequences'] = sum(m.get('new_plant_sequences') or 0 for m in s['months'])
summ['total_new_taxids'] = sum(m.get('new_taxids') or 0 for m in s['months'])
summ['note'] = 'Rolling window: %d months kept, refreshed through %s' % (len(s['months']), until)
s['summary'] = summ

# 原子写 + 0600→0644（mkstemp 默认 root-only，nginx 直接下发该文件）
import tempfile
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix='.tmp')
with os.fdopen(fd, 'w', encoding='utf-8') as f:
    json.dump(s, f, ensure_ascii=False, indent=2)
os.chmod(tmp, 0o644)
os.replace(tmp, path)
print('Status updated: %d month cards, last_sync=%s' % (len(s['months']), until))
PYEOF
else
    echo "SKIP status card: U1 rc=$U1_RC / merge rc=$MERGE_RC; last_sync stays $SINCE" | tee -a "$LOG"
fi
echo "U1_OUT=$U1_OUT MERGE_OUT=$MERGE_OUT" | tee -a "$LOG"

# Phase 4.5: VMR 定向补收（基线内"ICTV 有名、NCBI 宿主谱系漏标"的种，幂等秒退）
echo "==== $(date) VMR directed collection (V1) ====" | tee -a "$LOG"
(cd "$DIR" && "$PYTHON" V1_vmr_directed_collect.py --vmr "$DATA/VMR_MSL41.txt" >> "$LOG" 2>&1)     && echo "V1 collection done" | tee -a "$LOG"     || echo "WARNING: V1 collection failed (non-fatal)" | tee -a "$LOG"

# ── Phase 4.5b: 发布前去重闸门 (2026-12-07) ───────────────────────────
# 背景：F4 的 seqkit/MMseqs "挽救"逻辑会按 (TaxID, Species_ICTV, Segment)
# 故意保留完全相同的序列；merge_to_ref/V1 又只按 accession/TaxID 判重。
# 结果是 8,787 条父集里有 193 组 / 405 条 md5 完全相同的记录。
# 这里在 V1 之后、站点统计之前统一折叠，生成站点实际使用的 NR 层。
# 父集不改（保留 Duplicate_Group/Duplicate_Of 供溯源）。
echo "==== $(date) Ref duplicate gate (NR layer) ====" | tee -a "$LOG"
DUP_GATE="$REPO/scripts/dedupe_ref_sequences.py"
if [ -f "$DUP_GATE" ]; then
    "$PYTHON" "$DUP_GATE" \
        --info "$DATA/Plant_Virus_Ref.Info.tsv" \
        --fasta "$DATA/Plant_Virus_Ref.fasta" \
        --out-dir "$DATA" 2>&1 | tee -a "$LOG"
    DUP_RC=${PIPESTATUS[0]}
    if [ "$DUP_RC" -ne 0 ]; then
        echo "WARNING: duplicate gate failed (rc=$DUP_RC); Ref NR layer may be stale" | tee -a "$LOG" >&2
        FAILED=1
    elif [ -f "$DATA/Plant_Virus_Ref.nr.audit.json" ]; then
        DUP_GROUPS=$("$PYTHON" -c "import json;print(json.load(open('$DATA/Plant_Virus_Ref.nr.audit.json'))['duplicate_groups'])" 2>/dev/null || echo "?")
        DUP_REDUNDANT=$("$PYTHON" -c "import json;print(json.load(open('$DATA/Plant_Virus_Ref.nr.audit.json'))['redundant_records'])" 2>/dev/null || echo "?")
        echo "duplicate gate: $DUP_GROUPS exact groups / $DUP_REDUNDANT redundant records collapsed into NR layer" | tee -a "$LOG"
    fi
else
    echo "WARNING: $DUP_GATE missing; Ref NR layer not refreshed" | tee -a "$LOG"
fi

# Phase 4.6: 重建 dashboard 统计（站点 /reference/ KPI 随月更刷新；失败不中断管线）
# 统计必须读 NR 层，否则 KPI 会把已折叠的 212 条重复重新算进去。
echo "==== $(date) Regenerating dashboard stats ====" | tee -a "$LOG"
(cd "$DATA" && "$PYTHON" generate_dashboard_stats.py \
    --full "$DATA/Plant_Virus_Full.Info.tsv" \
    --ref "$DATA/Plant_Virus_Ref.nr.Info.tsv" >> "$LOG" 2>&1) \
    && echo "dashboard_stats.json regenerated" | tee -a "$LOG" \
    || echo "WARNING: dashboard stats regeneration failed (non-fatal)" | tee -a "$LOG"

# Phase 4.7: 拆分 Full 浏览器 TSV + 预压缩（/full/sequences.html 只拉当前分节段/非分节段）
# 失败不中断；旧 split 文件缺失时 table.js 自动回退到完整 Plant_Virus_Full.Info.tsv。
echo "==== $(date) Splitting full browser TSV + gzip ====" | tee -a "$LOG"
"$PYTHON" "$REPO/scripts/build_full_browser_tsv.py"     --full "$DATA/Plant_Virus_Full.Info.tsv"     --ref "$DATA/Plant_Virus_Ref.nr.Info.tsv"     --outdir "$DATA" >> "$LOG" 2>&1     && echo "browser TSV split + gzip regenerated" | tee -a "$LOG"     || echo "WARNING: browser TSV split failed (non-fatal)" | tee -a "$LOG"

# Phase 5: 重建下游 BLAST 库（保持 /identify/ DB BLAST 与 Ref 同步）
if [ -n "${PVDB_MAKEBLASTDB:-}" ]; then
    MAKEBLASTDB="$PVDB_MAKEBLASTDB"
elif [ -x /opt/miniconda3/bin/makeblastdb ]; then
    MAKEBLASTDB=/opt/miniconda3/bin/makeblastdb
else
    MAKEBLASTDB="$(command -v makeblastdb 2>/dev/null || true)"
fi
BLAST_DB_DIR="${PVDB_BLAST_DB:-$(dirname "$REPO")/blast_db}"
if [ -n "$MAKEBLASTDB" ] && [ -x "$MAKEBLASTDB" ]; then
    echo "==== $(date) Rebuilding BLAST DB ====" | tee -a "$LOG"
    mkdir -p "$BLAST_DB_DIR"
    "$MAKEBLASTDB" \
        -in "$DATA/Plant_Virus_Ref.fasta" -dbtype nucl \
        -out "$BLAST_DB_DIR/plant_virus_ref" \
        -title "PlantVirusDB Reference (monthly)" >> "$LOG" 2>&1 \
        && echo "BLAST DB rebuilt" | tee -a "$LOG"
fi

# Phase 6: 重建 Identify 分类库（脚本内部：建到 .new -> 原子换库 -> 留 .prev -> 重启 API）
IDENTIFY_REBUILD="${PVDB_IDENTIFY_REBUILD:-$REPO/src/tools/identify/rebuild_identify_db.sh}"
if [ -x "$IDENTIFY_REBUILD" ]; then
    echo "==== $(date) Rebuilding Identify DB ====" | tee -a "$LOG"
    "$IDENTIFY_REBUILD" >> "$LOG" 2>&1 \
        && echo "Identify DB rebuilt" | tee -a "$LOG"
fi

# Phase 7: PAmiRDB 基因注解随检索刷新（有新病毒才下载重建，无新病毒秒退）
#   独立兜底：刷新失败只告警，不中断月度检索管线
if [ -n "${PVDB_PAMIRDB_DIR:-}" ]; then
    PAMIRDB_DIR="$PVDB_PAMIRDB_DIR"
elif [ -d /opt/pamirdb ]; then
    PAMIRDB_DIR=/opt/pamirdb
else
    PAMIRDB_DIR="$REPO/src/tools/pamirdb"
fi
if [ -f "$PAMIRDB_DIR/scripts/parse_genbank_cds.py" ]; then
    echo "==== $(date) Refreshing PAmiRDB gene annotations ====" | tee -a "$LOG"
    PAMIRDB_LOG="${PVDB_PAMIRDB_LOG:-$DIR/archive/pamirdb_fetch_missing.log}"
    mkdir -p "$(dirname "$PAMIRDB_LOG")"
    flock -n /var/lock/pamirdb_fetch_gb.lock \
        bash -c "cd '$PAMIRDB_DIR' && "$PYTHON" scripts/parse_genbank_cds.py --fetch-missing --exit-if-no-missing" \
        >> "$PAMIRDB_LOG" 2>&1 \
        && echo "PAmiRDB annotations refreshed" | tee -a "$LOG" \
        || echo "WARNING: PAmiRDB annotation refresh failed (non-fatal)" | tee -a "$LOG"
fi

# Phase 8a: 共享病毒名别名索引（/data/virus_aliases.json）—— 全站检索的
#   ICTV/NCBI 互查与模糊匹配都依赖它，必须与检索索引一起重建。
#   独立兜底：失败只告警，页面会退回纯子串匹配。
echo "==== $(date) Rebuilding virus name alias index ====" | tee -a "$LOG"
(cd "$REPO" && "$PYTHON" scripts/build_virus_alias_index.py >> "$LOG" 2>&1) \
    && echo "Virus alias index rebuilt (ICTV/NCBI/fuzzy)" | tee -a "$LOG" \
    || echo "WARNING: virus alias index rebuild failed (non-fatal)" | tee -a "$LOG"

# Phase 8a-bis: 病害-图层串联索引（/data/disease_layers_index.json）——
#   病害档案、跨页视图条与 Explorer 病毒档案的「关联图层」都依赖它。
#   必须排在别名索引之后（canonical name_map 来自 virus_aliases.json）。
echo "==== $(date) Rebuilding disease layers index ====" | tee -a "$LOG"
(cd "$REPO" && "$PYTHON" scripts/build_disease_layers_index.py >> "$LOG" 2>&1) \
    && echo "Disease layers index rebuilt" | tee -a "$LOG" \
    || echo "WARNING: disease layers index rebuild failed (non-fatal)" | tee -a "$LOG"

# Phase 7.9: 分离物实体层 PVDB-I（建库 + 静态页）
#   必须排在 Phase 8 之前：global_search_index 会收录 status=active 的实体。
#   ID 为内容哈希，重跑幂等；注册表 append-only，消失的组标 retired 而不回收 ID。
#   失败只告警：保留上一版实体页与索引，但日志明确标出。
#   默认按 GenBank 标题分组；设 PVDB_ISOLATE_QUALIFIERS=<sidecar.tsv> 可切到
#   /isolate 结构化字段（先跑 scripts/fetch_isolate_qualifiers.py 抓全量）。
#   切换会重新铸造 ID（旧 ID 标 retired），属于一次性重基线。
ISOLATE_QUAL_ARGS=""
if [ -n "${PVDB_ISOLATE_QUALIFIERS:-}" ]; then
    ISOLATE_QUAL_ARGS="--qualifiers ${PVDB_ISOLATE_QUALIFIERS}"
    echo "PVDB-I: using structured qualifiers from ${PVDB_ISOLATE_QUALIFIERS}" | tee -a "$LOG"
fi
echo "==== $(date) Rebuilding PVDB-I isolate index ====" | tee -a "$LOG"
(cd "$REPO" && "$PYTHON" src/db_builder/build_databases/build_isolate_index.py $ISOLATE_QUAL_ARGS >> "$LOG" 2>&1) \
    && echo "PVDB-I isolate index rebuilt" | tee -a "$LOG" \
    || echo "WARNING: PVDB-I isolate index rebuild failed (non-fatal)" | tee -a "$LOG"

echo "==== $(date) Rebuilding PVDB-I isolate pages ====" | tee -a "$LOG"
(cd "$REPO" && "$PYTHON" scripts/build_isolate_pages.py >> "$LOG" 2>&1) \
    && echo "PVDB-I isolate pages rebuilt" | tee -a "$LOG" \
    || echo "WARNING: PVDB-I isolate page rebuild failed (non-fatal)" | tee -a "$LOG"

# Phase 8: 门户全局检索索引（核心 global_search_index.json + 分片
#   global_search_corpus.json）随数据月更重建
#   独立兜底：失败只告警，不中断月度管线（检索框继续用上一版索引）
echo "==== $(date) Rebuilding global search index ====" | tee -a "$LOG"
(cd "$REPO" && "$PYTHON" scripts/build_global_index.py >> "$LOG" 2>&1) \
    && echo "Global search index rebuilt" | tee -a "$LOG" \
    || echo "WARNING: global search index rebuild failed (non-fatal)" | tee -a "$LOG"

# Phase 8-check: 首页检索 / AI 助手同步自检（2026-12）
#   校验 virus_pages 全实体可检索、新模块路由齐全、AI prompt 不再指向旧路由。
#   失败只告警，但会写进日志，避免「内容更新了、检索/AI 还停在上一版」。
echo "==== $(date) Checking search/AI sync ====" | tee -a "$LOG"
(cd "$REPO" && "$PYTHON" scripts/check_search_ai_sync.py >> "$LOG" 2>&1) \
    && echo "Search/AI sync check passed" | tee -a "$LOG" \
    || echo "WARNING: search/AI sync check failed (non-fatal)" | tee -a "$LOG"

# Phase 9: 蛋白功能/结构域注释层月度增量（H0：H1抓新增CDS→H2分family→H3结构域→H4重建+delta→H5体检）
#   默认关闭：PROTEIN_ANN=1 或存在 $DIR/.enable_protein_ann 标记文件才跑；失败只告警，不中断月度管线
if [ "${PROTEIN_ANN:-0}" = "1" ] || [ -f "$DIR/.enable_protein_ann" ]; then
    echo "==== $(date) Protein annotation incremental (H0) ====" | tee -a "$LOG"
    bash "$DIR/H0_run_incremental.sh" >> "$LOG" 2>&1 \
        && echo "Protein annotation layer refreshed" | tee -a "$LOG" \
        || echo "WARNING: protein annotation layer failed (non-fatal)" | tee -a "$LOG"
fi

# ── Phase 10: 下游模块刷新（2026-12-18）────────────────────────────────
# 轻量步骤默认开启：重启 virus-explorer（启动时加载 Full/Ref）+ 重建
# src/knowledge/virus_profiles / src/web/explore_hub / src/tools/wasm_consensus / src/tools/phylo_synteny。
# 重步骤按环境变量开启：PVDB_DOWNSTREAM_MAPS=1 / _OMICS=1 / _GLOBE=1 / _ORFANN=1。
# 仅当核心链路（U1 + merge_to_ref）成功时执行；所有失败只告警，不中断退出码。
# 设 PVDB_DOWNSTREAM=0 可整体关闭。
echo "==== $(date) Downstream module refresh ====" | tee -a "$LOG"
if [ "$U1_RC" -eq 0 ] && [ "$MERGE_RC" -eq 0 ] && [ "${PVDB_DOWNSTREAM:-1}" = "1" ]; then
    if [ -f "$DIR/downstream_refresh.sh" ]; then
        PVDB_LOG="$LOG" bash "$DIR/downstream_refresh.sh" >> "$LOG" 2>&1 \
            && echo "Downstream refresh done" | tee -a "$LOG" \
            || echo "WARNING: downstream refresh failed (non-fatal)" | tee -a "$LOG"
    else
        echo "WARNING: $DIR/downstream_refresh.sh missing; skip downstream refresh" | tee -a "$LOG"
    fi
else
    echo "SKIP downstream refresh: core rc U1=$U1_RC MERGE=$MERGE_RC PVDB_DOWNSTREAM=${PVDB_DOWNSTREAM:-1}" | tee -a "$LOG"
fi

# ── Phase 4.6: overrides 失联检查 (2026-11-22) ─────────────────────
# 注意：本脚本未开 pipefail，必须取 PIPESTATUS[0]；否则 `| tee` 的退出码恒 0，
# 后面的 || 告警永远不会触发。
echo "==== $(date) Overrides orphan check ====" | tee -a "$LOG"
if [ -f "$REPO/scripts/check_orphans.py" ]; then
    "$PYTHON" "$REPO/scripts/check_orphans.py" --strict 2>&1 | tee -a "$LOG"
    ORPHAN_RC=${PIPESTATUS[0]}
    if [ "$ORPHAN_RC" -ne 0 ]; then
        echo "WARNING: overrides 失联/过期 (rc=$ORPHAN_RC)，请复核 data/overrides.json；本轮继续。" | tee -a "$LOG"
    fi
else
    echo "WARNING: scripts/check_orphans.py 缺失，跳过 overrides 检查" | tee -a "$LOG"
fi

# 2026-11-23 审查修复：任一核心阶段失败都让 cron 看到非零退出码，
# 否则失败被吞、监控只能靠日志里的 ERROR 行。
if [ "${FAILED:-0}" -ne 0 ]; then
    echo "==== $(date) Update finished WITH FAILURES (exit 1) ====" | tee -a "$LOG"
    exit 1
fi
echo "==== $(date) Update complete ====" | tee -a "$LOG"
