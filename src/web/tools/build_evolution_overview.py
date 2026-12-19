#!/usr/bin/env python3
"""Build per-species Overview records for /tools/evolution/.

Merges three local sources:
  * src/web/site/tools/evolution/data.json          (species index + sequence counts)
  * src/web/site/tools/evolution/species/<id>.json   (records -> representative accessions)
  * data/site/virus_pages/<slug>.json        (curated Ref-virus profile: names,
                                              taxonomy IDs, genome, hosts, sections)
  * data/site/antivirals.json                (plant antiviral compound evidence)

Output: src/web/site/tools/evolution/overview/<species-id>.json
The Evolution page fetches one small file when a species is selected, so the
landing page does not grow with the database.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVO = ROOT / "src/web/site" / "tools" / "evolution"
PAGES = ROOT / "data" / "site" / "virus_pages"
ANTIVIRALS = ROOT / "data" / "site" / "antivirals.json"
CLUSTER_LCA = ROOT / "data" / "site" / "cluster" / "clusters_with_LCA.tsv"
CLUSTER_INFO = ROOT / "data" / "site" / "cluster" / "final.cluster.ref_info.tsv"
GENOME_MAPS_INDEX = ROOT / "data" / "site" / "genome_maps" / "index.json"
SCANFOLD_TSV = ROOT / "data" / "site" / "scanfold_full_summary.tsv"
STRUCTURES_BEST = ROOT / "src/tools/rvpsd_structures" / "webapp" / "data" / "structures_best.json"
STRUCTURES_PLDDT = ROOT / "src/tools/rvpsd_structures" / "webapp" / "data" / "structures_best_plddt.json"
OUT = EVO / "overview"


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = s.encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def canonical_segment(seg, molecule="") -> str:
    """Canonical segment label across Explorer/GenBank spellings.

    A component / A / DNA-A / DNA A -> DNA-A for DNA viruses
    RNA 1 / RNA1 / RNA-1 / 1      -> RNA1 for RNA viruses
    """
    raw = str(seg or "").strip()
    if not raw:
        return ""
    s = norm(raw)
    if "satellite" in s:
        return raw
    s = re.sub(r"\b(component|segment|genomic|molecule|part)\b", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    mol = str(molecule or "").upper()
    is_dna, is_rna = "DNA" in mol, "RNA" in mol
    m = re.match(r"^(dna|rna)\s*[- ]?\s*([a-z0-9]+)$", s)
    if m:
        prefix = "DNA" if m.group(1) == "dna" else "RNA"
        x = m.group(2).upper()
        return prefix + x if x.isdigit() else prefix + "-" + x
    m = re.match(r"^([a-z])$", s)
    if m:
        x = m.group(1).upper()
        if is_dna:
            return "DNA-" + x
        if is_rna:
            return "RNA-" + x
        return x
    m = re.match(r"^([0-9]+)$", s)
    if m:
        if is_dna:
            return "DNA" + m.group(1)
        if is_rna:
            return "RNA" + m.group(1)
        return m.group(1)
    return " ".join(w.upper() if len(w) <= 2 else w.capitalize() for w in s.split())


def seg_key(s, molecule="") -> str:
    return norm(canonical_segment(s, molecule))


def load_json(path: Path):
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def build_profile_index() -> dict[str, dict]:
    """Normalized name/synonym/acronym/slug -> profile."""
    index: dict[str, dict] = {}
    for path in sorted(PAGES.glob("*.json")):
        try:
            p = load_json(path)
        except Exception as exc:  # noqa: BLE001 - skip a broken profile, keep building
            print(f"[skip] {path.name}: {exc}", file=sys.stderr)
            continue
        p["_path"] = str(path)
        keys = [p.get("ictv"), p.get("name"), p.get("slug")]
        keys += p.get("synonyms") or []
        keys += p.get("acronyms") or []
        for key in keys:
            if key:
                index.setdefault(norm(key), p)
    return index


def build_compound_index() -> dict[str, set[str]]:
    """Normalized virus name -> set of antiviral compound names."""
    if not ANTIVIRALS.exists():
        return {}
    doc = load_json(ANTIVIRALS)
    out: dict[str, set[str]] = {}
    for compound in doc.get("compounds") or []:
        name = compound.get("name") or ""
        if not name:
            continue
        for hit in compound.get("viruses") or []:
            key = norm(hit.get("virus"))
            if key:
                out.setdefault(key, set()).add(name)
    return out


def build_full_taxids() -> dict[str, set[str]]:
    """Normalized species name -> all NCBI taxids seen in the full database."""
    from collections import defaultdict
    path = ROOT / "data" / "site" / "Plant_Virus_Full.Info.tsv"
    out: dict[str, set[str]] = defaultdict(set)
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            taxid = (row.get("Taxid") or "").strip()
            if not taxid:
                continue
            for key in (row.get("Species_ICTV"), row.get("Species_NCBI"), row.get("Species_Canonical")):
                if key:
                    out[norm(key)].add(taxid)
    return out


def build_taxid_children(primary_ids: set[str]) -> dict[str, list[str]]:
    """Direct children for the taxids used as primary IDs (NCBI nodes.dmp)."""
    path = ROOT / "data" / "site" / "taxonomy" / "nodes.dmp"
    out: dict[str, list[str]] = {}
    if not path.exists():
        return out
    targets = set(primary_ids)
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            parts = line.split("\t|\t")
            if len(parts) < 2:
                continue
            child, parent = parts[0].strip(), parts[1].strip()
            if parent in targets:
                out.setdefault(parent, []).append(child)
    return out


def build_ref_files() -> dict[str, dict]:
    """Accession -> prebuilt reference genome/CDS files (main + supplement)."""
    out: dict[str, dict] = {}
    paths = [
        ROOT / "src/web/site" / "tools" / "walrus" / "refs" / "index.json",
        ROOT / "src/web/site" / "tools" / "walrus" / "refs" / "refvirus" / "index.json",
    ]
    for path in paths:
        if not path.exists():
            continue
        try:
            doc = load_json(path)
        except Exception:
            continue
        for ref in doc.get("references") or []:
            acc = (ref.get("acc") or "").strip()
            if acc and acc not in out:
                out[acc] = {
                    "genome_file": ref.get("genome_file") or "",
                    "cds_file": ref.get("cds_file") or "",
                    "n_cds": int(ref.get("n_cds") or 0),
                }
    return out


def build_cluster_index() -> tuple[dict[str, dict], dict[str, dict]]:
    """G-cluster LCA aggregation: by representative and by species name."""
    by_rep: dict[str, dict] = {}
    if not CLUSTER_LCA.exists():
        return by_rep, {}
    with CLUSTER_LCA.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            rep = (row.get("Cluster_Rep") or "").strip()
            if not rep:
                continue
            taxids = [
                {"taxid": tid, "n": int(n)}
                for tid, n in re.findall(r"(\d+)\((\d+)\)", row.get("Taxid_Breakdown") or "")
            ]
            by_rep[rep] = {
                "rep": rep,
                "total_seqs": int(row.get("Total_Seqs") or 0),
                "unique_taxids": int(row.get("Unique_Taxids") or 0),
                "exact_lca": row.get("Exact_LCA_Name") or "",
                "exact_rank": row.get("Exact_LCA_Rank") or "",
                "std_lca": row.get("Std_LCA_Name") or "",
                "std_rank": row.get("Std_LCA_Rank") or "",
                "taxids": taxids,
            }

    by_species: dict[str, dict] = {}
    if CLUSTER_INFO.exists():
        with CLUSTER_INFO.open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                acc = (row.get("Accession") or "").strip()
                cluster = by_rep.get(acc)
                if not cluster:
                    continue
                for key in (row.get("Species_ICTV"), row.get("Species_NCBI"), row.get("VMR_Species")):
                    if key:
                        by_species.setdefault(norm(key), cluster)
    return by_rep, by_species


def build_genome_map_index() -> tuple[dict[str, dict], dict[str, dict]]:
    """Genome-map index by slug and by normalized species name."""
    if not GENOME_MAPS_INDEX.exists():
        return {}, {}
    doc = load_json(GENOME_MAPS_INDEX)
    by_slug, by_name = {}, {}
    for slug, item in (doc.get("species") or {}).items():
        by_slug[slug] = item
        for key in (item.get("name"), item.get("display"), slug):
            if key:
                by_name.setdefault(norm(key), item)
    return by_slug, by_name


def build_scanfold_index() -> dict[str, dict]:
    """Accession (versioned and unversioned) -> ScanFold summary row."""
    out: dict[str, dict] = {}
    if not SCANFOLD_TSV.exists():
        return out
    with SCANFOLD_TSV.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            acc = (row.get("acc") or "").strip()
            if not acc:
                continue
            out[acc] = row
            out.setdefault(acc.split(".")[0], row)
    return out


def build_structure_index() -> tuple[dict[str, dict], dict[str, list[dict]], dict[str, float]]:
    """Protein-structure library by exact name and by base species name."""
    if not STRUCTURES_BEST.exists():
        return {}, {}, {}
    doc = load_json(STRUCTURES_BEST)
    plddt = {}
    if STRUCTURES_PLDDT.exists():
        try:
            plddt = (load_json(STRUCTURES_PLDDT).get("plddt") or {})
        except Exception:
            plddt = {}
    exact, base = {}, {}
    for item in doc.get("species") or []:
        name = (item.get("name") or "").strip()
        if not name:
            continue
        exact[norm(name)] = item
        key = re.sub(r"\s+(RNA|DNA)[- ]?\d+.*$", "", name, flags=re.I)
        key = re.sub(r"\s+(satellite|segment)\b.*$", "", key, flags=re.I)
        base.setdefault(norm(key), []).append(item)
    return exact, base, plddt


def pick_representatives(records: list[dict]) -> list[dict]:
    """Choose up to four reference accessions, one per segment where possible.

    RefSeq (NC_) wins over any other accession; complete wins over partial;
    longer wins over shorter. For multipartite viruses this returns one entry
    per segment so the table can show DNA-A/DNA-B/RNA1... together.
    """
    best: dict[str, tuple] = {}
    any_dna = any("DNA" in str(r.get("molecule") or "").upper() for r in records)
    any_rna = any("RNA" in str(r.get("molecule") or "").upper() for r in records)
    default_mol = "DNA" if any_dna and not any_rna else ("RNA" if any_rna and not any_dna else "")
    for rec in records:
        acc = str(rec.get("acc") or "")
        if not acc:
            continue
        seg = canonical_segment(rec.get("segment") or rec.get("segment_std") or "",
                                rec.get("molecule") or default_mol)
        skey = norm(seg)
        length = int(rec.get("length") or 0)
        rank = (
            0 if acc.startswith("NC_") else 1,
            0 if rec.get("complete") == "complete" else 1,
            -length,
            acc,
        )
        if skey not in best or rank < best[skey][0]:
            best[skey] = (rank, rec)

    chosen = [rec for _, rec in best.values()]
    complete = [r for r in chosen if r.get("complete") == "complete"]
    if complete:
        chosen = complete
    chosen.sort(key=lambda r: (
        0 if str(r.get("acc", "")).startswith("NC_") else 1,
        str(r.get("segment") or ""),
        -int(r.get("length") or 0),
    ))
    # Keep one accession per segment (best above already), cap the cell length.
    out, seen = [], set()
    for rec in chosen:
        acc = rec.get("acc")
        if acc in seen:
            continue
        seen.add(acc)
        out.append({
            "acc": acc,
            "segment": canonical_segment(rec.get("segment") or rec.get("segment_std") or "",
                                         rec.get("molecule") or default_mol),
            "length": int(rec.get("length") or 0),
            "complete": rec.get("complete") or "",
            "molecule": rec.get("molecule") or "",
            "refseq": str(acc).startswith("NC_"),
        })
        if len(out) >= 4:
            break
    return out


def genome_length(profile: dict, reps: list[dict]) -> int:
    # The profile's curated reference length is the shared contract with
    # /viruspage/; summing segment lengths here made multipartite viruses
    # look different on the two pages. Fall back to the first representative.
    curated = int((profile.get("genome") or {}).get("length") or 0)
    if curated:
        return curated
    for rep in reps:
        if rep.get("refseq") and rep.get("length"):
            return rep["length"]
    for rep in reps:
        if rep.get("length"):
            return rep["length"]
    return 0


def build_one(sp: dict, profile: dict | None, compounds: dict[str, set[str]],
              full_taxids: dict[str, set[str]], taxid_children: dict[str, list[str]],
              ref_files: dict[str, dict], clusters: dict[str, dict],
              clusters_by_species: dict[str, dict], gm_by_slug: dict[str, dict],
              gm_by_name: dict[str, dict], scanfold: dict[str, dict],
              str_exact: dict[str, dict], str_base: dict[str, list[dict]],
              str_plddt: dict[str, float]) -> dict:
    sp_path = EVO / "species" / f"{sp['id']}.json"
    records = []
    if sp_path.exists():
        try:
            records = load_json(sp_path).get("records") or []
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] {sp_path.name}: {exc}", file=sys.stderr)

    reps = pick_representatives(records)
    profile = profile or {}
    taxonomy = profile.get("taxonomy") or {}
    genome = profile.get("genome") or {}
    ids = profile.get("ids") or {}
    counts = profile.get("counts") or {}
    hosts = profile.get("hosts") or {}
    host_rows = hosts.get("rows") or []
    host_orders = sorted({str(r.get("order")) for r in host_rows if r.get("order")})

    display = profile.get("name") or (sp.get("aliases") or [None])[0] or sp["name"]
    virus_name = profile.get("ictv") or sp["name"]
    species_name = taxonomy.get("species") or virus_name
    slug = profile.get("slug") or ""
    normalized = norm(species_name) or norm(display) or norm(virus_name)

    # The genome-map index is built from the curated reference set.  If it
    # defines the segment count, keep only representatives that match those
    # accessions; this removes duplicate "genome"/"DNA-A" spellings of the
    # same segment.
    gm_early = gm_by_slug.get(slug)
    if not gm_early:
        for key in (display, virus_name, species_name, sp.get("name")):
            gm_early = gm_by_name.get(norm(key))
            if gm_early:
                break
    if gm_early:
        gm_accs = {str(s.get("accession") or "").split(".")[0]
                   for s in gm_early.get("segments") or [] if s.get("accession")}
        matched = [r for r in reps if str(r.get("acc") or "").split(".")[0] in gm_accs]
        if matched:
            reps = matched

    # Count compounds against every name we know for the virus.
    names = [display, virus_name, profile.get("slug")]
    names += profile.get("synonyms") or []
    names += profile.get("acronyms") or []
    names += sp.get("aliases") or []
    names += [sp.get("name")]
    compound_names: set[str] = set()
    for name in names:
        if name:
            compound_names |= compounds.get(norm(name), set())

    # G-cluster aggregation from the 246 pipeline: representative, cluster size,
    # actual member taxids and the exact/standardized LCA.
    cluster = None
    for rep in reps:
        cluster = clusters.get(rep.get("acc") or "")
        if cluster:
            break
    if not cluster:
        for key in [sp.get("name"), display, virus_name, species_name]:
            cluster = clusters_by_species.get(norm(key))
            if cluster:
                break

    # Aggregate NCBI taxids: the primary id plus every taxid seen for this
    # species in the full database, plus the direct children of the primary
    # id (strain/serotype taxids, e.g. CaMV 10641 -> 10642..10648, 31556..31558).
    taxids: set[str] = set()
    if cluster:
        taxids.update(str(t["taxid"]) for t in cluster.get("taxids") or [])
    for name in names:
        if name:
            taxids |= full_taxids.get(norm(name), set())
    primary_taxid = str(ids.get("ncbi_taxid") or "").strip()
    if not primary_taxid and taxids:
        primary_taxid = sorted(taxids, key=lambda x: int(x) if x.isdigit() else 10**12)[0]
    if primary_taxid:
        taxids.add(primary_taxid)
        taxids.update(taxid_children.get(primary_taxid, []))
    taxonomy_ids = sorted(taxids, key=lambda x: int(x) if x.isdigit() else 10**12)

    seg_hosts = hosts.get("total")
    host_count = int(seg_hosts if seg_hosts is not None else (counts.get("hosts") or 0))
    primary_id = ("NCBI:" + primary_taxid) if primary_taxid else ""
    if not primary_id:
        for label, value in (("EPPO", ids.get("eppo")), ("DPV", ids.get("dpv"))):
            if value:
                primary_id = f"{label}:{value}"
                break

    host_rows_out = [{
        "host": r.get("host") or "",
        "family": r.get("family") or "",
        "order": r.get("order") or "",
        "genus": r.get("genus") or "",
        "category": r.get("category") or "",
        "cultivated": bool(r.get("cultivated")),
        "records": r.get("records") or 0,
        "sources": r.get("sources") or [],
    } for r in (hosts.get("rows") or [])][:200]

    vectors = profile.get("vectors") or {}
    vector_rows_out = [{
        "vector": r.get("vector") or "",
        "order": r.get("order") or "",
        "family": r.get("family") or "",
        "genus": r.get("genus") or "",
        "hosts": r.get("hosts") or [],
        "modes": r.get("modes") or [],
        "categories": r.get("categories") or [],
        "relationships": r.get("relationships") or 0,
        "statuses": r.get("statuses") or [],
        "dois": r.get("dois") or [],
    } for r in (vectors.get("rows") or [])][:200]

    photos = []
    for row in ((profile.get("photos") or {}).get("rows") or []):
        thumb = row.get("thumb") or row.get("full") or ""
        if not thumb:
            continue
        photos.append({
            "thumb": thumb,
            "full": row.get("full") or thumb,
            "caption": row.get("caption") or "",
            "hosts": row.get("hosts") or [],
            "symptoms": row.get("symptoms") or [],
            "source": row.get("source") or "",
            "page": row.get("page") or "",
            "photographer": row.get("photographer") or "",
            "license": row.get("license") or "",
        })
    symptom_terms = [t[0] for t in ((profile.get("symptoms") or {}).get("terms") or []) if t]

    # Curated disease names for the overview card.  Keep the PVDB disease id
    # (the /diseases/ page deep-links on it); rows without an id still carry a
    # name so the card can fall back to a name search.
    disease_rows = []
    seen_disease = set()
    for row in ((profile.get("diseases") or {}).get("rows") or []):
        did = str(row.get("id") or "").strip()
        dname = str(row.get("name") or "").strip()
        if not did and not dname:
            continue
        key = did or norm(dname)
        if key in seen_disease:
            continue
        seen_disease.add(key)
        disease_rows.append({
            "id": did,
            "name": dname or did,
            "confidence": row.get("confidence") or "",
            "virus_name": row.get("virus_name") or "",
        })
    disease_rows = disease_rows[:12]

    ref_map = {}
    for rep in reps:
        rf = ref_files.get(rep.get("acc") or "")
        if rf:
            ref_map[rep["acc"]] = rf

    gm = gm_by_slug.get(slug) or None
    if not gm:
        for key in (display, virus_name, species_name, sp.get("name")):
            gm = gm_by_name.get(norm(key))
            if gm:
                break
    gm_out = None
    if gm:
        gm_out = {
            "topology": gm.get("topology") or "",
            "segmented": bool(gm.get("segmented")),
            "panel": gm.get("panel") or "",
            "main": gm.get("panel") or ((gm.get("segments") or [{}])[0].get("svg") or ""),
            "segments": [{
                "segment": s.get("segment") or "",
                "accession": s.get("accession") or "",
                "length": s.get("length") or 0,
                "n_cds": s.get("n_cds") or 0,
                "mode": s.get("mode") or s.get("topology") or "",
                "svg": s.get("svg") or "",
            } for s in (gm.get("segments") or [])],
        }

    scan_rows = []
    for rep in reps:
        acc = rep.get("acc") or ""
        row = scanfold.get(acc) or scanfold.get(acc.split(".")[0])
        if not row:
            continue
        scan_rows.append({
            "segment": rep.get("segment") or "genome",
            "acc": acc,
            "len": row.get("len") or "",
            "windows": row.get("windows") or "",
            "zmin": row.get("zmin") or "",
            "n_z2": row.get("n_z2") or "",
            "regions": row.get("regions") or "",
            "cover_frac": row.get("cover_frac") or "",
            "mean_ed": row.get("mean_ed") or "",
            "min_mfe": row.get("min_mfe") or "",
        })

    structure_entries = []
    for key in (display, virus_name, species_name, sp.get("name")):
        item = str_exact.get(norm(key))
        if item and item not in structure_entries:
            structure_entries.append(item)
    if not structure_entries:
        for key in (display, virus_name, species_name, sp.get("name")):
            for item in str_base.get(norm(key), []):
                if item not in structure_entries:
                    structure_entries.append(item)
    proteins_struct, seen_struct = [], set()
    for item in structure_entries:
        for p in item.get("proteins") or []:
            pid = p.get("acc") or p.get("fas") or p.get("product")
            if not pid or pid in seen_struct:
                continue
            seen_struct.add(pid)
            proteins_struct.append({
                "product": p.get("product") or "",
                "acc": p.get("acc") or "",
                "plddt": p.get("plddt") if p.get("plddt") is not None else str_plddt.get(p.get("acc") or ""),
                "host": p.get("host") or "",
                "fas": p.get("fas") or "",
                "viewer_species": item.get("name") or "",
            })
    proteins_struct.sort(key=lambda x: float(x.get("plddt") or 0), reverse=True)
    structures_out = {"total": len(proteins_struct), "proteins": proteins_struct[:10]}

    profile_links = profile.get("links") or {}
    link_name = display or virus_name
    quote_name = quote(link_name, safe="") if link_name else ""

    return {
        "display_name": display,
        "virus_name": virus_name,
        "species_name": species_name,
        "normalized_name": normalized,
        "slug": slug,
        "synonyms": profile.get("synonyms") or [],
        "acronyms": profile.get("acronyms") or [],
        "taxonomy": {
            "realm": taxonomy.get("realm") or "",
            "order": taxonomy.get("order") or sp.get("order") or "",
            "family": taxonomy.get("family") or sp.get("family") or "",
            "genus": taxonomy.get("genus") or sp.get("genus") or "",
            "species": species_name,
        },
        "ids": {
            "ncbi": primary_taxid,
            "eppo": str(ids.get("eppo") or ""),
            "dpv": str(ids.get("dpv") or ""),
        },
        "taxonomy_ids": taxonomy_ids,
        "primary_taxid": primary_taxid,
        "primary_id": primary_id,
        "genome": {
            "type": genome.get("type") or next((r.get("molecule") for r in reps if r.get("molecule")), ""),
            "topology": genome.get("topology") or "",
            "length": genome_length(profile, reps),
        },
        "representatives": reps,
        "reference_files": ref_map,
        "photos": photos,
        "symptom_terms": symptom_terms,
        "diseases": disease_rows,
        "hosts_rows": host_rows_out,
        "vectors_rows": vector_rows_out,
        "genome_map": gm_out,
        "scanfold": scan_rows,
        "protein_structures": structures_out,
        "cluster": cluster,
        "hosts": {
            "total": host_count,
            "cultivated": int(counts.get("cultivated_hosts") or 0),
            "orders": host_orders,
        },
        "counts": {
            "hosts": host_count,
            "diseases": int(counts.get("diseases") or 0),
            "symptoms": int(counts.get("symptoms") or 0),
            "vectors": int(counts.get("vectors") or 0),
            # One count contract with /viruspage/: the profile genome counts
            # (all GenBank records joined to the species) are authoritative.
            # `analysis_accessions` stays available for the timeline, which
            # only contains records with a sequence in the analysis FASTA.
            "sequences": int(genome.get("n_full") or sp.get("n") or 0),
            "complete": int(genome.get("n_complete") or sp.get("n_complete") or 0),
            "analysis_accessions": int(sp.get("n") or 0),
            "controls": int(counts.get("control_strategies") or 0),
            "detection": int(counts.get("detection_records") or 0),
            "eppo": 1 if (profile.get("eppo") or ids.get("eppo")) else 0,
            "structures": int(counts.get("structures") or 0),
            "compounds": len(compound_names),
            "images": int(counts.get("photos") or 0),
        },
        "years": {
            "min": sp.get("year_min") or None,
            "max": sp.get("year_max") or None,
            "countries": int(sp.get("n_countries") or 0),
        },
        "links": {
            "explorer": profile_links.get("explorer") or (
                "/explorer/?profile=" + virus_name.replace(" ", "%20") if virus_name else ""
            ),
            "profile": f"/viruspage/?v={slug}" if slug else "",
            "eppo": profile_links.get("eppo") or "",
            "reference": profile_links.get("reference") or (
                "/reference/?q=" + quote_name if quote_name else ""
            ),
            "diseases": profile_links.get("diseases") or (
                "/diseases/?q=" + quote_name if quote_name else ""
            ),
            "relations": "/relations/?tab=virus&q=" + quote(species_name, safe="") if species_name else "",
        },
        "matched": bool(profile),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="build only the first N species (debug)")
    args = ap.parse_args()

    t0 = time.time()
    data = load_json(EVO / "data.json")
    species = data.get("species") or []
    if args.limit:
        species = species[: args.limit]

    print(f"[load] {len(species):,} species")
    profiles = build_profile_index()
    print(f"[load] {len(profiles):,} profile names from {len(list(PAGES.glob('*.json'))):,} files")
    compounds = build_compound_index()
    print(f"[load] {len(compounds):,} virus-name keys with antiviral compounds")
    full_taxids = build_full_taxids()
    print(f"[load] {len(full_taxids):,} species-name keys with NCBI taxids")
    target_ids = {tid for ids in full_taxids.values() for tid in ids}
    for profile in profiles.values():
        tid = str((profile.get("ids") or {}).get("ncbi_taxid") or "").strip()
        if tid:
            target_ids.add(tid)
    taxid_children = build_taxid_children(target_ids)
    print(f"[load] direct children for {len(taxid_children):,} taxids")
    ref_files = build_ref_files()
    print(f"[load] prebuilt reference files for {len(ref_files):,} accessions")
    clusters, clusters_by_species = build_cluster_index()
    print(f"[load] G-cluster LCA aggregation for {len(clusters):,} reps · "
          f"{len(clusters_by_species):,} species keys")
    gm_by_slug, gm_by_name = build_genome_map_index()
    print(f"[load] genome maps for {len(gm_by_slug):,} species")
    scanfold = build_scanfold_index()
    print(f"[load] ScanFold rows for {len(scanfold):,} accessions")
    str_exact, str_base, str_plddt = build_structure_index()
    print(f"[load] structure entries for {len(str_exact):,} names · pLDDT {len(str_plddt):,}")

    OUT.mkdir(parents=True, exist_ok=True)
    matched = 0
    total_bytes = 0
    for i, sp in enumerate(species, 1):
        profile = None
        for key in [sp.get("name")] + (sp.get("aliases") or []):
            profile = profiles.get(norm(key))
            if profile:
                break
        if profile:
            matched += 1
        doc = build_one(sp, profile, compounds, full_taxids, taxid_children,
                        ref_files, clusters, clusters_by_species, gm_by_slug, gm_by_name,
                        scanfold, str_exact, str_base, str_plddt)
        text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        (OUT / f"{sp['id']}.json").write_text(text, encoding="utf-8")
        total_bytes += len(text.encode("utf-8"))
        if i % 500 == 0 or i == len(species):
            print(f"[write] {i:,}/{len(species):,}  matched={matched:,}  {total_bytes/1e6:.1f} MB")

    print(f"[done] {len(species):,} files · matched {matched:,} "
          f"({matched/max(1,len(species))*100:.1f}%) · {time.time()-t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
