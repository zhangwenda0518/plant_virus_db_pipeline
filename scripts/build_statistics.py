# -*- coding: utf-8 -*-
"""Build the anonymous statistics snapshot served at ``/statistics/``.

Run from the repository root::

    python scripts/build_statistics.py
    python scripts/build_statistics.py --now 2026-12-17T00:00:00Z \
        --job-registry /path/to/jobs.sqlite --out data/site/statistics.json

Environment variables:
    PVDB_JOB_REGISTRY   path to the shared ``pvdb_jobs`` SQLite registry
                        (default: /opt/plant_virus_db/job_registry/jobs.sqlite)
    PVDB_STATS_NOW      ISO date/datetime used when --now is not given
                        (default: current UTC time)

The output JSON is deterministic for a given set of inputs and ``--now``.
Schema ``pvdb-statistics/1.0``::

    {
      "schema": "pvdb-statistics/1.0",
      "generated_at": "2026-12-17T00:00:00Z",
      "as_of_date": "2026-12-17",
      "data_version": "2026-12-17-rc2",   # candidate edition else VERSION
      "data_scale": [
        {"key", "label", "label_zh", "value": int, "unit",
         "source": "data/site/NUMBERS.md", "page": "/reference/"}
      ],
      "number_highlights": {"ref_records": 8798, ...},
      "candidate_edition": {
        "edition", "scope", "status", "counts": {...}, "holds"
      } | null,
      "usage": {
        "available": bool, "reason": str,
        "totals": {"all", "active", "done", "error", "cancelled"},
        "by_service": [
          {"service", "label", "label_zh", "total", "done", "active", "error"}
        ],
        "last7": {
          "dates": ["YYYY-MM-DD", ... 7 UTC days ending as_of_date],
          "series": [{"service", "values": [int x 7]}],
          "total": [int x 7]
        },
        "top_last7": [{"service", "count"}],
        "source": "pvdb_jobs registry"
      },
      "visitors": {
        "available": bool, "source": "data/site/visitor_map.json",
        "generated_at", "unique_visitors", "countries",
        "top": [{"name", "value"}],
        "total_views" | "today_views" | "china_views" | "other_views" (optional)
      }
    }

Design notes
------------
* ``data_scale`` / ``number_highlights`` come only from parsing
  ``data/site/NUMBERS.md``; no value is ever invented here.  Missing keys are
  omitted rather than filled with zero.
* ``usage`` reads the shared registry SQLite file directly so this script does
  not depend on importing ``tools/pvdb_jobs.py``.  A missing, unreadable or
  corrupt registry yields ``available: false`` with a reason, never a crash.
  Counts are aggregated only (no owner / user_uid / title fields are read).
  Status aliases are normalized: finished/completed/done -> complete,
  failed -> error, canceled -> cancelled, pending -> queued.  ``active``
  counts queued/running jobs plus any unrecognized non-terminal status so that
  ``all == active + done + error + cancelled``.  The 7-day window uses UTC
  dates derived from ``created``.
* ``visitors`` is a small snapshot of ``data/site/visitor_map.json`` (country
  aggregates only; the huge per-request data stays out of the JSON).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SCHEMA = "pvdb-statistics/1.0"
DEFAULT_JOB_REGISTRY = "/opt/plant_virus_db/job_registry/jobs.sqlite"
NUMBERS_SOURCE = "data/site/NUMBERS.md"

# Status aliases mirrored from tools/pvdb_jobs.py (kept in sync by hand /
# tests; the script deliberately does not import the module).
STATUS_ALIASES = {
    "finished": "complete",
    "completed": "complete",
    "done": "complete",
    "failed": "error",
    "canceled": "cancelled",
    "pending": "queued",
}

# Service labels mirrored from tools/vgv_jobs/task_center.py SERVICE_META;
# unknown services fall back to their raw key for both languages.
SERVICE_META = {
    "taxablast": ("TaxaBLAST", "TaxaBLAST"),
    "evolution": ("Virus-Evolution", "Virus-Evolution"),
    "identify": ("Virus-Identify", "病毒鉴定"),
    "metabuli": ("Virus-Identify", "病毒鉴定"),
    "primer": ("Primer Design", "引物设计"),
    "fold": ("Protein Folding", "蛋白折叠"),
    "docking": ("Molecular Docking", "分子对接"),
    "structure": ("Virus Structure", "病毒结构预测"),
    "orf": ("ORF Annotation", "ORF 注释"),
    "ncbi": ("NCBI Submission", "NCBI 提交"),
}

# Curated file-inventory cards.  Every entry is emitted only when its key is
# present in the parsed NUMBERS.md table; values are never computed or padded.
DATA_SCALE_SPEC = [
    {"key": "ref_records",
     "label": "Reference records (parent)",
     "label_zh": "参考记录（父集）",
     "unit": "records", "page": "/reference/"},
    {"key": "ref_nr_records",
     "label": "Non-redundant reference records",
     "label_zh": "非冗余参考记录",
     "unit": "records", "page": "/reference/"},
    {"key": "ref_species_rep_records",
     "label": "Species-representative records",
     "label_zh": "物种代表记录",
     "unit": "records", "page": "/download.html"},
    {"key": "ref_nr_species_ictv",
     "label": "Species labels (NR layer)",
     "label_zh": "物种标签（NR 层）",
     "unit": "labels", "page": "/reference/"},
    {"key": "full_records",
     "label": "Full archive metadata rows",
     "label_zh": "全量归档元数据行",
     "unit": "records", "page": "/full/"},
    {"key": "coverage_entries",
     "label": "Coverage matrix entries",
     "label_zh": "覆盖矩阵条目",
     "unit": "entries", "page": "/statistics/coverage/"},
    {"key": "evidence_entries",
     "label": "Evidence index entries",
     "label_zh": "证据索引条目",
     "unit": "entries", "page": "/evidence/"},
    {"key": "photos",
     "label": "Gallery photos",
     "label_zh": "图库照片",
     "unit": "photos", "page": "/photos/"},
    {"key": "primer_pairs",
     "label": "Primer pairs",
     "label_zh": "引物对",
     "unit": "pairs", "page": "/primers/"},
    {"key": "compounds",
     "label": "Compounds",
     "label_zh": "化合物",
     "unit": "compounds", "page": "/chem/"},
    {"key": "virus_host_pairs",
     "label": "Virus-host pairs",
     "label_zh": "病毒-宿主对",
     "unit": "pairs", "page": "/relations/"},
    {"key": "structure_best_models", "label": "3D library proteins", "label_zh": "结构库蛋白",
     "unit": "proteins", "page": "/structures3d/#browse"},
    {"key": "structure_best_species", "label": "3D library species", "label_zh": "结构库物种",
     "unit": "species", "page": "/structures3d/#browse"},
    {"key": "rvpsd_models", "label": "Raw model archive", "label_zh": "原始模型归档",
     "unit": "models", "page": "/download.html"},
    {"key": "atlas_proteins",
     "label": "Structural atlas proteins",
     "label_zh": "结构图谱蛋白",
     "unit": "proteins", "page": "/structures3d/"},
    {"key": "control_records",
     "label": "Control records",
     "label_zh": "防控记录",
     "unit": "records", "page": "/control/"},
    {"key": "eve_loci",
     "label": "EVE loci",
     "label_zh": "EVE 位点",
     "unit": "loci", "page": "/eve/"},
    {"key": "srna_genes",
     "label": "sRNA genes",
     "label_zh": "sRNA 基因",
     "unit": "genes", "page": "/genes/"},
    {"key": "mirna_sequences",
     "label": "miRNA sequences",
     "label_zh": "miRNA 序列",
     "unit": "sequences", "page": "/pamirdb/"},
    {"key": "quarantine_entries",
     "label": "Quarantine entries",
     "label_zh": "检疫条目",
     "unit": "entries", "page": "/regulatory/"},
]

# Subset of parsed NUMBERS.md keys exposed verbatim in number_highlights.
HIGHLIGHT_KEYS = [
    "ref_records",
    "ref_unique_sequences",
    "ref_nr_records",
    "ref_nr_taxids",
    "ref_nr_species_ictv",
    "ref_species_rep_records",
    "ref_species_rep_species",
    "full_records",
    "full_fasta_headers",
    "full_species_ictv",
    "coverage_entries",
    "evidence_entries",
    "photos",
    "photos_doi",
    "primer_rows",
    "primer_pairs",
    "compounds",
    "compound_virus_links",
    "structure_best_models", "structure_best_species", "atlas_species",
    "atlas_proteins_with_model", "atlas_proteins_no_model",
    "rvpsd_models",
    "atlas_proteins",
    "virus_host_pairs",
    "eve_loci",
    "srna_genes",
    "mirna_sequences",
    "quarantine_entries",
]

_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
_INT_RE = re.compile(r"^[+-]?\d+$")


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------
def parse_numbers_md(text):
    """Parse the markdown fact table in ``data/site/NUMBERS.md``.

    Rows look like ``| `key` | value | source | date |``.  Commas are stripped
    from integer values; pure integers become ``int`` and anything else (for
    example ``96.7%``) is kept as the raw string.  Header/separator/comment
    rows are ignored.
    """
    numbers = {}
    if not text:
        return numbers
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2:
            continue
        key = cells[0].strip().strip("`").strip()
        if not _KEY_RE.match(key):
            continue
        raw_val = cells[1].strip()
        cleaned = raw_val.replace(",", "").replace("\u00a0", "").strip()
        if not cleaned:
            continue
        if _INT_RE.match(cleaned):
            numbers[key] = int(cleaned)
        else:
            numbers[key] = raw_val
    return numbers


def parse_data_version(text):
    """Parse ``KEY=VALUE`` lines (comments and blanks ignored)."""
    kv = {}
    if not text:
        return kv
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key:
            kv[key] = value.strip()
    return kv


def parse_candidate_edition(kv):
    """Extract the optional candidate-edition block from DATA_VERSION kv."""
    if not kv:
        return None
    edition = kv.get("CANDIDATE_EDITION", "")
    counts = {}
    for key, value in kv.items():
        if not key.startswith("CANDIDATE_"):
            continue
        if key in ("CANDIDATE_EDITION", "CANDIDATE_SCOPE", "CANDIDATE_STATUS",
                   "CANDIDATE_HOLDS"):
            continue
        if _INT_RE.match(value or ""):
            counts[key[len("CANDIDATE_"):].lower()] = int(value)
    if not edition and not counts:
        return None
    out = {"edition": edition, "counts": counts}
    if kv.get("CANDIDATE_SCOPE"):
        out["scope"] = kv["CANDIDATE_SCOPE"]
    if kv.get("CANDIDATE_STATUS"):
        out["status"] = kv["CANDIDATE_STATUS"]
    if kv.get("CANDIDATE_HOLDS"):
        out["holds"] = kv["CANDIDATE_HOLDS"]
    return out


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------
def parse_now(value=None):
    """Return an aware UTC datetime from None / date / datetime / ISO string."""
    if value is None or value == "":
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day)
    else:
        s = str(value).strip()
        if s.endswith(("Z", "z")):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            dt = datetime.strptime(s, "%Y-%m-%d")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# Data scale
# ---------------------------------------------------------------------------
def build_data_scale(numbers):
    out = []
    for spec in DATA_SCALE_SPEC:
        value = numbers.get(spec["key"])
        # bool is a subclass of int; only accept genuine numeric counts.
        if isinstance(value, bool) or not isinstance(value, int):
            continue
        out.append({
            "key": spec["key"],
            "label": spec["label"],
            "label_zh": spec["label_zh"],
            "value": value,
            "unit": spec["unit"],
            "source": NUMBERS_SOURCE,
            "page": spec["page"],
        })
    return out


def build_highlights(numbers):
    out = {}
    for key in HIGHLIGHT_KEYS:
        value = numbers.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            continue
        out[key] = value
    return out


# ---------------------------------------------------------------------------
# Usage (shared job registry)
# ---------------------------------------------------------------------------
def normalize_status(status):
    s = str(status or "").strip().lower()
    return STATUS_ALIASES.get(s, s or "queued")


def _empty_totals():
    return {"all": 0, "active": 0, "done": 0, "error": 0, "cancelled": 0}


def _unavailable_usage(reason, dates):
    return {
        "available": False,
        "reason": reason,
        "totals": _empty_totals(),
        "by_service": [],
        "last7": {"dates": dates, "series": [], "total": [0] * len(dates)},
        "top_last7": [],
        "source": "pvdb_jobs registry",
    }


def collect_usage(db_path, now=None):
    """Aggregate the shared job registry for the 7 UTC days ending ``now``.

    Missing/unreadable registries produce ``available: false`` instead of an
    exception.  Only service/status/created are read (no personal columns).
    """
    now_dt = parse_now(now)
    today = now_dt.date()
    window = [today - timedelta(days=i) for i in range(6, -1, -1)]
    dates = [d.isoformat() for d in window]
    date_set = set(dates)

    if not db_path:
        return _unavailable_usage("no job registry found", dates)
    path = Path(db_path)
    try:
        exists = path.is_file()
    except OSError:
        exists = False
    if not exists:
        return _unavailable_usage("no job registry found", dates)

    rows = None
    conn = None
    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        rows = conn.execute(
            "SELECT service, status, created FROM jobs").fetchall()
    except (sqlite3.Error, OSError, ValueError) as exc:
        return _unavailable_usage("job registry unreadable: %s" % exc, dates)
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    rows = rows or []

    totals = _empty_totals()
    services = {}
    day_counts = {}  # service -> {date iso: int}

    for row in rows:
        try:
            service_raw, status_raw, created = row
        except (TypeError, ValueError):
            continue
        service = str(service_raw or "").strip() or "unknown"
        status = normalize_status(status_raw)

        svc = services.setdefault(service, {
            "total": 0, "done": 0, "active": 0, "error": 0, "cancelled": 0})
        totals["all"] += 1
        svc["total"] += 1
        if status == "complete":
            totals["done"] += 1
            svc["done"] += 1
        elif status == "error":
            totals["error"] += 1
            svc["error"] += 1
        elif status == "cancelled":
            totals["cancelled"] += 1
            svc["cancelled"] += 1
        else:
            # queued, running and any non-terminal/unknown status
            totals["active"] += 1
            svc["active"] += 1

        try:
            ts = float(created)
            day = datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat()
        except (TypeError, ValueError, OverflowError, OSError):
            day = None
        if day in date_set:
            per_day = day_counts.setdefault(service, {})
            per_day[day] = per_day.get(day, 0) + 1

    by_service = []
    for service, counts in sorted(
            services.items(), key=lambda item: (-item[1]["total"], item[0])):
        label, label_zh = SERVICE_META.get(service, (service, service))
        by_service.append({
            "service": service,
            "label": label,
            "label_zh": label_zh,
            "total": counts["total"],
            "done": counts["done"],
            "active": counts["active"],
            "error": counts["error"],
        })

    window_totals = {}
    for service in services:
        per_day = day_counts.get(service, {})
        window_totals[service] = sum(per_day.get(d, 0) for d in dates)

    ranked = sorted(
        (svc for svc in services if window_totals.get(svc, 0) > 0),
        key=lambda svc: (-window_totals[svc], -services[svc]["total"], svc),
    )
    series = []
    for service in ranked[:4]:
        per_day = day_counts.get(service, {})
        series.append({
            "service": service,
            "values": [int(per_day.get(d, 0)) for d in dates],
        })
    total_by_day = [
        int(sum(day_counts.get(svc, {}).get(d, 0) for svc in services))
        for d in dates
    ]
    top_last7 = [
        {"service": service, "count": int(window_totals[service])}
        for service in ranked[:5]
    ]

    return {
        "available": True,
        "reason": "",
        "totals": totals,
        "by_service": by_service,
        "last7": {"dates": dates, "series": series, "total": total_by_day},
        "top_last7": top_last7,
        "source": "pvdb_jobs registry",
    }


# ---------------------------------------------------------------------------
# Visitors
# ---------------------------------------------------------------------------
def collect_visitors(root):
    """Small snapshot of data/site/visitor_map.json (country aggregates only)."""
    path = Path(root) / "data" / "site" / "visitor_map.json"
    base = {"available": False, "source": "data/site/visitor_map.json"}
    try:
        with path.open(encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        base["reason"] = "visitor snapshot not found"
        return base
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        base["reason"] = "visitor snapshot unreadable: %s" % exc
        return base
    if not isinstance(raw, dict):
        base["reason"] = "visitor snapshot invalid"
        return base

    rows = raw.get("data")
    if not isinstance(rows, list):
        rows = []
    top = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not name:
            continue
        try:
            value = int(item.get("value") or 0)
        except (TypeError, ValueError):
            continue
        top.append({"name": str(name), "value": value})
    top.sort(key=lambda x: (-x["value"], x["name"]))
    top = top[:10]

    out = dict(base)
    out["available"] = True
    out["generated_at"] = str(raw.get("generated_at") or "")
    for key in ("unique_visitors", "countries"):
        try:
            out[key] = int(raw.get(key) or 0)
        except (TypeError, ValueError):
            out[key] = 0
    out["top"] = top
    for key in ("total_views", "today_views", "china_views", "other_views"):
        if isinstance(raw.get(key), bool) or not isinstance(raw.get(key), (int, float)):
            continue
        out[key] = int(raw[key])
    return out


# ---------------------------------------------------------------------------
# Document assembly / IO
# ---------------------------------------------------------------------------
def build_document(root, now=None, job_registry=None):
    """Build the full statistics document for ``root`` at ``now``."""
    root_path = Path(root)
    now_dt = parse_now(now)
    as_of_date = now_dt.date().isoformat()

    numbers_path = root_path / "data" / "site" / "NUMBERS.md"
    try:
        numbers_text = numbers_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        numbers_text = ""
    numbers = parse_numbers_md(numbers_text)

    version_path = root_path / "data" / "site" / "DATA_VERSION"
    try:
        version_text = version_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        version_text = ""
    version_kv = parse_data_version(version_text)
    candidate_edition = parse_candidate_edition(version_kv)
    data_version = (
        (candidate_edition or {}).get("edition")
        or version_kv.get("VERSION", "")
    )

    if job_registry is None:
        job_registry = (os.environ.get("PVDB_JOB_REGISTRY")
                        or DEFAULT_JOB_REGISTRY)

    return {
        "schema": SCHEMA,
        "generated_at": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "as_of_date": as_of_date,
        "data_version": data_version,
        "data_scale": build_data_scale(numbers),
        "number_highlights": build_highlights(numbers),
        "candidate_edition": candidate_edition,
        "usage": collect_usage(job_registry, now_dt),
        "visitors": collect_visitors(root_path),
    }


def write_json_atomic(path, data):
    """Write pretty UTF-8 JSON via a temp file in the destination directory."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=target.name + ".", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_name, str(target))
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Build data/site/statistics.json for the /statistics/ page.")
    parser.add_argument(
        "--job-registry", default=None,
        help="path to shared job registry SQLite (default: env PVDB_JOB_REGISTRY "
             "or %s)" % DEFAULT_JOB_REGISTRY)
    parser.add_argument(
        "--out", default=None,
        help="output JSON path (default: <root>/data/site/statistics.json)")
    parser.add_argument(
        "--now", default=None,
        help="ISO date/datetime for deterministic builds (default: env "
             "PVDB_STATS_NOW or current UTC)")
    parser.add_argument(
        "--root", default=None,
        help="repository root (default: parent directory of scripts/)")
    args = parser.parse_args(argv)

    if args.root:
        root = Path(args.root).resolve()
    else:
        root = Path(__file__).resolve().parents[1]

    now_value = args.now if args.now is not None else os.environ.get("PVDB_STATS_NOW")
    now_dt = parse_now(now_value)

    registry = args.job_registry
    if registry is None:
        registry = (os.environ.get("PVDB_JOB_REGISTRY")
                    or DEFAULT_JOB_REGISTRY)

    out = Path(args.out) if args.out else (root / "data" / "site" / "statistics.json")

    doc = build_document(root, now_dt, registry)
    write_json_atomic(out, doc)

    print("wrote %s: data_scale=%d, usage.available=%s, visitors.available=%s, as_of=%s" % (
        out, len(doc["data_scale"]), doc["usage"]["available"],
        doc["visitors"]["available"], doc["as_of_date"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
