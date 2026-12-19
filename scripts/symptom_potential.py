"""Can more symptom text still be recovered from the papers already downloaded?

The first pass kept only symptom sentences that named the virus inside the sentence: 645 of
55,360. That rule is safe but very narrow. A paper that studies one virus describes its symptoms
in sentences that never repeat the name, so most of that text is being thrown away.

This measures the room left:
    * papers whose body mentions exactly one target species (single-virus papers, where every
      symptom sentence belongs to that species with little risk)
    * papers that mention several (ambiguous, not worth mining automatically)
    * how many symptom sentences sit in the single-virus group

Read-only. Usage:
    python symptom_potential.py
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src/knowledge/literature_gapfill"))
import extract_gapfill as EX  # noqa: E402

HERE = Path(__file__).resolve().parent.parent / "src/knowledge/literature_gapfill"


def load_results() -> list[dict]:
    best: dict[str, dict] = {}
    files = glob.glob(str(HERE / "fetch_results_part*.jsonl"))
    for extra in ("fetch_results.jsonl", "fetch_results_retry.jsonl"):
        p = HERE / extra
        if p.exists():
            files.append(str(p))
    for f in files:
        for line in Path(f).read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            key = r.get("key") or r.get("query") or str(len(best))
            if key not in best or r.get("status") == "completed":
                best[key] = r
    return list(best.values())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--other-species-hint", action="store_true",
                    help="also count how often other virus names appear")
    args = ap.parse_args()

    rows = [r for r in load_results()
            if r.get("status") == "completed" and r.get("body_path")
            and r.get("source") != "metadata_only"]
    print(f"papers with full text: {len(rows)}")

    single, multi = 0, 0
    single_sentences = 0
    multi_sentences = 0
    species_single: set[str] = set()
    species_any: set[str] = set()

    for r in rows:
        body = Path(r["body_path"])
        if not body.exists():
            continue
        text, _ = EX.load_body(body)
        low = text.lower()
        target = (r.get("ictv_name") or "").lower()
        if len(target) < 8:
            continue
        mentions = low.count(target)
        if mentions == 0:
            continue
        species_any.add(r["ictv_name"])
        blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
        n_sym = 0
        for b in blocks:
            if EX.CAPTION_PAT.match(b):
                continue
            for s in EX.sentences(b):
                if any(t in s.lower() for t in EX.SYMPTOM_TERMS):
                    n_sym += 1
        # a paper that keeps repeating the name is talking about that virus and few others
        if mentions >= 5:
            single += 1
            single_sentences += n_sym
            species_single.add(r["ictv_name"])
        else:
            multi += 1
            multi_sentences += n_sym

    print(f"\npapers mentioning the species >=5 times (single-virus) : {single}")
    print(f"papers mentioning it fewer times (mixed/review)        : {multi}")
    print(f"symptom sentences in single-virus papers               : {single_sentences}")
    print(f"symptom sentences in the rest                          : {multi_sentences}")
    print(f"\nspecies reachable this way : {len(species_single)}")
    print(f"species with any body      : {len(species_any)}")
    print(f"\ncurrently attributed (name inside the sentence): 645 sentences / 186 species")

    # How much of this is actually a gap in the library?
    matrix = HERE.parent / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
    if matrix.exists():
        import csv as _csv
        gap_sym, gap_photo = set(), set()
        with matrix.open(encoding="utf-8", errors="replace", newline="") as fh:
            for row in _csv.DictReader(fh, delimiter="\t"):
                if row.get("gap_symptom") == "1":
                    gap_sym.add(row["ictv_name"])
                if row.get("gap_photo") == "1":
                    gap_photo.add(row["ictv_name"])
        named = set()
        p = HERE / "symptom_named.tsv"
        if p.exists():
            with p.open(encoding="utf-8", newline="") as fh:
                for row in _csv.DictReader(fh, delimiter="\t"):
                    named.add(row["virus"])
        reachable = species_single | named
        print(f"\nlibrary gaps still open")
        print(f"  species with a symptom gap : {len(gap_sym)}")
        print(f"  of those we can reach      : {len(reachable & gap_sym)}")
        print(f"  species with a photo gap   : {len(gap_photo)}")
        print(f"  of those we can reach      : {len((species_single | species_any) & gap_photo)}")


if __name__ == "__main__":
    main()
