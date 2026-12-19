"""Read-only SSH aggregation; password is prompted or read from SSH_PASSWORD."""
import argparse
import csv
import getpass
import json
import os
from pathlib import Path

import paramiko

REMOTE_CODE = r'''
import csv, json, os, sys, hashlib, subprocess, io
from collections import Counter, defaultdict
from pathlib import Path
base = Path(sys.argv[1]).expanduser()
skip = {"Unknown", "Environmental_NCBI", "Algae", "Animal"}
prefixes = ("All_Processed_Records", "Summary_Counts", "Task1_", "Task2_", "Plant_Virus_")
files = [p for p in sorted(base.glob("*.tsv")) if p.stem not in skip and not p.stem.startswith(prefixes)]
files.sort(key=lambda p: (p.stem != "Plant", p.name))
baseline_families = set(json.loads(sys.argv[2])) if len(sys.argv)>2 else set()
plant_families = set(baseline_families)
edges = {}
seen = set()
audit = []
problems = Counter()
def scan(path, cross=False):
    count = duplicate = retained = 0
    source_category = path.name.split("_plant_cross_species")[0] if cross else path.stem
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            digest.update(chunk)
    process = None
    if source_category not in {"Plant","Bacteria","Fungi"}:
        with path.open(encoding="utf-8-sig") as headerfile:
            header = next(csv.reader(headerfile,delimiter="\t"))
        args = ["grep","-F"]
        for family in sorted(plant_families):
            args += ["-e",";"+family+";"]
        args.append(str(path))
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        f = io.TextIOWrapper(process.stdout,encoding="utf-8",newline="")
        reader = csv.DictReader(f,fieldnames=header,delimiter="\t")
    else:
        f = path.open(encoding="utf-8-sig",newline="")
        reader = csv.DictReader(f,delimiter="\t")
    with f:
        for row in reader:
            count += 1
            v = [x.strip() for x in (row.get("Virus_lineage") or "").split(";")]
            v += [""] * max(0, 8-len(v))
            family, genus = v[5], v[6]
            cat = source_category
            raw_category = (row.get("Host_Category") or "").strip()
            if raw_category and raw_category != cat:
                problems["Host_Category_differs_from_source_file_filtered_rows"] += 1
            if path.stem == "Plant" and not cross and family:
                plant_families.add(family)
            if cat not in {"Plant", "Bacteria", "Fungi"} and family not in plant_families:
                continue
            retained += 1
            host = [x.strip() for x in (row.get("Host_lineage") or "").split(";")]
            hf = host[5] if len(host)>5 and host[5] else "Unclassified host family"
            hg = host[6] if len(host)>6 and host[6] else "Unclassified host genus"
            vid = (row.get("Virus_taxid") or "").strip() or (row.get("Virus_Name") or "").strip()
            hid = (row.get("Host_Taxid") or "").strip() or (row.get("Host_Name") or "").strip()
            accession = (row.get("Accession") or "").strip()
            identity = (cross, accession, vid, hid, cat, family, genus)
            if identity in seen:
                duplicate += 1
                continue
            seen.add(identity)
            if not family:
                problems["missing_virus_family"] += 1
            if not genus:
                problems["missing_virus_genus"] += 1
            key = (cross, family or "Unclassified virus family", genus or "Unclassified virus genus", cat, hf, hg)
            e = edges.setdefault(key, {"records":0, "pairs":set(), "viruses":set(), "hosts":set()})
            e["records"] += 1
            e["pairs"].add((vid, hid))
            e["viruses"].add(vid)
            e["hosts"].add(hid)
    if process is not None:
        error = process.stderr.read()
        if process.wait() not in (0,1):
            raise RuntimeError(error.decode())
    audit.append({"file": str(path.relative_to(base)), "rows":count, "retained_rows":retained, "duplicate_rows":duplicate,
                  "row_count_scope":"family_prefilter_matches" if process else "full_file",
                  "bytes":path.stat().st_size, "sha256":digest.hexdigest(), "cross_species":cross})
    print(path.name+": "+str(count)+" rows", file=sys.stderr, flush=True)
for path in files:
    scan(path)
for path in sorted((base/"cross_species").glob("*.tsv")):
    scan(path, True)
result = []
for (cross, family, genus, cat, hf, hg), e in sorted(edges.items()):
    result.append(dict(cross_species=cross, family=family, genus=genus, category=cat,
                       host_family=hf, host_genus=hg, records=e["records"],
                       pairs=len(e["pairs"]), viruses=len(e["viruses"]), hosts=len(e["hosts"])))
print(json.dumps({"source":str(base), "baseline_families":sorted(baseline_families), "files":audit, "issues":dict(problems), "edges":result}, ensure_ascii=False))
'''

