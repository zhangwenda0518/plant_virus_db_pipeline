#!/usr/bin/env python3
"""Build the compact homepage showcase data.

The homepage right rail is a small carousel: monthly update, symptom photos,
genome maps, RNA 2D structures, protein 3D models and the virome cloud.
Loading the full source files (7 MB gallery, 111 MB genome-map tree, 20 MB
structure index) on every homepage visit would be wasteful, so this script
picks deterministic, curated subsets and writes one small JSON:
``data/site/home_showcase.json``.

Selection rules
---------------
* photos: DPV / EPPO / Bugwood plates, local thumbnail, sane caption, <=2/virus;
* genomes: only species that already have a composite ``panel.svg``;
* RNA: RNAplot SVGs for 400-500 nt records, no viroids/satellites;
* proteins: AlphaFold/experimental models with pLDDT >= 85, coat/capsid first,
  at most 2 per family, local PDB must exist.

Run:  python scripts/build_home_showcase.py
"""
from __future__ import annotations

import json
import math
import random
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "src/web/site"
GALLERY = DOCS / "data" / "unified_gallery.json"
GENOME_INDEX = DOCS / "data" / "genome_maps" / "index.json"
RNA_ROWS = DOCS / "data" / "rna_2d_structures.json"
RNA_PLOT_DIR = DOCS / "data" / "rna_svg_rnaplot"
STRUCT_INDEX = ROOT / "src/tools/rvpsd_structures" / "webapp" / "data" / "structures_index.json"
STRUCT_PDB_DIR = ROOT / "src/tools/rvpsd_structures" / "webapp" / "structures_fullatom"
OUTBREAK_CONTEXT = DOCS / "data" / "outbreak_context.json"
WORLD_PATHS = DOCS / "data" / "visitor_world_paths.json"
COUNTRY_NAMES = DOCS / "data" / "country_names.json"
VIRUS_VECTOR = DOCS / "data" / "virus_vector_merged.json"
OUT = DOCS / "data" / "home_showcase.json"

SOURCES = ("DPV", "EPPO", "Bugwood")
SOURCE_RANK = {s: i for i, s in enumerate(SOURCES)}
MAX_PER_VIRUS = 2
PHOTO_TARGET = 72
GENOME_TARGET = 24
RNA_TARGET = 12
PROTEIN_TARGET = 12
NETWORK_TARGET = 6
NETWORK_VIRUSES = 5
OUTBREAK_DAYS = 365
SEED = 20261207

MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
MD_EMPH = re.compile(r"[*_`]+")
RNA_ACC = re.compile(r"^full_([A-Z]{1,3}\d+\.\d+)")
# Vector / lab / chart plates are useful in the full gallery but do not read as
# "symptom photo" in a four-column homepage strip.
NOT_SYMPTOM = re.compile(
    r"\b(insect|leafhopper|aphid|whitefly|thrips|mite|nematode|vector|beetle|"
    r"moth|butterfly|spore|culture|colony|agar|table|graph|diagram|map|"
    r"schematic|healthy)\b",
    re.I,
)


def clean_caption(raw: str) -> str:
    text = MD_LINK.sub(r"\1", raw or "")
    text = MD_EMPH.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 140:
        cut = text[:140]
        cut = cut.rsplit(" ", 1)[0] if " " in cut else cut
        text = cut.rstrip(",;:.") + "…"
    return text


def build_photos(gallery: list[dict]) -> tuple[list[dict], int]:
    candidates = []
    for rec in gallery:
        src = rec.get("source")
        if src not in SOURCE_RANK:
            continue
        thumb = (rec.get("thumb") or "").strip()
        if not thumb.startswith("data/"):
            continue
        path = DOCS / thumb
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size < 8_000 or size > 900_000:
            continue
        virus = re.sub(r"\s+", " ", (rec.get("virus") or "")).strip()
        if not virus or len(virus) > 80:
            continue
        if not (rec.get("symptoms") or rec.get("parts")):
            continue
        raw_caption = rec.get("caption") or ""
        if NOT_SYMPTOM.search(raw_caption):
            continue
        caption = clean_caption(raw_caption)
        if len(caption) < 8:
            continue
        hosts = [h for h in (rec.get("hosts") or []) if h]
        candidates.append({
            "thumb": "/" + thumb,
            "virus": virus,
            "virus_key": rec.get("virus_canon") or virus,
            "caption": caption,
            "host": hosts[0] if hosts else "",
            "source": src,
            "credit": (rec.get("photographer") or rec.get("credit") or "").strip(),
            "page": rec.get("page") or "",
        })

    # deterministic shuffle per source, then round-robin so no single archive
    # dominates the strip; still at most 2 photos per virus.
    rng = random.Random(SEED)
    pools = {}
    for src in SOURCES:
        pool = [rec for rec in candidates if rec["source"] == src]
        rng.shuffle(pool)
        pools[src] = pool
    per_virus = Counter()
    featured = []
    seen_thumbs = set()
    while len(featured) < PHOTO_TARGET and any(pools.values()):
        for src in SOURCES:
            pool = pools[src]
            while pool:
                rec = pool.pop()
                if rec["thumb"] in seen_thumbs:
                    continue
                if per_virus[rec["virus_key"]] >= MAX_PER_VIRUS:
                    continue
                per_virus[rec["virus_key"]] += 1
                seen_thumbs.add(rec["thumb"])
                featured.append(rec)
                break
            if len(featured) >= PHOTO_TARGET:
                break
    return featured, len(gallery)


