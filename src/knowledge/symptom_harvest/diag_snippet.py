# -*- coding: utf-8 -*-
"""诊断：已入库的症状句，到底来自 search 的 snippet（原文摘录）还是 summary（搜索侧摘要）。

对抽样的病毒重新发同样的查询，把已入库句子与返回的 snippet / summary 做归一化匹配，
得到「snippet 来源 / summary 来源 / 两者都不是」的比例。

用法：python diag_snippet.py [--n 30] [--workers 6]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, append_jsonl, load_jsonl  # noqa: E402
import harvest_symptoms as H  # noqa: E402

SP = re.compile(r'[^a-z0-9]+')


def norm(s: str) -> str:
    return ' ' + SP.sub(' ', (s or '').lower()).strip() + ' '


def contains(hay: str, needle: str) -> bool:
    """短串包含：整句命中或连续 10 词窗口命中。"""
    nh, nn = norm(hay), norm(needle).strip()
    if not nn or len(nn) < 20:
        return False
    if (' ' + nn + ' ') in nh:
        return True
    toks = nn.split()
    for size in (14, 12, 10):
        for i in range(0, max(len(toks) - size + 1, 1)):
            if (' ' + ' '.join(toks[i:i + size]) + ' ') in nh:
                return True
    return False


def one(row: dict) -> dict:
    sess = None
    try:
        sess = H.session() if hasattr(H, 'session') else __import__('common').session()
    except Exception:
        from common import session as _s
        sess = _s()
    snips, sums = [], []
    for q in H.build_queries(row['common'], row.get('ictv')):
        try:
            d = H.post(H.SEARCH_URL, {'query': q, 'max_results': 8})
        except Exception:
            continue
        for r in (d.get('results') or []):
            if r.get('snippet'):
                snips.append(r['snippet'])
            if r.get('summary'):
                sums.append(r['summary'])
    out = {'virus': row['common'], 'rank': row.get('rank'),
           'n_sent': len(row.get('symptom_sentences') or []),
           'from_snippet': 0, 'from_summary': 0, 'from_neither': 0,
           'n_snip': len(snips), 'n_sum': len(sums)}
    for e in (row.get('evidence') or []):
        s = e.get('sentence') or ''
        if any(contains(x, s) for x in snips):
            out['from_snippet'] += 1
        elif any(contains(x, s) for x in sums):
            out['from_summary'] += 1
        else:
            out['from_neither'] += 1
    return out


def main(n: int = 30, workers: int = 6) -> dict:
    rows = [r for r in load_jsonl(OUT / 'sym_merged' / 'symptoms_final.jsonl')
            if isinstance(r, dict) and r.get('symptom_sentences')]
    rows.sort(key=lambda r: r.get('rank') or 10 ** 6)
    pick = rows[:n]
    print('诊断 %d 个（取最靠前的）' % len(pick), flush=True)
    res = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, r in enumerate(ex.map(one, pick), 1):
            res.append(r)
            if i % 5 == 0:
                print('  %d/%d' % (i, len(pick)), flush=True)
    tot = Counter()
    for r in res:
        for k in ('from_snippet', 'from_summary', 'from_neither', 'n_sent'):
            tot[k] += r[k]
    st = {'viruses': len(res), 'sentences': tot['n_sent'],
          'snippet': tot['from_snippet'], 'summary': tot['from_summary'],
          'neither': tot['from_neither'],
          'pct_snippet': round(100.0 * tot['from_snippet'] / max(tot['n_sent'], 1), 1),
          'pct_summary': round(100.0 * tot['from_summary'] / max(tot['n_sent'], 1), 1),
          'pct_neither': round(100.0 * tot['from_neither'] / max(tot['n_sent'], 1), 1)}
    (OUT / 'grounding_audit').mkdir(parents=True, exist_ok=True)
    (OUT / 'grounding_audit' / 'diag_snippet.json').write_text(
        json.dumps({'summary': st, 'rows': res}, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(st, ensure_ascii=False, indent=1))
    return st


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--n', type=int, default=30)
    ap.add_argument('--workers', type=int, default=6)
    a = ap.parse_args()
    main(a.n, a.workers)
