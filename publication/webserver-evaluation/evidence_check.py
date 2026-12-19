"""Offline evaluation. No model calls. Input is aggregate material or existing labels."""
import json, re, sys, random, hashlib, subprocess
from collections import Counter,defaultdict
from pathlib import Path
import yaml

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
STUDY=HERE.parent/'webserver-study'
sys.path.insert(0,str(STUDY))
from study import analyse,save
from reconciliation import aggregate

def data(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def items(path):
    records=[json.loads(s) for s in path.read_text(encoding='utf-8-sig').splitlines() if s.strip()]
    keyed={r['id']:r for r in records}
    if not records or len(keyed)!=len(records):raise ValueError('Empty or duplicate set: '+path.name)
    return keyed

def clustered(differences,groups):
    if differences.keys()!=groups.keys() or not groups or not all(groups.values()):raise ValueError('Bad clusters')
    sums=defaultdict(list)
    for k in groups:sums[groups[k]].append(differences[k])
    pairs=[(sum(v),len(v)) for v in sums.values()]
    rng=random.Random(917)
    draws=[]
    for _ in range(10000):
        a,b=zip(*rng.choices(pairs,k=len(pairs)))
        draws.append(100*sum(a)/sum(b))
    draws.sort()
    return dict(group_count=len(pairs),cluster_size_range=[min(n for _,n in pairs),max(n for _,n in pairs)],
                delta_pp=round(100*sum(differences.values())/len(differences),3),
                percentile95_pp=[round(draws[j],3) for j in [249,9749]])

def qa():
    review=HERE.parent/'webserver-review'
    receipt=data(review/'metrics.json')
    run=subprocess.run([sys.executable,str(review/'recheck.py')],cwd=ROOT,check=True,capture_output=True)
    if json.loads(run.stdout)!=receipt:raise ValueError('Historical receipt changed')
    folder=ROOT/'src/knowledge/rag/eval'
    a,b,g=[items(folder/n) for n in ['e2e_rag_v1_fusion_prod_594.jsonl',
        'e2e_rag_v1_full594_prod.jsonl','eval_dataset_v1_clean.jsonl']]
    diff={k:int(b[k]['correctness']==2)-int(a[k]['correctness']==2) for k in g}
    counts={}
    for field in ['grounded','hallucination','citation_valid','anchor_hit_in_citations']:
        if any(r[field] not in (0,1) for s in [a,b] for r in s.values()):raise ValueError(field)
        counts[field]=[sum(v[field] for v in s.values()) for s in (a,b)]
    return dict(matched_receipt=True,primary=receipt['paired_internal_llm_grades'],
        chunk_name_sensitivity=clustered(diff,{k:x['chunk_name'] for k,x in g.items()}),
        secondary_counts_baseline_later=counts, retrieval=receipt['retrieval_only_archived_not_rerun'])

def bench():
    f=ROOT/'src/tools/agent_benchmark/dataset.jsonl'
    rows=list(items(f).values())
    return dict(sha256=digest(f),items=len(rows),distinct_questions=len({x['question'].strip().casefold() for x in rows}),
        difficulty=Counter(x['difficulty'] for x in rows),task_families=len({x['task_type'] for x in rows}),
        unanswerable=sum(x['unanswerable'] is True for x in rows),
        with_source_file_field=sum(bool(x.get('source_files')) for x in rows))

def skill_review():
    facts={}
    for f in sorted((ROOT/'skills').glob('*/SKILL.md')):
        text=f.read_text(encoding='utf8')
        first,header,body=text.split('---',2)
        if first.strip():raise ValueError('front matter position')
        m=yaml.safe_load(header)
        links=[v.split('#')[0] for v in re.findall(r'\]\(([^)\s]+)\)',body) if '://' not in v and not v.startswith('#')]
        facts[f.parent.name]=dict(sha256=digest(f),folder_match=m.get('name')==f.parent.name,
            description=bool(m.get('description','').strip()),version=m.get('metadata',{}).get('version'),
            heading=bool(re.search(r'^# ',body,re.M)),relative_links=len(links),
            missing_links=sum(not (f.parent/x).is_file() for x in links),
            mentions_citation=bool(re.search('cit(e|ation)',body,re.I)),
            mentions_caveat=bool(re.search('caveat',body,re.I)),mentions_pvdp='PVDP' in text)
    return facts

def inventory():
    folder=ROOT/'data/site'
    sys.path.insert(0,str(ROOT/'scripts'))
    from publication_check import EDITION
    rc=ROOT/'src/web/site/release'/EDITION
    gate=(STUDY/'Release_gate.md').read_text(encoding='utf8')
    if 'Edition: '+EDITION+' ' not in gate:raise ValueError('Re-run check_release.py for this edition first')
    m=data(rc/'manifest.json')
    stamp=dict(s.split('=',1) for s in (folder/'DATA_VERSION').read_text(encoding='utf8').splitlines()
               if not s.startswith('#') and '=' in s)
    delta=[k for k,v in m['files'].items() if digest(folder/k)!=v['sha256']]
    archive={name:digest(rc/name)==h for h,name in (s.split() for s in (rc/'SHA256SUMS.txt').read_text().splitlines())}
    return dict(edition=m['edition'],rc_internal_digests=archive,source_files=len(m['files']),
             files_different_from_rc=delta,current_version_stamp=stamp['VERSION'],
             current_stamp_sha256=digest(folder/'DATA_VERSION'),
             current_correspondence={layer:aggregate(folder,layer) for layer in m['tables']},
             reported_exceptions=[line[2:] for line in (STUDY/'Release_gate.md').read_text(encoding='utf8')
                 .split('## Release exceptions')[1].split('## ')[0].splitlines() if line.startswith('- ')])

def main(output=None):
    history=ROOT/'src/web/api_gateway/test_reports/mcp_tools_20261209_210100.json'
    h=data(history)
    returns={p.name:analyse(p,monitor=True) for p in sorted(STUDY.glob('private-pilot*')) if (p/'private/key.json').exists()}
    if not {'private-pilot','private-pilot-v2'}<=returns.keys():raise ValueError('Pilot folders missing')
    result=dict(inventory=inventory(),skills=skill_review(),rag=qa(),agent=bench(),returns=returns,
        historical_mcp=dict(sha256=digest(history),time=h['generated'],registered=h['tools'],cases=len(h['results']),
            passed=sum(x['ok'] is True for x in h['results']),sections=Counter(x['section'] for x in h['results'])))
    save(output or HERE/'evidence.json',json.dumps(result,ensure_ascii=False,indent=2))
    print('Reconciled archive, publication receipts, agent set, historical MCP and response counts.')
if __name__=='__main__':main()
