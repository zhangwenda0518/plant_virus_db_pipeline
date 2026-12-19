"""Read-only SSH audit of the exact genera represented by purple bridges."""
import argparse
import getpass
import json
import os
import shlex
from pathlib import Path

import pandas as pd
import paramiko

REMOTE = r'''
import csv,io,json,subprocess,sys
from pathlib import Path
base=Path(sys.argv[1])
targets=set(json.loads(sys.argv[2]))
skip={"Unknown","Environmental_NCBI","Algae","Animal"}
paths=[p for p in sorted(base.glob("*.tsv")) if p.stem not in skip and not p.stem.startswith(("All_","Summary_","Task1_","Task2_","Plant_Virus_"))]
paths += sorted((base/"cross_species").glob("*.tsv"))
aggregated={}
audit=[]
for path in paths:
    source=path.relative_to(base).as_posix()
    category=path.name.split("_plant_cross_species")[0] if path.parent.name=="cross_species" else path.stem
    cross=path.parent.name=="cross_species"
    before=path.stat()
    with path.open(encoding="utf-8-sig") as f:
        header=next(csv.reader(f,delimiter="\t"))
    cmd=["grep","-n","-F"]
    for genus in sorted(targets):cmd+=["-e",";"+genus+";"]
    cmd.append(str(path))
    process=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    matched=0;malformed=0
    for raw in io.TextIOWrapper(process.stdout,encoding="utf-8"):
        number,text=raw.split(":",1)
        values=next(csv.reader([text],delimiter="\t"))
        if len(values)!=len(header):
            malformed+=1;continue
        row=dict(zip(header,values))
        vl=[s.strip() for s in row.get("Virus_lineage","").split(";")]+[""]*8
        genus=vl[6]
        if genus not in targets:continue
        matched+=1
        vid=row.get("Virus_taxid","").strip()
        hid=row.get("Host_Taxid","").strip()
        name=row.get("Host_Name","").strip()
        accession=row.get("Accession","").strip()
        key=(source,category,cross,genus,vl[5],vid,vl[7],hid,name)
        rec=aggregated.setdefault(key,dict(records=0,accessions=set(),virus_names=set(),host_lineages=set(),
                                         raw_categories=set(),sample_lines=[]))
        rec["records"]+=1;rec["accessions"].add(accession)
        rec["virus_names"].add(row.get("Virus_Name",""))
        rec["host_lineages"].add(row.get("Host_lineage",""))
        rec["raw_categories"].add(row.get("Host_Category",""))
        if len(rec["sample_lines"])<3:rec["sample_lines"].append(int(number))
    error=process.stderr.read()
    if process.wait() not in (0,1):raise RuntimeError(error.decode())
    after=path.stat()
    assert before.st_size==after.st_size and before.st_mtime_ns==after.st_mtime_ns,"Source changed during audit"
    audit.append(dict(file=source,bytes=before.st_size,mtime_ns=before.st_mtime_ns,
                      selected_genus_records=matched,malformed_matched_lines=malformed))
    print(source+": "+str(matched),file=sys.stderr,flush=True)
rows=[]
for key,rec in sorted(aggregated.items()):
    source,category,cross,genus,family,vid,species,hid,host=key
    rows.append(dict(source_file=source,category=category,cross_species=cross,genus=genus,raw_family=family,
                     virus_taxid=vid,virus_species=species,host_taxid=hid,host_name=host,
                     host_lineages=sorted(rec["host_lineages"]),virus_names=sorted(rec["virus_names"]),
                     raw_host_categories=sorted(rec["raw_categories"]),records=rec["records"],
                     unique_accessions=len(rec["accessions"]),sample_accessions=sorted(rec["accessions"])[:5],
                     sample_lines=rec["sample_lines"]))
print(json.dumps(dict(source=str(base),targets=sorted(targets),files=audit,records=rows),ensure_ascii=False))
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    here=Path(__file__).resolve().parent
    parser.add_argument("--plot-dir",type=Path,default=here/"network_two_level_20261108")
    parser.add_argument("--output-dir",type=Path,default=here/"network_bridge_audit_20261108")
    parser.add_argument("--remote-dir",default="/home/zhangwenda/plant_virus_db/1.virus-host_db/C-host_classify/classified_clean")
    parser.add_argument("--host",default="202.119.189.246")
    parser.add_argument("--user",default="zhangwenda")
    args=parser.parse_args()
    genera=pd.read_csv(args.plot_dir/"figure2_plant42_two_levels_genera.tsv",sep="\t")
    targets=sorted(genera.loc[genera.status=="Plant/non-Plant shared","genus"])
    assert len(targets)==22
    client=paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    password=os.environ.get("SSH_PASSWORD") or getpass.getpass("SSH password: ")
    try:
        client.connect(args.host,username=args.user,password=password,look_for_keys=False,allow_agent=False,timeout=20)
        stdin,stdout,stderr=client.exec_command(
            "python3 - "+shlex.quote(args.remote_dir)+" "+shlex.quote(json.dumps(targets)),timeout=600)
        stdin.write(REMOTE);stdin.channel.shutdown_write()
        raw=stdout.read();errors=stderr.read().decode("utf-8",errors="replace")
        if stdout.channel.recv_exit_status():raise RuntimeError(errors)
        data=json.loads(raw)
        args.output_dir.mkdir(parents=True,exist_ok=True)
        dest=args.output_dir/"raw_record_audit.json";temp=dest.with_suffix(".tmp")
        temp.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8");temp.replace(dest)
        rows=[]
        for item in data["records"]:
            rows.append({k:"; ".join(map(str,v)) if isinstance(v,list) else v for k,v in item.items()})
        pd.DataFrame(rows).to_csv(args.output_dir/"raw_record_audit.tsv",sep="\t",index=False,encoding="utf-8")
        print(errors.strip())
        print(json.dumps({"selected_genera":len(targets),"taxon_context_rows":len(rows),
                          "source_records":sum(r["records"] for r in data["records"]),
                          "output":str(args.output_dir.resolve())},ensure_ascii=False,indent=2))
    finally:client.close()


if __name__=="__main__":
    main()
