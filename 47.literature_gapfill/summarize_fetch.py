"""summarize_fetch.py

Roll up fetch_results.jsonl into the numbers that decide whether the gap-fill pipeline
is worth running at library scale:

  * how many open-access papers each species actually yields
  * figures per paper, and what fraction of those captions are symptom photos
  * licence distribution, because only CC-licensed assets can be republished
  * how often a paper yields a host binomial or a vector statement

Figure counts are recomputed from body.md rather than read from the stored row, so rows
written before n_all_figures was fixed are still counted correctly.

Usage:
    python summarize_fetch.py
    python summarize_fetch.py --reextract --out fetch_summary.tsv
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract_gapfill as EX  # noqa: E402

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "fetch_results.jsonl"


def load_rows() -> list[dict]:
    rows = []
    if not RESULTS.exists():
        return rows
    for line in RESULTS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            continue
    return rows


def enrich(row: dict) -> dict:
    """Recompute figure and host counts from the archived body.md."""
    body = row.get("body_path")
    row["n_all_figures"] = 0
    row["n_symptom_figures"] = 0
    row["license"] = ""
    row["n_symptom_sentences"] = 0
    row["n_hosts"] = 0
    row["vector_direct"] = 0
    if body and Path(body).exists():
        ext = EX.extract(Path(body), row.get("ictv_name", ""), None)
        row["n_all_figures"] = ext.get("n_figure_captions", 0)
        row["n_symptom_figures"] = len(ext["symptom_figures"])
        row["n_symptom_sentences"] = len(ext["symptom_sentences"])
        row["n_hosts"] = len(ext["host_candidates"])
        row["license"] = (ext.get("source") or {}).get("license", "")
        row["vector_direct"] = sum(1 for v in ext["vector_items"] if v["level"] == "direct")
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="fetch_summary.tsv")
    args = ap.parse_args()

    rows = load_rows()
    if not rows:
        print("fetch_results.jsonl is empty or missing")
        return

    status = Counter(r.get("status") for r in rows)
    ok = [r for r in rows if r.get("status") == "completed"]
    print(f"paper attempts : {len(rows)}")
    for k, v in status.most_common():
        print(f"  {k:12s} {v}")
    if not ok:
        return

    ok = [enrich(r) for r in ok]
    src = Counter(r.get("source") or "-" for r in ok)
    print(f"\ncompleted      : {len(ok)}")
    for k, v in src.most_common():
        print(f"  {k:18s} {v}")

    tot_fig = sum(r["n_all_figures"] for r in ok)
    sym_fig = sum(r["n_symptom_figures"] for r in ok)
    print(f"\nfigures/paper  : {tot_fig / len(ok):.1f}  (total {tot_fig})")
    print(f"symptom fig/ppr: {sym_fig / len(ok):.2f} (total {sym_fig})")
    print(f"symptom share  : {100 * sym_fig / tot_fig:.1f}% of captions" if tot_fig else "  n/a")
    print(f"papers w/ sym  : {sum(1 for r in ok if r['n_symptom_figures'])}/{len(ok)}")

    lic = Counter(r["license"] or "(none)" for r in ok)
    print("\nlicences:")
    for k, v in lic.most_common():
        print(f"  {k:40s} {v}")

    sym_sent = sum(r["n_symptom_sentences"] for r in ok)
    host_ok = sum(1 for r in ok if r["n_hosts"])
    vec_ok = sum(1 for r in ok if r["vector_direct"])
    print(f"\nsymptom sentences: {sym_sent}  ({sym_sent / len(ok):.0f}/paper)")
    print(f"papers with host : {host_ok}/{len(ok)}")
    print(f"papers with vector (direct): {vec_ok}/{len(ok)}")

    out = HERE / args.out
    cols = ["ictv_name", "status", "source", "query", "n_all_figures", "n_symptom_figures",
            "n_symptom_sentences", "n_hosts", "vector_direct", "license", "body_path"]
    with out.open("w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(cols) + "\n")
        for r in ok:
            fh.write("\t".join(str(r.get(c, "")).replace("\t", " ") for c in cols) + "\n")
    print(f"\nwrote {out.name}")


if __name__ == "__main__":
    main()
