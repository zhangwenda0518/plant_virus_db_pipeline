#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按维度构建植物病毒库探索索引（/explore/ 静态页数据源）。

设计目标（2026-12-06）：
    不再把 Explorer 组织成「一个病毒的多个模块」，而是按科属、节段结构、
    分子类型、时间段、国家、宿主、症状、媒介、传播方式、管控方式与检疫病毒
    等维度做多个总览子页面。
    单个病毒的完整档案交给 /viruspage/，分类层级交给 /taxa/。

输出：
    data/site/explore/explore_index.json

运行：
    python src/web/explore_hub/build_index.py
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DOCS = os.path.join(ROOT, "src/web/site")
DATA = os.path.join(DOCS, "data")
OUT_DIR = os.path.join(DATA, "explore")
OUT_JSON = os.path.join(OUT_DIR, "explore_index.json")
OUT_HUB = os.path.join(OUT_DIR, "explore_hub.json")

MAX_EXAMPLES = 12
HOST_DISPLAY_LIMIT = 500
SNAPSHOT_HISTORY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "snapshot-history.json")
TIME_DESCRIPTION = {
    "desc_en": "Records and first records of species by collection year, using the public release year when the collection year is missing.",
    "desc_zh": "按采集年份统计记录数和库内首次记录物种数。缺少采集年份时使用公开发布年份。",
}

REG_STATUS_LABELS = {
    "quarantine": "Quarantine",
    "rnqp": "RNQP",
    "non_quarantine_regulated": "Non-quarantine regulated",
    "regulated": "Regulated",
    "official_control": "Official control",
    "eradicated": "Eradicated",
    "other": "Other",
}
REG_STATUS_LABELS_ZH = {
    "quarantine": "检疫",
    "rnqp": "RNQP（非检疫管制）",
    "non_quarantine_regulated": "非检疫管制",
    "regulated": "管制",
    "official_control": "官方控制",
    "eradicated": "已根除",
    "other": "其他",
}


def load_json(*parts):
    path = os.path.join(*parts)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def record_years(df, cutoff_year):
    """Do not silently substitute a different date for an out-of-range year."""
    def parse(column):
        years = df[column].astype(str).str.extract(r"(\d{4})")[0]
        return pd.to_numeric(years, errors="coerce")

    year = parse("Collection_Date").fillna(parse("Release_Date"))
    return year.where(year.between(1900, cutoff_year))


def period_bounds(start, width, cutoff_year):
    return start, min(start + width - 1, cutoff_year)


def hub_payload(payload, previous=None):
    """Compact overview of an existing snapshot. Never sum overlapping species counts."""
    source = payload["dimensions"]
    dates = source["time"]["rows"]
    locations = source["country"]["rows"]
    totals = payload["totals"]
    covered = {
        "year": sum(r["value"] for r in dates),
        "molecule": sum(r["value2"] for r in source["genome"]["rows"]),
        "location": sum(r["value2"] for r in locations),
        "iso3": sum(r["value2"] for r in locations if r.get("iso3")),
    }
    if (not all(0 <= n <= totals["records"] for n in covered.values())
            or covered["iso3"] > covered["location"]):
        raise ValueError("Coverage must be measured against the same record population")
    annual = sorted([[r["sort_key"], r["value"]] for r in dates])
    year_keys = {year for year, _ in annual}
    if (len(year_keys) != len(annual) or len(year_keys) != totals["years"]
            or any(not 1900 <= year <= int(payload["generated_at"][:4]) or n < 0
                   for year, n in annual)):
        raise ValueError("Annual totals must contain one row per valid year in the snapshot")
    first_records = sum(r["value2"] for r in dates)
    if not 0 <= first_records <= min(totals["species"], covered["year"]):
        raise ValueError("First records must be a subset of species with dated records")
    # Keep a small audit trail, not an archive of the underlying data. Re-running
    # --hub-only for the same timestamp must not invent another data release.
    previous = previous or {}
    history = {e["generated_at"]: e for e in previous.get("history", [])}
    for entry in load_json(SNAPSHOT_HISTORY):
        history.setdefault(entry["generated_at"], entry)
    for item in (previous, payload):
        if item.get("generated_at") and item.get("totals"):
            stamp = item["generated_at"]
            history[stamp] = {"generated_at": stamp, "species": item["totals"]["species"],
                              "records": item["totals"]["records"]}
    dims = {}
    for key, dim in source.items():
        rows = dim.get("rows") or []
        dims[key] = {
            "title_en": dim.get("title_en", ""),
            "title_zh": dim.get("title_zh", ""),
            "desc_en": dim.get("desc_en", ""),
            "desc_zh": dim.get("desc_zh", ""),
            "count": len(rows),
            "top_tags": [],  # Older clients read this field. Row tags are not topics.
        }
    dims["time"].update(TIME_DESCRIPTION)
    history_keys = sorted((k for k in history if k <= payload["generated_at"]), reverse=True)
    return {
        "schema": "pvdb-explore-hub/1",
        "generated_at": payload.get("generated_at", ""),
        "totals": totals,
        "overview": {
            "annual": annual,
            "covered": covered,
            "first_records": first_records,
            "host_limit": totals.get("host_limit", HOST_DISPLAY_LIMIT),
        },
        "history": [history[key] for key in history_keys[:30]],
        "dimensions": dims,
    }


def write_hub(payload):
    previous = load_json(OUT_HUB) if os.path.isfile(OUT_HUB) else None
    summary = hub_payload(payload, previous)
    tmp = OUT_HUB + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, OUT_HUB)
    print("Wrote %s (%.1f KB)" % (OUT_HUB, os.path.getsize(OUT_HUB) / 1024))


def norm(s):
    return " ".join(str(s or "").lower().replace("_", " ").split()).strip(" .,;")


def short_list(items, n=5):
    out = []
    seen = set()
    for x in items:
        x = str(x or "").strip()
        if x and x not in seen:
            seen.add(x)
            out.append(x)
        if len(out) >= n:
            break
    return out


# ── 国家名规范化 ──────────────────────────────────────────────────────────────
COUNTRY_ALIASES = {
    "usa": "United States",
    "us": "United States",
    "united states of america": "United States",
    "u.s.a.": "United States",
    "russian federation": "Russia",
    "republic of korea": "South Korea",
    "korea, republic of": "South Korea",
    "korea": "South Korea",
    "korea, democratic people's republic of": "North Korea",
    "dem. rep. korea": "North Korea",
    "viet nam": "Vietnam",
    "united kingdom of great britain and northern ireland": "United Kingdom",
    "great britain": "United Kingdom",
    "england": "United Kingdom",
    "scotland": "United Kingdom",
    "wales": "United Kingdom",
    "czech republic": "Czechia",
    "czech rep.": "Czechia",
    "taiwan, province of china": "Taiwan",
    "iran, islamic republic of": "Iran",
    "bolivia, plurinational state of": "Bolivia",
    "venezuela, bolivarian republic of": "Venezuela",
    "tanzania, united republic of": "Tanzania",
    "congo, the democratic republic of the": "DR Congo",
    "dem. rep. congo": "DR Congo",
    "lao people's democratic republic": "Laos",
    "lao pdr": "Laos",
    "brunei darussalam": "Brunei",
    "cabo verde": "Cape Verde",
    "eswatini": "Eswatini",
    "swaziland": "Eswatini",
    "north macedonia": "North Macedonia",
    "macedonia": "North Macedonia",
    "micronesia, federated states of": "Micronesia",
    "moldova, republic of": "Moldova",
    "palestine, state of": "Palestine",
    "côte d'ivoire": "Côte d'Ivoire",
    "cote d'ivoire": "Côte d'Ivoire",
    "ivory coast": "Côte d'Ivoire",
    "syrian arab republic": "Syria",
    "united republic of tanzania": "Tanzania",
    "central african rep.": "Central African Republic",
    "dominican rep.": "Dominican Republic",
    "bosnia and herz.": "Bosnia and Herzegovina",
    "eq. guinea": "Equatorial Guinea",
    "antigua and barb.": "Antigua and Barbuda",
    "br. indian ocean ter.": "British Indian Ocean Territory",
    "cape verde": "Cape Verde",
    "falkland is.": "Falkland Islands",
    "faeroe is.": "Faroe Islands",
    "fr. polynesia": "French Polynesia",
    "fr. s. antarctic lands": "French Southern Territories",
    "heard i. and mcdonald is.": "Heard Island and McDonald Islands",
    "n. cyprus": "Northern Cyprus",
    "n. mariana is.": "Northern Mariana Islands",
    "solomon is.": "Solomon Islands",
    "turks and caicos is.": "Turks and Caicos Islands",
    "u.s. virgin is.": "U.S. Virgin Islands",
    "wallis and futuna is.": "Wallis and Futuna",
    "s. sudan": "South Sudan",
    "sao tome and principe": "São Tomé and Príncipe",
}

