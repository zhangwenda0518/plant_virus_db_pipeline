#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/audit_coverage.py

全库覆盖审计：以 ICTV 物种为行，统计每个物种在现有数据资产中的覆盖情况。

数据源（全部为仓库内现有文件，不访问网络）：
  data/site/species_crosswalk.tsv                 物种基表 + 引物/介体/图像/症状标志
  data/site/Plant_Virus_Ref.Info.tsv              参考序列（分类、完整度、宿主、地理）
  data/site/Plant_Virus_Full.Info.tsv             全量序列（211K 条，聚合到物种）
  data/site/host_analysis/virus_host_range.tsv    宿主范围（metadata 口径）
  data/site/primers/primer_reference.tsv          引物
  src/tools/plant_insect/virus_vector_merged.json         病毒-媒介-宿主
  src/tools/uniprot_structures/webapp/data/structures_index_merged.json
                                                  蛋白结构
  src/knowledge/rag/databases/dpv_md/*.md           DPV 条目
  src/knowledge/literature_tracker/web/data/data.json         AI 结构化文献（6,525 篇）
  src/tools/pamirdb/data/virus_genomes/viruses_full.json miRNA 靶标基因组
  data/site/global_search_index.json              全局检索（照片/论文计数）
  data/site/symptom_table.json                    症状表

输出（out/）：
  coverage_matrix.tsv      每个物种一行，87 列（含 12 列缺失语义 v3）
  coverage_summary.json    全库聚合
  gap_priority.tsv         按缺口优先级排序的 Top 300
  unmatched_sources.tsv    未能映射到物种的来源名称（用于改进映射）
  audit.log                运行日志

用法：
  python src/tools/coverage_audit/audit_coverage.py
  python src/tools/coverage_audit/audit_coverage.py --root . --out src/tools/coverage_audit/out
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
PAREN_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def norm_name(s: str) -> str:
    """Normalize a virus name for alias lookup."""
    s = (s or "").strip()
    s = PAREN_RE.sub(" ", s)
    s = s.replace("’", "'").replace("–", "-").replace("—", "-")
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def split_multi(s: str) -> list[str]:
    """Split semicolon/comma/、/和/and-separated name lists."""
    out = []
    for part in re.split(r"[;；,，、/|]", s or ""):
        for token in re.split(r"\s+(?:and|&)\s+|和", part):
            token = token.strip()
            if token:
                out.append(token)
    return out


# --- alias hygiene ---------------------------------------------------------
# species_crosswalk.tsv carries `ncbi_names` harvested from GenBank organism strings.
# For large genera those are isolate-level records, not synonyms:
#   "Bhendi yellow vein India virus [India:Aurangabad:OY164B:2006]"
#   "Tomato yellow leaf curl virus - Mild [Japan:Takatsuki]"
#   "Dioscorea bacilliform virus Bf103aDc"
# and splitting on ; , / | also produces fragments like "2008]", "6]", "New Delhi".
# Only shape-based filtering is applied here: a name that fails these rules is kept in
# ncbi_names_raw for provenance but is not used as an alias.
ALIAS_STRIP = re.compile(r"[\[\]()]")
ALIAS_DIGITS = re.compile(r"\d{2,}")
ALIAS_KEYWORD = re.compile(r"virus|viroid|satellite", re.I)


def clean_alias(name: str, ictv: str = "") -> str:
    """Return the name if it looks like an alternative virus name, else ''. """
    s = (name or "").strip()
    if len(s) < 10:
        return ""
    if not ALIAS_KEYWORD.search(s):
        return ""
    if ALIAS_STRIP.search(s):
        return ""
    if " - " in s or re.search(r"virus-", s, re.I):
        return ""
    if ALIAS_DIGITS.search(s):
        return ""
    # trailing isolate code: "... virus JSNJ1", "... virus SH3". Requiring at least one
    # digit keeps real suffixes such as "satellite RNA" intact.
    tail = s.split()[-1] if s.split() else ""
    if 2 <= len(tail) <= 8 and tail.isupper() and any(ch.isdigit() for ch in tail):
        return ""
    if ictv and s.lower() == ictv.lower():
        return ""
    return s


# --- name resolution with fallbacks -----------------------------------------
# External sources do not store bare ICTV binomials.  Three recurring shapes
# defeat an exact alias lookup and used to be reported as "unmatched":
#
#   "Eupatorium yellow vein virus - Yamaguchi"            locality suffix
#   "Ageratum yellow vein Hualian virus-Taiwan-Hualien4-2000"  isolate suffix
#   "Tomato leaf curl betasatellite · Betasatellite solanisrilankaense"
#                                                          common name + ICTV name
#
# Suffix stripping only ever runs *after* the verbatim spelling fails, so the
# resolution order is strictly: verbatim -> dot-split -> suffix-stripped.
# Every non-verbatim hit is recorded in alias_fallback_hits.tsv so the gain can
# be audited (a fallback that resolves to the wrong species stays visible).
ISOLATE_DASH_RE = re.compile(r"\s+[-–—]\s+\S.*$")
ISOLATE_WORD_RE = re.compile(
    r"\b(?:isolate|strain|variant|pathotype|isol\.?)\b.*$", re.I)
# "-Taiwan-Hualien4-2000": a hyphen chain whose first element is capitalised
# and which carries at least one further hyphenated element.  Requires 4+
# characters overall so that cultivar codes like "-B" stay untouched.
ISOLATE_TAIL_RE = re.compile(r"-[A-Z][A-Za-z]*(?:-[A-Za-z0-9]+)+\s*$")
DOT_SPLIT_RE = re.compile(r"\s*·\s*")


def _suffix_variants(s: str) -> list[str]:
    """Progressively simplified spellings with isolate/locality suffixes cut."""
    base = PAREN_RE.sub(" ", s or "")
    out = [base]
    for pat in (ISOLATE_DASH_RE, ISOLATE_WORD_RE, ISOLATE_TAIL_RE):
        v = pat.sub("", base)
        if v not in out:
            out.append(v)
    return out


def resolve_alias(alias: dict, name: str, hits: list = None,
                  source: str = "") -> str:
    """Resolve a source name to an ICTV species, trying verbatim first.

    ``hits`` (when given) collects (source, raw, matched_variant, how) tuples
    for every non-verbatim resolution, so fallback gains remain auditable.
    """
    raw = (name or "").strip()
    if not raw:
        return ""
    sp = alias.get(norm_name(raw), "")
    if sp:
        return sp

    parts = [p.strip() for p in DOT_SPLIT_RE.split(raw) if p.strip()]
    if len(parts) > 1:
        # ICTV binomial normally sits after the common name; try the tail first.
        for p in list(reversed(parts)) + parts:
            sp = alias.get(norm_name(p), "")
            if sp:
                if hits is not None:
                    hits.append((source, raw, p, "dot-split"))
                return sp

    for variant in _suffix_variants(raw)[1:]:
        pools = DOT_SPLIT_RE.split(variant) if "·" in variant else [variant]
        for cand in pools:
            v = cand.strip()
            # A suffix-stripped fallback must still be a full virus name.  Stripping
            # "BYDV-Ker-I" yields "BYDV", a bare acronym; name_mapping.tsv carries 430
            # acronyms that collide across species (BYDV is both Barley yellow dwarf
            # virus and Bean yellow disorder virus) and resolving to the wrong one is
            # worse than leaving the record unmatched.  Shrinking a name is what creates
            # acronyms, so the guard belongs here and not on the verbatim or dot-split
            # paths, which only ever consume complete spellings.
            if not ALIAS_KEYWORD.search(v):
                continue
            sp = alias.get(norm_name(v), "")
            if sp:
                if hits is not None:
                    hits.append((source, raw, v, "suffix-strip"))
                return sp
    return ""


def year_of(s: str):
    m = YEAR_RE.search(s or "")
    return int(m.group(0)) if m else None


def country_of(geo: str) -> str:
    if not geo:
        return ""
    return re.split(r"[:;,]", geo.strip())[0].strip()


def read_tsv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


# ---------------------------------------------------------------------------
# host / vector domain (plant-scope) heuristics
# ---------------------------------------------------------------------------
# 目的：把「植物病毒库」和混进来的动物病毒（Zika/Heartland/SFTSV 等）分开统计。
# 只做口径标注（新增列 + 汇总），不参与 has_* / gap_* / priority 的判定，
# 以免破坏正在进行的基线对比。
#
# 判定依据是 NCBI Host 字段的宿主词表：一个病毒的全部宿主记录里，
# 动物宿主占多数 -> animal；植物与动物都有且动物占多数 -> mixed；其余 -> plant。
# 词表是人工整理的常见宿主类群（人/灵长类、啮齿、家畜、蝙蝠、鸟、虫媒节肢动物、
# 非宿主杂项），不是完整分类学注释；未知一律记为 unknown 而不是默认植物。
ANIMAL_TOKENS = {
    # 人 / 灵长类
    "homo", "human", "humans", "sapiens", "pan", "gorilla", "macaca", "chlorocebus",
    "aotus", "saimiri", "callithrix", "pongo", "papio", "patient", "patients",
    # 啮齿 / 兔 / 家畜 / 宠物
    "mus", "mouse", "mice", "rattus", "rat", "rats", "cricetulus", "mesocricetus",
    "oryctolagus", "rabbit", "rabbits", "sylvilagus", "cavia", "guinea", "bos",
    "cattle", "cow", "cows", "sus", "pig", "pigs", "swine", "ovis", "sheep", "goat",
    "capra", "equus", "horse", "felis", "cat", "cats", "canis", "dog", "dogs",
    "mustela", "mink", "neovison", "vulpes", "procyon", "mephitis", "odocoileus",
    "cervus", "bison", "bubalus", "camelus", "llama", "alpaca", "macropus",
    # 蝙蝠
    "pteropus", "rousettus", "eidolon", "artibeus", "myotis", "rhinolophus",
    "hipposideros", "desmodus", "molossus", "carollia", "phyllostomus", "bat", "bats",
    # 鸟
    "gallus", "chicken", "chickens", "anas", "duck", "ducks", "meleagris", "turkey",
    "columba", "pigeon", "coturnix", "quail", "passer", "corvus", "taeniopygia",
    "goose", "geese", "swan", "ostrich", "struthio",
    # 节肢动物（虫媒 / 实验宿主）
    "aedes", "culex", "anopheles", "mosquito", "mosquitoes", "culicoides", "midge",
    "phlebotomus", "sandfly", "ixodes", "rhipicephalus", "dermacentor", "amblyomma",
    "haemaphysalis", "hyalomma", "tick", "ticks", "ornithodoros", "leptotrombidium",
    "chigger", "drosophila", "apis", "bombus", "bee", "bees", "solenopsis", "ant",
    "ants", "spodoptera", "helicoverpa", "bombyx", "silkworm", "armyworm",
    "lepidoptera", "bemisia", "whitefly", "aphis", "myzus", "aphid", "aphids",
    "thrips", "thrip", "bactrocera", "ceratitis", "dacus", "psyllid", "psyllids",
    "nephotettix", "laodelphax", "nilaparvata", "planthopper", "leafhopper",
    "trialeurodes", "tetranychus", "mite", "mites", "anthonomus", "diabrotica",
    "leptinotarsa", "trichoplusia", "maconellicoccus", "mealybug", "shrimp",
    "penaeus", "crustacean", "fish", "salmon", "danio", "zebrafish",
    # 非宿主 / 环境 / 杂项（既不是植物也不是动物宿主，记为未知）
    "bacterium", "bacteria", "escherichia", "pseudomonas", "fungus", "fungi",
    "saccharomyces", "yeast", "synthetic", "construct", "uncultured", "unknown",
    "environment", "soil", "water", "air", "sediment", "invertebrate",
    "vertebrate", "mammal", "mammals", "bird", "birds", "amphibian", "reptile",
}
# 微藻/真菌等非植物真核宿主：病毒本身也不在植物口径内，但也不是动物病毒
MICROBE_TOKENS = {
    "chlorella", "trichoderma", "plasmopara", "erysiphe", "alga", "algae",
    "microalga", "diatom", "phytoplankton", "oomycete", "ascomycota",
    "basidiomycota", "sclerotinia", "botrytis", "aspergillus", "penicillium",
    "rhizoctonia", "fusarium", "alternaria", "colletotrichum", "magnaporthe",
}
# 常见的作物俗名 / 属名（非双名宿主串也按植物算）
PLANT_HINTS = {
    "cotton", "tomato", "potato", "tobacco", "cucumber", "cucurbit", "squash",
    "pepper", "pepino", "rice", "maize", "corn", "wheat", "barley", "oat", "oats",
    "soybean", "cowpea", "mungbean", "bean", "pea", "beet", "sugarcane", "banana",
    "plantain", "apple", "pear", "peach", "plum", "cherry", "grape", "citrus",
    "lemon", "orange", "melon", "watermelon", "papaya", "cassava", "lettuce",
    "onion", "garlic", "carrot", "cabbage", "cauliflower", "broccoli", "strawberry",
    "raspberry", "blackberry", "blueberry", "carnation", "chrysanthemum", "dahlia",
    "petunia", "vanilla", "cacao", "coffee", "tea", "ginger", "taro", "yam",
    "sorghum", "millet", "eucalyptus", "pine", "oak", "willow", "poplar", "spruce",
    "hackberry", "croton", "firespike", "elderberry", "goji", "chilli", "weed",
    "weeds", "plant", "plants", "seedling", "horticultural", "crop", "cactus",
    "epiphyllum", "orchid", "cattleya", "dendrobium", "alpinia", "musa", "citrus",
}
# 已知的动物病毒：宿主字段缺失时也要单独统计（审计 §5 点名 Zika/Heartland/SFTSV）
KNOWN_ANIMAL_VIRUS_RE = re.compile(
    r"(zika\s+virus|heartland\s+virus|sfts\s*virus|"
    r"severe\s+fever\s+with\s+thrombocytopenia|"
    r"dabie\s+bandavirus|bandavirus\s+dabieense)", re.I)
BINOMIAL_HEAD_RE = re.compile(
    r"^([A-Z][a-z]{2,})\s+(?:x\s+)?([a-z][a-z\-]{2,}|sp\.|spp\.|aff\.|cf\.|subgen\.)")


def _host_tokens(host: str) -> list[str]:
    h = (host or "").split(";")[0]
    h = PAREN_RE.sub(" ", h).replace("_", " ").replace(".", " ")
    return [t.lower() for t in re.findall(r"[A-Za-z]+", h)]


def classify_host(host: str) -> str:
    """把单条 Host 字符串粗分成 plant / animal / microbe / unknown。"""
    raw = (host or "").strip()
    if not raw:
        return "unknown"
    toks = _host_tokens(raw)
    if not toks:
        return "unknown"
    if any(t in ANIMAL_TOKENS for t in toks):
        return "animal"
    if any(t in MICROBE_TOKENS for t in toks):
        return "microbe"
    if any(t in PLANT_HINTS for t in toks):
        return "plant"
    if BINOMIAL_HEAD_RE.match(raw):
        return "plant"
    # 单属名（以大写开头且不是词表里的动物/微生物）按植物属处理
    if re.match(r"^[A-Z][a-z]{2,}$", raw) and toks[0] not in ANIMAL_TOKENS:
        return "plant"
    return "unknown"


def host_domain_of(hosts: set[str]) -> tuple[str, dict]:
    """按宿主记录数做多数判定，返回 (domain, 明细)。

    五类：plant / animal / mixed / microbe / unknown。mixed 只在动物宿主占多数
    但仍有植物宿主时出现；microbe 只在宿主全是藻类/真菌等非植物真核时出现
    （这类"病毒"同样不属于植物口径，plant_scope=0）。
    """
    counts = {"plant": 0, "animal": 0, "microbe": 0, "unknown": 0}
    for h in hosts:
        counts[classify_host(h)] += 1
    denom = counts["plant"] + counts["animal"]
    if denom == 0:
        domain = "microbe" if counts["microbe"] else "unknown"
    else:
        share = counts["animal"] / denom
        if share >= 0.5:
            domain = "animal" if counts["plant"] == 0 else "mixed"
        else:
            domain = "plant"
    return domain, counts


# 介体类目 -> 口径。arthropod=虫媒（蚜虫/粉虱/叶蝉/蓟马/螨/甲虫…），
# nematode/fungus/plant 分别对应线虫、真菌、寄生植物（菟丝子）；none=明确报道无介体。
VECTOR_CATEGORY_DOMAIN = {
    "aphid": "arthropod", "whitefly": "arthropod", "leafhopper": "arthropod",
    "mite": "arthropod", "beetle": "arthropod", "thrips": "arthropod",
    "mealybug": "arthropod", "planthopper": "arthropod", "bumblebee": "arthropod",
    "grasshopper": "arthropod", "mirid": "arthropod", "leaf bug": "arthropod",
    "weevil": "arthropod", "nematode": "nematode",
    "plasmodiophorida": "fungus", "olpidiaceae": "fungus", "fungus": "fungus",
    "synchytriaceae": "fungus", "cuscuta": "plant",
}
VECTOR_DOMAIN_ORDER = ["arthropod", "nematode", "fungus", "plant", "none"]

# 结构维度不适用（无蛋白结构概念）的分类单元：类病毒两个科 + 卫星病毒两个科。
# 只按 family 判定；family 为空时回退到 DPV 条目里的 Family 字段。
NON_STRUCTURE_FAMILIES = {
    "pospiviroidae", "avsunviroidae", "tolecusatellitidae", "alphasatellitidae",
}

# ---------------------------------------------------------------------------
# 缺失语义 v3（把「我们没收录」和「源明确未表征」分开）
# ---------------------------------------------------------------------------
# 每个维度追加三列：<dim>_absence / <dim>_confidence / <dim>_scope。
# 新列只做标注，不参与 missing_dims / priority_score，旧列原义不变。
#
# not_characterised 的门槛很窄：只有结构化源字段整体就是
# unknown / unresolved / undetermined / not determined / not known / not reported /
# 未确定 / 未知 / 未报道 / 未报告 时才使用；自由文本、推断、缺失都不算。
# 本期结构化源里没有这种字面值，所以该取值只作为后续数据的预留语义。
#
# 2026-12-11 实测三个结构化源，字面 unknown 的数量分别是：
#   data/site/host_analysis/virus_host_range.tsv    0 行
#   src/tools/plant_insect/virus_vector_merged.json         0 张卡片
#   data/site/symptom_table.json                    0 条
# 即该取值确实是预留语义，不是解析漏检。若要让它产生数量，必须先去外部源
# （DPV Host Range / Transmission 章节、EPPO）取回「明确未表征」的原文表述。
#
# 一处已确认的遗漏：介体库里写的是 "Aphids (unspecified)" / "Whiteflies (unspecified)"
# 这类「分类学类群 + 未细化」的表述。它不是 unknown（给了类群），而是低分辨率，
# 旧代码仍按物种级计。已由 vector_resolution 诊断列单独统计，不改旧列。
ABSENCE_DIMS = ("host", "vector", "symptom", "structure")
ABSENCE_ORDER = ("", "not_curated", "not_characterised", "not_applicable")
CONFIDENCE_ORDER = ("established", "probable", "contested", "unknown")
SCOPE_ORDER = ("species", "genus", "family", "unknown")
ABSENCE_UNKNOWN_RE = re.compile(
    r"^\s*(?:unknown|unresolved|undetermined|not\s+determined|not\s+known|"
    r"not\s+reported|未确定|未知|未报道|未报告)\s*$", re.I)


def explicitly_unknown(value: str) -> bool:
    """True only for a standalone explicit unknown/unresolved marker."""
    return bool(ABSENCE_UNKNOWN_RE.match((value or "").strip()))


def all_explicitly_unknown(text: str) -> bool:
    """True when every non-empty token is an explicit unknown marker.

    A mixed list such as ``mosaic; unknown`` is *not* treated as
    not_characterised: at least one concrete record still exists.
    """
    tokens = [t for t in split_multi(text or "") if t]
    return bool(tokens) and all(explicitly_unknown(t) for t in tokens)


def value_counts(values, order) -> dict:
    """Count values, keeping all legal buckets (including zero) in a stable order."""
    counter = Counter(values)
    out = {v: counter.pop(v, 0) for v in order}
    out.update(counter)
    return out


def vector_domain_of(categories) -> str:
    """vector_categories -> 介体口径；优先虫媒，其次线虫/真菌/植物。"""
    if not categories:
        return "unknown"
    cats = [str(c).strip().lower() for c in categories if str(c).strip()]
    if not cats:
        return "unknown"
    found = set()
    for c in cats:
        if "no vector" in c or c in ("none", "unknown"):
            found.add("none")
            continue
        found.add(VECTOR_CATEGORY_DOMAIN.get(c, "unknown"))
    for dom in VECTOR_DOMAIN_ORDER:
        if dom in found:
            return dom
    return "unknown"


# --- ICTV 命名状态 ---------------------------------------------------------
# 基表 5,072 条里只有一部分是 ICTV 正式双名。ICTV 名单本身不完整：NCBI 里已有大量
# 已测序但尚未被 ICTV 收录的病毒。这些记录不能删（它们是真实病毒），但也不该混进
# “ICTV 物种数”里报。本列把两者分开：
#   official = ICTV 有正式名
#       A 严格双名（种加词全小写）      Begomovirus coheni
#       B 缩写双名（ICTV 保留的传统缩写）Cucumovirus CMV、Bromovirus BMV
#   pending  = ICTV 未收录（待命名）
#       C 属级未定种  Begomovirus sp.
#       D 分离株码    Badnavirus IAB-2015、Caulimovirus MSa3
#       E 描述性名    Abutilon yellow mosaic virus
# 这是**基于名称格式的近似判定**，不是 ICTV 官方状态。抽查过 B 类 133 条均为
# ICTV 实际使用的缩写种加词；D 类里 Ilarvirus AIV2 这类可能也是正式缩写，
# 但归入 pending 更保守。
try:
    from ictv_rules import ictv_status  # shared with scripts/build_coverage_layers.py
except ImportError:  # imported from a different cwd
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from ictv_rules import ictv_status


# --- vector record taxonomic resolution --------------------------------------
# "Bemisia tabaci" is a species; "Aphididae" is a family; "Aphids (unspecified)" is an
# explicit non-resolution written by the source.  The merged vector library stores all
# three in the same ``vectors`` list, so a card carrying only "Aphids (unspecified)" was
# still scored vector_status=vector_taxon with scope=species, which overstates
# precision.  This diagnostic is reported alongside the existing columns and changes
# none of them: deciding whether an unspecified record counts as coverage is a
# separate judgement, not an audit fix.
VECTOR_UNSPECIFIED_RE = re.compile(r"\(\s*unspecified\s*\)|\bunspecified\b", re.I)
VECTOR_FAMILY_TAIL_RE = re.compile(r"(?:idae|inae|ini|aceae)$", re.I)
VECTOR_RES_RANK = {"none": 0, "unspecified": 1, "family": 2, "species": 3}


def vector_resolution(names) -> str:
    """Highest taxonomic resolution present in one virus's vector name set."""
    best = "none"
    for n in names or ():
        s = str(n).strip()
        if not s:
            continue
        if VECTOR_UNSPECIFIED_RE.search(s):
            res = "unspecified"
        else:
            tail = s.split()[-1]
            res = "family" if VECTOR_FAMILY_TAIL_RE.search(tail) else "species"
        if VECTOR_RES_RANK[res] > VECTOR_RES_RANK[best]:
            best = res
    return best


def log(msg: str, fh=None):
    print(msg)
    if fh:
        fh.write(msg + "\n")


def tmp_sibling(path: Path) -> Path:
    """同目录临时文件，配合 os.replace 做原子替换。"""
    return path.with_name(path.name + ".tmp")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None, help="repo root (default: parent of this script)")
    ap.add_argument("--out", default=None, help="output dir (default: <repo>/src/tools/coverage_audit/out)")
    args = ap.parse_args()

    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[1].parent.parent
    data = root / "data" / "site"
    # Curated non-plant/insect/fungus/bacterium exclusions.  Host metadata alone
    # misclassifies psyllid/aphid/mycovirus records as plant (e.g. a psyllid virus
    # submitted with its plant feeding host), so this list is an explicit override.
    nonplant_names = {
        norm_name(r.get("ictv_name", ""))
        for r in read_tsv(data / "nonplant_species.tsv")
        if r.get("ictv_name")
    }
    out_dir = Path(args.out).resolve() if args.out else root / "src/tools/coverage_audit" / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    logfh = open(tmp_sibling(out_dir / "audit.log"), "w", encoding="utf-8")

    log(f"[root] {root}", logfh)
    log(f"[out ] {out_dir}", logfh)

    # ---- 1. species base -------------------------------------------------
    crosswalk_path = data / "species_crosswalk.tsv"
    crosswalk = read_tsv(crosswalk_path)
    species: dict[str, dict] = {}
    for row in crosswalk:
        sp = (row.get("ictv_name") or "").strip()
        if not sp:
            continue
        species.setdefault(sp, {
            "ictv_name": sp,
            "taxids": set(),
            "ncbi_names": set(),
            "ncbi_names_raw": set(),
            "ref_records": 0,
            "ref_complete": 0,
            "in_primer_taxonomy": int(float(row.get("in_primer_taxonomy") or 0)),
            "crosswalk_primers": int(float(row.get("primers_count") or 0)),
            "in_vector_db": int(float(row.get("in_vector_db") or 0)),
            "in_photo_db": int(float(row.get("in_photo_db") or 0)),
            "in_symptom_db": int(float(row.get("in_symptom_db") or 0)),
            "origin": (row.get("origin") or "").strip(),
        })
        d = species[sp]
        for t in split_multi(row.get("taxids", "")):
            if t:
                d["taxids"].add(t)
        for n in split_multi(row.get("ncbi_names", "")):
            if n:
                d["ncbi_names_raw"].add(n)
                kept = clean_alias(n, sp)
                if kept:
                    d["ncbi_names"].add(kept)
        d["ref_records"] = max(d["ref_records"], int(float(row.get("ref_records") or 0)))
        d["ref_complete"] = max(d["ref_complete"], int(float(row.get("ref_complete") or 0)))

    base_names = set(species)
    log(f"[base] species={len(base_names)}", logfh)

    # ---- 2. alias map ----------------------------------------------------
    alias: dict[str, str] = {}
    # (source, raw_name, matched_variant, how): every resolution that needed a
    # fallback rather than the verbatim spelling.  Written out for audit; a fallback
    # that lands on the wrong species stays visible instead of silently inflating
    # coverage.
    alias_fallback_hits: list[tuple[str, str, str, str]] = []

    def add_alias(name: str, ictv: str):
        n = norm_name(name)
        if n and ictv in base_names:
            alias.setdefault(n, ictv)

    for sp, d in species.items():
        add_alias(sp, sp)
        # the alias map is a MATCHING table: it must keep every raw spelling that external
        # sources (symptom table, literature, global search) may use. Cleaning ncbi_names
        # for display must not narrow it, otherwise raw spellings stop resolving to a
        # species and has_symptom / has_photo silently drop.
        for n in d["ncbi_names_raw"] | d["ncbi_names"]:
            add_alias(n, sp)

    # name_mapping.tsv: Lookup_Key / ICTV_Name / Common_Name / Abbreviation
    nm_path = data / "name_mapping.tsv"
    nm_rows = read_tsv(nm_path) if nm_path.exists() else []
    for row in nm_rows:
        ictv = (row.get("ICTV_Name") or "").strip()
        if ictv not in base_names:
            continue
        for key in ("Lookup_Key", "Common_Name", "Abbreviation"):
            add_alias(row.get(key, ""), ictv)
    # Acronym collisions: one abbreviation claimed by several species.  The alias map
    # is first-wins, so whichever row is read first silently wins.  Known instance:
    # BYDV resolves to Crinivirus flavibetae (Bean yellow disorder virus) while the
    # common reading is Barley yellow dwarf virus.  Reported, not auto-repaired: which
    # owner is correct is a curation decision.
    _abbr_owner: dict[str, set] = {}
    for row in nm_rows:
        ictv = (row.get("ICTV_Name") or "").strip()
        ab = (row.get("Abbreviation") or "").strip()
        if ab and ictv in base_names:
            _abbr_owner.setdefault(ab.lower(), set()).add(ictv)
    nm_abbr_conflicts = {k: sorted(v) for k, v in _abbr_owner.items() if len(v) > 1}
    log(f"[alias] after name_mapping={len(alias)} "
        f"acronym_conflicts={len(nm_abbr_conflicts)}", logfh)

    # ---- 宿主分类来源: ICTV / NCBI / OTHER --------------------------------
    # ICTV: species has an ICTV VMR MSL41 Host source annotation;
    # NCBI: no ICTV annotation, host evidence comes from NCBI/GenBank host metadata;
    # OTHER: neither (local curated / EPPO / literature only, or no host evidence).
    vmr_host_species: dict[str, str] = {}
    vmr_path = data / "VMR_MSL41.txt"
    if vmr_path.exists():
        for row in read_tsv(vmr_path):
            spv = (row.get("Species") or "").strip()
            hs = (row.get("Host source") or "").strip()
            if spv and hs and spv not in vmr_host_species:
                vmr_host_species[spv] = hs
    vmr_alias: dict[str, str] = {}
    for row in nm_rows:
        ictv = (row.get("ICTV_Name") or "").strip()
        if ictv and ictv in vmr_host_species:
            for key in ("Lookup_Key", "Common_Name", "Abbreviation"):
                k = (row.get(key) or "").strip().lower()
                if k:
                    vmr_alias.setdefault(k, ictv)
    log(f"[host_source] vmr_species={len(vmr_host_species)} "
        f"vmr_alias={len(vmr_alias)}", logfh)

    # taxid -> species
    taxid_to_species: dict[str, str] = {}
    for sp, d in species.items():
        for t in d["taxids"]:
            taxid_to_species.setdefault(t, sp)

    # accession -> species (Ref.Info)
    ref_rows = read_tsv(data / "Plant_Virus_Ref.Info.tsv")
    accession_to_species: dict[str, str] = {}
    family_genus: dict[str, tuple[str, str]] = {}
    ref_taxid_added = 0
    for row in ref_rows:
        sp = (row.get("Species_ICTV") or "").strip()
        if sp not in base_names:
            sp = (row.get("Species_Canonical") or "").strip()
        if sp not in base_names:
            sp = alias.get(norm_name(row.get("Species_NCBI", "")), "")
        acc = (row.get("Accession") or "").split(".")[0]
        if acc and sp:
            accession_to_species.setdefault(acc, sp)
        # taxid -> species, second pass.  species_crosswalk only carries taxids for
        # part of the base table; the sequence table has one per record and is the
        # authoritative source for the ``full_taxid`` bucket (297 taxids with 693
        # records used to fall through here because only crosswalk taxids were known).
        tid = (row.get("Taxid") or "").strip()
        if tid and sp and tid not in taxid_to_species:
            taxid_to_species[tid] = sp
            ref_taxid_added += 1
        if sp:
            fam = (row.get("VMR_Family") or row.get("Family") or "").strip()
            gen = (row.get("VMR_Genus") or "").strip()
            if fam or gen:
                old = family_genus.get(sp, ("", ""))
                family_genus[sp] = (old[0] or fam, old[1] or gen)
    log(f"[taxid] crosswalk={len(taxid_to_species) - ref_taxid_added} "
        f"+refinfo={ref_taxid_added} total={len(taxid_to_species)}", logfh)

    # ---- 3. DPV metadata (also feeds alias map) --------------------------
    # 421 DPV markdown files are NOT 421 species.  Some are genus-/family-/group-level
    # descriptions whose ``##### Species:`` field is legitimately empty and whose real
    # title sits in the ``# ...`` heading (Bromovirus group, Potyviridae family,
    # Tospovirus genus).  Counting those against the species denominator is what made
    # "DPV covers 300 of 421" look like a mapping failure.  They are separated below
    # and excluded from both the numerator and the denominator of species coverage.
    dpv_dir = root / "src/knowledge/rag" / "databases" / "dpv_md"
    dpv_meta: dict[str, dict] = {}
    dpv_unmatched = []
    dpv_taxon_level = []
    dpv_species_level = 0
    DPV_TAXON_FILE_RE = re.compile(r"_(?:group|family|genus)\.md$", re.I)
    DPV_TAXON_TITLE_RE = re.compile(
        r"(?:\b(?:group|family|genus|complex)\s*$|-like\s+vir\w*\s*$|"
        r"^unassigned\b)", re.I)
    if dpv_dir.is_dir():
        for path in sorted(dpv_dir.glob("*.md")):
            try:
                head = path.read_text(encoding="utf-8", errors="replace")[:12000]
            except OSError:
                continue
            m_species = re.search(r"Species:\s*([^|\n]+)", head)
            m_acronym = re.search(r"Acronym:\s*([^\n|]+)", head)
            m_family = re.search(r"Family:\s*([^\n]+)", head)
            m_genus = re.search(r"Genus:\s*([^\n]+)", head)
            m_title = re.search(r"^#\s+(.+)$", head, re.M)
            title = (m_title.group(1).strip() if m_title
                     else path.stem.replace("_", " "))
            species_field = (m_species.group(1).strip() if m_species else "")
            # Taxon-level descriptions are identified by file name or heading, never by
            # an empty Species field: two genuine species entries (Cacao necrosis virus,
            # Rice transitory yellowing) also leave that field blank.
            if (DPV_TAXON_FILE_RE.search(path.name)
                    or DPV_TAXON_TITLE_RE.search(title)):
                dpv_taxon_level.append(title)
                continue
            dpv_species_level += 1
            common = species_field or title
            acronym = (m_acronym.group(1).strip() if m_acronym else "")
            sp = resolve_alias(alias, common, alias_fallback_hits, "dpv")
            if not sp and acronym:
                sp = alias.get(norm_name(acronym), "")
            if not sp and common != title:
                sp = resolve_alias(alias, title, alias_fallback_hits, "dpv")
            if not sp:
                dpv_unmatched.append(common or title)
                continue
            add_alias(common, sp)
            if acronym:
                add_alias(acronym, sp)
            dpv_meta[sp] = {
                "file": path.name,
                "common": common,
                "acronym": acronym,
                "family": (m_family.group(1).strip() if m_family else ""),
                "genus": (m_genus.group(1).strip() if m_genus else ""),
            }
    log(f"[dpv] files={dpv_species_level + len(dpv_taxon_level)} "
        f"species_level={dpv_species_level} taxon_level={len(dpv_taxon_level)} "
        f"mapped={len(dpv_meta)} unmatched={len(dpv_unmatched)}", logfh)

    # ---- 4. full sequence aggregation -----------------------------------
    full = defaultdict(lambda: {
        "n_full": 0, "n_complete": 0, "n_partial": 0, "n_refseq": 0,
        "n_unknown_segment": 0, "segments": Counter(),
        "hosts": set(), "countries": set(), "years": [],
        "missing_host": 0, "missing_geo": 0, "missing_date": 0,
        "taxids": set(), "families": Counter(),
    })
    full_unmatched_taxids = Counter()
    full_rows = read_tsv(data / "Plant_Virus_Full.Info.tsv")
    for row in full_rows:
        sp = taxid_to_species.get((row.get("Taxid") or "").strip())
        if not sp:
            sp = (row.get("Species_ICTV") or "").strip()
            if sp not in base_names:
                sp = alias.get(norm_name(row.get("Species_NCBI", "")), "")
        if not sp:
            full_unmatched_taxids[(row.get("Taxid") or "").strip()] += 1
            continue
        d = full[sp]
        d["n_full"] += 1
        d["taxids"].add((row.get("Taxid") or "").strip())
        comp = (row.get("Nuc_Completeness") or "").strip().lower()
        if comp == "complete":
            d["n_complete"] += 1
        elif comp == "partial":
            d["n_partial"] += 1
        if (row.get("Sequence_Type") or "").strip() == "RefSeq":
            d["n_refseq"] += 1
        fam = (row.get("Family") or "").strip()
        if fam:
            d["families"][fam] += 1
        seg = (row.get("Segment_std") or row.get("Segment") or "").strip()
        if not seg:
            d["n_unknown_segment"] += 1
        else:
            d["segments"][seg] += 1
        host = (row.get("Host") or "").strip()
        if host:
            d["hosts"].add(host)
        else:
            d["missing_host"] += 1
        geo = (row.get("Geo_Location") or "").strip()
        if geo:
            c = country_of(geo)
            if c:
                d["countries"].add(c)
        else:
            d["missing_geo"] += 1
        yr = year_of(row.get("Collection_Date", ""))
        if yr:
            d["years"].append(yr)
        else:
            d["missing_date"] += 1
    log(f"[full] rows={len(full_rows)} matched_species={len(full)} unmatched_taxids={len(full_unmatched_taxids)}", logfh)

    # Fill missing family labels from the full-table Family column.
    for sp, d in full.items():
        old_fam, old_gen = family_genus.get(sp, ("", ""))
        if not old_fam and d["families"]:
            family_genus[sp] = (d["families"].most_common(1)[0][0], old_gen)

    # ---- 5. host range (curated metadata table) --------------------------
    host_rows = read_tsv(data / "host_analysis" / "virus_host_range.tsv")
    hosts_curated: dict[str, dict] = {}
    host_unmatched = []
    for row in host_rows:
        sp = (row.get("Species") or "").strip()
        if sp not in base_names:
            sp = alias.get(norm_name(sp), "")
        if not sp:
            host_unmatched.append(row.get("Species", ""))
            continue
        # NOTE: the table's header is shifted.  In the current file the real
        # numeric count is in ``Host_Range``; both ``Num_Hosts`` and
        # ``Host_List`` contain the comma-separated host list.
        try:
            num = int(float(row.get("Host_Range") or 0))
        except ValueError:
            num = 0
        hosts_text = (row.get("Host_List") or row.get("Num_Hosts") or "").strip()
        hosts_curated[sp] = {
            "num_hosts": num,
            "hosts": hosts_text,
            # 仅当整份宿主清单都是字面 unknown 时才算「源明确未表征」。
            "explicit_unknown": all_explicitly_unknown(hosts_text),
        }
    log(f"[host] rows={len(host_rows)} mapped={len(hosts_curated)} unmatched={len(host_unmatched)}", logfh)

    # ---- 6. primers ------------------------------------------------------
    primer_rows = read_tsv(data / "primers" / "primer_reference.tsv")
    primers = defaultdict(lambda: {"n": 0, "types": Counter()})
    primer_unmatched = []
    for row in primer_rows:
        sp = (row.get("Species") or "").strip()
        if sp not in base_names:
            sp = alias.get(norm_name(sp), "")
        if not sp:
            primer_unmatched.append(row.get("Species", ""))
            continue
        primers[sp]["n"] += 1
        primers[sp]["types"][(row.get("Type") or "unknown").strip()] += 1
    log(f"[primers] rows={len(primer_rows)} mapped={len(primers)} unmatched={len(primer_unmatched)}", logfh)

    # ---- 7. vectors ------------------------------------------------------
    # 名称映射顺序：ictv_name -> canonical_name -> taxid -> matched_names。
    # 同一物种可能对应多条 merged 记录（63 个物种），必须聚合而不是后写覆盖，
    # 否则一条空占位记录会把前面带 taxon 的记录冲掉。
    # ``n_entries_with_taxon`` 才是「真的有介体分类单元」的判据：
    # 库里有条目但 vectors/relationships 都为空 = placeholder，不是覆盖。
    vector_path = root / "src/tools/plant_insect" / "virus_vector_merged.json"
    vectors: dict[str, dict] = {}
    vector_unmatched = []
    if vector_path.exists():
        vdoc = json.loads(vector_path.read_text(encoding="utf-8"))
        for v in vdoc.get("viruses", []):
            sp = resolve_alias(alias, v.get("ictv_name", ""), alias_fallback_hits, "vector")
            if not sp:
                sp = resolve_alias(alias, v.get("canonical_name", ""),
                                   alias_fallback_hits, "vector")
            if not sp and v.get("taxid"):
                sp = taxid_to_species.get(str(v.get("taxid")), "")
            if not sp:
                for name in (v.get("matched_names") or []):
                    sp = resolve_alias(alias, name, alias_fallback_hits, "vector")
                    if sp:
                        break
            if not sp:
                vector_unmatched.append(v.get("canonical_name") or v.get("ictv_name") or "")
                continue
            rels = v.get("relationships") or []
            hosts = v.get("hosts") or []
            vnames = [str(x).strip() for x in (v.get("vectors") or []) if str(x).strip()]
            rec = vectors.get(sp)
            if rec is None:
                rec = vectors[sp] = {
                    "n_rel": 0,
                    "n_hosts": 0,
                    "sources": set(),
                    "has_wur": False,
                    "vector_categories": set(),
                    "n_entries": 0,
                    "n_entries_with_taxon": 0,
                    "vector_names": set(),
                }
            rec["n_entries"] += 1
            # 旧列 n_vector_rel / n_vector_hosts 保持「至少这么多」的口径，
            # 对重复条目取最大值（旧实现是后写覆盖，可能被空记录冲成 0）。
            rec["n_rel"] = max(rec["n_rel"], len(rels))
            rec["n_hosts"] = max(rec["n_hosts"], len(hosts))
            rec["sources"].update(v.get("sources") or [])
            rec["has_wur"] = rec["has_wur"] or bool(v.get("wur"))
            rec["vector_categories"].update(v.get("vector_categories") or [])
            if vnames or rels:
                rec["n_entries_with_taxon"] += 1
                rec["vector_names"].update(vnames)
    n_vector_taxon = sum(1 for r in vectors.values() if r["n_entries_with_taxon"])
    n_vector_placeholder = len(vectors) - n_vector_taxon
    log(f"[vector] mapped={len(vectors)} with_taxon={n_vector_taxon} "
        f"placeholder={n_vector_placeholder} unmatched={len(vector_unmatched)}", logfh)

    # ---- 8. structures ---------------------------------------------------
    struct_path = root / "src/tools/uniprot_structures" / "webapp" / "data" / "structures_index_merged.json"
    structures: dict[str, dict] = {}
    struct_unmatched = []
    if struct_path.exists():
        sdoc = json.loads(struct_path.read_text(encoding="utf-8"))
        for sp_entry in sdoc.get("species", []):
            name = sp_entry.get("name", "")
            sp = resolve_alias(alias, name, alias_fallback_hits, "structures")
            if not sp:
                sp = resolve_alias(alias, sp_entry.get("abbrev", ""),
                                   alias_fallback_hits, "structures")
            if not sp:
                struct_unmatched.append(name)
                continue
            proteins = sp_entry.get("proteins") or []
            src = Counter()
            plddt = []
            for p in proteins:
                # a protein can carry several pipelines (src) or a merged list (srcs)
                labels = p.get("srcs") or ([p.get("src")] if p.get("src") else [])
                for s in labels:
                    s = (s or "").strip()
                    if s:
                        src[s] += 1
                if isinstance(p.get("plddt"), (int, float)):
                    plddt.append(float(p["plddt"]))
            structures[sp] = {
                "n_proteins": len(proteins),
                "sources": src,
                "plddt_min": min(plddt) if plddt else None,
                "plddt_max": max(plddt) if plddt else None,
            }
    log(f"[structure] mapped={len(structures)} unmatched={len(struct_unmatched)}", logfh)

    # ---- 9. literature (AI structured papers) ----------------------------
    lit_path = root / "src/knowledge/literature_tracker" / "web" / "data" / "data.json"
    literature = defaultdict(lambda: {
        "pmids": set(), "n_vector": 0, "n_resistance": 0,
        "n_control": 0, "n_host": 0,
    })
    lit_unmatched = Counter()
    papers = []
    if lit_path.exists():
        papers = json.loads(lit_path.read_text(encoding="utf-8"))
        for p in papers:
            if not isinstance(p, dict):
                continue
            raw = p.get("virus_name") or ""
            matched = set()
            for token in split_multi(raw):
                sp = resolve_alias(alias, token, alias_fallback_hits, "literature")
                if sp:
                    matched.add(sp)
            if not matched:
                sp = resolve_alias(alias, raw, alias_fallback_hits, "literature")
                if sp:
                    matched.add(sp)
            if not matched:
                if raw:
                    lit_unmatched[raw] += 1
                continue
            pmid = str(p.get("pmid") or p.get("doi") or id(p))
            for sp in matched:
                d = literature[sp]
                d["pmids"].add(pmid)
                if str(p.get("vector") or "").strip():
                    d["n_vector"] += 1
                if str(p.get("resistance_gene") or "").strip():
                    d["n_resistance"] += 1
                if str(p.get("control_strategy") or "").strip():
                    d["n_control"] += 1
                if str(p.get("host_plant") or "").strip():
                    d["n_host"] += 1
    log(f"[literature] papers={len(papers)} matched_species={len(literature)} unmatched_names={len(lit_unmatched)}", logfh)

    # ---- 10. pamirdb genomes --------------------------------------------
    pamir_path = root / "src/tools/pamirdb" / "data" / "virus_genomes" / "viruses_full.json"
    in_pamir: set[str] = set()
    pamir_unmatched = []
    if pamir_path.exists():
        pdoc = json.loads(pamir_path.read_text(encoding="utf-8"))
        for acc, v in pdoc.items():
            sp = accession_to_species.get(str(acc).split(".")[0], "")
            if not sp:
                sp = alias.get(norm_name((v or {}).get("name", "")), "")
            if sp:
                in_pamir.add(sp)
            else:
                pamir_unmatched.append((v or {}).get("name", ""))
    log(f"[pamirdb] genomes={len(pdoc) if pamir_path.exists() else 0} mapped_species={len(in_pamir)} unmatched={len(pamir_unmatched)}", logfh)

    # ---- 10b. Europe PMC index (independent literature field) -----------
    # 只读 src/tools/coverage_audit/out/external/epmc/epmc_index.tsv；不覆盖 has_literature。
    epmc: dict[str, dict] = {}
    epmc_path = root / "src/tools/coverage_audit" / "out" / "external" / "epmc" / "epmc_index.tsv"
    if epmc_path.exists():
        for row in read_tsv(epmc_path):
            sp = (row.get("ictv_name") or row.get("species") or "").strip()
            if sp not in base_names:
                sp = alias.get(norm_name(sp), "")
            if not sp:
                continue
            try:
                hits = int(float(row.get("hit_count") or 0))
            except (TypeError, ValueError):
                hits = 0
            epmc[sp] = {
                "hits": hits,
                "pmid": (row.get("top_pmid") or "").strip(),
                "doi": (row.get("top_doi") or "").strip(),
                "title": (row.get("top_title") or "").strip(),
                "year": (row.get("top_year") or "").strip(),
            }
    log(f"[epmc] indexed_species={len(epmc)} with_hits={sum(1 for v in epmc.values() if v['hits'])}", logfh)

    # ---- 11. global search: photos/papers -------------------------------
    gs_path = data / "global_search_index.json"
    photos_count: dict[str, int] = {}
    gs_papers: dict[str, int] = {}
    gs_unmatched = []
    if gs_path.exists():
        gdoc = json.loads(gs_path.read_text(encoding="utf-8"))
        for r in gdoc.get("records", []):
            if r.get("t") != "virus":
                continue
            sp = resolve_alias(alias, r.get("n", ""), alias_fallback_hits, "global_search")
            if not sp:
                gs_unmatched.append(r.get("n", ""))
                continue
            c = r.get("c") or {}
            photos_count[sp] = max(photos_count.get(sp, 0), int(c.get("photos") or 0))
            gs_papers[sp] = max(gs_papers.get(sp, 0), int(c.get("papers") or 0))
    log(f"[global_search] virus_records_mapped={len(photos_count)} unmatched={len(gs_unmatched)}", logfh)

    # ---- 12. symptom table ----------------------------------------------
    # sym_unknown: 结构化症状字段整体为字面 unknown 的物种（本期通常为空）。
    symptom_count: dict[str, int] = {}
    sym_unknown: set[str] = set()
    sym_path = data / "symptom_table.json"
    if sym_path.exists():
        srows = json.loads(sym_path.read_text(encoding="utf-8"))
        for r in srows:
            sp = alias.get(norm_name(r.get("virus", "")), "")
            if sp:
                symptom_count[sp] = symptom_count.get(sp, 0) + 1
                if all_explicitly_unknown(
                        (r.get("symptoms") or "") + ";" + (r.get("symptoms_std") or "")):
                    sym_unknown.add(sp)

    # ---- 12b. symptom candidates (A2 QC'd supplement, patch as fallback) --
    # 与旧 has_symptom 区分：旧列看 data/site/symptom_table.json 的策展条目。
    # 新列优先读 A2 质检后的 data/site/symptom_supplement.json（evidence_ok=true），
    # 该文件缺失时回退到 src/knowledge/symptom_harvest 的原始 patch。
    # needs_review 单独成列，不与主候选合并计数：2,341 行均为 medium 且
    # evidence_ok=false，只能算「待复核候选」。
    sym_main_path = data / "symptom_supplement.json"
    sym_review_path = data / "symptom_supplement_needs_review.json"
    sym_patch_path = root / "src/knowledge/symptom_harvest" / "out" / "sym_merged" / "symptom_table_patch.json"
    sym_rank = {"high": 2, "medium": 1}

    def _sentence_count(r: dict) -> int:
        evidence = r.get("evidence")
        if isinstance(evidence, list) and evidence:
            return len(evidence)
        try:
            return int(r.get("n_sentences") or 0)
        except (TypeError, ValueError):
            return 0

    def _read_symptom_rows(path: Path,
                           exclude_evidence_fail: bool = False,
                           unknown_out=None) -> tuple[dict, int, list, int]:
        """返回 (species -> {confidence,n}, mapped, unmatched, raw_rows)。

        exclude_evidence_fail=True 用于主候选：显式 evidence_ok=false 的行不计入
        （原始 patch 没有该字段，因此 fallback 行为不变）。
        unknown_out 收集「症状字段整体为字面 unknown」的物种；仅主候选/策展表传入，
        待复核候选不算「源明确未表征」。
        """
        out: dict[str, dict] = {}
        mapped = 0
        unmatched: list[str] = []
        rows: list = []
        if not path.exists():
            return out, mapped, unmatched, 0
        rows = json.loads(path.read_text(encoding="utf-8"))
        for r in rows:
            raw_ictv = (r.get("ictv") or "").strip()
            sp = alias.get(norm_name(raw_ictv), "")
            if not sp and raw_ictv in base_names:
                sp = raw_ictv
            if not sp:
                raw_virus = (r.get("virus") or "").strip()
                sp = alias.get(norm_name(raw_virus), "")
                if not sp and raw_virus in base_names:
                    sp = raw_virus
            if not sp:
                label = raw_ictv or (r.get("virus") or "")
                if label:
                    unmatched.append(label)
                continue
            mapped += 1
            if exclude_evidence_fail and r.get("evidence_ok") is False:
                continue
            if all_explicitly_unknown(
                    (r.get("symptoms") or "") + ";" + (r.get("symptoms_std") or "")):
                if unknown_out is not None:
                    unknown_out.add(sp)
                continue
            conf = (r.get("confidence") or "").strip().lower()
            if conf not in sym_rank or not (r.get("symptoms") or "").strip():
                continue
            d = out.setdefault(sp, {"confidence": "", "n": 0})
            d["n"] += _sentence_count(r)
            if sym_rank[conf] > sym_rank.get(d["confidence"], 0):
                d["confidence"] = conf
        return out, mapped, unmatched, len(rows)

    if sym_main_path.exists():
        sym_candidate, sym_candidate_mapped, sym_candidate_unmatched, sym_candidate_rows = \
            _read_symptom_rows(sym_main_path, exclude_evidence_fail=True,
                               unknown_out=sym_unknown)
        symptom_source = "data/site/symptom_supplement.json"
    else:
        # 回退：原始抓取补丁（A2 质检文件尚未生成时）
        sym_candidate, sym_candidate_mapped, sym_candidate_unmatched, sym_candidate_rows = \
            _read_symptom_rows(sym_patch_path, exclude_evidence_fail=True,
                               unknown_out=sym_unknown)
        symptom_source = ("src/knowledge/symptom_harvest/out/sym_merged/symptom_table_patch.json"
                          " (fallback)")
    sym_review, sym_review_mapped, sym_review_unmatched, sym_review_rows = \
        _read_symptom_rows(sym_review_path)
    log(f"[symptom_candidate] source={symptom_source} rows={sym_candidate_rows} "
        f"mapped={sym_candidate_mapped} candidate_species={len(sym_candidate)} "
        f"unmatched={len(sym_candidate_unmatched)}", logfh)
    log(f"[symptom_review] rows={sym_review_rows} mapped={sym_review_mapped} "
        f"review_species={len(sym_review)} "
        f"unmatched={len(sym_review_unmatched)}", logfh)

    # ---- 13. assemble rows ----------------------------------------------
    rows_out = []
    for sp, d in species.items():
        f = full.get(sp, {})
        hc = hosts_curated.get(sp, {})
        pr = primers.get(sp, {"n": 0, "types": Counter()})
        ve = vectors.get(sp, {})
        st = structures.get(sp, {})
        li = literature.get(sp, {"pmids": set()})
        dpv = dpv_meta.get(sp, {})
        fam, gen = family_genus.get(sp, ("", ""))

        # ---- 宿主/介体口径（新增列；不参与任何 has_*/gap_* 判定）----
        host_pool = set(f.get("hosts", set()))
        if int(hc.get("num_hosts", 0)):
            for h in split_multi(hc.get("hosts", "")):
                if h:
                    host_pool.add(h)
        h_domain, host_counts = host_domain_of(host_pool)
        if sp in vmr_host_species or sp.strip().lower() in vmr_alias:
            host_source = "ictv"
        elif int(len(f.get("hosts", set()))) > 0:
            host_source = "ncbi"
        else:
            host_source = "other"
        if h_domain == "unknown" and KNOWN_ANIMAL_VIRUS_RE.search(sp):
            # 宿主字段缺失的已知动物病毒（Heartland 等）也要单独统计
            h_domain = "animal"
        v_domain = vector_domain_of(ve.get("vector_categories", set()))
        v_resolution = vector_resolution(ve.get("vector_names", set()))
        plant_scope = 1 if h_domain in ("plant", "mixed") else 0
        if norm_name(sp) in nonplant_names:
            # Curated exclusion overrides host metadata (psyllid/aphid/mycovirus
            # submissions often carry the plant feeding host in Host).
            plant_scope = 0

        # 介体口径：库内条目 + 是否有真实介体分类单元（vectors/relationships）。
        # 旧 has_vector 只表示「合并库里有条目」，placeholder 也算 1；
        # 新 vector_status/has_vector_taxon 把空占位单独拆出来。
        if not ve:
            vstat = "absent"
        elif ve.get("n_entries_with_taxon"):
            vstat = "vector_taxon"
        else:
            vstat = "placeholder"
        has_vector_taxon = 1 if vstat == "vector_taxon" else 0

        # 结构口径：类病毒/卫星病毒没有蛋白结构可比，gap 不应计入。
        fam_label = (fam or dpv.get("family", "") or "").strip()
        structure_applicable = 0 if fam_label.lower() in NON_STRUCTURE_FAMILIES else 1

        sc = sym_candidate.get(sp, {})
        symptom_candidate = 1 if sc else 0
        scr = sym_review.get(sp, {})
        symptom_candidate_needs_review = 1 if scr else 0

        n_full = int(f.get("n_full", 0))
        n_complete = int(f.get("n_complete", 0))
        n_partial = int(f.get("n_partial", 0))
        n_refseq = int(f.get("n_refseq", 0))
        n_unknown_seg = int(f.get("n_unknown_segment", 0))
        hosts_meta = f.get("hosts", set())
        countries = f.get("countries", set())
        years = f.get("years", [])
        n_hosts_meta = len(hosts_meta)
        n_hosts_cur = int(hc.get("num_hosts", 0))
        n_countries = len(countries)
        year_min = min(years) if years else ""
        year_max = max(years) if years else ""
        n_papers = len(li.get("pmids", set()))
        n_papers_vector = int(li.get("n_vector", 0))
        n_papers_resistance = int(li.get("n_resistance", 0))
        n_papers_control = int(li.get("n_control", 0))
        n_papers_host = int(li.get("n_host", 0))
        n_primers = int(pr.get("n", 0))
        n_struct_prot = int(st.get("n_proteins", 0))
        n_photos = max(int(d.get("in_photo_db") or 0) and 1 or 0,
                       int(photos_count.get(sp, 0)))
        has_photo = bool(n_photos) or bool(d.get("in_photo_db"))
        has_symptom = bool(d.get("in_symptom_db")) or bool(symptom_count.get(sp))

        # ---- 缺失语义 v3（追加列；不参与 missing_dims / priority_score）----
        # 宿主：curated 记录 > 非植物（animal）已表征 > GenBank 元数据 > 源明确未表征 > 我们没收录。
        host_meta_known = sum(1 for h in hosts_meta if not explicitly_unknown(h))
        host_meta_explicit_unknown = bool(hosts_meta) and host_meta_known == 0
        host_explicit_unknown = (bool(hc.get("explicit_unknown"))
                                 or host_meta_explicit_unknown)
        if n_hosts_cur > 0:
            host_absence, host_conf, host_scope = "", "established", "species"
        elif h_domain == "animal":
            # 已表征为非植物宿主：absence 留空，不硬算植物宿主缺口。
            host_absence, host_conf = "", "established"
            host_scope = "species" if (n_hosts_cur > 0 or host_meta_known > 0) else "unknown"
        elif host_meta_known > 0:
            host_absence, host_conf, host_scope = "", "probable", "species"
        elif host_explicit_unknown:
            host_absence, host_conf, host_scope = "not_characterised", "unknown", "species"
        else:
            host_absence, host_conf, host_scope = "not_curated", "unknown", "unknown"

        # 介体：真实分类单元 > 仅文献证据 > 源明确未表征 > 占位/缺失（我们没收录）。
        vec_names = ve.get("vector_names", set())
        vector_unknown_only = (bool(vec_names) and not ve.get("n_rel")
                               and all(explicitly_unknown(n) for n in vec_names))
        if vstat == "vector_taxon" and not vector_unknown_only:
            vector_absence, vector_conf, vector_scope = "", "established", "species"
        elif n_papers_vector > 0:
            vector_absence, vector_conf, vector_scope = "", "probable", "species"
        elif vector_unknown_only:
            vector_absence, vector_conf, vector_scope = "not_characterised", "unknown", "species"
        else:
            vector_absence, vector_conf, vector_scope = "not_curated", "unknown", "unknown"

        # 症状：主候选 high/medium > 策展文本 > 待复核候选 > 源明确未表征 > 我们没收录。
        if symptom_candidate:
            if (sc.get("confidence") or "").lower() == "high":
                symptom_absence, symptom_conf, symptom_scope = "", "established", "species"
            else:
                symptom_absence, symptom_conf, symptom_scope = "", "probable", "species"
        elif has_symptom:
            symptom_absence, symptom_conf, symptom_scope = "", "probable", "species"
        elif symptom_candidate_needs_review:
            symptom_absence, symptom_conf, symptom_scope = "", "contested", "species"
        elif sp in sym_unknown:
            symptom_absence, symptom_conf, symptom_scope = "not_characterised", "unknown", "species"
        else:
            symptom_absence, symptom_conf, symptom_scope = "not_curated", "unknown", "unknown"

        # 结构：类病毒/卫星病毒生物学上不适用 > 有结构记录 > 我们没收录。
        if structure_applicable == 0:
            structure_absence, structure_conf, structure_scope = "not_applicable", "unknown", "family"
        elif n_struct_prot > 0:
            structure_absence, structure_conf, structure_scope = "", "established", "species"
        else:
            structure_absence, structure_conf, structure_scope = "not_curated", "unknown", "unknown"

        gap_seq = 1 if n_full == 0 else 0
        gap_host = 1 if (n_hosts_meta == 0 and n_hosts_cur == 0) else 0
        gap_vector = 1 if not ve else 0
        gap_primer = 1 if n_primers == 0 else 0
        gap_structure = 1 if n_struct_prot == 0 else 0
        gap_photo = 1 if not has_photo else 0
        gap_dpv = 1 if not dpv else 0
        gap_literature = 1 if n_papers == 0 else 0
        gap_geo = 1 if n_countries == 0 else 0
        gap_meta = 1 if (f.get("missing_host", 0) + f.get("missing_geo", 0) + f.get("missing_date", 0)) > max(1, n_full // 2) else 0
        # Published as a gap_counts key (the integrity spec expects it).
        gap_symptom = 1 if not has_symptom else 0
        # 新口径缺口（不参与 missing_dims / priority_score，保持旧排序稳定）
        gap_vector_taxon = 1 if has_vector_taxon == 0 else 0
        gap_structure_applicable = 1 if (gap_structure and structure_applicable) else 0

        # ---- 双指数（追加列；不参与 missing_dims / priority_score）----
        # missing_dims 把六个低覆盖维度放进同一个篮子求和，实测已退化成「这个物种有没有
        # 被策展过」：缺 4 维的 1,607 个物种里 1,422 个缺的是同一组
        # {photo, dpv, literature, vector}，gap_dpv 在那批里的出现率是 100%。
        # 两个指数各 4 项，把「生物学完整性」和「策展密度」分开，两侧都可读，
        # 且不改变 missing_dims 的旧口径。
        core_completeness = sum([
            1 if n_full > 0 else 0,                      # 有全量序列
            1 if n_complete > 0 else 0,                  # 有完整基因组
            1 if (n_hosts_meta > 0 or n_hosts_cur > 0) else 0,   # 有宿主
            1 if (n_struct_prot > 0 or structure_applicable == 0) else 0,  # 有结构或不适用
        ])
        curation_density = sum([
            1 if dpv else 0,                             # DPV 手册条目
            1 if has_photo else 0,                       # 照片
            1 if n_papers > 0 else 0,                    # 本地文献 tracker
            1 if has_vector_taxon else 0,                # 真实介体分类单元
        ])

        missing_dims = sum([gap_host, gap_vector, gap_primer, gap_structure,
                            gap_photo, gap_dpv, gap_literature, gap_geo])
        importance = (3 * math.log1p(n_full) + 4 * math.log1p(d["ref_records"])
                      + 2 * math.log1p(n_papers) + 1 * math.log1p(n_primers) + 1)
        priority = importance * (1 + missing_dims)

        rows_out.append({
            "ictv_name": sp,
            "family": fam,
            "genus": gen,
            "taxids": ";".join(sorted(d["taxids"])),
            "ncbi_names": ";".join(sorted(d["ncbi_names"])),
            "ncbi_names_raw": ";".join(sorted(d.get("ncbi_names_raw") or [])),
            "ref_records": d["ref_records"],
            "ref_complete": d["ref_complete"],
            "n_full": n_full,
            "n_complete": n_complete,
            "n_partial": n_partial,
            "n_refseq": n_refseq,
            "n_unknown_segment": n_unknown_seg,
            "n_full_taxids": len(f.get("taxids", set())),
            "n_hosts_metadata": n_hosts_meta,
            "n_hosts_curated": n_hosts_cur,
            "n_countries": n_countries,
            "year_min": year_min,
            "year_max": year_max,
            "missing_host": f.get("missing_host", 0),
            "missing_geo": f.get("missing_geo", 0),
            "missing_date": f.get("missing_date", 0),
            "has_vector": 1 if ve else 0,
            "n_vector_rel": ve.get("n_rel", 0),
            "n_vector_hosts": ve.get("n_hosts", 0),
            "vector_sources": ";".join(sorted(ve.get("sources", set()))),
            "primers_count": n_primers,
            "crosswalk_primers": d["crosswalk_primers"],
            "primer_types": ";".join(f"{k}:{v}" for k, v in pr.get("types", Counter()).most_common()),
            "structure_proteins": n_struct_prot,
            "structure_sources": ";".join(f"{k}:{v}" for k, v in st.get("sources", Counter()).most_common()),
            "photos_count": n_photos,
            "has_photo": 1 if has_photo else 0,
            "has_symptom": 1 if has_symptom else 0,
            "has_dpv": 1 if dpv else 0,
            "dpv_file": dpv.get("file", ""),
            "dpv_family": dpv.get("family", ""),
            "n_papers": n_papers,
            "n_papers_vector": n_papers_vector,
            "n_papers_resistance": n_papers_resistance,
            "n_papers_control": n_papers_control,
            "n_papers_host": n_papers_host,
            "n_epmc": epmc.get(sp, {}).get("hits", 0),
            "has_epmc": 1 if epmc.get(sp, {}).get("hits", 0) > 0 else 0,
            "epmc_top_pmid": epmc.get(sp, {}).get("pmid", ""),
            "epmc_top_doi": epmc.get(sp, {}).get("doi", ""),
            "epmc_top_title": epmc.get(sp, {}).get("title", ""),
            "epmc_top_year": epmc.get(sp, {}).get("year", ""),
            "in_pamirdb": 1 if sp in in_pamir else 0,
            "gap_seq": gap_seq,
            "gap_host": gap_host,
            "gap_vector": gap_vector,
            "gap_primer": gap_primer,
            "gap_structure": gap_structure,
            "gap_photo": gap_photo,
            "gap_dpv": gap_dpv,
            "gap_literature": gap_literature,
            "gap_geo": gap_geo,
            "gap_meta": gap_meta,
            "gap_symptom": gap_symptom,
            "missing_dims": missing_dims,
            "priority_score": round(priority, 3),
            # 新增口径列（追加在末尾，既有列位置与判定式不变）
            "host_domain": h_domain,
            "host_source": host_source,
            "vector_domain": v_domain,
            "plant_scope": plant_scope,
            "host_plant_recs": host_counts["plant"],
            "host_animal_recs": host_counts["animal"],
            # 20261118 口径修正：介体 / 结构 / 症状候选（追加列，旧列不动）
            "vector_status": vstat,
            "has_vector_taxon": has_vector_taxon,
            "gap_vector_taxon": gap_vector_taxon,
            "structure_applicable": structure_applicable,
            "gap_structure_applicable": gap_structure_applicable,
            "symptom_candidate": symptom_candidate,
            "symptom_candidate_confidence": sc.get("confidence", ""),
            "symptom_candidate_n": int(sc.get("n", 0)),
            "symptom_candidate_needs_review": symptom_candidate_needs_review,
            "symptom_candidate_needs_review_n": int(scr.get("n", 0)),
            # 20261122 缺失语义 v3：宿主/介体/症状/结构各 3 列（追加在末尾）
            "host_absence": host_absence,
            "host_confidence": host_conf,
            "host_scope": host_scope,
            "vector_absence": vector_absence,
            "vector_confidence": vector_conf,
            "vector_scope": vector_scope,
            "symptom_absence": symptom_absence,
            "symptom_confidence": symptom_conf,
            "symptom_scope": symptom_scope,
            "structure_absence": structure_absence,
            "structure_confidence": structure_conf,
            "structure_scope": structure_scope,
            # 20261211 追加：介体记录的分辨率诊断（不改任何旧列）
            # species=有双名；family=只有科/属级分类单元；unspecified=源明写未细化；
            # none=无记录。仅作诊断，是否把 unspecified 算作覆盖需单独裁定。
            "vector_resolution": v_resolution,
            "core_completeness": core_completeness,
            "curation_density": curation_density,
            # 20261211 追加：ICTV 命名状态（official / pending）
            "ictv_status": ictv_status(sp),
        })

    # ---- 14. write matrix ------------------------------------------------
    matrix_path = out_dir / "coverage_matrix.tsv"
    cols = list(rows_out[0].keys())
    matrix_tmp = tmp_sibling(matrix_path)
    with open(matrix_tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t")
        w.writeheader()
        w.writerows(rows_out)
    os.replace(matrix_tmp, matrix_path)
    log(f"[write] {matrix_path} ({len(rows_out)} rows)", logfh)

    # ---- 15. summary -----------------------------------------------------
    n = len(rows_out)
    def count(col, pred=lambda v: bool(v)):
        return sum(1 for r in rows_out if pred(r[col]))

    def dist(col, buckets):
        out = Counter()
        for r in rows_out:
            v = r[col]
            for label, lo, hi in buckets:
                if lo <= v <= hi:
                    out[label] += 1
                    break
        return dict(out)

    summary = {
        "generated_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "species_total": n,
        "has_ref_sequence": count("ref_records"),
        "has_full_sequence": count("n_full"),
        "has_complete_genome": count("n_complete"),
        "has_host_metadata": count("n_hosts_metadata"),
        "has_host_curated": count("n_hosts_curated"),
        "has_any_host": sum(1 for r in rows_out if r["n_hosts_metadata"] or r["n_hosts_curated"]),
        "has_vector": count("has_vector"),
        "has_primer": count("primers_count"),
        "has_structure": count("structure_proteins"),
        "has_photo": count("has_photo"),
        "has_symptom": count("has_symptom"),
        "has_dpv": count("has_dpv"),
        "has_literature": count("n_papers"),
        "has_epmc": count("has_epmc"),
        "epmc_with_hits": count("n_epmc"),
        "epmc_zero_hits": sum(1 for r in rows_out if r["n_epmc"] == 0),
        "in_pamirdb": count("in_pamirdb"),
        "full_sequence_buckets": dist("n_full", [
            ("0", 0, 0), ("1-2", 1, 2), ("3-10", 3, 10),
            ("11-50", 11, 50), ("51-200", 51, 200), ("200+", 201, 10**9),
        ]),
        "host_metadata_buckets": dist("n_hosts_metadata", [
            ("0", 0, 0), ("1", 1, 1), ("2-5", 2, 5), ("6-20", 6, 20), ("20+", 21, 10**9),
        ]),
        "missing_dims_distribution": dict(Counter(r["missing_dims"] for r in rows_out)),
        "gap_counts": {
            k: count(k) for k in [
                "gap_seq", "gap_host", "gap_vector", "gap_primer",
                "gap_structure", "gap_photo", "gap_dpv", "gap_literature",
                "gap_geo", "gap_meta", "gap_symptom",
            ]
        },
        # 修正口径的缺口计数：旧 gap_* 原样保留，缺口语义以 v2 为准。
        "gap_counts_v2": {
            "gap_vector_taxon": count("gap_vector_taxon"),
            "gap_structure_applicable": count("gap_structure_applicable"),
            # 症状缺口 = 没有策展症状、但有 A2 质检通过的主候选文本的物种数
            # （补全文案的优先队列，不是「完全没有症状数据」）。
            "gap_symptom_candidate": sum(
                1 for r in rows_out
                if r["has_symptom"] == 0 and r["symptom_candidate"] == 1),
            # 主候选与待复核候选都没有的物种数（无任何候选）。
            "no_symptom_candidate": sum(
                1 for r in rows_out
                if r["symptom_candidate"] == 0
                and r["symptom_candidate_needs_review"] == 0),
        },
        "vector_status_counts": dict(Counter(r["vector_status"] for r in rows_out)),
        "structure_applicable_species": count("structure_applicable"),
        "symptom_candidate_counts": {
            "candidate": count("symptom_candidate"),
            "by_confidence": dict(Counter(
                r["symptom_candidate_confidence"] for r in rows_out if r["symptom_candidate"])),
            "candidate_n_total": sum(int(r["symptom_candidate_n"]) for r in rows_out),
            "needs_review": count("symptom_candidate_needs_review"),
            "needs_review_n_total": sum(
                int(r["symptom_candidate_needs_review_n"]) for r in rows_out),
            "source": symptom_source,
        },
        "semantics": {
            "version": "20261118",
            "purpose": ("区分「数据库里有条目」和「条目里真的有数据」；旧列保留原义，"
                        "新列用于缺口统计，二者不可混用。"),
            "legacy_columns": {
                "has_vector": "1 = 病毒-介体合并库(name 映射后)有该物种条目，含空占位；原义不变。",
                "gap_vector": "1 = 合并库中没有该物种条目；原义不变（= vector_status=absent）。",
                "has_symptom": "1 = data/site/symptom_table.json 有策展条目或 crosswalk 标记；原义不变。",
                "gap_structure": "1 = 没有任何蛋白结构记录；原义不变（含类病毒/卫星病毒）。",
            },
            "new_columns": {
                "vector_status": ("vector_taxon = vectors 或 relationships 至少一个非空；"
                                  "placeholder = 有合并库条目但两者都空；absent = 不在合并库。"),
                "has_vector_taxon": "1 = vector_status=vector_taxon。",
                "gap_vector_taxon": "1 = 没有真实介体分类单元（placeholder 或 absent）。",
                "structure_applicable": ("0 = Pospiviroidae / Avsunviroidae / "
                                         "Tolecusatellitidae / Alphasatellitidae（无蛋白结构可比）；"
                                         "其余 1。family 为空时回退 DPV 的 family。"),
                "gap_structure_applicable": "1 = gap_structure=1 且 structure_applicable=1。",
                "symptom_candidate": ("1 = A2 质检后的 data/site/symptom_supplement.json 中"
                                      "该物种至少一条 confidence=high/medium 且 symptoms 非空、"
                                      "evidence_ok=true 的记录。"),
                "symptom_candidate_confidence": "主候选记录的最高置信度(high/medium)；空=无主候选。",
                "symptom_candidate_n": "主候选记录 n_sentences 之和（有 evidence 数组时按数组长度）。",
                "symptom_candidate_needs_review": ("1 = data/site/symptom_supplement_needs_review.json"
                                                   " 中该物种有 medium、evidence_ok=false 的待复核候选。"),
                "symptom_candidate_needs_review_n": "待复核候选记录的 n_sentences 之和。",
            },
            "count_interpretation": {
                "vector": "对外报介体缺口请用 has_vector_taxon / gap_vector_taxon；has_vector 会低估缺口。",
                "structure": "对外报结构缺口请用 gap_structure_applicable。",
                "symptom": ("has_symptom 是策展覆盖，symptom_candidate 是 A2 已质检候选，"
                            "symptom_candidate_needs_review 是待复核候选；三者来源不同，不可相加。"),
            },
            "symptom_sources": {
                "primary": "data/site/symptom_supplement.json（A2 质检通过；1,125 行，evidence_ok 全 true）",
                "needs_review": "data/site/symptom_supplement_needs_review.json（2,341 行，medium 且 evidence_ok=false）",
                "fallback": "src/knowledge/symptom_harvest/out/sym_merged/symptom_table_patch.json（主候选缺失时使用）",
                "used": symptom_source,
            },
            "gap_counts_v2_definition": {
                "gap_vector_taxon": "vector_status != vector_taxon（placeholder 或 absent）。",
                "gap_structure_applicable": "gap_structure=1 且 structure_applicable=1。",
                "gap_symptom_candidate": "has_symptom=0 且 symptom_candidate=1（有质检通过的候选但无策展文案，补全文案的优先队列）。",
                "no_symptom_candidate": "symptom_candidate=0 且 symptom_candidate_needs_review=0（主候选与待复核候选都没有）。",
            },
            "scope": "新列不参与 missing_dims / priority_score，旧排序保持可比。",
        },
        "source_mapping": {
            "dpv_unmatched": len(dpv_unmatched),
            "host_unmatched": len(host_unmatched),
            "primer_unmatched": len(primer_unmatched),
            "vector_unmatched": len(vector_unmatched),
            "structure_unmatched": len(struct_unmatched),
            "literature_unmatched_names": len(lit_unmatched),
            "global_search_unmatched": len(gs_unmatched),
            "pamirdb_unmatched": len(pamir_unmatched),
            "full_unmatched_taxids": len(full_unmatched_taxids),
            "symptom_candidate_source": symptom_source,
            "symptom_candidate_rows": sym_candidate_rows,
            "symptom_candidate_mapped": sym_candidate_mapped,
            "symptom_candidate_unmatched": len(sym_candidate_unmatched),
            "symptom_review_rows": sym_review_rows,
            "symptom_review_mapped": sym_review_mapped,
            "symptom_review_unmatched": len(sym_review_unmatched),
            # 兼容旧键：现指向「主候选来源」的映射结果
            "symptom_patch_mapped": sym_candidate_mapped,
            "symptom_patch_unmatched": len(sym_candidate_unmatched),
        },
        # DPV 分母清账：421 个 markdown 里有属/科/群级描述，它们不是植物病毒种，
        # 不能当作「未映射的物种」计入缺口。对外报 DPV 覆盖率请用
        # mapped_species / species_level，而不是 has_dpv / files_total。
        "dpv_entries": {
            "files_total": dpv_species_level + len(dpv_taxon_level),
            "species_level": dpv_species_level,
            "taxon_level": len(dpv_taxon_level),
            "mapped_species": len(dpv_meta),
            "unmatched": len(dpv_unmatched),
            "coverage_denominator": dpv_species_level,
            "taxon_level_titles": sorted(dpv_taxon_level),
            "note": ("taxon_level 是 DPV 的属/科/群级描述（Bromovirus group、"
                     "Potyviridae family 等），无 Species 字段也不该映射到物种；"
                     "对外报覆盖率请用 mapped_species/species_level。"),
        },
        "vector_resolution_counts": value_counts(
            (r["vector_resolution"] for r in rows_out),
            ("none", "unspecified", "family", "species")),
        "vector_resolution_note": (
            "诊断列：species=有双名；family=只有科/属级分类单元（Aphididae 等）；"
            "unspecified=源明写未细化（Aphids (unspecified)）；none=无记录。"
            "现有 vector_scope 对 family/unspecified 两类仍记为 species，是否降级"
            "需单独裁定，本版不改旧列。"),
        "core_completeness_distribution": dist(
            "core_completeness", [(str(i), i, i) for i in range(5)]),
        "curation_density_distribution": dist(
            "curation_density", [(str(i), i, i) for i in range(5)]),
        "composite_indices_note": (
            "双指数均为 4 项计数（0-4），追加列，不参与 missing_dims / priority_score。"
            "core_completeness = 全量序列 + 完整基因组 + 宿主 + 结构（类病毒/卫星的"
            "structure_applicable=0 计为达成）；curation_density = DPV + 照片 + "
            "本地文献 + 真实介体分类单元。"
            "missing_dims 本身保持旧定义不变，两者可并行引用。"),
        # 缺口可修性分层：同一个 gap 数字背后是三种完全不同的东西。
        "gap_reparability": {
            "gap_seq": {"kind": "collectable", "note": "8 个，多为旧名/分类名，可直接修"},
            "gap_host": {
                "kind": "collectable",
                "note": "DPV Host Range 章节与 EPPO hosts 页可解析，需标来源不入 curated",
            },
            "gap_vector_taxon": {
                "kind": "mixed",
                "note": ("一部分是生物学事实（机械/种子传播本来就无介体），"
                         "一部分是我们没录；先分类再补，不能一律当缺口"),
            },
            "gap_primer": {"kind": "collectable", "note": "319 个"},
            "gap_structure_applicable": {
                "kind": "already_filtered",
                "note": "已剔除类病毒/卫星两个科，剩下的可用 AlphaFold/ESMFold 补",
            },
            "gap_photo": {
                "kind": "collectable_with_licence",
                "note": ("技术可抓，但能否入图库必须逐篇看许可"
                         "（CC-BY 可，Elsevier/Wiley 多数不可）"),
            },
            "gap_dpv": {
                "kind": "source_capped",
                "note": ("DPV 全球只出版数百条，属源上限，不应要求全覆盖；"
                         "真正可修的只是种级条目里未映射的那部分"),
            },
            "gap_literature": {
                "kind": "tracker_scoped",
                "note": ("只代表本地 AI 结构化 tracker 的收录，不等于学界没研究；"
                         "看 has_epmc / n_epmc 才反映真实文献存在"),
            },
            "gap_geo": {"kind": "collectable", "note": "613 个，可从序列元数据补"},
            "gap_meta": {
                "kind": "collectable",
                "note": "宿主/地理/日期至少一项缺失超过一半",
            },
            "gap_symptom": {
                "kind": "partly_candidate_covered",
                "note": "1,125 个已有质检通过候选待入文，其余连候选都没有",
            },
        },
        "alias_fallback": {
            "hits": len(alias_fallback_hits),
            "by_source": dict(Counter(h[0] for h in alias_fallback_hits)),
            "by_method": dict(Counter(h[3] for h in alias_fallback_hits)),
            "note": ("非逐字命中数：原名查不到时才走「·」拆分与到离株/地名后缀。"
                     "逐条明细在 alias_fallback_hits.tsv，可逐条核对是否映射到错误物种。"),
        },
        # 缩写撞车：一个缩写被多个物种声明，alias 是先写先得。
        # 已知实例：BYDV -> Crinivirus flavibetae（Bean yellow disorder virus），
        # 而通行读法是 Barley yellow dwarf virus。只报告不自动修：
        # 哪个物种应该拥有这个缩写是策展决定，不是工程决定。
        "alias_acronym_conflicts": {
            "count": len(nm_abbr_conflicts),
            "examples": dict(sorted(nm_abbr_conflicts.items())[:20]),
            "note": ("source: data/site/name_mapping.tsv 的 Abbreviation 列。"
                     "影响：若外部源直接写这个缩写（而不是全名），会先到先得地"
                     "映射到其中一个物种；回退层已禁止把全名削成缩写，"
                     "但逐字命中的缩写本身仍按 alias 首得者取胜。"),
        },
    }

    # ---- 14b. ICTV 分层覆盖率 ------------------------------------------
    # 对外报「ICTV 物种覆盖率」应当用 official 层（2,215）作分母，而不是全部 5,072。
    # pending 层是 NCBI 里已有序列但 ICTV 尚未收录的病毒——它们不能删（真实存在），
    # 但混进 ICTV 物种统计会把覆盖率生生拉低一半。
    LAYER_COLS = [
        ("has_ref_sequence", lambda r: r["ref_records"]),
        ("has_full_sequence", lambda r: r["n_full"]),
        ("has_complete_genome", lambda r: r["n_complete"]),
        ("has_any_host", lambda r: r["n_hosts_metadata"] or r["n_hosts_curated"]),
        ("has_vector_taxon", lambda r: r["has_vector_taxon"]),
        ("has_primer", lambda r: r["primers_count"]),
        ("has_structure", lambda r: r["structure_proteins"]),
        ("has_photo", lambda r: r["has_photo"]),
        ("has_symptom", lambda r: r["has_symptom"]),
        ("has_dpv", lambda r: r["has_dpv"]),
        ("has_literature", lambda r: r["n_papers"]),
        ("has_epmc", lambda r: r["has_epmc"]),
    ]

    def _layer_block(status):
        sub = [r for r in rows_out if r["ictv_status"] == status]
        n = len(sub)
        blk = {}
        for col, pred in LAYER_COLS:
            k = sum(1 for r in sub if pred(r))
            blk[col] = {"count": k, "total": n,
                        "pct": round(100 * k / n, 2) if n else 0.0}
        return blk

    summary["layer_metrics"] = {
        "official_species": sum(1 for r in rows_out if r["ictv_status"] == "official"),
        "pending_records": sum(1 for r in rows_out if r["ictv_status"] == "pending"),
        "official": _layer_block("official"),
        "pending": _layer_block("pending"),
        "definition": (
            "official = ICTV 有正式双名（严格双名 + 缩写双名如 Cucumovirus CMV）；"
            "pending = ICTV 尚未收录（属级 sp. / 分离株码 / 描述性名）。"
            "对外报 ICTV 物种覆盖率请用 official 作分母。"
            "这是基于名称格式的近似判定，不是 ICTV 官方状态。"),
    }

    # ---- 15a. missing semantics v3 (append-only columns, no legacy impact) ----
    absence_kind_counts = {
        dim: value_counts((r[dim + "_absence"] for r in rows_out), ABSENCE_ORDER)
        for dim in ABSENCE_DIMS
    }
    confidence_counts = {
        dim: value_counts((r[dim + "_confidence"] for r in rows_out), CONFIDENCE_ORDER)
        for dim in ABSENCE_DIMS
    }
    scope_counts = {
        dim: value_counts((r[dim + "_scope"] for r in rows_out), SCOPE_ORDER)
        for dim in ABSENCE_DIMS
    }

    def _dim_semantics(dim, decision_order, absent_def, conf_def, scope_def,
                       legacy_relation):
        return {
            "columns": [dim + "_absence", dim + "_confidence", dim + "_scope"],
            "definitions": {
                "absence": absent_def,
                "confidence": conf_def,
                "scope": scope_def,
            },
            "decision_order": decision_order,
            "conservative_default": "not_curated + unknown + unknown",
            "legacy_relation": legacy_relation,
        }

    summary["absence_kind_counts"] = absence_kind_counts
    summary["confidence_counts"] = confidence_counts
    summary["scope_counts"] = scope_counts
    summary["semantics_v3"] = {
        "version": "20261122",
        "purpose": ("把三件事分开：我们库里没收录（not_curated）、源数据明确未表征"
                    "（not_characterised）、生物学上不适用（not_applicable）；"
                    "并用 confidence/scope 标注结论强度与适用范围。"),
        "columns": {
            "naming": "<dimension>_absence / <dimension>_confidence / <dimension>_scope",
            "dimensions": list(ABSENCE_DIMS),
            "total_new_columns": 12,
            "append_only": True,
        },
        "values": {
            "absence_kind": {
                "": "该维度有数据，absence 不适用。",
                "not_curated": "本库没有记录（我们的缺口，不代表学界没有结论）。默认值，最保守。",
                "not_characterised": ("源数据明确写 unknown / unresolved / not determined / "
                                     "not known / not reported / 未确定 / 未知 / 未报道 / 未报告；"
                                     "自由文本、推断、字段缺失都不算。"),
                "not_applicable": ("生物学上不适用；本期仅用于 structure 的 "
                                   "Pospiviroidae / Avsunviroidae / "
                                   "Tolecusatellitidae / Alphasatellitidae。"),
            },
            "confidence": {
                "established": "物种级策展或直接记录（curated host / vector_taxon / symptom high / protein structure）。",
                "probable": "只有 GenBank 元数据、仅文献介体证据、symptom medium 或仅有策展症状文本。",
                "contested": "只有待复核候选（symptom_candidate_needs_review=1）或源间冲突。",
                "unknown": "无数据，或只有字面 unknown。",
            },
            "scope": {
                "species": "有该物种直接记录。",
                "genus": "属级转移/属内其他种；现有字段不能可靠判读，本期未产生。",
                "family": "科级判定（当前仅 structure 的 not_applicable）。",
                "unknown": "无法判断。",
            },
        },
        "dimensions": {
            "host": _dim_semantics(
                "host",
                [
                    "n_hosts_curated > 0 -> absence='' / confidence=established / scope=species",
                    ("host_domain=animal 且无植物宿主 -> absence='' / confidence=established / "
                     "scope=species（有宿主记录）或 unknown（仅按已知动物病毒名单判定）；"
                     "不硬算植物宿主缺口"),
                    ("n_hosts_metadata > 0 且不是字面 unknown -> absence='' / "
                     "confidence=probable / scope=species（GenBank 元数据）"),
                    ("源字段整体为 unknown/unresolved/not determined/未确定/未知/未报道 -> "
                     "absence=not_characterised / confidence=unknown / scope=species"),
                    "其余 -> absence=not_curated / confidence=unknown / scope=unknown",
                ],
                "absence='' = 有宿主记录；not_curated = 本库无宿主记录；not_characterised 仅在源宿主字段整体为字面 unknown 时使用。",
                "curated > animal 已表征 > GenBank metadata > unknown；animal 特例不产生植物宿主缺口。",
                "当前宿主记录均为物种级；无法判读属级转移，故不产生 genus。",
                "旧列 n_hosts_curated / n_hosts_metadata / has_any_host / gap_host / host_domain 原义不变。",
            ),
            "vector": _dim_semantics(
                "vector",
                [
                    "vector_status=vector_taxon 且 vector 名称不是字面 unknown -> absence='' / confidence=established / scope=species",
                    "n_papers_vector > 0 -> absence='' / confidence=probable / scope=species（literature-only）",
                    "vector 名称整体为字面 unknown -> absence=not_characterised / confidence=unknown / scope=species",
                    "vector_status=placeholder / absent -> absence=not_curated / confidence=unknown / scope=unknown",
                ],
                "absence='' = 有真实介体分类单元或仅文献证据；placeholder 不算覆盖，not_curated = 本库没有可用介体记录。",
                "vector_taxon > literature-only > unknown；本期没有 genus/family 级介体汇总。",
                "介体关系按物种记录，scope 为 species；无数据时 unknown。",
                "旧列 has_vector / gap_vector / vector_status / has_vector_taxon / gap_vector_taxon 原义不变。",
            ),
            "symptom": _dim_semantics(
                "symptom",
                [
                    "symptom_candidate=1 且 confidence=high -> absence='' / confidence=established / scope=species",
                    "symptom_candidate=1 且 confidence=medium -> absence='' / confidence=probable / scope=species",
                    "has_symptom=1 且无主候选 -> absence='' / confidence=probable / scope=species",
                    "symptom_candidate_needs_review=1 且无主候选/策展 -> absence='' / confidence=contested / scope=species",
                    "源字段整体为 unknown/unresolved/not determined/未确定/未知/未报道 -> absence=not_characterised / confidence=unknown / scope=species",
                    "其余 -> absence=not_curated / confidence=unknown / scope=unknown",
                ],
                "absence='' = 有主候选、策展症状或待复核候选；not_curated = 三类都没有；contested 只用于「只有待复核候选」。",
                "A2 主候选 high > medium > 策展文本 > 待复核候选 > unknown。",
                "症状记录均按物种；无数据时 unknown。",
                "旧列 has_symptom / symptom_candidate / symptom_candidate_confidence / symptom_candidate_needs_review 原义不变。",
            ),
            "structure": _dim_semantics(
                "structure",
                [
                    "family（为空时回退 DPV family）属于 NON_STRUCTURE_FAMILIES -> absence=not_applicable / confidence=unknown / scope=family",
                    "structure_proteins > 0 -> absence='' / confidence=established / scope=species",
                    "其余 -> absence=not_curated / confidence=unknown / scope=unknown",
                ],
                "absence='' = 有蛋白结构记录；not_applicable = 类病毒/卫星病毒没有蛋白结构可比；not_curated = 适用但本库无结构记录。",
                "not_applicable 优先于 structure_proteins（即使索引里有少量蛋白记录）；否则有记录即 established。",
                "物种级结构索引 -> species；不适用判定来自科 -> family。",
                "旧列 structure_proteins / gap_structure / structure_applicable / gap_structure_applicable 原义不变。",
            ),
        },
        "precedence": [
            "1. 生物学不适用（structure 的 NON_STRUCTURE_FAMILIES）优先于数据判定。",
            "2. 物种级直接记录优先；只有元数据/文献/中置信候选时降为 probable。",
            "3. not_characterised 只在结构化源字段整体为字面 unknown/unresolved/not determined/未知/未确定/未报道时使用；不从自由文本猜测。",
            "4. 其余无数据一律 not_curated + unknown + scope=unknown（最保守默认）。",
        ],
        "scope_note": ("not_curated 是我们的缺口（库里没收录，不代表学界没有结论）；"
                       "not_characterised 是源明确未表征（unknown/unresolved/not determined/"
                       "未确定/未知/未报道）；not_applicable 是生物学上不适用。"
                       "空字符串表示该维度有数据，absence 不适用。"),
        "count_note": ("absence_kind_counts / confidence_counts / scope_counts 按原始取值计数；"
                       "absence_kind_counts 的空字符串键 '' 表示该维度有数据。"
                       "每个维度的计数之和 = species_total。"),
        "relationship_to_legacy": ("12 个新列追加在 coverage_matrix.tsv 末尾；旧列顺序与判定式不变，"
                                   "新列不参与 missing_dims / priority_score，也不改变 gap_priority.tsv 排序。"),
    }

    # ---- 15b. plant-scope coverage (口径标注，不改上面的判定式) ----
    metric_cols = ["has_ref_sequence", "has_full_sequence", "has_complete_genome",
                   "has_any_host", "has_vector", "has_primer", "has_structure",
                   "has_photo", "has_symptom", "has_dpv", "has_literature",
                   "has_epmc", "in_pamirdb"]
    metric_row_pred = {
        "has_ref_sequence": lambda r: r["ref_records"],
        "has_full_sequence": lambda r: r["n_full"],
        "has_complete_genome": lambda r: r["n_complete"],
        "has_any_host": lambda r: r["n_hosts_metadata"] or r["n_hosts_curated"],
        "has_vector": lambda r: r["has_vector"],
        "has_primer": lambda r: r["primers_count"],
        "has_structure": lambda r: r["structure_proteins"],
        "has_photo": lambda r: r["has_photo"],
        "has_symptom": lambda r: r["has_symptom"],
        "has_dpv": lambda r: r["has_dpv"],
        "has_literature": lambda r: r["n_papers"],
        "has_epmc": lambda r: r["has_epmc"],
        "in_pamirdb": lambda r: r["in_pamirdb"],
    }
    plant_rows = [r for r in rows_out if r.get("plant_scope")]
    animal_rows = [r for r in rows_out if r.get("host_domain") == "animal"]
    # 已知动物病毒但宿主混排植物记录（如 SFTSV）：属于混合口径，单独列出来
    mixed_animal_rows = [r for r in rows_out
                         if r.get("host_domain") == "mixed"
                         and KNOWN_ANIMAL_VIRUS_RE.search(r["ictv_name"] or "")]
    flagged = {r["ictv_name"] for r in animal_rows} | {
        r["ictv_name"] for r in mixed_animal_rows}
    non_plant_plant_rows = [r for r in plant_rows if r["ictv_name"] not in flagged]
    summary["host_source_counts"] = dict(Counter(r["host_source"] for r in rows_out))
    summary["domain_scope"] = {
        "definition": ("host_domain=plant/animal/mixed/microbe/unknown 由 NCBI Host 字段"
                       "多数判定；vector_domain=arthropod/nematode/fungus/plant/none/"
                       "unknown 由 vector_categories 推导；plant_scope=1 表示 host_domain "
                       "in (plant,mixed)。三者均为新增口径列，不参与 has_*/gap_* 判定。"),
        "host_domain_counts": dict(Counter(r.get("host_domain") for r in rows_out)),
        "vector_domain_counts": dict(Counter(r.get("vector_domain") for r in rows_out)),
        "plant_scope_species": len(plant_rows),
        "non_plant_species": len(rows_out) - len(plant_rows),
        "animal_virus_species": [r["ictv_name"] for r in animal_rows],
        "mixed_animal_virus_species": [r["ictv_name"] for r in mixed_animal_rows],
        "known_animal_virus_total": len(flagged),
        "plant_scope_species_excl_animal": len(non_plant_plant_rows),
        "plant_scope_metrics": {
            k: sum(1 for r in plant_rows if metric_row_pred[k](r))
            for k in metric_cols
        },
        "plant_scope_metrics_excl_animal": {
            k: sum(1 for r in non_plant_plant_rows if metric_row_pred[k](r))
            for k in metric_cols
        },
    }
    summary_path = out_dir / "coverage_summary.json"
    summary_tmp = tmp_sibling(summary_path)
    summary_tmp.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(summary_tmp, summary_path)

    # ---- 16. gap priority ------------------------------------------------
    ranked = sorted(rows_out, key=lambda r: r["priority_score"], reverse=True)
    priority_cols = [
        "ictv_name", "family", "genus", "n_full", "n_complete", "ref_records",
        "n_hosts_metadata", "n_hosts_curated", "has_vector", "primers_count",
        "structure_proteins", "photos_count", "has_dpv", "n_papers",
        "n_epmc", "has_epmc",
        "missing_dims", "priority_score",
        "gap_host", "gap_vector", "gap_primer", "gap_structure",
        "gap_photo", "gap_dpv", "gap_literature", "gap_geo", "gap_meta",
        "vector_status", "gap_vector_taxon", "structure_applicable",
        "gap_structure_applicable", "symptom_candidate",
    ]
    gap_tmp = tmp_sibling(out_dir / "gap_priority.tsv")
    with open(gap_tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=priority_cols, delimiter="\t",
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(ranked[:300])
    os.replace(gap_tmp, out_dir / "gap_priority.tsv")
    log(f"[write] gap_priority.tsv (top 300)", logfh)

    # ---- 17. unmatched sources ------------------------------------------
    # 每个来源内部先按名称聚合成 (name -> 出现次数) 再写，避免同一个名字重复几十行。
    # 旧版直接写原始列表：primers 里 "Liverwort associated bunyavirus 4" 占 39 行，
    # 看起来像 39 个不同缺口，实际是一个名字的 39 条引物记录；
    # 且各来源硬截 [:300]，vector 实际 1,787 个未匹配名却只导出 300 行。
    unmatched_tmp = tmp_sibling(out_dir / "unmatched_sources.tsv")

    def _counter_of(names):
        c = Counter()
        for nm in names:
            c[(nm or "").strip()] += 1
        return c

    export_sets = [
        ("literature", lit_unmatched),
        ("dpv", _counter_of(dpv_unmatched)),
        ("host_range", _counter_of(host_unmatched)),
        ("primers", _counter_of(primer_unmatched)),
        ("vector", _counter_of(vector_unmatched)),
        ("structures", _counter_of(struct_unmatched)),
        ("global_search", _counter_of(gs_unmatched)),
        ("pamirdb", _counter_of(pamir_unmatched)),
        ("full_taxid", full_unmatched_taxids),
    ]
    with open(unmatched_tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["source", "name", "count"])
        for src, counter in export_sets:
            for name, c in counter.most_common():
                w.writerow([src, name, c])
    os.replace(unmatched_tmp, out_dir / "unmatched_sources.tsv")

    # 非逐字命中的逐条留痕：每一行都可以人工核对是否映射到了错误物种。
    fb_tmp = tmp_sibling(out_dir / "alias_fallback_hits.tsv")
    with open(fb_tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["source", "raw_name", "matched_variant", "how", "resolved_species"])
        for src, raw, variant, how in alias_fallback_hits:
            w.writerow([src, raw, variant, how, alias.get(norm_name(variant), "")])
    os.replace(fb_tmp, out_dir / "alias_fallback_hits.tsv")
    log(f"[fallback] non-verbatim resolutions={len(alias_fallback_hits)}", logfh)

    # ---- 18. console summary --------------------------------------------
    log("", logfh)
    log("=== coverage summary ===", logfh)
    for k in ["species_total", "has_ref_sequence", "has_full_sequence",
              "has_complete_genome", "has_any_host", "has_vector", "has_primer",
              "has_structure", "has_photo", "has_symptom", "has_dpv",
              "has_literature", "in_pamirdb"]:
        log(f"{k:24s} {summary[k]}", logfh)
    log(f"{'full_sequence_buckets':24s} {summary['full_sequence_buckets']}", logfh)
    log(f"{'missing_dims_distribution':24s} {summary['missing_dims_distribution']}", logfh)
    log(f"{'gap_counts':24s} {summary['gap_counts']}", logfh)
    log(f"{'gap_counts_v2':24s} {summary['gap_counts_v2']}", logfh)
    log(f"{'vector_status':24s} {summary['vector_status_counts']}", logfh)
    log(f"{'symptom_candidates':24s} {summary['symptom_candidate_counts']}", logfh)
    log(f"{'structure_applicable':24s} {summary['structure_applicable_species']}", logfh)
    log(f"{'absence_kind_counts':24s} {summary['absence_kind_counts']}", logfh)
    log(f"{'confidence_counts':24s} {summary['confidence_counts']}", logfh)
    log(f"{'scope_counts':24s} {summary['scope_counts']}", logfh)
    log(f"{'source_mapping':24s} {summary['source_mapping']}", logfh)
    ds = summary["domain_scope"]
    log("", logfh)
    log(f"=== 植物口径 coverage (plant_scope=1, n={ds['plant_scope_species']}/{n}) ===",
        logfh)
    for k in metric_cols:
        log(f"{k:24s} {ds['plant_scope_metrics'][k]:4d} / {summary[k]:4d}", logfh)
    log(f"{'host_domain':24s} {ds['host_domain_counts']}", logfh)
    log(f"{'vector_domain':24s} {ds['vector_domain_counts']}", logfh)
    log(f"{'non_plant_species':24s} {ds['non_plant_species']}", logfh)
    animal_preview = ", ".join(ds["animal_virus_species"][:10])
    log(f"{'animal_virus_species':24s} {len(ds['animal_virus_species'])}"
        f"{('  e.g. ' + animal_preview) if animal_preview else ''}", logfh)
    mixed_preview = ", ".join(ds["mixed_animal_virus_species"][:6])
    log(f"{'mixed_animal_species':24s} {len(ds['mixed_animal_virus_species'])}"
        f"{('  e.g. ' + mixed_preview) if mixed_preview else ''}", logfh)
    log(f"{'known_animal_virus_total':24s} {ds['known_animal_virus_total']}"
        f"  (去掉这些后的植物口径 {ds['plant_scope_species_excl_animal']} 种)", logfh)
    log("  植物口径 coverage（去掉已知动物病毒）:", logfh)
    for k in metric_cols:
        p_no = ds["plant_scope_metrics_excl_animal"][k]
        log(f"{k:24s} {p_no:4d} / {ds['plant_scope_metrics'][k]:4d}", logfh)
    log("", logfh)
    log("", logfh)
    log("Top 20 priority gaps:", logfh)
    for r in ranked[:20]:
        log(f"  {r['priority_score']:8.2f}  {r['ictv_name'][:48]:48s} "
            f"full={r['n_full']:5d} host={r['n_hosts_metadata']:3d} "
            f"vec={r['has_vector']}({r['vector_status']}) "
            f"pri={r['primers_count']:3d} "
            f"str={r['structure_proteins']:3d} dpv={r['has_dpv']} "
            f"lit={r['n_papers']:3d} miss={r['missing_dims']}", logfh)

    logfh.close()
    os.replace(tmp_sibling(out_dir / "audit.log"), out_dir / "audit.log")
    print(f"\nDone. Outputs in {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
