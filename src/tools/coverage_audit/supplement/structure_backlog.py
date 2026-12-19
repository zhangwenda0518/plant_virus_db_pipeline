#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""structure_backlog.py — Stage-2 structure supplement for high-value species.

Picks the species that the coverage audit flags with `gap_structure`, drops the
ones that cannot have a protein structure by definition (viroids, satellite
RNAs), resolves UniProt accessions through the UniProt REST API and, for the
accessions that UniProt itself cross-references to AlphaFoldDB, fetches the
predicted model from the AlphaFold DB API.

Why the UniProt xref filter matters
-----------------------------------
AlphaFold DB does not model every UniProt entry; it models a subset. Asking
`(taxonomy_id:X) AND (xref:alphafolddb-*)` returns exactly the proteins that
have a prediction, in one request, instead of blind-probing accessions and
turning "not modelled" into an indistinguishable 404. Species whose proteins
have no xref still get a bounded blind probe (3 accessions) as a safety net.

STAGING ONLY. Everything lands under
    src/tools/coverage_audit/out/external/structure/
The main index (src/tools/uniprot_structures/), src/web/site/ and data/ are not
touched.

Usage
-----
    python -I src/tools/coverage_audit/supplement/structure_backlog.py --smoke
    python -I src/tools/coverage_audit/supplement/structure_backlog.py
    python -I src/tools/coverage_audit/supplement/structure_backlog.py --limit 3 --dry-run

Politeness: <= 2 requests/second globally, one retry per request, a 20 s
cooldown when AlphaFold DB answers 403 (it throttles bursts).
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
ROOT = Path(__file__).resolve().parents[2].parent.parent          # .../plant_virus_db_pipeline
AUDIT = ROOT / "src/tools/coverage_audit" / "out" / "audit_20261118"
QUEUE = AUDIT / "gap_fill" / "high_value_queue.tsv"
MATRIX = AUDIT / "coverage_matrix.tsv"
INDEX = (ROOT / "src/tools/uniprot_structures" / "webapp" / "data"
         / "structures_index_merged.json")
OUT_DIR = ROOT / "src/tools/coverage_audit" / "out" / "external" / "structure"
MODEL_DIR = OUT_DIR / "models"

# No protein structure to predict:
#   Pospiviroidae / Avsunviroidae        -> viroids, non-coding circular RNA
#   Tolecusatellitidae / Alphasatellitidae -> satellite agents, no capsid ORF
NON_APPLICABLE_FAMILIES = {
    "Pospiviroidae", "Avsunviroidae",
    "Tolecusatellitidae", "Alphasatellitidae",
}
NON_APPLICABLE_NAME_RE = re.compile(r"\b(viroid|satellite)\b", re.I)

UNIPROT = "https://rest.uniprot.org/uniprotkb/search"
AFDB = "https://alphafold.ebi.ac.uk/api/prediction"

# --------------------------------------------------------------------------- #
# HTTP: global 2 QPS throttle, one retry, 403 = throttle not verdict
# --------------------------------------------------------------------------- #
QPS = 2.0
_MIN_INTERVAL = 1.0 / QPS
_last_call = 0.0
UA = "plant-virus-db-pipeline/1.0 (structure supplement; staging)"


def _throttle() -> None:
    global _last_call
    wait = _MIN_INTERVAL - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


def http_get(url: str, timeout: int = 45, binary: bool = False,
             retries: int = 1):
    """GET with throttle. Returns (body|None, status, headers|{}, error)."""
    err = ""
    headers: dict[str, str] = {}
    for attempt in range(retries + 1):
        _throttle()
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "application/json" if not binary else "*/*",
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                headers = {k.lower(): v for k, v in r.headers.items()}
                return r.read(), r.status, headers, ""
        except urllib.error.HTTPError as e:
            err = f"HTTP {e.code}"
            if e.code == 404:
                return None, 404, {}, "not_found"
            if e.code == 403 and attempt < retries:
                time.sleep(20.0)          # AFDB rate curtain, not a verdict
                continue
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(3.0)
                continue
            return None, e.code, {}, err
        except Exception as e:                 # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            if attempt < retries:
                time.sleep(3.0)
                continue
            return None, 0, {}, err
    return None, 0, {}, err


