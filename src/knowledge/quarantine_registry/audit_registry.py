# -*- coding: utf-8 -*-
"""Audit the generated plant-virus regulatory registry and host tree.

Read-only checks against the shipped JSON files. Run after build_registry.py:
    python src/knowledge/quarantine_registry/audit_registry.py
Exit code 1 when a hard invariant fails.
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
DOC_DATA = os.path.join(ROOT, "data", "site")
OUT = os.path.join(HERE, "out")


def load(name):
    with open(os.path.join(DOC_DATA, name), encoding="utf-8") as fh:
        return json.load(fh)


def main():
    status = load("virus_regulatory_status.json")
    jurs = load("virus_regulatory_jurisdictions.json")
    summary = load("virus_regulatory_summary.json")
    host_path = os.path.join(DOC_DATA, "host_tree.json")
    host = load("host_tree.json") if os.path.exists(host_path) else {}

    issues = []
    hard = []

    ids = [r.get("status_id") for r in status]
    dup = [k for k, n in Counter(ids).items() if n > 1 and k]
    if dup:
        hard.append("duplicate status_id: %s" % ", ".join(dup[:5]))

    missing_source = [r.get("status_id") for r in status if not (r.get("source_url") or "").strip()]
    missing_section = [r.get("status_id") for r in status if not (r.get("section") or "").strip()]
    missing_name = [r.get("status_id") for r in status if not (r.get("virus_name_raw") or "").strip()]
    if missing_source:
        hard.append("%d rows lack source_url" % len(missing_source))
    if missing_section:
        hard.append("%d rows lack section" % len(missing_section))
    if missing_name:
        hard.append("%d rows lack virus_name_raw" % len(missing_name))

    by_j = Counter(r.get("jurisdiction_id") for r in status)
    if summary.get("total_entries") != len(status):
        hard.append("summary.total_entries=%s but rows=%d" % (summary.get("total_entries"), len(status)))
    if summary.get("matched") != sum(1 for r in status if r.get("match_status") in ("exact", "alias")):
        hard.append("summary.matched does not match rows")
    if summary.get("by_jurisdiction") and dict(summary["by_jurisdiction"]) != dict(by_j):
        hard.append("summary.by_jurisdiction does not match rows")

    source_linked_with_rows = []
    registered = set()
    for j in jurs:
        jid = j.get("jurisdiction_id")
        registered.add(jid)
        if not (j.get("official_url") or "").strip():
            hard.append("jurisdiction %s lacks official_url" % jid)
        if j.get("coverage") == "source-linked" and by_j.get(jid):
            source_linked_with_rows.append(jid)
    if source_linked_with_rows:
        hard.append("source-linked jurisdiction has rows: %s" % ", ".join(source_linked_with_rows))
    unknown = sorted(set(by_j) - registered)
    if unknown:
        hard.append("rows reference unregistered jurisdiction: %s" % ", ".join(unknown))

    unmatched = [r for r in status if r.get("match_status") == "unmatched"]
    if unmatched:
        issues.append("%d unmatched official names retained (expected, reviewable)" % len(unmatched))

    if host:
        leaf_names = set()

        def collect_hosts(node):
            if isinstance(node, dict):
                if node.get("name") and "virus_count" in node:
                    leaf_names.add(node["name"])
                for value in node.values():
                    collect_hosts(value)
            elif isinstance(node, list):
                for value in node:
                    collect_hosts(value)

        collect_hosts(host.get("groups", []))
        if len(leaf_names) != host.get("n_hosts"):
            hard.append("host_tree.n_hosts=%s but unique leaf hosts=%d" % (host.get("n_hosts"), len(leaf_names)))
        for key in ("n_hosts", "n_families", "n_virus_links"):
            if not host.get(key):
                hard.append("host_tree.%s missing or zero" % key)

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status_rows": len(status),
        "unique_status_ids": len(set(ids)),
        "entries_by_jurisdiction": dict(sorted(by_j.items())),
        "jurisdictions_registered": len(jurs),
        "entry_level_jurisdictions": sum(1 for j in jurs if j.get("coverage") != "source-linked"),
        "source_linked_jurisdictions": sum(1 for j in jurs if j.get("coverage") == "source-linked"),
        "matched": sum(1 for r in status if r.get("match_status") in ("exact", "alias")),
        "unmatched": len(unmatched),
        "missing_source": len(missing_source),
        "missing_section": len(missing_section),
        "missing_virus_name": len(missing_name),
        "duplicate_ids": dup,
        "host_tree": {k: host.get(k) for k in ("n_hosts", "n_families", "n_virus_links")} if host else None,
        "issues": issues,
        "hard_failures": hard,
    }
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "audit.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if hard:
        print("\nAUDIT_FAILED", file=sys.stderr)
        return 1
    print("\nAUDIT_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
