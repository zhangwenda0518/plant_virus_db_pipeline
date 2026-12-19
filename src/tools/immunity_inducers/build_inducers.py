#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the immunity-inducer layer (src/tools/immunity_inducers).

Source
------
``D:/桌面/免疫诱导剂/病毒类免疫诱导剂整理.xlsx`` (Sheet1, 7 columns, 99 data rows).

The source is a hand-curated literature table: one row is one paper/report,
not one measurement.  Names carry zero-width characters and decorations, the
same inducer repeats across rows, the virus column mixes species names,
Chinese names and abbreviations, and the "使用方式"/"效果" columns mix doses,
application methods, symptom descriptions and efficacy percentages.

What this script does
---------------------
1. Cleans cells (zero-width chars, decorations, newlines).
2. Resolves inducer names against an explicit entity table (50 entities) and
   normalises the type to a fixed vocabulary.
3. Normalises virus names with an explicit table (including the
   "巨细胞病毒 -> Cucumber mosaic virus (CMV)" mistranslation and viroid
   corrections), crops, application methods, doses, efficacy percentages and
   mechanism tags.
4. Merges rows by (inducer entity, canonical virus); crops/methods/doses/
   efficacies/mechanisms become arrays, source Excel rows are retained.
5. Links to the platform compound layer (data/site/compound_index.json +
   NAME_ALIASES in src/tools/chemistry/enrich_pubchem.py) by normalised exact name.
6. Enriches *unlinked* small-molecule/polysaccharide inducers through the
   PubChem PUG-REST name endpoint (<= 4 req/s, cached).
7. Writes data/site/inducer_index.json, a copy under this module, and
   data/inducer_review.tsv.

Honesty contract
----------------
* No inducer, virus, crop or mechanism is invented.  Unresolved names are kept
  verbatim and flagged ``needs_review``.
* ``efficacy_pct`` values are percentages *quoted from literature sentences*
  in the source table, not measured/validated in this pipeline.
* Compound links are exact (case-folded) name/alias matches only; no fuzzy
  matching and no manual backfilling to force a link.
* PubChem records for polymers may be representative fragments; this is
  recorded in ``pubchem.note`` and the README.

Usage
-----
    python src/tools/immunity_inducers/build_inducers.py
    python src/tools/immunity_inducers/build_inducers.py --offline
    python src/tools/immunity_inducers/build_inducers.py --refresh-pubchem
