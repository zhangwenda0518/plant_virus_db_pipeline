#!/usr/bin/env python3
"""Build global geographic distribution data for /explore/countries/ from all GenBank records.

Outputs:
  src/web/site/explore/countries/geo.json
  src/web/site/explore/countries/world_countries.geojson
"""
from __future__ import annotations

import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE))
import build_globe as bg

FULL = ROOT / "data/site/Plant_Virus_Full.Info.tsv"
GLOBE = ROOT / "src/web/site/globe/data/globe.json"
QPD = ROOT / "data/site/qpd_countries.json"
TOPO = ROOT / "src/web/site/tools/vgv/geo/countries-110m.json"
OUT_DIRS = [ROOT / "src/web/site/explore/countries"]

CONTINENTS = [
    ("Asia", "Asia", "亚洲", [95, 32], 2.3),
    ("Europe", "Europe", "欧洲", [15, 52], 4.0),
    ("Africa", "Africa", "非洲", [20, 5], 2.5),
    ("Americas", "Americas", "美洲", [-80, 10], 1.8),
    ("Oceania", "Oceania", "大洋洲", [140, -25], 3.0),
]
CONT_IDX = {k: i for i, (k, *_rest) in enumerate(CONTINENTS)}

MAP_ALIAS = {
    "USA": "United States of America",
    "United States": "United States of America",
    "Bosnia and Herzegovina": "Bosnia and Herz.",
    "Central African Republic": "Central African Rep.",
    "Czech Republic": "Czechia",
    "DR Congo": "Dem. Rep. Congo",
    "Dominican Republic": "Dominican Rep.",
    "Equatorial Guinea": "Eq. Guinea",
    "Eswatini": "eSwatini",
    "North Macedonia": "Macedonia",
    "Republic of the Congo": "Congo",
    "Solomon Islands": "Solomon Is.",
    "South Sudan": "S. Sudan",
    "Viet Nam": "Vietnam",
}
QPD_ALIAS = {
    "bolivia": "bolivia (plurinational state of)",
    "czech republic": "czechia",
    "dr congo": "democratic republic of the congo",
    "laos": "lao people's democratic republic",
    "libya": "libya",
    "north korea": "korea, democratic people's republic of",
    "republic of the congo": "congo",
    "russia": "russian federation",
    "saint vincent and the grenadines": "saint vincent and the grenadine",
    "south korea": "republic of korea",
    "syria": "syrian arab republic",
    "taiwan": "taiwan, china",
    "usa": "united states of america",
    "united states": "united states of america",
    "venezuela": "venezuela (bolivarian republic of)",
    "vietnam": "viet nam",
    "viet nam": "viet nam",
}
MANUAL_CONT = {
    "Jersey": "Europe",
    "Kosovo": "Europe",
    "Micronesia": "Oceania",
    "Palestine": "Asia",
    "Republic of the Congo": "Africa",
}
REGION_TO_CONT = {
    "Asia": "Asia", "Europe": "Europe", "Africa": "Africa", "Oceania": "Oceania",
    "North America": "Americas", "South America": "Americas",
}
DROP_COUNTRIES = {"Antarctica"}


def topo_to_geojson(topo):
    tr = topo.get("transform", {})
    sx, sy = tr.get("scale", [1, 1])
    tx, ty = tr.get("translate", [0, 0])
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for p in arc:
            x += p[0]; y += p[1]
            pts.append([round(x * sx + tx, 4), round(y * sy + ty, 4)])
        arcs.append(pts)

    def arc_coords(i):
        if i >= 0:
            return arcs[i]
        return list(reversed(arcs[-i - 1]))

    def ring_pts(arc_ids):
        pts = []
        for ai in arc_ids:
            coords = arc_coords(ai)
            if pts and coords and pts[-1] == coords[0]:
                pts.extend(coords[1:])
            else:
                pts.extend(coords)
        return pts

    feats = []
    for g in topo["objects"]["countries"]["geometries"]:
        t = g.get("type")
        if t == "Polygon":
            coords = [ring_pts(r) for r in g["arcs"]]
        elif t == "MultiPolygon":
            coords = [[ring_pts(r) for r in poly] for poly in g["arcs"]]
        else:
            continue
        feats.append({
            "type": "Feature",
            "properties": {"name": g.get("properties", {}).get("name", "")},
            "geometry": {"type": t, "coordinates": coords},
        })
    return {"type": "FeatureCollection", "features": feats}


def ring_centroid_area(ring):
    """Shoelace centroid + abs area for one polygon ring (lon, lat)."""
    if len(ring) < 3:
        return None, 0.0
    a = cx = cy = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[i + 1][0], ring[i + 1][1]
        cross = x1 * y2 - x2 * y1
        a += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    if abs(a) < 1e-12:
        xs = [p[0] for p in ring]; ys = [p[1] for p in ring]
        return [(sum(xs) / len(xs), sum(ys) / len(ys)), 0.0][0], 0.0
    a *= 0.5
    return (cx / (6 * a), cy / (6 * a)), abs(a)


