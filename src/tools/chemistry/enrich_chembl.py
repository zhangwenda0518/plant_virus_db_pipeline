# -*- coding: utf-8 -*-
"""Map curated antiviral compounds to ChEMBL IDs through their InChIKey.

Input : data/site/compound_chem.json          (PubChem chemistry, 1,670 names)
Cache : src/tools/chemistry/data/chembl_map.json     {inchikey: {chembl_id, ...}}
Output: data/site/compound_chembl.json        {generated, matched, total, map}
        src/tools/chemistry/data/compound_chembl.json (copied for the module folder)

Only records with status == "ok" and an InChIKey are queried.  Because several
compound names may share one structure (e.g. "3-MA" / "3-methyladenine"), the
cache is keyed by InChIKey and every unique key is requested once.

Usage:
    python src/tools/chemistry/enrich_chembl.py [--limit N] [--workers 3]

Design notes:
- ChEMBL allows a few requests/second; a shared token bucket keeps the whole
  run at <= 4 req/s regardless of worker count.
- 404 and an empty ``molecules`` array both mean "not in ChEMBL" (not_found).
- Network errors, 429 and 5xx are retried 3 times with exponential backoff.
- The cache is written atomically every 20 resolved keys, so an interrupted
  run resumes without repeating finished lookups.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
IN_PATH = os.path.join(ROOT, "data", "site", "compound_chem.json")
OUT_DIR = os.path.join(ROOT, "src/tools/chemistry", "data")
CACHE_PATH = os.path.join(OUT_DIR, "chembl_map.json")
OUT_PATH = os.path.join(OUT_DIR, "compound_chembl.json")
PUB_PATH = os.path.join(ROOT, "data", "site", "compound_chembl.json")

API = "https://www.ebi.ac.uk/chembl/api/data/molecule.json"
HEADERS = {"User-Agent": "plant-virus-db/1.0 (academic curation; contact: local)"}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

MAX_RPS = 4.0
MIN_INTERVAL = 1.0 / MAX_RPS  # 0.25 s
CACHE_EVERY = 20
TIMEOUT = 30
MAX_ATTEMPTS = 4  # initial call + 3 retries


class RateLimiter:
    """Token-bucket style pacer shared by all worker threads."""

    def __init__(self, min_interval: float) -> None:
        self.min_interval = min_interval
        self.lock = threading.Lock()
        self.next_slot = 0.0

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next_slot)
            self.next_slot = slot + self.min_interval
            delay = slot - now
        if delay > 0:
            time.sleep(delay)


_LIMITER = RateLimiter(MIN_INTERVAL)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _record(status: str, chembl_id=None, pref_name=None, error=None) -> dict:
    rec = {
        "chembl_id": chembl_id,
        "pref_name": pref_name,
        "status": status,
        "fetched_at": _now(),
    }
    if error:
        rec["error"] = error
    return rec


def _backoff(attempt: int) -> None:
    if attempt < MAX_ATTEMPTS - 1:
        time.sleep(2 ** attempt)


def _query(inchikey: str) -> dict:
    """Look one InChIKey up in ChEMBL; never raises."""
    params = {"molecule_structures__standard_inchi_key": inchikey, "limit": 1}
    last_err = None
    for attempt in range(MAX_ATTEMPTS):
        _LIMITER.wait()
        try:
            r = SESSION.get(API, params=params, timeout=TIMEOUT)
        except requests.RequestException as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            _backoff(attempt)
            continue
        if r.status_code == 404:
            return _record("not_found")
        if r.status_code != 200:
            # 429 / 5xx / anything else: retry with backoff
            last_err = f"HTTP {r.status_code}"
            _backoff(attempt)
            continue
        try:
            payload = r.json()
        except ValueError:
            last_err = "invalid JSON response"
            _backoff(attempt)
            continue
        molecules = payload.get("molecules") or []
        if not molecules:
            return _record("not_found")
        mol = molecules[0] or {}
        chembl_id = mol.get("molecule_chembl_id")
        if not chembl_id:
            return _record("not_found")
        return _record("ok", chembl_id=chembl_id, pref_name=mol.get("pref_name"))
    return _record("error", error=last_err)


def _load_json(path: str, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def _atomic_dump(path: str, doc, compact: bool = False) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        if compact:
            json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        else:
            json.dump(doc, fh, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, path)


def _write_cache(cache: dict) -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _atomic_dump(CACHE_PATH, cache)


def _build_output(compounds: dict, eligible: dict, total: int, cache: dict) -> dict:
    mapping = {}
    for name in sorted(eligible):
        rec = cache.get(eligible[name]) or {}
        if rec.get("status") == "ok" and rec.get("chembl_id"):
            mapping[name] = {
                "chembl_id": rec["chembl_id"],
                "pref_name": rec.get("pref_name"),
            }
    statuses = {"ok": 0, "not_found": 0, "error": 0, "pending": 0}
    for key in set(eligible.values()):
        st = (cache.get(key) or {}).get("status")
        statuses[st if st in statuses else "pending"] += 1
    return {
        "generated": _now(),
        "source": "data/site/compound_chem.json (PubChem InChIKey -> ChEMBL REST)",
        "provider": "ChEMBL REST",
        "total": total,
        "matched": len(mapping),
        "candidates": len(eligible),
        "unique_inchikeys": len(set(eligible.values())),
        "status_counts": statuses,
        "map": mapping,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=0, help="only the first N compounds (debug)")
    ap.add_argument("--workers", type=int, default=3, help="parallel worker threads (default 3)")
    args = ap.parse_args()

    doc = _load_json(IN_PATH, {})
    compounds = doc.get("compounds") or {}
    if not compounds:
        print(f"no compounds in {IN_PATH}", file=sys.stderr)
        return 1
    total = int(doc.get("total") or len(compounds))

    eligible = {
        name: rec["inchikey"]
        for name, rec in compounds.items()
        if rec.get("status") == "ok" and rec.get("inchikey")
    }
    print(
        f"compounds={len(compounds)} total={total} candidates={len(eligible)} "
        f"unique_inchikeys={len(set(eligible.values()))}",
        flush=True,
    )

    cache = _load_json(CACHE_PATH, {})
    if not isinstance(cache, dict):
        cache = {}

    names = sorted(eligible)
    if args.limit:
        names = names[: args.limit]
    keys = sorted({eligible[n] for n in names})
    pending = [
        k for k in keys if (cache.get(k) or {}).get("status") not in ("ok", "not_found")
    ]
    print(
        f"scope={len(names)} keys={len(keys)} cached="
        f"{len(keys) - len(pending)} pending={len(pending)}",
        flush=True,
    )

    os.makedirs(OUT_DIR, exist_ok=True)
    done = 0
    if pending:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = {pool.submit(_query, key): key for key in pending}
            for fut in as_completed(futures):
                key = futures[fut]
                try:
                    cache[key] = fut.result()
                except Exception as exc:  # never lose the run to one key
                    cache[key] = _record("error", error=str(exc))
                done += 1
                if done % CACHE_EVERY == 0:
                    _write_cache(cache)
                    hits = sum(
                        1
                        for n in names
                        if (cache.get(eligible[n]) or {}).get("status") == "ok"
                    )
                    print(
                        f"[{done}/{len(pending)}] scope_matched={hits} "
                        f"last={key} -> {(cache[key] or {}).get('status')}",
                        flush=True,
                    )
    _write_cache(cache)

    out = _build_output(compounds, eligible, total, cache)
    _atomic_dump(PUB_PATH, out, compact=True)
    _atomic_dump(OUT_PATH, out)

    for name in list(out["map"])[:10]:
        rec = out["map"][name]
        print(f"  sample: {name} -> {rec['chembl_id']} ({rec['pref_name']})", flush=True)
    print(
        f"done: matched/total={out['matched']}/{out['total']} "
        f"candidates={out['candidates']} unique_inchikeys={out['unique_inchikeys']} "
        f"status={out['status_counts']}",
        flush=True,
    )
    print(f"wrote {PUB_PATH}", flush=True)
    print(f"wrote {OUT_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
