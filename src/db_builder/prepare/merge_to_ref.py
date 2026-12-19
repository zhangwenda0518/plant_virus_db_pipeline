#!/usr/bin/env python3
"""
merge_to_ref.py — 增量记录合并到 Plant_Virus_Ref 参考集 (通用版)
每次增量更新后运行, 自动比较新旧记录并更新 Ref
"""

import polars as pl, os, re, sys, csv
from datetime import datetime

# 数据目录默认为服务器路径; 本机运行可设环境变量 PVDB_DATA_DIR 覆盖
# 默认取本仓库 data/site（可用 PVDB_DATA_DIR 覆盖）；不再硬编码 /opt 服务器路径
DATA_DIR = os.environ.get("PVDB_DATA_DIR",
                         os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "data", "site"))

# 2026-09-27 修复: 基因级记录("complete cds/gene(s)")不得凭 Nuc_Completeness 字段算作
# complete —— NCBI 上游元数据本身有此误标(294 条基因级 RefSeq 曾借此混入参考集)。
# 标题与字段冲突时以标题为准; 同级之内以更长者优先(长度项),
# 防止 615 nt 基因记录靠 RefSeq 加成击败 6,116 nt 完整基因组(实例: Tymovirus belladonnae)。
_GENE_LEVEL_RE = re.compile(r"complete\s+cds|complete\s+coding|complete\s+genes?\b|\bgene\b|\bgenes\b", re.IGNORECASE)
_PARTIAL_RE = re.compile(r"partial", re.IGNORECASE)
_COMPLETE_OK_RE = re.compile(r"complete\s+genome|complete\s+sequence|complete\s+segment", re.IGNORECASE)


def effective_completeness(row):
    title = str(row.get("GenBank_Title", "") or "")
    if _PARTIAL_RE.search(title):
        return "partial"
    # 基因级标题(泛 \bgene\b 信号)不得算 complete, 但标题同时声明 complete genome 除外
    if _GENE_LEVEL_RE.search(title) and not _COMPLETE_OK_RE.search(title):
        return "fragment"
    return str(row.get("Nuc_Completeness", "") or "").lower().strip()


def completeness_score(row):
    c = effective_completeness(row)
    return 10 if c == "complete" else (1 if c == "partial" else 0)

def parse_date(date_str):
    if not date_str or str(date_str).strip() == "": return datetime(1900,1,1)
    for fmt in ["%Y-%m-%d","%d-%b-%Y","%Y/%m/%d"]:
        try: return datetime.strptime(str(date_str).strip(), fmt)
        except: pass
    return datetime(1900,1,1)

def record_length(rec):
    try:
        return int(float(str(rec.get("Length", "0")) or 0))
    except ValueError:
        return 0

def rank_record(rec):
    score = completeness_score(rec) * 1_000_000   # 完整度: complete >> partial/unknown/fragment
    score += min(record_length(rec), 100_000)     # 同级之内越长越优(长度项压过年份与 RefSeq 加成)
    acc = str(rec.get("Accession",""))
    if acc.startswith("NC_") or acc.startswith("AC_"): score += 100
    dt = parse_date(rec.get("Release_Date",""))
    if dt.year > 1900: score += (2026 - dt.year) * 10
    return score

def is_segmented(seg):
    if not seg or str(seg).strip() in ("","None","PENDING_CLASSIFY","PENDING_VMR"): return False
    return bool(re.match(r'(RNA|DNA[ -]?[AB]?|[LMS]|Seg\d|dsRNA)', str(seg).strip(), re.IGNORECASE))

def is_segmented_rec(rec):
    """2026-09-27 修复: 节段判定优先看 Category(F2 的权威标记, 3,664 条 Segmented_*),
    其次才是 Segment/Segment_std 字段 —— 参考集 4,858 条的 Segment 字段为空,
    旧逻辑只看该字段导致节段物种被当单基因组处理(补段/替换路径全走错)。"""
    if str(rec.get("Category", "") or "").startswith("Segmented"):
        return True
    return is_segmented(rec.get("Segment") or rec.get("Segment_std"))

# Load
full = pl.read_csv(os.path.join(DATA_DIR, "Plant_Virus_Full.Info.tsv"), separator="\t", infer_schema_length=0)
ref = pl.read_csv(os.path.join(DATA_DIR, "Plant_Virus_Ref.Info.tsv"), separator="\t", infer_schema_length=0)
print(f"Full: {full.height:,}  Ref: {ref.height:,}")