def build_genomes(target: int = GENOME_TARGET) -> tuple[list[dict], int]:
    data = json.loads(GENOME_INDEX.read_text(encoding="utf-8"))
    species = data.get("species") or {}
    size_re = re.compile(r'\b(width|height)="([\d.]+)px"')
    candidates = []
    for slug, rec in species.items():
        panel = rec.get("panel")
        if not panel or rec.get("status") != "ok":
            continue
        path = DOCS / "data" / "genome_maps" / panel
        try:
            head = path.read_text(encoding="utf-8", errors="replace")[:20000]
        except OSError:
            continue
        dims = dict((k, float(v)) for k, v in size_re.findall(head))
        if not dims.get("width") or not dims.get("height"):
            continue
        aspect = dims["width"] / dims["height"]
        # A ~2:1 panel (two circular/gene-arrow lanes + legend) fills the
        # 500x230 carousel box; 6:1 linear panels shrink to an unreadable strip.
        if not (1.55 <= aspect <= 2.6):
            continue
        display = rec.get("display") or rec.get("name") or slug
        candidates.append({
            "slug": slug,
            "name": display,
            "family": rec.get("family") or "",
            "segmented": bool(rec.get("segmented")),
            "segments": len(rec.get("segments") or []),
            "topology": rec.get("topology") or "",
            "aspect": aspect,
            "panel": "/data/genome_maps/" + panel,
            "url": "/viruspage/?q=" + quote(display),
        })
    rng = random.Random(SEED + 1)
    rng.shuffle(candidates)
    # Prefer circular multi-segment composites and aspect ratios near 2:1;
    # cap each family so the strip is not 24 begomoviruses in a row.
    candidates.sort(key=lambda x: (
        x["topology"] != "circular",
        not x["segmented"],
        abs(x["aspect"] - 2.17),
    ))
    picked, seen, fam_count = [], set(), Counter()
    for rec in candidates:
        key = rec["name"].lower()
        fam = (rec["family"] or "unassigned").lower()
        if key in seen or fam_count[fam] >= 4:
            continue
        seen.add(key)
        fam_count[fam] += 1
        picked.append(rec)
        if len(picked) >= target:
            break
    return picked, sum(1 for r in species.values() if r.get("panel"))


def build_rna(target: int = RNA_TARGET) -> tuple[list[dict], int]:
    rows = json.loads(RNA_ROWS.read_text(encoding="utf-8")).get("rows") or []
    by_acc = {}
    for f in RNA_PLOT_DIR.glob("full_*.svg"):
        m = RNA_ACC.match(f.name)
        if m:
            by_acc.setdefault(m.group(1), f.name)

    candidates = []
    for rec in rows:
        acc = rec.get("acc") or ""
        fname = by_acc.get(acc)
        if not fname:
            continue
        species = (rec.get("species") or "").strip()
        low = species.lower()
        if not species or "viroid" in low or "satellite" in low:
            continue
        length = rec.get("len") or 0
        if not (350 <= length <= 600):
            continue
        candidates.append({
            "acc": acc,
            "species": species,
            "len": length,
            "mfe": rec.get("mfe"),
            "thumb": "/data/rna_svg_rnaplot/" + fname,
            "url": "/features/?acc=" + quote(acc),
        })
    rng = random.Random(SEED + 2)
    rng.shuffle(candidates)
    # longer molecules branch more, which reads better as a thumbnail
    candidates.sort(key=lambda x: -x["len"])
    picked, seen = [], set()
    for rec in candidates:
        key = rec["species"].lower()
        if key in seen:
            continue
        seen.add(key)
        picked.append(rec)
        if len(picked) >= target:
            break
    return picked, len(rows)


