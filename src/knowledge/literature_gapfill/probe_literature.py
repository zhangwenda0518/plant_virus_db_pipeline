"""probe_literature.py

Stage 1 of the literature gap-fill pipeline: for a set of plant-virus species, ask the
public bibliographic APIs which papers exist and whether an open full text is reachable.

This script only *finds* candidates. It does not download papers (that is paper-fetch's
job) and it does not extract anything.

Queries are built from the ICTV name plus every alias recorded in coverage_matrix.json
(`ncbi_names`), because recently renamed species (e.g. Goji trirhavirus 1) are usually
indexed under their older or common name.

Sources
-------
- PubMed  (NCBI eutils esearch, db=pubmed)
- PMC     (NCBI eutils esearch, db=pmc)  -> open full text candidates
- Crossref (api.crossref.org, bibliographic query) -> DOI + license hints

Usage
-----
    python probe_literature.py --names "Goji trirhavirus 1" "Betacytorhabdovirus lycii"
    python probe_literature.py --gap photo --limit 20 --out probe_photo.tsv
    python probe_literature.py --gap symptom --limit 20 --out probe_symptom.tsv

Output columns: ictv_name, family, host_records, vector_status, photos, query, source,
hits, doi_or_id, title, year, is_oa
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import requests
from rapidfuzz import fuzz

ROOT = Path(r"D:\桌面\C-host_classify\plant_virus_db_pipeline")
DATA = ROOT / "data" / "site"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
CROSSREF = "https://api.crossref.org/works"
HEADERS = {"User-Agent": "PVDB-gapfill/0.1 (mailto:1771182368@qq.com)"}


def load_matrix() -> list[dict]:
    return json.loads((DATA / "coverage_matrix.json").read_text(encoding="utf-8"))


def aliases(row: dict, max_aliases: int = 5) -> list[str]:
    """ICTV name plus the aliases that are actual alternative names.

    `ncbi_names` is built from GenBank organism strings, so for large genera it carries
    isolate-level records, not synonyms:
        "Bhendi yellow vein India virus [India:Aurangabad:OY164B:2006]"
        "Tomato yellow leaf curl virus - Mild [Japan:Takatsuki]"
        "Dioscorea bacilliform virus Bf103aDc"
    and the splitting also leaves fragments such as "2008]", "6]", "Chilli".
    Feeding those to the search APIs burns quota and returns noise, so they are filtered
    by shape rather than by truncating the list (57% of species have no alias at all, and
    only 66 species carry more than five).
    """
    ictv = str(row.get("ictv_name") or "").strip()
    raw = str(row.get("ncbi_names") or "")
    out = [ictv] if ictv else []
    for part in raw.replace("|", ";").split(";"):
        s = part.strip()
        if not s or len(s) < 10:
            continue
        if not re.search(r"virus|viroid|satellite|associated", s, re.I):
            continue                              # fragments such as "New Delhi", "Chilli"
        if any(c in s for c in "[]()"):          # isolate / geography / strain record
            continue
        if " - " in s:                            # "... virus - Mild", "- KISR"
            continue
        if re.search(r"virus-", s, re.I):         # "... virus-Chilli pepper", "virus-India"
            continue
        if re.search(r"\d{2,}", s):               # strain codes: 432B39Ds, OY164B, 2008
            continue
        if not re.search(r"[a-z]{3}", s):
            continue
        if s.lower() == ictv.lower() or s in out:
            continue
        out.append(s)
    return out[:max_aliases]


def esearch(db: str, term: str, retmax: int = 20) -> dict:
    params = {"db": db, "term": term, "retmax": retmax, "retmode": "json", "sort": "relevance"}
    r = requests.get(EUTILS, params=params, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.json().get("esearchresult", {})


def phrase_dropped(result: dict) -> bool:
    """True when PubMed ignored our quoted phrase and searched something else.

    Quoting *is* phrase search, but PubMed silently widens a phrase that is absent from its
    phrase index: for "Begomovirus capsicumthailandense" the API returns 2,369 hits with
    querytranslation = "begomovirus"[MeSH Terms] OR "begomovirus"[All Fields] ... and puts
    the phrase in warninglist.quotedphrasesnotfound. Treating those hits as results is what
    overstates yield, so the phrase verdict is read from the API instead of being inferred
    from title similarity.
    """
    wl = result.get("warninglist") or {}
    return bool(wl.get("quotedphrasesnotfound") or wl.get("phrasesignored"))


def esummary(db: str, ids: list[str]) -> dict:
    if not ids:
        return {}
    params = {"db": db, "id": ",".join(ids), "retmode": "json"}
    r = requests.get(ESUMMARY, params=params, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.json().get("result", {})


def crossref(query: str, rows: int = 20) -> list[dict]:
    params = {"query.bibliographic": query, "rows": rows}
    r = requests.get(CROSSREF, params=params, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.json().get("message", {}).get("items", [])


def _ids_from_summary(rec: dict) -> tuple[str, str, str]:
    """Return (pmid, pmcid, doi) from an esummary record."""
    pmid = str(rec.get("uid") or "")
    pmcid = ""
    doi = ""
    for a in rec.get("articleids") or []:
        t = (a.get("idtype") or "").lower()
        v = (a.get("value") or "").strip()
        if t == "doi" and not doi:
            doi = v
        elif t == "pmcid" and not pmcid:
            pmcid = v
    if not doi:
        doi = (rec.get("elocationid") or "").replace("doi:", "").strip()
    return pmid, pmcid, doi


# Words that appear in dozens of virus names and therefore do not identify a species.
# Without this list, the alias "Pepper yellow leaf curl Thailand virus" makes any paper
# about "Tomato yellow leaf curl virus" count as a species-level hit.
GENERIC_TOKENS = {
    "yellow", "leaf", "leaves", "curl", "mosaic", "spotted", "wilt", "necrotic",
    "ringspot", "mottle", "stunt", "dwarf", "chlorotic", "chlorosis", "vein",
    "associated", "disease", "the", "and", "novel", "new", "tomato", "pepper",
    "potato", "cucumber", "melon", "bean", "pea", "rice", "maize", "wheat",
    "citrus", "grapevine", "apple", "squash", "pumpkin", "tobacco", "sugarcane",
}


def split_alias(alias: str, genus: str) -> tuple[list[str], set[str]]:
    """Split an alias into (distinctive tokens, genus-like words).

    Words ending in "virus" are genus names; host and symptom words are dropped because
    they are shared across species and would make any related paper look on-target.
    """
    words = re.findall(r"[A-Za-z][a-z]{3,}", alias.lower())
    genera = {w for w in words if w.endswith("virus")}
    if genus:
        genera.add(genus.lower())
    drop = {"virus", "viruses", "associated", "disease", "the", "and", "novel", "new"} | genera
    tokens = [w for w in words if w not in drop and w not in GENERIC_TOKENS]
    return tokens, genera


def _norm_text(s: str) -> str:
    s = (s or "").lower().replace("\u2013", "-").replace("\u2014", "-")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def title_kind(title: str, alias: str, genera: set[str], strict: bool = False) -> str | None:
    """Grade one hit against the query that found it.

    Two kinds of source feed this function and they mean different things:

    * phrase sources (PubMed / PMC, `"phrase"[Title/Abstract]`) - a hit guarantees the
      phrase is in the title OR the abstract, so a title without it is still a real paper
      about this virus. That is grade O.
    * fuzzy source (Crossref `query.bibliographic`) - a hit guarantees nothing, so a title
      without the phrase must be dropped (strict=True). Leaving them as O is what produced
      the false "Hevea brasiliensis amalgamatovirus 1 -> 18 papers" rows whose titles were
      just "Rubber tree (Hevea brasiliensis)".

        S  the full phrase appears in the title -> species-level evidence
        G  only a genus word appears            -> genus-level lead
        O  phrase source, match is in abstract  -> keep, not species-level
    """
    low = _norm_text(title)
    a = _norm_text(alias)
    if not low:
        return None
    if a and a in low:
        return "S"
    if any(_norm_text(g) and _norm_text(g) in low for g in genera):
        return "G"
    return None if strict else "O"


def probe_species(row: dict, out: list[dict], per_alias_pause: float = 0.4,
                  field: str = "ta", sources: tuple[str, ...] = ("pubmed", "pmc", "crossref")) -> None:
    name = row.get("ictv_name") or ""
    base = {
        "ictv_name": name,
        "family": row.get("family") or "",
        "host_records": row.get("n_hosts_curated") or 0,
        "vector_status": row.get("vector_status") or "",
        "photos": row.get("photos_count") or 0,
    }
    for alias in aliases(row):
        # field=ta (default) restricts the quoted phrase to Title/Abstract: PubMed never
        # widens a field-qualified phrase, so a name that does not exist returns 0 instead
        # of the whole genus. field=all keeps full-text recall but needs the warninglist
        # guard because an unknown phrase is silently widened there.
        term = f'"{alias}"[Title/Abstract]' if field == "ta" else f'"{alias}"'
        tokens, genera = split_alias(alias, (row.get("genus") or "").strip())
        # ---- PubMed -------------------------------------------------------
        if "pubmed" not in sources:
            pm = {}
        else:
            try:
                pm = esearch("pubmed", term)
            except Exception as exc:
                out.append({**base, "query": alias, "source": "pubmed", "hits": -1, "raw_hits": -1,
                            "kind": "", "pmid": "", "pmcid": "", "doi": "", "title": f"ERROR {exc}",
                            "year": "", "similarity": "", "license": ""})
                pm = {}
        raw = int(pm.get("count") or 0)
        if phrase_dropped(pm):
            # PubMed replaced our phrase with a broader query; the count is not about this virus
            out.append({**base, "query": alias, "source": "pubmed", "hits": 0, "raw_hits": raw,
                        "kind": "N", "pmid": "", "pmcid": "", "doi": "",
                        "title": "phrase not in PubMed index (query widened by the API)",
                        "year": "", "similarity": "", "license": ""})
            pm = {}
        pm_ids = pm.get("idlist") or []
        kept_pm = 0
        if pm_ids:
            det = esummary("pubmed", pm_ids)
            for uid in pm_ids:
                rec = det.get(uid) or {}
                title = (rec.get("title") or "").strip()
                kind = title_kind(title, alias, genera)
                if not kind:
                    continue
                _, pmcid, doi = _ids_from_summary(rec)
                kept_pm += 1
                out.append({**base, "query": alias, "source": "pubmed", "hits": kept_pm,
                            "raw_hits": raw, "kind": kind, "pmid": str(uid), "pmcid": pmcid,
                            "doi": doi, "title": title,
                            "year": (rec.get("pubdate") or "")[:4], "similarity": "",
                            "license": ""})
        if not kept_pm:
            out.append({**base, "query": alias, "source": "pubmed", "hits": 0, "raw_hits": raw,
                        "kind": "", "pmid": "", "pmcid": "", "doi": "", "title": "",
                        "year": "", "similarity": "", "license": ""})
        time.sleep(per_alias_pause)

        # ---- PMC (open full text) ------------------------------------------
        if "pmc" not in sources:
            pmc = {}
        else:
            try:
                pmc = esearch("pmc", term)
            except Exception:
                pmc = {}
        raw_pmc = int(pmc.get("count") or 0)
        if phrase_dropped(pmc):
            out.append({**base, "query": alias, "source": "pmc", "hits": 0, "raw_hits": raw_pmc,
                        "kind": "N", "pmid": "", "pmcid": "", "doi": "",
                        "title": "phrase not in PMC index (query widened by the API)",
                        "year": "", "similarity": "", "license": ""})
            pmc = {}
        pmc_ids = pmc.get("idlist") or []
        kept_pmc = 0
        if pmc_ids:
            det = esummary("pmc", pmc_ids)
            for uid in pmc_ids:
                rec = det.get(uid) or {}
                title = (rec.get("title") or "").strip()
                kind = title_kind(title, alias, genera)
                if not kind:
                    continue
                _, pmcid, doi = _ids_from_summary(rec)
                kept_pmc += 1
                out.append({**base, "query": alias, "source": "pmc", "hits": kept_pmc,
                            "raw_hits": raw_pmc, "kind": kind, "pmid": str(uid),
                            "pmcid": pmcid or f"PMC{uid}", "doi": doi, "title": title,
                            "year": (rec.get("pubdate") or "")[:4], "similarity": "",
                            "license": "open"})
        if not kept_pmc:
            out.append({**base, "query": alias, "source": "pmc", "hits": 0, "raw_hits": raw_pmc,
                        "kind": "", "pmid": "", "pmcid": "", "doi": "", "title": "",
                        "year": "", "similarity": "", "license": ""})
        time.sleep(per_alias_pause)

        # ---- Crossref (fuzzy: strict grading, optional source) -------------
        if "crossref" not in sources:
            items = []
        else:
            try:
                items = crossref(alias, rows=20)
            except Exception:
                items = []
        kept = 0
        for it in items:
            title = ((it.get("title") or [""])[0] or "").strip()
            if not title or len(title) < 20:
                continue
            score = fuzz.token_sort_ratio(alias.lower(), title.lower())
            kind = title_kind(title, alias, genera, strict=True)
            if not kind:
                continue
            lic = it.get("license") or []
            kept += 1
            out.append({
                **base, "query": alias, "source": "crossref", "hits": kept,
                "raw_hits": len(items), "kind": kind, "pmid": "", "pmcid": "",
                "doi": it.get("DOI", ""), "title": title,
                "year": str((it.get("issued", {}).get("date-parts") or [[""]])[0][0] or ""),
                "similarity": f"{score:.0f}{kind}",
                "license": "cc" if any("creativecommons" in str(l.get("URL", "")) for l in lic) else "",
            })
        if not kept:
            out.append({**base, "query": alias, "source": "crossref", "hits": 0,
                        "raw_hits": len(items), "kind": "", "pmid": "", "pmcid": "",
                        "doi": "", "title": "", "year": "", "similarity": "", "license": ""})
        time.sleep(per_alias_pause)


def pick_gap(rows: list[dict], gap: str, limit: int, sample: str = "top",
             seed: int = 42) -> list[dict]:
    """Pick species with a real gap.

    sample="top"    ranks by ref_records, i.e. the best-documented gap species. Use it to
                    test the pipeline, never to estimate yield: those are the easy cases.
    sample="random" draws uniformly from the gap pool, which is what a scale estimate needs.
    """
    key = {
        "photo": lambda r: (r.get("gap_photo") or 0) == 1,
        "symptom": lambda r: (r.get("has_symptom") or 0) == 0,
        "vector": lambda r: (r.get("vector_status") or "") != "vector_taxon",
        "host": lambda r: (r.get("n_hosts_curated") or 0) <= 1,
    }[gap]
    pool = [r for r in rows if key(r) and (r.get("ref_records") or 0) > 0]
    if sample == "random":
        import random
        rng = random.Random(seed)
        pool.sort(key=lambda r: r["ictv_name"])
        return rng.sample(pool, min(limit, len(pool)))
    pool.sort(key=lambda r: -(int(r.get("ref_records") or 0)))
    return pool[:limit]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", nargs="*", default=None, help="explicit ICTV names")
    ap.add_argument("--gap", choices=["photo", "symptom", "vector", "host"], default="photo")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--sample", choices=["top", "random"], default="top",
                    help="top = best-documented gap species (pipeline test); "
                         "random = uniform draw from the gap pool (yield estimate)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default="probe_literature.tsv")
    ap.add_argument("--field", choices=["all", "ta"], default="ta",
                    help="ta (default) = quoted phrase restricted to Title/Abstract, never "
                         "widened by PubMed; all = quoted phrase over All Fields with a "
                         "warninglist guard")
    args = ap.parse_args()

    rows = load_matrix()
    if args.names:
        wanted = {n.lower() for n in args.names}
        targets = [r for r in rows if (r.get("ictv_name") or "").lower() in wanted]
    else:
        targets = pick_gap(rows, args.gap, args.limit, sample=args.sample, seed=args.seed)

    print(f"probing {len(targets)} species")
    out: list[dict] = []
    for i, row in enumerate(targets, 1):
        n_before = len(out)
        probe_species(row, out, field=args.field)
        pm = max([o["hits"] for o in out[n_before:] if o["source"] == "pubmed"] or [0])
        pmc = max([o["hits"] for o in out[n_before:] if o["source"] == "pmc"] or [0])
        print(f"  [{i}/{len(targets)}] {row['ictv_name']}: pubmed={pm} pmc={pmc}")

    import csv
    cols = ["ictv_name", "family", "host_records", "vector_status", "photos", "query",
            "source", "hits", "raw_hits", "kind", "pmid", "pmcid", "doi", "title",
            "year", "similarity", "license"]
    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t")
        w.writeheader()
        w.writerows(out)
    print("wrote", args.out, len(out), "rows")


if __name__ == "__main__":
    main()
