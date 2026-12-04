#!/usr/bin/env python3
"""Build the lean /vector/ deploy JSON from the cleaned deduped dataset.

The page only reads:
  stats.total_edges, stats.viruses, stats.papers
  edges[].virus/relation/target/n_papers/evidence/doi/pmid/year

So the deploy artifact drops evidence_all/doi_all/pmid_all/source_variants/
known/virus_known/virus_ictv to keep the page payload small. The full audit
fields remain in vector_host_lit.deduped.cleaned.json.

Run:
    python analysis/audit_20261027/lit_cleanup/make_deploy_artifact.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "vector_host_lit.deduped.cleaned.json"
OUT = HERE / "deploy" / "vector_host_lit.deploy.json"

CORE_FIELDS = [
    "virus", "relation", "target", "n_papers", "evidence", "doi", "pmid", "year",
]

source = json.loads(SRC.read_text(encoding="utf-8"))
edges = source["edges"]

lean_edges = [
    {field: edge.get(field, "") for field in CORE_FIELDS}
    for edge in edges
]

stats = dict(source["stats"])
stats["total_edges"] = len(lean_edges)
# The original page's "from 6,205 papers" is the source-corpus count from the
# 2026-09-13 mining run, not an edge-level count. Keep it unchanged; expose the
# edge-level lower bound separately.
stats["papers"] = 6205
stats["papers_note"] = (
    "papers is the original 2026-09-13 source-corpus count; "
    "papers_primary_unique is the distinct primary PMID count in the cleaned edges."
)

doc = {
    "generated": "2026-10-27",
    "deploy": {
        "source": "vector_host_lit.deduped.cleaned.json",
        "source_total_edges": source["stats"].get("source_total_edges"),
        "removed_rows": source["stats"].get("removed_rows"),
        "removed_keys": source["stats"].get("removed_keys"),
        "dedup_groups": source["stats"].get("dedup_groups"),
        "dedup_redundant_rows": source["stats"].get("dedup_redundant_rows"),
        "note": "Lean deploy payload; full audit fields remain in the source file.",
    },
    "stats": stats,
    "edges": lean_edges,
}

OUT.parent.mkdir(parents=True, exist_ok=True)
raw = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
OUT.write_bytes(raw)

print(json.dumps({
    "output": str(OUT),
    "bytes": len(raw),
    "sha256": hashlib.sha256(raw).hexdigest(),
    "edges": len(lean_edges),
    "stats": {k: stats.get(k) for k in (
        "total_edges", "transmission_edges", "host_edges", "viruses",
        "targets", "papers", "papers_primary_unique",
    )},
}, ensure_ascii=False, indent=2))
