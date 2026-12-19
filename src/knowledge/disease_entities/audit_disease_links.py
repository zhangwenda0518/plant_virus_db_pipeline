#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stratified accuracy audit of data/site/disease_index.json.

Design
------
* Link population: 10,830 virus-disease links across 469 disease entities.
* Strata: `source` (literature_pvtext / DPV / EPPO_gallery / literature / EPPO).
* Allocation: proportional to stratum size, but every stratum with >=5 links
  gets at least 5; strata with <5 links are taken as a census; the remainder
  goes to the largest stratum (literature_pvtext).  Total = 150 links.
* A second, independent sample of 40 disease-name entities (not links) is drawn
  to test whether the name itself is a real disease name.
* Seed is fixed at 20261103.  Pools are sorted by a stable key before sampling,
  so the same interpreter produces the same sample.

Verdicts are human judgments (authored 2026-11-03), embedded below as TSV
blocks keyed by a content hash; the script fails if a sampled row has no
judgment, so the published sample can never silently drift.

Usage
-----
  python -I src/knowledge/disease_entities/audit_disease_links.py --dump-sample
  python -I src/knowledge/disease_entities/audit_disease_links.py            # writes JSON
  python -I src/knowledge/disease_entities/audit_disease_links.py --report    # stdout only
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

SEED = 20261103
N_LINKS = 150
N_NAMES = 40
MIN_PER_STRATUM = 5
STRATUM_ORDER = ["literature_pvtext", "DPV", "EPPO", "EPPO_gallery", "literature"]

ROOT = Path(__file__).resolve().parents[1].parent.parent
INDEX_PATH = ROOT / "data" / "site" / "disease_index.json"
OUT_PATH = ROOT / "data" / "site" / "disease_audit.json"