def geojson_centroids(geojson):
    out = {}
    for feat in geojson["features"]:
        name = feat["properties"]["name"]
        geom = feat["geometry"]
        polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        best = None
        for poly in polys:
            if not poly:
                continue
            c, area = ring_centroid_area(poly[0])
            if c and (best is None or area > best[1]):
                best = (c, area)
        if best:
            lon, lat = best[0]
            out[name] = (round(float(lat), 4), round(float(lon), 4))
    return out


def build_species_taxonomy(full, globe_fields):
    tax = {}
    for nm, o, f, ge in zip(globe_fields["name"], globe_fields["ord"], globe_fields["fam"], globe_fields["gen"]):
        tax.setdefault(nm, (o or "", f or "", ge or ""))
    species = sorted(full.dropna(subset=["Species_ICTV"])["Species_ICTV"].unique())
    rem = [s for s in species if s not in tax]
    fam_by_sp = {}
    for s, f in zip(full["Species_ICTV"], full["Family"]):
        if pd.notna(s) and pd.notna(f):
            fam_by_sp.setdefault(str(s), str(f))
    taxids = full.loc[full["Species_ICTV"].isin(rem), "Taxid"].dropna().unique().tolist()
    ncbi = bg.load_ncbi_ranks(taxids)
    fam2order = bg.load_vmr_family_orders()
    for s in rem:
        rows = full.loc[full["Species_ICTV"] == s, "Taxid"].dropna()
        r = ncbi.get(int(rows.iloc[0]), {}) if len(rows) else {}
        f = fam_by_sp.get(s) or (r.get("family", "") if bg._VIRAL_FAMILY_RE.match(r.get("family", "") or "") else "")
        o = fam2order.get(f, "") or r.get("order", "")
        ge = r.get("genus", "")
        tax[s] = (o, f, ge)
    print(f"taxonomy: {len(tax)} species -> {len(rem)} filled via Full/NCBI", flush=True)
    return tax


