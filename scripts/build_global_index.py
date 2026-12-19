#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_global_index.py — 门户全局检索索引构建

聚合各模块可检索实体为两份文件：
  data/site/global_search_index.json   核心（病毒/病害/疫情/检疫/模块/结构/化合物/宿主）
  data/site/global_search_corpus.json  懒加载分片（文献/基因，约 3.8 MB）
供门户检索框先拉核心、空闲时再拉分片，降低首屏等待。

实体轴与主键：病毒物种（Species_Canonical，别名归一复用流水线产物）。
其余模块（结构/引物/照片/文献/OneKP/PamirDB）按名字解析回物种轴后，
把计数折叠进物种记录；无法归并的实体以独立类型入索引。

用法：
    python scripts/build_global_index.py

输入源（缺失时跳过并在 meta.sources 标记）：
    data/site/Plant_Virus_Ref.Info.tsv          物种轴 + 别名（Species_Canonical）
    data/site/Plant_Virus_Full.Info.tsv         全量序列计数
    data/site/virus_pages/index.json            静态病毒档案（2023 ICTV 双名/中文名/别名）
    data/site/pvdcdb_diseases.json              PVDCDB 病害实体（4,588）
    data/site/virus_regulatory_status.json      检疫状态（病毒 × 辖区）
    data/site/outbreak_context.json             官方疫情/预警（仅 official tier）
    data/site/control_index_v2.json             防控措施（计数折叠进病毒记录）
    src/tools/uniprot_structures/structures_index.tsv   3D 结构
    data/site/primers/primer_reference.tsv      引物（按 Species 聚合对数）
    data/site/unified_gallery.json              症状照片
    src/knowledge/literature_tracker/web/data/data.json     文献（virus_name 的 (ACRO) 反哺缩写别名）
    src/web/site/genes/data/{NLR_all,UPS_all,sRNA_all,miRNA_genes}.tsv   抗病毒基因
    data/site/antivirals.json                   抗病毒化合物（/genes/#avc）
    src/web/site/eve/data/eve_landscape.json            EVE 宿主科
    src/tools/pamirdb/data/pamirdb.sqlite              PV-miRNA
    src/tools/onekp_virus/all_viruses.best.summary.tsv OneKP 病毒检出（UTF-16）

