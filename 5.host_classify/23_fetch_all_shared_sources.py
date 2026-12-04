"""Fetch source metadata for every accession on both ends of all shared genera.

Uncached records request only base 1. This preserves source qualifiers and references
while avoiding downloading entire genomes. Raw clipped responses are cached as gzip.
"""
import concurrent.futures
import gzip
import io
import json
from pathlib import Path
import time
import warnings

from Bio import SeqIO
from Bio import BiopythonWarning
import requests

warnings.simplefilter("ignore", BiopythonWarning)
HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"
CACHE = OUT / "all_source_metadata_batches"
CACHE.mkdir(exist_ok=True)
raw = json.loads((OUT / "full_accession_audit.json").read_text(encoding="utf-8"))
ids = sorted({a for r in raw["records"] if not r["cross_species"] for a in r["all_accessions"]})
existing = json.loads((OUT / "genbank_source_evidence.json").read_text(encoding="utf-8"))["records"]


def metadata(record):
    return dict(accession=record.id, description=record.description,
        source_features=[f.qualifiers for f in record.features if f.type == "source"],
        references=[dict(title=x.title, journal=x.journal, pubmed_id=x.pubmed_id)
                    for x in record.annotations.get("references", [])])


for path in (OUT / "evidence_plant_priority").glob("*.gb"):
    for record in SeqIO.parse(path, "genbank"):
        existing[record.id] = metadata(record)
missing = [a for a in ids if a not in existing]
batches = [missing[i:i + 150] for i in range(0, len(missing), 150)]


def fetch(item):
    index, batch = item
    path = CACHE / f"batch_{index:04d}.gb.gz"
    for attempt in range(4):
        try:
            if path.exists():
                with gzip.open(path, "rt", encoding="utf-8") as f:
                    text = f.read()
            else:
                response = requests.get("https://www.ncbi.nlm.nih.gov/sviewer/viewer.fcgi",
                    params=dict(id=",".join(batch), db="nuccore", report="genbank",
                                retmode="text", seq_start=1, seq_stop=1), timeout=55)
                response.raise_for_status()
                text = response.text
            records = list(SeqIO.parse(io.StringIO(text), "genbank"))
            if not records:
                raise ValueError("Empty GenBank response")
            actual = {r.id for r in records}
            if not actual <= set(batch):
                raise ValueError("Cache/request accession mismatch")
            if not path.exists():
                with gzip.open(path, "wt", encoding="utf-8") as f:
                    f.write(text)
            return index, [metadata(r) for r in records], sorted(set(batch) - actual)
        except Exception:
            if attempt == 3:
                raise
            time.sleep(1)


print(f"Total unique accessions {len(ids)}; cached full records {len(set(ids) & set(existing))}; "
      f"source-only batches {len(batches)}", flush=True)
failures = []
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    for count, (index, records, absent) in enumerate(pool.map(fetch, enumerate(batches)), 1):
        for record in records:
            existing[record["accession"]] = record
        failures.extend(absent)
        if count % 10 == 0 or count == len(batches):
            print(f"Completed {count}/{len(batches)} batches; evidence {len(existing)}", flush=True)
for accession in sorted(set(failures)):
    # Retry individually so a retired accession cannot hide successful records in its batch.
    response = requests.get("https://www.ncbi.nlm.nih.gov/sviewer/viewer.fcgi",
        params=dict(id=accession, db="nuccore", report="genbank", retmode="text",
                    seq_start=1, seq_stop=1), timeout=45)
    if response.ok:
        for record in SeqIO.parse(io.StringIO(response.text), "genbank"):
            existing[record.id] = metadata(record)
unresolved = sorted(set(ids) - set(existing))
payload = dict(requested=len(ids), retrieved=len(set(ids) & set(existing)), unresolved=unresolved,
    note="Most Plant sources are GenBank base-1 excerpts, preserving source qualifiers and references; not full genomes.",
    records={a: existing[a] for a in ids if a in existing})
tmp = OUT / "all_accession_source_evidence.tmp"
tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
tmp.replace(OUT / "all_accession_source_evidence.json")
print(json.dumps({k: v for k, v in payload.items() if k != "records"}, ensure_ascii=False, indent=2), flush=True)