ref_taxids = set(ref["Taxid"].drop_nulls().cast(pl.Utf8).unique().to_list())
ref_accs = set(ref["Accession"].to_list())

# Only process records not already in Ref
new_to_ref = full.filter(~pl.col("Accession").is_in(ref_accs))
print(f"New records to consider: {new_to_ref.height:,}")

def _seg_key(rec):
    """节段类型归一化(与 refinfo/common.norm_seg 同口径): 用于识别『该物种尚缺哪种节段』。
    2026-09-27 扩展: 功能命名(RNAREP/RNATGB/RNACP)、组件别名(ACOMPONENT 等)、
    分离株变体后缀(RNA3A→RNA3, DNAC1→DNA-C)、卫星标签(SAT:* 单列)。"""
    s = str(rec.get("Segment_std") or rec.get("Segment") or "").strip().upper()
    for ch in (" ", "_", "-"):
        s = s.replace(ch, "")
    if not s:
        return "(未标注)"
    if s.startswith("SAT"):
        return "SAT:" + s
    if s == "RNAREP": return "RNA1"
    if s == "RNATGB": return "RNA2"
    if s == "RNACP": return "RNA3"
    m = re.match(r"RNA(\d+)[AB]$", s)
    if m: return f"RNA{m.group(1)}"
    m = re.match(r"DNA([RSCMN])(\d)$", s)
    if m: return f"DNA-{m.group(1)}"
    m = re.match(r"DNAU(\d)$", s)
    if m: return f"DNA-U{m.group(1)}"
    if s in ("A", "DNAA", "COMPONENTA", "ACOMPONENT", "DNA1"): return "DNA-A"
    if s in ("B", "DNAB", "COMPONENTB", "BCOMPONENT", "DNA2"): return "DNA-B"
    if s.startswith("COMPONENT") and len(s) > 9 and s[9:].isalpha(): return f"DNA-{s[9:]}"
    if s.startswith("BBTV") and len(s) > 4 and s[4:].isalpha(): return f"DNA-{s[4:]}"
    if s in ("S", "DNAS", "SMALL"): return "DNA-S"
    if s in ("M", "DNAM", "MEDIUM"): return "DNA-M"
    if s in ("L", "DNAL", "LARGE"): return "DNA-L"
    if s.startswith("RNA") and s[3:].isdigit(): return f"RNA{int(s[3:])}"
    if s.isdigit(): return f"RNA{int(s)}"
    if s.startswith("DNA") and s[3:].isalpha(): return f"DNA-{s[3:]}"
    return s


new_rows = []
replaced = 0; added = 0; kept = 0; topup = 0