"""

from __future__ import annotations

import argparse
import ast
import csv
import datetime as _dt
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

import openpyxl
import requests

# The build prints Chinese/Unicode text; Windows consoles default to GBK.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent.parent

DEFAULT_SRC = Path(r"D:\桌面\免疫诱导剂\病毒类免疫诱导剂整理.xlsx")
OUT_DOCS = REPO_ROOT / "data" / "site" / "inducer_index.json"
OUT_COPY = HERE / "data" / "inducer_index.json"
OUT_TSV = HERE / "data" / "inducer_review.tsv"
CACHE_PATH = HERE / "data" / "pubchem_cache.json"

COMPOUND_INDEX = REPO_ROOT / "data" / "site" / "compound_index.json"
ENRICH_PY = REPO_ROOT / "src/tools/chemistry" / "enrich_pubchem.py"

EXPECTED_HEADER = [
    "免疫诱导剂类型",
    "免疫诱导剂",
    "作物",
    "病毒病种类",
    "使用方式",
    "效果",
    "机制",
]

# ---------------------------------------------------------------------------
# text cleaning
# ---------------------------------------------------------------------------

_ZW = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)
_DECOR = re.compile(r"[※*＊#☆★]+")
_WS = re.compile(r"[ \t\u00a0\u3000]+")
_NL = re.compile(r"\s*\n\s*")


def clean_text(value) -> str:
    """Remove zero-width chars / decorations and flatten whitespace."""
    if value is None:
        return ""
    s = str(value).translate(_ZW)
    s = _DECOR.sub(" ", s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = _NL.sub(" ", s)
    s = _WS.sub(" ", s)
    return s.strip(" \t\n-—–;；,，")


def route_key(s: str) -> str:
    """Case-folded key used to route an inducer name to an entity."""
    s = clean_text(s).replace("重要文章", " ")
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s.casefold()


_PUNCT_FOR_COMPACT = re.compile(r"[\s\-–—·•,，、;；:：()（）\[\]【】]+")


def compact_key(s: str) -> str:
    return _PUNCT_FOR_COMPACT.sub("", route_key(s))


def vkey(s: str) -> str:
    """Aggressive key for virus/crop names (case, spaces, punctuation removed)."""
    s = unicodedata.normalize("NFKC", clean_text(s)).casefold()
    return re.sub(r"[\s\-–—·•,，、;；:：()（）\[\]【】.。]+", "", s)


def cname_norm(s: str) -> str:
    """Case-folded exact-match key for the compound layer."""
    s = unicodedata.normalize("NFKC", s or "").casefold()
    s = re.sub(r"\s+", " ", s).strip()
    return s.strip(" \t.,;:()[]{}'\"")


# ---------------------------------------------------------------------------
# vocabulary
# ---------------------------------------------------------------------------

TYPE_VOCAB = [
    ("saccharide", "糖类"),
    ("fatty_acid", "不饱和脂肪酸类"),
    ("protein_elicitor", "蛋白类"),
    ("hormone", "激素类"),
    ("microbe", "微生物类"),
    ("secondary_metabolite", "次生代谢产物"),
    ("other", "其他"),
]
SOURCE_TYPE_MAP = {label: code for code, label in TYPE_VOCAB}
TYPE_ORDER = {code: i for i, (code, _) in enumerate(TYPE_VOCAB)}

MECH_VOCAB = [
    ("SA_signaling", "SA 信号", "salicylic acid signaling"),
    ("JA_signaling", "JA 信号", "jasmonic acid signaling"),
    ("ET_signaling", "ET 信号", "ethylene signaling"),
    ("ROS_H2O2", "ROS/H2O2", "reactive oxygen species / hydrogen peroxide"),
    ("NO", "NO", "nitric oxide"),
    ("PR_genes", "PR 基因", "pathogenesis-related genes"),
    ("defense_enzymes", "防御酶", "SOD/CAT/POD/PAL/PPO and related enzymes"),
    ("callose_deposition", "胼胝质沉积", "callose deposition"),
    ("stomatal_closure", "气孔关闭", "stomatal closure"),
    ("HR", "HR", "hypersensitive response"),
    ("RNA_silencing", "RNA 沉默", "RNA silencing"),
    ("direct_virion_inactivation", "直接灭活病毒粒体", "direct virion inactivation"),
    ("other", "其他", "other / untagged mechanism"),
]
MECH_ORDER = {code: i for i, (code, _, _) in enumerate(MECH_VOCAB)}

APPLICATION_VOCAB = [
    ("foliar_spray", "叶面喷施/喷洒"),
    ("root_drench", "灌根/根部施用"),
    ("seed_soaking", "浸种/种子处理"),
    ("transgenic", "转基因"),
    ("genetic_manipulation", "基因操作(VIGS/过表达/沉默)"),
    ("medium_amendment", "培养基添加"),
    ("injection", "注射"),
    ("infiltration", "浸润/渗透"),
    ("soil_application", "土壤施用"),
    ("virion_inactivation", "钝化/灭活处理"),
    ("inoculum_mixing", "与接种物混合"),
    ("protective_pretreatment", "接种前保护性处理"),
    ("curative_posttreatment", "接种后治疗性处理"),
    ("combined_treatment", "联合/复配使用"),
    ("culture_filtrate", "培养滤液"),
    ("cell_suspension", "菌悬液"),
    ("protein_extract", "蛋白提取物"),
    ("root_colonization", "根系定植"),
    ("microbial_strain", "菌株处理"),
    ("field_trial", "田间试验"),
    ("exogenous_application", "外源施加"),
    ("purification", "分离纯化"),
    ("unspecified", "未明确"),
    ("other", "其他/未归类"),
]
APPLICATION_ORDER = {code: i for i, (code, _) in enumerate(APPLICATION_VOCAB)}

# ---------------------------------------------------------------------------
# inducer entity table
# ---------------------------------------------------------------------------


def ent(
    key,
    name_zh,
    name_latin,
    type_code,
    source_type,
    synonyms,
    match,
    pubchem_query=(),
    review_reasons=(),
    type_note=None,
    chemistry_note=None,
    compound_match_names=None,
):
    return {
        "key": key,
        "name_zh": name_zh,
        "name_latin": name_latin,
        "type": type_code,
        "source_type": source_type,
        "synonyms": list(dict.fromkeys(synonyms)),
        "match": list(dict.fromkeys(match)),
        "pubchem_query": list(pubchem_query),
        "review_reasons": list(review_reasons),
        "type_note": type_note,
        "chemistry_note": chemistry_note,
        "compound_match_names": (
            list(compound_match_names) if compound_match_names is not None else None
        ),
    }


SAC = "糖类"
FAT = "不饱和脂肪酸类"
PRO = "蛋白类"
HOR = "激素类"
MIC = "微生物类"
SEC = "次生代谢产物"
OTH = "其他"

ENTITY_SPECS = [
    # ---- saccharides -----------------------------------------------------
    ent(
        "discarded_tobacco_polysaccharide",
        "废弃烟叶多糖",
        "discarded tobacco leaf polysaccharide",
        "saccharide",
        SAC,
        ["DTP", "废弃烟叶多糖（DTP）", "discarded tobacco leaf polysaccharide"],
        ["废弃烟叶多糖（DTP）"],
        # "DTP" alone is too ambiguous for the compound index.
        compound_match_names=["discarded tobacco leaf polysaccharide", "废弃烟叶多糖"],
    ),
    ent(
        "chitin",
        "几丁质",
        "chitin",
        "saccharide",
        SAC,
        ["chitin", "几丁质", "甲壳素"],
        ["几丁质"],
        pubchem_query=["chitin"],
    ),
    ent(
        "chitooligosaccharide",
        "壳寡糖",
        "chitooligosaccharide",
        "saccharide",
        SAC,
        ["COS", "chito-oligosaccharides", "chitooligosaccharide", "壳寡糖（COS）"],
        ["壳寡糖（COS）", "壳寡糖 Chito-oligosaccharides"],
        pubchem_query=["chitooligosaccharide", "chito-oligosaccharide"],
        # "COS" in the compound index is carbonyl sulfide (CID 10039), not
        # chitooligosaccharide; never use the abbreviation for linking.
        compound_match_names=["chitooligosaccharide", "chito-oligosaccharides", "壳寡糖"],
    ),
    ent(
        "chitosan_caffeic_acid",
        "壳聚糖-咖啡酸",
        "chitosan-caffeic acid",
        "saccharide",
        SAC,
        ["ChCA", "chitosan-caffeic acid", "壳聚糖-咖啡酸（ChCA）"],
        ["壳聚糖-咖啡酸（ChCA）"],
        pubchem_query=["chitosan-caffeic acid"],
    ),
    ent(
        "ganoderma_polysaccharide",
        "灵芝多糖",
        "Ganoderma lucidum polysaccharide",
        "saccharide",
        SAC,
        ["GLP1", "Ganoderma lucidum polysaccharide", "灵芝多糖（GLP1）"],
        ["灵芝多糖（GLP1）"],
        pubchem_query=["Ganoderma lucidum polysaccharide"],
    ),
    ent(
        "sulfated_lentinan",
        "硫酸化香菇多糖",
        "sulfated lentinan",
        "saccharide",
        SAC,
        ["sLNT", "sulfated lentinan", "硫酸化香菇多糖（sLNT）"],
        ["硫酸化香菇多糖（sLNT）"],
        pubchem_query=["sulfated lentinan"],
    ),
    ent(
        "laminarin",
        "海带多糖",
        "laminarin",
        "saccharide",
        SAC,
        ["laminarin", "海带多糖"],
        ["海带多糖 Laminarin"],
        pubchem_query=["laminarin"],
    ),
    ent(
        "trehalose",
        "海藻糖",
        "trehalose",
        "saccharide",
        SAC,
        ["trehalose", "海藻糖"],
        ["海藻糖 Trehalose"],
        pubchem_query=["trehalose"],
    ),
    ent(
        "carrageenan",
        "卡拉胶",
        "carrageenan",
        "saccharide",
        SAC,
        ["carrageenan", "carrageenans", "卡拉胶"],
        ["卡拉胶 Carrageenans"],
        pubchem_query=["carrageenan"],
    ),
    ent(
        "sulfated_fucan_oligosaccharides",
        "硫酸化岩藻聚糖寡糖",
        "sulfated fucan oligosaccharides",
        "saccharide",
        SAC,
        ["SFOS", "sulfated fucan oligosaccharides", "硫酸化岩藻聚糖寡糖"],
        ["硫酸化岩藻聚糖寡糖 Sulfated fucan oligosaccharides"],
        pubchem_query=["sulfated fucan oligosaccharides", "sulfated fucan oligosaccharide"],
    ),
    ent(
        "curdlan",
        "凝胶多糖",
        "curdlan",
        "saccharide",
        SAC,
        ["curdlan", "凝胶多糖"],
        ["凝胶多糖 Curdlan"],
        pubchem_query=["curdlan"],
    ),
    ent(
        "chitosan",
        "壳聚糖",
        "chitosan",
        "saccharide",
        SAC,
        ["chitosan", "CHT", "壳聚糖", "壳聚糖 Chitosan"],
        ["壳聚糖", "壳聚糖 Chitosan"],
    ),
    # ---- fatty acid ------------------------------------------------------
    ent(
        "oleic_acid",
        "油酸",
        "oleic acid",
        "fatty_acid",
        FAT,
        ["oleic acid (18:1)", "18:1", "oleic acid", "油酸（18:1）"],
        ["Oleic Acid (18:1) 油酸（18:1）"],
    ),
    # ---- protein elicitors ----------------------------------------------
    ent(
        "hrip1",
        "Hrip1蛋白",
        "Hrip1",
        "protein_elicitor",
        PRO,
        ["Hrip1", "Hrip1 protein", "Hrip1蛋白", "Hrip1（PAMP）"],
        ["Hrip1（PAMP）", "Hrip1蛋白", "Hrip1蛋白 重要文章"],
    ),
    ent(
        "hpa1",
        "Hpa1蛋白",
        "Hpa1",
        "protein_elicitor",
        PRO,
        ["Hpa1", "Hpa1 protein"],
        ["Hpa1"],
    ),
    ent(
        "hpaxm",
        "HpaXm蛋白",
        "HpaXm",
        "protein_elicitor",
        PRO,
        ["HpaXm"],
        ["HpaXm"],
    ),
    ent(
        "gp1",
        "糖蛋白GP-1",
        "glycoprotein GP-1",
        "protein_elicitor",
        PRO,
        ["GP-1", "Gp-1", "GP1pro", "蛋白激发子GP1pro", "糖蛋白GP-1"],
        ["糖蛋白GP-1", "Gp-1", "蛋白激发子GP1pro"],
    ),
    ent(
        "transgenic_popw",
        "转popW基因",
        "transgenic popW expression",
        "protein_elicitor",
        PRO,
        ["transgenic popW", "popW transgene", "转popW基因"],
        ["转popW基因"],
        type_note="转 popW 基因的转基因植株，不是外源蛋白制剂",
    ),
    ent(
        "peat1",
        "PeaT1蛋白",
        "PeaT1",
        "protein_elicitor",
        PRO,
        ["PeaT1", "PeaT1 protein"],
        ["PeaT1"],
    ),
    ent(
        "pevd1",
        "PevD1蛋白",
        "PevD1",
        "protein_elicitor",
        PRO,
        ["PevD1", "PevD1 protein"],
        ["PevD1"],
    ),
    ent(
        "popw",
        "PopW蛋白",
        "PopW",
        "protein_elicitor",
        PRO,
        ["PopW", "PopW protein"],
        ["PopW"],
    ),
    # ---- hormones / synthetic SAR activators ----------------------------
    ent(
        "brassinosteroids",
        "油菜素内酯",
        "brassinosteroids",
        "hormone",
        HOR,
        ["brassinosteroids", "brassinosteroid", "BR", "油菜素内酯"],
        ["Brassinosteroids 油菜素内酯"],
    ),
    ent(
        "bth",
        "苯并噻二唑",
        "acibenzolar-S-methyl",
        "hormone",
        HOR,
        [
            "BTH",
            "benzothiadiazole",
            "acibenzolar-S-methyl",
            "benzo(1,2,3)thiadiazole-7-carbothioic acid S-methyl ester",
            "苯并噻二唑",
            "苯并噻二唑（BTH）",
        ],
        ["苯并噻二唑（BTH）"],
        type_note="BTH 为合成 SAR 激活剂/水杨酸功能类似物，非天然植物激素",
    ),
    ent(
        "thiamine",
        "硫胺素",
        "thiamine",
        "other",
        OTH,
        ["thiamine", "vitamin B1", "维生素B1", "硫胺素（维生素B1）"],
        ["硫胺素（维生素B1）"],
    ),
    # ---- microbes --------------------------------------------------------
    ent(
        "bacillus_velezensis_hn2",
        "贝莱斯芽孢杆菌HN-2",
        "Bacillus velezensis HN-2",
        "microbe",
        MIC,
        ["Bacillus velezensis HN-2", "贝莱斯芽孢杆菌HN-2"],
        ["贝莱斯芽孢杆菌HN-2"],
    ),
    ent(
        "paenibacillus_polymyxa_szym",
        "多粘类芽孢杆菌SZYM",
        "Paenibacillus polymyxa SZYM",
        "microbe",
        MIC,
        ["Paenibacillus polymyxa SZYM", "多粘类芽孢杆菌SZYM"],
        ["多粘类芽孢杆菌SZYM"],
    ),
    ent(
        "trichoderma_harzianum",
        "哈茨木霉",
        "Trichoderma harzianum",
        "microbe",
        MIC,
        ["Trichoderma harzianum", "哈茨木霉"],
        ["哈茨木霉"],
    ),
    ent(
        "bacillus_amyloliquefaciens",
        "解淀粉芽孢杆菌",
        "Bacillus amyloliquefaciens",
        "microbe",
        MIC,
        ["Bacillus amyloliquefaciens", "解淀粉芽孢杆菌"],
        ["解淀粉芽孢杆菌"],
    ),
    ent(
        "piriformospora_indica",
        "印度梨形孢菌",
        "Piriformospora indica",
        "microbe",
        MIC,
        ["Piriformospora indica", "Serendipita indica", "印度梨形孢菌"],
        ["印度梨形孢菌"],
    ),
    # ---- secondary metabolites / other chemicals ------------------------
    ent(
        "hydroxy_amaranthol",
        "7-羟基苋菜酚",
        None,
        "secondary_metabolite",
        SEC,
        ["7-羟基苋菜酚"],
        ["7-羟基苋菜酚"],
        review_reasons=[
            "「7-羟基苋菜酚」无可靠英文名/结构，未做 PubChem 查询，名称保持原文"
        ],
    ),
    ent(
        "ailanthone",
        "臭椿酮",
        "ailanthone",
        "secondary_metabolite",
        SEC,
        ["ailanthone", "臭椿酮"],
        ["臭椿酮"],
    ),
    ent(
        "dufuling_unresolved",
        "毒福灵",
        None,
        "secondary_metabolite",
        SEC,
        ["毒福灵"],
        ["毒福灵"],
        review_reasons=[
            "「毒福灵」为未核实商品名/俗名；未与 dufulin（毒氟磷）等同，避免误挂"
        ],
    ),
    ent(
        "chlorine_dioxide",
        "二氧化氯",
        "chlorine dioxide",
        "other",
        SEC,
        ["ClO2", "chlorine dioxide", "二氧化氯（ClO2）"],
        ["二氧化氯（ClO2）"],
        type_note="源表类型为「次生代谢产物」，但 ClO2 为无机消毒剂，type 归一为 other",
    ),
    ent(
        "ningnanmycin",
        "宁南霉素",
        "ningnanmycin",
        "secondary_metabolite",
        SEC,
        ["ningnanmycin", "宁南霉素"],
        ["宁南霉素"],
    ),
    ent(
        "phytolacca_extract",
        "商陆粗提物",
        "Phytolacca crude extract",
        "other",
        SEC,
        ["Phytolacca crude extract", "Phytolacca extract", "商陆粗提物"],
        ["商陆粗提物"],
        type_note="植物粗提物，源表类型为「次生代谢产物」，type 归一为 other",
    ),
    ent(
        "rutaecarpine",
        "吴茱萸次碱",
        "rutaecarpine",
        "secondary_metabolite",
        SEC,
        ["rutaecarpine", "吴茱萸次碱"],
        ["吴茱萸次碱"],
    ),
    ent(
        "znc_unresolved",
        "ZNC",
        None,
        "secondary_metabolite",
        SEC,
        ["ZNC"],
        ["ZNC"],
        review_reasons=[
            "「ZNC」为文献中的化合物代号，上下文不足以确定化学身份，未做 PubChem 查询"
        ],
        # The compound-index "ZNC" record cannot be asserted to be the same
        # unresolved code, so no compound link is made.
        compound_match_names=[],
    ),
    ent(
        "berberine",
        "小檗碱",
        "berberine",
        "secondary_metabolite",
        SEC,
        ["Ber", "berberine", "小檗碱", "小檗碱（Ber）"],
        ["小檗碱（Ber）"],
    ),
    ent(
        "silicon",
        "硅",
        "silicon",
        "other",
        OTH,
        ["Si", "ESi", "silicon", "硅（ESi）"],
        ["硅（ESi）"],
        chemistry_note="源表写「硅（ESi）」；PubChem 记录为元素硅，实际处理形态可能为硅酸盐/纳米硅",
    ),
    ent(
        "choline_chloride",
        "氯化胆碱",
        "choline chloride",
        "other",
        OTH,
        ["choline chloride", "氯化胆碱（CCC）", "CCC"],
        ["氯化胆碱（CCC）"],
        pubchem_query=["choline chloride"],
        review_reasons=[
            "源表缩写 CCC 通常指 chlorocholine chloride（矮壮素），与中文名「氯化胆碱」不一致；按中文名归一为 choline chloride"
        ],
    ),
    ent(
        "magnesium_sulfate",
        "镁",
        "magnesium sulfate",
        "other",
        OTH,
        ["MgSO4", "magnesium sulfate", "镁（MgSO4）"],
        ["镁（MgSO4）"],
        pubchem_query=["magnesium sulfate"],
        chemistry_note="源表写「镁」，化学式按 MgSO4 归一为 magnesium sulfate",
    ),
    ent(
        "zno_nanoparticles",
        "纳米氧化锌",
        "zinc oxide nanoparticles",
        "other",
        OTH,
        ["ZnO NPs", "ZnO", "zinc oxide", "纳米氧化锌（ZnO NPs）"],
        ["纳米氧化锌（ZnO NPs）"],
        pubchem_query=["zinc oxide"],
        chemistry_note="源表为纳米氧化锌（ZnO NPs）；PubChem 记录为 bulk ZnO，不代表纳米制剂的尺寸/表面性质",
    ),
    ent(
        "azelaic_acid",
        "壬二酸",
        "azelaic acid",
        "other",
        OTH,
        ["AzA", "azelaic acid", "壬二酸", "壬二酸（AzA）"],
        ["壬二酸（AzA）", "壬二酸"],
        pubchem_query=["azelaic acid"],
    ),
    ent(
        "copper",
        "铜",
        "copper",
        "other",
        OTH,
        ["Cu", "copper", "铜（Cu）"],
        ["铜（Cu）"],
        chemistry_note="PubChem 记录为元素铜，实际处理形态可能为铜盐/纳米铜",
    ),
    ent(
        "vanisulfane_unresolved",
        "凡尼磺胺",
        None,
        "other",
        OTH,
        ["凡尼磺胺"],
        ["凡尼磺胺"],
        review_reasons=[
            "「凡尼磺胺」为未核实中文名；vanisulfane 仅为音近候选，未据此挂接"
        ],
    ),
    ent(
        "nitric_oxide",
        "一氧化氮",
        "nitric oxide",
        "other",
        OTH,
        ["NO", "nitric oxide", "一氧化氮（NO）"],
        ["一氧化氮（NO）"],
        chemistry_note="PubChem 记录为 NO 分子；实际处理可能为 NO 供体/外源气体",
    ),
    ent(
        "melatonin",
        "褪黑素",
        "melatonin",
        "other",
        OTH,
        ["melatonin", "MT", "N-acetyl-5-methoxytryptamine", "褪黑素"],
        ["褪黑素"],
    ),
    ent(
        "baba",
        "β-氨基丁酸",
        "β-aminobutyric acid",
        "other",
        OTH,
        ["BABA", "3-aminobutyric acid", "β-aminobutyric acid", "β-氨基丁酸"],
        ["β-氨基丁酸"],
    ),
    ent(
        "glutathione",
        "谷胱甘肽",
        "glutathione",
        "other",
        OTH,
        ["GSH", "glutathione", "谷胱甘肽（GSH）"],
        ["谷胱甘肽（GSH）"],
    ),
    ent(
        "zinc_gluconate",
        "葡萄糖酸锌",
        "zinc gluconate",
        "other",
        OTH,
        ["ZnGluc", "zinc gluconate", "葡萄糖酸锌（ZnGluc）"],
        ["葡萄糖酸锌（ZnGluc）"],
    ),
]


# Polysaccharide/oligosaccharide entities whose PubChem hit is a searchable
# fragment rather than the intact polymer.  Trehalose is a defined
# disaccharide and is deliberately not in this set.
POLYMER_KEYS = {
    "discarded_tobacco_polysaccharide",
    "chitin",
    "chitooligosaccharide",
    "chitosan_caffeic_acid",
    "ganoderma_polysaccharide",
    "sulfated_lentinan",
    "laminarin",
    "carrageenan",
    "sulfated_fucan_oligosaccharides",
    "curdlan",
    "chitosan",
}

# ---------------------------------------------------------------------------
# virus table
# ---------------------------------------------------------------------------


def vir(abbr, species, zh, kind="virus", aliases=(), canonical=None, note=None):
    return {
        "abbr": abbr,
        "species": species,
        "zh": zh,
        "kind": kind,
        "aliases": list(aliases),
        "canonical": canonical or (f"{species} ({abbr})" if abbr else species),
        "note": note,
    }


VIRUS_TABLE = [
    vir("TMV", "Tobacco mosaic virus", "烟草花叶病毒", aliases=["tobacco mosaic virus", "tmv", "烟草花叶病毒"]),
    vir(
        "CMV",
        "Cucumber mosaic virus",
        "黄瓜花叶病毒",
        aliases=["cucumber mosaic virus", "cmv", "黄瓜花叶病毒", "巨细胞病毒"],
        note="「巨细胞病毒」是 cucumber mosaic virus (CMV) 的误译，不是人巨细胞病毒（HCMV）",
    ),
    vir("PVY", "Potato virus Y", "马铃薯Y病毒", aliases=["potato virus y", "pvy", "马铃薯y病毒"]),
    vir("PVX", "Potato virus X", "马铃薯X病毒", aliases=["potato virus x", "pvx", "马铃薯x病毒", "土豆x病毒"]),
    vir("PVS", "Potato virus S", "马铃薯S病毒", aliases=["potato virus s", "pvs", "马铃薯s病毒"]),
    vir("TYLCV", "Tomato yellow leaf curl virus", "番茄黄化曲叶病毒", aliases=["tomato yellow leaf curl virus", "tylcv", "番茄黄化曲叶病毒"]),
    vir(
        "TCDVd",
        "Tomato chlorotic dwarf viroid",
        "番茄褪绿矮缩类病毒",
        kind="viroid",
        aliases=["tomato chlorotic dwarf viroid", "tcdvd", "番茄褪绿矮缩类病毒"],
        note="TCDVd 为类病毒（viroid），不是病毒",
    ),
    vir("AMV", "Alfalfa mosaic virus", "苜蓿花叶病毒", aliases=["alfalfa mosaic virus", "amv", "苜蓿花叶病毒", "苜蓿花叶病毒病毒"]),
    vir("TNV", "Tobacco necrosis virus", "烟草坏死病毒", aliases=["tobacco necrosis virus", "tnv", "烟草坏死病毒"]),
    vir("BGMV", "Bean golden mosaic virus", "菜豆金花叶病毒", aliases=["bean golden mosaic virus", "bgmv", "菜豆金花叶病毒"]),
    vir("PSV", "Peanut stunt virus", "花生矮化病毒", aliases=["peanut stunt virus", "psv", "花生矮化病毒"]),
    vir("BMMV", "Bean mild mosaic virus", "菜豆轻花叶病毒", aliases=["bean mild mosaic virus", "bmmv", "菜豆轻花叶病毒"]),
    vir(
        "PSTVd",
        "Potato spindle tuber viroid",
        "马铃薯纺锤块茎类病毒",
        kind="viroid",
        aliases=["potato spindle tuber viroid", "pstvd", "pstv", "马铃薯纺锤块茎类病毒"],
        note="源表缩写 PSTV 已校正为 PSTVd（Potato spindle tuber viroid）",
    ),
    vir("ToLCV", "Tomato leaf curl virus", "番茄卷叶病毒", aliases=["tomato leaf curl virus", "tolcv", "番茄卷叶病毒"]),
    vir("PMMoV", "Pepper mild mottle virus", "辣椒轻斑驳病毒", aliases=["pepper mild mottle virus", "pmmov", "辣椒轻斑驳病毒"]),
    vir("FMV", "Figwort mosaic virus", "玄参花叶病毒", aliases=["figwort mosaic virus", "fmv", "玄参花叶病毒"]),
    vir("CaMV", "Cauliflower mosaic virus", "花椰菜花叶病毒", aliases=["cauliflower mosaic virus", "camv", "花椰菜花叶病毒"]),
    vir("TuMV", "Turnip mosaic virus", "芜菁花叶病毒", aliases=["turnip mosaic virus", "tumv", "芜菁花叶病毒"]),
    vir("RaMV", "Radish mosaic virus", "萝卜花叶病毒", aliases=["radish mosaic virus", "ramv", "萝卜花叶病毒"]),
    vir("SqMV", "Squash mosaic virus", "南瓜花叶病毒", aliases=["squash mosaic virus", "sqmv", "南瓜花叶病毒"]),
    vir("PRSV", "Papaya ringspot virus", "木瓜环斑病毒", aliases=["papaya ringspot virus", "prsv", "木瓜环斑病毒"]),
    vir(
        "CEVd",
        "Citrus exocortis viroid",
        "柑橘裂皮类病毒",
        kind="viroid",
        aliases=[
            "citrus exocortis viroid",
            "cevd",
            "柑橘裂皮类病毒",
            "柑橘外皮短缩类病毒",
            "柑橘外皮坏死类病毒",
        ],
        note="CEVd 为类病毒（viroid），不是病毒；源表两种中文写法已归一",
    ),
    vir("PepGMV", "Pepper golden mosaic virus", "辣椒金色花叶病毒", aliases=["pepper golden mosaic virus", "pepgmv", "辣椒金色花叶病毒"]),
    vir("MCMV", "Maize chlorotic mottle virus", "玉米褪绿斑驳病毒", aliases=["maize chlorotic mottle virus", "mcmv", "玉米褪绿斑驳病毒"]),
    vir("ZYMV", "Zucchini yellow mosaic virus", "西葫芦黄花叶病毒", aliases=["zucchini yellow mosaic virus", "zymv", "西葫芦黄花叶病毒"]),
    vir("BCTIV", "Beet curly top Iran virus", "甜菜卷顶伊朗病毒", aliases=["beet curly top iran virus", "bctiv", "甜菜卷顶伊朗病毒"]),
    vir("TSWV", "Tomato spotted wilt virus", "番茄斑萎病毒", aliases=["tomato spotted wilt virus", "tswv", "番茄斑萎病毒"]),
    vir("BBrMV", "Banana bract mosaic virus", "香蕉苞片花叶病毒", aliases=["banana bract mosaic virus", "bbrmv", "香蕉苞片花叶病毒"]),
    vir("RSV", "Rice stripe virus", "水稻条纹病毒", aliases=["rice stripe virus", "rsv", "水稻条纹病毒"]),
    vir("ToBRFV", "Tomato brown rugose fruit virus", "番茄褐色皱纹果病毒", aliases=["tomato brown rugose fruit virus", "tobrfv", "番茄褐色皱纹果病毒"]),
    vir("SrMV", "Sorghum mosaic virus", "高粱花叶病毒", aliases=["sorghum mosaic virus", "srmv", "高粱花叶病毒"]),
    vir("PHYVV", "Pepper huasteco yellow vein virus", "辣椒黄脉病毒", aliases=["pepper huasteco yellow vein virus", "phyvv", "辣椒黄脉病毒"]),
    vir("ASGV", "Apple stem grooving virus", "苹果茎沟病毒", aliases=["apple stem grooving virus", "asgv", "苹果茎沟病毒"]),
    vir("CGMMV", "Cucumber green mottle mosaic virus", "黄瓜绿斑驳花叶病毒", aliases=["cucumber green mottle mosaic virus", "cgmmv", "黄瓜绿斑驳花叶病毒"]),
    vir("ToMV", "Tomato mosaic virus", "番茄花叶病毒", aliases=["tomato mosaic virus", "tomv", "番茄花叶病毒"]),
    vir(
        None,
        "Ralstonia solanacearum",
        "青枯病",
        kind="bacterium",
        aliases=["青枯病", "bacterial wilt", "ralstonia solanacearum"],
        canonical="Ralstonia solanacearum (bacterial wilt)",
        note="「青枯病」为细菌病害（Ralstonia solanacearum），非病毒；保留并标记",
    ),
]

VIRUS_NOTES = {
    "巨细胞病毒": "「巨细胞病毒」是 cucumber mosaic virus (CMV) 的误译，不是人巨细胞病毒（HCMV）",
    "pstv": "源表缩写 PSTV 已校正为 PSTVd（Potato spindle tuber viroid）",
    "马铃薯纺锤块茎类病毒": "源表缩写 PSTV 已校正为 PSTVd（Potato spindle tuber viroid）",
    "tcdvd": "TCDVd 为类病毒（viroid），不是病毒",
    "番茄褪绿矮缩类病毒": "TCDVd 为类病毒（viroid），不是病毒",
    "cevd": "CEVd 为类病毒（viroid），不是病毒；源表两种中文写法已归一",
    "柑橘外皮短缩类病毒": "CEVd 为类病毒（viroid），不是病毒；源表两种中文写法已归一",
    "柑橘外皮坏死类病毒": "CEVd 为类病毒（viroid），不是病毒；源表两种中文写法已归一",
    "青枯病": "「青枯病」为细菌病害（Ralstonia solanacearum），非病毒；保留并标记",
    "土豆x病毒": "「土豆X病毒」即 Potato virus X (PVX)",
    "苜蓿花叶病毒病毒": "源表重复「病毒」二字，已归一为 Alfalfa mosaic virus (AMV)",
}

NONVIRAL_TERMS = {
    "干旱": "drought stress, 非生物胁迫",
}

VIRUS_BY_KEY = {}
for _v in VIRUS_TABLE:
    keys = [vkey(_v["abbr"]), vkey(_v["species"]), vkey(_v["zh"])]
    keys += [vkey(a) for a in _v["aliases"]]
    for _k in keys:
        if not _k:
            continue
        prev = VIRUS_BY_KEY.get(_k)
        if prev is not None and prev["canonical"] != _v["canonical"]:
            raise RuntimeError(f"virus key collision: {_k!r} -> {prev['canonical']} / {_v['canonical']}")
        VIRUS_BY_KEY[_k] = _v

VIRUS_KIND_ORDER = {"virus": 0, "viroid": 1, "bacterium": 2, "unknown": 3}

# ---------------------------------------------------------------------------
# crop table
# ---------------------------------------------------------------------------

CROP_TABLE = [
    ("烟草", "Nicotiana tabacum", ["烟草"]),
    ("本氏烟", "Nicotiana benthamiana", ["本氏烟", "本生烟"]),
    ("粘质烟草", "Nicotiana glutinosa", ["粘质烟草"]),
    ("心叶烟", "Nicotiana glutinosa", ["心叶烟"]),
    ("番茄", "Solanum lycopersicum", ["番茄", "西红柿"]),
    ("辣椒", "Capsicum annuum", ["辣椒"]),
    ("马铃薯", "Solanum tuberosum", ["马铃薯", "土豆"]),
    ("拟南芥", "Arabidopsis thaliana", ["拟南芥"]),
    ("菜豆", "Phaseolus vulgaris", ["菜豆"]),
    ("豌豆", "Pisum sativum", ["豌豆"]),
    ("西番莲", "Passiflora edulis", ["西番莲", "西番莲属"]),
    ("番木瓜", "Carica papaya", ["番木瓜", "木瓜"]),
    ("藜麦", "Chenopodium quinoa", ["藜麦"]),
    ("曼陀罗", "Datura stramonium", ["曼陀罗"]),
    ("芸苔属（芜菁）", "Brassica rapa", ["芸苔属（芜菁）", "芸苔属", "芜菁"]),
    ("半夏", "Pinellia ternata", ["半夏"]),
    ("玉米", "Zea mays", ["玉米"]),
    ("南瓜", "Cucurbita spp.", ["南瓜"]),
    ("香蕉", "Musa spp.", ["香蕉"]),
    ("水稻", "Oryza sativa", ["水稻"]),
    ("苹果", "Malus domestica", ["苹果"]),
    ("茄子", "Solanum melongena", ["茄子"]),
    ("甘蔗", "Saccharum officinarum", ["甘蔗"]),
    ("黄瓜", "Cucumis sativus", ["黄瓜"]),
]

CROP_BY_KEY = {}
CROP_INFO = {}
for _zh, _latin, _aliases in CROP_TABLE:
    CROP_INFO[_zh] = {"zh": _zh, "latin": _latin}
    for _a in _aliases:
        CROP_BY_KEY[vkey(_a)] = _zh

# ---------------------------------------------------------------------------
# applications
# ---------------------------------------------------------------------------

APPLICATION_RULES = [
    ("transgenic", r"转基因"),
    ("genetic_manipulation", r"VIGS|基因沉默|过表达"),
    ("medium_amendment", r"培养基"),
    ("seed_soaking", r"浸种|种子浸泡|处理种子|种子"),
    ("root_colonization", r"根系定植"),
    ("root_drench", r"灌根|根部灌溉|根部浸泡|根部施加|根部"),
    ("soil_application", r"土壤施用|土壤处理"),
    ("foliar_spray", r"叶面喷施|叶面喷洒|叶面喷雾|喷洒|喷雾|喷施"),
    ("injection", r"注射"),
    ("infiltration", r"浸润|渗透"),
    ("virion_inactivation", r"钝化|灭活"),
    ("inoculum_mixing", r"与接种物混合"),
    ("protective_pretreatment", r"接种前|保护性处理"),
    ("curative_posttreatment", r"接种后|治疗性处理"),
    ("combined_treatment", r"联合使用|复配"),
    ("culture_filtrate", r"培养滤液"),
    ("cell_suspension", r"悬浮液"),
    ("protein_extract", r"总蛋白提取物|蛋白提取物"),
    ("microbial_strain", r"菌株"),
    ("field_trial", r"田间试验"),
    ("exogenous_application", r"外源补充|外源施加|外源"),
    ("purification", r"分离纯化"),
    ("unspecified", r"未明确"),
]

# ---------------------------------------------------------------------------
# mechanism rules
# ---------------------------------------------------------------------------

MECH_RULES = [
    ("SA_signaling", r"水杨酸|(?<![A-Za-z])SA(?![A-Za-z])|SAR|系统获得性抗性|NPR1"),
    ("JA_signaling", r"茉莉酸|(?<![A-Za-z])JA(?![A-Za-z])|LOX|AOS\d?|AOC\d?|JAZ\d?|MYC2|PDF1\.2"),
    ("ET_signaling", r"乙烯|(?<![A-Za-z])ET(?![A-Za-z])|ERF\d?|ACC(?![A-Za-z])"),
    ("ROS_H2O2", r"ROS|H2O2|H₂O₂|过氧化氢|活性氧|氧化爆发|超氧|O2·|O₂·|自由基"),
    ("NO", r"一氧化氮|(?<![A-Za-z])NO(?![A-Za-z])|NOA1|硝酸还原酶"),
    ("PR_genes", r"(?<![A-Za-z])PR-?\d+[A-Za-z]?|PR蛋白|PR基因|病程相关蛋白"),
    (
        "defense_enzymes",
        r"SOD|CAT|POD|PAL|PPO|APX|超氧化物歧化酶|过氧化氢酶|过氧化物酶|多酚氧化酶|"
        r"苯丙氨酸解氨酶|抗坏血酸过氧化物酶|抗氧化酶|防御酶",
    ),
    ("callose_deposition", r"胼胝质|callose"),
    ("stomatal_closure", r"气孔关闭|气孔开度(?:降低|下降)|气孔导度(?:降低|下降)"),
    ("HR", r"(?<![A-Za-z])HR(?![A-Za-z])|过敏反应|超敏反应|坏死细胞|细胞死亡|坏死斑"),
    ("RNA_silencing", r"RNA沉默|RNAi|VIGS|AGO2\w*|DCL\d?|siRNA|miRNA|基因沉默|RNA干扰"),
    ("direct_virion_inactivation", r"钝化|灭活|病毒粒子|病毒颗粒|颗粒碎裂|团聚|virion|病毒粒体"),
]
MECH_RULES = [(code, re.compile(pat)) for code, pat in MECH_RULES]

# ---------------------------------------------------------------------------
# dose / efficacy parsing
# ---------------------------------------------------------------------------

_NUM = r"\d+(?:\.\d+)?"
_SEP = r"(?:,|，|、|;|；|和|及|与|或|或者|至|~|～|-|–|—|and|or)"
_LIST_SEP = rf"(?:\s*{_SEP}\s*)+"
_NUMS = rf"{_NUM}(?:{_LIST_SEP}{_NUM})*"

UNIT_PATTERNS = [
    ("μg/mL", r"(?:μ|µ)g\s*(?:/|·|\s+)\s*m[lL](?:\s*[−-]\s*1)?"),
    ("mg/mL", r"mg\s*(?:/|·|\s+)\s*m[lL](?:\s*[−-]\s*1)?"),
    ("ng/mL", r"ng\s*(?:/|·|\s+)\s*m[lL](?:\s*[−-]\s*1)?"),
    ("mmol/L", r"mmol\s*(?:/|·|\s+)\s*[lL](?:\s*[−-]\s*1)?"),
    ("μmol/L", r"(?:μ|µ)mol\s*(?:/|·|\s+)\s*[lL](?:\s*[−-]\s*1)?"),
    ("mg/L", r"mg\s*(?:/|·|\s+)\s*[lL](?:\s*[−-]\s*1)?"),
    ("g/L", r"g\s*(?:/|·|\s+)\s*[lL](?:\s*[−-]\s*1)?"),
    ("mM", r"mM"),
    ("μM", r"(?:μ|µ)M"),
    ("nM", r"nM"),
    ("ppm", r"ppm"),
    ("%", r"[%％]"),
    ("g/桶", r"g\s*/\s*桶"),
    ("倍液", r"倍液"),
    ("μL", r"(?:μ|µ)l|微升"),
    ("mL", r"m[lL]|毫升"),
]
UNIT_ALT = "|".join(f"(?:{pat})" for _, pat in UNIT_PATTERNS)
# A range must be matched before a number list, otherwise "0.1% 至 0.001%"
# would be greedily read as one (descending) range across the percent signs.
_RANGE_PART = rf"(?P<a>{_NUM})\s*(?P<rsep>至|~|～|-|–|—)\s*(?P<b>{_NUM})"
_LIST_PART = rf"(?P<nums>{_NUMS})"
DOSE_RE = re.compile(
    rf"(?<![A-Za-z0-9])(?:(?:{_RANGE_PART})|(?:{_LIST_PART}))\s*(?P<unit>{UNIT_ALT})"
)
RECIPE_RE = re.compile(r"溶于|蒸馏水|醋酸|配制|母液|稀释|含\s*\d")
VOLUME_UNITS = {"mL", "μL"}
EFFECT_MARKER_RE = re.compile(
    r"CHT|P-CHT|溶液|悬浮|制剂|纳米|NPs?|mg|mL|μg|g/L|稀释|浓度", re.I
)


def normalize_units(s: str) -> str:
    s = s.replace("µ", "μ").replace("㎍", "μg").replace("㎎", "mg").replace("㎖", "mL")
    s = s.replace("⁻¹", "−1").replace("⁻", "−")
    s = re.sub(r"(?<=\d)\s*[（(]\s*([^（）()]{1,16}?)\s*[)）]", r" \1", s)
    return s


def fmt_num(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.6f}".rstrip("0").rstrip(".")


def canon_unit(unit_text: str) -> str:
    u = unit_text.strip()
    for name, pat in UNIT_PATTERNS:
        if re.fullmatch(pat, u):
            return name
    ul = u.replace(" ", "").lower()
    if "μmol" in ul:
        return "μmol/L"
    if "mmol" in ul:
        return "mmol/L"
    if "%" in ul or "％" in ul:
        return "%"
    if "桶" in ul:
        return "g/桶"
    if "倍液" in ul:
        return "倍液"
    if ("μ" in ul or "µ" in ul) and "l" in ul:
        return "μL"
    if "ml" in ul:
        return "mL"
    return ""


def clause_at(text: str, pos: int) -> str:
    seps = "，,。；;"
    left = max(text.rfind(ch, 0, pos) for ch in seps)
    rights = [text.find(ch, pos) for ch in seps]
    rights = [i for i in rights if i != -1]
    right = min(rights) if rights else len(text)
    return text[left + 1 : right]


def extract_doses(text: str, source: str) -> list[dict]:
    if not text:
        return []
    s = normalize_units(clean_text(text))
    out = []
    for m in DOSE_RE.finditer(s):
        unit = canon_unit(m.group("unit"))
        if not unit:
            continue
        before = s[max(0, m.start() - 16) : m.start()]
        clause = clause_at(s, m.start())

        # IC50/EC50 values are not applied doses.
        if source == "effect" and re.search(
            r"(IC50|EC50|LC50|半数[^，。；]{0,4}浓度)\s*[=＝:：]?\s*$", before, re.I
        ):
            continue
        # "减少至31.77%" is a residual level, not an efficacy/inhibition rate.
        if unit == "%" and re.search(r"(减少至|降至|降低至|减少到|降低到)\s*$", before):
            continue
        # In the effect column a percentage next to an efficacy phrase is an
        # efficacy rate even if the same clause also mentions a concentration.
        if source == "effect" and unit == "%":
            if re.search(
                r"(抑制率|抑制效果|防效|防治效果|防治率|保护效果|保护活性|治疗活性|"
                r"抗性|发病率|病情指数|病斑|病变|脱毒率|减少|降低|下降|消除|高达|↑|↓)"
                r"[^，。；]{0,8}$",
                before,
            ):
                continue
            # Otherwise keep it only when the clause looks like a
            # concentration/preparation ("0.1% CHT solution").
            if not EFFECT_MARKER_RE.search(clause):
                continue
        # Preparation recipes mention solvent volumes; do not record them as doses.
        if unit in VOLUME_UNITS and RECIPE_RE.search(s):
            continue

        if m.group("a") is not None:
            a_str, b_str = m.group("a"), m.group("b")
            a, b = float(a_str), float(b_str)
            joiner = "" if unit in {"%", "倍液"} else " "
            out.append(
                {
                    "text": f"{a_str}-{b_str}{joiner}{unit}",
                    "value": a,
                    "value_max": b,
                    "unit": unit,
                    "source": source,
                }
            )
            continue

        nums_raw = m.group("nums")
        num_strs = re.findall(_NUM, nums_raw)
        nums = [float(x) for x in num_strs]
        for raw, val in zip(num_strs, nums):
            joiner = "" if unit in {"%", "倍液"} else " "
            out.append(
                {
                    "text": f"{raw}{joiner}{unit}",
                    "value": val,
                    "value_max": None,
                    "unit": unit,
                    "source": source,
                }
            )
    return out


EFF_KINDS = [
    ("inhibition", r"抑制率|抑制效果|表达抑制|抑制"),
    ("control_efficacy", r"防效|防治效果|防治率|生物防治"),
    ("protection", r"保护效果|保护活性|未感染"),
    ("curative_activity", r"治疗活性"),
    ("resistance", r"抗性|抗病"),
    ("reduction", r"发病率|病情指数|病斑|病变|脱毒率|减少|降低|下降|消除|↑|↓|高达"),
]
EFF_KINDS = [(name, re.compile(pat)) for name, pat in EFF_KINDS]
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[%％]")
# "20-50%", "50–75％", "75–100％": only the upper bound carries the sign.
RANGE_PCT_RE = re.compile(
    rf"(?P<a>{_NUM})\s*[%％]?\s*(?P<sep>至|~|～|-|–|—)\s*(?P<b>{_NUM})\s*[%％]"
)


def virus_alias_keys(v: dict) -> list[str]:
    names = [v.get("abbr"), v.get("species"), v.get("zh")]
    names += list(v.get("aliases") or [])
    keys = []
    for name in names:
        k = vkey(name)
        if k and len(k) >= 2:
            keys.append(k)
    return keys


def extract_efficacy(text: str, viruses=None) -> tuple[list[float], list[dict]]:
    if not text:
        return [], []
    viruses = viruses or []
    alias_map = [(v["canonical"], virus_alias_keys(v)) for v in viruses]
    pcts: list[float] = []
    details: list[dict] = []
    seen = set()
    last_target = None
    # "、" is included so that "TMV病斑↓54.25%、青枯病抗性↑" is split into
    # two virus-specific clauses.
    for clause in re.split(r"[，,。；;、]\s*", clean_text(text)):
        clause = clause.strip()
        if not clause:
            continue
        kind = None
        for name, pat in EFF_KINDS:
            if pat.search(clause):
                kind = name
                break
        if kind is None:
            continue

        clause_key = vkey(clause)
        soft = re.sub(
            r"\s+", "", unicodedata.normalize("NFKC", clean_text(clause)).casefold()
        )
        matched = []
        for canonical, keys in alias_map:
            hit = False
            for k in keys:
                if re.fullmatch(r"[a-z0-9]+", k):
                    # ASCII abbreviations need boundaries so that MCMV does
                    # not also match CMV.
                    if re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", soft):
                        hit = True
                        break
                elif k in clause_key:
                    hit = True
                    break
            if hit:
                matched.append(canonical)
        matched = list(dict.fromkeys(matched))
        if len(matched) == 1:
            target = matched[0]
            last_target = target
        elif len(matched) > 1:
            target = None
            last_target = None
        else:
            target = last_target

        spans = []
        values = []
        for rm in RANGE_PCT_RE.finditer(clause):
            spans.append((rm.start(), rm.end()))
            values.append((float(rm.group("a")), rm.start("a")))
            values.append((float(rm.group("b")), rm.start("b")))
        for m in PCT_RE.finditer(clause):
            if any(s <= m.start() < e for s, e in spans):
                continue
            values.append((float(m.group(1)), m.start()))

        for val, pos in sorted(values, key=lambda x: x[1]):
            if val > 100:
                continue
            # "减少至31.77%" is the residual level, not a reduction rate.
            before = clause[max(0, pos - 8) : pos]
            if re.search(r"(减少至|降至|降低至|减少到|降低到|减少为|降低为)\s*$", before):
                continue
            # Small percentages in a "CHT solution" clause are concentrations,
            # not efficacy rates.
            if val < 1 and re.search(
                r"CHT|溶液|悬浮|制剂|纳米|NPs?|mg|mL|μg|g/L|稀释|浓度", clause, re.I
            ):
                continue
            key = (val, target)
            if key in seen:
                continue
            seen.add(key)
            pcts.append(val)
            details.append(
                {
                    "pct": val,
                    "kind": kind,
                    "target": target,
                    "quote": clause[:200],
                }
            )
    return pcts, details


# ---------------------------------------------------------------------------
# mechanism tagging
# ---------------------------------------------------------------------------


def _negated(text: str, start: int, end: int) -> bool:
    after = text[end : end + 10]
    before = text[max(0, start - 10) : start]
    if re.search(r"独立", after[:8]):
        return True
    if re.search(r"(未|无|不|非)", after[:6]):
        return True
    if re.search(r"(不依赖|非依赖)\s*$", before):
        return True
    if re.search(r"(未|无|不|非)(诱导|上调|激活|产生|积累|检测到|表达|变化)?\s*$", before):
        return True
    return False


def tag_mechanisms(text: str) -> list[str]:
    raw = clean_text(text)
    if not raw:
        return []
    tags = []
    for code, pat in MECH_RULES:
        ok = False
        for m in pat.finditer(raw):
            if not _negated(raw, m.start(), m.end()):
                ok = True
                break
        if ok:
            tags.append(code)
    if not tags:
        tags.append("other")
    tags.sort(key=lambda c: MECH_ORDER.get(c, 99))
    return tags


# ---------------------------------------------------------------------------
# parsing helpers
# ---------------------------------------------------------------------------


def build_route(specs):
    route = {}
    compact = {}
    for spec in specs:
        for name in spec["match"]:
            k = route_key(name)
            ck = compact_key(name)
            if k in route and route[k] != spec["key"]:
                raise RuntimeError(f"route collision: {name!r} -> {route[k]} / {spec['key']}")
            if ck in compact and compact[ck] != spec["key"]:
                raise RuntimeError(f"compact collision: {name!r} -> {compact[ck]} / {spec['key']}")
            if k:
                route[k] = spec["key"]
            if ck:
                compact[ck] = spec["key"]
    return route, compact


def resolve_inducers(raw, route, compact):
    s = clean_text(raw)
    for sep in ("/", "／"):
        if sep in s:
            parts = [p.strip() for p in s.split(sep) if p.strip()]
            if len(parts) > 1:
                keys = []
                for p in parts:
                    k = route.get(route_key(p)) or compact.get(compact_key(p))
                    if not k:
                        keys = []
                        break
                    keys.append(k)
                if keys:
                    return keys
    k = route.get(route_key(s)) or compact.get(compact_key(s))
    return [k] if k else []


def split_outside_parens(text: str, seps: str) -> list[str]:
    parts = []
    buf = []
    depth = 0
    for ch in text:
        if ch in "（(":
            depth += 1
        elif ch in "）)":
            depth = max(0, depth - 1)
        if depth == 0 and ch in seps:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return [p.strip() for p in parts if p.strip()]


def parse_virus_token(token: str):
    """Return (list of virus entries, list of notes, list of excluded terms)."""
    t = clean_text(token).strip("、，,;；/ ")
    if not t:
        return [], [], []
    for term, desc in NONVIRAL_TERMS.items():
        if vkey(t) == vkey(term):
            return [], [], [f"{term}（{desc}）"]

    candidates = []
    for inner in re.findall(r"[（(]([^（）()]*)[)）]", t):
        for part in re.split(r"[,，;；/、]", inner):
            candidates.append(part)
    prefix = re.split(r"[（(]", t, 1)[0]
    candidates.extend([prefix, t, re.sub(r"病毒病毒", "病毒", prefix)])
    # "黄瓜花叶病毒 Cucumber mosaic virus" (no parentheses): split the Chinese
    # prefix from the English species name.
    m = re.match(r"^([\u4e00-\u9fff]+)\s+(.+)$", t)
    if m:
        candidates.extend([m.group(1), m.group(2)])

    hits = []
    seen = set()
    notes = []
    for cand in candidates:
        k = vkey(cand)
        if not k:
            continue
        if k in VIRUS_NOTES and VIRUS_NOTES[k] not in notes:
            notes.append(VIRUS_NOTES[k])
        v = VIRUS_BY_KEY.get(k)
        if v and v["canonical"] not in seen:
            seen.add(v["canonical"])
            hits.append(v)
    return hits, notes, []


def parse_virus_cell(cell: str):
    entries = []
    excluded = []
    for token in split_outside_parens(clean_text(cell), "、，,;；/／"):
        hits, notes, excl = parse_virus_token(token)
        excluded.extend(excl)
        if hits:
            for v in hits:
                entries.append(dict(v, raw_token=token, notes=notes))
        elif not excl:
            entries.append(
                {
                    "abbr": None,
                    "species": token,
                    "zh": token,
                    "kind": "unknown",
                    "canonical": token,
                    "raw_token": token,
                    "notes": [],
                }
            )
    return entries, excluded


def parse_crop_cell(cell: str):
    crops = []
    raw = clean_text(cell)
    if not raw:
        return crops
    for token in split_outside_parens(raw, "、，,;；/／和"):
        token = clean_text(token)
        if not token:
            continue
        key = vkey(token)
        zh = CROP_BY_KEY.get(key)
        if zh is None:
            prefix = re.split(r"[（(]", token, 1)[0]
            zh = CROP_BY_KEY.get(vkey(prefix))
        if zh is None:
            crops.append({"zh": token, "latin": None})
        else:
            crops.append(dict(CROP_INFO[zh]))
    return crops


def parse_applications(text: str) -> list[str]:
    raw = clean_text(text)
    if not raw:
        return ["unspecified"]
    tags = []
    for code, pat in APPLICATION_RULES:
        if re.search(pat, raw):
            tags.append(code)
    if not tags:
        # No method phrase: "10 mL", "剂量依赖性", "不同浓度梯度" are all
        # dose-only descriptions, not application methods.
        tags.append("unspecified")
    tags.sort(key=lambda c: APPLICATION_ORDER.get(c, 99))
    return tags


def make_unknown_entity(raw: str, type_raw: str, route):
    key = "auto:" + compact_key(raw)
    if key in route.values():
        return key
    name = clean_text(raw)
    spec = ent(
        key,
        name,
        None,
        SOURCE_TYPE_MAP.get(type_raw, "other"),
        type_raw if type_raw in SOURCE_TYPE_MAP else "其他",
        [name],
        [name],
        review_reasons=[f"诱导剂名称未在人工映射表中：{name}"],
    )
    return spec


# ---------------------------------------------------------------------------
# compound layer + PubChem
# ---------------------------------------------------------------------------


def load_name_aliases(path: Path) -> dict:
    """Read NAME_ALIASES from enrich_pubchem.py without executing it."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "NAME_ALIASES":
                    try:
                        return ast.literal_eval(node.value)
                    except Exception:
                        return {}
    return {}


