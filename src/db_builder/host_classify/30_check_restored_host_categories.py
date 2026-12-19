"""Resolve source-host categories on restored records; quarantine conflicts."""
import concurrent.futures
import contextlib
import io
import json
from pathlib import Path
import re
import runpy
import time
import requests
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"
frame = pd.read_csv(OUT / "restored_context_source_checks.tsv", sep="\t", keep_default_na=False)
cache = OUT / "restored_host_taxonomy_evidence"
cache.mkdir(exist_ok=True)


def query_name(host):
    clean = re.sub(r"\s*\([^)]*\)", "", host).strip().replace("_", " ")
    match = re.match(r"^([A-Z][a-z]+ [a-z][a-z-]+)\b", clean)
    return match.group(1) if match else clean


queries = sorted({query_name(h) for h in frame.source_host if h and
                  len(query_name(h)) < 85 and not any(c in h for c in [",", ";", "/"])})
batches = [queries[i:i + 25] for i in range(0, len(queries), 25)]


def fetch(item):
    index, batch = item
    query = ",".join(batch)
    path = cache / f"batch_{index:03d}.json"
    if path.exists():
        j = json.loads(path.read_text(encoding="utf-8"))
        assert j["audit_query"] == query
        return j
    for attempt in range(3):
        try:
            r = requests.get("https://api.ncbi.nlm.nih.gov/datasets/v2/taxonomy/taxon/" +
                requests.utils.quote(query, safe=",") + "/dataset_report",
                params=dict(page_size=1000), timeout=40)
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


with contextlib.redirect_stdout(io.StringIO()):
    validation = runpy.run_path(str(HERE / "24_validate_all_source_associations.py"))
infer = validation["infer"]
category = validation["category"]
answers = {}
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    for j in pool.map(fetch, enumerate(batches)):
        for report in j.get("reports", []):
            t = report.get("taxonomy", {})
            if t.get("tax_id"):
                for q in report.get("query", []):
                    answers.setdefault(q, []).append(t)
actions = []
for r in frame.itertuples():
    hosts = [h for h in r.source_host.split(";") if h]
    cats = set()
    for h in hosts:
        primary = answers.get(query_name(h), [])
        cats |= {category(t) for t in primary} if primary else infer([h])
    if not hosts:
        cats = infer([r.isolation_source])
    expected = "Other/Protist" if r.category == "Protist" else "Mammalia" if r.category == "Human" else r.category
    action, reason = "retain", "source category compatible" if expected in cats else "source category not independently resolved"
    if cats and expected not in cats:
        action, reason = "quarantine", "GenBank source category contradicts assigned category"
    text = (r.description + " " + r.isolation_source).lower()
    if any(word in text for word in ["fecal", "faecal", "feces", "faeces", "cloacal swab"]):
        action, reason = "quarantine", "fecal/cloacal source does not establish biological host infection"
    actions.append(dict(full_context_id=r.full_context_id, accession=r.accession,
        current_genus=r.current_genus, category=r.category, assigned_host=r.assigned_host,
        source_host=r.source_host, isolation_source=r.isolation_source,
        source_categories=";".join(sorted(cats)), action=action, reason=reason))
result = pd.DataFrame(actions)
result.to_csv(OUT / "restored_source_decisions.tsv", sep="\t", index=False)
result[result.action.eq("quarantine")].to_csv(OUT / "restored_quarantined_source_records.tsv", sep="\t", index=False)
print(result.action.value_counts().to_string())
print(result[result.action.eq("quarantine")].to_string(index=False, max_colwidth=80))
