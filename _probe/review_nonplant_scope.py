# -*- coding: utf-8 -*-
"""判定 5,177 物种轴里哪些属于"非植物病毒"（应从主分母剔除）。

背景：2026-10-27 审计新增的 host_domain 是按 NCBI Host 字段的多数投票推出的，
其中 unknown 137 只是"该物种没有宿主注释"，并不等于动物病毒；animal 47 里也有
Cymbidium chlorotic mosaic-like virus（兰花）、Nepovirus vaccinii（蓝莓）这类被
载体/分离来源带偏的植物病毒。因此不能机械地 5,177-203=4,974。

本脚本给出可审计的分级判定：
  exclude  —— 有正证据是非植物宿主（动物/真菌/藻类/线虫/软体/噬菌体），且名称与科都没有植物信号
  rescue   —— host_domain 判成动物/微生物，但名称或科带明确植物信号（载体/分离来源污染）
  keep     —— 植物病毒，或宿主未注释、无法证伪（保守留在分母内）

输出：analysis/audit_20261027/nonplant_review.tsv + 控制台汇总。
"""
from __future__ import annotations

import collections
import csv
import pathlib
import re
import sys

MATRIX = pathlib.Path("20.coverage_audit/out/coverage_matrix.tsv")
FULL = pathlib.Path("docs/data/Plant_Virus_Full.Info.tsv")
OUT = pathlib.Path("analysis/audit_20261027/nonplant_review.tsv")

# 植物病毒科（ICTV 植物病毒基线 + 卫星/类病毒/内生病毒等植物相关类群）
PLANT_FAMILIES = {
    "Geminiviridae", "Potyviridae", "Betaflexiviridae", "Secoviridae", "Solemoviridae",
    "Tombusviridae", "Caulimoviridae", "Closteroviridae", "Alphaflexiviridae", "Virgaviridae",
    "Bromoviridae", "Tymoviridae", "Luteoviridae", "Rhabdoviridae", "Tolecusatellitidae",
    "Alphasatellitidae", "Pospiviroidae", "Avsunviroidae", "Endornaviridae", "Amalgaviridae",
    "Tonesaviridae", "Narnaviridae", "Partitiviridae", "Chrysoviridae", "Hypoviridae",
    "Deltaflexiviridae", "Gammaflexiviridae", "Betaflexiviridae", "Virgaviridae",
    "Phenuiviridae_plant", "Fusagraviridae_plant", "Mymonaviridae_plant", "Botourmiaviridae_plant",
    "Orthototiviridae_plant", "Narnaviridae_plant",
}
# 严格非植物的科（动物/真菌/藻类/噬菌体）
ANIMAL_FAMILIES = {
    "Orthoherpesviridae", "Anelloviridae", "Togaviridae", "Peribunyaviridae", "Fiersviridae",
    "Iflaviridae", "Retroviridae",
}
FUNGAL_FAMILIES = {"Ambiguiviridae", "Botourmiaviridae", "Hypoviridae", "Phycodnaviridae", "Ootiviridae"}

