# -*- coding: utf-8 -*-
"""DeepSeek Search/Fetch → 每个病毒的症状描述（英文句子 + 逐句来源）。

接口（复用 src/tools/coverage_audit/supplement/deepseek_search.py 验证过的）：
  POST https://api.deepseek.com/v1/tools/search  {"query": ..., "max_results": N}
  POST https://api.deepseek.com/v1/tools/fetch   {"url": ...}
鉴权 Bearer <DEEPSEEK_API_KEY>；2026-11-01 前免费。

产出 out/sym_<tag>/symptoms.jsonl：每个病毒一条
  {common, ictv, queries, n_results, sources[], fetched[], symptom_sentences[],
   evidence[{sentence, url, site, title, via}], error, harvested_at}

用法：
  # 全量（按 ref_records 降序），4 个分片并行
  python harvest_symptoms.py --tag full1 --batch --shard 0/4 --resume
  python harvest_symptoms.py --tag full2 --batch --shard 1/4 --resume
  ...
  # 只跑某几个
  python harvest_symptoms.py --tag pilot --viruses "A|B"
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HOST_PART_WORDS, SYMPTOM_WORDS, append_jsonl, load_jsonl  # noqa: E402

ROOT = Path(r'D:\桌面\C-host_classify\plant_virus_db_pipeline')
OUT = Path(__file__).resolve().parent / 'out'
BATCH = Path(__file__).resolve().parent / 'batch/all_uncovered.json'
SEARCH_URL = 'https://api.deepseek.com/v1/tools/search'
FETCH_URL = 'https://api.deepseek.com/v1/tools/fetch'
SENT_SPLIT = re.compile(r'(?<=[.!?])\s+(?=[A-Z(])')
FETCH_SKIP = re.compile(r'\.(pdf|zip|jpg|png|xlsx|docx?)($|\?)', re.I)


def api_key() -> str:
    """Return the DeepSeek key from the environment.

    Never ship a fallback literal: a public repository is a public key.
    Fail closed so a missing key cannot silently spend someone else's quota.
    """
    key = os.environ.get('DEEPSEEK_API_KEY', '').strip()
    if not key:
        raise SystemExit('DEEPSEEK_API_KEY is not set; refusing to call the paid API')
    return key


def post(url: str, payload: dict, timeout: int = 90, retries: int = 3) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    last = ''
    for i in range(retries):
        req = urllib.request.Request(
            url, data=data, method='POST',
            headers={'Authorization': 'Bearer ' + api_key(),
                     'Content-Type': 'application/json',
                     'User-Agent': 'plant-virus-symptom-harvest/1.1'})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode('utf-8', errors='replace'))
        except urllib.error.HTTPError as e:
            body = e.read().decode('utf-8', errors='replace')[:300]
            last = 'HTTP %s: %s' % (e.code, body)
            if e.code in (401, 402):
                raise SystemExit('DeepSeek key/余额问题: ' + last)
            if e.code in (408, 429, 500, 502, 503, 504):
                time.sleep(1.5 * (i + 1))
                continue
            raise RuntimeError(last)
        except Exception as e:  # noqa: BLE001
            last = str(e)
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(last)


def build_queries(common: str, ictv: str) -> list:
    names = [n for n in (common, ictv) if n]
    base = names[0]
    qs = []
    for tail in ('symptoms leaves mosaic chlorosis',
                 'symptom description host range',
                 'first report symptoms leaves field'):
        q = '"%s" %s' % (base, tail)
        if len(q) > 128:
            q = q[:128]
        qs.append(q)
    return qs


NOISE_PAT = re.compile(r'<|>|#|\||\{|\}\[|\]\(|http|www\.|cookie|subscribe|all rights reserved'
                       r'|first report of|for the first time|abstract|keywords?[:.]'
                       r'|sequence identity|species demarcation|nucleotide|accession no'
                       r'|phylogen|isolate[sd]?\b|genome organization|open reading frame', re.I)
# 任何"…… virus/viroid"的组合名（含别的病毒名）都要从句子里抹掉，
# 否则 "Tomato mosaic leaf curl virus ToMLCV Venezuela" 这类表行会靠名字里的
# mosaic/leaf/curl 混过症状词判据。
VIRUS_NAME_PAT = re.compile(r'\b(?:[A-Za-z][\w\-\u00c0-\u024f]*\s+){0,5}'
                            r'(?:virus|viroid|satellite)\b[^\s.,;)]*', re.I)
ABBREV_PAT = re.compile(r'\b[A-Z]{1,3}[A-Za-z]{0,4}V(?:d)?\b|\b[A-Z]{2,6}\d{3,}\b')


def _strip_name(s: str, names) -> str:
    """先删显式病毒名，再删所有 "* virus/viroid" 组合名和缩写/登录号。"""
    out = s
    for n in names:
        if n and len(n) > 5:
            out = re.sub(re.escape(n), ' ', out, flags=re.I)
            short = n.rsplit(' ', 1)[0]          # 去掉结尾 virus/viroid
            if len(short) > 8:
                out = re.sub(re.escape(short), ' ', out, flags=re.I)
    out = VIRUS_NAME_PAT.sub(' ', out)
    out = ABBREV_PAT.sub(' ', out)
    return out


def symptom_sentences(text: str, limit: int = 8, names=()) -> list:
    t = re.sub(r'\s+', ' ', text or '')
    out, seen = [], set()
    for s in SENT_SPLIT.split(t):
        s = s.strip(' .;:•-')
        if not (45 <= len(s) <= 380):
            continue
        if NOISE_PAT.search(s):
            continue
        core = _strip_name(s, names).lower()
        if core.count('virus') >= 2:            # 罗列型句子
            continue
        sym = [w for w in SYMPTOM_WORDS if w in core]
        part = [w for w in HOST_PART_WORDS if w in core]
        if not sym or not part:
            continue
        if len(sym) + len(part) < 2:            # 太弱：只有一个词命中
            continue
        if sum(c.isdigit() for c in s) > len(s) * 0.12:   # 表行/登录号堆
            continue
        k = s.lower()[:70]
        if k in seen:
            continue
        seen.add(k)
        out.append(s)
        if len(out) >= limit:
            break
    return out


def harvest_virus(common: str, ictv: str, fetches: int = 2) -> dict:
    queries = build_queries(common, ictv)
    names = tuple(n for n in (common, ictv) if n)
    results, evidence, used = [], [], []
    for q in queries:
        try:
            d = post(SEARCH_URL, {'query': q, 'max_results': 8})
        except Exception as e:  # noqa: BLE001
            return {'common': common, 'ictv': ictv, 'queries': queries,
                    'error': str(e)[:200], 'n_results': 0,
                    'symptom_sentences': [], 'evidence': [], 'sources': [], 'fetched': [],
                    'harvested_at': datetime.now().isoformat(timespec='seconds')}
        rs = d.get('results') or []
        results.extend(rs)
        for r in rs:
            for piece in (r.get('snippet'), r.get('summary')):
                if piece:
                    for s in symptom_sentences(piece, limit=3, names=names):
                        evidence.append({'sentence': s, 'url': r.get('url') or '',
                                         'site': r.get('site_name') or '',
                                         'title': (r.get('title') or '')[:160],
                                         'via': 'search_snippet'})
        time.sleep(0.25)
    # 取最相关的前 N 个可抓页面，补全文症状句
    cand = [r for r in results if (r.get('url') or '') and not FETCH_SKIP.search(r['url'])]
    cand.sort(key=lambda r: -float(r.get('rerank_score') or 0))
    for r in cand[:fetches]:
        u = r['url']
        try:
            page = post(FETCH_URL, {'url': u})
        except Exception:  # noqa: BLE001
            continue
        body = page.get('content') or page.get('text') or page.get('markdown') or ''
        if isinstance(body, dict):
            body = body.get('content') or ''
        got = symptom_sentences(body, limit=8, names=names)
        if got:
            for s in got:
                evidence.append({'sentence': s, 'url': u,
                                 'site': r.get('site_name') or '',
                                 'title': (r.get('title') or '')[:160],
                                 'via': 'page_fetch'})
            used.append(u)
        time.sleep(0.25)
    # 去重保序（保留第一次出现的来源）
    uniq, seen = [], set()
    for e in evidence:
        k = e['sentence'].lower()[:70]
        if k in seen:
            continue
        seen.add(k)
        uniq.append(e)
    uniq = uniq[:14]
    return {
        'common': common, 'ictv': ictv, 'queries': queries,
        'n_results': len(results),
        'sources': [{'url': r.get('url'), 'title': (r.get('title') or '')[:160],
                     'site': r.get('site_name'),
                     'rerank': r.get('rerank_score')} for r in results[:10]],
        'fetched': used,
        'symptom_sentences': [e['sentence'] for e in uniq],
        'evidence': uniq,
        'error': '',
        'harvested_at': datetime.now().isoformat(timespec='seconds'),
    }


def load_uncovered(limit: int = 0) -> list:
    rows = json.loads(BATCH.read_text(encoding='utf-8')) if BATCH.exists() else []
    out = []
    for r in rows:
        name = (r.get('common') or '').strip()
        if not name:
            continue
        out.append({'rank': r.get('rank'), 'score': r.get('score', 0),
                    'ictv': r.get('ictv') or '', 'common': name})
        if limit and len(out) >= limit:
            break
    return out


def done_keys() -> set:
    """已成功抓到症状句的病毒（跨所有 sym_* 目录），用于续跑。"""
    keys = set()
    for p in OUT.glob('sym_*/symptoms.jsonl'):
        for r in load_jsonl(p):
            if isinstance(r, dict) and r.get('common') and r.get('symptom_sentences'):
                keys.add(r['common'].lower().strip())
    return keys


def run(tag: str, viruses: list, fetches: int = 2, resume: bool = False) -> dict:
    d = OUT / ('sym_' + tag)
    d.mkdir(parents=True, exist_ok=True)
    man = d / 'symptoms.jsonl'
    skip = done_keys() if resume else set()
    todo = [v for v in viruses if v['common'].lower().strip() not in skip]
    t0 = time.time()
    n_ok = n_sent = n_err = done = 0
    print(' 分片待跑 %d 个（已跳过 %d 个），fetches=%d' % (len(todo), len(viruses) - len(todo), fetches),
          flush=True)
    for i, v in enumerate(todo, 1):
        rec = harvest_virus(v['common'], v['ictv'], fetches=fetches)
        rec['rank'] = v.get('rank')
        rec['ref_records'] = v.get('score')
        append_jsonl(man, rec)
        n_sent += len(rec['symptom_sentences'])
        n_ok += bool(rec['symptom_sentences'])
        n_err += bool(rec.get('error'))
        done = i
        el = time.time() - t0
        rate = el / max(i, 1)
        print('[%d/%d] %-44s results=%2d sents=%2d %.0fs eta=%.0fmin'
              % (i, len(todo), v['common'][:44], rec['n_results'],
                 len(rec['symptom_sentences']), el, rate * (len(todo) - i) / 60), flush=True)
        if i % 10 == 0:
            prog = {'tag': tag, 'done': done, 'total': len(todo), 'ok': n_ok, 'errors': n_err,
                    'sentences': n_sent, 'seconds': round(el, 1),
                    'rate_s_per_virus': round(rate, 2),
                    'eta_min': round(rate * (len(todo) - i) / 60, 1),
                    'updated': datetime.now().isoformat(timespec='seconds')}
            (d / 'progress.json').write_text(json.dumps(prog, ensure_ascii=False, indent=1),
                                             encoding='utf-8')
    summary = {'tag': tag, 'viruses': len(todo), 'with_sentences': n_ok, 'errors': n_err,
               'sentences': n_sent, 'seconds': round(time.time() - t0, 1)}
    (d / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                    encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return summary


if __name__ == '__main__':
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', default='pilot')
    ap.add_argument('--viruses', default='', help='"Name A|Name B"')
    ap.add_argument('--batch', action='store_true', help='用 batch/all_uncovered.json 全量')
    ap.add_argument('--batch-file', default='', help='自定义批次 json（[{common,ictv,rank,score}]）')
    ap.add_argument('--auto', type=int, default=0, help='从缺口表取前 N 个')
    ap.add_argument('--shard', default='', help='i/n，如 0/4')
    ap.add_argument('--fetches', type=int, default=2)
    ap.add_argument('--resume', action='store_true')
    a = ap.parse_args()
    vs = []
    if a.viruses:
        for part in a.viruses.split('|'):
            part = part.strip()
            if part:
                vs.append({'common': part, 'ictv': ''})
    n = a.auto or (10 ** 9 if a.batch else 0)
    if n:
        vs.extend(load_uncovered(limit=n if a.auto else 0))
    if a.batch_file:
        rows = json.loads(Path(a.batch_file).read_text(encoding='utf-8'))
        for r in rows:
            name = (r.get('common') or '').strip()
            if name:
                vs.append({'rank': r.get('rank'), 'score': r.get('score', 0),
                           'ictv': r.get('ictv') or '', 'common': name})
    if a.shard:
        i, tot = (int(x) for x in a.shard.split('/'))
        vs = [v for j, v in enumerate(vs) if j % tot == i]
    run(a.tag, vs, fetches=a.fetches, resume=a.resume)