SUPPLEMENT_CODE = r'''
import csv, io, json, subprocess, sys
from pathlib import Path
base=Path(sys.argv[1])
families=set(json.loads(sys.argv[2]))
result={}
audits=[]
skip={"Unknown","Environmental_NCBI","Algae","Animal"}
paths=[p for p in sorted(base.glob("*.tsv")) if p.stem not in skip]
paths += sorted((base/"cross_species").glob("*.tsv"))
for p in paths:
    args=["grep","-F"]
    for fam in sorted(families):
        args += ["-e",";"+fam+";"]
    args.append(str(p))
    process=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if process.returncode not in (0,1):
        raise RuntimeError(process.stderr.decode())
    with p.open(encoding="utf-8-sig") as f:
        header=f.readline()
    rows=list(csv.DictReader(io.StringIO(header+process.stdout.decode("utf-8")),delimiter="\t"))
    selected=0
    seen=set()
    for row in rows:
        v=row["Virus_lineage"].split(";")+[""]*8
        family,genus=v[5].strip(),v[6].strip()
        if family not in families:continue
        selected+=1
        host=row["Host_lineage"].split(";")+[""]*8
        cat=p.name.split("_plant_cross_species")[0] if p.parent.name=="cross_species" else p.stem
        vid=row.get("Virus_taxid") or row.get("Virus_Name")
        hid=row.get("Host_Taxid") or row.get("Host_Name")
        ident=(row.get("Accession"),vid,hid,cat,family,genus)
        if ident in seen:continue
        seen.add(ident)
        key=(p.parent.name=="cross_species",family,genus or "Unclassified virus genus",cat,
             host[5].strip() or "Unclassified host family",host[6].strip() or "Unclassified host genus")
        e=result.setdefault(key,dict(records=0,pairs=set(),viruses=set(),hosts=set()))
        e["records"]+=1;e["pairs"].add((vid,hid));e["viruses"].add(vid);e["hosts"].add(hid)
    audits.append(dict(file=str(p.relative_to(base)),matched_rows=selected))
edges=[]
for key,e in result.items():
    cross,family,genus,cat,hf,hg=key
    edges.append(dict(cross_species=cross,family=family,genus=genus,category=cat,host_family=hf,
                      host_genus=hg,records=e["records"],pairs=len(e["pairs"]),viruses=len(e["viruses"]),hosts=len(e["hosts"])))
print(json.dumps(dict(families=sorted(families),files=audits,edges=edges)))
'''


def supplement_baseline(client, payload, baseline):
    """Complete a cached pre-baseline aggregation without reparsing 4 GB of CSV."""
    existing = set(payload.get("baseline_families", []))
    observed = {e["family"] for e in payload["edges"]
                if not e["cross_species"] and e["category"] == "Plant"}
    missing = set(baseline) - observed - existing
    if missing:
        import shlex
        stdin, stdout, stderr = client.exec_command(
            "python3 - " + shlex.quote(payload["source"]) + " " + shlex.quote(json.dumps(sorted(missing))),
            timeout=300)
        stdin.write(SUPPLEMENT_CODE)
        stdin.channel.shutdown_write()
        raw = stdout.read()
        errors = stderr.read().decode("utf-8", errors="replace")
        if stdout.channel.recv_exit_status():
            raise RuntimeError(errors)
        extra = json.loads(raw)
        key_fields = ("cross_species", "family", "genus", "category", "host_family", "host_genus")
        merged = {tuple(e[k] for k in key_fields):e for e in payload["edges"]}
        for edge in extra.pop("edges"):
            merged[tuple(edge[k] for k in key_fields)] = edge
        payload["edges"] = list(merged.values())
        payload["baseline_supplement_audit"] = extra
    payload["baseline_families"] = sorted(baseline)
    return payload


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host", default="202.119.189.246")
    p.add_argument("--user", default="zhangwenda")
    p.add_argument("--port", type=int, default=22)
    p.add_argument("--remote-dir", default="/home/zhangwenda/plant_virus_db/1.virus-host_db/C-host_classify/classified_clean")
    here = Path(__file__).resolve().parent
    p.add_argument("--output", type=Path, default=(here if (here/"aggregated_data.json").exists()
                                                  else here/"network_figures_20261108")/"aggregated_data.json")
    args = p.parse_args()
    password = os.environ.get("SSH_PASSWORD") or getpass.getpass("SSH password: ")
    crosswalk = Path(__file__).resolve().parent.parent.parent.parent / "data/site/plant_virus_taxonomy_crosswalk.tsv"
    if not crosswalk.exists():
        crosswalk = here/"plant_42_family_baseline.tsv"
    with crosswalk.open(encoding="utf-8", newline="") as f:
        baseline = sorted({r["Family"] for r in csv.DictReader(f, delimiter="\t")
                           if r.get("In_strict_baseline") == "1" and r.get("Family")})
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(args.host, port=args.port, username=args.user, password=password,
                       look_for_keys=False, allow_agent=False, timeout=20)
        import shlex
        stdin, stdout, stderr = client.exec_command(
            "python3 - " + shlex.quote(args.remote_dir) + " " + shlex.quote(json.dumps(baseline)), timeout=1200)
        stdin.write(REMOTE_CODE)
        stdin.channel.shutdown_write()
        data = stdout.read()
        errors = stderr.read().decode("utf-8", errors="replace")
        status = stdout.channel.recv_exit_status()
        print(errors.strip())
        if status:
            raise RuntimeError("Remote aggregation failed: " + str(status))
        payload = json.loads(data)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temp = args.output.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temp.replace(args.output)
        families = sorted({e["family"] for e in payload["edges"]
                           if not e["cross_species"] and e["category"] == "Plant"
                           and e["family"] != "Unclassified virus family"})
        print(json.dumps({"output":str(args.output), "aggregated_edges":len(payload["edges"]),
                          "plant_family_count":len(families), "plant_families":families,
                          "issues":payload["issues"]}, ensure_ascii=False, indent=2))
    finally:
        client.close()


if __name__ == "__main__":
    main()
