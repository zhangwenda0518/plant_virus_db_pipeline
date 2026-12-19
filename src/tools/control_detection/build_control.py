# -*- coding: utf-8 -*-
"""Build the control & detection seed layer from local, verifiable data only.

Outputs
-------
data/site/control_index.json            (compact, for API / static page)
src/tools/control_detection/data/control_index.json   (readable copy, same content)

What this script does *not* do
------------------------------
- No network requests (gd.eppo.int is not fetched in this phase).
- No method record is inferred from a name, a photo, a symptom or a transmission
  mode. Every record points at a concrete local row and carries its evidence
  class, so the consumer can down-weight design-level or keyword-level rows.

Inputs (all read-only)
----------------------
data/site/eppo_gallery.json                              EPPO taxon <-> photo
src/tools/virus_photos/eppo_virus_photos.tsv                    code-set cross-check
data/site/outbreak_context.json                          event status notes
src/tools/coverage_audit/out/assertions/assertions_detection.tsv  detection evidence
src/tools/coverage_audit/out/assertions/assertions_management.tsv  management snippets
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))

EPPO_JSON = os.path.join(ROOT, "data", "site", "eppo_gallery.json")
EPPO_TSV = os.path.join(ROOT, "src/tools/virus_photos", "eppo_virus_photos.tsv")
OUTBREAK = os.path.join(ROOT, "data", "site", "outbreak_context.json")
DETECTION = os.path.join(ROOT, "src/tools/coverage_audit", "out", "assertions",
                         "assertions_detection.tsv")
MANAGEMENT = os.path.join(ROOT, "src/tools/coverage_audit", "out", "assertions",
                          "assertions_management.tsv")
PRIMER_REF = "data/site/primers/primer_reference.tsv"

PUB_PATH = os.path.join(ROOT, "data", "site", "control_index.json")
MOD_DIR = os.path.join(ROOT, "src/tools/control_detection", "data")
MOD_PATH = os.path.join(MOD_DIR, "control_index.json")

EPPO_TAXON_URL = "https://gd.eppo.int/taxon/{code}"

# ---------------------------------------------------------------------------
# PVDCDB 12-category vocabulary, fixed order.
# ---------------------------------------------------------------------------
VOCABULARY = [
    ("quarantine", "Quarantine", "检疫"),
    ("certification", "Certification", "认证"),
    ("inspection", "Inspection", "检验"),
    ("diagnostic_protocol", "Diagnostic protocol", "诊断协议"),
    ("pcr_rt_pcr", "PCR / RT-PCR", "PCR/RT-PCR"),
    ("elisa", "ELISA", "ELISA"),
    ("serology", "Serology", "血清学"),
    ("visual_inspection", "Visual inspection", "目视检查"),
    ("sampling", "Sampling", "取样"),
    ("sequencing", "Sequencing", "测序"),
    ("vector_control", "Vector control", "媒介控制"),
    ("pathway_risk_control", "Pathway risk control", "途径风险控制"),
]

# Raw `method` values that name a method family present in the 12 categories.
# Values not listed here are deliberately left unmapped (see stats.unmapped_*).
RAW_METHOD_MAP = {
    "PCR": "pcr_rt_pcr",
    "qPCR": "pcr_rt_pcr",
    "RT-PCR": "pcr_rt_pcr",
    "multiplex PCR": "pcr_rt_pcr",
    "digital PCR": "pcr_rt_pcr",
    "TILED": "pcr_rt_pcr",       # tiled primer design, in silico
    "DEGENERATE": "pcr_rt_pcr",  # degenerate primer design, in silico
    "HTS": "sequencing",
    "ELISA": "elisa",
    "immunocapture": "serology",
}

# Methods that exist locally but have no slot in PVDCDB's 12 labels.
UNMAPPED_METHODS = {
    "hybridization", "dot blot", "microarray", "biological indexing",
    "RPA", "LAMP", "CRISPR detection", "lateral flow",
}

# DPV review prose -> category, only when the prose really mentions the assay.
DPV_TEXT_RULES = [
    ("elisa", re.compile(r"ELISA|enzyme-linked", re.I)),
    ("serology", re.compile(r"antiser|precipitin|serolog", re.I)),
    ("pcr_rt_pcr", re.compile(r"\bRT-PCR\b|\bPCR\b")),
    ("sequencing", re.compile(r"sequenc", re.I)),
]

# Strict rule for the only management rows that describe vector control.
MGMT_VERB = re.compile(r"抑制|防治|防控|控制|熏蒸|消毒|诱杀|驱避|杀灭")
MGMT_TARGET = re.compile(r"蚜|粉虱|线虫|蓟马|叶蝉|飞虱|媒介|传毒|介体|螨")

EVENT_PRIORITY = [
    "quarantine", "interception", "alert", "emerging_alert", "first_report",
    "outbreak", "eradication", "regulation", "official_report", "report",
    "new_host", "horizon_scan",
]


def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _clean(text, limit=400):
    if not text:
        return ""
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text[:limit]


def _clean_quote(text, limit=400):
    """Flatten a DPV prose paragraph and drop markdown link/citation noise."""
    if not text:
        return ""
    text = re.sub(r"\[([^\]]+)\]\(#[^)]+\)", r"\1", str(text))  # [x](#ref1) -> x
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut + " …"


def _pmid_url(reference):
    ref = (reference or "").strip()
    if ref.isdigit():
        return f"https://pubmed.ncbi.nlm.nih.gov/{ref}/"
    return None


def collect_eppo_taxa():
    """Return (taxa by code, photo row count)."""
    gallery = _load_json(EPPO_JSON)
    by_code = {}
    photos = Counter()
    for row in gallery:
        code = (row.get("code") or "").strip()
        if not code:
            continue
        photos[code] += 1
        if code not in by_code:
            by_code[code] = {
                "virus": (row.get("virus") or row.get("virus_ictv") or "").strip(),
                "virus_common": (row.get("virus_latin") or "").strip(),
                "eppo_code": code,
                "eppo_url": EPPO_TAXON_URL.format(code=code),
            }
    return by_code, photos, len(gallery)


def cross_check_codes(taxa):
    """Assert the TSV mirror carries exactly the same EPPO code set."""
    if not os.path.exists(EPPO_TSV):
        return {"tsv_rows": 0, "same_code_set": None}
    codes = set()
    rows = 0
    with open(EPPO_TSV, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            rows += 1
            code = (row.get("eppo_code") or "").strip()
            if code:
                codes.add(code)
    return {
        "tsv_rows": rows,
        "tsv_codes": len(codes),
        "same_code_set": codes == set(taxa),
    }


def collect_status_notes(taxa):
    """Attach outbreak-layer status notes by exact ICTV-name match only."""
    if not os.path.exists(OUTBREAK):
        return {}, 0
    events = _load_json(OUTBREAK)
    name_to_code = {}
    for code, taxon in taxa.items():
        key = taxon["virus"].strip().lower()
        if key:
            name_to_code.setdefault(key, code)

    per_code = defaultdict(list)
    for ev in events:
        name = (ev.get("virus_ictv_name") or "").strip().lower()
        code = name_to_code.get(name)
        if not code:
            continue
        per_code[code].append(ev)

    notes = {}
    for code, evs in per_code.items():
        seen = set()
        picked = []
        for ev in sorted(evs, key=lambda e: (e.get("date") or "", e.get("event_id") or ""),
                         reverse=True):
            etype = (ev.get("event_type") or "").strip()
            key = (etype, ev.get("date") or "", ev.get("source_id") or "")
            if key in seen:
                continue
            seen.add(key)
            picked.append(ev)
        # Stable sort: event-type priority first, recency order preserved inside it.
        picked.sort(key=lambda e: (
            EVENT_PRIORITY.index(e.get("event_type"))
            if e.get("event_type") in EVENT_PRIORITY else len(EVENT_PRIORITY)
        ))
        parts = []
        for ev in picked[:3]:
            parts.append("{etype} {date} ({source}, status={status})".format(
                etype=(ev.get("event_type") or "event"),
                date=(ev.get("date") or "n.d."),
                source=(ev.get("source_name") or ev.get("source_id") or "unknown"),
                status=(ev.get("status") or "unknown"),
            ))
        note = "Local outbreak layer: " + "; ".join(parts)
        if len(picked) > 3:
            note += f"; +{len(picked) - 3} more"
        notes[code] = note
    return notes, len(per_code)


def build_detection_records(taxa):
    """Turn detection assertions into graded records; never invent a category."""
    if not os.path.exists(DETECTION):
        return [], {"scanned": 0, "mapped": 0, "unmapped": 0}

    name_to_code = {}
    for code, taxon in taxa.items():
        key = taxon["virus"].strip().lower()
        if key:
            name_to_code.setdefault(key, code)

    design = defaultdict(Counter)       # species -> raw method -> n
    literature = []                     # individual keyword-level rows
    review = {}                         # (species, category) -> dict
    unmapped = Counter()
    skipped_empty = 0
    scanned = mapped = 0

    with open(DETECTION, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            scanned += 1
            species = (row.get("species") or "").strip()
            method = (row.get("method") or "").strip()
            etype = (row.get("evidence_type") or "").strip()
            detail = row.get("detail") or ""
            reference = (row.get("reference") or "").strip()
            if not species:
                continue

            if etype == "in_silico_design":
                if method in RAW_METHOD_MAP:
                    design[species][method] += 1
                    mapped += 1
                elif method:
                    unmapped[method] += 1

            elif etype == "literature_text":
                category = RAW_METHOD_MAP.get(method)
                if not category:
                    if method:
                        unmapped[method] += 1
                    continue
                if not detail.strip():
                    # No title/abstract text captured: nothing to quote, skip.
                    skipped_empty += 1
                    continue
                mapped += 1
                literature.append({
                    "virus": species,
                    "method_category": category,
                    "method_label": method,
                    "action_text": _clean(detail, 300),
                    "evidence_class": "literature_title_keyword",
                    "confidence": "keyword_match",
                    "n_evidence": 1,
                    "reference": reference or None,
                    "url": _pmid_url(reference),
                    "quote_supports_method": method.lower() in detail.lower(),
                    "evidence_note": (
                        "Method label extracted as a keyword hit from the paper "
                        "title/abstract; not verified against the assay actually run. "
                        "quote_supports_method says whether the quoted text itself "
                        "contains the method token."
                    ),
                })

            elif etype == "review_text":
                cats = [cat for cat, rx in DPV_TEXT_RULES if rx.search(detail)]
                if not cats:
                    continue
                for category in cats:
                    mapped += 1
                    key = (species, category)
                    if key not in review:
                        review[key] = {
                            "virus": species,
                            "method_category": category,
                            "method_label": "text mention (DPV review)",
                            "action_text": _clean_quote(detail, 400),
                            "evidence_class": "review_text_keyword",
                            "confidence": "review_text",
                            "n_evidence": 0,
                            "reference": reference or "DPV",
                            "url": None,
                            "quote_supports_method": True,
                            "evidence_note": (
                                "Assay mentioned in DPV descriptive prose; the "
                                "paragraph is quoted, no protocol is implied."
                            ),
                        }
                    review[key]["n_evidence"] += 1

    records = []
    for species, method_counts in design.items():
        total = sum(method_counts.values())
        records.append({
            "virus": species,
            "method_category": "pcr_rt_pcr",
            "method_label": "primer/probe design (" + ", ".join(
                f"{m}={n}" for m, n in sorted(method_counts.items())) + ")",
            "action_text": (
                "In-silico PCR/qPCR primer or probe design output for this taxon; "
                f"{total} design row(s) in {PRIMER_REF}."
            ),
            "evidence_class": "in_silico_design",
            "confidence": "design_only",
            "n_evidence": total,
            "reference": PRIMER_REF,
            "url": None,
            "quote_supports_method": None,
            "evidence_note": (
                "Design-level only: the primers exist as designed sequences, not "
                "as a wet-lab validated or EPPO-adopted diagnostic protocol."
            ),
        })
    records.extend(literature)
    records.extend(review.values())

    for rec in records:
        rec["eppo_code"] = name_to_code.get(rec["virus"].strip().lower())

    return records, {
        "scanned": scanned,
        "mapped": mapped,
        "unmapped": sum(unmapped.values()),
        "skipped_empty_detail": skipped_empty,
        "unmapped_by_method": dict(sorted(unmapped.items())),
    }


def build_management_records(taxa):
    """Only the strict verb+vector-target rows become vector-control records."""
    if not os.path.exists(MANAGEMENT):
        return [], 0
    name_to_code = {}
    for code, taxon in taxa.items():
        key = taxon["virus"].strip().lower()
        if key:
            name_to_code.setdefault(key, code)

    records = []
    scanned = 0
    with open(MANAGEMENT, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            scanned += 1
            strategy = (row.get("strategy") or "").strip()
            if not (MGMT_VERB.search(strategy) and MGMT_TARGET.search(strategy)):
                continue
            species = (row.get("species") or "").strip()
            reference = (row.get("reference") or "").strip()
            records.append({
                "virus": species,
                "eppo_code": name_to_code.get(species.lower()),
                "method_category": "vector_control",
                "method_label": "vector control (literature fragment)",
                "action_text": _clean(strategy, 300),
                "evidence_class": "literature_fragment",
                "confidence": "fragment",
                "n_evidence": 1,
                "reference": reference or None,
                "url": _pmid_url(reference),
                "quote_supports_method": True,
                "evidence_note": (
                    "Single literature fragment; extracted as strategy text, not "
                    "as a validated control recommendation."
                ),
            })
    return records, scanned


def coverage_level(records):
    if not records:
        return "none"
    classes = {r["confidence"] for r in records}
    if "review_text" in classes:
        return "review_text"
    if "keyword_match" in classes:
        return "literature_keyword"
    if "fragment" in classes:
        return "literature_fragment"
    if "design_only" in classes:
        return "design_only"
    return "unknown"


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    taxa, photos, gallery_rows = collect_eppo_taxa()
    tsv_check = cross_check_codes(taxa)
    status_notes, codes_with_events = collect_status_notes(taxa)
    records, det_stats = build_detection_records(taxa)
    mgmt_records, mgmt_scanned = build_management_records(taxa)
    records.extend(mgmt_records)

    records.sort(key=lambda r: (
        str(r.get("virus", "")).lower(),
        r.get("method_category", ""),
        r.get("evidence_class", ""),
        str(r.get("reference") or ""),
    ))
    for i, rec in enumerate(records, 1):
        rec["record_id"] = f"PVDB-M{i:06d}"

    by_cat = {key: [] for key, _, _ in VOCABULARY}
    for rec in records:
        by_cat.setdefault(rec["method_category"], []).append(rec)

    vocabulary = []
    for key, label_en, label_zh in VOCABULARY:
        rows = by_cat.get(key, [])
        vocabulary.append({
            "key": key,
            "label_en": label_en,
            "label_zh": label_zh,
            "records": len(rows),
            "records_design_only": sum(
                1 for r in rows if r["evidence_class"] == "in_silico_design"),
            "records_quote_supported": sum(
                1 for r in rows if r.get("quote_supports_method") is True),
            "records_unverified_keyword": sum(
                1 for r in rows
                if r["evidence_class"] == "literature_title_keyword"
                and r.get("quote_supports_method") is False),
            "viruses": len({r["virus"] for r in rows}),
            "coverage_level": coverage_level(rows),
            "evidence_classes": sorted({r["evidence_class"] for r in rows}),
        })

    taxa_rows = []
    for code in sorted(taxa):
        taxon = dict(taxa[code])
        note = status_notes.get(code)
        if note:
            taxon["status_notes"] = note
        taxon["photos"] = photos[code]
        taxa_rows.append(taxon)

    stats = {
        "viruses_with_eppo_code": len(taxa),
        "rows": len(records),
        "eppo_gallery_photo_rows": gallery_rows,
        "eppo_photo_codes": tsv_check.get("tsv_codes"),
        "photo_code_sets_match": tsv_check.get("same_code_set"),
        "records_with_eppo_code": sum(1 for r in records if r.get("eppo_code")),
        "records_without_eppo_code": sum(1 for r in records if not r.get("eppo_code")),
        "literature_keyword_records": sum(
            1 for r in records if r["evidence_class"] == "literature_title_keyword"),
        "literature_keyword_quote_supports_method": sum(
            1 for r in records
            if r["evidence_class"] == "literature_title_keyword"
            and r.get("quote_supports_method")),
        "literature_keyword_quote_unsupported": sum(
            1 for r in records
            if r["evidence_class"] == "literature_title_keyword"
            and r.get("quote_supports_method") is False),
        "records_quote_supported": sum(
            1 for r in records if r.get("quote_supports_method") is True),
        "records_design_only": sum(
            1 for r in records if r["evidence_class"] == "in_silico_design"),
        "viruses_in_records": len({r["virus"] for r in records}),
        "viruses_in_records_with_eppo_code": len({
            r["virus"] for r in records if r.get("eppo_code")}),
        "categories_covered": sum(1 for v in vocabulary if v["records"]),
        "categories_total": len(VOCABULARY),
        "by_category": {v["key"]: {
            "records": v["records"],
            "records_design_only": v["records_design_only"],
            "records_quote_supported": v["records_quote_supported"],
            "records_unverified_keyword": v["records_unverified_keyword"],
            "viruses": v["viruses"],
            "coverage_level": v["coverage_level"],
        } for v in vocabulary},
        "detection_rows_scanned": det_stats.get("scanned", 0),
        "detection_rows_mapped": det_stats.get("mapped", 0),
        "detection_rows_unmapped": det_stats.get("unmapped", 0),
        "detection_rows_skipped_empty_detail": det_stats.get("skipped_empty_detail", 0),
        "detection_unmapped_by_method": det_stats.get("unmapped_by_method", {}),
        "management_rows_scanned": mgmt_scanned,
        "management_rows_mapped": len(mgmt_records),
        "taxa_with_status_notes": len(status_notes),
        "taxa_with_outbreak_events": codes_with_events,
    }

    out = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {
            "eppo_taxa": "data/site/eppo_gallery.json",
            "eppo_photo_crosscheck": "src/tools/virus_photos/eppo_virus_photos.tsv",
            "outbreak_events": "data/site/outbreak_context.json",
            "detection_assertions": (
                "src/tools/coverage_audit/out/assertions/assertions_detection.tsv"
            ),
            "management_assertions": (
                "src/tools/coverage_audit/out/assertions/assertions_management.tsv"
            ),
            "primer_design": PRIMER_REF,
            "not_used_as_method_evidence": [
                "data/site/symptom_table.json (symptoms, not methods)",
                "src/knowledge/symptom_harvest/out/verified/quarantine_deepseek.jsonl "
                "(symptoms; no quarantine flag)",
                "data/site/antivirals.json (antiviral compounds, not control methods)",
                "src/tools/coverage_audit/out/assertions/assertions_vector.tsv "
                "(transmission mode, not vector control)",
            ],
            "gap_fill_plan": [
                "EPPO PM 7 series (diagnostic protocols)",
                "EPPO PM 3 series (phytosanitary procedures)",
                "EPPO PM 9 series (national regulatory control systems)",
                "EPPO PM 4 series (certification schemes)",
                "EPPO GD datasheet pages: /taxon/{CODE}/datasheet",
            ],
        },
        "id_scheme": "PVDB-M + 6 digits, stable within one build",
        "vocabulary": vocabulary,
        "stats": stats,
        "taxa": taxa_rows,
        "records": records,
    }

    os.makedirs(os.path.dirname(PUB_PATH), exist_ok=True)
    os.makedirs(MOD_DIR, exist_ok=True)
    for path, indent, separators in (
        (PUB_PATH, None, (",", ":")),
        (MOD_PATH, 1, None),
    ):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=indent,
                      separators=separators, sort_keys=True)
        os.replace(tmp, path)

    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
