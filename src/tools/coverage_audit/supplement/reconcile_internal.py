#!/usr/bin/env python
"""把外部检索得到的补充事实（supplement facts）与项目内部断言表逐条对账。

内部断言表在 src/tools/coverage_audit/out/assertions/ 下，合计约 14 万行
（detection 10.6 万、host 3.5 万、vector 4.3k、resistance 217、management 110）。
本脚本只做**流式**读取：先扫一遍 facts 收 species 集合，再逐表逐行 csv.reader
扫描，只保留命中 species 的行建索引；不 load 全量、不排序、不做笛卡尔比较。

每条补充事实判成三种状态之一（recon_status）：
  new       内部没有
  duplicate 内部已有（同义/同记录，含变体、同方法同靶标、同策略）
  conflict  内部有同名条目但取值矛盾（目前只有 vector 传播方式会落到这里）
更细的判定原因写进 recon_note 的第一段标签（见各 _recon_* 函数）。

输出：
  out/deepseek/facts_reconciled.tsv   facts 全部列 + recon_status/recon_note/
                                      recon_n_internal/recon_internal_ref
  out/deepseek/recon_summary.json     计数汇总
  控制台                              dimension × status 表 + conflict 前 10 条
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
AUDIT = HERE.parent
DEFAULT_FACTS = AUDIT / "out" / "deepseek" / "facts_structured.tsv"
DEFAULT_ASSERTIONS = AUDIT / "out" / "assertions"
DEFAULT_OUT = AUDIT / "out" / "deepseek" / "facts_reconciled.tsv"
DEFAULT_SUMMARY = AUDIT / "out" / "deepseek" / "recon_summary.json"

FACT_COLUMNS = [
    "species", "dimension", "fact_type", "taxon", "host_status", "vector_taxon",
    "transmission_mode", "target_gene", "method", "param", "value", "source_url",
    "quote", "authority", "rerank", "species_in_quote", "value_cover", "confidence",
    "attribution", "corroboration", "sources", "review_status", "review_reasons",
]
RECON_COLUMNS = ["recon_status", "recon_note", "recon_n_internal", "recon_internal_ref"]

# 内部表：文件 -> 需要的列
TABLES = {
    "host": ("assertions_host.tsv",
             ["species", "host", "evidence_type", "source", "reference"]),
    "vector": ("assertions_vector.tsv",
               ["species", "vector", "transmission_mode", "evidence_type", "source",
                "reference"]),
    "detection": ("assertions_detection.tsv",
                  ["species", "method", "target", "evidence_type", "source",
                   "reference"]),
    "management": ("assertions_management.tsv",
                   ["species", "strategy", "detail", "evidence_type", "source",
                    "reference"]),
    "resistance": ("assertions_resistance.tsv",
                   ["species", "gene", "mechanism", "evidence_type", "source",
                    "reference"]),
}

# ---------------------------------------------------------------------------
# 名字归一化
# ---------------------------------------------------------------------------
CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z'.\-]*")
NON_WORD = re.compile(r"[^\w]", re.UNICODE)

RANKS = {"var", "subsp", "ssp", "cv", "f", "group", "subvar", "convar"}
RANK_ALIAS = {
    "var.": "var", "variety": "var", "varietas": "var",
    "subsp.": "subsp", "subspecies": "subsp", "ssp.": "subsp", "ssp": "subsp",
    "cultivar": "cv", "cv.": "cv", "f.": "f", "forma": "f",
}
# 作者名：单字母缩写（L、DC、J.B.）、带点的缩写（Mill.）、
# 以及紧跟在种加词后面的首字母大写单词（Brassica oleracea L）
AUTHOR_INITIAL = re.compile(r"^[A-Z]\.?(?:-?[A-Z]\.?)?$")
AUTHOR_ABBREV = re.compile(r"^[A-Z][a-z]{1,15}\.$")
AUTHOR_TAIL = re.compile(r"^[A-Z][a-z]{1,15}$")


def _strip_authors(tokens: list[str]) -> list[str]:
    """去掉学名里的命名人（作者）部分。

    只在 token 数 >= 3 时动手：两个词以内基本是裸名或基因符号（CP/MP/NP/B），
    把它们当作者缩写删掉会把靶标归一成空串。
    """
    if len(tokens) < 3:
        return tokens
    out: list[str] = []
    for tok in tokens:
        if AUTHOR_INITIAL.fullmatch(tok) or AUTHOR_ABBREV.fullmatch(tok):
            continue
        out.append(tok)
    # 末尾的大写单词（"Brassica oleracea L" / "Manihot esculenta Crantz"）
    while (len(out) > 2 and AUTHOR_TAIL.fullmatch(out[-1])
           and out[-2][:1].islower()
           and out[-2].lower().rstrip(".") not in RANKS):
        out.pop()
    # 作者名去掉后悬空的等级词（"Nicotiana tabacum cv"）
    while len(out) > 2 and out[-1].lower().rstrip(".") in RANKS:
        out.pop()
    return out


def norm_name(raw: object) -> str:
    """学名/寄主名归一化：小写、去标点、去多余空白、去命名人。

    中文夹注（"木薯 (Manihot esculenta Crantz)"）只取拉丁片段 —— 内部表里大量
    寄主是这种混写形式，直接去标点会把学名和中文糊在一起。
    带品种的名字保留全文（"brassica oleracea var botrytis"），
    二级键交给 genus_species()。
    """
    t = unicodedata.normalize("NFKC", str(raw or ""))
    t = t.replace("\u00d7", " x ").replace("\u2019", "'").replace("\u2018", "'")
    t = t.replace("\u201c", '"').replace("\u201d", '"').replace("\u00a0", " ")
    if CJK_RE.search(t):
        words = LATIN_WORD.findall(t)
        if not words:
            return ""
        t = " ".join(words)
    t = t.replace("&", " and ")
    toks = _strip_authors(t.split())
    out: list[str] = []
    for tok in toks:
        w = NON_WORD.sub("", tok.lower())
        if not w:
            continue
        out.append(RANK_ALIAS.get(w, w))
    while len(out) > 2 and out[-1] in RANKS:
        out.pop()
    return " ".join(out)


def genus_of(name: object) -> str:
    toks = norm_name(name).split()
    return toks[0] if toks else ""


def genus_species(name: object) -> str:
    """二级键：属 + 种加词（跳过 var./subsp. 之类等级词）。"""
    toks = norm_name(name).split()
    if not toks:
        return ""
    for tok in toks[1:]:
        if tok in RANKS:
            continue
        return f"{toks[0]} {tok}"
    return toks[0]


# ---------------------------------------------------------------------------
# method / target / transmission_mode 归一化
# ---------------------------------------------------------------------------
METHOD_SYN = {
    "pcr": "pcr", "conventionalpcr": "pcr", "endpointpcr": "pcr",
    "standardpcr": "pcr", "multiplexpcr": "pcr", "nestedpcr": "pcr",
    "pcrbased": "pcr", "polymerasechainreaction": "pcr",
    "rtpcr": "rt-pcr", "reversetranscriptionpcr": "rt-pcr",
    "reversetranscription": "rt-pcr", "onesteprtpcr": "rt-pcr",
    "twosteprtpcr": "rt-pcr",
    "qpcr": "qpcr", "realtimepcr": "qpcr", "quantitativepcr": "qpcr",
    "realtimepcrassay": "qpcr", "rtqpcr": "qpcr", "qrtpcr": "qpcr",
    "sybrgreenqpcr": "qpcr", "taqmanqpcr": "qpcr",
    "lamp": "lamp", "loopmediatedisothermalamplification": "lamp",
    "rtlamp": "rt-lamp", "reversetranscriptionlamp": "rt-lamp",
    "rpa": "rpa", "recombinasepolymeraseamplification": "rpa",
    "recombinaseaidnamplification": "rpa",
    "elisa": "elisa", "daselisa": "elisa", "taselisa": "elisa",
    "dacelisa": "elisa", "indirectelisa": "elisa", "plateelisa": "elisa",
    "dotelisa": "elisa", "enzymelinkedimmunosorbentassay": "elisa",
    "hts": "hts", "ngs": "hts", "highthroughputsequencing": "hts",
    "nextgenerationsequencing": "hts", "illuminasequencing": "hts",
    "rnaseq": "hts", "smallrnasequencing": "hts", "deepsequencing": "hts",
    "lateralflow": "lateral-flow", "lateralflowassay": "lateral-flow",
    "lfa": "lateral-flow", "immunochromatographicstrip": "lateral-flow",
    "immunostrip": "lateral-flow", "immunochromatography": "lateral-flow",
    "crispr": "crispr", "crisprcas": "crispr", "crisprcas9": "crispr",
    "crisprcas12a": "crispr", "crisprcas13a": "crispr",
    "crisprdetection": "crispr", "crisprbased": "crispr",
    "hda": "hda", "helicasedependentamplification": "hda",
    "nasba": "nasba", "nucleicacidsequencebasedamplification": "nasba",
    "digitalpcr": "digital-pcr", "dpcr": "digital-pcr",
    "hybridization": "hybridization", "dotblot": "dot-blot",
    "microarray": "microarray", "biologicalindexing": "biological-indexing",
    "immunocapture": "immunocapture", "immunocapturepcr": "pcr",
}
# 内部表里的抽取痕迹，不是真的检测方法（po 引物设计/TILED 片段），不参与方法匹配
NOISE_METHODS = {"tiled", "degenerate"}

TARGET_SYN = {
    "cp": "cp", "coat": "cp", "coatprotein": "cp", "capsidprotein": "cp",
    "virionprotein": "cp", "外壳蛋白": "cp", "cp基因": "cp",
    "rep": "rep", "replicase": "rep", "replicaseprotein": "rep",
    "replicationassociated": "rep", "replicationassociatedprotein": "rep",
    "repprotein": "rep", "replicationprotein": "rep", "ac1": "rep",
    "mp": "mp", "movementprotein": "mp", "bc1": "mp",
    "np": "np", "nucleocapsid": "np", "nucleocapsidprotein": "np",
    "nprotein": "np", "nucleoprotein": "np",
    "genome": "genome", "fullgenome": "genome", "completegenome": "genome",
    "fulllengthgenome": "genome", "polyprotein": "polyprotein",
    "satellite": "satellite", "satrna": "satellite",
}
# 内部表 target 列里还有一批抽取痕迹（"2"、"3"、纯数字）不是基因名
TARGET_JUNK = {"unknown", "na", "none", "unclear", "notmentioned", "notreported",
               "未提及", "unspecified", "nr"}
TARGET_SUFFIX = ("protein", "gene", "genes", "region", "sequence", "assay",
                 "geneencoding")


def canon_method(raw: object) -> str:
    t = norm_name(raw)
    if not t:
        return ""
    key = NON_WORD.sub("", t)
    key = key.replace("-", "")
    if not key:
        return ""
    if key in NOISE_METHODS:
        return key
    return METHOD_SYN.get(key, key)


def canon_target(raw: object) -> str:
    t = norm_name(raw)
    if not t:
        return ""
    key = NON_WORD.sub("", t)
    if not key or key in TARGET_JUNK or key.isdigit():
        return ""
    if key in TARGET_SYN:
        return TARGET_SYN[key]
    # "replication-associated protein" 这类带通用后缀的写法
    for suffix in TARGET_SUFFIX:
        if key.endswith(suffix) and len(key) > len(suffix):
            stem = key[:-len(suffix)]
            return TARGET_SYN.get(stem, stem)
    return key


def canon_mode(raw: object) -> str:
    """传播方式归一成 persistent / semipersistent / non-persistent / ''。"""
    t = norm_name(raw)
    if not t:
        return ""
    key = NON_WORD.sub("", t)
    if key in {"na", "unknown", "notmentioned", "notreported", "none", "nr"}:
        return ""
    if "semipersistent" in key:
        return "semipersistent"
    if "nonpersistent" in key:
        return "non-persistent"
    if "persistent" in key:
        return "persistent"
    # circulative 是持久型的上位描述（"Persistent, circulative"）
    if "circulative" in key and "noncirculative" not in key:
        return "persistent"
    return key


# ---------------------------------------------------------------------------
# 词集合 Jaccard（management / resistance 用）
# ---------------------------------------------------------------------------
STOPWORDS = {
    "the", "and", "for", "with", "of", "in", "to", "by", "as", "on", "is",
    "are", "was", "were", "from", "that", "this", "using", "use", "used",
    "based", "via", "into", "than", "then", "which", "can", "may", "not", "no",
    "its", "their", "has", "have", "been", "also", "such", "more", "these",
    "those", "within", "among", "after", "before", "under", "between",
}
WORD_RE = re.compile(r"[a-z][a-z0-9\-]{1,}")
CJK_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")


def token_set(raw: object) -> set[str]:
    """英文按词、中文按二元字组切分（中文没有空格，按词切不出来）。"""
    t = unicodedata.normalize("NFKC", str(raw or "")).lower()
    toks: set[str] = set()
    for run in CJK_RUN_RE.findall(t):
        if len(run) < 2:
            toks.add(run)
        else:
            for i in range(len(run) - 1):
                toks.add(run[i:i + 2])
    for w in WORD_RE.findall(t):
        if w not in STOPWORDS:
            toks.add(w)
    return toks


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter)


# ---------------------------------------------------------------------------
# 内部断言索引
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Hit:
    source: str
    reference: str


def _oneline(text: object, limit: int = 160) -> str:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    return t[:limit]


JUNK_REF = {"", "na", "n/a", "nan", "none", "null", "-", "unknown"}


def _hit(source: str, reference: str) -> Hit:
    src = _oneline(source, 120)
    ref = _oneline(reference, 120)
    if ref.lower() in JUNK_REF:
        ref = ""
    if src.lower() in JUNK_REF:
        src = ""
    return Hit(src, ref)


@dataclass
class Index:
    """只装命中 species 的内部行；所有 value 都是按 species 归一化键分桶的。"""
    # host: species -> full -> [Hit] / gs -> [Hit] / genus -> set(full) / names
    host_full: dict[str, dict[str, list[Hit]]] = field(default_factory=lambda: defaultdict(dict))
    host_gs: dict[str, dict[str, list[Hit]]] = field(default_factory=lambda: defaultdict(dict))
    host_names: dict[str, dict[str, list[str]]] = field(default_factory=lambda: defaultdict(dict))
    # detection: species -> method -> target -> [Hit]
    det: dict[str, dict[str, dict[str, list[Hit]]]] = field(
        default_factory=lambda: defaultdict(dict))
    det_noise: dict[str, list[Hit]] = field(default_factory=lambda: defaultdict(list))
    # vector / management / resistance 表本身很小，按 species 存 list 逐条扫
    vec: dict[str, list[tuple[str, str, str, Hit]]] = field(
        default_factory=lambda: defaultdict(list))  # (full, gs, mode, hit)
    mgmt: dict[str, list[tuple[set[str], Hit]]] = field(
        default_factory=lambda: defaultdict(list))
    resist: dict[str, list[tuple[str, str, Hit]]] = field(
        default_factory=lambda: defaultdict(list))  # (gene, mechanism, hit)
    seen_species: set[str] = field(default_factory=set)
    rows: Counter = field(default_factory=Counter)          # kind -> 全局保留行数
    rows_by: dict[str, Counter] = field(
        default_factory=lambda: defaultdict(Counter))       # kind -> species -> 行数


def _cells(row: list[str], cols: list[tuple[str, int | None]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, i in cols:
        out[name] = row[i] if (i is not None and i < len(row)) else ""
    return out


def stream_table(path: Path, keep: set[str], need: list[str]):
    """逐行产出 (species_key, {col: value})；只留 species 命中的行。"""
    if not path.exists():
        return
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t")
        header = next(reader, None)
        if not header:
            return
        pos = {name: i for i, name in enumerate(header)}
        cols = [(name, pos.get(name)) for name in need]
        sp_i = pos.get("species")
        for row in reader:
            if not row:
                continue
            sp_raw = row[sp_i] if (sp_i is not None and sp_i < len(row)) else ""
            sp = norm_name(sp_raw)
            if keep and sp not in keep:
                continue
            yield sp, _cells(row, cols)


def build_index(assertions_dir: Path, keep: set[str]) -> Index:
    idx = Index()

    # --- host ---
    name, need = TABLES["host"]
    for sp, c in stream_table(assertions_dir / name, keep, need):
        idx.rows["host"] += 1
        idx.rows_by["host"][sp] += 1
        idx.seen_species.add(sp)
        full = norm_name(c["host"])
        if not full:
            continue
        gs = genus_species(c["host"])
        hit = _hit(c["source"], c["reference"])
        idx.host_full[sp].setdefault(full, []).append(hit)
        idx.host_gs[sp].setdefault(gs, []).append(hit)
        idx.host_names[sp].setdefault(genus_of(c["host"]), []).append(full)

    # --- vector ---
    name, need = TABLES["vector"]
    for sp, c in stream_table(assertions_dir / name, keep, need):
        idx.rows["vector"] += 1
        idx.rows_by["vector"][sp] += 1
        idx.seen_species.add(sp)
        full = norm_name(c["vector"])
        if not full:
            continue
        idx.vec[sp].append((full, genus_species(c["vector"]),
                            canon_mode(c["transmission_mode"]),
                            _hit(c["source"], c["reference"])))

    # --- detection ---
    name, need = TABLES["detection"]
    for sp, c in stream_table(assertions_dir / name, keep, need):
        idx.rows["detection"] += 1
        idx.rows_by["detection"][sp] += 1
        idx.seen_species.add(sp)
        method = canon_method(c["method"])
        hit = _hit(c["source"], c["reference"])
        if not method or method in NOISE_METHODS:
            idx.det_noise[sp].append(hit)
            continue
        target = canon_target(c["target"])
        idx.det[sp].setdefault(method, {}).setdefault(target, []).append(hit)

    # --- management ---
    name, need = TABLES["management"]
    for sp, c in stream_table(assertions_dir / name, keep, need):
        idx.rows["management"] += 1
        idx.rows_by["management"][sp] += 1
        idx.seen_species.add(sp)
        toks = token_set(c["strategy"]) | token_set(c["detail"])
        if not toks:
            continue
        idx.mgmt[sp].append((toks, _hit(c["source"], c["reference"])))

    # --- resistance ---
    name, need = TABLES["resistance"]
    for sp, c in stream_table(assertions_dir / name, keep, need):
        idx.rows["resistance"] += 1
        idx.rows_by["resistance"][sp] += 1
        idx.seen_species.add(sp)
        gene = norm_name(c["gene"])
        if not gene or gene in {"未提及", "notmentioned", "unknown"}:
            gene = ""
        idx.resist[sp].append((gene, norm_name(c["mechanism"]),
                               _hit(c["source"], c["reference"])))
    return idx


# ---------------------------------------------------------------------------
# 对账
# ---------------------------------------------------------------------------
def merge_refs(hits: list[Hit], limit: int = 3) -> str:
    """取前 3 条命中的 reference/source，用 '; ' 连接。"""
    seen: list[str] = []
    for h in hits[:limit]:
        if h.reference and h.source:
            ref = f"{h.source}:{h.reference}"
        else:
            ref = h.reference or h.source
        ref = ref.replace(";", ",")  # 内部 reference 本身常是 ; 分隔的 accession 列表
        parts = [p.strip() for p in ref.split(",") if p.strip()]
        ref = ",".join(p for p in parts if p.lower() not in JUNK_REF)
        if ref and ref not in seen:
            seen.append(ref)
    return "; ".join(seen)[:400]


def _species_note(idx: Index, sp: str, kind: str) -> str:
    if sp and sp in idx.seen_species:
        n = idx.rows_by[kind].get(sp, 0)
        return f"species has {n} {kind} rows internally"
    return "species absent from all internal assertion tables"


def has_rank(name: object) -> bool:
    """名字里是否带 var./subsp./cv. 之类的种下等级词。"""
    return any(tok in RANKS for tok in norm_name(name).split())


def _recon_host(row: dict[str, str], idx: Index, sp: str) -> tuple[str, str, str, int, str]:
    q = norm_name(row.get("taxon", ""))
    if not q:
        return "new", "no_taxon", "fact has no parsable taxon name", 0, ""
    sp = sp or norm_name(row.get("species", ""))

    exact = idx.host_full.get(sp, {}).get(q, [])
    if exact:
        return "duplicate", f"exact: '{q}'", _species_note(idx, sp, "host"), \
            len(exact), merge_refs(exact)

    gs = genus_species(q)
    gs_hits = idx.host_gs.get(sp, {}).get(gs, [])
    if gs_hits:
        names = sorted({n for n in idx.host_full.get(sp, {}) if genus_species(n) == gs})
        # 属+种键能对上、但两边在种下等级上不一致 -> 品种/亚种级别的重复
        if has_rank(q) or any(has_rank(n) for n in names):
            return "duplicate", "duplicate_variety", \
                f"infraspecific match on '{gs}': internal {'; '.join(names[:3])} " \
                f"vs fact '{q}'", len(gs_hits), merge_refs(gs_hits)
        return "duplicate", f"genus_species: '{gs}'", \
            f"internal rows: {'; '.join(names[:3])}", len(gs_hits), merge_refs(gs_hits)

    # 兜底：名字包含关系（brassica oleracea vs brassica oleracea var capitata），
    # 主要防止属+种键因为等级词位置不同而拆不开
    var_hits: list[Hit] = []
    var_name = ""
    for genus, names in idx.host_names.get(sp, {}).items():
        if genus != genus_of(q):
            continue
        for name in names:
            if name.startswith(q + " ") or q.startswith(name + " "):
                var_hits.extend(idx.host_full[sp].get(name, []))
                var_name = name
                break
    if var_hits:
        return "duplicate", "duplicate_variety", \
            f"infraspecific containment: internal '{var_name}' vs fact '{q}'", \
            len(var_hits), merge_refs(var_hits)

    # 同属不同种：不算冲突
    genus = genus_of(q)
    siblings = idx.host_names.get(sp, {}).get(genus, [])
    if siblings:
        return "new", "genus_sibling", \
            f"same genus '{genus}' internal hosts: {'; '.join(sorted(set(siblings))[:3])}", \
            0, ""
    return "new", "no_match", _species_note(idx, sp, "host"), 0, ""


def _recon_vector(row: dict[str, str], idx: Index, sp: str) -> tuple[str, str, str, int, str]:
    vec_raw = row.get("vector_taxon") or row.get("taxon") or ""
    q = norm_name(vec_raw)
    if not q:
        return "new", "no_vector_taxon", "fact has no parsable vector name", 0, ""
    sp = sp or norm_name(row.get("species", ""))
    q_gs = genus_species(vec_raw)
    q_mode = canon_mode(row.get("transmission_mode", ""))

    named = [(full, gs, mode, hit) for full, gs, mode, hit in idx.vec.get(sp, [])
             if full == q or gs == q_gs]
    if not named:
        return "new", "vector_absent", _species_note(idx, sp, "vector"), 0, ""

    modes = [m for _, _, m, _ in named if m]
    hits = [h for *_, h in named]
    if not q_mode:
        return "duplicate", "mode_missing_in_fact", \
            f"vector '{named[0][0]}' present; fact has no transmission_mode", \
            len(named), merge_refs(hits)
    if not modes:
        return "duplicate", "mode_missing_internal", \
            f"vector '{named[0][0]}' present but internal transmission_mode empty/NA", \
            len(named), merge_refs(hits)
    if q_mode in modes:
        return "duplicate", f"mode_match: {q_mode}", \
            f"internal modes: {';'.join(sorted(set(modes)))}", len(named), merge_refs(hits)

    persistent_side = "persistent" in modes
    conflicting = (q_mode == "persistent") != persistent_side
    detail = (f"internal modes: {';'.join(sorted(set(modes)))} vs fact: {q_mode}")
    if conflicting:
        return "conflict", "mode_conflict", detail, len(named), merge_refs(hits)
    # semi-persistent vs non-persistent：都不是持久型，只当口径差异
    return "duplicate", "mode_nuance", detail, len(named), merge_refs(hits)


def _recon_detection(row: dict[str, str], idx: Index, sp: str) -> tuple[str, str, str, int, str]:
    sp = sp or norm_name(row.get("species", ""))
    method = canon_method(row.get("method", ""))
    target = canon_target(row.get("target_gene", ""))
    by_method = idx.det.get(sp, {})

    if not method:
        if not target:
            return "new", "no_method_no_target", "fact carries neither method nor target", 0, ""
        # 只有靶标：按靶标反查
        for m, targets in by_method.items():
            for t, hits in targets.items():
                if t and (t == target or t in target or target in t):
                    return "duplicate", f"target_match: {target} (fact method missing)", \
                        f"internal method {m}", len(hits), merge_refs(hits)
        return "new", "method_missing", _species_note(idx, sp, "detection"), 0, ""

    if method not in by_method:
        note = _species_note(idx, sp, "detection")
        noise = idx.det_noise.get(sp) or []
        if not by_method and noise:
            # TILED/DEGENERATE 是引物设计痕迹，不当成"内部已有该检测方法"
            note = (f"internal has {len(noise)} primer-design (TILED/DEGENERATE) rows "
                    f"only, no assay claim")
        return "new", f"method_absent: {method}", note, 0, ""

    targets = by_method[method]
    if not target:
        hits = [h for t, hs in targets.items() for h in hs]
        return "duplicate", f"target_unconstrained: method {method}, fact target empty", \
            f"internal targets: {';'.join(sorted(t or '-empty-' for t in targets))[:120]}", \
            len(hits), merge_refs(hits)
    if target in targets:
        return "duplicate", f"target_match: {method}/{target}", "", len(targets[target]), \
            merge_refs(targets[target])
    if "" in targets:
        hits = targets[""]
        return "duplicate", f"target_unconstrained: method {method}, internal target empty", \
            "internal rows for this method do not name a target", len(hits), merge_refs(hits)
    internal = sorted(t for t in targets if t)
    return "new", f"target_differs: {method}/{target}", \
        f"internal targets for {method}: {';'.join(internal)[:120]}", 0, ""


def _recon_management(row: dict[str, str], idx: Index, sp: str) -> tuple[str, str, str, int, str]:
    sp = sp or norm_name(row.get("species", ""))
    text = " ".join([row.get("value", ""), row.get("param", ""),
                     row.get("target_gene", ""), row.get("method", "")])
    q = token_set(text)
    if not q:
        return "new", "no_strategy_text", "fact has no parsable strategy text", 0, ""

    best, best_hits, best_score = None, [], 0.0
    for toks, hit in idx.mgmt.get(sp, []):
        score = jaccard(q, toks)
        if score > best_score:
            best, best_hits, best_score = hit, [hit], score
        elif score == best_score and score > 0:
            best_hits.append(hit)
    if best_score >= 0.5:
        return "duplicate", f"strategy_jaccard: {best_score:.2f}", best.source if best else "", \
            len(best_hits), merge_refs(best_hits)
    note = _species_note(idx, sp, "management")
    if best_score:
        note = f"best strategy jaccard {best_score:.2f} < 0.5 (" + note + ")"
    return "new", "strategy_absent", note, 0, ""


def _recon_resistance(row: dict[str, str], idx: Index, sp: str) -> tuple[str, str, str, int, str]:
    sp = sp or norm_name(row.get("species", ""))
    gene = norm_name(row.get("target_gene") or row.get("taxon") or "")
    if gene and gene in {"未提及", "notmentioned", "unknown", "none", "nr"}:
        gene = ""
    mech = norm_name(" ".join([row.get("value", ""), row.get("param", "")]))

    rows = idx.resist.get(sp, [])
    if gene:
        named = [(g, m, h) for g, m, h in rows if g and g == gene]
        if named:
            same_mech = [(g, m, h) for g, m, h in named
                         if not m or not mech or m == mech or m in mech or mech in m]
            if same_mech:
                return "duplicate", f"resistance_gene: {gene}", "", len(same_mech), \
                    merge_refs([h for *_, h in same_mech])
            return "duplicate", f"resistance_gene: {gene} (mechanism wording differs)", \
                f"internal mechanism: {named[0][1][:120]}", len(named), \
                merge_refs([h for *_, h in named])
    # 基因对不上时退回策略词集合（管理/抗性常混在一起）
    q = token_set(" ".join([row.get("value", ""), row.get("param", "")]))
    best_score = 0.0
    best_hits: list[Hit] = []
    for g, m, hit in rows:
        score = jaccard(q, token_set(f"{g} {m}"))
        if score > best_score:
            best_score, best_hits = score, [hit]
        elif score == best_score and score:
            best_hits.append(hit)
    if best_score >= 0.5:
        return "duplicate", f"resistance_text_jaccard: {best_score:.2f}", "", len(best_hits), \
            merge_refs(best_hits)
    note = _species_note(idx, sp, "resistance")
    if best_score:
        note = f"best mechanism jaccard {best_score:.2f} < 0.5 (" + note + ")"
    return "new", "gene_absent", note, 0, ""


def fact_kind(row: dict[str, str]) -> str:
    ft = (row.get("fact_type") or "").strip().lower()
    if ft == "resistance":
        return "resistance"
    if ft in {"host_taxon", "host"}:
        return "host"
    if ft in {"vector_taxon", "transmission", "vector"}:
        return "vector"
    if ft in {"assay", "detection"}:
        return "detection"
    if ft == "management":
        return "management"
    dim = (row.get("dimension") or "").strip().lower()
    if dim in {"host", "vector", "detection", "management"}:
        return dim
    # 两个字段都缺：按实际填了哪个字段猜
    if row.get("vector_taxon"):
        return "vector"
    if row.get("method"):
        return "detection"
    if row.get("taxon"):
        return "host"
    if row.get("value"):
        return "management"
    return ""


RECON_FUNCS = {
    "host": _recon_host,
    "vector": _recon_vector,
    "detection": _recon_detection,
    "management": _recon_management,
    "resistance": _recon_resistance,
}


def reconcile(row: dict[str, str], idx: Index) -> tuple[str, str, str, int, str]:
    kind = fact_kind(row)
    if kind not in RECON_FUNCS:
        return "new", "unclassified", \
            "no rule matched (dimension/fact_type missing or unknown)", 0, ""
    return RECON_FUNCS[kind](row, idx, norm_name(row.get("species", "")))


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(
        description="对账 supplement facts 与内部断言表（new/duplicate/conflict）")
    ap.add_argument("--facts", type=Path, default=DEFAULT_FACTS,
                    help=f"补充事实 TSV（默认 {DEFAULT_FACTS.name}）")
    ap.add_argument("--assertions-dir", type=Path, default=DEFAULT_ASSERTIONS,
                    help="内部断言表目录")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT,
                    help="对账表输出路径")
    ap.add_argument("--summary", type=Path, default=None,
                    help="汇总 JSON 输出路径（默认与 --out 同目录的 recon_summary.json）")
    args = ap.parse_args()

    t0 = time.time()
    facts: Path = args.facts
    out: Path = args.out
    summary: Path = args.summary or (out.parent / DEFAULT_SUMMARY.name)
    if not facts.exists():
        raise SystemExit(f"missing facts: {facts}")

    # 第一遍：只收 species 集合（内部表巨大，必须按 species 预过滤）
    keep: set[str] = set()
    display: dict[str, str] = {}
    header: list[str] = []
    with facts.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        header = list(reader.fieldnames or [])
        n_facts = 0
        for row in reader:
            n_facts += 1
            sp = norm_name(row.get("species", ""))
            if sp:
                keep.add(sp)
                display.setdefault(sp, (row.get("species") or "").strip())
    if n_facts == 0:
        raise SystemExit(f"no fact rows in {facts}")
    print(f"[read] facts {facts} rows={n_facts} species={len(keep)}")

    idx = build_index(args.assertions_dir, keep)
    print(f"[read] internal rows kept: "
          + "  ".join(f"{k}={idx.rows[k]}" for k in TABLES if idx.rows[k])
          + f"   ({(time.time() - t0):.1f}s)")

    # 第二遍：逐条对账 + 边写边统计
    out.parent.mkdir(parents=True, exist_ok=True)
    cols = header + [c for c in RECON_COLUMNS if c not in header]
    by_dim_status: dict[str, Counter] = defaultdict(Counter)
    conflicts: list[tuple[str, str, str, str]] = []
    fact_species: set[str] = set()

    with facts.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh, \
            out.open("w", encoding="utf-8", newline="") as fo:
        reader = csv.DictReader(fh, delimiter="\t")
        writer = csv.DictWriter(fo, fieldnames=cols, delimiter="\t",
                                extrasaction="ignore", restval="")
        writer.writeheader()
        for row in reader:
            sp = norm_name(row.get("species", ""))
            if sp:
                fact_species.add(sp)
            status, label, detail, n_hit, refs = reconcile(row, idx)
            row = dict(row)
            row["recon_status"] = status
            note = label if not detail else f"{label}; {detail}"
            row["recon_note"] = note.replace("\t", " ").replace("\n", " ")
            row["recon_n_internal"] = str(n_hit)
            row["recon_internal_ref"] = refs
            writer.writerow(row)

            dim = (row.get("dimension") or "").strip().lower() or "unknown"
            by_dim_status[dim][status] += 1
            if status == "conflict" and len(conflicts) < 10:
                claim = " | ".join(x for x in (
                    row.get("taxon", ""), row.get("vector_taxon", ""),
                    row.get("transmission_mode", "")) if x)
                conflicts.append((display.get(sp, sp), dim, claim, note))

    no_internal = sorted(sp for sp in fact_species if sp not in idx.seen_species)

    # ---- 控制台摘要 ----
    print("\n按 dimension × recon_status：")
    dims = sorted(by_dim_status)
    print(f"  {'dimension':<14}{'new':>7}{'duplicate':>11}{'conflict':>10}{'total':>8}")
    for d in dims:
        c = by_dim_status[d]
        print(f"  {d:<14}{c['new']:>7}{c['duplicate']:>11}{c['conflict']:>10}"
              f"{sum(c.values()):>8}")
    tot = Counter()
    for c in by_dim_status.values():
        tot.update(c)
    print(f"  {'TOTAL':<14}{tot['new']:>7}{tot['duplicate']:>11}{tot['conflict']:>10}"
          f"{sum(tot.values()):>8}")

    if conflicts:
        print("\nconflict 明细（前 10 条）：")
        for i, (sp, dim, claim, note) in enumerate(conflicts, 1):
            print(f"  [{i:2d}] {sp} / {dim} / {claim}\n       {note}")
    else:
        print("\nconflict：0 条")

    print(f"\n物种：涉及 {len(fact_species)} 个，内部完全没有记录的 "
          f"{len(no_internal)} 个")
    for sp in no_internal[:15]:
        print(f"    - {display.get(sp, sp)}")
    if len(no_internal) > 15:
        print(f"    ... 另有 {len(no_internal) - 15} 个")

    payload = {
        "facts": n_facts,
        "by_dim_status": {d: dict(sorted(c.items())) for d, c in sorted(by_dim_status.items())},
        "species_touched": len(fact_species),
        "species_with_no_internal": len(no_internal),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    print(f"\n[write] {out}")
    print(f"[write] {summary}")
    print(f"[done] {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
