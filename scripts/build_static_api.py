# -*- coding: utf-8 -*-
"""Build the static, sharded plant-virus API under ``src/web/site/api/v1``.

The portal's ``data/site`` tree is ~1.8 GB.  A first screen never needs all of
it, so this builder emits a small skeleton plus on-demand family / genus
shards:

    src/web/site/api/v1/manifest.json        build manifest, shard hashes, dataset index
    src/web/site/api/v1/skeleton.json        family/genus tree with shard pointers
    src/web/site/api/v1/family/<slug>.json   lean species records for one family
    src/web/site/api/v1/family/<slug>/       split layout when a family doc > 250 KB
    src/web/site/api/v1/genus/<slug>.json    lean species records for one genus
    src/web/site/api/v1/genus/<slug>/        split layout when a genus doc > 250 KB
    src/web/site/api/v1/unassigned.json      species whose family cannot be resolved
    src/web/site/api/v1/search/index.json    bucket directory for name lookup
    src/web/site/api/v1/search/bucket-*.json casefold(name) -> shard path

Species scope is authoritative from ``scripts/plant_scope.py`` (5,058
species).  The species with ``taxonomy_missing`` are never dropped: they
are emitted in ``unassigned.json``.

Usage::

    python scripts/build_static_api.py --all
    python scripts/build_static_api.py --out /tmp/static-api-preview

Python 3.8 compatible.  Every generated file is written to a temp file in the
destination directory and published with ``os.replace``; the whole ``v1`` tree
is staged and swapped as a unit so readers never see a half-written build.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "src/web/site"
DATA = DOCS / "data"
SCRIPTS = ROOT / "scripts"
COVERAGE = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
REGISTRY = ROOT / "src/web/api_gateway" / "registry.py"
OUT_DEFAULT = DOCS / "api" / "v1"

API_PREFIX = "api/v1"
MAX_SHARD_BYTES = 250 * 1024
# Leave room for the shard path plus JSON envelope when packing records.
PART_TARGET_BYTES = 190 * 1024

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import plant_scope  # noqa: E402

JSON_KW = dict(ensure_ascii=False, separators=(",", ":"), sort_keys=False)


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _dumps(obj) -> str:
    return json.dumps(obj, **JSON_KW)


def _raw_bytes(obj) -> bytes:
    return _dumps(obj).encode("utf-8")


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _as_int(value, default=0):
    if value is None:
        return default
    try:
        text = str(value).strip()
        if not text:
            return default
        return int(float(text))
    except (TypeError, ValueError):
        return default


def _first_int(*values, default=0):
    for value in values:
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        try:
            return int(float(value))
        except (TypeError, ValueError):
            continue
    return default


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value or "").strip().casefold()
    return text in ("1", "true", "yes", "y", "t")


def _truncate(text, limit=260) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def _atomic_write(path: Path, raw: bytes) -> None:
    """Write ``raw`` to ``path`` via a temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=path.suffix, dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# source loading
# ---------------------------------------------------------------------------

def _load_directory() -> dict:
    path = DATA / "virus_directory.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for rec in payload.get("species", []):
        name = plant_scope.normalize(rec.get("name", ""))
        if name:
            out[name] = rec
    return out