# 名称里的非植物宿主/类群信号（出现即倾向 exclude，除非同时命中植物信号）
NONPLANT_TOKENS = [
    "astrovirus", "Astrovirus", "Human ", "Porcine", "Goose", "Bat ", "tick", "Tick",
    "mosquito", "Magnaporthe", "Bipolaris", "Trichoderma", "Botrytis",
    "Botryotinia", "Colletotrichum", "Plasmopara", "Chlorovirus", "applesnail", "Liverwort",
    "Bunyamwera", "Sagiyama", "Wenzhou", "Zika", "Heartland", "Varicellovirus", "crine",
    "phasma-like", "Mamastrovirus", "Dabieshan", "Kabuto", "Mukawa", "Onega", "Qingdao",
    "Rukutama", "Sara tick", "Brown dog tick", "Bandavirus", "Phlebovirus", "Uukuvirus",
    "Cripavirus", "Iflavirus",
]
# 真菌/卵菌/藻类/线虫等植物病原"携带者"的病毒：不论名称里是否带 oryzae/soybean 之类植物词，都算非植物病毒
HARD_NONPLANT_TOKENS = [
    "Magnaporthe", "Bipolaris", "Trichoderma", "Botrytis", "Botryotinia", "Colletotrichum",
    "Plasmopara", "Chlorovirus", "cyst nematode", "Phytophthora", "Fusarium", "Alternaria",
    "Penicillium", "Aspergillus", "Rhizoctonia", "Sclerotinia", "Verticillium", "Puccinia",
    "Erysiphe", "Ustilago", "Candida", "Saccharomyces", "Escherichia",
]
# 名称里的植物信号（出现即 rescue / keep）
PLANT_TOKENS = [
    "Begomovirus", "Curtovirus", "Betasatellite", "Alphasatellite", "Colecusatellite",
    "Gosmusatellite", "Clecrusatellite", "Babusatellite", "Tymovirus", "Tobamovirus",
    "Ilarvirus", "Bromovirus", "Potyvirus", "Rymovirus", "Pomovirus", "Furovirus",
    "Varicosavirus", "Caulimovirus", "Badnavirus", "Sambucus", "Sustrivirus", "Robigovirus",
    "Banmivirus", "Laulavirus", "Aumaivirus", "Albetovirus", "Tobacco", "tobacco", "Nicotiana",
    "Solanum", "solanum", "Cucurbita", "cucurbita", "Cucumis", "Citrus", "Vitis", "vitis",
    "Oryza", "oryzae", "Zea", "maidis", "Triticum", "Hordeum", "hordei", "Brassica",
    "Arabidopsis", "Arabis", "Raphanus", "Phaseolus", "Vicia", "viciae", "Pisum", "Glycine",
    "Soybean", "Sida", "sida", "Gossypium", "gossypi", "Malvastrum", "Ageratum", "agerabuea",
    "Tomato", "tomato", "Capsicum", "capsiseverum", "Solanum", "Petunia", "Cymbidium",
    "Phalaenopsis", "Erigeron", "Eupatorium", "Galinsoga", "Malva", "Sambucus", "Carrot",
    "carrot", "Parsley", "Cleome", "Festuca", "Sorghum", "Brachypodium", "Alopecurus",
    "alopecuri", "Anagyris", "Dulcamara", "Kennedya", "Ononis", "Plantago", "plantagonis",
    "Laburnum", "Honeysuckle", "Coconut", "Cherry", "cherry", "Grapevine", "Black raspberry",
    "Blackcurrant", "Blueberry", "vaccinii", "Clover", "clover", "Lispi", "lispi", "Cynosurus",
    "amalgavirus", "endornavirus", "viroid", "satellite", "Cereal", "Maize", "Rice",
    "Turnip", "Brassica", "Eupatorium", "Dianthovirus", "meliloti", "Lespedeza", "striata",
    "Trema", "Asystasia", "asystasiae", "Hedyotis", "hedyotis", "Abutilon", "Okra",
]


def has(tokens, name: str) -> bool:
    return any(t in name for t in tokens)


def main() -> int:
    rows = list(csv.DictReader(MATRIX.open(encoding="utf-8"), delimiter="\t"))
    cand = [r for r in rows if str(r.get("plant_scope")) == "0"]
    cand_names = {r["ictv_name"] for r in cand}

    # 收集这些物种在 GenBank 记录里的 Host / Isolation_Source，作为正证据
    hosts: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    iso: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    with FULL.open(encoding="utf-8", errors="replace") as f:
        for rec in csv.DictReader(f, delimiter="\t"):
            sp = (rec.get("Species_ICTV") or "").strip()
            if sp in cand_names:
                if rec.get("Host"):
                    hosts[sp][rec["Host"].strip()] += 1
                if rec.get("Isolation_Source"):
                    iso[sp][rec["Isolation_Source"].strip()] += 1

    out = []
    for r in cand:
        name = r["ictv_name"]
        fam = (r.get("family") or "").strip()
        dom = r.get("host_domain")
        h = "; ".join(f"{k}({v})" for k, v in hosts[name].most_common(4))
        i = "; ".join(f"{k}({v})" for k, v in iso[name].most_common(2))
        blob = name + " " + h + " " + i

        plant = has(PLANT_TOKENS, blob) or fam in PLANT_FAMILIES
        nonplant = has(NONPLANT_TOKENS, blob) or fam in ANIMAL_FAMILIES or fam in FUNGAL_FAMILIES
        hard = has(HARD_NONPLANT_TOKENS, blob)

        if hard:
            verdict, reason = "exclude", "真菌/卵菌/藻类/线虫等非植物携带者"
        elif nonplant and not plant:
            verdict, reason = "exclude", f"{dom}+非植物信号"
        elif nonplant and plant:
            verdict, reason = "rescue", f"{dom}但含植物信号"
        elif dom in ("animal", "microbe") and not plant:
            verdict, reason = "exclude", f"{dom}且无植物信号"
        else:
            verdict, reason = "keep", "植物/未注释，保守保留"
        out.append({
            "ictv_name": name, "family": fam, "host_domain": dom,
            "plant_scope": r.get("plant_scope"), "hosts": h, "isolation": i,
            "verdict": verdict, "reason": reason,
        })

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]), delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(out)

    cnt = collections.Counter(x["verdict"] for x in out)
    total = len(rows)
    print(f"全库物种轴 {total}；候选 {len(cand)}；判定 {dict(cnt)}")
    for v in ("exclude", "rescue", "keep"):
        print(f"\n== {v} {cnt[v]} ==")
        for x in out:
            if x["verdict"] == v:
                print(f"  {x['ictv_name']} | {x['family'] or '-'} | {x['host_domain']} | {x['reason']}")
    print(f"\n剔除后主分母 = {total} - {cnt['exclude']} = {total - cnt['exclude']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
