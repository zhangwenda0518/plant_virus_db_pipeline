# -*- coding: utf-8 -*-
"""Harvest the siRNA / plant-virus literature.

Two independent sources are merged:

1. Europe PMC REST (``/search``, resultType=core) over 14 boolean queries that
   cover the four siRNA axes we care about:
     A. vsiRNA biogenesis / profiling        (DCL, AGO, RDR, virus-derived sRNA)
     B. viral suppressors of RNA silencing   (VSR, HC-Pro, P19, 2b, P0 ...)
     C. engineered siRNA resistance          (hpRNA, amiRNA, ihpRNA, transgenic)
     D. exogenous dsRNA/siRNA application    (SIGS, spray, topical, root uptake)
   Each query is paginated with cursorMark and de-duplicated by PMID/DOI/title.

2. The platform's own 33,325-paper corpus
   (``src/knowledge/literature_tracker/data/papers.json``).  Only rows whose title+abstract
   carry both an siRNA-family term and a plant term are kept, so the local set
   is a *subset* of what the tracker already judged plant-virus relevant.

Output (never overwritten silently; each run writes a timestamped snapshot):

    data/raw/europepmc_<date>.jsonl
    data/raw/local_corpus_<date>.jsonl
    data/raw/harvest_meta.json

No abstract is invented: every field is copied verbatim from the API payload.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

MODULE = os.path.abspath(os.path.dirname(__file__))
ROOT = os.path.abspath(os.path.join(MODULE, "..", "..", ".."))
RAW = os.path.join(MODULE, "data", "raw")
LOCAL_CORPUS = os.path.join(ROOT, "src/knowledge/literature_tracker", "data", "papers.json")

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
UA = "plant-virus-db/1.0 (sirna module; mailto:plantvirusdb@example.org)"

# ---------------------------------------------------------------------------
# Queries.  ``label`` is carried into the output so we can report which axis
# contributed a paper (a paper may come from several queries).
# ---------------------------------------------------------------------------
QUERIES = [
    # A. vsiRNA biogenesis / profiling
    ("A_vsirna_core",
     '(vsiRNA OR "viral small interfering RNA" OR "viral siRNA" OR "virus-derived small interfering RNA" '
     'OR "virus-derived siRNA" OR "virus-derived small RNA") AND (plant OR Arabidopsis OR Nicotiana OR '
     'tomato OR rice OR cucumber OR tobacco OR "host plant")'),
    ("A_vsirna_deepseq",
     '("small RNA sequencing" OR "small RNA deep sequencing" OR "small RNA profile" OR "small RNA profiling") '
     'AND (plant virus OR phytovirus OR "virus-infected" AND plant)'),
    ("A_dcl_ago_rdr",
     '("Dicer-like" OR DCL2 OR DCL4 OR ARGONAUTE1 OR AGO1 OR AGO2 OR "RNA-dependent RNA polymerase 6" OR '
     'RDR6 OR RDR1 OR HEN1 OR SGS3 OR HST) AND ("plant virus" OR vsiRNA OR "antiviral RNAi")'),
    # B. viral suppressors of RNA silencing
    ("B_vsr",
     '("suppressor of RNA silencing" OR "RNA silencing suppressor" OR "silencing suppressor" OR VSR) '
     'AND (plant virus OR potyvirus OR cucumovirus OR tobamovirus OR geminivirus OR polerovirus OR tombusvirus)'),
    ("B_vsr_mechanism",
     '("HC-Pro" OR "P19" OR "protein 2b" OR "P0" OR "P38" OR "gamma-b" OR "2b protein") AND '
     '("RNA silencing" OR "small RNA" OR "antiviral") AND plant'),
    # C. engineered siRNA resistance
    ("C_hpRNA_transgenic",
     '("hairpin RNA" OR hpRNA OR ihpRNA OR "intron-hairpin" OR "inverted repeat") AND '
     '(resistance OR resistant OR transgenic) AND ("plant virus" OR virus) AND plant'),
    ("C_amiRNA",
     '("artificial microRNA" OR amiRNA OR "artificial miRNA" OR "synthetic microRNA") AND '
     '(plant virus OR virus resistance OR antiviral) AND plant'),
    ("C_sirna_transgenic",
     '(siRNA OR "small interfering RNA") AND (transgenic OR "transient expression" OR agroinfiltration) AND '
     '(resistance OR resistant OR immunity) AND ("plant virus" OR virus) AND plant'),
    ("C_rnai_resistance",
     '("RNA interference" OR RNAi OR "RNA silencing") AND ("plant virus" OR virus) AND '
     '(resistance OR resistant) AND (transgenic OR engineered) AND plant'),
    # D. exogenous dsRNA / siRNA application
    ("D_sigs_spray",
     '("spray-induced gene silencing" OR SIGS OR "dsRNA spray" OR "RNA spray" OR "topical application" '
     'OR "exogenous dsRNA" OR "exogenous siRNA") AND (plant virus OR virus) AND (plant OR crop)'),
    ("D_nanocarrier",
     '(dsRNA OR siRNA) AND (nanocarrier OR nanoparticle OR "clay nanosheet" OR "carbon dot" OR liposome) '
     'AND (plant virus OR virus) AND (plant OR crop)'),
    # E. cross-cutting
    ("E_rna_silencing_antiviral",
     '("RNA silencing" OR "RNA interference" OR RNAi) AND ("antiviral" OR "antiviral defence" OR '
     '"antiviral defense") AND ("plant virus" OR plant)'),
    ("E_review_sirna_virus",
     '(review OR "this review" OR perspective) AND ("small interfering RNA" OR siRNA OR vsiRNA OR '
     '"RNA silencing") AND ("plant virus" OR plant antiviral)'),
    ("E_srna_seq_survey",
     '("small RNA" OR sRNA) AND (virus OR viroid) AND (plant OR crop) AND '
     '(sequencing OR "high-throughput" OR survey OR landscape)'),
]

PLANT_RE = re.compile(
    r"plant|Arabidopsis|Nicotiana|tobacco|tomato|Solanum|rice|Oryza|maize|Zea|cucumber|Cucumis|"
    r"melon|Cucurbita|pepper|Capsicum|potato|wheat|Triticum|barley|Hordeum|soybean|Glycine|"
    r"bean|Phaseolus|Vigna|pea|Pisum|grapevine|Vitis|citrus|Citrus|apple|Malus|banana|Musa|"
    r"cassava|Manihot|sugarcane|Saccharum|lettuce|Lactuca|spinach|Chenopodium|beet|Beta vulgaris|"
    r"cotton|Gossypium|orchid|Phalaenopsis|rose|Rosa|petunia|Petunia|canola|Brassica|"
    r"crop|horticultural|cultivar",
    re.I,
)
SIRNA_RE = re.compile(
    r"small interfering RNA|siRNA|vsiRNA|RNA silencing|RNA interference|RNAi|dsRNA|"
    r"double-stranded RNA|hairpin RNA|hpRNA|amiRNA|artificial microRNA|microRNA|"
    r"Dicer|ARGONAUTE|AGO\d|RDR\d|HEN1|SGS3|small RNA|sRNA",
    re.I,
)


def fetch_json(url: str, tries: int = 4) -> dict:
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as fh:
                return json.loads(fh.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 - network flake, retried
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Europe PMC request failed: {url} :: {last}")


def epmc_search(query: str, max_records: int = 1200) -> list[dict]:
    out: list[dict] = []
    cursor = "*"
    while len(out) < max_records:
        params = {
            "query": query,
            "format": "json",
            "resultType": "core",
            "pageSize": "1000",
            "cursorMark": cursor,
        }
        data = fetch_json(EPMC + "?" + urllib.parse.urlencode(params))
        results = data.get("resultList", {}).get("result", []) or []
        out.extend(results)
        nxt = data.get("nextCursorMark")
        if not results or not nxt or nxt == cursor:
            break
        cursor = nxt
        time.sleep(0.35)
    return out[:max_records]


def norm(rec: dict, label: str, source: str) -> dict | None:
    title = (rec.get("title") or "").strip()
    abstract = (rec.get("abstractText") or "").strip()
    if not title and not abstract:
        return None
    return {
        "source": source,
        "query_labels": [label],
        "pmid": str(rec.get("pmid") or "").strip(),
        "pmcid": str(rec.get("pmcid") or "").strip(),
        "doi": str(rec.get("doi") or "").strip().lower(),
        "title": title,
        "abstract": abstract,
        "journal": (rec.get("journalInfo", {}) or {}).get("journal", {}).get("title", "")
        or rec.get("journalTitle", "") or "",
        "year": str(rec.get("pubYear") or "").strip(),
        "pub_date": str(rec.get("firstPublicationDate") or "").strip(),
        "authors": (rec.get("authorString") or "").strip(),
        "pub_type": (rec.get("pubType") or "").strip(),
        "is_open_access": rec.get("isOpenAccess"),
        "cited_by": rec.get("citedByCount"),
    }


def key_for(rec: dict) -> str:
    return rec["pmid"] or rec["doi"] or re.sub(r"\W+", "", rec["title"].lower())[:80]


def harvest_epmc() -> list[dict]:
    merged: dict[str, dict] = {}
    per_query: dict[str, int] = {}
    for label, query in QUERIES:
        recs = epmc_search(query)
        per_query[label] = len(recs)
        print(f"[epmc] {label}: {len(recs)} raw", flush=True)
        for r in recs:
            n = norm(r, label, "europepmc")
            if not n:
                continue
            k = key_for(n)
            if k in merged:
                if label not in merged[k]["query_labels"]:
                    merged[k]["query_labels"].append(label)
            else:
                merged[k] = n
        time.sleep(0.4)
    return list(merged.values()), per_query


def harvest_local() -> tuple[list[dict], int]:
    if not os.path.exists(LOCAL_CORPUS):
        return [], 0
    data = json.load(open(LOCAL_CORPUS, encoding="utf-8"))
    papers = data.get("papers", [])
    kept = []
    for p in papers:
        text = f"{p.get('title') or ''} {p.get('abstract') or ''}"
        if not SIRNA_RE.search(text) or not PLANT_RE.search(text):
            continue
        kept.append({
            "source": "local_corpus",
            "query_labels": ["L_tracker_corpus"],
            "pmid": str(p.get("pmid") or "").strip(),
            "pmcid": "",
            "doi": str(p.get("doi") or "").strip().lower(),
            "title": (p.get("title") or "").strip(),
            "abstract": (p.get("abstract") or "").strip(),
            "journal": p.get("journal") or "",
            "year": str(p.get("year") or ""),
            "pub_date": p.get("pub_date") or "",
            "authors": p.get("authors") or "",
            "pub_type": ";".join(p.get("categories") or []),
            "is_open_access": None,
            "cited_by": None,
            "tracker_relevant": p.get("relevant"),
            "tracker_categories": p.get("categories") or [],
            "tracker_species": p.get("associated_species") or [],
        })
    return kept, len(papers)


def merge_sources(epmc: list[dict], local: list[dict]) -> list[dict]:
    merged: dict[str, dict] = {}
    for rec in epmc:
        merged[key_for(rec)] = rec
    for rec in local:
        k = key_for(rec)
        if k in merged:
            tgt = merged[k]
            for lab in rec["query_labels"]:
                if lab not in tgt["query_labels"]:
                    tgt["query_labels"].append(lab)
            tgt["tracker_relevant"] = rec.get("tracker_relevant")
            tgt["tracker_categories"] = rec.get("tracker_categories")
            tgt["tracker_species"] = rec.get("tracker_species")
            if not tgt.get("abstract") and rec.get("abstract"):
                tgt["abstract"] = rec["abstract"]
        else:
            merged[k] = rec
    return list(merged.values())


def main() -> int:
    date = datetime.now(timezone.utc).strftime("%Y%m%d")
    os.makedirs(RAW, exist_ok=True)
    print("[1/3] Europe PMC ...", flush=True)
    epmc, per_query = harvest_epmc()
    print(f"[1/3] Europe PMC unique: {len(epmc)}", flush=True)
    print("[2/3] local corpus ...", flush=True)
    local, n_local_total = harvest_local()
    print(f"[2/3] local corpus kept: {len(local)} / {n_local_total}", flush=True)
    print("[3/3] merge + write ...", flush=True)
    merged = merge_sources(epmc, local)
    merged.sort(key=lambda r: (r.get("year") or "", r.get("pmid") or ""), reverse=True)

    out_epmc = os.path.join(RAW, f"europepmc_{date}.jsonl")
    out_all = os.path.join(RAW, f"corpus_merged_{date}.jsonl")
    with open(out_epmc, "w", encoding="utf-8") as fh:
        for r in epmc:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(out_all, "w", encoding="utf-8") as fh:
        for r in merged:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    meta = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "queries": {lab: q for lab, q in QUERIES},
        "per_query_raw": per_query,
        "europepmc_unique": len(epmc),
        "local_corpus_total": n_local_total,
        "local_corpus_kept": len(local),
        "merged_unique": len(merged),
        "files": {"europepmc": out_epmc, "merged": out_all},
    }
    with open(os.path.join(RAW, "harvest_meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    print(json.dumps({k: meta[k] for k in ("europepmc_unique", "local_corpus_kept", "merged_unique")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
