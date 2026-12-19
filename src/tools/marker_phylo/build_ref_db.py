#!/usr/bin/env python3
"""Build the plant-virus marker reference database and frontend catalog.

Inputs (all local to the repository):
  data/site/Plant_Virus_Ref.Info.tsv
  data/site/Plant_Virus_proteins.faa   (NCBI CDS translations for the reference genomes)
  src/tools/marker_phylo/data/source/*.tsv    (curated 62-family / 285-genus core-gene tables)

Outputs:
  src/tools/marker_phylo/data/marker_ref.faa       classified marker reference proteins (for DIAMOND)
  src/tools/marker_phylo/data/marker_ref.meta.tsv  one row per reference protein
  src/tools/marker_phylo/data/catalog.json         family/genus/marker catalog for the web page and API

The classification is synonym driven and deliberately conservative: a protein
that matches nothing is left as `other` and is not in the marker DB.  Marker
names follow the plant-virus core-gene tables (RdRp, Rep, RT, CP, MP, N/P/M/G,
HSP70h, TGB, Hel, Pro, Polyprotein).  Each reference genome contributes at
most one protein per marker (the longest, RefSeq-preferred).
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent.parent
SOURCE = HERE / "data" / "source"

MARKER_LABELS = {
    "RdRp": "RdRp (RNA-dependent RNA polymerase)",
    "Rep": "Rep (replication-associated protein)",
    "RT": "RT / RNase H (reverse transcriptase)",
    "CP": "CP (coat / capsid protein)",
    "MP": "MP (movement protein)",
    "N": "N / NP (nucleocapsid protein)",
    "P": "P (phosphoprotein)",
    "M": "M (matrix protein)",
    "G": "G (glycoprotein)",
    "HSP70": "HSP70h (heat shock protein 70)",
    "Hel": "Helicase",
    "Pro": "Protease",
    "TGB": "TGB (triple gene block)",
    "Polyprotein": "Polyprotein",
}

# Families where the RdRp marker is conventionally called L protein.
L_LABEL_FAMILIES = {
    "Rhabdoviridae", "Phenuiviridae", "Tospoviridae", "Aspiviridae",
    "Fimoviridae", "Artoviridae", "Discoviridae", "Konkoviridae",
}

# Default marker sets for families with known plant-virus phylogenomic practice.
# Families without an entry get their default markers chosen from data coverage.
CURATED_DEFAULTS = {
    "Geminiviridae": ["Rep", "CP"],
    "Nanoviridae": ["Rep", "CP"],
    "Genomoviridae": ["Rep"],
    "Metaxyviridae": ["Rep"],
    "Geplanaviridae": ["Rep"],
    "Caulimoviridae": ["RT", "CP", "MP"],
    "Pseudoviridae": ["RT"],
    "Metaviridae": ["RT"],
    "Amalgaviridae": ["RdRp", "CP"],
    "Partitiviridae": ["RdRp", "CP"],
    "Chrysoviridae": ["RdRp", "CP"],
    "Sedoreoviridae": ["RdRp", "CP"],
    "Spinareoviridae": ["RdRp", "CP"],
    "Potyviridae": ["CP"],
    "Alphaflexiviridae": ["RdRp", "CP", "TGB"],
    "Betaflexiviridae": ["RdRp", "CP", "MP"],
    "Tymoviridae": ["RdRp", "CP", "MP"],
    "Secoviridae": ["RdRp", "CP"],
    "Closteroviridae": ["RdRp", "CP", "HSP70"],
    "Bromoviridae": ["RdRp", "CP", "MP"],
    "Endornaviridae": ["Polyprotein"],
    "Benyviridae": ["RdRp", "CP", "TGB"],
    "Solemoviridae": ["RdRp", "CP", "MP"],
    "Tombusviridae": ["RdRp", "CP", "MP"],
    "Virgaviridae": ["RdRp", "CP", "MP"],
    "Kitaviridae": ["RdRp", "CP", "MP"],
    "Mitoviridae": ["RdRp"],
    "Botourmiaviridae": ["RdRp"],
    "Mayoviridae": ["RdRp", "CP", "MP"],
    "Rhabdoviridae": ["RdRp", "N", "G"],
    "Phenuiviridae": ["RdRp", "N", "MP"],
    "Tospoviridae": ["RdRp", "N", "G"],
    "Aspiviridae": ["RdRp", "CP"],
    "Fimoviridae": ["RdRp", "N", "MP"],
    "Tolecusatellitidae": ["CP"],
    "Alphasatellitidae": ["Rep"],
}

NEGATIVE_STRAND_FAMILIES = {
    "Rhabdoviridae", "Phenuiviridae", "Tospoviridae", "Aspiviridae",
    "Fimoviridae", "Artoviridae", "Discoviridae", "Konkoviridae",
    "Ambiguiviridae", "Mymonaviridae",
}

EXACT_SYMBOLS = {
    "L": "RdRp", "N": "N", "P": "P", "M": "M", "G": "G",
    "CP": "CP", "MP": "MP", "REP": "Rep", "AC1": "Rep", "C1": "Rep",
    "V1": "CP", "AV1": "CP", "CPM": "CP", "HSP70H": "HSP70",
    "TGB1": "TGB", "TGB2": "TGB", "TGB3": "TGB",
    "TGBP1": "TGB", "TGBP2": "TGB", "TGBP3": "TGB",
    "NIB": "RdRp", "NLB": "RdRp", "CI": "Hel",
}

RE_RT = re.compile(
    r"reverse transcriptase|rt[-–/ ]?rnase|ribonuclease h|rnase h|integrase|"
    r"rna[- ]directed dna polymerase|rddp"
)
RE_RDRP = re.compile(
    r"rna[- ]?dependent rna polymerase|rna dependent rna polymerase|"
    r"\brdrp\b|rna polymerase|rna replicase|replicase|nib\b|nlb\b|"
    r"large protein|\bl protein\b|\bl-protein\b|l polyprotein|"
    r"polymerase"
)
RE_REP = re.compile(
    r"replication[- ]?associated protein|replication associated protein|"
    r"replication[- ]associat\w* protein|replication initiator|"
    r"replication[- ]initiation protein|master replication initiator|"
    r"replication protein|rep protein|replication[- ]associated\b|"
    r"satellite replication initiator|alpha-?rep|\bave?rep\b"
)
RE_N = re.compile(r"nucleocapsid|nucleoprotein|\bnp\b|\bn protein\b")
RE_CP = re.compile(
    r"coat protein|capsid|pre[- ]?coat|precoat|minor coat|major coat|"
    r"geminate|\bcp\b|\bcpm\b|\bv1\b|\bav1\b"
)
RE_MP = re.compile(
    r"movement protein|cell[- ]to[- ]cell|nuclear shuttle|\bmp\b|\bnsm\b|"
    r"movement\b"
)
RE_G = re.compile(r"glycoprotein|envelope|\bg protein\b")
RE_P = re.compile(r"phosphoprotein|\bp protein\b")
RE_M = re.compile(r"matrix protein|\bm protein\b")
RE_HSP70 = re.compile(r"heat shock protein 70|hsp[- ]?70|hsp70h")
RE_TGB = re.compile(r"triple gene block|\btgb[123]?\b|tgbp[123]\b")
RE_HEL = re.compile(r"helicase|ntpase|nucleoside triphosphate")
RE_PRO = re.compile(r"protease|peptidase|nia[- ]pro|hc[- ]pro")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def classify_marker(product: str, gene: str, family: str) -> str:
    """Return a canonical marker id, or 'other'."""
    prod = normalize(product).lower()
    g = normalize(gene).upper()
    text = f"{prod} {normalize(gene).lower()}".strip()

    # Exact gene symbol wins for the negative-strand RNA virus single-letter genes
    # and for the common plant-virus gene symbols.  Geminivirus C1/AC1/V1/AV1
    # mean Rep/CP only in Geminiviridae; elsewhere C1 is a different protein
    # (e.g. betasatellite beta C1).
    if g in EXACT_SYMBOLS:
        if g in {"L", "N", "P", "M", "G"} and family not in NEGATIVE_STRAND_FAMILIES:
            pass
        elif g in {"C1", "AC1", "V1", "AV1"} and family != "Geminiviridae":
            pass
        else:
            return EXACT_SYMBOLS[g]

    if not text:
        return "other"

    # Family-aware disambiguation of bare "polyprotein"
    if "polyprotein" in text:
        if family in {"Caulimoviridae", "Pseudoviridae", "Metaviridae"}:
            return "RT"
        if family in {"Tymoviridae", "Closteroviridae"}:
            return "RdRp"
        if family in {"Potyviridae", "Secoviridae", "Endornaviridae"}:
            return "Polyprotein"

    if RE_HSP70.search(text):
        return "HSP70"
    if RE_RT.search(text):
        return "RT"

    # "replication-associated polyprotein" is a replicase, not a Rep protein.
    if "polyprotein" in text and ("replication" in text or "replicase" in text):
        return "RdRp"

    if RE_RDRP.search(text):
        return "RdRp"

    # Replication enhancer / transcriptional activator are not the Rep marker.
    if ("replication enhancer" in text or "transcriptional activator" in text
            or "transcription activator" in text):
        return "other"
    if RE_REP.search(text):
        # do not let "replication-associated polyprotein" slip through
        if "polyprotein" in text:
            return "other"
        return "Rep"

    if RE_N.search(text):
        return "N"

    # "pre-coat protein" / "precoat" are CP family members; CP regex covers them.
    if RE_CP.search(text):
        return "CP"

    if RE_MP.search(text):
        return "MP"
    if RE_G.search(text):
        return "G"
    if RE_P.search(text):
        return "P"
    if RE_M.search(text):
        return "M"
    if RE_TGB.search(text):
        return "TGB"
    if RE_HEL.search(text):
        return "Hel"
    if RE_PRO.search(text):
        return "Pro"
    if "polyprotein" in text or "fusion protein" in text or "orf1+2p" in text:
        return "Polyprotein"
    return "other"


def read_tsv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def load_ref_info(path: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in read_tsv(path):
        acc = (r.get("Accession") or "").strip()
        if not acc:
            continue
        out[acc] = {
            "accession": acc,
            "family": (r.get("VMR_Family") or "").strip(),
            "genus": (r.get("VMR_Genus") or "").strip(),
            "species": (r.get("Species_ICTV") or r.get("Species_NCBI")
                        or r.get("Virus name(s)") or "").strip(),
            "length": r.get("Length") or "",
            "sequence_type": (r.get("Sequence_Type") or "").strip(),
            "segment": (r.get("Segment") or "").strip(),
            "topology": (r.get("Topology") or "").strip(),
        }
    return out


def parse_protein_header(header: str) -> dict:
    h = header[1:] if header.startswith(">") else header
    fields = {}
    for m in re.finditer(r"\[([A-Za-z_]+)=([^\]]*)\]", h):
        fields[m.group(1)] = m.group(2)
    m = re.match(r"lcl\|([^|]+?)_prot_", h)
    accession = m.group(1) if m else h.split()[0]
    protein_id = fields.get("protein_id", "")
    if not protein_id:
        pm = re.search(r"_prot_([^_\s\[]+)", h)
        protein_id = pm.group(1) if pm else accession
    return {
        "accession": accession,
        "protein_id": protein_id,
        "product": fields.get("protein", ""),
        "gene": fields.get("gene", ""),
        "location": fields.get("location", ""),
    }


def iter_fasta(path: Path):
    name = None
    chunks: list[str] = []
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if name is not None:
                    yield name, "".join(chunks)
                name = line.strip()
                chunks = []
            elif name is not None:
                chunks.append(line.strip())
    if name is not None:
        yield name, "".join(chunks)


def parse_location(loc: str):
    """Return (start, end) 1-based ints from a GenBank location string, or None."""
    m = re.search(r"(\d+)\.\.(\d+)", loc or "")
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return min(a, b), max(a, b)
    m = re.search(r"(\d+)", loc or "")
    if m:
        v = int(m.group(1))
        return v, v
    return None


def pick_panel(rows: list[dict], max_refs: int = 60) -> list[dict]:
    """Choose a genus-balanced panel, at most one protein per species.

    `rows` are meta rows for one (family, marker), already one-best-per-species.
    Round-robin over genera, species alphabetically inside each genus.
    """
    by_genus: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_genus[r["genus"] or "Unclassified"].append(r)
    for g in by_genus:
        by_genus[g].sort(key=lambda r: (r["species"], r["accession"]))
    order = sorted(by_genus, key=lambda g: (-len(by_genus[g]), g))
    picked: list[dict] = []
    idx = {g: 0 for g in order}
    while len(picked) < max_refs:
        progressed = False
        for g in order:
            if idx[g] < len(by_genus[g]):
                picked.append(by_genus[g][idx[g]])
                idx[g] += 1
                progressed = True
                if len(picked) >= max_refs:
                    break
        if not progressed:
            break
    return picked


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--info", default=str(REPO / "data/site/Plant_Virus_Ref.Info.tsv"))
    ap.add_argument("--proteins", default=str(REPO / "data/site/Plant_Virus_proteins.faa"))
    ap.add_argument("--out-dir", default=str(HERE / "data"))
    ap.add_argument("--max-refs", type=int, default=60)
    args = ap.parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    fam_rows = {r["family"]: r for r in read_tsv(SOURCE / "FULL_ICTV_62_FAMILY_THRESHOLDS_METHODS.tsv")}
    gen_rows = read_tsv(SOURCE / "FULL_ICTV_62_GENUS_THRESHOLDS_METHODS.tsv")
    core_fam = {r["family"]: r for r in read_tsv(SOURCE / "CORE_GENES_GENOME_ORG_BY_FAMILY.tsv")}
    core_gen = {(r["family"], r["genus"]): r for r in read_tsv(SOURCE / "CORE_GENES_GENOME_ORG_BY_GENUS.tsv")}
    core_families = list(fam_rows)
    core_set = set(core_families)

    info = load_ref_info(Path(args.info))
    # normalise accession lookups (versioned and unversioned)
    info_by_base = {}
    for acc, meta in info.items():
        base = acc.split(".")[0]
        info_by_base.setdefault(base, meta)

    # classify all proteins and keep the best protein per (family, marker, species)
    best: dict[tuple[str, str, str], dict] = {}
    classified_total = 0
    proteins_total = 0
    marker_counts = Counter()
    fam_marker_stats: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(lambda: {"genomes": set(), "species": set(), "genera": set(), "proteins": 0}))

    for header, seq in iter_fasta(Path(args.proteins)):
        pf = parse_protein_header(header)
        acc = pf["accession"]
        meta = info.get(acc) or info_by_base.get(acc.split(".")[0])
        if not meta:
            continue
        fam = meta["family"]
        proteins_total += 1
        if fam not in core_set:
            continue
        marker = classify_marker(pf["product"], pf["gene"], fam)
        if marker == "other":
            continue
        classified_total += 1
        marker_counts[marker] += 1
        loc = parse_location(pf["location"])
        try:
            genome_len = int(float(meta["length"])) if str(meta["length"]).strip() else 0
        except ValueError:
            genome_len = 0
        rec = {
            "family": fam,
            "marker": marker,
            "accession": acc,
            "protein_id": pf["protein_id"],
            "genus": meta["genus"] or "Unclassified",
            "species": meta["species"] or meta["genus"] or acc,
            "product": pf["product"] or pf["gene"],
            "location": pf["location"],
            "start": loc[0] if loc else 0,
            "end": loc[1] if loc else 0,
            "genome_length": genome_len,
            "aa_len": len(seq),
            "is_refseq": 1 if meta["sequence_type"].lower() == "refseq" else 0,
            "sequence": seq,
        }
        st = fam_marker_stats[fam][marker]
        st["genomes"].add(acc)
        st["species"].add(rec["species"])
        st["genera"].add(rec["genus"])
        st["proteins"] += 1
        key = (fam, marker, rec["species"])
        cur = best.get(key)
        if cur is None or (rec["aa_len"], rec["is_refseq"]) > (cur["aa_len"], cur["is_refseq"]):
            best[key] = rec

    # write one row per (family, marker, species) best protein
    meta_rows: list[dict] = []
    by_fm: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for rec in sorted(best.values(), key=lambda r: (r["family"], r["marker"], r["genus"], r["species"], r["accession"])):
        meta_rows.append(rec)
        by_fm[(rec["family"], rec["marker"])].append(rec)

    meta_cols = ["ref_id", "family", "marker", "accession", "protein_id", "genus", "species",
                 "product", "location", "start", "end", "genome_length", "aa_len",
                 "is_refseq", "in_panel"]
    panel_ids = set()
    for (fam, marker), rows in by_fm.items():
        panel = pick_panel(rows, args.max_refs)
        for r in panel:
            panel_ids.add((r["family"], r["marker"], r["accession"], r["protein_id"]))

    with (out_dir / "marker_ref.faa").open("w", encoding="utf-8") as faa, \
            (out_dir / "marker_ref.meta.tsv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=meta_cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for i, r in enumerate(meta_rows, 1):
            rid = f"R{i:05d}"
            r["ref_id"] = rid
            r["in_panel"] = 1 if (r["family"], r["marker"], r["accession"], r["protein_id"]) in panel_ids else 0
            seq = r.pop("sequence")
            w.writerow(r)
            faa.write(f">{rid} {r['family']}|{r['marker']}|{r['accession']}|{r['protein_id']}\n")
            for j in range(0, len(seq), 80):
                faa.write(seq[j:j + 80] + "\n")

    # build catalog
    genus_by_family: dict[str, list[dict]] = defaultdict(list)
    for r in gen_rows:
        fam = r["family"]
        genus = r["genus"]
        cg = core_gen.get((fam, genus), {})
        genus_by_family[fam].append({
            "genus": genus,
            "phylogeny_molecule": r.get("phylogeny_molecule", ""),
            "species_gene_target": r.get("species_gene_target", ""),
            "species_threshold_criteria": r.get("species_threshold_criteria", ""),
            "core_genes_domains": cg.get("core_genes_domains", ""),
            "notes": r.get("notes", ""),
        })

    catalog_families = {}
    for fam in core_families:
        fr = fam_rows[fam]
        cf = core_fam.get(fam, {})
        stats = fam_marker_stats.get(fam, {})
        markers = []
        for mid, st in sorted(stats.items(), key=lambda kv: (-len(kv[1]["species"]), kv[0])):
            lengths = sorted(r["aa_len"] for r in meta_rows if r["family"] == fam and r["marker"] == mid)
            label = MARKER_LABELS.get(mid, mid)
            if mid == "RdRp" and fam in L_LABEL_FAMILIES:
                label = "L (RdRp / large protein)"
            markers.append({
                "id": mid,
                "label": label,
                "n_proteins": st["proteins"],
                "n_genomes": len(st["genomes"]),
                "n_species": len(st["species"]),
                "n_genera": len(st["genera"]),
                "median_aa_len": int(statistics.median(lengths)) if lengths else 0,
                "default": False,
            })
        avail = {m["id"] for m in markers}
        defaults = [m for m in CURATED_DEFAULTS.get(fam, []) if m in avail]
        if not defaults and markers:
            # fall back to the broadest specific markers, avoiding Polyprotein if possible
            cand = [m for m in markers if m["id"] != "Polyprotein"] or markers
            defaults = [m["id"] for m in cand[:2]]
        for m in markers:
            m["default"] = m["id"] in defaults
        status = "ready" if markers else "no_protein_markers"
        note = ""
        if not markers:
            note = ("该科在本地参考蛋白库中没有可分类的 marker 蛋白（无编码基因的类病毒/卫星，"
                    "或参考基因组缺少蛋白注释）；请使用全基因组系统发育工具。")
        catalog_families[fam] = {
            "family": fam,
            "phylogeny_molecule": fr.get("phylogeny_molecule", ""),
            "core_replication_genes": fr.get("core_replication_genes", ""),
            "core_structure_movement_genes": fr.get("core_structure_movement_genes", ""),
            "book_tree_markers": cf.get("book_tree_markers", ""),
            "genome_summary": fr.get("genome_summary", ""),
            "species_gene_target": fr.get("species_gene_target", ""),
            "genus_threshold_summary": fr.get("genus_gene_target", ""),
            "genera": genus_by_family.get(fam, []),
            "markers": markers,
            "default_markers": defaults,
            "status": status,
            "note": note,
        }

    catalog = {
        "schema": "pvdb-marker-phylo-catalog/1.0",
        "generated": date.today().isoformat(),
        "description": "Plant-virus core-gene marker reference catalog built from ICTV 2026 core-gene tables and Plant_Virus_Ref protein annotations.",
        "sources": {
            "core_gene_tables": "ICTV 2026 core-gene / threshold tables (62 families, 285 genera)",
            "reference_genomes": "data/site/Plant_Virus_Ref.fasta + Plant_Virus_Ref.Info.tsv",
            "reference_proteins": "data/site/Plant_Virus_proteins.faa",
        },
        "reference": {
            "n_genomes": len(info),
            "n_proteins": proteins_total,
            "n_classified_marker_proteins": classified_total,
            "n_marker_rows": len(meta_rows),
            "n_families": len(catalog_families),
            "n_families_ready": sum(1 for v in catalog_families.values() if v["status"] == "ready"),
            "n_marker_categories": len(MARKER_LABELS),
            "marker_counts": dict(sorted(marker_counts.items())),
        },
        "defaults": {
            "mcov": 50,
            "mpident": 25,
            "min_len": 500,
            "min_orf_aa": 60,
            "concat_mode": "and",
            "trim": "trimal_automated1",
            "tree_method": "fasttree",
            "max_refs": args.max_refs,
        },
        "limits": {
            "max_sequences": 50,
            "max_fasta_bytes": 2_000_000,
            "max_markers": 6,
        },
        "families": catalog_families,
    }
    (out_dir / "catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"marker_ref.faa: {len(meta_rows)} rows; classified proteins: {classified_total}; "
          f"families ready: {catalog['reference']['n_families_ready']}/{len(catalog_families)}")
    for fam in core_families:
        fc = catalog_families[fam]
        ms = ",".join(f"{m['id']}({m['n_species']}sp)" for m in fc["markers"][:6])
        print(f"  {fam:22s} {fc['status']:20s} default={fc['default_markers']} available=[{ms}]")


if __name__ == "__main__":
    main()