def build_proteins(target: int = PROTEIN_TARGET) -> tuple[list[dict], int]:
    data = json.loads(STRUCT_INDEX.read_text(encoding="utf-8"))
    species = data.get("species") or []
    candidates = []
    for rec in species:
        best = None
        for p in rec.get("proteins") or []:
            fas = p.get("fas") or ""
            plddt = p.get("plddt")
            if not fas or plddt is None or plddt < 85:
                continue
            f = STRUCT_PDB_DIR / (fas + ".pdb")
            try:
                size = f.stat().st_size
            except OSError:
                continue
            if size < 20_000 or size > 1_500_000:
                continue
            product = (p.get("product") or "").strip()
            prod = product.lower()
            if (prod in ("", "unknown", "hypothetical protein", "putative protein")
                    or "uniprotid" in prod or len(product) > 45):
                continue
            if "coat" in prod or "capsid" in prod:
                score = 3
            elif "polymerase" in prod or "replicase" in prod or "rdrp" in prod:
                score = 2
            else:
                score = 1
            cand = {
                "name": rec.get("name") or "",
                "family": rec.get("family") or "",
                "product": product or "protein",
                "plddt": plddt,
                "fas": fas,
                "pdb": "/structures3d/structures_fullatom/" + quote(fas) + ".pdb",
                "viewer": "/structures3d/rvpsd.html?species=" + quote(rec.get("name") or "")
                          + "&fas=" + quote(fas),
            }
            if best is None or (score, plddt) > (best[0], best[1]):
                best = (score, plddt, cand)
        if best:
            candidates.append(best[2])

    rng = random.Random(SEED + 3)
    rng.shuffle(candidates)
    candidates.sort(key=lambda x: (-x["plddt"]))
    picked, seen_species, fam_count = [], set(), Counter()
    for rec in candidates:
        key = rec["name"].lower()
        fam = (rec["family"] or "unassigned").lower()
        if key in seen_species or fam_count[fam] >= 2:
            continue
        seen_species.add(key)
        fam_count[fam] += 1
        picked.append(rec)
        if len(picked) >= target:
            break
    return picked, len(species)


COUNTRY_ALIAS = {
    "Russian Federation": "Russia",
    "Korea, Republic of": "Korea",
    "Korea, Democratic People's Republic of": "Dem. Rep. Korea",
    "Czechia": "Czech Rep.",
    "Türkiye": "Turkey",
    "Iran, Islamic Republic of": "Iran",
    "Viet Nam": "Vietnam",
    "Bolivia, Plurinational State of": "Bolivia",
    "Venezuela, Bolivarian Republic of": "Venezuela",
    "Tanzania, United Republic of": "Tanzania",
    "Lao People's Democratic Republic": "Lao PDR",
    "Congo, The Democratic Republic of the": "Dem. Rep. Congo",
    "Moldova, Republic of": "Moldova",
    "Palestine, State of": "Palestine",
    "Micronesia, Federated States of": "Micronesia",
    "North Macedonia": "Macedonia",
    "Eswatini": "Swaziland",
    "Syrian Arab Republic": "Syria",
    "Taiwan, Province of China": "Taiwan",
    "South Sudan": "S. Sudan",
    "Central African Republic": "Central African Rep.",
    "Dominican Republic": "Dominican Rep.",
    "Equatorial Guinea": "Eq. Guinea",
    "Bosnia and Herzegovina": "Bosnia and Herz.",
}

# gbdraw's world paths use polygon-only commands (M/L/Z), so the largest
# subpath's bounding-box centre is a good enough dot anchor.
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


def path_centroid(d: str) -> tuple[float, float] | None:
    best = None
    best_area = -1.0
    for sub in d.split("M"):
        nums = [float(x) for x in NUM_RE.findall(sub)]
        if len(nums) < 6:
            continue
        xs, ys = nums[0::2], nums[1::2]
        w = max(xs) - min(xs)
        h = max(ys) - min(ys)
        area = w * h
        if area > best_area:
            best_area = area
            best = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    return best


def build_outbreak() -> dict:
    ctx = json.loads(OUTBREAK_CONTEXT.read_text(encoding="utf-8"))
    paths = json.loads(WORLD_PATHS.read_text(encoding="utf-8"))
    names = json.loads(COUNTRY_NAMES.read_text(encoding="utf-8")).get("names") or {}

    dates = [x.get("date") for x in ctx if x.get("date")]
    latest = max(dates) if dates else datetime.now().date().isoformat()
    cutoff = (datetime.fromisoformat(latest).date()
              - timedelta(days=OUTBREAK_DAYS)).isoformat()
    rows = [x for x in ctx
            if x.get("tier") == "official_alert" and (x.get("date") or "") >= cutoff]

    counts = Counter(x.get("country_iso3") for x in rows if x.get("country_iso3"))
    points = []
    for iso3, count in counts.most_common():
        name = names.get(iso3) or iso3
        path_name = COUNTRY_ALIAS.get(name, name)
        if path_name not in paths:
            continue
        pos = path_centroid(paths[path_name])
        if not pos:
            continue
        points.append({
            "iso3": iso3,
            "label": path_name,
            "count": count,
            "x": round(pos[0], 1),
            "y": round(pos[1], 1),
        })
    by_path = {p["label"]: p["count"] for p in points}
    return {
        "as_of": latest,
        "days": OUTBREAK_DAYS,
        "alerts": len(rows),
        "countries": len(points),
        "max": max(by_path.values()) if by_path else 0,
        "by_path": by_path,
        "points": points,
        "top": [[p["label"], p["count"]] for p in points[:5]],
    }


