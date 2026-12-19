#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/build_coverage_layers.py

Rebuild the official / pending layer split from the *published* coverage matrix.

Why this exists
---------------
`src/tools/coverage_audit/audit_coverage.py` writes `layer_metrics` into
coverage_summary.json, but the deployment tree only ships the audit *output*
(matrix + summary). A summary generated before 2026-12-12 has no layer block,
so /statistics/charts/ had one panel it could not draw.

This script recomputes exactly that block from data/site/coverage_matrix.json
using the same name-format rule (src/tools/coverage_audit/ictv_rules.py) and the same
per-dimension predicates as the audit. It does not invent a new definition.

    python3 scripts/build_coverage_layers.py     # writes data/site/coverage_layers.json
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data" / "site"
OUT = D / "coverage_layers.json"

sys.path.insert(0, str(ROOT / "src/tools/coverage_audit"))
from ictv_rules import ictv_status  # noqa: E402

# mirrors LAYER_COLS in src/tools/coverage_audit/audit_coverage.py
LAYER_COLS = [
    ("has_ref_sequence", lambda r: r.get("ref_records")),
    ("has_full_sequence", lambda r: r.get("n_full")),
    ("has_complete_genome", lambda r: r.get("n_complete")),
    ("has_any_host", lambda r: r.get("n_hosts_metadata") or r.get("n_hosts_curated")),
    ("has_vector_taxon", lambda r: r.get("has_vector_taxon")),
    ("has_primer", lambda r: r.get("primers_count")),
    ("has_structure", lambda r: r.get("structure_proteins")),
    ("has_photo", lambda r: r.get("has_photo")),
    ("has_symptom", lambda r: r.get("has_symptom")),
    ("has_dpv", lambda r: r.get("has_dpv")),
    ("has_literature", lambda r: r.get("n_papers")),
    ("has_epmc", lambda r: r.get("has_epmc")),
]


def block(rows):
    n = len(rows)
    out = {}
    for col, pred in LAYER_COLS:
        k = sum(1 for r in rows if pred(r))
        out[col] = {"count": k, "total": n,
                    "pct": round(100 * k / n, 2) if n else 0.0}
    return out


def main() -> int:
    src = D / "coverage_matrix.json"
    if not src.exists():
        print(f"missing {src}", file=sys.stderr)
        return 1
    rows = json.loads(src.read_text(encoding="utf-8"))
    official, pending = [], []
    for r in rows:
        (official if ictv_status(r.get("ictv_name")) == "official" else pending).append(r)

    hs_counts = {}
    for r in rows:
        key = (r.get("host_source") or "").strip()
        if key:
            hs_counts[key] = hs_counts.get(key, 0) + 1
    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "data/site/coverage_matrix.json",
        "official_species": len(official),
        "pending_records": len(pending),
        "official": block(official),
        "pending": block(pending),
        "host_source_counts": hs_counts,
        "definition": (
            "official = ICTV 有正式双名（严格双名 + 缩写双名）；"
            "pending = ICTV 尚未收录（属级 sp. / 分离株码 / 描述性名）。"
            "名称格式近似判定，与 src/tools/coverage_audit 的 ictv_status 同一实现。"),
    }
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT)
    print(f"wrote {OUT} · official {len(official):,} · pending {len(pending):,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