def _load_coverage() -> dict:
    out = {}
    with open(COVERAGE, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            name = plant_scope.normalize(row.get("ictv_name", ""))
            if name:
                out[name] = row
    return out


def _load_registry_summary() -> tuple:
    """Import src/web/api_gateway/registry.py without importing Flask or app.py."""
    if not REGISTRY.exists():
        return [], [], {"source": None, "n_datasets": 0, "n_documents": 0, "n_custom_routes": 0}
    spec = importlib.util.spec_from_file_location("_pvdb_api_registry", str(REGISTRY))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    datasets = []
    for ds in getattr(module, "DATASETS", []):
        ds_id = str(ds.get("id", ""))
        module_name, _, short_name = ds_id.partition(".")
        datasets.append({
            "id": ds_id,
            "kind": "dataset",
            "module": module_name,
            "name": short_name,
            "endpoint": "/api/v1/%s/%s" % (module_name, short_name),
            "path": ds.get("path"),
            "format": ds.get("format"),
            "pk": ds.get("pk"),
            "description": _truncate(ds.get("description", "")),
        })

    documents = []
    for module_name, docs in getattr(module, "PASSTHROUGH", {}).items():
        for short_name, spec_tuple in docs.items():
            path, desc = spec_tuple
            documents.append({
                "id": "%s.%s" % (module_name, short_name),
                "kind": "document",
                "module": module_name,
                "name": short_name,
                "endpoint": "/api/v1/%s/%s" % (module_name, short_name),
                "path": path,
                "format": "json",
                "pk": None,
                "description": _truncate(desc),
            })

    routes = [
        {"endpoint": r[0], "method": r[1], "description": _truncate(r[2], 200)}
        for r in getattr(module, "CUSTOM_ROUTES", [])
    ]
    registry = {
        "source": "src/web/api_gateway/registry.py",
        "n_datasets": len(datasets),
        "n_documents": len(documents),
        "n_custom_routes": len(routes),
    }
    return datasets + documents, routes, registry


# ---------------------------------------------------------------------------
# lean records
# ---------------------------------------------------------------------------

GAP_FIELDS = (
    "gap_seq", "gap_host", "gap_vector", "gap_primer", "gap_structure",
    "gap_photo", "gap_dpv", "gap_literature", "gap_geo", "gap_meta",
)


def _lean_record(name: str, tax: dict, directory: dict, matrix: dict) -> dict:
    d = directory.get(name, {})
    m = matrix.get(name, {})
    genome = plant_scope.normalize(tax.get("genome", "")) or plant_scope.normalize(d.get("genome", ""))

    if str(m.get("missing_dims", "")).strip():
        gap_dims = _as_int(m.get("missing_dims"))
    else:
        gap_dims = sum(1 for field in GAP_FIELDS if _as_bool(m.get(field)))

    return {
        "name": name,
        "family": tax.get("family", ""),
        "genus": tax.get("genus", ""),
        "host_source": (m.get("host_source") or d.get("host_source") or "").strip(),
        "genome": genome,
        "length": _first_int(d.get("length"), default=None),
        "n_full": _first_int(d.get("n_full"), m.get("n_full")),
        "n_complete": _first_int(d.get("n_complete"), m.get("n_complete")),
        "n_primers": _first_int(d.get("n_primers"), m.get("primers_count")),
        "n_structures": _first_int(d.get("n_structures"), m.get("structure_proteins")),
        "n_photos": _first_int(d.get("n_photos"), m.get("photos_count")),
        "n_papers": _first_int(d.get("n_papers"), m.get("n_papers")),
        "has_vector": _as_bool(d["has_vector"]) if "has_vector" in d else _as_bool(m.get("has_vector")),
        "has_symptom": _as_bool(d["has_symptom"]) if "has_symptom" in d else _as_bool(m.get("has_symptom")),
        "has_dpv": _as_bool(d["has_dpv"]) if "has_dpv" in d else _as_bool(m.get("has_dpv")),
        "gap_dims": gap_dims,
        "shard": None,
    }


def _copy_with_shard(record: dict, shard: str) -> dict:
    out = dict(record)
    out["shard"] = shard
    return out


# ---------------------------------------------------------------------------
# shard planning
# ---------------------------------------------------------------------------

def _greedy_chunks(records, target=PART_TARGET_BYTES):
    chunks = []
    current = []
    size = 0
    for record in records:
        rec_size = len(_raw_bytes(record)) + 1
        if current and size + rec_size > target:
            chunks.append(current)
            current = []
            size = 0
        current.append(record)
        size += rec_size
    if current:
        chunks.append(current)
    return chunks or [[]]


def _pack(records, build_doc, path_for_part, max_bytes=MAX_SHARD_BYTES):
    """Return ``(path, chunk)`` pairs, splitting until every document fits."""
    chunks = _greedy_chunks(records)
    guard = 0
    while True:
        guard += 1
        if guard > 50:
            raise RuntimeError("shard packing did not converge")
        n_parts = len(chunks)
        expanded = False
        for index, chunk in enumerate(chunks):
            path = path_for_part(index + 1)
            doc = build_doc(chunk, path, n_parts)
            if len(_raw_bytes(doc)) > max_bytes and len(chunk) > 1:
                mid = len(chunk) // 2
                chunks = chunks[:index] + [chunk[:mid], chunk[mid:]] + chunks[index + 1:]
                expanded = True
                break
        if not expanded:
            return [(path_for_part(index + 1), chunk) for index, chunk in enumerate(chunks)]


def _family_doc(family, records, shard, split_meta=None):
    doc = {
        "family": family,
        "count": len(records),
        "genera": sorted({r["genus"] for r in records if r.get("genus")}),
        "species": [_copy_with_shard(r, shard) for r in records],
    }
    if split_meta:
        doc.update(split_meta)
    return doc


def _family_part_doc(family, chunk, shard, index, n_parts):
    return {
        "family": family,
        "part": index,
        "n_parts": n_parts,
        "count": len(chunk),
        "species": [_copy_with_shard(r, shard) for r in chunk],
    }


def _genus_doc(family, genus, records, shard, split_meta=None):
    doc = {
        "family": family,
        "genus": genus,
        "count": len(records),
        "species": [_copy_with_shard(r, shard) for r in records],
    }
    if split_meta:
        doc.update(split_meta)
    return doc


def _genus_part_doc(family, genus, chunk, shard, index, n_parts):
    return {
        "family": family,
        "genus": genus,
        "part": index,
        "n_parts": n_parts,
        "count": len(chunk),
        "species": [_copy_with_shard(r, shard) for r in chunk],
    }


# ---------------------------------------------------------------------------
# builder
# ---------------------------------------------------------------------------

class Builder(object):
    def __init__(self, out_dir: Path):
        self.out_dir = out_dir
        self.staging = Path(tempfile.mkdtemp(prefix=".v1-build-", dir=str(out_dir.parent)))
        self.shards = []
        self.registry_datasets = []
        self.registry_routes = []
        self.registry_meta = {}
        self.assignments = {}
        self.family_entries = []
        self.genus_entries = []
        self.skeleton = None

    # -- emission ---------------------------------------------------------
    def emit(self, rel: str, obj, kind: str, **meta) -> dict:
        raw = _raw_bytes(obj)
        path = self.staging / rel
        _atomic_write(path, raw)
        record = {
            "path": "%s/%s" % (API_PREFIX, rel),
            "kind": kind,
            "count": int(meta.pop("count", 0)),
            "bytes": len(raw),
            "sha256": _sha256(raw),
        }
        record.update(meta)
        self.shards.append(record)
        return record

    # -- load -------------------------------------------------------------
    def load(self):
        self.scope = plant_scope.load_scope()
        self.directory = _load_directory()
        self.matrix = _load_coverage()
        names = set(self.scope["species"])
        missing_matrix = names - set(self.matrix)
        if missing_matrix:
            raise SystemExit(
                "coverage matrix is missing %d plant species (e.g. %s)"
                % (len(missing_matrix), sorted(missing_matrix)[:5])
            )
        self.records = {}
        for name in sorted(names, key=lambda n: (n.casefold(), n)):
            self.records[name] = _lean_record(
                name, self.scope["species"][name], self.directory, self.matrix
            )
        self.registry_datasets, self.registry_routes, self.registry_meta = _load_registry_summary()

    # -- layout -----------------------------------------------------------
    def plan_families(self):
        by_family = {}
        unassigned = []
        for name, rec in self.records.items():
            fam = rec.get("family") or ""
            if fam:
                by_family.setdefault(fam, []).append(rec)
            else:
                unassigned.append(rec)

        def sort_key(rec):
            return (rec["name"].casefold(), rec["name"])

        for family in sorted(by_family, key=lambda f: (-len(by_family[f]), f.casefold(), f)):
            records = sorted(by_family[family], key=sort_key)
            slug = plant_scope.slugify(family)
            single_path = "family/%s.json" % slug
            single_doc = _family_doc(family, records, "%s/%s" % (API_PREFIX, single_path))
            if len(_raw_bytes(single_doc)) <= MAX_SHARD_BYTES:
                self.family_entries.append({
                    "family": family, "slug": slug, "count": len(records),
                    "shard": "%s/%s" % (API_PREFIX, single_path),
                    "layout": "single", "_records": records, "_single_path": single_path,
                })
            else:
                parts = _pack(
                    records,
                    lambda chunk, shard, n_parts: _family_part_doc(family, chunk, shard, 1, n_parts),
                    lambda i: "%s/%s/part-%02d.json" % (API_PREFIX, "family/%s" % slug, i),
                )
                self.family_entries.append({
                    "family": family, "slug": slug, "count": len(records),
                    "shard": "%s/family/%s/index.json" % (API_PREFIX, slug),
                    "layout": "split", "_records": records, "_parts": parts,
                })
            for rec in records:
                self.assignments[rec["name"]] = None  # filled while emitting

        # unassigned first in document order is not important; keep sorted names
        unassigned.sort(key=sort_key)
        self.unassigned_records = unassigned

    def plan_genera(self):
        by_genus = {}
        for name, rec in self.records.items():
            fam = rec.get("family") or ""
            gen = rec.get("genus") or ""
            if fam and gen:
                by_genus.setdefault((fam, gen), []).append(rec)

        def sort_key(rec):
            return (rec["name"].casefold(), rec["name"])

        used_slugs = {}
        for (family, genus) in sorted(
            by_genus, key=lambda fg: (fg[0].casefold(), fg[1].casefold(), fg[0], fg[1])
        ):
            records = sorted(by_genus[(family, genus)], key=sort_key)
            slug = plant_scope.slugify(genus)
            if slug in used_slugs and used_slugs[slug] != (family, genus):
                slug = plant_scope.slugify(family + " " + genus)
            while slug in used_slugs and used_slugs[slug] != (family, genus):
                slug += "-2"
            used_slugs[slug] = (family, genus)
            single_path = "genus/%s.json" % slug
            single_doc = _genus_doc(family, genus, records, "%s/%s" % (API_PREFIX, single_path))
            if len(_raw_bytes(single_doc)) <= MAX_SHARD_BYTES:
                self.genus_entries.append({
                    "family": family, "genus": genus, "slug": slug,
                    "count": len(records),
                    "shard": "%s/%s" % (API_PREFIX, single_path),
                    "layout": "single", "_records": records, "_single_path": single_path,
                })
            else:
                parts = _pack(
                    records,
                    lambda chunk, shard, n_parts: _genus_part_doc(
                        family, genus, chunk, shard, 1, n_parts
                    ),
                    lambda i: "%s/%s/part-%02d.json" % (API_PREFIX, "genus/%s" % slug, i),
                )
                self.genus_entries.append({
                    "family": family, "genus": genus, "slug": slug,
                    "count": len(records),
                    "shard": "%s/genus/%s/index.json" % (API_PREFIX, slug),
                    "layout": "split", "_records": records, "_parts": parts,
                })

    # -- emit -------------------------------------------------------------
    def emit_families(self):
        for entry in self.family_entries:
            family = entry["family"]
            slug = entry["slug"]
            if entry["layout"] == "single":
                rel = entry["_single_path"]
                shard = "%s/%s" % (API_PREFIX, rel)
                doc = _family_doc(family, entry["_records"], shard)
                self.emit(rel, doc, "family", family=family, genus=None, count=entry["count"])
                for rec in entry["_records"]:
                    self.assignments[rec["name"]] = shard
            else:
                part_meta = []
                parts = entry["_parts"]
                n_parts = len(parts)
                for index, (part_path, chunk) in enumerate(parts, 1):
                    rel = part_path[len(API_PREFIX) + 1:]
                    doc = _family_part_doc(family, chunk, part_path, index, n_parts)
                    meta = self.emit(
                        rel, doc, "family-part", family=family, genus=None,
                        part=index, count=len(chunk),
                    )
                    part_meta.append({
                        "path": part_path,
                        "part": index,
                        "count": meta["count"],
                        "bytes": meta["bytes"],
                        "sha256": meta["sha256"],
                    })
                    for rec in chunk:
                        self.assignments[rec["name"]] = part_path
                rel = "family/%s/index.json" % slug
                index_doc = {
                    "family": family,
                    "count": entry["count"],
                    "genera": sorted({r["genus"] for r in entry["_records"] if r.get("genus")}),
                    "split": True,
                    "parts": part_meta,
                }
                self.emit(rel, index_doc, "family-index", family=family, genus=None,
                          count=entry["count"])

    def emit_genera(self):
        for entry in self.genus_entries:
            family, genus, slug = entry["family"], entry["genus"], entry["slug"]
            if entry["layout"] == "single":
                rel = entry["_single_path"]
                shard = "%s/%s" % (API_PREFIX, rel)
                doc = _genus_doc(family, genus, entry["_records"], shard)
                self.emit(rel, doc, "genus", family=family, genus=genus, count=entry["count"])
            else:
                part_meta = []
                parts = entry["_parts"]
                n_parts = len(parts)
                for index, (part_path, chunk) in enumerate(parts, 1):
                    rel = part_path[len(API_PREFIX) + 1:]
                    doc = _genus_part_doc(family, genus, chunk, part_path, index, n_parts)
                    meta = self.emit(
                        rel, doc, "genus-part", family=family, genus=genus,
                        part=index, count=len(chunk),
                    )
                    part_meta.append({
                        "path": part_path,
                        "part": index,
                        "count": meta["count"],
                        "bytes": meta["bytes"],
                        "sha256": meta["sha256"],
                    })
                rel = "genus/%s/index.json" % slug
                index_doc = {
                    "family": family,
                    "genus": genus,
                    "count": entry["count"],
                    "split": True,
                    "parts": part_meta,
                }
                self.emit(rel, index_doc, "genus-index", family=family, genus=genus,
                          count=entry["count"])

    def emit_unassigned(self):
        # all assignments for assigned species must be populated by now
        for name, shard in self.assignments.items():
            if shard is None:
                raise RuntimeError("species %r has no family shard assignment" % name)
        shard = "%s/unassigned.json" % API_PREFIX
        doc = {
            "family": "",
            "count": len(self.unassigned_records),
            "taxonomy_missing_reason": (
                "plant_scope could not resolve family/genus from "
                "plant_virus_taxonomy_crosswalk.tsv, virus_directory.json or "
                "Plant_Virus_Ref.Info.tsv"
            ),
            "species": [_copy_with_shard(r, shard) for r in self.unassigned_records],
        }
        self.emit("unassigned.json", doc, "unassigned", family="", genus=None,
                  count=len(self.unassigned_records))
        for rec in self.unassigned_records:
            self.assignments[rec["name"]] = shard

    def emit_search(self):
        buckets = {}
        for name, shard in self.assignments.items():
            key = name.casefold()
            first = key[0] if key else "#"
            bucket = first if first in "abcdefghijklmnopqrstuvwxyz0123456789" else "#"
            buckets.setdefault(bucket, {})[key] = shard

        bucket_entries = []
        for bucket in sorted(buckets):
            rel = "search/bucket-%s.json" % ("_other" if bucket == "#" else bucket)
            entries = {key: buckets[bucket][key] for key in sorted(buckets[bucket])}
            doc = {"bucket": bucket, "count": len(entries), "entries": entries}
            meta = self.emit(rel, doc, "search", count=len(entries))
            bucket_entries.append({
                "bucket": bucket,
                "path": "%s/%s" % (API_PREFIX, rel),
                "count": meta["count"],
            })

        index_doc = {"count": len(self.assignments), "buckets": bucket_entries}
        self.emit("search/index.json", index_doc, "search-index", count=len(self.assignments))

    def emit_skeleton(self):
        families = []
        for entry in self.family_entries:
            families.append({
                "family": entry["family"],
                "count": entry["count"],
                "shard": entry["shard"],
            })
        genera = []
        for entry in self.genus_entries:
            genera.append({
                "family": entry["family"],
                "genus": entry["genus"],
                "count": entry["count"],
                "shard": entry["shard"],
            })
        unassigned_shard = "%s/unassigned.json" % API_PREFIX
        self.skeleton = {
            "generated_at": _now(),
            "scope": "plant_virus",
            "species_total": len(self.records),
            "families": families,
            "genera": genera,
            "unassigned": {"count": len(self.unassigned_records), "shard": unassigned_shard},
        }
        self.emit("skeleton.json", self.skeleton, "skeleton", count=len(self.records))

    def emit_manifest(self):
        families = self.scope["families"]
        genera = self.scope["genera"]
        manifest = {
            "generated_at": _now(),
            "scope": "plant_virus",
            "species_total": len(self.records),
            "families": len(plant_scope.plant_families()),
            "genera": len(genera),
            "unassigned": len(self.unassigned_records),
            "shards": sorted(self.shards, key=lambda s: s["path"]),
            "datasets": self.registry_datasets,
            "custom_endpoints": self.registry_routes,
            "registry": self.registry_meta,
            "builder": {
                "script": "scripts/build_static_api.py",
                "species_scope": "scripts/plant_scope.py",
                "max_shard_bytes": MAX_SHARD_BYTES,
                "api_prefix": API_PREFIX,
            },
            "sources": {
                "virus_directory": "data/site/virus_directory.json",
                "coverage_matrix": "src/tools/coverage_audit/out/coverage_matrix.tsv",
                "species_crosswalk": "data/site/species_crosswalk.tsv",
            },
        }
        raw = _raw_bytes(manifest)
        _atomic_write(self.staging / "manifest.json", raw)
        return raw

    # -- orchestration ----------------------------------------------------
    def build(self):
        self.load()
        self.plan_families()
        self.plan_genera()
        self.emit_families()
        self.emit_genera()
        self.emit_unassigned()
        self.emit_search()
        self.emit_skeleton()
        manifest_raw = self.emit_manifest()
        self.publish()
        return manifest_raw

    def publish(self):
        target = self.out_dir
        target.parent.mkdir(parents=True, exist_ok=True)
        backup = None
        if target.exists():
            backup = target.parent / (target.name + ".old-%d" % os.getpid())
            if backup.exists():
                shutil.rmtree(str(backup), ignore_errors=True)
            os.replace(str(target), str(backup))
        try:
            os.replace(str(self.staging), str(target))
        except BaseException:
            if backup is not None and not target.exists():
                os.replace(str(backup), str(target))
            shutil.rmtree(str(self.staging), ignore_errors=True)
            raise
        if backup is not None:
            shutil.rmtree(str(backup), ignore_errors=True)

    def cleanup(self):
        if self.staging.exists():
            shutil.rmtree(str(self.staging), ignore_errors=True)


# ---------------------------------------------------------------------------
# reporting
# ---------------------------------------------------------------------------

def _report(out_dir: Path, manifest_raw: bytes, shards: list, scope: dict) -> None:
    total = sum(s["bytes"] for s in shards) + len(manifest_raw)
    max_shard = max(shards, key=lambda s: s["bytes"]) if shards else {"path": "", "bytes": 0}
    top = sorted(scope["families"].items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    print("static API written: %s" % out_dir)
    print("species             %d" % scope["counts"]["species"])
    print("families            %d" % scope["counts"]["families"])
    print("genera              %d" % scope["counts"]["genera"])
    print("unassigned          %d" % scope["counts"]["taxonomy_missing"])
    print("shards              %d" % len(shards))
    print("total size          %.2f MB" % (total / (1024.0 * 1024.0)))
    print("max shard           %.1f KB  %s" % (max_shard["bytes"] / 1024.0, max_shard["path"]))
    print("top families:")
    for family, count in top:
        print("  %5d  %s" % (count, family))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build the static sharded plant-virus API.")
    parser.add_argument("--all", action="store_true", help="build every artifact (default)")
    parser.add_argument("--out", default=str(OUT_DEFAULT), help="output directory (default src/web/site/api/v1)")
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = (ROOT / out_dir).resolve()
    out_dir.parent.mkdir(parents=True, exist_ok=True)

    builder = Builder(out_dir)
    try:
        manifest_raw = builder.build()
    except BaseException:
        builder.cleanup()
        raise

    _report(out_dir, manifest_raw, builder.shards, builder.scope)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
