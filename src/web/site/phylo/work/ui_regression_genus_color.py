#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ui_regression_genus_color.py —— 回归测试：分子树「按属着色 + 悬浮显示属」。

背景
----
ICTV 分子树的叶**只有序列标识，没有任何分类阶元**（38 棵树、14 份比对文件逐一核对过，
上游没有多给字段）。页面上的「属」是由 `src/web/site/phylo/build_genus_map.py` 从
`data/site/VMR_MSL41.txt` **按科约束**映射出来的派生数据（`molecular/genus_map.json`，
本地覆盖 2,199 / 3,341 = 65.8%）。未映射的叶**显式标灰，不猜**。

正因为「属」是**派生**的、并且是加在一个**已验收页面**上的，本测试的重点不是"有没有颜色"，
而是"**关掉它时页面必须和没有这个功能时一模一样**"。

判据（全部不靠肉眼）
------------------
自洽的三态对照 —— 不需要保存改动前的 HTML 就能证明"关掉即无副作用"：
  * `NOGEN` = 新页面 + `genus_map.json` 请求被 abort（模拟派生文件缺失 → 自动降级）
  * `OFF`   = 新页面 + 派生数据正常 + 手动关掉开关
  * `ON`    = 新页面 + 派生数据正常 + 开关打开

  C1  A/A       ON 连测两次                    必须 **0** 像素差（渲染确定性）
  C2  降级      NOGEN 的图例与开关            display=none（不是"空着"，是藏掉）
  C3  关闭等价  OFF vs NOGEN                   必须 **0** 像素差 ← 本测试的核心
  C4  生效      ON vs NOGEN                    必须显著不同（否则等于什么都没做）
  C5  数据层    ON 的叶色取值                  ≥2 种且**含未映射灰** `#b9c4cf`
  C6  数值判据  默认视图（Alphaflexiviridae|Fig3）  调色板色 **6** 种、灰叶 **2** 片
  C7  交互层    真悬停一个叶 → tooltip          必须出现 `genus:` 行
  C8  环形模式  `?mode=radial` 开 vs 关        必须不同，且图例非空
  C9  调色板    Rhabdoviridae Fig4 / Fig5     属数 >24 时**恰好用满 24 色** + 图例给循环提示
  C10 切语言    点语言按钮                     图例说明与页脚「属来源」都要变中文
  C11 反向对照  搜索高亮                       命中橙 `#e67e22` 不能被属色盖掉

一个必须注意的判据陷阱
--------------------
C9 的期望值第一版写成 `叶色数 ≤ 24`，实测 Fig4 有 **25** 种 → 误报 FAIL。
25 = **24 个调色板槽 + 1 个未映射灰**，调色板其实是对的。
**判据要把「灰」从调色板里剔出去再数**（踩过：自检不过先怀疑自检）。

用法
----
    python ui_regression_genus_color.py            # 自动起本地服务、跑完自动关
    python ui_regression_genus_color.py --keep     # 保留截图供人工看

