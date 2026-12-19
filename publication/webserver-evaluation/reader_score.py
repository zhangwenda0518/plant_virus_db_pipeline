"""Score ONLY a separately administered metadata task. No automated participants."""
import csv, json, re, sys
from pathlib import Path

KEY=['BA','CC','AB','CD','BE','AF','BG','CH']
HEADER=['form','block','role','question','choice','source']

def parse(path):
    with path.open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.reader(f,delimiter='\t'))
    if not rows or rows[0]!=HEADER or len(rows)!=len(KEY)+1:
        raise ValueError('Wrong form length or header')
    answers=[]
    for n,row in enumerate(rows[1:],1):
        if len(row)!=6:raise ValueError('Wrong column count')
        form,block,role,q,c,s=row
        if (form!='A1' or row[:3]!=rows[1][:3] or role not in ('human','agent')
                or not re.fullmatch('[0-9]{4}',block) or q!=str(n)
                or c not in list('ABC') or s not in list('ABCDEFGH')):
            raise ValueError('Invalid or incomplete form')
        answers.append(c+s)
    return block,role,answers

def score(folder):
    if not folder.is_dir():raise ValueError('Select the dedicated return folder')
    groups={}
    for f in folder.glob('*.tsv'):
        b,r,answers=parse(f)
        group=groups.setdefault(b,{})
        if r in group:raise ValueError('Duplicate role in one block')
        group[r]=answers
    full=[g for g in groups.values() if len(g)==2]
    summary=dict(blocks=len(groups),paired_blocks=len(full),incomplete=len(groups)-len(full),
                 descriptive_by_pair=None)
    if full:
        summary['descriptive_by_pair']=[]
        for b,g in sorted(groups.items()):
            if len(g)!=2:continue
            triples=list(zip(g['human'],g['agent'],KEY,strict=True))
            summary['descriptive_by_pair'].append(dict(block=b,items=len(triples),
              human_joint_correct=sum(h==k for h,a,k in triples),
              agent_joint_correct=sum(a==k for h,a,k in triples),
              exact_agreement=sum(h==a for h,a,k in triples),
              both_joint_correct=sum(h==a==k for h,a,k in triples),
              same_wrong=sum(h==a!=k for h,a,k in triples)))
    return summary

if __name__=='__main__':print(json.dumps(score(Path(sys.argv[1])),indent=2))
