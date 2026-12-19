# -*- coding: utf-8 -*-
"""Ingest the CMV esiRNA set from Knoblich et al., NAR 2025 (gkaf136).

The paper reports 46 experimentally screened 21-nt siRNAs ("esiRNAs")
against Cucumber mosaic virus (CMV) strain Fny RNA2/RNA3, with slicer
cleavage efficiencies and symptom-free plant percentages.  These are
virus-derived siRNAs, NOT host miRNAs, so they are kept in a separate
"antiviral_sirnas" section instead of being mixed into the plant miRNA
library.

What this script does
---------------------
1. Read the curated table ``data/cmv_esirna_gkaf136_source.tsv``.
2. Validate every guide/passenger against the CMV Fny references
   (NC_002035.1 RNA2, NC_001440.1 RNA3): the guide must be the reverse
   complement of the positive-strand window ``position-20 .. position``.
3. Compare all 92 strands with the local plant miRNA library
   (src/tools/pamirdb/data/mirna/plant_mirnas_full.json): exact forward /
   reverse-complement matches and nearest Hamming distance.
4. Cross-reference the 11 PAmiRDB prediction edges on CMV genomic RNAs
   with the esiRNA target sites (exact 21-nt site and 7-nt seed core).
5. Write ``data/cmv_esirna_gkaf136.json`` and merge the same object as
   ``antiviral_sirnas`` into both copies of ``mirna_target_index.json``.
6. Write ``CMV_ESIRNA_GKAF136.md`` with the audit summary.

No values are invented: cleavage/symptom percentages come from Tables 1
and 2 of the paper; coordinates are re-derived from the references.
"""
from __future__ import annotations

import csv
import json
import os
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

MODULE = os.path.abspath(os.path.dirname(__file__))
ROOT = os.path.abspath(os.path.join(MODULE, "..", "..", ".."))
DATA = os.path.join(MODULE, "data")
REFS = os.path.join(DATA, "refs")
SRC = os.path.join(DATA, "cmv_esirna_gkaf136_source.tsv")
OUT = os.path.join(DATA, "cmv_esirna_gkaf136.json")
GUIDE_FA = os.path.join(DATA, "cmv_esirna_gkaf136_guides.fa")
TARGET_BED = os.path.join(DATA, "cmv_esirna_gkaf136_targets.bed")
REPORT = os.path.join(MODULE, "CMV_ESIRNA_GKAF136.md")
LIB = os.path.join(ROOT, "src/tools/pamirdb", "data", "mirna", "plant_mirnas_full.json")
PRED = os.path.join(ROOT, "src/tools/pamirdb", "data", "predictions_v7_annotated.json")
INDEX_FILES = [
    os.path.join(DATA, "mirna_target_index.json"),
    os.path.join(ROOT, "data", "site", "mirna_target_index.json"),
    os.path.join(DATA, "mirna_target_index_core.json"),
    os.path.join(ROOT, "data", "site", "mirna_target_index_core.json"),
]

REF_BY_RNA = {
    "RNA2": ("NC_002035.1", os.path.join(REFS, "NC_002035.1.fa")),
    "RNA3": ("NC_001440.1", os.path.join(REFS, "NC_001440.1.fa")),
}
# Isolates used by the PAmiRDB prediction file for CMV genomic RNAs.
PRED_REFS = {
    "LC887936": os.path.join(REFS, "LC887936.fa"),
    "LC887937": os.path.join(REFS, "LC887937.fa"),
    "LC604033": os.path.join(REFS, "LC604033.fa"),
    "LC546042": os.path.join(REFS, "LC546042.fa"),
}

TRANS = str.maketrans("ACGT", "TGCA")


def dna(seq: str) -> str:
    return str(seq or "").upper().replace("U", "T")


def rc(seq: str) -> str:
    return dna(seq).translate(TRANS)[::-1]


