#!/usr/bin/env python3
"""Fetch GenBank /isolate and /strain qualifiers for the full-record accessions.

Writes a resumable sidecar so the isolate layer can group on structured fields
instead of parsing GenBank titles:

  data/site/isolate_qualifiers.tsv
  accession  isolate  strain  fetched_at

The builder consumes it with --qualifiers; it is never applied implicitly,
because switching sources changes entity grouping (and therefore PVDB-I ids).

Usage:
  python scripts/fetch_isolate_qualifiers.py --limit 200
  python scripts/fetch_isolate_qualifiers.py            # all 213k accessions
  NCBI_API_KEY=... python scripts/fetch_isolate_qualifiers.py --batch 300

Notes:
  * efetch returns full GenBank XML, so a batch of 300 is ~1-2 MB.
  * Without an API key NCBI allows 3 requests/second; the default sleep keeps
    the job polite. With a key pass --sleep 0.11.
  * Re-running resumes: accessions already in the sidecar are skipped.
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INFO = ROOT / "data" / "site" / "Plant_Virus_Full.Info.tsv"
OUT = ROOT / "data" / "site" / "isolate_qualifiers.tsv"

GBSEQ_RE = re.compile(r"<GBSeq>.*?</GBSeq>", re.S)
ACC_RE = re.compile(r"<GBSeq_accession-version>([^<]+)</GBSeq_accession-version>")
DEF_RE = re.compile(
    r"<GBQualifier_name>(isolate|strain)</GBQualifier_name>\s*"
    r"<GBQualifier_value>([^<]*)</GBQualifier_value>"
)


def read_accessions(path: Path) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            acc = (row.get("Accession") or "").strip()
            if acc and acc not in seen:
                seen.add(acc)
                out.append(acc)
    return out


def read_done(path: Path) -> set[str]:
    if not path.exists():
        return set()
    done: set[str] = set()
    with open(path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            acc = (row.get("accession") or "").strip()
            if acc:
                done.add(acc)
    return done


def fetch(batch: list[str], retries: int = 3) -> str:
    data = urllib.parse.urlencode(
        {"db": "nuccore", "id": ",".join(batch), "retmode": "xml"}
    ).encode()
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi", data=data
            )
            return urllib.request.urlopen(req, timeout=120).read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError) as exc:  # transient
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("efetch failed after %d attempts: %s" % (retries, last))


def parse(xml: str) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    for block in GBSEQ_RE.findall(xml):
        m = ACC_RE.search(block)
        if not m:
            continue
        acc = m.group(1).strip()
        values = {"isolate": "", "strain": ""}
        for name, value in DEF_RE.findall(block):
            if name in values and not values[name]:
                values[name] = value.strip()
        out[acc] = (values.get("isolate", ""), values.get("strain", ""))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--info", type=Path, default=INFO)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--batch", type=int, default=200)
    ap.add_argument("--sleep", type=float, default=0.35,
                    help="seconds between requests (0.11 with an NCBI API key)")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    accessions = read_accessions(args.info)
    done = read_done(args.out)
    todo = [a for a in accessions if a not in done]
    if args.limit:
        todo = todo[: args.limit]
    print(f"accessions={len(accessions)} done={len(done)} todo={len(todo)}")

    header = ["accession", "isolate", "strain", "fetched_at"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    new_file = not args.out.exists()
    stamp = time.strftime("%Y-%m-%d")
    written = 0
    with open(args.out, "a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        if new_file:
            w.writerow(header)
        for i in range(0, len(todo), args.batch):
            batch = todo[i: i + args.batch]
            xml = fetch(batch)
            got = parse(xml)
            for acc in batch:
                if acc not in got:
                    continue
                isolate, strain = got[acc]
                w.writerow([acc, isolate, strain, stamp])
                written += 1
            fh.flush()
            print(f"  {min(i + args.batch, len(todo))}/{len(todo)} fetched={written}")
            if i + args.batch < len(todo):
                time.sleep(args.sleep)

    print(f"wrote {written} rows to {args.out}")


if __name__ == "__main__":
    main()
