#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a mean-pLDDT cache for the curated best-per-protein structure library.

Input
-----
src/tools/rvpsd_structures/webapp/data/structures_best.json
    Same library that /structures3d/rvpsd.html and /reference/protein use.
    Its ``plddt`` field is filled for AF3/ESM entries but is null for most
    RVPSD models, even though the model files carry pLDDT in the B-factor
    column.  This script fills that gap without touching the library itself.

Output
------
src/tools/rvpsd_structures/webapp/data/structures_best_plddt.json
    {"plddt": {"<protein accession>": <mean pLDDT>, ...}, ...}

Usage
-----
    python scripts/build_best_plddt.py
    python scripts/build_best_plddt.py --src /tmp/structures_best.json
    python scripts/build_best_plddt.py --limit 200 --out /tmp/test.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src/tools/rvpsd_structures" / "webapp" / "data" / "structures_best.json"


def mean_pdb_b(path: Path) -> float | None:
    total = 0.0
    n = 0
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.startswith(("ATOM", "HETATM")):
                continue
            try:
                value = float(line[60:66])
            except (ValueError, IndexError):
                continue
            total += value
            n += 1
    return round(total / n, 1) if n else None


def mean_cif_b(path: Path) -> float | None:
    """Average B_iso_or_equiv over ATOM rows in the first _atom_site loop."""
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    fields: list[str] = []
    in_loop = False
    b_idx = -1
    group_idx = -1
    total = 0.0
    n = 0
    for line in lines:
        stripped = line.strip()
        if stripped == "loop_":
            fields = []
            in_loop = True
            continue
        if in_loop and stripped.startswith("_atom_site."):
            fields.append(stripped.split(".", 1)[1])
            continue
        if in_loop and fields:
            if stripped.startswith("_") or stripped.startswith("#"):
                break
            if not stripped:
                continue
            if b_idx < 0:
                try:
                    b_idx = fields.index("B_iso_or_equiv")
                except ValueError:
                    return None
                try:
                    group_idx = fields.index("group_PDB")
                except ValueError:
                    group_idx = -1
            parts = stripped.split()
            if len(parts) < len(fields):
                continue
            if group_idx >= 0 and parts[group_idx] not in ("ATOM", "HETATM"):
                continue
            raw = parts[b_idx]
            if raw in (".", "?"):
                continue
            try:
                total += float(raw)
                n += 1
            except ValueError:
                continue
    return round(total / n, 1) if n else None


def resolve_model(path: Path, src: Path) -> Path | None:
    """Model URLs are relative to webapp/, not to the JSON's data/ directory."""
    if not path:
        return None
    base = src.parent.parent
    candidate = (base / path).resolve()
    if candidate.is_file():
        return candidate
    candidate = (src.parent / path).resolve()
    return candidate if candidate.is_file() else None


def build(src: Path, limit: int = 0):
    data = json.loads(src.read_text(encoding="utf-8"))
    out: dict[str, float] = {}
    stats = {"reused": 0, "parsed": 0, "skipped": 0, "missing": 0, "failed": 0}
    seen = 0
    for species in data.get("species") or []:
        for protein in species.get("proteins") or []:
            acc = (protein.get("acc") or "").strip()
            if not acc or acc in out:
                continue
            if limit and seen >= limit:
                break
            seen += 1
            plddt = protein.get("plddt")
            if isinstance(plddt, (int, float)):
                out[acc] = round(float(plddt), 1)
                stats["reused"] += 1
                continue
            if (protein.get("src") or "").upper() == "PDB":
                stats["skipped"] += 1
                continue
            model = resolve_model(Path(protein.get("url") or ""), src)
            if model is None:
                stats["missing"] += 1
                continue
            fmt = (protein.get("fmt") or model.suffix.lstrip(".")).lower()
            try:
                value = mean_cif_b(model) if fmt in ("cif", "mmcif", "bcif") else mean_pdb_b(model)
            except Exception:
                value = None
            if value is None:
                stats["failed"] += 1
            else:
                out[acc] = value
                stats["parsed"] += 1
        if limit and seen >= limit:
            break
    payload = {
        "generated": datetime.now(timezone.utc).replace(microsecond=0)
        .isoformat().replace("+00:00", "Z"),
        "source": src.name,
        "rule": "mean B-factor (pLDDT) over ATOM/HETATM records; embedded plddt wins",
        "count_proteins": len(out),
        "stats": stats,
        "plddt": out,
    }
    return payload


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", default=str(SRC))
    parser.add_argument("--out", default="")
    parser.add_argument("--limit", type=int, default=0,
                        help="only process N proteins (for a quick test)")
    args = parser.parse_args(argv)

    src = Path(args.src).resolve()
    if not src.is_file():
        raise SystemExit("structure library not found: %s" % src)
    out = Path(args.out) if args.out else src.parent / "structures_best_plddt.json"
    payload = build(src, limit=args.limit)
    print("proteins with pLDDT: %d  %s" % (payload["count_proteins"], payload["stats"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(out.parent), prefix=out.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
            fh.write("\n")
        os.replace(tmp, out)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    print("wrote %s (%.1f MB)" % (out, out.stat().st_size / 1024 / 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())