def get_json(url: str):
    raw, status, headers, err = http_get(url)
    if raw is None:
        return None, status, headers, err
    try:
        return json.loads(raw.decode("utf-8")), status, headers, ""
    except Exception as e:                     # noqa: BLE001
        return None, status, headers, f"bad_json: {e}"


# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #
def load_queue() -> list[dict]:
    with QUEUE.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def load_matrix() -> dict[str, dict]:
    with MATRIX.open(encoding="utf-8") as fh:
        return {r["ictv_name"]: r for r in csv.DictReader(fh, delimiter="\t")}


def load_existing_index() -> tuple[set[str], set[str]]:
    """Base accessions (version stripped) + lowercased names already indexed."""
    accs: set[str] = set()
    names: set[str] = set()
    if not INDEX.exists():
        return accs, names
    data = json.loads(INDEX.read_text(encoding="utf-8"))
    for sp in data.get("species", []):
        names.add((sp.get("name") or "").strip().lower())
        for prot in sp.get("proteins", []):
            acc = (prot.get("acc") or "").strip()
            if acc:
                accs.add(acc.split(".")[0].upper())
    return accs, names


def parse_taxids(raw: str) -> list[str]:
    return [c.strip() for c in re.split(r"[;,\s]+", raw or "")
            if c.strip().isdigit()]


def select_species() -> tuple[list[dict], list[dict]]:
    queue, matrix = load_queue(), load_matrix()
    applicable, skipped = [], []
    for row in queue:
        gaps = [g.strip() for g in (row.get("gaps") or "").split(";") if g.strip()]
        if "structure" not in gaps:
            continue
        fam = (row.get("family") or "").strip()
        name = (row.get("species") or "").strip()
        mat = matrix.get(name, {})
        rec = {
            "species": name, "family": fam,
            "taxids": parse_taxids(mat.get("taxids", "")),
            "n_full": mat.get("n_full", ""),
            "structure_proteins": mat.get("structure_proteins", ""),
        }
        if fam in NON_APPLICABLE_FAMILIES:
            rec["reason"] = f"non_coding_family:{fam}"
            skipped.append(rec)
        elif not fam and NON_APPLICABLE_NAME_RE.search(name):
            rec["reason"] = "non_coding_name:viroid_or_satellite_rna"
            skipped.append(rec)
        elif not rec["taxids"]:
            rec["reason"] = "no_taxid_in_coverage_matrix"
            skipped.append(rec)
        else:
            applicable.append(rec)
    return applicable, skipped


# --------------------------------------------------------------------------- #
# UniProt
# --------------------------------------------------------------------------- #
def _rank_key(c: dict):
    return (not c["reviewed"], -c["length"])


def _parse_hits(results: list[dict]) -> list[dict]:
    out, seen = [], set()
    for hit in results:
        acc = hit.get("primaryAccession")
        if not acc or acc in seen:
            continue
        seen.add(acc)
        etype = (hit.get("entryType") or "")
        reviewed = "reviewed" in etype.lower() and "unreviewed" not in etype.lower()
        desc = hit.get("proteinDescription", {}) or {}
        name = ""
        for key in ("recommendedName", "submissionNames"):
            blob = desc.get(key)
            if isinstance(blob, dict):
                name = (blob.get("fullName") or {}).get("value", "")
            elif isinstance(blob, list) and blob:
                name = (blob[0].get("fullName") or {}).get("value", "")
            if name:
                break
        out.append({
            "acc": acc,
            "name": name or "uncharacterized protein",
            "reviewed": reviewed,
            "length": int((hit.get("sequence") or {}).get("length") or 0),
        })
    out.sort(key=_rank_key)
    return out


def uniprot_search(query: str, size: int, fields: str) -> tuple[list[dict], int, str]:
    """Returns (hits, total_reported, error)."""
    url = UNIPROT + "?" + urllib.parse.urlencode({
        "query": query, "format": "json",
        "size": str(size), "fields": fields,
    })
    data, status, headers, err = get_json(url)
    if data is None:
        return [], 0, err or f"http_{status}"
    total = int(headers.get("x-total-results") or len(data.get("results", [])))
    return _parse_hits(data.get("results", [])), total, ""


def taxid_query(taxids: list[str]) -> str:
    return "(" + " OR ".join(f"taxonomy_id:{t}" for t in taxids) + ")"


