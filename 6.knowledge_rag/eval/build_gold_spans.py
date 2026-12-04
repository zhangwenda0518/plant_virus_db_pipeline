# -*- coding: utf-8 -*-
"""Extract the evidence-critical spans from each gold answer.

Why: the eval's `anchors` are the passage set the QA generator happened to see
(1-7 per question, mean cited-coverage 0.31), so "any anchor cited" (95.8%) says
nothing about whether the *facts needed to answer* were in the retrieved
context. This script pulls the checkable facts out of the reference answer so a
retrieval-only pass can verify: did the top-k fragments actually contain them?

Span kinds, highest priority first:
  quote     "..." phrases
  binomial  *Genus species* (italics in the gold answers)
  quantity  number + unit, or a number range with a unit
  number    bare number >= 100 (genome lengths, accession digits, years)
  acronym   BaYMV / HC-Pro / ORF1 style tokens

Spans that the question already states are dropped (they are given, not
evidence). Matching downstream is token-subset based, so "21.5-kDa" hits
"21.5 kDa" and "2.2-17%" hits the numbers wherever they co-occur.

    python build_gold_spans.py [--questions eval_dataset_v1_clean.jsonl]
                               [--out gold_spans_594.jsonl] [--max-spans 6]
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent

GENERIC = {
    "dna", "rna", "pcr", "ictv", "dpv", "ncbi", "genbank", "fig", "table",
    "no", "yes", "orf", "utr", "cds", "bp", "kb", "nm", "kda", "aa", "nt",
    "usa", "china", "japan", "india", "brazil", "europe", "asia",
}

UNIT = (r"(?:%|percent|nt|nucleotides?|aa|amino\s+acids?|kda|kbp?|bp|nm|µm|μm|"
        r"mm|cm|mM|µM|μM|dpi|days?|hours?|hrs?|h|min(?:utes?)?|years?|"
        r"°c|kb)" + r"(?!\w)")

RE_QUOTE = re.compile(r"[\"“]([^\"”]{3,60})[\"”]")
RE_BINOMIAL = re.compile(r"\*([A-Z][a-z]{2,}\s+[a-z][a-z\-]{2,}(?:\s+[a-z]{2,})?)\*")
RE_RANGE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:to|[-–—])\s*\d+(?:[.,]\d+)?\s*" + UNIT, re.I)
RE_QTY = re.compile(r"\b\d+(?:[.,]\d+)?\s*" + UNIT, re.I)
RE_NUM = re.compile(r"\b\d{3,}(?:[.,]\d+)?\b")
RE_ACR = re.compile(r"\b(?:[A-Z]{2,}[A-Za-z0-9]*(?:-[A-Za-z0-9]+)*|[A-Z][a-z]+[A-Z][A-Za-z0-9]*)\b")


def norm_tokens(s: str) -> list:
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return [t for t in s.split() if t]


def norm_set(s: str) -> set:
    return set(norm_tokens(s))


def clean(span: str) -> str:
    span = unicodedata.normalize("NFKC", span)
    span = re.sub(r"\s+", " ", span).strip(" .,;:()[]")
    return span


def extract(gold: str, question: str, max_spans: int = 6) -> list:
    qtok = norm_set(question)
    buckets = {"quote": [], "binomial": [], "quantity": [], "number": [], "acronym": []}

    for m in RE_QUOTE.finditer(gold or ""):
        buckets["quote"].append(m.group(1))
    for m in RE_BINOMIAL.finditer(gold or ""):
        buckets["binomial"].append(m.group(1))
    for m in RE_RANGE.finditer(gold or ""):
        buckets["quantity"].append(m.group(0))
    for m in RE_QTY.finditer(gold or ""):
        buckets["quantity"].append(m.group(0))
    for m in RE_NUM.finditer(gold or ""):
        buckets["number"].append(m.group(0))
    for m in RE_ACR.finditer(gold or ""):
        buckets["acronym"].append(m.group(0))

    out, seen = [], set()
    for kind in ("quote", "binomial", "quantity", "number", "acronym"):
        for raw in buckets[kind]:
            span = clean(raw)
            toks = norm_tokens(span)
            if not toks or len(toks) > 8:
                continue
            if all(t in GENERIC for t in toks):
                continue
            # the question already gives it away -> not evidence
            if all(t in qtok for t in toks):
                continue
            key = " ".join(toks)
            if key in seen or len(key) < 2:
                continue
            seen.add(key)
            out.append(span)
            if len(out) >= max_spans:
                return out
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(HERE / "eval_dataset_v1_clean.jsonl"))
    ap.add_argument("--out", default=str(HERE / "gold_spans_594.jsonl"))
    ap.add_argument("--max-spans", type=int, default=6)
    args = ap.parse_args()

    rows = [json.loads(l) for l in Path(args.questions).read_text(encoding="utf-8").splitlines() if l.strip()]
    n_span = 0
    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            spans = extract(r.get("answer") or "", r.get("question") or "", args.max_spans)
            n_span += len(spans)
            f.write(json.dumps({"id": r["id"], "question": r["question"],
                                "spans": spans}, ensure_ascii=False) + "\n")
    print(f"wrote {args.out}: {len(rows)} questions, {n_span} spans "
          f"(mean {n_span/max(len(rows),1):.2f})")


if __name__ == "__main__":
    main()