def build_compound_maps():
    doc = json.loads(COMPOUND_INDEX.read_text(encoding="utf-8"))
    compounds = doc.get("compounds") or []
    name_map = {}
    for c in compounds:
        for field, prio in (("name", 0), ("pref_name", 1)):
            k = cname_norm(c.get(field))
            if not k:
                continue
            bucket = name_map.setdefault(k, [])
            if all(x[1].get("compound_id") != c.get("compound_id") for x in bucket):
                bucket.append((prio, c))
    aliases = {cname_norm(k): v for k, v in load_name_aliases(ENRICH_PY).items() if cname_norm(k)}
    return name_map, aliases


def match_compound(entity, name_map, aliases):
    queries = []
    explicit = entity.get("compound_match_names")
    if explicit is not None:
        for i, name in enumerate(explicit):
            queries.append((name, 0 if i == 0 else 2, "compound_alias"))
    else:
        if entity.get("name_latin"):
            queries.append((entity["name_latin"], 0, "name_latin"))
        if entity.get("name_zh"):
            queries.append((entity["name_zh"], 1, "name_zh"))
        for syn in entity.get("synonyms") or []:
            queries.append((syn, 2, "synonym"))

    best = None
    for query, qprio, field in queries:
        k = cname_norm(query)
        if not k:
            continue
        keys = [(k, None)]
        canon = aliases.get(k)
        if canon:
            keys.append((cname_norm(canon), canon))
        for key, alias_canon in keys:
            for fprio, comp in name_map.get(key, []):
                score = (qprio, fprio, comp.get("compound_id") or "")
                if best is None or score < best[0]:
                    how = f"{field}:{query}"
                    if alias_canon:
                        how += f" -> alias:{alias_canon}"
                    best = (score, comp, how)
    if best is None:
        return None, None
    return best[1], best[2]


