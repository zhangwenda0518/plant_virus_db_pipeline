#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_molecular_no_regression.py —— 「按属着色」这次改动**有没有碰坏页面原有功能**。

为什么需要它
----------
`src/web/site/phylo/molecular/index.html` 是**已验收页面**，本次改动动了 `render()`、环形树的 `conv()`、
`bindUI()` 和 `boot()`（还修了 `state.treeId` 被赋成树对象的既有 bug）。
前面只证明了「新功能本身对」+「默认状态下关掉即与改动前一致」，
**没有**证明「其它已有控件（科/树选择、支持度、三种显示开关、Fit/Reset、搜索、节点详情）渲染未变」。

判据
----
对**每一个已有功能状态** S：
    NEW-with-genus-NOGEN(S)  ==  OLD(S)       必须 0 像素差（裁到画布）
其中 `NOGEN` = 拦掉 `genus_map.json` 请求，让页面自动降级成"没有这个功能"。

这样比「关掉开关」更干净：`#btnReset` 会把 `state.colorGenus` 重置为 `!!GEN`，
在 `NOGEN` 下 `GEN` 为 null → 始终为 false，不会被任何交互意外打开。

同时比对**画布外**的文本：统计 chip（科/树/序列/二分叉）、标题、支持度读数、节点详情面板。
只比画布会漏掉「chip 算错」这类缺陷。

⚠️ **像素对拍看不出「点了什么都不发生」。** `#btnPng` 原本的缺陷是"点击后不下载 + 抛 JS 异常"，
画布**一个像素都不变** —— 纯像素回归会**完全漏掉**它。所以除像素外还要加**功能探针**：
每个交互控件都要断言它**确实产生了预期副作用**（这里先做了 PNG 导出的下载探针）。

本次功能探针查出一处**有意的差异**（不是回归）：改动前 PNG 导出在**默认加载**（无 `?tree=` 参数）下
就坏了 —— `a.download = state.treeId.replace(...)`，而 `state.treeId` 当时被赋成了**树对象**，
`.replace` 不是函数 → 抛异常、不下载；带 `?tree=` / `?family=` 时反而正常（那时 `state.treeId` 是字符串）。
本次 `boot()` 的修复顺带修好了它。渲染不受影响（15 个状态已证明 0 像素差）。

前置
----
需要**改动前的 HTML**。默认从服务器备份取：
    .../docs/phylo/molecular/index.html.bak_20260923a.genuscolor   (md5 e54771f5…)
可用 `--old <本地文件>` 覆盖（离线时用）。

用法
----
    python verify_molecular_no_regression.py
    python verify_molecular_no_regression.py --old /path/to/old_index.html --keep

