"""Live PVDP research questions checked against independent API totals."""
import json
import re
import requests
from concurrent.futures import ThreadPoolExecutor

BASE='http://127.0.0.1:5000/api/agent/'

def cases():
    def counts(name):
        return requests.get(BASE+'counts/'+name,timeout=10).json()['counts']
    names=counts('reference.names')
    papers=counts('literature.papers')
    regulations=counts('regulatory.status')
    yield '请查 reference.names 全表统计，按 ICTV_Name 去重后不同标签数以及超出的重复行数是多少？不要当作全平台病毒物种数。按顺序给两个数字。',[names['distinct'],names['duplicates']]
    yield '分别查 literature.papers 与 regulatory.status 的 full_counts，按顺序给出不同 PMID 和不同 status_id 的数量，不能把两者相加。',[papers['distinct'],regulations['distinct']]
    yield '请查 literature.papers 的 full_counts，给出完整率的分母与缺失 PMID 的记录数，按顺序列出数字。',[papers['denominator'],papers['missing']]
    yield '根据全表统计，reference.names 记录总数比不同 ICTV_Name 标签数多多少行？只答差值。',[names['rows']-names['distinct']]
    yield '核查 taxonomy.vmr 的 full_counts。没有声明键时可以把行数直接当成去重后的实体数吗？只回答不能或可以。',['不能']
    yield '请用 pvdp_dictionary cross-check 全表统计：reference.names 与 literature.papers 是否使用同一个去重字段？只列出两表统计实际采用的键名。',['ICTV_Name','pmid']

def run(pair):
    q,expected=pair
    d=requests.post(BASE+'chat',json={'message':q,'allowed_tools':['pvdp_dictionary'],'max_steps':5},timeout=75).json()
    text=d.get('answer','').replace(',','')
    tools=[s['tool'] for s in d.get('steps',[]) if not s.get('is_error')]
    pattern='.*?'.join((r'(?<![0-9])'+str(v)+r'(?![0-9])') if isinstance(v,int) else re.escape(v) for v in expected)
    return dict(question=q,expected=expected,answer=text[:700],tools=tools,model=d.get('model'),passed=bool(tools and re.search(pattern,text,re.S|re.I)))

if __name__=='__main__':
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(run,cases()))
    for result in results:print(json.dumps(result,ensure_ascii=False))
    raise SystemExit(int(not all(x['passed'] for x in results)))