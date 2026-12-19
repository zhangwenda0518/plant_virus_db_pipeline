#!/usr/bin/env python3
"""LEGACY / provenance copy: build data/site/antivirals.json.

This is the script that produced the current literature-mined compound layer
on 2026-09-13 (recovered from snapshots/server_work_20260911/). It aggregates
the knowledge-RAG ``inhibited_by`` triples (head=virus, tail=compound) into
per-compound records with evidence quotes, DOI/PMID and years.

The triples file (src/knowledge/rag/kg/triples.jsonl) is not tracked in this
repository, so this script is kept for provenance/reproduction only; it
cannot run from a clean checkout. See src/tools/chemistry/import_pvdcdb.py for the
current PVDCDB import and structure overlay pipeline.
"""

import json
import re
from pathlib import Path
from collections import defaultdict, Counter

ROOT = Path(__file__).resolve().parents[1].parent.parent
TRIPLES = ROOT / "src/knowledge/rag" / "kg" / "triples.jsonl"
OUT = ROOT / "data" / "site" / "antivirals.json"

# 常见大小写归一（抽取时大小写不一）
CANON = {
    "ningnanmycin": "Ningnanmycin", "ribavirin": "Ribavirin",
    "salicylic acid": "Salicylic acid", "jasmonic acid": "Jasmonic acid",
    "chitosan": "Chitosan", "eugenol": "Eugenol", "carvacrol": "Carvacrol",
    "thymol": "Thymol", "menthol": "Menthol", "arabinosylcytosine": "Arabinosyl cytosine",
}
# 明显不是化合物的噪声尾实体（保守过滤）
NOISE = re.compile(r"^(uv|uv light|temperature|heat|cold|ph|light|darkness|rna silencing|"
                   r"gene silencing|interference|defense|immunity|resistance)$", re.I)


def norm_compound(raw):
    s = re.sub(r"\s+", " ", raw.strip())
    low = s.lower()
    if low in CANON:
        return CANON[low]
    # 统一为首字母大写（其余小写），保留全大写缩写
    if s.isupper() and len(s) <= 6:
        return s
    return s[0].upper() + s[1:].lower() if s else s


def norm_virus(raw):
    return re.sub(r"\s+", " ", raw.strip())


def build_virus_map():
    """病毒名归一：缩写/变体 → 知识库标准物种名。"""
    import sys
    sys.path.insert(0, str(ROOT / "src/knowledge/rag"))
    from retriever import get_kb
    kb = get_kb()
    vm = {}
    # 全称（title）自身
    for i, t in enumerate(kb._titles):
        if len(t) > 6:
            vm[t] = kb._docs[i]["title"]
    # 缩写 → 物种名
    for acr, tl in kb._acronym.items():
        for i, t in enumerate(kb._titles):
            if t == tl:
                vm.setdefault(acr.lower(), kb._docs[i]["title"])
                break
    # 常见"全称 (缩写)"形式
    extra = {
        "tobacco mosaic virus (tmv)": "Tobacco mosaic virus",
        "cucumber mosaic virus (cmv)": "Cucumber mosaic virus",
        "potato virus y (pvy)": "Potato virus Y",
        "potato virus x (pvx)": "Potato virus X",
        "turnip mosaic virus (tumv)": "Turnip mosaic virus",
        "tomato yellow leaf curl virus (tylcv)": "Tomato yellow leaf curl virus",
    }
    vm.update(extra)
    return vm


def main():
    vmap = build_virus_map()
    pairs = defaultdict(lambda: {"n": 0, "evidence": "", "doi": "", "pmid": "", "years": set()})
    comp_papers = defaultdict(set)
    for line in TRIPLES.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        t = json.loads(line)
        if t["relation"] != "inhibited_by":
            continue
        # schema: head=病毒, tail=化合物
        virus = norm_virus(t["head"])
        virus = vmap.get(virus.lower(), virus)
        comp = norm_compound(t["tail"])
        if not comp or not virus or len(comp) > 80 or len(virus) > 100:
            continue
        if NOISE.match(comp) or NOISE.match(virus):
            continue
        key = (comp, virus)
        rec = pairs[key]
        rec["n"] += 1
        if not rec["evidence"] and t.get("evidence"):
            rec["evidence"] = t["evidence"]
        if not rec["doi"] and t.get("doi"):
            rec["doi"] = t["doi"]
        if not rec["pmid"] and t.get("pmid"):
            rec["pmid"] = t["pmid"]
        if t.get("year"):
            rec["years"].add(t["year"])
        if t.get("pmid"):
            comp_papers[comp].add(t["pmid"])

    by_comp = defaultdict(list)
    for (comp, virus), rec in pairs.items():
        by_comp[comp].append({
            "virus": virus, "n": rec["n"], "evidence": rec["evidence"],
            "doi": rec["doi"], "pmid": rec["pmid"],
            "years": sorted(rec["years"]),
        })

    compounds = []
    for comp, viruses in by_comp.items():
        viruses.sort(key=lambda v: -v["n"])
        compounds.append({
            "name": comp,
            "n_viruses": len(viruses),
            "n_pairs": sum(v["n"] for v in viruses),
            "n_papers": len(comp_papers.get(comp, ())),
            "viruses": viruses[:60],
        })
    compounds.sort(key=lambda c: (-c["n_viruses"], -c["n_pairs"]))

    all_viruses = set()
    for c in compounds:
        for v in c["viruses"]:
            all_viruses.add(v["virus"])
    stats = {"compounds": len(compounds), "viruses": len(all_viruses),
             "pairs": len(pairs), "papers": len(set().union(*comp_papers.values())) if comp_papers else 0}
    doc = {"generated": __import__("time").strftime("%Y-%m-%d"), "stats": stats,
           "compounds": compounds}
    OUT.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    print("stats:", json.dumps(stats, ensure_ascii=False))
    print("top compounds:", [(c["name"], c["n_viruses"]) for c in compounds[:10]])


if __name__ == "__main__":
    main()
