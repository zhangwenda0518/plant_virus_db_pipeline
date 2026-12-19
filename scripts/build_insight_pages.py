# -*- coding: utf-8 -*-
"""Build front-end data for /statistics/coverage/ and /evidence/.

Inputs (read-only):
  src/tools/coverage_audit/out/coverage_matrix.tsv
  src/tools/coverage_audit/out/coverage_summary.json
  src/tools/coverage_audit/out/deepseek/extracted_assertions.tsv
  src/tools/coverage_audit/out/deepseek/facts_reconciled.tsv
  src/tools/coverage_audit/out/deepseek/needs_review.tsv
  src/tools/coverage_audit/out/facts_applied.tsv
  src/tools/coverage_audit/out/facts_detection_pending.tsv

Outputs:
  data/site/coverage_matrix.json   lean per-species matrix for the browser
  data/site/coverage_summary.json  aggregate counts + dimension definitions
  data/site/evidence.json          unified candidate-evidence records (beta)
  data/site/evidence_summary.json  status/category counts

The evidence page is deliberately labelled beta: these are LLM-extracted
candidates with rule checks, not independently validated facts. Excluded or
review-flagged records are retained so the audit trail is visible.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "src/tools/coverage_audit", "out")
DOC_DATA = os.path.join(ROOT, "data", "site")

COVERAGE_TSV = os.path.join(OUT, "coverage_matrix.tsv")
COVERAGE_SUMMARY = os.path.join(OUT, "coverage_summary.json")
EXTRACTED = os.path.join(OUT, "deepseek", "extracted_assertions.tsv")
EXTRACTED_P2 = os.path.join(OUT, "deepseek_p2", "extracted_assertions.tsv")
RECONCILED = os.path.join(OUT, "deepseek", "facts_reconciled.tsv")
NEEDS_REVIEW = os.path.join(OUT, "deepseek", "needs_review.tsv")
APPLIED = os.path.join(OUT, "facts_applied.tsv")
PENDING = os.path.join(OUT, "facts_detection_pending.tsv")

# Dimensions shown on the coverage page. `flag` is the gap column in the
# matrix (1 = missing); `present` decides the per-species badge.
DIMENSIONS = [
    dict(key="sequence", label_en="Sequence", label_zh="序列", flag="gap_seq"),
    dict(key="complete", label_en="Complete genome", label_zh="完整基因组", flag=None),
    dict(key="host", label_en="Host range", label_zh="宿主", flag="gap_host"),
    dict(key="vector", label_en="Vector", label_zh="介体", flag="gap_vector"),
    dict(key="primer", label_en="Primer", label_zh="引物", flag="gap_primer"),
    dict(key="structure", label_en="Structure", label_zh="结构", flag="gap_structure"),
    dict(key="photo", label_en="Photo", label_zh="照片", flag="gap_photo"),
    dict(key="symptom", label_en="Symptom text", label_zh="症状描述", flag=None),
    dict(key="dpv", label_en="DPV entry", label_zh="DPV 词条", flag="gap_dpv"),
    dict(key="literature", label_en="Literature", label_zh="文献", flag="gap_literature"),
]

DEFAULT_SEMANTICS = {
    "version": "20261118",
    "purpose": "区分「数据库里有条目」和「条目里真的有数据」；旧列保留原义，新列用于缺口统计。",
    "legacy_columns": {
        "has_vector": "1 = 病毒-介体合并库有该物种条目，含空占位；原义不变。",
        "gap_vector": "1 = 合并库中没有该物种条目；原义不变。",
        "has_symptom": "1 = symptom_table.json 有策展条目或 crosswalk 标记；原义不变。",
        "gap_structure": "1 = 没有任何蛋白结构记录；原义不变。",
    },
    "new_columns": {
        "vector_status": "vector_taxon / placeholder / absent；placeholder=有合并库条目但 vectors 与 relationships 都为空。",
        "has_vector_taxon": "1 = vector_status=vector_taxon。",
        "gap_vector_taxon": "1 = 没有真实介体分类单元（placeholder 或 absent）。",
        "structure_applicable": "0 = Pospiviroidae/Avsunviroidae/Tolecusatellitidae/Alphasatellitidae，其余 1。",
        "gap_structure_applicable": "1 = gap_structure=1 且 structure_applicable=1。",
        "symptom_candidate": "1 = data/site/symptom_supplement.json 中通过 evidence_ok 质检的候选；原始 harvest patch 仅作 fallback。",
        "symptom_candidate_confidence": "候选记录的最高置信度(high/medium)；空=无候选。",
        "symptom_candidate_n": "候选记录 evidence 句子数之和。",
        "symptom_candidate_needs_review": "1 = data/site/symptom_supplement_needs_review.json 中 evidence_ok=false 的候选，需人工/LLM 复核。",
        "symptom_candidate_needs_review_n": "待复核候选 evidence 句子数之和。",
    },
    "count_interpretation": {
        "vector": "报介体缺口用 has_vector_taxon / gap_vector_taxon，has_vector 会低估缺口。",
        "structure": "报结构缺口用 gap_structure_applicable。",
        "symptom": "has_symptom 与 symptom_candidate 是两套来源，不可相加。",
        "literature": "has_literature / n_papers 只表示 AI 结构化文献；n_epmc / has_epmc 是 Europe PMC 题录命中，两者独立。",
    },
    "scope": "新列不参与 missing_dims / priority_score。",
}

COVERAGE_FIELDS = [
    "ictv_name", "family", "genus", "ncbi_names",
    "ref_records", "ref_complete", "n_full", "n_complete",
    "n_hosts_metadata", "n_hosts_curated", "n_countries", "year_min", "year_max",
    "has_vector", "n_vector_rel", "n_vector_hosts", "vector_sources",
    "primers_count", "primer_types", "structure_proteins", "structure_sources",
    "photos_count", "has_photo", "has_symptom", "has_dpv", "n_papers",
    "n_epmc", "has_epmc", "epmc_top_pmid", "epmc_top_doi",
    "in_pamirdb", "missing_dims", "priority_score",
    "gap_seq", "gap_host", "gap_vector", "gap_primer", "gap_structure",
    "gap_photo", "gap_dpv", "gap_literature", "gap_geo", "gap_meta",
    "host_domain", "host_source", "plant_scope",
    # 20261118 口径修正列；旧 TSV 缺少这些列时按 0/空填充
    "vector_status", "has_vector_taxon", "gap_vector_taxon",
    "structure_applicable", "gap_structure_applicable",
    "symptom_candidate", "symptom_candidate_confidence", "symptom_candidate_n",
    "symptom_candidate_needs_review", "symptom_candidate_needs_review_n",
    # 20261122 缺失语义 v3 列（字符串；旧 TSV 缺列时填空串）
    "host_absence", "host_confidence", "host_scope",
    "vector_absence", "vector_confidence", "vector_scope",
    "symptom_absence", "symptom_confidence", "symptom_scope",
    "structure_absence", "structure_confidence", "structure_scope",
]

INT_FIELDS = {
    "ref_records", "ref_complete", "n_full", "n_complete", "n_hosts_metadata",
    "n_hosts_curated", "n_countries", "year_min", "year_max", "has_vector",
    "n_vector_rel", "n_vector_hosts", "primers_count", "structure_proteins",
    "photos_count", "has_photo", "has_symptom", "has_dpv", "n_papers",
    "n_epmc", "has_epmc",
    "in_pamirdb", "missing_dims",
    "gap_seq", "gap_host", "gap_vector", "gap_primer", "gap_structure",
    "gap_photo", "gap_dpv", "gap_literature", "gap_geo", "gap_meta",
    "has_vector_taxon", "gap_vector_taxon",
    "structure_applicable", "gap_structure_applicable",
    "symptom_candidate", "symptom_candidate_n",
    "symptom_candidate_needs_review", "symptom_candidate_needs_review_n",
}
FLOAT_FIELDS = {"priority_score"}

# 20261118 新增口径列；用于判断输入 TSV 是否已经带新口径
V2_FIELDS = (
    "vector_status", "has_vector_taxon", "gap_vector_taxon",
    "structure_applicable", "gap_structure_applicable",
    "symptom_candidate", "symptom_candidate_confidence", "symptom_candidate_n",
    "symptom_candidate_needs_review", "symptom_candidate_needs_review_n",
)

# 20261122 缺失语义 v3：每个维度 3 列，共 12 列。
V3_DIMS = ("host", "vector", "symptom", "structure")
V3_SUFFIXES = ("absence", "confidence", "scope")
V3_FIELDS = tuple("%s_%s" % (dim, suffix)
                  for dim in V3_DIMS for suffix in V3_SUFFIXES)
V3_ABSENCE_ORDER = ("", "not_curated", "not_characterised", "not_applicable")
V3_CONFIDENCE_ORDER = ("established", "probable", "contested", "unknown")
V3_SCOPE_ORDER = ("species", "genus", "family", "unknown")

DEFAULT_SEMANTICS_V3 = {
    "version": "20261122",
    "purpose": ("把「我们库里没收录」（not_curated）、「源数据明确未表征」"
                "（not_characterised）、「生物学上不适用」（not_applicable）分开。"),
    "dimensions": {
        dim: {
            "columns": ["%s_absence" % dim, "%s_confidence" % dim, "%s_scope" % dim],
            "decision_order": [
                "direct species record -> established",
                "metadata / literature-only / medium candidate -> probable",
                "needs_review candidate or source conflict -> contested",
                "no data -> unknown + not_curated",
            ],
            "conservative_default": "not_curated + unknown + unknown",
            "legacy_relation": ("旧列原义不变；新列不参与 missing_dims / "
                                "priority_score。"),
        }
        for dim in V3_DIMS
    },
    "scope_note": ("not_curated 是我们的缺口；not_characterised 是源明确未表征；"
                   "not_applicable 是生物学上不适用。空字符串表示该维度有数据。"),
    "count_note": ("absence_kind_counts 的空字符串键 '' 表示该维度有数据；"
                   "每个维度的计数之和 = matrix_rows。"),
}


def read_tsv(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        yield from csv.DictReader(fh, delimiter="\t")


def norm(value):
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def clean(value, limit=None):
    text = re.sub(r"\s+", " ", (value or "").strip())
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def as_int(value):
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None


def as_float(value):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def write_json(path, payload):
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
    print("wrote %s (%.1f KB)" % (os.path.relpath(path, ROOT), os.path.getsize(path) / 1024.0))


def v3_counts(rows, suffix, order):
    """Per-dimension value counts for the 20261122 semantics v3 columns."""
    out = {}
    for dim in V3_DIMS:
        key = "%s_%s" % (dim, suffix)
        counter = Counter((r.get(key) or "") for r in rows)
        dim_counts = {value: counter.pop(value, 0) for value in order}
        dim_counts.update(counter)
        out[dim] = dim_counts
    return out


# ---------------------------------------------------------------------------
# Plant-virus name index (for the "plant scope" flag on evidence records)
# ---------------------------------------------------------------------------

def load_plant_names():
    names = set()

    def add(value):
        for token in re.split(r"[;|,，、]", value or ""):
            t = norm(token).strip(" .")
            if len(t) > 2 and not t.isdigit():
                names.add(t)

    for path, cols in [
        (COVERAGE_TSV, ("ictv_name", "ncbi_names")),
        (os.path.join(DOC_DATA, "species_crosswalk.tsv"), ("ictv_name", "ncbi_names")),
        (os.path.join(DOC_DATA, "name_mapping.tsv"), ("Lookup_Key", "ICTV_Name", "Common_Name", "Abbreviation")),
    ]:
        if not os.path.exists(path):
            continue
        for row in read_tsv(path):
            for col in cols:
                add(row.get(col))
    print("plant name index: %d names" % len(names))
    return names


# ---------------------------------------------------------------------------
# Evidence
# ---------------------------------------------------------------------------

STATUS_RANK = {"extracted": 1, "reconciled": 2, "needs_review": 3, "pending": 4, "applied": 5}
STATUS_ORDER = ["applied", "pending", "needs_review", "reconciled", "extracted"]


def evidence_key(rec):
    raw = "|".join([
        norm(rec.get("species")), norm(rec.get("dimension")), norm(rec.get("fact_type")),
        norm(rec.get("value"))[:240], norm(rec.get("source_url")), norm(rec.get("quote"))[:240],
    ])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def new_record(species, dimension, fact_type, value, quote, source_url, source_title="", **kw):
    rec = {
        "id": "",
        "species": clean(species),
        "dimension": clean(dimension) or "unknown",
        "fact_type": clean(fact_type) or "unknown",
        "value": clean(value, 600),
        "quote": clean(quote, 1200),
        "source_url": clean(source_url, 500),
        "source_title": clean(source_title, 500),
        "authority": clean(kw.get("authority")),
        "confidence": clean(kw.get("confidence")),
        "confidence_score": as_float(kw.get("rerank")),
        "taxon": clean(kw.get("taxon")),
        "host_status": clean(kw.get("host_status")),
        "vector_taxon": clean(kw.get("vector_taxon")),
        "transmission_mode": clean(kw.get("transmission_mode")),
        "method": clean(kw.get("method")),
        "target_gene": clean(kw.get("target_gene")),
        "strategy": clean(kw.get("strategy")),
        "evidence_type": clean(kw.get("evidence_type")),
        "review_status": clean(kw.get("review_status")),
        "review_reasons": clean(kw.get("review_reasons")),
        "recon_note": clean(kw.get("recon_note")),
        "status": kw.get("status", "extracted"),
        "origin": kw.get("origin", ""),
        "review_flagged": bool(clean(kw.get("review_reasons"))),
        "reconciled": bool(clean(kw.get("recon_note"))),
        "check_species_in_quote": clean(kw.get("species_in_quote")),
        "check_value_in_quote": clean(kw.get("value_in_quote")),
        "check_value_cover": as_float(kw.get("value_cover")),
        "check_dimension": clean(kw.get("dim_check")),
        "check_structure": clean(kw.get("struct_check")),
        "detection_strength": clean(kw.get("detection_strength")),
        "in_plant_scope": False,
    }
    rec["id"] = "PVE-" + evidence_key(rec)[:10].upper()
    return rec


def merge_record(base, incoming, plant_names):
    """Merge duplicate candidates, keeping the highest curation status."""
    rank_old = STATUS_RANK.get(base.get("status"), 0)
    rank_new = STATUS_RANK.get(incoming.get("status"), 0)
    for key, value in incoming.items():
        if key in ("id", "status", "origin"):
            continue
        if value not in (None, "", [], {}) and not base.get(key):
            base[key] = value
    if incoming.get("review_reasons"):
        old = base.get("review_reasons") or ""
        if incoming["review_reasons"] not in old:
            base["review_reasons"] = (old + "; " + incoming["review_reasons"]).strip("; ")
        base["review_flagged"] = True
    if incoming.get("recon_note"):
        old = base.get("recon_note") or ""
        if incoming["recon_note"] not in old:
            base["recon_note"] = (old + "; " + incoming["recon_note"]).strip("; ")
        base["reconciled"] = True
    if rank_new > rank_old:
        base["status"] = incoming["status"]
        base["origin"] = incoming.get("origin") or base.get("origin")
    base["in_plant_scope"] = norm(base.get("species")) in plant_names
    return base


def build_evidence(plant_names):
    records = {}

    def add(rec):
        key = evidence_key(rec)
        if key in records:
            merge_record(records[key], rec, plant_names)
        else:
            rec["in_plant_scope"] = norm(rec.get("species")) in plant_names
            records[key] = rec

    source_counts = {}
    if os.path.exists(EXTRACTED):
        n = 0
        for row in read_tsv(EXTRACTED):
            rec = new_record(
                row.get("species"), row.get("dimension"), row.get("fact_type"), row.get("value"),
                row.get("quote"), row.get("source_url"), row.get("source_title"),
                taxon=row.get("taxon"), host_status=row.get("host_status"),
                vector_taxon=row.get("vector_taxon"), transmission_mode=row.get("transmission_mode"),
                method=row.get("method"), target_gene=row.get("target_gene"), strategy=row.get("strategy"),
                evidence_type=row.get("evidence_type"), authority=row.get("authority"),
                rerank=row.get("rerank"), confidence=row.get("confidence"),
                review_status=row.get("review_status"), review_reasons=row.get("review_reasons"),
                species_in_quote=row.get("species_in_quote"), value_in_quote=row.get("value_in_quote"),
                value_cover=row.get("value_cover"), dim_check=row.get("dim_check"),
                struct_check=row.get("struct_check"), detection_strength=row.get("detection_strength"),
                status="extracted", origin="extracted_assertions.tsv",
            )
            add(rec)
            n += 1
        source_counts["extracted_assertions"] = n

    if os.path.exists(EXTRACTED_P2):
        n = 0
        for row in read_tsv(EXTRACTED_P2):
            review = (row.get("review_status") or "").strip().lower()
            status = "needs_review" if review in ("need_review", "needs_review") else "extracted"
            rec = new_record(
                row.get("species"), row.get("dimension"), row.get("fact_type"), row.get("value"),
                row.get("quote"), row.get("source_url"), row.get("source_title"),
                taxon=row.get("taxon"), host_status=row.get("host_status"),
                vector_taxon=row.get("vector_taxon"), transmission_mode=row.get("transmission_mode"),
                method=row.get("method"), target_gene=row.get("target_gene"), strategy=row.get("strategy"),
                evidence_type=row.get("evidence_type"), authority=row.get("authority"),
                rerank=row.get("rerank"), confidence=row.get("confidence"),
                review_status=review, review_reasons=row.get("review_reasons"),
                species_in_quote=row.get("species_in_quote"), value_in_quote=row.get("value_in_quote"),
                value_cover=row.get("value_cover"), dim_check=row.get("dim_check"),
                struct_check=row.get("struct_check"), detection_strength=row.get("detection_strength"),
                status=status, origin="deepseek_p2/extracted_assertions.tsv",
            )
            add(rec)
            n += 1
        source_counts["extracted_assertions_p2"] = n

    if os.path.exists(RECONCILED):
        n = 0
        for row in read_tsv(RECONCILED):
            rec = new_record(
                row.get("species"), row.get("dimension"), row.get("fact_type"), row.get("value"),
                row.get("quote"), row.get("source_url"), row.get("source_title"),
                taxon=row.get("taxon"), host_status=row.get("host_status"),
                vector_taxon=row.get("vector_taxon"), transmission_mode=row.get("transmission_mode"),
                method=row.get("method"), target_gene=row.get("target_gene"), strategy=row.get("strategy"),
                evidence_type=row.get("evidence_type"), authority=row.get("authority"),
                rerank=row.get("rerank"), confidence=row.get("confidence"),
                review_status="reconciled", recon_note=row.get("recon_note"),
                species_in_quote=row.get("species_in_quote"), value_in_quote=row.get("value_in_quote"),
                value_cover=row.get("value_cover"), dim_check=row.get("dim_check"),
                struct_check=row.get("struct_check"), detection_strength=row.get("detection_strength"),
                status="reconciled", origin="facts_reconciled.tsv",
            )
            add(rec)
            n += 1
        source_counts["reconciled"] = n

    if os.path.exists(NEEDS_REVIEW):
        n = 0
        for row in read_tsv(NEEDS_REVIEW):
            rec = new_record(
                row.get("species"), row.get("dimension"), row.get("fact_type"), row.get("value"),
                row.get("quote"), row.get("source_url"), row.get("source_title"),
                taxon=row.get("taxon"), host_status=row.get("host_status"),
                vector_taxon=row.get("vector_taxon"), transmission_mode=row.get("transmission_mode"),
                method=row.get("method"), target_gene=row.get("target_gene"), strategy=row.get("strategy"),
                evidence_type=row.get("evidence_type"), authority=row.get("authority"),
                rerank=row.get("rerank"), confidence=row.get("confidence"),
                review_status=row.get("review_status") or "need_review",
                review_reasons=row.get("review_reasons"),
                species_in_quote=row.get("species_in_quote"), value_in_quote=row.get("value_in_quote"),
                value_cover=row.get("value_cover"), dim_check=row.get("dim_check"),
                struct_check=row.get("struct_check"), detection_strength=row.get("detection_strength"),
                status="needs_review", origin="needs_review.tsv",
            )
            add(rec)
            n += 1
        source_counts["needs_review"] = n

    if os.path.exists(APPLIED):
        n = 0
        for row in read_tsv(APPLIED):
            vector = row.get("Vector")
            mode = row.get("Virus Transmission Mode")
            value = vector or mode or ""
            if vector and mode:
                value = "%s · %s" % (vector, mode)
            rec = new_record(
                row.get("Virus Name"), "vector", row.get("evidence_kind") or "transmission",
                value, row.get("quote"), row.get("source_url"), "",
                vector_taxon=vector, transmission_mode=mode,
                evidence_type=row.get("evidence_kind"), authority=row.get("evidence_status"),
                recon_note=row.get("recon_note"), status="applied",
                origin="facts_applied.tsv",
            )
            rec["applied_batch"] = clean(row.get("source_batch"))
            add(rec)
            n += 1
        source_counts["applied"] = n

    if os.path.exists(PENDING):
        n = 0
        for row in read_tsv(PENDING):
            rec = new_record(
                row.get("species"), row.get("dimension"), row.get("fact_type"), row.get("value"),
                row.get("quote"), row.get("source_url"), row.get("source_title"),
                taxon=row.get("taxon"), host_status=row.get("host_status"),
                vector_taxon=row.get("vector_taxon"), transmission_mode=row.get("transmission_mode"),
                method=row.get("method"), target_gene=row.get("target_gene"), strategy=row.get("strategy"),
                evidence_type=row.get("evidence_type"), authority=row.get("authority"),
                rerank=row.get("rerank"), confidence=row.get("confidence"),
                review_status=row.get("review_status"), review_reasons=row.get("review_reasons"),
                recon_note=row.get("recon_note"),
                species_in_quote=row.get("species_in_quote"), value_in_quote=row.get("value_in_quote"),
                value_cover=row.get("value_cover"), dim_check=row.get("dim_check"),
                struct_check=row.get("struct_check"), detection_strength=row.get("detection_strength"),
                status="pending", origin="facts_detection_pending.tsv",
            )
            add(rec)
            n += 1
        source_counts["pending"] = n

    def source_kind(url):
        u = (url or "").lower()
        if "pubmed.ncbi.nlm.nih.gov" in u:
            return "PubMed"
        if "eppo.int" in u:
            return "EPPO"
        if "doi.org" in u:
            return "DOI"
        if "wur.nl" in u:
            return "WUR"
        return "Other" if u else "None"

    for rec in records.values():
        rec["in_plant_scope"] = norm(rec.get("species")) in plant_names
        rec["source_kind"] = source_kind(rec.get("source_url"))
        pmid = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", rec.get("source_url") or "")
        rec["pmid"] = pmid.group(1) if pmid else ""
        doi = re.search(r"10\.\d{4,9}/[^\s\"<>]+", (rec.get("source_url") or "") + " " + (rec.get("source_title") or ""))
        rec["doi"] = doi.group(0).rstrip(".,;)") if doi else ""

    rows = sorted(
        records.values(),
        key=lambda r: (STATUS_ORDER.index(r["status"]) if r["status"] in STATUS_ORDER else 99,
                       norm(r.get("species")), -(r.get("confidence_score") or 0)),
    )
    by_status = Counter(r["status"] for r in rows)
    by_dimension = Counter(r["dimension"] for r in rows)
    by_confidence = Counter(r["confidence"] or "unknown" for r in rows)
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total": len(rows),
        "plant_scope": sum(1 for r in rows if r.get("in_plant_scope")),
        "by_status": dict(by_status),
        "by_dimension": dict(by_dimension),
        "by_confidence": dict(by_confidence),
        "review_flagged": sum(1 for r in rows if r.get("review_flagged")),
        "reconciled": sum(1 for r in rows if r.get("reconciled")),
        "source_counts": source_counts,
        "beta": True,
        "ontology": {
            "version": "preview-0.1",
            "categories": [
                "Detection & Surveillance", "Transmission & Vector", "Experimental Infection",
                "Functional Mechanism", "Genomic Evolution",
            ],
            "note": "Preview mapping for the plant-virus evidence layer; not yet a released ontology.",
        },
        "interpretation": (
            "Records are LLM-extracted candidates with rule checks and, where available, curator flags. "
            "Inclusion means the quoted source supports the extracted claim; it does not mean the claim was "
            "independently reproduced. Always verify the quote and the linked source."
        ),
    }
    return rows, summary


# ---------------------------------------------------------------------------
# Coverage
# ---------------------------------------------------------------------------

def build_coverage(evidence_rows):
    if not os.path.exists(COVERAGE_TSV):
        raise SystemExit("missing %s" % COVERAGE_TSV)
    evidence_by_species = Counter(norm(r.get("species")) for r in evidence_rows)
    rows = []
    present_fields = set()
    for raw in read_tsv(COVERAGE_TSV):
        if not present_fields:
            present_fields = set(raw.keys())
        rec = {}
        for field in COVERAGE_FIELDS:
            if field not in raw:
                # 旧版 TSV 没有新口径列：整型按 0、文本按空串，保证页面可构建
                rec[field] = 0 if field in INT_FIELDS else ""
                continue
            value = raw.get(field)
            if field in INT_FIELDS:
                rec[field] = as_int(value)
            elif field in FLOAT_FIELDS:
                rec[field] = as_float(value)
            else:
                rec[field] = clean(value)
        rec["evidence_count"] = evidence_by_species.get(norm(rec.get("ictv_name")), 0)
        present = []
        if (rec.get("n_full") or 0) > 0:
            present.append("sequence")
        if (rec.get("n_complete") or 0) > 0:
            present.append("complete")
        if (rec.get("n_hosts_curated") or 0) > 0 or (rec.get("n_hosts_metadata") or 0) > 0:
            present.append("host")
        vector_present = rec.get("has_vector_taxon")
        if vector_present is None:
            vector_present = rec.get("has_vector")
        if (vector_present or 0) == 1:
            present.append("vector")
        if (rec.get("primers_count") or 0) > 0:
            present.append("primer")
        if (rec.get("structure_proteins") or 0) > 0:
            present.append("structure")
        if (rec.get("photos_count") or 0) > 0:
            present.append("photo")
        if (rec.get("has_symptom") or 0) == 1:
            present.append("symptom")
        if (rec.get("has_dpv") or 0) == 1:
            present.append("dpv")
        if (rec.get("n_papers") or 0) > 0:
            present.append("literature")
        rec["dims_present"] = present
        rec["n_dims_present"] = len(present)
        if rec.get("priority_score") is not None:
            rec["priority_score"] = round(rec["priority_score"], 1)
        rows.append(rec)
    rows.sort(key=lambda r: (-(r.get("priority_score") or 0), norm(r.get("ictv_name"))))

    v2_available = all(field in present_fields for field in V2_FIELDS)
    v3_available = all(field in present_fields for field in V3_FIELDS)
    summary = {}
    if os.path.exists(COVERAGE_SUMMARY):
        with open(COVERAGE_SUMMARY, encoding="utf-8") as fh:
            summary = json.load(fh)
    # 审计 summary 已带 semantics / gap_counts_v2 时原样保留；
    # 旧 summary 或字段缺失时按矩阵补齐，供 /statistics/coverage/ 页面直接读取。
    if not isinstance(summary.get("semantics"), dict) or not summary["semantics"]:
        summary["semantics"] = DEFAULT_SEMANTICS
    if not isinstance(summary.get("gap_counts_v2"), dict) or not summary["gap_counts_v2"]:
        if v2_available:
            summary["gap_counts_v2"] = {
                "gap_vector_taxon": sum(
                    1 for r in rows if (r.get("has_vector_taxon") or 0) != 1),
                "gap_structure_applicable": sum(
                    1 for r in rows if (r.get("gap_structure_applicable") or 0) == 1),
                "gap_symptom_candidate": sum(
                    1 for r in rows if (r.get("symptom_candidate") or 0) != 1),
            }
        else:
            # 旧 TSV 没有新口径列：只能从旧列给出保守边界，并显式标注
            summary["gap_counts_v2"] = {
                "gap_vector_taxon": sum(
                    1 for r in rows if (r.get("has_vector") or 0) != 1),
                "gap_structure_applicable": sum(
                    1 for r in rows if (r.get("gap_structure") or 0) == 1),
                "gap_symptom_candidate": sum(
                    1 for r in rows if (r.get("has_symptom") or 0) != 1),
                "legacy_tsv": True,
                "note": ("输入 TSV 不含 20261118 新口径列；这里只是用旧列推导的边界"
                         "（vector/symptom 为下界，structure 为上界），不能当作正式缺口数。"),
            }
    if not isinstance(summary.get("vector_status_counts"), dict) or not summary["vector_status_counts"]:
        if v2_available:
            status_counts = Counter(r.get("vector_status") or "absent" for r in rows)
        else:
            status_counts = Counter({"unknown": len(rows)})
        summary["vector_status_counts"] = dict(status_counts)
    # 20261122 缺失语义 v3：审计 summary 已有则原样透传；旧输入按矩阵补齐/标注。
    for key, suffix, order in (
            ("absence_kind_counts", "absence", V3_ABSENCE_ORDER),
            ("confidence_counts", "confidence", V3_CONFIDENCE_ORDER),
            ("scope_counts", "scope", V3_SCOPE_ORDER)):
        if not isinstance(summary.get(key), dict) or not summary[key]:
            summary[key] = (v3_counts(rows, suffix, order) if v3_available
                            else {dim: {} for dim in V3_DIMS})
    if not v3_available:
        summary["semantics_v3_legacy_tsv"] = True
    if not isinstance(summary.get("semantics_v3"), dict) or not summary["semantics_v3"]:
        summary["semantics_v3"] = DEFAULT_SEMANTICS_V3
    summary.update({
        "generated_at": summary.get("generated_at") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "matrix_rows": len(rows),
        "plant_scope_true": sum(1 for r in rows if str(r.get("plant_scope")) == "1"),
        "dimensions": DIMENSIONS,
        "evidence_total": len(evidence_rows),
        "coverage_definition": (
            "A dimension is marked present when the current snapshot has at least one record of that type. "
            "A missing flag means not found in this snapshot, not proof that the data does not exist."
        ),
        "coverage_definition_v2": (
            "用新口径读缺口请优先看 has_vector_taxon / gap_vector_taxon、"
            "gap_structure_applicable、symptom_candidate；"
            "has_vector 与 gap_vector 保留旧义（库内是否有条目，含空占位）。"
        ),
        "coverage_definition_v3": (
            "缺口分三类：not_curated = 本库未收录（我们的缺口）；"
            "not_characterised = 源数据明确未表征（unknown/unresolved/not determined）；"
            "not_applicable = 生物学上不适用（当前仅 structure 的类病毒/卫星病毒）。"
            "空字符串 = 该维度有数据。新列不参与 missing_dims / priority_score。"
        ),
    })
    return rows, summary


def main():
    os.makedirs(DOC_DATA, exist_ok=True)
    plant_names = load_plant_names()
    evidence_rows, evidence_summary = build_evidence(plant_names)
    coverage_rows, coverage_summary = build_coverage(evidence_rows)

    write_json(os.path.join(DOC_DATA, "evidence.json"), evidence_rows)
    write_json(os.path.join(DOC_DATA, "evidence_summary.json"), evidence_summary)
    write_json(os.path.join(DOC_DATA, "coverage_matrix.json"), coverage_rows)
    write_json(os.path.join(DOC_DATA, "coverage_summary.json"), coverage_summary)

    print("evidence: %d records (%s)" % (len(evidence_rows), dict(evidence_summary["by_status"])))
    print("coverage: %d species, %d plant-scope evidence" % (len(coverage_rows), evidence_summary["plant_scope"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
