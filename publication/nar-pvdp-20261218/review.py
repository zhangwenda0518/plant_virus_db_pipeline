"""Reproduce aggregate results from archived assessments and inventory receipts; read only."""
from pathlib import Path
import json, sys, csv, hashlib, math, zipfile, subprocess, tempfile
from datetime import datetime,timezone
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from collections import Counter
D=Path(__file__).resolve().parent
R=D.parents[1]; PUB=D.parent; WEB=R/'src/web/site'; BASE='https://39.106.101.94'
sys.path.insert(0,str(PUB/'webserver-evaluation'))
import evidence_check as ec

def save(p,b):
    if isinstance(b,dict): b=json.dumps(b,indent=2,ensure_ascii=False)+'\n'
    if isinstance(b,str):b=b.encode()
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:f.write(b)
    Path(f.name).replace(p)

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def result():
    details=ec.qa()
    a,b,g=[ec.items(R/'src/knowledge/rag/eval'/n) for n in ['e2e_rag_v1_fusion_prod_594.jsonl','e2e_rag_v1_full594_prod.jsonl','eval_dataset_v1_clean.jsonl']]
    out={'schema':'pvdp.paired-qa/1','scope':'Archived machine-generated questions and automated grades; not an independent human evaluation.','n':len(g)}
    for key,field,goal in [('full_credit','correctness',2),('citation_anchor','anchor_hit_in_citations',True)]:
        c=Counter((a[k][field]==goal,b[k][field]==goal) for k in g)
        h,w,l,z=c[True,True],c[False,True],c[True,False],c[False,False]
        p=min(1,2*sum(math.comb(w+l,i) for i in range(min(w,l)+1))/2**(w+l))
        out[key]=dict(both=h,gained=w,lost=l,neither=z,earlier=h+l,later=h+w,change_pp=round(100*(w-l)/len(g),4),exact_two_sided_mcnemar=p)
    out['full_credit']['sensitivity']=details['chunk_name_sensitivity']
    out['sensitivity_method']='10,000 resamples of archived chunk-name groups with replacement, seed 917; percentile interval. Groups are not necessarily independent papers.'
    out['full_credit_definition']='Archived correctness score of 2 out of 2; 0 and 1 are combined.'
    out['anchor_definition']='Archived anchor_hit_in_citations flag. A match does not show that the citation supports the claim.'
    if out['n']!=594 or [out[k]['earlier'] for k in ['full_credit','citation_anchor']]!=[432,569] or [out[k]['later'] for k in ['full_credit','citation_anchor']]!=[474,566]:raise ValueError('Historical sample drift')
    return out

def downloads():
    local=json.loads((WEB/'data/download_manifest.json').read_bytes())
    files={v['href'].lstrip('/'):v for card in local['resources'] for v in card['files']}
    with urlopen(BASE+'/data/download_manifest.json',timeout=20) as response:online=json.load(response)
    live={v['href'].lstrip('/'):v for card in online['resources'] for v in card['files']}
    ed='2026-12-17-rc2';archive=WEB/'release'/ed;man=json.loads((archive/'manifest.json').read_bytes())
    mismatches=[n for n,v in man['files'].items() if digest(WEB/'data'/n)!=v['sha256']]
    with urlopen(BASE+'/release/'+ed+'/manifest.json',timeout=20) as r:pub=hashlib.sha256(r.read()).hexdigest()
    audit=dict(checked_utc=datetime.now(timezone.utc).isoformat(),edition=ed,files=len(man['files']),mismatches=mismatches,manifest_sha256=digest(archive/'manifest.json'),published_manifest_matches=pub==digest(archive/'manifest.json'),downloads=[],inventory_not_release=True)
    for k in ['data/Plant_Virus_Ref.nonplant.tsv','data/Plant_Virus_proteins_rep.faa','downloads/auto_full_list_docs.zip']:
        p=WEB/k; h=digest(p)
        try:
            with urlopen(Request(BASE+'/'+k,method='HEAD'),timeout=20) as r:code=r.status
        except HTTPError as e:code=e.code
        item=dict(path=k,local_bytes=p.stat().st_size,local_sha256=h,local_catalogue_matches=h==files[k]['sha256'] and p.stat().st_size==files[k]['size_bytes'],in_frozen_sources=p.name in man['files'],online_state=live[k]['status'],http_status=code)
        if p.suffix=='.zip':
            with zipfile.ZipFile(p) as z:item.update(members=len(z.namelist()),crc_ok=z.testzip() is None)
        audit['downloads'].append(item)
    return audit

def study_status():
    def run(*args):return json.loads(subprocess.check_output([sys.executable,'-B',*args],cwd=R))
    report={'checked_utc':datetime.now(timezone.utc).isoformat()}
    for name in ['private-pilot','private-pilot-v2']:
        folder=PUB/'webserver-study'/name
        report[name]=run(folder.parent/'study.py','status',folder)
    folder=PUB/'webserver-evaluation';pair=run(folder/'reader_score.py',folder/'private-reader-returns')
    report['A1']={k:pair[k] for k in ['blocks','paired_blocks','incomplete']}
    return report

if __name__=='__main__':
    q=result();save(D/'paired.json',q);print(q['full_credit'],q['citation_anchor'])
    save(D/'study-status.json',study_status())
    audit=downloads();save(D/'inventory.json',audit)
    print(audit['files'],audit['mismatches'],audit['published_manifest_matches'],[(x['http_status'],x['local_catalogue_matches']) for x in audit['downloads']])
