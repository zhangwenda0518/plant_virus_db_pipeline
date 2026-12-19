#!/usr/bin/env python3
"""Separate EPPO datasheet common-name links from manually reviewed links.

``disease_index_curated_v5.json`` labelled 248 EPPO datasheet common-name
matches as ``evidence_status="curated"``.  They are useful, but they are not
manual literature review.  This script adds an ``evidence_layer`` to every
virus link and per-disease counts, without changing the existing
``evidence_status`` (so downstream consumers keep working).

Layers
------
manual_review          supported / candidate links reviewed against the source
eppo_common_name       EPPO datasheet "common names" match
literature_curated      curated literature links (non-EPPO)
plantpad               PlantPAD module link

Run: python scripts/annotate_disease_evidence.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data/site/disease_index_curated_v5.json"


def layer_for(link: dict) -> str:
    status = (link.get("evidence_status") or "").strip().lower()
    source = (link.get("source") or "").strip()
    if status == "curated" and source == "EPPO":
        return "eppo_common_name"
    if status in ("supported", "candidate"):
        return "manual_review"
    if status == "curated":
        return "literature_curated"
    if status == "plantpad":
        return "plantpad"
    return "other"


def main() -> int:
    data = json.loads(PATH.read_text(encoding="utf-8"))
    counts = {"manual_review": 0, "eppo_common_name": 0,
              "literature_curated": 0, "plantpad": 0, "other": 0}
    for disease in data.get("diseases", []):
        per = {key: 0 for key in counts}
        for link in disease.get("viruses", []):
            layer = layer_for(link)
            link["evidence_layer"] = layer
            link["manual_review"] = layer in ("manual_review", "literature_curated")
            per[layer] += 1
            counts[layer] += 1
        disease["n_eppo_common_name"] = per["eppo_common_name"]
        disease["n_manual_review"] = per["manual_review"] + per["literature_curated"]
    stats = data.setdefault("stats", {})
    stats["evidence_layers"] = counts
    stats["curated_manual_links"] = counts["manual_review"] + counts["literature_curated"]
    stats["eppo_common_name_links"] = counts["eppo_common_name"]
    tmp = PATH.with_suffix(PATH.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
                   encoding="utf-8")
    os.replace(tmp, PATH)
    print(json.dumps(stats, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