# Process existing Ref taxids: check for better replacements
for tid in ref_taxids:
    old_recs = ref.filter(pl.col("Taxid").cast(pl.Utf8) == tid)
    new_recs = new_to_ref.filter(pl.col("Taxid").cast(pl.Utf8) == tid)

    if new_recs.height == 0:
        for row in old_recs.iter_rows(named=True): new_rows.append(dict(row))
        kept += old_recs.height
        continue

    old_best = max(old_recs.iter_rows(named=True), key=rank_record)
    new_best = max(new_recs.iter_rows(named=True), key=rank_record)

    if is_segmented_rec(old_best):
        # 2026-09-27 修复: 节段病毒只增不删(旧逻辑按 best 整组替换会丢已收录节段)。
        # 补段 = 只补「该 taxid 参考集尚缺的节段类型」里最优的一条干净 complete 记录;
        # 已有节段类型的新分离株不收, 避免参考集被同种多分离株灌水。
        have = {_seg_key(r) for r in old_recs.iter_rows(named=True)}
        best_missing = {}
        for row in new_recs.iter_rows(named=True):
            if effective_completeness(row) != "complete":
                continue
            if "defective" in str(row.get("GenBank_Title", "")).lower():
                continue  # 缺陷分子不是基因组节段, 不作为补段候选
            k = _seg_key(row)
            if k in have or k == "(未标注)":
                continue
            if k not in best_missing or rank_record(row) > rank_record(best_missing[k]):
                best_missing[k] = row
        for row in old_recs.iter_rows(named=True):
            new_rows.append(dict(row))
        for row in best_missing.values():
            row = dict(row)
            # 补段记录来自全量集(无 Category 列), 按其 complete 属性标记
            row["Category"] = row.get("Category") or "Segmented_Complete"
            new_rows.append(dict(row)); topup += 1
    else:
        # 2026-10-03 体检修复: 旧实现只追加 old_best(或 new_best) 一条, 同 TaxID 其余行被
        # 静默丢弃(与节段分支"只增不删"不一致, 且丢行不进日志)。现在保留全部旧行。
        # 2026-11-12 修复: 原实现「替换」只 append 新行(170)，随后又无条件保留
        # 全部旧行(171-172)，被替换的那条从不移除 —— 每替换一次净增 1 行。
        # 实测：去重后 8,709 行 → 一次 merge 报「替换 25」却输出 8,734 行。
        # 现改为：替换成功时在保留旧行时跳过 old_best，保证 1 换 1。
        _replaced_acc = None
        if rank_record(new_best) > rank_record(old_best):
            nb = dict(new_best)
            # 注释列继承: 全量集记录无 VMR/Category 列, 而被替换的旧行已带注释 ——
            # 不继承的话每次替换都会制造一批"无属无名"行(2026-09-27)
            for c in ("VMR_Species", "VMR_Family", "VMR_Genus", "Virus name(s)",
                      "Virus GENBANK accession", "Genome coverage"):
                if not (nb.get(c) or "").strip():
                    nb[c] = old_best.get(c, "")
            if not (nb.get("Category") or "").strip():
                nb["Category"] = (("Segmented_" if is_segmented_rec(nb) else "NonSegmented_")
                                  + ("Complete" if effective_completeness(nb) == "complete" else "Other_Partial"))
            new_rows.append(nb); replaced += 1
            _replaced_acc = (old_best.get("Accession") or "").strip()
        for row in old_recs.iter_rows(named=True):
            if _replaced_acc and (row.get("Accession") or "").strip() == _replaced_acc:
                continue
            new_rows.append(dict(row)); kept += 1

# ── 新 taxid 的植物准入闸门 (2026-11-12) ─────────────────────────────
# 背景: 原实现对新 taxid 无任何宿主/分类学校验，Full 里有什么就收什么。
# 2026-11-12 体检发现 Full 混入 146 条哺乳动物宿主记录（全部 2026 年 release）：
#   SFTSV(PW/PZ)、Human astrovirus、Mamastrovirus、Heartland virus、
#   Onega/Mukawa/Sara tick phlebovirus、Zika、Betanodavirus epinepheli(鱼)、
#   Chlorovirus(藻)、European bat lyssavirus、Varicellovirus suidalpha1 等。
# 直接重跑 merge 会把这批人畜/藻类病毒注入植物病毒库（实测 106 条待入中
# 仅 4 条在植物基线内）。故在「新 taxid」入口加闸门。
#
# 判据（VMR 权威优先，其次宿主证据）：
#   1) 物种在 VMR → 看 Host source：含 plants（含 plants (S)）才放行，否则拦；
#   2) 不在 VMR（未分类新病毒）→ 看 GenBank /host：
#        任一条记录宿主命中非植物黑名单 → 拦；
#        否则放行，并在报告中标 host_unverified 供复核。
# 只作用于「新 taxid」，既有 Ref 物种不受影响（避免改变已发布数据的构成）。
VMR_HOST = {}
_vmr_path = os.path.join(DATA_DIR, "VMR_MSL41.txt")
if os.path.isfile(_vmr_path):
    with open(_vmr_path, encoding="utf-8", errors="replace") as _f:
        _rd = csv.DictReader(_f, delimiter="\t")
        for _r in _rd:
            _sp = (_r.get("Species") or "").strip()
            _hs = (_r.get("Host source") or "").strip()
            if not _hs:
                continue
            # 双名（Species）与俗名（Virus name(s)，分号分隔）都建索引：
            # NCBI 常给俗名（Heartland virus），ICTV 给双名（Bandavirus heartlandense），
            # 只按 Species 精确匹配会漏掉大批动物病毒 → 曾让 3 条 Heartland 蒙混过关。
            _keys = []
            if _sp:
                _keys.append(_sp)
            for _alias in (_r.get("Virus name(s)") or "").split(";"):
                _alias = _alias.strip()
                if _alias:
                    _keys.append(_alias)
            for _k in _keys:
                if _k not in VMR_HOST:
                    VMR_HOST[_k] = _hs
