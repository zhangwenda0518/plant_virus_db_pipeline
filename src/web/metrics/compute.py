# -*- coding: utf-8 -*-
"""metrics/compute.py

Runs every entry in metrics/registry.py and writes data/site/metrics.json.

Each output record carries the value plus everything needed to judge it:
definition, method, source files with their mtimes, when it was computed, and
whether the files have moved on since. A metric that fails reports the failure
instead of a remembered number.

    python -m metrics.compute                 # write data/site/metrics.json
    python -m metrics.compute --check         # exit 1 if any pair disagrees
    python -m metrics.compute --only knowledge

Exit codes: 0 ok · 1 a pair conflicts (only with --check) · 2 a metric errored.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

try:  # python -m src.web.metrics.compute / package import
    from .registry import BY_ID, D, METRICS, ROOT, SECTIONS
except ImportError:  # PYTHONPATH=src/web; python -m metrics.compute
    from metrics.registry import BY_ID, D, METRICS, ROOT, SECTIONS

OUT = D / "metrics.json"


def _mtime(path: Path):
    try:
        st = path.stat()
        return {"path": str(path.relative_to(ROOT)) if str(path).startswith(str(ROOT))
                else str(path),
                "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc)
                .strftime("%Y-%m-%dT%H:%M:%SZ"),
                "bytes": st.st_size}
    except OSError:
        return None


def _row(entry: dict, now: str) -> dict:
    rec = {
        "id": entry["id"],
        "section": entry["section"],
        "label": entry["label"],
        "unit": entry.get("unit", ""),
        "kind": entry.get("kind", "computed"),
        "definition": entry.get("definition", ""),
        "method": entry.get("method", ""),
        "pair": entry.get("pair"),
        "computed_at": now,
    }
    if entry["kind"] == "computed":
        try:
            rec["value"] = int(entry["compute"]())
            rec["status"] = "ok"
        except Exception as exc:  # noqa: BLE001 - surface every failure, never guess
            rec["value"] = None
            rec["status"] = "error"
            rec["error"] = f"{type(exc).__name__}: {exc}"
            rec["traceback"] = traceback.format_exc(limit=2)
    else:
        rec["value"] = entry.get("value")
        rec["status"] = "ok" if entry.get("value") is not None else "error"
        if entry.get("frozen_at"):
            rec["frozen_at"] = entry["frozen_at"]
        if entry.get("note"):
            rec["note"] = entry["note"]
        if entry.get("origin"):
            rec["origin"] = entry["origin"]

    srcs = [_mtime(Path(s) if Path(s).is_absolute() else ROOT / s)
            for s in entry.get("sources", [])]
    rec["sources"] = [s for s in srcs if s]
    rec["missing_sources"] = [s for s, m in zip(entry.get("sources", []), srcs) if not m]
    return rec


def compute(only: str = "") -> dict:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.time()
    rows = []
    for entry in METRICS:
        if only and entry["section"] != only:
            continue
        rows.append(_row(entry, now))

    # freshness: a source file newer than the run means the number may be stale
    for r in rows:
        newest = max((s["mtime"] for s in r["sources"]), default="")
        r["fresh"] = (r["status"] == "ok") and (not newest or newest <= r["computed_at"])

    # pair conflicts: same quantity read from two systems
    by_id = {r["id"]: r for r in rows}
    conflicts = []
    for r in rows:
        pid = r.get("pair")
        if not pid or pid not in by_id or r["id"] > pid:
            continue
        other = by_id[pid]
        if r["value"] is None or other["value"] is None:
            continue
        if r["value"] != other["value"]:
            diff = r["value"] - other["value"]
            pct = (diff / other["value"] * 100) if other["value"] else 0.0
            conflicts.append({
                "a": r["id"], "a_value": r["value"], "b": other["id"],
                "b_value": other["value"], "diff": diff,
                "diff_pct": round(pct, 2),
            })

    payload = {
        "generated": now,
        "elapsed_s": round(time.time() - t0, 2),
        "sections": [{"key": k, "title": t} for k, t in SECTIONS],
        "counts": {
            "metrics": len(rows),
            "ok": sum(1 for r in rows if r["status"] == "ok"),
            "error": sum(1 for r in rows if r["status"] != "ok"),
            "stale": sum(1 for r in rows
                         if r["status"] == "ok" and not r.get("fresh", True)),
            "conflicts": len(conflicts),
        },
        "conflicts": conflicts,
        "metrics": rows,
    }
    payload["fingerprint"] = hashlib.sha256(
        json.dumps([(r["id"], r["value"]) for r in rows], sort_keys=True)
        .encode()).hexdigest()[:16]
    return payload


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="restrict to one section key")
    ap.add_argument("--check", action="store_true",
                    help="exit 1 when a paired metric disagrees")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    payload = compute(args.only)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                   encoding="utf-8")

    if not args.quiet:
        c = payload["counts"]
        print(f"wrote {OUT}")
        print(f"  {c['metrics']} metrics · {c['ok']} ok · {c['error']} error · "
              f"{c['stale']} stale · {c['conflicts']} conflicts "
              f"({payload['elapsed_s']}s)")
        for r in payload["metrics"]:
            if r["status"] != "ok":
                print(f"  ERROR {r['id']}: {r.get('error', 'no value')}")
        for r in payload["metrics"]:
            if r["status"] == "ok" and not r.get("fresh", True):
                print(f"  STALE {r['id']}: a source file is newer than this run")
        for cf in payload["conflicts"]:
            print(f"  CONFLICT {cf['a']}={cf['a_value']:,} vs "
                  f"{cf['b']}={cf['b_value']:,} "
                  f"({cf['diff']:+,} / {cf['diff_pct']:+.1f}%)")

    if args.check and payload["conflicts"]:
        return 1
    return 0 if payload["counts"]["error"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
