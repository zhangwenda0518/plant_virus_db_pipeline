#!/usr/bin/env python3
"""Build the BPfold contact-map index for the docs site.

Inputs
------
src/tools/rna_structure/data/full/bp_maps/maps_index.jsonl
    One JSON object per BPfold window, appended by bp_maps.py:
    {key, win, len, n_pairs, cm_mean, cm_p90, cm_max, ds_path}

Outputs
-------
data/site/rna_bpfold_maps_index.json
    {generated, provenance, stats: {windows_done, total, mean_n_pairs, mean_cm_mean}, rows}

Notes
-----
* `n_pairs` is the conflict-free greedy count of base pairs with p >= 0.8
  (pairs sorted by probability descending, each position used once,
  |i-j| >= 4), identical to the definition used in bp_full.py.
* `cm_mean`/`cm_p90`/`cm_max` are computed over the upper triangle with
  |i-j| >= 4 of the raw 500x500 contact map (diagonal band excluded).
* `ds_path` is relative to maps/ and points at the 128x128 float16
  downsampled probability map (.npz, block mean).
* A run in progress is fine: the tail line is dropped if it is incomplete
  and rows are deduplicated by `key` (last wins).
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import tempfile
from datetime import date
from pathlib import Path

WINDOWS_TOTAL = 84984


def read_index(path: Path) -> list[dict]:
    rows: dict[str, dict] = {}
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                # partial tail while the remote job is still appending
                continue
            if "key" in row and "ds_path" in row:
                rows[row["key"]] = row
    return list(rows.values())


def build_payload(rows: list[dict], total: int) -> dict:
    npairs = [r["n_pairs"] for r in rows]
    means = [r["cm_mean"] for r in rows]
    stats = {
        "windows_done": len(rows),
        "total": total,
        "mean_n_pairs": round(statistics.mean(npairs), 3) if npairs else 0.0,
        "mean_cm_mean": round(statistics.mean(means), 6) if means else 0.0,
    }
    provenance = (
        "BPfold (multimolecule/bpfold) contact_map over 500 nt sliding windows "
        "(step 450 nt; >50 kb genomes sampled) on 8,787 full-length reference "
        "sequences. Per window: 128x128 float16 downsampled probability map "
        "(block mean of the 500x500 base-pair map, symmetrised by max, float16 npz). "
        "n_pairs = conflict-free greedy pairs at p >= 0.8, |i-j| >= 4. "
        "cm_mean/cm_p90/cm_max are over the upper triangle excluding |i-j| < 4. "
        "Computational prediction, not experimental validation."
    )
    return {"generated": date.today().isoformat(), "provenance": provenance,
            "stats": stats, "rows": rows}


def write_json_atomic(payload: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the BPfold contact-map index JSON")
    parser.add_argument("--index", default="src/tools/rna_structure/data/full/bp_maps/maps_index.jsonl")
    parser.add_argument("--out", default="data/site/rna_bpfold_maps_index.json")
    parser.add_argument("--total", type=int, default=WINDOWS_TOTAL,
                        help="expected total number of windows")
    args = parser.parse_args(argv)

    rows = read_index(Path(args.index))
    payload = build_payload(rows, args.total)
    write_json_atomic(payload, Path(args.out))

    s = payload["stats"]
    print(f"windows_done={s['windows_done']}/{s['total']} "
          f"mean_n_pairs={s['mean_n_pairs']:.3f} mean_cm_mean={s['mean_cm_mean']:.6f}")
    print(f"wrote {args.out} ({Path(args.out).stat().st_size / 1e6:.2f} MB, {len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