_LAST_REQ = [0.0]


def _throttle():
    wait = 0.25 - (time.monotonic() - _LAST_REQ[0])
    if wait > 0:
        time.sleep(wait)
    _LAST_REQ[0] = time.monotonic()


def pubchem_name_lookup(name: str, session: requests.Session):
    url = (
        "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/"
        + requests.utils.quote(name, safe="")
        + "/property/MolecularFormula,MolecularWeight,SMILES,InChIKey/JSON"
    )
    last_err = None
    for attempt in range(3):
        _throttle()
        try:
            r = session.get(url, timeout=25, headers={"User-Agent": "PVDB-inducer/1.0"})
        except requests.RequestException as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            time.sleep(1.0 * (attempt + 1))
            continue
        if r.status_code == 200:
            try:
                p = r.json()["PropertyTable"]["Properties"][0]
            except Exception as exc:
                return {"status": "error", "error": f"bad json: {exc}", "query": name}
            smiles = (
                p.get("SMILES")
                or p.get("IsomericSMILES")
                or p.get("CanonicalSMILES")
                or p.get("ConnectivitySMILES")
            )
            mw = p.get("MolecularWeight")
            return {
                "status": "ok",
                "query": name,
                "cid": int(p["CID"]),
                "formula": p.get("MolecularFormula"),
                "mw": float(mw) if mw is not None else None,
                "smiles": smiles,
                "inchikey": p.get("InChIKey"),
            }
        if r.status_code == 404:
            return {"status": "not_found", "query": name}
        if r.status_code in (429, 500, 502, 503, 504):
            last_err = f"HTTP {r.status_code}"
            time.sleep(1.5 * (attempt + 1))
            continue
        return {"status": "error", "error": f"HTTP {r.status_code}", "query": name}
    return {"status": "error", "error": last_err or "unknown", "query": name}


