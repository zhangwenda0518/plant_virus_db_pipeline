"""A2: offline paired-source reading. Do not distribute this coordinator script."""
from pathlib import Path
import csv,io,json,re,sys,zipfile,hashlib,tempfile
D=Path(__file__).resolve().parent;priv=D/'private-A2'
HEADER=['edition','pair','role','item','choice','source']
KEY=('BS1','AS1','CS2','BS2','AS3','CS3','BS4','CS4')

def parse(p):
    with p.open(encoding='utf-8-sig',newline='') as f:r=list(csv.reader(f,delimiter='\t'))
    if len(r)!=9 or r[0]!=HEADER:raise ValueError('Expected eight complete items')
    ans=[]
    for index,row in enumerate(r[1:],1):
        if len(row)!=6 or row[:3]!=r[1][:3]:raise ValueError('Mixed or malformed block')
        edition,code,role,num,choice,source=row
        if edition!='A2' or not re.fullmatch('[0-9]{4}',code) or role not in ('human','agent') or num!=str(index) or choice not in ['A','B','C'] or source not in ['S1','S2','S3','S4']:raise ValueError('Invalid response')
        ans.append(choice+source)
    return code,role,ans

def score(folder):
    if not folder.is_dir():raise ValueError('Returns folder missing')
    groups={}
    for p in sorted(folder.iterdir()):
        if p.is_symlink() or p.suffix!='.tsv' or not p.is_file():raise ValueError('Expected only TSV responses')
        code,role,answers=parse(p);g=groups.setdefault(code,{})
        if role in g:raise ValueError('Duplicate return')
        g[role]=answers
    full=[x for x in groups.values() if len(x)==2]
    result={'edition':'A2','complete_pairs':len(full),'unmatched':len(groups)-len(full),'paired_results':None}
    if full:
        triples=[t for g in full for t in zip(g['human'],g['agent'],KEY,strict=True)]
        human=sum(h==k for h,a,k in triples);agent=sum(a==k for h,a,k in triples)
        result['paired_results']=dict(item_pairs=len(triples),human_joint=human,agent_joint=agent,agent_minus_human_pp=100*(agent-human)/len(triples),agreement=sum(h==a for h,a,k in triples),both_wrong_same=sum(h==a!=k for h,a,k in triples))
    return result

def make():
    priv.mkdir(exist_ok=True);(priv/'returns').mkdir(exist_ok=True)
    template=io.StringIO();w=csv.writer(template,delimiter='\t',lineterminator='\n');w.writerow(HEADER)
    for i in range(1,9):w.writerow(['A2','','',i,'',''])
    pack=D/'A2-reader-only.zip'
    if pack.exists():raise FileExistsError('Do not overwrite issued instruments')
    with zipfile.ZipFile(pack,'x') as z:
        z.write(D/'A2.md','A2.md');z.writestr('response.tsv',template.getvalue())
    (priv/'packet.sha256').open('x',encoding='utf8').write(hashlib.sha256(pack.read_bytes()).hexdigest())

def report():
    if hashlib.sha256((D/'A2-reader-only.zip').read_bytes()).hexdigest()!=(priv/'packet.sha256').read_text(encoding='utf8'):raise ValueError('Packet version changed')
    return score(priv/'returns')
if __name__=='__main__':
    if sys.argv[1:]==['prepare']:make()
    elif sys.argv[1:]!=['status']:raise ValueError('Use prepare once or status')
    print(json.dumps(report(),indent=2))