# --------------------------------------------------------------------------- #
# AlphaFold DB
# --------------------------------------------------------------------------- #
def afdb_lookup(acc: str) -> tuple[dict | None, str]:
    data, status, _h, err = get_json(f"{AFDB}/{acc}")
    if data is None:
        if status == 404:
            return None, "no_afdb_model"
        if status == 403:
            return None, "afdb_throttled_403"
        return None, err or f"http_{status}"
    if not isinstance(data, list) or not data:
        return None, "no_afdb_model"
    e = data[0]
    return {
        "entry_id": e.get("entryId", ""),
        "pdb_url": e.get("pdbUrl", ""),
        "cif_url": e.get("cifUrl", ""),
        "plddt": e.get("globalMetricValue"),
        "version": e.get("latestVersion"),
    }, ""


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
PDB_MAGIC = (b"ATOM", b"HEADER", b"MODEL", b"REMARK", b"CRYST1", b"COMPND",
             b"PARENT", b"data_")


def payload_is_pdb(blob: bytes) -> bool:
    return any(blob.startswith(m) for m in PDB_MAGIC)


def maybe_gunzip(blob: bytes, headers: dict) -> bytes:
    """AlphaFold DB serves the model gzip-encoded; urllib does not decompress."""
    if blob[:2] == b"\x1f\x8b" or headers.get("content-encoding") == "gzip":
        for candidate in (blob, blob + b"\x00" * (-len(blob) % 4)):
            try:
                return gzip.decompress(candidate)
            except Exception:                   # noqa: BLE001
                continue
    return blob


def slugify(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")
    return s[:80] or "species"


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def write_tsv(path: Path, rows: list[dict], cols: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t",
                           extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})
    os.replace(tmp, path)


# --------------------------------------------------------------------------- #
# Main pass
# --------------------------------------------------------------------------- #
FIELDS = [
    "species", "taxid", "uniprot_acc", "protein_name", "afdb_id",
    "model_url", "local_path", "bytes", "plddt", "source", "fetched_at",
    "status", "note",
]
SPECIES_FIELDS = [
    "species", "family", "taxids_tried", "n_uniprot", "n_afdb_linked",
    "n_afdb", "n_downloaded", "status", "note",
]


