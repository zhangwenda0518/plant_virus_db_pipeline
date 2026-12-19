"""append_curated_symptoms.py

Add the hand-checked symptom rows to symptom_table.json so the coverage audit sees them.

Every row was read out of the paper by a person looking at the quoted sentence, not by a regex
scorer, so the grade is recorded as literature_curated and verify_status stays unverified: a
curator can still overrule any line, and source=literature_gapfill marks the batch.

Idempotent: rows from this source are replaced, not appended twice.

Usage:
    python append_curated_symptoms.py            # dry run
    python append_curated_symptoms.py --apply
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"
TABLE = DATA / "symptom_table.json"
CURATED = ROOT / "src/knowledge/literature_gapfill" / "symptom_fill_curated.tsv"
SOURCE = "literature_gapfill"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    rows = list(csv.DictReader(CURATED.open(encoding="utf-8"), delimiter="\t"))
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    before = len(table)
    kept = [x for x in table if x.get("source") != SOURCE]
    dropped = before - len(kept)

    existing = {x.get("virus") for x in kept}
    new_rows = []
    for r in rows:
        if r["ictv"] in existing:
            print(f"  skip (already curated): {r['ictv']}")
            continue
        new_rows.append({
            "source": SOURCE,
            "entry": "",
            "virus": r["virus"],
            "host_cn": "",
            "host_latin": "",
            "family": r["family"],
            "symptoms": r["symptoms_cn"],
            "parts": "",
            "symptoms_std": r["symptoms_std"],
            "parts_std": "",
            "evidence_grade": "literature_curated",
            "verify_status": "unverified",
            "ictv": r["ictv"],
            "confidence": r["confidence"],
            "quote": r["evidence_quote"],
            "source_url": f"https://doi.org/{r['doi']}",
            "doi": r["doi"],
            "note": r.get("note", ""),
        })

    print(f"table rows before : {before}")
    print(f"  previous batch  : {dropped} (replaced)")
    print(f"  new rows        : {len(new_rows)}")
    print(f"table rows after  : {len(kept) + len(new_rows)}")
    hi = sum(1 for r in new_rows if r["confidence"] == "high")
    print(f"  high confidence : {hi}")
    print(f"  medium          : {len(new_rows) - hi}")

    if not args.apply:
        print("\ndry run: nothing written.")
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(TABLE, TABLE.with_suffix(f".json.bak_litsym_{stamp}"))
    TABLE.write_text(json.dumps(kept + new_rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nwrote {TABLE.name}")


if __name__ == "__main__":
    main()