# --------------------------------------------------------------------------
# sampling
# --------------------------------------------------------------------------
def _norm(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"[-_/]", " ", s)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def link_key(rec: dict) -> str:
    raw = "\x1f".join(
        [
            rec["disease_id"],
            rec["name"],
            rec["virus"],
            rec["source"],
            rec.get("doi") or "",
            rec.get("pmid") or "",
            rec.get("ref") or "",
            rec.get("snippet") or "",
        ]
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def load_links() -> list[dict]:
    data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    links = []
    for dis in data["diseases"]:
        dname = dis["name"]
        for v in dis.get("viruses", []):
            rec = {
                "disease_id": dis["disease_id"],
                "name": dname,
                "virus": v.get("virus", ""),
                "source": v.get("source", ""),
                "match": v.get("match", ""),
                "doi": v.get("doi") or "",
                "pmid": v.get("pmid") or "",
                "ref": v.get("ref") or "",
                "snippet": v.get("snippet") or "",
            }
            rec["key"] = link_key(rec)
            rec["_dn"] = _norm(dname)
            rec["_vn"] = _norm(rec["virus"])
            links.append(rec)
    return links


def allocate(counts: dict[str, int], total: int) -> dict[str, int]:
    """Proportional allocation with a floor for small-but-real strata.

    * n < MIN_PER_STRATUM -> census (all rows)
    * n >= MIN_PER_STRATUM -> max(MIN_PER_STRATUM, round(total*n/N))
    * the largest stratum absorbs the rounding difference so the sum is exact
    """
    pop = sum(counts.values())
    alloc: dict[str, int] = {}
    adjustable: list[str] = []
    for src in STRATUM_ORDER:
        n = counts.get(src, 0)
        if n == 0:
            alloc[src] = 0
        elif n < MIN_PER_STRATUM:
            alloc[src] = n
        else:
            alloc[src] = max(MIN_PER_STRATUM, int(round(total * n / pop)))
            adjustable.append(src)
    # clamp and let the largest stratum absorb the remainder
    for src in alloc:
        alloc[src] = min(alloc[src], counts.get(src, 0))
    biggest = max(STRATUM_ORDER, key=lambda s: counts.get(s, 0))
    diff = total - sum(alloc.values())
    if diff:
        alloc[biggest] += diff
    if alloc[biggest] > counts[biggest]:
        raise SystemExit("allocation exceeds population")
    if sum(alloc.values()) != total:
        raise SystemExit("allocation does not sum to total")
    return alloc


def sample_links(links: list[dict]) -> tuple[list[dict], dict]:
    by_src: dict[str, list[dict]] = defaultdict(list)
    for rec in links:
        by_src[rec["source"]].append(rec)
    counts = {s: len(by_src.get(s, [])) for s in STRATUM_ORDER}
    # any unexpected source is still audited as its own stratum
    for s in sorted(by_src):
        if s not in counts:
            counts[s] = len(by_src[s])
            STRATUM_ORDER.append(s)
    alloc = allocate(counts, N_LINKS)
    rng = random.Random(SEED)
    picked: list[dict] = []
    for src in STRATUM_ORDER:
        pool = sorted(by_src.get(src, []), key=lambda r: (r["disease_id"], r["virus"], r["key"]))
        n = alloc[src]
        if n:
            picked.extend(rng.sample(pool, n))
    # keep a deterministic presentation order: stratum order then key
    picked.sort(key=lambda r: (STRATUM_ORDER.index(r["source"]), r["disease_id"], r["virus"], r["key"]))
    design = {
        "strata": {
            s: {
                "population": counts[s],
                "sampled": alloc[s],
                "fraction": round(alloc[s] / counts[s], 6) if counts[s] else None,
                "allocation_rule": (
                    "census (<5)" if 0 < counts[s] < MIN_PER_STRATUM
                    else ("census (0)" if counts[s] == 0 else "proportional, floor 5")
                ),
            }
            for s in STRATUM_ORDER
        },
        "note": (
            "Proportional allocation with a floor of 5 for strata with >=5 links; "
            "strata with <5 links are taken as a census; the largest stratum "
            "(literature_pvtext) absorbs the rounding remainder. Small strata are "
            "therefore deliberately over-sampled (design weights != 1); per-source "
            "precision is reported separately and pooled precision is dominated by "
            "literature_pvtext (138/150 rows)."
        ),
    }
    return picked, design


def sample_names(data: dict) -> list[dict]:
    names = sorted(data["diseases"], key=lambda d: d["disease_id"])
    rng = random.Random(SEED)
    picked = rng.sample(names, min(N_NAMES, len(names)))
    picked.sort(key=lambda d: d["disease_id"])
    out = []
    for d in picked:
        fs = d.get("first_seen") or {}
        out.append(
            {
                "disease_id": d["disease_id"],
                "name": d["name"],
                "confidence": d.get("confidence", ""),
                "n_links": len(d.get("viruses", [])),
                "first_seen_source": fs.get("source", ""),
                "first_seen_ref": fs.get("ref", ""),
                "first_seen_snippet": (fs.get("snippet") or "")[:240],
                "sample_viruses": [v.get("virus", "") for v in d.get("viruses", [])[:3]],
            }
        )
    return out


# --------------------------------------------------------------------------
# human judgments
# --------------------------------------------------------------------------
# key \t verdict \t pattern \t reason   (reason <= 120 chars)
JUDGMENTS = r"""
32f376603cdd146e	weak	truncated	200字符内只见 Sida chlorotic leaf virus 重组句，无 AbMV/病名
9fff816a850c0c06	weak	noncausal_cooccurrence	同句仅列 ACMV/EACMV 等田间检出，无病害表述
4408678db35a3f37	wrong	unrelated_virus	AHSVd 非苹果褪绿叶斑病病原；句述 latent RNA viruses
518449bfba4d185e	wrong	unrelated_virus	SCBV 非香蕉条纹病病原；句为 SCBV 序列多样性
6ce1a65639581152	weak	tautology_virus_name	句子用 BSMV 作纳米模板，未提大麦条纹花叶病
e6f015803a1bcb3a	weak	noncausal_cooccurrence	virome 检出 BYDV PAV，未述大麦黄矮病
cec8c01a1a72b430	wrong	unrelated_virus	BaYMV 不引起大麦黄矮病；句为 7 种 cereal 病毒抗血清筛查
e045260794ea9ed4	wrong	malformed_entity	所挂 Yellow mosaic virus 为泛化实体；句称病原是 BaYMV/BaMMV
a96c8cc423ec47b9	wrong	name_inside_virus_mislink	病名在 BCMV 内被匹配，却挂到同句 CMV；句为黄麻 ELISA
9d4156f2871760c8	wrong	name_inside_virus_mislink	病名在 BCMNV 内被匹配，却挂到同句 AMV；句为多病毒 ELISA
104cf36d247f4708	wrong	unrelated_virus	句未出现 Dendrobium mosaic virus，仅述 BCMV/BCMNV
5840e09ab8e1ef4f	weak	tautology_virus_name	句述 BDMV 侵染与坏死反应，未提 bean dwarf mosaic 病
d6b9b80486a794ad	wrong	name_inside_virus_mislink	病名在 BDMV 内被匹配，却挂到同句 TMV
3a942cb15b1a4d18	weak	genetics_sequence	句为 mastrevirus 系统发育，病名仅在病毒名内
edc6f760320eced6	weak	noncausal_cooccurrence	句为多病毒抗血清检测列名，无 BYMV 致病表述
913e5f371fb4dba4	weak	tautology_virus_name	标题仅称鉴定/检测 BRNV，未述黑莓坏死病
28549298d6798a0f	weak	tautology_virus_name	BMV 作纳米载体，未提雀麦花叶病
e688871e209d074c	weak	tautology_virus_name	句述 CaLCuV 运动蛋白，未提甘蓝曲叶病
3fcbe5440561a39c	supported		明示 CBSD 由 CBSV/UCBSV 引起
0cb1682eaf6913d0	weak	tautology_virus_name	CaMV 19S 启动子用于表达，未提花椰菜花叶病
2e0987a24798f339	weak	tautology_virus_name	CaMV gene I 在昆虫细胞表达，无病害语义
413d4cf304aee8b8	weak	tautology_virus_name	CaMV 重组机制研究，无病害语义
e9619f772a76a054	weak	tautology_virus_name	CaMV 35S 启动子转基因，无花椰菜花叶病表述
6ebeb1eff1ef072f	wrong	unrelated_virus	所挂 ToLCNDV 与花椰菜花叶病无关，句述其 NSP
253e92f57f50560e	wrong	unrelated_virus	ACLSV 非樱桃绿环斑驳病病原；句为 8 病毒 RT-PCR 筛查
c1d29b7e6d8543e9	supported		标题明示新 badnavirus 与 chestnut mosaic disease 关联
945973f5a33c7ef9	weak	tautology_virus_name	句称 ChiLCV 威胁辣椒生产，未出现辣椒曲叶病名
9cb4dac1046f15c9	weak	tautology_virus_name	句为对 CWMV 的抗性，病名仅在病毒名内
e16ba623fa8d0a5b	weak	tautology_virus_name	句称 CCSV 产生类 leprosis 症状，未提柑橘褪绿斑病
1a61c7ece10ae1b7	weak	tautology_virus_name	句为 CYVCV 检测方法，无病害语义
3148339e23125042	weak	tautology_virus_name	句称 CYVCV 为新兴病原，未提柑橘黄脉明化病
e94727bb1d5dc3c1	weak	negative_or_comparison	句仅比较 TRMV 与 ClVMV 的分类关系
1d4e0a352b1c78ab	wrong	name_inside_virus_mislink	病名在 Cowpea mosaic virus 内被匹配，却挂到同句 BCMV
f8f588afbf0c7e43	wrong	name_inside_virus_mislink	病名在 CMV 内被匹配，却挂到同句 BBWV；句为生防试验
2046842ef4877e1b	wrong	name_inside_virus_mislink	病名在 CMV 内被匹配，却挂到同句 CarMV；句为 ELISA 列名
07b60f42789850be	weak	tautology_virus_name	句为化合物抗 TMV/CMV 活性，未提黄瓜花叶病
390292e915893903	weak	tautology_virus_name	句为 CMV 突变体宿主筛选，无病害语义
45f1106be250e758	weak	tautology_virus_name	句述 CMV LS2b 蛋白互作，无病害语义
7185997a803fb481	weak	tautology_virus_name	句为 CMV 基因组 miRNA 互补分析，无病害语义
71b2ab429af9392a	weak	tautology_virus_name	句用 CMV 载体做 DNA 甲基化，无病害语义
7e052477bc35303b	weak	tautology_virus_name	标题仅为 CMV 在 Vigna marina 的首报
88bae5aa290e9cdd	weak	tautology_virus_name	句为抗 CMV 感染的生防激发子，未提病害
eca3d085a969b9ed	weak	tautology_virus_name	句为 CMV 突变体交叉保护，未提黄瓜花叶病
b6fad5c3abf84a96	wrong	name_inside_virus_mislink	病名在 CMV 内被匹配，却挂到同句 EAPV；且句称 CMV 阴性
b0dcae36c209ef24	wrong	negative_or_comparison	句明确 CMV 阴性，所挂 PRSV 亦非黄瓜花叶病病原
dd13d8cb7a23bf01	wrong	name_inside_virus_mislink	病名在 CMV 内被匹配，却挂到同句 PLRV；句称 CMV 阴性
8cff0a9a037a8315	wrong	name_inside_virus_mislink	病名在 CMV 内被匹配，却挂到同句 WMV；句为四病毒 ELISA
c30e5367c7e8eee8	weak	genetics_sequence	句为 polerovirus 序列分析，病名仅在病毒名内
2359573796daec9d	supported		明示 dapple apple 病由 ASSVd 诱导
963c27a8356d3e88	weak	noncausal_cooccurrence	田间样品仅列 EACMV 等检出，无病害表述
c7573d451a2984b4	weak	negative_or_comparison	句以 GFkV 作近缘比较，未述葡萄斑点病
c52bb66fcd66db2d	weak	tautology_virus_name	句述 GRBV 介体，未提葡萄红斑病
24247142a07799ea	wrong	name_inside_virus_mislink	病名在 GBNV 内被匹配，却挂到同句 TSWV；句为生防列名
1726a9b5442395ba	weak	tautology_virus_name	句述 HSVd 在黄瓜/烟草中的功能，无 hop stunt 病
075dc43913b6f68f	wrong	unrelated_virus	ACMV 非印度木薯花叶病病原；句述 ACMV/EACMV 分布
cfc416da0d61bbb4	weak	negative_or_comparison	句为 IYSV 血清学阴性结果，无病害语义
50fe41830a6cdc58	weak	tautology_virus_name	句为抗 LMV 的 eIF4E 等位基因，未提莴苣花叶病
331ef2bd120ecf31	weak	other_disease	MCMV/SCMV 被称为 MLN 病原，非 maize chlorotic mottle 病
00b0675d1246813e	weak	tautology_virus_name	句为 MSV 感染传播模型，未提玉米条纹病
513e5a98804cd780	wrong	name_inside_virus_mislink	病名在 ONMV 内被匹配，却挂到同句 BSMV；句为序列比较
9923461ffd3320db	wrong	name_inside_virus_mislink	病名在 ORSV 内被匹配，却挂到同句 CymMV；句为两病毒检测
453c8dcaf12c926b	wrong	name_inside_virus_mislink	病名在 ORSV 内被匹配，却挂到同句 NeLV；句为三病毒检出
caa731c9ac5c8ae2	wrong	unrelated_virus	MSV 非 Panicum streak 病病原；句为 mastrevirus 进化
a5becd3951ac984c	wrong	invalid_name	实体名 Papaya leaf curl-a 为解析残片，非真实病名
0d1f02b2f00dc5fd	wrong	malformed_entity	所挂病毒名 borne mosaic virus 为解析残片，缺 Pea seed-
bf3e0f6f6972f969	wrong	name_inside_virus_mislink	病名在 PMMoV 内被匹配，却挂到同句 MYSV；句为弱毒株列名
37c3c8f471427150	weak	tautology_virus_name	句述 PMMoV 外壳蛋白互作，未提辣椒轻斑驳病
abf8a41cfa8b73cf	weak	noncausal_cooccurrence	句为 PepMoV/ChiVMV/PVMV 检测区分，无病害表述
7f0ba3af918549b3	wrong	name_inside_virus_mislink	病名在 PepYMV 内被匹配，却挂到同句 GRSV；句为抗血清列名
ba179a2a74a69877	wrong	name_inside_virus_mislink	病名在 Pepper yellows virus 内被匹配，却挂到 PeVYV
1ff1f27d911b11c6	wrong	unrelated_virus	TriMV 引起 Triticum mosaic，非 Plains wheat mosaic
edd3a236c6060f24	weak	negative_or_comparison	句仅比较 TV2 与 PLRV 序列同源性，未提马铃薯卷叶病
67ea11fbf5c6d6b8	wrong	malformed_entity	所挂 Yellow mosaic virus 为泛化实体；句为症状比较
4ed57de309253006	weak	tautology_virus_name	RCNMV 作纳米颗粒，未提红三叶草坏死花叶病
edcd2525286117f4	weak	tautology_virus_name	句为 RCNMV 运动蛋白突变分析，无病害语义
f387f3f21427e01e	weak	tautology_virus_name	RCNMV 作药物递送载体，无病害语义
6dd4f65168cf082e	wrong	name_inside_virus_mislink	病名在 RGDV 内被匹配，却挂到同句 RDV；句为序列比较
a22bd5fc90b19fd8	wrong	name_inside_virus_mislink	病名在 RSV 内被匹配，却挂到同句 RBSDV；句为多病毒列名
ce3dd14af32eb49a	wrong	name_inside_virus_mislink	病名在 RStV 内被匹配，却挂到同句 RHBV；句以 RStV 作对照
2ae4253448f39d71	weak	tautology_virus_name	句述 RSV 诱导 PR4b 抗性，未提水稻条纹病
3c39e40f270d372f	weak	tautology_virus_name	句述 RSV 在飞虱中的宿主因子，无病害语义
c7a1c8d2e1331d1e	weak	tautology_virus_name	句述 DCL2 介导 RSV 抗性，未提水稻条纹病
8b0d5ed4f10dcd9e	wrong	name_inside_virus_mislink	病名在 Rose leaf curl virus 内被匹配，却挂到 Duranta 病毒
c7181ace787c8bf2	weak	negative_or_comparison	句仅比较 PeSV 与 RoYMV 的分类关系
f32a38ad39eac759	wrong	negative_or_comparison	句为引物特异性阴性对照，MYSV 与高粱花叶病无关
5dd889db175bc192	wrong	name_inside_virus_mislink	病名在 SqMV 内被匹配，却挂到同句 CMV；句为西瓜 ELISA
002c9c2ead9fd6ec	weak	tautology_virus_name	标题仅为 SLRSV 在草莓的首报，未述病名
6a51ca3d9095f442	weak	tautology_virus_name	句述 SCMV 侵染后 ROS 基因表达，未提甘蔗花叶病
6b7d99e7cad5d49a	weak	malformed_entity	所挂病毒名含 AOP 残片；句述蛋白互作，无病害语义
bcfd0743e59fe02e	weak	malformed_entity	所挂病毒名带 of 残片；句为 SPCSV 基因组序列
5ec9ff48a40395e6	wrong	name_inside_virus_mislink	病名在 TMGMV 内被匹配，却挂到同句 TMV
316454b3f37759d6	wrong	name_inside_virus_mislink	病名在 TMV 内被匹配，却挂到同句 PVX
3a196a5b1c0ddd2b	weak	tautology_virus_name	句为 TMV 外壳蛋白包装动物病毒载体，无病害语义
4824bebbd756c588	weak	tautology_virus_name	句为 TMV 田间感染检测，未提烟草花叶病
5dbf986529a6b52e	weak	tautology_virus_name	标题为抗 TMV 抑制剂虚拟筛选，无病害语义
60bd3b5fba290fec	weak	tautology_virus_name	句为 TMV 系统扩展转基因实验，无病害语义
69f72704c254e76e	weak	tautology_virus_name	句为 TMV RNA 解旋酶靶点筛选，无病害语义
3a143dec7a220a92	wrong	name_inside_virus_mislink	病名在 TMV 内被匹配，却挂到同句 TuMV；句为多病毒列名
d833097c36b97acf	wrong	name_inside_virus_mislink	病名在 TNV 内被匹配，却挂到同句 BMoV；句为复制抑制
da1cbbccf649a15f	wrong	name_inside_virus_mislink	病名在 TRSV 内被匹配，却挂到同句 ArMV；句为抗体筛查
4b8c769b12b51040	weak	noncausal_cooccurrence	句为越橘 virome 检出 TRSV，无烟草环斑病表述
0f8c22f4506598d7	wrong	name_inside_virus_mislink	病名在 TBSV 内被匹配，却挂到同句 CNV
f9d45840f9694456	wrong	name_inside_virus_mislink	病名在 TBSV 内被匹配，却挂到同句 CyRSV
cce82eb14e408b9c	wrong	name_inside_virus_mislink	病名在 TBSV 内被匹配，却挂到同句 LNSV
13ca83f31d388495	wrong	name_inside_virus_mislink	病名在 ToCV 内被匹配，却挂到同句 OLV；句为七病毒检出
e87cdb468dcd5899	weak	tautology_virus_name	句称 ToCV 为毁灭性病毒，未提番茄褪绿病
c68dfd8e3f7dfd2b	wrong	name_inside_virus_mislink	病名在 TCSV 内被匹配，却挂到同句 CSNV；句为 tospovirus 列名
1160c3c924fde9c1	wrong	unrelated_virus	ToCV 非番茄感染性褪绿病病原（TICV 才是）
0a751b220a784bcf	wrong	name_inside_virus_mislink	病名在 ToMV 内被匹配，却挂到同句 TMV；句为 ELISA
cff42df6e1437313	wrong	name_inside_virus_mislink	病名在 ToMV 内被匹配，却挂到同句 TMV；句为抗血清列名
435eca287c15006b	weak	tautology_virus_name	句为化合物抗 TMV/ToMV/PVX 活性，无病害语义
f36261c1adf1d469	wrong	unrelated_virus	CaLCuV 非番茄斑驳病病原；句述 begomovirus AL2/C2
01471d2169a2aee4	supported		明示 ToMoV 引起矮化、叶斑驳等症状（番茄斑驳病）
33fb676bfc5eaf75	weak	genetics_sequence	句为分离物分类比较，病名仅在病毒名内
126f97bcd314f539	wrong	name_inside_virus_mislink	病名在 tomato ringspot virus 内被匹配，却挂到 Blueberry shock virus
a76765d9a3aa189e	wrong	name_inside_virus_mislink	病名在 TSWV 内被匹配，却挂到同句 CarMV
73cec97a2778b5d3	wrong	name_inside_virus_mislink	病名在 TSWV 内被匹配，却挂到同句 CMV
c0f007cc4e22a3ba	wrong	name_inside_virus_mislink	病名在 TSWV 内被匹配，却挂到同句 GRSV
b517e149f5bd9082	weak	tautology_virus_name	句述蓟马传播 TSWV，未提番茄斑萎病
10a09b156e5902ba	weak	noncausal_cooccurrence	句称 TYLCV/TSWV 在番茄普遍发生，无病害因果
4b575fe1abb542b1	weak	tautology_virus_name	句述 SlGRXC6 在 TYLCV 侵染中的作用，无病害语义
f3725a53195f5ef7	weak	tautology_virus_name	标题为抗 TYLCV 的熊果苷发现，无病害语义
f4607f64818c94e3	wrong	name_inside_virus_mislink	病名在 TYLCV 内被匹配，却挂到同句 CYDV
2eceedff6fa78d4a	supported		明示 RTBV 与 RTSV 共同引起水稻 tungro 病
87936425c8a43be6	weak	tautology_virus_name	句述 TCV 外壳蛋白抑制基因沉默，无病害语义
1c103aa30d0a3502	wrong	name_inside_virus_mislink	病名在 TuMV 内被匹配，却挂到同句 Brassica yellows virus
c988b376b6e3583c	wrong	name_inside_virus_mislink	病名在 TuMV 内被匹配，却挂到同句 Carrot thin leaf virus
cae60d8c999d119b	weak	tautology_virus_name	标题仅为 TuMV 在西洋菜的首报，未述病名
a85a6d992acb2cb6	wrong	name_inside_virus_mislink	病名在 WCSV 内被匹配，却挂到同句 BaMMV
01ad532845e26227	weak	tautology_virus_name	句为 potyvirus 3'NCR 分类，病名仅在病毒名内
94093189fe9858e8	weak	tautology_virus_name	句称 WMV/ZYMV 致严重症状，未明确西瓜花叶病
327bc22e559bea7c	wrong	unrelated_virus	WYMV 非小麦梭条斑花叶病病原；句为 BAK1/eIF4E 突变体
05f8f8cc3d4b851e	weak	tautology_virus_name	句述 WSMV 外壳蛋白运输功能，无病害语义
e5e3479b0eb3c092	wrong	name_inside_virus_mislink	病名在 ZYMV 内被匹配，却挂到同句 AMV；句为白三叶寄主列名
8f730b48280f7619	wrong	name_inside_virus_mislink	病名在 ZYMV 内被匹配，却挂到同句 PRSV；句为多病毒症状评价
337425c2a18d8f28	wrong	negative_or_comparison	句为 SqMV 血清学阴性结果，且与 ZYMV 病无关
00c7e6f4a10abde6	wrong	name_inside_virus_mislink	病名在 ZYMV 内被匹配，却挂到同句 WMV
e97c18f174277d5b	wrong	malformed_entity	所挂 Yellow mosaic virus 为泛化实体；句为 RT-PCR 阴性筛查
f644ef093beef59f	supported		DPV 椰子 cadang-cadang 病毒专页；句述 cadang-cadang 病分布
84c1ba73428b6d13	supported		DPV 胡萝卜红斑驳病毒专页；句述 carrot motley dwarf 病
09f3c4af8ea1c94c	supported		DPV Carrot mottle virus 专页；句述 motley dwarf 病
17ea1b1c899240e6	supported		同上，DPV document 级；病名与页病毒一致
590366a2b5ef1852	supported		DPV 桃花叶病毒专页；句述 peach latent mosaic 病
42d7b8449dc95e7f	supported		EPPO 图注明示 apple russet wart disease，病毒为对应种
d5ba7d4a6b338644	supported		同上，Trichovirus mali 为该病病原
7bea0eb02413d07b	supported		图注明示感染 little cherry disease，病毒为对应种
aa902c6f9e82fc2a	supported		同上，Velarivirus nanoavii 对应该病
5301c18ffbfa4730	supported		图注明示 potato tuber ringspot disease，PVY 坏死株系对应
5b9335ddec855f31	supported		明示 Sharka disease caused by plum pox virus
a6a5b11856650e20	supported		明示 fight against tobacco mosaic disease，TMV-GFP 为 TMV 构建体
"""

# disease_id \t valid|invalid \t reason
NAME_JUDGMENTS = r"""
PVDB-D00016	valid	真实病害名（Apple necrotic mosaic disease）
PVDB-D00028	valid	真实病害名（barley mild mosaic disease）
PVDB-D00038	valid	真实病害名（bean golden yellow mosaic）
PVDB-D00046	valid	真实病害名（bean yellow mosaic）
PVDB-D00059	valid	真实病害名（blackberry chlorotic ringspot）
PVDB-D00061	valid	真实病害名（blackeye cowpea mosaic）
PVDB-D00069	valid	真实病害名（brome streak mosaic）
PVDB-D00074	valid	真实病害名（cacao mild mosaic）
PVDB-D00084	valid	真实病害名（cardamom bushy dwarf）
PVDB-D00092	valid	真实病害名（cassava brown streak）
PVDB-D00097	valid	真实病害名（celery mosaic）
PVDB-D00100	valid	真实病害名（cereal yellow dwarf）
PVDB-D00105	valid	真实病害名（chickpea chlorotic stunt）
PVDB-D00112	valid	真实病害名（chrysanthemum chlorotic mottle）
PVDB-D00125	invalid	裸症状词/截断；真名应为 Peanut clump
PVDB-D00131	valid	真实病害名（cotton blue disease）
PVDB-D00160	valid	真实病害名（eggplant mosaic）
PVDB-D00161	valid	真实病害名（eggplant mottled crinkle）
PVDB-D00165	valid	真实病害名（faba bean necrotic yellows）
PVDB-D00167	valid	真实病害名（freesia leaf necrosis）
PVDB-D00174	valid	真实病害名（grapevine red blotch）
PVDB-D00232	valid	真实病害名（oat blue dwarf）
PVDB-D00233	valid	真实病害名（oat chlorotic stunt）
PVDB-D00248	invalid	-a 为冠词残片，非病名（Papaya leaf curl）
PVDB-D00257	valid	真实病害名（pea early browning）
PVDB-D00261	valid	真实病害名（pea seedborne mosaic）
PVDB-D00268	valid	真实病害名（peach rosette mosaic）
PVDB-D00271	valid	真实病害名（peanut mottle）
PVDB-D00272	valid	真实病害名（peanut spotted wilt）
PVDB-D00316	valid	真实病害名（rice black-streaked dwarf）
PVDB-D00318	valid	真实病害名（rice gall dwarf）
PVDB-D00330	valid	真实病害名（rose leaf curl）
PVDB-D00349	valid	真实病害名（soybean yellow mottle mosaic）
PVDB-D00360	valid	真实病害名（strawberry mottle）
PVDB-D00379	valid	真实病害名（sweet potato leaf curl）
PVDB-D00380	valid	真实病害名（sweetpotato chlorotic stunt）
PVDB-D00390	valid	真实病害名（tobacco ringspot）
PVDB-D00418	valid	真实病害名（tomato spotted wilt）
PVDB-D00430	valid	真实病害名（tropical soda apple mosaic）
PVDB-D00450	valid	真实病害名（watermelon vine decline）
"""


def parse_judgments(block: str, ncols: int, label: str) -> dict[str, tuple]:
    out = {}
    for line in block.strip().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != ncols:
            raise SystemExit(f"{label}: expected {ncols} columns, got {len(parts)}: {line!r}")
        out[parts[0]] = tuple(p.strip() for p in parts[1:])
    return out


def r4(x):
    return None if x is None else round(x, 4)


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> list[float] | None:
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def build_report(args: argparse.Namespace) -> dict:
    data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    links = load_links()
    sampled, design = sample_links(links)
    name_sample = sample_names(data)

    jmap = parse_judgments(JUDGMENTS, 4, "JUDGMENTS")
    nmap = parse_judgments(NAME_JUDGMENTS, 3, "NAME_JUDGMENTS")

    missing = [r["key"] for r in sampled if r["key"] not in jmap]
    if missing and not args.allow_missing:
        raise SystemExit(
            f"{len(missing)} sampled links have no judgment (first: {missing[0]})"
        )
    missing_names = [r["disease_id"] for r in name_sample if r["disease_id"] not in nmap]
    if missing_names and not args.allow_missing:
        raise SystemExit(f"{len(missing_names)} sampled names have no judgment")

    findings = []
    verdicts = Counter()
    per_src = defaultdict(lambda: Counter())
    patterns = Counter()
    pattern_example: dict[str, dict] = {}
    for rec in sampled:
        verdict, pattern, reason = jmap.get(rec["key"], ("unjudged", "", ""))
        verdicts[verdict] += 1
        per_src[rec["source"]][verdict] += 1
        if verdict != "supported" and pattern:
            patterns[pattern] += 1
            pattern_example.setdefault(pattern, rec)
        findings.append(
            {
                "disease_id": rec["disease_id"],
                "name": rec["name"],
                "virus": rec["virus"],
                "source": rec["source"],
                "match": rec["match"],
                "doi": rec["doi"],
                "pmid": rec["pmid"],
                "snippet": rec["snippet"],
                "verdict": verdict,
                "pattern": pattern,
                "reason": reason,
                "key": rec["key"],
            }
        )

    n = len(findings)
    supported = verdicts["supported"]
    judgeable = supported + verdicts["weak"] + verdicts["wrong"] + verdicts["no_snippet"]
    precision = supported / judgeable if judgeable else None
    strict = supported / n if n else None

    by_source = {}
    for src in STRATUM_ORDER:
        c = per_src.get(src, Counter())
        k = c["supported"]
        m = sum(c.values())
        by_source[src] = {
            "population": design["strata"][src]["population"],
            "sampled": m,
            "supported": k,
            "weak": c["weak"],
            "wrong": c["wrong"],
            "no_snippet": c["no_snippet"],
            "precision": round(k / m, 4) if m else None,
            "precision_ci95": wilson_ci(k, m),
        }

    # design-weighted estimate of supported links in the whole population
    weighted = 0.0
    for src, s in by_source.items():
        if s["sampled"] and s["precision"] is not None:
            weighted += s["population"] * s["supported"] / s["sampled"]
        elif s["population"] == 0:
            pass
    weighted_precision = weighted / sum(s["population"] for s in by_source.values()) if weighted else None
    weighted_lenient = 0.0
    for src, s in by_source.items():
        if s["sampled"]:
            weighted_lenient += s["population"] * (s["supported"] + s["weak"]) / s["sampled"]
    lenient_precision_pop = weighted_lenient / sum(s["population"] for s in by_source.values())

    # scenario: drop the dominant literature_pvtext stratum entirely
    pv_sources = {"DPV", "EPPO", "EPPO_gallery", "literature"}
    kept_diseases = [
        d for d in data["diseases"]
        if any(v.get("source") in pv_sources for v in d.get("viruses", []))
    ]
    kept_links = sum(
        1 for d in data["diseases"] for v in d.get("viruses", [])
        if v.get("source") in pv_sources
    )
    kept_viruses = {
        v.get("virus") for d in data["diseases"] for v in d.get("viruses", [])
        if v.get("source") in pv_sources
    }

    # name judgments
    names_findings = []
    nv = Counter()
    for rec in name_sample:
        verdict, reason = nmap.get(rec["disease_id"], ("unjudged", ""))
        nv[verdict] += 1
        names_findings.append(dict(rec, verdict=verdict, reason=reason))

    error_patterns = []
    pat_labels = {
        "tautology_virus_name": "病名仅作为同名病毒名前缀出现，无独立病害语义",
        "name_inside_virus_mislink": "病名在病毒名内被匹配，却挂到同句另一病毒（多病毒列举）",
        "unrelated_virus": "所挂病毒与病害无已知病原关系（异病毒/近名混淆）",
        "negative_or_comparison": "句为阴性检测或仅作分类比较，不支持该关联",
        "noncausal_cooccurrence": "同句/同摘要共现但无因果或关联表述",
        "malformed_entity": "病毒名/病名为解析残片或泛化实体",
        "genetics_sequence": "基因功能/系统发育/序列类句子，无病害语义",
        "invalid_name": "病名本身不是真实病名（症状词/泛化/截断）",
        "other_disease": "句子指向另一病害（如 MLN），非本条病害",
        "truncated": "snippet 200 字符截断，病名与病毒均不可见",
        "document_cross_sentence": "document 级跨句关联，摘要内多病毒/多病名",
        "animal_virus": "动物/人类病毒误挂植物病害",
        "ambiguous_pronoun": "snippet 只用 the/this disease，未出现病名",
    }
    for pat, cnt in patterns.most_common():
        ex = pattern_example[pat]
        error_patterns.append(
            {
                "pattern": pat,
                "label": pat_labels.get(pat, pat),
                "count": cnt,
                "example": f'{ex["disease_id"]} | {ex["name"]} | {ex["virus"]} | {ex["source"]} | {ex["snippet"][:150]}',
                "example_verdict": jmap.get(ex["key"], ("", "", ""))[0],
                "example_reason": jmap.get(ex["key"], ("", "", ""))[2],
            }
        )

    stats = {
        "links_sampled": n,
        "supported": supported,
        "weak": verdicts["weak"],
        "wrong": verdicts["wrong"],
        "no_snippet": verdicts["no_snippet"],
        "precision_definition": (
            "precision_point = supported/(supported+weak+wrong+no_snippet); "
            "strict_precision = supported/links_sampled; equal here because "
            "no_snippet=0. lenient_precision = (supported+weak)/links_sampled."
        ),
        "ci_method": "Wilson score interval, 95%",
        "precision_point": r4(precision),
        "precision_ci95": wilson_ci(supported, judgeable),
        "strict_precision": r4(strict),
        "strict_precision_ci95": wilson_ci(supported, n),
        "lenient_precision": r4((supported + verdicts["weak"]) / n if n else None),
        "estimated_supported_links": int(round(weighted)),
        "estimated_population_precision": r4(weighted_precision if weighted_precision else None),
        "by_source": by_source,
        "names_sampled": len(name_sample),
        "names_valid": nv["valid"],
        "names_invalid": nv["invalid"],
        "names_uncertain": nv.get("uncertain", 0),
        "scenarios": {
            "drop_literature_pvtext": {
                "links_remaining": kept_links,
                "diseases_remaining": len(kept_diseases),
                "unique_viruses_remaining": len(kept_viruses),
                "share_of_current_links": r4(kept_links / len(links)),
                "note": "剔除该来源后仅剩 DPV/EPPO_gallery/literature 的链接，无法支撑 469 名",
            },
            "keep_supported_only": {
                "estimated_links": int(round(weighted)),
                "estimated_share": r4(weighted_precision),
                "note": "按支持层精度外推；可用于发布的最小集合",
            },
            "keep_supported_plus_weak": {
                "estimated_links": int(round(weighted_lenient)),
                "estimated_share": r4(lenient_precision_pop),
                "note": "宽松口径（含仅共现但病原关系成立的 weak）",
            },
        },
    }

    report = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "seed": SEED,
        "sample_design": {
            "population_links": len(links),
            "population_diseases": len(data["diseases"]),
            "link_sample": f"stratified by source, n={N_LINKS}, seed={SEED}, "
            f"floor {MIN_PER_STRATUM} per stratum with >=5 links, census for <5",
            "name_sample": f"simple random sample of disease entities, n={N_NAMES}, seed={SEED}",
            "python": sys.version.split()[0],
            "index_generated": data.get("generated"),
            "allocation": design,
        },
        "stats": stats,
        "findings": findings,
        "name_findings": names_findings,
        "error_patterns": error_patterns,
        "recommendations": RECOMMENDATIONS,
    }
    return report


