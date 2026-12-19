# -*- coding: utf-8 -*-
"""Span-kind-aware evidence coverage for the retrieval sweep (offline, read-only).

Why: `score_evidence.py` counts a gold span as covered when all its tokens sit
in one retrieved fragment.  For CountryRegs that metric is dominated by
identifier tokens — notification numbers ("216"), country codes ("ALB", "SPS"),
postal/phone digits, species-authority years — because the reference answer
cites its own source document.  A sweep can therefore look weak while the
answer-bearing content is present.  This script reports the same coverage both
ways so the two effects stay separable:

  full_all      every gold span covered (the number score_evidence.py prints)
  full_content  every *content* span covered; identifier-shaped spans ignored
  ident         pure number / short uppercase-code spans
  content       everything else (binomials, disease names, quoted phrases)

Identifier-shaped is a surface test, deliberately conservative:
  number   ^[0-9][0-9 .,/-]*$
  code     ^[A-Z][A-Z0-9/.-]{1,7}$      (IPPC, SPS, ALB, APLPV, ...)

Nothing is written; no service, KB or index is touched.

    python eval/score_evidence_by_span_kind.py \
        --sweep eval/evidence_sweep_594.jsonl --spans eval/gold_spans_594.jsonl
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent

RE_NUMBER = re.compile(r"^[0-9][0-9 .,/-]*$")
RE_CODE = re.compile(r"^[A-Z][A-Z0-9/.-]{1,7}$")


def toks(s: str) -> list:
    """Same tokenizer as score_evidence.py (the official metric)."""
    s = unicodedata.normalize("NFKC", s or "").lower()
    return [t for t in re.split(r"[^a-z0-9]+", s) if t]


def is_identifier(span: str) -> bool:
    s = (span or "").strip()
    return bool(RE_NUMBER.match(s) or RE_CODE.match(s))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sweep", default=str(HERE / "evidence_sweep_594.jsonl"))
    ap.add_argument("--spans", default=str(HERE / "gold_spans_594.jsonl"))
    args = ap.parse_args()

    gold = {}
    for line in Path(args.spans).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            gold[r["id"]] = r

    # cfg -> src -> list of (full_all, full_content, cov_all, tot_all, cov_c, tot_c)
    per = collections.defaultdict(lambda: collections.defaultdict(list))
    for line in Path(args.sweep).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        g = gold.get(r["id"])
        if not g or not g.get("spans"):
            continue
        sets = [set(toks(f.get("text") or "")) for f in r["frags"]]
        cov_all = tot_all = cov_c = tot_c = 0
        for s in g["spans"]:
            st = toks(s)
            if not st:
                continue
            covered = any(all(t in fs for t in st) for fs in sets)
            cov_all += covered
            tot_all += 1
            if not is_identifier(s):
                cov_c += covered
                tot_c += 1
        per[r["cfg"]][g.get("src", "")].append((cov_all == tot_all, cov_c == tot_c,
                                                cov_all, tot_all, cov_c, tot_c))

    hdr = f"{'cfg':16s} {'src':12s} {'n':>4s} {'full_all':>8s} {'full_cont':>9s} {'cov_all':>7s} {'cov_cont':>8s}"
    print(hdr)
    for cfg in sorted(per):
        for src in ("CountryRegs", "Papers", "DPV", "ICTV", ""):
            rows = per[cfg].get(src)
            if not rows:
                continue
            n = len(rows)
            print(f"{cfg:16s} {src or 'ALL':12s} {n:4d} "
                  f"{sum(1 for x in rows if x[0])/n:8.3f} "
                  f"{sum(1 for x in rows if x[1])/n:9.3f} "
                  f"{sum(x[2] for x in rows)/max(1,sum(x[3] for x in rows)):7.3f} "
                  f"{sum(x[4] for x in rows)/max(1,sum(x[5] for x in rows)):8.3f}")


if __name__ == "__main__":
    main()
