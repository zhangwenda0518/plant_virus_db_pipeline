"""Offline editorial pilot. No uploads, model calls or data-pipeline modifications."""
import argparse
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import random
import secrets
import statistics as st
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ARCHIVE = ROOT / 'src/knowledge/rag/eval'
RUNS = ['e2e_rag_v1_fusion_prod_594.jsonl', 'e2e_rag_v1_full594_prod.jsonl']
SCALE = ['correctness','completeness','support','citation','uncertainty']
DESIGNS = [('split','X'),('split','Y'),('together','X'),('together','Y')]


def require(b, msg):
    if not b:
        raise ValueError(msg)


def save(p, text):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
        f.write(text.encode('utf8'))
    os.replace(f.name,p)


def table(rows):
    s=io.StringIO(newline='')
    w=csv.writer(s,delimiter='\t',lineterminator='\n'); w.writerows(rows)
    return s.getvalue()


def encode(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False).replace('<','\\u003c')


def taskset():
    # UI fixtures only; no real scientific claims. Each period includes two flags.
    banks={}
    for bank,offset in [('X',0),('Y',1),('practice',2)]:
        rng=random.Random(770+offset)
        rows=[]
        for i in range(8):
            rows.append(dict(id=bank[0].upper()+'-'+str(10+11*i+offset),
                source=['Catalogue','Report','User output'][(i+offset)%3],
                status=['Pending','Applied','Extracted','Needs review'][(i+offset)%4],
                flag=bool((i+offset)%2),confidence=['High','Medium','High','High'][(i+offset)%4]))
        rng.shuffle(rows)
        targets=[bank[0].upper()+'-'+str(10+11*i+offset) for i in range(4)]
        rng.shuffle(targets)
        banks[bank]=dict(rows=rows,targets=targets)
    return banks


def build(out):
    require(not out.exists(), 'Choose a new output folder; do not overwrite an issued key.')
    require(not out.is_relative_to(ROOT/'src/web/site'), 'Never place research packets under src/web/site/')
    seed=secrets.token_hex(16); rng=random.Random(seed)
    key={'version':'pilot-2','seed':seed,'codes':{},'reviews':{},'hashes':{}}
    for i in range(7):
        block=list(DESIGNS);rng.shuffle(block)
        for order in block:
            key['codes'][secrets.token_hex(4).upper()]=order
    key['study']=hashlib.sha256(seed.encode()).hexdigest()[:12]
    spec=(HERE/'participant.html').read_text(encoding='utf8')
    for code,design in key['codes'].items():
        users={'codes':{code:design},'banks':taskset()}
        save(out/'participants'/f'{code}.html',spec.replace('/*PAYLOAD*/null',encode(users)).replace('STUDY_ID',key['study']))
    save(out/'private'/'allocation.tsv',table([['slot','code','first_view','first_bank']]+[
        [j,c,*v] for j,(c,v) in enumerate(key['codes'].items(),1)]))
    runs=archives(key,initial=True)
    a,b=runs
    require(a.keys()==b.keys() and all(a[k]['question']==b[k]['question'] and
        a[k]['gold']==b[k]['gold'] for k in a),'runs not matched')
    sample=rng.sample(list(a),150)
    template=(HERE/'expert.html').read_text(encoding='utf8')
    for evaluator in ['R1','R2']:
        mapping={}; cases=[]; rng.shuffle(sample)
        order=[0,1]*75; rng.shuffle(order)
        for j,(k,side) in enumerate(zip(sample,order),1):
            cid=evaluator+'-'+str(j).zfill(3); mapping[cid]=[k,side]
            cases.append({'case':cid,'question':a[k]['question'], 'outputs':[
                {'text':runs[i][k]['answer'],'titles':runs[i][k]['cited_titles']} for i in (side,1-side)]})
        key['reviews'][evaluator]=mapping
        save(out/f'Expert-{evaluator}.html', template.replace('STUDY_ID',key['study']).replace('/*PAYLOAD*/null',encode({'rater':evaluator,'cases':cases})))
    save(out/'private/key.json',encode(key))
    (out/'returns').mkdir()
    print('Created 28 allocations; 150 paired items per expert. No ratings collected.')


def archives(key, initial=False):
    runs=[]
    for name in RUNS:
        raw=(ARCHIVE/name).read_bytes()
        digest=hashlib.sha256(raw).hexdigest()
        if initial:key['hashes'][name]=digest
        require(key['hashes'].get(name)==digest,'Archived source drift: '+name)
        rows=[json.loads(s) for s in raw.decode('utf8').splitlines() if s.strip()]
        byid={r['id']:r for r in rows}
        require(len(byid)==len(rows)==594,'source IDs changed');runs.append(byid)
    return runs


def kappa(pairs):
    if not pairs:return None
    a,b=zip(*pairs)
    expected=sum(a.count(i)*b.count(j)*(i-j)**2 for i in range(3) for j in range(3))
    return 1-len(a)*sum((i-j)**2 for i,j in pairs)/expected if expected else None