RECOMMENDATIONS = [
    {
        "id": "R1",
        "action": "阻断病名=病毒名词干的同义自证链接",
        "detail": (
            "若归一化病名出现在病毒名内部（如 'Abutilon mosaic' ⊂ 'Abutilon mosaic virus'），"
            "仅当 snippet 在病毒名之外再次出现该病名，且句中出现 caused by / associated with / "
            "infected with / symptom 之一时才记 supported；否则降级为 weak 或丢弃。"
        ),
        "regex_sketch": r"(?i)\b(caused by|associated with|infected (?:by|with)|induced by|"
        r"incited by|responsible for)\b",
    },
    {
        "id": "R2",
        "action": "文献来源加因果门控（sentence 级）",
        "detail": (
            "literature_pvtext 的 10,658 条 sentence 链接中大量只是病毒名共现（检测/序列/系统发育）。"
            "对 sentence 级链接要求因果/关联短语或病害症状词紧邻病名；否则标 candidate_sentence。"
        ),
        "regex_sketch": r"(?i)\b(causes?|causing|caused|causal agent|associated|infection|"
        r"symptom|susceptib\w*|resistan\w*)\b",
    },
    {
        "id": "R3",
        "action": "document 级链接单独降权",
        "detail": (
            "match='document' 共 170 条（DPV 47 + EPPO_gallery 8 + literature_pvtext 115），"
            "无同句证据。发布时将 document 链接标为 'candidate'，不计入 precision 分子；"
            "或只保留同时含因果动词的摘要。"
        ),
    },
    {
        "id": "R4",
        "action": "扩充病名黑名单（症状/泛化/品种/病毒名）",
        "detail": (
            "名称抽样 2/40 无效：Clump（裸症状/截断，应为 Peanut clump）、Papaya leaf curl-a"
            "（冠词残片）。全库另有 Fiji、Augusta、Frog Skin/Frogskin、Leaf roll、Leaf pucker"
            " 等边界实体，建议人工复核；Cotton blue 是真实病名，不应误删。"
        ),
        "regex_sketch": r"(?i)^(clump|leaf roll|leaf pucker|frog ?skin|papaya leaf curl a)$",
    },
    {
        "id": "R5",
        "action": "动物病毒/非植物病毒硬门控",
        "detail": (
            "用 data/site/nonplant_species.tsv + ICTV host_domain=animal 建排除表，"
            "在建链前剔除 virus 属于动物/人类/噬菌体的记录，并对 'Newcastle|coronavirus|"
            "influenza|PRRS|HSV|NDV' 等词做正则拦截。"
        ),
        "regex_sketch": r"(?i)\b(newcastle|coronavirus|influenza|norovirus|rotavirus|"
        r"human|patient|swine|poultry)\b",
    },
    {
        "id": "R6",
        "action": "按来源设发布权重",
        "detail": (
            "DPV/EPPO 是人工编目的病害名，精度高于文献抽取；建议发布层只出 supported + "
            "DPV/EPPO 的 document 链接，literature_pvtext 降为 'literature candidate' 并显示 snippet。"
        ),
    },
    {
        "id": "R7",
        "action": "snippet 截断策略",
        "detail": (
            "当前 snippet 固定截 200 字符，常截断在因果动词之前，导致不可判。"
            "改为按句边界取整句，最多 300 字符；若病名与病毒分处两句，则给两句。"
        ),
    },
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump-sample", action="store_true", help="print the sampled rows for review")
    ap.add_argument("--report", action="store_true", help="print the report instead of writing it")
    ap.add_argument("--allow-missing", action="store_true", help="draft run without all judgments")
    ap.add_argument("--out", default=str(OUT_PATH))
    args = ap.parse_args()

    report = build_report(args)

    if args.dump_sample:
        for i, f in enumerate(report["findings"], 1):
            print(
                f'{i:03d}\t{f["disease_id"]}\t{f["source"]}\t{f["match"]}\t{f["name"]}\t'
                f'{f["virus"]}\t{f["verdict"]}\t{f["key"]}\t{f["snippet"]}'
            )
        print("\n=== NAMES ===")
        for i, f in enumerate(report["name_findings"], 1):
            print(
                f'{i:02d}\t{f["disease_id"]}\t{f["name"]}\t{f["confidence"]}\t'
                f'{f["n_links"]}\t{f["first_seen_source"]}\t{f["verdict"]}\t{f["first_seen_snippet"]}'
            )
        return

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        print(text)
        return
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(out.parent), prefix=".audit_", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    os.replace(tmp, out)
    s = report["stats"]
    print(
        f"wrote {out} | sampled={s['links_sampled']} supported={s['supported']} "
        f"weak={s['weak']} wrong={s['wrong']} nosnip={s['no_snippet']} "
        f"strict={s['strict_precision']} names={s['names_valid']}/{s['names_sampled']}"
    )


if __name__ == "__main__":
    main()
