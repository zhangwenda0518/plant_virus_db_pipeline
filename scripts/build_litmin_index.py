# -*- coding: utf-8 -*-
"""Build the per-entity index for the four literature-mining layers.

The /litmin/ page loads the four layer JSON files directly. Entity pages
(reference entity card, disease drawer, Explorer profile) only need counts,
so they load this small index instead of ~1.3 MB of sentence rows.

Inputs:
  - data/site/vector_literature.json      (edges)
  - data/site/host_literature.json        (edges)
  - data/site/impact_literature.json      (claims)
  - data/site/resistance_literature.json  (claims)

Output:
  - data/site/litmin_entity_index.json

Counts are "published rows" (after the layer's own gating), not raw extraction
hits. `totals.extracted` keeps the raw stats.hits values for provenance.

Usage:
  python scripts/build_litmin_index.py
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data", "site")
OUT = os.path.join(DATA, "litmin_entity_index.json")

LAYERS = [
    ("vector", "vector_literature.json", "edges"),
    ("host", "host_literature.json", "edges"),
    ("impact", "impact_literature.json", "claims"),
    ("resistance", "resistance_literature.json", "claims"),
]


def norm(name: object) -> str:
    """Must match src/web/site/lib/entity-card.js norm() and the /litmin/ page norm()."""
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    entities: dict[str, dict] = {}
    layers: dict[str, dict] = {}
    totals = {"published": 0, "extracted": 0, "supported": 0, "candidate": 0}
    sources: dict[str, dict] = {}

    for key, filename, rows_key in LAYERS:
        path = os.path.join(DATA, filename)
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        rows = doc.get(rows_key) or []
        stats = doc.get("stats") or {}

        supported = 0
        candidate = 0
        for row in rows:
            virus = row.get("virus")
            if not virus:
                continue
            k = norm(virus)
            if not k:
                continue
            ent = entities.get(k)
            if ent is None:
                ent = entities[k] = {
                    "n": 0, "s": 0, "names": [],
                    "vector": 0, "host": 0, "impact": 0, "resistance": 0,
                    "vector_s": 0, "host_s": 0, "impact_s": 0, "resistance_s": 0,
                }
            ent["n"] += 1
            ent[key] += 1
            status = (row.get("evidence_status") or "").strip().lower()
            if status == "supported":
                ent["s"] += 1
                ent[key + "_s"] += 1
                supported += 1
            elif status == "candidate":
                candidate += 1
            if virus not in ent["names"]:
                ent["names"].append(virus)

        layer = {
            "file": filename,
            "rows_key": rows_key,
            "published": len(rows),
            "extracted": stats.get("hits"),
            "supported": supported,
            "candidate": candidate,
            "audit_precision": stats.get("self_audit_precision"),
            "sha256": sha256(path),
        }
        layers[key] = layer
        totals["published"] += len(rows)
        totals["extracted"] += int(stats.get("hits") or 0)
        totals["supported"] += supported
        totals["candidate"] += candidate
        sources[key] = {"file": filename, "sha256": layer["sha256"]}

    # Stable output: keys sorted, names sorted, no incidental ordering churn.
    for ent in entities.values():
        ent["names"].sort()

    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method": (
            "Rule-extracted sentence-level claims over the 33,325-paper tracked corpus; "
            "counts are published rows after each layer's gating, keyed by the same "
            "normalization as src/web/site/lib/entity-card.js."
        ),
        "totals": totals,
        "layers": layers,
        "sources": sources,
        "entities": {k: entities[k] for k in sorted(entities)},
    }
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, OUT)

    print(
        "litmin index: %d entities · %d published rows (%d extracted) · %d supported · %d candidate"
        % (len(entities), totals["published"], totals["extracted"],
           totals["supported"], totals["candidate"])
    )
    for key, _filename, _rows_key in LAYERS:
        layer = layers[key]
        print(
            "  %-10s published=%4d extracted=%4s supported=%4d candidate=%4d audit=%s"
            % (key, layer["published"], layer["extracted"], layer["supported"],
               layer["candidate"], layer["audit_precision"])
        )
    print("wrote", os.path.relpath(OUT, ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
