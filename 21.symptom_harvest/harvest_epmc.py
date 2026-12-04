# -*- coding: utf-8 -*-
"""从 EuropePMC 开放全文（JATS XML）里抽症状句。

为什么单开这条通道：XML 是**出版方原文**，没有网页模板噪声，句子可逐字回溯到
`https://europepmc.org/article/PMC/<pmcid>`；这是继「本地 PDF + 页码」之后第二条
可点开核对的证据链，且覆盖的论文远比本地 3,799 篇多（EuPMC 里植物病毒文献数十万篇）。

用法：
    python harvest_epmc.py --tag epmc --shard 0/16
    python harvest_epmc.py --tag epmc --limit 5      # 冒烟
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, get, load_jsonl, append_jsonl, session  # noqa: E402
import reground as R  # noqa: E402
import finalize as F  # noqa: E402

BATCH = OUT.parent / 'batch' / 'all_uncovered.json'
BASE = 'https://www.ebi.ac.uk/europepmc/webservices/rest'
MAX_XML = 4
SYM_Q = '(symptom OR symptoms OR mottle OR mosaic OR necrosis OR chlorosis OR stunt OR streak)'
TAG_RE = re.compile(r'<[^>]+>')


def strip_xml(xml: str) -> str:
    """JATS XML → 纯文本（段落/题目各自成行，便于切句）。"""
    x = re.sub(r'<(ref-list|back|table-wrap|fig)\b.*?</\1>', ' ', xml, flags=re.S | re.I)
    x = re.sub(r'</(p|title|sec|caption|abstract)>', '\n\n', x, flags=re.I)
    x = re.sub(r'<xref\b[^>]*>.*?</xref>', '', x, flags=re.S | re.I)
    x = TAG_RE.sub(' ', x)
    x = (x.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
          .replace('&quot;', '"').replace('&apos;', "'").replace('&#x2019;', "'"))
    return re.sub(r'[ \t]+', ' ', x)


def paragraphs(xml: str) -> list:
    """按 JATS 段落切开——只有「同段落点名该病毒」的句子才可能被采纳。"""
    return [p.strip() for p in strip_xml(xml).split('\n\n') if len(p.strip()) >= 80]


def name_in_para(para: str, name: str, toks: list = ()) -> bool:
    """段落里必须出现**该病毒的完整名**（或去掉 virus 尾的名字短语）。

    不能用「名称里的实词」松匹配——Potato yellowing virus 会靠 yellowing 命中
    任何一段讲黄化的段落（实测把苹果 RAD 的症状算到了马铃薯头上）。
    """
    low = para.lower()
    if name.lower() in low:
        return True
    kp = F.keyphrase(name)
    return bool(kp) and kp in low


def search_pmc(name: str, sess, size: int = 6) -> list:
    q = '"%s" AND %s AND OPEN_ACCESS:y' % (name, SYM_Q)
    url = '%s/search?query=%s&format=json&pageSize=%d&resultType=lite' % (
        BASE, quote(q), size)
    try:
        r = get(url, sess=sess, timeout=40)
        d = r.json()
    except Exception:
        return []
    out = []
    for it in (d.get('resultList') or {}).get('result', []) or []:
        pm = it.get('pmcid')
        if pm and str(pm).startswith('PMC'):
            out.append({'pmcid': pm, 'id': it.get('id'),
                        'title': (it.get('title') or '').strip(),
                        'journal': it.get('journalTitle') or ''})
    return out


VNAME = re.compile(r"([A-Z][A-Za-z\\-]+(?:\\s+[a-z][A-Za-z\\-]+){0,5})\\s+(?:virus|viroid)")


def foreign_virus(sent: str, common: str) -> bool:
    """句子里是否点名了**别的**病毒（同段落里多病毒并列时，这类句子不能算给目标）。"""
    low = sent.lower()
    for m in VNAME.finditer(sent):
        if m.group(0).lower().strip() != common.lower().strip():
            return True
    return common.lower() not in low and bool(VNAME.search(sent))


def para_single_virus(para: str, common: str) -> bool:
    """段落里只点名了这一种病毒（含缩写）→ 段落级归属才可信。"""
    names = {m.group(0).lower().strip() for m in VNAME.finditer(para)}
    names = {n for n in names if n != common.lower()}
    if not names:
        return True
    acr = re.findall(r'\b[A-Z]{4,8}\b', para)
    return len(set(names)) <= 1 and len(set(acr)) <= 2


def fetch_xml(pmcid: str, sess) -> str:
    try:
        r = get('%s/%s/fullTextXML' % (BASE, pmcid), sess=sess, timeout=45)
        t = getattr(r, 'text', '') or ''
        return t if t.lstrip().startswith('<?xml') else ''
    except Exception:
        return ''


def harvest_one(common: str, sess) -> dict:
    hits = search_pmc(common, sess)
    toks = R.key_tokens(common)
    sents, evid, used = [], [], []
    for h in hits[:MAX_XML]:
        xml = fetch_xml(h['pmcid'], sess)
        if not xml:
            continue
        got = []
        for para in paragraphs(xml):
            if not name_in_para(para, common, toks):
                continue
            acr = None
            m = re.search(re.escape(common) + r'\s*\(([A-Z]{2,8})\)', para, re.I)
            if m:
                acr = m.group(1).upper()
            for g in R.page_sentences(para, (common,), toks, cap=3, win=len(para)):
                tier = g['tier']
                if tier != 'high':
                    # 段落里「名字 (缩写)」定义过缩写 → 句子用缩写点名也可采信
                    if acr and re.search(r'\b%s\b' % re.escape(acr), g['sentence']):
                        tier = 'high_acr'
                    else:
                        continue
                g = dict(g, tier=tier)
                got.append(g)
            if len(got) >= 4:
                break
        if not got:
            continue
        url = 'https://europepmc.org/article/PMC/%s' % h['pmcid']
        used.append(h['pmcid'])
        for g in got:
            if g['sentence'] in (s['sentence'] for s in sents):
                continue
            sents.append({'sentence': g['sentence'], 'tier': g['tier']})
            evid.append({'sentence': g['sentence'], 'url': url, 'site': 'europepmc.org',
                         'title': h['title'], 'via': 'epmc_xml', 'pmcid': h['pmcid'],
                         'tier': g['tier']})
        if len(sents) >= 6:
            break
    return {'virus': common, 'common': common, 'n_sentences': len(sents),
            'sentences': sents, 'evidence': evid, 'pmcids': used,
            'verified': bool(sents), 'channel': 'epmc_xml',
            'updated': time.strftime('%Y-%m-%dT%H:%M:%S')}


def load_batch(limit: int = 0) -> list:
    rows = json.loads(BATCH.read_text(encoding='utf-8'))
    names, seen = [], set()
    for r in rows:
        c = (r.get('common') or '').strip()
        if not c or c.lower() in seen:
            continue
        seen.add(c.lower())
        names.append(c)
    return names[:limit] if limit else names


def run(tag: str, shard: int, nshard: int, limit: int = 0, resume: bool = True) -> dict:
    dest = OUT / ('epmc_%s' % tag)
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / ('symptoms_%02d.jsonl' % shard)
    done = set()
    if resume and out.exists():
        for r in load_jsonl(out):
            if isinstance(r, dict) and r.get('virus'):
                done.add(r['virus'].lower())
    names = load_batch(limit)
    mine = [n for i, n in enumerate(names) if i % nshard == shard]
    todo = [n for n in mine if n.lower() not in done]
    print('分片 %d/%d：本片 %d 个，待跑 %d 个' % (shard, nshard, len(mine), len(todo)),
          flush=True)
    sess, t0, n_ok = session(), time.time(), 0
    for i, name in enumerate(todo, 1):
        try:
            row = harvest_one(name, sess)
        except Exception as exc:  # noqa: BLE001
            row = {'virus': name, 'common': name, 'n_sentences': 0, 'sentences': [],
                   'evidence': [], 'verified': False, 'channel': 'epmc_xml',
                   'error': str(exc)[:200]}
        append_jsonl(out, row)
        if row['n_sentences']:
            n_ok += 1
        if i % 10 == 0 or i == len(todo):
            el = time.time() - t0
            print('[%d/%d] %-46s sents=%2d ok=%d %.0fs eta=%.0fmin' % (
                i, len(todo), name[:46], row['n_sentences'], n_ok, el,
                el / max(i, 1) * (len(todo) - i) / 60), flush=True)
    return {'shard': shard, 'ran': len(todo), 'with_sentences': n_ok,
            'out': str(out)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', default='epmc')
    ap.add_argument('--shard', default='0/1')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--no-resume', action='store_true')
    a = ap.parse_args()
    i, n = (int(x) for x in a.shard.split('/'))
    res = run(a.tag, i, n, a.limit, not a.no_resume)
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
