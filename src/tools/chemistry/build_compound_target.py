# -*- coding: utf-8 -*-
"""Build the compound -> target relation layer from ChEMBL (PVDB-C <-> PVDB-T).

Inputs (read-only)
    data/site/compound_index.json   1,670 compounds; 267 rows carry a chembl_id
    data/site/target_index.json     53,239 PVDB-T targets (4,810 with UniProt)

Cache (resumable, atomic)
    src/tools/chemistry/data/chembl_activities.json
        {chembl_id: {activities: [13 pruned fields], fetched_at, status,
                     total_count, error}}
    src/tools/chemistry/data/chembl_target_details.json
        {target_chembl_id: {organism, pref_name, accessions, components,
                            fetched_at, status, error}}

Outputs
    data/site/compound_target.json                 published, compact
    src/tools/chemistry/data/compound_target.json         full document, indent=1
    src/tools/chemistry/data/compound_target_review.tsv   first 200 relations

Tier rule (the guard against mis-attachment)
    virus_target   : target_organism contains "virus" or "viroid" (casefold).
                     These are the relations that get exported.
    other_organism : every other target (human, fungal, bacterial, empty).
                     Counted only -- no detail rows leave this script, so the
                     file never turns into a human-pharmacology target list.

PVDB-T join
    ChEMBL component accession -> lower() -> exact match on target_index
    uniprot (lower()).  No fuzzy matching, no length/species guessing: an
    unmatched accession stays pvdb_target_id == null and is counted with its
    reason.

Activity cleaning
    * standard_value must parse as a number, otherwise the row is dropped
      (counted as dropped_non_numeric).
    * standard_type is normalised to IC50 / EC50 / Ki / AC50 / ED50 /
      Inhibition; anything else is kept as the original string.
    * one relation per (chembl_id, target_chembl_id, assay_chembl_id,
      standard_type).  standard_value / pchembl_value are medians over the
      modal unit, n_measurements records how many numeric rows fed the row.

Usage
    python src/tools/chemistry/build_compound_target.py [--limit N] [--refresh]

Design notes
    * ChEMBL allows a few requests/second: a shared token bucket keeps the run
      at <= 4 req/s.  Network errors / 429 / 5xx are retried 3 times with
      exponential backoff.
    * The activity cache is flushed atomically every 10 molecules, so an
      interrupted run resumes without repeating finished molecules.
    * If more than 50 molecules fail to fetch, the script stops with an
      explanation instead of publishing a hollow table.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
COMPOUND_INDEX = os.path.join(ROOT, "data", "site", "compound_index.json")
TARGET_INDEX = os.path.join(ROOT, "data", "site", "target_index.json")

OUT_DIR = os.path.join(ROOT, "src/tools/chemistry", "data")
ACT_CACHE = os.path.join(OUT_DIR, "chembl_activities.json")
TGT_CACHE = os.path.join(OUT_DIR, "chembl_target_details.json")
PUB_PATH = os.path.join(ROOT, "data", "site", "compound_target.json")
MOD_PATH = os.path.join(OUT_DIR, "compound_target.json")
REVIEW_TSV = os.path.join(OUT_DIR, "compound_target_review.tsv")

API = "https://www.ebi.ac.uk/chembl/api/data/"
HEADERS = {
    "User-Agent": "plant-virus-db/1.0 (academic curation; contact: local)",
    "Accept": "application/json",
}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

MAX_RPS = 4.0
MIN_INTERVAL = 1.0 / MAX_RPS
CACHE_EVERY = 10          # molecules between atomic cache flushes
PAGE_SIZE = 1000
TIMEOUT = 45
MAX_ATTEMPTS = 4          # initial call + 3 retries
FAIL_ABORT = 50           # stop if more molecules than this fail

# Fields kept from each ChEMBL activity record (spec list).
ACT_FIELDS = (
    "target_chembl_id",
    "target_organism",
    "target_pref_name",
    "assay_chembl_id",
    "assay_description",
    "activity_type",
    "standard_type",
    "standard_value",
    "standard_units",
    "pchembl_value",
    "activity_comment",
    "document_chembl_id",
    "record_id",
)

STANDARD_TYPES = {
    "ic50": "IC50",
    "ec50": "EC50",
    "ki": "Ki",
    "ac50": "AC50",
    "ed50": "ED50",
    "inhibition": "Inhibition",
}


class RateLimiter:
    """Token-bucket style pacer; also safe if a caller ever uses threads."""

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


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def atomic_dump(path, obj, compact=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        if compact:
            json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def atomic_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def get_json(url, params):
    """GET with rate limiting and 3 retries. Returns (doc, error)."""
    last = None
    for attempt in range(MAX_ATTEMPTS):
        _LIMITER.wait()
        try:
            r = SESSION.get(url, params=params, timeout=TIMEOUT)
            if r.status_code == 200:
                return r.json(), None
            if r.status_code == 404:
                return None, "404"
            last = f"HTTP {r.status_code}"
        except (requests.RequestException, ValueError) as exc:
            last = f"{type(exc).__name__}: {exc}"
        if attempt < MAX_ATTEMPTS - 1:
            time.sleep(2 ** attempt)
    return None, last


def fetch_activities_entry(chembl_id):
    """Fetch every activity page for one molecule; returns a cache entry."""
    rows = []
    offset = 0
    total = None
    while True:
        doc, err = get_json(
            API + "activity.json",
            {"molecule_chembl_id": chembl_id, "limit": PAGE_SIZE, "offset": offset},
        )
        if doc is None:
            return {
                "activities": rows,
                "fetched_at": now_iso(),
                "status": "error",
                "error": err,
                "total_count": None,
            }
        acts = doc.get("activities") or []
        meta = doc.get("page_meta") or {}
        if total is None:
            total = meta.get("total_count", len(acts))
        rows.extend({k: a.get(k) for k in ACT_FIELDS} for a in acts)
        offset += PAGE_SIZE
        if not acts or len(acts) < PAGE_SIZE:
            break
        if total is not None and offset >= total:
            break
    return {
        "activities": rows,
        "fetched_at": now_iso(),
        "status": "ok",
        "error": None,
        "total_count": total or len(rows),
    }


def fetch_target(target_chembl_id):
    """Fetch organism / pref_name / component accessions for one target."""
    doc, err = get_json(
        API + "target.json", {"target_chembl_id": target_chembl_id}
    )
    if doc is None:
        return None, err
    targets = doc.get("targets") or []
    if not targets:
        return None, "404"
    t = targets[0]
    accessions = []
    components = []
    for comp in t.get("target_components") or []:
        acc = (comp.get("accession") or "").strip()
        if acc:
            accessions.append(acc)
        components.append(
            {
                "component_id": comp.get("component_id"),
                "accession": acc or None,
                "description": (comp.get("component_description") or "")[:200],
            }
        )
    return {
        "organism": t.get("organism"),
        "pref_name": t.get("pref_name"),
        "tax_id": t.get("tax_id"),
        "accessions": accessions,
        "components": components,
        "fetched_at": now_iso(),
        "status": "ok",
    }, None


def to_float(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def norm_type(value):
    if not value:
        return None
    key = value.strip().lower()
    return STANDARD_TYPES.get(key, value.strip())


def is_virus(organism):
    org = (organism or "").casefold()
    return ("virus" in org) or ("viroid" in org)


def base_name(name):
    """Strip trailing parentheticals and normalise for species-name comparison."""
    s = name or ""
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"\s*\([^()]*\)\s*$", "", s)
    return re.sub(r"\s+", " ", s).strip().casefold()


def median_or_none(values):
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    return round(float(statistics.median(vals)), 6)


def build_relations(chembl_id, compound, activities):
    """Clean + dedupe the activity rows of one molecule into relations."""
    groups = {}
    other_keys = set()
    raw_rows = 0
    clean_rows = 0
    dropped = 0
    empty_org = 0
    other_rows = 0

    for row in activities:
        raw_rows += 1
        tid = row.get("target_chembl_id")
        if not tid:
            dropped += 1
            continue
        value = to_float(row.get("standard_value"))
        if value is None:
            dropped += 1
            continue
        clean_rows += 1
        organism = row.get("target_organism")
        if not (organism or "").strip():
            empty_org += 1
        if not is_virus(organism):
            other_rows += 1
            other_keys.add(
                (tid, row.get("assay_chembl_id") or "",
                 norm_type(row.get("standard_type")) or "")
            )
            continue
        stype = norm_type(row.get("standard_type"))
        key = (tid, row.get("assay_chembl_id") or "", stype or "")
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "target_chembl_id": tid,
                "target_organism": organism,
                "target_pref_name": row.get("target_pref_name"),
                "assay_chembl_id": row.get("assay_chembl_id"),
                "assay_description": (row.get("assay_description") or "")[:300],
                "document_chembl_id": row.get("document_chembl_id"),
                "standard_type": stype,
                "values": [],          # [(value, unit)]
                "pchembl": [],
            }
        g["values"].append((value, row.get("standard_units")))
        p = to_float(row.get("pchembl_value"))
        if p is not None:
            g["pchembl"].append(p)
        if not g["target_pref_name"] and row.get("target_pref_name"):
            g["target_pref_name"] = row["target_pref_name"]
        if not g["assay_description"] and row.get("assay_description"):
            g["assay_description"] = row["assay_description"][:300]
        if not g["document_chembl_id"] and row.get("document_chembl_id"):
            g["document_chembl_id"] = row["document_chembl_id"]

    relations = []
    for g in groups.values():
        unit = None
        unit_counts = {}
        for _, u in g["values"]:
            if u:
                unit_counts[u] = unit_counts.get(u, 0) + 1
        if unit_counts:
            unit = max(unit_counts.items(), key=lambda kv: (kv[1], kv[0]))[0]
        # Median over rows in the modal unit only (values are not unit-free).
        vals = [v for v, u in g["values"] if unit is None or u == unit]
        if not vals:
            vals = [v for v, _ in g["values"]]
        relations.append(
            {
                "chembl_id": chembl_id,
                "compound_id": compound["compound_id"],
                "compound_name": compound["name"],
                "target_chembl_id": g["target_chembl_id"],
                "target_pref_name": g["target_pref_name"],
                "target_organism": g["target_organism"],
                "standard_type": g["standard_type"],
                "standard_value": round(float(statistics.median(vals)), 6),
                "standard_units": unit,
                "pchembl_value": median_or_none(g["pchembl"]),
                "n_measurements": len(vals),
                "assay_chembl_id": g["assay_chembl_id"],
                "assay_description": g["assay_description"],
                "document_chembl_id": g["document_chembl_id"],
            }
        )
    return relations, {
        "raw": raw_rows,
        "clean": clean_rows,
        "dropped": dropped,
        "empty_org": empty_org,
        "other_rows": other_rows,
        "other_relations": len(other_keys),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="debug: only N molecules")
    ap.add_argument("--refresh", action="store_true", help="ignore the activity cache")
    ap.add_argument("--workers", type=int, default=8,
                    help="parallel requests (the 4 req/s bucket still applies)")
    args = ap.parse_args()

    compound_doc = load_json(COMPOUND_INDEX)
    target_doc = load_json(TARGET_INDEX)
    if not compound_doc or not target_doc:
        sys.exit("missing input: compound_index.json / target_index.json")

    compounds = compound_doc["compounds"]
    # chembl_id -> representative compound row (lowest compound_id wins)
    by_chembl = {}
    duplicate_ids = 0
    for row in sorted(compounds, key=lambda r: r["compound_id"]):
        cid = (row.get("chembl_id") or "").strip()
        if not cid:
            continue
        if cid in by_chembl:
            duplicate_ids += 1
            continue
        by_chembl[cid] = row

    chembl_ids = sorted(by_chembl)
    if args.limit:
        chembl_ids = chembl_ids[: args.limit]

    # PVDB-T lookup by lower-cased UniProt accession
    pvdb_by_acc = {}
    pvdb_virus_names = set()
    for t in target_doc["targets"]:
        acc = (t.get("uniprot") or "").strip().lower()
        if acc and acc not in pvdb_by_acc:
            pvdb_by_acc[acc] = t
        name = base_name(t.get("virus"))
        if name:
            pvdb_virus_names.add(name)

    cache = {} if args.refresh else (load_json(ACT_CACHE, {}) or {})
    tgt_cache = load_json(TGT_CACHE, {}) or {}

    print(f"[1/4] activities: {len(chembl_ids)} unique ChEMBL ids "
          f"({len(compounds)} PVDB-C rows with {len(by_chembl) + duplicate_ids} "
          f"chembl_id values, {duplicate_ids} duplicate rows)", flush=True)

    pending = [
        cid for cid in chembl_ids
        if not (cache.get(cid) or {}).get("status") == "ok"
    ]
    print(f"  cached: {len(chembl_ids) - len(pending)}, to fetch: {len(pending)}",
          flush=True)

    done_since_flush = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(fetch_activities_entry, cid): cid for cid in pending}
        for i, fut in enumerate(as_completed(futures), 1):
            cid = futures[fut]
            try:
                cache[cid] = fut.result()
            except Exception as exc:              # never lose the run on one bug
                cache[cid] = {
                    "activities": [],
                    "fetched_at": now_iso(),
                    "status": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                    "total_count": None,
                }
            done_since_flush += 1
            if done_since_flush >= CACHE_EVERY:
                atomic_dump(ACT_CACHE, cache, compact=True)
                done_since_flush = 0
                print(f"  ... {i}/{len(pending)} fetched "
                      f"({len(cache)} cached total)", flush=True)
    atomic_dump(ACT_CACHE, cache, compact=True)

    failed_molecules = [
        cid for cid in chembl_ids
        if cache.get(cid, {}).get("status") != "ok"
    ]
    if len(failed_molecules) > FAIL_ABORT:
        print(f"\nABORT: {len(failed_molecules)} of {len(chembl_ids)} molecules "
              f"failed to fetch (threshold {FAIL_ABORT}).")
        for cid in failed_molecules[:20]:
            print(f"  {cid}: {cache.get(cid, {}).get('error')}")
        print("Cache kept at", ACT_CACHE, "-- rerun to retry the failures.")
        sys.exit(2)

    # ---- clean + tier ------------------------------------------------
    print("[2/4] cleaning activities and tiering targets", flush=True)
    all_relations = []
    totals = {"raw": 0, "clean": 0, "dropped": 0, "empty_org": 0,
              "other_rows": 0, "other_relations": 0}
    molecules_with_activities = 0
    molecules_missing = 0
    for cid in chembl_ids:
        entry = cache.get(cid) or {}
        activities = entry.get("activities") or []
        if not activities:
            molecules_missing += 1
        else:
            molecules_with_activities += 1
        rels, counts = build_relations(cid, by_chembl[cid], activities)
        all_relations.extend(rels)
        for k in totals:
            totals[k] += counts[k]

    virus_relations = [r for r in all_relations if is_virus(r["target_organism"])]
    virus_target_ids = sorted({r["target_chembl_id"] for r in virus_relations})
    print(f"  raw rows {totals['raw']}, clean {totals['clean']}, "
          f"virus relations {len(virus_relations)}, "
          f"virus targets {len(virus_target_ids)}", flush=True)

    # ---- target details ----------------------------------------------
    print(f"[3/4] target details: {len(virus_target_ids)} virus targets", flush=True)
    target_pending = [
        tid for tid in virus_target_ids
        if not (tgt_cache.get(tid) or {}).get("status") == "ok"
    ]
    print(f"  cached: {len(virus_target_ids) - len(target_pending)}, "
          f"to fetch: {len(target_pending)}", flush=True)

    target_failed = []
    done_since_flush = 0

    def _fetch_target_entry(tid):
        detail, err = fetch_target(tid)
        if detail is None:
            return {
                "organism": None,
                "pref_name": None,
                "accessions": [],
                "components": [],
                "fetched_at": now_iso(),
                "status": "error",
                "error": err,
            }
        return detail

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(_fetch_target_entry, tid): tid
            for tid in target_pending
        }
        for i, fut in enumerate(as_completed(futures), 1):
            tid = futures[fut]
            try:
                tgt_cache[tid] = fut.result()
            except Exception as exc:
                tgt_cache[tid] = {
                    "organism": None,
                    "pref_name": None,
                    "accessions": [],
                    "components": [],
                    "fetched_at": now_iso(),
                    "status": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            if tgt_cache[tid].get("status") != "ok":
                target_failed.append((tid, tgt_cache[tid].get("error")))
            done_since_flush += 1
            if done_since_flush >= 50:
                atomic_dump(TGT_CACHE, tgt_cache, compact=True)
                done_since_flush = 0
                print(f"  ... {i}/{len(target_pending)} targets", flush=True)
    atomic_dump(TGT_CACHE, tgt_cache, compact=True)

    # ---- join to PVDB-T ----------------------------------------------
    print("[4/4] joining PVDB-T by UniProt accession", flush=True)
    unlinked_reasons = {}
    unlinked_organisms = {}
    linked_targets = set()
    seen_targets = set()
    for r in virus_relations:
        tid = r["target_chembl_id"]
        detail = tgt_cache.get(tid) or {}
        accessions = detail.get("accessions") or []
        r["accessions"] = accessions
        r["uniprot"] = accessions[0] if accessions else None

        pvdb = None
        if r["uniprot"]:
            pvdb = pvdb_by_acc.get(r["uniprot"].lower())
        if pvdb:
            r["pvdb_target_id"] = pvdb["target_id"]
            r["entry_name"] = pvdb.get("entry_name")
            r["protein_kind"] = pvdb.get("protein_kind")
            r["structure_sources"] = pvdb.get("structure_sources") or []
            r["pdb_ids"] = pvdb.get("pdb_ids") or []
            linked_targets.add(tid)
        else:
            r["pvdb_target_id"] = None
            r["entry_name"] = None
            r["protein_kind"] = None
            r["structure_sources"] = []
            r["pdb_ids"] = []
            if tid not in seen_targets:
                if detail.get("status") != "ok":
                    reason = "target_fetch_failed"
                elif not (detail.get("components") or []):
                    reason = "organism_level_target"
                elif not r["uniprot"]:
                    reason = "component_without_accession"
                else:
                    reason = "accession_not_in_pvdb"
                unlinked_reasons[reason] = unlinked_reasons.get(reason, 0) + 1
                org = (r["target_organism"] or "").strip() or "(unknown)"
                unlinked_organisms[org] = unlinked_organisms.get(org, 0) + 1
        seen_targets.add(tid)

    # Plant-virus subset of the exported virus layer: a relation counts as
    # plant-virus when its ChEMBL target_organism matches a PVDB-T virus species
    # name exactly after stripping parentheticals.  This is a *label*, not a
    # PVDB-T link -- the flag never changes pvdb_target_id.
    plant_relations = [
        r for r in virus_relations
        if base_name(r["target_organism"]) in pvdb_virus_names
    ]
    plant_targets = {r["target_chembl_id"] for r in plant_relations}
    plant_org_counts = {}
    for r in plant_relations:
        org = (r["target_organism"] or "").strip() or "(unknown)"
        plant_org_counts[org] = plant_org_counts.get(org, 0) + 1

    # ---- order + stats -----------------------------------------------
    virus_relations.sort(
        key=lambda r: (
            0 if base_name(r["target_organism"]) in pvdb_virus_names else 1,
            0 if r["pvdb_target_id"] else 1,
            -(r["pchembl_value"] if r["pchembl_value"] is not None else -99.0),
            r["chembl_id"],
            r["target_chembl_id"],
            r["assay_chembl_id"] or "",
            r["standard_type"] or "",
        )
    )

    stats = {
        "molecules_queried": len(chembl_ids),
        "molecules_with_activities": molecules_with_activities,
        "molecules_without_activities": molecules_missing,
        "molecules_failed": len(failed_molecules),
        "pvdb_compound_rows": len(compounds),
        "pvdb_rows_with_chembl": len(compounds) - sum(
            1 for r in compounds if not (r.get("chembl_id") or "").strip()
        ),
        "duplicate_chembl_rows": duplicate_ids,
        "activity_rows_raw": totals["raw"],
        "activity_rows_clean": totals["clean"],
        "activity_rows_dropped_non_numeric": totals["dropped"],
        "activity_rows_empty_organism": totals["empty_org"],
        "relations_virus_target": len(virus_relations),
        "unique_targets_virus": len(virus_target_ids),
        "relations_plant_virus_organism": len(plant_relations),
        "unique_targets_plant_virus": len(plant_targets),
        "plant_virus_organisms": dict(
            sorted(plant_org_counts.items(), key=lambda kv: -kv[1])[:20]
        ),
        "targets_linked_pvdb": len(linked_targets),
        "targets_unlinked": len(virus_target_ids) - len(linked_targets),
        "relations_other_organism": totals["other_relations"],
        "activity_rows_other_organism": totals["other_rows"],
        "assays": len({r["assay_chembl_id"] for r in virus_relations if r["assay_chembl_id"]}),
        "documents": len({r["document_chembl_id"] for r in virus_relations if r["document_chembl_id"]}),
        "target_fetch_failed": len(target_failed),
        "unlinked_reasons": dict(sorted(unlinked_reasons.items())),
    }

    relations = []
    for r in virus_relations:
        relations.append(
            {
                "chembl_id": r["chembl_id"],
                "compound_id": r["compound_id"],
                "compound_name": r["compound_name"],
                "target_chembl_id": r["target_chembl_id"],
                "target_pref_name": r["target_pref_name"],
                "target_organism": r["target_organism"],
                "uniprot": r["uniprot"],
                "accessions": r["accessions"],
                "pvdb_target_id": r["pvdb_target_id"],
                "entry_name": r["entry_name"],
                "protein_kind": r["protein_kind"],
                "structure_sources": r["structure_sources"],
                "pdb_ids": r["pdb_ids"],
                "standard_type": r["standard_type"],
                "standard_value": r["standard_value"],
                "standard_units": r["standard_units"],
                "pchembl_value": r["pchembl_value"],
                "n_measurements": r["n_measurements"],
                "assay_description": r["assay_description"],
                "document_chembl_id": r["document_chembl_id"],
            }
        )

    doc = {
        "generated": now_iso(),
        "sources": {
            "activity": "ChEMBL activity API (molecule_chembl_id, limit=1000, offset paged)",
            "target": "ChEMBL target API (target_chembl_id -> target_components accession)",
            "compound": "data/site/compound_index.json",
            "target_index": "data/site/target_index.json",
            "api_base": API,
        },
        "stats": stats,
        "relations": relations,
    }

    atomic_dump(PUB_PATH, doc, compact=True)
    atomic_dump(MOD_PATH, doc)
    write_review(relations[:200])

    # ---- report -------------------------------------------------------
    print("\n=== stats ===")
    for k, v in stats.items():
        if isinstance(v, dict):
            print(f"  {k}: {json.dumps(v, ensure_ascii=False)}")
        else:
            print(f"  {k}: {v}")
    print("\nplant-virus relations by organism (top 12):")
    for org, n in sorted(plant_org_counts.items(), key=lambda kv: -kv[1])[:12]:
        print(f"  {n:4d}  {org}")
    print("\nunlinked targets by organism (top 12):")
    for org, n in sorted(unlinked_organisms.items(), key=lambda kv: -kv[1])[:12]:
        print(f"  {n:4d}  {org}")
    print(f"\nwrote {PUB_PATH}")
    print(f"wrote {MOD_PATH}")
    print(f"wrote {REVIEW_TSV} ({min(200, len(relations))} rows)")
    print(f"\nsample plant-virus relations "
          f"({len(plant_relations)} total, {len(linked_targets)} PVDB-T linked):")
    for r in plant_relations[:5]:
        print(f"  {r['compound_id']} {r['chembl_id']} -> {r['target_chembl_id']} "
              f"{r['target_organism']} | uniprot={r['uniprot']} "
              f"pvdb={r['pvdb_target_id']} | "
              f"{r['standard_type']}={r['standard_value']} {r['standard_units']} "
              f"(pchembl={r['pchembl_value']})")


def write_review(relations):
    cols = [
        "chembl_id",
        "compound_id",
        "compound_name",
        "target_chembl_id",
        "target_pref_name",
        "target_organism",
        "uniprot",
        "pvdb_target_id",
        "entry_name",
        "protein_kind",
        "structure_sources",
        "standard_type",
        "standard_value",
        "standard_units",
        "pchembl_value",
        "n_measurements",
        "document_chembl_id",
        "assay_description",
    ]
    lines = ["\t".join(cols)]
    for r in relations:
        row = []
        for c in cols:
            v = r.get(c)
            if isinstance(v, list):
                v = ",".join(str(x) for x in v)
            row.append("" if v is None else str(v).replace("\t", " ").replace("\n", " "))
        lines.append("\t".join(row))
    atomic_text(REVIEW_TSV, "\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