else:
    print(f"⚠ 未找到 {_vmr_path}，新 taxid 闸门退化为「仅宿主黑名单」")

# 非植物宿主黑名单（哺乳/鸟/鱼/节肢媒介/藻/细菌）
_NONPLANT_HOST = (
    "homo sapiens", "human", "patient", "mus musculus", "rattus", "bos taurus",
    "cattle", "sus scrofa", "pig", "gallus", "canis", "dog", "felis", "equus",
    "horse", "ixodes", "haemaphysalis", "dermacentor", "aedes", "anopheles",
    "culex", "mosquito", "tick", "epinephelus", "monopterus", "danio",
    "chlorella", "chlamydomonas", "micromonas", "ostreococcus",
    "escherichia", "staphylococcus", "pseudomonas", "bacillus", "salmonella",
    "rhombomys", "cnephaeus", "pteropus", "cricetulus",
)


def _host_is_nonplant(host: str) -> bool:
    h = (host or "").strip().lower()
    return bool(h) and any(k in h for k in _NONPLANT_HOST)


def plant_gate(species: str, recs: list) -> tuple:
    """返回 (是否放行, 判定依据)。仅对「新 taxid」调用。"""
    hs = VMR_HOST.get(species, "")
    if hs:
        if "plant" in hs.lower():
            return True, "VMR:" + hs
        return False, "VMR:" + hs
    bad = [r.get("Host", "") for r in recs if _host_is_nonplant(r.get("Host", ""))]
    if bad:
        return False, "host:" + str(bad[0])[:40]
    return True, "host_unverified"


# 已知属名集合（用于识别「属级 taxid」：物种字段被填成属名的情况）
_KNOWN_GENERA = {
    str(g).strip() for g in ref["VMR_Genus"].to_list()
    if str(g or "").strip()
} if "VMR_Genus" in ref.columns else set()

# Process new taxids
new_taxids = set(new_to_ref["Taxid"].drop_nulls().cast(pl.Utf8).unique().to_list()) - ref_taxids
gate_blocked, gate_report = [], []
for tid in new_taxids:
    recs = new_to_ref.filter(pl.col("Taxid").cast(pl.Utf8) == tid)
    _recs_l = list(recs.iter_rows(named=True))
    _sp = (_recs_l[0].get("Species_ICTV") or _recs_l[0].get("Species") or "").strip() if _recs_l else ""
    # 2026-11-12: 拒绝「属级 taxid」。Full 里存在 Species_NCBI 只有属名（如
    # "Tobamovirus"，taxid 12234）而 Species_ICTV 为空的行 —— 它是属级节点，
    # 没有物种身份，收进来会在 Ref 里造出 Species_ICTV 为空的行（曾被人工剔除
    # S68164，之后又被 merge 重新带回）。判定：Species_ICTV 空 且 Species_NCBI 无空格。
    _ncbi = (_recs_l[0].get("Species_NCBI") or "").strip() if _recs_l else ""
    # 2026-11-12: 拒绝「属级 taxid」。Full 里存在把属名填进物种字段的行
    # （如 taxid 12234 的 Species_NCBI/Species_ICTV 都是 "Tobamovirus"，
    #  另有 S68164.1 的 Species_ICTV 为空），收进来会在 Ref 里造出无物种身份的行
    # —— 该行曾被人工剔除后又被 merge 带回。
    # 判定用「名称等于已知属名」而非「无空格」，避免误伤真实的单词种名。
    if (not _sp or _sp in _KNOWN_GENERA) and (_ncbi in _KNOWN_GENERA or not _ncbi):
        gate_blocked.append({"Taxid": tid, "Species": _sp or _ncbi,
                             "Reason": "genus-level taxid", "N": len(_recs_l)})
        continue
    _ok, _why = plant_gate(_sp, _recs_l)
    if not _ok:
        gate_blocked.append({"Taxid": tid, "Species": _sp, "Reason": _why,
                             "N": len(_recs_l)})
        continue
    if _why == "host_unverified":
        gate_report.append({"Taxid": tid, "Species": _sp, "Reason": _why,
                            "N": len(_recs_l)})
    if any(is_segmented(r.get("Segment","")) for r in _recs_l):
        # 节段病毒新 taxid: 只收干净 complete 记录
        # 2026-11-12 修复: 原实现把该 taxid 下所有 complete 记录全收，未按段去重 ——
        # 实测 Orthotospovirus tomatomaculae 一次涌入 46 条冗余（3 个段 × 十几株）、
        # Begomovirus manihotiscameroonense 涌入 28 条 DNA-B。冗余参考会让 reads
        # 被 EM 拆分到多株，单株覆盖度骤降，可能跌破检出阈值。
        # 现按 Segment_std 去重，每段保留 rank_record 最高的一条；段名缺失者共用
        # 一个键，只保留最优的一条。
        kept_recs = [r for r in _recs_l if effective_completeness(r) == "complete"]
        by_seg = {}
        for row in kept_recs:
            # 复用本文件既有的段身份归一 _seg_key（RNA1/S1/1 等归到同一键）
            k = _seg_key(row)
            if k not in by_seg or rank_record(row) > rank_record(by_seg[k]):
                by_seg[k] = row
        for row in by_seg.values():
            row = dict(row); row["Category"] = row.get("Category") or "Segmented_Complete"
            new_rows.append(row); added += 1
    else:
        best = max(_recs_l, key=rank_record)
        best = dict(best)
        if not (best.get("Category") or "").strip():
            best["Category"] = (("Segmented_" if is_segmented_rec(best) else "NonSegmented_")
                                + ("Complete" if effective_completeness(best) == "complete" else "Other_Partial"))
        new_rows.append(best); added += 1