def paired(values):
    if not values:return None
    result={'n':len(values),'mean_difference_pp':round(100*st.mean(values),3)}
    if len(values)>=2:
        rng=random.Random(523)
        bs=sorted(st.mean(rng.choices(values,k=len(values))) for _ in range(5000))
        result['percentile_bootstrap_95_pp']=[round(100*bs[k],3) for k in [124,4874]]
    return result


def describe(trials):
    if not trials:return None
    times=[t[10] for t in trials if not (t[8] or t[9])]
    fields=['source_accuracy','status_accuracy','joint_accuracy','timeout_rate','skip_rate']
    return dict(tasks=len(trials),submitted=len(times),
                submitted_median_seconds=st.median(times) if times else None,
                **{name:st.mean(row[i] for row in trials) for i,name in enumerate(fields,5)})


def unique_object(pairs):
    obj=dict(pairs)
    require(len(obj)==len(pairs),'Duplicate JSON key')
    return obj


def read_return(file):
    try:
        x=json.loads(file.read_text(encoding='utf-8-sig'),object_pairs_hook=unique_object)
        require(isinstance(x,dict) and isinstance(x.get('token'),str),'Missing code')
        return x
    except ValueError as exc:
        raise ValueError(file.name+': '+str(exc)) from exc


def preserve(path,content):
    if path.exists():
        require(path.read_bytes()==content.encode('utf8'),'Frozen review differs: '+path.name)
    else:save(path,content)


def adjudicate(out,key,a,b,diffs,third,marks):
    # Bind the shuffled, single-answer review to both original ratings and the study.
    digest=hashlib.sha256((encode(key)+marks).encode()).hexdigest()
    token='R3-'+digest[:16]
    folder=out/'private'/token
    result=dict(folder=token,answers=len(diffs),cells=sum(map(len,diffs.values())),
                state='pending' if diffs else 'not_required')
    require(third is None or (diffs and third['token']==token and third.get('final') is True),
            'Wrong or incomplete adjudication round')
    if not diffs:
        preserve(folder/'ratings.tsv',marks)
        return result
    runs=archives(key)
    order=list(diffs); random.Random(digest).shuffle(order)
    cases=[]; rows=[['case','item','run','dimension','R1','R2']]
    for j,(q,s) in enumerate(order,1):
        cid=f'C{j:03d}'
        item=runs[s][q]
        fields=diffs[q,s]
        cases.append(dict(case=cid,question=item['question'],fields=fields,
                     outputs=[dict(text=item['answer'],titles=item['cited_titles'])]))
        for f in fields:rows.append([cid,q,s,SCALE[f],a[q,s][f],b[q,s][f]])
    if third:
        data=third.get('scores')
        require(isinstance(data,dict) and set(data)=={c['case'] for c in cases},'Incorrect adjudication cases')
        grades=[]
        for c in cases:
            pair=data[c['case']]
            require(isinstance(pair,list) and len(pair)==1 and isinstance(pair[0],list)
                    and len(pair[0])==len(c['fields']) and
                    all(type(v) is int and v in [-1,0,1,2] for v in pair[0]),'Invalid adjudication grades')
            grades.extend(pair[0])
        result.update(state='returned',unassessable=grades.count(-1))
    else:
        require(not (folder/'decisions.tsv').exists(),'Final adjudication removed; reconcile sealed round')
    template=(HERE/'expert.html').read_text(encoding='utf8')
    html=template.replace('STUDY_ID',key['study']).replace('/*PAYLOAD*/null',encode(dict(rater=token,cases=cases)))
    preserve(folder/'ratings.tsv',marks)
    preserve(folder/'queue.tsv',table(rows))
    preserve(folder/'Expert-R3.html',html)
    if third:
        preserve(folder/'decisions.tsv',table([r+[v] for r,v in zip(rows,['R3']+grades,strict=True)]))
    return result


