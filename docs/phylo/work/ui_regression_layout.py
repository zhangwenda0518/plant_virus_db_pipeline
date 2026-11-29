#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ui_regression_layout.py —— 回归测试：结构性切换后不应残留上一次的图形。

覆盖两类"结构性切换"（都会增删节点/边，都必须先 CHART.clear()）
----------------------------------------------------------------
① **布局**：矩形 / 圆形切换。曾经出现"切到圆形后画布上还叠着一棵矩形树"。
   根因不是 CSS、也不是缓存，而是 **ECharts 的 tree 视图是增量更新**：
   只改 `layout` 再 `setOption(..., {notMerge:true})` 时，正交布局下已存在的那些边
   **不会重建**，而是保留旧的 orthogonal 形状（shape 里带 parentPoint / childPoints /
   forkPosition）。实测切换后 247 条边里有 114 条仍是正交形状。

② **「非植物病毒」开关**（2026-09-22 新增，默认关闭）：关掉时把不含植物病毒种的分支
   从树上就地摘除，打开时放回。同样改变节点/边集合。

本脚本的判据（不靠肉眼）
----------------------
拿"**该状态单独渲染**"的结果当参照物，与"切换得到"的结果做**逐像素比较**：
  C1  orthogonal → Circular            == 单独的径向渲染
  C2  radial → Rectangular             == 单独的正交渲染
  C3  反复切 3 轮后停在径向              == 单独的径向渲染（不能累积）
  C5  点开「非植物病毒」                 == 一开始就勾选的那个页面
  C6  点关「非植物病毒」                 == 默认（未勾选）页面
  C7  开关切 5 轮后回到关闭              == 默认页面（不能累积）
再加两条**反向对照** —— 没有它们，上面几条会因为"两边都是静止画面"而假通过：
  C4  改深度 Family→Species             必须产生明显变化（>1%）
  C8  默认 vs 打开开关                   必须产生明显变化（>1%）
另有一条**数值判据**（比像素更硬）：可见节点数与顶栏 "taxa shown" 必须是确定值。
  默认只显示植物病毒 → 可见 99 个节点（深度=科）/ 全树 2,997 个 / 顶栏 2,997
  打开非植物病毒     → 可见 320 个节点（深度=科）/ 全树 3,450 个 / 顶栏 3,450

一个必须注意的判据陷阱
--------------------
「非植物病毒」开关是**原生 checkbox**，鼠标点过之后它会带悬停/聚焦高亮。
实测这会让**它自己那 15×15 像素**变化（坐标 35..49 × 332..346，正好等于
`getBoundingClientRect()`），而画布**逐像素一致**。所以凡是涉及该开关的检查项
一律**裁到画布区域**再比 —— 否则会把控件自身的高亮误判成图形残留。

用法
----
    python ui_regression_layout.py            # 自动起本地服务、跑完自动关
    python ui_regression_layout.py --keep     # 保留截图供人工看

