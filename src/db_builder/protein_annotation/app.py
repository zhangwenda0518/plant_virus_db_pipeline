#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""src/db_builder/protein_annotation — Plant-virus protein function & domain annotation browser.

Flask app serving per-CDS Protein Cards (canonical vs verbatim function, domain
architecture, feature strip, evidence table, family context, structure links),
a family browser and a function/domain heatmap.

Data contract (produced by analysis/protein_annotation, Agent B):
    cds_annot.tsv, families.tsv, heatmap.tsv, synonyms.tsv, conflicts.tsv, sign2func.tsv
When those files are absent the loader falls back to sample_data/ generated from
analysis/hyp_protein/F_hyp_annotated.tsv + F_all_cds_annotated.tsv, and every page
shows a SAMPLE DATA banner.

Run:
    python -I src/db_builder/protein_annotation/app.py       # http://127.0.0.1:8150/
Environment:
    PROTEIN_ANN_PORT (default 8150), PROTEIN_ANN_HOST (default 127.0.0.1),
    PROTEIN_ANN_PREFIX (optional mount prefix; nginx may send X-Forwarded-Prefix)
"""
from __future__ import annotations

import csv
import json
import os
import pickle
import re
import sys
from collections import Counter, defaultdict
from urllib.parse import quote

import pandas as pd
from flask import (Flask, abort, jsonify, make_response, render_template, request,
                   send_file, url_for)

sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(MODULE_DIR)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# ── unified project config (additive PROTEIN_ANN_OUTPUTS block) ──────────────
try:
    import config as _project_config
except Exception as _exc:  # pragma: no cover - config.py is part of the repo
    print("WARNING: config.py not importable (%s); using local defaults" % _exc)
    _project_config = None

_DEFAULT_ANN_DIR = os.path.join(ROOT, "analysis", "protein_annotation")
_DEFAULT_OUTPUTS = {
    "cds_annot": os.path.join(_DEFAULT_ANN_DIR, "cds_annot.tsv"),
    "families": os.path.join(_DEFAULT_ANN_DIR, "families.tsv"),
    "heatmap": os.path.join(_DEFAULT_ANN_DIR, "heatmap.tsv"),
    "synonyms": os.path.join(_DEFAULT_ANN_DIR, "synonyms.tsv"),
    "conflicts": os.path.join(_DEFAULT_ANN_DIR, "conflicts.tsv"),
    "sign2func": os.path.join(_DEFAULT_ANN_DIR, "sign2func.tsv"),
    "structures_index": os.path.join(
        ROOT, "src/tools/uniprot_structures", "structures_index.tsv"),
    "hyp_annotated": os.path.join(ROOT, "analysis", "hyp_protein", "F_hyp_annotated.tsv"),
    "all_cds_annotated": os.path.join(ROOT, "analysis", "hyp_protein", "F_all_cds_annotated.tsv"),
    "sample_dir": os.path.join(MODULE_DIR, "sample_data"),
}
OUT = dict(_DEFAULT_OUTPUTS)
if _project_config is not None:
    OUT.update(getattr(_project_config, "PROTEIN_ANN_OUTPUTS", {}) or {})
SAMPLE_DIR = OUT.get("sample_dir") or os.path.join(MODULE_DIR, "sample_data")

TABLE_NAMES = ("cds_annot", "families", "heatmap", "synonyms", "conflicts", "sign2func")
CACHE_VERSION = 2
CACHE_PATH = os.path.join(MODULE_DIR, ".cache", "protein_annotation.pkl")

CONTRACT_COLS = [
    "key", "accession", "protein_id", "species", "genus", "family", "in_42fam",
    "verbatim_function", "canonical_function", "function_source", "function_confidence",
    "domain_architecture", "family_id", "family_size", "family_n_species",
    "family_consensus", "evidence_tier", "ec", "ec_conf", "plddt", "fold_class",
    "tm_score", "structure_orphan", "syn_label", "vm_profile", "conflict",
]

# Older fallback tables use different names; fill contract columns from these.
ALIASES = {
    "protein_id": ("protein_id", "protein", "proteinId"),
    "genus": ("genus",),
    "verbatim_function": ("verbatim_function", "genbank_product", "product", "verbatim"),
    "canonical_function": ("canonical_function", "best_functional_guess",
                           "A1_cluster_propagated"),
    "function_confidence": ("function_confidence", "confidence"),
    "domain_architecture": ("domain_architecture", "domains"),
    "family_size": ("family_size", "cluster_size"),
    "family_n_species": ("family_n_species", "n_species"),
    "family_consensus": ("family_consensus", "consensus_function", "consensus"),
    "ec": ("ec", "FEDKEA_EC"),
    "ec_conf": ("ec_conf", "FEDKEA_conf"),
    "plddt": ("plddt", "pLDDT"),
    "tm_score": ("tm_score", "C1_tm", "STR_tm"),
    "vm_profile": ("vm_profile", "VM_PROFILE"),
    "syn_label": ("syn_label", "SYN_label"),
}

# Skip these in the evidence table: identity/columns already rendered as sections.
EVIDENCE_SKIP = {
    "key", "accession", "protein_id", "species", "genus", "family", "in_42fam",
    "domain_architecture", "vm_profile",
}
EVIDENCE_LABELS = {
    "verbatim_function": "Verbatim function / 原注释",
    "canonical_function": "Canonical function / 归一功能",
    "function_source": "Function source / 功能来源",
    "function_confidence": "Function confidence / 功能置信度",
    "family_id": "Family ID / 家族编号",
    "family_size": "Family size / 家族大小",
    "family_n_species": "Family species / 家族物种数",
    "family_consensus": "Family consensus / 家族共识功能",
    "evidence_tier": "Evidence tier / 证据层级",
    "ec": "EC number / EC 编号",
    "ec_conf": "EC confidence / EC 置信度",
    "plddt": "pLDDT / 结构置信度",
    "fold_class": "Fold class / 折叠类别",
    "tm_score": "TM-score / 折叠相似度",
    "structure_orphan": "Structure orphan / 结构孤儿",
    "syn_label": "Synteny label / 共线性标签",
    "conflict": "Conflict flag / 冲突标记",
}
EVIDENCE_SOURCE = {
    "verbatim_function": "GenBank CDS product",
    "canonical_function": "consensus propagation",
    "function_source": "provenance",
    "function_confidence": "calibrated heuristic",
    "family_id": "cluster family",
    "family_size": "cluster family",
    "family_n_species": "cluster family",
    "family_consensus": "cluster family",
    "evidence_tier": "evidence engine",
    "ec": "FEDKEA / EC prediction",
    "ec_conf": "FEDKEA / EC prediction",
    "plddt": "AlphaFold-style model",
    "fold_class": "Foldseek / structure",
    "tm_score": "Foldseek / structure",
    "structure_orphan": "structure audit",
    "syn_label": "synteny evidence",
    "conflict": "conflict audit",
}

DB_COLORS = {"Pfam": "#4e79a7", "CDD": "#f28e2b", "VOG": "#59a14f", "Other": "#9c755f"}

VM_LABELS = {
    "signal_peptide": ("SP", "信号肽 / signal peptide"),
    "transmembrane": ("TM", "跨膜 / transmembrane"),
    "disordered": ("DIS", "无序 / disordered"),
    "chain_cleave": ("CH", "链切割 / chain cleavage"),
    "disulfide": ("SS", "二硫键 / disulfide"),
    "n_glyco": ("NG", "N-糖基化 / N-glycosylation"),
    "coiled_coil": ("CC", "卷曲螺旋 / coiled-coil"),
    "low_complexity": ("LC", "低复杂度 / low complexity"),
}


# ─────────────────────────────────────────────────────────────────────────────
# Loading
# ─────────────────────────────────────────────────────────────────────────────

def _clean(value):
    if value is None:
        return ""
    s = str(value).strip()
    return "" if s.lower() in ("nan", "none", "null") else s


def read_tsv(path):
    """csv.DictReader-based reader: tolerates missing/extra columns and BOM."""
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        cols = [c for c in (rd.fieldnames or []) if c]
        rows = []
        for raw in rd:
            rows.append({c: _clean(raw.get(c)) for c in cols})
    return rows, cols


def _int(value, default=0):
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return default


def _mode(values):
    s = pd.Series([_clean(v) for v in values])
    s = s[s != ""]
    return s.value_counts().index[0] if len(s) else ""


def _db_for(sig):
    s = (sig or "").strip().lower()
    if s.startswith("pf"):
        return "Pfam"
    if s.startswith("cd"):
        return "CDD"
    if s.startswith(("vog", "vfam")):
        return "VOG"
    return "Other"


def _chosen(name, mode):
    """Real Agent-B file if present; bundled sample file only in sample mode."""
    real = OUT.get(name) or ""
    if mode == "real":
        return real if real and os.path.exists(real) else ""
    sample = os.path.join(SAMPLE_DIR, os.path.basename(real) if real else name + ".tsv")
    return sample if os.path.exists(sample) else ""


def _mode_and_sources():
    real_cds = OUT.get("cds_annot") or ""
    if real_cds and os.path.exists(real_cds):
        mode = "real"
        cds = real_cds
    else:
        cds = os.path.join(SAMPLE_DIR, "cds_annot.tsv")
        mode = "sample"
    if not os.path.exists(cds):
        raise SystemExit(
            "FATAL: no CDS annotation table found. Expected real file %r or sample %r. "
            "Run src/db_builder/protein_annotation/gen_sample.py to build the sample, or wait for "
            "analysis/protein_annotation/cds_annot.tsv." % (real_cds, cds))
    sources = {"cds_annot": cds}
    for name in TABLE_NAMES:
        if name == "cds_annot":
            continue
        sources[name] = _chosen(name, mode)
    return mode, sources


def _cache_key(mode, sources):
    bits = [CACHE_VERSION, mode]
    for name in TABLE_NAMES:
        p = sources.get(name, "")
        if p and os.path.exists(p):
            st = os.stat(p)
            bits.append((name, os.path.basename(p), int(st.st_mtime), st.st_size))
        else:
            bits.append((name, "", 0, 0))
    return pickle.dumps(bits, protocol=4)


def _normalize_records(rows, cols):
    """Map contract columns from aliases, preserve extra columns for evidence."""
    out = []
    for raw in rows:
        rec = dict(raw)
        for target, names in ALIASES.items():
            if rec.get(target):
                continue
            for src in names:
                if src in raw and raw[src]:
                    rec[target] = raw[src]
                    break
        key = rec.get("key", "")
        if not rec.get("protein_id") and "|" in key:
            rec["protein_id"] = key.rsplit("|", 1)[-1]
        if not rec.get("verbatim_function"):
            rec["verbatim_function"] = ""
        if not rec.get("family_id"):
            m = re.search(r"\(cluster\s+(\d+)/(\d+)\)",
                          raw.get("A1_cluster_propagated", ""), flags=re.I)
            if m:
                rec["family_id"] = "cluster_%s" % m.group(1)
                rec.setdefault("family_size", m.group(2))
        for col in CONTRACT_COLS:
            rec.setdefault(col, "")
        out.append(rec)
    return out


def _derive_families(df):
    """Derive families.tsv-equivalent rows from cds_annot when the real file is absent."""
    out = []
    if df.empty:
        return out
    for fid, sub in df.groupby("family_id", sort=False):
        fid = _clean(fid)
        if not fid:
            continue
        cons = _mode(sub["canonical_function"])
        sig = Counter()
        for arch in sub["domain_architecture"]:
            for seg in (arch or "").split(";"):
                seg = seg.strip()
                if seg:
                    sig[seg.split(":", 1)[0].strip()] += 1
        viral = sorted({_clean(v) for v in sub["family"] if _clean(v)})
        genera = sorted({_clean(v) for v in sub["genus"] if _clean(v)})
        exemplar = sub.sort_values("key").iloc[0]
        sizes = pd.to_numeric(sub["family_size"], errors="coerce").dropna()
        out.append({
            "family_id": fid,
            "family_size": str(int(sizes.max()) if len(sizes) else len(sub)),
            "n_species": str(sub["species"].replace("", pd.NA).nunique()),
            "n_genera": str(len(genera)),
            "families": ";".join(viral),
            "consensus_function": cons,
            "top_domains": ";".join("%s(%d)" % (s, n) for s, n in sig.most_common(6)),
            "n_members_hyp": str(int((sub["in_42fam"] == "0").sum())),
            "exemplar_key": _clean(exemplar.get("key", "")),
            "exemplar_accession": _clean(exemplar.get("accession", "")),
            "exemplar_species": _clean(exemplar.get("species", "")),
        })
    out.sort(key=lambda r: (-_int(r["family_size"]), r["family_id"]))
    return out


def _normalize_families(rows):
    out = []
    for raw in rows:
        rec = dict(raw)
        for target, names in {
            "consensus_function": ("consensus_function", "consensus"),
            "families": ("families", "family", "viral_family"),
            "n_genera": ("n_genera", "n_genus"),
        }.items():
            if rec.get(target):
                continue
            for src in names:
                if raw.get(src):
                    rec[target] = raw[src]
                    break
        for col in ("family_id", "family_size", "n_species", "n_genera", "families",
                    "consensus_function", "top_domains", "n_members_hyp",
                    "exemplar_key", "exemplar_accession", "exemplar_species"):
            rec.setdefault(col, "")
        out.append(rec)
    return out


def _enrich_families(fams, df):
    """Attach dominant genus / viral family / n_members from cds rows."""
    if df.empty:
        return fams
    grouped = df[df["family_id"] != ""].groupby("family_id")
    meta = {}
    for fid, sub in grouped:
        meta[fid] = {
            "genus": _mode(sub["genus"]),
            "family": _mode(sub["family"]),
            "n_members": int(len(sub)),
            "n_species": str(sub["species"].replace("", pd.NA).nunique()),
        }
    for f in fams:
        m = meta.get(f["family_id"], {})
        f["genus"] = f.get("genus") or m.get("genus", "")
        f["viral_family"] = f.get("viral_family") or m.get("family", "")
        if not f.get("families") and f["viral_family"]:
            f["families"] = f["viral_family"]
        f["n_members"] = str(m.get("n_members", 0))
        if not f.get("n_species"):
            f["n_species"] = m.get("n_species", "")
    return fams


def _derive_heatmap(rows):
    counts = Counter()
    for r in rows:
        fam, fn = _clean(r.get("family")), _clean(r.get("canonical_function"))
        if not fam or not fn:
            continue
        n = _int(r.get("n"), 1) or 1
        counts[(fam, fn)] += n
    return [{"family": f, "canonical_function": c, "n": str(n)}
            for (f, c), n in counts.items()]


def load_data(force=False):
    mode, sources = _mode_and_sources()
    key = _cache_key(mode, sources)
    if not force and os.path.exists(CACHE_PATH):
        try:
            with open(CACHE_PATH, "rb") as fh:
                cached = pickle.load(fh)
            if cached.get("version") == CACHE_VERSION and cached.get("key") == key:
                cached["data"]["loaded_from_cache"] = True
                return cached["data"]
        except Exception:
            pass

    cds_rows, cds_cols = read_tsv(sources["cds_annot"])
    records = _normalize_records(cds_rows, cds_cols)
    df = pd.DataFrame(records)
    for col in CONTRACT_COLS:
        if col not in df.columns:
            df[col] = ""
    df = df.fillna("").astype(str)
    # De-duplicate on key, keeping first occurrence.
    if "key" in df.columns:
        df = df.drop_duplicates(subset=["key"], keep="first").reset_index(drop=True)
    df["_search_blob"] = (
        df.reindex(columns=["key", "accession", "protein_id", "species", "genus",
                            "family", "canonical_function", "verbatim_function",
                            "family_id", "ec", "function_source"])
        .agg(" ".join, axis=1).str.lower()
    )

    fam_rows = []
    if sources.get("families"):
        raw, _ = read_tsv(sources["families"])
        fam_rows = _normalize_families(raw)
    if not fam_rows:
        fam_rows = _derive_families(df)
    fam_rows = _enrich_families(fam_rows, df)

    heat_rows = []
    if sources.get("heatmap"):
        heat_rows, _ = read_tsv(sources["heatmap"])
    if not heat_rows:
        heat_rows = _derive_heatmap(df.to_dict("records"))

    synonyms, conflicts, sign2func = [], [], []
    if sources.get("synonyms"):
        synonyms, _ = read_tsv(sources["synonyms"])
    if sources.get("conflicts"):
        conflicts, _ = read_tsv(sources["conflicts"])
    if sources.get("sign2func"):
        sign2func, _ = read_tsv(sources["sign2func"])
    if not sign2func:
        sign2func = _derive_sign2func(df)

    data = {
        "mode": mode,
        "sources": sources,
        "df": df,
        "families": fam_rows,
        "heatmap": heat_rows,
        "synonyms": synonyms,
        "conflicts": conflicts,
        "sign2func": sign2func,
        "loaded_from_cache": False,
    }
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    try:
        tmp = CACHE_PATH + ".tmp"
        with open(tmp, "wb") as fh:
            pickle.dump({"version": CACHE_VERSION, "key": key, "data": data}, fh, protocol=4)
        os.replace(tmp, CACHE_PATH)
    except Exception as exc:  # cache is optional
        print("cache write skipped: %s" % exc)
    return data


def _derive_sign2func(df):
    counts = defaultdict(Counter)
    names = {}
    for rec in df.to_dict("records"):
        for seg in (rec.get("domain_architecture") or "").split(";"):
            seg = seg.strip()
            if not seg:
                continue
            sig, _, name = seg.partition(":")
            sig = sig.strip()
            names.setdefault(sig, name.strip())
            fn = _clean(rec.get("canonical_function"))
            if fn:
                counts[sig][fn] += 1
    out = []
    for sig, c in counts.items():
        fn, n = c.most_common(1)[0]
        out.append({"signature": sig, "type": _db_for(sig).lower(),
                    "name": names.get(sig, sig), "function_text": fn, "n": str(n)})
    out.sort(key=lambda r: -_int(r.get("n")))
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _row_dict(row):
    return {k: _clean(v) for k, v in row.items() if not str(k).startswith("_")}


def _get_record(key):
    if not key:
        return None
    hits = DF[DF["key"] == key]
    if len(hits):
        return hits.iloc[0]
    hits = DF[DF["accession"] == key]
    if len(hits) == 1:
        return hits.iloc[0]
    hits = DF[DF["protein_id"] == key]
    if len(hits) == 1:
        return hits.iloc[0]
    return None


def _search_frame(q, limit=100):
    terms = [t for t in re.split(r"\s+", (q or "").strip().lower()) if t]
    if not terms:
        return DF.iloc[0:0]
    mask = pd.Series(True, index=DF.index)
    for term in terms:
        mask &= DF["_search_blob"].str.contains(term, regex=False, na=False)
    return DF[mask].head(limit)


def search_payload(q, limit=50):
    sub = _search_frame(q, limit)
    items = []
    for rec in sub.to_dict("records"):
        items.append({
            "key": rec.get("key", ""),
            "accession": rec.get("accession", ""),
            "protein_id": rec.get("protein_id", ""),
            "species": rec.get("species", ""),
            "genus": rec.get("genus", ""),
            "family": rec.get("family", ""),
            "canonical_function": rec.get("canonical_function", ""),
            "verbatim_function": rec.get("verbatim_function", ""),
            "evidence_tier": rec.get("evidence_tier", ""),
            "family_id": rec.get("family_id", ""),
        })
    return {"q": q, "count": int(len(sub)), "results": items}


def parse_domains(arch):
    """Parse the semicolon architecture string into display segments.

    Accepted:  PF08464:Gemini_AC4_5_2  ·  cd11356:name  ·  VFAM123:name
               Carla_C4(PF01623.20)   ·  PF08464:name:10-90
    Coordinates are optional in the B contract; without them the JS track draws
    equal-width schematic segments (documented on the page and in NOTES_C.md).
    """
    segs = []
    for part in (arch or "").split(";"):
        part = part.strip()
        if not part:
            continue
        coords = None
        mcoord = re.search(r"\b(\d{1,6})\s*-\s*(\d{1,6})\b", part)
        if mcoord:
            start, end = _int(mcoord.group(1)), _int(mcoord.group(2))
            if 0 <= start < end:
                coords = (start, end)
                part = (part[:mcoord.start()] + part[mcoord.end():]).strip(" :-")
        sig, name = "", ""
        m = re.match(r"^([^()]+)\(([A-Za-z]+\d+)(?:\.\d+)?\)$", part)
        if m:
            name, sig = m.group(1).strip(), m.group(2).strip()
        elif ":" in part:
            sig, name = part.split(":", 1)
            sig, name = sig.strip(), name.strip()
        else:
            sig = part.strip()
        # strip a version suffix / normalise pfamNNN -> PFnnn
        mm = re.match(r"^([A-Za-z]+)(\d+)(?:\.\d+)?$", sig)
        if mm:
            sig = ("PF" + mm.group(2) if mm.group(1).lower() == "pfam"
                   else mm.group(1) + mm.group(2))
        db = _db_for(sig)
        segs.append({
            "sig": sig, "name": name or sig, "db": db,
            "color": DB_COLORS.get(db, DB_COLORS["Other"]),
            "start": coords[0] if coords else None,
            "end": coords[1] if coords else None,
        })
    return segs


def parse_vm(profile):
    chips = []
    raw = (profile or "").strip()
    if not raw or raw.lower() == "not_run":
        return chips
    for token in re.split(r"[;,]", raw):
        token = token.strip()
        if not token:
            continue
        m = re.match(r"([A-Za-z_]+)\s*(?:\((\d+)\))?", token)
        if not m:
            continue
        name = m.group(1).lower()
        count = _int(m.group(2)) if m.group(2) else 0
        short, label = VM_LABELS.get(name, (name.upper()[:3], name.replace("_", " ")))
        chips.append({"key": name, "short": short, "label": label, "count": count})
    return chips


def _evidence_rows(rec):
    rows = []
    for col, value in rec.items():
        if col.startswith("_") or col in EVIDENCE_SKIP:
            continue
        value = _clean(value)
        if not value:
            continue
        rows.append({
            "column": col,
            "label": EVIDENCE_LABELS.get(col, col.replace("_", " ")),
            "source": EVIDENCE_SOURCE.get(col, "annotation table"),
            "value": value,
        })
    return rows


def _is_uniprot(accession):
    acc = (accession or "").strip()
    if not acc or "." in acc or "_" in acc or "|" in acc:
        return False
    return bool(re.fullmatch(r"[A-Z0-9]{6,10}", acc)) and not acc.startswith(
        ("NC", "YP", "NP", "XP", "WP", "AP"))


def external_links(rec):
    acc = _clean(rec.get("accession"))
    pid = _clean(rec.get("protein_id"))
    key = _clean(rec.get("key"))
    links = []
    if acc:
        links.append({"label": "NCBI Nucleotide / NCBI 核酸",
                      "url": "https://www.ncbi.nlm.nih.gov/nuccore/%s" % quote(acc)})
    if pid:
        links.append({"label": "NCBI Protein / NCBI 蛋白",
                      "url": "https://www.ncbi.nlm.nih.gov/protein/%s" % quote(pid)})
    if _is_uniprot(acc):
        links.append({"label": "UniProt entry / UniProt 条目",
                      "url": "https://www.uniprot.org/uniprotkb/%s/entry" % quote(acc)})
        links.append({"label": "InterPro protein / InterPro 蛋白",
                      "url": "https://www.ebi.ac.uk/interpro/protein/UniProt/%s/" % quote(acc)})
        links.append({"label": "AlphaFold DB / AlphaFold 结构库",
                      "url": "https://alphafold.ebi.ac.uk/entry/%s" % quote(acc)})
        links.append({"label": "UniProt BLAST / UniProt 比对",
                      "url": "https://www.uniprot.org/blast/?about=%s" % quote(acc)})
    else:
        q = quote(pid or acc or key)
        links.append({"label": "InterPro search / InterPro 检索",
                      "url": "https://www.ebi.ac.uk/interpro/search/text/%s" % q})
        links.append({"label": "AlphaFold DB search / AlphaFold 检索",
                      "url": "https://alphafold.ebi.ac.uk/search?term=%s" % q})
        links.append({"label": "UniProt search / UniProt 检索",
                      "url": "https://www.uniprot.org/uniprotkb?query=%s" % q})
        links.append({"label": "UniProt BLAST / UniProt 比对",
                      "url": "https://www.uniprot.org/blast/"})
    return links


def local_structure(rec):
    """Only use local structure files explicitly referenced by the data."""
    for col in ("structure_file", "local_structure", "structure_path",
                "structure_pdb", "structure_cif"):
        raw = _clean(rec.get(col))
        if not raw or raw.lower() in ("none", "na", "nan"):
            continue
        cand = raw if os.path.isabs(raw) else os.path.join(ROOT, raw)
        cand = os.path.abspath(cand)
        if not os.path.isfile(cand):
            continue
        if os.path.splitext(cand)[1].lower() not in (".cif", ".pdb", ".mmcif"):
            continue
        try:
            if os.path.commonpath([cand, ROOT]) != os.path.abspath(ROOT):
                continue
        except ValueError:
            continue
        return {
            "path": cand,
            "format": "pdb" if cand.lower().endswith(".pdb") else "cif",
            "url": url_for("local_structure_file", path=cand, _external=False),
            "label": os.path.basename(cand),
        }
    return None


def family_context(rec):
    fid = _clean(rec.get("family_id"))
    fam = next((f for f in FAMILIES if f.get("family_id") == fid), None)
    if fid and fam is None:
        # Real tables may use a singleton key as family_id without a families.tsv row.
        fam = {
            "family_id": fid,
            "family_size": _clean(rec.get("family_size")),
            "n_species": _clean(rec.get("family_n_species")),
            "n_genera": "1" if _clean(rec.get("genus")) else "",
            "families": _clean(rec.get("family")),
            "viral_family": _clean(rec.get("family")),
            "genus": _clean(rec.get("genus")),
            "consensus_function": _clean(rec.get("family_consensus")),
            "top_domains": "",
            "exemplar_key": "",
            "exemplar_accession": "",
            "exemplar_species": "",
            "n_members": "1" if fid else "0",
        }
    members = []
    if fid:
        sub = DF[DF["family_id"] == fid].sort_values(["species", "key"]).head(200)
        for m in sub.to_dict("records"):
            members.append({
                "key": m.get("key", ""),
                "accession": m.get("accession", ""),
                "protein_id": m.get("protein_id", ""),
                "species": m.get("species", ""),
                "canonical_function": m.get("canonical_function", ""),
                "evidence_tier": m.get("evidence_tier", ""),
            })
    return fam, members


def stats():
    df = DF
    n_cds = len(df)
    n_fam = df.loc[df["family_id"] != "", "family_id"].nunique()
    canon = (df["canonical_function"] != "").sum()
    coverage = (100.0 * canon / n_cds) if n_cds else 0.0
    species = df.loc[df["species"] != "", "species"].nunique()
    genera = df.loc[df["genus"] != "", "genus"].nunique()
    viral = df.loc[df["family"] != "", "family"].nunique()
    top_func = df.loc[df["canonical_function"] != "", "canonical_function"] \
        .value_counts().head(15)
    tiers = df.loc[df["evidence_tier"] != "", "evidence_tier"].value_counts().head(10)
    return {
        "n_cds": n_cds,
        "n_families": int(n_fam),
        "canonical_coverage": coverage,
        "n_canonical": int(canon),
        "n_species": int(species),
        "n_genera": int(genera),
        "n_viral_families": int(viral),
        "top_functions": [{"function": k, "n": int(v)} for k, v in top_func.items()],
        "tiers": [{"tier": k, "n": int(v)} for k, v in tiers.items()],
    }


def _viral_family_rows():
    rows, out = [], []
    if DF.empty:
        return out
    for fam, sub in DF[DF["family"] != ""].groupby("family"):
        rows.append({
            "family": fam,
            "n_cds": int(len(sub)),
            "n_genera": int(sub.loc[sub["genus"] != "", "genus"].nunique()),
            "n_clusters": int(sub.loc[sub["family_id"] != "", "family_id"].nunique()),
            "n_species": int(sub.loc[sub["species"] != "", "species"].nunique()),
        })
    out = sorted(rows, key=lambda r: (-r["n_cds"], r["family"]))
    return out


def heatmap_payload():
    counts = Counter()
    for r in HEATMAP_ROWS:
        fam = _clean(r.get("family"))
        fn = _clean(r.get("canonical_function"))
        n = _int(r.get("n")) or 1
        if not fam or not fn:
            continue
        counts[(fam, fn)] += n
    fam_totals = Counter()
    word_totals = Counter()
    for (fam, fn), n in counts.items():
        fam_totals[fam] += n
        for word in _words(fn):
            word_totals[word] += n
    families = [f for f, _ in fam_totals.most_common(30)]
    words = [w for w, _ in word_totals.most_common(25)]
    cell = Counter()
    for (fam, fn), n in counts.items():
        for word in _words(fn):
            cell[(fam, word)] += n
    z = [[cell.get((fam, word), 0) for fam in families] for word in words]
    return {
        "families": families,
        "words": words,
        "z": z,
        "bar": [{"word": w, "n": int(word_totals[w])} for w in words],
        "n_rows": len(HEATMAP_ROWS),
        "n_cells": sum(counts.values()),
        "source": "heatmap.tsv" if any(p.endswith("heatmap.tsv") for p in
                                        [DATA["sources"].get("heatmap", "")]) else "derived",
    }


def _words(text):
    STOP = {"a", "an", "and", "of", "the", "to", "in", "for", "with", "by", "or",
            "protein", "putative", "unknown", "hypothetical", "uncharacterized",
            "fragment", "partial", "chain", "subunit", "precursor", "isoform",
            "virus", "viral", "plant", "cds"}
    words = re.findall(r"[A-Za-z][A-Za-z0-9-]{2,}", (text or "").lower())
    return [w for w in words if w not in STOP]


def _protein_payload(rec):
    domains = parse_domains(rec.get("domain_architecture", ""))
    fam, members = family_context(rec)
    struct = local_structure(rec)
    return {
        "record": _row_dict(rec),
        "domains": domains,
        "domain_has_coords": bool(domains) and all(d.get("end") for d in domains),
        "features": parse_vm(rec.get("vm_profile", "")),
        "evidence": _evidence_rows(rec),
        "family": fam,
        "family_members": members,
        "structure": struct,
        "links": external_links(rec),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Flask app
# ─────────────────────────────────────────────────────────────────────────────

DATA = load_data()
DF = DATA["df"]
FAMILIES = DATA["families"]
HEATMAP_ROWS = DATA["heatmap"]
SAMPLE_MODE = DATA["mode"] == "sample"

app = Flask(__name__,
            template_folder=os.path.join(MODULE_DIR, "templates"),
            static_folder=os.path.join(MODULE_DIR, "static"))
app.json.ensure_ascii = False
app.config["TEMPLATES_AUTO_RELOAD"] = True
pvdb_sso.install_identity(app)


def _prefix():
    try:
        hdr = request.headers.get("X-Forwarded-Prefix") or ""
    except RuntimeError:  # outside a request (startup log)
        hdr = ""
    p = hdr or os.environ.get("PROTEIN_ANN_PREFIX", "")
    p = "/" + p.strip("/") if p.strip("/") else ""
    return p


@app.before_request
def _apply_script_name():
    p = _prefix()
    if p:
        request.environ["SCRIPT_NAME"] = p


@app.template_global()
def u(endpoint, **values):
    """Prefix-aware url_for (works both standalone and behind nginx)."""
    return _prefix() + url_for(endpoint, **values)


@app.template_filter("fmt_int")
def fmt_int(value):
    try:
        return format(int(float(value)), ",")
    except (TypeError, ValueError):
        return str(value)


@app.template_filter("pct")
def pct(value):
    try:
        return "%.1f%%" % float(value)
    except (TypeError, ValueError):
        return "-"


@app.context_processor
def inject_globals():
    return {
        "sample_mode": SAMPLE_MODE,
        "data_mode": DATA["mode"],
        "n_cds": len(DF),
        "n_families": len(FAMILIES),
        "active": "",
    }


@app.after_request
def no_cache(resp):
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.route("/healthz")
def healthz():
    return jsonify({
        "status": "ok",
        "module": "src/db_builder/protein_annotation",
        "data_mode": DATA["mode"],
        "sample_data": SAMPLE_MODE,
        "n_cds": int(len(DF)),
        "n_families": int(len(FAMILIES)),
        "sources": {k: v for k, v in DATA["sources"].items() if v},
    })


@app.route("/")
def overview():
    q = (request.args.get("q") or "").strip()
    results = search_payload(q, limit=100) if q else None
    return render_template("overview.html", stats=stats(), q=q, results=results,
                           active="overview")


@app.route("/proteins")
def proteins():
    q = (request.args.get("q") or "").strip()
    family = (request.args.get("family") or "").strip()
    genus = (request.args.get("genus") or "").strip()
    family_id = (request.args.get("family_id") or "").strip()
    mask = pd.Series(True, index=DF.index)
    if q:
        for term in re.split(r"\s+", q.lower()):
            if term:
                mask &= DF["_search_blob"].str.contains(term, regex=False, na=False)
    if family:
        mask &= DF["family"] == family
    if genus:
        mask &= DF["genus"] == genus
    if family_id:
        mask &= DF["family_id"] == family_id
    sub = DF[mask]
    total = int(len(sub))
    rows = []
    for rec in sub.head(500).to_dict("records"):
        rows.append({
            "key": rec.get("key", ""),
            "accession": rec.get("accession", ""),
            "protein_id": rec.get("protein_id", ""),
            "species": rec.get("species", ""),
            "genus": rec.get("genus", ""),
            "family": rec.get("family", ""),
            "canonical_function": rec.get("canonical_function", ""),
            "verbatim_function": rec.get("verbatim_function", ""),
            "family_id": rec.get("family_id", ""),
            "evidence_tier": rec.get("evidence_tier", ""),
        })
    genera = sorted({g for g in DF["genus"] if g})
    viral = _viral_family_rows()
    return render_template("proteins.html", rows=rows, total=total, q=q,
                           family=family, genus=genus, family_id=family_id,
                           genera=genera, viral=viral, active="proteins")


@app.route("/protein/<path:key>")
def protein_detail(key):
    rec = _get_record(key)
    if rec is None:
        return render_template("404.html", key=key, active=""), 404
    payload = _protein_payload(rec)
    return render_template("protein.html", p=payload, active="proteins")


@app.route("/families")
def families():
    family = (request.args.get("family") or "").strip()
    genus = (request.args.get("genus") or "").strip()
    family_id = (request.args.get("family_id") or "").strip()
    viral = _viral_family_rows()
    rows = FAMILIES
    if family:
        rows = [f for f in rows if family in (
            f.get("viral_family", "") + ";" + f.get("families", ""))]
    if genus:
        rows = [f for f in rows if f.get("genus", "") == genus]
    if family_id:
        rows = [f for f in rows if f.get("family_id", "") == family_id]
    rows = sorted(rows, key=lambda r: (-_int(r.get("family_size")), r.get("family_id", "")))
    genera = Counter()
    for f in rows:
        if f.get("genus"):
            genera[f["genus"]] += 1
    by_genus = defaultdict(list)
    for f in rows:
        by_genus[f.get("genus") or "Unassigned / 未定属"].append(f)
    groups = [{"genus": g, "rows": rs} for g, rs in
              sorted(by_genus.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
    return render_template("families.html", rows=rows, viral=viral, family=family,
                           genus=genus, family_id=family_id, groups=groups,
                           genera=[{"genus": g, "n": n} for g, n in genera.most_common()],
                           total=len(rows), active="families")


@app.route("/heatmap")
def heatmap_page():
    return render_template("heatmap.html", active="heatmap")


@app.route("/local-structure")
def local_structure_file():
    path = (request.args.get("path") or "").strip()
    if not path:
        abort(404)
    cand = os.path.abspath(path if os.path.isabs(path) else os.path.join(ROOT, path))
    try:
        if os.path.commonpath([cand, os.path.abspath(ROOT)]) != os.path.abspath(ROOT):
            abort(403)
    except ValueError:
        abort(403)
    if not os.path.isfile(cand) or os.path.splitext(cand)[1].lower() not in (".cif", ".pdb", ".mmcif"):
        abort(404)
    return send_file(cand, mimetype="chemical/x-pdb" if cand.lower().endswith(".pdb")
                     else "chemical/x-mmcif")


@app.route("/lib/plotly.min.js")
def plotly_js():
    path = os.path.join(ROOT, "src/web/site", "lib", "plotly.min.js")
    if not os.path.isfile(path):
        abort(404)
    return send_file(path, mimetype="application/javascript")


@app.route("/vendor/pdbe-molstar-plugin-3.11.0.js")
def molstar_js():
    path = os.path.join(ROOT, "src/tools/rvpsd_structures", "webapp", "vendor",
                        "pdbe-molstar-plugin-3.11.0.js")
    if not os.path.isfile(path):
        abort(404)
    return send_file(path, mimetype="application/javascript")


@app.route("/vendor/pdbe-molstar-light-3.11.0.css")
def molstar_css():
    path = os.path.join(ROOT, "src/tools/rvpsd_structures", "webapp", "vendor",
                        "pdbe-molstar-light-3.11.0.css")
    if not os.path.isfile(path):
        abort(404)
    return send_file(path, mimetype="text/css")


# ── JSON API (same data as the HTML pages) ──────────────────────────────────

@app.route("/api/protein/<path:key>")
def api_protein(key):
    rec = _get_record(key)
    if rec is None:
        return jsonify({"error": "not found", "key": key}), 404
    return jsonify(_protein_payload(rec))


@app.route("/api/families")
def api_families():
    family = (request.args.get("family") or "").strip()
    genus = (request.args.get("genus") or "").strip()
    rows = FAMILIES
    if family:
        rows = [f for f in rows if family in (
            f.get("viral_family", "") + ";" + f.get("families", ""))]
    if genus:
        rows = [f for f in rows if f.get("genus", "") == genus]
    return jsonify({
        "n": len(rows),
        "viral_families": _viral_family_rows(),
        "families": rows,
    })


@app.route("/api/search")
def api_search():
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify({"error": "missing required parameter q", "q": ""}), 400
    limit = min(max(_int(request.args.get("limit"), 50), 1), 500)
    return jsonify(search_payload(q, limit))


@app.route("/api/heatmap")
def api_heatmap():
    return jsonify(heatmap_payload())


if __name__ == "__main__":
    host = os.environ.get("PROTEIN_ANN_HOST", "127.0.0.1")
    port = _int(os.environ.get("PROTEIN_ANN_PORT"), 8150)
    print("=" * 72)
    print("src/db_builder/protein_annotation — %s data · %d CDS · %d families" % (
        DATA["mode"].upper(), len(DF), len(FAMILIES)))
    print("listening on http://%s:%d/  (prefix=%r)" % (host, port, _prefix() or ""))
    print("=" * 72)
    app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)