深链 URL 约定（2026-12）：/explore/ 取代 /explorer/；单病毒用
/viruspage/?name= 与 /virus/<slug>/；旧 /species/、/vector/ 不再生成。
"""
import csv
import json
import os
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "site" / "global_search_index.json"
OUT_CORPUS = ROOT / "data" / "site" / "global_search_corpus.json"
# 2026-12: 文献/基因占索引 60% 的体积，拆成第二片懒加载；首屏只拉核心
# （病毒/病害/疫情/检疫/模块/结构/化合物/宿主/PV-miRNA）。
CORPUS_TYPES = {"paper", "gene"}

TYPE_ORDER = ["virus", "isolate", "family", "module", "disease", "outbreak", "regulation",
              "structure", "primer", "paper", "gene", "photo", "compound",
              "host", "pamir"]

# 常用缩写 → NCBI 物种名（人工维护的最小集；文献 (ACRO) 模式会自动补充更多）。
# 构建时若对应物种在库中找不到会打印告警，便于修剪。
MANUAL_ACRONYMS = {
    "TMV": "Tobacco mosaic virus", "CMV": "Cucumber mosaic virus",
    "TuMV": "Turnip mosaic virus", "PVY": "Potato virus Y",
    "PVX": "Potato virus X", "PVA": "Potato virus A",
    "PVM": "Potato virus M", "PVS": "Potato virus S",
    "PPV": "Plum pox virus", "TEV": "Tobacco etch virus",
    "LMV": "Lettuce mosaic virus", "ZYMV": "Zucchini yellow mosaic virus",
    "WMV": "Watermelon mosaic virus", "MDMV": "Maize dwarf mosaic virus",
    "SCMV": "Sugarcane mosaic virus", "SrMV": "Sorghum mosaic virus",
    "BYMV": "Bean yellow mosaic virus", "CYVV": "Clover yellow vein virus",
    "ToMV": "Tomato mosaic virus", "ToLCV": "Tomato leaf curl virus",
    "TYLCV": "Tomato yellow leaf curl virus", "PepMV": "Pepino mosaic virus",
    "TSWV": "Tomato spotted wilt virus", "INSV": "Impatiens necrotic spot virus",
    "GRSV": "Groundnut ringspot virus", "TCSV": "Tomato chlorotic spot virus",
    "BYDV": "Barley yellow dwarf virus", "RSV": "Rice stripe virus",
    "RDV": "Rice dwarf virus", "RYMV": "Rice yellow mottle virus",
    "CaMV": "Cauliflower mosaic virus", "BCTV": "Beet curly top virus",
    "BSCTV": "Beet severe curly top virus", "GFLV": "Grapevine fanleaf virus",
    "ArMV": "Arabis mosaic virus", "TRV": "Tobacco rattle virus",
    "PMMoV": "Pepper mild mottle virus", "MSV": "Maize streak virus",
    "WDV": "Wheat dwarf virus", "CTV": "Citrus tristeza virus",
    "CGMMV": "Cucumber green mottle mosaic virus", "AMV": "Alfalfa mosaic virus",
    "TAV": "Tomato aspermy virus", "PNRSV": "Prunus necrotic ringspot virus",
    "ApMV": "Apple mosaic virus", "ToBRFV": "Tomato brown rugose fruit virus",
    "WSMV": "Wheat streak mosaic virus",
}

# 传统名 → 库内物种名（管线数据已被新命名归一、传统名不存在时的手工桥，可继续扩充）
MANUAL_NAME_ALIASES = {
    "Alfalfa mosaic virus": "Alfamovirus AMV",
}

# 门户模块目录 — 与 src/web/site/lib/site-nav.js (v4.35) + src/web/site/index.html 卡片保持同口径。
# 每条：(英文名, 检索别名, URL, 分组)。子页面单独成条，保证「检疫 / SRA /
# 任务中心 / 国家维度」这类新入口能被首页检索框直接命中；新增模块时同步此表。
MODULES = [
    # —— 门户与探索 ——
    ("Plant Virus Database Portal", ["门户", "首页", "portal", "home"], "/", "Portal"),
    ("Explore by Dimension", ["按维度探索", "探索", "explore", "dimension", "维度"], "/explore/", "Explore"),
    ("Explore by Country", ["按国家探索", "国家", "地区", "country", "region", "地理"], "/explore/countries/", "Explore"),
    ("Explore by Time", ["按时间探索", "年份", "时间", "time", "year", "年代"], "/explore/time/", "Explore"),
    ("Explore by Host", ["按宿主探索", "宿主", "寄主", "host", "plant"], "/explore/hosts/", "Explore"),
    ("Explore by Molecular Type", ["分子类型", "genome", "DNA", "RNA"], "/explore/genome/", "Explore"),
    ("Explore by Genome Structure", ["节段", "分节段", "segmented", "structure"], "/explore/structure/", "Explore"),
    ("Explore by Symptom", ["症状", "symptom", "symptoms"], "/explore/symptoms/", "Explore"),
    ("Explore by Taxonomy", ["科属", "分类", "taxonomy", "family", "genus"], "/explore/taxonomy/", "Explore"),
    ("Explore by Vector", ["媒介", "vector", "transmission"], "/explore/vectors/", "Explore"),
    ("Explore by Transmission Mode", ["传播方式", "transmission", "mode"], "/explore/transmission/", "Explore"),
    ("Explore by Control", ["管控", "防控", "control", "regulation"], "/explore/control/", "Explore"),
    ("Explore by Quarantine", ["检疫病毒", "检疫", "quarantine", "regulated pest"], "/explore/quarantine/", "Explore"),
    # —— 序列与结构 ——
    ("Reference Genomes", ["参考数据库", "参考序列", "reference", "genome"], "/reference/", "Sequences & Structures"),
    ("Full DB (all GenBank records)", ["完整库", "全量库", "full db", "all genbank records"], "/reference/full.html", "Sequences & Structures"),
    ("Primer Database", ["检测引物", "引物数据库", "引物", "primers", "PCR", "qPCR", "LAMP"], "/primers/", "Sequences & Structures"),
    ("Reference Proteins", ["参考蛋白", "protein", "proteome"], "/reference/protein/", "Sequences & Structures"),
    ("Sequence Features & RNA", ["序列特征", "RNA结构", "features", "secondary structure"], "/features/", "Sequences & Structures"),
    ("ScanFold RNA Structure", ["ScanFold", "RNA折叠", "RNA structure"], "/scanfold/", "Sequences & Structures"),
    ("ORF & Protein Annotation", ["ORF", "蛋白注释", "orfann", "annotation"], "/orfann/", "Sequences & Structures"),
    ("Protein Structure Atlas", ["蛋白质结构", "结构", "structures", "AlphaFold", "PDB", "RVPSD"], "/structures3d/", "Sequences & Structures"),
    ("Structure Atlas (reconciled)", ["结构总览", "覆盖对账", "atlas"], "/structures3d/atlas/", "Sequences & Structures"),
    ("Virus-Genetics", ["病毒遗传学", "WALRUS", "HyPhy", "选择压力"], "/tools/walrus/app/index.html", "Sequences & Structures"),
    ("Virus-Evolution (TreeTime)", ["病毒进化", "TreeTime", "进化分析", "evolution"], "/tools/evolution/", "Sequences & Structures"),
    ("Variant & Evolution Dashboard", ["变异", "variants", "evolution"], "/variants/", "Sequences & Structures"),
    ("Phylogeny", ["进化树", "系统发育", "phylo", "tree"], "/reference/phylo/", "Sequences & Structures"),
    ("EVE Landscape", ["内源性病毒", "EVE", "古病毒"], "/eve/", "Sequences & Structures"),
    ("Task Center", ["任务中心", "任务", "job", "task"], "/task-center/", "Analysis"),
    # —— 病毒档案 ——
    ("Virus Profiles", ["病毒全档", "病毒档案", "profile", "viruspage"], "/viruspage/", "Virus Profiles"),
    ("Virus 360", ["病毒360", "跨模块聚合", "virus360", "cross-module"], "/virus360/", "Virus Profiles"),
    ("Virus Taxonomy", ["病毒分类", "科属种", "taxa", "taxonomy"], "/taxa/", "Virus Profiles"),
    ("ViralZone", ["病毒百科", "viralzone", "factsheet"], "/viralzone/", "Virus Profiles"),
    # —— 病害与症状 ——
    ("Viral Diseases", ["病毒病害", "病害", "disease", "diseases"], "/diseases/", "Diseases & Symptoms"),
    ("Symptom Differential", ["症状鉴别", "鉴别诊断", "differential"], "/explore/symptoms/#differential", "Diseases & Symptoms"),
    ("Symptom Photos", ["症状照片", "图库", "photos"], "/photos/", "Diseases & Symptoms"),
    ("Virus-Host-Vector Relations", ["媒介宿主", "病毒-媒介-宿主", "vector", "relations", "triplet"], "/relations/", "Diseases & Symptoms"),
    ("Vector-Host Transmission", ["传播", "介体", "transmission", "vector"], "/relations/vector/", "Diseases & Symptoms"),
    # —— 防治与监管 ——
    ("Outbreak Events", ["疫情", "疫情事件", "outbreak", "alert", "alerts"], "/alerts/", "Control & Regulation"),
    ("Quarantine Status", ["检疫状态", "检疫", "quarantine", "regulatory"], "/regulatory/", "Control & Regulation"),
    ("QPD Benchmark", ["QPD", "检疫对照", "quarantine benchmark"], "/qpd/", "Control & Regulation"),
    ("Country Quarantine", ["国家检疫", "国家/地区", "country", "jurisdiction"], "/country/", "Control & Regulation"),
    ("Control Measures", ["防控措施", "防控", "control", "management"], "/control/", "Control & Regulation"),
    ("Genes & sRNAs", ["抗病毒基因", "免疫基因", "NLR", "sRNA", "genes"], "/genes/", "Control & Regulation"),
    ("Antiviral Chemistry", ["抗病毒化合物", "化合物", "antiviral", "chemistry"], "/genes/chem/", "Control & Regulation"),
    # —— 鉴定与分析 ——
    ("Virus-Identify", ["病毒鉴定", "宏基因组", "分类", "identify", "metabuli", "contig"], "/identify/", "Identification & Analysis"),
    ("Consensus Genome", ["共识序列", "共识基因组", "consensus", "wasm"], "/tools/wasm-consensus/", "Identification & Analysis"),
    ("Sequence Demarcation (SDT)", ["序列分界", "SDT", "demarcation"], "/tools/sdt/", "Identification & Analysis"),
    ("Phylogeny & Synteny Tools", ["进化树与共线性", "synteny", "phylo tools"], "/tools/phylo/", "Identification & Analysis"),
    ("SRA Monitor", ["SRA监测", "SRA", "surveillance", "监测"], "/sra/", "Identification & Analysis"),
    ("SRA Virus-Host Detections", ["SRA病毒宿主", "sra virus", "detections"], "/sra/virus", "Identification & Analysis"),
    ("OneKP Virome", ["1KP", "转录组", "onekp", "virome"], "/onekp/", "Identification & Analysis"),
    ("Serratus Discovery", ["Serratus", "病毒发现", "discovery"], "/serratus/", "Identification & Analysis"),
    ("Workflow", ["分析流程", "workflow", "pipeline"], "/workflow/", "Identification & Analysis"),
    ("Protein Annotation DB", ["蛋白注释库", "protein annotation"], "/protein_annotation/", "Identification & Analysis"),
    ("NCBI Submission", ["NCBI提交", "submission", "GenBank"], "/ncbisub/", "Identification & Analysis"),
    ("PV-miRNA", ["miRNA", "pamirdb", "靶标预测", "PV-miRNA"], "/pamirdb/", "Identification & Analysis"),
    ("Compound-Protein Docking", ["分子对接", "对接", "docking", "compound"], "/docking/", "Identification & Analysis"),
    # —— 知识与质量 ——
    ("Literature Tracker", ["文献追踪", "文献", "literature", "PubMed"], "/literature/", "Knowledge & Support"),
    ("Knowledge Base RAG", ["知识库", "AI问答", "knowledge", "RAG"], "/knowledge/", "Knowledge & Support"),
    ("Evidence Records", ["证据库", "证据", "evidence"], "/evidence/", "Knowledge & Support"),
    ("Literature Mining", ["文献挖掘", "litmin", "literature evidence"], "/litmin/", "Knowledge & Support"),
    ("Resources", ["资源", "外部资源", "resources"], "/resources.html", "Knowledge & Support"),
    ("Help & Docs", ["帮助", "文档", "help", "src/web/site"], "/help/", "Knowledge & Support"),
    # 管理员内部工具不进入公开检索索引；入口仅在管理员导航中展示。
    # API Catalog、Coverage Audit、Numbers Ledger 属于管理员内部入口。
    # 重建索引时不得重新加入公开模块列表。
]

_ACRO_RE = re.compile(r"([A-Za-z][A-Za-z0-9 \-'\.]+?(?:virus|viroid))\s*\(([A-Za-z][A-Za-z0-9-]{1,11})\)", re.I)
_NONALNUM = re.compile(r"[^a-z0-9]+")

# 照片孤儿名里的句子碎片首词（PDF 图注残留），命中即丢弃
_FRAG_WORDS = {
    "against", "after", "actions", "additionally", "advance", "advances", "adaptation",
    "accumulation", "infection", "levels", "cloned", "although", "all", "among", "also",
    "both", "during", "each", "from", "however", "many", "more", "most", "several",
    "such", "than", "these", "those", "their", "this", "that", "while", "with",
    "within", "without", "was", "were", "been", "analysis", "based", "using",
    "as", "assembly", "attempts", "amplification", "antagonistic", "activity",
}


def norm(s):
    """检索归一化：小写 + 仅保留字母数字（中文名归一后为空，回退原串）。"""
    s = (s or "").strip()
    n = _NONALNUM.sub("", s.lower())
    return n or s


def read_tsv_dicts(path, encoding="utf-8"):
    with open(path, encoding=encoding, newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def add_directory_links(records, rows):
    """Make public catalogue labels discoverable without inventing profiles.

    Preserve existing hits. A fallback is a labelled external taxonomy link,
    never a new PVDP profile, reference record, or inferred alias.
    """
    def key(value):
        return ' '.join((value or '').split()).casefold()

    known = {key(label) for item in records if item['t'] == 'virus'
             for label in [item['n'], *(item.get('a') or [])]}
    candidates = []
    for row in rows:
        name = row['ictv_name'].strip()
        labels = [name, *re.split(r'[;|、]', row.get('ncbi_names') or '')]
        if not name or any(key(v) in known for v in labels if key(v)):
            continue
        taxid = row['taxids'].strip()
        if re.fullmatch(r'[1-9][0-9]*', taxid):
            candidates.append((name, taxid))
    names = Counter(key(n) for n, _ in candidates)
    ids = Counter(tid for _, tid in candidates)
    for name, taxid in candidates:
        if names[key(name)] != 1 or ids[taxid] != 1:
            continue
        records.append({
            't': 'virus', 'n': name,
            's': 'NCBI Taxonomy · TaxID ' + taxid + ' (external)',
            'u': 'https://www.ncbi.nlm.nih.gov/Taxonomy/Browser/wwwtax.cgi?id=' + taxid,
        })


class IndexBuilder:
    def __init__(self):
        self.records = []
        self.warnings = []
        self.sources = {}
        # 2026-12-07: new content layers — static virus profiles, PVDCDB
        # diseases, official outbreak reports and quarantine status.  Counts
        # are folded into virus records; the high-value entities get their own
        # search records so the homepage box reflects the 2026-12 update.
        self.vp_entities = []            # data/site/virus_pages/index.json
        self.vp_by_norm = {}
        self.vp_matched = set()
        self.disease_rows = []
        self.outbreak_rows = []
        self.regulation_rows = []
        self.dis_by_virus = Counter()
        self.out_by_virus = Counter()
        self.reg_by_virus = Counter()
        self.control_by_virus = Counter()

    def warn(self, msg):
        self.warnings.append(msg)

    # ---------- 别名注册与解析 ----------
    def resolve(self, name):
        if not name:
            return None
        n = norm(name)
        hit = self.norm2canon.get(n)
        if hit:
            return hit
        stripped_name = name.strip()
        hit = self.acro2canon.get(stripped_name.upper())
        if hit:
            return hit
        # organism 常带 "(strain XX)" "(TuMV)" 等括号后缀 → 剥掉重试
        stripped = re.sub(r"\([^)]*\)", " ", name)
        if stripped != name:
            hit = self.norm2canon.get(norm(stripped))
            if hit:
                return hit
        # 最后回退：括号内容可能是别名（长名）或缩写（短名），递归解析
        for token in re.findall(r"\(([^)]+)\)", name):
            hit = self.acro2canon.get(token.strip().upper()) or self.norm2canon.get(norm(token))
            if hit:
                return hit
        # 尾部大写 token（如 "Alfamovirus AMV" 结尾的 AMV）
        m = re.search(r"\b([A-Z][A-Za-z0-9]{1,9})\s*$", name.strip())
        if m:
            return self.acro2canon.get(m.group(1).upper())
        return None

    def run(self):
        t0 = time.time()
        # 非植物病毒剔除清单（data/site/nonplant_species.tsv，2026-10-27）
        try:
            self.nonplant = {(x.get("ictv_name") or "").strip()
                             for x in read_tsv_dicts(ROOT / "data/site/nonplant_species.tsv")}
        except Exception:
            self.nonplant = set()
        self.build_species_axis()      # 主轴：canonical 物种 + 别名
        self.fold_full_sequences()     # 211k 行的传统名注册为别名桥（需在文献/照片之前）
        self.fold_literature()         # 文献计数 + (ACRO) 别名反哺
        self.fold_primers()
        self.fold_structures()
        self.fold_photos()
        self.fold_onekp()
        self.fold_pamirdb()
        self.fold_virus_pages()        # 2026-12 静态病毒档案（新 ICTV 名/中文名/别名）
        self.fold_diseases()           # PVDCDB 病害实体 + 每病毒病害计数
        self.fold_regulations()        # 检疫状态（病毒 × 辖区）
        self.fold_outbreaks()          # 官方疫情/预警（仅 virus 相关条目）
        self.fold_control()            # 防控措施计数（折叠进病毒记录）
        self.emit_families()
        self.emit_genes()
        self.emit_eve_hosts()
        self.emit_compounds()
        self.emit_papers()
        self.emit_modules()
        self.sort_and_write(t0)

    # ---------- 各数据源 ----------
    def build_species_axis(self):
        path = ROOT / "data/site/Plant_Virus_Ref.Info.tsv"
        rows = read_tsv_dicts(path)
        self.norm2canon, self.acro2canon = {}, {}
        self.sp = defaultdict(lambda: {
            "ncbi": Counter(), "ictv": "", "vmr": "", "fam": Counter(), "gen": Counter(),
            "hosts": set(), "ref": 0, "full": 0, "prm": 0, "str": 0,
            "pic": 0, "pic_thumb": "", "lit": 0, "kp": set(), "tgt": 0,
        })
        for r in rows:
            canon = (r.get("Species_Canonical") or "").strip() or (r.get("Species_ICTV") or "").strip()
            if not canon:
                continue
            # 非植物病毒（2026-10-27 决策）：不进物种轴、不建实体、不出现在检索/统计里。
            # 清单 data/site/nonplant_species.tsv 权威；参考序列仍在 Plant_Virus_*.Info.tsv 里。
            if (r.get("Species_ICTV") or "").strip() in self.nonplant:
                continue
            info = self.sp[canon]
            info["ref"] += 1
            ncbi = (r.get("Species_NCBI") or "").strip()
            if ncbi:
                info["ncbi"][ncbi] += 1
                self.norm2canon.setdefault(norm(ncbi), canon)
                # 去括号常用名（"Turnip mosaic virus (isolate UK1)" -> "Turnip mosaic virus"）
                base = re.sub(r"\([^)]*\)", " ", ncbi).strip()
                if base and base != ncbi:
                    self.norm2canon.setdefault(norm(base), canon)
            ictv = (r.get("Species_ICTV") or "").strip()
            if ictv and not info["ictv"]:
                info["ictv"] = ictv
            if ictv:
                self.norm2canon.setdefault(norm(ictv), canon)
            vmr = (r.get("VMR_Species") or "").strip()
            if vmr:
                if not info["vmr"]:
                    info["vmr"] = vmr
                self.norm2canon.setdefault(norm(vmr), canon)
            self.norm2canon.setdefault(norm(canon), canon)
            fam = (r.get("VMR_Family") or "").strip()
            gen = (r.get("VMR_Genus") or "").strip()
            if fam:
                info["fam"][fam] += 1
            if gen:
                info["gen"][gen] += 1
            host = (r.get("Host") or "").strip()
            if host:
                info["hosts"].add(host)
            names = (r.get("Virus name(s)") or "").strip()
            for extra in re.split(r"[;；]", names):
                extra = extra.strip()
                if extra:
                    self.norm2canon.setdefault(norm(extra), canon)
        # 人工缩写表
        misses = []
        for acro, name in MANUAL_ACRONYMS.items():
            canon = self.norm2canon.get(norm(name))
            if canon:
                self.acro2canon[acro.upper()] = canon
            else:
                misses.append(f"{acro} -> {name}")
        if misses:
            self.warn("MANUAL_ACRONYMS 未命中: " + "; ".join(misses))
        # 传统名桥（反向表供 emit_virus_records 写入别名）
        self.name_alias_of = defaultdict(list)
        nmisses = []
        for trad, name in MANUAL_NAME_ALIASES.items():
            canon = self.norm2canon.get(norm(name))
            if canon:
                self.norm2canon.setdefault(norm(trad), canon)
                self.name_alias_of[canon].append(trad)
            else:
                nmisses.append(f"{trad} -> {name}")
        if nmisses:
            self.warn("MANUAL_NAME_ALIASES 未命中: " + "; ".join(nmisses))
        self.sources["ref_info"] = f"{len(rows)} rows -> {len(self.sp)} species"
        # 家族/genus 计数（emit_families 用）
        self.fam_species = defaultdict(set)
        self.fam_rows = Counter()
        for canon, info in self.sp.items():
            for fam in info["fam"]:
                self.fam_species[fam].add(canon)
                self.fam_rows[fam] += info["ref"]

    def fold_full_sequences(self):
        path = ROOT / "data/site/Plant_Virus_Full.Info.tsv"
        rows = read_tsv_dicts(path)
        miss = 0
        for r in rows:
            ncbi = (r.get("Species_NCBI") or "").strip()
            ictv = (r.get("Species_ICTV") or "").strip()
            canon = self.resolve(ncbi) or self.resolve(ictv)
            if canon:
                self.sp[canon]["full"] += 1
                # 传统名（Full.Info 的 GenBank 命名）注册为别名桥，供照片/文献/照片解析
                for nm in (ncbi, ictv):
                    if nm:
                        self.norm2canon.setdefault(norm(nm), canon)
                base = re.sub(r"\([^)]*\)", " ", ncbi).strip() if ncbi else ""
                if base and base != ncbi:
                    self.norm2canon.setdefault(norm(base), canon)
                host = (r.get("Host") or "").strip()
                if host:
                    self.sp[canon]["hosts"].add(host)
            else:
                miss += 1
        self.sources["full_info"] = f"{len(rows)} rows, {miss} unresolved"

    def fold_literature(self):
        path = ROOT / "src/knowledge/literature_tracker/web/data/data.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.papers = data
        for r in data:
            vn = (r.get("virus_name") or "").strip()
            hit = False
            for canon in {self.resolve(vn), *filter(None, (self.resolve(n) for n, _ in _ACRO_RE.findall(vn)))}:
                if canon:
                    self.sp[canon]["lit"] += 1
                    hit = True
                # (英文名 (ACRO)) 模式 → 反哺缩写别名
            for name, acro in _ACRO_RE.findall(vn):
                canon = self.resolve(name)
                if canon:
                    self.acro2canon.setdefault(acro.upper(), canon)
            if vn and not hit:
                pass  # 未命中物种的文献仍以 title 入索引（emit_papers），不算丢失
        self.sources["literature"] = f"{len(data)} papers"

    def fold_primers(self):
        path = ROOT / "data/site/primers/primer_reference.tsv"
        if not path.exists():
            self.sources["primers"] = "SKIPPED (file missing)"
            return
        rows = read_tsv_dicts(path)
        miss = Counter()
        pair_ids = set()
        for r in rows:
            sp = (r.get("Species") or "").strip()
            pid = (r.get("Pair_ID") or "").strip()
            if pid:
                pair_ids.add(pid)
            canon = self.resolve(sp)
            if canon:
                self.sp[canon]["prm"] += 1
            elif sp:
                miss[sp] += 1
        self.primer_designs = len(pair_ids)
        self.primer_orphans = miss
        self.sources["primers"] = f"{len(rows)} primer pairs, {len(miss)} orphan species"

    def fold_structures(self):
        path = ROOT / "src/tools/uniprot_structures/structures_index.tsv"
        rows = read_tsv_dicts(path)
        self.struct_rows = rows
        miss = Counter()
        for r in rows:
            has_model = any((r.get(c) or "").strip() for c in
                            ("pdb_ids", "afdb_model", "selffold_model", "rvpsd_model"))
            if not has_model:
                continue
            org = (r.get("organism") or "").strip()
            canon = self.resolve(org)
            if canon:
                self.sp[canon]["str"] += 1
            elif org:
                miss[org] += 1
        self.sources["structures"] = f"{len(rows)} entries, {len(miss)} unresolved organisms"
        if miss:
            top = "; ".join(f"{k}({v})" for k, v in miss.most_common(8))
            self.warn(f"结构 organism 未命中物种轴 top8: {top}")

    def fold_photos(self):
        path = ROOT / "data/site/unified_gallery.json"
        gal = json.loads(path.read_text(encoding="utf-8"))
        miss = Counter()
        junk = {"ICTV"}
        junk_tokens = ("description", "descr", "abbreviation", "quantification", "supplement")
        for g in gal:
            raw = (g.get("virus") or "").strip()
            name = re.sub(r"\s+", " ", raw)
            # PDF 源残留头部词（"Abstract Cucumber mosaic virus"）
            name = re.sub(r"^(abstract|highlights|editorial)\s+", "", name, flags=re.I)
            canon = None
            for field in ("virus", "virus_latin", "virus_ictv"):
                canon = self.resolve(re.sub(r"\s+", " ", (g.get(field) or "").strip()))
                if canon:
                    break
            # PDF 源常见 "AbMV Abutilon mosaic virus" 连写：剥前导缩写再试
            if not canon:
                m = re.match(r"^([A-Za-z0-9]{2,6})\s+(.+)$", name)
                if m and sum(1 for ch in m.group(1) if ch.isupper()) >= 2:
                    canon = self.resolve(m.group(2))
            # 句子片段尾部常是真实病毒名（"Accumulation levels of Tobacco mosaic virus"）
            if not canon:
                words = name.split()
                for k in (6, 5, 4, 3, 2):
                    if len(words) >= k:
                        canon = self.resolve(" ".join(words[-k:]))
                        if canon:
                            break
            if canon:
                info = self.sp[canon]
                info["pic"] += 1
                if not info["pic_thumb"]:
                    info["pic_thumb"] = g.get("thumb") or ""
            else:
                # 孤儿只保留「长得像 NCBI 物种名」的：首词大写 + 中间全小写 + virus/viroid 结尾，
                # 或纯缩写；句子碎片（冠词/常见句首词开头）一律丢弃
                words = name.split()
                strict = bool(re.match(r"^[A-Z][a-zA-Z]+(?: [a-z0-9'\-]+)* (virus|viroid)s?$", name))
                looks_acro = bool(re.match(r"^[A-Za-z0-9]{2,10}$", name)) and sum(1 for ch in name if ch.isupper()) >= 2
                fragment = (bool(re.match(r"^(a|an|the)\s+", name, re.I))
                            or bool(re.search(r"\s(and|or)\s", name, re.I))
                            or any(w.lower() in _FRAG_WORDS for w in words[:-1]))
                if ((strict or looks_acro) and not fragment and len(words) <= 6
                        and not any(t in name.lower() for t in junk_tokens)):
                    miss[name] += 1
        self.photo_orphans = miss
        self.sources["photos"] = f"{len(gal)} photos, {len(miss)} distinct unresolved names"

    def fold_onekp(self):
        path = ROOT / "src/tools/onekp_virus/all_viruses.best.summary.tsv"
        if not path.exists():
            self.sources["onekp"] = "SKIPPED (file missing)"
            return
        rows = read_tsv_dicts(path, encoding="utf-16")
        miss = Counter()
        for r in rows:
            canon = self.resolve(r.get("Species_NCBI")) or self.resolve(r.get("Species_ICTV"))
            sample = (r.get("Sample") or "").strip()
            if canon and sample:
                self.sp[canon]["kp"].add(sample)
            elif r.get("Species_NCBI"):
                miss[r["Species_NCBI"]] += 1
        self.sources["onekp"] = f"{len(rows)} hit rows, {len(miss)} unresolved"

    def fold_pamirdb(self):
        path = ROOT / "src/tools/pamirdb/data/pamirdb.sqlite"
        if not path.exists():
            self.sources["pamirdb"] = "SKIPPED (file missing)"
            return
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            vir_cols = {r[1] for r in con.execute("PRAGMA table_info(viruses)")}
            pred_cols = {r[1] for r in con.execute("PRAGMA table_info(predictions)")}
            vname_col = next((c for c in ("name", "virus_name", "species", "virus") if c in vir_cols), None)
            m_col = next((c for c in ("mirna_id", "miRNA_id", "mirna") if c in pred_cols), None)
            v_col = next((c for c in ("virus_id", "virus") if c in pred_cols), None)
            self.pamir_mirnas = [r[0] for r in con.execute("SELECT mirna_id FROM mirnas ORDER BY mirna_id")]
            if vname_col and v_col and m_col:
                # 按列名自适应取 virus_id -> 名称映射
                vid2name = {}
                idcol = "id" if "id" in vir_cols else ("virus_id" if "virus_id" in vir_cols else None)
                if idcol:
                    for r in con.execute(f"SELECT {idcol} AS vid, {vname_col} AS vn FROM viruses"):
                        vid2name[r["vid"]] = r["vn"]
                for r in con.execute(f"SELECT {m_col} AS m, {v_col} AS v FROM predictions"):
                    vn = vid2name.get(r["v"])
                    canon = self.resolve(vn) if vn else None
                    if canon:
                        self.sp[canon]["tgt"] += 1
                self.pamir_predictions = con.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]
            self.sources["pamirdb"] = f"{len(self.pamir_mirnas)} miRNAs"
        finally:
            con.close()

    def fold_virus_pages(self):
        """静态病毒档案索引（2026-12-02 版）：5,512 个实体，含 2023 ICTV
        拉丁名、中文名、缩写/异名和跨模块计数。它是新命名进入检索的最短
        路径——旧物种轴按 NCBI 常用名建轴，会漏掉纯 2023 双名。"""
        path = ROOT / "data/site/virus_pages/index.json"
        if not path.exists():
            self.sources["virus_pages"] = "SKIPPED (file missing)"
            return
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.vp_entities = doc.get("entities") or []
        for e in self.vp_entities:
            names = [e.get("n"), e.get("i"), e.get("z"),
                     *(e.get("a") or [])]
            for nm in names:
                nm = (nm or "").strip()
                if nm:
                    self.vp_by_norm.setdefault(norm(nm), e)
        self.sources["virus_pages"] = (
            f"{len(self.vp_entities)} entities ({doc.get('generated', '?')})")

    def fold_diseases(self):
        """PVDCDB 病害实体（4,588）：名称、关联病毒、症状、宿主数。"""
        path = ROOT / "data/site/pvdcdb_diseases.json"
        if not path.exists():
            self.sources["diseases"] = "SKIPPED (file missing)"
            return
        rows = json.loads(path.read_text(encoding="utf-8"))
        self.disease_rows = rows or []
        for r in self.disease_rows:
            for v in (r.get("v") or []):
                canon = self.resolve(v) or self.resolve(re.sub(r"\([^)]*\)", " ", v or ""))
                if canon:
                    self.dis_by_virus[canon] += 1
        self.sources["diseases"] = f"{len(self.disease_rows)} disease entities"

    def fold_regulations(self):
        """检疫状态（病毒 × 辖区 × status）：1,954 行 → 去重后独立检索记录，
        同时给病毒记录累加 regulations 计数。"""
        path = ROOT / "data/site/virus_regulatory_status.json"
        if not path.exists():
            self.sources["regulations"] = "SKIPPED (file missing)"
            return
        rows = json.loads(path.read_text(encoding="utf-8"))
        seen = set()
        for r in rows:
            virus = (r.get("virus_ictv_name") or r.get("virus_name_raw") or "").strip()
            jur = (r.get("jurisdiction_name") or r.get("jurisdiction_id") or "").strip()
            if not virus or not jur:
                continue
            key = (virus.lower(), jur.lower(), (r.get("status_group") or "").strip().lower(),
                   (r.get("status_raw") or "").strip().lower())
            if key in seen:
                continue
            seen.add(key)
            self.regulation_rows.append(r)
            canon = self.resolve(virus)
            if canon:
                self.reg_by_virus[canon] += 1
        self.sources["regulations"] = (
            f"{len(rows)} rows -> {len(self.regulation_rows)} unique virus-jurisdiction-status")

    def fold_outbreaks(self):
        """官方疫情/预警：只收 official_alert / official_report 中与植物病毒
        相关的条目（约 366），regulatory 通知噪音太大，不单独成检索记录。"""
        path = ROOT / "data/site/outbreak_context.json"
        if not path.exists():
            self.sources["outbreaks"] = "SKIPPED (file missing)"
            return
        rows = json.loads(path.read_text(encoding="utf-8"))
        for e in rows:
            if e.get("tier") not in ("official_alert", "official_report"):
                continue
            virus = (e.get("virus_ictv_name") or "").strip()
            title = (e.get("title") or "").strip()
            if not virus and not re.search(r"virus|viroid", title + " " + (e.get("pest_name_raw") or ""), re.I):
                continue
            self.outbreak_rows.append(e)
            canon = self.resolve(virus) if virus else None
            if canon:
                self.out_by_virus[canon] += 1
        self.sources["outbreaks"] = f"{len(self.outbreak_rows)} official virus-related events"

    def fold_control(self):
        """防控措施（7,649 行）：只把计数折叠进病毒记录，不逐条入检索。"""
        path = ROOT / "data/site/control_index_v2.json"
        if not path.exists():
            self.sources["control"] = "SKIPPED (file missing)"
            return
        doc = json.loads(path.read_text(encoding="utf-8"))
        rows = doc.get("records") or []
        for r in rows:
            canon = self.resolve(r.get("virus"))
            if canon:
                self.control_by_virus[canon] += 1
        self.sources["control"] = f"{len(rows)} control records folded into viruses"

    # ---------- 记录生成 ----------
    def emit_families(self):
        for fam in sorted(self.fam_species, key=lambda f: -len(self.fam_species[f])):
            self.records.append({
                "t": "family", "n": fam,
                "s": f"virus family · {len(self.fam_species[fam])} species · {self.fam_rows[fam]} ref seqs",
                "u": f"/reference/phylo/?q={quote(fam)}",
            })

    def emit_genes(self):
        specs = [
            ("src/web/site/genes/data/NLR_all_genes.tsv", "NLR", "nlr", "NLR immune receptor"),
            ("src/web/site/genes/data/UPS_all_genes.tsv", "UPS", "ups", "ubiquitin-proteasome"),
            ("src/web/site/genes/data/sRNA_all_genes.tsv", "sRNA", "srna", "RNA silencing"),
            ("src/web/site/genes/data/miRNA_genes.tsv", "miRNA", "mirna", "miRNA gene"),
        ]
        for rel, cat, anchor, cat_en in specs:
            path = ROOT / rel
            if not path.exists():
                self.sources[f"genes_{cat}"] = "SKIPPED"
                continue
            rows = read_tsv_dicts(path)
            self.gene_total = getattr(self, "gene_total", 0) + len(rows)
            for r in rows:
                sym = (r.get("Symbol") or "").strip()
                sp = (r.get("Species") or "").strip()
                full = (r.get("FullName") or "").strip()
                if not sym and not full:
                    continue
                self.records.append({
                    "t": "gene",
                    "n": f"{sym or full} · {sp}",
                    "s": f"{cat_en} gene · {full}" if full and full != sym else f"{cat_en} gene",
                    "u": f"/genes/gene_browser.html#{anchor}",
                })
            self.sources[f"genes_{cat}"] = f"{len(rows)} genes"

    def emit_eve_hosts(self):
        path = ROOT / "src/web/site/eve/data/eve_landscape.json"
        if not path.exists():
            self.sources["eve_hosts"] = "SKIPPED"
            return
        e = json.loads(path.read_text(encoding="utf-8"))
        for h in e.get("host_families", []):
            self.records.append({
                "t": "host", "n": h.get("n", ""),
                "s": f"EVE host family · {h.get('grp', '?')} · {h.get('l', 0)} EVE loci",
                "u": "/eve/?view=host",
            })
        self.sources["eve_hosts"] = f"{len(e.get('host_families', []))} host families"

    def emit_compounds(self):
        path = ROOT / "data/site/antivirals.json"
        if not path.exists():
            self.sources["compounds"] = "SKIPPED"
            return
        a = json.loads(path.read_text(encoding="utf-8"))
        self.compound_total = len(a.get("compounds", []))
        for c in a.get("compounds", []):
            self.records.append({
                "t": "compound", "n": c.get("name", ""),
                "s": f"antiviral compound · {c.get('n_viruses', 0)} viruses · {c.get('n_papers', 0)} papers",
                "u": "/genes/gene_browser.html#avc",
            })
        self.sources["compounds"] = f"{len(a.get('compounds', []))} compounds"

    def emit_papers(self):
        for r in self.papers:
            title = (r.get("title") or "").strip()
            if not title:
                continue
            journal = (r.get("journal") or "").strip()
            year = r.get("year") or (r.get("pub_date") or "")[:4]
            sub = " · ".join(x for x in (journal, str(year) if year else "") if x and x != "None")
            self.records.append({"t": "paper", "n": title[:150], "s": sub, "u": "/literature/"})
        self.sources["papers_emitted"] = str(len(self.papers))

    def emit_modules(self):
        for item in MODULES:
            name, aliases, url, group = item
            self.records.append({
                "t": "module", "n": name,
                "s": f"module · {group}",
                "a": aliases, "u": url,
            })

    def _vp_entity(self, *names):
        for nm in names:
            nm = (nm or "").strip()
            if not nm:
                continue
            ent = self.vp_by_norm.get(norm(nm))
            if ent:
                return ent
        return None

    @staticmethod
    def _virus_links(label, ent):
        """病毒结果的跨模块深链（2026-12 路由：/explore/ 取代 /explorer/）。"""
        q = quote(label)
        slug = (ent or {}).get("s") or ""
        # 只保留服务端渲染真正需要的 4 条；其余深链由首页按 r.n 现拼，
        # 避免 5,000+ 病毒记录每条多背 9 个 URL（约 2 MB）。
        x = {
            "primers": f"/primers/search?q={q}",
            "phylo": f"/reference/phylo/?q={q}",
            "explore": "/explore/",
        }
        # 只给已生成的静态实体页加深链；索引里有 5,512 个实体，静态页偶尔
        # 落后（如 2026-12-02 批次），直接给 /virus/<slug>/ 会 404。
        if slug and (ROOT / "src/web/site" / "virus" / slug / "index.html").is_file():
            x["page"] = f"/virus/{slug}/"
        return x

    def _merge_new_counts(self, counts, canon, ent):
        ent_c = (ent or {}).get("c") or {}
        # 档案索引的 counts 是策展口径；已有计数（ref/full/photos/papers）保留，
        # 只补检索芯片需要的新键。
        for k, v in ent_c.items():
            if not v:
                continue
            key = "control" if k == "control_strategies" else k
            if key not in counts:
                counts[key] = v
        for key, counter in (("diseases", self.dis_by_virus),
                             ("outbreaks", self.out_by_virus),
                             ("regulations", self.reg_by_virus),
                             ("control", self.control_by_virus)):
            n = counter.get(canon) if canon else 0
            # 档案里的 counts 是策展口径（如 diseases=2），PVDCDB 的病毒-病害
            # 关联更宽（41）。检索芯片与档案页必须同口径，所以档案有值时不覆盖。
            ent_key = "control_strategies" if key == "control" else key
            if n and not ent_c.get(ent_key):
                counts[key] = n
        return counts

    def emit_virus_records(self):
        seen_labels = set()
        for canon, info in self.sp.items():
            # 显示名：去括号后最高频的 NCBI 常用名（"Turnip mosaic virus"），
            # 深链名：Species_ICTV（viruspage 下拉选项本体，保证 ?name= 命中）
            ncbi_full = info["ncbi"].most_common(1)[0][0] if info["ncbi"] else ""
            ncbi_base = re.sub(r"\([^)]*\)", " ", ncbi_full).strip() if ncbi_full else ""
            label = ncbi_base or canon
            url_name = info["ictv"] or ncbi_full or canon
            fam = info["fam"].most_common(1)[0][0] if info["fam"] else ""
            gen = info["gen"].most_common(1)[0][0] if info["gen"] else ""
            ent = self._vp_entity(canon, info["ictv"], label, ncbi_full)
            if ent:
                self.vp_matched.add(ent.get("s") or "")
            counts = {k: v for k, v in (
                ("ref", info["ref"]), ("full", info["full"]), ("primers", info["prm"]),
                ("structures", info["str"]), ("photos", info["pic"]), ("papers", info["lit"]),
                ("onekp", len(info["kp"])), ("pv-mirna targets", info["tgt"])) if v}
            self._merge_new_counts(counts, canon, ent)
            sub_parts = [x for x in (fam, gen) if x]
            sub_parts.append(f"{info['ref']} ref / {info['full']} seqs")
            if info["ictv"] and info["ictv"].lower() not in {label.lower(), canon.lower()}:
                sub_parts.append(f"ICTV: {info['ictv']}")
            hosts = sorted(info["hosts"], key=len)[:2]
            if hosts:
                sub_parts.append("hosts: " + "; ".join(hosts))
            if counts.get("diseases"):
                sub_parts.append(f"{counts['diseases']} diseases")
            if counts.get("regulations"):
                sub_parts.append(f"quarantine: {counts['regulations']}")
            aliases = []
            seen = {label.lower()}
            # 2023 ICTV 双名常是 canon 本身（如 Begomovirus coheni），不能因为
            # 与物种轴键相同就丢掉——否则按新学名检索不到 TYLCV。
            for cand in (canon, info["ictv"], info["vmr"], ncbi_full,
                         *self.name_alias_of.get(canon, []),
                         *((ent or {}).get("a") or []), (ent or {}).get("z")):
                if cand and cand.lower() not in seen:
                    aliases.append(cand)
                    seen.add(cand.lower())
            for acro, c2 in self.acro2canon.items():
                if c2 == canon and acro.lower() not in seen:
                    aliases.append(acro)
                    seen.add(acro.lower())
            rec = {
                "t": "virus", "n": label,
                "s": " · ".join(sub_parts),
                "u": f"/viruspage/?name={quote(url_name)}",
                "c": counts,
                "x": self._virus_links(label, ent),
            }
            if (ent or {}).get("s"):
                rec["slug"] = ent["s"]
            if aliases:
                rec["a"] = aliases[:8]
                rec["aliases_total"] = len(aliases)
            if info["pic_thumb"]:
                thumb = info["pic_thumb"]
                # The gallery mixes "data/..." and "data/site/..."; the latter
                # resolves to /data/site/... from the hub and 404s.  Normalize
                # to the relative "data/..." form, which works on both / and
                # /photos/.
                if thumb.startswith("data/site/"):
                    thumb = thumb[5:]
                rec["img"] = thumb
            self.records.append(rec)
            seen_labels.add(norm(label))
            seen_labels.add(norm(canon))
            # 引物种级详情页（物种轴命中时作为附加深链）
            if info["prm"]:
                rec["x"]["primer_species"] = f"/primers/species/{quote(label)}"

        # 物种轴没覆盖的静态档案实体（主要是 2023 ICTV 双名/新种）仍需可检索。
        for ent in self.vp_entities:
            slug = ent.get("s") or ""
            if slug and slug in self.vp_matched:
                continue
            label = (ent.get("n") or ent.get("i") or "").strip()
            ictv = (ent.get("i") or "").strip()
            if not label or norm(label) in seen_labels:
                continue
            canon = self.resolve(ictv) or self.resolve(label)
            # 即使 canon 已在物种轴，也保留这个实体名：物种轴可能把它折叠到
            # 姊妹种（如 Actinidia yellowing virus 2/3），档案页却是独立物种。
            counts = {k: v for k, v in (ent.get("c") or {}).items() if v}
            self._merge_new_counts(counts, canon, ent)
            sub_parts = [x for x in (ent.get("f"), ent.get("g")) if x]
            if not sub_parts:
                sub_parts.append("new ICTV entity")
            if ent.get("z"):
                sub_parts.append(f"中文名: {ent['z']}")
            if counts.get("hosts"):
                sub_parts.append(f"{counts['hosts']} hosts")
            if counts.get("diseases"):
                sub_parts.append(f"{counts['diseases']} diseases")
            rec = {
                "t": "virus", "n": label,
                "s": " · ".join(sub_parts),
                "u": f"/viruspage/?name={quote(ictv or label)}",
                "c": counts,
                "x": self._virus_links(label, ent),
            }
            if slug:
                rec["slug"] = slug
            aliases = []
            for cand in (ictv, ent.get("z"), *(ent.get("a") or [])):
                cand = (cand or "").strip()
                if cand and cand.lower() not in {label.lower(), ictv.lower()} and cand not in aliases:
                    aliases.append(cand)
            if aliases:
                rec["a"] = aliases[:8]
                rec["aliases_total"] = len(aliases)
            self.records.append(rec)
            seen_labels.add(norm(label))
        self._disambiguate_virus_labels()

    def _disambiguate_virus_labels(self):
        """同名不同种（如两个 Tomato leaf curl betasatellite）追加 ICTV 名，
        避免检索结果出现两条完全一样的标题。"""
        groups = defaultdict(list)
        for r in self.records:
            if r.get("t") == "virus":
                groups[r.get("n", "").lower()].append(r)
        for label, group in groups.items():
            if len(group) < 2:
                continue
            for r in group:
                cand = next((a for a in (r.get("a") or [])
                             if a and a.lower() != label), "")
                if cand and cand not in r["n"]:
                    r["n"] = f"{r['n']} · {cand}"

    def emit_diseases(self):
        """PVDCDB 病害实体 → 独立可检索记录。病害名与关联病毒名都进 haystack。"""
        for d in self.disease_rows:
            name = (d.get("name") or "").strip()
            if not name:
                continue
            did = (d.get("id") or "").strip()
            viruses = [v for v in (d.get("v") or []) if v]
            symptoms = [s for s in (d.get("s") or []) if s]
            sub = [f"plant disease · {len(viruses)} virus(es)"]
            if d.get("nh"):
                sub.append(f"{d['nh']} hosts")
            if symptoms:
                sub.append("symptoms: " + ", ".join(symptoms[:4]))
            rec = {
                "t": "disease", "n": name,
                "s": " · ".join(sub),
                "u": (f"/diseases/dossier.html?disease={quote(did)}" if did
                      else f"/diseases/?q={quote(name)}"),
            }
            if viruses:
                rec["a"] = viruses[:10]
            self.records.append(rec)

    def emit_outbreaks(self):
        for e in self.outbreak_rows:
            title = (e.get("title") or e.get("pest_name_raw") or "").strip()
            if not title:
                continue
            virus = (e.get("virus_ictv_name") or "").strip()
            country = (e.get("country_raw") or e.get("country_iso3") or "").strip()
            date = (e.get("date") or e.get("date_published") or "").strip()
            sub = " · ".join(x for x in (
                e.get("source_name"), date, country, virus) if x)
            url = (e.get("source_url") or "").strip()
            if not url:
                url = f"/alerts/?q={quote(virus or title[:80])}"
            rec = {
                "t": "outbreak", "n": title[:180],
                "s": sub or "official outbreak report",
                "u": url,
            }
            aliases = []
            for x in (virus, (e.get("pest_name_raw") or "").strip()):
                if x and x.lower() != title.lower() and x not in aliases:
                    aliases.append(x)
            if aliases:
                rec["a"] = aliases[:6]
            self.records.append(rec)

    def emit_regulations(self):
        for r in self.regulation_rows:
            virus = (r.get("virus_ictv_name") or r.get("virus_name_raw") or "").strip()
            jur = (r.get("jurisdiction_name") or r.get("jurisdiction_id") or "").strip()
            if not virus or not jur:
                continue
            status = (r.get("status_raw") or r.get("status_group") or "").strip()
            sub = " · ".join(x for x in (
                "quarantine", jur, status,
                (r.get("authority") or "").strip()) if x)
            rec = {
                "t": "regulation", "n": f"{virus} — {jur}",
                "s": sub,
                "u": f"/regulatory/?q={quote(virus)}&country={quote(jur)}",
            }
            aliases = [x for x in ((r.get("virus_name_raw") or "").strip(),
                                   (r.get("eppo_code") or "").strip()) if x]
            if aliases:
                rec["a"] = aliases[:4]
            self.records.append(rec)

    def emit_orphans(self):
        # 无法归并到物种轴的引物物种 / 照片名 → 独立记录，保证可检索
        for name, n in getattr(self, "primer_orphans", {}).items():
            self.records.append({
                "t": "primer", "n": name,
                "s": f"primer species · {n} primer pairs",
                "u": f"/primers/search?q={quote(name)}",
            })
        for name, n in getattr(self, "photo_orphans", {}).items():
            if not name:
                continue
            self.records.append({
                "t": "photo", "n": name,
                "s": f"symptom photos · {n}",
                "u": "/photos/",
            })

    def emit_isolates(self):
        """PVDB-I isolate entities (data/site/isolate_index.tsv, published only).

        Records under review stay out of the public search index: their
        designation is ambiguous or spans more than one country.
        """
        path = ROOT / "data" / "site" / "isolate_index.tsv"
        if not path.exists():
            return
        for r in read_tsv_dicts(path):
            if (r.get("status") or "").strip() != "active":
                continue
            iso_id = (r.get("isolate_id") or "").strip()
            species = (r.get("species_ictv") or "").strip()
            token = (r.get("designation_raw") or r.get("designation_canon") or "").strip()
            if not iso_id or not species or not token:
                continue
            n_acc = (r.get("n_accessions") or "").strip() or "2"
            n_seg = (r.get("n_segments") or "").strip()
            seg = n_seg if n_seg not in ("", "0") else "1"
            countries = (r.get("countries") or "").strip() or "country not stated"
            hosts = (r.get("hosts") or "").strip()
            sub = f"isolate entity · {n_acc} accessions · {seg} segment(s) · {countries}"
            if hosts:
                sub += f" · {hosts}"
            label = f"{species} isolate {token}"
            aliases = [a for a in (token, iso_id, species)
                       if a and a.lower() != label.lower()]
            rec = {"t": "isolate", "n": label, "s": sub, "u": f"/i/{iso_id}/"}
            if aliases:
                rec["a"] = aliases
                rec["aliases_total"] = len(aliases)
            self.records.append(rec)

    def emit_structures(self):
        for r in self.struct_rows:
            has_model = any((r.get(c) or "").strip() for c in
                            ("pdb_ids", "afdb_model", "selffold_model", "rvpsd_model"))
            if not has_model:
                continue
            acc = (r.get("accession") or "").strip()
            entry = (r.get("entry") or "").strip()
            org_raw = (r.get("organism") or "").strip()
            org = re.sub(r"\([^)]*\)", " ", org_raw).strip() or org_raw
            length = (r.get("length") or "").strip()
            pdb = [p for p in re.split(r"[,;]", (r.get("pdb_ids") or "").strip()) if p]
            has_af = bool((r.get("afdb_model") or "").strip())
            has_self = bool((r.get("selffold_model") or "").strip())
            # viewer.html 已支持 pdb/af/self/rv 四种 src（RVPSD 模型由 /structures3d/structures/ 服务）
            if pdb:
                u = f"/structures3d/atlas/viewer.html?acc={quote(acc)}&src=pdb"
            elif has_af:
                u = f"/structures3d/atlas/viewer.html?acc={quote(acc)}&src=af"
            elif has_self:
                u = f"/structures3d/atlas/viewer.html?acc={quote(acc)}&src=self"
            else:
                u = f"/structures3d/atlas/viewer.html?acc={quote(acc)}&src=rv"
            srcs = []
            if pdb:
                srcs.append("PDB " + ",".join(pdb[:3]))
            if has_af:
                srcs.append("AFDB")
            if has_self:
                srcs.append("self-fold")
            if (r.get("rvpsd_model") or "").strip():
                srcs.append("RVPSD")
            rec = {
                "t": "structure",
                "n": f"{org} · {acc}",
                "s": f"3D structure · {length} aa · {' / '.join(srcs)}",
                "u": u,
            }
            aliases = [a for a in (entry, *pdb) if a and a.lower() != acc.lower()]
            if aliases:
                rec["a"] = aliases[:6]
                rec["aliases_total"] = len(aliases)
            self.records.append(rec)

    def emit_pamir_mirnas(self):
        for m in getattr(self, "pamir_mirnas", []):
            self.records.append({
                "t": "pamir", "n": m,
                "s": "PV-miRNA · plant antiviral miRNA",
                "u": "/pamirdb/",
            })

    def vector_counts(self):
        """从 src/tools/plant_insect 的合并产物现算媒介统计，避免站点数字与数据脱节。

        返回的键：
          vector_virus_entries   合并后病毒条目总数（VIP-DB + WUR 归并）
          vector_assoc_viruses   其中有媒介关系的病毒数
          vector_triplets        VIP-DB 实验验证的病毒-媒介-宿主三元组
          vector_routes_viruses  带受控词表传播途径的病毒数
          vector_lit_links       文献证据边数
          vector_lit_papers      文献证据覆盖的论文数
        任何文件缺失都返回空 dict（emit_platform_stats 会跳过这些键，不会崩）。
        """
        if getattr(self, "_vec_counts", None) is not None:
            return self._vec_counts
        out = {}
        base = ROOT / "src/tools/plant_insect"
        try:
            m = json.loads((base / "virus_vector_merged.json").read_text(encoding="utf-8"))
            vs = m.get("viruses") or []
            out["vector_virus_entries"] = len(vs)
            out["vector_assoc_viruses"] = sum(1 for v in vs if v.get("relationships"))
            out["vector_routes_viruses"] = sum(1 for v in vs if v.get("transmission_routes"))
            # merged 里的 vh_relationships 是按 (virus, vector, host, mode) 归并后的关系数，
            # 与 tsv 行数不同（同一三元组的多种传播方式会合成一条）。对外文案里的
            # "validated triplets" 一直指 tsv 行数（1,375 → 2,071），因此这里以 tsv 为准，
            # 归并后的关系数另存一个键，避免两个数混用。
            rel = (m.get("stats") or {}).get("vh_relationships")
            if isinstance(rel, int):
                out["vector_merged_relationships"] = rel
        except Exception:
            # 合并产物缺失/损坏时静默跳过，站点统计退回 site_stats.json 的兜底值
            pass
        try:
            rows = read_tsv_dicts(base / "virus_vector_host.tsv")
            if rows:
                out["vector_triplets"] = len(rows)
        except Exception:
            pass
        try:
            lit = json.loads((base / "vector_host_lit.json").read_text(encoding="utf-8"))
            ls = lit.get("stats") or {}
            if isinstance(ls.get("total_edges"), int):
                out["vector_lit_links"] = ls["total_edges"]
            if isinstance(ls.get("papers"), int):
                out["vector_lit_papers"] = ls["papers"]
        except Exception:
            pass
        self._vec_counts = out
        return out

    def core_counts(self):
        """全站核心统计：一律从源头现算，不再信任 site_stats.json 里的人工快照。

        2026-10-26 起因实测发现快照会长期漂移——`symptom_photos` 记 2,975（实为
        unified_gallery.json 行数，恰好正确），而 `onekp_samples` 记 1,341（那是
        样本清单 onekp_all_samples.csv 的行数，真正**有病毒检出**的样本只有 251。
          reference_records   data/site/Plant_Virus_Ref.Info.tsv 行数
          species             该表的 Species_Canonical 去重数
          symptom_photos      data/site/unified_gallery.json 条目数
          papers_tracked      src/knowledge/literature_tracker/web/data/stats.json 的 master_total
                              （语料总量；`total` 6525 只是 AI 已摘要的子集）
          onekp_samples       src/tools/onekp_virus/all_viruses.best.summary.tsv 的去重 Sample
                              （**有病毒检出**的样本数 251）；onekp_screened 才是样本
                              清单 onekp_all_samples.csv 的 1,341（被筛查总数）。两者
                              语义不同：站点文案 "detection across 1,341 transcriptomes"
                              指的是筛查覆盖面，不是检出数。
        任何文件缺失/损坏都只跳过该键，其余照常；全部失败时退化为空 dict。
        """
        if getattr(self, "_core_counts", None) is not None:
            return self._core_counts
        out = {}
        try:
            rows = read_tsv_dicts(ROOT / "data/site/Plant_Virus_Ref.Info.tsv")
            if rows:
                out["reference_records"] = len(rows)
                # species 用 Species_ICTV 去重（=5,154，与 Reference 页 "Virus Species (ICTV)"
                # 及 "6,629 TaxIDs" 的自述一致）。注意 Species_Canonical 数以实算为准 ——
                # 它是合并 canonical 后的**检索主轴**，比 ICTV 物种少，不能拿来当
                # 物种数对外展示；数字随月更/回填/补收变化，以实算为准（2026-10-26 VMR 补收后更新）。
                ictv = {(r.get("Species_ICTV") or "").strip() for r in rows}
                # 剔除非植物病毒（2026-10-27）：data/site/nonplant_species.tsv 是权威清单，
                # 与 species_crosswalk.tsv（已删行）保持同一口径，避免"参考库 5,171 /
                # 物种轴 5,106"两个数在不同页面各说各话。
                try:
                    _np = read_tsv_dicts(ROOT / "data/site/nonplant_species.tsv")
                    ictv = {v for v in ictv
                            if v and v not in {(x.get("ictv_name") or "").strip() for x in _np}}
                except Exception:
                    pass
                out["species"] = len({v for v in ictv if v})
                # taxids：Taxid 列去重（与 NUMBERS.md 的 ref_taxids 同口径）。
                # 2026-10-30 首页统计带 "Virus Species" 芯片改用本口径（6,631）。
                tx = {(r.get("Taxid") or "").strip() for r in rows}
                out["taxids"] = len({t for t in tx if t})
        except Exception:
            pass
        try:
            gal = json.loads((ROOT / "data/site/unified_gallery.json").read_text(encoding="utf-8"))
            if isinstance(gal, list):
                out["symptom_photos"] = len(gal)
        except Exception:
            pass
        try:
            ss = json.loads((ROOT / "src/knowledge/literature_tracker/web/data/stats.json").read_text(encoding="utf-8"))
            # master_total 是语料总量；缺失时才退回已摘要条数
            n = ss.get("master_total")
            if not isinstance(n, int):
                n = ss.get("total")
            if isinstance(n, int):
                out["papers_tracked"] = n
        except Exception:
            pass
        try:
            rows = read_tsv_dicts(ROOT / "src/tools/onekp_virus/all_viruses.best.summary.tsv", encoding="utf-16")
            samples = {(r.get("Sample") or "").strip() for r in rows}
            out["onekp_samples"] = len({s for s in samples if s})
        except Exception:
            pass
        try:
            rows = read_tsv_dicts(ROOT / "src/tools/onekp_virus/onekp_all_samples.csv", encoding="utf-16")
            if rows:
                out["onekp_screened"] = len(rows)
        except Exception:
            pass
        try:
            rows = read_tsv_dicts(ROOT / "data/site/primers/primer_summary.tsv")
            metrics = {(r.get("Metric") or "").strip(): r.get("Value") for r in rows}
            # 对外口径是 (物种, Fwd, Rev) 去重后的唯一引物对；Total_Primers 是设计快照原始数。
            value = metrics.get("Unique_Pairs") or metrics.get("Total_Primers")
            if value:
                out["primer_designs"] = int(str(value).replace(",", "").strip())
        except Exception:
            pass
        self._core_counts = out
        return out

    def emit_platform_stats(self):
        """data/site/platform_stats.json —— 门户统计带数据源（轻量文件，随月更自动刷新）

        2026-10-26 起：vector_* 与核心五项统计全部**现算**，site_stats.json 只作为
        文件缺失时的兜底、并会被现算结果回写，不再是需要人工维护的真相源。
        """
        st = {}
        # vector_* 系列：从 src/tools/plant_insect 的合并产物现算。
        # 旧键 vector_host_pairs 语义是错的（值 1803 实为合并后的**病毒条目数**，
        # 不是媒介-宿主对数），已废弃，见 site_stats.json 里拆开的五个准确键。
        st.update({k: v for k, v in self.vector_counts().items() if isinstance(v, int)})
        # 核心五项：现算
        live_ss = self.core_counts()
        st.update(live_ss)
        # 兜底：现算没拿到的键才回落到 site_stats.json 的人工快照
        try:
            ss = json.loads((ROOT / "data/site/site_stats.json").read_text(encoding="utf-8"))
            for k in ("reference_records", "species", "taxids", "symptom_photos",
                      "papers_tracked", "onekp_samples",
                      "vector_virus_entries", "vector_assoc_viruses", "vector_triplets",
                      "vector_routes_viruses", "vector_lit_links", "vector_lit_papers"):
                if k not in st and isinstance(ss.get(k), int):
                    st[k] = ss[k]
        except Exception:
            pass
        st["reference_records"] = st.get("reference_records") or sum(i["ref"] for i in self.sp.values())
        st["species"] = st.get("species") or len(self.sp)
        # 现算成功后回写 site_stats.json，让这份人工快照不再继续漂移
        try:
            prev = json.loads((ROOT / "data/site/site_stats.json").read_text(encoding="utf-8"))
        except Exception:
            prev = {}
        merged_ss = dict(prev)
        # 回写范围要含 vector_counts()：早期只回写 core_counts()，导致 site_stats.json 里
        # vector_virus_entries / vector_assoc_viruses / vector_triplets 长期停在旧快照
        # （2026-10-27 实测仍是 1,852 / 667 / 1,774，而现算已是 1,858 / 674 / 2,083）。
        live_all = {**self.vector_counts(), **live_ss}
        changed = [k for k, v in live_all.items() if merged_ss.get(k) != v]
        if changed:
            merged_ss.update(live_all)
            merged_ss["generated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            ss_out = ROOT / "data/site/site_stats.json"
            tmp = ss_out.with_suffix(".json.tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(merged_ss, fh, ensure_ascii=False, indent=1)
                fh.write("\n")
            os.replace(tmp, ss_out)
            print(f"[OK] data/site/site_stats.json  refreshed ({len(changed)} keys: {', '.join(changed)})")
        st["full_sequences"] = sum(i["full"] for i in self.sp.values())
        if getattr(self, "primer_designs", 0):
            st["primer_designs"] = self.primer_designs
        if getattr(self, "papers", None) is not None:
            st["ai_curated_papers"] = len(self.papers)
        if getattr(self, "gene_total", 0):
            st["immune_genes"] = self.gene_total
        if getattr(self, "compound_total", 0):
            st["compounds"] = self.compound_total
        if getattr(self, "pamir_predictions", 0):
            st["pv_mirna_predictions"] = self.pamir_predictions
        # PV-miRNA 预测口径：v7 方向修复后的全量集（218,466）优先，sqlite 仅是本地检索库
        try:
            s = (ROOT / "src/web/site/genes/data/pamirdb_v7_data.js").read_text(encoding="utf-8")
            m = re.search(r"=\s*(\{.*\})\s*;?\s*$", s, re.S)
            if m:
                d = json.loads(m.group(1))
                if isinstance(d.get("total"), int):
                    st["pv_mirna_predictions"] = d["total"]
                elif isinstance(d.get("rows"), list):
                    st["pv_mirna_predictions"] = len(d["rows"])
        except Exception:
            pass
        try:
            e = json.loads((ROOT / "src/web/site/eve/data/eve_landscape.json").read_text(encoding="utf-8"))
            ov = e.get("overview", {})
            if ov.get("loci") is not None:
                st["eve_loci"] = ov["loci"]
            if ov.get("host_families") is not None:
                st["eve_host_families"] = ov["host_families"]
        except Exception:
            pass
        try:
            s = json.loads((ROOT / "src/tools/rvpsd_structures/webapp/data/structures_index.json").read_text(encoding="utf-8"))
            n = s.get("count_proteins") if isinstance(s, dict) else (len(s) if isinstance(s, list) else None)
            if n:
                st["rvpsd_models"] = n
        except Exception:
            pass
        out = ROOT / "data" / "site" / "platform_stats.json"
        tmp = out.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "stats": st}, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, out)
        print(f"[OK] {out.relative_to(ROOT)}  stats={len(st)}")

    def sort_and_write(self, t0):
        self.emit_virus_records()
        self.emit_isolates()
        self.emit_structures()
        self.emit_pamir_mirnas()
        self.emit_orphans()
        self.emit_diseases()
        self.emit_outbreaks()
        self.emit_regulations()
        self.emit_platform_stats()
        with (OUT.parent / "species_crosswalk.tsv").open(encoding="utf-8-sig", newline="") as catalog:
            add_directory_links(self.records, csv.DictReader(catalog, delimiter="\t"))

        order = {t: i for i, t in enumerate(TYPE_ORDER)}

        def score(rec):
            return -sum(v for v in (rec.get("c") or {}).values() if isinstance(v, int))

        self.records.sort(key=lambda r: (order.get(r["t"], 99), score(r), r["n"].lower()))

        core = [r for r in self.records if r["t"] not in CORPUS_TYPES]
        corpus = [r for r in self.records if r["t"] in CORPUS_TYPES]
        counts = Counter(r["t"] for r in core)
        corpus_counts = Counter(r["t"] for r in corpus)
        generated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        schema = {"t": "type", "n": "label", "a": "aliases", "s": "sublabel",
                  "u": "primary url", "x": "extra module links", "c": "per-module counts",
                  "img": "thumbnail (virus with photos)",
                  "slug": "virus_pages profile slug (virus records)"}
        meta = {
            "generated": generated,
            "total": len(core),
            "counts": {t: counts[t] for t in TYPE_ORDER if counts[t]},
            "corpus_total": len(corpus),
            "corpus_counts": {t: corpus_counts[t] for t in TYPE_ORDER if corpus_counts[t]},
            "sources": self.sources,
            "warnings": self.warnings[:40],
            "warning_count": len(self.warnings),
            "schema": schema,
        }
        external = sum(item["u"].startswith("https://www.ncbi.nlm.nih.gov/Taxonomy/Browser/wwwtax.cgi?id=")
                       for item in core if item["t"] == "virus")
        if external:
            meta["directory_links"] = {"provider": "NCBI Taxonomy", "count": external,
                                       "scope": "External name lookups only; not PVDP profiles"}
        payload = {"meta": meta, "records": core}
        OUT.parent.mkdir(parents=True, exist_ok=True)
        tmp = OUT.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, OUT)

        corpus_meta = {
            "generated": generated,
            "total": len(corpus),
            "counts": {t: corpus_counts[t] for t in TYPE_ORDER if corpus_counts[t]},
            "parent_total": len(core),
            "schema": schema,
        }
        corpus_payload = {"meta": corpus_meta, "records": corpus}
        tmp_c = OUT_CORPUS.with_suffix(".json.tmp")
        with open(tmp_c, "w", encoding="utf-8") as fh:
            json.dump(corpus_payload, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp_c, OUT_CORPUS)

        size_mb = OUT.stat().st_size / 1e6
        csize_mb = OUT_CORPUS.stat().st_size / 1e6
        print(f"[OK] {OUT.relative_to(ROOT)}  core={len(core)}  size={size_mb:.2f} MB  "
              f"corpus={len(corpus)} ({csize_mb:.2f} MB)  elapsed={time.time()-t0:.1f}s")
        for t in TYPE_ORDER:
            if counts[t] or corpus_counts[t]:
                print(f"     {t:<10} {counts[t]:>6}  (+{corpus_counts[t]} corpus)")
        if self.warnings:
            print("[WARNINGS]")
            for w in self.warnings[:40]:
                print("  -", w)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    b = IndexBuilder()
    b.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