def enrich_pubchem(entities, cache, offline=False, refresh=False):
    queries = {}
    session = requests.Session()
    for entity in entities.values():
        if entity.get("compound_id"):
            entity["pubchem_lookup"] = None
            continue
        if entity["type"] in {"microbe", "protein_elicitor"}:
            entity["pubchem_lookup"] = {
                "status": "skipped",
                "reason": "微生物/蛋白实体不做 PubChem 名称查询",
            }
            continue
        qlist = entity.get("pubchem_query") or []
        if not qlist:
            entity["pubchem_lookup"] = {
                "status": "skipped",
                "reason": "无可靠化学名称，未查询",
            }
            continue
        result = None
        for q in qlist:
            if offline and not refresh:
                cached = cache.get(q)
                if not cached:
                    result = {"status": "offline", "query": q}
                    break
            cached = cache.get(q)
            if cached and not refresh and cached.get("status") in {"ok", "not_found"}:
                result = cached
            else:
                result = pubchem_name_lookup(q, session)
                if result.get("status") in {"ok", "not_found"}:
                    cache[q] = result
                print(
                    f"[pubchem] {q} -> {result.get('status')}"
                    + (f" CID {result.get('cid')}" if result.get("cid") else ""),
                    file=sys.stderr,
                )
            if result.get("status") == "ok":
                break
            if result.get("status") == "offline":
                break

        if result and result.get("status") == "ok":
            note = entity.get("chemistry_note")
            if entity.get("key") in POLYMER_KEYS and not note:
                note = (
                    "PubChem 记录是多糖/寡糖的可检索代表结构（常为片段或重复单元），"
                    "不等同于原文样品的聚合度"
                )
            entity["pubchem"] = {
                "cid": result["cid"],
                "formula": result.get("formula"),
                "mw": result.get("mw"),
                "smiles": result.get("smiles"),
                "inchikey": result.get("inchikey"),
                "query": result.get("query"),
                "status": "ok",
                "note": note,
            }
            entity["pubchem_cid"] = result["cid"]
            entity["pubchem_lookup"] = {"status": "ok", "query": result.get("query")}
        else:
            entity["pubchem"] = None
            if result and result.get("status") == "not_found":
                entity["pubchem_lookup"] = {
                    "status": "not_found",
                    "queries": qlist,
                }
            elif result and result.get("status") == "offline":
                entity["pubchem_lookup"] = {"status": "offline", "queries": qlist}
            else:
                entity["pubchem_lookup"] = {
                    "status": "error",
                    "queries": qlist,
                    "error": (result or {}).get("error"),
                }
    return queries


