#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/build_dpv_facts.py

从 DPV datasheet 正文抽取可补的 host / vector / symptom / geo 事实，
以及“明确无介体”的否定证据。只写 staging，不改主库。

输入：
  ../../src/knowledge/rag/databases/dpv_md/*.md
  ../out/audit_20261118/coverage_matrix.tsv（或 --audit 指定）
  ../out/audit_20261118/gap_fill/dpv_candidates.tsv（可选，用于对账）

输出：
  ../out/supplement/dpv_facts.tsv
  ../out/supplement/dpv_no_vector.tsv
  ../out/supplement/dpv_summary.json

用法：
  python src/tools/coverage_audit/supplement/build_dpv_facts.py
  python src/tools/coverage_audit/supplement/build_dpv_facts.py --audit src/tools/coverage_audit/out/audit_20261118
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
DPV_DIR = ROOT / "src/knowledge/rag" / "databases" / "dpv_md"
DATA = ROOT / "data" / "site"
DEFAULT_AUDIT = ROOT / "src/tools/coverage_audit" / "out" / "audit_20261118"

PAREN_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")
SECTION_RE = {
    "vector": r"Transmission by Vectors",
    "host": r"Host Range",
    "symptom": r"Main Diseases",
    "geo": r"Geographical Distribution",
}
NO_VECTOR_RE = re.compile(
    r"\b(not\s+(?:transmitted|spread|vectored)\s+by|no\s+(?:known\s+)?vector|"
    r"not\s+vector|without\s+(?:a\s+)?vector|no\s+arthropod\s+vector)\b", re.I)
VECTOR_RE = re.compile(
    r"\b(?:transmitted|vectored|spread)\s+(?:mainly\s+|primarily\s+|readily\s+)?by\s+"
    r"([^.;]{3,160})", re.I)
COUNTRY_HINT = re.compile(
    r"\b(Africa|Asia|Europe|America|Australia|China|Japan|India|Brazil|USA|"
    r"California|Florida|Hawaii|Mediterranean|Middle East|South-East Asia)\b", re.I)


def read_tsv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def write_tsv(path: Path, cols: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=cols, delimiter="\t",
                            extrasaction="ignore", lineterminator="\n")
        wr.writeheader()
        wr.writerows(rows)


def norm(s: str) -> str:
    s = PAREN_RE.sub(" ", (s or "").strip())
    return re.sub(r"\s+", " ", s).strip().lower()


def build_alias() -> tuple[set[str], dict[str, str]]:
    rows = read_tsv(DATA / "species_crosswalk.tsv")
    species: set[str] = set()
    alias: dict[str, str] = {}
    for r in rows:
        sp = (r.get("ictv_name") or "").strip()
        if not sp:
            continue
        species.add(sp)
        alias.setdefault(norm(sp), sp)
        for n in re.split(r"[;；,，、/|]", r.get("ncbi_names") or ""):
            if n.strip():
                alias.setdefault(norm(n), sp)
    for r in read_tsv(DATA / "name_mapping.tsv"):
        ictv = (r.get("ICTV_Name") or "").strip()
        if ictv in species:
            for k in ("Lookup_Key", "Common_Name", "Abbreviation"):
                if (r.get(k) or "").strip():
                    alias.setdefault(norm(r.get(k)), ictv)
    return species, alias


def section(text: str, title: str) -> str:
    mo = re.search(r"#{2,4}\s*" + title + r".*?(?=\n#{2,4}\s|\Z)", text, re.S | re.I)
    if not mo:
        return ""
    body = re.sub(r"^#{2,4}.*?\n", "", mo.group(0), count=1)
    body = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", body)
    body = re.sub(r"[*_`>#]", "", body)
    return re.sub(r"\s+", " ", body).strip()


def dpv_no(text: str) -> str:
    m = re.search(r"DPV\s+NO:\s*(\d+)", text[:4000], re.I)
    return m.group(1) if m else ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit", default=str(DEFAULT_AUDIT))
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    audit = Path(args.audit).resolve()
    outdir = Path(args.out).resolve() if args.out else ROOT / "src/tools/coverage_audit" / "out" / "supplement"
    outdir.mkdir(parents=True, exist_ok=True)

    species, alias = build_alias()
    rows = {r["ictv_name"]: r for r in read_tsv(audit / "coverage_matrix.tsv")}

    facts, no_vector = [], []
    for path in sorted(DPV_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        head = text[:12000]
        m = re.search(r"Species:\s*([^|\n]+)", head)
        name = m.group(1).strip() if m else path.stem.replace("_", " ")
        sp = alias.get(norm(name), "")
        if not sp:
            ac = re.search(r"Acronym:\s*([^\n|]+)", head)
            if ac:
                sp = alias.get(norm(ac.group(1)), "")
        if not sp or sp not in rows:
            continue
        row = rows[sp]
        no = dpv_no(text)
        url = ("https://www.dpvweb.net/dpv/showdpv/?dpvno=%s" % no) if no else ""
        for dim, title in SECTION_RE.items():
            body = section(text, title)
            if not body:
                continue
            gap = (not str(row.get("has_symptom") or "0") == "1") if dim == "symptom" else (
                str(row.get("gap_" + dim) or "0") == "1")
            if not gap:
                continue
            value, quote = "", ""
            if dim == "vector":
                vm = VECTOR_RE.search(body)
                value = vm.group(1).strip() if vm else ""
                quote = body[:500]
            elif dim == "geo":
                cm = COUNTRY_HINT.findall(body)
                value = "; ".join(dict.fromkeys(cm)) if cm else ""
                quote = body[:500]
            elif dim == "symptom":
                value = body[:300]
                quote = body[:500]
            else:
                value = body[:300]
                quote = body[:500]
            if not value and not quote:
                continue
            facts.append({
                "species": sp, "family": row.get("family") or "", "dimension": dim,
                "value": value, "quote": quote[:800], "source_url": url,
                "dpv_file": path.name, "dpv_no": no,
                "evidence_status": "candidate", "batch": "dpv_text_20261118",
            })
            if dim == "vector" and NO_VECTOR_RE.search(body):
                nm = NO_VECTOR_RE.search(body)
                start = max(0, nm.start() - 120)
                no_vector.append({
                    "species": sp, "family": row.get("family") or "",
                    "quote": body[start:start + 500],
                    "source_url": url, "dpv_file": path.name, "dpv_no": no,
                    "next_action": "mark_transmission_none",
                })

    write_tsv(outdir / "dpv_facts.tsv",
              ["species", "family", "dimension", "value", "quote", "source_url",
               "dpv_file", "dpv_no", "evidence_status", "batch"], facts)
    write_tsv(outdir / "dpv_no_vector.tsv",
              ["species", "family", "quote", "source_url", "dpv_file", "dpv_no",
               "next_action"], no_vector)
    summary = {
        "dpv_files": len(list(DPV_DIR.glob("*.md"))),
        "facts": len(facts),
        "facts_by_dim": {d: sum(1 for f in facts if f["dimension"] == d)
                         for d in SECTION_RE},
        "no_vector": len(no_vector),
        "notes": [
            "只收审计记为缺口的维度；symptom 用 has_symptom=0。",
            "quote 是 DPV 正文片段，source_url 用 DPV NO 拼 dpvweb 链接；无 NO 时留空。",
            "no_vector 是明确否定证据，不能当 vector 关系入库，应写 transmission_mode=none。",
        ],
    }
    (outdir / "dpv_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
