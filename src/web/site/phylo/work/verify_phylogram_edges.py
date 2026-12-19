#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
验收 /phylo/molecular/ 枝长树（phylogram）的画边几何：**交叉必须为 0**。

背景（详见 work/check_phylogram_crossings.py 的说明）：
  index.html 的 drawPhylogram() 里，一条边的折点顺序决定了会不会交叉。
    · 横线画在**父节点** y 上： [[px,py],[cx,py],[cx,cy]]   ← 旧写法，按真实枝长时会交叉
    · 竖线画在**父节点** x 上： [[px,py],[px,cy],[cx,cy]]   ← 现写法，横线长度正好=枝长
  本页默认按真实枝长定 x（state.useBL 默认 true），旧写法实测 38 棵树共 1,397 处交叉。

本脚本做两件事，**都用浏览器里 ECharts 实际吃到的坐标**来判（不是复刻）：
  ① 打开**当前发布的页面**，对若干棵树数「横段 × 竖段」严格相交 —— 期望 **0**；
  ② 用 page.route 在**网络层**把折点**改回旧写法**，同一棵树再数一遍 —— 期望 **> 0**，
     以此证明"这个检查确实能抓到该 bug"，而不是恒为 0 的空检查。

用法：
    python verify_phylogram_edges.py
"""
import functools
import http.server
import os
import socketserver
import threading
from urllib.parse import quote

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.normpath(os.path.join(HERE, '..', '..'))          # src/web/site/
OUT = HERE

# 覆盖：用户截图那棵、边数最多的一棵、以及两棵规模大的
TREES = [
    ('Alphaflexiviridae', 'Alphaflexiviridae|Fig3'),
    ('Rhabdoviridae', 'Rhabdoviridae|Fig4'),
    ('Potyviridae', 'Potyviridae|Fig3'),
    ('Pseudoviridae', 'Pseudoviridae|Fig3'),
]

FIXED = 'coords: [[n._x, n._y], [n._x, c._y], [c._x, c._y]]'
BUGGY = 'coords: [[n._x, n._y], [c._x, n._y], [c._x, c._y]]'

GRAB = """() => {
  var el = document.getElementById('chart');
  var inst = window.echarts.getInstanceByDom(el);
  return inst.getOption().series[0].data.map(function (d) { return d.coords; });
}"""

EPS = 1e-6


def crossings(coords_list):
    """每条边 3 个点；按长短边分出横/竖段，数严格相交（端点相接不算）。"""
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
    return n, len(hs), len(vs)


def make_revert_route():
    """把折点改回旧写法。handler 签名是 (route, request) —— 补丁用闭包传。"""
    def handler(route, request):
        body = route.fetch().text()
        if FIXED not in body:
            raise AssertionError('补丁目标没找到（页面结构变了？）：%s' % FIXED)
        route.fulfill(status=200, content_type='text/html; charset=utf-8',
                      body=body.replace(FIXED, BUGGY))
    return handler


def main():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=DOCS)
    httpd = socketserver.TCPServer(('127.0.0.1', 0), handler)
    httpd.allow_reuse_address = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = 'http://127.0.0.1:%d' % port
    print('serving %s at %s' % (DOCS, base))

    rows = []
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        for mode in ('shipped', 'reverted'):
            for fam, tid in TREES:
                if mode == 'reverted' and tid != TREES[0][1]:
                    continue                      # 反向对照只跑一棵，够证明机制
                url = ('/phylo/molecular/index.html?family=%s&tree=%s'
                       % (quote(fam), quote(tid, safe='')))
                pg = br.new_page(viewport={'width': 1500, 'height': 1000})
                if mode == 'reverted':
                    pg.route('**/phylo/molecular/index.html*', make_revert_route())
                pg.goto(base + url, wait_until='domcontentloaded')
                pg.wait_for_function(
                    "() => { var el=document.getElementById('chart');"
                    " var i=window.echarts && window.echarts.getInstanceByDom(el);"
                    " return !!(i && i.getOption().series && i.getOption().series[0].data.length); }",
                    timeout=30000)
                pg.wait_for_timeout(1000)
                coords = pg.evaluate(GRAB)
                n, nh, nv = crossings(coords)
                if mode == 'shipped':
                    pg.screenshot(path=os.path.join(OUT, 'phylo_edges_%s.png'
                                                    % tid.replace('|', '_').replace('?', '')))
                rows.append((mode, tid, len(coords), nh, nv, n))
                print('  [%-8s] %-28s edges=%-5d cross=%d' % (mode, tid, len(coords), n),
                      flush=True)
                pg.close()
        br.close()
    httpd.shutdown()

    print()
    print('%-10s %-28s %7s %8s' % ('mode', 'tree', 'edges', 'crossings'))
    print('-' * 58)
    for (mode, tid, ne, nh, nv, n) in rows:
        print('%-10s %-28s %7d %8d' % (mode, tid, ne, n))
    print('-' * 58)
    shipped = [r for r in rows if r[0] == 'shipped']
    rev = [r for r in rows if r[0] == 'reverted']
    ok_ship = all(r[5] == 0 for r in shipped)
    ok_rev = all(r[5] > 0 for r in rev)
    print('发布版全部为 0 交叉 : %s' % ('PASS' if ok_ship else 'FAIL'))
    print('反向对照确实能抓到 : %s' % ('PASS' if ok_rev else 'FAIL'))
    print()
    print('结果：%s' % ('PASS' if (ok_ship and ok_rev) else 'FAIL'))
    return 0 if (ok_ship and ok_rev) else 1


if __name__ == '__main__':
    raise SystemExit(main())
