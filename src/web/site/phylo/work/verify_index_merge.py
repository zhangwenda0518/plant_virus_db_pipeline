#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
验收首页「两张 phylo 卡片合并为一张」（方案 A）。

判据（全部用真浏览器的实际渲染结果，不看源码字面）：
  ① Analysis Tools 一节恰好 6 张卡（原来 7 张），且 `.sub` 块只有 1 个；
  ② 新卡里恰好 2 个子链接，href 分别指向 /phylo/ 与 /phylo/molecular/；
  ③ 两个子链接**可见且可点**（有非零尺寸、能跳到目标页并 200）；
  ④ 切到中文后，两个子链接的标签变成「分类学树」「ICTV 分子树」，卡标题变「病毒进化关系」；
  ⑤ 全页无 JS 报错、无 404；
  ⑥ 顺带回归：/phylo/molecular/ 与 /phylo/molecular/families/ 仍能正常渲染（数据换了）。

用法：
    python verify_index_merge.py
"""
import functools
import http.server
import os
import socketserver
import threading

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.normpath(os.path.join(HERE, '..', '..'))          # src/web/site/

SUBS_JS = """() => {
  var card = document.querySelector('.card .sub');
  if (!card) return null;
  var box = card.closest('.card');
  return {
    subs: Array.prototype.map.call(card.querySelectorAll('a'), function (a) {
      var r = a.getBoundingClientRect();
      var sp = a.querySelector('span');
      return {href: a.getAttribute('href'), text: a.textContent.trim(),
              label: sp ? sp.textContent.trim() : '',
              w: Math.round(r.width), h: Math.round(r.height), y: Math.round(r.top)};
    }),
    cardH: Math.round(box.getBoundingClientRect().height),
    title: box.querySelector('h3').textContent.trim()
  };
}"""

# 本地跑时必然 404：这是**服务器端定时生成**的文件，本机没有。
# 已实测线上 HTTP 200 / 185 B，故不算失败（见报告）。
LOCAL_ONLY_404 = '/reference/data/site_stats.json'

COUNTS_JS = """() => {
  var secs = document.querySelectorAll('.sec');
  var out = [];
  for (var i = 0; i < secs.length; i++) {
    var g = secs[i].nextElementSibling;
    out.push({sec: secs[i].textContent.trim(),
              cards: g ? g.querySelectorAll(':scope > .card, :scope > a.card').length : -1});
  }
  return out;
}"""


def main():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=DOCS)
    httpd = socketserver.TCPServer(('127.0.0.1', 0), handler)
    httpd.allow_reuse_address = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = 'http://127.0.0.1:%d' % port
    print('serving %s at %s\n' % (DOCS, base))

    results = []
    errors, bad = [], []

    with sync_playwright() as pw:
        br = pw.chromium.launch()
        pg = br.new_page(viewport={'width': 1440, 'height': 1000})
        pg.on('pageerror', lambda e: errors.append('pageerror: %s' % e))
        # 「Failed to load resource」这类 console 错误与上面的 HTTP 状态检查重复，
        # 且消息里不带 URL，没法按文件排除 —— 统一交给 HTTP 层判（已排除本地才缺的那个）。
        pg.on('console', lambda m: errors.append('console.%s: %s' % (m.type, m.text))
              if m.type == 'error' and 'Failed to load resource' not in m.text else None)
        pg.on('response', lambda r: bad.append('%d %s' % (r.status, r.url))
              if r.status >= 400 and LOCAL_ONLY_404 not in r.url else None)

        pg.goto(base + '/', wait_until='domcontentloaded')
        pg.wait_for_timeout(600)

        # ── ① 各节卡片数 ────────────────────────────────────
        counts = pg.evaluate(COUNTS_JS)
        print('=== 各节卡片数 ===')
        for c in counts:
            print('  %-42s %d' % (c['sec'][:42], c['cards']))
        at = [c for c in counts if 'Analysis Tools' in c['sec']]
        results.append(('Analysis Tools = 6 张卡', len(at) == 1 and at[0]['cards'] == 6,
                        at[0]['cards'] if at else None))

        # ── ② 合并卡的子链接 ────────────────────────────────
        info = pg.evaluate(SUBS_JS)
        print('\n=== 合并卡 ===')
        if not info:
            results.append(('找到 .sub 块', False, None))
        else:
            print('  标题: %s   卡高: %d px' % (info['title'], info['cardH']))
            for s in info['subs']:
                print('   - href=%-22s %dx%d @y=%d  «%s»'
                      % (s['href'], s['w'], s['h'], s['y'], s['text']))
            hrefs = [s['href'] for s in info['subs']]
            results.append(('恰好 2 个子链接', len(info['subs']) == 2, len(info['subs'])))
            results.append(('/phylo/ 链接在', '/phylo/' in hrefs, hrefs))
            results.append(('/phylo/molecular/ 链接在', '/phylo/molecular/' in hrefs, hrefs))
            vis = all(s['w'] > 40 and s['h'] > 18 for s in info['subs'])
            results.append(('两个子链接可见(有尺寸)', vis,
                            [(s['w'], s['h']) for s in info['subs']]))
            stacked = (info['subs'][0]['y'] != info['subs'][1]['y'])
            results.append(('两个子链接上下排布', stacked,
                            [s['y'] for s in info['subs']]))

        # ── ③ 点得到、跳得通 ────────────────────────────────
        print('\n=== 子链接可达性 ===')
        for href in ('/phylo/', '/phylo/molecular/'):
            resp = pg.goto(base + href, wait_until='domcontentloaded')
            ok = resp is not None and resp.status == 200
            title = pg.title()
            print('  %-22s status=%s  title=%s' % (href, resp.status if resp else '?', title[:50]))
            results.append(('可达 %s' % href, ok, resp.status if resp else None))

        # ── ④ 中文切换 ──────────────────────────────────────
        pg.goto(base + '/', wait_until='domcontentloaded')
        pg.evaluate("() => localStorage.setItem('pvdb_lang','zh')")
        pg.reload(wait_until='domcontentloaded')
        pg.wait_for_timeout(500)
        zh = pg.evaluate(SUBS_JS)
        print('\n=== 中文态 ===')
        if zh:
            print('  标题: %s' % zh['title'])
            for s in zh['subs']:
                print('   - «%s»' % s['label'])
            results.append(('卡标题已译', zh['title'] == '病毒进化关系', zh['title']))
            labels = [s['label'] for s in zh['subs']]
            results.append(('子链接标签已译',
                            labels == ['分类学树', 'ICTV 分子树'], labels))
        else:
            results.append(('中文态找到 .sub', False, None))
        pg.evaluate("() => localStorage.setItem('pvdb_lang','en')")

        # ── ⑤ 回归：换了数据产物后，两个数据驱动页仍正常 ────
        print('\n=== 回归：分子树页与按科索引页 ===')
        CHIPS_JS = """() => ({
          fam: document.getElementById('s-fam').textContent,
          tree: document.getElementById('s-tree').textContent,
          leaf: document.getElementById('s-leaf').textContent
        })"""
        pg.goto(base + '/phylo/molecular/', wait_until='domcontentloaded')
        pg.wait_for_function(
            "() => { var b=document.getElementById('s-leaf'); return b && b.textContent !== '\\u2013'; }",
            timeout=20000)
        ch = pg.evaluate(CHIPS_JS)
        print('  /phylo/molecular/ chips: fam=%s tree=%s leaf=%s' % (ch['fam'], ch['tree'], ch['leaf']))
        results.append(('分子页 25 科', ch['fam'] == '25', ch['fam']))
        results.append(('分子页 38 棵', ch['tree'] == '38', ch['tree']))
        results.append(('分子页 3,341 序列', ch['leaf'] == '3,341', ch['leaf']))

        resp = pg.goto(base + '/phylo/molecular/families/', wait_until='domcontentloaded')
        pg.wait_for_timeout(1200)
        ncards = pg.evaluate("() => document.querySelectorAll('.card[data-fam]').length")
        print('  /phylo/molecular/families/ status=%s  卡片=%s' % (resp.status, ncards))
        results.append(('按科索引页可达', resp.status == 200, resp.status))
        results.append(('按科索引 25 张卡', ncards == 25, ncards))

        # ── ⑤ 截图 ──────────────────────────────────────────
        pg.goto(base + '/', wait_until='domcontentloaded')
        pg.wait_for_timeout(600)
        # 只截 Analysis Tools 那一行，便于肉眼看合并卡
        el = pg.query_selector('xpath=//div[@class="sec"][contains(.,"Analysis Tools")]/following-sibling::div[1]')
        shot = os.path.join(HERE, 'index_merge_analysis_tools.png')
        if el:
            el.screenshot(path=shot)
            print('\n截图: %s' % shot)
        pg.screenshot(path=os.path.join(HERE, 'index_merge_full.png'), full_page=True)

        br.close()

    # ── 结果 ────────────────────────────────────────────────
    print('\n' + '=' * 62)
    print('%-38s %s' % ('判据', '结果'))
    print('=' * 62)
    allok = True
    for name, good, extra in results:
        print('%-38s %s%s' % (name, 'PASS' if good else '**FAIL**',
                              '' if good else '   (%s)' % (extra,)))
        allok = allok and good
    print('-' * 62)
    print('JS 报错 : %s' % (errors if errors else '无'))
    print('HTTP>=400: %s' % (bad if bad else '无'))
    allok = allok and not errors and not bad
    print('\n结果：%s' % ('PASS' if allok else 'FAIL'))
    return 0 if allok else 1


if __name__ == '__main__':
    raise SystemExit(main())
