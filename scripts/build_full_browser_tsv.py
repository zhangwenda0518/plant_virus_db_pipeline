#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_full_browser_tsv.py — split the full GenBank layer for the web browser.

The full table is ~68 MB / 213k rows, which is slow to download and parse in a
browser.  This script produces:

  data/site/Plant_Virus_Full.Segmented.Info.tsv    (~16 MB raw / 1.1 MB gz)
  data/site/Plant_Virus_Full.NonSegmented.Info.tsv (~53 MB raw / 3.6 MB gz)
  data/site/full_sequence_facets.json              (family/segment/species facets)

plus .gz / .br companions so nginx gzip_static / brotli_static can serve
compressed payloads without per-request CPU.

Usage:
  python3 scripts/build_full_browser_tsv.py
  python3 scripts/build_full_browser_tsv.py --full data/site/Plant_Virus_Full.Info.tsv
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FULL = ROOT / "data" / "site" / "Plant_Virus_Full.Info.tsv"
DEFAULT_REF = ROOT / "data" / "site" / "Plant_Virus_Ref.nr.Info.tsv"


def gzip_file(path: Path, level: int = 9) -> int:
    """Write path + '.gz' deterministically (mtime=0) and return its size."""
    out = Path(str(path) + ".gz")
    tmp = Path(str(out) + ".tmp")
    with open(path, "rb") as src, open(tmp, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=level, mtime=0) as gz:
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                gz.write(chunk)
    os.replace(tmp, out)
    return out.stat().st_size


def brotli_file(path: Path, quality: int = 10) -> int | None:
    """Optional: write path + '.br' with the brotli CLI when available."""
    exe = shutil.which("brotli")
    if not exe:
        return None
    out = Path(str(path) + ".br")
    tmp = Path(str(out) + ".tmp")
    r = subprocess.run([exe, "-f", "-q", str(quality), "-o", str(tmp), str(path)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if r.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        return None
    os.replace(tmp, out)
    return out.stat().st_size


def split_full(full: Path, outdir: Path) -> None:
    seg = outdir / "Plant_Virus_Full.Segmented.Info.tsv"
    non = outdir / "Plant_Virus_Full.NonSegmented.Info.tsv"
    facets_path = outdir / "full_sequence_facets.json"
    with open(full, encoding="utf-8", errors="replace", newline="") as src:
        reader = csv.reader(src, delimiter="\t")
        header = next(reader)
        idx = {name: i for i, name in enumerate(header)}
        ci = idx.get("Category")
        if ci is None:
            sys.exit("Full TSV has no Category column; cannot split")
        fi = idx.get("Family")
        si = idx.get("Species_ICTV", idx.get("Species_NCBI"))
        gi = idx.get("Segment_std", idx.get("Segment"))
        families = {}
        segments = {}
        species = set()
        species_seg = set()
        species_non = set()
        fs = open(seg, "w", encoding="utf-8", newline="")
        fn = open(non, "w", encoding="utf-8", newline="")
        try:
            ws = csv.writer(fs, delimiter="\t", lineterminator="\n")
            wn = csv.writer(fn, delimiter="\t", lineterminator="\n")
            ws.writerow(header)
            wn.writerow(header)
            ns = nn = 0
            for row in reader:
                cat = row[ci] if ci < len(row) else ""
                fam = (row[fi] if fi is not None and fi < len(row) else "").strip()
                sp = (row[si] if si is not None and si < len(row) else "").strip()
                segv = (row[gi] if gi is not None and gi < len(row) else "").strip()
                if fam:
                    families[fam] = families.get(fam, 0) + 1
                if sp:
                    species.add(sp)
                if segv:
                    segments[segv] = segments.get(segv, 0) + 1
                if cat.startswith("Segmented"):
                    ws.writerow(row)
                    ns += 1
                    if sp:
                        species_seg.add(sp)
                elif cat.startswith("NonSegmented"):
                    wn.writerow(row)
                    nn += 1
                    if sp:
                        species_non.add(sp)
        finally:
            fs.close()
            fn.close()
    facets = {
        "families": sorted(families.items(), key=lambda kv: (-kv[1], kv[0])),
        "segments": sorted(segments.items(), key=lambda kv: (-kv[1], kv[0])),
        "species": sorted(species),
        "species_by_layout": {
            "segmented": sorted(species_seg),
            "nonsegmented": sorted(species_non),
        },
        "counts": {"segmented": ns, "nonsegmented": nn, "species": len(species)},
    }
    facets_path.write_text(json.dumps(facets, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("Segmented:     %s rows -> %s" % (format(ns, ","), seg))
    print("NonSegmented:  %s rows -> %s" % (format(nn, ","), non))
    print("Facets:        %d families, %d segments, %s species -> %s"
          % (len(families), len(segments), format(len(species), ","), facets_path))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", default=str(DEFAULT_FULL))
    ap.add_argument("--ref", default=str(DEFAULT_REF))
    ap.add_argument("--outdir", default=str(ROOT / "data" / "site"))
    args = ap.parse_args()

    full = Path(args.full)
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    if not full.exists():
        sys.exit("missing full TSV: %s" % full)

    split_full(full, outdir)
    for p in [outdir / "Plant_Virus_Full.Segmented.Info.tsv",
              outdir / "Plant_Virus_Full.NonSegmented.Info.tsv",
              outdir / "full_sequence_facets.json",
              full,
              Path(args.ref)]:
        if not p.exists():
            continue
        raw = p.stat().st_size
        gz = gzip_file(p)
        br = brotli_file(p)
        extra = (", br %.2f MB" % (br / 1e6)) if br else ""
        print("compress %s: %.1f MB -> gz %.2f MB%s" % (p.name, raw / 1e6, gz / 1e6, extra))


if __name__ == "__main__":
    main()