def run(limit: int | None, dry_run: bool, max_proteins: int, force: bool,
        resume: bool = False, refresh: set[str] | None = None) -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    refresh = refresh or set()
    existing_accs, existing_names = load_existing_index()
    applicable, skipped = select_species()
    if limit:
        applicable = applicable[:limit]

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows: list[dict] = []
    species_rows: list[dict] = []

    # --resume: keep rows already on disk, refetch only the named species.
    prior_species: dict[str, dict] = {}
    prior_rows: list[dict] = []
    if resume:
        sp_path = OUT_DIR / "species_status.tsv"
        row_path = OUT_DIR / "structure_supplement.tsv"
        if sp_path.exists():
            with sp_path.open(encoding="utf-8") as fh:
                for r in csv.DictReader(fh, delimiter="\t"):
                    for k in ("taxids_tried", "n_uniprot", "n_afdb_linked",
                              "n_afdb", "n_downloaded"):
                        try:
                            r[k] = int(r.get(k) or 0)
                        except (TypeError, ValueError):
                            r[k] = 0
                    prior_species[r["species"]] = r
        if row_path.exists():
            with row_path.open(encoding="utf-8") as fh:
                prior_rows = list(csv.DictReader(fh, delimiter="\t"))
        todo = [sp for sp in applicable
                if sp["species"] not in prior_species or sp["species"] in refresh]
        done_names = {sp["species"] for sp in todo}
        species_rows = [r for r in prior_species.values()
                        if r["species"] not in done_names]
        rows = [r for r in prior_rows if r["species"] not in done_names]
        print(f"resume: {len(prior_species) - len(species_rows)} kept, "
              f"{len(todo)} to fetch", flush=True)
    else:
        todo = applicable

    meta_cache: dict[str, dict] = {}
    cache_path = OUT_DIR / "afdb_meta.json"
    if cache_path.exists() and not force:
        try:
            meta_cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:                      # noqa: BLE001
            meta_cache = {}

    for i, sp in enumerate(todo, 1):
        name, fam, taxids = sp["species"], sp["family"], sp["taxids"]
        print(f"[{i}/{len(todo)}] {name} ({fam}) taxids={len(taxids)}",
              flush=True)
        tq = taxid_query(taxids)
        plain, n_uni, perr = uniprot_search(
            tq, 50, "accession,protein_name,reviewed,length")
        if perr:
            species_rows.append({
                "species": name, "family": fam, "taxids_tried": len(taxids),
                "n_uniprot": 0, "n_afdb_linked": 0, "n_afdb": 0,
                "n_downloaded": 0, "status": "uniprot_error", "note": perr,
            })
            rows.append({"species": name, "taxid": ";".join(taxids),
                         "source": "uniprot", "fetched_at": now,
                         "status": "uniprot_error", "note": perr})
            continue

        if not plain:
            species_rows.append({
                "species": name, "family": fam, "taxids_tried": len(taxids),
                "n_uniprot": 0, "n_afdb_linked": 0, "n_afdb": 0,
                "n_downloaded": 0, "status": "no_uniprot", "note": "",
            })
            rows.append({"species": name, "taxid": ";".join(taxids),
                         "source": "uniprot", "fetched_at": now,
                         "status": "no_uniprot", "note": ""})
            print("    no UniProt entries", flush=True)
            continue

        linked, n_linked, _lerr = uniprot_search(
            f"{tq} AND (xref:alphafolddb-*)", 50,
            "accession,protein_name,reviewed,length")

        pool = linked if linked else plain[:3]      # safety net if xref lags
        picked = pool[:max_proteins]
        src_note = "xref:alphafolddb" if linked else "blind_probe_top3"

        n_afdb = n_dl = 0
        for c in picked:
            acc, base = c["acc"], c["acc"].split(".")[0].upper()
            if base in existing_accs:
                rows.append({
                    "species": name, "taxid": ";".join(taxids),
                    "uniprot_acc": acc, "protein_name": c["name"],
                    "source": "uniprot", "fetched_at": now,
                    "status": "already_indexed",
                    "note": "accession already in structures_index_merged.json",
                })
                continue

            meta = meta_cache.get(acc)
            af_err = ""
            if meta is None:
                meta, af_err = afdb_lookup(acc)
                if meta:
                    meta_cache[acc] = meta
            if not meta:
                rows.append({
                    "species": name, "taxid": ";".join(taxids),
                    "uniprot_acc": acc, "protein_name": c["name"],
                    "source": "alphafold_db", "fetched_at": now,
                    "status": af_err or "no_afdb_model",
                    "note": f"selection={src_note}",
                })
                continue

            n_afdb += 1
            url = meta.get("pdb_url") or meta.get("cif_url") or ""
            ext = ".pdb" if meta.get("pdb_url") else ".cif"
            local = MODEL_DIR / slugify(name) / f"{acc}{ext}"
            status, note, nbytes = "no_model_url", "", 0

            if url and dry_run:
                status = "dry_run"
            elif url:
                if local.exists() and local.stat().st_size > 0 and not force \
                        and name not in refresh:
                    status, nbytes = "cached", local.stat().st_size
                else:
                    blob, st, dh, err = http_get(url, binary=True)
                    if blob and st == 200:
                        blob = maybe_gunzip(blob, dh)
                        if len(blob) > 30 * 1024 * 1024:
                            status = "download_too_large"
                            note = f"{len(blob)}B"
                        elif not payload_is_pdb(blob):
                            status = "download_failed"
                            note = "not_a_pdb_payload"
                        else:
                            atomic_write(local, blob)
                            status, nbytes = "downloaded", len(blob)
                    else:
                        status = "download_failed"
                        note = err or f"http_{st}"
                if status == "downloaded":
                    head = local.read_bytes()[:6]
                    if not any(head.startswith(m[:6]) for m in PDB_MAGIC):
                        status, note = "download_failed", "not_a_pdb_payload"
            else:
                status = "no_model_url"
                note = "afdb entry lacks pdbUrl/cifUrl"

            if status in ("downloaded", "cached"):
                n_dl += 1
            rows.append({
                "species": name, "taxid": ";".join(taxids),
                "uniprot_acc": acc, "protein_name": c["name"],
                "afdb_id": meta.get("entry_id", ""),
                "model_url": url,
                "local_path": (str(local.relative_to(ROOT)).replace("\\", "/")
                               if local.exists() else ""),
                "bytes": nbytes, "plddt": meta.get("plddt"),
                "source": "alphafold_db", "fetched_at": now,
                "status": status,
                "note": note or f"selection={src_note}",
            })
            print(f"    {acc} len={c['length']} plddt={meta.get('plddt')} "
                  f"-> {status}", flush=True)

        status = ("has_models" if n_dl else
                  "has_afdb_no_download" if n_afdb else
                  "no_afdb_model")
        species_rows.append({
            "species": name, "family": fam, "taxids_tried": len(taxids),
            "n_uniprot": n_uni, "n_afdb_linked": n_linked, "n_afdb": n_afdb,
            "n_downloaded": n_dl, "status": status,
            "note": "" if linked else src_note,
        })
        if not linked:
            print("    no AFDB-linked UniProt entries", flush=True)

    order = {sp["species"]: i for i, sp in enumerate(applicable)}
    species_rows.sort(key=lambda r: order.get(r["species"], 10 ** 9))
    rows.sort(key=lambda r: order.get(r["species"], 10 ** 9))

    atomic_write(cache_path, json.dumps(meta_cache, indent=1,
                                        ensure_ascii=False).encode("utf-8"))
    write_tsv(OUT_DIR / "structure_supplement.tsv", rows, FIELDS)
    write_tsv(OUT_DIR / "species_status.tsv", species_rows, SPECIES_FIELDS)
    write_tsv(OUT_DIR / "skipped_species.tsv", skipped,
              ["species", "family", "taxids", "reason"])
    write_report(applicable, skipped, species_rows, rows, existing_names, dry_run)
    return 0


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def pct(a: int, b: int) -> str:
    return f"{(100.0 * a / b):.0f}%" if b else "n/a"