if gate_blocked:
    print(f"\n🛡 植物准入闸门拦截 {len(gate_blocked)} 个新 taxid（非植物宿主）:")
    from collections import Counter as _C
    for tx, n in _C(x["Reason"].split(":")[0] for x in gate_blocked).most_common():
        print(f"   - {tx}: {n} 个 taxid")
    for x in gate_blocked[:8]:
        print(f"     {x['Taxid']:<10} {x['Species'][:46]:<48} {x['Reason'][:30]}")
    if len(gate_blocked) > 8:
        print(f"     … 其余 {len(gate_blocked)-8} 个见 gate_report")
if gate_report:
    print(f"ℹ️ 宿主未证实、已放行待复核: {len(gate_report)} 个新 taxid")


# ── 出口污染过滤 (2026-11-12) ────────────────────────────────────────
# 入口闸门 plant_gate() 只作用于「新 taxid」，而实测有 12 条人/蜱/鱼病毒
# （Human astrovirus 1/3/8、Porcine astrovirus 2、Dabieshan tick virus、
#  Qingdao tick uukuvirus、Amparafaravola/Bouar phasma-like virus、
#  Betanodavirus sp.、Nodaviridae sp.、Phenuiviridae sp.）通过
# **已有 taxid 的替换/补段分支**绕过了闸门进入 Ref。
# 这里在写盘前做一次统一过滤：宿主命中非植物黑名单「且」该记录无植物科归属
# （VMR_Family 不在 Ref 已出现的科集合里）时丢弃；若种名含植物属名则保留
# （如 Solanum melongena …、Triticum polonicum … 这类在昆虫/家畜样本中测到的植物病毒）。
_PLANT_FAMS = {str(f).strip() for f in ref["VMR_Family"].to_list() if str(f or "").strip()}
_PLANT_HINTS = ("solanum", "triticum", "vitis", "oryza", "zea", "glycine", "nicotiana",
                "brassica", "citrus", "malus", "prunus", "capsicum", "cucumis",
                "gossypium", "manihot", "ipomoea", "beta vulgaris", "lactuca")


def _is_contaminant(row) -> bool:
    if not _host_is_nonplant(row.get("Host", "")):
        return False
    fam = (row.get("VMR_Family") or "").strip()
    if fam and fam in _PLANT_FAMS:
        return False
    name = ((row.get("Species_ICTV") or "") + " " + (row.get("Species_NCBI") or "")).lower()
    if any(h in name for h in _PLANT_HINTS):
        return False
    return True


