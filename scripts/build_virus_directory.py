# -*- coding: utf-8 -*-
"""Build the public virus directory index used by /viruses/.

Inputs are existing platform products (no external scraping):
  - src/tools/coverage_audit/out/coverage_matrix.tsv
  - src/web/site/phylo/data/MSL41_species.tsv
  - data/site/virus_regulatory_status.json
  - data/site/outbreak_context.json
  - data/site/evidence.json
  - data/site/host_analysis/virus_host_range.tsv

Output:
  - data/site/virus_directory.json     (API / legacy directory)
  - data/site/virus_entity_lookup.json (reference 实体卡片，惰性加载)
  - data/site/virus_filter_index.json  (reference 记录表实体筛选索引)
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src/knowledge/outbreak_context"))
import normalize  # noqa: E402

COVERAGE = os.path.join(ROOT, "src/tools/coverage_audit", "out", "coverage_matrix.tsv")
MSL = os.path.join(ROOT, "src/web/site", "phylo", "data", "MSL41_species.tsv")
HOST_RANGE = os.path.join(ROOT, "data", "site", "host_analysis", "virus_host_range.tsv")
NAME_MAP = os.path.join(ROOT, "data", "site", "name_mapping.tsv")
FULL_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
REG = os.path.join(ROOT, "data", "site", "virus_regulatory_status.json")
CONTEXT = os.path.join(ROOT, "data", "site", "outbreak_context.json")
EVIDENCE = os.path.join(ROOT, "data", "site", "evidence.json")
OUT = os.path.join(ROOT, "data", "site", "virus_directory.json")
# 实体卡片抽屉（reference 页惰性加载）：只保留弹窗需要的字段
LOOKUP_OUT = os.path.join(ROOT, "data", "site", "virus_entity_lookup.json")
# 记录级表格的实体筛选索引（reference 页首屏加载）：物种 → 科/属/法规/资产位掩码
FILTER_OUT = os.path.join(ROOT, "data", "site", "virus_filter_index.json")
# 物种级清单（替代旧 /viruses/ 的 CSV 导出）
CSV_OUT = os.path.join(ROOT, "data", "site", "virus_entity_index.csv")

# 资产位掩码，与 /viruses/ 的 asset 选项一一对应
ASSET_BITS = {
    "genome": 1,
    "primers": 2,
    "structures": 4,
    "photos": 8,
    "dpv": 16,
    "symptom": 32,
    "vector": 64,
    "outbreak": 128,
}


def norm_key(value):
    """跨表名匹配：小写、去变音符号、非字母数字折叠为空格。"""
    s = unicodedata.normalize("NFKD", (value or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def file_fingerprint(path):
    """返回 (sha256, mtime_iso, size)。用于页面/CI 判断索引是否落后于源矩阵。
    Hash 前把 CRLF 归一为 LF：git 在不同平台 checkout 的换行差异不应造成假告警。"""
    if not os.path.exists(path):
        return None, None, None
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk.replace(b"\r\n", b"\n"))
    st = os.stat(path)
    mtime = datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds")
    return h.hexdigest(), mtime, st.st_size


def asset_mask(sp):
    mask = 0
    if sp["n_complete"] > 0:
        mask |= ASSET_BITS["genome"]
    if sp["n_primers"] > 0:
        mask |= ASSET_BITS["primers"]
    if sp["n_structures"] > 0:
        mask |= ASSET_BITS["structures"]
    if sp["n_photos"] > 0:
        mask |= ASSET_BITS["photos"]
    if sp["has_dpv"]:
        mask |= ASSET_BITS["dpv"]
    if sp["has_symptom"]:
        mask |= ASSET_BITS["symptom"]
    if sp["has_vector"] or sp["n_vectors"] > 0:
        mask |= ASSET_BITS["vector"]
    if sp["n_outbreaks"] > 0:
        mask |= ASSET_BITS["outbreak"]
    return mask


def read_tsv(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    yield from csv.DictReader(text.splitlines(), delimiter="\t")


def as_int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return 0


def as_float(v):
    try:
        return round(float(str(v).strip()), 3)
    except (TypeError, ValueError):
        return 0.0


def load_taxonomy():
    out = {}
    if not os.path.exists(MSL):
        return out
    for r in read_tsv(MSL):
        sp = (r.get("Species") or "").strip()
        if sp:
            out[normalize.norm_key(sp)] = {
                "family": (r.get("Family") or "").strip(),
                "genus": (r.get("Genus") or "").strip(),
                "order": (r.get("Order") or "").strip(),
                "genome": (r.get("Genome") or "").strip(),
            }
    return out


def load_hosts():
    out = {}
    if not os.path.exists(HOST_RANGE):
        return out
    for r in read_tsv(HOST_RANGE):
        sp = (r.get("Species") or "").strip()
        if not sp:
            continue
        hosts = [x.strip() for x in re.split(r"[;|]", r.get("Host_List") or "") if x.strip()]
        rec = {"host_range": (r.get("Host_Range") or "").strip(), "examples": hosts[:3]}
        for key in {normalize.norm_key(sp), (normalize.match_pest(sp)[1] or "")}:
            if key:
                out.setdefault(key, rec)
    return out


def load_name_map():
    out = {}
    if not os.path.exists(NAME_MAP):
        return out
    for r in read_tsv(NAME_MAP):
        ictv = (r.get("ICTV_Name") or "").strip()
        if not ictv:
            continue
        key = normalize.norm_key(ictv)
        vals = out.setdefault(key, [])
        for field in ("Abbreviation", "Common_Name"):
            v = (r.get(field) or "").strip()
            if v and v.lower() != ictv.lower() and v not in vals:
                vals.append(v)
    return out


def load_genome_info():
    """Modal molecule type/topology/length per species from our own GenBank metadata."""
    mol = defaultdict(Counter)
    topo = defaultdict(Counter)
    lens = defaultdict(Counter)
    complete_lens = defaultdict(Counter)
    if not os.path.exists(FULL_INFO):
        return {}
    for r in read_tsv(FULL_INFO):
        sp = (r.get("Species_ICTV") or r.get("Species_NCBI") or "").strip()
        if not sp:
            continue
        key = normalize.norm_key(sp)
        m = (r.get("Molecule_type") or "").strip()
        t = (r.get("Topology") or "").strip()
        if m:
            mol[key][m] += 1
        if t:
            topo[key][t] += 1
        try:
            length = int(str(r.get("Length") or "").strip())
        except ValueError:
            length = 0
        if length > 0:
            lens[key][length] += 1
            if (r.get("Nuc_Completeness") or "").strip().lower() == "complete":
                complete_lens[key][length] += 1
    out = {}
    for key in set(mol) | set(topo) | set(lens):
        out[key] = {
            "molecule": mol[key].most_common(1)[0][0] if mol[key] else "",
            "topology": topo[key].most_common(1)[0][0] if topo[key] else "",
            "length": max(complete_lens[key]) if complete_lens[key] else (max(lens[key]) if lens[key] else None),
        }
    return out


def load_country_top():
    out = defaultdict(Counter)
    if not os.path.exists(FULL_INFO):
        return out
    for r in read_tsv(FULL_INFO):
        sp = (r.get("Species_ICTV") or r.get("Species_NCBI") or "").strip()
        if not sp:
            continue
        iso = (r.get("Country_ISO3") or "").strip()
        if not iso:
            geo = (r.get("Geo_Location") or "").strip()
            if not geo and (r.get("USA") or "").strip():
                geo = "USA"
            if geo:
                country = geo.split(":")[0].split(",")[0].strip()
                iso, _name = normalize.country_from_text(country)
        if iso:
            out[normalize.norm_key(sp)][iso] += 1
    return out


def load_regulatory():
    out = {}
    if not os.path.exists(REG):
        return out
    for r in json.load(open(REG, encoding="utf-8")):
        name = (r.get("virus_ictv_name") or "").strip()
        if not name:
            continue
        key = normalize.norm_key(name)
        rec = out.setdefault(key, {"count": 0, "jurisdictions": set(), "statuses": set(), "years": []})
        rec["count"] += 1
        j = (r.get("jurisdiction_id") or r.get("jurisdiction_name") or "").strip()
        if j:
            rec["jurisdictions"].add(j)
        s = (r.get("status_group") or "").strip()
        if s:
            rec["statuses"].add(s)
        if r.get("year_added"):
            rec["years"].append(as_int(r["year_added"]))
    return out


def load_context():
    out = {}
    if not os.path.exists(CONTEXT):
        return out
    for r in json.load(open(CONTEXT, encoding="utf-8")):
        name = (r.get("virus_ictv_name") or "").strip()
        if not name:
            continue
        key = normalize.norm_key(name)
        rec = out.setdefault(key, {"count": 0, "latest": ""})
        rec["count"] += 1
        d = (r.get("date") or "").strip()
        if d > rec["latest"]:
            rec["latest"] = d
    return out


def load_evidence():
    out = Counter()
    if not os.path.exists(EVIDENCE):
        return out
    for r in json.load(open(EVIDENCE, encoding="utf-8")):
        name = (r.get("species") or "").strip()
        if name:
            out[normalize.norm_key(name)] += 1
    return out


def main():
    source_sha, source_mtime, source_size = file_fingerprint(COVERAGE)
    tax = load_taxonomy()
    hosts = load_hosts()
    reg = load_regulatory()
    ctx = load_context()
    ev = load_evidence()
    name_map = load_name_map()
    genome_info = load_genome_info()
    country_top = load_country_top()

    species = []
    for r in read_tsv(COVERAGE):
        if (r.get("plant_scope") or "").strip() != "1":
            continue
        name = (r.get("ictv_name") or "").strip()
        if not name:
            continue
        key = normalize.norm_key(name)
        t = tax.get(key, {})
        gi = genome_info.get(key, {})
        h = hosts.get(key, {})
        rg = reg.get(key)
        cx = ctx.get(key)
        aliases = list(name_map.get(key, []))
        for x in re.split(r"[;|]", r.get("ncbi_names") or ""):
            x = x.strip()
            if x and x.lower() != name.lower() and x not in aliases:
                aliases.append(x)
        aliases_total = len(aliases)
        aliases = aliases[:6]
        species.append({
            "name": name,
            "aliases": aliases,
            "aliases_total": aliases_total,
            "family": (r.get("family") or t.get("family") or "").strip(),
            "genus": (r.get("genus") or t.get("genus") or "").strip(),
            "host_source": (r.get("host_source") or "").strip(),
            "order": (t.get("order") or "").strip(),
            "genome": (t.get("genome") or gi.get("molecule") or "").strip(),
            "topology": (gi.get("topology") or "").strip(),
            "length": gi.get("length"),
            "n_full": as_int(r.get("n_full")),
            "n_complete": as_int(r.get("n_complete")),
            "n_refseq": as_int(r.get("n_refseq")),
            "n_countries": as_int(r.get("n_countries")),
            "countries_top": [{"iso3": k, "count": v} for k, v in country_top.get(key, Counter()).most_common(5)],
            "host_count": max(as_int(r.get("n_hosts_curated")), as_int(r.get("n_hosts_metadata"))),
            "host_curated": as_int(r.get("n_hosts_curated")),
            "host_metadata": as_int(r.get("n_hosts_metadata")),
            "host_examples": (h.get("examples") or [])[:3],
            "host_range": (h.get("host_range") or "").strip(),
            "n_vectors": as_int(r.get("n_vector_rel")),
            "has_vector": (r.get("has_vector") or "").strip() == "1",
            "n_primers": as_int(r.get("primers_count")),
            "n_structures": as_int(r.get("structure_proteins")),
            "n_photos": as_int(r.get("photos_count")),
            "n_papers": as_int(r.get("n_papers")),
            "has_symptom": (r.get("has_symptom") or "").strip() == "1",
            "has_dpv": (r.get("has_dpv") or "").strip() == "1",
            "priority": as_float(r.get("priority_score")),
            "year_min": as_int(r.get("year_min")) or None,
            "year_max": as_int(r.get("year_max")) or None,
            "reg_count": rg["count"] if rg else 0,
            "reg_jurisdictions": sorted(rg["jurisdictions"]) if rg else [],
            "reg_statuses": sorted(rg["statuses"]) if rg else [],
            "reg_latest_year": max(rg["years"]) if rg and rg["years"] else None,
            "n_outbreaks": cx["count"] if cx else 0,
            "latest_outbreak": cx["latest"] if cx else "",
            "n_evidence": ev.get(key, 0),
            "url": "/virus/" + name.replace(" ", "%20"),
        })

    species.sort(key=lambda x: x["name"].lower())
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "n_species": len(species),
        "n_families": len({x["family"] for x in species if x["family"]}),
        "n_genera": len({x["genus"] for x in species if x["genus"]}),
        "n_regulated": sum(1 for x in species if x["reg_count"]),
        "n_with_genome": sum(1 for x in species if x["n_complete"]),
        "n_with_hosts": sum(1 for x in species if x["host_curated"]),
        "n_with_metadata_hosts": sum(1 for x in species if x["host_metadata"]),
        "n_with_primers": sum(1 for x in species if x["n_primers"]),
        "n_with_structures": sum(1 for x in species if x["n_structures"]),
        "n_with_photos": sum(1 for x in species if x["n_photos"]),
        "n_with_countries": sum(1 for x in species if x["n_countries"]),
        "host_source_counts": dict(Counter(x["host_source"] for x in species if x.get("host_source"))),
        "note": "Plant-scope entries from the local coverage matrix. Counts are local records, not a global distribution; missing data means not curated, not absent. host_source: ictv=VMR MSL41 Host source, ncbi=NCBI/GenBank host metadata, other=curated/literature/unknown.",
        "source": {
            "path": os.path.relpath(COVERAGE, ROOT),
            "sha256": source_sha,
            "mtime": source_mtime,
            "bytes": source_size,
        },
        "species": species,
    }
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, OUT)

    # ── reference 页实体卡片 / 筛选索引 ──────────────────────────────
    lookup = {}
    lookup_alias = {}
    lookup_exact = {}
    filter_rows = []
    filter_alias = {}
    for sp in species:
        base_key = norm_key(sp["name"])
        key = base_key
        # 归一化后重名（如 hyphen 变体）不覆盖：追加 #2，#3…，exact 表保留两种写法
        if key in lookup:
            n = 2
            while "%s#%d" % (base_key, n) in lookup:
                n += 1
            key = "%s#%d" % (base_key, n)
        lookup_exact[sp["name"].strip().lower()] = key
        lookup[key] = {
            "n": sp["name"],
            "a": sp["aliases"],
            "f": sp["family"],
            "g": sp["genus"],
            "hs": sp["host_source"],
            "o": sp["order"],
            "gm": sp["genome"],
            "tp": sp["topology"],
            "l": sp["length"],
            "nf": sp["n_full"],
            "nc": sp["n_complete"],
            "hc": sp["host_count"],
            "hx": sp["host_examples"],
            "nco": sp["n_countries"],
            "ct": [c["iso3"] for c in sp["countries_top"]],
            "nv": sp["n_vectors"],
            "np": sp["n_primers"],
            "ns": sp["n_structures"],
            "nph": sp["n_photos"],
            "npa": sp["n_papers"],
            "sy": 1 if sp["has_symptom"] else 0,
            "dpv": 1 if sp["has_dpv"] else 0,
            "rg": sp["reg_count"],
            "rj": sp["reg_jurisdictions"],
            "no": sp["n_outbreaks"],
            "ev": sp["n_evidence"],
            "pr": sp["priority"],
            "u": sp["url"],
        }
        for alias in sp["aliases"]:
            ak = norm_key(alias)
            if ak and ak not in lookup and ak not in lookup_alias:
                lookup_alias[ak] = key

        row_idx = len(filter_rows)
        filter_rows.append([
            sp["name"], sp["family"], sp["genus"],
            sp["reg_count"], asset_mask(sp), sp["aliases"],
        ])
        for alias in [sp["name"]] + sp["aliases"]:
            ak = norm_key(alias)
            if ak and ak not in filter_alias:
                filter_alias[ak] = row_idx

    lookup_payload = {
        "generated_at": payload["generated_at"],
        "source": payload["source"],
        "n": len(lookup),
        "entities": lookup,
        "exact": lookup_exact,
        "alias": lookup_alias,
    }
    tmp = LOOKUP_OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(lookup_payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, LOOKUP_OUT)

    filter_payload = {
        "generated_at": payload["generated_at"],
        "source": payload["source"],
        "n": len(filter_rows),
        "rows": filter_rows,
        "alias": filter_alias,
    }
    tmp = FILTER_OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(filter_payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, FILTER_OUT)

    # 物种级 CSV：替代旧 /viruses/ 的一键导出
    csv_cols = [
        "name", "aliases", "family", "genus", "host_source", "order", "genome", "topology", "length",
        "n_full", "n_complete", "n_countries", "host_count", "host_curated",
        "n_primers", "n_structures", "n_photos", "n_papers", "has_dpv",
        "has_symptom", "n_outbreaks", "reg_count", "reg_jurisdictions",
        "n_evidence", "priority", "url",
    ]
    tmp = CSV_OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(csv_cols)
        for sp in species:
            writer.writerow([
                sp["name"], "; ".join(sp["aliases"]), sp["family"], sp["genus"],
                sp["host_source"], sp["order"], sp["genome"], sp["topology"], sp["length"],
                sp["n_full"], sp["n_complete"], sp["n_countries"], sp["host_count"],
                sp["host_curated"], sp["n_primers"], sp["n_structures"], sp["n_photos"],
                sp["n_papers"], int(sp["has_dpv"]), int(sp["has_symptom"]),
                sp["n_outbreaks"], sp["reg_count"], "; ".join(sp["reg_jurisdictions"]),
                sp["n_evidence"], sp["priority"], sp["url"],
            ])
    os.replace(tmp, CSV_OUT)

    print("wrote %s (%.1f KB)" % (os.path.relpath(OUT, ROOT), os.path.getsize(OUT) / 1024.0))
    print("wrote %s (%.1f KB)" % (os.path.relpath(LOOKUP_OUT, ROOT), os.path.getsize(LOOKUP_OUT) / 1024.0))
    print("wrote %s (%.1f KB)" % (os.path.relpath(FILTER_OUT, ROOT), os.path.getsize(FILTER_OUT) / 1024.0))
    print("wrote %s (%.1f KB)" % (os.path.relpath(CSV_OUT, ROOT), os.path.getsize(CSV_OUT) / 1024.0))
    print({k: payload[k] for k in ("n_species", "n_families", "n_genera", "n_regulated",
                                  "n_with_genome", "n_with_hosts", "n_with_primers",
                                  "n_with_structures", "n_with_photos", "host_source_counts")})


if __name__ == "__main__":
    main()
