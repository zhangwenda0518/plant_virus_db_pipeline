#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A9: 复核 DeepSeek P2 的 260 条 needs_review 断言。

流程
1. 规则预检（确定性、可复现）：
   - quote 是否点名目标物种（ICTV 名 / NCBI 异名 / 标准缩写）；
   - value 的核心事实（accession、株系/分离物名、基因、数值）是否能在 quote 中找到；
   - dimension 与 fact_type 是否一致；
   - 维度硬门槛：detection 必须是 assay，vector 必须有 vector taxon
     （传播方式可无介体，但必须有明确的传播途径），management 必须有具体措施，
     genotype 必须有 accession 或株系名；
   - 否定句 / 纯目录 / 纯摘要 / 跨物种 / URL 不可解析等风险。
2. 规则无法判定的行交给 deepseek-chat 复核（每批 5 条，并发 4）。
   返回 JSON：id, accept, reason, species_supported, value_supported, dimension_ok。
3. 保守 accept：只有 quote 明确点名物种且包含 value 核心事实才接受；
   LLM 的 accept 还要通过同样的确定性硬门槛复检，防止模型放水。

只写 src/tools/coverage_audit/out/deepseek_p2/ 下的输出，不修改
extracted_assertions.tsv / facts_structured.tsv / evidence.json。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# 路径与常量
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2].parent.parent
OUT = ROOT / "src/tools/coverage_audit" / "out" / "deepseek_p2"
SRC = OUT / "needs_review.tsv"
FACTS = OUT / "facts_structured.tsv"
ALIAS_PATH = ROOT / "data" / "site" / "species_aliases.tsv"
CACHE_DIR = OUT / "review_cache"

REVIEWED = OUT / "reviewed_facts.tsv"
REJECTED = OUT / "reviewed_rejected.tsv"
SUMMARY = OUT / "review_summary.json"
SAMPLE_MD = OUT / "review_sample.md"
MERGED = OUT / "facts_structured_reviewed.tsv"

CHAT_URL = "https://api.deepseek.com/chat/completions"
MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
PROMPT_VERSION = "a9-review-v1"
MAX_QUOTE_CHARS = 1400
MAX_VALUE_CHARS = 600
MAX_TITLE_CHARS = 240

# dimension -> 允许的 fact_type
DIM_FACT_TYPES = {
    "detection": {"assay", "detection", "method"},
    "vector": {"vector_taxon", "transmission", "vector"},
    "management": {"management", "control"},
    "genotype": {"genotype", "strain", "accession"},
}

STOP = {
    "the", "a", "an", "of", "and", "or", "in", "on", "for", "with", "to", "by",
    "is", "are", "was", "were", "be", "as", "at", "from", "that", "this", "its",
    "host", "hosts", "natural", "experimental", "wild", "reservoir", "reported",
    "first", "new", "novel", "associated", "using", "based", "via",
}

# GenBank / RefSeq accession: KF551583, NC_010840.1, GCF_001502775.2, JX422022
ACC_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Z]{1,4}_?\d{5,9})(?:\.(\d+))?(?![0-9])")
# 数值（先把 accession 遮掉，避免把 accession 里的数字当独立数值）
NUM_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?![0-9])")
NUM_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)?)\s*"
    r"(nt|bp|kbp|kb|min|mins|minute|minutes|h|hr|hrs|hour|hours|"
    r"s|sec|secs|second|seconds|%|nm|µm|μm|mm|cm|ml|µl|μl|mg|µg|μg|g|kg|dpi)\b",
    re.I)

# 分离物 / 株系名的上下文（允许 "isolates (BUR7, 8, ...)" 这种括号写法）
ISO_CTX_RE = re.compile(
    r"\b(?:isolates?|strains?|variants?|haplotypes?|phylogroups?|lineages?|"
    r"clades?|groups?|assembly)\s*[\(\[]?\s*"
    r"([A-Za-z0-9][A-Za-z0-9_.:/\-\[\]–—]{1,40})", re.I)
NAME_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]*(?:[-_\[][A-Za-z0-9_.:/\-\[\]]+)+)"
    r"(?![A-Za-z0-9])")
# 简单株系编号：BUR7 / NKJ1 / TC241 / KON-KG5 之外的紧凑写法
SIMPLE_ID_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z]{2,8}\d{1,4}[A-Za-z]?)(?![A-Za-z0-9])")
# 基因/蛋白编号不能被当成株系名（P3, C4, V2, RNA2, AC1, ORF1 ...）
GENE_LIKE_RE = re.compile(
    r"(?i)^(?:p|v|c|av|bc|bv|ac|orf|rna|dna|cp|mp|nia|nib|vpg|rdrp)\d+[a-z]?"
    r"(?:[-–]p?\d+[a-z]?)?$")
# phylogroup / lineage / clade / group + 罗马或阿拉伯编号
GROUP_LABEL_RE = re.compile(
    r"\b(?:phylogroup|phylo-?group|lineage|clade|group|genotype)\s+"
    r"([IVX]{1,4}|\d{1,2})\b", re.I)

ISO_STOP = {
    "from", "with", "was", "were", "is", "are", "of", "and", "or", "the", "a",
    "an", "in", "on", "at", "by", "to", "for", "that", "this", "which", "showed",
    "had", "has", "contains", "carrying", "named", "designated", "referred",
    "described", "obtained", "collected", "identified", "detected", "used",
    "tested", "analyzed", "sequenced", "reported", "isolated", "classified",
    "based", "belonging", "related", "similar", "different", "same", "two",
    "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "reference", "referenced", "accession", "accessions", "include", "includes",
    "including", "indo", "pak", "subcontinent", "middle", "east", "africa",
    "asia", "europe", "america", "china", "india", "japan", "korea",
    "isolate", "isolates", "strain", "strains", "variant", "variants",
    "haplotype", "haplotypes", "phylogroup", "phylogroups", "lineage",
    "lineages", "clade", "clades", "group", "groups",
    "divided", "comprising", "comprised", "clustered", "grouped", "separated",
    "split", "formed", "showed", "shown", "revealed", "indicating", "suggests",
    "suggesting", "belong", "belonging", "within", "among", "major", "minor",
    "phylogenetic", "analysis", "sequence", "sequences", "collected", "found",
    "occurred", "observed", "present", "tested", "sampled", "surveyed",
    "species", "exemplar", "relation", "relations", "type", "material",
}

METHOD_ACRONYMS = {
    "RT-PCR", "PCR", "QPCR", "RT-QPCR", "ELISA", "DAS-ELISA", "TAS-ELISA",
    "LAMP", "RT-LAMP", "HTS", "SRNA", "MRNA", "DNA", "RNA", "CDNA", "DNA-A",
    "DNA-B", "RNA-1", "RNA-2", "RNA-3", "PCR-DGGE", "MPCR", "CRISPR", "LFD",
    "RPA", "HDA", "NASBA", "CP", "AC1", "AC2", "AC3", "AC4", "AV1", "AV2",
    "BC1", "BV1", "REP", "MP", "NIA", "NIB", "VPG", "RDRP", "HSP70H", "ORF",
    "UTR", "ICTV", "NCBI", "REFSEQ", "GENBANK", "BLAST", "BEMITA", "PSECCI",
    "EPPO", "FAO", "USDA", "BLASTN",
}

# 检测 assay：canonical -> 正则
ASSAY_DEFS = [
    ("ELISA", r"\bELISA\b|\bDAS-ELISA\b|\bTAS-ELISA\b"),
    ("PCR", r"\bPCR\b"),
    ("RT-PCR", r"\bRT-?PCR\b|\breverse transcription[- ]polymerase chain reaction\b"),
    ("qPCR", r"\bqPCR\b|\bRT-qPCR\b|\breal[- ]time PCR\b|\bquantitative PCR\b"),
    ("LAMP", r"\b(?:RT-)?LAMP\b|\bloop-mediated isothermal amplification\b"),
    ("RPA", r"\bRPA\b|\brecombinase polymerase amplification\b"),
    ("HDA", r"\bHDA\b|\bhelicase-dependent amplification\b"),
    ("NASBA", r"\bNASBA\b"),
    ("HTS", r"\bHTS\b|\bhigh[- ]throughput sequencing\b|\bsRNA\b|\bsmall RNA\b|\bIllumina\b"),
    ("lateral flow", r"\blateral flow\b|\bimmunochromatograph\w*|\bLFD\b"),
    ("CRISPR", r"\bCRISPR\b|\bCas\d+\b"),
    ("hybridization", r"\bhybridi[sz]ation\b|\bdot blot\b|\bNorthern blot\b"),
    ("microarray", r"\bmicroarray\b"),
    ("biosensor", r"\bbiosensor\b"),
    ("PCR-DGGE", r"\bPCR-DGGE\b|\bDGGE\b"),
    ("multiplex PCR", r"\bmultiplex (?:RT-)?PCR\b|\bmPCR\b"),
    ("immunoassay", r"\bimmunoassay\b|\bserolog\w+"),
    ("bioassay", r"\bbioassay\b|\bindicator plant\b|\bgraft(?:ing)? index\b"),
]