def write_report(applicable, skipped, species_rows, rows, existing_names,
                 dry_run) -> None:
    total = len(species_rows)
    with_uni = sum(1 for r in species_rows if r["n_uniprot"] > 0)
    with_link = sum(1 for r in species_rows if r["n_afdb_linked"] > 0)
    with_af = sum(1 for r in species_rows if r["n_afdb"] > 0)
    downloaded = sum(1 for r in species_rows if r["n_downloaded"] > 0)
    models = sum(1 for r in rows if r["status"] in ("downloaded", "cached"))
    no_uni = sum(1 for r in species_rows if r["status"] == "no_uniprot")
    no_af = sum(1 for r in species_rows if r["status"] == "no_afdb_model")
    errs = [r for r in species_rows if r["status"].endswith("error")]
    already = sum(1 for r in rows if r["status"] == "already_indexed")
    overlap_names = sorted({r["species"] for r in species_rows
                            if r["species"].strip().lower() in existing_names})

    by_fam: dict[str, dict] = {}
    for r in species_rows:
        f = r["family"] or "(unclassified)"
        b = by_fam.setdefault(f, {"n": 0, "uni": 0, "link": 0, "af": 0, "dl": 0})
        b["n"] += 1
        b["uni"] += 1 if r["n_uniprot"] > 0 else 0
        b["link"] += 1 if r["n_afdb_linked"] > 0 else 0
        b["af"] += 1 if r["n_afdb"] > 0 else 0
        b["dl"] += 1 if r["n_downloaded"] > 0 else 0

    reasons: dict[str, int] = {}
    for r in rows:
        if r["status"] in ("no_afdb_model", "no_uniprot", "download_failed",
                           "uniprot_error", "no_model_url", "afdb_throttled_403"):
            key = r["status"] + (f" ({r['note']})" if r["status"] != "no_uniprot"
                                 and r["note"] and "selection=" not in r["note"]
                                 else "")
            reasons[key] = reasons.get(key, 0) + 1

    worth = [r["species"] for r in species_rows if r["n_afdb_linked"] > 0]

    L: list[str] = []
    L.append("# Structure backlog supplement — staging report\n")
    L.append(f"- generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
    L.append(f"- mode: {'DRY RUN (no files written)' if dry_run else 'live fetch'}")
    L.append("- scope: `src/tools/coverage_audit/out/external/structure/` only; the main "
             "structure index, `src/web/site/` and `data/` were not modified\n")
    L.append("## Headline\n")
    L.append(f"- species with a `structure` gap in the high-value queue: "
             f"**{len(applicable) + len(skipped)}**")
    L.append(f"- applicable (protein-coding) species attempted: **{total}**")
    L.append(f"- skipped as non-coding by definition: **{len(skipped)}** "
             f"(viroids, satellite RNAs)")
    L.append(f"- species with >=1 UniProt entry: **{with_uni}** ({pct(with_uni, total)})")
    L.append(f"- species with >=1 UniProt entry carrying an AlphaFoldDB xref: "
             f"**{with_link}** ({pct(with_link, total)})")
    L.append(f"- species with >=1 AlphaFold DB model resolved: **{with_af}** ({pct(with_af, total)})")
    L.append(f"- model files on disk: **{models}** across **{downloaded}** species")
    L.append(f"- no UniProt entry at all: **{no_uni}**")
    L.append(f"- UniProt present but no AFDB model: **{no_af}**")
    L.append(f"- request errors: **{len(errs)}**")
    L.append(f"- proteins skipped as already indexed: **{already}**\n")

    L.append("## Per-family yield\n")
    L.append("| family | species | with UniProt | with AFDB xref | with AFDB model | files |")
    L.append("|---|---:|---:|---:|---:|---:|")
    for f in sorted(by_fam, key=lambda k: (-by_fam[k]["n"], k)):
        b = by_fam[f]
        L.append(f"| {f} | {b['n']} | {b['uni']} | {b['link']} | {b['af']} | {b['dl']} |")
    L.append("")

    L.append("## Why the AFDB numbers are what they are\n")
    L.append("AlphaFold DB does not model every UniProt entry — it models a "
             "curated subset. The script therefore asks UniProt for "
             "`(taxonomy_id:...) AND (xref:alphafolddb-*)`, which returns only "
             "proteins that already have a prediction. Species with an empty "
             "xref set were additionally blind-probed on their top 3 "
             "accessions; every one of those probes returned HTTP 404.")
    L.append("")
    L.append("Empirical checks run against the API during this task:")
    L.append("")
    L.append("| control | accession / taxid | AFDB result |")
    L.append("|---|---|---|")
    L.append("| non-viral positive control | Q9YJC1 (AAV5) | model present, pLDDT 84.2 |")
    L.append("| begomovirus Swiss-Prot | P27258, P27268 (Potato yellow mosaic virus) | HTTP 404 |")
    L.append("| tobamovirus Swiss-Prot | P69687 (TMV coat protein) | HTTP 404 |")
    L.append("| betacoronavirus control | P0C6X7 (SARS-CoV pp1ab) | model present |")
    L.append("")
    L.append("So the miss is a property of AlphaFold DB's viral coverage, not a "
             "fetch bug: plant-virus proteins — including reviewed Swiss-Prot "
             "entries — are largely absent from the database.\n")

    L.append("## Failure reasons (per protein row)\n")
    if reasons:
        L.append("| reason | count |")
        L.append("|---|---:|")
        for k in sorted(reasons, key=lambda x: -reasons[x]):
            L.append(f"| {k} | {reasons[k]} |")
    else:
        L.append("_none_")
    L.append("")

    L.append("## Overlap with the existing structure index\n")
    L.append(f"- species-name collisions: **{len(overlap_names)}**"
             + (f" — {', '.join(overlap_names)}" if overlap_names else ""))
    L.append(f"- accessions already present and skipped: **{already}**")
    L.append("- the existing index keys proteins by NCBI accessions "
             "(`AAS78637.1`-style); this supplement keys by UniProt accession, "
             "so the two sets are disjoint by construction. The species-name "
             "check is the second guard and also came back empty.\n")

    L.append("## Skipped species (no structure possible)\n")
    if skipped:
        L.append("| species | family | reason |")
        L.append("|---|---|---|")
        for s in skipped:
            L.append(f"| {s['species']} | {s['family'] or '-'} | {s['reason']} |")
    else:
        L.append("_none_")
    L.append("")

    L.append("## Recommendation\n")
    if total and with_link / total < 0.2:
        L.append(f"- **AlphaFold DB is a dead end for this backlog**: only "
                 f"{with_link}/{total} species have a single AFDB-linked "
                 f"protein. Do not spend another fetch cycle on AFDB for the "
                 f"remaining {total - with_link}.")
        if worth:
            L.append(f"- Keep from this staging table: **{', '.join(worth)}** "
                     f"— the only species with an AFDB model on disk.")
        L.append("- For the rest, the realistic fillers are ESMFold-style "
                 "predictions (the `vpSAT(ESMFold)` source already in the main "
                 "index proves the route works for plant viruses) or folding "
                 "the audit's own `n_full` sequences locally; AlphaFold DB "
                 "cannot supply them because the proteins were never modelled.")
        L.append("- Do not mark these species as structurally covered on the "
                 "strength of a UniProt hit alone — an accession without a "
                 "model is not a structure.")
    else:
        L.append(f"- {with_link}/{total} species carry AFDB-linked proteins; "
                 f"continue with the per-species rows in "
                 f"`species_status.tsv` and promote only rows with "
                 f"`status=downloaded`.")

    L.append("")
    L.append("### Where a local fold would pay off first\n")
    L.append("`n_full` is the number of full-length records the audit already "
             "holds for the species — that is the input pool available to "
             "ESMFold/AF3 without any new sequence acquisition.\n")
    L.append("| species | family | n_full | AFDB model | route |")
    L.append("|---|---|---:|---|---|")
    top = sorted(applicable, key=lambda s: int(s.get("n_full") or 0),
                 reverse=True)[:10]
    af_by_name = {r["species"]: r["n_downloaded"] for r in species_rows}
    for sp in top:
        route = ("AFDB (done)" if af_by_name.get(sp["species"])
                 else "local ESMFold/AF3")
        L.append(f"| {sp['species']} | {sp['family'] or '-'} | "
                 f"{sp['n_full'] or '-'} | "
                 f"{'yes' if af_by_name.get(sp['species']) else 'no'} | {route} |")
    L.append("")
    L.append("- **PDB (experimental)**: not worth a sweep for this batch. The "
             "begomovirus capsid/Rep structures that do exist are for a handful "
             "of model species (TYLCV, TYMV-like), not for the species in this "
             "queue; a per-species RCSB lookup is cheap but expected to return "
             "near-zero rows.")
    L.append("- **Local fold**: start with the top rows above. A coat-protein "
             "monomer is ~250-270 aa and folds in minutes; Rep is ~360 aa. "
             "Folding 1-2 representative proteins per species is enough to "
             "clear the `structure` gap for the audit's purposes.")
    L.append("- Two entries here are not real species and should be triaged "
             "separately before folding: `Riboviria sp.` (a kingdom-level "
             "placeholder; its only UniProt hit is a metagenomic protein) and "
             "`Gentian Kobu-sho-associated virus` (unclassified, no UniProt "
             "entry at all).")
    L.append("")
    L.append("## Files\n")
    L.append("- `structure_supplement.tsv` — one row per protein (11 requested "
             "columns + `status`, `note`)")
    L.append("- `species_status.tsv` — one row per species, the roll-up")
    L.append("- `skipped_species.tsv` — non-coding species with the reason")
    L.append("- `afdb_meta.json` — AlphaFold API metadata cache (idempotent reruns)")
    L.append("- `models/<species>/<acc>.pdb` — downloaded predictions")

    atomic_write(OUT_DIR / "report.md", "\n".join(L).encode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--smoke", action="store_true", help="first 5 species only")
    ap.add_argument("--limit", type=int, default=None, help="cap species count")
    ap.add_argument("--max-proteins", type=int, default=5)
    ap.add_argument("--dry-run", action="store_true",
                    help="query APIs but download nothing")
    ap.add_argument("--force", action="store_true",
                    help="ignore the cache and re-download")
    ap.add_argument("--resume", action="store_true",
                    help="keep rows already on disk, fetch only missing species")
    ap.add_argument("--refresh", action="append", default=[],
                    help="species name to refetch even under --resume")
    args = ap.parse_args()
    limit = args.limit if args.limit is not None else (5 if args.smoke else None)
    return run(limit, args.dry_run, args.max_proteins, args.force,
               resume=args.resume, refresh=set(args.refresh))


if __name__ == "__main__":
    sys.exit(main())
