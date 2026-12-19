#!/usr/bin/env python3
"""
Pre-generate dashboard_stats.json for the Reference DB Dashboard.

Reads Plant_Virus_Full.Info.tsv and Plant_Virus_Ref.Info.tsv,
computes all chart statistics server-side, writes a single small JSON
so the browser no longer has to parse 48MB of TSV.

Output: docs/data/dashboard_stats.json
Structure:
{
  "generated_at": "2026-07-17...",
  "full": { kpis, sequenceTypes, topHosts, topFamilies, moleculeTypes,
            collectionYears, releaseYears, topology, lengthBins },
  "ref":  { ...same... }
}

Usage:
  python3 generate_dashboard_stats.py
  # or with explicit paths:
  python3 generate_dashboard_stats.py --full path/Full.Info.tsv --ref path/Ref.Info.tsv -o out.json
"""
import csv
import json
import re
import sys
import argparse
from collections import Counter
from datetime import datetime
from pathlib import Path

YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
ACCESSION_RE = re.compile(r"^[A-Z]{1,3}_?\d+(?:\.\d+)?$")

# ── 地理分布（2026-12-08）：优先用 R3 归一后的 Country 列；老版 TSV 没有该列时
#    回退到 Geo_Location 国家段，并复用流水线的 country_normalize（可选依赖）。
_MISSING_COUNTRY = {
    "missing", "unknown", "not applicable", "not available", "not collected",
    "uncollected", "na", "n a", "none", "null", "unresolved", "unclassified",
    "not determined", "not known", "undetermined", "unspecified",
}
try:  # docs/data → docs → repo root → 1.Prepare_plant_virus_pipeline/lib
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "1.Prepare_plant_virus_pipeline" / "lib"))
    from country_normalize import normalize_geo as _normalize_geo
except Exception:  # pragma: no cover - 站点统计不因依赖缺失而失败
    _normalize_geo = None

# ── 基因组类型拼写归一：大小写/连字符/括号/空格变体合并为 ICTV 惯用写法
#    （ssRNA(+)→ssRNA+、ss-RNA→ssRNA、unknown/空→Unknown …），否则饼图
#    图例出现重复条目 (2026-10-30)
MOL_CANON = {
    "ssrna+": "ssRNA+",
    "ssrna-": "ssRNA-",
    "ssrna": "ssRNA",
    "ssrna+/-": "ssRNA+/-",
    "ssrna-rt": "ssRNA-RT",
    "dsrna": "dsRNA",
    "dsrna-rt": "dsRNA-RT",
    "ssdna": "ssDNA",
    "ssdna+": "ssDNA+",
    "ssdna-": "ssDNA-",
    "ssdna+/-": "ssDNA+/-",
    "dsdna": "dsDNA",
    "dsdna-rt": "dsDNA-RT",
    "cdna": "cRNA",
    "dna": "DNA",
    "rna": "RNA",
    "mrna": "mRNA",
}


def normalize_molecule(value):
    v = (value or "").strip().replace("(", "").replace(")", "")
    v = v.replace("⁺", "+").replace("⁻", "-").replace("＋", "+").replace("－", "-")
    v = re.sub(r"\s+", "", v)
    if not v:
        return "Unknown"
    k = v.lower()
    if k in ("unknown", "unknow", "na", "n/a", "notfound", "not_found"):
        return "Unknown"
    if k in MOL_CANON:
        return MOL_CANON[k]
    # 连字符宽容匹配：ss-rna → ssrna
    return MOL_CANON.get(k.replace("-", ""), v)


# ── Genome type（2026-12-12）：GenBank /mol_type 记录的是“被测序的那个分子”
#    （cRNA、mRNA、ssDNA(+/-) …），同一病毒的不同记录会给出不同值，饼图因此出现
#    ssRNA+ / ssRNA / RNA、cRNA / ssRNA- 这类语义重复的类别。改为按科级 Baltimore
#    分类（family_molecule_summary.tsv 的 Authoritative_Baltimore）归一到 7 个
#    基因组类型 + 类病毒 + 未分类；科未定的记录再用 mol_type 兜底。
BALTIMORE_LABEL = {
    "I": "dsDNA",
    "II": "ssDNA",
    "III": "dsRNA",
    "IV": "ssRNA(+)",
    "V": "ssRNA(-)",
    "VI": "ssRNA-RT",
    "VII": "dsDNA-RT",
    "viroid": "Viroid (ssRNA)",
}

