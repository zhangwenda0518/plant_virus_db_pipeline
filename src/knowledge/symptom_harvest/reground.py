# -*- coding: utf-8 -*-
"""回源重建症状描述：只保留「从我们真正抓下来的页面/PDF 原文里逐字切出来」的句子。

与旧版 harvest_symptoms.py 的区别：
- 旧版把 search 返回的 `snippet` 和 `summary` 都当原文（summary 是搜索侧生成的摘要，
  27% 的句子来自它，属于改写甚至杜撰）。本脚本**完全丢弃 summary**。
- 句子不再来自搜索摘要，而是：抓页面/PDF 正文 → 按句子切分 → 只留含症状词+器官词、
  且页面确实提到该病毒的句子 → 天然逐字可核对（verified=True）。
- snippet 句子仍保留在 `unverified` 列表里作参考，但不入库。

用法：
  python reground.py --tag rg --shard 0/16 --max-pages 4
  python reground.py --tag rgsmoke --top 20
产出：out/rg_<tag>/regrounded.jsonl, progress.json, summary.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, append_jsonl, load_jsonl, score_caption, session  # noqa: E402
import harvest_symptoms as H  # noqa: E402
import finalize as F  # noqa: E402

PDF_MAGIC = b'%PDF'
NON_TEXT = re.compile(r'\.(jpe?g|png|gif|zip|rar|xlsx?|docx?|pptx?|tif{1,2}|webp|mp4|svg)($|\?)', re.I)
SENT_SPLIT = re.compile(r'(?<=[.!?;])\s+(?=[A-Z(0-9"\'])|\n{2,}')
WS = re.compile(r'\s+')
MIN_LEN, MAX_LEN = 45, 380
# 网页导航/法律声明等版式垃圾（Camellia 那条 "Close Find out more RHS Home Gardening Advice…"）
BOILER = re.compile(r'\b(cookie|privacy policy|terms of use|sign in|log in|subscribe|newsletter|'
                    r'all rights reserved|shopping basket|add to cart|jump to|skip to|'
                    r'read more|click here|share this|follow us|contact us|site map|'
                    r'accept all|manage preferences)\b', re.I)
# 参考文献行、论文标题行、网页导航行：都不是症状陈述
CITE = re.compile(r'\b(19|20)\d{2}[a-z]?\)|et al\.|\bdoi:|\bpp?\.\s*\d+|\bvol\.\s*\d+', re.I)
TITLEISH = re.compile(r'^(molecular|identification|characteri[sz]|first report|occurrence|survey|'
                      r'detection|sequence|complete genome|genetic|phylog|diversity|distribution|'
                      r'epidemiolog|biological|host range|transmission|vector|screening|'
                      r'development of|comparative|analysis of|novel)\b', re.I)
CAP_WORD = re.compile(r'\b[A-Z][a-z]{2,}\b')
# 只算"具体症状词"，通用的 symptom/disease 不能单独作为证据
SPECIFIC_SYM = [w for w in __import__('common').SYMPTOM_WORDS if w not in ('symptom',)]


def norm(s: str) -> str:
    return WS.sub(' ', (s or '')).strip()


def fetch_text(url: str, sess, timeout: int = 45) -> tuple:
    """返回 (正文, 说明)。PDF 用 PyMuPDF 抽字。"""
    try:
        r = sess.get(url, timeout=timeout, allow_redirects=True)
    except Exception as e:
        return '', 'error:%s' % str(e)[:50]
    if r.status_code >= 400:
        return '', 'http%d' % r.status_code
    body = r.content or b''
    if len(body) < 500:
        return '', 'tiny:%d' % len(body)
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
    if len(html.strip()) < 200:      # 有些站 content-type 不是 text/html，curl 不解码
        for enc in ('utf-8', 'latin-1'):
            cand = body.decode(enc, 'ignore')
            if len(cand.strip()) > len(html.strip()):
                html = cand
                break
    txt = re.sub(r'<(script|style|noscript)[^>]*>.*?</\1>', ' ', html, flags=re.S | re.I)
    txt = re.sub(r'<(br|/p|/div|/li|/h[1-6]|/td|/tr)[^>]*>', '\n', txt, flags=re.I)
    txt = re.sub(r'<[^>]+>', ' ', txt)
    txt = (txt.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&#39;', "'")
              .replace('&quot;', '"').replace('&lt;', '<').replace('&gt;', '>'))
    if len(txt) < 400:
        return '', 'nohtml:%d' % len(txt)
    return txt, 'html'


def key_tokens(name: str) -> list:
    """病毒名里用于"页面确实提到它"的判别词（≥5 字符、非通用词）。"""
    toks = [t for t in re.split(r'[^A-Za-z]+', name.lower()) if len(t) >= 5 and t not in F.STOP]
    return toks[:4]


def name_mentions(text: str, name: str, toks: list) -> int:
    """页面对该病毒的提及次数：整名算 3 次，否则按判别词计。"""
    low = ' ' + WS.sub(' ', text.lower()) + ' '
    full = ' ' + WS.sub(' ', name.lower()) + ' '
    n = low.count(full) * 3
    if not n:
        n = sum(low.count(t) for t in toks) if toks else 0
    return n


def page_sentences(text: str, names: tuple, toks: list, cap: int = 8, win: int = 500) -> list:
    """从页面正文切出症状句（逐字），要求：句子所在上下文提到目标病毒、症状词判据通过。"""
    out, cursor, seen = [], 0, set()
    for raw in SENT_SPLIT.split(text):
        i = text.find(raw, cursor)
        if i >= 0:
            cursor = i + len(raw)
        s = norm(raw)
        if not (MIN_LEN <= len(s) <= MAX_LEN):
            continue
        if F.JUNK.search(s) or '|' in s or '\t' in s or BOILER.search(s):
            continue
        if CITE.search(s) or TITLEISH.match(s) or len(CAP_WORD.findall(s)) >= 6:
            continue
        two = [n for n in names if n]
        core = H._strip_name(s, two).lower()
        if core.count('virus') >= 2:
            continue
        if not any(w in core for w in SPECIFIC_SYM):   # 必须有具体症状词，光有 symptom 不算
            continue
        # 必须处在"病毒/病害/侵染"语境里，排除 "blister beetle" 这类非病害的巧合命中
        if not re.search(r'virus|viroid|disease|infect|symptom|strain\b|isolate', core):
            continue
        if H.NOISE_PAT.search(s):
            continue
        sc = score_caption(core)
        if not (sc['pos'] >= 1 and sc['part'] >= 1 and sc['hard_neg'] == 0 and sc['soft_neg'] <= 1):
            continue
        # 句子上下文必须提到目标病毒，避免把同页别的病毒的症状算进来
        ctx = text[max(0, i - win): i + len(raw) + win] if i >= 0 else s
        if name_mentions(ctx, names[0] if names else '', toks) < 1:
            continue
        k = ' '.join(re.findall(r'[a-z0-9]+', s.lower())[:10])   # 用前 10 词做指纹去重
        if k in seen:
            continue
        seen.add(k)
        # 句子级溯源强度：整名 > 判别词 > 仅上下文
        low = ' ' + s.lower() + ' '
        kp = F.keyphrase(names[0]) if names and names[0] else ''
        if kp and kp in low:
            tier = 'high'
        elif any(t in low for t in toks):
            tier = 'medium'
        else:
            tier = 'low'
        out.append({'sentence': s, 'tier': tier})
        if len(out) >= cap:
            break
    return out


def site_of(url: str) -> str:
    from urllib.parse import urlsplit
    try:
        return urlsplit(url).netloc.lower()
    except Exception:
        return ''


def reground_virus(common: str, ictv: str = '', rank: int = 0, score: int = 0,
                   max_pages: int = 4, max_sents: int = 8, timeout: int = 45) -> dict:
    sess = session()
    queries, results = [], []
    for q in H.build_queries(common, ictv):
        queries.append(q)
        try:
            d = H.post(H.SEARCH_URL, {'query': q, 'max_results': 8})
        except Exception:
            continue
        results.extend(d.get('results') or [])

    toks = key_tokens(ictv or common)
    names = (common, ictv)
    # 候选页：url 去重、排除图片/压缩包，标题里带判别词的优先
    cands, seen = [], set()
    for r in results:
        u = (r.get('url') or '').strip()
        if not u or u in seen or NON_TEXT.search(u):
            continue
        seen.add(u)
        t = (r.get('title') or '').lower()
        bias = sum(1 for k in toks if k in t)
        cands.append((bias, u, r.get('title') or '', r.get('snippet') or ''))
    cands.sort(key=lambda x: -x[0])

    sents, pages = [], []
    for bias, url, title, _snip in cands[:max_pages * 2]:
        if len(sents) >= max_sents:
            break
        if len(pages) >= max_pages:
            break
        txt, how = fetch_text(url, sess, timeout=timeout)
        men = name_mentions(txt, ictv or common, toks) if txt else 0
        got = []
        if txt and men >= 1:
            got = page_sentences(txt, names, toks, cap=max_sents - len(sents))
        pages.append({'url': url, 'fetch': how, 'chars': len(txt), 'mentions': men,
                      'k_sent': len(got)})
        for item in got:
            if len(sents) >= max_sents:
                break
            sents.append({'sentence': item['sentence'], 'url': url, 'site': site_of(url),
                          'title': title[:180], 'verified': True, 'tier': item['tier']})
    # snippet 句子：只留作参考，不入库
    unver = []
    for r in results:
        for piece in (r.get('snippet'),):
            for s in H.symptom_sentences(piece or '', limit=3, names=(common,)):
                unver.append({'sentence': s, 'url': r.get('url') or '', 'site': site_of(r.get('url') or ''),
                              'title': (r.get('title') or '')[:180], 'verified': False,
                              'tier': F.tier({'sentence': s, 'title': r.get('title') or '',
                                              'url': r.get('url') or ''}, F.toks(common),
                                             F.keyphrase(common))})
    return {'common': common, 'ictv': ictv, 'rank': rank, 'ref_records': score,
            'queries': queries, 'n_results': len(results),
            'sentences': sents, 'n_verified': len(sents),
            'unverified_snippet': unver[:6], 'n_unverified': len(unver),
            'pages': pages, 'harvested_at': datetime.now().isoformat(timespec='seconds')}


def run(tag: str, viruses: list, max_pages: int = 4, resume: bool = False,
        timeout: int = 45) -> dict:
    d = OUT / ('rg_' + tag)
    d.mkdir(parents=True, exist_ok=True)
    out = d / 'regrounded.jsonl'
    done = set()
    if resume and out.exists():
        done = {r.get('common') for r in load_jsonl(out) if isinstance(r, dict)}
    todo = [v for v in viruses if v['common'] not in done]
    print('回源重建：%d 个待跑（已跳过 %d 个），max_pages=%d' % (len(todo), len(done), max_pages),
          flush=True)
    t0 = time.time()
    ok = ver = 0
    for i, v in enumerate(todo, 1):
        try:
            rec = reground_virus(v['common'], v.get('ictv', ''), v.get('rank', 0),
                                 v.get('score', 0), max_pages=max_pages,
                                 timeout=timeout)
        except Exception as e:
            rec = {'common': v['common'], 'ictv': v.get('ictv', ''), 'rank': v.get('rank', 0),
                   'error': str(e)[:200], 'sentences': [], 'n_verified': 0}
        append_jsonl(out, rec)
        ok += 1
        if rec['n_verified']:
            ver += 1
        el = time.time() - t0
        rate = el / i
        if i % 5 == 0 or i == len(todo):
            prog = {'tag': tag, 'done': i, 'total': len(todo), 'with_verified': ver,
                    's_per_virus': round(rate, 1), 'eta_min': round(rate * (len(todo) - i) / 60, 1)}
            (d / 'progress.json').write_text(json.dumps(prog, ensure_ascii=False, indent=1),
                                             encoding='utf-8')
            print('[%d/%d] %-42s verified=%d %.0fs/个 eta=%.1fmin'
                  % (i, len(todo), v['common'][:42], rec['n_verified'], rate,
                     rate * (len(todo) - i) / 60), flush=True)
    st = {'tag': tag, 'viruses': ok, 'with_verified': ver,
          'pct': round(100.0 * ver / max(ok, 1), 1)}
    (d / 'summary.json').write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(st, ensure_ascii=False, indent=1))
    return st


def load_batch(top: int = 0, path: str = '') -> list:
    p = (Path(path) if path else
         Path(__file__).resolve().parent / 'batch' / 'all_uncovered.json')
    vs = json.loads(p.read_text(encoding='utf-8'))
    vs.sort(key=lambda v: -(v.get('score') or 0))
    return vs[:top] if top else vs


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', default='rg')
    ap.add_argument('--shard', default='')
    ap.add_argument('--top', type=int, default=0)
    ap.add_argument('--max-pages', type=int, default=4)
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--batch-file', default='')
    ap.add_argument('--timeout', type=int, default=45)
    a = ap.parse_args()
    vs = load_batch(a.top, a.batch_file)
    if a.shard:
        i, n = (int(x) for x in a.shard.split('/'))
        vs = [v for j, v in enumerate(vs) if j % n == i]
    run(a.tag, vs, max_pages=a.max_pages, resume=a.resume, timeout=a.timeout)
