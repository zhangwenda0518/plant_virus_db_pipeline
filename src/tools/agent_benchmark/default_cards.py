"""Default public-mode acceptance checks. No tool allow-list or planning overrides."""
import datetime
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

BASE='https://pvdp.cn/api/agent/chat'
ROOT=Path(__file__).resolve().parents[3]
REPORTS=Path(sys.argv[1]) if __name__=='__main__' and len(sys.argv)>1 else ROOT/'docs/reports'


def ask(case):
    index, question, stream, expected=case
    out=dict(question=question, stream=stream, utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), passed=False)
    start=time.monotonic()
    try:
        r=requests.post(BASE+('/stream' if stream else ''),json={'message':question},timeout=110)
        out['status']=r.status_code
        r.raise_for_status()
        if stream:
            events=[json.loads(line) for line in r.content.splitlines() if line.strip()]
            data=next(e['data'] for e in events if e.get('event')=='done')
        else:
            data=r.json()
        out.update({k:data.get(k) for k in ('model','answer','stopped','tool_calls','tool_errors','answer_mode')})
        out['tools']=[s.get('tool') for s in data.get('steps',[])]
        out['cards']=[(v.get('dataset'),len(v.get('rows',[]))) for v in data.get('presentation',[])]
        answer=(out.get('answer') or '').replace(',','').replace('，',' ').replace('*','')
        numbers=set(re.findall(r'(?<![0-9.])\d+(?:\.\d+)?(?![0-9])',answer))
        numbers={float(v) for v in numbers}
        ok=bool(answer.strip() and out.get('stopped')=='final' and not out.get('tool_errors'))
        if index<4:
            out['missing_numbers']=[v for v in expected if v not in numbers]
            ok=ok and not out['missing_numbers'] and out['tools']==['pvdp_dictionary'] and out.get('answer_mode')=='verified_counts'
            if index==1:ok=ok and '分母' in answer and (expected[0]-expected[1]) in numbers
            if index==2:ok=ok and '物种' in answer and '标签' in answer
            if index==3:ok=ok and '独立研究' in answer and '%' in answer
        else:
            ok=ok and 'pvdp_visual_evidence' in out['tools'] and all(any(ds==k and n for ds,n in out['cards']) for k in expected)
        out['passed']=ok
    except Exception as exc:
        out['error']=str(exc)[:160] or type(exc).__name__
    out['elapsed']=round(time.monotonic()-start,2)
    print(index+1,stream,out['passed'],out.get('tools'),out.get('error',''),out.get('missing_numbers',''),flush=True)
    return out


def main():
    previous=json.loads((REPORTS/'qa4.json').read_text(encoding='utf8'))
    qs=[r['question'] for r in previous['default']]
    counts=previous['independent']
    expected=[counts['year2020'][:5]+[round(counts['percent'],2)],counts['composite'][:2],
              [counts['names'][k] for k in ['rows','distinct','extra']],[counts['papers']['rows'],100,0]]
    cases=[(i,q,stream,expected[i]) for stream in (False,True) for i,q in enumerate(qs)]
    cases.append((4,'展示番茄斑萎病毒（TSWV）的症状图片和症状记录，保留原图图注与来源。',True,['gallery.photos','symptoms.table']))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(ask,cases))
    path=REPORTS/'agent-default-cards.json'
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(dict(baseline=counts,results=results),indent=2,ensure_ascii=False),encoding='utf8');tmp.replace(path)
    return int(not all(r['passed'] for r in results))


if __name__=='__main__':
    sys.exit(main())
