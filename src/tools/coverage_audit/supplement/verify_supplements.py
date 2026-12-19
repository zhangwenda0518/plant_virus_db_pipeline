#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/verify_supplements.py

检查 P0–P2 各子任务的 staging 产物：存在性、行数、必需列、URL/quote 覆盖率、
图片文件是否落地、重复与空值。只读，不修改任何数据。

用法：
  python src/tools/coverage_audit/supplement/verify_supplements.py
  python src/tools/coverage_audit/supplement/verify_supplements.py --json out/verify.json
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
AUDIT = ROOT / "src/tools/coverage_audit" / "out" / "audit_20261118"
SUP = ROOT / "src/tools/coverage_audit" / "out" / "supplement"
EXT = ROOT / "src/tools/coverage_audit" / "out" / "external"
DOCS = ROOT / "data" / "site"


def read_tsv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def nonempty(rows: list[dict], key: str) -> int:
    return sum(1 for r in rows if str(r.get(key) or "").strip())


def check_tsv(name: str, path: Path, required: list[str],
              url_key: str = "source_url", quote_key: str = "quote") -> dict:
    out = {"name": name, "path": str(path.relative_to(ROOT)), "exists": path.exists()}
    if not path.exists():
        out.update(status="missing", rows=0)
        return out
    rows = read_tsv(path)
    cols = set(rows[0]) if rows else set()
    missing_cols = [c for c in required if c not in cols]
    dup_key = rows[0].get("species") if rows and "species" in rows[0] else None
    dup = 0
    if dup_key:
        c = Counter((r.get("species"), r.get("dimension", "")) for r in rows)
        dup = sum(v - 1 for v in c.values() if v > 1)
    out.update(
        status="ok" if not missing_cols else "schema_warn",
        rows=len(rows),
        columns=len(cols),
        missing_columns=missing_cols,
        url_nonempty=nonempty(rows, url_key),
        quote_nonempty=nonempty(rows, quote_key),
        url_ratio=round(nonempty(rows, url_key) / len(rows), 3) if rows else 0,
        quote_ratio=round(nonempty(rows, quote_key) / len(rows), 3) if rows else 0,
        duplicate_species_dimension=dup,
    )
    return out


def check_json_list(name: str, path: Path, required: list[str],
                    url_key: str = "source_url", quote_key: str = "quote") -> dict:
    out = {"name": name, "path": str(path.relative_to(ROOT)), "exists": path.exists()}
    if not path.exists():
        out.update(status="missing", rows=0)
        return out
    data = read_json(path)
    rows = data if isinstance(data, list) else data.get("records") or []
    cols = set(rows[0]) if rows else set()
    missing_cols = [c for c in required if c not in cols]
    out.update(
        status="ok" if not missing_cols else "schema_warn",
        rows=len(rows),
        missing_columns=missing_cols,
        url_nonempty=nonempty(rows, url_key),
        quote_nonempty=nonempty(rows, quote_key),
        url_ratio=round(nonempty(rows, url_key) / len(rows), 3) if rows else 0,
        quote_ratio=round(nonempty(rows, quote_key) / len(rows), 3) if rows else 0,
    )
    return out


def check_audit() -> dict:
    path = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
    out = {"name": "audit_matrix", "path": str(path.relative_to(ROOT)), "exists": path.exists()}
    if not path.exists():
        out["status"] = "missing"
        return out
    rows = read_tsv(path)
    cols = set(rows[0]) if rows else set()
    want = ["vector_status", "has_vector_taxon", "structure_applicable",
            "gap_structure_applicable", "symptom_candidate",
            "symptom_candidate_confidence"]
    out.update(status="ok", rows=len(rows),
               missing_columns=[c for c in want if c not in cols],
               vector_status=dict(Counter(r.get("vector_status", "") for r in rows)),
               has_vector_taxon=sum(str(r.get("has_vector_taxon", "")) == "1" for r in rows),
               structure_applicable=sum(str(r.get("structure_applicable", "")) == "1" for r in rows),
               symptom_candidate=sum(str(r.get("symptom_candidate", "")) == "1" for r in rows))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    checks = [
        check_audit(),
        check_json_list("symptom_supplement", DOCS / "symptom_supplement.json",
                        ["virus", "ictv", "symptoms_std", "source_url", "quote"],
                        quote_key="quote"),
        check_json_list("photo_supplement", DOCS / "photo_supplement.json",
                        ["virus", "ictv", "image_path", "image_url", "page", "caption"],
                        url_key="page", quote_key="caption"),
        check_tsv("epmc_index", EXT / "epmc" / "epmc_index.tsv",
                  ["species", "hit_count", "top_pmid", "top_doi", "query_used"],
                  url_key="top_doi", quote_key="top_title"),
        check_tsv("eppo_facts", EXT / "eppo" / "eppo_facts.tsv",
                  ["species", "dimension", "value", "quote", "source_url"]),
        check_tsv("vector_supplement", EXT / "vector" / "vector_supplement.tsv",
                  ["species", "vector_taxon", "quote", "source_url"]),
        check_tsv("structure_supplement", EXT / "structure" / "structure_supplement.tsv",
                  ["species", "taxid", "uniprot_acc", "afdb_id", "local_path"],
                  url_key="model_url", quote_key="protein_name"),
        check_tsv("deepseek_p2_assertions", ROOT / "src/tools/coverage_audit" / "out" / "deepseek_p2" / "extracted_assertions.tsv",
                  ["species", "dimension", "fact_type", "value", "quote", "source_url"]),
        check_tsv("dpv_facts", SUP / "dpv_facts.tsv",
                  ["species", "dimension", "value", "quote", "source_url"]),
        check_tsv("dpv_no_vector", SUP / "dpv_no_vector.tsv",
                  ["species", "quote", "source_url"]),
    ]

    # 图片文件落地检查
    photo = DOCS / "photo_supplement.json"
    if photo.exists():
        try:
            rows = json.loads(photo.read_text(encoding="utf-8"))
            rows = rows if isinstance(rows, list) else rows.get("records") or []
            missing = [r for r in rows if r.get("image_path") and not (ROOT / r["image_path"]).exists()]
            for c in checks:
                if c["name"] == "photo_supplement":
                    c["image_files_missing"] = len(missing)
                    c["unique_species"] = len({r.get("ictv") or r.get("virus") for r in rows})
        except Exception as exc:  # noqa: BLE001
            for c in checks:
                if c["name"] == "photo_supplement":
                    c["error"] = str(exc)

    report = {"checks": checks, "ok": sum(1 for c in checks if c.get("status") == "ok"),
              "missing": [c["name"] for c in checks if c.get("status") == "missing"],
              "warnings": [c["name"] for c in checks if c.get("status") == "schema_warn"]}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