# 基因 / 靶标
GENE_DEFS = [
    ("coat protein", r"\bcoat protein\b|\bCP\b|\bAV1\b"),
    ("replicase", r"\breplicase\b"),
    ("AC1", r"\bAC1\b|\bRep\b"),
    ("AC2", r"\bAC2\b"),
    ("AC3", r"\bAC3\b"),
    ("AC4", r"\bAC4\b"),
    ("AV1", r"\bAV1\b"),
    ("AV2", r"\bAV2\b"),
    ("BC1", r"\bBC1\b"),
    ("BV1", r"\bBV1\b"),
    ("HSP70h", r"\bHSP70h\b"),
    ("βC1", r"βC1|\bBC1\b"),
    ("nucleocapsid", r"\bnucleocapsid\b|\bN gene\b"),
    ("RdRp", r"\bRdRp\b|\bRNA-dependent RNA polymerase\b"),
    ("movement protein", r"\bmovement protein\b|\bMP\b"),
    ("NIa", r"\bNIa\b"),
    ("NIb", r"\bNIb\b"),
    ("VPg", r"\bVPg\b"),
    ("ORF", r"\bORF\d?\b"),
]

# 介体分类单元（属/种/科）；generic 只用于传播方式行
VECTOR_TAXON_DEFS = [
    ("Bemisia tabaci", r"\bBemisia tabaci\b|\bB\.\s*tabaci\b"),
    ("Bemisia", r"\bBemisia\b"),
    ("Trialeurodes vaporariorum", r"\bTrialeurodes vaporariorum\b|\bT\.\s*vaporariorum\b"),
    ("Trialeurodes", r"\bTrialeurodes\b"),
    ("Aleurodicus", r"\bAleurodicus\b"),
    ("Myzus persicae", r"\bMyzus persicae\b|\bM\.\s*persicae\b"),
    ("Myzus", r"\bMyzus\b"),
    ("Aphis", r"\bAphis\b"),
    ("Macrosiphum", r"\bMacrosiphum\b"),
    ("Rhopalosiphum", r"\bRhopalosiphum\b"),
    ("Frankliniella", r"\bFrankliniella\b"),
    ("Thrips tabaci", r"\bThrips tabaci\b"),
    ("Thrips", r"\bThrips\b"),
    ("Aceria", r"\bAceria\b"),
    ("Eriophyes", r"\bEriophyes\b"),
    ("Tetranychus", r"\bTetranychus\b"),
    ("Euphyllura olivina", r"\bEuphyllura olivina\b"),
    ("Euphyllura", r"\bEuphyllura\b"),
    ("Bactericera", r"\bBactericera\b"),
    ("Cacopsylla", r"\bCacopsylla\b"),
    ("Nephotettix", r"\bNephotettix\b"),
    ("Cicadellidae", r"\bCicadellidae\b"),
    ("Planococcus citri", r"\bPlanococcus citri\b|\bP\.\s*citri\b"),
    ("Planococcus", r"\bPlanococcus\b"),
    ("Pseudococcus", r"\bPseudococcus\b"),
    ("Sogatella", r"\bSogatella\b"),
    ("Laodelphax", r"\bLaodelphax\b"),
    ("Peregrinus", r"\bPeregrinus\b"),
    ("Xiphinema", r"\bXiphinema\b"),
    ("Paratrichodorus", r"\bParatrichodorus\b"),
    ("Olpidium", r"\bOlpidium\b"),
    ("Polymyxa", r"\bPolymyxa\b"),
]

GENERIC_VECTOR_RE = re.compile(
    r"\bwhitefl(?:y|ies)\b|\baphids?\b|\bthrips\b|\bmites?\b|\bpsyllids?\b|"
    r"\bleafhoppers?\b|\bmealybugs?\b|\bbeetles?\b", re.I)

# 传播方式
TRANSMISSION_MODES = {
    "semipersistent": r"\bsemi-?persistent\b",
    "non-persistent": r"\bnon-?persistent\b",
    "persistent": r"\bpersistent\b",
    "circulative": r"\bcirculative\b",
    "propagative": r"\bpropagative\b",
    "mechanical": r"\bmechanical(?:ly)?\b",
    "seed": r"\bseed(?:-borne)?\b",
    "pollen": r"\bpollen\b",
    "graft": r"\bgraft(?:ing|ed)?\b",
    "vegetative": r"\bvegetative propagation\b|\bbudding\b|\bcuttings?\b|\btubers?\b",
}
ABIOTIC_MODES = {"mechanical", "seed", "pollen", "graft", "vegetative"}

# 管理措施
MEASURE_DEFS = [
    ("resistance", r"\bresistan\w*|\bR gene\b|\bTy-\d+\b"),
    ("cultivar", r"\bcultivar\w*|\bvariet(?:y|ies)\b"),
    ("chemical control", r"\binsecticide\w*|\bacaricide\w*|\bchemical control\b|\bspray\w*"),
    ("vector control", r"\bvector control\b|\binsecticide\w*"),
    ("roguing", r"\brogue\w*|\brouging\b|\beradicat\w*|\bdestruction of infected\b|"
                r"\bremoval of infected\b|\buproot\w*"),
    ("sanitation", r"\bsanitation\b|\bhygiene\b|\bdisinfect\w*|\bclean planting material\b"),
    ("quarantine", r"\bquarantine\b|\bcertification\b|\bcertified seed\b|\bindexing\b"),
    ("cross-protection", r"\bcross[- ]protection\b|\bprotective strain\b"),
    ("transgenic", r"\btransgenic\b|\bgenetic(?:ally)? engineered\b|\bRNAi\b|"
                   r"\bgene silencing\b"),
    ("thermotherapy", r"\bthermotherapy\b|\bheat treatment\b|\bmeristem (?:culture|tip)\b"),
    ("biological control", r"\bbiological control\b|\bbiocontrol\b|\bantagonist\w*"),
    ("cultural control", r"\btrap crop\b|\bbarrier\b|\bmulch\w*|\bnet(?:ting)?\b|"
                         r"\bcrop rotation\b"),
]
NEG_MGMT_RE = re.compile(
    r"\bno\s+(?:known|effective|reliable|available)?\s*"
    r"(?:control|management|treatment|measures?)\b|"
    r"\bnone\s+(?:known|available|effective)\b|"
    r"\bnot\s+(?:known|available|effective)\b", re.I)

NEG_CONTRA_RE = re.compile(
    r"\bnot\s+(?:transmitted|detected|found|associated|a vector|present|reported)\b|"
    r"\bno\s+(?:evidence|report|known|association)\b|"
    r"\bfailed\s+to\s+detect\b|\bnegative\s+for\b", re.I)

WRONG_VERDICT_RE = re.compile(
    r"\bnot (?:an )?ideal\b|\bfailed\b|\bnot suitable\b|\bineffective\b|"
    r"\bpoor\b|\bunsuccessful\b", re.I)

ABSTRACT_RE = re.compile(
    r"^(?:this study|here we|we (?:report|describe|present|developed)|"
    r"in this (?:study|work))", re.I)

FAILURES: list[dict] = []
LLM_STATS = Counter()

