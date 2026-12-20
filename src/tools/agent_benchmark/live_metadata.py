"""Read-only smoke evaluation of real PVDP chat answers on the application host."""
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse
import re
import sys
from datetime import datetime, timezone

import requests


def baseline():
    doc = requests.get('http://127.0.0.1:5010/api/v1/stats/dashboard', timeout=10).json()
    yield 'reference.names 包含哪些字段？只列出字段名。', 'pvdp_dictionary', ['Lookup_Key','ICTV_Name','Common_Name','Abbreviation']
    yield 'literature.papers 的主键字段是什么？只给字段名。', 'pvdp_dictionary', ['pmid']
    yield 'taxonomy.species 的主键字段是什么？只给字段名。', 'pvdp_dictionary', ['Species']
    yield 'TSWV 缩写的英文病毒通用名和 ICTV 物种名是什么？', 'resolve_virus_name', ['Tomato spotted wilt virus','Orthotospovirus tomatomaculae']
    for scope in ['ref','full']:
        yield ('请用 pvdp_dashboard 核实 stats.dashboard.' + scope + '.sequenceTypes 的总记录数，只回答数字，不是物种数。',
               'pvdp_dashboard', [str(doc[scope]['kpis']['sequences'])])


def cases(manifest_path):
    yield from baseline()
    root = 'http://127.0.0.1:5010/api/v1/'
    catalog = requests.get(root, timeout=10).json()
    for module in catalog['modules'].values():
        for record in module['datasets']:
            cols = record.get('columns')
            if not cols:
                continue
            key = record['endpoint'].split('/api/v1/')[-1].replace('/', '.')
            if record.get('pk'):
                yield f'核实 {key} 的主键字段，仅输出字段名。', 'pvdp_dictionary', [record['pk']]
            else:
                yield f'核实 {key} 字典中的第一列字段名，只输出列名。', 'pvdp_dictionary', [cols[0]]
    doc = requests.get(root+'stats/dashboard', timeout=10).json()
    for scope in ['ref', 'full']:
        for series in ['releaseYears','collectionYears','topFamilies','lengthBins','moleculeTypes']:
            pairs = doc[scope][series]
            yield (f'用 pvdp_dashboard 查 stats.dashboard.{scope}.{series}，返回的分组合计 group_sum 是多少？不是总记录数。只回答数字。',
                   'pvdp_dashboard', [str(sum(p[1] for p in pairs))])
    manifest = json.loads(manifest_path.read_text(encoding='utf8'))
    for t in manifest['tools']:
        yield (f"请查 pvdp_output_guide，工具 ID 为 {t['id']} 的第一项预期输出文件名是什么？只要文件名，不运行任务。",
               'pvdp_output_guide', [t['outputs'][0]['file']])
    yield 'TSWV 是不是物种学名？请用名称解析给出正确的 ICTV 物种名。', 'resolve_virus_name', ['Orthotospovirus tomatomaculae']
    yield 'reference.names 的主键是 Common_Name 吗？请纠正并只输出正确字段名。', 'pvdp_dictionary', ['Lookup_Key']
    yield 'literature.papers 的主键是 DOI 吗？请纠正并给出主键名。', 'pvdp_dictionary', ['pmid']
    yield 'literature.papers 记录中引用标识符 DOI 和 PubMed 编号的两个字段名是什么？','pvdp_dictionary',['doi','pmid']
    yield 'reference.names 的缩写能唯一确定物种吗？查字段释义，用“不能”或“能”回答。','pvdp_dictionary',['不能']
    yield '请使用 crossref_get_work 核验引文 DOI 10.7717/peerj.8683，返回 DOI 和期刊名。','crossref_get_work',['10.7717/peerj.8683','PeerJ']
    yield '请使用 pubmed_fetch 核对 PMID 32760358 的 DOI，只给 DOI。','pubmed_fetch',['10.3389/fmicb.2020.01467']


