#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ref_lit_abstracts.py — abstract supplement pass for ref_virus_lit_batch results.

Reads out/results/*.json, collects every unique paper (MED by pmid, PPR by ext_id),
fetches abstracts incrementally into out/abstracts.tsv (resumable; re-run skips
already-fetched ids), then the next merge in ref_virus_lit_batch.py injects the
`abstract` column into ref_virus_literature.tsv.

  MED   -> PubMed efetch XML, 200 ids/request (NCBI 3 req/s no key)
  PPR   -> Europe PMC search (SRC:PPR AND (EXT_ID:... OR ...)), chunks of 40,
           resultType=core -> abstractText

Usage:
  python ref_lit_abstracts.py [--outdir out] [--sleep 0.4] [--batch 200]
"""
import argparse, json, os, re, sys, time
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.parse import urlencode
from xml.etree import ElementTree as ET

NCBI_EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
EPMC_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
UA = "plant_virus_db_pipeline/ref_lit_abstracts (local research use)"

def clean(s):
    return re.sub(r"[\t\r\n]+", " ", str(s or "")).strip()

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

def collect_papers(outdir):
    """ext_id -> (src, virus_names list) across all results."""
    papers = {}
    for jf in sorted((outdir / "results").glob("*.json")):
        try:
            rec = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            continue
        vn = rec.get("display_name", "")
        for p in rec.get("papers", []):
            src = p.get("src", "")
            eid = p.get("ext_id", "")
            if not src or not eid:
                continue
            it = papers.setdefault(src + ":" + eid,
                                   {"src": src, "ext_id": eid, "viruses": set()})
            it["viruses"].add(vn)
    return papers

def pubmed_abstracts(pmids, sleep=0.4):
    """pmids list -> {pmid: abstract} via efetch XML (200/request)."""
    out = {}
    for i in range(0, len(pmids), 200):
        chunk = pmids[i:i + 200]
        url = NCBI_EFETCH + "?" + urlencode(
            {"db": "pubmed", "id": ",".join(chunk), "retmode": "xml"})
        xml_text = http_get(url).decode("utf-8", "replace")
        try:
            root = ET.fromstring(xml_text)
            for art in root.findall(".//PubmedArticle"):
                pmid = (art.findtext(".//PMID") or "").strip()
                if not pmid:
                    continue
                parts = []
                for at in art.findall(".//Abstract/AbstractText"):
                    label = at.get("Label")
                    txt = "".join(at.itertext())
                    if label:
                        parts.append(label + ": " + txt)
                    else:
                        parts.append(txt)
                out[pmid] = clean(" ".join(parts))
        except ET.ParseError as e:
            print(f"    [xml-parse-fail] batch {i}: {e}")
        time.sleep(sleep)
    return out

def epmc_ppr_abstracts(ppr_ids, sleep=0.4):
    """PPR ext_ids -> {id: abstract} via EPMC core search OR-batches of 40."""
    out = {}
    ids = list(ppr_ids)
    for i in range(0, len(ids), 40):
        chunk = ids[i:i + 40]
        cond = " OR ".join('EXT_ID:"' + x + '"' for x in chunk)
        q = "(SRC:PPR AND (" + cond + "))"
        url = EPMC_URL + "?" + urlencode(
            {"query": q, "format": "json", "pageSize": 100,
             "resultType": "core"})
        try:
            d = json.loads(http_get(url).decode("utf-8", "replace"))
            for r in d.get("resultList", {}).get("result", []):
                eid = str(r.get("id", ""))
                if eid:
                    out[eid] = clean(r.get("abstractText", ""))
        except Exception as e:
            print(f"    [ppr-batch-fail] {i}: {e}")
        time.sleep(sleep)
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default=str(Path(__file__).resolve().parent / "out"))
    ap.add_argument("--sleep", type=float, default=0.4)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    outdir = Path(args.outdir)
    papers = collect_papers(outdir)
    med = sorted({p["ext_id"] for p in papers.values() if p["src"] == "MED"
                  and p["ext_id"].isdigit()})
    ppr = sorted({p["ext_id"] for p in papers.values() if p["src"] == "PPR"})
    print(f"  unique papers: MED={len(med)} PPR={len(ppr)}")

    apath = outdir / "abstracts.tsv"
    done = set()
    if apath.exists():
        with open(apath, encoding="utf-8") as f:
            f.readline()
            for line in f:
                eid = line.split("\t", 1)[0].strip()
                if eid:
                    done.add(eid)
    print(f"  already fetched: {len(done)}")

    todo_med = [x for x in med if x not in done]
    todo_ppr = [x for x in ppr if x not in done]
    print(f"  to fetch: MED={len(todo_med)} PPR={len(todo_ppr)}")
    if not todo_med and not todo_ppr:
        print("  nothing to do")
        return

    with open(apath, "a", encoding="utf-8", newline="") as f:
        if apath.stat().st_size == 0:
            f.write("ext_id\tsrc\tabstract\n")
        n = 0
        for i in range(0, len(todo_med), 200):
            chunk = todo_med[i:i + 200]
            ab = pubmed_abstracts(chunk, sleep=args.sleep)
            for pmid in chunk:
                f.write(pmid + "\tMED\t" + ab.get(pmid, "") + "\n")
            n += len(chunk)
            f.flush()
            print(f"  MED {n}/{len(todo_med)}", flush=True)
        n = 0
        for i in range(0, len(todo_ppr), 40):
            chunk = todo_ppr[i:i + 40]
            ab = epmc_ppr_abstracts(chunk, sleep=args.sleep)
            for pid in chunk:
                f.write(pid + "\tPPR\t" + ab.get(pid, "") + "\n")
            n += len(chunk)
            f.flush()
            print(f"  PPR {n}/{len(todo_ppr)}", flush=True)
    print("  done")

if __name__ == "__main__":
    main()