# value 里常见但不应算“新增事实”的元词/连接词；用于检测 value 是否超出 quote
GENERIC_TERMS = {
    "reference", "references", "reported", "report", "reports", "genome",
    "genomes", "complete", "partial", "sequence", "sequences", "isolate",
    "isolates", "strain", "strains", "variant", "variants", "accession",
    "accessions", "assembly", "assemblies", "genbank", "refseq", "ictv",
    "species", "exemplar", "type", "material", "related", "closest",
    "identical", "comparison", "comparisons", "analysis", "analyses",
    "detection", "detected", "detect", "detects", "assay", "assays", "method",
    "methods", "using", "used", "based", "sample", "samples", "plant", "plants",
    "virus", "viruses", "isolated", "obtained", "collected", "identified",
    "classified", "belonging", "group", "groups", "lineage", "lineages",
    "clade", "clades", "phylogroup", "phylogroups", "region", "regions",
    "fragment", "fragments", "expected", "yielding", "producing", "targeting",
    "specific", "respectively", "showed", "shown", "found", "present",
    "positive", "negative", "potential", "known", "described", "new", "novel",
    "first", "major", "minor", "different", "similar", "same", "also",
    "however", "these", "those", "their", "which", "while", "during", "through",
    "including", "include", "includes", "containing", "contains", "putative",
    "predicted", "representative", "segment", "segments", "protein", "proteins",
    "gene", "genes", "size", "length", "full", "number", "numbers", "rate",
    "rates", "value", "values", "level", "levels", "site", "sites", "position",
    "positions", "frame", "frames", "amino", "nucleotide", "nucleotides",
    "product", "products", "primer", "primers", "pair", "pairs", "portion",
    "part", "parts", "end", "ends", "start", "starts", "left", "right", "near",
    "close", "highly", "approximately", "about", "around", "nearly", "almost",
    "like", "than", "then", "when", "where", "into", "over", "under", "between",
    "among", "within", "without", "after", "before", "case", "cases", "study",
    "studies", "work", "paper", "result", "results", "data", "table", "tables",
}


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def load_api_key() -> str:
    """DEEPSEEK_API_KEY 优先；否则沿用仓库既有 DEFAULT_KEY 约定。

    密钥只在本进程内使用，绝不打印、不写日志。
    """
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    p = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r"^DEFAULT_KEY\s*=\s*['\"]([^'\"]+)['\"]", text, re.M)
    return m.group(1).strip() if m else ""


def read_tsv(path: Path) -> tuple[list[dict], list[str]]:
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        return list(rd), list(rd.fieldnames or [])


