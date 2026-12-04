# -*- coding: utf-8 -*-
"""宿主 + 症状 -> 候选植物病毒 鉴别索引。

数据来源（只读）
  docs/data/symptom_table.json                 5,598 条症状记录
  docs/data/symptom_supplement.json            1,125 条 evidence_ok 补充记录
  docs/data/symptom_supplement_needs_review.json 2,341 条待复核记录
  docs/data/host_analysis/virus_host_range.tsv  4,755 个病毒的寄主范围
  docs/data/host_analysis/host_name_bridge.tsv  俗名/别名 -> 拉丁宿主
  docs/data/virus_directory.json                科/属兜底（由 plant_scope 读取）

物种口径一律经 scripts/plant_scope.resolve() 落到 5,098 个 ICTV 植物病毒种；
映射不到的病毒名进入 unmatched 清单，不静默丢弃。

用法::

    python 38.symptom_differential/build_index.py
    python 38.symptom_differential/build_index.py \
        --query "Solanum lycopersicum" --symptoms mosaic,yellowing --limit 20

输出：docs/data/symptom_differential.json（原子写，< 20 MB）。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
DATA = ROOT / "docs" / "data"
OUT_PATH = DATA / "symptom_differential.json"
MAX_JSON_BYTES = 20 * 1024 * 1024
MAX_HOSTS_PER_RECORD = 80
MAX_EVIDENCE_CHARS = 400

# ---------------------------------------------------------------------------
# 症状词典（31 个主标签 + 19 个数据中实际出现的扩展标签）
# ---------------------------------------------------------------------------

_LEXICON_SPECS: List[Tuple[str, str, str, str, str, str]] = [
    # key, zh, en, category, zh_aliases (|), en_aliases (|)
    ("mosaic", "花叶", "mosaic", "leaf",
     "花叶病|花叶症状|花叶斑",
     "mosaic symptom|severe mosaic|mild mosaic|mosaicking|mosaicism"),
    ("mottle", "斑驳", "mottle", "leaf",
     "斑驳病|斑驳症",
     "mottling|mild mottle|mottled"),
    ("yellowing", "黄化", "yellowing", "leaf",
     "黄化病|黄化症|叶片黄化",
     "yellow|yellowed|yellowing disease|leaf yellowing"),
    ("chlorosis", "褪绿", "chlorosis", "leaf",
     "褪绿病|缺绿|失绿|褪绿斑",
     "chlorotic|interveinal chlorosis|leaf chlorosis"),
    ("vein_clearing", "明脉", "vein clearing", "leaf",
     "脉明|脉明症|叶脉透明|明脉症",
     "vein-clearing|veinal clearing|cleared veins|vein chlorosis"),
    ("vein_banding", "脉带", "vein banding", "leaf",
     "脉带病|脉肿|叶脉肿胀",
     "vein-banding|veinal banding|vein swelling"),
    ("leaf_curl", "卷叶", "leaf curl", "leaf",
     "曲叶|卷叶病|曲叶病|叶片卷曲",
     "leaf-curl|leaf curling|curling|upward curling|downward curling"),
    ("leaf_roll", "卷曲", "leaf roll", "leaf",
     "叶片纵卷|卷曲叶",
     "leafroll|leaf rolling|leaf-roll|rolling"),
    ("necrosis", "坏死", "necrosis", "leaf",
     "坏死病|坏死斑|组织坏死|顶端坏死|叶脉坏死|局部坏死",
     "necrotic|tip necrosis|internal necrosis|vein necrosis|necrotic spot"),
    ("wilting", "萎蔫", "wilting", "whole_plant",
     "萎蔫病|凋萎|失水萎蔫",
     "wilted|wilting disease|flaccidity"),
    ("stunting", "矮化", "stunting", "whole_plant",
     "矮缩|矮化病|生长受阻|植株矮小",
     "stunted|stunted growth|growth reduction|retardation"),
    ("dwarfing", "矮缩", "dwarfing", "whole_plant",
     "矮小|矮生|矮化病",
     "dwarfed|dwarf"),
    ("malformation", "畸形", "malformation", "whole_plant",
     "畸形病|变形|鸡爪状|扇叶状|叶畸形|花器畸形",
     "malformed|distortion|distorted|deformity|deformed|leaf distortion|leaf deformation"),
    ("blistering", "疱斑", "blistering", "leaf",
     "泡斑|疱状突起|水疱状",
     "blister|blisters|vesicle|vesicles"),
    ("ringspot", "环斑", "ringspot", "leaf",
     "环纹|环状斑|环斑病|环纹斑",
     "ring spot|ring pattern|ringspotting|ring-spot"),
    ("streak", "条纹", "streak", "leaf",
     "条纹病|条纹斑|条状坏死",
     "streaking|striate|striation|streaks"),
    ("stem_pitting", "茎陷", "stem pitting", "stem",
     "茎陷斑|茎部凹陷|茎干凹陷",
     "stem-pitting|stem pit|pitting"),
    ("fruit_malformation", "果实畸形", "fruit malformation", "fruit",
     "果畸形|果实变形|果面畸形",
     "fruit deformity|fruit distortion|fruit deformation"),
    ("seed_discoloration", "种粒变色", "seed discoloration", "fruit",
     "种子变色|种皮变色|种子褪色",
     "seed discolouration|seed discolored|seed coat discoloration"),
    ("latent", "潜伏", "latent", "latent",
     "潜伏侵染|潜伏感染|隐潜",
     "latent infection|latency"),
    ("symptomless", "无症状", "symptomless", "latent",
     "隐症|无病症|不显症",
     "asymptomatic|no symptoms|without symptoms"),
    ("enation", "耳突", "enation", "leaf",
     "耳状突起|叶耳突",
     "enations|leaf enation"),
    ("mosaic_yellow", "黄化花叶", "yellow mosaic", "leaf",
     "黄色花叶|黄化斑驳",
     "yellow mosaic disease|golden mosaic|yellow mottling"),
    ("oak_leaf", "橡叶", "oak leaf", "leaf",
     "栎叶|橡叶纹|栎叶纹",
     "oak-leaf|oakleaf|oak leaf pattern"),
    ("shoestring", "线叶", "shoestring", "leaf",
     "鞋带状|线状叶|带状叶",
     "shoe-string|shoestringing|shoestring symptom"),
    ("fern_leaf", "蕨叶", "fern leaf", "leaf",
     "蕨叶状|羽状叶",
     "fernleaf|fern-leaf|filiform leaf"),
    ("big_bud", "巨芽", "big bud", "whole_plant",
     "大芽|巨芽病",
     "bigbud|big-bud"),
    ("phyllody", "变叶", "phyllody", "whole_plant",
     "花变叶|叶化|花器叶化",
     "floral phyllody"),
    ("wilt", "青枯", "wilt", "whole_plant",
     "枯萎|萎凋|青枯病|枯萎病",
     "bacterial wilt|vascular wilt"),
    ("rot", "腐烂", "rot", "fruit",
     "腐坏|果实腐烂|软腐",
     "rotting|fruit rot|soft rot"),
    ("mosaic_mottle", "花叶斑驳", "mosaic mottle", "leaf",
     "斑驳花叶|花叶斑驳病",
     "mottle mosaic|mosaic mottling"),
    # --- 数据中实际出现、但不在 31 个主标签内的症状 ---
    ("spot", "斑点", "spot", "leaf",
     "斑点病|圆斑|斑",
     "spots|spotting|spotted|leaf spot"),
    ("lesion", "病斑", "lesion", "leaf",
     "枯斑|局部病斑|叶斑",
     "lesions|local lesion|leaf lesion"),
    ("blotch", "斑块", "blotch", "leaf",
     "斑块病|大斑",
     "blotches|blotching"),
    ("puckering", "皱叶", "puckering", "leaf",
     "皱缩|皱缩病|叶片皱缩|皱",
     "pucker|puckered|wrinkling|wrinkled|crinkle|crinkling|crinkled"),
    ("vein_yellowing", "黄脉", "vein yellowing", "leaf",
     "脉黄化|叶脉黄化|黄脉病",
     "veinal yellowing|yellow vein|yellow veins|yellow vein disease"),
    ("dieback", "回枯", "dieback", "stem",
     "枝枯|顶枯|回枯病",
     "die-back|twig dieback"),
    ("decline", "衰退", "decline", "whole_plant",
     "衰败|衰退病|植株衰退",
     "declining|decline disease"),
    ("gall", "虫瘿", "gall", "stem",
     "瘿瘤|肿瘤|瘿",
     "galls|galling|tumor|tumour"),
    ("bunchy_top", "束顶", "bunchy top", "whole_plant",
     "束顶病|丛顶",
     "bunchy-top|bunchy top disease"),
    ("bronzing", "古铜化", "bronzing", "whole_plant",
     "铜化|古铜色",
     "bronze|bronzed"),
    ("rugose", "粗糙", "rugose", "leaf",
     "粗糙化|叶面粗糙",
     "rugosity|rough|roughness"),
    ("stripe", "条斑", "stripe", "leaf",
     "条斑病|条纹斑",
     "stripes|striping|striped"),
    ("rosette", "丛生", "rosette", "whole_plant",
     "莲座状|丛生状|莲座叶",
     "rosetting|rosetted"),
    ("etch", "蚀纹", "etch", "leaf",
     "蚀刻|蚀纹斑",
     "etching|etched|etch pattern"),
    ("line_pattern", "线纹", "line pattern", "leaf",
     "线状纹|线条纹",
     "line-pattern|linear pattern"),
    ("reddening", "红化", "reddening", "leaf",
     "变红|叶片变红",
     "redden|reddened"),
    ("scorch", "焦枯", "scorch", "leaf",
     "灼伤|焦化",
     "scorching|scorched"),
    ("canker", "溃疡", "canker", "stem",
     "溃疡斑|溃疡病",
     "cankers|cankering"),
    ("yellow_spot", "黄斑", "yellow spot", "leaf",
     "黄色斑点|黄斑病",
     "yellow spots|yellow spotting"),
    ("systemic", "系统性", "systemic", "whole_plant",
     "全株性|系统性症状",
     "systemic symptom|systemic infection"),
]

LEXICON: List[Dict[str, Any]] = []
LEX_ORDER: Dict[str, int] = {}
LEX_BY_KEY: Dict[str, Dict[str, Any]] = {}
CN_ALIAS: Dict[str, str] = {}
EN_ALIAS: Dict[str, str] = {}
FULL_ALIAS: Dict[str, str] = {}


def _norm_alias(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower()).strip(" .;；。")


def _build_lexicon() -> None:
    global LEXICON
    if LEXICON:
        return
    for idx, (key, zh, en, category, zh_aliases, en_aliases) in enumerate(_LEXICON_SPECS):
        zh_list = [zh] + [x.strip() for x in zh_aliases.split("|") if x.strip()]
        en_list = [en] + [x.strip() for x in en_aliases.split("|") if x.strip()]
        item = {
            "key": key,
            "zh": zh,
            "en": en,
            "category": category,
            "zh_aliases": zh_list,
            "en_aliases": [x.lower() for x in en_list],
        }
        LEXICON.append(item)
        LEX_ORDER[key] = idx
        LEX_BY_KEY[key] = item
        FULL_ALIAS[_norm_alias(zh)] = key
        FULL_ALIAS[_norm_alias(en)] = key
        FULL_ALIAS[_norm_alias("%s %s" % (zh, en))] = key
        for alias in zh_list:
            CN_ALIAS.setdefault(_norm_alias(alias), key)
        for alias in en_list:
            EN_ALIAS.setdefault(_norm_alias(alias), key)
    # 数据里 "萎蔫 wilt" 的英文 wilt 与 "青枯 wilt" 撞名；按中文语义归到 wilting
    FULL_ALIAS[_norm_alias("萎蔫 wilt")] = "wilting"


def _sort_tags(tags: Iterable[str]) -> List[str]:
    return sorted({t for t in tags if t}, key=lambda t: LEX_ORDER.get(t, 9999))


def _lookup_symptom_part(part: str) -> List[str]:
    _build_lexicon()
    raw = re.sub(r"\s+", " ", (part or "").strip()).strip(" .;；。")
    if not raw:
        return []
    low = raw.lower()
    if low in FULL_ALIAS:
        return [FULL_ALIAS[low]]
    if low in CN_ALIAS:
        return [CN_ALIAS[low]]
    if low in EN_ALIAS:
        return [EN_ALIAS[low]]
    # "花叶 mosaic" -> CN + EN
    m = re.match(r"^([^A-Za-z]*?)\s*([A-Za-z].*)$", raw)
    cn = m.group(1).strip() if m else ""
    en = m.group(2).strip() if m else ""
    if en:
        key = _norm_alias(en)
        if key in EN_ALIAS:
            return [EN_ALIAS[key]]
    if cn:
        key = _norm_alias(cn)
        if key in CN_ALIAS:
            return [CN_ALIAS[key]]
    # 唯一子串回退：只接受能唯一落到一个标签的写法
    for table, text in ((EN_ALIAS, _norm_alias(en or raw)), (CN_ALIAS, _norm_alias(cn or raw))):
        if not text:
            continue
        hits = {tag for alias, tag in table.items() if len(alias) >= 3 and alias in text}
        if len(hits) == 1:
            return list(hits)
    return []


def extract_symptoms(text: str) -> List[str]:
    """把症状文本（symptoms_std 或 symptoms）映射为词典标签。"""
    _build_lexicon()
    tags: List[str] = []
    for part in re.split(r"[;；,，、]", text or ""):
        tags.extend(_lookup_symptom_part(part))
    return _sort_tags(tags)


# ---------------------------------------------------------------------------
# 宿主规范化
# ---------------------------------------------------------------------------

ANIMAL_GENERA = {
    "homo", "mus", "rattus", "sus", "bos", "gallus", "canis", "felis",
    "oryctolagus", "cavia", "macaca", "drosophila", "aphis", "myzus",
    "bemisia", "frankliniella", "thrips", "bactrocera", "ceratitis",
    "liriomyza", "tetranychus", "meloidogyne", "caenorhabditis",
}
ANIMAL_WORDS = {
    "human", "humans", "mouse", "mice", "rat", "rats", "rabbit", "guinea pig",
    "pig", "cattle", "cow", "dog", "cat", "chicken", "sheep", "goat",
    "monkey", "primate", "aphid", "whitefly", "thrips", "nematode",
    "fungus", "bacterium", "insect", "vector",
}
BAD_HOST_WORDS = {
    "plant", "plants", "host", "hosts", "unknown", "unidentified",
    "unclassified", "unresolved", "spp", "sp", "complex", "group",
    "cultivar", "hybrid", "germplasm", "species",
}
FAMILY_SUFFIXES = ("aceae", "idae", "ineae", "ales")

# 中文宿主名 -> 拉丁名（数据中实际出现的 45 个 + 常见作物，供查询别名使用）
CN_HOST: Dict[str, str] = {
    "烟草": "Nicotiana tabacum",
    "茄子": "Solanum melongena",
    "藿香蓟": "Ageratum conyzoides",
    "月季": "Rosa chinensis",
    "豨签": "Sigesbeckia orientalis",
    "一点红": "Emilia sonchifolia",
    "大丽花": "Dahlia pinnata",
    "辣椒": "Capsicum annuum",
    "五叶地锦": "Parthenocissus quinquefolia",
    "圆叶牵牛": "Ipomoea purpurea",
    "番木瓜": "Carica papaya",
    "萝卜": "Raphanus sativus",
    "鳢肠": "Eclipta prostrata",
    "菜豆": "Phaseolus vulgaris",
    "鬼针草": "Bidens pilosa",
    "雾水葛": "Pouzolzia zeylanica",
    "落花生": "Arachis hypogaea",
    "花生": "Arachis hypogaea",
    "蜀葵": "Alcea rosea",
    "美人蕉": "Canna indica",
    "凤仙花": "Impatiens balsamina",
    "西葫芦": "Cucurbita pepo",
    "丝瓜": "Luffa aegyptiaca",
    "大青": "Clerodendrum cyrtophyllum",
    "旱金莲": "Tropaeolum majus",
    "刺槐": "Robinia pseudoacacia",
    "桃叶卫矛": "Euonymus bungeanus",
    "鸭跖草": "Commelina communis",
    "堇菜": "Viola",
    "白屈菜": "Chelidonium majus",
    "翅果菊": "Lactuca indica",
    "尖裂假还阳参": "Crepidiastrum sonchifolium",
    "中华苦荚菜": "Ixeris chinensis",
    "向日葵": "Helianthus annuus",
    "朱槿": "Hibiscus rosa-sinensis",
    "杏": "Prunus armeniaca",
    "鸡冠花": "Celosia cristata",
    "金银忍冬": "Lonicera maackii",
    "南蛇藤": "Celastrus orbiculatus",
    "垂序商陆": "Phytolacca americana",
    "短尾铁线莲": "Clematis brevicaudata",
    "绣球": "Hydrangea macrophylla",
    "赛葵": "Malvastrum coromandelianum",
    # 常见作物 / 园艺寄主（中文输入别名）
    "番茄": "Solanum lycopersicum",
    "西红柿": "Solanum lycopersicum",
    "黄瓜": "Cucumis sativus",
    "马铃薯": "Solanum tuberosum",
    "土豆": "Solanum tuberosum",
    "水稻": "Oryza sativa",
    "小麦": "Triticum aestivum",
    "玉米": "Zea mays",
    "大豆": "Glycine max",
    "南瓜": "Cucurbita moschata",
    "西瓜": "Citrullus lanatus",
    "甜瓜": "Cucumis melo",
    "葡萄": "Vitis vinifera",
    "苹果": "Malus domestica",
    "桃": "Prunus persica",
    "柑橘": "Citrus",
    "香蕉": "Musa",
    "甘蔗": "Saccharum",
    "棉花": "Gossypium hirsutum",
    "白菜": "Brassica rapa",
    "甘蓝": "Brassica oleracea",
    "菠菜": "Spinacia oleracea",
    "生菜": "Lactuca sativa",
    "莴苣": "Lactuca sativa",
    "芹菜": "Apium graveolens",
    "胡萝卜": "Daucus carota",
    "甜菜": "Beta vulgaris",
    "草莓": "Fragaria",
    "猕猴桃": "Actinidia",
    "咖啡": "Coffea",
    "茶树": "Camellia sinensis",
    "大麦": "Hordeum vulgare",
    "高粱": "Sorghum bicolor",
    "燕麦": "Avena sativa",
    "黑麦": "Secale cereale",
    "豌豆": "Pisum sativum",
    "蚕豆": "Vicia faba",
    "豇豆": "Vigna unguiculata",
    "绿豆": "Vigna radiata",
    "苜蓿": "Medicago sativa",
    "三叶草": "Trifolium",
    "木薯": "Manihot esculenta",
    "甘薯": "Ipomoea batatas",
    "红薯": "Ipomoea batatas",
    "芝麻": "Sesamum indicum",
    "亚麻": "Linum usitatissimum",
    "蓖麻": "Ricinus communis",
    "啤酒花": "Humulus lupulus",
    "秋葵": "Abelmoschus esculentus",
    "苦瓜": "Momordica charantia",
    "冬瓜": "Benincasa hispida",
    "洋葱": "Allium cepa",
    "大蒜": "Allium sativum",
    "芦笋": "Asparagus officinalis",
}
CN_HOST_HINTS: List[Tuple[str, str]] = [
    ("赛葵", "Malvastrum coromandelianum"),
    ("堇菜", "Viola"),
]


def _normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def clean_host_latin(name: str) -> str:
    """去作者名/栽培种括号，返回属种级拉丁名；不合规返回 ""。"""
    s = _normalize_text(name)
    if not s:
        return ""
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"'[^']*'", " ", s)
    s = re.sub(r'"[^"]*"', " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .,;:/-")
    if not s:
        return ""
    low = s.lower()
    if low in BAD_HOST_WORDS or low in ANIMAL_WORDS:
        return ""
    toks = s.split()
    prefix: List[str] = []
    i = 0
    if toks[0].lower() == "x":
        prefix = ["x"]
        i = 1
    if i >= len(toks):
        return ""
    genus = toks[i]
    if not re.match(r"^[A-Z][a-z\-]{2,}$", genus):
        return ""
    if genus.lower().endswith(FAMILY_SUFFIXES) or genus.lower() in BAD_HOST_WORDS:
        return ""
    if genus.lower() in ANIMAL_GENERA:
        return ""
    out = prefix + [genus]
    i += 1
    if i < len(toks) and re.match(r"^[a-z][a-z\-]{2,}$", toks[i]):
        out.append(toks[i])
        i += 1
        while i < len(toks):
            marker = toks[i].lower()
            if marker in ("subsp.", "var.", "f.", "subvar.", "forma") and i + 1 < len(toks):
                out.extend([marker, toks[i + 1]])
                i += 2
                continue
            break
    if i < len(toks) and toks[i].lower() in ("sp.", "spp."):
        out.append(toks[i].lower())
    return " ".join(out)


def _split_host_list(text: str) -> List[str]:
    if not text:
        return []
    t = _normalize_text(text)
    t = t.replace("；", ";").replace("，", ",").replace("、", ";")
    out: List[str] = []
    for part in re.split(r"[;]", t):
        for sub in re.split(r"\s+and\s+|/", part):
            sub = sub.strip(" .,;:")
            if sub:
                out.append(sub)
    return out


def load_host_bridge() -> Dict[str, Set[str]]:
    """俗名/别名 -> 拉丁宿主（来自 host_name_bridge.tsv）。"""
    path = DATA / "host_analysis" / "host_name_bridge.tsv"
    out: Dict[str, Set[str]] = defaultdict(set)
    if not path.exists():
        return out
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if (row.get("method") or "").strip().lower() in ("unresolved", "excluded"):
                continue
            raw = _normalize_text(row.get("target_raw") or "")
            resolved = clean_host_latin(row.get("resolved_host") or "")
            if raw and resolved:
                out[raw.casefold()].add(resolved)
    return out


def _lookup_host_token(token: str, bridge: Dict[str, Set[str]],
                       latin_only: bool = False) -> List[str]:
    token = _normalize_text(token)
    if not token:
        return []
    out: List[str] = []
    latin = clean_host_latin(token)
    if latin:
        out.append(latin)
    if latin_only:
        return out
    low = token.casefold()
    if low in CN_HOST:
        cleaned = clean_host_latin(CN_HOST[low])
        if cleaned:
            out.append(cleaned)
    if low in bridge:
        for resolved in bridge[low]:
            cleaned = clean_host_latin(resolved)
            if cleaned:
                out.append(cleaned)
    for hint, latin_name in CN_HOST_HINTS:
        if hint in token:
            cleaned = clean_host_latin(latin_name)
            if cleaned:
                out.append(cleaned)
            break
    return out


def _dedupe_keep_order(items: Iterable[str]) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for item in items:
        key = item.casefold()
        if key and key not in seen:
            seen.add(key)
            out.append(item)
    return out


def extract_hosts(row: Dict[str, Any], bridge: Dict[str, Set[str]]) -> Tuple[List[str], List[str], Dict[str, Set[str]], int]:
    """返回 (hosts, hosts_cn, host_key -> 中文名集合, 被过滤的宿主 token 数)。"""
    hosts: List[str] = []
    hosts_cn: List[str] = []
    cn_by_host: Dict[str, Set[str]] = defaultdict(set)
    dropped = 0
    for raw in _split_host_list(row.get("host_latin") or ""):
        resolved = _lookup_host_token(raw, bridge, latin_only=True)
        if resolved:
            hosts.extend(resolved)
        elif clean_host_latin(raw) == "":
            dropped += 1
    for raw in _split_host_list(row.get("host_cn") or ""):
        if not raw:
            continue
        resolved = _lookup_host_token(raw, bridge, latin_only=False)
        hosts_cn.append(raw)
        if resolved:
            hosts.extend(resolved)
            for host in resolved:
                cn_by_host[host.casefold()].add(raw)
        else:
            dropped += 1
    hosts = _dedupe_keep_order(hosts)
    hosts_cn = _dedupe_keep_order(hosts_cn)
    return hosts, hosts_cn, cn_by_host, dropped


def load_host_range() -> Dict[str, List[str]]:
    """canonical virus -> 寄主范围（拉丁名，按原表顺序去重）。"""
    path = DATA / "host_analysis" / "virus_host_range.tsv"
    out: Dict[str, List[str]] = {}
    if not path.exists():
        return out
    import plant_scope  # 延迟导入，仅构建期需要

    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            canonical = plant_scope.resolve(row.get("Species") or "")
            if not canonical:
                continue
            hosts: List[str] = []
            for raw in _split_host_list(row.get("Host_List") or ""):
                cleaned = clean_host_latin(raw)
                if cleaned:
                    hosts.append(cleaned)
            hosts = _dedupe_keep_order(hosts)
            if hosts:
                out[canonical] = hosts
    return out


# ---------------------------------------------------------------------------
# 病毒名解析与记录构建
# ---------------------------------------------------------------------------

def resolve_virus(row: Dict[str, Any]) -> Tuple[str, str]:
    """返回 (canonical ICTV 名, 展示名)。映射失败返回 ("", 原名)。"""
    import plant_scope

    display = _normalize_text(row.get("virus") or "")
    canonical = plant_scope.resolve(display)
    if canonical:
        return canonical, display or canonical
    ictv = _normalize_text(row.get("ictv") or "")
    if ictv:
        canonical = plant_scope.resolve(ictv)
        if canonical:
            return canonical, display or ictv
    return "", display


def load_common_names() -> Dict[str, str]:
    """canonical -> 常用英文名（仅当来源只给 ICTV 双名时用于展示）。"""
    path = DATA / "virus_directory.json"
    out: Dict[str, str] = {}
    if not path.exists():
        return out
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return out
    for rec in doc.get("species") or []:
        name = _normalize_text(rec.get("name") or "")
        if not name:
            continue
        candidates: List[str] = []
        for alias in rec.get("aliases") or []:
            alias = _normalize_text(re.sub(r"\s*[\[(（].*?[\])）]\s*$", "", str(alias)))
            low = alias.lower()
            if not alias or alias.casefold() == name.casefold():
                continue
            if len(alias) < 8 or " " not in alias or alias.isupper():
                continue
            if any(w in low for w in ("strain", "isolate", "variant", "pathotype",
                                      "subgroup", "israeli", "palestinian")):
                continue
            if not alias[0].isupper():
                continue
            candidates.append(alias)
        if candidates:
            out[name] = sorted(candidates, key=lambda x: (len(x), x))[0]
    return out


def _pretty_display(name: str) -> str:
    """英文俗名首字母大写；中文/缩写保持原样。"""
    name = _normalize_text(name)
    if name and re.match(r"^[a-z]", name):
        return name[0].upper() + name[1:]
    return name


def _confidence_for(source: str, row: Dict[str, Any]) -> str:
    if source == "supplement":
        if _truthy(row.get("needs_review")):
            return "probable"
        conf = (row.get("confidence") or "").strip().lower()
        if conf == "high":
            return "established"
        if conf == "medium":
            return "probable"
        if conf == "low":
            return "contested"
        return "probable"
    grade = (row.get("evidence_grade") or "").strip().upper()
    verify = (row.get("verify_status") or "").strip().lower()
    if verify in ("verbatim", "dpv_datasheet"):
        return "established"
    if verify == "partial":
        return "probable"
    if verify == "unreachable":
        return "contested"
    if grade in ("A", "B"):
        return "established"
    if grade == "C":
        return "probable"
    return "probable"


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "y")


def _truncate(text: str, limit: int = MAX_EVIDENCE_CHARS) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _evidence_for(source: str, row: Dict[str, Any]) -> str:
    if source in ("supplement", "supplement_review"):
        quote = row.get("quote") or ""
        if quote:
            return _truncate(quote)
        title = row.get("source_title") or row.get("source_site") or ""
        return _truncate("%s: %s" % (title, row.get("symptoms") or ""))
    symptoms = row.get("symptoms") or row.get("symptoms_std") or ""
    host = row.get("host_cn") or row.get("host_latin") or ""
    return _truncate("%s #%s: %s | 宿主: %s" % (
        row.get("source") or "symptom_table",
        row.get("entry") or "",
        symptoms,
        host,
    ))


def make_record(source: str, row: Dict[str, Any], scope_species: Dict[str, Dict[str, Any]],
                bridge: Dict[str, Set[str]], host_range: Dict[str, List[str]],
                host_popularity: Optional[Counter] = None,
                common_names: Optional[Dict[str, str]] = None,
                source_file: str = "") -> Optional[Dict[str, Any]]:
    canonical, display = resolve_virus(row)
    if not canonical:
        return None
    rec_scope = scope_species.get(canonical, {})
    if common_names and display.casefold() == canonical.casefold():
        display = common_names.get(canonical, display)
    display = _pretty_display(display) or canonical
    tags = extract_symptoms(row.get("symptoms_std") or "")
    if not tags:
        tags = extract_symptoms(row.get("symptoms") or "")
    hosts, hosts_cn, cn_by_host, dropped = extract_hosts(row, bridge)
    range_hosts = list(host_range.get(canonical) or [])
    if host_popularity:
        # 寄主范围表按字母序排列；按“被多少病毒报道”重排，避免截断时丢掉番茄等主栽寄主
        range_hosts.sort(key=lambda h: (-host_popularity.get(h.casefold(), 0), h.casefold()))
    record_hosts = list(hosts)
    if record_hosts:
        extra = [h for h in range_hosts if h.casefold() not in {x.casefold() for x in record_hosts}]
        if extra and len(record_hosts) < MAX_HOSTS_PER_RECORD:
            hosts = record_hosts + extra[: MAX_HOSTS_PER_RECORD - len(record_hosts)]
            host_source = "record+range"
        else:
            hosts = record_hosts
            host_source = "record"
    else:
        hosts = range_hosts[:MAX_HOSTS_PER_RECORD]
        host_source = "range" if hosts else "none"
    hosts = _dedupe_keep_order(hosts)[:MAX_HOSTS_PER_RECORD]
    if not hosts and not tags:
        return None
    confidence = _confidence_for(source, row)
    if host_source == "range" and confidence == "established":
        # 寄主来自寄主范围、且不是该条症状记录的原始宿主：不标到最高等级
        confidence = "probable"
    needs_review = _truthy(row.get("needs_review"))
    verify_status = (row.get("verify_status") or row.get("evidence_status")
                     or (row.get("review_reason") if needs_review else "") or "")
    return {
        "virus": canonical,
        "display": display or canonical,
        "family": rec_scope.get("family", ""),
        "genus": rec_scope.get("genus", ""),
        "hosts": hosts,
        "hosts_cn": hosts_cn[:8],
        "symptoms": tags,
        "symptom_text": _truncate(row.get("symptoms") or "", 200),
        "evidence": _evidence_for(source, row),
        "source": source,
        "source_file": source_file or source,
        "confidence": confidence,
        "needs_review": needs_review,
        "verify_status": verify_status,
        "host_source": host_source,
        "taxonomy_missing": bool(rec_scope.get("taxonomy_missing")),
        "source_url": row.get("source_url") or "",
        "_cn_by_host": {k: sorted(v)[:4] for k, v in cn_by_host.items()},
        "_hosts_dropped": dropped,
    }


SOURCE_FILES: List[Tuple[str, Path]] = [
    ("symptom_table", DATA / "symptom_table.json"),
    ("supplement", DATA / "symptom_supplement.json"),
    ("supplement_review", DATA / "symptom_supplement_needs_review.json"),
]


def _load_json_list(path: Path) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError("%s: expected a JSON list, got %s" % (path, type(data).__name__))
    return data


def build_payload() -> Dict[str, Any]:
    _build_lexicon()
    import plant_scope

    scope = plant_scope.load_scope()
    scope_species: Dict[str, Dict[str, Any]] = scope["species"]
    bridge = load_host_bridge()
    host_range = load_host_range()
    common_names = load_common_names()
    host_popularity: Counter = Counter()
    for _hosts in host_range.values():
        for _h in {x.casefold() for x in _hosts}:
            host_popularity[_h] += 1

    records: List[Dict[str, Any]] = []
    seen_records: Dict[Tuple[Any, ...], int] = {}
    host_cn_all: Dict[str, Set[str]] = defaultdict(set)
    source_counts: Counter = Counter()
    source_rows: Counter = Counter()
    duplicate_rows = 0
    unmatched: Counter = Counter()
    unmatched_by_source: Dict[str, Counter] = defaultdict(Counter)
    dropped_no_content = 0
    hosts_dropped = 0
    host_fill: Counter = Counter()

    for source, path in SOURCE_FILES:
        if not path.exists():
            continue
        rows = _load_json_list(path)
        source_rows[source] = len(rows)
        for row in rows:
            canonical, display = resolve_virus(row)
            if not canonical:
                key = display or "（空病毒名，无法归属）"
                unmatched[key] += 1
                unmatched_by_source[source][key] += 1
                continue
            record_source = "supplement" if source.startswith("supplement") else source
            rec = make_record(record_source, row, scope_species, bridge, host_range,
                              host_popularity, common_names, source_file=source)
            if rec is None:
                dropped_no_content += 1
                continue
            dedupe_key = (source, rec["virus"], rec["display"],
                          tuple(rec["hosts"]), tuple(rec["symptoms"]),
                          rec["confidence"], rec["needs_review"], rec["host_source"])
            if dedupe_key in seen_records:
                duplicate_rows += 1
                continue
            seen_records[dedupe_key] = len(records)
            hosts_dropped += rec.pop("_hosts_dropped", 0)
            for host_key, cn_names in (rec.pop("_cn_by_host", None) or {}).items():
                host_cn_all[host_key].update(cn_names)
            records.append(rec)
            source_counts[source] += 1
            host_fill[rec["host_source"]] += 1

    for idx, rec in enumerate(records, 1):
        rec["id"] = "r%04d" % idx
        # 保持字段顺序稳定，便于 diff / 人工核对
        ordered = {
            "id": rec["id"],
            "virus": rec["virus"],
            "display": rec["display"],
            "family": rec["family"],
            "genus": rec["genus"],
            "hosts": rec["hosts"],
            "hosts_cn": rec["hosts_cn"],
            "symptoms": rec["symptoms"],
            "symptom_text": rec["symptom_text"],
            "evidence": rec["evidence"],
            "source": rec["source"],
            "source_file": rec["source_file"],
            "confidence": rec["confidence"],
            "needs_review": rec["needs_review"],
            "verify_status": rec["verify_status"],
            "host_source": rec["host_source"],
            "taxonomy_missing": rec["taxonomy_missing"],
            "source_url": rec["source_url"],
        }
        records[idx - 1] = ordered

    symptom_index: Dict[str, List[str]] = defaultdict(list)
    host_index: Dict[str, List[str]] = defaultdict(list)
    host_stats: Dict[str, Dict[str, Any]] = {}
    for rec in records:
        rid = rec["id"]
        for tag in rec["symptoms"]:
            symptom_index[tag].append(rid)
        for host in rec["hosts"]:
            key = host.casefold()
            host_index[key].append(rid)
            entry = host_stats.setdefault(key, {"name": host, "count": 0, "cn": set()})
            entry["count"] += 1
            entry["cn"].update(host_cn_all.get(key, set()))

    # 中文/俗名别名 -> 宿主 key（只保留确实出现在 host_index 的目标）
    host_aliases: Dict[str, str] = {}
    for alias, targets in bridge.items():
        if len(targets) != 1:
            continue
        target = clean_host_latin(next(iter(targets)))
        key = target.casefold()
        if key in host_index and alias not in host_index and alias != key:
            host_aliases[alias] = key
    for alias, latin in CN_HOST.items():
        target = clean_host_latin(latin)
        key = target.casefold()
        if key in host_index and alias.casefold() not in host_index:
            host_aliases[alias.casefold()] = key

    hosts_out: List[Dict[str, Any]] = []
    for key, entry in host_stats.items():
        cn_labels = []
        for label in sorted(entry["cn"]):
            if label.casefold() == key:
                continue  # 与拉丁名重复的写法不放在别名里
            cleaned_label = clean_host_latin(label)
            if cleaned_label and cleaned_label.casefold() == key:
                continue
            cn_labels.append(label)
        hosts_out.append({
            "name": entry["name"],
            "key": key,
            "count": entry["count"],
            "cn": cn_labels[:8],
        })
    hosts_out.sort(key=lambda h: (-h["count"], h["name"].casefold()))

    unmatched_out: List[Dict[str, Any]] = []
    for name, count in unmatched.most_common(50):
        unmatched_out.append({
            "virus": name,
            "count": count,
            "source_counts": {s: c.get(name, 0) for s, c in unmatched_by_source.items()
                              if c.get(name, 0)},
            "reason": "not_in_plant_scope",
        })

    meta = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scope": "plant_virus",
        "scope_species": len(scope_species),
        "records": len(records),
        "species_with_record": len({r["virus"] for r in records}),
        "hosts": len(hosts_out),
        "symptoms": len(LEXICON),
        "symptoms_used": len([k for k in symptom_index if symptom_index[k]]),
        "unmatched": sum(unmatched.values()),
        "unmatched_names": len(unmatched),
        "unmatched_by_source": {s: sum(c.values()) for s, c in unmatched_by_source.items()},
        "source_counts": dict(source_counts),
        "source_rows": dict(source_rows),
        "duplicate_rows": duplicate_rows,
        "records_dropped_no_content": dropped_no_content,
        "hosts_dropped": hosts_dropped,
        "host_fill": dict(host_fill),
        "review_records": sum(1 for r in records if r["needs_review"]),
        "taxonomy_missing_records": sum(1 for r in records if r["taxonomy_missing"]),
        "record_scope": "host + symptom -> candidate plant viruses; plant_scope 5,098 species",
    }

    payload = {
        "meta": meta,
        "lexicon": LEXICON,
        "hosts": hosts_out,
        "host_aliases": host_aliases,
        "records": records,
        "symptom_index": {k: v for k, v in symptom_index.items()},
        "host_index": {k: v for k, v in host_index.items()},
        "unmatched": unmatched_out,
    }
    return payload


def write_payload(payload: Dict[str, Any], path: Path = OUT_PATH) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_symdiff_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        size = os.path.getsize(tmp)
        if size > MAX_JSON_BYTES:
            raise ValueError("output exceeds 20 MB: %d bytes" % size)
        os.replace(tmp, str(path))
        return size
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# 查询 / 打分
# ---------------------------------------------------------------------------

CONF_RANK = {"established": 2, "probable": 1, "contested": 0}
CONF_BONUS = {"established": 1.0, "probable": 0.5, "contested": 0.0}
CATEGORY_ZH = {
    "leaf": "叶部",
    "stem": "茎/枝条",
    "fruit": "果实/种子",
    "whole_plant": "整株",
    "latent": "潜伏/无症状",
}

_PAYLOAD: Optional[Dict[str, Any]] = None


def load_payload(path: Path = OUT_PATH) -> Dict[str, Any]:
    global _PAYLOAD
    if _PAYLOAD is None:
        with open(path, encoding="utf-8") as fh:
            _PAYLOAD = json.load(fh)
    return _PAYLOAD


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [x.strip() for x in re.split(r"[,，;；、]", value) if x.strip()]
    return [str(x).strip() for x in value if str(x).strip()]


def _resolve_symptom_query(symptoms: Any) -> Tuple[List[str], List[str]]:
    _build_lexicon()
    tags: List[str] = []
    unknown: List[str] = []
    for item in _as_list(symptoms):
        low = _norm_alias(item)
        if low in LEX_BY_KEY:
            tags.append(low)
        elif low in FULL_ALIAS:
            tags.append(FULL_ALIAS[low])
        elif low in CN_ALIAS:
            tags.append(CN_ALIAS[low])
        elif low in EN_ALIAS:
            tags.append(EN_ALIAS[low])
        else:
            hits = _lookup_symptom_part(item)
            if hits:
                tags.extend(hits)
            else:
                unknown.append(item)
    return _sort_tags(tags), unknown


def _resolve_host_query(payload: Dict[str, Any], host: str) -> Tuple[str, str, List[str]]:
    """返回 (canonical host key 或 "", 匹配方式, 属级匹配的 key 列表)。"""
    host = _normalize_text(host)
    if not host:
        return "", "none", []
    host_index = payload.get("host_index") or {}
    cleaned = clean_host_latin(host)
    candidates = [host]
    if cleaned and cleaned.casefold() != host.casefold():
        candidates.append(cleaned)
    # 单词查询按属处理（Capsicum -> Capsicum + Capsicum annuum ...）
    simple = (cleaned or host).split()
    if len(simple) == 1:
        genus = simple[0].casefold()
        matches = [k for k in host_index if k == genus or k.startswith(genus + " ")]
        if matches:
            return "", "genus", sorted(matches)
    for cand in candidates:
        key = cand.casefold()
        if key in host_index:
            return key, "exact", [key]
        alias = (payload.get("host_aliases") or {}).get(key)
        if alias and alias in host_index:
            return alias, "alias", [alias]
    return "", "none", []


def _host_matches(rec: Dict[str, Any], host_key: str, match_keys: Sequence[str]) -> List[str]:
    if host_key:
        return [h for h in rec["hosts"] if h.casefold() == host_key]
    keys = set(match_keys)
    return [h for h in rec["hosts"] if h.casefold() in keys]


def _display_key(display: str, virus: str) -> Tuple[int, int, str]:
    """结果聚合时选最优展示名：完整俗名 > 带株系括注 > ICTV 双名/缩写。"""
    d = display or virus or ""
    canon = (virus or "").casefold()
    if d.casefold() == canon:
        rank = 2
    elif not re.search(r"[A-Za-z]", d):
        rank = 0
    elif not re.search(r"[a-z]", d):
        rank = 2  # TYLCV / CMV 之类缩写
    elif re.search(r"[\(\[]|strain|isolate", d, re.I):
        rank = 1
    else:
        rank = 0
    return (rank, len(d), d.casefold())


def _diversity_order(cands: List[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    """同分先按独立记录数，记录数相同再按 family / genus 多样性、名称。"""
    ordered = sorted(
        cands,
        key=lambda c: (-c["score"], -CONF_RANK.get(c["confidence"], 0),
                       -c["records"], c["display"].casefold()),
    )
    out: List[Dict[str, Any]] = []
    seen_family: Set[str] = set()
    seen_genus: Set[str] = set()
    pool = list(ordered)
    while pool and len(out) < limit:
        top_score = pool[0]["score"]
        band = [c for c in pool if c["score"] == top_score]
        # 同分先看独立记录数（证据广度），记录数相同再用科/属多样性分开
        band.sort(key=lambda c: (
            -c["records"],
            c["family"] in seen_family,
            c["genus"] in seen_genus,
            c["display"].casefold(),
        ))
        pick = band[0]
        out.append(pick)
        seen_family.add(pick["family"])
        seen_genus.add(pick["genus"])
        pool.remove(pick)
    return out


def rank_payload(payload: Dict[str, Any], host: str, symptoms: Any,
                 include_review: bool = False, limit: int = 50) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """在已加载的 payload 上执行查询；返回 (results, query_meta)。"""
    tags, unknown = _resolve_symptom_query(symptoms)
    host_key, host_match_type, genus_keys = _resolve_host_query(payload, host)
    host_index = payload.get("host_index") or {}
    symptom_index = payload.get("symptom_index") or {}
    records = payload.get("records") or []
    rec_by_id = {r["id"]: r for r in records}

    host_ids: Optional[Set[str]] = None
    if host:
        if host_match_type in ("exact", "alias"):
            host_ids = set(host_index.get(host_key) or [])
        elif host_match_type == "genus":
            host_ids = set()
            for key in genus_keys:
                host_ids.update(host_index.get(key) or [])
        else:
            host_ids = set()

    symptom_ids: Set[str] = set()
    for tag in tags:
        symptom_ids.update(symptom_index.get(tag) or [])

    if host_ids is not None:
        # 宿主是硬约束；选了症状时，记录还需至少命中一个症状（症状之间取并集）
        pool_ids = set(host_ids)
        if tags:
            pool_ids &= symptom_ids
    else:
        pool_ids = set(symptom_ids)

    skipped_review = 0
    if not include_review:
        kept_ids = set()
        for rid in pool_ids:
            if rid not in rec_by_id:
                continue
            if rec_by_id[rid]["needs_review"]:
                skipped_review += 1
            else:
                kept_ids.add(rid)
        pool_ids = kept_ids
    else:
        pool_ids = {rid for rid in pool_ids if rid in rec_by_id}

    tag_set = set(tags)
    agg: Dict[str, Dict[str, Any]] = {}
    pool_records = 0
    for rid in pool_ids:
        rec = rec_by_id[rid]
        pool_records += 1
        matched_hosts = _host_matches(rec, host_key, genus_keys) if host else []
        matched_symptoms = [t for t in rec["symptoms"] if t in tag_set]
        entry = agg.get(rec["virus"])
        if entry is None:
            entry = {
                "virus": rec["virus"],
                "display": rec["display"],
                "family": rec["family"],
                "genus": rec["genus"],
                "matched_hosts": [],
                "matched_symptoms": [],
                "confidence": rec["confidence"],
                "records": 0,
                "record_ids": [],
                "evidence": rec["evidence"],
                "source": rec["source"],
                "source_url": rec["source_url"],
                "needs_review": rec["needs_review"],
                "host_source": rec["host_source"],
                "taxonomy_missing": rec["taxonomy_missing"],
                "_evidence_rank": (-1, -1),
            }
            agg[rec["virus"]] = entry
        entry["records"] += 1
        entry["record_ids"].append(rid)
        if _display_key(rec["display"], rec["virus"]) < _display_key(entry["display"], entry["virus"]):
            entry["display"] = rec["display"]
        for h in matched_hosts:
            if h not in entry["matched_hosts"]:
                entry["matched_hosts"].append(h)
        for t in matched_symptoms:
            if t not in entry["matched_symptoms"]:
                entry["matched_symptoms"].append(t)
        if CONF_RANK.get(rec["confidence"], 0) > CONF_RANK.get(entry["confidence"], 0):
            entry["confidence"] = rec["confidence"]
        entry["needs_review"] = entry["needs_review"] or rec["needs_review"]
        # 证据展示优先级：记录自带宿主 > 寄主范围；置信度高 > 低
        ev_rank = ({"record": 2, "record+range": 1}.get(rec["host_source"], 0),
                   CONF_RANK.get(rec["confidence"], 0))
        if ev_rank > entry["_evidence_rank"]:
            entry["_evidence_rank"] = ev_rank
            entry["evidence"] = rec["evidence"]
            entry["source"] = rec["source"]
            entry["source_url"] = rec["source_url"]
            entry["host_source"] = rec["host_source"]

    results: List[Dict[str, Any]] = []
    for entry in agg.values():
        entry["matched_symptoms"] = _sort_tags(entry["matched_symptoms"])
        entry["matched_hosts"] = sorted(entry["matched_hosts"])
        score = 0.0
        if entry["matched_hosts"]:
            score += 3.0
        score += 2.0 * len(entry["matched_symptoms"])
        score += CONF_BONUS.get(entry["confidence"], 0.0)
        entry["score"] = round(score, 2)
        entry["matched_host"] = entry["matched_hosts"][0] if entry["matched_hosts"] else ""
        why: List[str] = []
        if entry["matched_hosts"]:
            why.append("宿主命中 %s" % "、".join(entry["matched_hosts"][:3]))
        if entry["matched_symptoms"]:
            labels = ["%s(%s)" % (LEX_BY_KEY[t]["zh"], t) for t in entry["matched_symptoms"]]
            why.append("症状命中 %d 项：%s" % (len(entry["matched_symptoms"]), "、".join(labels)))
        why.append("证据%s" % {"established": "确证", "probable": "可能", "contested": "存疑"}
                   .get(entry["confidence"], entry["confidence"]))
        why.append("%d 条记录" % entry["records"])
        if entry["host_source"] == "range":
            why.append("宿主来自寄主范围")
        entry["why"] = "；".join(why)
        entry["record_ids"] = sorted(entry["record_ids"])
        entry.pop("_evidence_rank", None)
        results.append(entry)

    results = _diversity_order(results, max(1, limit))
    meta = {
        "host": host,
        "host_key": host_key,
        "host_match_type": host_match_type,
        "symptoms": tags,
        "unresolved_symptoms": unknown,
        "include_review": bool(include_review),
        "pool_records": pool_records,
        "skipped_review": skipped_review,
        "total": len(agg),
        "returned": len(results),
        "limit": limit,
    }
    return results, meta


def query(host: str, symptoms: Any, include_review: bool = False, limit: int = 50) -> List[Dict[str, Any]]:
    """宿主 + 症状 -> 候选病毒（按得分/多样性排序）。"""
    payload = load_payload()
    results, _meta = rank_payload(payload, host, symptoms, include_review, limit)
    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _print_query(results: List[Dict[str, Any]], meta: Dict[str, Any]) -> None:
    print("host=%s (%s)  symptoms=%s  include_review=%s" % (
        meta["host"] or "-", meta["host_match_type"],
        ",".join(meta["symptoms"]) or "-", meta["include_review"]))
    if meta["unresolved_symptoms"]:
        print("unresolved symptoms: %s" % ", ".join(meta["unresolved_symptoms"]))
    print("candidates=%d  returned=%d  pool_records=%d" % (
        meta["total"], meta["returned"], meta["pool_records"]))
    if not results:
        print("未命中，请减少症状或检查宿主拉丁名。")
        return
    for i, r in enumerate(results, 1):
        print("%2d. %-28s %-22s %-18s score=%-4s %s" % (
            i, r["display"][:28], r["virus"][:22],
            (r["family"] or "unassigned")[:18], r["score"], r["confidence"]))
        print("    宿主: %s | 症状: %s" % (
            ",".join(r["matched_hosts"]) or "-", ",".join(r["matched_symptoms"]) or "-"))
        print("    %s" % r["why"])
        if r.get("evidence"):
            print("    证据: %s" % r["evidence"][:160])


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="构建宿主+症状病毒鉴别索引")
    parser.add_argument("--query", default="", help="宿主拉丁名/俗名/中文名")
    parser.add_argument("--symptoms", default="", help="症状标签或中文，逗号分隔")
    parser.add_argument("--limit", type=int, default=20, help="返回条数（默认 20）")
    parser.add_argument("--include-review", action="store_true", help="包含待复核记录")
    parser.add_argument("--out", default=str(OUT_PATH), help="输出 JSON 路径")
    args = parser.parse_args(argv)

    payload = build_payload()
    size = write_payload(payload, Path(args.out))
    meta = payload["meta"]
    print("wrote %s (%.2f MB)" % (args.out, size / 1024.0 / 1024.0))
    print("records=%d species=%d hosts=%d lexicon=%d unmatched=%d" % (
        meta["records"], meta["species_with_record"], meta["hosts"],
        meta["symptoms"], meta["unmatched"]))
    print("source_counts=%s host_fill=%s dropped_no_content=%d" % (
        meta["source_counts"], meta["host_fill"], meta["records_dropped_no_content"]))
    if meta["unmatched"]:
        print("unmatched top:")
        for item in payload["unmatched"][:10]:
            print("  %4d  %s" % (item["count"], item["virus"]))

    if args.query or args.symptoms:
        global _PAYLOAD
        _PAYLOAD = payload
        results, qmeta = rank_payload(payload, args.query, args.symptoms,
                                      args.include_review, args.limit)
        print("")
        _print_query(results, qmeta)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
