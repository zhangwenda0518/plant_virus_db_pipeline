"""Check primary source records for every newly restored or moved genus context."""
import concurrent.futures
import gzip
import io
import json
from pathlib import Path
import time
import requests
import pandas as pd
from Bio import SeqIO

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"
raw = json.loads((OUT / "newly_restored_taxonomy_contexts.json").read_text(encoding="utf-8"))
evidence = json.loads((OUT / "all_accession_source_evidence.json").read_text(encoding="utf-8"))["records"]
ids = sorted({a for r in raw for a in r["all_accessions"]})
missing = [a for a in ids if a not in evidence]
cache = OUT / "restored_source_batches"
cache.mkdir(exist_ok=True)


def fetch(item):
    i, batch = item
    path = cache / f"batch_{i:03d}.gb.gz"
    for attempt in range(3):
        try:
            if path.exists():
                with gzip.open(path, "rt", encoding="utf-8") as f:
                    text = f.read()
            else:
                r = requests.get("https://www.ncbi.nlm.nih.gov/sviewer/viewer.fcgi",
                    params=dict(id=",".join(batch), db="nuccore", report="genbank", retmode="text",
                                seq_start=1, seq_stop=1), timeout=55)
                r.raise_for_status()
                text = r.text
            records = list(SeqIO.parse(io.StringIO(text), "genbank"))
            assert {r.id for r in records} == set(batch), "Unexpected or incomplete accession response"
            if not path.exists():
                with gzip.open(path, "wt", encoding="utf-8") as f:
                    f.write(text)
            return records
        except Exception:
            if attempt == 2:
                raise
            time.sleep(1)


batches = [missing[i:i + 100] for i in range(0, len(missing), 100)]
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    for count, records in enumerate(pool.map(fetch, enumerate(batches)), 1):
        for r in records:
            evidence[r.id] = dict(accession=r.id, description=r.description,
                source_features=[f.qualifiers for f in r.features if f.type == "source"],
                references=[dict(title=x.title, journal=x.journal, pubmed_id=x.pubmed_id)
                    for x in r.annotations.get("references", [])])
        print(f"Restored-source batch {count}/{len(batches)}", flush=True)
rows = []
for r in raw:
    for accession in r["all_accessions"]:
        e = evidence[accession]
        hosts = [v for f in e["source_features"] for v in f.get("host", [])]
        isolation = [v for f in e["source_features"] for v in f.get("isolation_source", [])]
        rows.append(dict(full_context_id=r["full_context_id"], accession=accession,
            source_genus=r["genus"], current_genus=r["canonical_genus"], category=r["category"],
            assigned_host=r["host_name"], source_host=";".join(hosts), isolation_source=";".join(isolation),
            description=e["description"], titles=";".join(x["title"] for x in e["references"])))
frame = pd.DataFrame(rows)
frame.to_csv(OUT / "restored_context_source_checks.tsv", sep="\t", index=False)
(OUT / "restored_source_evidence.json").write_text(json.dumps(
    {a: evidence[a] for a in ids}, ensure_ascii=False), encoding="utf-8")
summary = dict(contexts=len(raw), requested_unique_accessions=len(ids),
               retrieved_unique_accessions=len(set(ids) & set(evidence)), association_rows=len(frame))
(OUT / "restored_source_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
print(json.dumps(summary, indent=2))
print(frame[frame.category.eq("Plant")][["current_genus", "assigned_host", "source_host", "isolation_source"]]
      .drop_duplicates().to_string(index=False, max_colwidth=90))