BAD_COUNTRIES = {"", "unknown", "n/a", "na", "nan", "none", "not collected", "not applicable"}


def clean_country(raw):
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    if ":" in s:
        s = s.split(":", 1)[0].strip()
    s = s.strip(" .,;")
    if s.lower() in BAD_COUNTRIES:
        return None
    return COUNTRY_ALIASES.get(s.lower(), s)


def country_iso_map():
    names = load_json(DATA, "country_names.json")["names"]
    by_name = {}
    for iso, name in names.items():
        by_name[norm(name)] = iso
        short = COUNTRY_ALIASES.get(norm(name), name)
        by_name.setdefault(norm(short), iso)
    # 常见简称/缩写
    by_name.update({
        norm("United States"): "USA", norm("USA"): "USA",
        norm("Russia"): "RUS", norm("South Korea"): "KOR",
        norm("North Korea"): "PRK", norm("Vietnam"): "VNM",
        norm("United Kingdom"): "GBR", norm("Czechia"): "CZE",
        norm("Taiwan"): "TWN", norm("Iran"): "IRN",
        norm("Bolivia"): "BOL", norm("Venezuela"): "VEN",
        norm("Tanzania"): "TZA", norm("DR Congo"): "COD",
        norm("Laos"): "LAO", norm("Brunei"): "BRN",
        norm("Cape Verde"): "CPV", norm("Eswatini"): "SWZ",
        norm("North Macedonia"): "MKD", norm("Micronesia"): "FSM",
        norm("Moldova"): "MDA", norm("Palestine"): "PSE",
        norm("Côte d'Ivoire"): "CIV", norm("Syria"): "SYR",
    })
    return by_name


# ── 分子类型 / 传播方式规范化 ─────────────────────────────────────────────────
def norm_molecule(raw):
    s = str(raw or "").strip()
    low = s.lower()
    if not low or low in ("nan", "none", "unknown"):
        return None
    if "dsdna-rt" in low or "dsdna rt" in low:
        return "dsDNA-RT"
    if "ssrna-rt" in low or "ssrna rt" in low:
        return "ssRNA-RT"
    if "dsrna" in low:
        return "dsRNA"
    if "dsdna" in low:
        return "dsDNA"
    if "ssdna" in low:
        if "(+/-)" in low or "±" in low:
            return "ssDNA(+/-)"
        if "(-)" in low:
            return "ssDNA(-)"
        if "(+)" in low:
            return "ssDNA(+)"
        return "ssDNA"
    if "ssrna" in low or low == "rna":
        if "+/-" in low or "±" in low:
            return "ssRNA(+/-)"
        if "negative" in low or "(-)" in low:
            return "ssRNA(-)"
        if "positive" in low or "(+)" in low:
            return "ssRNA(+)"
        return "ssRNA (unspecified)"
    if "dna" in low:
        return "DNA (unspecified)"
    return s[:60]


TRANSMISSION_GROUPS = {
    "Aphid": "Vector-mediated",
    "Whitefly": "Vector-mediated",
    "Leafhopper": "Vector-mediated",
    "Planthopper": "Vector-mediated",
    "Thrips": "Vector-mediated",
    "Mite": "Vector-mediated",
    "Beetle": "Vector-mediated",
    "Weevil": "Vector-mediated",
    "Mealybug": "Vector-mediated",
    "Nematode": "Vector-mediated",
    "Fungus/soil": "Vector-mediated",
    "Dodder": "Vector-mediated",
    "Pollen/bee": "Vector-mediated",
    "Non-persistent (vector)": "Vector-mediated",
    "Semi-persistent (vector)": "Vector-mediated",
    "Persistent (vector)": "Vector-mediated",
    "Persistent-propagative (vector)": "Vector-mediated",
    "Seed-borne": "Seed & propagation material",
    "Vegetative propagation": "Seed & propagation material",
    "Sap / mechanical": "Mechanical & environmental",
    "Soil-borne": "Mechanical & environmental",
    "Water-borne": "Mechanical & environmental",
}

ROUTE_LABELS = {
    "vegetative propagation": "Vegetative propagation",
    "sap transmissible": "Sap / mechanical",
    "seed borne": "Seed-borne",
    "soil borne": "Soil-borne",
    "water borne": "Water-borne",
    "pollen": "Pollen/bee",
    "dodder": "Dodder",
}

VECTOR_ORDER_LABELS = {
    "aphid": "Aphid",
    "whitefly": "Whitefly",
    "leafhopper": "Leafhopper",
    "planthopper": "Planthopper",
    "thrips": "Thrips",
    "mite": "Mite",
    "beetle": "Beetle",
    "weevil": "Weevil",
    "mealybug": "Mealybug",
    "nematode": "Nematode",
    "plasmodiophorida": "Fungus/soil",
    "olpidiaceae": "Fungus/soil",
    "synchytriaceae": "Fungus/soil",
    "fungus": "Fungus/soil",
    "cuscuta": "Dodder",
    "bumblebee": "Pollen/bee",
    "grasshopper": "Grasshopper",
    "mirid": "Mirid",
}


def transmission_labels(rec):
    labels = set()
    for route in rec.get("transmission_routes") or []:
        low = str(route).strip().lower()
        if low.startswith("not "):
            continue
        for needle, label in ROUTE_LABELS.items():
            if needle in low:
                labels.add(label)
                break
    for cat in rec.get("transmission_categories") or []:
        low = str(cat).strip().lower()
        if not low or low.startswith("not "):
            continue
        if "non-persistent" in low or "nonpersistent" in low:
            labels.add("Non-persistent (vector)")
        elif "semi-persistent" in low or "semipersistent" in low:
            labels.add("Semi-persistent (vector)")
        elif "persistent" in low and "propagative" in low:
            labels.add("Persistent-propagative (vector)")
        elif "persistent" in low:
            labels.add("Persistent (vector)")
        elif "mechanical" in low:
            labels.add("Sap / mechanical")
    for mode in rec.get("transmission_modes") or []:
        low = str(mode).strip().lower()
        if not low or low.startswith("not "):
            continue
        if "non-persistent" in low or "nonpersistent" in low:
            labels.add("Non-persistent (vector)")
        elif "semi-persistent" in low or "semipersistent" in low:
            labels.add("Semi-persistent (vector)")
        elif "persistent" in low and "propagative" in low:
            labels.add("Persistent-propagative (vector)")
        elif "persistent" in low:
            labels.add("Persistent (vector)")
        elif "mechanical" in low:
            labels.add("Sap / mechanical")
    for order in rec.get("vector_orders") or []:
        label = VECTOR_ORDER_LABELS.get(str(order).strip().lower())
        if label:
            labels.add(label)
    for vec in rec.get("vectors") or []:
        low = str(vec).lower()
        for needle, label in (
            ("aphid", "Aphid"), ("whitefl", "Whitefly"), ("leafhopp", "Leafhopper"),
            ("planthopp", "Planthopper"), ("thrips", "Thrips"), ("mite", "Mite"),
            ("beetle", "Beetle"), ("weevil", "Weevil"), ("mealybug", "Mealybug"),
            ("nematod", "Nematode"), ("pollen", "Pollen/bee"), ("dodder", "Dodder"),
        ):
            if needle in low:
                labels.add(label)
                break
    return labels


