#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Second-pass recovery for the zero-literature long tail.

The first pass only used PubMed Title/Abstract phrases and GenBank-linked
references.  This pass adds two broader, higher-recall checks:

1. accession search — papers often cite a GenBank accession in the abstract
   without the record linking back to PubMed;
2. all-fields name search — for species without any accession.

Only hits whose title contains the virus name (or which came from an accession
query) are kept, so the result stays conservative.

Usage
-----
    python -I scripts/recover_zero_literature.py
    python -I scripts/recover_zero_literature.py --apply
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "blb", ROOT / "scripts" / "build_literature_backfill.py")
blb = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(blb)

OUT = ROOT / "docs" / "data" / "literature_backfill"
PAGES = ROOT / "docs" / "data" / "virus_pages"
EXTRA_CACHE = OUT / "cache" / "pubmed_extra"


def remaining_slugs(bundles: dict[str, dict]) -> list[str]:
    rows = []
    for slug, b in bundles.items():
        if not blb.has_literature(b):
            rows.append(slug)
    return sorted(rows)


def sha(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def esearch_cached(slug: str, qtype: str, term: str,
                   limiter: blb.RateLimiter, retmax: int = 50) -> list[str]:
    cache = EXTRA_CACHE / slug / f"{sha(qtype + '|' + term)}.json"
    cached = blb.read_json(cache)
    if cached is not None:
        return cached.get("pmids") or []
    params = blb.urllib.parse.urlencode({
        "db": "pubmed", "term": term, "retmode": "json",
        "retmax": str(retmax), "tool": "plant_virus_db_backfill",
    })
    doc = blb.http_json(f"{blb.NCBI}/esearch.fcgi?{params}", limiter,
                        label=f"extra:{slug}")
    pmids = (doc.get("esearchresult") or {}).get("idlist") or []
    blb.write_json(cache, {"qtype": qtype, "term": term,
                           "count": int((doc.get("esearchresult") or {}).get("count") or 0),
                           "pmids": pmids})
    return pmids


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    limiter = blb.RateLimiter(0.34)
    bundles = blb.load_bundles()
    aliases = (blb.read_json(blb.ALIASES) or {}).get("aliases") or {}
    rev = blb.reverse_aliases(aliases)
    rem = remaining_slugs(bundles)
    if args.limit:
        rem = rem[:args.limit]
    print(f"remaining zero: {len(rem)}", flush=True)

    target = {s: bundles[s] for s in rem}
    acc_by_slug, _ = blb.map_ref_accessions(target, aliases)
    print(f"with accessions: {len(acc_by_slug)} "
          f"({sum(len(v) for v in acc_by_slug.values())} accessions)", flush=True)

    # collect queries: accessions first, then all-fields name / stem
    jobs: dict[str, list[tuple[str, str]]] = {}
    for slug in rem:
        names = blb.collect_names(bundles[slug], rev)
        accs = sorted(acc_by_slug.get(slug, []),
                      key=lambda a: (0 if a.startswith("NC_") else 1, a))
        qs: list[tuple[str, str]] = []
        for acc in accs[:2]:
            base = acc.split(".")[0]
            # [SI] = Secondary Source ID (GenBank accession field).  A bare
            # accession is tokenized by PubMed and matches random numbers.
            qs.append(("accession", f"{base}[SI]"))
        if names:
            qs.append(("name_all", f'"{names[0]}"'))
            stem = re.sub(r"\s+\d+$", "", names[0])
            if stem != names[0]:
                qs.append(("stem_all", f'"{stem}"'))
        jobs[slug] = qs

    total_q = sum(len(v) for v in jobs.values())
    print(f"queries: {total_q}", flush=True)

    from concurrent.futures import ThreadPoolExecutor, as_completed

    items = [(slug, qtype, term)
             for slug, qs in jobs.items() for qtype, term in qs]
    results: dict[tuple[str, str, str], list[str]] = {}

    def run(item):
        slug, qtype, term = item
        try:
            return item, esearch_cached(slug, qtype, term, limiter)
        except Exception as exc:  # noqa: BLE001
            print(f"  esearch failed {slug} {qtype}: {exc}", flush=True)
            return item, []

    done = 0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [pool.submit(run, item) for item in items]
        for fut in as_completed(futs):
            item, pmids = fut.result()
            results[item] = pmids
            done += 1
            if done % 200 == 0:
                print(f"  {done}/{total_q} queries", flush=True)

    pmid_rows: dict[str, list[dict]] = {}
    for slug, qs in jobs.items():
        found: dict[str, dict] = {}
        for qtype, term in qs:
            for pmid in results.get((slug, qtype, term), []):
                found.setdefault(pmid, {"pmid": pmid, "qtypes": []})
                if qtype not in found[pmid]["qtypes"]:
                    found[pmid]["qtypes"].append(qtype)
        if found:
            pmid_rows[slug] = list(found.values())

    all_pmids = sorted({r["pmid"] for rows in pmid_rows.values() for r in rows})
    es_store: dict[str, dict] = blb.load_esummary()
    for i in range(0, len(all_pmids), 200):
        blb.fetch_esummary(all_pmids[i:i + 200], limiter, es_store)
    if all_pmids:
        blb.write_json(OUT / "cache" / "esummary.json", es_store)
    print(f"candidate PMIDs: {len(all_pmids)}", flush=True)

    extra: dict[str, dict] = {}
    for slug, rows in pmid_rows.items():
        names = blb.collect_names(bundles[slug], rev)
        keep = []
        for r in rows:
            meta = es_store.get(r["pmid"]) or {}
            title = meta.get("title") or ""
            tnorm = f" {blb.norm(title)} "
            name_hit = any(f" {blb.norm(n)} " in tnorm for n in names)
            # [SI] can still collide on an accession token (e.g. a fish-virus
            # review matching NC_013640).  Require the title to look viral.
            plantish = ("virus" in tnorm or "viroid" in tnorm)
            acc_hit = "accession" in r["qtypes"] and plantish
            if not (name_hit or acc_hit):
                continue
            keep.append({
                "pmid": r["pmid"],
                "doi": meta.get("doi") or "",
                "title": title,
                "journal": meta.get("journal") or "",
                "year": meta.get("year") or 0,
                "authors": meta.get("authors") or "",
                "sources": sorted({"pubmed_extra", *r["qtypes"]}),
                "_title_match": name_hit,
            })
        keep.sort(key=lambda x: (x["_title_match"], "accession" in x["sources"],
                                 x["year"]), reverse=True)
        if keep:
            extra[slug] = {
                "name": bundles[slug].get("name") or "",
                "count": len(keep),
                "papers": keep[:50],
                "top_pmid": keep[0]["pmid"],
                "top_doi": next((x["doi"] for x in keep if x["doi"]), ""),
            }

    print(f"recovered: {len(extra)}", flush=True)
    blb.write_json(OUT / "species_pmid_map_extra.json", {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "remaining_input": len(rem),
        "recovered": len(extra),
        "species": extra,
    }, indent=1)

    patch = {}
    for slug, r in extra.items():
        n_pmid = sum(1 for x in r["papers"] if x.get("pmid"))
        patch[slug] = {
            "papers": 0,
            "epmc": r["count"],
            "top_doi": r["top_doi"],
            "top_pmid": r["top_pmid"],
            "litmin": {},
            "backfill": {
                "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "total": r["count"],
                "with_pmid": n_pmid,
                "sources": {"pubmed_extra": r["count"]},
                "pmids": [x["pmid"] for x in r["papers"] if x.get("pmid")][:50],
                "dois": [x["doi"] for x in r["papers"] if x.get("doi")][:50],
            },
        }
    blb.write_json(OUT / "bundle_literature_patch_extra.json", patch, indent=1)

    lines = [
        "# Zero-literature second pass",
        "",
        f"Remaining input: {len(rem)}",
        f"Recovered by accession/all-fields: **{len(extra)}**",
        f"Candidate PMIDs checked: {len(all_pmids)}",
        "",
        "| species | records | top PMID | top title |",
        "|---|---|---|---|",
    ]
    for slug, r in sorted(extra.items(), key=lambda kv: -kv[1]["count"])[:40]:
        top = (r["papers"] or [{}])[0]
        lines.append(f"| {r['name']} | {r['count']} | {r['top_pmid']} | "
                     f"{(top.get('title') or '')[:80].replace('|','\\|')} |")
    (OUT / "zero_lit_recovery_report.md").write_text("\n".join(lines) + "\n",
                                                     encoding="utf-8")

    if args.apply and patch:
        backup = OUT / "backfill_backup"
        backup.mkdir(parents=True, exist_ok=True)
        applied = 0
        for slug, lit in patch.items():
            path = PAGES / f"{slug}.json"
            if not path.exists():
                continue
            orig = json.loads(path.read_text(encoding="utf-8"))
            if blb.has_literature(orig):
                continue
            bpath = backup / f"{slug}.json"
            if not bpath.exists():
                bpath.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
            orig["literature"] = lit
            blb.write_json(path, orig)
            applied += 1
        # cumulative patch for build_profiles.py
        main_patch = blb.read_json(OUT / "bundle_literature_patch.json", {}) or {}
        main_patch.update(patch)
        blb.write_json(OUT / "bundle_literature_patch.json", main_patch, indent=1)
        print(f"applied {applied}", flush=True)

    return 0


if __name__ == "__main__":
    sys.exit(main())
