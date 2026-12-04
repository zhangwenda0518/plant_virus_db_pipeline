"""Read-only snapshot of every main-table context in the full 42-family scope."""
import gzip
import importlib.util
import json
import os
from pathlib import Path
import shlex
import paramiko
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"
destination = OUT / "full42_record_snapshot.json.gz"
if destination.exists():
    with gzip.open(destination, "rt", encoding="utf-8") as stream:
        data = json.load(stream)
else:
    inventory = pd.read_csv(OUT / "complete_42_family_genus_inventory.tsv", sep="\t")
    genera = sorted(set(inventory.genus))
    families = sorted(set(inventory.family))
    spec = importlib.util.spec_from_file_location("extractor", HERE / "16_audit_shared_genus_records.py")
    extractor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(extractor)
    remote = extractor.REMOTE
    remote = remote.replace("import csv,io,json,subprocess,sys", "import csv,io,json,subprocess,sys,gzip")
    remote = remote.replace("aggregated={}", "families=set(" + repr(families) + ")\naggregated={}")
    remote = remote.replace('paths += sorted((base/"cross_species").glob("*.tsv"))', "")
    remote = remote.replace("for genus in sorted(targets):cmd+=", "for genus in sorted(targets|families):cmd+=")
    remote = remote.replace("if genus not in targets:continue", "if genus not in targets and vl[5] not in families:continue")
    remote = remote.replace('sample_accessions=sorted(rec["accessions"])[:5],',
        'sample_accessions=sorted(rec["accessions"])[:5],all_accessions=sorted(rec["accessions"]),')
    remote = remote.replace(
        'print(json.dumps(dict(source=str(base),targets=sorted(targets),files=audit,records=rows),ensure_ascii=False))',
        'sys.stdout.buffer.write(gzip.compress(json.dumps(dict(source=str(base),targets=sorted(targets),files=audit,records=rows),ensure_ascii=False).encode("utf-8")))')
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect("202.119.189.246", username="zhangwenda", password=os.environ["SSH_PASSWORD"],
                       look_for_keys=False, allow_agent=False, timeout=25)
        stdin, stdout, stderr = client.exec_command("python3 - " + shlex.quote(
            "/home/zhangwenda/plant_virus_db/1.virus-host_db/C-host_classify/classified_clean") +
            " " + shlex.quote(json.dumps(genera)), timeout=1200)
        stdin.write(remote)
        stdin.channel.shutdown_write()
        compressed = stdout.read()
        errors = stderr.read().decode("utf-8")
        if stdout.channel.recv_exit_status():
            raise RuntimeError(errors)
        data = json.loads(gzip.decompress(compressed))
        temp = destination.with_suffix(".tmp")
        temp.write_bytes(compressed)
        temp.replace(destination)
        print(errors.strip(), flush=True)
    finally:
        client.close()
print(json.dumps(dict(contexts=len(data["records"]), records=sum(r["records"] for r in data["records"]),
    unique_virus_taxids=len({r["virus_taxid"] for r in data["records"]}),
    source_files=len(data["files"])), indent=2), flush=True)