_dropped = [r for r in new_rows if _is_contaminant(r)]
if _dropped:
    new_rows = [r for r in new_rows if not _is_contaminant(r)]
    print(f"\n🛡 出口污染过滤: 丢弃 {len(_dropped)} 条（非植物宿主 + 无植物科归属）")
    for r in _dropped[:6]:
        print(f"     {r.get('Accession','')}  {str(r.get('Species_ICTV') or r.get('Species_NCBI') or '')[:40]}"
              f"  host={str(r.get('Host') or '')[:24]}")

print(f"Kept: {kept}  Replaced: {replaced}  Added: {added}  SegmentTopUp: {topup}  Total: {len(new_rows)}")
# 2026-11-15: 机器可读标记——monthly_update.sh 的月度状态卡片 new_taxids 字段从这行解析。
# 口径 = 真正落入 Ref 的新 taxid 数（过准入闸门 + 出口污染过滤后的存活者）。
_accepted_new_taxids = {str(r.get("Taxid") or "").strip() for r in new_rows} & new_taxids
print(f"NEW_REF_TAXIDS: {len(_accepted_new_taxids)}")

# 2026-10-03 体检修复: 输出行数 vs 输入行数对账 (丢行必须显式暴露, 不得静默)
# 2026-11-12 修正: 「替换」已改为 1 换 1（旧行不再保留），故不计入预期增量；
# 原公式 + replaced 会把正常替换误报为丢行（实测 8,709+25 报不一致）。
_expected_total = ref.height + added + topup - len(_dropped)
if len(new_rows) != _expected_total:
    print(f"⚠️ 对账不一致: 输出 {len(new_rows):,} 行 != Ref输入 {ref.height:,} "
          f"+ 新增 {added} + 补段 {topup} = {_expected_total:,}（替换 {replaced} 为 1 换 1）")
else:
    print(f"✅ 对账: Ref输入 {ref.height:,} 行 + 新增 {added} + "
          f"补段 {topup} → 输出 {len(new_rows):,} 行（替换 {replaced}，1 换 1；丢行 0）")
print(f"   候选池: Full {full.height:,} 行中 Ref 未收录 {new_to_ref.height:,} 行")

# Align schema and write
ref_cols = list(ref.columns)
uniform = [{c: r.get(c,"") for c in ref_cols} for r in new_rows]
ref_df = pl.DataFrame(uniform, schema={c: pl.Utf8 for c in ref_cols})

# 2026-09-27: 补段记录来自全量集(无 VMR 注释列) —— 用同物种(Species_ICTV)已有记录回填,
# 避免新增行成为"无属无名"的裸行
_vmr_cols = ["VMR_Species", "VMR_Family", "VMR_Genus", "Virus name(s)"]
_sib = (ref_df.filter((pl.col("VMR_Genus").fill_null("") != "") & (pl.col("Species_ICTV").fill_null("") != ""))
        .unique(subset=["Species_ICTV"], keep="first")
        .select(["Species_ICTV"] + _vmr_cols)
        .rename({c: c + "_sib" for c in _vmr_cols}))
if _sib.height:
    ref_df = (ref_df.join(_sib, on="Species_ICTV", how="left")
              .with_columns([
                  # 空字符串也算"无注释"(全量集来的行是 "" 而非 null, coalesce 不认空串)
                  pl.when(pl.col(c).fill_null("").str.len_chars() == 0)
                    .then(pl.col(c + "_sib")).otherwise(pl.col(c)).alias(c)
                  for c in _vmr_cols])
              .drop([c + "_sib" for c in _vmr_cols]))

# 2026-12-07: new rows can be Segmented_* with no segment label. The
# fail-loud self-check below runs inside this script, before the monthly
# Phase 4.5 repair, so such rows would block the whole merge. Mark them
# "unknown" (same policy as audit/repair_ref_info.py D3) and normalize the
# legacy literal "None" sentinel before writing.
if "Segment" in ref_df.columns:
    _blank = ["", "None", "null", "nan"]
    _both_blank = (
        pl.col("Category").fill_null("").str.starts_with("Segmented_")
        & pl.col("Segment").fill_null("").is_in(_blank)
        & (pl.col("Segment_std").fill_null("").is_in(_blank)
           if "Segment_std" in ref_df.columns else pl.lit(True))
    )
    ref_df = ref_df.with_columns(
        pl.when(_both_blank).then(pl.lit("unknown"))
          .otherwise(pl.col("Segment")).alias("Segment")
    )
    if "Segment_std" in ref_df.columns:
        ref_df = ref_df.with_columns(
            pl.when(pl.col("Segment_std").fill_null("").is_in(["None", "null", "nan"]))
              .then(pl.lit("")).otherwise(pl.col("Segment_std")).alias("Segment_std")
        )

