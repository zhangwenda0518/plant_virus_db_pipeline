"""Read-only annual aggregation on the SRA STAT server."""

from build import Atlas, DATA, OUT, read
from history_profiles import save
from profile_catalog import catalog
from collections import defaultdict
import csv, json, subprocess, sys


def sql(host, code):
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=8",
        host,
        "cd /opt/plant_virus_db/plant_virus_db_pipeline/13.sra_surveillance && python3 -",
    ]
    base = "import sqlite3,json; c=sqlite3.connect('file:sra_detail.db?mode=ro',uri=True); c.execute('pragma query_only=on');"
    return json.loads(
        subprocess.check_output(
            cmd, input=(base + chr(10) + code).encode(), timeout=240
        )
    )


def main(host):
    a = Atlas(
        catalog(DATA)[0],
        read(DATA / "virus_aliases.json"),
        read(DATA / "country_names.json")["names"],
    )
    byid = defaultdict(set)
    with (DATA / "plant_virus_taxonomy_crosswalk.tsv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f, delimiter=chr(9)):
            for tid in r["NCBI_Taxids"].split(";"):
                if tid.strip():
                    byid[tid.strip()].add(r["Species_ICTV"])
    taxa = sql(
        host,
        """print(json.dumps(list(c.execute("select tax_id,name from virus_tax where name<>coalesce(family,'') and name<>coalesce(genus,'')"))))""",
    )
    mapping = {}
    names = sorted(a.data)
    idx = {name: i for i, name in enumerate(names)}
    for tid, label in taxa:
        hits = byid[str(tid)]
        if len(hits) > 1:
            continue
        name = a.resolve(next(iter(hits), label))
        if name:
            mapping[str(tid)] = idx[name]
    assert mapping
    result = sql(
        host,
        "mapping="
        + repr(mapping)
        + '''
c.create_function('canonical',1,lambda tid:mapping.get(str(tid)))
q="""select canonical(rv.tax_id),coalesce(rm.theyear,0),count(distinct rv.acc)
from run_virus rv join run_meta rm on rv.acc=rm.acc
where rm.side='plant' and rv.spots>=10 and canonical(rv.tax_id) is not null
group by 1,2"""
print(json.dumps(dict(rows=list(c.execute(q)),build=dict(c.execute('select * from meta')).get('build_time'),plant_runs=c.execute("select count(*) from run_meta where side='plant'").fetchone()[0])))''',
    )
    result["rows"] = [[names[i], int(y or 0), n] for i, y, n in result["rows"]]
    result["mapped_taxids"] = len(mapping)
    result["eligible_taxids"] = len(taxa)
    print(
        len(result["rows"]),
        len(set(r[0] for r in result["rows"])),
        sum(r[2] for r in result["rows"]),
        len(mapping),
        len(taxa),
    )
    save(OUT / "sra-years.json", result)


if __name__ == "__main__":
    main(sys.argv[1])
