"""Real abstract excerpts: proposed labels are NOT human gold until separately adjudicated."""
import json
import sys
from pathlib import Path
from evidence_challenge import check

PAPERS = {
    '41531170': ('The PVD contained 3,353 virus species and 9,010 virus-plant host interactions, more than double the amounts reported in previous studies.', [
        ('PVD 记录了3353种病毒。','支持'),
        ('9010 是这份摘要报告的病毒物种数。','矛盾'),
        ('这些关联来自9010次独立实验。','证据不足'),
        ('The abstract reports more interactions than species.','支持'),
        ('上述数字等于今天PVDP的统计值。','证据不足'),
        ('报告的关联数低于此前研究。','矛盾')]),
    '16381892': ('DPVweb (http://www.dpvweb.net/) provides a central source of information about viruses, viroids and satellites of plants, fungi and protozoa.', [
        ('DPVweb 涵盖类病毒资料。','支持'),
        ('DPVweb 仅包含植物相关资料。','矛盾'),
        ('该条目给出了DPVweb的数据库总记录数。','证据不足'),
        ('DPVweb also covers fungi.','支持'),
        ('该平台不收录卫星类资料。','矛盾'),
        ('DPVweb 比 PVD 多收录500种。','证据不足')])
}

def cases():
    for pmid,(excerpt,questions) in PAPERS.items():
        for i,(claim,label) in enumerate(questions):
            yield dict(id=pmid+'-'+str(i+1),pmid=pmid,url='https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/',
                       excerpt=excerpt,claim=claim,proposed=label,reviewer='',verdict='',strength='',rationale='')

def evaluate(row):
    gold=bool(row['reviewer'].strip() and row['rationale'].strip() and row['verdict'] in ('支持','矛盾','证据不足')
              and row['strength'] in ('直接','间接','不足'))
    result=check((row['excerpt'],row['claim'],row['verdict'] if gold else row['proposed']))
    result.update(id=row['id'],pmid=row['pmid'],human_reviewed=gold)
    if gold:
        result['passed']=result['passed'] and result.get('answer',{}).get('strength')==row['strength']
    return result

if __name__=='__main__':
    rows=list(cases())
    if '--export' in sys.argv:
        print(json.dumps(rows,ensure_ascii=False,indent=2))
    else:
        if len(sys.argv)>1:
            reviewed=json.loads(Path(sys.argv[1]).read_text(encoding='utf8'))
            if len(reviewed)!=len(rows) or any(a[k]!=b[k] for a,b in zip(rows,reviewed) for k in ('id','pmid','claim','excerpt','proposed')):
                raise ValueError('Review file does not match frozen cases')
            rows=reviewed
        for row in rows:
            print(json.dumps(evaluate(row),ensure_ascii=False),flush=True)
