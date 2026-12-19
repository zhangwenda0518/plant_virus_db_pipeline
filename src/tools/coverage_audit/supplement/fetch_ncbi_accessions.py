#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/fetch_ncbi_accessions.py

按 GenBank accession 拉取序列与元数据，写到 staging 目录，不修改主库。

用法：
  python src/tools/coverage_audit/supplement/fetch_ncbi_accessions.py \
      --accessions AF256200 AF327559 AF256201

输出：
  out/supplement/ncbi_accessions.tsv
  out/supplement/ncbi_accessions.fasta
  out/supplement/ncbi_fetch.log
"""
from __future__ import annotations

import argparse
import csv
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
OUT = ROOT / "src/tools/coverage_audit" / "out" / "supplement"
OUT.mkdir(parents=True, exist_ok=True)
BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"


def fetch_genbank(acc: str, retries: int = 3) -> str:
    params = urllib.parse.urlencode({
        "db": "nuccore", "id": acc, "rettype": "gb", "retmode": "text",
    })
    url = f"{BASE}?{params}"
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "plant-virus-db-audit/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"fetch failed for {acc}: {last}")


def parse_genbank(text: str) -> dict:
    out = {
        "accession": "", "version": "", "definition": "", "organism": "",
        "taxid": "", "length": "", "topology": "", "molecule": "",
        "host": "", "geo": "", "collection_date": "", "isolate": "",
        "segment": "", "sequence": "",
    }
    m = re.search(r"^LOCUS\s+(\S+)\s+(\d+)\s+bp\s+(\S+)\s+(\S+)", text, re.M)
    if m:
        out["accession"] = m.group(1)
        out["length"] = m.group(2)
        out["molecule"] = m.group(3)
        out["topology"] = m.group(4)
    m = re.search(r"^DEFINITION\s+(.+?)(?=\nACCESSION|\nVERSION|\nKEYWORDS)", text, re.S | re.M)
    if m:
        out["definition"] = re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"^VERSION\s+(\S+)", text, re.M)
    if m:
        out["version"] = m.group(1)
    m = re.search(r"^ACCESSION\s+(\S+)", text, re.M)
    if m and not out["accession"]:
        out["accession"] = m.group(1)
    m = re.search(r"^\s+ORGANISM\s+(.+)$", text, re.M)
    if m:
        out["organism"] = m.group(1).strip()
    m = re.search(r'db_xref="taxon:(\d+)"', text)
    if m:
        out["taxid"] = m.group(1)
    for key, pat in [
        ("host", r'/host="([^"]+)"'),
        ("geo", r'/geo_loc_name="([^"]+)"'),
        ("collection_date", r'/collection_date="([^"]+)"'),
        ("isolate", r'/isolate="([^"]+)"'),
        ("segment", r'/segment="([^"]+)"'),
    ]:
        m = re.search(pat, text)
        if m:
            out[key] = m.group(1)
    # sequence: after ORIGIN
    m = re.search(r"^ORIGIN\s*\n(.*?)^//", text, re.S | re.M)
    if m:
        seq = re.sub(r"[^A-Za-z]", "", m.group(1)).upper()
        out["sequence"] = seq
        if not out["length"]:
            out["length"] = str(len(seq))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--accessions", nargs="+", required=True)
    ap.add_argument("--delay", type=float, default=0.4)
    args = ap.parse_args()

    rows = []
    log_lines = []
    for acc in args.accessions:
        try:
            text = fetch_genbank(acc)
            rec = parse_genbank(text)
            rec["requested"] = acc
            rows.append(rec)
            log_lines.append(f"OK\t{acc}\t{rec['version']}\t{rec['length']}\t{rec['organism']}")
            print(f"[ok] {acc} -> {rec['version']} {rec['length']} bp {rec['organism']}")
        except Exception as e:  # noqa: BLE001
            log_lines.append(f"ERR\t{acc}\t{e}")
            print(f"[err] {acc}: {e}")
        time.sleep(args.delay)

    cols = ["requested", "accession", "version", "definition", "organism", "taxid",
            "length", "topology", "molecule", "host", "geo", "collection_date",
            "isolate", "segment"]
    with open(OUT / "ncbi_accessions.tsv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    with open(OUT / "ncbi_accessions.fasta", "w", encoding="utf-8") as fh:
        for r in rows:
            if not r["sequence"]:
                continue
            header = (f">{r['version'] or r['requested']} {r['organism']} "
                      f"{r['definition']} [host={r['host']}; geo={r['geo']}; "
                      f"date={r['collection_date']}; taxid={r['taxid']}]")
            fh.write(header + "\n")
            seq = r["sequence"]
            for i in range(0, len(seq), 70):
                fh.write(seq[i:i + 70] + "\n")

    (OUT / "ncbi_fetch.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    print(f"\nWrote {len(rows)} records to {OUT}")


if __name__ == "__main__":
    main()