退出码：0 = 通过（或环境缺依赖而 SKIP）；1 = 有检查项失败。
"""
import argparse
import functools
import http.server
import os
import shutil
import socketserver
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
PHYLO = os.path.dirname(HERE)
DOCS = os.path.dirname(PHYLO)            # nginx 托管的根

UNMAPPED = '#b9c4cf'                     # 未映射灰（与 index.html 的 UNMAPPED_COLOR 一致）
HIT = '#e67e22'                          # 搜索命中橙

# 默认视图 = 第一棵"中等规模"的树。期望值由 molecular/genus_map.json 直接读出：
#   Alphaflexiviridae|Fig3 → tips 59 / mapped 57 / unmapped 2，其中不同属名 6 个。
EXP_DEFAULT = {'palette': 6, 'grey': 2}
# 属数 >24 的两棵树，调色板必须恰好用满 24 槽。
EXP_CYCLE = [('Rhabdoviridae|Fig4', 70), ('Rhabdoviridae|Fig5', 44)]

CLIP_H = 700                             # 固定裁切高度（图例会把画布下推，不能用"剩余高度"）


def serve(directory, port=0):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=directory)
    httpd = socketserver.TCPServer(('127.0.0.1', port), handler)
    httpd.allow_reuse_address = True
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd.server_address[1], httpd.shutdown


def diff_px(a, b):
    """返回 (差异像素数, 尺寸) ；尺寸不同返回 (None, (sa, sb))。"""
    from PIL import Image, ImageChops
    import numpy as np
    ia, ib = Image.open(a).convert('RGB'), Image.open(b).convert('RGB')
    if ia.size != ib.size:
        return None, (ia.size, ib.size)
    d = ImageChops.difference(ia, ib)
    n = int((np.asarray(d).sum(axis=2) > 0).sum()) if d.getbbox() else 0
    return n, ia.size


LEAF_COLORS_JS = """() => {
    const c = echarts.getInstanceByDom(document.getElementById('chart'));
    const sc = c.getOption().series.find(s => s.type === 'scatter' || s.type === 'tree');
    const out = {};
    const walk = d => { if (!d) return;
        if (d._leaf) { const k = (d.itemStyle && d.itemStyle.color) || ''; out[k] = (out[k] || 0) + 1; }
        (d.children || []).forEach(walk); };
    (sc.data || []).forEach(walk);
    return out;
}"""


def split_colors(cols):
    """把叶色拆成 (调色板色 dict, 灰叶数, 橙叶数)。灰与橙都不算调色板槽。"""
    pal = {k: v for k, v in cols.items()
           if k.lower() not in (UNMAPPED, HIT)}
    grey = sum(v for k, v in cols.items() if k.lower() == UNMAPPED)
    orange = sum(v for k, v in cols.items() if k.lower() == HIT)
    return pal, grey, orange


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--keep', action='store_true', help='保留截图')
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print('SKIP: 未安装 playwright，跳过（不影响 CI）')
        return 0

    tmp = tempfile.mkdtemp(prefix='genus_color_')
    port, shutdown = serve(DOCS)
    base = 'http://127.0.0.1:%d/phylo/molecular/' % port
    fails, shots = [], []

    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={'width': 1600, 'height': 1000})

        def shoot(name):
            pg.wait_for_selector('#chart canvas', timeout=25000)
            pg.wait_for_timeout(700)
            # bounding_box() 给的是**视口**坐标 → 必须先归零滚动，否则裁切区域漂移、
            # 两张图尺寸不同、比对直接失效（踩过）。
            pg.evaluate('window.scrollTo(0,0)')
            pg.wait_for_timeout(150)
            box = pg.locator('#chart').bounding_box()
            clip = {'x': box['x'], 'y': box['y'], 'width': box['width'],
                    'height': min(box['height'], CLIP_H)}
            path = os.path.join(tmp, '%s.png' % name)
            pg.screenshot(path=path, clip=clip)
            shots.append(path)
            return path

        def go(url):
            pg.goto(url, wait_until='networkidle')
            pg.wait_for_selector('#chart canvas', timeout=25000)
            pg.wait_for_timeout(700)

        # ---------- 三态 ----------
        # NOGEN：派生数据缺失
        pg.route('**/genus_map.json', lambda route, request: route.abort())
        go(base + '?v=nogen')
        png_nogen = shoot('NOGEN')
        legend_disp = pg.eval_on_selector('#genusLegend', 'e => getComputedStyle(e).display')
        toggle_disp = pg.eval_on_selector('#colorGenusWrap', 'e => getComputedStyle(e).display')
        print('C2  降级：图例 display=%-5s 开关 display=%-5s' % (legend_disp, toggle_disp))
        if legend_disp != 'none' or toggle_disp != 'none':
            fails.append('C2 派生数据缺失时图例/开关没藏起来')

        # ON：正常
        pg.unroute('**/genus_map.json')
        go(base + '?v=on1')
        png_on = shoot('ON')
        cols = pg.evaluate(LEAF_COLORS_JS)
        pal, grey, _ = split_colors(cols)
        legend_on = pg.inner_text('#genusLegend')
        print('C5/C6 数据层：调色板色 %d 种 | 灰叶 %d 片 | 期望 %d / %d'
              % (len(pal), grey, EXP_DEFAULT['palette'], EXP_DEFAULT['grey']))
        if len(pal) < 2 or grey == 0:
            fails.append('C5 叶色没按属分散，或未映射灰缺失')
        if len(pal) != EXP_DEFAULT['palette'] or grey != EXP_DEFAULT['grey']:
            fails.append('C6 默认视图数值与期望不符（调色板 %d/%d，灰 %d/%d）'
                         % (len(pal), EXP_DEFAULT['palette'], grey, EXP_DEFAULT['grey']))
        if 'not mapped' not in legend_on:
            fails.append('C5 图例缺少 not mapped 条目')

        # A/A
        go(base + '?v=on2')
        png_on2 = shoot('ON2')

        # OFF：关掉开关（数据仍在）
        go(base + '?v=off')
        pg.uncheck('#colorGenus')
        pg.wait_for_timeout(600)
        png_off = shoot('OFF')

        # ---------- C7 交互：真悬停 ----------
        go(base + '?v=hover')
        pt = pg.evaluate("""() => {
            const c = echarts.getInstanceByDom(document.getElementById('chart'));
            const sc = c.getOption().series.find(s => s.type === 'scatter' || s.type === 'tree');
            const leaves = []; const walk = d => { if (!d) return;
                if (d._leaf) leaves.push(d); (d.children || []).forEach(walk); };
            (sc.data || []).forEach(walk);
            const leaf = leaves.find(d => d.itemStyle && d.itemStyle.color &&
                d.itemStyle.color.toLowerCase() !== '%s' && d.itemStyle.color.toLowerCase() !== '%s');
            if (!leaf) return null;
            const px = c.convertToPixel({seriesIndex: 0}, leaf.value);
            return {x: px[0], y: px[1], name: leaf._name || ''};
        }""" % (UNMAPPED, HIT))
        tip = ''
        if pt:
            pg.evaluate('window.scrollTo(0,0)')
            pg.wait_for_timeout(150)
            box = pg.locator('#chart').bounding_box()
            # convertToPixel 给的是**画布内**坐标 → 要加画布在视口里的偏移（踩过）
            pg.mouse.move(box['x'] + pt['x'] - 6, box['y'] + pt['y'])
            pg.wait_for_timeout(200)
            pg.mouse.move(box['x'] + pt['x'], box['y'] + pt['y'])
            pg.wait_for_timeout(700)
            tip = pg.evaluate("""() => {
                const c = document.getElementById('chart');
                let out = '';
                c.querySelectorAll('div').forEach(d => {
                    if (getComputedStyle(d).position === 'absolute' && d.innerText && d.innerText.trim())
                        out = out || d.innerText; });
                return out;
            }""")
        print('C7  悬停 %-46s tooltip: %s' % ((pt or {}).get('name', '（取不到）')[:46],
                                             tip.replace('\n', ' | ')[:110]))
        if 'genus' not in tip.lower():
            fails.append('C7 tooltip 里没有 genus 行')

        # ---------- C8 环形模式 ----------
        go(base + '?mode=radial')
        legend_rad = pg.inner_text('#genusLegend')
        png_rad_on = shoot('RAD_ON')
        pg.uncheck('#colorGenus')
        pg.wait_for_timeout(600)
        png_rad_off = shoot('RAD_OFF')
        n_rad, _ = diff_px(png_rad_on, png_rad_off)
        print('C8  环形：开 vs 关 差异像素 %s | 图例非空 %s' % (n_rad, bool(legend_rad.strip())))
        if not n_rad or not legend_rad.strip():
            fails.append('C8 环形模式下按属着色没生效')
        # 注意：环形树的颜色写在**数据层** itemStyle —— 环形是 `tree` 系列，
        # series 级 itemStyle 回调里取不到挂在节点上的自定义字段（实测）。

        # ---------- C9 大属数树的调色板 ----------
        for tid, exp_grey in EXP_CYCLE:
            go(base + '?family=Rhabdoviridae&tree=' + tid.replace('|', '%7C'))
            c2 = pg.evaluate(LEAF_COLORS_JS)
            pal2, grey2, _ = split_colors(c2)
            lg = pg.inner_text('#genusLegend')
            n_gen = pg.evaluate("() => document.querySelectorAll('#genusLegend .gi').length")
            print('C9  %-22s 调色板 %2d 色 | 灰 %d 片（期望 %d）| 循环提示 %s | 图例 %d 条'
                  % (tid, len(pal2), grey2, exp_grey, 'repeat' in lg, n_gen))
            if len(pal2) != 24:
                # 旧版 hsl(i*30) 每 12 步绕回同一色相 → 只会出 12 色，这条能直接抓住
                fails.append('C9 %s 调色板未恰好用满 24 色（实测 %d）' % (tid, len(pal2)))
            if grey2 != exp_grey:
                fails.append('C9 %s 灰叶数 %d != 期望 %d' % (tid, grey2, exp_grey))
            if 'repeat' not in lg:
                fails.append('C9 %s 属数 >24 却没给「颜色循环」提示' % tid)

        # ---------- C10 切语言 ----------
        # 按钮 onclick 是 setLang(lang()==='zh' ? 'en' : 'zh')，lang() 读 localStorage
        # → 必须**先清掉** localStorage（回到 en），点一下才会切到 zh（踩过：设成 zh 再点会翻回 en）。
        go(base)
        pg.evaluate("() => { try { localStorage.removeItem('pvdb_lang'); } catch (e) {} }")
        pg.reload(wait_until='networkidle')
        pg.wait_for_selector('#chart canvas', timeout=25000)
        pg.wait_for_timeout(700)
        before = pg.evaluate('document.documentElement.lang')
        btn = pg.evaluate("""() => { const b = document.getElementById('pvdb-lang-btn')
            || document.getElementById('pvdb-i18n-btn'); if (b) { b.click(); return b.id; } return ''; }""")
        pg.wait_for_timeout(900)
        after = pg.evaluate('document.documentElement.lang')
        zh_legend = pg.inner_text('#genusLegend')
        zh_footer = pg.evaluate("() => document.querySelector('footer').innerText")
        ok_legend = '属由' in zh_legend
        ok_footer = '约束在同一科内' in zh_footer
        print('C10 语言：按钮 %s | %s → %s | 图例中文 %s | 页脚属来源中文 %s'
              % (btn or '（无）', before, after, ok_legend, ok_footer))
        if not btn:
            print('    ⚠️ 未找到语言按钮（i18n.js 未注入？）—— 跳过 C10')
        elif after == before:
            fails.append('C10 语言没真的切换（测试前提不成立）')
        elif not ok_legend:
            fails.append('C10 切语言后图例没刷新成中文')
        elif not ok_footer:
            fails.append('C10 页脚新增的属来源说明没被翻译（检查 data-i18n 的 EN|ZH 里是否混入了 | ）')

        # ---------- C11 搜索高亮不被覆盖 ----------
        go(base)
        pg.fill('#search', 'potexvirus')
        pg.wait_for_timeout(900)
        c3 = pg.evaluate(LEAF_COLORS_JS)
        _, _, orange = split_colors(c3)
        print('C11 搜索高亮：命中橙叶 %d 片' % orange)
        if orange == 0:
            fails.append('C11 命中色被属色盖掉了')

        # ---------- C1/C3/C4 像素比对（裁到画布区域）----------
        print()
        print('--- 像素比对 ---')
        for label, a, b in [('C1  A/A   ON vs ON2', png_on, png_on2),
                            ('C3  关闭等价 OFF vs NOGEN', png_off, png_nogen),
                            ('C4  生效   ON vs NOGEN', png_on, png_nogen)]:
            n, size = diff_px(a, b)
            if n is None:
                print('  %-24s 尺寸不同 %s —— 比对失效' % (label, size))
                fails.append('%s 截图尺寸不同' % label)
                continue
            tot = size[0] * size[1]
            print('  %-24s 差异像素 %7d / %d  (%.4f%%)' % (label, n, tot, n * 100.0 / tot))
            if label.startswith('C1') and n != 0:
                fails.append('C1 A/A 基线不为 0 —— 渲染不确定，后续结论不成立')
            if label.startswith('C3') and n != 0:
                fails.append('C3 关掉开关后与派生数据缺失时不一致（关掉后仍有副作用）')
            if label.startswith('C4') and n == 0:
                fails.append('C4 开关打开与关闭无差异 —— 改动没生效')

        br.close()
    shutdown()
    if not args.keep:
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        print('\n截图保留在: %s' % tmp)

    print()
    if fails:
        for f in fails:
            print('❌ %s' % f)
        print('\n有判据未通过 ❌')
        return 1
    print('全部判据通过 ✅')
    return 0


if __name__ == '__main__':
    sys.exit(main())
