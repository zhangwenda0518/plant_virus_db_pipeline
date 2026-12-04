"""Inspect every non-plant accession and flag source-host inconsistencies."""
import json
import re
from pathlib import Path
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"
data = json.loads((OUT / "full_accession_audit.json").read_text(encoding="utf-8"))
evidence = json.loads((OUT / "genbank_source_evidence.json").read_text(encoding="utf-8"))
plant_names = {r["host_name"].lower() for r in data["records"] if r["category"] == "Plant"}
plant_genera = {n.split()[0] for n in plant_names}
plant_common = {"rice", "maize", "corn", "wheat", "grapevine", "tomato", "barley", "sorghum",
                "papaya", "apple", "potato", "cotton", "tobacco", "garlic", "onion", "soybean",
                "strawberry", "cucumber", "watermelon", "chilli", "chili", "citrus", "pepper"}
homonyms = {"Perilla", "Nemesia", "Stokesia", "Sagittaria", "Dahlia", "Iris", "Colocasia"}
rows = []
for i, context in enumerate(data["records"]):
    if context["category"] == "Plant" or context["cross_species"]:
        continue
    for accession in context["all_accessions"]:
        e = evidence["records"].get(accession)
        base = {k: context[k] for k in ["source_file", "category", "genus", "virus_species",
                                        "virus_taxid", "host_name", "host_taxid"]}
        base.update(context_id=i, accession=accession)
        if e is None:
            rows.append(dict(**base, status="unretrieved", source_host="", isolation_source="", titles=""))
            continue
        hosts = [h for source in e["source_features"] for h in source.get("host", [])]
        isolation = [h for source in e["source_features"] for h in source.get("isolation_source", [])]
        titles = [x["title"] for x in e["references"]]
        lower = [h.lower() for h in hosts]
        genus = context["host_name"].split()[0].lower()
        match = any(re.search(r"\b" + re.escape(genus) + r"\b", h) for h in lower)
        looks_plant = any(h in plant_names or h.split()[0] in plant_genera or
                          h in plant_common for h in lower if h)
        text = " ".join(isolation + [e["description"]]).lower()
        status = "host_name_matches_source" if match else ("source_host_differs" if hosts else "source_host_absent")
        if looks_plant and context["category"] not in {"Plant"}:
            status = "plant_host_in_nonplant_table"
        if context["host_name"] in homonyms:
            status = "confirmed_plant_homonym"
        if any(x in text for x in ["fecal", "faecal", "feces", "faeces"]):
            status = "fecal_detection_only"
        if context["genus"] == "Laulavirus" and context["category"] == "Oomycetes":
            status = "mixed_plant_oomycete_sample"
        rows.append(dict(**base, status=status, source_host=";".join(hosts),
                         isolation_source=";".join(isolation), titles=";".join(titles)))
frame = pd.DataFrame(rows)
frame.to_csv(OUT / "all_nonplant_accession_checks.tsv", sep="\t", index=False)
print(frame.status.value_counts().to_string())
flag = frame[~frame.status.eq("host_name_matches_source")]
flag.to_csv(OUT / "source_flags_for_review.tsv", sep="\t", index=False)
print(flag[["genus", "category", "host_name", "source_host", "isolation_source", "status"]]
      .drop_duplicates().to_string(index=False, max_colwidth=105))