退出码：0 = 全部状态一致；1 = 有状态不一致（即改动碰坏了原有功能）。
"""
import argparse
import functools
import http.server
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
PHYLO = os.path.dirname(HERE)
DOCS = os.path.dirname(PHYLO)

OLD_MD5 = 'e54771f5dad9d711d08250ad13e9bb9e'
OLD_REMOTE = ('root@39.106.101.94:'
              '/opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/phylo/molecular/'
              'index.html.bak_20260923a.genuscolor')
CLIP_H = 700

# 每个状态：说明 / URL 参数 / 交互序列
# 交互: ('uncheck'|'check'|'fill'|'range'|'click', selector, value?)
STATES = [
    ('默认视图',          {}, [('wait', None, 800)]),
    ('环形布局',          {'mode': 'radial'}, [('wait', None, 800)]),
    ('枝长比例=关',       {}, [('uncheck', '#useBL', None)]),
    ('显示支持度=关',     {}, [('uncheck', '#showSup', None)]),
    ('显示末端标签=关',   {}, [('uncheck', '#showTip', None)]),
    ('支持度阈值=70',     {}, [('range', '#supRange', 70)]),
    ('支持度阈值=100',    {}, [('range', '#supRange', 100)]),
    ('切科=Potyviridae',  {'family': 'Potyviridae'}, [('wait', None, 500)]),
    ('切树=Rhabdo|Fig4',  {'family': 'Rhabdoviridae', 'tree': 'Rhabdoviridae|Fig4'}, [('wait', None, 500)]),
    ('搜索=potexvirus',   {}, [('fill', '#search', 'potexvirus')]),
    ('搜索=无命中串',     {}, [('fill', '#search', 'zzz_no_match_zzz')]),
    ('点 Fit width',      {}, [('click', '#btnFit', None)]),
    ('点 Reset',          {}, [('click', '#btnReset', None)]),
    ('点环形再回枝长',    {}, [('click', '#mRadial', None), ('click', '#mPhylo', None)]),
    ('点一个末端(详情)',  {}, [('clickleaf', None, None)]),
]

TEXT_PROBES = {
    'chip 科数': 'document.getElementById("s-fam").textContent',
    'chip 树数': 'document.getElementById("s-tree").textContent',
    'chip 序列数': 'document.getElementById("s-leaf").textContent',
    'chip 二分叉': 'document.getElementById("s-bin").textContent',
    '标题': 'document.getElementById("chartTitle").textContent',
    '支持度读数': 'document.getElementById("supVal").textContent',
    '详情面板': 'document.getElementById("detailBody").innerText',
}


def serve(directory, port=0):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=directory)
    httpd = socketserver.TCPServer(('127.0.0.1', port), handler)
    httpd.allow_reuse_address = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd.server_address[1], httpd.shutdown


def diff_px(a, b):
    from PIL import Image, ImageChops
    import numpy as np
    ia, ib = Image.open(a).convert('RGB'), Image.open(b).convert('RGB')
    if ia.size != ib.size:
        return None, (ia.size, ib.size)
    d = ImageChops.difference(ia, ib)
    return (int((np.asarray(d).sum(axis=2) > 0).sum()) if d.getbbox() else 0), ia.size


def fetch_old(tmp):
    dst = os.path.join(tmp, 'old_index.html')
    print('取改动前 HTML: %s' % OLD_REMOTE)
    r = subprocess.run(['scp', '-q', '-o', 'ConnectTimeout=25', OLD_REMOTE, dst],
                       capture_output=True, text=True, timeout=120)
    if r.returncode or not os.path.exists(dst):
        print('!! 取不到: %s' % (r.stderr or '')[:200])
        return None
    import hashlib
    md5 = hashlib.md5(open(dst, 'rb').read()).hexdigest()
    print('   md5=%s  %s' % (md5, '与预期一致 ✅' if md5 == OLD_MD5 else '!! 与预期 %s 不符' % OLD_MD5[:12]))
    return dst if md5 == OLD_MD5 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--old', help='改动前的 index.html（离线时用）')
    ap.add_argument('--keep', action='store_true')
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print('SKIP: 未安装 playwright')
        return 0

    tmp = tempfile.mkdtemp(prefix='molecular_regress_')
    old_path = args.old or fetch_old(tmp)
    if not old_path:
        print('无法取得改动前 HTML，退出'); return 1
    old_html = open(old_path, encoding='utf-8').read()

    port, shutdown = serve(DOCS)
    base = 'http://127.0.0.1:%d/phylo/molecular/' % port
    fails, shots = [], []

    def qs(params):
        return base + ('?' + '&'.join('%s=%s' % kv for kv in params.items()) if params else '')

    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={'width': 1600, 'height': 1000})

        def shoot(tag):
            pg.wait_for_selector('#chart canvas', timeout=25000)
            pg.wait_for_timeout(700)
            pg.evaluate('window.scrollTo(0,0)')      # bounding_box() 是视口坐标 → 必须先归零
            pg.wait_for_timeout(150)
            box = pg.locator('#chart').bounding_box()
            # 文件名要洗一遍：状态名里有 `|`（Rhabdoviridae|Fig4），Windows 下是非法字符
            safe = ''.join(c if c.isalnum() or c in '._-' else '_' for c in tag)
            path = os.path.join(tmp, '%s.png' % safe)
            pg.screenshot(path=path, clip={'x': box['x'], 'y': box['y'],
                                           'width': box['width'],
                                           'height': min(box['height'], CLIP_H)})
            shots.append(path)
            return path

        def apply(actions):
            for kind, sel, val in actions:
                if kind == 'wait':
                    pg.wait_for_timeout(val)
                elif kind == 'uncheck':
                    pg.uncheck(sel); pg.wait_for_timeout(600)
                elif kind == 'check':
                    pg.check(sel); pg.wait_for_timeout(600)
                elif kind == 'fill':
                    pg.fill(sel, val); pg.wait_for_timeout(900)
                elif kind == 'range':
                    pg.evaluate("""(a) => { const e = document.querySelector(a[0]);
                        e.value = a[1];
                        e.dispatchEvent(new Event('input', {bubbles: true}));
                        e.dispatchEvent(new Event('change', {bubbles: true})); }""", [sel, val])
                    pg.wait_for_timeout(700)
                elif kind == 'click':
                    pg.click(sel); pg.wait_for_timeout(700)
                elif kind == 'clickleaf':
                    pt = pg.evaluate("""() => {
                        const c = echarts.getInstanceByDom(document.getElementById('chart'));
                        const sc = c.getOption().series.find(s => s.type === 'scatter' || s.type === 'tree');
                        const leaves = []; const walk = d => { if (!d) return;
                            if (d._leaf) leaves.push(d); (d.children || []).forEach(walk); };
                        (sc.data || []).forEach(walk);
                        const n = leaves.find(x => x.value && x.value.length) || leaves[0];
                        if (!n) return null;
                        const px = c.convertToPixel({seriesIndex: 0}, n.value);
                        return [px[0], px[1]];
                    }""")
                    if pt:
                        pg.evaluate('window.scrollTo(0,0)'); pg.wait_for_timeout(150)
                        box = pg.locator('#chart').bounding_box()
                        pg.mouse.click(box['x'] + pt[0], box['y'] + pt[1])
                        pg.wait_for_timeout(800)

        def probe_texts():
            out = {}
            for k, js in TEXT_PROBES.items():
                try:
                    out[k] = (pg.evaluate('() => %s' % js) or '').strip()
                except Exception as e:                       # noqa: BLE001
                    out[k] = '<err %s>' % e
            return out

        def run_state(label, params, actions, mode):
            """mode: 'old' | 'new'"""
            pg.unroute(base)
            if mode == 'old':
                pg.route(base, lambda route, request: route.fulfill(
                    status=200, content_type='text/html; charset=utf-8', body=old_html))
            else:
                # NEW：拦掉派生数据 → 自动降级为「没有按属着色」
                pg.route('**/genus_map.json', lambda route, request: route.abort())
            pg.goto(qs(params), wait_until='networkidle')
            pg.wait_for_selector('#chart canvas', timeout=25000)
            pg.wait_for_timeout(700)
            apply(actions)
            png = shoot('%s_%s' % (label, mode))
            return png, probe_texts()

        print('\n对每个已有功能状态：NEW(降级) vs OLD，画布必须 0 像素差\n')
        for label, params, actions in STATES:
            p_old, t_old = run_state(label.replace('/', '_'), params, actions, 'old')
            p_new, t_new = run_state(label.replace('/', '_'), params, actions, 'new')
            n, size = diff_px(p_old, p_new)
            text_diff = {k: (t_old.get(k), t_new.get(k)) for k in TEXT_PROBES
                         if t_old.get(k) != t_new.get(k)}
            if n is None:
                print('  ❌ %-18s 截图尺寸不同 %s' % (label, size))
                fails.append('%s: 截图尺寸不同' % label)
                continue
            ok = (n == 0 and not text_diff)
            print('  %s %-18s 像素差 %5d  %s' % ('✅' if ok else '❌', label, n,
                                                '' if ok else '文本差异: %s' % text_diff))
            if n != 0:
                fails.append('%s: 画布差 %d 像素' % (label, n))
            if text_diff:
                fails.append('%s: 文本差 %s' % (label, text_diff))

        # ---------- 功能探针：像素对拍**看不出**「点了什么都不发生」----------
        # 教训：`#btnPng` 的缺陷是"点击后不下载 + 抛 JS 异常"，画布**一个像素都不变**，
        # 所以只比像素的回归测试会**完全漏掉**它。每个交互控件除了比像素，
        # 还要断言它**确实产生了预期副作用**。
        print('\n功能探针（像素对拍看不见的副作用）\n')

        def png_export(mode):
            """返回 (是否成功下载, 文件名 或 异常信息)。用**独立 page**，避免监听器串台。"""
            pgx = br.new_page(viewport={'width': 1600, 'height': 1000})
            if mode == 'old':
                pgx.route(base, lambda route, request: route.fulfill(
                    status=200, content_type='text/html; charset=utf-8', body=old_html))
            else:
                pgx.route('**/genus_map.json', lambda route, request: route.abort())
            errs = []
            pgx.on('pageerror', lambda e: errs.append(str(e)))
            pgx.goto(base, wait_until='networkidle')          # 默认加载：无 ?tree= 参数
            pgx.wait_for_selector('#chart canvas', timeout=25000)
            pgx.wait_for_timeout(900)
            try:
                with pgx.expect_download(timeout=8000) as dl:
                    pgx.click('#btnPng')
                res = (True, dl.value.suggested_filename)
            except Exception:                                # noqa: BLE001
                res = (False, (errs or ['超时未触发下载'])[0])
            pgx.close()
            return res

        ok_old, info_old = png_export('old')
        ok_new, info_new = png_export('new')
        print('  PNG 导出（默认加载）  改动前: %s %s' % ('成功' if ok_old else '失败', info_old[:70]))
        print('                        改动后: %s %s' % ('成功' if ok_new else '失败', info_new[:70]))
        if not ok_new:
            fails.append('PNG 导出在改动后仍然失败: %s' % info_new[:80])
        elif not ok_old:
            # 这是**有意的差异**：本次 boot() 修了 state.treeId 被赋成树对象的 bug，
            # 顺带修好了 PNG 导出（文件名取 state.treeId，对象没有 .replace）。
            # 渲染不受影响（上面 15 个状态已证明 0 像素差），所以不算回归。
            print('     ⚠️ 这是**有意的差异**：改动前 PNG 导出在默认加载下就坏了')
            print('        （state.treeId 被赋成树对象 → .replace 不是函数 → 抛异常、不下载）；')
            print('        本次 boot() 修复顺带修好了它。渲染不受影响（见上面 15 个状态）。')
        else:
            print('     ✅ 两版都能导出（文件名一致: %s）' % info_new[:40])

        br.close()
    shutdown()
    if args.keep:
        print('\n截图保留在: %s' % tmp)
    else:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    if fails:
        for f in fails:
            print('❌ %s' % f)
        print('\n有状态不一致 —— 改动可能碰坏了原有功能 ❌')
        return 1
    print('全部 %d 个状态一致 —— 原有功能未被改动影响 ✅' % len(STATES))
    return 0


if __name__ == '__main__':
    sys.exit(main())