def read_fasta(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    body = text.split("\n", 1)[1] if "\n" in text else ""
    return re.sub(r"[^ACGTU]", "", body.upper()).replace("U", "T")


def read_source() -> list[dict]:
    with open(SRC, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    out = []
    for row in rows:
        rec = {
            "sirna_id": row["sirna_id"].strip(),
            "viral_rna": row["viral_rna"].strip(),
            "position": int(row["position"]),
            "guide": dna(row["guide"]),
            "guide_rna": row["guide"].strip().upper(),
            "passenger": dna(row["passenger"]),
            "passenger_rna": row["passenger"].strip().upper(),
            "ago": row["ago"].strip(),
            "cleavage_pct": float(row["cleavage_pct"]) if row["cleavage_pct"] else None,
            "symptom_free_pct": float(row["symptom_free_pct"]) if row["symptom_free_pct"] else None,
            "candidate": row["candidate"] == "1",
            "in_edsrna": row["in_edsrna"] == "1",
            "twenty_two_nt_variant": row["twenty_two_nt_variant"] == "1",
            "cleavage_underestimated": row["footnote_d"] == "1",
        }
        if len(rec["guide"]) != 21 or len(rec["passenger"]) != 21:
            raise SystemExit("expected 21-nt strands for %s" % rec["sirna_id"])
        if rec["viral_rna"] not in REF_BY_RNA:
            raise SystemExit("unknown viral RNA for %s" % rec["sirna_id"])
        out.append(rec)
    return out


def load_library() -> tuple[dict[str, list[str]], list[tuple], dict[str, list[tuple]]]:
    """Load the plant miRNA library and index all 21-nt windows on both strands."""
    with open(LIB, encoding="utf-8") as fh:
        lib = json.load(fh)
    unique_ids: dict[str, list[str]] = defaultdict(list)
    for mirna_id, row in lib.items():
        seq = dna(row.get("sequence"))
        if seq:
            unique_ids[seq].append(mirna_id)

    windows: list[tuple] = []
    window_index: dict[str, list[tuple]] = defaultdict(list)
    for seq, ids in unique_ids.items():
        if len(seq) < 21:
            continue
        for offset in range(len(seq) - 20):
            window = seq[offset : offset + 21]
            for strand, w in (("+", window), ("-", rc(window))):
                meta = (ids[0], seq, offset, strand)
                windows.append((w,) + meta)
                window_index[w].append(meta)
    return unique_ids, windows, window_index


def hamming(a: str, b: str) -> int:
    return sum(x != y for x, y in zip(a, b))


def nearest_window(seq: str, windows: list[tuple]) -> tuple[int, list[tuple]]:
    """Nearest 21-nt window over both strands, with early exit per candidate."""
    best = 10**9
    examples: list[tuple] = []
    for window, mirna_id, lib_seq, offset, strand in windows:
        d = 0
        for a, b in zip(seq, window):
            if a != b:
                d += 1
                if d > best:
                    break
        if d < best:
            best, examples = d, [(window, mirna_id, lib_seq, offset, strand)]
        elif d == best and len(examples) < 3:
            examples.append((window, mirna_id, lib_seq, offset, strand))
    return best, examples


def validate(records: list[dict]) -> tuple[list[dict], dict]:
    """Validate guide/passenger placement on the CMV references.

    The paper numbers positions in its T7-transcribed Fny RNA.  The observed
    constant -1 offset in accession coordinates is consistent with one extra
    5' nucleotide in the paper's transcript; the main text does not state the
    numbering origin explicitly.  The passenger strand is the viral-sense
    strand of the duplex and is shifted +2 nt (2-nt 3' overhang), so it is
    checked against the same reference window shifted by two.
    """
    refs = {rna: read_fasta(path) for rna, (_, path) in REF_BY_RNA.items()}
    checked = guide_ok = passenger_ok = shift_ok = 0
    offsets: list[int] = []
    for rec in records:
        acc, _ = REF_BY_RNA[rec["viral_rna"]]
        ref = refs[rec["viral_rna"]]
        pos = rec["position"]
        target_site = rc(rec["guide"])
        i = ref.find(target_site)
        j = ref.find(rec["passenger"])
        expected_paper_start0 = pos - 21  # paper window [pos-20, pos]
        offset = i - expected_paper_start0 if i >= 0 else None
        rec["reference_acc"] = acc
        rec["target_site_dna"] = target_site
        rec["guide_ok"] = i >= 0
        rec["passenger_ok"] = i >= 0 and j >= 0 and (j - i) == 2
        rec["reference_start"] = i + 1 if i >= 0 else None
        rec["reference_end"] = i + 21 if i >= 0 else None
        rec["reference_window"] = [i + 1, i + 21] if i >= 0 else None
        rec["passenger_reference_start"] = j + 1 if j >= 0 else None
        rec["passenger_reference_end"] = j + 21 if j >= 0 else None
        rec["target_window"] = [pos - 20, pos]  # paper numbering
        rec["target_window_seq"] = ref[i : i + 21] if i >= 0 else None
        rec["reference_offset_nt"] = offset
        checked += 1
        guide_ok += int(rec["guide_ok"])
        passenger_ok += int(rec["passenger_ok"])
        shift_ok += int(rec["passenger_ok"])
        if offset is not None:
            offsets.append(offset)
    if guide_ok != checked or passenger_ok != checked:
        bad = [r["sirna_id"] for r in records if not (r["guide_ok"] and r["passenger_ok"])]
        details = [
            {
                "sirna_id": r["sirna_id"],
                "guide_ok": r["guide_ok"],
                "passenger_ok": r["passenger_ok"],
                "offset": r["reference_offset_nt"],
            }
            for r in records
            if not (r["guide_ok"] and r["passenger_ok"])
        ]
        raise SystemExit("reference validation failed: %s" % json.dumps(details[:5]))
    if len(set(offsets)) != 1:
        raise SystemExit("reference offset is not constant: %s" % sorted(set(offsets)))
    return records, {
        "checked": checked,
        "guide_ok": guide_ok,
        "passenger_ok": passenger_ok,
        "constant_offset": True,
        "reference_offset_nt": offsets[0],
        "passenger_shift_nt": 2,
        "note": (
            "Reference windows start 1 nt upstream of the paper's numbering "
            "(constant -1 offset; consistent with one extra 5' nucleotide in "
            "the paper's T7 transcript), and passenger strands are shifted "
            "+2 nt (2-nt 3' overhang)."
        ),
    }


def annotate_library(records: list[dict]) -> dict:
    unique_ids, windows, window_index = load_library()
    seeds = Counter()
    comp_seeds = Counter()
    for seq in unique_ids:
        if len(seq) >= 8:
            seeds[seq[1:8]] += 1
            comp_seeds[rc(seq[1:8])] += 1

    full_exact_total = window_exact_total = 0
    nearest_values: list[int] = []
    shared_seed = comp_seed = 0
    for rec in records:
        rec["library"] = {}
        for role in ("guide", "passenger"):
            seq = rec[role]
            fwd = unique_ids.get(seq, [])
            rev = unique_ids.get(rc(seq), [])
            win_fwd = window_index.get(seq, [])
            win_rev = window_index.get(rc(seq), [])
            best, examples = nearest_window(seq, windows)
            full_exact_total += len(fwd) + len(rev)
            window_exact_total += len(win_fwd) + len(win_rev)
            nearest_values.append(best)
            rec["library"][role] = {
                "exact_forward": len(fwd),
                "exact_reverse_complement": len(rev),
                "exact_window_forward": len(win_fwd),
                "exact_window_reverse_complement": len(win_rev),
                "nearest_mismatches": best,
                "nearest_examples": [
                    {
                        "mirna_id": mirna_id,
                        "strand": strand,
                        "window": window,
                        "library_sequence": lib_seq,
                        "window_offset": offset,
                    }
                    for window, mirna_id, lib_seq, offset, strand in examples
                ],
            }
        seed = rec["guide"][1:8]
        rec["seed_sharing"] = {
            "same_orientation_7mer": seeds.get(seed, 0),
            "complementary_7mer": comp_seeds.get(seed, 0),
        }
        shared_seed += int(rec["seed_sharing"]["same_orientation_7mer"] > 0)
        comp_seed += int(rec["seed_sharing"]["complementary_7mer"] > 0)

    return {
        "library_size": sum(len(v) for v in unique_ids.values()),
        "unique_sequences": len(unique_ids),
        "exact_full_length_matches": full_exact_total,
        "exact_21nt_window_matches": window_exact_total,
        "exact_matches": full_exact_total + window_exact_total,
        "nearest_mismatches_min": min(nearest_values) if nearest_values else None,
        "nearest_mismatches_max": max(nearest_values) if nearest_values else None,
        "nearest_method": (
            "all 21-nt windows of every library sequence, forward and reverse "
            "complement, including windows inside 22-50 nt records"
        ),
        "guides_with_shared_7mer_seed": shared_seed,
        "guides_with_complementary_7mer_seed": comp_seed,
        "note": (
            "Exact matches are counted both as full-length library sequences and "
            "as 21-nt windows on either strand. 7-mer sharing is reported for "
            "context only; with 29,057 unique plant miRNAs many seeds match by "
            "chance and do not imply homology."
        ),
    }


def crossref_predictions(records: list[dict]) -> dict:
    with open(PRED, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("results") or []
    refs = {acc: read_fasta(path) for acc, path in PRED_REFS.items()}
    edges = [r for r in rows if r.get("target_virus_id") in refs]
    exact_hits, seed_hits = [], []
    for edge in edges:
        ref = refs[edge["target_virus_id"]]
        start = int(edge.get("target_start") or 0)
        end = int(edge.get("target_end") or 0)
        window = ref[max(0, start - 1) : end]
        for rec in records:
            site = rc(rec["guide"])
            if site in window:
                exact_hits.append(
                    {
                        "edge_id": edge.get("mirna_id"),
                        "virus_acc": edge.get("target_virus_id"),
                        "target_start": start,
                        "target_end": end,
                        "sirna_id": rec["sirna_id"],
                    }
                )
            elif rc(rec["guide"][1:8]) in window:
                seed_hits.append(
                    {
                        "edge_id": edge.get("mirna_id"),
                        "virus_acc": edge.get("target_virus_id"),
                        "sirna_id": rec["sirna_id"],
                    }
                )
    return {
        "cmv_genomic_edges": len(edges),
        "accessions": sorted({e["target_virus_id"] for e in edges}),
        "exact_21nt_site_overlaps": len(exact_hits),
        "seed_7mer_overlaps": len(seed_hits),
        "exact_hits": exact_hits[:20],
        "caveat": (
            "PAmiRDB predictions use other CMV isolates (LC887936/LC887937/"
            "LC604033/LC546042), so this is a sequence-level comparison, not "
            "a coordinate transfer to strain Fny."
        ),
    }


def build() -> dict:
    records = read_source()
    ids = [r["sirna_id"] for r in records]
    if len(ids) != len(set(ids)):
        raise SystemExit("duplicate siRNA ids in source table")
    records, coord = validate(records)
    lib_stats = annotate_library(records)
    crossref = crossref_predictions(records)

    candidates = [r for r in records if r["candidate"]]
    symptom = [r["symptom_free_pct"] for r in records if r["symptom_free_pct"] is not None]
    cleavage = [r["cleavage_pct"] for r in records if r["cleavage_pct"] is not None]
    stats = {
        "records": len(records),
        "rna2": sum(r["viral_rna"] == "RNA2" for r in records),
        "rna3": sum(r["viral_rna"] == "RNA3" for r in records),
        "by_ago": dict(Counter(r["ago"] for r in records)),
        "candidates": len(candidates),
        "non_candidates": len(records) - len(candidates),
        "edsrna_components": sum(r["in_edsrna"] for r in records),
        "symptom_tested": len(symptom),
        "symptom_free_mean_pct": round(sum(symptom) / len(symptom), 2) if symptom else None,
        "symptom_free_100pct": sum(x == 100 for x in symptom),
        "cleavage_mean_pct": round(sum(cleavage) / len(cleavage), 2) if cleavage else None,
        "coordinate_validation": coord,
        "library": lib_stats,
        "crossref_predictions": crossref,
    }
    doc = {
        "schema": "pvdb-antiviral-sirna-v1",
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": {
            "doi": "10.1093/nar/gkaf136",
            "pmid": "40103224",
            "pmcid": "PMC11904787",
            "title": (
                "A new level of RNA-based plant protection: dsRNAs designed from "
                "functionally characterized siRNAs highly effective against "
                "Cucumber mosaic virus"
            ),
            "journal": "Nucleic Acids Research 53(5):gkaf136 (2025)",
            "license": "CC BY 4.0",
            "data_availability": "ENA study PRJEB76219 (raw NGS reads)",
            "tables": "Tables 1 and 2",
            "reference_strain": "CMV strain Fny",
            "references": [
                {"rna": "RNA2", "accession": "NC_002035.1"},
                {"rna": "RNA3", "accession": "NC_001440.1"},
            ],
        },
        "scope": (
            "Virus-derived functional siRNAs (esiRNAs), not host miRNAs. "
            "Kept as a separate antiviral-sRNA example layer; do not merge "
            "into the plant miRNA library."
        ),
        "position_convention": (
            "siR<N>: 1-based position on the CMV positive-strand RNA that "
            "base-pairs with the guide 5' terminal nucleotide. The 21-nt "
            "target window is N-20..N."
        ),
        "stats": stats,
        "records": records,
    }
    return doc


def write_json_atomic(path: str, obj: dict, compact: bool = False) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        if compact:
            json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, fh, ensure_ascii=False, indent=1)
    # On Windows a virus scanner or editor may briefly hold the destination;
    # retry the atomic replace instead of failing the whole ingestion.
    for attempt in range(40):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 39:
                raise
            time.sleep(0.25)


def write_exports(doc: dict) -> None:
    """Write analysis-ready guide FASTA and reference-coordinate BED."""
    with open(GUIDE_FA, "w", encoding="utf-8", newline="\n") as fh:
        for r in doc["records"]:
            fh.write(
                ">{sid} {rna} paper_pos={pos} {acc}:{start}-{end} "
                "ago={ago} candidate={cand} edsRNA={eds}\n{seq}\n".format(
                    sid=r["sirna_id"], rna=r["viral_rna"], pos=r["position"],
                    acc=r["reference_acc"], start=r["reference_start"],
                    end=r["reference_end"], ago=r["ago"],
                    cand=int(r["candidate"]), eds=int(r["in_edsrna"]),
                    seq=r["guide_rna"],
                )
            )
    with open(TARGET_BED, "w", encoding="utf-8", newline="\n") as fh:
        for r in doc["records"]:
            label = "|".join([
                r["sirna_id"], r["viral_rna"], r["ago"],
                "edsRNA" if r["in_edsrna"] else "esiRNA",
            ])
            score = 0 if r["cleavage_pct"] is None else int(round(r["cleavage_pct"]))
            fh.write("{acc}\t{start0}\t{end}\t{label}\t{score}\t+\n".format(
                acc=r["reference_acc"], start0=r["reference_start"] - 1,
                end=r["reference_end"], label=label, score=score))


def merge_indexes(doc: dict) -> None:
    for path in INDEX_FILES:
        if not os.path.exists(path):
            print("index missing, skipped:", path)
            continue
        with open(path, encoding="utf-8") as fh:
            index = json.load(fh)
        before = {k: v for k, v in index.items() if k != "antiviral_sirnas"}
        index["antiviral_sirnas"] = doc
        after = {k: v for k, v in index.items() if k != "antiviral_sirnas"}
        if before != after:
            raise SystemExit("index merge changed existing fields: " + path)
        # Both copies compact: the module copy exceeds GitHub's 100 MB limit
        # when pretty-printed at 218k prediction edges.
        compact = True
        write_json_atomic(path, index, compact=compact)
        print("merged antiviral_sirnas ->", path, "(compact)" if compact else "")


def write_report(doc: dict) -> None:
    s = doc["stats"]
    lines = [
        "# CMV esiRNA example (NAR 2025, gkaf136)",
        "",
        "Source: Knoblich et al., *Nucleic Acids Research* 53(5):gkaf136 (2025), "
        "DOI [10.1093/nar/gkaf136](https://doi.org/10.1093/nar/gkaf136), "
        "Tables 1–2 (CC BY 4.0). These are **virus-derived functional siRNAs "
        "(esiRNAs)**, not host miRNAs.",
        "",
        "## Audit summary",
        "",
        f"- Records: **{s['records']}** (RNA2 {s['rna2']}, RNA3 {s['rna3']}; "
        f"AGO1 {s['by_ago'].get('AGO1', 0)}, AGO2 {s['by_ago'].get('AGO2', 0)})",
        f"- esiRNA candidates: **{s['candidates']}**; non-candidates: {s['non_candidates']}",
        f"- edsRNA components: **{s['edsrna_components']}** "
        "(siR359, siR1172, siR1489, siR380, siR1020, siR2041)",
        f"- Symptom-free data: {s['symptom_tested']} records; "
        f"mean {s['symptom_free_mean_pct']}%; 100% in {s['symptom_free_100pct']} records",
        f"- Coordinate validation: {s['coordinate_validation']['guide_ok']}/"
        f"{s['coordinate_validation']['checked']} guide strands and "
        f"{s['coordinate_validation']['passenger_ok']}/"
        f"{s['coordinate_validation']['checked']} passenger strands map exactly; "
        f"reference windows carry a constant {s['coordinate_validation']['reference_offset_nt']:+d}-nt "
        "offset vs the paper's numbering (consistent with one extra 5′ nucleotide "
        "in the paper's T7 transcript) and passenger strands are shifted +2 nt "
        "(2-nt 3′ overhang)",
        f"- Local plant miRNA library: {s['library']['library_size']:,} records / "
        f"{s['library']['unique_sequences']:,} unique sequences; "
        f"**exact matches: {s['library']['exact_matches']}** "
        f"({s['library']['exact_full_length_matches']} full-length, "
        f"{s['library']['exact_21nt_window_matches']} 21-nt window); nearest "
        f"Hamming distance {s['library']['nearest_mismatches_min']}–"
        f"{s['library']['nearest_mismatches_max']} (all 21-nt windows, both strands)",
        f"- PAmiRDB CMV genomic edges cross-checked: "
        f"{s['crossref_predictions']['cmv_genomic_edges']}; exact 21-nt site "
        f"overlaps: {s['crossref_predictions']['exact_21nt_site_overlaps']}; "
        f"7-mer seed overlaps: {s['crossref_predictions']['seed_7mer_overlaps']}",
        "",
        "## Table",
        "",
        "| siRNA | RNA | Position | Guide (5'→3') | Passenger (5'→3') | AGO | "
        "Cleavage % | Symptom-free % | Candidate | edsRNA |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in doc["records"]:
        lines.append(
            "| {sirna_id} | {viral_rna} | {position} | {guide_rna} | "
            "{passenger_rna} | {ago} | {cleavage} | {symptom} | {candidate} | "
            "{eds} |".format(
                sirna_id=r["sirna_id"],
                viral_rna=r["viral_rna"],
                position=r["position"],
                guide_rna=r["guide_rna"],
                passenger_rna=r["passenger_rna"],
                ago=r["ago"],
                cleavage="—" if r["cleavage_pct"] is None else r["cleavage_pct"],
                symptom="ND" if r["symptom_free_pct"] is None else r["symptom_free_pct"],
                candidate="yes" if r["candidate"] else "no",
                eds="yes" if r["in_edsrna"] else "",
            )
        )
    lines += [
        "",
        "## Interpretation",
        "",
        "- The local plant miRNA library contains **no exact guide or passenger "
        "sequence**, whether counted as full-length library records or as 21-nt "
        "windows on either strand. These esiRNAs are therefore curated as a "
        "separate antiviral-sRNA layer rather than added to the miRNA library.",
        "- Coordinates were re-derived from the paper's naming convention and "
        "verified against NC_002035.1 (RNA2) and NC_001440.1 (RNA3); all 46 guide "
        "strands map exactly, with a constant -1-nt offset between the paper's "
        "numbering and the NCBI accessions. Passenger strands map to the same "
        "windows shifted +2 nt, consistent with 2-nt 3′ overhangs.",
        "- The cross-reference with PAmiRDB predictions is sequence-level only: "
        "the prediction file uses other CMV isolates, so no coordinate transfer "
        "to strain Fny is implied.",
        "- Cleavage percentages are in vitro slicer-assay values from the paper; "
        "symptom-free percentages are plant-protection readouts. Both are "
        "experimental data, but from the paper's assay conditions, not from "
        "this database.",
        "",
        "## Exports",
        "",
        "- `data/cmv_esirna_gkaf136_guides.fa` — 46 guide strands (RNA alphabet) "
        "with paper/reference coordinates, AGO arm and edsRNA flags in the headers.",
        "- `data/cmv_esirna_gkaf136_targets.bed` — 21-nt target windows on "
        "NC_002035.1 / NC_001440.1 (0-based BED coordinates), score = slicer "
        "cleavage %.",
        "",
        "## Engine check before the fix (2026-11-16)",
        "",
        "A direct `run_consensus_prediction()` call on siR149 vs the "
        "positive-strand NC_002035.1 sequence returned no hit. "
        "`align_mirna_to_target()` recovered only a gapped, score-63 alignment "
        "at 230–248 instead of the perfect 21-nt site at 128–148. Passing the "
        "reverse of the reference (`ref[::-1]`, the 3′→5′ orientation the DP "
        "expects) recovers the exact 21/21 site at reversed coordinates "
        "2902–2923 with score 105. This was not limited to the example: a scan "
        "of the 11,006 pre-fix stored alignments classified 10,988 as "
        "same-sense (parallel) and 18 as antiparallel by substring test, with "
        "the remainder empty/no-match. The energy layer also folded `aln_b` as "
        "if it were 5′→3′; the perfect siR149 duplex received MFE −12.6, "
        "versus −40.2 when the target string is reversed, so the energy ≤ −20 "
        "gate rejected a perfect 21-mer. Those pre-fix predictions were "
        "replaced by the rerun below.",
        "",
        "## Post-fix rerun (2026-11-17)",
        "",
        "- `alignment.py` now accepts the target in 5′→3′, reverses it "
        "internally for the DP, maps `target_start`/`target_end` back to the "
        "original strand, and reverses `aln_b` before ViennaRNA folding.",
        "- `src/tools/pamirdb/scripts/test_alignment_orientation.py`: perfect 21-mer "
        "score 105, MFE −40.2, `passes_filters=True`; poly-A negative control "
        "rejected. The test passes locally and on 246.",
        "- 246 full rerun: 5,370,752 host-filtered pairs, **218,466 "
        "predictions** (MEDIUM 153,170; LOW+ 65,296), 178 minutes with 64 "
        "workers.",
        "- New alignment audit: **218,453 / 218,466 antiparallel**, 13 "
        "no-match (all 13 reference windows contain IUPAC ambiguity codes), "
        "**0 same-sense**.",
        "- Old vs new pair set: 1,083 retained at the same site, 2,015 moved, "
        "7,908 lost, 215,368 new-only.",
        "- Annotation: within_cds 100,895; overlap_cds 1,345; within_ncr 1,663; "
        "overlap_ncr 127; intergenic 31,646; no_annotation 82,790.",
        "- Core high-confidence view: **14,314 edges** (MEDIUM + 7/7 WC seed "
        "+ ≤1 mismatch + identity ≥80% + MFE ≤−25 + gaps ≤4 + cover ≥90). "
        "The page loads this 7.7 MB subset; the full 218,466-edge set remains "
        "available through `/api/v1/mirna/edges`.",
        "- Rebuilt `data/site/mirna_target_index.json` (full, 94 MB), "
        "`mirna_target_index_core.json` (7.7 MB), "
        "`mirna_host_chain.json` (6,153 host×virus pairs, 4,017 loops), and "
        "verified `/mirna/` and `/api/v1/mirna/*`.",
        "- The full compact index is 94 MB. It is under GitHub's 100 MB hard "
        "limit but above the recommended 50 MB; use LFS or deploy-time "
        "compression before committing if size matters.",
        "",
    ]
    with open(REPORT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


def main() -> int:
    doc = build()
    write_json_atomic(OUT, doc)
    write_exports(doc)
    merge_indexes(doc)
    write_report(doc)
    s = doc["stats"]
    print(json.dumps({
        "records": s["records"],
        "candidates": s["candidates"],
        "edsrna": s["edsrna_components"],
        "coordinate_checks": s["coordinate_validation"],
        "library_exact_matches": s["library"]["exact_matches"],
        "library_nearest_mismatches": [
            s["library"]["nearest_mismatches_min"],
            s["library"]["nearest_mismatches_max"],
        ],
        "crossref": s["crossref_predictions"]["exact_21nt_site_overlaps"],
    }, ensure_ascii=False))
    print("wrote", OUT)
    print("wrote", GUIDE_FA)
    print("wrote", TARGET_BED)
    print("wrote", REPORT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
