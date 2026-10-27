# -*- coding: utf-8 -*-
"""从症状检索结果里挖出「还没照片」的病毒的候选页面 URL 池（第二阶段图源）。

输入：21.symptom_harvest/out/sym_full*/symptoms.jsonl（30,323 句、1,719 站点）
      docs/data/unified_gallery.json（已有照片的病毒）
输出：21.symptom_harvest/batch/photo_urls.json
      [{common, ictv, n_urls, urls:[{url, host, score}]}]
"""
from __future__ import annotations

import glob
import json
import pathlib
import sys
from urllib.parse import urlparse

ROOT = pathlib.Path(".")
SYM = ROOT / "21.symptom_harvest/out"
GAL = ROOT / "docs/data/unified_gallery.json"
OUT = ROOT / "21.symptom_harvest/batch/photo_urls.json"

# 这些站点的页面结构规整、图注清晰，优先抓
GOOD = (
    "apsnet", "apsjournals", "bspp", "plantpath", "mdpi", "frontiersin", "plos",
    "springer", "nature.com", "wiley", "sciencedirect", "academic.oup", "eppo",
    "usda", "ars.usda", "cabi", "plantwise", "ipm.", "extension", "university",
    "ufl.edu", "ucanr", "msu.edu", "cornell", "wikipedia", "wikimedia",
    "inra", "inrae", "cirad", "irri", "cgiar", "iita", "avrdc", "researchgate",
    "scialert", "academicjournals", "ppjonline", "plantprotection", "ejplantpath",
)
BAD = ("youtube", "facebook", "twitter", "x.com", "instagram", "pinterest",
       "linkedin", "tiktok", "amazon", "alibaba", "taobao", "zhihu", "weibo",
       "researchgate.net/profile", "doi.org", "europepmc", "ncbi.nlm.nih",
       "pubmed", "scholar.google", "semanticscholar", "cnki", "wanfang")


def host_of(u: str) -> str:
    try:
        return (urlparse(u).netloc or "").lower()
    except Exception:
        return ""


def score(u: str) -> int:
    h = host_of(u)
    if any(b in h or b in u.lower() for b in BAD):
        return -1
    s = 0
    if any(g in h for g in GOOD):
        s += 3
    if u.lower().endswith(".pdf"):
        s += 2          # PDF 里同样能抽图（extract_pdf 已证明）
    if any(k in u.lower() for k in ("symptom", "disease", "photo", "image", "gallery")):
        s += 2
    return s


def main() -> int:
    have = set()
    for r in json.loads(GAL.read_text(encoding="utf-8")):
        for k in ("virus", "virus_name", "name", "ictv", "species"):
            v = (r.get(k) or "").strip() if isinstance(r.get(k), str) else ""
            if v:
                have.add(v.lower())
    print("已有照片的病毒键", len(have))

    pool: dict[str, dict] = {}
    files = sorted(glob.glob(str(SYM / "sym_full*" / "symptoms.jsonl")))
    n_sent = 0
    for f in files:
        for line in open(f, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            name = (r.get("common") or "").strip()
            ictv = (r.get("ictv") or "").strip()
            if not name or name.lower() in have or ictv.lower() in have:
                continue
            n_sent += len(r.get("symptom_sentences") or [])
            rec = pool.setdefault(name.lower(), {"common": name, "ictv": ictv, "urls": {}, "ref_records": 0})
            rec["ref_records"] = max(rec["ref_records"], int(r.get("ref_records") or 0))
            for s in (r.get("sources") or []):
                u = (s.get("url") or "").strip()
                if not u.startswith("http"):
                    continue
                sc = score(u)
                if sc < 0:
                    continue
                prev = rec["urls"].get(u)
                if prev is None or sc > prev:
                    rec["urls"][u] = sc
            for e in (r.get("evidence") or []):
                u = (e.get("url") or "").strip()
                if not u.startswith("http"):
                    continue
                sc = score(u)
                if sc < 0:
                    continue
                prev = rec["urls"].get(u)
                if prev is None or sc > prev:
                    rec["urls"][u] = sc

    out = []
    for rec in pool.values():
        urls = sorted(rec["urls"].items(), key=lambda kv: -kv[1])
        if not urls:
            continue
        out.append({
            "common": rec["common"], "ictv": rec["ictv"], "n_urls": len(urls),
            "ref_records": rec.get("ref_records", 0),
            "urls": [{"url": u, "host": host_of(u), "score": s} for u, s in urls[:6]],
        })
    out.sort(key=lambda r: (-r["ref_records"], -r["n_urls"], r["common"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    tot = sum(r["n_urls"] for r in out)
    print("候选病毒 %d 个，URL 对 %d（每病毒最多留 6 条），症状句 %d" % (len(out), tot, n_sent))
    print("样例:", [r["common"] for r in out[:5]])
    return 0


if __name__ == "__main__":
    sys.exit(main())
