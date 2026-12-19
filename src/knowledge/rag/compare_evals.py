# -*- coding: utf-8 -*-
"""Compare retrieval eval summaries across systems (baseline vs hybrid variants).

    python src/knowledge/rag/compare_evals.py
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVAL = ROOT / "src/knowledge/rag" / "eval"

def show(path: Path, name: str) -> None:
    if not path.exists():
        print(name, "-> missing:", path.name)
        return
    d = json.loads(path.read_text(encoding="utf-8"))
    sums = d["summary"] if isinstance(d.get("summary"), list) else [d["summary"]]
    print("==", name)
    for s in sums:
        per = {k: v["recall"] for k, v in (s.get("per_source_recall") or {}).items()}
        print("  %-14s n=%-4s R@%-3s %.4f  MRR %.4f  %s" % (
            s["system"], s.get("n"), s.get("k"), s.get("recall_any", 0), s.get("mrr", 0),
            " ".join("%s=%.2f" % kv for kv in sorted(per.items()))))

if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    show(EVAL / "retrieval_hybrid_k10.json", "EN 596 hybrid configs")
    show(EVAL / "retrieval_hybrid_zh_backen_k10.json", "ZH->EN backtrans 200")
    show(EVAL / "retrieval_multihop_hybrid_k10.json", "multihop 68")
    show(EVAL / "retrieval_hybrid_zh_direct_k10.json", "ZH direct 200 (multilingual dense)")
    if (EVAL / "e2e_rag_summary_local_hybrid.json").exists():
        d = json.loads((EVAL / "e2e_rag_summary_local_hybrid.json").read_text(encoding="utf-8"))
        print("== e2e local hybrid:", json.dumps({k: d[k] for k in (
            "n", "correct_rate", "partial_rate", "wrong_rate", "grounded_rate",
            "hallucination_rate", "anchor_in_citations_rate", "p50_latency_ms") if k in d}, ensure_ascii=False))
