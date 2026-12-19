# -*- coding: utf-8 -*-
"""Merge round-4 agent outputs into the shared country source layer.

Reads whichever of these exist:
    data/site/country_files_round4_lang.json / country_files_promoted_round4_lang.json
    data/site/country_files_round4_struct.json / country_files_promoted_round4_struct.json
    data/site/country_files_round4_spot.json / country_files_promoted_round4_spot.json

Applies:
    - promoted documents -> qpd_country_files.json  (found_docs, dedupe by URL)
    - candidates         -> country_files_candidates.json (dedupe by URL)
    - rebuild country_files_gaps.json for still-uncovered countries
    - refresh n_covered

Usage:
    python src/knowledge/quarantine_registry/merge_round4.py
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
DATA = ROOT / "data" / "site"
INDEX = DATA / "qpd_country_files.json"
CANDS = DATA / "country_files_candidates.json"
GAPS = DATA / "country_files_gaps.json"

ROUNDS = ["nppo", "site"]


def load(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def main() -> int:
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    by_country = {c["country"]: c for c in index["countries"]}

    added_docs = 0
    for r in ROUNDS:
        promo = load(DATA / f"country_files_promoted_round4_{r}.json")
        if not promo:
            continue
        for d in promo.get("documents", []):
            c = by_country.get(d.get("country"))
            if not c:
                continue
            if d.get("verdict") not in ("full_list", "partial"):
                continue
            if "qpests.insect-genome.com" in (d.get("url") or ""):
                continue  # QPD's own page is already the baseline source, not a regulation document
            blob = " ".join(str(d.get(k) or "") for k in ("title", "provider", "url", "evidence")).lower()
            if re.search(r"biosafety|invasive species|climate change|global change|"
                         r"convention on biological diversity|car-spaw|protected area|"
                         r"tourism|genetically modified", blob):
                continue
            tokens = [t for t in re.split(r"[^a-z]+", (d.get("country") or "").lower()) if len(t) >= 4]
            own = any(t in blob for t in tokens)
            if not own and d.get("verdict") != "full_list":
                continue
            from urllib.parse import urlparse
            url_low = (d.get("url") or "").lower()
            netloc = urlparse(url_low).netloc
            gov = bool(re.search(r"\.gov|\.gob|\.govt|\.gc\.ca|\.gv\.at", netloc))
            own_domain = any(t in netloc for t in tokens)
            tier = "primary" if (gov and own_domain) else "secondary"
            urls = {x.get("url") for x in c.get("found_docs", [])}
            if d.get("url") in urls:
                continue
            c.setdefault("found_docs", []).append({
                "title": d.get("title", ""), "url": d.get("url", ""),
                "provider": d.get("provider", ""), "tier": tier,
                "verdict": d.get("verdict", ""), "evidence": d.get("evidence", ""),
                "round": "round4-" + r,
            })
            added_docs += 1

    covered = sum(1 for c in index["countries"]
                  if c.get("files") or c.get("wto_docs") or c.get("found_docs"))
    index["n_covered"] = covered
    INDEX.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")

    # merge candidates
    cand = json.loads(CANDS.read_text(encoding="utf-8")) if CANDS.exists() else {"countries": []}
    idx = {c["country"]: c for c in cand.get("countries", [])}
    added_c = 0
    for r in ROUNDS:
        data = load(DATA / f"country_files_round4_{r}.json")
        if not data:
            continue
        for x in data.get("countries", []):
            tgt = idx.get(x.get("country"))
            if not tgt:
                tgt = {"country": x.get("country"), "region": x.get("region", ""),
                       "qpd_url": x.get("qpd_url", ""), "candidates": []}
                cand["countries"].append(tgt)
                idx[x["country"]] = tgt
            seen = {y.get("url") for y in tgt["candidates"]}
            for y in x.get("candidates", []):
                if y.get("url") in seen:
                    continue
                seen.add(y.get("url"))
                tgt["candidates"].append(y)
                added_c += 1
    CANDS.write_text(json.dumps(cand, ensure_ascii=False), encoding="utf-8")

    # rebuild gaps
    gaps = []
    for c in index["countries"]:
        if not c.get("files") and not c.get("wto_docs") and not c.get("found_docs"):
            gaps.append({"country": c["country"], "region": c.get("region") or "",
                         "qpd_url": c.get("qpd_url") or "",
                         "qpd_file_status": "no hosted file",
                         "wto_status": "no matched SPS notifications",
                         "suggested_sources": ["QPD country page (regulated list)",
                                               "NPPO official site",
                                               "national gazette / ministry of agriculture"]})
    GAPS.write_text(json.dumps({
        "generated": index.get("generated"),
        "note": ("Countries/regions with no QPD file, no matched WTO SPS documents and no "
                 "accepted auto-found list. Manual curation worklist; absence here does not "
                 "mean no regulation."),
        "n": len(gaps), "gaps": gaps,
    }, ensure_ascii=False), encoding="utf-8")

    print("added found_docs:", added_docs)
    print("added candidates:", added_c)
    print("covered:", covered, "/", len(index["countries"]))
    print("remaining gaps:", len(gaps))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
