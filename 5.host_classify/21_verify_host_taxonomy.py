"""Verify every host taxid on the shared genera against current NCBI taxonomy."""
import concurrent.futures
import json
from pathlib import Path
import time
import requests
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"
CACHE = OUT / "taxonomy_evidence"
CACHE.mkdir(exist_ok=True)
data = json.loads((OUT / "full_accession_audit.json").read_text(encoding="utf-8"))
ids = sorted({r["host_taxid"] for r in data["records"] if str(r["host_taxid"]).isdigit()}, key=int)
queries = [",".join(ids[i:i + 50]) for i in range(0, len(ids), 50)]
queries += ["Perilla", "Nemesia", "Stokesia", "Sagittaria", "Dahlia", "Iris", "Colocasia",
            "Phomopsis longicolla", "Ustilago maydis", "Rhizoctonia cerealis",
            "Erysiphe cichoracearum", "Xanthophyllomyces dendrorhous", "Cucurbitaria piceae",
            "Phoma matteucciicola", "Conidiobolus heterosporus", "Emericella nidulans",
            "Peragallia caboverdensis", "Ceratocystis resinifera", "Paspalum notatum", "Trifolium sp."]


def fetch(item):
    i, query = item
    path = CACHE / f"query_{i:03d}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    for attempt in range(3):
        try:
            r = requests.get("https://api.ncbi.nlm.nih.gov/datasets/v2/taxonomy/taxon/" +
                requests.utils.quote(query, safe=",") + "/dataset_report",
                params={"page_size": 1000}, timeout=40)
            r.raise_for_status()
            j = r.json()
            # Reject pagination rather than silently dropping hosts.
            if j.get("next_page_token"):
                raise ValueError("Unexpected pagination")
            j["audit_query"] = query
            path.write_text(json.dumps(j, ensure_ascii=False, indent=2), encoding="utf-8")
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
            taxa[str(t.get("tax_id"))] = t
            for query in report.get("query", []):
                if str(query).isdigit():
                    taxa[str(query)] = t


def category(t):
    lineage = set(t.get("parents", [])) | {t.get("tax_id")}
    for taxid, label in [(33090, "Plant"), (4751, "Fungi"), (40674, "Mammalia"),
                          (50557, "Insecta"), (6854, "Arachnida"), (8782, "Aves"),
                          (4762, "Oomycetes"), (2, "Bacteria"), (2157, "Archaea")]:
        if taxid in lineage:
            return label
    return "Other/Protist"


rows = []
for r in data["records"]:
    t = taxa.get(str(r["host_taxid"]), {})
    cat = category(t) if t else "Unresolved"
    expected = r["category"]
    consistent = cat == expected or (expected == "Protist" and cat == "Other/Protist")
    rows.append(dict(source_file=r["source_file"], genus=r["genus"], category=expected,
        host_name=r["host_name"], host_taxid=r["host_taxid"], records=r["records"],
        current_name=t.get("current_scientific_name", {}).get("name", ""),
        current_ncbi_category=cat, filename_matches_current_taxonomy=consistent))
frame = pd.DataFrame(rows)
frame.to_csv(OUT / "host_taxid_validation_all_contexts.tsv", sep="\t", index=False)
(OUT / "current_host_taxonomy.json").write_text(json.dumps(taxa, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(dict(queried_taxids=len(ids), resolved_original_taxids=len(set(ids) & set(taxa)),
    contexts=len(frame), category_mismatch_contexts=int((~frame.filename_matches_current_taxonomy).sum())),
    ensure_ascii=False, indent=2))
print(frame[~frame.filename_matches_current_taxonomy].head(15).to_string(index=False))
