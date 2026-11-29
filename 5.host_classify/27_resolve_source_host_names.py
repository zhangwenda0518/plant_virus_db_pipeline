"""Resolve common host names and legacy botanical synonyms through NCBI."""
import concurrent.futures
import json
from pathlib import Path
import time
import requests
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"
CACHE = OUT / "source_name_taxonomy_evidence"
CACHE.mkdir(exist_ok=True)
frame = pd.read_csv(OUT / "all_source_association_checks.tsv.gz", sep="\t", keep_default_na=False)
unknown = frame.loc[frame.status.eq("unresolved_source_name"), "source_host"]
queries = sorted({name.replace("_", " ").strip() for name in unknown if name and
    len(name) < 90 and not any(x in name for x in [",", ";", "/", "\n"])})
batches = [queries[i:i + 25] for i in range(0, len(queries), 25)]


def fetch(item):
    index, batch = item
    query = ",".join(batch)
    path = CACHE / f"batch_{index:03d}.json"
    if path.exists():
        j = json.loads(path.read_text(encoding="utf-8"))
        assert j["audit_query"] == query
        return j
    for attempt in range(3):
        try:
            r = requests.get("https://api.ncbi.nlm.nih.gov/datasets/v2/taxonomy/taxon/" +
                requests.utils.quote(query, safe=",") + "/dataset_report",
                params=dict(page_size=1000), timeout=45)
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


answers = {}
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    for j in pool.map(fetch, enumerate(batches)):
        for report in j.get("reports", []):
            taxon = report.get("taxonomy", {})
            if not taxon.get("tax_id"):
                continue
            for name in report.get("query", []):
                answers.setdefault(name.lower(), []).append(taxon)
(OUT / "source_host_name_resolutions.json").write_text(json.dumps(answers, ensure_ascii=False), encoding="utf-8")
print(json.dumps(dict(queried_names=len(queries), resolved_names=len(answers)), indent=2))