# 科未定（无 VMR 归属）时把 mol_type 折到基因组类型：cRNA 是负义基因组的
# 互补链、mRNA 是正义转录本，可反推基因组极性；RNA / DNA / ssRNA 只说明核酸
# 种类、不含结构信息，归 Unclassified 而不是再造一个同名类别。
MOL_TO_GENOME = {
    "ssRNA+": "ssRNA(+)",
    "ssRNA-": "ssRNA(-)",
    "ssRNA+/-": "ssRNA(+/-)",
    "dsRNA": "dsRNA",
    "ssDNA": "ssDNA",
    "ssDNA+": "ssDNA",
    "ssDNA-": "ssDNA",
    "ssDNA+/-": "ssDNA",
    "dsDNA": "dsDNA",
    "dsDNA-RT": "dsDNA-RT",
    "ssRNA-RT": "ssRNA-RT",
    "cRNA": "ssRNA(-)",
    "mRNA": "ssRNA(+)",
}


def load_family_genome_map(here):
    """family → canonical genome type, from the curated family audit table."""
    out = {}
    for r in read_tsv(str(Path(here) / "family_molecule_summary.tsv")):
        fam = (r.get("Family") or "").strip()
        lab = BALTIMORE_LABEL.get((r.get("Authoritative_Baltimore") or "").strip())
        if fam and lab:
            out[fam] = lab
    return out


def normalize_topology(value):
    v = (value or "").strip()
    if not v:
        return "Not found"
    k = re.sub(r"[\s_\-]+", "", v).lower()
    if k == "linear":
        return "linear"
    if k == "circular":
        return "circular"
    return "Not found"


def normalize_family(value):
    """Clean raw GenBank family labels into ICTV-style family names.

    Drops empty values and accessions mistakenly stored in the Family column,
    and folds "unclassified Xviridae" into "Xviridae".
    """
    v = (value or "").strip()
    if not v or ACCESSION_RE.match(v):
        return ""
    if v.lower() in {"none", "null", "nan", "unknown", "unassigned"}:
        return ""
    return re.sub(r"(?i)^unclassified\s+", "", v).strip()


def load_plant_taxonomy(here):
    """Read the ICTV MSL41 plant-virus baseline used by /phylo/.

    Returns (plant_family_set, plant_genus_set, plant_genera_total, plant_species_total).
    """
    meta = {}
    p = here.parent / "phylo" / "taxonomy_tree.json"
    if p.exists():
        try:
            meta = json.loads(p.read_text(encoding="utf-8")).get("meta", {})
        except (OSError, ValueError):
            meta = {}
    families = {str(x).strip() for x in meta.get("plant_family_list", []) if str(x).strip()}
    genera = {str(x).strip() for x in meta.get("plant_genus_list", []) if str(x).strip()}
    species_family = {}
    pt = here.parent / "phylo" / "data" / "plant_taxa.tsv"
    if pt.exists():
        with open(pt, encoding="utf-8", errors="replace") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                if (row.get("rank") or "").strip() == "species":
                    sp = (row.get("species") or "").strip()
                    fam = (row.get("family") or "").strip()
                    if sp and fam:
                        species_family[sp] = fam
    return (families, genera,
            int(meta.get("plant_genera") or 0), int(meta.get("plant_species") or 0),
            species_family)


def build_genus_map(ref_rows):
    """Map species names in the reference table to their VMR genus."""
    mapping = {}
    for r in ref_rows:
        genus = (r.get("VMR_Genus") or "").strip()
        if not genus:
            continue
        for col in ("Species_ICTV", "Species_NCBI", "Species_Canonical"):
            name = (r.get(col) or "").strip()
            if name:
                mapping.setdefault(name, genus)
    return mapping



def _top(counter, n=20):
    return [[k, v] for k, v in counter.most_common(n) if k]


