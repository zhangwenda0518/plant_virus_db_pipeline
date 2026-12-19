#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the control-strategy + detection layer consumed by /control/.

Why this exists
---------------
The old page listed 7,649 evidence rows in one flat table.  That is a record
viewer, not a control view: a user asking "how do I manage this virus" had to
know the vocabulary of ``method_category`` first, and 4,779 of the rows were
primer-design output rather than a management measure.  This builder does what
PVDCDB does with its 12 strategy cards -- one card per strategy, virus counts,
drill-down -- but keeps our evidence tiers: every relation carries the sentence
it came from, or is explicitly marked as a database/rule inference.

Inputs (all read-only)
----------------------
data/site/control_index_v2.json                      evidence records (PVDB-M)
data/site/primers/primer_reference.tsv               designed PCR/qPCR/tiled rows
src/tools/virus_primer/designed_lamp/lamp_sets_merged.tsv    designed LAMP sets
data/site/species_crosswalk.tsv                      ICTV names + primer counts
data/site/host_analysis/virus_host_range.tsv         host counts
data/site/eppo_gallery.json                          EPPO code <-> names
src/tools/plant_insect/virus_vector_merged.json              vector / transmission data
src/knowledge/rag/databases/dpv_md/*.md                DPV descriptive prose

Outputs
-------
data/site/control_strategies.json                    canonical, served at /data/
src/tools/control_detection/data/control_strategies.json    byte-identical copy
src/tools/control_detection/data/strategy_audit.tsv         one row per strategy

Evidence tiers (high -> low)
----------------------------
official_status  EPPO regulatory categorization, verbatim
eppo_quote       verbatim sentence from an EPPO datasheet
dpv_text         verbatim sentence from a DPV entry section
vector_db        curated virus-vector record (VH / WUR / literature edge)
rule             derived from host range or a stated transmission route

Nothing is inferred from a virus name alone.  ``rule`` rows are shown with the
rule in ``evidence`` so a reader can reject them.
"""
from __future__ import annotations

import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
MOD = Path(__file__).resolve().parent
DPV_DIR = ROOT / "src/knowledge/rag" / "databases" / "dpv_md"
PRIMER_TSV = ROOT / "data" / "site" / "primers" / "primer_reference.tsv"
LAMP_TSV = ROOT / "src/tools/virus_primer" / "designed_lamp" / "lamp_sets_merged.tsv"
CROSSWALK = ROOT / "data" / "site" / "species_crosswalk.tsv"
HOST_TSV = ROOT / "data" / "site" / "host_analysis" / "virus_host_range.tsv"
EPPO_JSON = ROOT / "data" / "site" / "eppo_gallery.json"
VECTOR_JSON = ROOT / "src/tools/plant_insect" / "virus_vector_merged.json"
CONTROL_JSON = ROOT / "data" / "site" / "control_index_v2.json"

OUT_PUB = ROOT / "data" / "site" / "control_strategies.json"
OUT_MOD = MOD / "data" / "control_strategies.json"
OUT_AUDIT = MOD / "data" / "strategy_audit.tsv"

LEVEL_RANK = {
    "official_status": 5,
    "eppo_quote": 4,
    "dpv_text": 3,
    "vector_db": 2,
    "assay": 2,
    "rule": 1,
}
CONF_LABEL = {
    "official_status": "EPPO 官方状态",
    "eppo_quote": "EPPO datasheet 原文",
    "dpv_text": "DPV 原文",
    "vector_db": "媒介库记录",
    "assay": "引物库可检测",
    "rule": "规则推断",
}

# ---------------------------------------------------------------------------
# strategy definitions -- names follow PVDCDB so the two sites are comparable
# ---------------------------------------------------------------------------
STRATEGIES = [
    {
        "id": "PVDB-S01", "key": "vector_management",
        "name_zh": "媒介昆虫综合治理", "name_en": "Integrated Vector Management",
        "desc_zh": "依据已知传播媒介（蚜虫、粉虱、蓟马、叶蝉等）制定媒介压制与阻断措施。",
        "desc_en": "Vector suppression and transmission blocking based on the recorded vector fauna.",
        "icon": "vector",
    },
    {
        "id": "PVDB-S02", "key": "vector_monitoring",
        "name_zh": "媒介监测与预警", "name_en": "Vector Monitoring",
        "desc_zh": "对田间的媒介种群与带毒率做监测，用于风险预警和防治时机判断。",
        "desc_en": "Field monitoring of vector populations and viruliferous rate for risk warning.",
        "icon": "monitor",
    },
    {
        "id": "PVDB-S03", "key": "tool_sanitation",
        "name_zh": "工具与接触传播消毒", "name_en": "Tool & Contact Sanitation",
        "desc_zh": "针对机械传播/汁液传播的病毒，对刀具、手、农机与操作流程做消毒隔离。",
        "desc_en": "Sanitation and separation of tools, hands and machinery for mechanical/sap transmission.",
        "icon": "tool",
    },
    {
        "id": "PVDB-S04", "key": "roguing_sanitation",
        "name_zh": "清除病株与田间卫生", "name_en": "Roguing & Field Sanitation",
        "desc_zh": "拔除病株、清除杂草与残体，降低田间初侵染源和再侵染压力。",
        "desc_en": "Roguing infected plants and removing weeds/residues to cut inoculum pressure.",
        "icon": "roguing",
    },
    {
        "id": "PVDB-S05", "key": "certified_seed",
        "name_zh": "认证种子与种植材料", "name_en": "Certified Seed & Planting Material",
        "desc_zh": "使用经认证/检验合格的种子、种苗与繁殖材料，从源头切断种传与材料传带。",
        "desc_en": "Use certified, tested seed and planting material to cut seed- and material-borne entry.",
        "icon": "certified",
    },
    {
        "id": "PVDB-S06", "key": "clean_propagation",
        "name_zh": "无病毒繁殖材料", "name_en": "Virus-free Propagation Material",
        "desc_zh": "通过脱毒、组培、热处理或专用采种圃获得无病毒接穗、砧木与种薯。",
        "desc_en": "Virus-free scions, rootstocks and seed tubers via indexing, tissue culture or heat treatment.",
        "icon": "clean",
    },
    {
        "id": "PVDB-S07", "key": "seed_testing",
        "name_zh": "种子批次检测", "name_en": "Seed Lot Testing",
        "desc_zh": "对种子批次做抽样检测（ELISA/PCR/生长试验），决定批次可否播种或调运。",
        "desc_en": "Lot-level seed testing (ELISA/PCR/grow-out) before sowing or movement.",
        "icon": "seed",
    },
    {
        "id": "PVDB-S08", "key": "soil_health",
        "name_zh": "土壤与线虫风险管理", "name_en": "Soil & Nematode Risk Management",
        "desc_zh": "针对土传与线虫传播的病毒，管理土壤、基质、灌溉水与线虫介体。",
        "desc_en": "Management of soil, substrate, irrigation and nematode vectors for soil-borne viruses.",
        "icon": "soil",
    },
    {
        "id": "PVDB-S09", "key": "host_reservoir",
        "name_zh": "寄主与杂草库管理", "name_en": "Host & Weed Reservoir Management",
        "desc_zh": "针对广寄主病毒，清理杂草、自生苗与邻近作物等田间病毒库。",
        "desc_en": "Clear weeds, volunteers and neighbouring crops that act as virus reservoirs.",
        "icon": "reservoir",
    },
    {
        "id": "PVDB-S10", "key": "graft_indexing",
        "name_zh": "嫁接材料测试", "name_en": "Grafting Material Testing",
        "desc_zh": "对嫁接、芽接用接穗与砧木做指示植物或实验室检测，防止嫁接传播。",
        "desc_en": "Indexing scions and rootstocks before grafting to prevent graft-transmitted spread.",
        "icon": "graft",
    },
    {
        "id": "PVDB-S11", "key": "crop_rotation",
        "name_zh": "作物轮作与残茬管理", "name_en": "Crop Rotation & Residue Management",
        "desc_zh": "通过轮作、休闲与残茬处理缩短土壤中病毒/介体的存活窗口。",
        "desc_en": "Rotation, fallow and residue handling to shorten virus/vector survival in soil.",
        "icon": "rotation",
    },
    {
        "id": "PVDB-S12", "key": "diagnostic_surveillance",
        "name_zh": "诊断监测", "name_en": "Diagnostic Surveillance",
        "desc_zh": "以 EPPO 诊断规程、检验记录与可用的 PCR/LAMP 引物做发生监测与确诊。",
        "desc_en": "Surveillance and confirmation using EPPO diagnostic protocols, inspection records and PCR/LAMP assays.",
        "icon": "diagnostic",
    },
]

DETECTION_METHODS = [
    {"key": "pcr", "name_zh": "PCR / RT-PCR", "name_en": "PCR / RT-PCR",
     "desc_zh": "常规终点 PCR，按物种聚合设计引物对，可直接进引物库查看序列与评价。",
     "desc_en": "Endpoint PCR; per-species designed pairs, open in the primer database.", "icon": "pcr"},
    {"key": "qpcr", "name_zh": "qPCR / 实时荧光", "name_en": "qPCR / Real-time",
     "desc_zh": "TaqMan/探针法实时荧光引物，适合定量与低载量样本。",
     "desc_en": "Probe-based real-time assays for quantification and low-titre samples.", "icon": "qpcr"},
    {"key": "lamp", "name_zh": "LAMP 等温扩增", "name_en": "LAMP",
     "desc_zh": "6 引物等温体系，适合田间与基层快速筛查；已按物种生成 7,235 套。",
     "desc_en": "Six-primer isothermal sets for field/point-of-care screening; 7,249 sets.", "icon": "lamp"},
    {"key": "elisa", "name_zh": "ELISA / 血清学", "name_en": "ELISA & Serology",
     "desc_zh": "抗原捕获或 DAS-ELISA，以及 DPV 条目里的抗血清/血清学关系记录。",
     "desc_en": "Antigen-capture/DAS-ELISA plus DPV serology records.", "icon": "elisa"},
    {"key": "hybridization", "name_zh": "核酸杂交", "name_en": "Nucleic Acid Hybridization",
     "desc_zh": "斑点杂交/探针杂交，DPV 条目中记录的方法学证据。",
     "desc_en": "Dot-blot and probe hybridization as recorded in DPV entries.", "icon": "hybrid"},
    {"key": "sequencing", "name_zh": "测序与分子鉴定", "name_en": "Sequencing",
     "desc_zh": "Sanger/高通量测序与序列比对，用于确诊与新病毒鉴定。",
     "desc_en": "Sanger/HTS sequencing and sequence comparison for confirmation.", "icon": "seq"},
    {"key": "eppo_protocol", "name_zh": "EPPO 诊断规程", "name_en": "EPPO Diagnostic Protocol",
     "desc_zh": "EPPO PM 7 系列官方诊断规程；本层只收 datasheet 中可逐字引用者。",
     "desc_en": "EPPO PM 7 diagnostic protocols with verbatim datasheet support.", "icon": "protocol"},
    {"key": "visual", "name_zh": "目视与症状检查", "name_en": "Visual Inspection",
     "desc_zh": "田间症状踏查与入库前目检，作为初筛而非确诊。",
     "desc_en": "Field symptom scouting and pre-entry inspection as a first screen.", "icon": "visual"},
]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def norm(s: str) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().replace("×", " x ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def clean(s: str, limit: int = 420) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)          # markdown images
    s = re.sub(r"\[[^\]]*\]\(#[^)]*\)", "", s)         # DPV reference links
    s = re.sub(r"\d*\]\(#fig\d+\)\)?", "", s)          # broken figure anchors
    s = re.sub(r"\(?\[?Fig\.?[^)]{0,12}\)?", "", s)       # orphan "(Fig. 3" fragments
    s = re.sub(r"\[[0-9,\s*a-z&.-]+\]", "", s)         # bare citations
    s = s.replace("**", "").replace("*", "")
    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+\)", ")", s)
    for _ in range(2):                                 # "(;; )" / "(); ; )" leftovers
        s = re.sub(r"\(\s*[;:, .()]*\s*\)", "", s)
    s = re.sub(r"\s+([,.;:])", r"\1", s)
    s = re.sub(r"\s{2,}", " ", s)
    s = re.sub(r"^[\s,;:.()\-]+", "", s)
    if len(s) > limit:
        cut = s[:limit]
        cut = cut[: cut.rfind(" ")] if " " in cut else cut
        s = cut.rstrip(" ,;") + "…"
    return s.strip()


def sentences(text: str):
    text = re.sub(r"(?m)^#{2,6}\s+.*$", " ", text or "")   # headings are not prose
    text = re.sub(r"\s+", " ", text)
    out = re.split(r"(?<=[.!?])\s+(?=[A-Z(*])", text)
    return [s.strip() for s in out if s.strip()]


def first_sentence(text: str, needle=None, limit: int = 420) -> str:
    if not text:
        return ""
    ss = sentences(text)
    if needle:
        rx = re.compile(needle, re.I)
        for s in ss:
            if rx.search(s):
                return clean(s, limit)
    return clean(ss[0] if ss else text, limit)


def dpv_section(text: str, heading: str) -> str:
    pat = re.compile(
        r"^###\s+" + re.escape(heading) + r"\s*$\r?\n(.*?)(?=^###\s|\Z)",
        re.S | re.M,
    )
    m = pat.search(text)
    return m.group(1).strip() if m else ""


NEG_RE = re.compile(
    r"\b(not|no|never|negative|failed|unable|absence of)\b[^.]{0,90}\b(seed|seed-?borne|seed-?transmitted)",
    re.I,
)
POS_SEED_RE = re.compile(r"\b(transmitted|transmission|borne)\b[^.]{0,80}\b(seed|seedling)", re.I)
POS_GRAFT_RE = re.compile(r"\b(transmitted|transmission)\b[^.]{0,80}\bgraft", re.I)
NEMATODE_RE = re.compile(r"xiphinema|longidorus|paratrichodorus|trichodorus|nematod|meloidogyne|heterodera|globodera", re.I)
VECTOR_WORD_RE = re.compile(
    r"aphid|whitefl|thrip|leafhopper|planthopper|treehopper|mite|beetle|mealybug|psyllid|"
    r"nematode|fungus|fungi|pollen|vector|transmitted by|transmission by", re.I)
SENT_NEG_RE = re.compile(r"\b(not|no|never|failed|unable|free of|absent|neither)\b", re.I)



SOIL_RE = re.compile(
    r"(?:\b(?:is|are|be|being|probably|possibly|believed|reported)\b[^.]{0,30}\bsoil-?borne\b)"
    r"|(?:(?:^|;|,|\band\b|\bbut\b)\s*soil-?borne\b)",
    re.I,
)
SOIL_EXCLUDE_RE = re.compile(
    r"\b(several|some|other|including|resembl|related to|similar to|unconfirmed)\b", re.I
)


def pick_soil(src: str, limit: int = 420) -> str:
    """A soil-borne statement about *this* virus, not a neighbour in a list."""
    if not src:
        return ""
    for s in sentences(src):
        if len(s) > 260:
            continue
        if SENT_NEG_RE.search(s) or SOIL_EXCLUDE_RE.search(s):
            continue
        if SOIL_RE.search(s):
            return clean(s, limit)
    return ""

def pick_sentence(src: str, want, avoid_neg: bool = True, limit: int = 420) -> str:
    """First sentence matching ``want`` that is not a negation."""
    if not src:
        return ""
    rx = want if hasattr(want, "search") else re.compile(want, re.I)
    for s in sentences(src):
        if rx.search(s) and not (avoid_neg and SENT_NEG_RE.search(s)):
            return clean(s, limit)
    return ""


def dpv_flags(text: str) -> dict:
    seed = dpv_section(text, "Transmission through Seed")
    graft = dpv_section(text, "Transmission by Grafting")
    vector = dpv_section(text, "Transmission by Vectors")
    control = dpv_section(text, "Ecology and Control")
    serology = dpv_section(text, "Serology")
    hybrid = dpv_section(text, "Nucleic Acid Hybridization")
    low_all = text.lower()

    seed_positive = bool(seed) and bool(POS_SEED_RE.search(seed)) and not bool(NEG_RE.search(seed))
    graft_positive = bool(graft) and bool(POS_GRAFT_RE.search(graft)) and not bool(NEG_RE.search(graft))

    def find_sentence(src, needle):
        if not src:
            return ""
        rx = re.compile(needle, re.I)
        for s in sentences(src):
            if rx.search(s):
                return clean(s)
        return ""

    # Prose that never contains a heading: section bodies only.  Using the
    # whole file let a sentence run across "### Main Diseases" boundaries.
    prose = " ".join(x for x in (
        dpv_section(text, "Introduction"),
        dpv_section(text, "Host Range and Symptomatology"),
        dpv_section(text, "Notes"),
        vector, seed, graft, dpv_section(text, "Transmission by Dodder"),
    ) if x)
    mech = pick_sentence(prose, r"mechanic(al|ally) (transmit|inocul)|sap[- ]transmi|contact[- ]transmi")
    soil = pick_soil(prose)
    virus_free = pick_sentence(control, r"virus[- ]free|clean planting|clean propagation|indexing|heat treatment")
    roguing = pick_sentence(control, r"rogu|weed|sanit|eradica")
    rotation = pick_sentence(prose, r"crop rotation|rotation")
    reservoir = pick_sentence(prose, r"weed|volunteer|reservoir|overwinter")

    return {
        "vector_text": pick_sentence(vector, VECTOR_WORD_RE),
        "seed_text": pick_sentence(seed, POS_SEED_RE, avoid_neg=True),
        "seed_positive": seed_positive,
        "seed_negative": bool(seed) and not seed_positive,
        "graft_text": pick_sentence(graft, POS_GRAFT_RE, avoid_neg=True) or (clean(graft) if graft else ""),
        "graft_positive": graft_positive,
        "mech_text": mech,
        "soil_text": soil,
        "control_text": first_sentence(control) if control else "",
        "virus_free_text": virus_free,
        "roguing_text": roguing,
        "rotation_text": rotation,
        "reservoir_text": reservoir,
        "serology_text": pick_sentence(serology, r".") if serology else "",
        "hybrid_text": pick_sentence(hybrid, r".") if hybrid else "",
        "has_mech": bool(mech),
        "has_soil": bool(soil),
        "has_rotation": bool(rotation),
        "has_weed": bool(reservoir),
        "has_virus_free": bool(virus_free),
        "has_roguing": bool(roguing),
        "filesize": len(text),
    }


class DSU:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


# ---------------------------------------------------------------------------
# loaders
# ---------------------------------------------------------------------------
def main() -> int:
    if not CONTROL_JSON.exists():
        print(f"missing {CONTROL_JSON}", file=sys.stderr)
        return 2

    dsu = DSU()
    names_by_entity = defaultdict(set)
    PREF = {"common": set(), "dpv": set(), "vector": set()}

    def new_entity():
        return {
            "names": set(), "ictv": "", "family": "", "genus": "",
            "eppo": set(), "dpv": None,
            "primers": Counter(), "primer_pairs": defaultdict(set), "lamp": 0,
            "vectors": set(), "modes": set(), "vector_rels": 0,
            "hosts": 0, "records": {},
        }

    entities = defaultdict(new_entity)

    def touch(name: str):
        n = norm(name)
        if not n:
            return None
        return dsu.find(n)

    def group(names):
        ns = [norm(x) for x in names if x and norm(x)]
        for x in ns[1:]:
            dsu.union(ns[0], x)

    # ---- crosswalk -------------------------------------------------------
    crosswalk = {}
    with open(CROSSWALK, encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            ictv = (row.get("ictv_name") or "").strip()
            if not ictv:
                continue
            group([ictv])
            crosswalk[norm(ictv)] = row

    # ---- primer rows -----------------------------------------------------
    primer_rows = 0
    with open(PRIMER_TSV, encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            sp = (row.get("Species") or "").strip()
            if not sp:
                continue
            group([sp])
            key = ("primer", norm(sp))
            typ = (row.get("Type") or "").strip().lower()
            pid = (row.get("Pair_ID") or "").strip()
            tile = (row.get("Tile_ID") or "").strip()
            primer_rows += 1
            ent = entities[dsu.find(norm(sp))]
            ent["names"].add(sp)
            ent["primers"][typ] += 1
            if typ in ("pcr", "qpcr"):
                ent["primer_pairs"][typ + "_ids"].add(pid or f"row{primer_rows}")
            elif typ == "tiled":
                ent["primer_pairs"]["tiled_ids"].add(tile or pid or f"row{primer_rows}")
            elif typ == "degenerate":
                ent["primer_pairs"]["deg_ids"].add(pid or f"row{primer_rows}")

    # ---- LAMP sets -------------------------------------------------------
    lamp_rows = 0
    if LAMP_TSV.exists():
        with open(LAMP_TSV, encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                sp = (row.get("species") or "").strip()
                if not sp or (row.get("rank") or "").strip() not in ("", "1"):
                    continue
                group([sp])
                ent = entities[dsu.find(norm(sp))]
                ent["names"].add(sp)
                ent["lamp"] += 1
                lamp_rows += 1

    # ---- host range ------------------------------------------------------
    host_rows = 0
    with open(HOST_TSV, encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            sp = (row.get("Species") or "").strip()
            if not sp:
                continue
            group([sp])
            try:
                n = int(row.get("Num_Hosts") or 0)
            except ValueError:
                n = 0
            ent = entities[dsu.find(norm(sp))]
            ent["names"].add(sp)
            ent["hosts"] = max(ent["hosts"], n)
            host_rows += 1

    # ---- EPPO gallery ----------------------------------------------------
    eppo_rows = 0
    eppo = json.load(open(EPPO_JSON, encoding="utf-8"))
    for row in eppo:
        code = (row.get("code") or "").strip()
        group([row.get("virus"), row.get("virus_latin"), row.get("virus_ictv"), code])
        if not code:
            continue
        eppo_rows += 1
        for cand in (row.get("virus"), row.get("virus_latin"), row.get("virus_ictv")):
            if not cand:
                continue
            ent = entities[dsu.find(norm(cand))]
            ent["eppo"].add(code)
            PREF["common"].add(norm(cand))
            ent["names"].add(cand)
            ictv = (row.get("virus") or "").strip()
            if ictv and not ent["ictv"]:
                ent["ictv"] = ictv

    # ---- vector database -------------------------------------------------
    vv = json.load(open(VECTOR_JSON, encoding="utf-8"))
    vector_rows = 0
    for row in vv.get("viruses") or []:
        canon = (row.get("canonical_name") or "").strip()
        ictv = (row.get("ictv_name") or "").strip()
        aliases = [canon, ictv] + list(row.get("matched_names") or [])
        aliases = [a for a in aliases if a]
        if not aliases:
            continue
        group(aliases)
        ent = entities[dsu.find(norm(aliases[0]))]
        for a in aliases:
            ent["names"].add(a)
        if ictv and not ent["ictv"]:
            ent["ictv"] = ictv
        if row.get("family") and not ent["family"]:
            ent["family"] = row["family"]
        if row.get("genus") and not ent["genus"]:
            ent["genus"] = row["genus"]
        PREF["vector"].add(norm(canon))
        rels = row.get("relationships") or []
        ent["vector_rels"] = max(ent["vector_rels"], len(rels))
        for v in row.get("vectors") or []:
            if v:
                ent["vectors"].add(v)
        for m in row.get("transmission_modes") or []:
            if m:
                ent["modes"].add(m)
        vector_rows += 1

    # ---- DPV entries -----------------------------------------------------
    dpv_rows = 0
    for path in sorted(DPV_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^#####\s+Species:\s*(.+?)(?:\s*\|\s*Acronym:.*)?$", text, re.M)
        if not m:
            continue
        sp = m.group(1).strip()
        if not sp or sp.startswith("|"):
            continue
        fam = re.search(r"^#####\s+Family:\s*(.+)$", text, re.M)
        gen = re.search(r"^#####\s+Genus:\s*(.+)$", text, re.M)
        group([sp])
        ent = entities[dsu.find(norm(sp))]
        ent["names"].add(sp)
        PREF["dpv"].add(norm(sp))
        ent["family"] = ent["family"] or (fam.group(1).strip() if fam else "")
        ent["genus"] = ent["genus"] or (gen.group(1).strip() if gen else "")
        ent["dpv"] = {
            "file": path.name,
            "flags": dpv_flags(text),
        }
        dpv_rows += 1

    # ---- control evidence records ---------------------------------------
    control = json.load(open(CONTROL_JSON, encoding="utf-8"))
    rec_rows = 0
    for rec in control.get("records") or []:
        virus = (rec.get("virus") or "").strip()
        if not virus:
            continue
        group([virus])
        ent = entities[dsu.find(norm(virus))]
        ent["names"].add(virus)
        code = (rec.get("eppo_code") or "").strip()
        if code:
            ent["eppo"].add(code)
        cat = rec.get("method_category") or ""
        cls = (rec.get("evidence_class") or "").strip()
        conf = (rec.get("confidence") or "").strip()
        if cls == "official_status" or conf == "official_status":
            tier = "official_status"
        elif cls == "datasheet_quote":
            tier = "eppo_quote"
        elif cls == "in_silico_design":
            tier = "design"
        elif "keyword" in cls:
            tier = "keyword"
        else:
            tier = "review"
        cur = ent["records"].get(cat)
        rank = {"official_status": 5, "eppo_quote": 4, "review": 3, "keyword": 2, "design": 1}.get(tier, 0)
        if not cur or rank > cur["_rank"]:
            ent["records"][cat] = {
                "_rank": rank,
                "_tier": tier,
                "evidence_class": cls,
                "confidence": conf,
                "action_text": clean(rec.get("action_text"), 360),
                "reference": rec.get("reference") or "",
                "url": rec.get("url") or "",
                "eppo_code": code,
                "method_label": rec.get("method_label") or "",
            }
        rec_rows += 1

    # ---- finalize entities ----------------------------------------------
    # Each key in ``entities`` is visited exactly once, so counters are summed
    # once; never merge an entity that has already absorbed another one.
    merged = {}
    for key, ent in entities.items():
        root = dsu.find(key)
        tgt = merged.setdefault(root, new_entity())
        tgt["names"] |= ent["names"]
        tgt["eppo"] |= ent["eppo"]
        tgt["vectors"] |= ent["vectors"]
        tgt["modes"] |= ent["modes"]
        tgt["vector_rels"] = max(tgt["vector_rels"], ent["vector_rels"])
        tgt["hosts"] = max(tgt["hosts"], ent["hosts"])
        tgt["lamp"] = max(tgt["lamp"], ent["lamp"])
        tgt["primers"].update(ent["primers"])
        for k, v in ent["primer_pairs"].items():
            tgt["primer_pairs"][k] |= v
        for cat, rec in ent["records"].items():
            cur = tgt["records"].get(cat)
            if not cur or rec["_rank"] > cur["_rank"]:
                tgt["records"][cat] = rec
        if not tgt["dpv"] and ent["dpv"]:
            tgt["dpv"] = ent["dpv"]
        for f in ("ictv", "family", "genus"):
            if not tgt[f] and ent[f]:
                tgt[f] = ent[f]

    def display_name(ent):
        cands = [n for n in ent["names"] if n and not re.fullmatch(r"[A-Z0-9\-]{2,10}", n)]
        if not cands:
            return sorted(ent["names"])[0] if ent["names"] else ""

        def score(n):
            k = norm(n)
            sc = 0
            if k in PREF["common"]:
                sc += 8
            if k in PREF["dpv"]:
                sc += 5
            if k in PREF["vector"]:
                sc += 4
            words = n.replace("-", " ").split()
            if len(words) >= 3:
                sc += 3
            if re.search(r"\b(virus|viroid|satellite|agent|mosaic|mottle|leafroll|stunt|necrosis|ringspot)\b", n, re.I):
                sc += 1
            if re.match(r"^[A-Z][a-z]+ [a-z]+$", n):   # ICTV binomial
                sc -= 2
            return sc

        best = max(cands, key=lambda n: (score(n), -len(n)))
        if best[:1].islower() and not best.lower().startswith("candidatus"):
            best = best[0].upper() + best[1:]
        return best

    rows = []
    for root, ent in merged.items():
        name = display_name(ent)
        if not name:
            continue
        pcr = len(ent["primer_pairs"].get("pcr_ids") or [])
        qpcr = len(ent["primer_pairs"].get("qpcr_ids") or [])
        tiled = len(ent["primer_pairs"].get("tiled_ids") or [])
        deg = len(ent["primer_pairs"].get("deg_ids") or [])
        hosts = ent["hosts"]
        flags = (ent["dpv"] or {}).get("flags") or {}
        rows.append({
            "root": root,
            "name": name,
            "ictv": ent["ictv"],
            "family": ent["family"],
            "genus": ent["genus"],
            "eppo": sorted(ent["eppo"]),
            "primers": {
                "pcr": pcr, "qpcr": qpcr, "tiled": tiled, "degenerate": deg,
                "lamp": ent["lamp"],
                "total": pcr + qpcr + tiled + deg,
            },
            "vectors": sorted(ent["vectors"]),
            "nematode_vectors": sorted(v for v in ent["vectors"] if NEMATODE_RE.search(v)),
            "modes": sorted(ent["modes"]),
            "vector_rels": ent["vector_rels"],
            "hosts": hosts,
            "dpv_file": (ent["dpv"] or {}).get("file", ""),
            "flags": flags,
            "records": ent["records"],
        })

    # ------------------------------------------------------------------
    # strategy assignment
    # ------------------------------------------------------------------
    def best(entries):
        entries = [e for e in entries if e and e.get("evidence")]
        if not entries:
            return None
        entries.sort(key=lambda e: LEVEL_RANK.get(e["conf"], 0), reverse=True)
        return entries[0]

    def add_sig(d, sigs):
        for s in sigs:
            if s:
                d.append(s)

    strategy_map = {s["key"]: {"def": s, "viruses": []} for s in STRATEGIES}

    for r in rows:
        fl = r["flags"]
        recs = r["records"]
        sig = []

        # S01 / S02 -- vector management & monitoring
        if r["vector_rels"] or r["vectors"]:
            ev = fl.get("vector_text") or (
                "Virus–vector database: " + ", ".join(r["vectors"][:6]) if r["vectors"] else ""
            )
            conf = "dpv_text" if fl.get("vector_text") else "vector_db"
            sig.append({
                "conf": conf, "evidence": clean(ev, 300),
                "source": "DPV Transmission by Vectors" if fl.get("vector_text") else "src/tools/plant_insect/virus_vector_merged.json",
            })

            for k in ("vector_management", "vector_monitoring"):
                e = best(sig)
                strategy_map[k]["viruses"].append({**r, "_sig": e})

        # S03 -- tool / contact sanitation
        if fl.get("has_mech"):
            e = {"conf": "dpv_text", "evidence": fl.get("mech_text") or "DPV 记载机械/汁液/接触传播。",
                 "source": "DPV 正文"}
            strategy_map["tool_sanitation"]["viruses"].append({**r, "_sig": e})

        # S04 -- roguing / field sanitation
        ev4 = []
        if fl.get("roguing_text"):
            ev4.append({"conf": "dpv_text", "evidence": fl["roguing_text"],
                        "source": "DPV Ecology and Control"})
        if fl.get("reservoir_text"):
            ev4.append({"conf": "dpv_text", "evidence": fl["reservoir_text"], "source": "DPV 正文"})
        # only datasheet sentences that actually describe a removal/sanitation
        # action belong here -- an A1/A2 listing is a status, not a measure
        ACTION_RE = re.compile(
            r"rogu|destroy|eradica|sanit|disinfect|weed|volunteer|crop residue|fallow|"
            r"remove (infected|symptomatic|affected) (plants?|material|trees?)|clean planting", re.I)
        for cat in ("quarantine", "inspection"):
            rec = recs.get(cat)
            if rec and rec["_tier"] in ("official_status", "eppo_quote") and ACTION_RE.search(rec["action_text"]):
                ev4.append({"conf": "official_status" if rec["_tier"] == "official_status" else "eppo_quote",
                            "evidence": rec["action_text"], "source": "EPPO datasheet"})
        e = best(ev4)
        if e:
            strategy_map["roguing_sanitation"]["viruses"].append({**r, "_sig": e})

        # S05 / S07 -- certified seed / seed lot testing
        ev5 = []
        if fl.get("seed_positive"):
            ev5.append({"conf": "dpv_text", "evidence": fl.get("seed_text") or "DPV 记载种传。",
                        "source": "DPV Transmission through Seed"})
        rec = recs.get("certification")
        if rec and rec["_tier"] in ("official_status", "eppo_quote"):
            ev5.append({"conf": "eppo_quote", "evidence": rec["action_text"], "source": "EPPO datasheet"})
        e = best(ev5)
        if e:
            strategy_map["certified_seed"]["viruses"].append({**r, "_sig": e})
        ev7 = []
        if fl.get("seed_positive"):
            ev7.append({"conf": "dpv_text", "evidence": fl.get("seed_text") or "DPV 记载种传。",
                        "source": "DPV Transmission through Seed"})
        rec = recs.get("sampling") or recs.get("inspection")
        if rec and rec["_tier"] in ("official_status", "eppo_quote"):
            ev7.append({"conf": "eppo_quote", "evidence": rec["action_text"], "source": "EPPO datasheet"})
        e = best(ev7)
        if e:
            strategy_map["seed_testing"]["viruses"].append({**r, "_sig": e})

        # S06 -- clean propagation material
        ev6 = []
        if fl.get("virus_free_text"):
            ev6.append({"conf": "dpv_text", "evidence": fl["virus_free_text"], "source": "DPV Ecology and Control"})
        if fl.get("graft_positive"):
            ev6.append({"conf": "dpv_text", "evidence": fl.get("graft_text") or "DPV 记载嫁接传播。",
                        "source": "DPV Transmission by Grafting"})
        rec = recs.get("certification")
        if rec and rec["_tier"] in ("official_status", "eppo_quote"):
            ev6.append({"conf": "eppo_quote", "evidence": rec["action_text"], "source": "EPPO datasheet"})
        e = best(ev6)
        if e:
            strategy_map["clean_propagation"]["viruses"].append({**r, "_sig": e})

        # S08 / S11 -- soil & nematode / rotation
        ev8 = []
        if r["nematode_vectors"]:
            ev8.append({"conf": "vector_db",
                        "evidence": "Nematode vector(s): " + ", ".join(r["nematode_vectors"][:5]),
                        "source": "src/tools/plant_insect/virus_vector_merged.json"})
        if fl.get("soil_text"):
            ev8.append({"conf": "dpv_text", "evidence": fl["soil_text"], "source": "DPV 正文"})
        e = best(ev8)
        if e:
            strategy_map["soil_health"]["viruses"].append({**r, "_sig": e})
        ev11 = []
        if fl.get("rotation_text"):
            ev11.append({"conf": "dpv_text", "evidence": fl["rotation_text"], "source": "DPV 正文"})
        if r["nematode_vectors"]:
            ev11.append({"conf": "vector_db",
                         "evidence": "Nematode vector(s) " + ", ".join(r["nematode_vectors"][:4]) + " → 轮作/休闲可缩短介体存活窗口。",
                         "source": "src/tools/plant_insect/virus_vector_merged.json"})
        elif fl.get("soil_text"):
            ev11.append({"conf": "dpv_text",
                         "evidence": fl["soil_text"] + " → 轮作与残茬管理适用。",
                         "source": "DPV 正文"})
        e = best(ev11)
        if e:
            strategy_map["crop_rotation"]["viruses"].append({**r, "_sig": e})

        # S09 -- host & weed reservoir
        ev9 = []
        if r["hosts"] >= 10:
            ev9.append({"conf": "rule",
                        "evidence": f"宿主范围记录 {r['hosts']} 种宿主 → 需管理田间与周边病毒库（宿主范围规则）。",
                        "source": "data/site/host_analysis/virus_host_range.tsv"})
        if fl.get("has_weed") and fl.get("reservoir_text"):
            ev9.append({"conf": "dpv_text", "evidence": fl["reservoir_text"], "source": "DPV 正文"})
        e = best(ev9)
        if e:
            strategy_map["host_reservoir"]["viruses"].append({**r, "_sig": e})

        # S10 -- grafting material testing
        ev10 = []
        if fl.get("graft_text"):
            ev10.append({"conf": "dpv_text", "evidence": fl["graft_text"],
                         "source": "DPV Transmission by Grafting"})
        rec = recs.get("certification")
        if rec and rec["_tier"] in ("official_status", "eppo_quote"):
            ev10.append({"conf": "eppo_quote", "evidence": rec["action_text"], "source": "EPPO datasheet"})
        if fl.get("virus_free_text") and re.search(r"index", fl["virus_free_text"], re.I):
            ev10.append({"conf": "dpv_text", "evidence": fl["virus_free_text"],
                         "source": "DPV Ecology and Control"})
        e = best(ev10)
        if e:
            strategy_map["graft_indexing"]["viruses"].append({**r, "_sig": e})

        # S12 -- diagnostic surveillance
        ev12 = []
        DETECT_RE = re.compile(r"diagnos|detect|test|inspect|survey|sampl|monitor|identif", re.I)
        for cat in ("diagnostic_protocol", "inspection"):
            rec = recs.get(cat)
            if rec and rec["_tier"] in ("official_status", "eppo_quote") and DETECT_RE.search(rec["action_text"]):
                ev12.append({
                    "conf": "official_status" if rec["_tier"] == "official_status" else "eppo_quote",
                    "evidence": rec["action_text"], "source": "EPPO datasheet",
                })
        if r["primers"]["pcr"] + r["primers"]["qpcr"] + r["primers"]["lamp"] > 0 and r["eppo"]:
            ev12.append({
                "conf": "assay",
                "evidence": f"有 EPPO code 且引物库含 {r['primers']['pcr']+r['primers']['qpcr']} 对 PCR/qPCR、{r['primers']['lamp']} 套 LAMP，可支撑监测采样。",
                "source": "data/site/primers + designed_lamp",
            })
        e = best(ev12)
        if e:
            strategy_map["diagnostic_surveillance"]["viruses"].append({**r, "_sig": e})

    # ------------------------------------------------------------------
    # emit strategies
    # ------------------------------------------------------------------
    def ictv_ok(name: str, ictv: str) -> str:
        if not ictv or norm(ictv) == norm(name):
            return ""
        return ictv if re.match(r"^[A-Z][a-z]+\b", ictv) else ""

    def slim_virus(r, sig):
        return {
            "n": r["name"],
            "i": ictv_ok(r["name"], r["ictv"]),
            "f": r["family"],
            "e": r["eppo"][0] if r["eppo"] else "",
            "p": r["primers"]["pcr"] + r["primers"]["qpcr"],
            "t": r["primers"]["tiled"],
            "l": r["primers"]["lamp"],
            "v": len(r["vectors"]),
            "h": r["hosts"],
            "m": "; ".join(r["modes"][:2]),
            "c": sig["conf"],
            "x": sig["evidence"],
            "s": sig["source"],
        }

    strategies_out = []
    for s in STRATEGIES:
        bucket = strategy_map[s["key"]]
        seen = {}
        for r in bucket["viruses"]:
            key = r["root"]
            cur = seen.get(key)
            if not cur or LEVEL_RANK.get(r["_sig"]["conf"], 0) > LEVEL_RANK.get(cur["_sig"]["conf"], 0):
                seen[key] = r
        vir = list(seen.values())
        vir.sort(key=lambda r: (-LEVEL_RANK.get(r["_sig"]["conf"], 0), -r["primers"]["total"], r["name"].lower()))
        conf_counts = Counter(r["_sig"]["conf"] for r in vir)
        fam_counts = Counter(r["family"] for r in vir if r["family"])
        vec_counts = Counter(v for r in vir for v in r["vectors"])
        strategies_out.append({
            **{k: v for k, v in s.items() if k != "icon"},
            "icon": s["icon"],
            "virus_count": len(vir),
            "relation_count": len(vir),
            "confidence_counts": dict(conf_counts),
            "top_families": [{"name": k, "n": n} for k, n in fam_counts.most_common(4)],
            "top_vectors": [{"name": k, "n": n} for k, n in vec_counts.most_common(5)],
            "evidence_sources": sorted({r["_sig"]["source"] for r in vir}),
            "viruses": [slim_virus(r, r["_sig"]) for r in vir],
        })

    # ------------------------------------------------------------------
    # detection payload
    # ------------------------------------------------------------------
    total_pcr = sum(r["primers"]["pcr"] for r in rows)
    total_qpcr = sum(r["primers"]["qpcr"] for r in rows)
    total_lamp = sum(r["primers"]["lamp"] for r in rows)
    species_pcr = sum(1 for r in rows if r["primers"]["pcr"])
    species_qpcr = sum(1 for r in rows if r["primers"]["qpcr"])
    species_lamp = sum(1 for r in rows if r["primers"]["lamp"])
    species_primers = sum(1 for r in rows if r["primers"]["pcr"] or r["primers"]["qpcr"])

    rec_stats = control.get("stats", {})
    by_cat = rec_stats.get("by_category", {})

    def cat_stat(key):
        v = by_cat.get(key) or {}
        return {"records": v.get("records", 0), "viruses": v.get("viruses", 0),
                "coverage_level": v.get("coverage_level", "none")}

    det_methods = []
    for md in DETECTION_METHODS:
        item = dict(md)
        if md["key"] == "pcr":
            item.update({"pairs": total_pcr, "species": species_pcr, "source": "data/site/primers/primer_reference.tsv",
                         "link": "/primers/", "tier": "design"})
        elif md["key"] == "qpcr":
            item.update({"pairs": total_qpcr, "species": species_qpcr, "source": "data/site/primers/primer_reference.tsv",
                         "link": "/primers/", "tier": "design"})
        elif md["key"] == "lamp":
            item.update({"pairs": total_lamp, "species": species_lamp, "source": "src/tools/virus_primer/designed_lamp",
                         "link": "/primers/", "tier": "design"})
        elif md["key"] == "elisa":
            st = cat_stat("elisa")
            item.update({"pairs": st["records"], "species": st["viruses"], "source": "src/tools/coverage_audit/out/assertions",
                         "link": "/literature/", "tier": "review"})
        elif md["key"] == "hybridization":
            n = sum(1 for r in rows if r["flags"].get("hybrid_text"))
            item.update({"pairs": n, "species": n, "source": "src/knowledge/rag/databases/dpv_md",
                         "link": "/literature/", "tier": "dpv"})
        elif md["key"] == "sequencing":
            st = cat_stat("sequencing")
            item.update({"pairs": st["records"], "species": st["viruses"], "source": "src/tools/coverage_audit/out/assertions",
                         "link": "/reference/", "tier": "review"})
        elif md["key"] == "eppo_protocol":
            st = cat_stat("diagnostic_protocol")
            item.update({"pairs": st["records"], "species": st["viruses"], "source": "EPPO datasheet",
                         "link": "https://gd.eppo.int/standards/PM7/", "tier": "eppo"})
        elif md["key"] == "visual":
            st = cat_stat("visual_inspection")
            item.update({"pairs": st["records"], "species": st["viruses"], "source": "EPPO datasheet",
                         "link": "/photos/", "tier": "eppo"})
        det_methods.append(item)

    det_viruses = []
    for r in rows:
        p = r["primers"]
        has_sero = bool(r["flags"].get("serology_text"))
        has_hyb = bool(r["flags"].get("hybrid_text"))
        has_ep = bool(r["records"].get("diagnostic_protocol") or r["records"].get("inspection"))
        if not (p["pcr"] + p["qpcr"] + p["lamp"] or has_sero or has_hyb or has_ep):
            continue
        det_viruses.append({
            "n": r["name"],
            "i": ictv_ok(r["name"], r["ictv"]),
            "f": r["family"],
            "e": r["eppo"][0] if r["eppo"] else "",
            "p": p["pcr"] + p["qpcr"],
            "l": p["lamp"],
            "s": 1 if has_sero else 0,
            "h": 1 if has_hyb else 0,
            "g": 1 if has_ep else 0,
        })
    det_viruses.sort(key=lambda x: (-(2 * x["g"] + x["s"]), -x["p"], -x["l"], x["n"].lower()))

    out = {
        "schema": "control-strategies/1",
        "generated": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "base": {
            "control_index_generated": control.get("generated"),
            "control_records": len(control.get("records") or []),
            "primer_rows": primer_rows,
            "lamp_sets": lamp_rows,
            "dpv_entries": dpv_rows,
            "vector_rows": vector_rows,
            "host_rows": host_rows,
            "eppo_rows": eppo_rows,
        },
        "summary": {
            "strategies": len(strategies_out),
            "relations": sum(s["virus_count"] for s in strategies_out),
            "viruses": len({v["n"] for s in strategies_out for v in s["viruses"]}),
            "primer_pairs": total_pcr + total_qpcr,
            "lamp_sets": total_lamp,
            "primer_species": species_primers,
            "lamp_species": species_lamp,
            "detection_species": len(det_viruses),
            "eppo_codes": rec_stats.get("viruses_with_eppo_code", 0),
            "control_records": len(control.get("records") or []),
        },
        "strategies": strategies_out,
        "detection": {"methods": det_methods, "viruses": det_viruses},
    }

    payload = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    OUT_PUB.write_text(payload, encoding="utf-8")
    OUT_MOD.write_text(payload, encoding="utf-8")

    with open(OUT_AUDIT, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["strategy_id", "key", "virus_count", "official_status", "eppo_quote", "dpv_text", "vector_db", "rule"])
        for s in strategies_out:
            c = s["confidence_counts"]
            w.writerow([s["id"], s["key"], s["virus_count"], c.get("official_status", 0), c.get("eppo_quote", 0),
                        c.get("dpv_text", 0), c.get("vector_db", 0), c.get("rule", 0)])

    print(f"strategies={len(strategies_out)} relations={out['summary']['relations']} viruses={out['summary']['viruses']}")
    for s in strategies_out:
        c = s["confidence_counts"]
        print(f"  {s['id']} {s['name_zh']:12s} n={s['virus_count']:5d} "
              f"[official {c.get('official_status',0)} / eppo {c.get('eppo_quote',0)} / dpv {c.get('dpv_text',0)} / vectordb {c.get('vector_db',0)} / rule {c.get('rule',0)}]")
    print(f"detection: pcr={total_pcr} qpcr={total_qpcr} lamp={total_lamp} species={len(det_viruses)}")
    print(f"wrote {OUT_PUB.relative_to(ROOT)} ({OUT_PUB.stat().st_size/1e6:.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
