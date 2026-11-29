# -*- coding: utf-8 -*-
"""把「可核对」症状证据渲染成一份能点开原文核对的人工复核页。

每条给出：病毒名 / 句子 / 证据等级 / 来源（网页 URL 或本地 PDF+页码）/ 命中次数。
同时导出「被剔除的旧记录」清单，说明为什么不可信。

用法：
  python render_verified_review.py            # 抽 60 条渲染 out/verified/review.html
  python render_verified_review.py --all      # 全量渲染
"""
from __future__ import annotations

import argparse
import html
import json
import random
from pathlib import Path

WORK = Path(__file__).resolve().parent
OUT = WORK / 'out' / 'verified'

GRADE_NOTE = {
    'A_pdf': '本地论文 PDF + 页码，可直接翻到该页',
    'A_epmc': 'EuropePMC 开放全文，句子逐字来自正文',
    'B_web_high': '句子本身点名该病毒，且逐字来自抓下来的网页',
    'C_web_ctx': '句子逐字来自网页，病毒名出现在同段前后 500 字内',
    'C_web_page': '句子逐字来自网页，病毒名出现在该页标题',
}


def card(it: dict) -> str:
    ev = it['evidence'][0]
    src = ev.get('url') or ''
    if ev.get('pdf'):
        link = '本地 PDF：%s 第 %s 页' % (html.escape(ev['pdf']), ev.get('page'))
    else:
        short = src if len(src) <= 90 else src[:87] + '…'
        link = '<a href="%s" target="_blank" rel="noopener">%s</a>' % (
            html.escape(src), html.escape(short))
    tags = '、'.join(it.get('symptoms_zh') or []) or '（无中文标签）'
    sents = it.get('symptom_sentences') or []
    body = ''.join('<li>%s</li>' % html.escape(s) for s in sents[1:])
    more = ('<ul class="more">%s</ul>' % body) if body else ''
    return (
        '<div class="card g-%s">'
        '<div class="h"><span class="v">%s</span>'
        '<span class="b b-%s">%s</span></div>'
        '<div class="kv"><b>症状标签</b> %s</div>'
        '<div class="kv"><b>原文句子</b><blockquote>%s</blockquote></div>'
        '<div class="kv"><b>出处</b> %s <span class="site">%s</span></div>'
        '%s'
        '</div>'
    ) % (it['grade'], html.escape(it['common']),
         it['grade'].split('_')[0], it['grade'],
         html.escape(tags), html.escape(sents[0] if sents else ''),
         link, html.escape(str(ev.get('site') or '')), more)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--n', type=int, default=60)
    a = ap.parse_args()

    rows = [json.loads(x) for x in (OUT / 'verified.jsonl').open(encoding='utf-8')]
    if not a.all and len(rows) > a.n:
        random.seed(20251026)
        rows = random.sample(rows, a.n)
    rows.sort(key=lambda r: r['grade'])
    cnt = {}
    for r in rows:
        cnt[r['grade']] = cnt.get(r['grade'], 0) + 1
    legend = ''.join('<li><b>%s</b>（%d 条）：%s</li>' % (g, c, GRADE_NOTE.get(g, ''))
                     for g, c in sorted(cnt.items()))
    doc = """<!doctype html><html lang="zh"><meta charset="utf-8">
<title>症状证据复核</title>
<style>
body{font:15px/1.6 -apple-system,"Microsoft YaHei",sans-serif;margin:24px auto;max-width:900px;color:#222}
h1{font-size:20px;margin:0 0 6px}.sub{color:#666;font-size:13px;margin-bottom:18px}
.legend{background:#f6f7f9;border-radius:8px;padding:10px 16px;font-size:13px;margin-bottom:18px}
.card{border:1px solid #e3e5e8;border-radius:10px;padding:12px 14px;margin:10px 0}
.card .h{display:flex;gap:10px;align-items:baseline}
.v{font-weight:600}.b{font-size:11px;padding:2px 7px;border-radius:999px;background:#eef}
.b-A{background:#e5f5e9;color:#1d6b32}.b-B{background:#e8f0fd;color:#1c4fa1}
.b-C{background:#fdf3e2;color:#8a5a12}
.kv{margin-top:6px;font-size:13px}.kv b{color:#555;font-weight:600;margin-right:6px}
blockquote{margin:4px 0;padding:6px 10px;background:#fafafa;border-left:3px solid #d7dbe0;font-size:14px}
.site{color:#888;font-size:12px;margin-left:6px}
.more{margin:4px 0 0 0;color:#555;font-size:13px}
a{color:#1a5fb4}
</style>
<h1>症状描述：可核对证据复核页</h1>
<div class="sub">共 %d 条（每条都能点开原文/PDF 页码核对）。等级说明：A=本地 PDF 页码，B=句子自带病毒名，C=句子逐字来自网页、病毒名在同段或标题。</div>
<div class="legend"><ul>%s</ul></div>
%s
</html>""" % (len(rows), legend, '\n'.join(card(r) for r in rows))
    p = OUT / 'review.html'
    p.write_text(doc, encoding='utf-8')
    print('wrote', p, 'cards', len(rows), cnt)


if __name__ == '__main__':
    main()