def main():
    t0 = time.time()
    geo = json.loads(GLOBE.read_text(encoding="utf-8"))
    if "fields" not in geo:
        geo = json.loads((ROOT / "src/web/site/globe/data/globe.json").read_text(encoding="utf-8"))
    gf = geo["fields"]
    full = pd.read_csv(FULL, sep="\t", dtype=str, low_memory=False,
                       usecols=["Species_ICTV", "Country", "Taxid", "Family"])
    tax = build_species_taxonomy(full, gf)

    # continents per country
    qpd = json.loads(QPD.read_text(encoding="utf-8"))["countries"]
    qmap = {re.sub(r"\s+", " ", (x.get("country") or "").strip().lower()): x.get("region") for x in qpd}
    all_countries = sorted(set(full["Country"].dropna()) - DROP_COUNTRIES)
    country_cont = {}
    missing_cont = []
    for c in all_countries:
        if c in MANUAL_CONT:
            country_cont[c] = MANUAL_CONT[c]
            continue
        n = c.strip().lower()
        reg = qmap.get(n) or qmap.get(QPD_ALIAS.get(n, ""))
        cont = REGION_TO_CONT.get(reg or "")
        if cont:
            country_cont[c] = cont
        else:
            missing_cont.append(c)
    if missing_cont:
        raise SystemExit(f"unassigned countries: {missing_cont}")

    # GeoJSON from Natural Earth TopoJSON
    topo = json.loads(TOPO.read_text(encoding="utf-8"))
    geojson = topo_to_geojson(topo)
    map_names = {f["properties"]["name"] for f in geojson["features"]}
    centroids = geojson_centroids(geojson)

    def map_name(c):
        m = MAP_ALIAS.get(c, c)
        return m if m in map_names else None

    countries_sorted = sorted(all_countries, key=lambda c: str(c).lower())
    cidx = {c: i for i, c in enumerate(countries_sorted)}
    cont_of_idx = [CONT_IDX[country_cont[c]] for c in countries_sorted]

    levels = ["ord", "fam", "gen", "species"]
    ordered = full.dropna(subset=["Species_ICTV", "Country"]).copy()
    ordered = ordered[~ordered["Country"].isin(DROP_COUNTRIES)]

    country_rec = [0] * len(countries_sorted)
    country_sp = [set() for _ in countries_sorted]
    country_lev_taxa = {lev: [set() for _ in countries_sorted] for lev in levels}
    pair_rec = {lev: defaultdict(int) for lev in levels}
    pair_sp = {lev: defaultdict(set) for lev in levels}
    cont_rec = [0] * len(CONTINENTS)
    cont_sp = [set() for _ in CONTINENTS]
    cont_lev_taxa = {lev: [set() for _ in CONTINENTS] for lev in levels}
    cp_rec = {lev: defaultdict(int) for lev in levels}
    cp_sp = {lev: defaultdict(set) for lev in levels}
    cp_countries = {lev: defaultdict(set) for lev in levels}
    tax_sp_all = {lev: defaultdict(set) for lev in levels}
    tax_rec_all = {lev: defaultdict(int) for lev in levels}

    def norm_tax(v):
        return "" if v is None or str(v) in ("nan", "None") else str(v)

    for sp, c in zip(ordered["Species_ICTV"].values, ordered["Country"].values):
        i = cidx[c]
        ci = cont_of_idx[i]
        o, f, ge = tax.get(sp, ("", "", ""))
        vals = {"ord": norm_tax(o), "fam": norm_tax(f), "gen": norm_tax(ge), "species": str(sp)}
        country_rec[i] += 1
        country_sp[i].add(sp)
        cont_rec[ci] += 1
        cont_sp[ci].add(sp)
        for lev in levels:
            tv = vals[lev]
            if tv:
                country_lev_taxa[lev][i].add(tv)
                cont_lev_taxa[lev][ci].add(tv)
            k = (i, tv)
            pair_rec[lev][k] += 1
            pair_sp[lev][k].add(sp)
            ck = (ci, tv)
            cp_rec[lev][ck] += 1
            cp_sp[lev][ck].add(sp)
            cp_countries[lev][ck].add(i)
            if tv:
                tax_sp_all[lev][tv].add(sp)
                tax_rec_all[lev][tv] += 1

    taxa = {}
    for lev in levels:
        out = {}
        for k, sp_set in pair_sp[lev].items():
            country_i, tv = k
            out.setdefault(tv, {})[country_i] = [len(sp_set), pair_rec[lev][k]]
        taxa[lev] = {tv: [[i, v[0], v[1]] for i, v in sorted(d.items())] for tv, d in out.items()}

    cont_taxa = {}
    for lev in levels:
        out = {}
        for k, sp_set in cp_sp[lev].items():
            ci, tv = k
            out.setdefault(tv, {})[ci] = [len(sp_set), cp_rec[lev][k], len(cp_countries[lev][k])]
        cont_taxa[lev] = {tv: [[ci, v[0], v[1], v[2]] for ci, v in sorted(d.items())] for tv, d in out.items()}

    taxa_meta = {}
    for lev in levels:
        rows = []
        for tv in taxa[lev]:
            sp_n = len(tax_sp_all[lev].get(tv, set())) if tv else len({sp for k, v in pair_sp[lev].items() if k[1] == tv for sp in v})
            rec_n = tax_rec_all[lev].get(tv, 0) if tv else sum(r for k, r in pair_rec[lev].items() if k[1] == tv)
            rows.append([tv, int(sp_n), int(rec_n)])
        rows.sort(key=lambda x: (-x[1], x[0]))
        taxa_meta[lev] = rows

    countries = []
    for i, c in enumerate(countries_sorted):
        mn = map_name(c)
        cen = centroids.get(mn) if mn else None
        countries.append({
            "name": c,
            "map": mn,
            "continent": country_cont[c],
            "records": int(country_rec[i]),
            "species": int(len(country_sp[i])),
            "taxa_counts": {lev: int(len(country_lev_taxa[lev][i])) for lev in levels},
            "lat": cen[0] if cen else None,
            "lon": cen[1] if cen else None,
        })

    cont_all = {}
    for lev in levels:
        arr = []
        for ci, (key, en, zh, center, zoom) in enumerate(CONTINENTS):
            arr.append([ci, int(len(cont_lev_taxa[lev][ci])), int(len(cont_sp[ci])), int(cont_rec[ci]),
                        int(sum(1 for i in range(len(countries)) if cont_of_idx[i] == ci and country_rec[i] > 0))])
        cont_all[lev] = arr

    payload = {
        "meta": {
            "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "source": "data/site/Plant_Virus_Full.Info.tsv (all GenBank records with Country)",
            "records_total": int(len(full)),
            "records_with_country": int(full["Country"].notna().sum()),
            "records_used": int(len(ordered)),
            "species_with_country": int(len(set(ordered["Species_ICTV"]))),
            "countries_total": len(countries),
            "countries_on_map": int(sum(1 for c in countries if c["map"])),
            "continents": [c[0] for c in CONTINENTS],
            "levels": levels,
        },
        "continents": [
            {"key": key, "en": en, "zh": zh, "center": center, "zoom": zoom}
            for key, en, zh, center, zoom in CONTINENTS
        ],
        "countries": countries,
        "taxa": taxa,
        "taxa_meta": taxa_meta,
        "cont_taxa": cont_taxa,
        "cont_all": cont_all,
    }
    for out_dir in OUT_DIRS:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "geo.json").write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        (out_dir / "world_countries.geojson").write_text(
            json.dumps(geojson, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
    print(f"records used {len(ordered)} / {len(full)}; species {payload['meta']['species_with_country']}; "
          f"countries {len(countries)} (on map {payload['meta']['countries_on_map']}); "
          f"taxa: " + ", ".join(f"{lev}={len(taxa[lev])}" for lev in levels), flush=True)
    print(f"wrote geo.json {len(json.dumps(payload, separators=(',', ':')))/1e6:.2f} MB, "
          f"geojson {len(json.dumps(geojson, separators=(',', ':')))/1e6:.2f} MB in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
