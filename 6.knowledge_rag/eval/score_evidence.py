# -*- coding: utf-8 -*-
"""Score the retrieval-only sweep: were the gold-answer facts inside the top-k?

For every (config, question) it checks each gold span (see build_gold_spans.py)
against every returned fragment; a span counts as covered when all its tokens
appear in one fragment. Reports coverage per config overall and split by the
official e2e correctness label, which also validates the metric itself: if
covered questions are not answered noticeably better than uncovered ones, the
metric is noise and should not be used to pick a config.

    python score_evidence.py --sweep evidence_sweep_out.jsonl \
        --spans gold_spans_probe160.jsonl --e2e e2e_rag_v1_c1_top9.jsonl
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent


def toks(s: str) -> list:
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return s.split()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sweep", default=str(HERE / "evidence_sweep_out.jsonl"))
    ap.add_argument("--spans", default=str(HERE / "gold_spans_probe160.jsonl"))
    ap.add_argument("--e2e", default=str(HERE / "e2e_rag_v1_c1_top9.jsonl"))
    args = ap.parse_args()

    spans = {}
    for line in Path(args.spans).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            spans[r["id"]] = [toks(s) for s in r["spans"]]

    e2e = {}
    p = Path(args.e2e)
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                e2e[r["id"]] = r

    # cfg -> id -> (covered, total, frag_tokensets)
    per_cfg = collections.defaultdict(dict)
    for line in Path(args.sweep).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        sp = spans.get(r["id"]) or []
        if not sp:
            per_cfg[r["cfg"]][r["id"]] = None
            continue
        sets = [set(toks(f.get("x") or f.get("text") or "")) for f in r["frags"]]
        cov = sum(1 for st in sp if st and any(all(t in fs for t in st) for fs in sets))
        per_cfg[r["cfg"]][r["id"]] = (cov, len(sp))

    print(f"{'config':10s} {'n':>4s} {'mean_cov':>9s} {'full':>7s}")
    for cfg in sorted(per_cfg):
        vals = [v for v in per_cfg[cfg].values() if v]
        n = len(vals)
        if not n:
            continue
        mean = sum(c / t for c, t in vals) / n
        full = sum(1 for c, t in vals if c == t) / n
        print(f"{cfg:10s} {n:4d} {mean:9.3f} {full:7.3f}")

    # per-source coverage (structured entries were the diagnosed weak spot)
    probe_src = {}
    for line in Path(args.spans).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        probe_src[r["id"]] = r.get("src", "")
    if any(probe_src.values()):
        print(chr(10) + "per-source coverage (mean_cov / full)")
        for cfg in sorted(per_cfg):
            cells = []
            for src in ("DPV", "ICTV", "CountryRegs", "Papers"):
                vals = [v for qid, v in per_cfg[cfg].items()
                        if v and probe_src.get(qid) == src]
                if vals:
                    mc = sum(c / t for c, t in vals) / len(vals)
                    fl = sum(1 for c, t in vals if c == t) / len(vals)
                    cells.append(f"{src}:{mc:.2f}/{fl:.2f}(n={len(vals)})")
            print(f"  {cfg:12s} " + "  ".join(cells))

    # metric validation + error split on the config that matches production
    cfg = "cap2_k9_e0"
    if cfg in per_cfg and e2e:
        print(f"\n[{cfg}] coverage vs official correctness (probe160)")
        buckets = collections.defaultdict(lambda: [0, 0, 0])  # n, correct, mean_cov
        for qid, v in per_cfg[cfg].items():
            lab = e2e.get(qid)
            if not v or not lab:
                continue
            cov, tot = v
            covered = cov == tot
            b = "covered" if covered else ("partial" if cov else "missed")
            buckets[b][0] += 1
            buckets[b][1] += 1 if lab.get("correctness") == 2 else 0
            buckets[b][2] += cov / tot
        for b in ("covered", "partial", "missed"):
            n, c, mc = buckets[b]
            if n:
                print(f"  {b:8s} n={n:3d} correct={c/n:.3f} mean_cov={mc/n:.2f}")

        print("\nmissed spans by question (cap2_k9, wrong/partial only):")
        shown = 0
        for qid, v in per_cfg[cfg].items():
            lab = e2e.get(qid)
            if not v or not lab or lab.get("correctness") == 2:
                continue
            cov, tot = v
            if cov == tot:
                continue
            missing = []
            r = None
            for line in Path(args.sweep).read_text(encoding="utf-8").splitlines():
                rr = json.loads(line)
                if rr["cfg"] == cfg and rr["id"] == qid:
                    r = rr
                    break
            if not r:
                continue
            sets = [set(toks(f.get("x") or f.get("text") or "")) for f in r["frags"]]
            for s in (json.loads(l) for l in Path(args.spans).read_text(encoding="utf-8").splitlines() if l.strip()):
                if s["id"] != qid:
                    continue
                for raw in s["spans"]:
                    st = toks(raw)
                    if st and not any(all(t in fs for t in st) for fs in sets):
                        missing.append(raw)
            print(f"  [{lab.get('correctness')}] {qid} {lab['question'][:88]}")
            print(f"      missing: {missing[:5]}")
            shown += 1
            if shown >= 12:
                break


if __name__ == "__main__":
    main()
