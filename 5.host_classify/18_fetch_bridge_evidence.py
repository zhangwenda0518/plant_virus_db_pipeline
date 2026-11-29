"""Fetch original GenBank sources for every non-plant accession on purple links."""
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import time

import paramiko
import requests
from Bio import SeqIO

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"


def main():
    spec = importlib.util.spec_from_file_location("extractor", HERE / "16_audit_shared_genus_records.py")
    extractor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(extractor)
    dest = OUT / "full_accession_audit.json"
    if not dest.exists():
        remote = extractor.REMOTE.replace(
            'sample_accessions=sorted(rec["accessions"])[:5],',
            'sample_accessions=sorted(rec["accessions"])[:5],all_accessions=sorted(rec["accessions"]),')
        original = json.loads((OUT / "raw_record_audit.json").read_text(encoding="utf-8"))
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect("202.119.189.246", username="zhangwenda", password=os.environ["SSH_PASSWORD"],
                           look_for_keys=False, allow_agent=False, timeout=30)
            stdin, stdout, stderr = client.exec_command(
                "python3 - " + shlex.quote(original["source"]) + " " + shlex.quote(json.dumps(original["targets"])),
                timeout=900)
            stdin.write(remote)
            stdin.channel.shutdown_write()
            text = stdout.read().decode("utf-8")
            errors = stderr.read().decode("utf-8")
            if stdout.channel.recv_exit_status():
                raise RuntimeError(errors)
            data = json.loads(text)
            tmp = dest.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(dest)
            print("Full accession extraction complete", flush=True)
        finally:
            client.close()
    data = json.loads(dest.read_text(encoding="utf-8"))
    ids = sorted({a for r in data["records"] if r["category"] != "Plant" and not r["cross_species"]
                  for a in r["all_accessions"]})
    cache = OUT / "evidence_all_nonplant"
    cache.mkdir(exist_ok=True)
    missing = [a for a in ids if not (cache / (a + ".gb")).exists()]
    errors = []
    for start in range(0, len(missing), 40):
        batch = missing[start:start + 40]
        success = False
        for attempt in range(3):
            try:
                response = requests.get("https://www.ncbi.nlm.nih.gov/sviewer/viewer.fcgi",
                    params=dict(id=",".join(batch), db="nuccore", report="genbank", retmode="text"), timeout=55)
                response.raise_for_status()
                parsed = list(SeqIO.parse(io.StringIO(response.text), "genbank"))
                if not parsed:
                    raise ValueError("No GenBank records returned")
                for record in parsed:
                    SeqIO.write(record, cache / (record.id + ".gb"), "genbank")
                success = True
                break
            except Exception as exc:
                errors.append(dict(batch=start, attempt=attempt, error=str(exc)))
                time.sleep(1)
        print(f"GenBank batch {start + 1}-{start + len(batch)}/{len(missing)}: {success}", flush=True)
    records = {}
    for path in sorted(cache.glob("*.gb")):
        for record in SeqIO.parse(path, "genbank"):
            sources = [f.qualifiers for f in record.features if f.type == "source"]
            records[record.id] = dict(accession=record.id, description=record.description,
                source_features=sources, references=[dict(title=x.title, journal=x.journal,
                    pubmed_id=x.pubmed_id) for x in record.annotations.get("references", [])])
    unresolved = [a for a in ids if a not in records]
    (OUT / "genbank_source_evidence.json").write_text(json.dumps(dict(
        requested=len(ids), retrieved=len(set(ids) & set(records)), unresolved=unresolved,
        request_errors=errors, records=records), ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(dict(requested=len(ids), retrieved=len(set(ids) & set(records)),
                         unresolved=len(unresolved)), indent=2), flush=True)


if __name__ == "__main__":
    main()