def write_tsv_atomic(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t",
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def norm_name(text: str) -> str:
    """小写、统一横线/下划线/括号，并在字母-数字边界插入空格。

    这样 PMWaV-3 / PMWaV3 / PMWaV 3 会归一成同一个串。
    """
    s = unicodedata.normalize("NFKC", text or "").lower()
    s = re.sub(r"[_\-–—\[\]\(\)]+", " ", s)
    s = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def acronyms(name: str) -> set[str]:
    stop = {"of", "the", "and", "in", "for", "a", "an", "to", "on", "with", "s"}
    letters = [w[0].upper() for w in re.findall(r"[A-Za-z]+", name or "")
               if w.lower() not in stop]
    out = set()
    if 3 <= len(letters) <= 8:
        out.add("".join(letters))
    return out


def accessions(text: str) -> dict[str, set[str]]:
    """返回 base accession -> {version}。比较时只比 base，忽略版本号差异。"""
    out: dict[str, set[str]] = {}
    for m in ACC_RE.finditer(text or ""):
        out.setdefault(m.group(1).upper(), set()).add(m.group(2) or "")
    return out


def numbers(text: str) -> set[str]:
    masked = ACC_RE.sub(" ", text or "")
    out = set()
    for m in NUM_RE.finditer(masked):
        val = m.group(1).replace(",", "")
        if m.group(2):
            val += "." + m.group(2)
        out.add(val)
    return out


def num_units(text: str) -> set[tuple[str, float]]:
    """数值+单位归一：长度 1 bp=1 nt，1 kb=1000 bp；时间统一到分钟。"""
    out: set[tuple[str, float]] = set()
    for m in NUM_UNIT_RE.finditer(text or ""):
        try:
            val = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        unit = m.group(2).lower()
        if unit in {"nt", "bp"}:
            out.add(("len", val))
        elif unit in {"kb", "kbp"}:
            out.add(("len", val * 1000))
        elif unit in {"min", "mins", "minute", "minutes"}:
            out.add(("min", val))
        elif unit in {"h", "hr", "hrs", "hour", "hours"}:
            out.add(("min", val * 60))
        elif unit in {"s", "sec", "secs", "second", "seconds"}:
            out.add(("min", val / 60.0))
        elif unit == "%":
            out.add(("pct", val))
        else:
            out.add((unit, val))
    return out


def name_tokens(text: str) -> set[str]:
    """提取分离物/株系/组装名等标识符（归一化后返回）。"""
    out: set[str] = set()
    for m in NAME_RE.finditer(text or ""):
        tok = m.group(1)
        upper = tok.upper().replace("_", "-")
        if upper in METHOD_ACRONYMS:
            continue
        if GENE_LIKE_RE.match(tok):
            continue
        if re.match(r"(?i)(?:dna|rna)[- ]", tok):
            continue
        if not re.search(r"\d", tok) and not (
                re.search(r"[a-z]", tok) and re.search(r"[A-Z]", tok)):
            continue
        if len(tok) < 4:
            continue
        out.add(norm_name(tok))
    for m in SIMPLE_ID_RE.finditer(text or ""):
        tok = m.group(1)
        if tok.upper() in METHOD_ACRONYMS or GENE_LIKE_RE.match(tok):
            continue
        out.add(norm_name(tok))
    for m in ISO_CTX_RE.finditer(text or ""):
        tok = m.group(1).strip(".,;:")
        if tok.lower() in ISO_STOP or len(tok) < 2:
            continue
        parts = norm_name(tok).split()
        if parts and all(p in ISO_STOP for p in parts):
            continue
        if re.fullmatch(r"[IVX]+", tok, re.I):
            continue  # phylogroup 编号由 group_labels 处理
        if re.fullmatch(r"\d{1,3}", tok):
            # "Isolate 2" 这类编号只有在 quote 同短语出现时才算支持
            out.add(norm_name("isolate " + tok))
        else:
            out.add(norm_name(tok))
    # "Strains of CLCuKoV: Burewala (Bur), Layyah (Lay) ..." 这类株系清单
    if re.search(r"\bstrain", text or "", re.I):
        for m in re.finditer(r"\b([A-Z][a-z]{3,})\b", text or ""):
            tok = m.group(1)
            low = tok.lower()
            if low in ISO_STOP or low in STOP or low.startswith("strain"):
                continue
            out.add(norm_name(tok))
    return out


def group_labels(text: str) -> set[str]:
    """phylogroup/lineage/clade/group + 编号，作为 genotype 的株系级标识。"""
    return {m.group(1).upper() for m in GROUP_LABEL_RE.finditer(text or "")}


def name_supported(token: str, quote: str) -> bool:
    """株系名是否被 quote 支持；兼容 'BUR7, 8, 9, 12' 这种压缩列表。"""
    qn = norm_name(quote)
    if not token:
        return False
    if token in qn:
        return True
    m = re.fullmatch(r"([a-z]{2,10}) (\d{1,4})", token)
    if m:
        stem, num = m.groups()
        for mm in re.finditer(
                re.escape(stem) + r"\s*(\d{1,4})"
                r"((?:\s*[,/]\s*\d{1,4}){2,})", qn):
            nums = {mm.group(1)} | set(re.findall(r"\d{1,4}", mm.group(2)))
            if num in nums:
                return True
    return False


def gene_names(text: str) -> set[str]:
    out = set()
    for name, pat in GENE_DEFS:
        if re.search(pat, text or "", re.I):
            out.add(name)
    return out


def assay_names(text: str) -> set[str]:
    out = set()
    for name, pat in ASSAY_DEFS:
        if re.search(pat, text or "", re.I):
            out.add(name)
    return out


def vector_taxa(text: str) -> set[str]:
    out = set()
    for name, pat in VECTOR_TAXON_DEFS:
        if re.search(pat, text or "", re.I):
            out.add(name)
    return out


def vector_supported(name: str, quote: str) -> bool:
    q = quote or ""
    if re.search(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", q, re.I):
        return True
    if name == "Bemisia tabaci" and re.search(r"\bB\.?\s*tabaci\b", q, re.I):
        return True
    if name == "Trialeurodes vaporariorum" and re.search(
            r"\bT\.?\s*vaporariorum\b", q, re.I):
        return True
    if name == "Myzus persicae" and re.search(r"\bM\.?\s*persicae\b", q, re.I):
        return True
    if name == "Planococcus citri" and re.search(r"\bP\.?\s*citri\b", q, re.I):
        return True
    return False


def transmission_modes(text: str) -> set[str]:
    out = set()
    t = text or ""
    if re.search(TRANSMISSION_MODES["semipersistent"], t, re.I):
        out.add("semipersistent")
    elif re.search(TRANSMISSION_MODES["persistent"], t, re.I):
        out.add("persistent")
    if re.search(TRANSMISSION_MODES["non-persistent"], t, re.I):
        out.add("non-persistent")
    for name in ("circulative", "propagative", "mechanical", "seed",
                 "pollen", "graft", "vegetative"):
        if re.search(TRANSMISSION_MODES[name], t, re.I):
            out.add(name)
    return out


def measure_names(text: str) -> set[str]:
    out = set()
    for name, pat in MEASURE_DEFS:
        if re.search(pat, text or "", re.I):
            out.add(name)
    return out


def species_word_tokens(matcher: "SpeciesMatcher", species: str) -> set[str]:
    out = set()
    for form in matcher.forms(species) | {species}:
        out |= {w for w in re.findall(r"[a-z]{4,}", form.lower())}
    return out


def unsupported_details(value: str, quote: str, matcher: "SpeciesMatcher",
                       species: str) -> list[str]:
    """value 中无法在 quote 找到的具体细节词（排除物种名与元词）。

    这是对 LLM 的确定性兜底：模型常把 “dye/agarose gel” 之类新增细节
    说成 minor 而放行。这里按 6 字符词干 + 复数归一比较。
    """
    q_words = re.findall(r"[a-z]{4,}", (quote or "").lower())
    q_stems = {w.rstrip("s")[:6] for w in q_words}
    sp = species_word_tokens(matcher, species)
    missing = set()
    for w in re.findall(r"[a-z]{4,}", (value or "").lower()):
        if w in STOP or w in GENERIC_TERMS or w in sp:
            continue
        if w.rstrip("s")[:6] in q_stems:
            continue
        missing.add(w)
    return sorted(missing)


def value_cover(value: str, quote: str) -> float:
    """value 的内容词有多少比例能在 quote 里找到（与原提取脚本一致）。"""
    toks = [
        t for t in re.findall(
            r"[a-z0-9\u4e00-\u9fff][a-z0-9\-\.\u4e00-\u9fff]*",
            (value or "").lower())
        if len(t) >= 3 and t not in STOP
    ]
    if not toks:
        return 1.0
    q = (quote or "").lower()
    return sum(1 for t in toks if t in q) / len(toks)


def is_satellite(species: str) -> bool:
    return bool(re.search(
        r"\b(?:alpha|beta|delta)?satellite\b", species or "", re.I))


def norm_symbol(species: str) -> str:
    """去掉命名人/comb. nov. 等尾巴，便于匹配。"""
    s = re.sub(
        r"\s+(?:ex|emend\.?|comb\.?\s*nov\.?|nom\.?\s*cons\.?)\b.*$",
        "", species or "", flags=re.I)
    return s.strip()


class SpeciesMatcher:
    def __init__(self, alias_path: Path):
        self.alias: dict[str, dict] = {}
        if alias_path.exists():
            with open(alias_path, encoding="utf-8-sig", errors="replace",
                      newline="") as fh:
                for row in csv.DictReader(fh, delimiter="\t"):
                    ictv = (row.get("ictv_name") or "").strip()
                    if ictv:
                        self.alias[ictv] = row
        self._cache: dict[str, set[str]] = {}

    def forms(self, species: str) -> set[str]:
        key = norm_symbol(species)
        if key in self._cache:
            return self._cache[key]
        out = {norm_name(key)}
        row = self.alias.get(key) or self.alias.get(species)

        def add_name(name: str) -> None:
            n = norm_name(name)
            if len(n) <= 6:
                return
            out.add(n)
            out.update(norm_name(a) for a in acronyms(n))
            # 常见省写：Cassava frogskin associated virus -> ... frogskin virus
            if re.search(r"\bassociated\b", n):
                v = re.sub(r"\bassociated\b", " ", n)
                v = re.sub(r"\s+", " ", v).strip()
                if len(v) > 6:
                    out.add(v)
                    out.update(norm_name(a) for a in acronyms(v))
            # 只在 "virus" 后面还有限定词时省略 virus：
            # Barley yellow dwarf virus GPV -> barley yellow dwarf gpv
            if re.search(r"\bvirus\s+\S+", n):
                v = re.sub(r"\bvirus\b", " ", n, count=1)
                v = re.sub(r"\s+", " ", v).strip()
                if len(v) > 6:
                    out.add(v)
                    out.update(norm_name(a) for a in acronyms(v))

        add_name(key)
        if row:
            for n in (row.get("ncbi_names") or "").split(";"):
                n = re.sub(r"\[[^\]]*\]", "", n).strip()
                if len(n) > 6:
                    add_name(n)
                    # "Cotton leaf curl Kokhran virus-Burewala" -> 基础种名，
                    # 使 quote 里的 "…Kokhran virus-72b" 也能命中。
                    base = re.sub(r"(?i)^(.*?\bvirus)\s*[-–]\s*.*$", r"\1", n).strip()
                    if base != n and len(base) > 6:
                        add_name(base)
            for a in (row.get("abbreviations") or "").split(";"):
                a = a.strip()
                if 2 < len(a) <= 16:
                    out.add(norm_name(a))
        out.discard("")
        self._cache[key] = out
        return out

    def initialism_hit(self, quote: str, species: str) -> bool:
        """CLCuKoV 这类缩写：quote 中大写字母序列 == 物种名首字母序列。"""
        targets = set()
        names = [norm_symbol(species)]
        row = self.alias.get(norm_symbol(species)) or self.alias.get(species)
        if row:
            names += [re.sub(r"\[[^\]]*\]", "", n).strip()
                      for n in (row.get("ncbi_names") or "").split(";") if n.strip()]
        for name in names:
            words = re.findall(r"[A-Za-z]+", name)
            if len(words) >= 3:
                targets.add("".join(w[0].upper() for w in words))
        if not targets:
            return False
        for m in re.finditer(r"\b[A-Za-z]{3,12}\b", quote or ""):
            tok = m.group(0)
            upper = "".join(c for c in tok if c.isupper())
            # 只认混合大小写的病毒缩写（CLCuKoV / ToLCV / MeYVMV），
            # 避免 PCR / RNA / DNA / ICTV 这类全大写通用词误命中。
            if len(upper) >= 3 and any(c.islower() for c in tok) and upper in targets:
                return True
        return False

    def mention(self, quote: str, species: str) -> str:
        """返回 hit / hit_abbrev / none。只看 quote，不用标题或 value 代替。"""
        qn = norm_name(quote)
        if not qn:
            return "none"
        sp = norm_name(norm_symbol(species))
        if sp and sp in qn:
            return "hit"
        for form in self.forms(species):
            if len(form) >= 8 and form in qn:
                return "hit"
            if 3 <= len(form) <= 8 and re.search(
                    r"(?<![A-Za-z0-9])" + re.escape(form) + r"(?![A-Za-z0-9])",
                    qn):
                return "hit_abbrev"
        if self.initialism_hit(quote, species):
            return "hit_abbrev"
        toks = [x for x in sp.split() if len(x) > 3]
        if len(toks) >= 2 and all(t in qn for t in toks):
            return "hit"
        return "none"

    def precomputed_ok(self, row: dict) -> bool:
        """提取阶段的缩写回填可信度较高，但必须是同一个物种的别名。"""
        if row.get("species_in_quote") not in ("hit", "hit_abbrev"):
            return False
        stated = norm_name(row.get("species_stated", ""))
        if not stated:
            return False
        for form in self.forms(row.get("species", "")):
            if len(form) >= 6 and (form in stated or stated in form):
                return True
        return False


# ---------------------------------------------------------------------------
# 规则预检
# ---------------------------------------------------------------------------

def url_check(row: dict) -> tuple[bool, str]:
    """返回 (allowed, note)。只有可无损修正的 PubMed 双斜杠才放行。"""
    url = (row.get("source_url") or "").strip()
    if not url:
        return False, "missing_source_url"
    if row.get("url_resolved") != "unresolved":
        return True, ""
    fixed = re.sub(r"(\.gov)//+", r"\1/", url)
    if re.fullmatch(r"https?://pubmed\.ncbi\.nlm\.nih\.gov/\d+/?", fixed):
        return True, "url_normalized"
    return False, "url_unresolved"


def hard_reject(code: str, detail: str = "") -> dict:
    return {"decision": "reject", "code": code, "detail": detail,
            "soft": [], "cov": 0.0, "species_kind": ""}


def precheck(row: dict, matcher: SpeciesMatcher) -> dict:
    value = row.get("value", "") or ""
    quote = row.get("quote", "") or ""
    dim = row.get("dimension", "") or ""
    ft = row.get("fact_type", "") or ""
    species = row.get("species", "") or ""

    soft: list[str] = []

    # 1) quote 基本完整性
    if not quote.strip():
        return hard_reject("empty_quote")
    if len(quote.strip()) < 25 and not accessions(quote) and not numbers(quote) \
            and not name_tokens(quote):
        return hard_reject("quote_too_short")

    # 2) dimension / fact_type 一致性
    allowed = DIM_FACT_TYPES.get(dim)
    if not allowed:
        return hard_reject("unknown_dimension", dim)
    if ft not in allowed:
        return hard_reject("dimension_fact_type_mismatch", f"{dim}/{ft}")

    # 3) URL 可解析性
    ok_url, url_note = url_check(row)
    if not ok_url:
        return hard_reject(url_note)
    if url_note:
        soft.append(url_note)

    # 4) 物种必须在 quote 中明确出现
    kind = matcher.mention(quote, species)
    if kind == "none" and matcher.precomputed_ok(row):
        kind = "hit_precomputed"
    if kind == "none":
        return hard_reject("species_not_in_quote")

    # 5) 维度硬门槛
    if dim == "detection":
        av, aq = assay_names(value), assay_names(quote)
        if not av:
            return hard_reject("not_an_assay")
        if not (av & aq):
            return hard_reject("assay_not_in_quote",
                               "value=" + ",".join(sorted(av)))
        if av - aq:
            soft.append("assay_label_partial")

        gv, gq = gene_names(value), gene_names(quote)
        if gv and not (gv & gq):
            return hard_reject("target_gene_not_in_quote",
                               "value=" + ",".join(sorted(gv)))
        if gv - gq:
            soft.append("gene_label_partial")

        if row.get("detection_strength") == "weak":
            soft.append("weak_detection")
        if WRONG_VERDICT_RE.search(value):
            soft.append("negative_evaluation")

    elif dim == "genotype":
        av = accessions(value)
        nv = name_tokens(value)
        gl = group_labels(value)
        if not av and not nv and not gl:
            return hard_reject("no_accession_or_strain")
        if gl and not (gl & group_labels(quote)):
            return hard_reject("group_label_not_in_quote",
                               "value=" + ",".join(sorted(gl)))

    elif dim == "vector":
        if ft == "transmission":
            mv, mq = transmission_modes(value), transmission_modes(quote)
            if not mv:
                return hard_reject("no_transmission_mode")
            if not (mv & mq):
                return hard_reject("transmission_mode_not_in_quote",
                                   "value=" + ",".join(sorted(mv)))
            if mv - mq:
                soft.append("transmission_label_partial")
            if (mv - ABIOTIC_MODES) and not vector_taxa(value):
                return hard_reject("no_vector_taxon")
        else:
            vt = vector_taxa(value)
            if not vt:
                return hard_reject("no_vector_taxon")
            missing = [t for t in vt if not vector_supported(t, quote)]
            if missing:
                return hard_reject("vector_not_in_quote", "value=" + ",".join(missing))
            if is_satellite(species):
                return hard_reject("satellite_vector_attribution")

    elif dim == "management":
        if NEG_MGMT_RE.search(value):
            return hard_reject("negative_management_claim")
        mv, mq = measure_names(value), measure_names(quote)
        if not mv:
            return hard_reject("no_concrete_measure")
        if not (mv & mq):
            return hard_reject("measure_not_in_quote",
                               "value=" + ",".join(sorted(mv)))
        if mv - mq:
            soft.append("measure_label_partial")

    # 6) value 核心事实：accession / 株系名 / 基因必须逐项出现在 quote
    acc_v, acc_q = accessions(value), accessions(quote)
    missing_acc = sorted(set(acc_v) - set(acc_q))
    if missing_acc:
        return hard_reject("accession_not_in_quote", ",".join(missing_acc))

    names_v = name_tokens(value)
    missing_names = sorted(n for n in names_v if not name_supported(n, quote))
    if missing_names:
        if dim == "genotype":
            return hard_reject("isolate_not_in_quote",
                               ";".join(missing_names[:6]))
        # 非 genotype 维度里，株系/引物表的简称常被 quote 用缩写写法带过，
        # 交给 LLM 判断，避免把 "PMWaV-1, -2, -3" 这类正常写法误杀。
        soft.append("isolate_label_partial:" + ";".join(missing_names[:4]))

    gv, gq = gene_names(value), gene_names(quote)
    if gv and not (gv & gq):
        if dim == "detection":
            return hard_reject("target_gene_not_in_quote",
                               "value=" + ",".join(sorted(gv)))
        soft.append("gene_label_partial:" + ",".join(sorted(gv - gq)))

    # 7) 数值：允许单位差异，但不能完全不出现
    num_v, num_q = numbers(value), numbers(quote)
    missing_nums = sorted(num_v - num_q)
    if missing_nums:
        soft.append("number_not_in_quote:" + ",".join(missing_nums[:6]))
    uv, uq = num_units(value), num_units(quote)
    if uv and not (uv & uq) and not missing_nums:
        soft.append("unit_diff")

    details = unsupported_details(value, quote, matcher, species)
    if len(details) >= 2:
        soft.append("unsupported_detail:" + ",".join(details[:6]))

    # 8) 否定 / 跨物种 / 目录 / 摘要
    if NEG_CONTRA_RE.search(quote) and not re.search(
            r"\b(?:no|not|never|failed|without|negative)\b", value, re.I):
        soft.append("negated_context")
    virus_names = set(re.findall(
        r"\b[A-Z][a-z]+(?:\s+[a-z]+){1,4}\s+virus\b", quote))
    if len(virus_names) >= 2:
        soft.append("multi_virus_context")
    cat_like = quote.count("|") >= 4
    if cat_like:
        soft.append("catalog_shape")
        if not accessions(quote) and quote.count("|") >= 8 and value_cover(value, quote) < 0.4:
            return hard_reject("catalog_only")
    if ABSTRACT_RE.match(quote.strip()) and not accessions(quote) \
            and not numbers(quote) and value_cover(value, quote) < 0.5:
        return hard_reject("abstract_only")

    cov = value_cover(value, quote)
    if cov < 0.34:
        return hard_reject("value_not_in_quote", f"cover={cov:.2f}")

    # 9) 规则可判定的接受：无 soft flag，核心事实齐全，覆盖率足够
    hard_ok = not missing_acc and not missing_names and not (
        gv and not (gv & gq)) and not missing_nums
    if hard_ok and not soft and cov >= 0.75:
        return {"decision": "accept", "code": "rule_accept", "detail": "",
                "soft": [], "cov": cov, "species_kind": kind}

    return {"decision": "llm", "code": "needs_llm", "detail": "",
            "soft": soft, "cov": cov, "species_kind": kind}


# ---------------------------------------------------------------------------
# DeepSeek 复核
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are a strict scientific fact reviewer for a plant-virus database.
For each item decide whether the extracted assertion (VALUE) is directly and explicitly
supported by the quoted evidence (QUOTE). Be conservative: when in doubt, reject.

Rules:
1. species_supported = true ONLY if QUOTE itself explicitly names the target species,
   one of the aliases/abbreviations supplied in "aliases", or an unambiguous standard
   abbreviation that appears in QUOTE. A table row without the virus name, the VALUE
   text, the article title, or a bare "the virus" does NOT count. If QUOTE is about a
   different virus, set false.
2. value_supported = true ONLY if every core element of VALUE (numbers with units,
   accessions, isolate/strain names, assay method, target gene, vector taxon,
   transmission mode, management measure) is present in QUOTE. Paraphrasing connective
   words is fine; details added beyond QUOTE are not. Never use outside knowledge to
   fill gaps.
3. dimension_ok:
   - detection: a reusable diagnostic assay (ELISA, PCR/RT-PCR/qPCR, LAMP, RPA, HTS,
     lateral flow, hybridization, etc.). Cloning, routine sequencing, primer design
     alone, or a purely negative evaluation ("not ideal") is NOT a reusable assay.
     A concrete assay that was actually used is acceptable even if not fully
     parameterized.
   - vector: a vector taxon must be named. For transmission rows, a mode/route must be
     named; seed/pollen/mechanical/graft/vegetative routes are acceptable without an
     insect vector.
   - management: a concrete measure (resistance, roguing, insecticide, quarantine,
     cross-protection, sanitation, thermotherapy, etc.). "No known control" is NOT a
     measure.
   - genotype: an accession or an isolate/strain name is required.
4. Negated, hypothetical, or cross-species statements do not support the assertion.
5. accept = true only when species_supported, value_supported and dimension_ok are all
   true. Otherwise accept = false.

Return ONLY a JSON object with this exact shape:
{"results":[{"id":"<id>","accept":true,"reason":"<=30 words",
"species_supported":true,"value_supported":true,"dimension_ok":true}]}
Include one result for every input id, in the same order."""


def build_llm_items(batch: list[tuple[int, dict, dict]],
                    matcher: SpeciesMatcher) -> list[dict]:
    items = []
    for idx, row, pc in batch:
        aliases = sorted(matcher.forms(row.get("species", "")))[:10]
        items.append({
            "id": f"r{idx:03d}",
            "species": row.get("species", ""),
            "aliases": aliases,
            "dimension": row.get("dimension", ""),
            "fact_type": row.get("fact_type", ""),
            "value": (row.get("value", "") or "")[:MAX_VALUE_CHARS],
            "quote": (row.get("quote", "") or "")[:MAX_QUOTE_CHARS],
            "source_title": (row.get("source_title", "") or "")[:MAX_TITLE_CHARS],
            "source_url": row.get("source_url", ""),
            "rule_flags": pc.get("soft", []),
        })
    return items


def http_json(url: str, payload: dict, api_key: str, timeout: int = 120) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "plant-virus-db-review/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def parse_json_obj(text: str) -> dict:
    text = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if m:
        text = m.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise


def coerce_bool(v) -> bool | None:
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        s = v.strip().lower()
        if s in {"true", "yes", "1"}:
            return True
        if s in {"false", "no", "0"}:
            return False
    if isinstance(v, (int, float)) and v in (0, 1):
        return bool(v)
    return None


def call_llm_batch(batch: list[tuple[int, dict, dict]], api_key: str,
                   matcher: SpeciesMatcher, model: str,
                   force: bool = False) -> tuple[dict[str, dict], str]:
    """返回 ({id: result}, status)。status = ok / cache / error:<msg>。"""
    items = build_llm_items(batch, matcher)
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps({"items": items},
                                                   ensure_ascii=False)},
        ],
        "temperature": 0,
        "max_tokens": 1500,
        "response_format": {"type": "json_object"},
    }
    digest = hashlib.sha1(
        json.dumps({"v": PROMPT_VERSION, "m": model, "items": items},
                   ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:20]
    cache_path = CACHE_DIR / f"batch_{digest}.json"
    if cache_path.exists() and not force:
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(cached.get("results"), dict):
                LLM_STATS["cache_hits"] += 1
                return cached["results"], "cache"
        except (OSError, json.JSONDecodeError):
            pass

    last_err = ""
    for attempt in range(3):
        try:
            payload = dict(body)
            if attempt == 2:
                payload.pop("response_format", None)  # 某些代理不支持
            resp = http_json(CHAT_URL, payload, api_key)
            content = (resp.get("choices") or [{}])[0].get("message", {}).get(
                "content", "")
            obj = parse_json_obj(content)
            raw_results = obj.get("results")
            if not isinstance(raw_results, list):
                raise ValueError("missing results array")
            parsed: dict[str, dict] = {}
            for item in raw_results:
                rid = str(item.get("id", "")).strip()
                if not rid:
                    continue
                accept = coerce_bool(item.get("accept"))
                parsed[rid] = {
                    "accept": accept,
                    "reason": str(item.get("reason", ""))[:300],
                    "species_supported": coerce_bool(item.get("species_supported")),
                    "value_supported": coerce_bool(item.get("value_supported")),
                    "dimension_ok": coerce_bool(item.get("dimension_ok")),
                }
            if not parsed:
                raise ValueError("empty results")
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            write_text_atomic(cache_path, json.dumps(
                {"created_at": now_utc(), "model": model,
                 "prompt_version": PROMPT_VERSION, "results": parsed},
                ensure_ascii=False, indent=2))
            return parsed, "ok"
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}"
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(2 * (attempt + 1))
            elif e.code in (400, 401, 403):
                break
            else:
                time.sleep(1)
        except (urllib.error.URLError, TimeoutError, ValueError,
                json.JSONDecodeError) as e:
            last_err = f"{type(e).__name__}: {e}"[:160]
            time.sleep(2 * (attempt + 1))
    LLM_STATS["errors"] += 1
    return {}, "error:" + last_err


def run_llm(batches: list[list[tuple[int, dict, dict]]], api_key: str,
            matcher: SpeciesMatcher, model: str, concurrency: int,
            force: bool, label: str) -> dict[str, dict]:
    results: dict[str, dict] = {}
    if not batches:
        return results
    LLM_STATS["batches"] += len(batches)
    LLM_STATS["items"] += sum(len(b) for b in batches)
    done = 0
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
        futures = {
            ex.submit(call_llm_batch, b, api_key, matcher, model, force): b
            for b in batches
        }
        for fut in as_completed(futures):
            batch = futures[fut]
            try:
                parsed, status = fut.result()
            except Exception as e:  # 线程内异常不应终止整个复核
                parsed, status = {}, f"error:{type(e).__name__}: {e}"
                FAILURES.append({"stage": label, "error": str(e)[:300]})
            results.update(parsed)
            done += 1
            print(f"  [{label}] batch {done}/{len(batches)} {status} "
                  f"({len(parsed)}/{len(batch)} results)", flush=True)
    return results


def accept_gate_failure(row: dict, pc: dict,
                        matcher: SpeciesMatcher) -> dict | None:
    """LLM 说 accept 时仍必须通过的确定性门槛；返回 None 表示通过。"""
    quote = row.get("quote", "") or ""
    value = row.get("value", "") or ""
    species = row.get("species", "") or ""
    if matcher.mention(quote, species) == "none" \
            and not matcher.precomputed_ok(row):
        return {"code": "llm_accept_failed_species_gate",
                "detail": "species not in quote"}
    acc_missing = set(accessions(value)) - set(accessions(quote))
    if acc_missing:
        return {"code": "llm_accept_failed_accession_gate",
                "detail": ",".join(sorted(acc_missing))}
    name_missing = [n for n in name_tokens(value)
                    if not name_supported(n, quote)]
    if name_missing:
        return {"code": "llm_accept_failed_isolate_gate",
                "detail": ";".join(name_missing[:4])}
    # 数值/细节兜底：LLM 不得把 quote 中没有的参数或试剂细节说成 minor
    if row.get("dimension") != "genotype" and any(
            f.startswith("number_not_in_quote") for f in pc.get("soft", [])):
        return {"code": "llm_accept_failed_number_gate",
                "detail": "number not in quote"}
    details = unsupported_details(value, quote, matcher, species)
    if len(details) >= 2:
        return {"code": "llm_accept_failed_detail_gate",
                "detail": ",".join(details[:6])}
    return None


def deterministic_override_ok(row: dict, pc: dict, matcher: SpeciesMatcher,
                              llm: dict) -> bool:
    """LLM 误判时的窄兜底：所有确定性门槛都通过，且没有实质缺口。

    只用于模型自相矛盾/不认识标准缩写的情况；有 number/unsupported_detail/
    transmission_label_partial/assay_label_partial 等实质缺口时一律不override。
    """
    if llm.get("dimension_ok") is not True:
        return False
    if pc.get("cov", 0.0) < 0.5:
        return False
    if accept_gate_failure(row, pc, matcher) is not None:
        return False
    substantive = ("number_not_in_quote", "unsupported_detail",
                   "transmission_label_partial", "assay_label_partial",
                   "gene_label_partial", "measure_label_partial")
    if any(f.startswith(substantive) for f in pc.get("soft", [])):
        return False
    if unsupported_details(row.get("value", ""), row.get("quote", ""),
                           matcher, row.get("species", "")):
        return False
    return True


def final_from_llm(row: dict, pc: dict, llm: dict | None,
                   matcher: SpeciesMatcher) -> dict:
    """LLM 结果 + 确定性硬门槛复检。LLM 不能推翻 accession/物种等硬事实。"""
    if not llm:
        return {"decision": "reject", "code": "llm_error",
                "detail": "no result", "stage": "llm"}
    accept = llm.get("accept")
    flags = (llm.get("species_supported"), llm.get("value_supported"),
             llm.get("dimension_ok"))
    reason = (llm.get("reason") or "").strip()
    if accept is True and all(f is True for f in flags):
        fail = accept_gate_failure(row, pc, matcher)
        if fail:
            return {"decision": "reject", "code": fail["code"],
                    "detail": fail["detail"], "stage": "llm"}
        return {"decision": "accept", "code": "llm_accept",
                "detail": reason, "stage": "llm"}
    if accept is True and not all(f is True for f in flags):
        return {"decision": "reject", "code": "llm_inconsistent_flags",
                "detail": reason or "accept=true but a support flag is false",
                "stage": "llm"}
    if accept is False:
        # 窄例外：LLM 仅因“物种名不匹配”否决，但 quote 确实包含
        # 物种别名/标准缩写（如 ToLCSDV），且 value/dimension 都通过。
        # 物种身份以 data/site/species_aliases.tsv 为准，不让模型凭印象推翻。
        if (llm.get("species_supported") is False
                and llm.get("value_supported") is True
                and llm.get("dimension_ok") is True
                and (matcher.mention(row.get("quote", ""), row.get("species", ""))
                     != "none" or matcher.precomputed_ok(row))):
            fail = accept_gate_failure(row, pc, matcher)
            if not fail:
                return {"decision": "accept",
                        "code": "llm_override_species_alias",
                        "detail": ("quote contains a listed species alias/abbrev; "
                                   f"model_reason={reason}")[:300],
                        "stage": "llm"}
        # 模型自相矛盾（三个 support flag 都为 true 却 accept=false），
        # 或把标准缩写当成“没有物种名”；确定性门槛全过时按规则接受。
        if deterministic_override_ok(row, pc, matcher, llm):
            return {"decision": "accept",
                    "code": "llm_override_inconsistent_reject",
                    "detail": ("deterministic gates pass and quote supports value; "
                               f"model_reason={reason}")[:300],
                    "stage": "llm"}
        return {"decision": "reject", "code": "llm_reject",
                "detail": reason, "stage": "llm"}
    return {"decision": "reject", "code": "llm_invalid_response",
            "detail": reason or "accept is not boolean", "stage": "llm"}


# ---------------------------------------------------------------------------
# 汇总与抽检
# ---------------------------------------------------------------------------

def reason_code(text: str) -> str:
    return (text or "").split(":", 1)[0]


def stratified_sample(rows: list[dict], n: int, rng: random.Random) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[reason_code(r.get("_review_reason", ""))].append(r)
    for g in groups.values():
        rng.shuffle(g)
    keys = sorted(groups)
    out = []
    while len(out) < n and any(groups[k] for k in keys):
        for k in keys:
            if groups[k] and len(out) < n:
                out.append(groups[k].pop())
    return out


def build_sample_md(accepted: list[dict], rejected: list[dict],
                    acc_sample: list[dict], rej_sample: list[dict]) -> str:
    lines = [
        "# DeepSeek P2 review sample",
        "",
        f"- generated_at: {now_utc()}",
        f"- accepted_total: {len(accepted)}",
        f"- rejected_total: {len(rejected)}",
        f"- sample: {len(acc_sample)} accepted + {len(rej_sample)} rejected",
        "",
        "## Accepted sample",
        "",
    ]
    for i, r in enumerate(acc_sample, 1):
        lines += [
            f"### A{i}. {r.get('species','')} — {r.get('dimension','')}/"
            f"{r.get('fact_type','')}",
            "",
            f"- review_reason: `{r.get('review_reason','')}`",
            f"- value: {r.get('value','')}",
            f"- quote: {r.get('quote','')[:600]}",
            f"- source: {r.get('source_url','')}",
            "",
        ]
    lines += ["## Rejected sample", ""]
    for i, r in enumerate(rej_sample, 1):
        lines += [
            f"### R{i}. {r.get('species','')} — {r.get('dimension','')}/"
            f"{r.get('fact_type','')}",
            "",
            f"- review_reason: `{r.get('review_reason','')}`",
            f"- value: {r.get('value','')}",
            f"- quote: {r.get('quote','')[:600]}",
            f"- source: {r.get('source_url','')}",
            "",
        ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(
        description="Review DeepSeek P2 needs_review assertions (A9)")
    ap.add_argument("--limit", type=int, default=0,
                    help="debug: only process first N rows")
    ap.add_argument("--no-llm", action="store_true",
                    help="rule-only; undecided rows become llm_skipped rejects")
    ap.add_argument("--plan-only", action="store_true",
                    help="print decision split, write nothing")
    ap.add_argument("--no-spot-check", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="ignore LLM cache")
    ap.add_argument("--batch-size", type=int, default=5)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--seed", type=int, default=20261118)
    args = ap.parse_args()

    utf8_console()
    if not SRC.exists():
        raise SystemExit(f"missing {SRC}")
    rows, src_fields = read_tsv(SRC)
    if args.limit:
        rows = rows[:args.limit]

    matcher = SpeciesMatcher(ALIAS_PATH)
    print(f"loaded {len(rows)} needs_review rows, "
          f"{len(matcher.alias)} species aliases", flush=True)

    # ---- 规则预检 ----
    plan: list[tuple[int, dict, dict]] = []
    rule_acc: list[tuple[int, dict, dict]] = []
    rule_rej: list[tuple[int, dict, dict]] = []
    llm_q: list[tuple[int, dict, dict]] = []
    for idx, row in enumerate(rows):
        try:
            pc = precheck(row, matcher)
        except Exception as e:
            pc = hard_reject("internal_error", f"{type(e).__name__}: {e}")
            FAILURES.append({"stage": "precheck", "row": idx,
                             "species": row.get("species", ""),
                             "error": str(e)[:300]})
        plan.append((idx, row, pc))
        if pc["decision"] == "accept":
            rule_acc.append((idx, row, pc))
        elif pc["decision"] == "reject":
            rule_rej.append((idx, row, pc))
        else:
            llm_q.append((idx, row, pc))

    print(f"rules: accept={len(rule_acc)} reject={len(rule_rej)} "
          f"llm={len(llm_q)}", flush=True)
    if args.plan_only:
        print("reason split (rules):",
              dict(Counter(pc["code"] for _, _, pc in plan)), flush=True)
        return 0

    # ---- LLM 复核 ----
    llm_results: dict[str, dict] = {}
    api_key = load_api_key()
    if llm_q and not args.no_llm:
        if not api_key:
            print("ERROR: DEEPSEEK_API_KEY / DEFAULT_KEY not found; "
                  "LLM rows will be rejected as llm_error", file=sys.stderr)
            FAILURES.append({"stage": "llm", "error": "no_api_key"})
        else:
            bs = max(1, args.batch_size)
            batches = [llm_q[i:i + bs] for i in range(0, len(llm_q), bs)]
            print(f"LLM review: {len(llm_q)} rows in {len(batches)} batches "
                  f"(size={bs}, concurrency={args.concurrency})", flush=True)
            llm_results = run_llm(batches, api_key, matcher, MODEL,
                                  args.concurrency, args.force, "review")

    # ---- 合并判定 ----
    decided: list[dict] = []
    for idx, row, pc in plan:
        rid = f"r{idx:03d}"
        if pc["decision"] == "accept":
            final = {"decision": "accept", "code": "rule_accept",
                     "detail": "", "stage": "rule"}
        elif pc["decision"] == "reject":
            final = {"decision": "reject", "code": pc["code"],
                     "detail": pc.get("detail", ""), "stage": "rule"}
        elif args.no_llm or not api_key:
            final = {"decision": "reject", "code": "llm_skipped",
                     "detail": "no LLM run", "stage": "llm"}
        else:
            final = final_from_llm(row, pc, llm_results.get(rid), matcher)
        rec = dict(row)
        rec["review_status"] = (
            "accepted" if final["decision"] == "accept" else "rejected")
        rec["review_reason"] = (
            f"{final['code']}:{final['detail']}" if final.get("detail")
            else final["code"])
        rec["review_stage"] = final["stage"]
        rec["reviewed_at"] = now_utc()
        rec["_idx"] = idx
        rec["_cov"] = pc.get("cov", 0.0)
        decided.append(rec)

    accepted = [r for r in decided if r["review_status"] == "accepted"]
    rejected = [r for r in decided if r["review_status"] == "rejected"]

    # ---- 抽检（仅审计，不改变判定）----
    rng = random.Random(args.seed)
    acc_sample = rng.sample(
        sorted(accepted, key=lambda r: (r.get("species", ""), r.get("value", ""))),
        min(10, len(accepted)))
    rej_sample = stratified_sample(
        sorted(rejected, key=lambda r: (r.get("species", ""), r.get("value", ""))),
        min(10, len(rejected)), rng)
    audit = {"audit_only": True, "seed": args.seed, "checked": 0,
             "agree": 0, "disagree": 0, "errors": 0,
             "note": ("抽检只做质量信号，不改变最终判定。disagree 多数是审计模型"
                      "愿意接受 quote 未点名物种/未写 assay 名的行；最终仍按保守规则拒绝。"),
             "details": []}
    if not args.no_llm and api_key and not args.no_spot_check and (
            acc_sample or rej_sample):
        audit_rows = [(r["_idx"], r, precheck(r, matcher))
                      for r in acc_sample + rej_sample]
        bs = max(1, args.batch_size)
        batches = [audit_rows[i:i + bs] for i in range(0, len(audit_rows), bs)]
        print(f"spot-check audit: {len(audit_rows)} rows in "
              f"{len(batches)} batches", flush=True)
        audit_res = run_llm(batches, api_key, matcher, MODEL,
                            args.concurrency, False, "audit")
        for r in acc_sample + rej_sample:
            rid = f"r{r['_idx']:03d}"
            expected = r["review_status"] == "accepted"
            got = audit_res.get(rid)
            if not got or got.get("accept") is None:
                audit["errors"] += 1
                audit["details"].append({"id": rid, "expected": expected,
                                         "llm_accept": None,
                                         "reason": (got or {}).get("reason", "no result")})
                continue
            audit["checked"] += 1
            if bool(got["accept"]) == expected:
                audit["agree"] += 1
            else:
                audit["disagree"] += 1
                audit["details"].append({
                    "id": rid, "species": r.get("species", ""),
                    "expected": expected, "llm_accept": bool(got["accept"]),
                    "review_reason": r.get("review_reason", ""),
                    "llm_reason": (got.get("reason") or "")[:200],
                })

    # ---- 输出 accepted / rejected ----
    out_fields = src_fields + ["review_reason", "review_stage", "reviewed_at"]
    # review_status 已存在，保留在原始位置；新增三列
    acc_out = [{k: r.get(k, "") for k in out_fields} for r in accepted]
    rej_out = [{k: r.get(k, "") for k in out_fields} for r in rejected]
    write_tsv_atomic(REVIEWED, acc_out, out_fields)
    write_tsv_atomic(REJECTED, rej_out, out_fields)

    # ---- 可选：合并进 facts_structured_reviewed.tsv ----
    merge_info = {"source": str(FACTS), "written": str(MERGED),
                  "source_rows": 0, "updated": 0, "added": 0}
    if FACTS.exists():
        facts_rows, facts_fields = read_tsv(FACTS)
        merge_info["source_rows"] = len(facts_rows)
        merged_fields = facts_fields + [
            f for f in ("review_reason", "review_stage", "reviewed_at")
            if f not in facts_fields]
        index = {}
        for i, fr in enumerate(facts_rows):
            key = (fr.get("species", ""), fr.get("dimension", ""),
                   fr.get("value", ""), fr.get("quote", ""),
                   fr.get("source_url", ""))
            index.setdefault(key, i)
        merged = [dict(r) for r in facts_rows]
        for r in accepted:
            key = (r.get("species", ""), r.get("dimension", ""),
                   r.get("value", ""), r.get("quote", ""),
                   r.get("source_url", ""))
            payload = {
                "review_status": "accepted",
                "review_reason": r.get("review_reason", ""),
                "review_stage": r.get("review_stage", ""),
                "reviewed_at": r.get("reviewed_at", ""),
            }
            if key in index:
                merged[index[key]].update(payload)
                merge_info["updated"] += 1
            else:
                row = {k: r.get(k, "") for k in merged_fields}
                row.update(payload)
                merged.append(row)
                merge_info["added"] += 1
        write_tsv_atomic(MERGED, merged, merged_fields)
        merge_info["total_rows"] = len(merged)

    # ---- summary ----
    by_dim = {}
    for dim in sorted({r.get("dimension", "") for r in decided}):
        sub = [r for r in decided if r.get("dimension", "") == dim]
        a = sum(1 for r in sub if r["review_status"] == "accepted")
        by_dim[dim] = {"total": len(sub), "accepted": a,
                       "rejected": len(sub) - a}
    by_ft = {}
    for ft in sorted({r.get("fact_type", "") for r in decided}):
        sub = [r for r in decided if r.get("fact_type", "") == ft]
        a = sum(1 for r in sub if r["review_status"] == "accepted")
        by_ft[ft] = {"total": len(sub), "accepted": a,
                     "rejected": len(sub) - a}
    by_reason = Counter(reason_code(r["review_reason"]) for r in rejected)
    by_accept_reason = Counter(reason_code(r["review_reason"]) for r in accepted)
    rule_vs_llm = {
        "rule_accept": len(rule_acc),
        "rule_reject": len(rule_rej),
        "llm_queued": len(llm_q),
        "llm_accept": sum(1 for r in accepted
                          if r["review_stage"] == "llm"),
        "llm_reject": sum(1 for r in rejected
                          if r["review_stage"] == "llm"
                          and reason_code(r["review_reason"]) in {
                              "llm_reject", "llm_inconsistent_flags",
                              "llm_invalid_response"}),
        "llm_error": sum(1 for r in rejected
                         if reason_code(r["review_reason"]).startswith("llm_error")),
        "llm_skipped": sum(1 for r in rejected
                           if reason_code(r["review_reason"]) == "llm_skipped"),
        "llm_override_accept": sum(
            1 for r in accepted
            if reason_code(r["review_reason"]).startswith("llm_override")),
        "llm_batches": LLM_STATS.get("batches", 0),
        "llm_items": LLM_STATS.get("items", 0),
        "cache_hits": LLM_STATS.get("cache_hits", 0),
        "api_errors": LLM_STATS.get("errors", 0),
    }
    summary = {
        "generated_at": now_utc(),
        "model": MODEL,
        "prompt_version": PROMPT_VERSION,
        "input": {
            "needs_review": str(SRC),
            "rows": len(rows),
            "by_dimension": dict(Counter(r.get("dimension", "") for r in rows)),
            "by_fact_type": dict(Counter(r.get("fact_type", "") for r in rows)),
        },
        "accepted": len(accepted),
        "rejected": len(rejected),
        "by_dimension": by_dim,
        "by_fact_type": by_ft,
        "by_reason": dict(by_reason.most_common()),
        "by_accept_reason": dict(by_accept_reason.most_common()),
        "rule_vs_llm": rule_vs_llm,
        "spot_check": audit,
        "merge_facts_structured_reviewed": merge_info,
        "consistency": {
            "accepted_plus_rejected": len(accepted) + len(rejected),
            "input_rows": len(rows),
            "ok": len(accepted) + len(rejected) == len(rows),
            "accepted_has_quote": all(r.get("quote", "").strip()
                                      for r in accepted),
            "rejected_has_reason": all(r.get("review_reason", "").strip()
                                       for r in rejected),
        },
        "failures": FAILURES,
        "paths": {
            "reviewed_facts": str(REVIEWED),
            "reviewed_rejected": str(REJECTED),
            "review_summary": str(SUMMARY),
            "review_sample": str(SAMPLE_MD),
            "facts_structured_reviewed": str(MERGED),
            "cache_dir": str(CACHE_DIR),
        },
    }
    write_text_atomic(SUMMARY, json.dumps(summary, ensure_ascii=False, indent=2))

    # ---- review_sample.md（用同一个抽检样本）----
    write_text_atomic(SAMPLE_MD,
                      build_sample_md(accepted, rejected, acc_sample, rej_sample))

    print("")
    print(f"accepted={len(accepted)} rejected={len(rejected)}")
    print("by_dimension:", json.dumps(by_dim, ensure_ascii=False))
    print("by_reason:", json.dumps(dict(by_reason.most_common(12)),
                                   ensure_ascii=False))
    print("rule_vs_llm:", json.dumps(rule_vs_llm, ensure_ascii=False))
    print("spot_check:", json.dumps(
        {k: audit[k] for k in ("checked", "agree", "disagree", "errors")},
        ensure_ascii=False))
    print("wrote:", REVIEWED)
    print("wrote:", REJECTED)
    print("wrote:", SUMMARY)
    print("wrote:", SAMPLE_MD)
    if merge_info.get("total_rows"):
        print("wrote:", MERGED)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