# ---------------------------------------------------------------------------
# aggregation
# ---------------------------------------------------------------------------


def add_unique(lst, value):
    if value not in lst:
        lst.append(value)


def aggregate_record(group, row, virus):
    add_unique(group["source_rows"], row["row"])
    for crop in row["crops"]:
        if all(c["zh"] != crop["zh"] for c in group["crops"]):
            group["crops"].append(crop)
    if row["crops_raw"]:
        add_unique(group["crops_raw"], row["crops_raw"])
    for code in row["applications"]:
        add_unique(group["applications"], code)
    if row["usage_text"]:
        add_unique(group["application_text"], row["usage_text"])
    for dose in row["doses"]:
        key = (dose["unit"], dose["value"], dose["value_max"])
        if all((d["unit"], d["value"], d["value_max"]) != key for d in group["doses"]):
            group["doses"].append(dose)
    for detail in row["efficacy_detail"]:
        target = detail.get("target")
        # A clause that names one virus belongs only to that virus record.
        if target and target != virus["canonical"]:
            continue
        add_unique(group["efficacy_pct"], detail["pct"])
        if all(
            not (d["pct"] == detail["pct"] and d.get("target") == target)
            for d in group["efficacy_detail"]
        ):
            group["efficacy_detail"].append(detail)
    for tag in row["mechanism_tags"]:
        add_unique(group["mechanism_tags"], tag)
    if row["mechanism_text"]:
        add_unique(group["mechanism_text"], row["mechanism_text"])
    if row["effect_text"]:
        add_unique(group["effect_text"], row["effect_text"])
    for note in virus.get("notes") or []:
        add_unique(group["virus_corrections"], note)
    for term in row.get("excluded_terms") or []:
        add_unique(group["excluded_terms"], term)
    if not row["crops"]:
        group["blank_crop_rows"].add(row["row"])
    if len(row["inducer_keys"]) > 1:
        add_unique(
            group["review_reasons"],
            f"源表行 {row['row']} 将宁南霉素/商陆粗提物合写，已拆分为两个实体",
        )
    if virus["kind"] == "bacterium":
        add_unique(group["review_reasons"], virus.get("note") or "非病毒目标")
    if virus["kind"] == "unknown":
        add_unique(group["review_reasons"], f"未识别病毒名：{virus['raw_token']}")