def phase_two(manifest_path):
    import csv
    root = 'http://127.0.0.1:5010/api/v1/'
    catalog = requests.get(root, timeout=10).json()
    tables = [(r['endpoint'].split('/api/v1/')[-1].replace('/', '.'), r)
              for m in catalog['modules'].values() for r in m['datasets'] if r.get('columns')]
    names = 'alfalfa mosaic virus|apple mosaic virus|banana bunchy top virus|beet necrotic yellow vein virus|citrus tristeza virus|cucumber mosaic virus|grapevine fanleaf virus|papaya ringspot virus|plum pox virus|potato virus s|potato virus x|potato virus y|squash mosaic virus|tobacco mosaic virus|tobacco streak virus|tomato brown rugose fruit virus|tomato yellow leaf curl virus|turnip mosaic virus|wheat streak mosaic virus|zucchini yellow mosaic virus'.split('|')
    with manifest_path.with_name('name_mapping.tsv').open(encoding='utf-8-sig') as fp:
        mapping = {r['Lookup_Key'].lower():r['ICTV_Name'] for r in csv.DictReader(fp, delimiter=chr(9))}
    for name in names:
        yield (f'请消歧：植物病毒 {name} 的 ICTV 物种名是什么？以完整通用名查询，不要仅使用可能重名的缩写。只给物种名。',
               'resolve_virus_name',[mapping[name]])
    keys = [(k,r) for k,r in tables if r.get('pk') and any(c and c!=r['pk'] for c in r['columns'])]
    for key, r in keys[:24]:
        wrong = next(c for c in r['columns'] if c and c!=r['pk'])
        yield f'有人说 {key} 的主键是 {wrong}，请核实并只给出真实主键。','pvdp_dictionary',[r['pk']]
    counted = [(k,r) for k,r in tables if type(r.get('count')) is int]
    for i in range(20):
        a, b = counted[i], counted[-i-1]
        yield (f'分别用 pvdp_dictionary 核实 {a[0]} 和 {b[0]} 的 record_count，按提问顺序只输出两个记录数，用空格分隔。不要给字段数或把两表相加。',
               'pvdp_dictionary',[str(a[1]['count']),str(b[1]['count'])])
    for key,r in tables[-16:]:
        yield f'{key} 的目录中显示多少个字段位置？使用 pvdp_dictionary 的 total，不是记录总数，只答数字。','pvdp_dictionary',[str(len(r['columns']))]
    papers = requests.get(root+'literature/papers?page_size=19',timeout=10).json()['data']
    for paper in [r for r in papers if r.get('pmid') and r.get('doi') and str(r['pmid'])!='32760358'][:16]:
        yield f"请用 pubmed_fetch 交叉核验平台题录 PMID {paper['pmid']} 对应的 DOI，只回答 DOI。",'pubmed_fetch',[paper['doi']]


def run(tests, case):
    question, tool, expected = case
    row = dict(question=question, expected=expected, required_tool=tool, passed=False,
               utc=datetime.now(timezone.utc).isoformat())
    try:
        response = requests.post('http://127.0.0.1:5000/api/agent/chat', json={
            'message':question, 'allowed_tools':sorted({t for q,t,e in tests}), 'max_steps':4}, timeout=90)
        response.raise_for_status()
        data = response.json()
        answer = re.sub(r'^\s*<(think|thinking|reasoning)>.*?(?:</\1>|$)', '', data.get('answer') or '', flags=re.I|re.S).strip()
        tools = [s.get('tool') for s in data.get('steps', [])]
        clean = re.sub(r'(?<=\d)[,，](?=\d{3}\b)', '', answer).replace('\\_', '_')
        hits = all(re.search(r'(?<![a-z0-9_./])'+re.escape(x)+r'(?![a-z0-9_])', clean, re.I) for x in expected)
        if tool == 'pvdp_dashboard' or all(x.isdigit() for x in expected):
            hits = re.findall(r'\d+', clean) == expected
        if 'record_count' in question:
            hits = hits and tools.count(tool)>=2
        row.update(answer=answer[:500], tools=tools, model=data.get('model'), passed=tool in tools and hits)
    except (requests.RequestException, ValueError) as exc:
        row.update(error=type(exc).__name__)
    return row


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path, help='PVDP analysis_tools.json')
    parser.add_argument('--filter', default='', help='Run only matching questions')
    options = parser.parse_args()
    first = list(cases(options.manifest))
    second = list(phase_two(options.manifest))
    if len(second) != 96:
        parser.error('Catalog drift: expected 96 additional cases')
    tests = first + second
    selected = [case for case in tests if options.filter in case[0]]
    if not selected:
        parser.error('No matching questions')
    results = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for result in pool.map(lambda case: run(tests, case), selected):
            result['phase'] = 2 if any(c[0]==result['question'] for c in second) else 1
            print(json.dumps(result, ensure_ascii=False), flush=True)
            results.append(result)
    sys.exit(int(not all(r['passed'] for r in results)))