def family_of(sp, meta, fallback):
    rec = meta.get(sp)
    if rec and rec.get("family"):
        return rec["family"]
    return fallback.get(sp) or "Unknown"


def strict_taxonomy_counts():
    """The directory label set includes unclassified names outside the strict baseline."""
    path = os.path.join(DATA, "plant_virus_taxonomy_crosswalk.tsv")
    try:
        df = pd.read_csv(path, sep="\t", dtype=str).fillna("")
    except Exception:
        return None, None
    if not {"In_strict_baseline", "Family", "Genus"}.issubset(df.columns):
        return None, None
    sub = df[df["In_strict_baseline"].str.strip() == "1"]
    if sub.empty:
        return None, None
    return (sub["Family"].str.strip().replace("", pd.NA).dropna().nunique(),
            sub["Genus"].str.strip().replace("", pd.NA).dropna().nunique())


def taxonomy_release():
    """Record only a declared ICTV release, never one inferred from counts."""
    try:
        manifest = load_json(DATA, "download_manifest.json")
        label = manifest["data_version"]["sources"]["ictv"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    match = re.match(r"^MSL\d+\b", str(label).strip(), re.I)
    return match.group().upper() if match else None


def write_dim_slices(payload):
    """One file per dimension: its own rows, the shared totals and the row
    counts of the other dimensions (the dimension nav needs those). A dimension
    page then downloads ~4 KB–600 KB instead of the full 1.2 MB index."""
    nav = {}
    for key, dim in (payload.get("dimensions") or {}).items():
        nav[key] = {
            "n": len(dim.get("rows") or []),
            "en": dim.get("title_en", ""),
            "zh": dim.get("title_zh", ""),
        }
    written = []
    for key, dim in (payload.get("dimensions") or {}).items():
        doc = {
            "schema": "pvdb-explore-dim/1",
            "generated_at": payload.get("generated_at", ""),
            "totals": payload.get("totals", {}),
            "nav": nav,
            "dimensions": {key: dim},
        }
        path = os.path.join(OUT_DIR, "explore_dim_%s.json" % key)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(path + ".tmp", path)
        written.append((key, os.path.getsize(path)))
    return written


def main():
    snapshot = datetime.now(timezone.utc)
    cutoff_year = snapshot.year
    print("Loading virus directory …")
    directory = load_json(DATA, "virus_directory.json")
    species = directory["species"]
    meta = {s["name"]: s for s in species}
    priority = {s["name"]: float(s.get("priority") or 0) for s in species}

    def rank_examples(names, n=MAX_EXAMPLES):
        """Most useful examples first: GenBank record volume, then curated priority."""
        return sorted(names, key=lambda sp: (-species_records.get(sp, 0),
                                            -priority.get(sp, 0), sp))[:n]

    by_name = {}
    for s in species:
        for name in [s["name"]] + (s.get("aliases") or []):
            by_name.setdefault(norm(name), s["name"])

    def canon(name):
        if name is None:
            return None
        s = str(name).strip()
        if not s:
            return None
        return by_name.get(norm(s)) or s

    print("Loading country names …")
    iso_by_name = country_iso_map()

    print("Reading GenBank metadata (Plant_Virus_Full.Info.tsv) …")
    tsv = os.path.join(DATA, "Plant_Virus_Full.Info.tsv")
    cols = ["Species_NCBI", "Species_ICTV", "Family", "Segment", "Segment_std",
            "Molecule_type", "Geo_Location", "Collection_Date", "Release_Date",
            "Nuc_Completeness"]
    df = pd.read_csv(tsv, sep="\t", usecols=lambda c: c in cols,
                     dtype=str, low_memory=False)
    for c in cols:
        if c not in df.columns:
            df[c] = ""
    df["_species"] = df["Species_ICTV"].fillna("").where(
        df["Species_ICTV"].fillna("").str.strip().ne(""),
        df["Species_NCBI"].fillna(""),
    ).map(canon).fillna("")
    df["_country"] = df["Geo_Location"].map(clean_country).fillna("")
    df["_mol"] = df["Molecule_type"].map(norm_molecule).fillna("")
    df["_family"] = df["Family"].fillna("")

    # 口径统一：GenBank 里有些名称是卫星/非植物/未收录别名，不在植物病毒目录中。
    # 保留它们会让国家、时间、分子类型等维度出现「物种数 > 目录物种数」的假象，
    # 因此所有 GenBank 派生维度统一收敛到 virus_directory 的规范物种。
    _known = df["_species"].isin(meta)
    _unknown_rows = int((~_known).sum())
    if _unknown_rows:
        print("Dropping %d records / %d names outside the plant-virus directory …"
              % (_unknown_rows, int(df.loc[~_known, "_species"].nunique())))
        df = df[_known].copy()

    species_records = Counter(x for x in df["_species"] if x)
    tsv_family = {}
    for sp, fam in zip(df["_species"], df["_family"]):
        fam = "" if pd.isna(fam) else str(fam).strip()
        if sp and fam and fam.lower() != "nan" and sp not in tsv_family:
            tsv_family[sp] = fam

    # ── 国家 ──────────────────────────────────────────────────────────────
    print("Aggregating countries …")
    country_species = defaultdict(set)
    country_records = Counter()
    country_sp_records = Counter()
    for sp, co in zip(df["_species"], df["_country"]):
        if not sp or not co:
            continue
        country_species[co].add(sp)
        country_records[co] += 1
        country_sp_records[(co, sp)] += 1

    reg_by_iso = defaultdict(set)
    for s in species:
        for iso in s.get("reg_jurisdictions") or []:
            reg_by_iso[str(iso).upper()].add(s["name"])

    country_rows = []
    for co, sps in country_species.items():
        iso = iso_by_name.get(norm(co))
        fam_counter = Counter(family_of(sp, meta, tsv_family) for sp in sps)
        top = sorted(sps, key=lambda sp: (-country_sp_records[(co, sp)], sp))
        regulated = len(sps & reg_by_iso[iso]) if iso else 0
        country_rows.append({
            "label": co,
            "sub": iso or "",
            "iso3": iso or "",
            "value": len(sps),
            "value2": country_records[co],
            "value3": regulated,
            "tags": [f[0] for f in fam_counter.most_common(4)],
            "examples": top[:MAX_EXAMPLES],
            "href": ("/country/?iso3=" + iso) if iso else "",
            "search": " ".join([co, iso or "", " ".join(f[0] for f in fam_counter.most_common(8))]),
        })
    country_rows.sort(key=lambda r: (-r["value"], r["label"].lower()))

    # ── 时间段 ────────────────────────────────────────────────────────────
    # 与 Explorer 的 Year 口径一致：优先 Collection_Date 的 4 位年份，缺失回退
    # Release_Date；年份须在 1900 至快照年度之间。按年统计记录量、库内首次记录物种、国家覆盖、
    # 完整基因组与优势科，并额外给出十年 / 五年两种聚合。
    print("Aggregating time periods …")
    _year = record_years(df, cutoff_year)
    _tmask = _year.notna()
    time_df = pd.DataFrame({
        "year": _year[_tmask].astype(int),
        "species": df.loc[_tmask, "_species"],
        "country": df.loc[_tmask, "_country"],
        "complete": df.loc[_tmask, "Nuc_Completeness"].fillna("").str.lower().eq("complete"),
    })

    year_records = Counter()
    year_species = defaultdict(set)
    year_countries = defaultdict(set)
    year_complete = Counter()
    year_family = defaultdict(Counter)
    year_virus = defaultdict(Counter)
    for y, sp, co, comp in zip(time_df["year"], time_df["species"],
                               time_df["country"], time_df["complete"]):
        if not sp:
            continue
        year_records[y] += 1
        year_species[y].add(sp)
        if co:
            year_countries[y].add(co)
        if comp:
            year_complete[y] += 1
        year_family[y][family_of(sp, meta, tsv_family)] += 1
        year_virus[y][sp] += 1

    first_year = {}
    for y, sp in zip(time_df["year"], time_df["species"]):
        if sp and (sp not in first_year or y < first_year[sp]):
            first_year[sp] = y
    new_by_year = Counter(first_year.values())

    def _time_rows(bucket_of, span_of, label_of, sub_of, href_of):
        buckets = {}
        for y in sorted(year_records):
            key = bucket_of(y)
            b = buckets.get(key)
            if b is None:
                b = {"records": 0, "new": 0,
                     "countries": set(), "complete": 0,
                     "families": Counter(), "viruses": Counter()}
                buckets[key] = b
            b["records"] += year_records[y]
            b["new"] += new_by_year.get(y, 0)
            b["countries"] |= year_countries[y]
            b["complete"] += year_complete[y]
            b["families"].update(year_family[y])
            b["viruses"].update(year_virus[y])
        rows = []
        for key in sorted(buckets):
            b = buckets[key]
            start, end = span_of(key)
            rows.append({
                "label": label_of(start, end),
                "sub": sub_of(start, end),
                "value": b["records"],
                "value2": b["new"],
                "value3": len(b["countries"]),
                "tags": [f[0] for f in b["families"].most_common(4)],
                "examples": [v for v, _ in b["viruses"].most_common(MAX_EXAMPLES)],
                "href": href_of(start, end),
                "sort_key": start,
                "search": " ".join([label_of(start, end), sub_of(start, end),
                                    " ".join(f[0] for f in b["families"].most_common(8))]),
            })
        return rows

    year_rows = _time_rows(
        lambda y: y, lambda k: (k, k),
        lambda a, b: str(a),
        lambda a, b: "%ds" % (a // 10 * 10),
        lambda a, b: "")
    decade_rows = _time_rows(
        lambda y: y // 10 * 10, lambda k: period_bounds(k, 10, cutoff_year),
        lambda a, b: "%ds" % a,
        lambda a, b: "%d–%d" % (a, b),
        lambda a, b: "")
    fiveyear_rows = _time_rows(
        lambda y: 1900 + (y - 1900) // 5 * 5,
        lambda k: period_bounds(k, 5, cutoff_year),
        lambda a, b: "%d–%d" % (a, b),
        lambda a, b: "5-year period",
        lambda a, b: "")

    # 按物种的库内首次有效记录年份归入十年桶。
    family_first = defaultdict(Counter)
    for sp, y in first_year.items():
        family_first[family_of(sp, meta, tsv_family)][y // 10 * 10] += 1
    if first_year:
        dec_min = min(first_year.values()) // 10 * 10
        dec_max = max(first_year.values()) // 10 * 10
        heat_decades = list(range(dec_min, dec_max + 1, 10))
        fam_totals = sorted(((f, sum(c.values())) for f, c in family_first.items()),
                            key=lambda kv: (-kv[1], kv[0]))
        top_fams = [f for f, _ in fam_totals[:15]]
        heat_y = list(top_fams)
        heat_z = [[family_first[f].get(d, 0) for d in heat_decades] for f in top_fams]
        other = [sum(c.get(d, 0) for f, c in family_first.items() if f not in top_fams)
                 for d in heat_decades]
        if any(other):
            heat_y.append("Other families")
            heat_z.append(other)
        family_heatmap = {
            "x": ["%ds" % d for d in heat_decades],
            "y": heat_y,
            "z": heat_z,
            "note_en": "Each species is counted in the decade of its earliest dated record in this snapshot, not its discovery. Top 15 family labels; the remainder are grouped.",
            "note_zh": "按本快照中最早的有效记录年份归入对应年代，不代表发现时间。显示前 15 个科标签，其余合并。",
        }
    else:
        family_heatmap = None

    # ── 宿主 ──────────────────────────────────────────────────────────────
    print("Aggregating hosts …")
    host_path = os.path.join(DATA, "host_analysis", "virus_host_range.tsv")
    host_viruses = defaultdict(set)
    host_rows_count = Counter()
    host_genus = {}
    host_virus_family = defaultdict(Counter)
    if os.path.exists(host_path):
        with open(host_path, encoding="utf-8") as fh:
            header = fh.readline().rstrip("\n").split("\t")
            idx = {h: i for i, h in enumerate(header)}
            sp_i = idx.get("Species", 0)
            host_i = idx.get("Host_List", 3)
            for line in fh:
                cells = line.rstrip("\r\n").split("\t")
                if len(cells) <= max(sp_i, host_i):
                    continue
                sp = canon(cells[sp_i])
                if not sp:
                    continue
                fam = family_of(sp, meta, tsv_family)
                for h in cells[host_i].split(";"):
                    h = h.strip()
                    if not h:
                        continue
                    host_viruses[h].add(sp)
                    host_rows_count[h] += 1
                    host_genus.setdefault(h, h.split()[0] if h.split() else h)
                    host_virus_family[h][fam] += 1

    host_rows = []
    for h, sps in host_viruses.items():
        host_rows.append({
            "label": h,
            "sub": host_genus.get(h, ""),
            "value": len(sps),
            "value2": host_rows_count[h],
            "tags": [f[0] for f in host_virus_family[h].most_common(4)],
            "examples": rank_examples(sps),
            "href": "/differential/?host=" + _urlq(h),
            "search": h + " " + host_genus.get(h, ""),
        })
    host_rows.sort(key=lambda r: (-r["value"], r["label"].lower()))
    host_rows = host_rows[:HOST_DISPLAY_LIMIT]

    # 宿主分类层级：物种 → 属 → 科 → 目（host_taxonomy.tsv 提供 Order/Family/Genus/Group）
    host_tax = {}
    tax_path = os.path.join(DATA, "host_analysis", "host_taxonomy.tsv")
    if os.path.exists(tax_path):
        with open(tax_path, encoding="utf-8") as fh:
            tax_header = fh.readline().rstrip("\n").split("\t")
            tidx = {h: i for i, h in enumerate(tax_header)}
            for line in fh:
                cells = line.rstrip("\r\n").split("\t")
                if len(cells) <= tidx.get("Host", 0):
                    continue
                h = cells[tidx.get("Host", 0)].strip()
                if not h:
                    continue
                host_tax[h] = {
                    "group": (cells[tidx["Group"]].strip() if "Group" in tidx and len(cells) > tidx["Group"] else ""),
                    "order": (cells[tidx["Order"]].strip() if "Order" in tidx and len(cells) > tidx["Order"] else ""),
                    "family": (cells[tidx["Family"]].strip() if "Family" in tidx and len(cells) > tidx["Family"] else ""),
                    "genus": (cells[tidx["Genus"]].strip() if "Genus" in tidx and len(cells) > tidx["Genus"] else ""),
                }

    def _host_tax(h):
        rec = host_tax.get(h) or {}
        return {
            "group": rec.get("group") or "Unknown",
            "order": rec.get("order") or "Unknown",
            "family": rec.get("family") or "Unknown",
            "genus": rec.get("genus") or host_genus.get(h, "Unknown"),
        }

    def _host_level_rows(level, parent_level):
        agg_viruses = defaultdict(set)
        agg_hosts = defaultdict(set)
        agg_fams = defaultdict(Counter)
        parents = {}
        for h, sps in host_viruses.items():
            tx = _host_tax(h)
            key = tx[level] or "Unknown"
            agg_viruses[key] |= sps
            agg_hosts[key].add(h)
            parents.setdefault(key, tx[parent_level] or "Unknown")
            for sp in sps:
                agg_fams[key][family_of(sp, meta, tsv_family)] += 1
        rows = []
        for key, sps in agg_viruses.items():
            rows.append({
                "label": key,
                "sub": parents.get(key, ""),
                "value": len(sps),
                "value2": len(agg_hosts[key]),
                "tags": [f[0] for f in agg_fams[key].most_common(4)],
                "examples": rank_examples(sps),
                "href": "",
                "search": " ".join([key, parents.get(key, ""),
                                    " ".join(f[0] for f in agg_fams[key].most_common(6))]),
            })
        rows.sort(key=lambda r: (-r["value"], r["label"].lower()))
        return rows[:HOST_DISPLAY_LIMIT]

    host_rows_genus = _host_level_rows("genus", "family")
    host_rows_family = _host_level_rows("family", "order")
    host_rows_order = _host_level_rows("order", "group")

    # 宿主科 × 病毒科矩阵（去重病毒数）
    host_fam_viruses = defaultdict(set)
    virus_fam_viruses = defaultdict(set)
    pair_viruses = defaultdict(set)
    for h, sps in host_viruses.items():
        hf = _host_tax(h)["family"]
        for sp in sps:
            vf = family_of(sp, meta, tsv_family)
            host_fam_viruses[hf].add(sp)
            virus_fam_viruses[vf].add(sp)
            pair_viruses[(hf, vf)].add(sp)
    top_hf = [k for k, _ in sorted(host_fam_viruses.items(),
                                   key=lambda kv: (-len(kv[1]), kv[0]))[:12]]
    top_vf = [k for k, _ in sorted(virus_fam_viruses.items(),
                                   key=lambda kv: (-len(kv[1]), kv[0]))[:12]]
    host_matrix = {
        "title_en": "Host family × virus family",
        "title_zh": "宿主科 × 病毒科",
        "x_label_en": "Virus family", "x_label_zh": "病毒科",
        "y_label_en": "Host family", "y_label_zh": "宿主科",
        "x": top_vf,
        "y": top_hf,
        "z": [[len(pair_viruses[(hf, vf)]) for vf in top_vf] for hf in top_hf],
        "note_en": "Distinct viruses linking each host family and virus family; top 12 of each shown.",
        "note_zh": "每个宿主科与病毒科关联的去重病毒数；两侧各取前 12。",
    }

    # ── 分子类型 ──────────────────────────────────────────────────────────
    print("Aggregating molecule types …")
    genome_species = defaultdict(set)
    genome_records = Counter()
    genome_family = defaultdict(Counter)
    genome_sp_records = Counter()
    for sp, mol in zip(df["_species"], df["_mol"]):
        if not sp or not mol:
            continue
        genome_species[mol].add(sp)
        genome_records[mol] += 1
        genome_sp_records[(mol, sp)] += 1
        genome_family[mol][family_of(sp, meta, tsv_family)] += 1
    # 没有 molecule 标注的物种回退到 directory.genome
    for s in species:
        if s["name"] not in species_records:
            continue
        if any(s["name"] in v for v in genome_species.values()):
            continue
        mol = norm_molecule(s.get("genome"))
        if mol:
            genome_species[mol].add(s["name"])
            genome_family[mol][family_of(s["name"], meta, tsv_family)] += 1
    genome_rows = []
    for mol, sps in genome_species.items():
        top = sorted(sps, key=lambda sp: (-genome_sp_records[(mol, sp)], sp))
        genome_rows.append({
            "label": mol,
            "sub": "",
            "value": len(sps),
            "value2": genome_records[mol],
            "tags": [f[0] for f in genome_family[mol].most_common(4)],
            "examples": top[:MAX_EXAMPLES],
            "href": "",
            "search": mol + " " + " ".join(f[0] for f in genome_family[mol].most_common(8)),
        })
    genome_rows.sort(key=lambda r: (-r["value"], r["label"]))

    # ── 节段结构 ──────────────────────────────────────────────────────────
    print("Aggregating genome structures …")
    # GenBank 的 Segment/Segment_std 很脏：有的物种 99% 记录没标注，只有个别记录
    # 写了 RNA3 / "2" / UniProt 式编号。只认「像节段名」的标签，避免把 TMV 这类
    # 单分体病毒因为一条 RNA3 记录误判成节段病毒。
    _SEG_NUM = re.compile(r"^(?:RNA|DNA)[-_]?[0-9]+$")
    _SEG_LETTER = re.compile(r"^(?:RNA|DNA)[-_]?[A-Z]$")
    _SEG_TOSPOVIRUS = {"Tospoviridae", "Phenuiviridae", "Ophioviridae", "Aspiviridae"}

    def seg_label(raw, family):
        s = re.sub(r"\s+", "", str(raw or "").upper())
        if not s or s in ("NAN", "N/A", "NONE", "UNKNOWN", "NA"):
            return None
        if s in ("L", "M", "S"):
            return s if family in _SEG_TOSPOVIRUS else None
        if _SEG_NUM.match(s) or _SEG_LETTER.match(s):
            return s
        return None

    species_seg_counts = defaultdict(Counter)
    for sp, seg, segstd in zip(df["_species"], df["Segment"], df["Segment_std"]):
        if not sp:
            continue
        fam = family_of(sp, meta, tsv_family)
        seg = "" if pd.isna(seg) else str(seg)
        segstd = "" if pd.isna(segstd) else str(segstd)
        label = seg_label(segstd, fam) or seg_label(seg, fam)
        if label:
            species_seg_counts[sp][label] += 1

    structure_species = defaultdict(set)
    structure_records = Counter()
    structure_examples = defaultdict(list)
    structure_families = defaultdict(Counter)
    for sp, n in species_records.items():
        # 结构是物种级性状：只统计 ICTV 植物病毒目录内的 5,512 个物种，
        # 避免 GenBank 里的拼写变体让分类总和超过物种总数。
        if sp not in meta:
            continue
        # 真节段病毒的每个节段都有成百上千条记录；单个 RNA3/数字标签多为
        # 录入噪声（如 TMV 的 1 条 RNA3）。只保留出现 ≥ max(10, 0.5%) 的标签。
        counts = species_seg_counts.get(sp) or Counter()
        min_count = max(10, int(n * 0.005))
        labels = {lab for lab, c in counts.items() if c >= min_count}
        if not labels:
            group = "Non-segmented"
        elif len(labels) == 1:
            group = "Segmented · 1 segment label"
        elif len(labels) == 2:
            group = "Segmented · 2 segments"
        elif len(labels) == 3:
            group = "Segmented · 3 segments"
        else:
            group = "Segmented · 4+ segments"
        structure_species[group].add(sp)
        structure_records[group] += n
        structure_examples[group].append((n, sp))
        structure_families[group][family_of(sp, meta, tsv_family)] += 1
    # 没有任何 GenBank 记录的 directory 物种：结构未知
    for s in species:
        if s["name"] in species_records:
            continue
        group = "Unknown (no GenBank records)"
        structure_species[group].add(s["name"])
        structure_examples[group].append((0, s["name"]))
        structure_families[group][family_of(s["name"], meta, tsv_family)] += 1
    structure_rows = []
    for group, sps in structure_species.items():
        top = [sp for _, sp in sorted(structure_examples[group], key=lambda x: (-x[0], x[1]))]
        structure_rows.append({
            "label": group,
            "sub": "",
            "value": len(sps),
            "value2": structure_records[group],
            "tags": [f[0] for f in structure_families[group].most_common(4)],
            "examples": top[:MAX_EXAMPLES],
            "href": "",
            "search": group + " " + " ".join(f[0] for f in structure_families[group].most_common(6)),
        })
    structure_rows.sort(key=lambda r: (-r["value"], r["label"]))

    # ── 症状 ──────────────────────────────────────────────────────────────
    print("Aggregating symptoms …")
    sym = load_json(DATA, "symptom_differential.json")
    lex = {x["key"]: x for x in sym.get("lexicon", [])}
    symptom_viruses = defaultdict(set)
    symptom_records = Counter()
    symptom_hosts = defaultdict(Counter)
    symptom_families = defaultdict(Counter)
    for rec in sym.get("records", []):
        virus = canon(rec.get("display") or rec.get("virus"))
        if not virus:
            continue
        for key in rec.get("symptoms") or []:
            symptom_viruses[key].add(virus)
            symptom_records[key] += 1
            for h in (rec.get("hosts") or [])[:8]:
                symptom_hosts[key][h] += 1
            fam = rec.get("family") or family_of(virus, meta, tsv_family)
            symptom_families[key][fam] += 1
    symptom_rows = []
    for key in sorted(lex):
        info = lex[key]
        sps = symptom_viruses.get(key) or set()
        symptom_rows.append({
            "label": info.get("zh") or info.get("en") or key,
            "sub": info.get("en") or key,
            "value": len(sps),
            "value2": symptom_records[key],
            "tags": [h[0] for h in symptom_hosts[key].most_common(3)],
            "examples": rank_examples(sps),
            "href": "/explore/symptoms/?symptoms=" + _urlq(key) + "#differential",
            "search": " ".join([key, info.get("zh", ""), info.get("en", "")]),
            "key": key,
        })
    symptom_rows.sort(key=lambda r: (-r["value"], r["label"]))

    # ── 科属 ──────────────────────────────────────────────────────────────
    print("Aggregating taxonomy …")
    family_species = defaultdict(set)
    family_genera = defaultdict(set)
    genus_species = defaultdict(set)
    genus_family = {}
    for s in species:
        fam = (s.get("family") or "").strip()
        gen = (s.get("genus") or "").strip()
        if fam:
            family_species[fam].add(s["name"])
            if gen:
                family_genera[fam].add(gen)
        if gen:
            genus_species[gen].add(s["name"])
            if fam:
                genus_family.setdefault(gen, fam)
    taxonomy_rows = []
    for fam, sps in family_species.items():
        taxonomy_rows.append({
            "label": fam,
            "sub": "Family",
            "rank": "family",
            "value": len(sps),
            "value2": len(family_genera[fam]),
            "value3": sum(species_records.get(sp, 0) for sp in sps),
            "tags": [g for g in sorted(family_genera[fam])[:4]],
            "examples": rank_examples(sps),
            "href": "/taxa/?taxon=" + _urlq(fam),
            "search": fam + " " + " ".join(sorted(family_genera[fam])),
        })
    for gen, sps in genus_species.items():
        taxonomy_rows.append({
            "label": gen,
            "sub": genus_family.get(gen, "Genus"),
            "rank": "genus",
            "value": len(sps),
            "value2": 0,
            "value3": sum(species_records.get(sp, 0) for sp in sps),
            "tags": [genus_family.get(gen, "")],
            "examples": rank_examples(sps),
            "href": "/taxa/?taxon=" + _urlq(gen),
            "search": gen + " " + genus_family.get(gen, ""),
        })
    taxonomy_rows.sort(key=lambda r: (r["rank"] != "family", -r["value"], r["label"]))
    taxonomy_rows = taxonomy_rows[:400]

    # ── 媒介 ──────────────────────────────────────────────────────────────
    print("Aggregating vectors …")
    vec = load_json(ROOT, "src/tools/plant_insect", "virus_vector_merged.json")
    vector_viruses = defaultdict(set)
    vector_orders = defaultdict(Counter)
    vector_triplets = Counter()
    vector_transmission = defaultdict(set)
    for rec in vec.get("viruses", []):
        sp = canon(rec.get("canonical_name"))
        if not sp or sp not in meta:
            continue
        vectors = set(x for x in (rec.get("vectors") or []) if x)
        for rel in rec.get("relationships") or []:
            if rel.get("vector"):
                vectors.add(rel["vector"])
            vector_triplets[rel.get("vector") or ""] += 1
        orders = [o for o in (rec.get("vector_orders") or []) if o]
        for o in orders:
            for label in transmission_labels(rec):
                vector_transmission[(o, label)].add(sp)
        for v in vectors:
            vector_viruses[v].add(sp)
            for o in orders:
                vector_orders[v][o] += 1
    vector_rows = []
    for v, sps in vector_viruses.items():
        vector_rows.append({
            "label": v,
            "sub": ", ".join(o for o, _ in vector_orders[v].most_common(2)),
            "value": len(sps),
            "value2": vector_triplets.get(v, 0),
            "tags": [o for o, _ in vector_orders[v].most_common(3)],
            "examples": rank_examples(sps),
            "href": "/relations/?tab=vector&q=" + _urlq(v),
            "search": v + " " + " ".join(o for o, _ in vector_orders[v].most_common(5)),
        })
    vector_rows.sort(key=lambda r: (-r["value"], r["label"].lower()))
    vector_rows = vector_rows[:400]

    # ── 传播方式 ──────────────────────────────────────────────────────────
    print("Aggregating transmission …")
    transmission_viruses = defaultdict(set)
    transmission_families = defaultdict(Counter)
    for rec in vec.get("viruses", []):
        sp = canon(rec.get("canonical_name"))
        if not sp or sp not in meta:
            continue
        for label in transmission_labels(rec):
            transmission_viruses[label].add(sp)
            transmission_families[label][family_of(sp, meta, tsv_family)] += 1
    transmission_rows = []
    for label, sps in transmission_viruses.items():
        transmission_rows.append({
            "label": label,
            "sub": TRANSMISSION_GROUPS.get(label, "Other"),
            "value": len(sps),
            "value2": 0,
            "tags": [f[0] for f in transmission_families[label].most_common(4)],
            "examples": rank_examples(sps),
            "href": "/relations/?tab=mode&q=" + _urlq(label),
            "search": label + " " + TRANSMISSION_GROUPS.get(label, "") + " " +
                      " ".join(f[0] for f in transmission_families[label].most_common(6)),
        })
    transmission_rows.sort(key=lambda r: (-r["value"], r["label"]))

    # 媒介目 × 传播方式矩阵（去重病毒数）
    order_viruses = defaultdict(set)
    for (o, _label), sps in vector_transmission.items():
        order_viruses[o] |= sps
    top_vector_orders = [k for k, _ in sorted(order_viruses.items(),
                                              key=lambda kv: (-len(kv[1]), kv[0]))[:10]]
    t_labels = [r["label"] for r in transmission_rows]
    vector_matrix = {
        "title_en": "Vector order × transmission mode",
        "title_zh": "媒介目 × 传播方式",
        "x_label_en": "Transmission mode", "x_label_zh": "传播方式",
        "y_label_en": "Vector order", "y_label_zh": "媒介目",
        "x": t_labels,
        "y": top_vector_orders,
        "z": [[len(vector_transmission.get((o, lab), set())) for lab in t_labels]
              for o in top_vector_orders],
        "note_en": "Distinct viruses shared by each vector order and transmission route; a virus can appear in several cells.",
        "note_zh": "每个媒介目与传播途径共享的去重病毒数；同一病毒可出现在多个格子。",
    }

    # ── 管控 ──────────────────────────────────────────────────────────────
    print("Aggregating control measures …")
    control = load_json(DATA, "control_strategies.json")
    control_rows = []
    for i, s in enumerate(control.get("strategies") or [], 1):
        fams = [x.get("name") for x in (s.get("top_families") or []) if x.get("name")]
        vecs = [x.get("name") for x in (s.get("top_vectors") or []) if x.get("name")]
        control_rows.append({
            "label": s.get("name_en") or s.get("key") or "",
            "sub": s.get("name_zh") or "",
            "value": int(s.get("virus_count") or 0),
            "value2": int(s.get("relation_count") or 0),
            "tags": fams[:4],
            "examples": vecs[:MAX_EXAMPLES],
            "example_kind": "vector",
            "href": "/control/?q=" + _urlq(s.get("name_en") or s.get("key") or ""),
            "search": " ".join([s.get("name_en") or "", s.get("name_zh") or "",
                                s.get("key") or "", " ".join(fams)]),
            "key": s.get("key") or "",
            "desc_en": s.get("desc_en") or "",
            "desc_zh": s.get("desc_zh") or "",
        })
    control_rows.sort(key=lambda r: (-r["value"], r["label"]))

    reg_status = Counter()
    reg_iso = defaultdict(set)
    for s in species:
        for st in s.get("reg_statuses") or []:
            reg_status[st] += 1
        for iso in s.get("reg_jurisdictions") or []:
            reg_iso[str(iso).upper()].add(s["name"])
    regulatory_rows = []
    for st, n in reg_status.most_common():
        regulatory_rows.append({
            "label": st.replace("_", " "),
            "sub": "regulatory status",
            "value": n,
            "value2": 0,
            "tags": [],
            "examples": [],
            "href": "/control/",
            "search": st,
        })
    for iso, sps in sorted(reg_iso.items(), key=lambda kv: -len(kv[1]))[:30]:
        regulatory_rows.append({
            "label": iso,
            "sub": "jurisdiction",
            "value": len(sps),
            "value2": 0,
            "tags": [],
            "examples": rank_examples(sps),
            "href": "/country/?iso3=" + iso,
            "search": iso,
        })

    # ── 检疫病毒 ──────────────────────────────────────────────────────────
    # 一个病毒一行：value = 列出该病毒的辖区数，value2 = 状态数；
    # tags 为检疫/RNQP 等状态，examples 为辖区 ISO-3（可下钻 /country/）。
    quarantine_rows = []
    for s in species:
        js = sorted({str(x).strip().upper()
                     for x in (s.get("reg_jurisdictions") or []) if str(x).strip()})
        sts = []
        for st in s.get("reg_statuses") or []:
            st = str(st).strip().lower()
            if st and st not in sts:
                sts.append(st)
        if not js and not sts:
            continue
        fam = family_of(s["name"], meta, tsv_family)
        quarantine_rows.append({
            "label": s["name"],
            "sub": fam,
            "value": len(js),
            "value2": len(sts),
            "value3": int(s.get("reg_latest_year") or 0) or None,
            "tags": [REG_STATUS_LABELS.get(st, st.replace("_", " ")) for st in sts][:4],
            "tags_zh": [REG_STATUS_LABELS_ZH.get(st, st.replace("_", " ")) for st in sts][:4],
            "status_keys": sts,
            "examples": js[:5],
            "example_kind": "country",
            "flag": "Single jurisdiction" if len(js) == 1 else "",
            "flag_zh": "仅单一辖区" if len(js) == 1 else "",
            "coverage": {
                "papers": int(s.get("n_papers") or 0),
                "photos": int(s.get("n_photos") or 0),
                "outbreaks": int(s.get("n_outbreaks") or 0),
                "evidence": int(s.get("n_evidence") or 0),
            },
            "href": "/viruspage/?q=" + _urlq(s["name"]),
            "search": " ".join([s["name"], fam, " ".join(js)] + sts),
        })
    quarantine_rows.sort(key=lambda r: (-r["value"], -r["value2"], r["label"].lower()))

    status_options = [{
        "key": st,
        "label": REG_STATUS_LABELS.get(st, st.replace("_", " ")),
        "label_zh": REG_STATUS_LABELS_ZH.get(st, st.replace("_", " ")),
        "count": n,
    } for st, n in reg_status.most_common()]
    status_keys = [o["key"] for o in status_options]
    top_reg_iso = sorted(reg_iso.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:15]
    q_matrix_cells = defaultdict(set)
    for s in species:
        js = {str(x).strip().upper()
              for x in (s.get("reg_jurisdictions") or []) if str(x).strip()}
        sts = {str(x).strip().lower()
               for x in (s.get("reg_statuses") or []) if str(x).strip()}
        for iso in js:
            for st in sts & set(status_keys):
                q_matrix_cells[(iso, st)].add(s["name"])
    quarantine_matrix = {
        "title_en": "Jurisdiction × quarantine status",
        "title_zh": "辖区 × 检疫状态",
        "x_label_en": "Status", "x_label_zh": "状态",
        "y_label_en": "Jurisdiction", "y_label_zh": "辖区",
        "x": [REG_STATUS_LABELS.get(st, st) for st in status_keys],
        "y": [iso for iso, _ in top_reg_iso],
        "z": [[len(q_matrix_cells.get((iso, st), set())) for st in status_keys]
              for iso, _ in top_reg_iso],
        "note_en": "Distinct viruses per jurisdiction and status; top 15 jurisdictions by regulated virus count.",
        "note_zh": "各辖区 × 状态下的去重病毒数；辖区取受管制病毒数前 15。",
    }

    # ── 汇总 ──────────────────────────────────────────────────────────────
    _year_span = sorted(year_records)
    strict_families, strict_genera = strict_taxonomy_counts()
    totals = {
        "species": len(species),
        "records": int(len(df)),
        "years": len(year_rows),
        "year_min": _year_span[0] if _year_span else None,
        "year_max": _year_span[-1] if _year_span else None,
        "countries": len([r for r in country_rows if r["iso3"]]),
        "hosts": len(host_viruses),
        # Directory labels can include unclassified names outside the strict baseline.
        # Directory labels and the strict ICTV baseline are separate denominators.
        "families": strict_families,
        "genera": strict_genera,
        "taxonomy_release": taxonomy_release() if strict_families else None,
        "host_limit": HOST_DISPLAY_LIMIT,
        "family_labels": len(family_species),
        "genus_labels": len(genus_species),
        "vectors": len(vector_viruses),
        "symptoms": len(symptom_rows),
        "control_viruses": int((control.get("summary") or {}).get("viruses") or 0),
        "regulated": sum(1 for s in species if s.get("reg_count")),
        "quarantine_viruses": len(quarantine_rows),
    }

    payload = {
        "schema": "pvdb-explore-index/1",
        "generated_at": snapshot.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "totals": totals,
        "dimensions": {
            "country": {
                "title_en": "Country / region",
                "title_zh": "国家 / 地区",
                "desc_en": "Number of unique viruses associated with each country in the database.",
                "desc_zh": "每个国家/地区在库中关联的独立病毒数；可下钻到该国的检疫状态与报道病毒。",
                "value_label_en": "Viruses",
                "value_label_zh": "病毒数",
                "value2_label_en": "Records",
                "value2_label_zh": "序列记录",
                "value3_label_en": "Regulated",
                "value3_label_zh": "受管控",
                "rows": country_rows,
            },
            "time": {
                "title_en": "Time period",
                "title_zh": "时间段",
                **TIME_DESCRIPTION,
                "value_label_en": "Records",
                "value_label_zh": "序列记录",
                "value2_label_en": "Species first recorded",
                "value2_label_zh": "库内首次记录物种数",
                "value3_label_en": "Location labels",
                "value3_label_zh": "地理标签数",
                "rows": year_rows,
                "rows_decade": decade_rows,
                "rows_5year": fiveyear_rows,
                "granularities": [
                    {"key": "year", "label_en": "By year", "label_zh": "按年", "rows_key": "rows"},
                    {"key": "decade", "label_en": "By decade", "label_zh": "按十年", "rows_key": "rows_decade"},
                    {"key": "five_year", "label_en": "By 5 years", "label_zh": "按五年", "rows_key": "rows_5year"},
                ],
                "heatmap": family_heatmap,
            },
            "host": {
                "title_en": "Host plant",
                "title_zh": "宿主植物",
                "desc_en": "Hosts recorded for at least one virus, ranked by associated viruses; switch between species, genus, family and order.",
                "desc_zh": "至少关联一种病毒的宿主，按关联病毒数排序；可切换物种 / 属 / 科 / 目。",
                "value_label_en": "Viruses",
                "value_label_zh": "病毒数",
                "value2_label_en": "Host links",
                "value2_label_zh": "宿主关联",
                "rows": host_rows,
                "rows_genus": host_rows_genus,
                "rows_family": host_rows_family,
                "rows_order": host_rows_order,
                "levels": [
                    {"key": "species", "label_en": "Host species", "label_zh": "宿主物种", "rows_key": "rows"},
                    {"key": "genus", "label_en": "Host genus", "label_zh": "宿主属", "rows_key": "rows_genus"},
                    {"key": "family", "label_en": "Host family", "label_zh": "宿主科", "rows_key": "rows_family"},
                    {"key": "order", "label_en": "Host order", "label_zh": "宿主目", "rows_key": "rows_order"},
                ],
                "matrix": host_matrix,
            },
            "genome": {
                "title_en": "Molecular type",
                "title_zh": "分子类型",
                "desc_en": "Virus species grouped by genome molecule type (dsDNA, ssDNA, dsRNA, ssRNA(+/-), reverse-transcribing).",
                "desc_zh": "按基因组分子类型分组（dsDNA、ssDNA、dsRNA、ssRNA(+/-)、逆转录等）。",
                "value_label_en": "Viruses",
                "value_label_zh": "病毒数",
                "value2_label_en": "Records",
                "value2_label_zh": "序列记录",
                "rows": genome_rows,
            },
            "structure": {
                "title_en": "Genome structure",
                "title_zh": "节段 / 非节段",
                "desc_en": "Segmented versus non-segmented genomes, based on GenBank segment annotations.",
                "desc_zh": "按 GenBank 节段注释区分节段/非节段基因组；缺少节段标注的记录按非节段计。",
                "value_label_en": "Viruses",
                "value_label_zh": "病毒数",
                "value2_label_en": "Records",
                "value2_label_zh": "序列记录",
                "rows": structure_rows,
            },
            "symptom": {
                "title_en": "Symptom",
                "title_zh": "症状",
                "desc_en": "Field symptoms linked to candidate viruses, from DPV / EPPO / literature and figure captions. The host + symptom differential is integrated on this page.",
                "desc_zh": "田间症状关联的候选病毒，证据来自 DPV / EPPO / 文献与图注；宿主 + 症状鉴别工具已整合在本页。",
                "value_label_en": "Viruses",
                "value_label_zh": "病毒数",
                "value2_label_en": "Symptom–record links",
                "value2_label_zh": "症状-记录关联",
                "rows": symptom_rows,
            },
            "taxonomy": {
                "title_en": "Family & genus",
                "title_zh": "病毒科 / 属",
                "desc_en": "ICTV plant-virus families and genera with species and GenBank record counts.",
                "desc_zh": "目录中的科属标签、对应物种数和 GenBank 记录数，可前往分类知识库。",
                "value_label_en": "Species",
                "value_label_zh": "物种数",
                "value2_label_en": "Genera",
                "value2_label_zh": "属数",
                "value3_label_en": "Records",
                "value3_label_zh": "序列记录",
                "rows": taxonomy_rows,
            },
            "vector": {
                "title_en": "Vector",
                "title_zh": "媒介",
                "desc_en": "Arthropod, nematode and fungal vectors with the number of viruses they transmit.",
                "desc_zh": "节肢动物、线虫与真菌媒介，以及各自传播的病毒数。",
                "value_label_en": "Viruses",
                "value_label_zh": "病毒数",
                "value2_label_en": "Triplets",
                "value2_label_zh": "关系三元组",
                "rows": vector_rows,
                "matrix": vector_matrix,
            },
            "transmission": {
                "title_en": "Transmission mode",
                "title_zh": "传播方式",
                "desc_en": "Biological vector transmission, seed/propagation material, mechanical and environmental routes.",
                "desc_zh": "生物媒介传播、种子/繁殖材料、机械与环境传播等途径。",
                "value_label_en": "Viruses",
                "value_label_zh": "病毒数",
                "rows": transmission_rows,
            },
            "control": {
                "title_en": "Control & regulation",
                "title_zh": "管控方式",
                "desc_en": "Curated control strategies and quarantine/regulatory status.",
                "desc_zh": "精选防控策略与检疫/监管状态。",
                "value_label_en": "Viruses",
                "value_label_zh": "病毒数",
                "value2_label_en": "Relations",
                "value2_label_zh": "关系数",
                "rows": control_rows,
                "regulatory": regulatory_rows,
            },
            "quarantine": {
                "title_en": "Quarantine viruses",
                "title_zh": "检疫病毒",
                "desc_en": "Virus species listed under quarantine, RNQP or other official control measures, ranked by the number of jurisdictions; each row links the statuses and jurisdictions behind it.",
                "desc_zh": "列入检疫、RNQP 或其他官方管控措施的病毒物种，按辖区数排序；每行可展开状态与辖区。",
                "value_label_en": "Jurisdictions",
                "value_label_zh": "辖区数",
                "value2_label_en": "Status count",
                "value2_label_zh": "状态数",
                "value3_label_en": "Latest year",
                "value3_label_zh": "最近年份",
                "rows": quarantine_rows,
                "status_options": status_options,
                "matrix": quarantine_matrix,
                "regulatory": regulatory_rows,
            },
        },
    }

    os.makedirs(OUT_DIR, exist_ok=True)
    tmp = OUT_JSON + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, OUT_JSON)
    write_hub(payload)
    print("Wrote %s (%.1f MB)" % (OUT_JSON, os.path.getsize(OUT_JSON) / 1024 / 1024))
    for key, size in write_dim_slices(payload):
        print("Wrote explore_dim_%s.json (%.1f KB)" % (key, size / 1024))
    print("Totals:", json.dumps(totals, ensure_ascii=False))
    for k, d in payload["dimensions"].items():
        print("  %-12s %d rows" % (k, len(d["rows"])))


def _urlq(s):
    from urllib.parse import quote
    return quote(str(s or ""), safe="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hub-only", action="store_true",
                        help="Refresh overview and snapshot history from the existing index only")
    if parser.parse_args().hub_only:
        write_hub(load_json(OUT_JSON))
    else:
        main()