def analyse(out,monitor=False):
    key=json.loads((out/'private/key.json').read_text(encoding='utf8'))
    users=[]; raters={}; seen=set(); scores={}; banks=taskset()
    trial=[['participant','period','view','bank','item','source_ok','status_ok','joint_ok','timeout','skipped','seconds']]
    require((out/'returns').is_dir(),'Missing returns directory')
    resumed=0;third=None
    for file in sorted((out/'returns').glob('*.json')):
        x=read_return(file); token=x['token']
        require(x.get('study')==key['study'] and token not in seen, 'Wrong package or duplicate return: '+file.name)
        seen.add(token)
        if token in key['codes']:
            require(x.get('consent') is True and x.get('final',key['version']=='pilot-1') is True
                    and isinstance(x.get('rows'),list) and len(x['rows'])==8
                    and type(x.get('resumed',False)) is bool, 'Consent or incomplete response: '+file.name)
            resumed+=int(x.get('resumed',False))
            first,bank=key['codes'][token]; rates={'first':first}
            for period in [0,1]:
                data=banks[bank]; correct=[]
                for item,row in zip(data['targets'],x['rows'][4*period:4*period+4]):
                    require(isinstance(row,dict) and row.get('item')==item and row.get('view')==first
                            and row.get('bank')==bank, 'Wrong task order')
                    truth=next(r for r in data['rows'] if r['id']==item)
                    seconds=row.get('seconds'); reason=row.get('result')
                    require(type(seconds) in [int,float] and math.isfinite(seconds) and 0<=seconds<=120 and
                        reason in ['submitted','timeout','skip'] and (reason!='timeout' or seconds==120),'Bad timing or state')
                    for field in ['source','status']:
                        require((reason!='submitted' and row.get(field)=='') or
                                row.get(field) in [r[field] for r in data['rows']],'Bad option')
                    src=int(reason=='submitted' and row['source']==truth['source'])
                    status=int(reason=='submitted' and row['status']==truth['status'])
                    correct.append(src*status)
                    trial.append([token,period+1,first,bank,item,src,status,src*status,int(reason=='timeout'),int(reason=='skip'),seconds])
                rates[first]=st.mean(correct)
                first='split' if first=='together' else 'together';bank='Y' if bank=='X' else 'X'
            users.append(rates)
        elif token in key['reviews']:
            mapping=key['reviews'][token]
            require(x.get('final') is True and isinstance(x.get('scores'),dict)
                    and set(x['scores'])==set(mapping),'Incomplete expert form; use final export')
            raters[token]={}
            for cid,(k,side) in mapping.items():
                require(isinstance(x['scores'][cid],list) and len(x['scores'][cid])==2,'Incomplete pair')
                for slot in (0,1):
                    cell=x['scores'][cid][slot]
                    require(isinstance(cell,list) and len(cell)==len(SCALE) and all(type(v) is int and v in [-1,0,1,2] for v in cell),'Invalid grade')
                    raters[token][k,side^slot]=cell
        elif token.startswith('R3-'):require(third is None,'Duplicate adjudication');third=x
        else: raise ValueError('Unknown code')
    require(third is None or len(raters)==2,'Both primary returns required for adjudication')
    if monitor:
        return dict(version=key['version'],participant_allocations=len(key['codes']),
                    participant_returns=len(users),allocations_without_return=len(key['codes'])-len(users),
                    primary_expert_returns=len(raters),primary_experts_expected=len(key['reviews']),
                    adjudication_file_present=third is not None)
    summary={'study':key['study'],'participant_returns':len(users),'expert_returns':len(raters),
        'version':key['version'],'allocations_without_return':len(key['codes'])-len(users),
        'resumed_returns':resumed if key['version']=='pilot-2' else None,
        'by_view':{v:describe([r for r in trial[1:] if r[2]==v]) for v in ('split','together')},
        'by_first_view_descriptive_pp':{v:paired([u['together']-u['split'] for u in users if u['first']==v])
                                        for v in ('split','together')},
        'adjudication':None,
        'primary_together_minus_split':paired([u['together']-u['split'] for u in users]),
        'participant_means':{k:st.mean(u[k] for u in users) for k in ['together','split']} if users else None,
        'expert_agreement':None}
    if len(raters)==2:
        a,b=raters['R1'],raters['R2'];require(a.keys()==b.keys(),'Rating pair mismatch')
        diffs={}
        for j,field in enumerate(SCALE):
            pairs=[(a[k][j],b[k][j]) for k in a if min(a[k][j],b[k][j])>=0]
            scores[field]={'joint_n':len(pairs),'excluded':len(a)-len(pairs),
                'agreement':st.mean(i==v for i,v in pairs) if pairs else None,'weighted_kappa':kappa(pairs)}
            for k in a:
                if a[k][j]!=b[k][j] or a[k][j]==-1:diffs.setdefault(k,[]).append(j)
        summary['expert_agreement']=scores
        # One observation per question, averaging the two blinded full-credit indicators.
        changes=[]
        for q,side in a:
            if side!=0:continue
            vals=[[r[q,s][0] for s in (0,1)] for r in (a,b)]
            if all(min(v)>=0 for v in vals):
                changes.append(st.mean(int(v[1]==2)-int(v[0]==2) for v in vals))
        summary['expert_correctness_full_later_minus_baseline']=paired(changes)
        marks=[['id','run','rater',*SCALE]]
        for r in ('R1','R2'):
            items=raters[r]
            for k,v in items.items():marks.append([*k,r,*v])
        summary['adjudication']=adjudicate(out,key,a,b,diffs,third,table(marks))
    save(out/'private/trials.tsv',table(trial))
    save(out/'private/summary.json',json.dumps(summary,ensure_ascii=False,indent=2))
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['build','status','score']);parser.add_argument('folder',type=Path)
    args=parser.parse_args();p=args.folder.resolve()
    if args.action=='build':build(p)
    else:print(json.dumps(analyse(p,monitor=args.action=='status'),indent=2))
