"""Independently verify all viral taxids at genus/species ranks with NCBI."""
import concurrent.futures
import gzip
import json
from pathlib import Path
import time
import requests
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"
CACHE = OUT / "virus_taxonomy_evidence"
CACHE.mkdir(exist_ok=True)
raw = json.loads((OUT / "full_accession_audit.json").read_text(encoding="utf-8"))
extra = json.loads((OUT / "additional_plant_taxonomy_cases.json").read_text(encoding="utf-8"))
contexts = raw["records"] + extra["records"]
full_snapshot = OUT / "full42_record_snapshot.json.gz"
if full_snapshot.exists():
    with gzip.open(full_snapshot, "rt", encoding="utf-8") as stream:
        contexts = json.load(stream)["records"]
    CACHE = OUT / "full42_virus_taxonomy_evidence"
    CACHE.mkdir(exist_ok=True)
ids = sorted({r["virus_taxid"] for r in contexts if str(r["virus_taxid"]).isdigit()}, key=int)
queries = [",".join(ids[i:i + 50]) for i in range(0, len(ids), 50)]


def fetch(item):
    i, query = item
    path = CACHE / f"batch_{i:03d}.json"
    if path.exists():
        cached = json.loads(path.read_text(encoding="utf-8"))
        assert cached["audit_query"] == query
        return cached
    for attempt in range(3):
        try:
            r = requests.get("https://api.ncbi.nlm.nih.gov/datasets/v2/taxonomy/taxon/" + query +
                "/dataset_report", params=dict(page_size=1000), timeout=40)
            r.raise_for_status()
            j = r.json()
            assert not j.get("next_page_token")
            j["audit_query"] = query
            path.write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
            return j
        except Exception:
            if attempt == 2:
                raise
            time.sleep(1)


taxa = {}
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    for j in pool.map(fetch, enumerate(queries)):
        for report in j.get("reports", []):
            t = report.get("taxonomy", {})
            if not t.get("tax_id"):
                continue
            taxa[str(t["tax_id"])] = t
            for q in report.get("query", []):
                if str(q).isdigit():
                    taxa[str(q)] = t
(OUT / "current_virus_taxonomy.json").write_text(json.dumps(taxa, ensure_ascii=False), encoding="utf-8")
rows = []
for r in contexts:
    t = taxa.get(r["virus_taxid"], {})
    classification = t.get("classification", {})
    genus = classification.get("genus", {}).get("name", "")
    species = classification.get("species", {}).get("name", "")
    rows.append(dict(virus_taxid=r["virus_taxid"], source_genus=r["genus"],
        source_species=r["virus_species"], current_ncbi_genus=genus,
        current_ncbi_species=species, current_ncbi_family=classification.get("family", {}).get("name", ""),
        source_category=r["category"], records=r["records"],
        status="genus_unresolved" if not genus else "genus_matches" if genus == r["genus"] else "genus_differs"))
frame = pd.DataFrame(rows)
frame.to_csv(OUT / "ncbi_virus_genus_validation_all_contexts.tsv", sep="\t", index=False)
print(json.dumps(dict(queried_taxids=len(ids), resolved_original_taxids=len(set(ids) & set(taxa)),
    contexts=len(frame), status_counts=frame.status.value_counts().to_dict()), indent=2), flush=True)
print(frame.groupby("status").records.sum().to_string())
