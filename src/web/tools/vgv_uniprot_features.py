#!/usr/bin/env python3
"""Export UniProt protein features into VGV prodomain.json for plant-virus tracks.

For every protein in a VGV track we look up its UniProt entry by RefSeq protein ID,
then convert UniProt feature coordinates (amino acids) back to genome nucleotide
coordinates using the CDS row from the PlantVirusDB reference CDS table.

The output merges with existing Pfam domains already present in prodomain.json,
so a single track can render:
  - Pfam domains (feature: "Domain")
  - UniProt Regions / Signal peptides / Transmembrane / Chains / Disulfide bonds /
    Glycosylation / Mutations / Structure / Conflicts / Repeats / Other annotations

Usage:
  python tools/vgv_uniprot_features.py --all
  python tools/vgv_uniprot_features.py --accession NC_038448.1
  python tools/vgv_uniprot_features.py --all --refresh

Requires network access to rest.uniprot.org. Optional Biopython is used as a
fallback alignment mapper when the UniProt sequence differs in length from the
PlantVirusDB translation.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DEFAULT_TRACK_DIR = os.path.join(ROOT, "src/web/site", "tools", "vgv", "track")
DEFAULT_CDS = os.path.join(ROOT, "src/db_builder/orf_annotation", "static_data", "reference_cds.tsv")
DEFAULT_CACHE = os.path.join(ROOT, "src/web/tools", ".cache", "vgv_uniprot")
UNIPROT = "https://rest.uniprot.org/uniprotkb/search"

# UniProt feature type -> VGV track id (see proTypeToId in gb.js)
FEATURE_TO_TRACK = {
    "Signal peptide": "prosig",
    "Transmembrane": "protra",
    "Intramembrane": "protra",
    "Chain": "procha",
    "Peptide": "procha",
    "Propeptide": "procha",
    "Domain": "prodom",
    "Topological domain": "prodom",
    "Zinc finger": "prodom",
    "Region": "proreg",
    "Disulfide bond": "prodis",
    "Cross-link": "prodis",
    "Glycosylation": "progly",
    "Modified residue": "progly",
    "Lipidation": "progly",
    "Mutagenesis": "promut",
    "Natural variant": "promut",
    "Helix": "prostr",
    "Turn": "prostr",
    "Beta strand": "prostr",
    "Coiled coil": "prostr",
    "Sequence conflict": "procon",
    "Repeat": "prorep",
}
# Everything else (Active site, Binding site, Motif, Compositional bias, ...)
# goes to the original VGV "Other annotations" track.
DEFAULT_TRACK = "prooth"


def log(msg: str) -> None:
    print(msg, flush=True)


def load_cds(path: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            pid = (row.get("protein_id") or "").strip()
            if not pid:
                continue
            try:
                out[pid] = {
                    "genome": row.get("genome", ""),
                    "strand": (row.get("strand") or "+").strip(),
                    "start": int(row.get("start") or 0),
                    "end": int(row.get("end") or 0),
                    "length": int(row.get("length") or 0),
                }
            except ValueError:
                continue
    return out


def load_proteins(track_dir: str, acc: str) -> list[dict[str, Any]]:
    path = os.path.join(track_dir, acc, "proseq.json")
    if not os.path.exists(path):
        return []
    data = json.load(open(path, encoding="utf-8"))
    return data.get("pros", [])


def uniprot_query(ids: list[str], cache_dir: str, acc: str, refresh: bool) -> list[dict[str, Any]]:
    cache_path = os.path.join(cache_dir, acc + ".json")
    if os.path.exists(cache_path) and not refresh:
        try:
            return json.load(open(cache_path, encoding="utf-8")).get("results", [])
        except Exception:
            pass
    # Batch OR query; 10 IDs per request keeps URLs short and result windows small.
    results: list[dict[str, Any]] = []
    for i in range(0, len(ids), 10):
        chunk = ids[i:i + 10]
        query = "(" + " OR ".join("xref:refseq-" + x for x in chunk) + ")"
        params = urllib.parse.urlencode({"query": query, "format": "json", "size": 100})
        url = UNIPROT + "?" + params
        last = None
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "PlantVirusDB-VGV/1.0"})
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.load(resp)
                results.extend(data.get("results", []))
                last = None
                break
            except Exception as exc:  # network/rate limit
                last = exc
                time.sleep(1.5 * (attempt + 1))
        if last is not None:
            log(f"  ! UniProt query failed for {acc} chunk {i//10}: {last}")
        time.sleep(0.25)
    os.makedirs(cache_dir, exist_ok=True)
    json.dump({"accession": acc, "query_ids": ids, "results": results},
              open(cache_path, "w", encoding="utf-8"), ensure_ascii=False)
    return results


def align_map(query: str, target: str) -> list[tuple[int, int, int, int]]:
    """Return alignment blocks (q_start, q_end, t_start, t_end), 0-based, end exclusive."""
    try:
        from Bio.Align import PairwiseAligner
    except Exception:
        return []
    aligner = PairwiseAligner()
    aligner.mode = "global"
    aligner.match_score = 2
    aligner.mismatch_score = -1
    aligner.open_gap_score = -5
    aligner.extend_gap_score = -0.5
    try:
        aln = aligner.align(query, target)[0]
        blocks = []
        qblocks, tblocks = aln.aligned
        for (qs, qe), (ts, te) in zip(qblocks, tblocks):
            blocks.append((int(qs), int(qe), int(ts), int(te)))
        return blocks
    except Exception:
        return []


def map_pos(pos0: int, blocks: list[tuple[int, int, int, int]]) -> int | None:
    """Map a 0-based query position to 0-based target position."""
    for qs, qe, ts, te in blocks:
        if qs <= pos0 < qe:
            return ts + (pos0 - qs)
    return None


def feature_to_annos(entry: dict[str, Any], protein: dict[str, Any],
                     cds: dict[str, Any], blocks: list[tuple[int, int, int, int]] | None,
                     offset: int) -> tuple[list[dict[str, Any]], Counter]:
    annos: list[dict[str, Any]] = []
    counts: Counter = Counter()
    plen = len(protein.get("seq") or "")
    if not plen:
        return annos, counts
    strand = cds.get("strand", "+")
    cstart = int(cds.get("start", 0))
    cend = int(cds.get("end", 0))
    if not cstart or not cend:
        return annos, counts

    for feat in entry.get("features", []):
        ftype = feat.get("type", "")
        track = FEATURE_TO_TRACK.get(ftype, DEFAULT_TRACK)
        loc = feat.get("location") or {}
        start = (loc.get("start") or {}).get("value")
        end = (loc.get("end") or {}).get("value")
        if start is None:
            continue
        if end is None:
            end = start
        start0 = int(start) - 1
        end0 = int(end)  # exclusive, 1-based inclusive -> 0-based exclusive

        if blocks:
            ms = map_pos(start0, blocks)
            me = map_pos(max(start0, end0 - 1), blocks)
            if ms is None or me is None:
                continue
            a, b = ms + 1, me + 1
        else:
            a = start0 + 1 - offset
            b = end0 - offset
        if b < 1 or a > plen:
            continue
        a = max(1, a)
        b = min(plen, b)
        if a > b:
            continue

        if strand == "+":
            ns = cstart + (a - 1) * 3
            ne = cstart + (b - 1) * 3 + 2
        else:
            ns = cend - (b - 1) * 3 - 2
            ne = cend - (a - 1) * 3

        desc = (feat.get("description") or "").strip()
        name = desc or ftype
        anno = {
            "seqname": protein.get("entry", ""),
            "feature": "Domain" if ftype in ("Domain", "Topological domain", "Zinc finger") else ftype,
            "start": int(ns),
            "end": int(ne),
            "attributes": {
                "ID": feat.get("featureId") or ftype,
                "Name": name,
                "description": desc,
                "source": "UniProt:" + entry.get("primaryAccession", ""),
            },
        }
        annos.append(anno)
        counts[track] += 1
    return annos, counts


def export_one(acc: str, track_dir: str, cds_map: dict[str, dict[str, Any]],
               cache_dir: str, refresh: bool) -> dict[str, Any]:
    proteins = load_proteins(track_dir, acc)
    if not proteins:
        return {"acc": acc, "error": "no proseq.json/pros"}
    ids = [p.get("entry") for p in proteins if p.get("entry")]
    entries = uniprot_query(ids, cache_dir, acc, refresh)
    by_refseq: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in entries:
        for xref in entry.get("uniProtKBCrossReferences", []):
            if xref.get("database") == "RefSeq" and xref.get("id"):
                by_refseq[xref["id"]].append(entry)

    new_annos: list[dict[str, Any]] = []
    counts: Counter = Counter()
    skipped = 0
    for protein in proteins:
        pid = protein.get("entry")
        pseq = protein.get("seq") or ""
        cds = cds_map.get(pid)
        if not pid or not pseq or not cds:
            skipped += 1
            continue
        candidates = by_refseq.get(pid)
        if not candidates:
            skipped += 1
            continue
        used = False
        for entry in candidates:
            useq = (entry.get("sequence") or {}).get("value") or ""
            if not useq:
                continue
            blocks = None
            offset = 0
            if len(useq) == len(pseq):
                pass
            elif pseq and pseq in useq:
                offset = useq.find(pseq)
            else:
                blocks = align_map(useq, pseq)
                if not blocks:
                    continue
            annos, cnt = feature_to_annos(entry, protein, cds, blocks, offset)
            if annos:
                new_annos.extend(annos)
                counts.update(cnt)
                used = True
        if not used:
            skipped += 1

    # Merge with existing Pfam/previous annotations.
    prodom_path = os.path.join(track_dir, acc, "prodomain.json")
    existing: list[dict[str, Any]] = []
    if os.path.exists(prodom_path):
        try:
            existing = json.load(open(prodom_path, encoding="utf-8")).get("annos", [])
        except Exception:
            existing = []
    seen = set()
    merged: list[dict[str, Any]] = []
    for anno in existing + new_annos:
        key = (anno.get("start"), anno.get("end"), anno.get("feature"),
               (anno.get("attributes") or {}).get("Name"))
        if key in seen:
            continue
        seen.add(key)
        merged.append(anno)
    json.dump({"annos": merged}, open(prodom_path, "w", encoding="utf-8"), ensure_ascii=False)
    return {"acc": acc, "proteins": len(proteins), "uniprot": len(entries),
            "added": len(new_annos), "total": len(merged), "skipped_proteins": skipped,
            "counts": dict(counts)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--accession", action="append", default=[], help="accession to export (repeatable)")
    ap.add_argument("--all", action="store_true", help="all accessions in track index.json")
    ap.add_argument("--track-dir", default=DEFAULT_TRACK_DIR)
    ap.add_argument("--cds", default=DEFAULT_CDS)
    ap.add_argument("--cache", default=DEFAULT_CACHE)
    ap.add_argument("--refresh", action="store_true", help="ignore UniProt response cache")
    args = ap.parse_args()

    if args.all:
        index = json.load(open(os.path.join(args.track_dir, "index.json"), encoding="utf-8"))
        accs = [d["acc"] for d in index]
    else:
        accs = args.accession
    if not accs:
        ap.error("give --all or --accession")

    cds_map = load_cds(args.cds)
    log(f"CDS rows: {len(cds_map)}")
    total_added = 0
    summary = []
    for i, acc in enumerate(accs, 1):
        res = export_one(acc, args.track_dir, cds_map, args.cache, args.refresh)
        summary.append(res)
        total_added += res.get("added", 0)
        log(f"[{i}/{len(accs)}] {acc}: added={res.get('added', 0)} total={res.get('total', 0)} "
            f"counts={res.get('counts', {})} skipped={res.get('skipped_proteins', 0)}")
    out = os.path.join(args.track_dir, "uniprot_features_summary.json")
    json.dump({"total_added": total_added, "tracks": summary},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    log(f"done: added {total_added} features; summary -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
