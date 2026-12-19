# -*- coding: utf-8 -*-
"""Run the outbreak-context ingestion.

Usage:
  python src/knowledge/outbreak_context/run_all.py
  python src/knowledge/outbreak_context/run_all.py --only eppo_reporting,nappo
  python src/knowledge/outbreak_context/run_all.py --max-eppo-issues 120
  python src/knowledge/outbreak_context/run_all.py --export-only
"""
from __future__ import annotations

import argparse
import os
import sys
import traceback
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import adapters
import eping_api
from sources import SOURCES
from store import ContextStore
from export import export


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


ADAPTERS = {
    "eppo_reporting": adapters.eppo_reporting,
    "eppo_alert": adapters.eppo_alert,
    "nappo": adapters.nappo,
    "ippc": adapters.ippc,
    "efsa": adapters.efsa,
    "eping": eping_api.run,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="comma-separated source ids")
    ap.add_argument("--max-eppo-issues", type=int, default=60,
                    help="latest EPPO Reporting Service issues to read (0 = all)")
    ap.add_argument("--export-only", action="store_true")
    ap.add_argument("--wto-key", default="", help="WTO ePing API key (apiportal.wto.org); falls back to WTO_API_KEY env")
    ap.add_argument("--eping-max-pages", type=int, default=0, help="ePing page cap (100/page); 0 = adapter default")
    ap.add_argument("--eping-min-date", default="", help="ePing stop date, e.g. 2010-01-01")
    ap.add_argument("--eping-strict-before", default="", help="before this date keep only notifications matching a named virus")
    ap.add_argument("--fresh", action="store_true", help="delete the local context DB first")
    args = ap.parse_args()

    store = ContextStore()
    if args.fresh:
        store.close()
        db = os.path.join(HERE, "out", "context.db")
        if os.path.exists(db):
            os.remove(db)
        store = ContextStore()
    store.seed_sources(SOURCES)

    if args.export_only:
        store.refresh_counts()
        export(store)
        store.close()
        return 0

    only = {x.strip() for x in args.only.split(",") if x.strip()}
    total = {"fetched": 0, "inserted": 0, "updated": 0, "unchanged": 0}

    for source in SOURCES:
        sid = source["source_id"]
        if only and sid not in only:
            continue
        if source["access"] != "live":
            if sid == "eping" and (args.wto_key or os.environ.get("WTO_API_KEY")):
                source["access"] = "live"   # key present: run the REST adapter
            else:
                store.record_run(sid, source["access"], error=source.get("update_note") or "")
                print("[%s] %s (no automated ingest)" % (sid, source["access"]))
                continue
        fn = ADAPTERS.get(source.get("adapter"))
        if not fn:
            store.record_run(sid, "error", error="no adapter")
            print("[%s] ERROR no adapter" % sid)
            continue
        started = _now()
        print("[%s] fetching…" % sid)
        try:
            kw = {"max_issues": args.max_eppo_issues,
                  "api_key": (args.wto_key or os.environ.get("WTO_API_KEY") or None)}
            if sid == "eping":
                if args.eping_max_pages:
                    kw["max_pages"] = args.eping_max_pages
                if args.eping_min_date:
                    kw["min_date"] = args.eping_min_date
                if args.eping_strict_before:
                    kw["strict_before"] = args.eping_strict_before
            events = fn(**kw)
            inserted = updated = unchanged = 0
            for ev in events:
                result = store.upsert(ev)
                if result == "inserted":
                    inserted += 1
                elif result == "updated":
                    updated += 1
                else:
                    unchanged += 1
            store.record_run(sid, "ok", fetched=len(events), inserted=inserted,
                             updated=updated, unchanged=unchanged, started_at=started)
            for key, val in (("fetched", len(events)), ("inserted", inserted),
                             ("updated", updated), ("unchanged", unchanged)):
                total[key] += val
            print("[%s] %d fetched, %d new, %d revised, %d unchanged"
                  % (sid, len(events), inserted, updated, unchanged))
        except Exception as exc:
            err = "%s: %s" % (type(exc).__name__, exc)
            store.record_run(sid, "error", error=err, started_at=started)
            print("[%s] ERROR %s" % (sid, err))
            if os.environ.get("OUTBREAK_DEBUG"):
                traceback.print_exc()

    store.refresh_counts()
    summary = export(store)
    print("done: %d events, %d official, %d live sources"
          % (summary["total"], summary["official"], summary["sources_live"]))
    print("totals: fetched=%d inserted=%d updated=%d unchanged=%d"
          % (total["fetched"], total["inserted"], total["updated"], total["unchanged"]))
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
