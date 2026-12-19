# -*- coding: utf-8 -*-
"""Merge the EPPO datasheet extraction into the control & detection layer.

Inputs
------
data/site/control_index.json            base layer (7,188 records, PVDB-M ids)
data/site/control_eppo_datasheet.json   optional parallel-agent extraction
                                        (records + stats.by_category)

Outputs
-------
data/site/control_index_v2.json         merged layer (canonical)
src/tools/control_detection/data/control_index_v2.json   byte-identical copy
src/tools/control_detection/data/merge_audit.tsv         first 200 merged rows (audit)

Rules
-----
* New record ids continue the PVDB-M sequence: existing max + 1.
* Dedup key = (virus, method_category, first 80 chars of action_text), compared
  case/whitespace-insensitively. Base records are never dropped; a datasheet row
  that collides with an existing base/datasheet row is counted and skipped.
* Datasheet rows carry evidence_class='datasheet_quote' and keep their confidence
  (official_status | sentence_quote). An explicit official_status evidence_class
  is preserved as well.
* Category coverage_level rank (low -> high):
    none < design_only < literature_fragment < literature_keyword
         < review_text < datasheet_quote < official_status
  (datasheet_quote is therefore above review_text, as required; official_status
  is the highest tier.)
* The datasheet file is optional: when it is absent (or unparseable) the output
  is still written, with stats.datasheet_records = 0, empty
  stats.by_datasheet_category and datasheet_merge.status = missing|invalid.

The script is idempotent: re-running always rebuilds from the base layer, so ids
do not shift between runs unless the base layer or the datasheet changed.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import py_compile
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
BASE_PATH = os.path.join(ROOT, "data", "site", "control_index.json")
DATASHEET_PATH = os.path.join(ROOT, "data", "site", "control_eppo_datasheet.json")
OUT_PATH = os.path.join(ROOT, "data", "site", "control_index_v2.json")
MOD_OUT_PATH = os.path.join(ROOT, "src/tools/control_detection", "data", "control_index_v2.json")
AUDIT_TSV = os.path.join(ROOT, "src/tools/control_detection", "data", "merge_audit.tsv")

BASE_REL = "data/site/control_index.json"
DATASHEET_REL = "data/site/control_eppo_datasheet.json"
OUT_REL = "data/site/control_index_v2.json"

# PVDCDB 12-category vocabulary, fixed order (mirrors build_control.py).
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
CATEGORY_KEYS = [k for k, _, _ in VOCABULARY]
LABEL_BY_KEY = {k: en for k, en, _ in VOCABULARY}

# Aliases seen in hand-written / agent-written category fields.
CATEGORY_ALIASES = {
    "pcr": "pcr_rt_pcr", "rt-pcr": "pcr_rt_pcr", "qpcr": "pcr_rt_pcr",
    "pcr/rt-pcr": "pcr_rt_pcr", "pcr / rt-pcr": "pcr_rt_pcr",
    "diagnostic protocol": "diagnostic_protocol",
    "visual inspection": "visual_inspection",
    "pathway risk control": "pathway_risk_control",
    "vector control": "vector_control",
    "quarantine": "quarantine", "certification": "certification",
    "inspection": "inspection", "elisa": "elisa", "serology": "serology",
    "sampling": "sampling", "sequencing": "sequencing",
}

# Higher rank wins in coverage_level.
CONFIDENCE_RANK = {
    "official_status": 6,
    "datasheet_quote": 5,   # also used when evidence_class says datasheet_quote
    "review_text": 4,
    "keyword_match": 3,
    "fragment": 2,
    "design_only": 1,
}
LEVEL_BY_RANK = {
    6: "official_status",
    5: "datasheet_quote",
    4: "review_text",
    3: "literature_keyword",
    2: "literature_fragment",
    1: "design_only",
    0: "none",
}
DATASHEET_CONFIDENCES = {"official_status", "sentence_quote"}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm(text):
    return " ".join(str(text or "").split()).strip().lower()


def _clean(text, limit=None):
    value = " ".join(str(text or "").split()).strip()
    if limit and len(value) > limit:
        value = value[:limit].rstrip()
    return value


def _dedup_key(rec):
    return (
        _norm(rec.get("virus")),
        _norm(rec.get("method_category")),
        _norm(rec.get("action_text"))[:80],
    )


def _canonical_category(value):
    raw = _norm(value)
    if not raw:
        return None
    if raw in CATEGORY_KEYS:
        return raw
    if raw in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[raw]
    # label forms such as "PCR / RT-PCR" are already covered; try slugging
    slug = raw.replace("/", "_").replace("-", "_").replace(" ", "_")
    return slug if slug in CATEGORY_KEYS else None


def _coverage_level(records):
    """Highest confidence tier present; datasheet_quote outranks review_text."""
    best = 0
    for rec in records:
        cls = _norm(rec.get("evidence_class"))
        conf = _norm(rec.get("confidence"))
        if cls == "official_status" or conf == "official_status":
            rank = CONFIDENCE_RANK["official_status"]
        elif cls == "datasheet_quote":
            rank = CONFIDENCE_RANK["datasheet_quote"]
        else:
            rank = CONFIDENCE_RANK.get(conf, 0)
        if rank > best:
            best = rank
    return LEVEL_BY_RANK.get(best, "none")


def _is_datasheet_record(rec):
    return (_norm(rec.get("evidence_class")) in ("datasheet_quote", "official_status")
            or _norm(rec.get("confidence")) in DATASHEET_CONFIDENCES)


def _record_summary(rows):
    """Per-category counters shared by stats.by_category and vocabulary."""
    classes = {r.get("evidence_class") for r in rows}
    return {
        "records": len(rows),
        "records_design_only": sum(
            1 for r in rows if r.get("evidence_class") == "in_silico_design"),
        "records_quote_supported": sum(
            1 for r in rows if r.get("quote_supports_method") is True),
        "records_unverified_keyword": sum(
            1 for r in rows
            if r.get("evidence_class") == "literature_title_keyword"
            and r.get("quote_supports_method") is False),
        "datasheet_records": sum(1 for r in rows if _is_datasheet_record(r)),
        "official_status_records": sum(
            1 for r in rows
            if _norm(r.get("confidence")) == "official_status"
            or _norm(r.get("evidence_class")) == "official_status"),
        "viruses": len({r.get("virus") for r in rows if r.get("virus")}),
        "coverage_level": _coverage_level(rows),
        "evidence_classes": sorted(x for x in classes if x),
    }


def _atomic_write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp_",
                               suffix=os.path.splitext(path)[1] or ".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _next_id_number(records):
    best = 0
    for rec in records:
        rid = str(rec.get("record_id") or "")
        if rid.startswith("PVDB-M"):
            try:
                best = max(best, int(rid[6:]))
            except ValueError:
                continue
    return best


# ---------------------------------------------------------------------------
# datasheet normalisation
# ---------------------------------------------------------------------------

def _normalise_datasheet_record(raw, index):
    """Return (record_without_id, skip_reason)."""
    if not isinstance(raw, dict):
        return None, "not_an_object"
    virus = _clean(raw.get("virus") or raw.get("virus_name") or raw.get("species"))
    action = _clean(raw.get("action_text") or raw.get("quote_text")
                    or raw.get("evidence_quote") or raw.get("sentence"))
    category = _canonical_category(
        raw.get("method_category") or raw.get("category") or raw.get("method_key"))
    if not virus:
        return None, "missing_virus"
    if not action:
        return None, "missing_action_text"
    if not category:
        return None, "unknown_category"
    evidence_class = _norm(raw.get("evidence_class")) or "datasheet_quote"
    if evidence_class not in ("datasheet_quote", "official_status"):
        evidence_class = "datasheet_quote"
    confidence = _norm(raw.get("confidence")) or (
        "official_status" if evidence_class == "official_status" else "sentence_quote")
    if confidence in ("sentence", "quote", "quote_sentence"):
        confidence = "sentence_quote"
    if confidence not in DATASHEET_CONFIDENCES:
        # keep the upstream value but flag it in the merge counters elsewhere
        confidence = confidence or "sentence_quote"
    quote_section = _clean(raw.get("quote_section") or raw.get("section"))
    method_label = _clean(raw.get("method_label") or raw.get("method")) or LABEL_BY_KEY[category]
    url = _clean(raw.get("url") or raw.get("source_url"))
    eppo_code = _clean(raw.get("eppo_code") or raw.get("code")) or None
    note = "EPPO datasheet quote"
    if quote_section:
        note += " (section: %s)" % quote_section
    note += "; official source text, no protocol or efficacy claim implied."
    if evidence_class == "official_status" or confidence == "official_status":
        note = "EPPO official regulatory status"
        if quote_section:
            note += " (section: %s)" % quote_section
        note += "; status statement from the datasheet, not an assay result."
    rec = {
        "record_id": None,
        "virus": virus,
        "eppo_code": eppo_code,
        "method_category": category,
        "method_label": method_label,
        "action_text": action,
        "evidence_class": evidence_class,
        "confidence": confidence,
        "quote_supports_method": True,
        "reference": DATASHEET_REL,
        "url": url or None,
        "n_evidence": 1,
        "evidence_note": note,
        "source_row": index,
        "quote_section": quote_section or None,
    }
    return rec, None


def _datasheet_confidence_counts(records):
    return dict(Counter(r.get("confidence") for r in records))


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def build():
    if not os.path.exists(BASE_PATH):
        raise SystemExit("missing base layer: %s" % BASE_PATH)

    base = _load_json(BASE_PATH)
    base_records = list(base.get("records") or [])
    base_stats = dict(base.get("stats") or {})
    seen = {_dedup_key(r) for r in base_records}
    base_max = _next_id_number(base_records)

    datasheet_present = os.path.exists(DATASHEET_PATH)
    datasheet_status = "missing"
    datasheet_doc = None
    datasheet_in_count = 0
    datasheet_input_stats = {}
    datasheet_error = None
    if datasheet_present:
        try:
            datasheet_doc = _load_json(DATASHEET_PATH)
            raw_rows = datasheet_doc.get("records")
            if raw_rows is None:
                raw_rows = datasheet_doc.get("items") or []
            if not isinstance(raw_rows, list):
                raise ValueError("records is not a list")
            datasheet_in_count = len(raw_rows)
            datasheet_input_stats = dict(datasheet_doc.get("stats") or {})
            datasheet_status = "merged"
        except (ValueError, OSError) as exc:
            datasheet_doc = None
            datasheet_status = "invalid"
            datasheet_error = "%s: %s" % (type(exc).__name__, exc)
            raw_rows = []
    else:
        raw_rows = []

    skipped = Counter()
    new_records = []
    for idx, raw in enumerate(raw_rows):
        rec, reason = _normalise_datasheet_record(raw, idx)
        if reason:
            skipped[reason] += 1
            continue
        key = _dedup_key(rec)
        if key in seen:
            skipped["duplicate"] += 1
            continue
        seen.add(key)
        new_records.append(rec)

    # Deterministic order for the new block; ids are assigned after sorting so a
    # re-run over the same inputs produces the same PVDB-M numbers.
    new_records.sort(key=lambda r: (
        _norm(r.get("virus")), r.get("method_category") or "",
        _norm(r.get("action_text"))[:80]))
    for i, rec in enumerate(new_records, 1):
        rec["record_id"] = "PVDB-M%06d" % (base_max + i)

    all_records = base_records + new_records

    # ---- per-category aggregates -----------------------------------------
    by_cat_rows = {k: [] for k in CATEGORY_KEYS}
    for rec in all_records:
        cat = rec.get("method_category")
        if cat in by_cat_rows:
            by_cat_rows[cat].append(rec)

    by_category = {}
    vocabulary = []
    for key, label_en, label_zh in VOCABULARY:
        rows = by_cat_rows[key]
        summary = _record_summary(rows)
        by_category[key] = summary
        vocabulary.append({
            "key": key,
            "label_en": label_en,
            "label_zh": label_zh,
            "records": summary["records"],
            "records_design_only": summary["records_design_only"],
            "records_quote_supported": summary["records_quote_supported"],
            "records_unverified_keyword": summary["records_unverified_keyword"],
            "datasheet_records": summary["datasheet_records"],
            "viruses": summary["viruses"],
            "coverage_level": summary["coverage_level"],
            "evidence_classes": summary["evidence_classes"],
        })

    # ---- stats ------------------------------------------------------------
    stats = dict(base_stats)
    stats.update({
        "rows": len(all_records),
        "viruses_in_records": len({r.get("virus") for r in all_records if r.get("virus")}),
        "records_with_eppo_code": sum(1 for r in all_records if r.get("eppo_code")),
        "records_without_eppo_code": sum(1 for r in all_records if not r.get("eppo_code")),
        "viruses_in_records_with_eppo_code": len({
            r.get("virus") for r in all_records
            if r.get("eppo_code") and r.get("virus")}),
        "records_design_only": sum(
            1 for r in all_records if r.get("evidence_class") == "in_silico_design"),
        "records_quote_supported": sum(
            1 for r in all_records if r.get("quote_supports_method") is True),
        "literature_keyword_records": sum(
            1 for r in all_records
            if r.get("evidence_class") == "literature_title_keyword"),
        "literature_keyword_quote_supports_method": sum(
            1 for r in all_records
            if r.get("evidence_class") == "literature_title_keyword"
            and r.get("quote_supports_method") is True),
        "literature_keyword_quote_unsupported": sum(
            1 for r in all_records
            if r.get("evidence_class") == "literature_title_keyword"
            and r.get("quote_supports_method") is False),
        "categories_covered": sum(1 for v in vocabulary if v["records"]),
        "categories_total": len(VOCABULARY),
        "by_category": by_category,
        "datasheet_records": len(new_records),
        "by_datasheet_category": {
            key: sum(1 for r in new_records if r.get("method_category") == key)
            for key in CATEGORY_KEYS
        },
        "datasheet_records_in_file": datasheet_in_count,
        "datasheet_file_status": datasheet_status,
    })

    sources = dict(base.get("sources") or {})
    if datasheet_present:
        sources["eppo_datasheet"] = DATASHEET_REL
    sources["layer"] = {
        "positioning": (
            "Control & detection: management measures (quarantine, certification, "
            "inspection, sampling, pathway risk control) and detection methods "
            "(PCR/RT-PCR, ELISA, serology, sequencing, visual inspection, vector "
            "control). Not drugs or antiviral treatment."),
        "not_used_as_method_evidence": list(
            (base.get("sources") or {}).get("not_used_as_method_evidence") or []),
    }

    first_id = new_records[0]["record_id"] if new_records else None
    last_id = new_records[-1]["record_id"] if new_records else None
    merge_block = {
        "base_file": BASE_REL,
        "base_generated": base.get("generated"),
        "base_records": len(base_records),
        "datasheet_file": DATASHEET_REL,
        "datasheet_status": datasheet_status,
        "datasheet_present": datasheet_present,
        "datasheet_records_in_file": datasheet_in_count,
        "datasheet_records_merged": len(new_records),
        "datasheet_duplicates_dropped": skipped.get("duplicate", 0),
        "datasheet_skipped": {
            "missing_virus": skipped.get("missing_virus", 0),
            "missing_action_text": skipped.get("missing_action_text", 0),
            "unknown_category": skipped.get("unknown_category", 0),
            "not_an_object": skipped.get("not_an_object", 0),
        },
        "datasheet_confidence_counts": _datasheet_confidence_counts(new_records),
        "new_record_id_range": [first_id, last_id] if first_id else None,
        "datasheet_input_stats_by_category": datasheet_input_stats.get("by_category"),
        "datasheet_error": datasheet_error,
        "dedup_key": "(virus, method_category, first 80 chars of action_text)",
        "coverage_rank": [
            "none", "design_only", "literature_fragment", "literature_keyword",
            "review_text", "datasheet_quote", "official_status"],
        "note": (
            "Datasheet file not produced; v2 is the base layer with datasheet counts "
            "zeroed and the merge block recording the degraded run."
            if datasheet_status == "missing" else
            "Datasheet records merged with evidence_class=datasheet_quote, confidence "
            "carried from the extraction (official_status | sentence_quote)."
            if datasheet_status == "merged" else
            "Datasheet file present but unparseable; v2 is the base layer unchanged."
        ),
    }

    out = {
        "generated": _now(),
        "base_generated": base.get("generated"),
        "id_scheme": base.get("id_scheme") or "PVDB-M + 6 digits, stable within one build",
        "records": all_records,
        "sources": sources,
        "stats": stats,
        "taxa": base.get("taxa") or [],
        "vocabulary": vocabulary,
        "datasheet_merge": merge_block,
    }

    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    _atomic_write(OUT_PATH, text)
    _atomic_write(MOD_OUT_PATH, text)

    # ---- 200-row TSV audit ------------------------------------------------
    cols = ["record_id", "source", "virus", "eppo_code", "method_category",
            "method_label", "evidence_class", "confidence",
            "quote_supports_method", "n_evidence", "action_text",
            "evidence_note", "reference", "url"]
    os.makedirs(os.path.dirname(AUDIT_TSV), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(AUDIT_TSV),
                               prefix=".tmp_", suffix=".tsv")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
            writer.writerow(cols)
            for rec in all_records[:200]:
                writer.writerow([
                    rec.get("record_id", ""),
                    "datasheet" if _is_datasheet_record(rec) else "base",
                    rec.get("virus", ""),
                    rec.get("eppo_code") or "",
                    rec.get("method_category", ""),
                    rec.get("method_label", ""),
                    rec.get("evidence_class", ""),
                    rec.get("confidence", ""),
                    "" if rec.get("quote_supports_method") is None
                    else ("true" if rec.get("quote_supports_method") else "false"),
                    rec.get("n_evidence", ""),
                    _clean(rec.get("action_text"), 400),
                    _clean(rec.get("evidence_note"), 400),
                    rec.get("reference", ""),
                    rec.get("url") or "",
                ])
        os.replace(tmp, AUDIT_TSV)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise

    return out, merge_block


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    out, merge = build()
    stats = out["stats"]
    print("[merge_control] base=%d datasheet_status=%s in_file=%d merged=%d dup=%d"
          % (merge["base_records"], merge["datasheet_status"],
             merge["datasheet_records_in_file"], merge["datasheet_records_merged"],
             merge["datasheet_duplicates_dropped"]))
    print("[merge_control] rows=%d viruses=%d categories_covered=%d/%d datasheet_records=%d"
          % (stats["rows"], stats["viruses_in_records"], stats["categories_covered"],
             stats["categories_total"], stats["datasheet_records"]))
    print("[merge_control] output: %s (+ module copy) audit: %s"
          % (OUT_REL, os.path.relpath(AUDIT_TSV, ROOT).replace("\\", "/")))
    for key, row in stats["by_category"].items():
        print("  %-22s rec=%-5d vir=%-5d ds=%-4d cov=%s"
              % (key, row["records"], row["viruses"], row["datasheet_records"],
                 row["coverage_level"]))
    try:
        py_compile.compile(os.path.abspath(__file__), doraise=True)
        print("[merge_control] py_compile OK")
    except py_compile.PyCompileError as exc:
        print("[merge_control] py_compile FAILED: %s" % exc)
        raise


if __name__ == "__main__":
    main()
