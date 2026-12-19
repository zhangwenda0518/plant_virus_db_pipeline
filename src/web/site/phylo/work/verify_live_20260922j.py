#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""线上复核 2026-09-22j 的 4 项修复（HTTP 字节比对 + 真浏览器）。

判据：
  A. 6 个文件经 nginx 取回的字节与本地 md5 一致；
  B. 首页 Analysis Tools 恰好 6 张卡，合并卡有 2 个子链接且 href 正确；
  C. /phylo/molecular/ 的 chips = 25 科 / 38 棵 / **3,341** 序列；
  D. 同一页面上，用户截图那棵树 **Alphaflexiviridae|Fig3 交叉数 = 0**（修复前是 45）；
  E. /phylo/molecular/families/ 可达且 25 张卡；
  F. 无 JS 报错。

用法：
    python verify_live_20260922j.py
"""
import hashlib
import os
import sys
from urllib.parse import quote
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "..", '..', '..', '..'))
BASE = 'http://39.106.101.94'

# (本地相对路径, URL 路径, 是否应由 nginx 提供)
# 注：nginx 的 plant-virus.conf **只有 `location = /`（精确匹配）**，没有 `location /` 前缀块，
# 所以「根目录下的其它文件」根本没被映射：
#   · `/index.html` 匹配不到任何 location → 落到 nginx 编译期默认 root
#     （/usr/share/nginx/html），返回的是发行版自带的 Apache 测试页 —— **与文件内容无关**；
#   · `/README.md` 同理 404（根级只显式映射了 favicon / robots.txt / sitemap.xml / i18n.js）。
# 两者都是**既有的路由缺口**，不是本次改动引入的。故首页按 `/` 校验，README 按「不上网」校验。
FILES = [
    ('src/web/site/index.html', '/', True),
    ('src/web/site/README.md', '/README.md', False),
    ('src/web/site/phylo/README.md', '/phylo/README.md', True),
    ('src/web/site/phylo/molecular/index.html', '/phylo/molecular/index.html', True),
    ('src/web/site/phylo/molecular_trees.json', '/phylo/molecular_trees.json', True),
    ('src/web/site/phylo/molecular/families/family_index.json',
     '/phylo/molecular/families/family_index.json', True),
]

TREE_URL = ('/phylo/molecular/index.html?family=%s&tree=%s'
            % (quote('Alphaflexiviridae'), quote('Alphaflexiviridae|Fig3', safe='')))

GRAB = """() => {
  var el = document.getElementById('chart');
  var inst = window.echarts.getInstanceByDom(el);
  return inst.getOption().series[0].data.map(function (d) { return d.coords; });
}"""

CHIPS = """() => ({
  fam: document.getElementById('s-fam').textContent,
  tree: document.getElementById('s-tree').textContent,
  leaf: document.getElementById('s-leaf').textContent
})"""

CARDS = """() => {
  var secs = document.querySelectorAll('.sec');
  for (var i = 0; i < secs.length; i++) {
    if (secs[i].textContent.indexOf('Analysis Tools') >= 0) {
      var g = secs[i].nextElementSibling;
      return g.querySelectorAll(':scope > .card, :scope > a.card').length;
    }
  }
  return -1;
}"""

SUBS = """() => {
  var c = document.querySelector('.card .sub');
  if (!c) return null;
  return Array.prototype.map.call(c.querySelectorAll('a'), function (a) {
    var r = a.getBoundingClientRect();
    return {href: a.getAttribute('href'), w: Math.round(r.width), h: Math.round(r.height)};
  });
}"""

EPS = 1e-6


def crossings(coords_list):
    hs, vs = [], []
    for cs in coords_list:
        (x0, y0), (x1, y1), (x2, y2) = cs
        for (ax, ay), (bx, by) in (((x0, y0), (x1, y1)), ((x1, y1), (x2, y2))):
            if abs(ay - by) < EPS and abs(ax - bx) > EPS:
                hs.append((ay, min(ax, bx), max(ax, bx)))
            elif abs(ax - bx) < EPS and abs(ay - by) > EPS:
                vs.append((ax, min(ay, by), max(ay, by)))
    n = 0
    for (hy, hx1, hx2) in hs:
        for (vx, vy1, vy2) in vs:
            if hx1 + EPS < vx < hx2 - EPS and vy1 + EPS < hy < vy2 - EPS:
                n += 1
    return n


def main():
    results = []

    # ── A. HTTP 字节比对 ────────────────────────────────────
    print('=== A. HTTP 取回字节 vs 本地 ===')
    for rel, url, served in FILES:
        lp = os.path.join(ROOT, rel)
        lh = hashlib.md5(open(lp, 'rb').read()).hexdigest()
        req = Request(BASE + url, headers={'Accept-Encoding': 'identity',
                                          'User-Agent': 'pvdb-verify'})
        try:
            with urlopen(req, timeout=40) as r:
                body = r.read()
                code = r.status
        except Exception as e:                                   # noqa: BLE001
            if served:
                print('  %-46s ERROR %s' % (url, e))
                results.append(('HTTP %s' % url, False, str(e)))
            else:
                print('  %-46s 不上网(预期) %s' % (url, e))
                results.append(('不上网(既有路由缺口) %s' % url,
                                '404' in str(e) or '403' in str(e), str(e)))
            continue
        rh = hashlib.md5(body).hexdigest()
        if served:
            good = (rh == lh and code == 200)
            print('  %-46s HTTP %d  %6d B  %s' % (url, code, len(body),
                                                  'MATCH' if good else '**MISMATCH** %s' % rh))
            results.append(('HTTP 字节一致 %s' % url, good, rh))
        else:
            print('  %-46s HTTP %d  %6d B  (预期不该被提供)' % (url, code, len(body)))
            results.append(('不该被提供 %s' % url, code != 200, code))

    # ── A2. 记录既有的路由缺口（不计入成败，只作证据）────────
    print('\n=== A2. 既有路由缺口（与本次改动无关，仅记录）===')
    try:
        with urlopen(Request(BASE + '/index.html', headers={'User-Agent': 'pvdb-verify'}),
                     timeout=30) as r:
            body = r.read().decode('utf-8', 'replace')
            is_stock = 'HTTP Server Test Page' in body or 'apache' in body.lower()
            print('  /index.html -> HTTP %d, %d B, 发行版自带测试页=%s'
                  % (r.status, len(body), is_stock))
            print('     （nginx 无 `location /` 前缀块，只有 `location = /`；'
                  '该请求匹配不到 location，落到默认 root）')
    except Exception as e:                                       # noqa: BLE001
        print('  /index.html -> %s' % e)

    # ── B~F. 真浏览器 ───────────────────────────────────────
    errors = []
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        pg = br.new_page(viewport={'width': 1440, 'height': 1000})
        pg.on('pageerror', lambda e: errors.append('pageerror: %s' % e))
        pg.on('console', lambda m: errors.append('console: %s' % m.text)
              if m.type == 'error' and 'Failed to load resource' not in m.text else None)

        print('\n=== B. 首页 ===')
        pg.goto(BASE + '/', wait_until='domcontentloaded')
        pg.wait_for_timeout(800)
        n = pg.evaluate(CARDS)
        subs = pg.evaluate(SUBS)
        print('  Analysis Tools 卡片数 = %s' % n)
        print('  子链接 = %s' % subs)
        results.append(('首页 Analysis Tools = 6', n == 6, n))
        hrefs = [s['href'] for s in subs] if subs else []
        results.append(('子链接 2 个且 href 正确',
                        len(hrefs) == 2 and '/phylo/' in hrefs and '/phylo/molecular/' in hrefs,
                        hrefs))
        results.append(('子链接可见',
                        bool(subs) and all(s['w'] > 40 and s['h'] > 18 for s in subs), subs))

        print('\n=== C+D. /phylo/molecular/ ===')
        pg.goto(BASE + '/phylo/molecular/', wait_until='domcontentloaded')
        pg.wait_for_function(
            "() => { var b=document.getElementById('s-leaf'); return b && b.textContent !== '\\u2013'; }",
            timeout=30000)
        ch = pg.evaluate(CHIPS)
        print('  chips: fam=%s tree=%s leaf=%s' % (ch['fam'], ch['tree'], ch['leaf']))
        results.append(('分子页 25 科', ch['fam'] == '25', ch['fam']))
        results.append(('分子页 38 棵', ch['tree'] == '38', ch['tree']))
        results.append(('分子页 3,341 序列', ch['leaf'] == '3,341', ch['leaf']))

        pg.goto(BASE + TREE_URL, wait_until='domcontentloaded')
        pg.wait_for_function(
            "() => { var el=document.getElementById('chart');"
            " var i=window.echarts && window.echarts.getInstanceByDom(el);"
            " return !!(i && i.getOption().series && i.getOption().series[0].data.length); }",
            timeout=30000)
        pg.wait_for_timeout(1200)
        coords = pg.evaluate(GRAB)
        nc = crossings(coords)
        print('  Alphaflexiviridae|Fig3  边数=%d  交叉=%d  (修复前为 45)' % (len(coords), nc))
        results.append(('线上交叉 = 0', nc == 0, nc))
        pg.screenshot(path=os.path.join(HERE, 'live_phylo_edges_Alphaflexiviridae_Fig3.png'))

        print('\n=== E. /phylo/molecular/families/ ===')
        resp = pg.goto(BASE + '/phylo/molecular/families/', wait_until='domcontentloaded')
        pg.wait_for_timeout(1500)
        nc2 = pg.evaluate("() => document.querySelectorAll('.card[data-fam]').length")
        print('  status=%s  卡片=%s' % (resp.status, nc2))
        results.append(('按科索引页可达', resp.status == 200, resp.status))
        results.append(('按科索引 25 张卡', nc2 == 25, nc2))

        br.close()

    print('\n' + '=' * 66)
    allok = True
    for name, good, extra in results:
        print('%-52s %s%s' % (name, 'PASS' if good else '**FAIL**',
                              '' if good else '   (%s)' % (extra,)))
        allok = allok and good
    print('-' * 66)
    print('JS 报错: %s' % (errors if errors else '无'))
    allok = allok and not errors
    print('\n结果：%s' % ('PASS' if allok else 'FAIL'))
    return 0 if allok else 1


if __name__ == '__main__':
    sys.exit(main())
