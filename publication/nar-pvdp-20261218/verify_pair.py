"""Check aggregate arithmetic for the PVDP paired QA report. Standard library, offline."""
import json,csv,math
from pathlib import Path


def verify(folder):
    doc=json.loads((folder/'qa-study-20261218.json').read_bytes())
    with (folder/'qa-study-20261218.csv').open(encoding='utf8',newline='') as f:rows=list(csv.DictReader(f))
    if len(rows)!=2 or [r['outcome'] for r in rows]!=['full_credit','citation_anchor']:raise ValueError('Outcomes missing or duplicated')
    for r in rows:
        o=r['outcome']; m=doc[o]; n=int(r['n'])
        if doc['n']!=n or n<=0:raise ValueError('Invalid total')
        a,b,c,d=[int(r[k]) for k in ('both','gained','lost','neither')]
        if min(a,b,c,d)<0 or a+b+c+d!=n:raise ValueError('Not a paired table')
        p=min(1.0,2*sum(math.comb(b+c,k) for k in range(min(b,c)+1))/2**(b+c))
        expected=dict(both=a,gained=b,lost=c,neither=d,earlier=a+c,later=a+b,change_pp=round(100*(b-c)/n,4),exact_two_sided_mcnemar=p)
        for k,v in expected.items():
            if m[k]!=v or float(r[k])!=v:raise ValueError('Mismatch: '+o+'/'+k)
        print(o,n,'pairs',f'{100*(b-c)/n:+.2f} pp',f'P={p:.5g}')

if __name__=='__main__':verify(Path(__file__).resolve().parent)