# ---------------------------------------------------------------------------
# output helpers
# ---------------------------------------------------------------------------


def dump_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


def atomic_write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_tsv(path: Path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    header = [
        "inducer_id",
        "name_zh",
        "name_latin",
        "canonical_virus",
        "crop",
        "dose",
        "efficacy_pct",
        "mechanism_tags",
        "source_rows",
        "needs_review",
    ]
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter="\t", lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(header)
    for r in records:
        writer.writerow(
            [
                r["inducer_id"],
                r["name_zh"],
                r["name_latin"] or "",
                r["canonical_virus"],
                " | ".join(
                    f'{c["zh"]}({c["latin"]})' if c.get("latin") else c["zh"]
                    for c in r["crops"]
                ),
                " | ".join(d["text"] for d in r["doses"]),
                ", ".join(fmt_num(x) for x in r["efficacy_pct"]),
                ", ".join(r["mechanism_tags"]),
                ", ".join(str(x) for x in r["source_rows"]),
                "true" if r["needs_review"] else "false",
            ]
        )
    atomic_write_text(path, buf.getvalue())


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def load_rows(src: Path):
    wb = openpyxl.load_workbook(src, data_only=True)
    ws = wb["Sheet1"] if "Sheet1" in wb.sheetnames else wb[wb.sheetnames[0]]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise RuntimeError("source sheet is empty")
    header = [clean_text(x) for x in rows[0][:7]]
    if header != EXPECTED_HEADER:
        raise RuntimeError(f"unexpected header: {header}")
    data = []
    for idx, vals in enumerate(rows[1:], start=2):
        vals = list(vals[:7])
        if all(v is None or str(v).strip() == "" for v in vals):
            continue
        data.append({"row": idx, "vals": vals})
    return data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", default=str(DEFAULT_SRC), help="source xlsx")
    ap.add_argument("--offline", action="store_true", help="never call PubChem")
    ap.add_argument("--refresh-pubchem", action="store_true", help="ignore the PubChem cache")
    args = ap.parse_args(argv)

    src = Path(args.src)
    if not src.exists():
        raise SystemExit(f"source not found: {src}")

    raw_rows = load_rows(src)
    source_sha = hashlib.sha256(src.read_bytes()).hexdigest()

    # ---- entities (base + any unresolved names) --------------------------
    specs = [dict(s) for s in ENTITY_SPECS]
    route, compact = build_route(specs)
    extra = []
    unknown_rows = []
    for row in raw_rows:
        raw_name = row["vals"][1]
        if not resolve_inducers(raw_name, route, compact):
            spec = make_unknown_entity(raw_name, clean_text(row["vals"][0]), route)
            if isinstance(spec, dict):
                extra.append(spec)
                route, compact = build_route(specs + extra)
            unknown_rows.append(row["row"])
    specs.extend(extra)

    entities = {}
    for spec in specs:
        if spec["key"] in entities:
            raise RuntimeError(f"duplicate entity key: {spec['key']}")
        entities[spec["key"]] = dict(spec)
    for spec in entities.values():
        canonical = spec["name_latin"] or spec["name_zh"]
        spec["name_canonical"] = canonical

    ordered = sorted(
        entities.values(),
        key=lambda e: ((e["name_latin"] or e["name_zh"]).casefold(), e["name_latin"] or e["name_zh"], e["key"]),
    )
    for i, e in enumerate(ordered, start=1):
        e["inducer_id"] = f"PVDB-I{i:05d}"

    # ---- compound links --------------------------------------------------
    name_map, aliases = build_compound_maps()
    for e in entities.values():
        comp, how = match_compound(e, name_map, aliases)
        e["compound_id"] = comp.get("compound_id") if comp else None
        e["compound_match"] = how
        e["pubchem_cid"] = comp.get("pubchem_cid") if comp else None
        e["chembl_id"] = comp.get("chembl_id") if comp else None
        e["pubchem"] = None
        e["pubchem_lookup"] = None

    # ---- PubChem enrichment ---------------------------------------------
    cache_doc = {"queries": {}}
    if CACHE_PATH.exists():
        try:
            cache_doc = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            cache_doc.setdefault("queries", {})
        except Exception:
            cache_doc = {"queries": {}}
    enrich_pubchem(
        entities,
        cache_doc["queries"],
        offline=args.offline,
        refresh=args.refresh_pubchem,
    )
    cache_doc["generated"] = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cache_doc["provider"] = "PubChem PUG-REST"
    atomic_write_text(CACHE_PATH, dump_json(cache_doc))

    # ---- parse rows ------------------------------------------------------
    parsed_rows = []
    for row in raw_rows:
        vals = row["vals"]
        type_raw = clean_text(vals[0])
        if type_raw and type_raw not in SOURCE_TYPE_MAP:
            raise RuntimeError(f"unknown type label at row {row['row']}: {type_raw!r}")
        inducer_keys = resolve_inducers(vals[1], route, compact)
        if not inducer_keys:
            raise RuntimeError(f"unresolved inducer at row {row['row']}: {vals[1]!r}")
        crops = parse_crop_cell(vals[2])
        viruses, excluded = parse_virus_cell(vals[3])
        if not viruses:
            raise RuntimeError(f"no virus resolved at row {row['row']}: {vals[3]!r}")
        apps = parse_applications(vals[4])
        doses = extract_doses(vals[4], "usage") + extract_doses(vals[5], "effect")
        eff_pct, eff_detail = extract_efficacy(vals[5], viruses)
        mech_tags = tag_mechanisms(vals[6])
        virus_notes = []
        for v in viruses:
            for n in v.get("notes") or []:
                add_unique(virus_notes, n)
        parsed_rows.append(
            {
                "row": row["row"],
                "type_raw": type_raw,
                "inducer_keys": inducer_keys,
                "inducer_raw": clean_text(vals[1]),
                "crops": crops,
                "crops_raw": clean_text(vals[2]),
                "viruses": viruses,
                "virus_notes": virus_notes,
                "excluded_terms": excluded,
                "applications": apps,
                "usage_text": clean_text(vals[4]),
                "doses": doses,
                "effect_text": clean_text(vals[5]),
                "efficacy_pct": eff_pct,
                "efficacy_detail": eff_detail,
                "mechanism_text": clean_text(vals[6]),
                "mechanism_tags": mech_tags,
            }
        )

    # ---- merge by (inducer, virus) --------------------------------------
    groups = {}
    for row in parsed_rows:
        for ekey in row["inducer_keys"]:
            for virus in row["viruses"]:
                key = (ekey, virus["canonical"])
                group = groups.get(key)
                if group is None:
                    group = {
                        "inducer_key": ekey,
                        "virus": virus,
                        "crops": [],
                        "crops_raw": [],
                        "applications": [],
                        "application_text": [],
                        "doses": [],
                        "efficacy_pct": [],
                        "efficacy_detail": [],
                        "mechanism_tags": [],
                        "mechanism_text": [],
                        "effect_text": [],
                        "source_rows": [],
                        "virus_raw": [],
                        "virus_corrections": [],
                        "excluded_terms": [],
                        "blank_crop_rows": set(),
                        "review_reasons": [],
                    }
                    groups[key] = group
                add_unique(group["virus_raw"], virus["raw_token"])
                aggregate_record(group, row, virus)

    records = []
    for (ekey, _vcanon), g in groups.items():
        e = entities[ekey]
        v = g["virus"]
        reasons = list(g["review_reasons"])
        for reason in e.get("review_reasons") or []:
            add_unique(reasons, reason)
        if g["blank_crop_rows"]:
            rows_txt = ", ".join(str(x) for x in sorted(g["blank_crop_rows"]))
            add_unique(reasons, f"源表作物列为空（行 {rows_txt}）")
        if v["kind"] == "unknown":
            add_unique(reasons, f"未识别病毒名：{v.get('raw_token')}")

        rec = {
            "inducer_id": e["inducer_id"],
            "type": e["type"],
            "type_zh": e["source_type"],
            "name_zh": e["name_zh"],
            "name_latin": e["name_latin"],
            "name_canonical": e["name_canonical"],
            "synonyms": e["synonyms"],
            "canonical_virus": v["canonical"],
            "virus_species": v["species"],
            "virus_abbr": v.get("abbr"),
            "virus_zh": v["zh"],
            "virus_kind": v["kind"],
            "virus_raw": g["virus_raw"],
            "virus_corrections": g["virus_corrections"],
            "crops": g["crops"],
            "crops_raw": g["crops_raw"],
            "applications": sorted(
                g["applications"], key=lambda c: APPLICATION_ORDER.get(c, 99)
            ),
            "application_text": g["application_text"],
            "doses": g["doses"],
            "efficacy_pct": g["efficacy_pct"],
            "efficacy_detail": g["efficacy_detail"],
            "mechanism_tags": sorted(
                g["mechanism_tags"], key=lambda c: MECH_ORDER.get(c, 99)
            ),
            "mechanism_text": g["mechanism_text"],
            "effect_text": g["effect_text"],
            "source_rows": sorted(g["source_rows"]),
            "excluded_terms": g["excluded_terms"],
            "compound_id": e.get("compound_id"),
            "compound_match": e.get("compound_match"),
            "pubchem_cid": e.get("pubchem_cid"),
            "chembl_id": e.get("chembl_id"),
            "pubchem": e.get("pubchem"),
            "pubchem_lookup": e.get("pubchem_lookup"),
            "type_note": e.get("type_note"),
            "chemistry_note": e.get("chemistry_note"),
            "needs_review": bool(reasons),
            "review_reasons": reasons,
        }
        records.append(rec)

    records.sort(
        key=lambda r: (
            r["inducer_id"],
            VIRUS_KIND_ORDER.get(r["virus_kind"], 9),
            r["canonical_virus"],
        )
    )

    # ---- stats -----------------------------------------------------------
    def count_where(pred):
        return sum(1 for r in records if pred(r))

    all_crops = {c["zh"] for r in records for c in r["crops"]}
    all_excluded = sorted({t for r in records for t in r["excluded_terms"]})
    stats = {
        "inducers": len(entities),
        "records": len(records),
        "source_rows_total": len(raw_rows),
        "with_compound_link": count_where(lambda r: r["compound_id"]),
        "with_pubchem": count_where(lambda r: r["pubchem_cid"]),
        "with_efficacy": count_where(lambda r: bool(r["efficacy_pct"])),
        "with_mechanism_tags": count_where(lambda r: bool(r["mechanism_tags"])),
        "viruses": len(
            {
                r["canonical_virus"]
                for r in records
                if r["virus_kind"] in {"virus", "viroid"}
            }
        ),
        "viroids": len(
            {r["canonical_virus"] for r in records if r["virus_kind"] == "viroid"}
        ),
        "nonviral_targets": len(
            {
                r["canonical_virus"]
                for r in records
                if r["virus_kind"] not in {"virus", "viroid"}
            }
        ),
        "needs_review": count_where(lambda r: r["needs_review"]),
        "needs_review_inducers": len(
            {r["inducer_id"] for r in records if r["needs_review"]}
        ),
        "compound_linked_inducers": len(
            {r["inducer_id"] for r in records if r["compound_id"]}
        ),
        "pubchem_cid_inducers": len(
            {r["inducer_id"] for r in records if r["pubchem_cid"]}
        ),
        "pubchem_new_cids": sum(
            1 for e in entities.values() if e.get("pubchem") and e["pubchem"].get("status") == "ok"
        ),
        "pubchem_not_found": sum(
            1
            for e in entities.values()
            if (e.get("pubchem_lookup") or {}).get("status") == "not_found"
        ),
        "pubchem_skipped": sum(
            1
            for e in entities.values()
            if (e.get("pubchem_lookup") or {}).get("status") == "skipped"
        ),
        "records_multi_source": count_where(lambda r: len(r["source_rows"]) > 1),
        "distinct_crops": len(all_crops),
        "unknown_inducer_rows": len(unknown_rows),
        "excluded_terms": all_excluded,
        "records_by_type": {
            code: sum(1 for r in records if r["type"] == code)
            for code, _ in TYPE_VOCAB
        },
    }

    doc = {
        "generated": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_file": str(src).replace("\\", "/"),
        "source_sheet": "Sheet1",
        "source_sha256": source_sha,
        "stats": stats,
        "vocabulary": {
            "types": [{"code": c, "label_zh": z} for c, z in TYPE_VOCAB],
            "mechanism_tags": [
                {"code": c, "label_zh": z, "label_en": en} for c, z, en in MECH_VOCAB
            ],
            "applications": [{"code": c, "label_zh": z} for c, z in APPLICATION_VOCAB],
        },
        "notes": [
            "源表每行代表一篇文献/报告的汇总，不是一次实测；efficacy_pct 为文献句子中的百分比，未在本平台复测。",
            "一行列出多个病毒时，该行的使用方式/剂量/效果会同时进入每个病毒记录；efficacy_pct 可能只对应该行中的某一个病毒。",
            "剂量/浓度为文本抽取结果，保留原始数值与单位（含区间）；同一记录可能来自不同浓度梯度实验，未做剂量归一化。",
            "机制标签为正则匹配词表，不等同于完整机制注释；BR、Ca2+、MAPK、苯丙烷代谢等未单列标签的机制落入 other 或仅保留 mechanism_text。",
            "PubChem 仅补充 compound_index 未收录的实体；多糖记录可能是片段/重复单元，微生物/蛋白不做名称查询。",
        ],
        "inducers": records,
    }

    text = dump_json(doc)
    atomic_write_text(OUT_DOCS, text)
    atomic_write_text(OUT_COPY, text)
    write_tsv(OUT_TSV, records)

    # ---- print -----------------------------------------------------------
    print(json.dumps(stats, ensure_ascii=False, indent=1))

    def find(latin=None, abbr=None, zh=None):
        for r in records:
            if abbr and r["virus_abbr"] != abbr:
                continue
            if latin and (r["name_latin"] or "").casefold() != latin.casefold():
                continue
            if zh and r["name_zh"] != zh:
                continue
            return r
        return None

    picks = [
        ("merged multi-source: chitosan x CMV", find(latin="chitosan", abbr="CMV")),
        ("melatonin x TMV", find(latin="melatonin", abbr="TMV")),
        ("new PubChem: laminarin x TMV", find(latin="laminarin", abbr="TMV")),
        ("compound link: BTH x CEVd", find(latin="acibenzolar-S-methyl", abbr="CEVd")),
        ("needs_review: 7-hydroxy amaranthol x TYLCV", find(zh="7-羟基苋菜酚", abbr="TYLCV")),
    ]
    print("\nSAMPLES")
    for label, rec in picks:
        if rec is None:
            rec = records[0]
            label += " (fallback)"
        view = {
            "inducer_id": rec["inducer_id"],
            "type": rec["type"],
            "type_zh": rec["type_zh"],
            "name_zh": rec["name_zh"],
            "name_latin": rec["name_latin"],
            "synonyms": rec["synonyms"],
            "canonical_virus": rec["canonical_virus"],
            "virus_kind": rec["virus_kind"],
            "crops": rec["crops"],
            "applications": rec["applications"],
            "doses": rec["doses"],
            "efficacy_pct": rec["efficacy_pct"],
            "mechanism_tags": rec["mechanism_tags"],
            "source_rows": rec["source_rows"],
            "compound_id": rec["compound_id"],
            "pubchem_cid": rec["pubchem_cid"],
            "chembl_id": rec["chembl_id"],
            "pubchem": rec["pubchem"],
            "needs_review": rec["needs_review"],
            "review_reasons": rec["review_reasons"],
            "n_effect_text": len(rec["effect_text"]),
            "effect_text_first": (rec["effect_text"][0][:200] if rec["effect_text"] else None),
            "n_mechanism_text": len(rec["mechanism_text"]),
            "mechanism_text_first": (
                rec["mechanism_text"][0][:200] if rec["mechanism_text"] else None
            ),
        }
        print(f"\n--- {label} ---")
        print(json.dumps(view, ensure_ascii=False, indent=1))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
