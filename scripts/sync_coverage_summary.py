"""sync_coverage_summary.py

audit_coverage.py writes to src/tools/coverage_audit/out/, but the site reads data/site/. The two
files have drifted apart in shape: out/ carries the newer audit keys (gap_reparability,
layer_metrics …), data/site/ carries the presentation keys (dimensions, published_at …).
Copying one over the other would drop half of each.

This merges them: the freshly audited numbers win, presentation keys are preserved, and the
snapshot timestamp is updated. The previous docs file is backed up first.

Usage:
    python sync_coverage_summary.py            # dry run
    python sync_coverage_summary.py --apply
"""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src/tools/coverage_audit" / "out" / "coverage_summary.json"
DST = ROOT / "data" / "site" / "coverage_summary.json"
MATRIX_SRC = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
MATRIX_DST = ROOT / "data" / "site" / "coverage_matrix.json"

PHOTO_COLS = ("photos_count", "has_photo", "gap_photo", "has_symptom", "gap_symptom")
# structure columns are recomputed by the audit from the merged structure index;
# without them the site matrix keeps whatever the last build wrote.
STRUCT_INT_COLS = ("structure_proteins", "gap_structure",
                   "structure_applicable", "gap_structure_applicable")
STRUCT_STR_COLS = ("structure_sources",)

PRESENTATION_KEYS = {"coverage_definition", "coverage_definition_v2", "coverage_definition_v3",
                     "dimensions", "published_at", "matrix_rows", "plant_scope_true",
                     "evidence_total"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    fresh = json.loads(SRC.read_text(encoding="utf-8"))
    old = json.loads(DST.read_text(encoding="utf-8")) if DST.exists() else {}

    print(f"source : {SRC.relative_to(ROOT)}  has_photo={fresh.get('has_photo')}")
    print(f"target : {DST.relative_to(ROOT)}  has_photo={old.get('has_photo')}")

    merged = dict(old)
    changed = []
    for k, v in fresh.items():
        if k in PRESENTATION_KEYS:
            continue
        if merged.get(k) != v:
            changed.append(k)
        merged[k] = v
    for k in PRESENTATION_KEYS:
        if k not in merged and k in fresh:
            merged[k] = fresh[k]

    merged["published_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    merged["generated_at"] = fresh.get("generated_at", merged.get("generated_at"))

    print(f"\nkeys updated : {len(changed)}")
    for k in ("has_photo", "gap_counts", "plant_scope_metrics", "source_mapping"):
        if k in fresh:
            print(f"  {k}: {json.dumps(fresh[k], ensure_ascii=False)[:120] if k != 'has_photo' else fresh[k]}")

    total = merged.get("species_total") or 0
    if total:
        print(f"\nphoto coverage: {100 * merged['has_photo'] / total:.1f}% "
              f"({merged['has_photo']}/{total})")
        print(f"symptom coverage: {100 * merged['has_symptom'] / total:.1f}% "
              f"({merged['has_symptom']}/{total})")

    if not args.apply:
        print("\ndry run: nothing written.")
        return

    shutil.copy2(DST, DST.with_suffix(".json.bak_" + datetime.now().strftime("%Y%m%d_%H%M%S")))
    DST.write_text(json.dumps(merged, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nwrote {DST.relative_to(ROOT)}")

    sync_matrix(args.apply)


def sync_matrix(apply: bool) -> None:
    """The site's slim matrix keeps its own photo columns; they go stale after a gallery import."""
    import csv

    if not (MATRIX_SRC.exists() and MATRIX_DST.exists()):
        return
    fresh: dict[str, dict] = {}
    with MATRIX_SRC.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            fresh[row.get("ictv_name", "")] = row

    rows = json.loads(MATRIX_DST.read_text(encoding="utf-8"))
    updated = 0
    before_has = sum(1 for r in rows if r.get("has_photo"))
    for r in rows:
        src = fresh.get(r.get("ictv_name", ""))
        if not src:
            continue
        for col in PHOTO_COLS + STRUCT_INT_COLS:
            try:
                val = int(float(src.get(col) or 0))
            except (TypeError, ValueError):
                continue
            if r.get(col) != val:
                r[col] = val
                updated += 1
        for col in STRUCT_STR_COLS:
            val = src.get(col) or ""
            if r.get(col) != val:
                r[col] = val
                updated += 1
    after_has = sum(1 for r in rows if r.get("has_photo"))
    before_sym = sum(1 for r in rows if r.get("has_symptom"))
    print(f"matrix rows synced: {updated} column values changed")
    print(f"  species with a photo in the site matrix: {before_has} -> {after_has}")
    print(f"  species with a symptom entry          : {before_sym} -> "
          f"{sum(1 for r in rows if r.get('has_symptom'))}")

    if apply:
        shutil.copy2(MATRIX_DST, MATRIX_DST.with_suffix(".json.bak_" + datetime.now().strftime("%Y%m%d_%H%M%S")))
        MATRIX_DST.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        print(f"wrote {MATRIX_DST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
