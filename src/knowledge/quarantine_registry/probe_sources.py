# -*- coding: utf-8 -*-
"""Probe candidate official regulatory sources and record provenance.

This tool does NOT scrape QPD. It takes a hand-curated TSV of candidate URLs
(WTO SPS, NPPO, official gazette, EUR-Lex, FAOLEX, ...) and records HTTP status,
final URL, content type, size, SHA-256 and an optional local copy.

Input columns (tab-separated, header required):
  iso3  country  authority  instrument_title  instrument_type  doc_number
  date  language  candidate_url  source_tier  notes

Usage:
  python src/knowledge/quarantine_registry/probe_sources.py data/source_candidates.tsv
  python src/knowledge/quarantine_registry/probe_sources.py data/source_candidates.tsv --download

Outputs (under src/knowledge/quarantine_registry/out/):
  source_probe.tsv
  source_probe.json
  downloads/<iso3>/<sha256-prefix>_<filename>   (only with --download)
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
DOWNLOADS = os.path.join(OUT, "downloads")
UA = "PlantVirusDB-source-probe/1.0 (+regulatory provenance check)"
FIELDS = ["iso3", "country", "authority", "instrument_title", "instrument_type",
          "doc_number", "date", "language", "candidate_url", "source_tier", "notes"]


def read_tsv(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    yield from csv.DictReader(text.splitlines(), delimiter="\t")


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def safe_name(url, content_type):
    base = os.path.basename(urllib.parse.urlparse(url).path) or "source"
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base)[:120]
    if "." not in base:
        ext = ".pdf" if "pdf" in (content_type or "").lower() else ".bin"
        base += ext
    return base


def probe(row, download, max_bytes):
    url = (row.get("candidate_url") or "").strip()
    rec = {k: (row.get(k) or "").strip() for k in FIELDS}
    rec.update({
        "status": "skipped",
        "http_status": "",
        "final_url": "",
        "content_type": "",
        "bytes": 0,
        "sha256": "",
        "official_domain": "",
        "error": "",
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "local_path": "",
    })
    if not url:
        rec["error"] = "empty candidate_url"
        return rec
    if not url.lower().startswith(("http://", "https://")):
        rec["error"] = "not http(s)"
        return rec
    host = urllib.parse.urlparse(url).netloc.lower()
    rec["official_domain"] = "yes" if re.search(
        r"(^|\.)(gov|govt|gob|gouv|gc\.ca|europa\.eu|wto\.org|ippc\.int|fao\.org|"
        r"maff\.go\.jp|moa\.gov\.cn|inspection\.canada\.ca|aphis\.usda\.gov)$", host) else "unknown"
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = resp.read(max_bytes + 1)
            rec["http_status"] = resp.status
            rec["final_url"] = resp.geturl()
            rec["content_type"] = resp.headers.get("Content-Type", "")
            rec["bytes"] = len(data)
            rec["sha256"] = fingerprint(data[:max_bytes])
            if len(data) > max_bytes:
                rec["status"] = "truncated"
                rec["error"] = "response exceeds max_bytes; hash covers first %d bytes" % max_bytes
            else:
                rec["status"] = "ok"
            if download and rec["status"] == "ok":
                folder = os.path.join(DOWNLOADS, rec["iso3"] or "UNK")
                os.makedirs(folder, exist_ok=True)
                name = rec["sha256"][:12] + "_" + safe_name(rec["final_url"], rec["content_type"])
                path = os.path.join(folder, name)
                with open(path, "wb") as fh:
                    fh.write(data)
                rec["local_path"] = os.path.relpath(path, HERE)
    except urllib.error.HTTPError as exc:
        rec["status"] = "http_error"
        rec["http_status"] = exc.code
        rec["error"] = str(exc)
    except Exception as exc:  # noqa: BLE001 - provenance tool must record every failure
        rec["status"] = "error"
        rec["error"] = "%s: %s" % (type(exc).__name__, exc)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", help="TSV with candidate official sources")
    ap.add_argument("--download", action="store_true", help="save a local copy of each OK response")
    ap.add_argument("--max-bytes", type=int, default=40 * 1024 * 1024,
                    help="maximum response bytes to read (default 40 MiB)")
    ap.add_argument("--out-prefix", default="source_probe")
    args = ap.parse_args()

    rows = list(read_tsv(args.input))
    if not rows:
        print("no rows", file=sys.stderr)
        return 1
    results = []
    seen = {}
    for row in rows:
        rec = probe(row, args.download, args.max_bytes)
        if rec["sha256"]:
            if rec["sha256"] in seen:
                rec["duplicate_of"] = seen[rec["sha256"]]
            else:
                seen[rec["sha256"]] = rec["candidate_url"]
        results.append(rec)
        print("%-4s %-8s %-4s %s" % (rec["iso3"], rec["status"], rec["http_status"],
                                     rec["final_url"] or rec["candidate_url"]))

    os.makedirs(OUT, exist_ok=True)
    tsv = os.path.join(OUT, args.out_prefix + ".tsv")
    with open(tsv, "w", encoding="utf-8", newline="\n") as fh:
        cols = FIELDS + ["status", "http_status", "final_url", "content_type", "bytes",
                         "sha256", "official_domain", "duplicate_of", "retrieved_at",
                         "local_path", "error"]
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(results)
    js = os.path.join(OUT, args.out_prefix + ".json")
    with open(js, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "results": results}, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    ok = sum(1 for r in results if r["status"] == "ok")
    print("\n%d/%d ok; wrote %s and %s" % (ok, len(results), os.path.relpath(tsv, HERE), os.path.relpath(js, HERE)))
    return 0 if ok == len(results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