def clean_host(raw: str) -> str:
    text = re.sub(r"\s*\([^)]*\)", "", raw or "").strip()
    text = re.sub(r"\s+L\.?$", "", text).strip()
    return text


def build_networks(target: int = NETWORK_TARGET) -> dict:
    data = json.loads(VIRUS_VECTOR.read_text(encoding="utf-8"))
    viruses = data.get("viruses") or []
    usable = [v for v in viruses if v.get("vectors") and v.get("hosts")]

    vec_count = Counter()
    for v in usable:
        for vec in set(v.get("vectors") or []):
            vec_count[vec] += 1

    def species_vector(name: str) -> bool:
        low = (name or "").lower()
        return (" " in name and "(" not in name
                and not low.endswith(("idae", "inae", "ini", "spp.", "sp.")))

    top_vectors = [n for n, _ in vec_count.most_common() if species_vector(n)][:target]

    graphs = []
    for vec in top_vectors:
        pool = [v for v in usable if vec in (v.get("vectors") or [])]
        pool.sort(key=lambda v: (-len(v.get("hosts") or []),
                                 -(v.get("lit") or {}).get("n_edges", 0)))
        picked, fam_count, seen = [], Counter(), set()
        for v in pool:
            name = (v.get("canonical_name") or "").strip()
            if not name or name in seen:
                continue
            fam = (v.get("family") or "unassigned").lower()
            if fam_count[fam] >= 2:
                continue
            fam_count[fam] += 1
            seen.add(name)
            picked.append(v)
            if len(picked) >= NETWORK_VIRUSES:
                break
        if len(picked) < 3:
            continue

        nodes = [{"id": "vec", "type": "vector", "x": 50.0, "y": 23.0, "label": vec,
                  "url": "/relations/"}]
        links = []
        angles = [-90 + 360.0 * i / len(picked) for i in range(len(picked))]
        for i, v in enumerate(picked):
            ang = math.radians(angles[i])
            vx = 50 + 27 * math.cos(ang)
            vy = 23 + 13.5 * math.sin(ang)
            vid = "v%d" % i
            name = v["canonical_name"].strip()
            nodes.append({
                "id": vid, "type": "virus", "x": round(vx, 1), "y": round(vy, 1),
                "label": name, "url": "/viruspage/?q=" + quote(name),
            })
            links.append(["vec", vid])

            hosts = []
            for h in v.get("hosts") or []:
                h = clean_host(h)
                if h and h.lower() not in {x.lower() for x in hosts}:
                    hosts.append(h)
                if len(hosts) >= 2:
                    break
            for j, h in enumerate(hosts):
                ha = ang + (j * 2 - 1) * 0.24
                hx = min(95.0, max(5.0, 50 + 40 * math.cos(ha)))
                hy = min(41.0, max(5.0, 23 + 19.5 * math.sin(ha)))
                hid = "h%d_%d" % (i, j)
                nodes.append({
                    "id": hid, "type": "host", "x": round(hx, 1), "y": round(hy, 1),
                    "label": h, "url": "/relations/",
                })
                links.append([vid, hid])

        graphs.append({
            "vector": vec,
            "virus_count": vec_count[vec],
            "nodes": nodes,
            "links": links,
        })

    return {
        "total": len(usable),
        "graphs": graphs,
    }


def main() -> int:
    gallery = json.loads(GALLERY.read_text(encoding="utf-8"))
    photos, photo_total = build_photos(gallery)
    genomes, genome_total = build_genomes()
    rna, rna_total = build_rna()
    proteins, protein_total = build_proteins()
    outbreak = build_outbreak()
    networks = build_networks()

    hosts = set()
    for rec in gallery:
        for host in rec.get("hosts") or []:
            host = (host or "").strip()
            if host:
                hosts.add(host.lower())

    payload = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "total_photos": photo_total,
        "total_hosts": len(hosts),
        "sources": list(SOURCES),
        "featured": photos,
        "genome_total": genome_total,
        "genomes": genomes,
        "rna_total": rna_total,
        "rna": rna,
        "protein_total": protein_total,
        "proteins": proteins,
        "outbreak": outbreak,
        "networks": networks,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: photos {len(photos)}, genomes {len(genomes)}, "
          f"rna {len(rna)}, proteins {len(proteins)}, "
          f"outbreak {outbreak['alerts']} alerts/{outbreak['countries']} countries, "
          f"networks {len(networks['graphs'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