def _year_bins(rows, col):
    c = Counter()
    for r in rows:
        m = YEAR_RE.search(str(r.get(col, "") or ""))
        if m:
            c[m.group(0)] += 1
    return [[k, c[k]] for k in sorted(c.keys())]


def _length_bins(rows, col="Length", step=1000, max_len=20000):
    bins = Counter()
    for r in rows:
        try:
            v = int(float(r.get(col, 0) or 0))
        except (ValueError, TypeError):
            continue
        if 0 < v < max_len:
            b = (v // step) * step
            bins[b] += 1
    return [[f"{b}-{b + step - 1}", bins[b]] for b in sorted(bins.keys())]


def compute_stats(rows, has_vmr=False, has_category=False, family_col="Family",
                  plant_families=None, plant_genera=None, genus_map=None,
                  taxonomy_totals=None, family_genome=None, species_family=None):
    """Compute all dashboard stats from a list of dict rows.

    Family and genus KPIs follow the ICTV MSL41 plant-virus taxonomy:
    the reference table uses its VMR assignment, the full table normalizes
    raw GenBank labels and maps species names to VMR genera.
    """
    n = len(rows)
    # taxids
    taxids = {r.get("Taxid", "") for r in rows if r.get("Taxid", "")}
    # distinct ICTV species names
    species = {(r.get("Species_ICTV") or "").strip() for r in rows if (r.get("Species_ICTV") or "").strip()}

    # families / genera（按当前 Info 的科属注释统计：ICTV VMR MSL41 + ACVirus 重新分类）
    fam_counter = Counter()
    genera = set()
    fam_assigned = 0
    genus_assigned = 0
    if has_vmr:
        for r in rows:
            fam = (r.get("VMR_Family") or "").strip()
            if not fam and species_family:
                fam = species_family.get((r.get("Species_ICTV") or "").strip(), "")
            if fam:
                fam_counter[fam] += 1
                fam_assigned += 1
            genus = (r.get("VMR_Genus") or "").strip()
            if genus:
                genera.add(genus)
                genus_assigned += 1
    else:
        for r in rows:
            fam = normalize_family(r.get(family_col))
            if fam:
                fam_counter[fam] += 1
                fam_assigned += 1
        if genus_map:
            for r in rows:
                for col in ("Species_ICTV", "Species_NCBI"):
                    name = (r.get(col) or "").strip()
                    if name in genus_map:
                        genera.add(genus_map[name])
                        genus_assigned += 1
                        break

    # DNA / RNA（taxid 不重不漏：任一 DNA 记录记 DNA，其余记 RNA）
    dna_taxids = set()
    for r in rows:
        tid = (r.get("Taxid") or "").strip()
        v = (r.get("Molecule_Type2") or "").strip()
        if tid and v and 'DNA' in v:
            dna_taxids.add(tid)
    kpis_dna = len(dna_taxids & taxids)
    kpis_rna = len(taxids) - kpis_dna

    # segmented / nonsegmented (ref only has Category)
    # 卡片口径（2026-10-26 用户定版）：物种数 = 去重 NCBI TaxID（不锚 ICTV 命名合并）；
    # 节段/非节段按 taxid 不重不漏二分——有任何节段记录的 taxid 记节段，其余记非节段，
    # 两者相加 = 物种总数。记录条数仍保留在 JSON 供核对。
    seg = ns = None
    seg_species = ns_species = None
    if has_category:
        seg_tax = set()
        seg = ns = 0
        for r in rows:
            cat = str(r.get("Category", ""))
            tid = (r.get("Taxid") or "").strip()
            if cat.startswith("Segmented"):
                seg += 1
                if tid:
                    seg_tax.add(tid)
            elif cat.startswith("NonSegmented"):
                ns += 1
        seg_species = len(seg_tax & taxids)
        ns_species = len(taxids) - seg_species

    # Sequence Types (strip /ICTV)
    st = Counter()
    for r in rows:
        v = (r.get("Sequence_Type", "") or "Unknown").replace("/ICTV", "")
        st[v] += 1
    # Top Hosts
    hosts = Counter(r.get("Host", "") for r in rows if r.get("Host", ""))
    # Top Countries（2026-12-08；优先 Country 列，缺失时回退 Geo_Location 国家段）
    _geo_cache = {}

    def country_of(r):
        c = (r.get("Country") or "").strip()
        if c and c.lower() not in _MISSING_COUNTRY:
            return c
        geo = (r.get("Geo_Location") or "").strip()
        if not geo:
            return ""
        if geo in _geo_cache:
            return _geo_cache[geo]
        val = ""
        if _normalize_geo is not None:
            try:
                res = _normalize_geo(geo, r.get("USA", "") or "")
                if res.get("Geo_Level") in ("country", "country_subdivision", "territory", "historical"):
                    val = (res.get("Country") or "").strip()
            except Exception:
                val = ""
        if not val:
            val = geo.split(":")[0].strip()
        if val.lower() in _MISSING_COUNTRY:
            val = ""
        _geo_cache[geo] = val
        return val

    countries = Counter()
    for r in rows:
        c = country_of(r)
        if c:
            countries[c] += 1
    # Category 分布（完整/部分、节段/非节段、CDS 片段）
    cats = Counter((r.get("Category") or "").strip() for r in rows)
    cats = Counter({k: v for k, v in cats.items() if k})

    # 最近记录（按 Release_Date 倒序取 20 条，供 Full DB 的 Sequences 表直接展示）。
    # 优先挑有物种双名、宿主和国家的记录，避免把空元数据或科名误填进物种列的行放上表。
    def _parse_date(v):
        for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%Y-%m", "%Y"):
            try:
                return datetime.strptime(v, fmt)
            except Exception:
                continue
        return None

    def recent_records(limit=20):
        dated = []
        for r in rows:
            rel = (r.get("Release_Date") or "").strip()
            dt = _parse_date(rel) if rel else None
            if not dt:
                continue
            species = (r.get("Species_ICTV") or r.get("Species_NCBI") or "").strip()
            host = (r.get("Host") or "").strip()
            country = country_of(r)
            dated.append((dt, rel, r, species, host, country))
        dated.sort(key=lambda x: x[0], reverse=True)
        out = []
        for dt, rel, r, species, host, country in dated:
            if len(out) >= limit:
                break
            family = (r.get("VMR_Family") or r.get("Family") or "").strip()
            if " " not in species or not host or not country or species == family:
                continue
            out.append({
                "accession": (r.get("Accession") or "").strip(),
                "species": species,
                "family": family,
                "host": host,
                "country": country,
                "release": rel,
                "length": (r.get("Length") or "").strip(),
            })
        if len(out) < limit:  # 元数据稀疏时用最近记录补齐，至少保证表不为空
            for dt, rel, r, species, host, country in dated:
                if len(out) >= limit:
                    break
                acc = (r.get("Accession") or "").strip()
                if any(x["accession"] == acc for x in out):
                    continue
                out.append({
                    "accession": acc,
                    "species": species,
                    "family": (r.get("VMR_Family") or r.get("Family") or "").strip(),
                    "host": host,
                    "country": country,
                    "release": rel,
                    "length": (r.get("Length") or "").strip(),
                })
        return out
    recent = recent_records()

    # Genome type: 先按科的 Baltimore 分类归一，科未定时才用 mol_type 兜底
    def genome_type(r):
        fam = (r.get("VMR_Family") or "").strip() if has_vmr else normalize_family(r.get(family_col))
        if family_genome and fam in family_genome:
            return family_genome[fam]
        return MOL_TO_GENOME.get(normalize_molecule(r.get("Molecule_type")), "Unclassified")

    mol = Counter(genome_type(r) for r in rows)
    # Topology（大小写/下划线变体归一：Linear→linear、Not_Found→Not found）
    topo = Counter(normalize_topology(r.get("Topology")) for r in rows)

    totals = taxonomy_totals or {}
    return {
        "kpis": {
            "sequences": n,
            "taxids": len(taxids),
            "species": len(species),
            "families": len(fam_counter),
            "genera": len(genera),
            "family_assigned": fam_assigned,
            "family_coverage_pct": round(100.0 * fam_assigned / n, 2) if n else 0.0,
            "genus_assigned": genus_assigned,
            "genus_coverage_pct": round(100.0 * genus_assigned / n, 2) if n else 0.0,
            "segmented": seg,
            "nonsegmented": ns,
            "segmented_species": seg_species,
            "nonsegmented_species": ns_species,
            "dna_species": kpis_dna,
            "rna_species": kpis_rna,
        },
        "taxonomy": {
            "families": len(fam_counter),
            "genera": len(genera),
            "species": len(species),
        },
        "sequenceTypes": _top(st, 20),
        "topHosts": _top(hosts, 20),
        "topCountries": _top(countries, 20),
        "categoryCounts": _top(cats, 20),
        "recentRecords": recent,
        "topFamilies": _top(fam_counter, 20),
        "moleculeTypes": [[k, v] for k, v in mol.most_common() if k],
        "collectionYears": _year_bins(rows, "Collection_Date"),
        "releaseYears": _year_bins(rows, "Release_Date"),
        "topology": [[k, v] for k, v in topo.most_common() if k],
        "lengthBins": _length_bins(rows),
    }


def read_tsv(path):
    if not Path(path).exists():
        print(f"  [warn] not found: {path}", file=sys.stderr)
        return []
    with open(path, encoding="utf-8", errors="replace") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def main():
    ap = argparse.ArgumentParser()
    here = Path(__file__).resolve().parent
    ap.add_argument("--full", default=str(here / "Plant_Virus_Full.Info.tsv"))
    ap.add_argument("--ref", default=str(here / "Plant_Virus_Ref.Info.tsv"))
    ap.add_argument("-o", "--out", default=str(here / "dashboard_stats.json"))
    args = ap.parse_args()

    print(f"Reading Full: {args.full}")
    full = read_tsv(args.full)
    print(f"  -> {len(full)} rows")
    print(f"Reading Ref:  {args.ref}")
    ref = read_tsv(args.ref)
    print(f"  -> {len(ref)} rows")

    plant_families, plant_genera_set, plant_genera_total, plant_species_total, plant_species_family = load_plant_taxonomy(here)
    totals = {
        "families": len(plant_families) or None,
        "genera": plant_genera_total or None,
        "species": plant_species_total or None,
    }
    print(f"ICTV MSL41 plant-virus baseline: {totals}")

    genus_map = build_genus_map(ref)
    family_genome = load_family_genome_map(here)
    print(f"family → genome type: {len(family_genome)} families")

    result = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "full": compute_stats(
            full, has_vmr=False, has_category=True, family_col="Family",
            plant_families=plant_families, plant_genera=plant_genera_set,
            genus_map=genus_map, taxonomy_totals=totals, family_genome=family_genome,
            species_family=plant_species_family,
        ),
        "ref": compute_stats(
            ref, has_vmr=True, has_category=True, family_col="VMR_Family",
            plant_families=plant_families, plant_genera=plant_genera_set,
            taxonomy_totals=totals, family_genome=family_genome,
            species_family=plant_species_family,
        ),
    }

    # 双物种卡：ICTV 侧 = 基线种（plant_taxa.tsv rank=species）在数据集中有记录的个数
    baseline_species = set()
    pt_path = here.parent / "phylo" / "data" / "plant_taxa.tsv"
    if pt_path.exists():
        with open(pt_path, encoding="utf-8", errors="replace") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                if (r.get("rank") or "").strip() == "species":
                    v = (r.get("species") or "").strip()
                    if v:
                        baseline_species.add(v)

    def ictv_covered(rows):
        return len({(r.get("Species_ICTV") or "").strip() for r in rows
                    if (r.get("Species_ICTV") or "").strip() in baseline_species})

    result["full"]["kpis"]["species_ictv_covered"] = ictv_covered(full)
    result["ref"]["kpis"]["species_ictv_covered"] = ictv_covered(ref)
    for src in ("full", "ref"):
        k = result[src]["kpis"]
        print(f"  {src}: sequences={k['sequences']:,} species={k['species']:,} "
              f"families={k['families']}/{totals['families']} genera={k['genera']}/{totals['genera']}")

    out = Path(args.out)
    out.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    size = out.stat().st_size
    print(f"Wrote {out} ({size:,} bytes, {size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
