"""Compare all source host qualifiers with their assigned host categories."""
from collections import defaultdict
import json
from pathlib import Path
import re
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"
raw = json.loads((OUT / "full_accession_audit.json").read_text(encoding="utf-8"))
evidence = json.loads((OUT / "all_accession_source_evidence.json").read_text(encoding="utf-8"))
taxa = json.loads((OUT / "current_host_taxonomy.json").read_text(encoding="utf-8"))


def category(t):
    parents = set(t.get("parents", [])) | {t.get("tax_id")}
    for taxid, label in [(33090, "Plant"), (4751, "Fungi"), (40674, "Mammalia"),
                          (50557, "Insecta"), (6854, "Arachnida"), (8782, "Aves"),
                          (4762, "Oomycetes")]:
        if taxid in parents:
            return label
    if 33208 in parents:
        return "Animal_other"
    return "Other/Protist"


names = defaultdict(set)
genera = defaultdict(set)
for t in taxa.values():
    cat = category(t)
    name = t.get("current_scientific_name", {}).get("name", "")
    if name:
        names[name.lower()].add(cat)
    genus = t.get("classification", {}).get("genus", {}).get("name", "")
    if genus:
        genera[genus.lower()].add(cat)
    basionym = t.get("current_scientific_name", {}).get("basionym", {}).get("name", "")
    if basionym:
        names[basionym.lower()].add(cat)
        genera[basionym.split()[0].lower()].add(cat)
for r in raw["records"]:
    t = taxa.get(str(r["host_taxid"]))
    if t:
        names[r["host_name"].lower()].add(category(t))
resolution_path = OUT / "source_host_name_resolutions.json"
if resolution_path.exists():
    resolutions = json.loads(resolution_path.read_text(encoding="utf-8"))
    for name, answers in resolutions.items():
        for taxon in answers:
            names[name.lower()].add(category(taxon))
common = {
    "honey bee": "Insecta", "honeybee": "Insecta", "honey bees": "Insecta",
    "whitefly": "Insecta", "whiteflies": "Insecta", "thrips": "Insecta", "insect": "Insecta",
    "brown planthopper": "Insecta", "aphid": "Insecta", "sticktight flea": "Insecta",
    "fungus": "Fungi", "putative fungus": "Fungi", "yeast": "Fungi",
    "rice": "Plant", "maize": "Plant", "corn": "Plant", "wheat": "Plant", "grapevine": "Plant",
    "tomato": "Plant", "alfalfa": "Plant", "black raspberry": "Plant", "blackberry": "Plant",
    "white clover": "Plant", "red clover": "Plant", "legume": "Plant", "papaya": "Plant",
    "chilli": "Plant", "groundnut": "Plant", "plant leaves": "Plant",
}
common.update({name: "Plant" for name in [
    "melon", "squash", "pumpkin", "mungbean", "pepper", "johnsongrass", "lettuce", "blackgram",
    "urdbean", "lily", "ridge gourd", "chinese narcissus", "bean", "polebean", "sweetpotato",
    "sweet potato", "eggplant", "banana", "bamboo", "shallot", "sugarcane", "cassava", "potato",
    "apricot", "plum", "tobacco", "watermelon", "soybean", "cotton", "cucumber", "peach",
    "zucchini", "okra", "cowpea", "peanut", "radish", "garlic", "onion", "chickpea"]})


def infer(terms):
    result = set()
    for term in terms:
        clean = term.lower().replace("_", " ").strip()
        if clean in names:
            result |= names[clean]
            continue
        first = re.split(r"[\s;:/()]+", clean)[0]
        if first in genera:
            result |= genera[first]
            continue
        for name, cat in common.items():
            if re.search(r"\b" + re.escape(name) + r"\b", clean):
                result.add(cat)
    return result


rows = []
plant_flags = []
for i, r in enumerate(raw["records"]):
    if r["cross_species"]:
        continue
    for accession in r["all_accessions"]:
        e = evidence["records"].get(accession)
        if not e:
            status, cats, hosts, isolation = "unretrieved", set(), [], []
        else:
            hosts = [v for f in e["source_features"] for v in f.get("host", [])]
            isolation = [v for f in e["source_features"] for v in f.get("isolation_source", [])]
            cats = infer(hosts)
            if not hosts:
                cats = infer(isolation)
            expected = "Other/Protist" if r["category"] == "Protist" else "Mammalia" if r["category"] == "Human" else r["category"]
            status = ("no_explicit_host_or_isolation_source" if not hosts and not isolation else
                      "unresolved_source_name" if not cats else
                      "ambiguous_source_name" if len(cats) > 1 else
                      "category_compatible" if expected in cats else "category_conflict")
        item = dict(context_id=i, accession=accession, genus=r["genus"], virus_species=r["virus_species"],
            category=r["category"], assigned_host=r["host_name"], source_host=";".join(hosts),
            isolation_source=";".join(isolation), source_categories=";".join(sorted(cats)), status=status)
        rows.append(item)
        if r["category"] == "Plant" and status in {"category_conflict", "unretrieved"}:
            plant_flags.append(item)
frame = pd.DataFrame(rows)
frame.to_csv(OUT / "all_source_association_checks.tsv.gz", sep="\t", index=False,
             compression={"method": "gzip", "mtime": 0})
pd.DataFrame(plant_flags, columns=frame.columns).to_csv(OUT / "plant_side_source_conflicts.tsv", sep="\t", index=False)
frame[frame.status.isin(["category_conflict", "ambiguous_source_name"])].to_csv(
    OUT / "all_source_conflicts_and_ambiguities.tsv", sep="\t", index=False)
summary = dict(unique_accessions_requested=evidence["requested"], unique_accessions_retrieved=evidence["retrieved"],
               association_rows=len(frame), status_counts=frame.status.value_counts().to_dict(),
               plant_conflict_rows=len(plant_flags))
(OUT / "all_source_validation_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2))
print(frame[frame.status.eq("category_conflict")].groupby(["genus", "category"]).size().to_string())