退出码：0 = 通过（或环境缺依赖而 SKIP）；1 = 有检查项失败。
"""
import argparse
import functools
import http.server
import os
import socketserver
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
PHYLO = os.path.dirname(HERE)
DOCS = os.path.dirname(PHYLO)          # nginx 托管的根

THRESH = 0.02                          # 允许 0.02% 的像素抖动（抗锯齿/动画尾帧）

# 画布区域（视口 1600×1000）。裁掉左侧控件栏，避开原生 checkbox 的悬停高亮。
CHART_CLIP = {'x': 222, 'y': 42, 'width': 1178, 'height': 950}

# 期望值（由 taxonomy_tree.json 直接算出，见 README「剪枝策略」）
# 默认只显示植物病毒 → 2,997 个节点；打开后叠加 148 个非植物骨架 + 232 个非植物种
# + 73 个「与植物病毒同目」的非植物科 = 3,450。
EXP_HIDDEN = {'vis': 99,  'all': 2997, 'chip': '2,997'}
EXP_SHOWN  = {'vis': 320, 'all': 3450, 'chip': '3,450'}


def serve(directory, port=0):
    """在后台起一个 http.server，返回 (port, shutdown_callable)。"""
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=directory)
    httpd = socketserver.TCPServer(('127.0.0.1', port), handler)
    httpd.allow_reuse_address = True
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd.server_address[1], httpd.shutdown


def diff_pct(a, b):
    from PIL import Image, ImageChops
    ia, ib = Image.open(a).convert('RGB'), Image.open(b).convert('RGB')
    if ia.size != ib.size:
        return None
    ch = ImageChops.difference(ia, ib).convert('L')
    n = sum(1 for v in ch.getdata() if v > 8)
    return 100.0 * n / (ia.size[0] * ia.size[1])


def patch_radial_default(html):
    """把默认高亮的按钮从 mOrtho 改成 mRadial。

    这样 boot() 的第一次 render() 就是径向 —— 全程没有正交参与，
    得到的就是"干净的径向"参照物。
    """
    html = html.replace('<button id="mOrtho" class="on"', '<button id="mOrtho"')
    return html.replace('<button id="mRadial"', '<button id="mRadial" class="on"')


def patch_showgray_default(html):
    """让「非植物病毒」复选框一开始就是勾选状态。

    这样 boot() 的第一次 render() 就是"显示骨架"，全程没有经历过"隐藏→显示"
    这一步，得到的就是"干净的显示态"参照物。
    """
    old = '<input type="checkbox" id="showGray">'
    new = '<input type="checkbox" id="showGray" checked>'
    if old not in html:
        raise AssertionError('补丁目标没找到：%s —— 页面结构变了，请更新 patch_showgray_default()' % old)
    return html.replace(old, new)


# 数可见节点 / 全树节点 / 顶栏计数 —— 数值判据比像素更硬
STATS_JS = """() => {
  var inst = window.echarts.getInstanceByDom(document.getElementById('chart'));
  var root = inst.getOption().series[0].data[0];
  // all：顺着 children 一路走到底（折叠也算），得到当前树上的全部节点
  var all = 0;
  (function wAll(n) {
    all++;
    if (n.children) for (var i = 0; i < n.children.length; i++) wAll(n.children[i]);
  })(root);
  // vis：只算"看得见"的（遇到 collapsed 就不再往下）
  var vis = 0;
  (function wVis(n) {
    vis++;
    if (n.collapsed || !n.children || !n.children.length) return;
    for (var i = 0; i < n.children.length; i++) wVis(n.children[i]);
  })(root);
  return {vis: vis, all: all,
          chip: document.getElementById('s-all').textContent.trim(),
          checked: document.getElementById('showGray').checked};
}"""

STAT_KEYS = ('vis', 'all', 'chip')


def stat_cmp(got, exp):
    """只比 vis/all/chip 三个键（返回的 checked 不参与比较）。"""
    return all(got.get(k) == exp[k] for k in STAT_KEYS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--keep', action='store_true', help='保留截图')
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print('SKIP: 未安装 playwright，跳过（不影响 CI）')
        return 0

    port, shutdown = serve(DOCS)
    base = 'http://127.0.0.1:%d/phylo/index.html' % port
    vp = {'width': 1600, 'height': 1000}
    shots = []

    def shot(pg, tag, clip=None):
        p = os.path.join(HERE, '_reg_%s.png' % tag)
        pg.screenshot(path=p, clip=clip)
        shots.append(p)
        return p

    fails = []
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(headless=True)

            def fresh(url):
                pg = b.new_page(viewport=vp)
                pg.goto(url, wait_until='networkidle')
                pg.wait_for_timeout(2500)
                return pg

            def fresh_patched(url, patch):
                pg = b.new_page(viewport=vp)
                pg.route('**/phylo/index.html*', lambda r: r.fulfill(
                    status=200, content_type='text/html; charset=utf-8', body=patch))
                pg.goto(url, wait_until='networkidle')
                pg.wait_for_timeout(2500)
                return pg

            def read_raw():
                pg = b.new_page(viewport=vp)
                raw = pg.request.get(base).body().decode('utf-8')
                pg.close()
                return raw

            raw = read_raw()

            # ── 参照物：干净的径向（用补丁页，全程不渲染正交）──
            pg = fresh_patched(base + '?layout=radial', patch_radial_default(raw))
            ref_radial = shot(pg, 'ref_radial'); pg.close()

            # ── 参照物：干净的正交（全程同布局，不可能混）──
            pg = fresh(base + '?layout=orthogonal')
            ref_ortho = shot(pg, 'ref_ortho'); pg.close()

            # ── C1 orthogonal → Circular ──
            pg = fresh(base + '?layout=orthogonal')
            pg.click('#mRadial'); pg.wait_for_timeout(2000)
            c1 = shot(pg, 'c1'); pg.close()
            v = diff_pct(c1, ref_radial)
            ok = v is not None and v <= THRESH
            print('%s C1 orthogonal→Circular  vs 干净径向 : %.4f%%' % ('PASS' if ok else 'FAIL', v if v is not None else -1))
            if not ok:
                fails.append('C1 残留了正交图形（差 %.4f%%）' % v)

            # ── C2 radial → Rectangular ──
            pg = fresh(base + '?layout=radial')
            pg.click('#mOrtho'); pg.wait_for_timeout(2000)
            c2 = shot(pg, 'c2'); pg.close()
            v = diff_pct(c2, ref_ortho)
            ok = v is not None and v <= THRESH
            print('%s C2 radial→Rectangular   vs 干净正交 : %.4f%%' % ('PASS' if ok else 'FAIL', v if v is not None else -1))
            if not ok:
                fails.append('C2 残留了径向图形（差 %.4f%%）' % v)

            # ── C3 反复切换不累积 ──
            pg = fresh(base + '?layout=orthogonal')
            for _ in range(3):
                pg.click('#mRadial'); pg.wait_for_timeout(900)
                pg.click('#mOrtho'); pg.wait_for_timeout(900)
            pg.click('#mRadial'); pg.wait_for_timeout(2000)
            c3 = shot(pg, 'c3'); pg.close()
            v = diff_pct(c3, ref_radial)
            ok = v is not None and v <= THRESH
            print('%s C3 切 3 轮后停在径向     vs 干净径向 : %.4f%%' % ('PASS' if ok else 'FAIL', v if v is not None else -1))
            if not ok:
                fails.append('C3 切换多次后有累积（差 %.4f%%）' % v)

            # ── C4 反向对照：非布局控件必须产生变化，否则上面三条可能假通过 ──
            pg = fresh(base + '?layout=radial')
            a = shot(pg, 'c4a')
            pg.select_option('#depth', '8'); pg.wait_for_timeout(2500)
            c4 = shot(pg, 'c4b'); pg.close()
            v = diff_pct(a, c4)
            ok = v is not None and v > 1.0
            print('%s C4 深度 Family→Species 应有明显变化 : %.4f%%' % ('PASS' if ok else 'FAIL', v if v is not None else -1))
            if not ok:
                fails.append('C4 非布局控件无效果（仅 %.4f%%）—— 前三条可能假通过' % v)

            # ── 参照物：干净的"显示非植物病毒"态（补丁页，复选框初始即勾选）──
            pg = fresh_patched(base, patch_showgray_default(raw))
            ref_shown = shot(pg, 'ref_shown', clip=CHART_CLIP)
            st_ref_shown = pg.evaluate(STATS_JS)
            pg.close()

            # ── 参照物：默认（隐藏）态 ──
            pg = fresh(base)
            ref_hidden = shot(pg, 'ref_hidden', clip=CHART_CLIP)
            st_ref_hidden = pg.evaluate(STATS_JS)
            pg.close()

            # ── C5 点开「非植物病毒」== 一开始就勾选 ──
            pg = fresh(base)
            pg.click('#showGray'); pg.wait_for_timeout(3000)
            c5 = shot(pg, 'c5', clip=CHART_CLIP)
            st_c5 = pg.evaluate(STATS_JS)
            pg.close()
            v = diff_pct(c5, ref_shown)
            ok = v is not None and v <= THRESH
            print('%s C5 点开非植物病毒  vs 干净显示态    : %.4f%%' % ('PASS' if ok else 'FAIL', v if v is not None else -1))
            if not ok:
                fails.append('C5 打开开关后残留了隐藏态的图形（差 %.4f%%）' % v)
            if not stat_cmp(st_c5, EXP_SHOWN):
                fails.append('C5 数值不符：得到 %s，期望 %s' % (st_c5, EXP_SHOWN))
                print('FAIL C5 数值 得到 %s 期望 %s' % (st_c5, EXP_SHOWN))
            else:
                print('PASS C5 数值 可见 %d / 全树 %d / 顶栏 %s' % (st_c5['vis'], st_c5['all'], st_c5['chip']))

            # ── C6 点关 == 默认隐藏态 ──
            pg = fresh(base)
            pg.click('#showGray'); pg.wait_for_timeout(2500)
            pg.click('#showGray'); pg.wait_for_timeout(3000)
            c6 = shot(pg, 'c6', clip=CHART_CLIP)
            st_c6 = pg.evaluate(STATS_JS)
            pg.close()
            v = diff_pct(c6, ref_hidden)
            ok = v is not None and v <= THRESH
            print('%s C6 点关非植物病毒  vs 默认隐藏态    : %.4f%%' % ('PASS' if ok else 'FAIL', v if v is not None else -1))
            if not ok:
                fails.append('C6 关掉开关后残留了显示态的图形（差 %.4f%%）' % v)
            if not stat_cmp(st_c6, EXP_HIDDEN):
                fails.append('C6 数值不符：得到 %s，期望 %s' % (st_c6, EXP_HIDDEN))
                print('FAIL C6 数值 得到 %s 期望 %s' % (st_c6, EXP_HIDDEN))
            else:
                print('PASS C6 数值 可见 %d / 全树 %d / 顶栏 %s' % (st_c6['vis'], st_c6['all'], st_c6['chip']))

            # ── C7 反复切 5 轮回到关闭 == 默认隐藏态（不能累积）──
            pg = fresh(base)
            for _ in range(5):
                pg.click('#showGray'); pg.wait_for_timeout(700)
                pg.click('#showGray'); pg.wait_for_timeout(700)
            pg.wait_for_timeout(2500)
            c7 = shot(pg, 'c7', clip=CHART_CLIP)
            st_c7 = pg.evaluate(STATS_JS)
            pg.close()
            v = diff_pct(c7, ref_hidden)
            ok = v is not None and v <= THRESH
            print('%s C7 开关切 5 轮后回到关闭 vs 默认   : %.4f%%' % ('PASS' if ok else 'FAIL', v if v is not None else -1))
            if not ok:
                fails.append('C7 开关多次切换后有累积（差 %.4f%%）' % v)
            if not stat_cmp(st_c7, EXP_HIDDEN):
                fails.append('C7 数值不符：得到 %s，期望 %s' % (st_c7, EXP_HIDDEN))

            # ── C8 反向对照：开关必须真的改变画面 ──
            v = diff_pct(ref_hidden, ref_shown)
            ok = v is not None and v > 1.0
            print('%s C8 默认 vs 打开开关 应有明显变化   : %.4f%%' % ('PASS' if ok else 'FAIL', v if v is not None else -1))
            if not ok:
                fails.append('C8 开关无效果（仅 %.4f%%）—— C5~C7 可能假通过' % v)

            b.close()
    finally:
        shutdown()

    if not args.keep:
        for p in shots:
            try:
                os.remove(p)
            except OSError:
                pass

    print()
    if fails:
        print('结果：FAIL')
        for f in fails:
            print('  - ' + f)
        return 1
    print('结果：PASS（布局切换与非植物病毒开关均无残留，且对照项仍生效）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
