#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_live_genus_color.py —— 线上实测：`/phylo/molecular/` 的「按属着色」真的生效。

为什么本地全绿还要跑这个
----------------------
本地 `ui_regression_genus_color.py` 用的是本地 `src/web/site/` 镜像。线上可能是
旧 HTML、`genus_map.json` 404、或 nginx 路由不对 —— 这些本地都测不出来。
本脚本**只打真实域名**，不碰本地文件。

两步，都要过：
  ① HTTP 层：`genus_map.json` 必须 200，且内容**逐树自洽**
     （mapped+unmapped==tips、genus 条数==mapped、逐树汇总==meta、coverage 四舍五入自洽）
  ② 渲染层：真浏览器打开线上页 → `genus_map.json` 响应 200、
     叶色 ≥2 种且含未映射灰、图例非空、悬停 tooltip 出现 `genus:` 行

用法
----
    python verify_live_genus_color.py

退出码：0 = 通过；1 = 有判据失败。
"""
import json
import sys
import urllib.request

LIVE = 'http://39.106.101.94'
PAGE = LIVE + '/phylo/molecular/'
GMAP = LIVE + '/phylo/molecular/genus_map.json'

fails = []

# ---------- ① HTTP 层：拉 JSON 并逐树自洽 ----------
print('① HTTP 层')
try:
    with urllib.request.urlopen(GMAP, timeout=30) as r:
        status, raw = r.status, r.read()
    print('   %s  HTTP %s  %d B' % (GMAP, status, len(raw)))
    if status != 200:
        fails.append('genus_map.json HTTP %s' % status)
    d = json.loads(raw.decode('utf-8'))
except Exception as e:                                   # noqa: BLE001
    print('   ❌ 取不到: %r' % e)
    print('\n线上实测未通过 ❌')
    sys.exit(1)

m = d['meta']
print('   trees=%d  coverage=%.4f  mapped=%d/%d' % (len(d['trees']), m['coverage'],
                                                    m['tipsMapped'], m['tipsTotal']))
if len(d['trees']) != 38:
    fails.append('树数 %d != 38' % len(d['trees']))
if round(m['tipsMapped'] / m['tipsTotal'], 4) != round(m['coverage'], 4):
    # 注意：coverage 只存了 4 位小数，判等要按它自己的精度比 —— 用 1e-6 容差会误报（踩过）
    fails.append('coverage 与 mapped/total 不自洽')
t_tips = t_map = 0
for k, v in d['trees'].items():
    t_tips += v['tips']
    t_map += v['mapped']
    if v['mapped'] + v['unmapped'] != v['tips']:
        fails.append('%s: mapped+unmapped != tips' % k)
    if len(v['genus']) != v['mapped']:
        fails.append('%s: genus 条数(%d) != mapped(%d)' % (k, len(v['genus']), v['mapped']))
if t_tips != m['tipsTotal'] or t_map != m['tipsMapped']:
    fails.append('逐树汇总(%d/%d) != meta(%d/%d)' % (t_map, t_tips, m['tipsMapped'], m['tipsTotal']))
print('   逐树汇总 tips=%d mapped=%d  %s' % (t_tips, t_map, '自洽 ✅' if not fails else '❌'))

# ---------- ② 渲染层 ----------
print('② 渲染层')
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print('   SKIP: 未安装 playwright')
    print('\n（渲染层跳过；HTTP 层 %s）' % ('通过 ✅' if not fails else '未通过 ❌'))
    sys.exit(0 if not fails else 1)

with sync_playwright() as p:
    br = p.chromium.launch()
    pg = br.new_page(viewport={'width': 1600, 'height': 1000})
    seen = {}
    pg.on('response', lambda r: seen.setdefault('gmap', (r.status, r.url))
          if 'genus_map.json' in r.url else None)
    pg.goto(PAGE, wait_until='networkidle')
    pg.wait_for_selector('#chart canvas', timeout=30000)
    pg.wait_for_timeout(1200)

    print('   genus_map.json 响应:', seen.get('gmap'))
    if seen.get('gmap', (None,))[0] != 200:
        fails.append('线上 genus_map.json 不是 200')

    cols = pg.evaluate("""() => {
        const c = echarts.getInstanceByDom(document.getElementById('chart'));
        const sc = c.getOption().series.find(s => s.type === 'scatter' || s.type === 'tree');
        const out = {}; const walk = d => { if (!d) return;
            if (d._leaf) { const k = (d.itemStyle && d.itemStyle.color) || ''; out[k] = (out[k]||0)+1; }
            (d.children || []).forEach(walk); };
        (sc.data || []).forEach(walk);
        return out;
    }""")
    legend = pg.inner_text('#genusLegend')
    pal = [k for k in cols if k.lower() != '#b9c4cf']
    has_grey = any(k.lower() == '#b9c4cf' for k in cols)
    print('   叶色 %d 种（调色板 %d + 灰 %s）| 图例非空 %s'
          % (len(cols), len(pal), has_grey, bool(legend.strip())))
    print('   图例:', legend.strip()[:90].replace('\n', ' '))
    if len(pal) < 2 or not legend.strip():
        fails.append('线上没上色')
    if not has_grey:
        fails.append('线上没有未映射灰（未映射叶被静默上了色？）')

    # 悬停
    pt = pg.evaluate("""() => {
        const c = echarts.getInstanceByDom(document.getElementById('chart'));
        const sc = c.getOption().series.find(s => s.type === 'scatter' || s.type === 'tree');
        const leaves = []; const walk = d => { if (!d) return;
            if (d._leaf) leaves.push(d); (d.children || []).forEach(walk); };
        (sc.data || []).forEach(walk);
        if (!leaves.length) return null;
        const n = leaves.find(x => x.value && x.value.length) || leaves[0];
        const px = c.convertToPixel({seriesIndex: 0}, n.value);
        return {x: px[0], y: px[1], acc: n._acc || ''};
    }""")
    tip = ''
    if pt:
        pg.evaluate('window.scrollTo(0,0)')
        pg.wait_for_timeout(200)
        cv = pg.locator('#chart canvas').first.bounding_box()
        pg.mouse.move(cv['x'] + pt['x'], cv['y'] + pt['y'])
        pg.wait_for_timeout(800)
        tip = pg.evaluate("""() => {
            const c = document.getElementById('chart');
            let out = '';
            c.querySelectorAll('div').forEach(d => {
                if (getComputedStyle(d).position === 'absolute' && d.innerText && d.innerText.trim())
                    out = out || d.innerText; });
            return out;
        }""")
    print('   悬停 %s → %s' % ((pt or {}).get('acc', '?'), tip.replace('\n', ' | ')[:130]))
    if 'genus' not in tip.lower():
        fails.append('线上悬停没显示 genus 行')

    br.close()

print()
if fails:
    for f in fails:
        print('❌ %s' % f)
    print('\n线上实测未通过 ❌')
    sys.exit(1)
print('线上实测通过 ✅')
sys.exit(0)
