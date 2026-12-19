#!/usr/bin/env python
"""检索结果体检：按 物种×维度 统计有没有料、哪个别名在起作用。

只读 search_results.tsv，不写任何东西。抽取前先看这个，决定要不要全量抽。
"""
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
SRC = ROOT / "src/tools/coverage_audit" / "out" / "deepseek" / "search_results.tsv"
MIN_RERANK = 1.0


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    if not SRC.exists():
        raise SystemExit(f"missing {SRC}")

    rows = list(csv.DictReader(open(SRC, encoding="utf-8", errors="replace", newline=""),
                               delimiter="\t"))
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r.get("species", ""), r.get("dimension", ""))].append(r)

    ok = 0
    by_dim: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    alias_hit: Counter = Counter()
    for (sp, dim), rs in groups.items():
        good = [r for r in rs if _f(r.get("rerank_score")) >= MIN_RERANK]
        by_dim[dim][1] += 1
        if good:
            ok += 1
            by_dim[dim][0] += 1
            for r in good[:3]:
                alias_hit[r.get("alias_kind") or "ictv"] += 1

    print(f"rows={len(rows)}  groups={len(groups)}  groups_with_hit={ok} "
          f"({ok / max(len(groups), 1):.0%})  min_rerank={MIN_RERANK}")
    print("\nby dimension (with_hit / total):")
    for dim, (hit, tot) in sorted(by_dim.items()):
        print(f"  {dim:10s} {hit:5d} / {tot:5d}  ({hit / max(tot, 1):.0%})")
    print("\ntop3-source alias_kind of groups with hits:", dict(alias_hit))

    fetch = Counter("ok" if r.get("fetch_status") in ("ok", "cached") else "fail" for r in rows)
    print("fetch status:", dict(fetch))
    engines = Counter((r.get("fetch_engine") or "none") for r in rows)
    print("fetch engine:", dict(engines))
    scores = [_f(r.get("rerank_score")) for r in rows]
    if scores:
        import statistics as st
        print(f"rerank: mean={st.mean(scores):.2f} median={st.median(scores):.2f} "
              f">=1.0:{sum(1 for s in scores if s >= 1.0)} "
              f">=1.5:{sum(1 for s in scores if s >= 1.5)}")


def _f(v) -> float:
    try:
        return float(v or 0)
    except ValueError:
        return 0.0


if __name__ == "__main__":
    main()
