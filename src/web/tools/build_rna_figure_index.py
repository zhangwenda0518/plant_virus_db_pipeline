#!/usr/bin/env python3
"""Build web-side index files for the /features/ RNA figure layer.

The old /features/ page could only search 2,147 full-length dot-bracket records by
species string, so a common-name query such as "Tomato ringspot virus" matched
nothing even though the accession (NC_003840.1 / NC_003839.2) had terminal-window
predictions.  This script emits three small files:

  data/site/rna_record_index.json  accession -> names, segment, length, MFE 5'/3', BPfold stats
  data/site/rna_full_dbn.json      full-length RNAfold dot-bracket (<=1,500 nt layer) + sequence (`s`)
  data/site/rna_window_dbn.json    5'/3' terminal-window dot-bracket (>1,500 nt records) + sequence (`s`)

The `s` field is the reference sequence behind each dot-bracket.  It lets the
/features/ page render a 2D layout client-side with forna when no pre-rendered
RNAplot/VARNA SVG exists (5'/3' 500 nt windows and full-length records <=500 nt).

Sources (read-only):
  src/tools/rna_structure/data/full/rnafold_hybrid.jsonl   dbn + MFE per record/window
  data/site/Plant_Virus_Ref.Info.tsv                name crosswalk
  data/site/rna_structure_full.json                 per-record MFE / BPfold / structRFM stats

Usage:
  python -I tools/build_rna_figure_index.py
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
HYBRID = ROOT / "src/tools/rna_structure" / "data" / "full" / "rnafold_hybrid.jsonl"
INFO_TSV = ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv"
FULL_STATS = ROOT / "data" / "site" / "rna_structure_full.json"
REF_FASTA = ROOT / "data" / "site" / "Plant_Virus_Ref.fasta"
OUT_DIR = ROOT / "data" / "site"

GENERATED = "2026-12-03"


def load_sequences() -> dict[str, str]:
    """accession (version-stripped key) -> reference sequence.

    Plant_Virus_Ref.fasta headers carry the accession without the version suffix
    (``>AF028004``) while the index uses ``AF028004.1``.  Key both forms.
    """
    out: dict[str, str] = {}
    name = None
    buf: list[str] = []

    def flush() -> None:
        if not name:
            return
        seq = "".join(buf)
        out[name] = seq
        out[name.split(".")[0]] = seq

    with REF_FASTA.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line.startswith(">"):
                flush()
                name = line[1:].split()[0]
                buf = []
            elif line:
                buf.append(line)
    flush()
    return out



def load_names() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    with INFO_TSV.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            acc = (row.get("Accession") or "").strip()
            if not acc:
                continue
            out[acc] = {
                "common": (row.get("Species_NCBI") or "").strip(),
                "ictv": (row.get("Species_ICTV") or "").strip(),
                "alias": (row.get("Virus name(s)") or "").strip(),
                "segment": (row.get("Segment_std") or row.get("Segment") or "").strip(),
                "len": (row.get("Length") or "").strip(),
            }
    return out


def parse_name(name: str) -> tuple[str, str, str]:
    """'full|NC_003840.1|RNA1|Nepovirus lycopersici|full' -> (acc, segment, species)"""
    parts = name.split("|")
    acc = parts[1] if len(parts) > 1 else ""
    seg = parts[2] if len(parts) > 2 else ""
    species = parts[3] if len(parts) > 3 else ""
    return acc, seg, species


def main() -> int:
    if not HYBRID.exists():
        print(f"missing {HYBRID}", file=sys.stderr)
        return 1
    names = load_names()
    sequences = load_sequences()

    full: dict[str, dict] = {}
    windows: dict[str, dict] = {}
    seen: dict[str, dict] = {}

    with HYBRID.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            acc, seg, species = parse_name(rec["name"])
            if not acc:
                continue
            meta = names.get(acc, {})
            row_len = int(rec.get("len") or meta.get("len") or 0)
            seen[acc] = {
                "a": acc,
                "n": meta.get("common") or species,
                "t": meta.get("ictv") or "",
                "g": seg or meta.get("segment") or "",
                "l": row_len,
            }
            mfe = rec.get("mfe")
            mfe = None if mfe in (None, "", "None") else round(float(mfe), 1)
            dbn = rec.get("dbn") or ""
            n_pairs = int(rec.get("n_pairs") or 0)
            mode = rec.get("mode")
            region = rec.get("region")
            seq = sequences.get(acc) or sequences.get(acc.split(".")[0]) or ""
            if mode == "full_length":
                entry = {"mfe": mfe, "n": n_pairs, "d": dbn}
                if len(seq) >= len(dbn) and dbn:
                    entry["s"] = seq[: len(dbn)]
                full[acc] = entry
            elif region in ("5prime", "3prime"):
                slot = "w5" if region == "5prime" else "w3"
                entry = {"mfe": mfe, "n": n_pairs, "d": dbn}
                if len(seq) >= len(dbn) and dbn:
                    entry["s"] = seq[: len(dbn)] if region == "5prime" else seq[-len(dbn):]
                windows.setdefault(acc, {})[slot] = entry

    records = []
    for acc in sorted(seen):
        row = dict(seen[acc])
        row["f"] = 1 if acc in full else 0
        row["w"] = len(windows.get(acc, {}))
        records.append(row)

    # Merge the per-record MFE / BPfold / structRFM statistics so the page no
    # longer has to pull the 2.4 MB rna_structure_full.json just for numbers.
    lib_stats = {}
    if FULL_STATS.exists():
        with FULL_STATS.open(encoding="utf-8") as fh:
            src = json.load(fh)
        lib_stats = src.get("stats", {})
        by_acc = {r.get("accession"): r for r in src.get("rows", [])}
        for row in records:
            r = by_acc.get(row["a"])
            if not r:
                continue
            row["m5"] = r.get("mfe_5prime")
            row["m3"] = r.get("mfe_3prime")
            row["mf"] = r.get("mfe")
            row["bw"] = r.get("bp_windows")
            row["bp"] = r.get("bp_mean_pairs")
            row["bp5"] = r.get("bp_5prime")
            row["bp3"] = r.get("bp_3prime")
            row["cl"] = r.get("srfm_cluster")
            row["mode"] = r.get("mode")

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    idx = {
        "generated": GENERATED,
        "scope": "8,787 reference records with RNA structure predictions; names resolved from Plant_Virus_Ref.Info.tsv",
        "stats": lib_stats,
        "provenance": "RNAfold 2.7.2 (linear, no circular model) + BPfold contact maps; computational prediction, not experimental validation.",
        "records": records,
    }
    (OUT_DIR / "rna_record_index.json").write_text(
        json.dumps(idx, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )

    full_rows = []
    for acc in sorted(full):
        meta = seen[acc]
        row = {
            "acc": acc,
            "species": meta["n"],
            "seg": meta["g"],
            "len": len(full[acc]["d"]),
            "mfe": full[acc]["mfe"],
            "n_pairs": full[acc]["n"],
            "dbn": full[acc]["d"],
        }
        if "s" in full[acc]:
            row["s"] = full[acc]["s"]
        full_rows.append(row)
    full_doc = {
        "generated": GENERATED,
        "provenance": "ViennaRNA 2.7.2 RNAfold (--noPS --noLP) on full-length reference records <=1,500 nt. Computational prediction, not experimental validation.",
        "stats": {"records": len(full_rows)},
        "rows": full_rows,
    }
    (OUT_DIR / "rna_full_dbn.json").write_text(
        json.dumps(full_doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )

    win_rows = {}
    for acc in sorted(windows):
        win_rows[acc] = {"l": seen[acc]["l"], "w": windows[acc]}
    win_doc = {
        "generated": GENERATED,
        "provenance": "ViennaRNA 2.7.2 RNAfold on the 5'/3' terminal 500 nt of reference records >1,500 nt. Computational prediction, not experimental validation.",
        "stats": {"records": len(win_rows), "windows": sum(len(v["w"]) for v in win_rows.values())},
        "records": win_rows,
    }
    (OUT_DIR / "rna_window_dbn.json").write_text(
        json.dumps(win_doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    # Per-accession slices for the virus profile page (one accession ~2 KB vs the
    # 14 MB bundle). Mirrors tools/split_rna_window_dbn.py.
    acc_dir = OUT_DIR / "rna_window"
    acc_dir.mkdir(parents=True, exist_ok=True)
    for acc, row in win_rows.items():
        (acc_dir / (acc + ".json")).write_text(
            json.dumps(
                {"schema": "pvdb-rna-window/1", "accession": acc, "l": row.get("l"), "w": row.get("w") or {}},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )

    for name in ("rna_record_index.json", "rna_full_dbn.json", "rna_window_dbn.json"):
        size = (OUT_DIR / name).stat().st_size
        print(f"{name:26s} {size/1048576:7.2f} MB")
    print(f"records={len(records)} full_length={len(full_rows)} window_records={len(win_rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
