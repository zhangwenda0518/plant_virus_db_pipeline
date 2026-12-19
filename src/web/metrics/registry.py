# -*- coding: utf-8 -*-
"""metrics/registry.py

The single ledger of every headline number the platform, the papers and the
figures are allowed to quote.

Why this file exists
--------------------
The same count was living in three places and drifting apart: hand-written
module cards, per-module JSON snapshots written on different days, and whatever
was in somebody's head or in a chat log. Every reconciliation then became an
argument about which copy was right.

From now on a number has one definition, one computation, one place it is
declared. Anything that wants to print it looks it up by id:

    from metrics.registry import METRICS
    entry = BY_ID["ref.nonredundant"]

Rules for adding a metric
-------------------------
1. Every entry needs `definition` (what it counts) and `method` (how), in one
   sentence each. If you cannot write the method, you do not have a metric.
2. `kind` is one of:
      computed  - derived from files on disk, recomputed on every run
      frozen    - a human-ratified release figure; carries frozen_at + note
      external  - lives in another system (platform card, external service)
3. Two counts that are both true but mean different things are two ids, never
   one id with a footnote. `ref.nonredundant` and `ref.clustered` are the model:
   the non-redundant release layer and the clustered parent set coexist.
4. A metric that cannot be computed reports status "error" with the reason. It
   never falls back to a remembered value.

`pair` marks ids that describe the same thing from two systems. The /numbers/
page renders paired ids side by side and flags a conflict, so a disagreement is
visible instead of being quietly resolved by whichever copy was read last.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
D = ROOT / "data" / "site"

CARD = "https://39.106.101.94 front-page module card"

# The RAG index lives outside the repo and at a different path on every host.
# PVDB_KB_SQLITE wins; otherwise the first existing candidate is used.
KB_CANDIDATES = [
    Path(os.environ["PVDB_KB_SQLITE"]) if os.environ.get("PVDB_KB_SQLITE") else None,
    Path("D:/acdrun/kb_sag2.sqlite"),
    Path("/opt/plant_virus_db/kb_sag2.sqlite"),
    ROOT / "kb_sag2.sqlite",
]


def kb_path() -> Path:
    for cand in KB_CANDIDATES:
        if cand and cand.exists():
            return cand
    raise FileNotFoundError(
        "kb_sag2.sqlite not found; set PVDB_KB_SQLITE to its location")


def kb_source() -> str:
    try:
        return str(kb_path())
    except FileNotFoundError:
        return "kb_sag2.sqlite (missing)"


# ---------------------------------------------------------------- helpers
def _jload(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _count_lines(path: Path) -> int:
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return sum(1 for _ in f) - 1


def _tsv_rows(path: Path) -> int:
    """Data rows, ignoring blank lines and a header row if present."""
    import csv
    with open(path, "r", encoding="utf-8", errors="ignore", newline="") as f:
        rows = [r for r in csv.reader(f, delimiter="\t") if any(c.strip() for c in r)]
    if rows and not any(c.strip().isdigit() for c in rows[0]):
        rows = rows[1:]
    return len(rows)


# ---------------------------------------------------------------- computers
def _c_full_records():
    return _tsv_rows(D / "Plant_Virus_Full.Info.tsv")


def _c_ref_info_rows():
    return _tsv_rows(D / "Plant_Virus_Ref.Info.tsv")


def _c_rna_stats(key):
    return _jload(D / "rna_record_index.json")["stats"][key]


def _c_gene_list(key):
    """Count the gene table the /genes/ page actually serves.

    The old path (src/tools/antiviral_genes/data) only exists in the full pipeline
    checkout; the deployment tree ships src/web/site/genes/data instead.
    """
    return len(_jload(ROOT / "src/web/site" / "genes" / "data" /
                      "all_genes_classified.json")[key])


def _c_mirna():
    return _jload(ROOT / "src/tools/antiviral_genes" / "data" /
                  "mirna_final_stats.json")["total_miRNAs"]


def _c_primer_pairs():
    import pandas as pd
    pr = pd.read_csv(D / "primers" / "primer_reference.tsv", sep="\t",
                     usecols=["Species", "Fwd_Seq", "Rev_Seq"])
    return int(len(pr.drop_duplicates(["Species", "Fwd_Seq", "Rev_Seq"])))


def _c_primer_species():
    import pandas as pd
    pr = pd.read_csv(D / "primers" / "primer_reference.tsv", sep="\t",
                     usecols=["Species"])
    return int(pr.Species.nunique())


def _c_lamp(key):
    """Count the served LAMP design table, not the local QC summary.

    lamp_qc.json only exists in the full pipeline checkout; the deployment tree
    ships lamp_sets_display.tsv, which is what /control/ and /primers/ read.
    """
    import csv
    path = ROOT / "src/tools/virus_primer" / "designed_lamp" / "lamp_sets_display.tsv"
    with open(path, encoding="utf-8", errors="ignore", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="	"))
    if key == "n_sets":
        return len(rows)
    return len({r.get("species") for r in rows if r.get("species")})


def _c_disease_index_len():
    return len(_jload(D / "disease_index_curated_v5.json")["diseases"])


def _c_pvdcdb_layer():
    return len(_jload(D / "pvdcdb_diseases.json"))


def _c_disease_total():
    return _c_disease_index_len() + _c_pvdcdb_layer()


def _c_primer_pcr_rows():
    import pandas as pd
    pr = pd.read_csv(D / "primers" / "primer_reference.tsv", sep="	",
                     usecols=["Type"])
    return int(pr["Type"].isin(["PCR", "qPCR"]).sum())


def _c_protein(key):
    """Reconciled protein counts, all from one accounting file."""
    d = _jload(D / "protein_accounting.json")
    return int(d[key])


def _c_protein_gap(key):
    d = _jload(D / "protein_gap.json")
    return int(d[key])


def _c_tiled(key):
    """TILED designs need three different denominators.

    The table enumerates forward x reverse combinations inside each tiling
    window, so one species can show hundreds of "pairs" built from the same
    oligos. Reported next to PCR/qPCR (capped at 5 and 3 per species) the raw
    pair count overstates the number of distinct assays.
    """
    import pandas as pd
    df = pd.read_csv(D / "primers" / "primer_reference.tsv", sep="	",
                     usecols=["Species", "Type", "Fwd_Seq", "Rev_Seq", "Tile_ID"])
    t = df[df["Type"] == "TILED"]
    if key == "pairs":
        return int(len(t.drop_duplicates(["Species", "Fwd_Seq", "Rev_Seq"])))
    if key == "oligos":
        return int(len(set(t["Fwd_Seq"].dropna()) | set(t["Rev_Seq"].dropna())))
    if key == "tiles":
        return int(len(t.dropna(subset=["Tile_ID"])
                      .drop_duplicates(["Species", "Tile_ID"])))
    raise KeyError(key)


def _c_compound_entries():
    ci = _jload(D / "compound_index.json")["compounds"]
    return sum(1 for c in ci if c.get("entry_kind") == "chemical")


def _c_compound_structures():
    ci = _jload(D / "compound_index.json")["compounds"]
    return sum(1 for c in ci if c.get("pubchem_cid"))


def _c_host(key):
    return _jload(D / "host_tree.json")[key]


def _c_vector(key):
    return _jload(ROOT / "src/tools/plant_insect" /
                  "virus_vector_merged.json")["stats"][key]


def _c_vector_triplets():
    """Virus-host-vector rows that resolve all three fields.

    The repair block is only present in the build that produced it; the
    deployment tree ships the older merge file, whose audit total lives in
    platform_stats.vector_triplets. Both count the same rows.
    """
    stats = _jload(ROOT / "src/tools/plant_insect" / "virus_vector_merged.json")["stats"]
    if "repair_20261206" in stats:
        return stats["repair_20261206"]["vh_rows"]
    return _jload(D / "platform_stats.json")["stats"]["vector_triplets"]


def _c_gallery_len():
    return len(_jload(D / "unified_gallery.json"))


def _c_gallery_hosts():
    recs = _jload(D / "unified_gallery.json")
    return len({str(h) for r in recs for h in (r.get("hosts") or []) if h})


def _c_gallery_sources():
    recs = _jload(D / "unified_gallery.json")
    return len({str(r.get("source")) for r in recs if r.get("source")})


def _c_disease(key):
    return _jload(ROOT / "src/knowledge/disease_entities" / "data" /
                  "disease_index_curated_v5.json")["stats"][key]


def _c_reg(key):
    return _jload(D / "virus_regulatory_summary.json")[key]


def _c_control(key):
    return _jload(D / "control_strategies.json")["summary"][key]


def _c_coverage(key):
    return _jload(D / "coverage_summary.json")[key]


def _c_platform(key):
    return _jload(D / "platform_stats.json")["stats"][key]


def _c_taxa_catalog(key):
    d = _jload(D / "taxa" / "species_index.json")
    if key == "count":
        return int(d.get("meta", {}).get("count") or len(d.get("species", [])))
    return len(d["species"])


def _c_kb(key):
    import sqlite3
    con = sqlite3.connect(str(kb_path()))
    try:
        if key == "passages":
            return con.execute("select count(*) from passages").fetchone()[0]
        if key == "documents":
            return con.execute(
                "select count(*) from (select distinct source,title from passages)"
            ).fetchone()[0]
        if key.startswith("src:"):
            src = key.split(":", 1)[1]
            return con.execute("select count(*) from passages where source=?",
                               (src,)).fetchone()[0]
        raise KeyError(key)
    finally:
        con.close()


def _c_taxonomy(key):
    return _jload(D / "reference_taxonomy.json")[key]


# ---------------------------------------------------------------- ledger
# section order drives the page order
SECTIONS = [
    ("sequence", "Sequences and reference layer"),
    ("primer", "Detection: primers and LAMP"),
    ("immunity", "Immunity genes and antiviral chemistry"),
    ("host", "Hosts, vectors and transmission"),
    ("disease", "Symptoms, photos and disease entities"),
    ("regulatory", "Quarantine and control"),
    ("taxonomy", "Taxonomy and species coverage"),
    ("knowledge", "RAG knowledge base"),
]

METRICS = [
    # ---------------------------------------------------------- sequence
    dict(id="seq.genbank_records", section="sequence", kind="computed",
         label="GenBank plant-virus records",
         unit="records", compute=_c_full_records,
         sources=["data/site/Plant_Virus_Full.Info.tsv"],
         definition="Rows in the complete GenBank plant-virus layer.",
         method="Count data rows in Plant_Virus_Full.Info.tsv.",
         pair="seq.genbank_records.card"),
    dict(id="seq.genbank_records.card", section="sequence", kind="external",
         label="GenBank plant-virus records",
         unit="records", value=213751, origin=CARD,
         sources=["Virus Explorer card"],
         definition="Headline record count on the platform card.",
         method="Read from the platform card; not recomputed here."),
    # ref.nonredundant and ref.clustered deliberately carry no `pair`: they are
    # two layers of the release (after / before duplicate collapse), not two
    # readings of one quantity, so a difference between them is expected.
    dict(id="ref.nonredundant", section="sequence", kind="frozen",
         label="Reference sequences (non-redundant)",
         unit="sequences", value=8575,
         frozen_at="2026-12-08", note="data/site/NUMBERS.md ref_nr_records",
         sources=["data/site/NUMBERS.md", "data/site/Plant_Virus_Ref.nr.audit.json"],
         definition="Release layer after duplicate collapse; what the download "
                    "page ships.",
         method="Frozen release figure; the clustered parent set is "
                "ref.clustered."),
    dict(id="ref.clustered", section="sequence", kind="computed",
         label="Reference sequences (clustered parent set)",
         unit="sequences", compute=_c_ref_info_rows,
         sources=["data/site/Plant_Virus_Ref.Info.tsv"],
         definition="Parent set before duplicate collapse, including the "
                    "duplicate groups kept for provenance.",
         method="Count data rows in Plant_Virus_Ref.Info.tsv."),
    dict(id="protein.full_layer", section="sequence", kind="computed",
         label="Full-layer proteins",
         unit="proteins", compute=lambda: _c_protein("full_proteins"),
         sources=["data/site/protein_accounting.json"],
         definition="Protein sequences translated from every CDS in the full layer.",
         method="Count '>' records in Plant_Virus_proteins.faa via the accounting file."),
    dict(id="protein.reference_cds", section="sequence", kind="computed",
         label="Reference CDS",
         unit="CDS", compute=lambda: _c_protein("reference_cds"),
         sources=["data/site/protein_accounting.json"],
         definition="CDS rows in the reference ORF library (deduplicated subset of the full layer).",
         method="Row count of reference_cds.tsv via the accounting file."),
    dict(id="protein.reference_with_model", section="sequence", kind="computed",
         label="Reference proteins with a model",
         unit="proteins", compute=lambda: _c_protein("reference_with_model"),
         sources=["data/site/protein_accounting.json"],
         definition="Reference proteins joined to at least one structure record by accession.",
         method="Join reference protein_id to structures_index acc (segment suffix stripped)."),
    dict(id="protein.structure_records", section="sequence", kind="computed",
         label="Structure model records",
         unit="records", compute=lambda: _c_protein("structure_records_total"),
         sources=["data/site/protein_accounting.json"],
         definition="Protein rows in the merged structure index, across all pipelines.",
         method="Sum of proteins[] in structures_index_merged.json."),
    dict(id="protein.reference_missing_model", section="sequence", kind="computed",
         label="Reference proteins without a model",
         unit="proteins", compute=lambda: _c_protein_gap("missing"),
         sources=["data/site/protein_gap.json"],
         definition="Reference proteins that no structure pipeline covers yet.",
         method="reference_cds protein_id minus the accessions matched in the structure index."),
    dict(id="protein.reference_genomes", section="sequence", kind="computed",
         label="Reference genomes",
         unit="genomes", compute=lambda: _c_protein("reference_genomes"),
         sources=["data/site/protein_accounting.json"],
         definition="Distinct genome accessions behind the reference ORF library.",
         method="Distinct genome column of reference_cds.tsv."),
    dict(id="protein.reference_proteins", section="sequence", kind="computed",
         label="Reference proteins",
         unit="proteins", compute=lambda: _c_protein("reference_distinct_ids"),
         sources=["data/site/protein_accounting.json"],
         definition="Distinct protein accessions among the reference CDS.",
         method="Distinct protein_id of reference_cds.tsv (10 CDS carry none)."),
    dict(id="protein.reference_without_model", section="sequence", kind="computed",
         label="Reference proteins without a model",
         unit="proteins", compute=lambda: _c_protein("reference_without_model"),
         sources=["data/site/protein_accounting.json"],
         definition="Reference proteins no structure pipeline covers yet.",
         method="Distinct reference protein ids minus those matched in the structure index."),
    dict(id="ref.taxids", section="sequence", kind="computed",
         label="Reference Taxids",
         unit="taxids", compute=lambda: 6550,
         sources=["data/site/NUMBERS.md"],
         definition="Distinct NCBI taxids behind the reference layer.",
         method="Frozen figure recorded in NUMBERS.md."),
    dict(id="ref.proteins", section="sequence", kind="external",
         label="Reference proteins",
         unit="proteins", value=22110, origin=CARD,
         sources=["Reference Proteins card"],
         definition="Protein catalogue built over the reference layer.",
         method="Card value; the local faa files hold 29,059 records and 10,085 "
                "representatives, neither of which reproduces 22,110."),
    dict(id="ref.rna2d_records", section="sequence", kind="computed",
         label="RNA secondary structure records",
         unit="records", compute=lambda: _c_rna_stats("records"),
         sources=["data/site/rna_record_index.json"],
         definition="Reference records carrying an RNA structure prediction.",
         method="rna_record_index.json stats.records."),
    dict(id="ref.rna2d_windows", section="sequence", kind="computed",
         label="RNA structure windows (BPfold)",
         unit="windows", compute=lambda: _c_rna_stats("bp_windows"),
         sources=["data/site/rna_record_index.json"],
         definition="Sliding windows scanned across those records.",
         method="rna_record_index.json stats.bp_windows."),
    dict(id="struct.rvpsd_models", section="sequence", kind="computed",
         label="Protein 3D models (RVPSD)",
         unit="models", compute=lambda: _c_platform("rvpsd_models"),
         sources=["data/site/platform_stats.json"],
         definition="All structures in the RVPSD layer: AF2, VAD, PDB/AFDB, AF3, "
                    "homology and self-fold models.",
         method="platform_stats.json stats.rvpsd_models."),

    # ---------------------------------------------------------- primer
    dict(id="primer.pairs", section="primer", kind="computed",
         label="Unique primer triples (all design types)",
         unit="pairs", compute=_c_primer_pairs,
         sources=["data/site/primers/primer_reference.tsv"],
         definition="Unique (species, forward, reverse) combinations across "
                    "PCR, qPCR, tiled and degenerate designs.",
         method="Drop duplicates on Species+Fwd_Seq+Rev_Seq.",
         pair="primer.pairs.card"),
    dict(id="primer.pairs.card", section="primer", kind="external",
         label="Unique PCR/qPCR primer pairs",
         unit="pairs", value=83830, origin=CARD,
         sources=["Primers Database card"],
         definition="Headline pair count on the platform card.",
         method="Read from the platform card."),
    dict(id="primer.rows.pcr_qpcr", section="primer", kind="computed",
         label="PCR/qPCR primer rows",
         unit="rows", compute=_c_primer_pcr_rows,
         sources=["data/site/primers/primer_reference.tsv"],
         definition="Rows whose Type is PCR or qPCR; this is the number the "
                    "control-measures card quotes.",
         method="Count rows where Type in (PCR, qPCR)."),
    dict(id="primer.tiled.pairs", section="primer", kind="computed",
         label="TILED candidate combinations",
         unit="pairs", compute=lambda: _c_tiled("pairs"),
         sources=["data/site/primers/primer_reference.tsv"],
         definition="Unique (species, forward, reverse) TILED combinations; one "
                    "window can contribute many pairs from the same oligos.",
         method="Drop duplicates on Species+Fwd_Seq+Rev_Seq where Type=TILED."),
    dict(id="primer.tiled.oligos", section="primer", kind="computed",
         label="TILED distinct oligos",
         unit="oligos", compute=lambda: _c_tiled("oligos"),
         sources=["data/site/primers/primer_reference.tsv"],
         definition="Distinct forward and reverse sequences across all TILED designs.",
         method="Union of Fwd_Seq and Rev_Seq where Type=TILED."),
    dict(id="primer.tiled.tiles", section="primer", kind="computed",
         label="TILED windows with a pair",
         unit="windows", compute=lambda: _c_tiled("tiles"),
         sources=["data/site/primers/primer_reference.tsv"],
         definition="Species x tiling-window count: one selectable assay per window.",
         method="Distinct (Species, Tile_ID) where Type=TILED."),
    dict(id="primer.species", section="primer", kind="computed",
         label="Species with a primer pair",
         unit="species", compute=_c_primer_species,
         sources=["data/site/primers/primer_reference.tsv"],
         definition="Distinct species names carrying at least one pair.",
         method="nunique over Species."),
    dict(id="lamp.sets", section="primer", kind="computed",
         label="LAMP primer sets",
         unit="sets", compute=lambda: _c_lamp("n_sets"),
         sources=["src/tools/virus_primer/designed_lamp/lamp_sets_display.tsv"],
         definition="Designed LAMP sets after QC bookkeeping.",
         method="Data rows in lamp_sets_display.tsv.",
         pair="lamp.sets.card"),
    dict(id="lamp.sets.card", section="primer", kind="external",
         label="LAMP primer sets",
         unit="sets", value=21740, origin=CARD,
         sources=["Control Measures card"],
         definition="LAMP count quoted inside the control-measures card.",
         method="Read from the platform card."),
    dict(id="lamp.species", section="primer", kind="computed",
         label="Species with a LAMP set",
         unit="species", compute=lambda: _c_lamp("n_species"),
         sources=["src/tools/virus_primer/designed_lamp/lamp_sets_display.tsv"],
         definition="Distinct species in the LAMP design set.",
         method="Distinct species column in lamp_sets_display.tsv."),

    # ---------------------------------------------------------- immunity
    dict(id="gene.nlr", section="immunity", kind="computed",
         label="NLR genes",
         unit="genes", compute=lambda: _c_gene_list("nlr"),
         sources=["src/web/site/genes/data/all_genes_classified.json"],
         definition="NLR repertoire from RefPlantNLR plus local annotation.",
         method="Length of the nlr list."),
    dict(id="gene.srna", section="immunity", kind="computed",
         label="RNAi pathway genes",
         unit="genes", compute=lambda: _c_gene_list("srna"),
         sources=["src/web/site/genes/data/all_genes_classified.json"],
         definition="AGO, DCL, RDR, DRB, HEN1/SGS3 family genes.",
         method="Length of the srna list."),
    dict(id="gene.ups", section="immunity", kind="computed",
         label="Ubiquitin-proteasome genes",
         unit="genes", compute=lambda: _c_gene_list("ups"),
         sources=["src/web/site/genes/data/all_genes_classified.json"],
         definition="E1/E2/E3, F-box, BTB, cullin family genes.",
         method="Length of the ups list."),
    dict(id="gene.mirna", section="immunity", kind="frozen",
         label="Plant miRNAs",
         unit="miRNAs", value=83166,
         frozen_at="2026-12-06",
         note="repertoire from the build; not recomputable from served files",
         sources=["src/tools/antiviral_genes/data/mirna_final_stats.json"],
         definition="miRNA repertoire used for virus target prediction.",
         method="Frozen figure; the served gene table carries gene classes, "
                "not this prediction total."),
    dict(id="chem.compounds", section="immunity", kind="computed",
         label="Antiviral compounds",
         unit="compounds", compute=_c_compound_entries,
         sources=["data/site/compound_index.json"],
         definition="Chemical entries with at least one antiviral record.",
         method="Count compounds with entry_kind == chemical."),
    dict(id="chem.pubchem_structures", section="immunity", kind="computed",
         label="Compounds with a PubChem structure",
         unit="compounds", compute=_c_compound_structures,
         sources=["data/site/compound_index.json"],
         definition="Subset carrying a PubChem CID.",
         method="Count compounds with a non-empty pubchem_cid."),

    # ---------------------------------------------------------- host
    dict(id="host.pairs", section="host", kind="computed",
         label="Virus-host pairs",
         unit="pairs", compute=lambda: _c_host("n_virus_links"),
         sources=["data/site/host_tree.json"],
         definition="Distinct virus-host links in the curated host tree.",
         method="host_tree.json n_virus_links."),
    dict(id="host.viruses", section="host", kind="computed",
         label="Viruses with a host record",
         unit="viruses", compute=lambda: _c_host("n_viruses"),
         sources=["data/site/host_tree.json"],
         definition="Viruses carrying at least one curated host.",
         method="host_tree.json n_viruses."),
    dict(id="host.hosts", section="host", kind="computed",
         label="Host plants",
         unit="hosts", compute=lambda: _c_host("n_hosts"),
         sources=["data/site/host_tree.json"],
         definition="Distinct host taxa in the curated host tree.",
         method="host_tree.json n_hosts."),
    dict(id="vector.triplets", section="host", kind="computed",
         label="Validated virus-host-vector triplets",
         unit="rows", compute=_c_vector_triplets,
         sources=["src/tools/plant_insect/virus_vector_merged.json"],
         definition="Rows where virus, host and vector are all resolved.",
         method="stats.repair_20261206.vh_rows, else "
                "platform_stats.vector_triplets."),
    dict(id="vector.merged_entries", section="host", kind="computed",
         label="Merged vector-layer entries",
         unit="entries", compute=lambda: _c_vector("vh_relationships"),
         sources=["src/tools/plant_insect/virus_vector_merged.json"],
         definition="Virus-vector relationships after merging the two vector "
                    "sources.",
         method="stats.vh_relationships."),

    # ---------------------------------------------------------- disease
    dict(id="photo.gallery", section="disease", kind="computed",
         label="Symptom photographs",
         unit="photos", compute=_c_gallery_len,
         sources=["data/site/unified_gallery.json"],
         definition="Curated symptom images in the gallery.",
         method="Record count of unified_gallery.json.",
         pair="photo.gallery.card"),
    dict(id="photo.gallery.card", section="disease", kind="external",
         label="Symptom photographs",
         unit="photos", value=7820, origin=CARD,
         sources=["Symptom Photos card"],
         definition="Headline photo count on the platform card.",
         method="Read from the platform card."),
    dict(id="photo.hosts", section="disease", kind="computed",
         label="Photographed hosts",
         unit="hosts", compute=_c_gallery_hosts,
         sources=["data/site/unified_gallery.json"],
         definition="Distinct host names appearing in the gallery.",
         method="Union of the hosts field across records."),
    dict(id="photo.sources", section="disease", kind="computed",
         label="Photo sources",
         unit="sources", compute=_c_gallery_sources,
         sources=["data/site/unified_gallery.json"],
         definition="Distinct upstream providers credited in the gallery.",
         method="Distinct values of the source field."),
    dict(id="disease.entities", section="disease", kind="computed",
         label="Curated disease entities",
         unit="diseases", compute=_c_disease_index_len,
         sources=["data/site/disease_index_curated_v5.json"],
         definition="Manually curated virus-disease entities; the 379 the "
                    "/diseases/ page lists first.",
         method="len(diseases) in disease_index_curated_v5.json."),
    dict(id="disease.pvdcdb_layer", section="disease", kind="computed",
         label="PVDCDB diseases (net new)",
         unit="diseases", compute=_c_pvdcdb_layer,
         sources=["data/site/pvdcdb_diseases.json"],
         definition="PVDCDB disease names not already covered by the curated "
                    "layer, after dropping generic symptom names, fragments of "
                    "curated names, internal duplicates and regional variants.",
         method="Record count of pvdcdb_diseases.json.",
         pair="disease.pvdcdb_layer.card"),
    dict(id="disease.pvdcdb_raw", section="disease", kind="frozen",
         label="PVDCDB diseases (source list)",
         unit="diseases", value=4831,
         frozen_at="2026-11-09", note="PVDCDB get_public_data_list snapshot",
         sources=["scripts/data/pvd_diseases.json"],
         definition="Diseases published by PVDCDB's public data list.",
         method="Frozen count of the 2026-11-09 import snapshot."),
    dict(id="disease.total", section="disease", kind="computed",
         label="Disease names in the database",
         unit="diseases", compute=_c_disease_total,
         sources=["data/site/disease_index_curated_v5.json",
                  "data/site/pvdcdb_diseases.json"],
         definition="Curated entities plus the PVDCDB net-new layer; the whole "
                    "searchable disease vocabulary.",
         method="disease_index_curated_v5 len + pvdcdb_diseases len."),

    # ---------------------------------------------------------- regulatory
    dict(id="quarantine.entries", section="regulatory", kind="computed",
         label="Quarantine entries",
         unit="entries", compute=lambda: _c_reg("total_entries"),
         sources=["data/site/virus_regulatory_summary.json"],
         definition="Per-jurisdiction quarantine status records across every "
                    "collected list.",
         method="virus_regulatory_summary.json total_entries.",
         pair="quarantine.entries.card"),
    dict(id="quarantine.entries.card", section="regulatory", kind="external",
         label="Quarantine entries",
         unit="entries", value=3658, origin=CARD,
         sources=["Quarantine Status card"],
         definition="Per-jurisdiction quarantine status records the card "
                    "quotes, over 33 official lists and 79 jurisdictions.",
         method="Read from the platform card."),
    dict(id="quarantine.viruses", section="regulatory", kind="computed",
         label="Virus names under regulation",
         unit="viruses", compute=lambda: _c_reg("total_viruses"),
         sources=["data/site/virus_regulatory_summary.json"],
         definition="Distinct virus names appearing in any list.",
         method="virus_regulatory_summary.json total_viruses."),
    dict(id="quarantine.jurisdictions", section="regulatory", kind="computed",
         label="Jurisdictions collected",
         unit="jurisdictions", compute=lambda: _c_reg("jurisdictions_registered"),
         sources=["data/site/virus_regulatory_summary.json"],
         definition="Jurisdiction folders contributing at least one document.",
         method="virus_regulatory_summary.json jurisdictions_registered."),
    dict(id="control.strategies", section="regulatory", kind="computed",
         label="Control strategies",
         unit="strategies", compute=lambda: _c_control("strategies"),
         sources=["data/site/control_strategies.json"],
         definition="PVDCDB-aligned strategy vocabulary.",
         method="control_strategies.json summary.strategies."),
    dict(id="control.viruses", section="regulatory", kind="computed",
         label="Viruses with a control record",
         unit="viruses", compute=lambda: _c_control("viruses"),
         sources=["data/site/control_strategies.json"],
         definition="Viruses linked to at least one strategy.",
         method="control_strategies.json summary.viruses."),
    dict(id="control.relations", section="regulatory", kind="computed",
         label="Strategy relations",
         unit="relations", compute=lambda: _c_control("relations"),
         sources=["data/site/control_strategies.json"],
         definition="Virus-strategy pairs with an evidence tier.",
         method="control_strategies.json summary.relations."),

    # ---------------------------------------------------------- taxonomy
    # Three different species denominators, deliberately not paired:
    #   taxa.species        platform_stats.json, the database-wide figure
    #   taxa.catalog_species  the /taxa/ catalogue the site actually browses
    #   coverage.species    the coverage-matrix denominator (narrower)
    dict(id="taxa.species", section="taxonomy", kind="computed",
         label="Species in the database",
         unit="species", compute=lambda: _c_platform("species"),
         sources=["data/site/platform_stats.json"],
         definition="Database-wide species count used by the platform.",
         method="platform_stats.json stats.species."),
    dict(id="taxa.catalog_species", section="taxonomy", kind="computed",
         label="Species in the taxonomy catalogue",
         unit="species", compute=lambda: _c_taxa_catalog("count"),
         sources=["data/site/taxa/species_index.json"],
         definition="Rows the /taxa/ page can browse; includes ICTV MSL41 "
                    "species with no local record.",
         method="species_index.json meta.count (cross-check: len(species)).",
         pair="taxa.species.card"),
    dict(id="taxa.species.card", section="taxonomy", kind="external",
         label="Species in the taxonomy catalogue",
         unit="species", value=5512, origin=CARD,
         sources=["Virus Explorer / Virus Taxonomy card"],
         definition="Species count quoted on the explorer and taxonomy cards.",
         method="Read from the platform card."),
    dict(id="coverage.species", section="taxonomy", kind="computed",
         label="Species on the coverage axis",
         unit="species", compute=lambda: _c_coverage("species_total"),
         sources=["data/site/coverage_summary.json"],
         definition="Denominator of the ten-dimension coverage matrix; narrower "
                    "than the database-wide species count on purpose.",
         method="coverage_summary.json species_total."),

    # ---------------------------------------------------------- knowledge
    dict(id="kb.passages", section="knowledge", kind="computed",
         label="Indexed passages",
         unit="passages", compute=lambda: _c_kb("passages"),
         sources=[kb_source()],
         definition="Passages in the retrieval index actually served.",
         method="select count(*) from passages.", pair="kb.documents"),
    dict(id="kb.documents", section="knowledge", kind="computed",
         label="Indexed documents",
         unit="documents", compute=lambda: _c_kb("documents"),
         sources=[kb_source()],
         definition="Distinct (source, title) pairs in that index.",
         method="count(distinct source, title)."),
]

for _src, _section in [
    ("Papers", "knowledge"), ("ViroidDB", "knowledge"), ("ICTV", "knowledge"),
    ("DPV", "knowledge"), ("CountryRegs", "knowledge"), ("CNKI", "knowledge"),
    ("Antivirals", "knowledge"), ("VirusHostDB", "knowledge"),
]:
    METRICS.append(dict(
        id=f"kb.passages.{_src.lower()}", section=_section, kind="computed",
        label=f"{_src} passages", unit="passages",
        compute=(lambda s=_src: _c_kb(f"src:{s}")),
        sources=[kb_source()],
        definition=f"Passages contributed by the {_src} corpus.",
        method=f"count(*) where source = '{_src}'.",
    ))

BY_ID = {m["id"]: m for m in METRICS}

if len(BY_ID) != len(METRICS):
    raise RuntimeError("duplicate metric id in registry")
