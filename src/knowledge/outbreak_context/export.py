# -*- coding: utf-8 -*-
"""Export current-context events and source status for the website/API."""
from __future__ import annotations

import csv
import json
import os
from collections import Counter
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DOC_DATA = os.path.join(ROOT, "data", "site")
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")


def _write_json(path, payload):
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def export(store):
    sources = store.sources()
    source_map = {s["source_id"]: s for s in sources}
    rows = store.events()
    events = []
    for r in rows:
        s = source_map.get(r["source_id"], {})
        date = r.get("date_published") or r.get("date_reported") or r.get("date_observed") or ""
        events.append({
            "event_id": r["event_id"],
            "source_id": r["source_id"],
            "source_name": s.get("name", r["source_id"]),
            "tier": s.get("tier", ""),
            "access": s.get("access", ""),
            "title": r.get("title") or "",
            "summary": r.get("summary") or "",
            "pest_name_raw": r.get("pest_name_raw") or "",
            "virus_ictv_name": r.get("virus_ictv_name") or "",
            "host_name_raw": r.get("host_name_raw") or "",
            "country_raw": r.get("country_raw") or "",
            "country_iso3": r.get("country_iso3") or "",
            "category": r.get("category") or "",
            "event_type": r.get("event_type") or "",
            "status": r.get("status") or "unknown",
            "official": int(r.get("official") or 0),
            "date": date,
            "date_published": r.get("date_published") or "",
            "date_reported": r.get("date_reported") or "",
            "date_observed": r.get("date_observed") or "",
            "source_url": r.get("source_url") or "",
            "lang": r.get("lang") or "",
            "revision": r.get("revision") or 1,
            "first_seen_at": r.get("first_seen_at") or "",
            "last_seen_at": r.get("last_seen_at") or "",
            "cluster_key": r.get("cluster_key") or "",
            "homepage": s.get("homepage") or "",
            "license_note": s.get("license_note") or "",
        })

    events.sort(key=lambda e: (e["date"] or "", e["source_id"]), reverse=True)
    by_tier = Counter(e["tier"] for e in events)
    by_source = Counter(e["source_id"] for e in events)
    by_status = Counter(e["status"] for e in events)
    by_type = Counter(e["event_type"] for e in events)
    by_country = Counter(e["country_iso3"] or "—" for e in events)

    source_rows = []
    for s in sources:
        item = dict(s)
        item["n_events"] = by_source.get(s["source_id"], 0)
        source_rows.append(item)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total": len(events),
        "official": sum(1 for e in events if e["official"]),
        "signal": sum(1 for e in events if e["tier"] == "signal"),
        "regulatory": sum(1 for e in events if e["tier"] == "regulatory"),
        "by_tier": dict(by_tier),
        "by_source": dict(by_source),
        "by_status": dict(by_status),
        "by_type": dict(by_type),
        "by_country": dict(by_country.most_common(30)),
        "sources_total": len(sources),
        "sources_live": sum(1 for s in sources if s["access"] == "live"),
        "sources_link_only": sum(1 for s in sources if s["access"] != "live"),
    }

    _write_json(os.path.join(DOC_DATA, "outbreak_context.json"), events)
    _write_json(os.path.join(DOC_DATA, "outbreak_sources.json"), source_rows)
    _write_json(os.path.join(DOC_DATA, "outbreak_summary.json"), summary)
    _write_json(os.path.join(OUT_DIR, "source_status.json"), source_rows)
    _write_json(os.path.join(OUT_DIR, "summary.json"), summary)

    tsv_path = os.path.join(OUT_DIR, "context_events.tsv")
    cols = ["event_id", "source_id", "tier", "date", "country_iso3", "pest_name_raw",
            "virus_ictv_name", "event_type", "status", "official", "title", "source_url"]
    with open(tsv_path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(events)

    print("exported %d events -> data/site/outbreak_context.json (%d sources)"
          % (len(events), len(source_rows)))
    return summary
