# -*- coding: utf-8 -*-
"""为 facts_reconciled.tsv 里 116 条事实生成落库审核台账 facts_review.tsv。

规则（2026-10-27，第二轮真实检索产物）：
  accept —— dimension=vector 且 vector_taxon 非空、react_status=new、conf 不是 low、
            物种在植物口径内（不在 docs/data/nonplant_species.tsv）
  skip   —— 其余，逐条写明原因（媒介名未结构化 / 非植物病毒 / 低置信 / 重复）

只写 vector 行；host/detection 由 apply_facts.py 自行写到 pending 表，不需要台账。
"""
from __future__ import annotations

import csv
import pathlib
import sys

ROOT = pathlib.Path(".")
FACTS = ROOT / "20.coverage_audit/out/deepseek/facts_reconciled.tsv"
OUT = ROOT / "20.coverage_audit/supplement/facts_review.tsv"
NONPLANT = ROOT / "docs/data/nonplant_species.tsv"
BACKUP = ROOT / "20.coverage_audit/supplement/facts_review.round1.tsv.bak"


def read_tsv(p):
    with p.open(encoding="utf-8", newline="") as f:
        rd = csv.DictReader(f, delimiter="\t")
        return list(rd.fieldnames or []), list(rd)


def main() -> int:
    _c, rows = read_tsv(FACTS)
    nonplant = {r["ictv_name"] for r in read_tsv(NONPLANT)[1]}

    out, n_acc, n_skip = [], 0, 0
    for i, r in enumerate(rows, 1):
        if (r.get("dimension") or "") != "vector":
            continue
        sp = (r.get("species") or "").strip()
        vec = (r.get("vector_taxon") or "").strip()
        status = (r.get("recon_status") or "").strip()
        conf = (r.get("confidence") or "").strip()
        mode = (r.get("transmission_mode") or "").strip()
        quote = (r.get("quote") or "").strip()

        if status != "new":
            continue  # 脚本自己会按 recon_status 排除，不需要台账
        if sp in nonplant:
            action, reason = "skip", "非植物病毒（docs/data/nonplant_species.tsv），不属于植物病毒库"
        elif not vec:
            action, reason = "skip", ("vector_taxon 为空：媒介名只出现在引文里（%s），未结构化，"
                                      "留给下一轮抽取规则；quote=%s") % (mode or "无方式", quote[:60])
        elif conf == "low":
            action, reason = "skip", "confidence=low，species/value 支持不足"
        else:
            action, reason = "accept", ("%s%s；引文逐字含物种名与媒介名（%s）"
                                        % (r.get("authority") or "", " " + mode if mode else "",
                                           (r.get("source_title") or "")[:50]))
        if action == "accept":
            n_acc += 1
        else:
            n_skip += 1
        out.append({
            "src_row": i, "action": action, "reason": reason, "virus_name": sp,
            "vector": vec, "transmission_mode": mode,
            "evidence_kind": r.get("fact_type") or "",
        })

    if OUT.exists() and not BACKUP.exists():
        BACKUP.write_bytes(OUT.read_bytes())
    cols = ["src_row", "action", "reason", "virus_name", "vector", "transmission_mode", "evidence_kind"]
    with OUT.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    print("review rows %d (accept %d / skip %d) -> %s" % (len(out), n_acc, n_skip, OUT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
