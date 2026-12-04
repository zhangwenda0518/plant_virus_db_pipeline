"""Reconcile all 42-family source records, including previously unclassified genera."""
from collections import defaultdict
import gzip
import json
from pathlib import Path
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"
with gzip.open(OUT / "full42_record_snapshot.json.gz", "rt", encoding="utf-8") as stream:
    raw = json.load(stream)
taxa = json.loads((OUT / "current_virus_taxonomy.json").read_text(encoding="utf-8"))
original_shared = set(json.loads((OUT / "full_accession_audit.json").read_text(encoding="utf-8"))["targets"])
inventory = pd.read_csv(OUT / "complete_42_family_genus_inventory.tsv", sep="\t")
families = set(inventory.family)
msl = pd.read_excel(HERE / "network_audit_20261108/ICTV_Master_Species_List_2025_MSL41.v1.xlsx", sheet_name="MSL")
species_genus = dict(msl[["Species", "Genus"]].dropna().itertuples(index=False, name=None))
genus_family = dict(msl[["Genus", "Family"]].dropna().drop_duplicates().itertuples(index=False, name=None))
rows, restored, grouped = [], [], {}
quarantine = set()
decisions_path = OUT / "restored_source_decisions.tsv"
if decisions_path.exists():
    source_decisions = pd.read_csv(decisions_path, sep="\t")
    quarantine = {(int(r.full_context_id), r.accession) for r in source_decisions.itertuples() if r.action == "quarantine"}
source_excluded = 0
for i, r in enumerate(raw["records"]):
    t = taxa.get(r["virus_taxid"], {})
    c = t.get("classification", {})
    ncbi_genus = c.get("genus", {}).get("name", "")
    ncbi_species = c.get("species", {}).get("name", "")
    genus = species_genus.get(r["virus_species"]) or species_genus.get(ncbi_species) or ncbi_genus
    family = genus_family.get(genus, "")
    status = ("retained_current_genus" if genus == r["genus"] and family in families else
              "updated_to_current_genus" if family in families else
              "outside_current_42_family_scope" if family else "genus_unresolved")
    rows.append(dict(full_context_id=i, source_file=r["source_file"], source_genus=r["genus"],
        source_family=r["raw_family"], virus_taxid=r["virus_taxid"], source_species=r["virus_species"],
        current_genus=genus, current_family=family, current_species=ncbi_species,
        category=r["category"], records=r["records"], status=status))
    if family not in families or r["genus"] in original_shared:
        continue
    if genus != r["genus"]:
        restored.append(dict(**r, canonical_genus=genus, canonical_family=family, full_context_id=i))
    excluded = sum((i, accession) in quarantine for accession in r["all_accessions"])
    source_excluded += excluded
    count = r["records"] - excluded
    if not count:
        continue
    lineage = (r["host_lineages"][0].split(";") + [""] * 8) if r["host_lineages"] else [""] * 8
    hf = lineage[5] or "Unclassified host family"
    hg = lineage[6] or "Unclassified host genus"
    key = family, genus, r["category"], hf, hg
    entry = grouped.setdefault(key, dict(records=0, pairs=set(), viruses=set(), hosts=set()))
    entry["records"] += count
    entry["pairs"].add((r["virus_taxid"], r["host_taxid"]))
    entry["viruses"].add(r["virus_taxid"])
    entry["hosts"].add(r["host_taxid"])
pd.DataFrame(rows).to_csv(OUT / "full42_taxonomy_decisions.tsv", sep="\t", index=False)
output = []
for (family, genus, category, hf, hg), counts in sorted(grouped.items()):
    output.append(dict(family=family, genus=genus, category=category, host_family=hf, host_genus=hg,
        records=counts["records"], pairs=len(counts["pairs"]), viruses=len(counts["viruses"]), hosts=len(counts["hosts"])))
pd.DataFrame(output).to_csv(OUT / "nonshared_canonical_aggregated_associations.tsv", sep="\t", index=False)
(OUT / "newly_restored_taxonomy_contexts.json").write_text(json.dumps(restored, ensure_ascii=False), encoding="utf-8")
frame = pd.DataFrame(rows)
summary = dict(source_contexts=len(frame), source_records=int(frame.records.sum()),
    original_virus_taxids=frame.virus_taxid.nunique(), status_contexts=frame.status.value_counts().to_dict(),
    status_records=frame.groupby("status").records.sum().to_dict(),
    new_nonshared_restored_contexts=len(restored), restored_source_records=sum(r["records"] for r in restored),
    restored_records_quarantined_by_source=source_excluded)
(OUT / "full42_taxonomy_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2))
print(frame[frame.status.eq("updated_to_current_genus")].groupby(
    ["source_genus", "current_genus", "category"]).records.sum().to_string())
