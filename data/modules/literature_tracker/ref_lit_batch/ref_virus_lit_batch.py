#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ref_virus_lit_batch.py — batch retrieval of all literature for every ref plant virus.

Input: Plant_Virus.complete_ref_info TSV (cols incl. Taxid/Species_NCBI/Species_ICTV/Accession)
       or a plain text list (one virus name per line).

Strategy (2026-11 verified API behavior):
  - PubMed E-utils txid[Organism] / [Organism] name search is currently broken
    (silently degrades to All Fields; even txid562 returns 0). NOT used.
  - PRIMARY: Europe PMC  ORGANISM:"<name>"  +  synonym=true  -- maps names to
    NCBI taxonomy, expands synonyms, includes descendants; cursorMark full
    pagination; per-paper dedup.
  - OPTIONAL (--with-phrase): PubMed quoted-phrase free-text search, kept only
    when the phrase survives intact in querytranslation (guards against the
    "Janusivirus portis" -> "portis" collapse that returns junk).
  - Tries Species_NCBI name first, then Species_ICTV name.

Outputs (outdir):
  results/<key>.json         raw hits per virus (resume unit; rerun skips done)
  ref_virus_literature.tsv   virus x paper detail
  ref_virus_lit_summary.tsv  per-virus summary
  errors.log

Usage:
  python ref_virus_lit_batch.py --list <ref_info.tsv> [--outdir DIR]
      [--with-phrase] [--sleep 0.4] [--max-per-virus 0] [--limit N]
      [--merge-only] [--retry-errors]