out = os.path.join(DATA_DIR, "Plant_Virus_Ref.Info.tsv")
# 2026-11-12: os.rename 在目标已存在时于 Windows 抛 FileExistsError(183)，
# 月度任务重跑/补跑会直接崩在写盘前。改用 os.replace（跨平台覆盖语义）。
if os.path.exists(out): os.replace(out, out + ".bak")
ref_df.write_csv(out, separator="\t")

# Rebuild Ref FASTA
# 2026-11-12 修复: Info 里的 Accession 带版本号（AF028004.1），而 Full.FASTA 的
# 头部有相当一部分不带版本号（>AF028004）。原判断 `acc in ref_accs_new or
# acc.split(".")[0] in ref_accs_new` 右侧仍在版本化集合里找无版本名，恒为 False，
# 导致这些序列被静默丢弃（实测一次 merge 后 Ref.FASTA 少 247 条，Info 仍有对应行）。
ref_accs_new = set(ref_df["Accession"].to_list())
ref_accs_base = {a.split(".")[0] for a in ref_accs_new}
fasta_in = os.path.join(DATA_DIR, "Plant_Virus_Full.fasta")
fasta_out = os.path.join(DATA_DIR, "Plant_Virus_Ref.fasta")
if os.path.exists(fasta_out): os.replace(fasta_out, fasta_out + ".bak")

k = 0
with open(fasta_out, "w", encoding="utf-8") as out:
    cur = []; acc = None; keep = False
    with open(fasta_in, encoding="utf-8") as f:
        for line in f:
            if line.startswith(">"):
                if keep and cur: out.write("".join(cur)); k += 1
                cur = [line]; acc = line[1:].split()[0]
                keep = acc in ref_accs_new or acc.split(".")[0] in ref_accs_base
            else: cur.append(line)
        if keep and cur: out.write("".join(cur)); k += 1

print(f"Ref FASTA: {k} records")

# ── 产物自检 (2026-11-12) ─────────────────────────────────────────────
# 背景: U1 增量入库不写 Category，而本脚本只在「新记录」路径补 Category
# (:167-169 / :187-189)，已存在的空值行走 :171-172 原样保留 → 空值永久滞留。
# 2026-11-12 体检在 Ref 中发现 265 条 Category 空、8 条 NonSegmented 却带段标签、
# 57 条判分段却无段标签。这些缺陷静默通过，直到人工体检才暴露。
# 此处 fail loud：发现即非零退出，提示跑 repair_ref_info.py。
_bad_cat = ref_df.filter(
    pl.col("Category").is_null()
    | (pl.col("Category") == "")
    | pl.col("Category").str.starts_with("PENDING")
)
_bad_seg = ref_df.filter(
    pl.col("Category").str.starts_with("Segmented_")
    & (pl.col("Segment").fill_null("") == "")
    & (pl.col("Segment_std").fill_null("") == "")
) if "Segment_std" in ref_df.columns else pl.DataFrame()
_bad_non = ref_df.filter(
    pl.col("Category").str.starts_with("NonSegmented_")
    & ((pl.col("Segment").fill_null("") != "") | (pl.col("Segment_std").fill_null("") != ""))
) if "Segment_std" in ref_df.columns else pl.DataFrame()

_issues = [("Category 为空", _bad_cat.height),
           ("Segmented 无段标签", _bad_seg.height if _bad_seg.height else 0),
           ("NonSegmented 带段标签", _bad_non.height if _bad_non.height else 0)]
if any(n for _, n in _issues):
    print("\n⚠️ 产物自检未通过:")
    for name, n in _issues:
        if n:
            print(f"   - {name}: {n} 条")
    _info_path = os.path.join(DATA_DIR, "Plant_Virus_Ref.Info.tsv")
    print("   修复: python src/db_builder/prepare/audit/repair_ref_info.py "
          f"--info {_info_path} --apply --inplace")
    print("   （写入已发生，但退出码非零以避免下游静默消费缺陷数据）")
    raise SystemExit(3)
print("✅ 产物自检通过: Category 完整、节段标签与分类一致")

print("Done")
