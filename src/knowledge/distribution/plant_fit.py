"""Non-spatial plant-only environmental response screen. No virus, occurrence or range inputs."""
import csv
import io
import json
import math
import re
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.request import urlopen

if __package__:
    from .botany import RAW, CACHE, sha
else:
    from botany import RAW, CACHE, sha

HERE = Path(__file__).resolve().parent
RDS = RAW/'ecocrop.rds'
URL = 'https://raw.githubusercontent.com/cran/Recocrop/master/inst/parameters/ecocrop.rds'
FIELDS = ['TMIN TOPMN TOPMX TMAX', 'RMIN ROPMN ROPMX RMAX', 'PHMIN PHOPMN PHOPMX PHMAX']
# Reference conditions, not measured sites or future projections.
REFERENCE = (20, 1000, 6.5)


def weight(x, limits):
    a, b, c, d = limits
    if not (a < b <= c < d) or not all(math.isfinite(y) for y in (*limits,x)):
        raise ValueError('Invalid range or input')
    return max(0, min(1, (x-a)/(b-a), (d-x)/(d-c)))


def evaluate(inputs, ranges):
    values=[weight(x, limits) for x,limits in zip(inputs, ranges, strict=True)]
    return values, min(values)


def extract(rows, plants):
    # Narrow match: full accepted binomial, optionally followed by author citation.
    names=defaultdict(list)
    for pid,p in plants.items():
        names[p['name']].append(pid)
    candidates=defaultdict(list)
    audit=Counter()
    for r in rows:
        audit['source_rows']+=1
        s=r['SCIENTNAME'].strip()
        m=re.fullmatch(r'([A-Z][a-z-]+ [a-z][a-z-]+)(?: [(A-Z][A-Za-z .,&()\-]*)?',s)
        if not m or re.search(r'\b(x|ssp|subsp|var|cv|v|f|forma|group)\b',s,re.I):
            continue
        ids=names.get(m[1],[])
        if len(ids)==1:
            candidates[ids[0]].append(r)
    result={}
    for pid, group in candidates.items():
        if len(group)!=1:
            audit['duplicate_taxon']+=1
            continue
        r=group[0]
        try:
            limits=[[float(r[k]) for k in field.split()] for field in FIELDS]
            if limits[1][0]<0 or limits[2][0]<0 or limits[2][-1]>14:
                raise ValueError('Outside domain')
            scores, total=evaluate(REFERENCE,limits)
        except ValueError:
            audit['invalid_ranges']+=1
            continue
        result[pid]=dict(code=r['CODE'], label=r['SCIENTNAME'], limits=limits,
                         reference=[round(x,5) for x in scores+[total]])
    audit['assessed']=len(result)
    audit['no_score']=len(plants)-len(result)
    return result, audit


def generate(folder=CACHE.parent):
    if not RDS.exists():
        with urlopen(URL,timeout=45) as response:
            data=response.read()
        tmp=RDS.with_suffix('.part')
        tmp.write_bytes(data)
        tmp.replace(RDS)
    with tempfile.TemporaryDirectory() as td:
        tsv=Path(td)/'traits.tsv'
        subprocess.run(['Rscript','--vanilla',str(HERE/'crop_traits.R'),str(RDS),str(tsv)],check=True)
        with tsv.open(encoding='utf-8-sig',newline='') as f:
            plants=json.loads(CACHE.read_text(encoding='utf8'))['plants']
            traits,stats=extract(csv.DictReader(f,delimiter='\t'),plants)
    if not traits:
        raise ValueError('Empty matched plant list')
    snapshot=dict(stats=stats,traits=traits,reference=REFERENCE,source=URL,sha256=sha(RDS),
                  catalog_sha256=sha(CACHE),license='Recocrop 0.4-2; GPL >=3; FAO EcoCrop-derived expert parameters')
    path=folder/'plant_fit.json'
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(snapshot,ensure_ascii=False,separators=(',',':')),encoding='utf8')
    tmp.replace(path)
    print(stats)


if __name__=='__main__':
    generate()
