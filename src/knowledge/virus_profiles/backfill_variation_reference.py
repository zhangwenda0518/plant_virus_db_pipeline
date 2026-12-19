#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Backfill `reference_sequence` in data/site/virus_variation/*.json files.

Each variation file stores the reference accession (`reference`), the alignment
`length` and a per-site A/T/G/C table, but older outputs lack the nucleotide
sequence itself.  The static /viruspage/ needs that sequence to paint a
per-site A/T/G/C heatmap.

The accession is looked up in Plant_Virus_Ref.fasta first; accessions absent
there are looked up in the much larger Plant_Virus_Full.fasta.  Both FASTA
files are streamed and only the wanted records are held in memory.

Usage:
  python src/knowledge/virus_profiles/backfill_variation_reference.py
  python src/knowledge/virus_profiles/backfill_variation_reference.py --fasta data/site/Plant_Virus_Ref.fasta
  python src/knowledge/virus_profiles/backfill_variation_reference.py --dir data/site/virus_variation
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_FASTA = ROOT / "data" / "site" / "Plant_Virus_Ref.fasta"
DEFAULT_FALLBACK_FASTA = ROOT / "data" / "site" / "Plant_Virus_Full.fasta"
DEFAULT_DIR = ROOT / "data" / "site" / "virus_variation"


def log(msg):
    print(msg, flush=True)


def base_accession(accession):
    """PZ630777.1 -> PZ630777 (drop the GenBank version suffix)."""
    return accession.split(".", 1)[0]


def stream_wanted(path, wanted):
    """Yield (accession, sequence) for FASTA records whose accession is wanted.

    The file is read line by line; sequence data of unwanted records is never
    accumulated, so memory use stays proportional to the wanted set.
    """
    header = None
    keep = False
    chunks = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if header is not None and keep:
                    yield header, "".join(chunks)
                words = line[1:].strip().split()
                header = words[0] if words else None
                keep = bool(header) and (
                    header in wanted or base_accession(header) in wanted
                )
                chunks = []
            elif header is not None and keep:
                line = line.strip()
                if line:
                    chunks.append("".join(line.split()))
        if header is not None and keep:
            yield header, "".join(chunks)


def write_json_atomic(path, doc):
    """Write `doc` next to `path` then atomically replace it."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
        fh.flush()
    os.replace(tmp, path)


def collect_records(var_dir):
    """Load every variation document except meta.json."""
    files = sorted(p for p in var_dir.glob("*.json") if p.name != "meta.json")
    records = []
    for path in files:
        try:
            with open(path, encoding="utf-8-sig") as fh:
                doc = json.load(fh)
        except (OSError, ValueError) as exc:
            log("warn: cannot read %s: %s" % (path.name, exc))
            continue
        if not isinstance(doc, dict):
            log("warn: %s is not a JSON object; skipped" % path.name)
            continue
        acc = str(doc.get("reference") or "").strip()
        records.append(
            {
                "path": path,
                "doc": doc,
                "acc": acc,
                "base": base_accession(acc) if acc else "",
                "done": bool(doc.get("reference_sequence")),
            }
        )
    return files, records


def build_wanted(records):
    wanted = set()
    for rec in records:
        if rec["done"] or not rec["acc"]:
            continue
        wanted.add(rec["acc"])
        wanted.add(rec["base"])
    return wanted


def scan_fasta(path, wanted, found):
    """Stream one FASTA and keep sequences for the wanted accessions."""
    hits = 0
    for acc, seq in stream_wanted(path, wanted):
        if not seq or acc in found:
            continue
        found[acc] = seq
        hits += 1
    return hits


def attach(records, found):
    """Add reference_sequence to matching records and persist them."""
    added = 0
    for rec in records:
        if rec["done"]:
            continue
        if rec["acc"]:
            seq = found.get(rec["acc"]) or found.get(rec["base"])
        else:
            seq = ""
        if not seq:
            continue
        rec["doc"]["reference_sequence"] = seq
        length = rec["doc"].get("length")
        if isinstance(length, int) and length != len(seq):
            log(
                "warn: %s reference=%s length field=%d sequence=%d"
                % (rec["path"].name, rec["acc"], length, len(seq))
            )
        write_json_atomic(rec["path"], rec["doc"])
        rec["done"] = True
        added += 1
        log(
            "  backfilled %s reference=%s len=%d"
            % (rec["path"].name, rec["acc"], len(seq))
        )
    return added


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Backfill reference_sequence in virus_variation JSON files"
    )
    ap.add_argument(
        "--fasta",
        default=str(DEFAULT_FASTA),
        help="primary reference FASTA (default: data/site/Plant_Virus_Ref.fasta)",
    )
    ap.add_argument(
        "--fallback-fasta",
        default=str(DEFAULT_FALLBACK_FASTA),
        help="fallback FASTA for accessions absent from --fasta "
        "(default: data/site/Plant_Virus_Full.fasta)",
    )
    ap.add_argument(
        "--dir",
        default=str(DEFAULT_DIR),
        help="directory with variation JSON files "
        "(default: data/site/virus_variation)",
    )
    args = ap.parse_args(argv)

    t0 = time.time()
    var_dir = Path(args.dir)
    if not var_dir.is_dir():
        log("error: variation directory not found: %s" % var_dir)
        return 2

    files, records = collect_records(var_dir)
    pending = sum(1 for rec in records if not rec["done"] and rec["acc"])
    log(
        "variation files: %d (need backfill: %d, already present: %d)"
        % (len(files), pending, sum(1 for rec in records if rec["done"]))
    )

    found = {}
    added = 0
    for fasta in (Path(args.fasta), Path(args.fallback_fasta)):
        wanted = build_wanted(records)
        if not wanted:
            break
        if not fasta.is_file():
            log("skip missing FASTA: %s" % fasta)
        else:
            started = time.time()
            hits = scan_fasta(fasta, wanted, found)
            log(
                "scanned %s: %d matched record(s) in %.1fs"
                % (fasta.name, hits, time.time() - started)
            )
        added += attach(records, found)
        present = sum(1 for rec in records if rec["done"])
        log("after %s: present=%d" % (fasta.name, present))

    present = sum(1 for rec in records if rec["done"])
    missing = [rec for rec in records if not rec["done"]]
    log(
        "files=%d added=%d present=%d missing=%d elapsed=%.1fs"
        % (len(files), added, present, len(files) - present, time.time() - t0)
    )
    if missing:
        shown = ", ".join(
            "%s=%s" % (rec["path"].stem, rec["acc"] or "?") for rec in missing[:10]
        )
        log(
            "reference not found for %d file(s): %s%s"
            % (len(missing), shown, " ..." if len(missing) > 10 else "")
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