"""
import argparse, json, os, re, sys, time
from datetime import datetime
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.parse import urlencode, quote

EPMC_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
NCBI_ESEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
NCBI_ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"

UA = "plant_virus_db_pipeline/ref_lit_batch (local research use)"

def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

# ----------------------------- HTTP -----------------------------

def http_get(url, timeout=90, retries=5):
    last = None
    for attempt in range(retries):
        try:
            req = Request(url, headers={"User-Agent": UA})
            with urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as e:
            last = e
            if attempt < retries - 1:
                wait = [4, 8, 16, 30][attempt]
                print(f"    [retry {attempt+1}] {type(e).__name__}: {e} -> wait {wait}s", flush=True)
                time.sleep(wait)
    raise last

def http_json(url, **kw):
    return json.loads(http_get(url, **kw).decode("utf-8", "replace"))

def http_post_json(url, params, timeout=90, retries=5):
    data = urlencode(params).encode("utf-8")
    last = None
    for attempt in range(retries):
        try:
            req = Request(url, headers={"User-Agent": UA}, data=data)
            with urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except Exception as e:
            last = e
            if attempt < retries - 1:
                wait = [4, 8, 16, 30][attempt]
                print(f"    [retry {attempt+1}] {type(e).__name__}: {e} -> wait {wait}s", flush=True)
                time.sleep(wait)
    raise last

# ----------------------------- Europe PMC -----------------------------

def epmc_page(query, cursor=None, page_size=1000, synonym=True):
    params = {"query": query, "format": "json", "pageSize": page_size,
              "resultType": "lite", "synonym": "true" if synonym else "false"}
    if cursor:
        params["cursorMark"] = cursor
    url = EPMC_URL + "?" + urlencode(params)
    d = http_json(url)
    hits = d.get("resultList", {}).get("result", [])
    return hits, int(d.get("hitCount", 0)), d.get("nextCursorMark")

def epmc_search_all(query, max_hits=0, sleep=0.4, synonym=True):
    """cursorMark full pagination. returns (hits, hit_count, complete, pages)"""
    all_hits = []
    seen_cursors = set()
    hits, hit_count, cursor = epmc_page(query, synonym=synonym)
    all_hits.extend(hits)
    pages = 1
    while len(all_hits) < hit_count and cursor and cursor not in seen_cursors:
        seen_cursors.add(cursor)
        time.sleep(sleep)
        hits, hit_count, cursor = epmc_page(query, cursor, synonym=synonym)
        all_hits.extend(hits)
        pages += 1
        if max_hits and len(all_hits) >= max_hits:
            all_hits = all_hits[:max_hits]
            break
    complete = len(all_hits) >= hit_count
    return all_hits, hit_count, complete, pages

# ----------------------------- PubMed phrase search (optional) -----------------------------

def esum_to_hit(uid, doc):
    ids = {a.get("idtype", ""): a.get("value", "") for a in doc.get("articleids", [])}
    auths = [a.get("name", "") for a in doc.get("authors", []) if a.get("authtype") == "Author"]
    short = "; ".join(auths[:3]) + (" et al." if len(auths) > 3 else "")
    year = str(doc.get("pubdate", ""))[:4]
    return {
        "source": "MED",
        "id": uid,
        "pmid": uid,
        "pmcid": ids.get("pmc", ""),
        "doi": ids.get("doi", ""),
        "title": clean(doc.get("title", "")),
        "journal": clean(doc.get("source", "")),
        "year": year if year.isdigit() else "",
        "authors": clean(short),
        "cited_by": "",
        "is_oa": "",
        "in_pmc": "Y" if ids.get("pmc", "") else "",
        "in_epmc": "",
        "first_indexed": "",
        "pub_date": clean(doc.get("pubdate", "")),
        "pub_type": "",
    }

def pubmed_phrase_search(phrase, api_key="", sleep=0.4, batch=200):
    """Quoted-phrase PubMed search; keeps results ONLY when the phrase
    survives intact in querytranslation (no 'portis' collapse).
    returns (hits, count, complete, phrase_kept, pages)"""
    params = {"db": "pubmed", "term": '"' + phrase + '"',
              "retmode": "json", "retmax": 100000, "usehistory": "y"}
    if api_key:
        params["api_key"] = api_key
    d = http_json(NCBI_ESEARCH + "?" + urlencode(params))
    er = d.get("esearchresult", {})
    qtrans = str(er.get("querytranslation", ""))
    kept = ('"' + phrase + '"') in qtrans
    if not kept:
        print(f"    [phrase-collapsed] '{phrase}' -> {qtrans[:60]} -> skip")
        return [], 0, True, False, 1
    count = int(er.get("count", 0))
    ids = er.get("idlist", [])
    complete = len(ids) >= count
    hits = []
    pages = 1
    for ci in range(0, len(ids), batch):
        chunk = ids[ci:ci + batch]
        sparams = {"db": "pubmed", "id": ",".join(chunk), "retmode": "json"}
        if api_key:
            sparams["api_key"] = api_key
        d2 = http_post_json(NCBI_ESUMMARY, sparams)
        res = d2.get("result", {})
        for uid in res.get("uids", []):
            doc = res.get(uid)
            if doc:
                hits.append(esum_to_hit(uid, doc))
        pages += 1
        time.sleep(sleep)
    return hits, count, complete, True, pages

# ----------------------------- hit helpers -----------------------------

def clean(s):
    return re.sub(r"[\t\r\n]+", " ", str(s)).strip()

def hit_key(h):
    return str(h.get("source", "")) + ":" + str(h.get("id", ""))

def add_hit(papers, h, mtype):
    k = hit_key(h)
    if k in papers:
        papers[k]["match"].add(mtype)
        return
    papers[k] = {
        "src": clean(h.get("source", "")),
        "ext_id": clean(h.get("id", "")),
        "pmid": clean(h.get("pmid", "")),
        "pmcid": clean(h.get("pmcid", "")),
        "doi": clean(h.get("doi", "")),
        "title": clean(h.get("title", "")),
        "journal": clean(h.get("journal", "")),
        "year": clean(h.get("year", "")),
        "authors": clean(h.get("authors", "")),
        "cited_by": clean(h.get("cited_by", "")),
        "is_oa": clean(h.get("is_oa", "")),
        "in_pmc": clean(h.get("in_pmc", "")),
        "in_epmc": clean(h.get("in_epmc", "")),
        "first_indexed": clean(h.get("first_indexed", "")),
        "pub_date": clean(h.get("pub_date", "")),
        "pub_type": clean(h.get("pub_type", "")),
        "match": {mtype},
    }

# ----------------------------- per-virus query -----------------------------

def query_virus(entry, args):
    """EPMC ORGANISM name search primary; PubMed phrase optional."""
    ncbi_name = entry.get("name_ncbi", "")
    ictv_name = entry.get("name_ictv", "")
    display = ncbi_name or ictv_name
    rec = {"taxid": entry.get("taxid", ""),
           "name_ncbi": ncbi_name, "name_ictv": ictv_name,
           "display_name": display,
           "accessions": entry.get("accessions", []),
           "ts": now(), "status": "ok", "error": "",
           "n_epmc": 0, "n_pubmed_phrase": 0, "n_union": 0, "pages": 0,
           "complete_epmc": False, "complete_phrase": False,
           "epmc_names_used": [], "phrase_names_used": [],
           "papers": []}
    if not display:
        rec["status"] = "error"
        rec["error"] = "no usable species name"
        return rec
    papers = {}
    epmc_failed = None
    phrase_failed = None
    for nm in dict.fromkeys([ncbi_name, ictv_name]):
        if not nm:
            continue
        try:
            qn = '((TITLE:"' + nm.replace('"', "") + '") OR (ABSTRACT:"' + nm.replace('"', "") + '") OR (FT:"' + nm.replace('"', "") + '"))'
            epmc_run(rec, papers, qn, nm, args)
        except Exception as ex:
            epmc_failed = type(ex).__name__ + ": " + str(ex)
            print(f"    [epmc-fail] {nm}: {epmc_failed}", flush=True)
    if args.with_phrase:
        for nm in dict.fromkeys([ncbi_name, ictv_name]):
            if not nm:
                continue
            try:
                phrase_run(rec, papers, nm, args)
            except Exception as ex:
                phrase_failed = type(ex).__name__ + " (phrase) " + str(ex)[:80]
                print(f"    [phrase-fail] {nm}: {phrase_failed}", flush=True)
    if epmc_failed or phrase_failed:
        rec["status"] = "partial" if (rec["papers"] or rec["n_epmc"]) else "error"
        errs = "; ".join(x for x in [epmc_failed, phrase_failed] if x)
        rec["error"] = errs
    for p in papers.values():
        p["match"] = "+".join(sorted(p["match"]))
    rec["papers"] = list(papers.values())
    rec["n_union"] = len(papers)
    return rec

def epmc_run(rec, papers, qn, nm, args):
    hits, hc, complete, pages = epmc_search_all(
        qn, max_hits=args.max_per_virus, sleep=args.sleep, synonym=True)
    rec["pages"] += pages
    rec["complete_epmc"] = rec["complete_epmc"] or complete
    rec["epmc_names_used"].append(nm)
    rec["n_epmc"] += hc
    for h in hits:
        add_hit(papers, h, "epmc")
    time.sleep(args.sleep)

def phrase_run(rec, papers, nm, args):
    hits, count, complete, kept, pages = pubmed_phrase_search(
        nm, api_key=args.api_key, sleep=args.sleep)
    rec["pages"] += pages
    if kept:
        rec["complete_phrase"] = rec["complete_phrase"] or complete
        rec["phrase_names_used"].append(nm)
        rec["n_pubmed_phrase"] += count
        for h in hits:
            add_hit(papers, h, "pubmed_phrase")

# ----------------------------- input parsing -----------------------------

def parse_ref_tsv(lines):
    """ref-info TSV -> entries grouped by taxid-or-name key."""
    header = [c.strip() for c in lines[0].split("\t")]
    col = {h.lower(): i for i, h in enumerate(header)}
    itax = col.get("taxid")
    isp_ncbi = col.get("species_ncbi")
    isp_ictv = col.get("species_ictv")
    iacc = col.get("accession")
    if itax is None or (isp_ncbi is None and isp_ictv is None):
        sys.exit("[FATAL] input TSV lacks Taxid / species columns: " + str(header))
    by_key = {}
    for line in lines[1:]:
        if not line.strip():
            continue
        p = line.split("\t")
        def g(i, p=p):
            return p[i].strip() if (i is not None and i < len(p)) else ""
        taxid = g(itax)
        name_ncbi = g(isp_ncbi) if isp_ncbi is not None else ""
        name_ictv = g(isp_ictv) if isp_ictv is not None else ""
        if not name_ncbi and not name_ictv:
            continue
        acc = g(iacc)
        key = taxid or ("n_" + (name_ncbi or name_ictv))
        it = by_key.setdefault(key, {"taxid": taxid, "name_ncbi": "",
                                     "name_ictv": "", "accessions": []})
        if not it["name_ncbi"] and name_ncbi:
            it["name_ncbi"] = name_ncbi
        if not it["name_ictv"] and name_ictv:
            it["name_ictv"] = name_ictv
        if acc and acc not in it["accessions"]:
            it["accessions"].append(acc)
    return list(by_key.values())

def parse_name_list(lines):
    """Plain text list: one virus name per line."""
    entries = []
    for raw in lines:
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        entries.append({"taxid": "", "name_ncbi": "", "name_ictv": s, "accessions": []})
    return entries

# ----------------------------- merge & outputs -----------------------------

DETAIL_COLS = ["virus_name", "taxid", "match_type", "src", "ext_id", "pmid",
               "pmcid", "doi", "year", "title", "journal", "authors", "cited_by",
               "is_oa", "in_pmc", "in_epmc", "first_indexed", "pub_date", "pub_type",
               "abstract"]

SUMMARY_COLS = ["virus_name", "taxid", "name_ncbi", "name_ictv", "accessions",
                "n_epmc", "n_pubmed_phrase", "n_union", "status", "complete_epmc",
                "complete_phrase", "epmc_names_used", "phrase_names_used",
                "pages", "ts", "error"]

def write_tsv(path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(clean(r.get(c, "")) for c in cols) + "\n")

def load_abstracts(outdir):
    """abstracts.tsv -> {ext_id: abstract} (optional sidecar from ref_lit_abstracts.py)."""
    apath = outdir / "abstracts.tsv"
    if not apath.exists():
        return {}
    ab = {}
    with open(apath, encoding="utf-8") as f:
        f.readline()
        for line in f:
            parts = line.rstrip(chr(10)).split(chr(9), 2)
            if len(parts) >= 2:
                ab[parts[0].strip()] = parts[2] if len(parts) == 3 else ""
    return ab

def merge_results(outdir):
    abstracts = load_abstracts(outdir)
    recs = []
    for jf in sorted((outdir / "results").glob("*.json")):
        try:
            recs.append(json.loads(jf.read_text(encoding="utf-8")))
        except Exception as e:
            print(f"  [merge-skip] {jf.name}: {e}")
    recs.sort(key=lambda r: (int(r.get("taxid") or 0), r.get("display_name", "")))
    detail_rows = []
    for rec in recs:
        base = {"virus_name": rec.get("display_name", ""),
                "taxid": rec.get("taxid", "")}
        for p in rec.get("papers", []):
            row = dict(base)
            row.update({c: p.get(c, "") for c in DETAIL_COLS if c not in base})
            row["match_type"] = p.get("match", "")
            row["abstract"] = abstracts.get(str(p.get("ext_id", "")), "")
            detail_rows.append(row)
    write_tsv(outdir / "ref_virus_literature.tsv", DETAIL_COLS, detail_rows)
    summary_rows = []
    for r in recs:
        summary_rows.append({
            "virus_name": r.get("display_name", ""),
            "taxid": r.get("taxid", ""),
            "name_ncbi": r.get("name_ncbi", ""),
            "name_ictv": r.get("name_ictv", ""),
            "accessions": ";".join(r.get("accessions", [])),
            "n_epmc": r.get("n_epmc", 0),
            "n_pubmed_phrase": r.get("n_pubmed_phrase", 0),
            "n_union": r.get("n_union", 0),
            "status": r.get("status", ""),
            "complete_epmc": r.get("complete_epmc", ""),
            "complete_phrase": r.get("complete_phrase", ""),
            "epmc_names_used": ";".join(r.get("epmc_names_used", [])),
            "phrase_names_used": ";".join(r.get("phrase_names_used", [])),
            "pages": r.get("pages", 0), "ts": r.get("ts", ""),
            "error": r.get("error", ""),
        })
    write_tsv(outdir / "ref_virus_lit_summary.tsv", SUMMARY_COLS, summary_rows)
    return len(recs), len(detail_rows)

# ----------------------------- main -----------------------------

def main():
    ap = argparse.ArgumentParser(
        description="Batch literature retrieval for every ref plant virus "
                    "(Europe PMC ORGANISM + optional PubMed phrase).")
    ap.add_argument("--list", required=True,
                    help="ref info TSV (Taxid/Species_NCBI/Species_ICTV) or name list")
    ap.add_argument("--outdir", default=str(Path(__file__).resolve().parent / "out"))
    ap.add_argument("--with-phrase", action="store_true",
                    help="add PubMed quoted-phrase search per virus name")
    ap.add_argument("--sleep", type=float, default=0.4)
    ap.add_argument("--max-per-virus", type=int, default=0, help="0 = no cap")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--merge-only", action="store_true")
    ap.add_argument("--retry-errors", action="store_true")
    ap.add_argument("--api-key", default=os.environ.get("NCBI_API_KEY", ""))
    args = ap.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    list_path = Path(args.list)
    if not list_path.exists():
        sys.exit("[FATAL] --list file not found: " + str(list_path))
    outdir = Path(args.outdir)
    (outdir / "results").mkdir(parents=True, exist_ok=True)

    if args.merge_only:
        n_rec, n_det = merge_results(outdir)
        print(f"  merged {n_rec} virus records, {n_det} virus-paper rows")
        return

    log = open(outdir / "errors.log", "a", encoding="utf-8")
    txt = list_path.read_text(encoding="utf-8", errors="replace")
    lines = txt.splitlines()
    if not lines:
        sys.exit("[FATAL] empty input file")
    if ("\t" in lines[0]) and ("taxid" in lines[0].lower()):
        entries = parse_ref_tsv(lines)
    else:
        entries = parse_name_list(lines)
    if not entries:
        sys.exit("[FATAL] no usable rows in input")
    print(f"  loaded {len(entries)} virus entries from {list_path.name}")

    if args.limit:
        entries = entries[:args.limit]
    print(f"  {len(entries)} entries to query")

    n_done = n_err = 0
    t0 = time.time()
    for i, entry in enumerate(entries, 1):
        display = entry.get("name_ncbi") or entry.get("name_ictv") or "unknown"
        safe = entry.get("taxid") or ("name_" + re.sub(r"\W+", "_", display)[:40])
        rpath = outdir / "results" / (safe + ".json")
        if rpath.exists():
            try:
                existing = json.loads(rpath.read_text(encoding="utf-8"))
            except Exception:
                existing = None
            if existing and existing.get("status") in ("error", "partial") and not args.retry_errors:
                print(f"  [{i}/{len(entries)}] SKIP-error {display} (use --retry-errors)")
                continue
            if existing and existing.get("status") not in ("error", "partial"):
                n_done += 1
                print(f"  [{i}/{len(entries)}] SKIP-done {display}")
                continue
        rec = query_virus(entry, args)
        rpath.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        if rec["status"] == "error":
            n_err += 1
            msg = f"{now()}  ERROR {safe} {display}: {rec['error']}"
            print(msg)
            log.write(msg + "\n")
            log.flush()
        else:
            n_done += 1
        print(f"  [{i}/{len(entries)}] {display} -> epmc={rec['n_epmc']} "
              f"phrase={rec['n_pubmed_phrase']} union={rec['n_union']} "
              f"status={rec['status']}", flush=True)
    log.close()
    n_rec, n_det = merge_results(outdir)
    print(f"  merged {n_rec} virus records, {n_det} virus-paper rows")
    print(f"  done: ok={n_done} err={n_err} elapsed={time.time()-t0:.0f}s")

if __name__ == "__main__":
    main()
