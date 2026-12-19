# -*- coding: utf-8 -*-
"""核对症状句是否真的出现在来源页面上（逐字/近似）。

背景：采集时句子既取自 search 的 `snippet`，也取自 `summary`（后者是搜索侧生成的摘要，
不一定是原文）。本脚本抽样回源抓页面/PDF，检查句子是否能在原文里找到。

用法：python audit_grounding.py [--n 150] [--workers 8] [--tag audit]
产出：out/grounding_audit/audit_<tag>.jsonl  + summary.json
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, append_jsonl, load_jsonl, session  # noqa: E402

MERGED = OUT / 'sym_merged'
AUD = OUT / 'grounding_audit'
SP = re.compile(r'[^a-z0-9]+')
PDF_MAGIC = b'%PDF'


def norm(s: str) -> str:
    return ' ' + SP.sub(' ', (s or '').lower()).strip() + ' '


def tokens(s: str) -> list:
    return [t for t in norm(s).strip().split() if t]


def match_kind(sent: str, text: str) -> tuple:
    """返回 (判定, 命中词数)。exact/partial/weak/none"""
    ns = norm(sent).strip()
    nt = norm(text)
    if len(ns) >= 40 and (' ' + ns + ' ') in nt:
        return 'exact', len(ns.split())
    toks = tokens(sent)
    if len(toks) >= 14:
        # 逐窗滑动：找句子中能整段命中的最长窗口
        best = 0
        for size in (14, 12, 10, 8):
            for i in range(0, max(len(toks) - size + 1, 1)):
                w = ' ' + ' '.join(toks[i:i + size]) + ' '
                if w in nt:
                    best = max(best, size)
            if best:
                break
        if best >= 10:
            return 'partial', best
        if best >= 8:
            return 'weak', best
        return 'none', best
    # 短句：要求整句命中
    return ('exact' if (' ' + ns + ' ') in nt else 'none'), len(toks)


def page_text(url: str, sess) -> tuple:
    """抓 URL，返回 (文本, 状态说明)。PDF 用 PyMuPDF 抽正文。"""
    try:
        r = sess.get(url, timeout=60, allow_redirects=True)
    except Exception as e:
        return '', 'error:%s' % str(e)[:60]
    if r.status_code >= 400:
        return '', 'http%d' % r.status_code
    body = r.content or b''
    if body[:5] == PDF_MAGIC or url.lower().split('?')[0].endswith('.pdf'):
        try:
            import fitz
            doc = fitz.open(stream=body, filetype='pdf')
            txt = '\n'.join(p.get_text() for p in doc)
            doc.close()
            return txt, 'pdf'
        except Exception as e:
            return '', 'pdferr:%s' % str(e)[:40]
    html = r.text or ''
    # 简单去标签
    txt = re.sub(r'<(script|style)[^>]*>.*?</\1>', ' ', html, flags=re.S | re.I)
    txt = re.sub(r'<[^>]+>', ' ', txt)
    txt = (txt.replace('&nbsp;', ' ').replace('&amp;', '&')
              .replace('&#39;', "'").replace('&quot;', '"'))
    return txt, 'html'


def one(job: dict, sess) -> dict:
    txt, how = page_text(job['url'], sess)
    kind, hit = (-1, 0) if not txt else match_kind(job['sentence'], txt)
    return {**job, 'fetch': how, 'chars': len(txt), 'match': kind, 'hit_tokens': hit}


def build_jobs(rows: list, n: int) -> list:
    """按置信度分层抽样，每条记录取 2 个不同 URL。"""
    random.seed(23)
    jobs = []
    for tier, k in (('high', n // 2), ('medium', n // 2)):
        pool = [r for r in rows if r.get('confidence') == tier and r.get('evidence')]
        for r in random.sample(pool, min(k, len(pool))):
            seen = set()
            for e in r['evidence']:
                u = e.get('url') or ''
                if not u or u in seen:
                    continue
                seen.add(u)
                jobs.append({'virus': r['common'], 'confidence': tier,
                             'sentence': e['sentence'], 'url': u,
                             'site': e.get('site')})
                break
    return jobs


def main(n: int = 150, workers: int = 8, tag: str = 'audit') -> dict:
    AUD.mkdir(parents=True, exist_ok=True)
    rows = [r for r in load_jsonl(MERGED / 'symptoms_final.jsonl')
            if isinstance(r, dict) and r.get('symptom_sentences')]
    jobs = build_jobs(rows, n)
    print('抽样 %d 条（%d 个病毒），%d 并发' % (len(jobs), len({j['virus'] for j in jobs}), workers),
          flush=True)
    local = threading.local()

    def work(j):
        if not hasattr(local, 's'):
            local.s = session()
        return one(j, local.s)

    out = AUD / ('audit_%s.jsonl' % tag)
    if out.exists():
        out.unlink()
    done = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, r in enumerate(ex.map(work, jobs), 1):
            done.append(r)
            append_jsonl(out, r)
            if i % 20 == 0:
                print('  %d/%d' % (i, len(jobs)), flush=True)
    ok = [r for r in done if r['chars'] > 0]
    kinds = Counter(r['match'] for r in done)
    per_site = Counter()
    for r in done:
        if r['chars'] > 0:
            per_site[(r['site'], r['match'] in ('exact', 'partial'))] += 1
    st = {'n': len(done), 'reachable': len(ok), 'reachable_pct': round(100.0 * len(ok) / max(len(done), 1), 1),
          'match': dict(kinds),
          'verbatim_pct_of_reachable': round(100.0 * (kinds['exact'] + kinds['partial']) / max(len(ok), 1), 1),
          'verbatim_pct_of_all': round(100.0 * (kinds['exact'] + kinds['partial']) / max(len(done), 1), 1),
          'by_fetch': dict(Counter(r['fetch'] for r in done))}
    (AUD / ('summary_%s.json' % tag)).write_text(json.dumps(st, ensure_ascii=False, indent=1),
                                                encoding='utf-8')
    print(json.dumps(st, ensure_ascii=False, indent=1))
    return st


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--n', type=int, default=150)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--tag', default='audit')
    a = ap.parse_args()
    main(a.n, a.workers, a.tag)
