#!/usr/bin/env python3
"""生成站内静态页 docs/docking/index.html(排名表 + 图库 + 3D 查看器).

用法:
    venv/Scripts/python.exe build_site_page.py            # 用 results/ 最新结果
    venv/Scripts/python.exe build_site_page.py --sync     # 生成后提示同步命令
数据源:
    results/docking_results_<date>.tsv / results/figures/*
输出:
    ../docs/docking/index.html + ../docs/docking/figures/
"""
import argparse
import csv
import html
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
OUT = REPO / 'docs' / 'docking'
FIG = OUT / 'figures'

FIGURES = [
    ('affinity_ranking.png', '亲和力排名（Vina, kcal/mol）', '7XCD × 10 化合物：红 ≤ −6、橙 ≤ −5、灰为对照'),
    ('style1_F27_combo.png', '出版图 style 1：全景 + 口袋放大', 'F27（CID44472893）对 7XCD；黑框口袋、残基标签、极性接触虚线'),
    ('style2_multi.png', '出版图 style 2：A/B/C 多面板', 'F27 / 小檗碱 / AHK；每行 = 全景 | 放大 | 2D 相互作用图 + BE 字幕'),
    ('ds2d_F27_7XCD.png', '2D 相互作用图（DS 风格）', '配体键线居中，残基气泡按氢键/疏水/π/离子分色'),
    ('diagram_F27_7XCD.svg', '2D 相互作用图（ACD 引擎）', '几何法判定 8 类相互作用'),
    ('ai_chat_ui.png', '对接后 · AI 对话绘图界面', '自然语言 → 工具调用 → 出图；底部为任务队列'),
]

CSS = """
:root{--ink:#1a5276;--ink2:#1f6fa9;--green:#2c6e49;--muted:#5d6b7a;--line:#e3e8ee;--bg:#f4f6f8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:#2c3e50;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.6}
a{color:var(--ink2);text-decoration:none}a:hover{text-decoration:underline}
.hero{background:linear-gradient(135deg,#134e6f 0%,#1a5276 45%,#2c6e49 100%);color:#fff;padding:34px 24px 28px}
.hero-in{max-width:1440px;margin:0 auto}
.hero h1{margin:0 0 6px;font-size:26px;letter-spacing:.3px}
.hero p{margin:0;max-width:960px;font-size:13.5px;opacity:.9}
.hero .meta{margin-top:10px;font-size:12px;opacity:.8;font-variant-numeric:tabular-nums}
.wrap{max-width:1440px;margin:0 auto;padding:22px 20px 40px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(128px,1fr));gap:10px;margin-bottom:16px}
.kpi{background:#fff;border:1px solid var(--line);border-radius:10px;padding:12px 10px;text-align:center}
.kpi b{display:block;font-size:22px;color:var(--ink);font-variant-numeric:tabular-nums}
.kpi span{display:block;font-size:11px;color:var(--muted);margin-top:2px;white-space:nowrap}
.panel{background:#fff;border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:16px;box-shadow:0 1px 3px rgba(20,60,90,.04)}
.panel h2{margin:0;font-size:15px;color:var(--ink)}
.panel-head{display:flex;align-items:baseline;gap:12px;justify-content:space-between;flex-wrap:wrap;margin-bottom:10px}
.panel-head .hint{font-size:11.5px;color:var(--muted)}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{padding:7px 9px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{background:#f7fafc;font-size:11.5px;color:var(--muted);font-weight:600;white-space:nowrap}
td.num{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap;font-weight:600}
tr:hover td{background:#fafcfe}
.tag{display:inline-block;font-size:10.5px;padding:1px 6px;border-radius:999px;background:#eef6f0;color:#2c6e49;border:1px solid #d3e8da}
.gal{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px}
.fig{background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px;display:flex;flex-direction:column;gap:6px}
.fig img{width:100%;height:auto;border-radius:6px;background:#fff;border:1px solid #f0f3f6}
.fig .cap{font-size:11.5px;color:var(--muted);line-height:1.45}
.fig .cap b{color:#34495e;font-size:12px}
.pipe{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-bottom:12px}
.step{background:#f7fafc;border:1px solid var(--line);border-radius:9px;padding:10px 12px;font-size:11.5px;color:var(--muted);line-height:1.5}
.step b{display:block;color:var(--ink);font-size:12.5px;margin-bottom:2px}
.tools{display:flex;flex-wrap:wrap;gap:6px}
.tools .tool{font-family:ui-monospace,Consolas,monospace;font-size:11px;background:#eef6f0;color:#2c6e49;border:1px solid #d3e8da;border-radius:999px;padding:2px 8px}
code{font-family:ui-monospace,Consolas,monospace;font-size:11.5px;background:#f2f5f8;padding:1px 5px;border-radius:4px}
.viewer{width:100%;height:640px;border:1px solid var(--line);border-radius:10px;background:#fff}
.note{font-size:12px;color:#41576b;background:#fbfcfd;border-left:3px solid #b9d3e4;padding:10px 12px;border-radius:0 8px 8px 0}
footer{max-width:1440px;margin:0 auto;padding:0 20px 30px;font-size:11.5px;color:var(--muted)}
"""

def svg_to_png(svg_path):
    try:
        from svglib.svglib import svg2rlg
        from reportlab.graphics import renderPM
        d = svg2rlg(str(svg_path))
        d.scale(2.0, 2.0)
        d.width *= 2.0
        d.height *= 2.0
        out = svg_path.with_suffix('.png')
        renderPM.drawToFile(d, str(out), fmt='PNG', dpi=300)
        return out
    except Exception as e:
        print('svg->png skipped:', e)
        return None


def load_rows():
    cands = sorted((HERE / 'results').glob('docking_results_*.tsv'))
    if not cands:
        raise SystemExit('no results/docking_results_*.tsv; run run_batch.py first')
    src = cands[-1]
    rows = list(csv.DictReader(open(src, encoding='utf-8'), delimiter='\t'))
    meta = {}
    mp = HERE / 'docking_inputs' / 'compound_metadata.tsv'
    if mp.exists():
        meta = {m['dock_name']: m for m in csv.DictReader(open(mp, encoding='utf-8'), delimiter='	')}
    for r in rows:
        m = meta.get(r.get('Name', ''), {})
        if not r.get('compound_name'):
            r['compound_name'] = m.get('compound_name', '')
        if not r.get('linked_viruses'):
            r['linked_viruses'] = m.get('viruses', '')
    rows.sort(key=lambda r: float(r['Top Score']))
    return src.name, rows

def build():
    src_name, rows = load_rows()
    OUT.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)
    for name, _t, _c in FIGURES:
        s = HERE / 'results' / 'figures' / name
        if s.exists():
            shutil.copy2(s, FIG / name)
    viewer = HERE / 'results' / 'figures' / 'viewer.html'
    if viewer.exists():
        shutil.copy2(viewer, OUT / 'viewer.html')

    best = rows[0] if rows else None
    receptors = sorted({r.get('receptor_tag', '') for r in rows if r.get('receptor_tag')})
    n_lig = len({r['Name'] for r in rows})

    trs = []
    for i, r in enumerate(rows, 1):
        sc = float(r['Top Score'])
        cls = 'tag' if sc <= -6 else ''
        trs.append(
            '<tr><td class="num">%d</td><td>%s</td><td>%s</td><td>%s</td>'
            '<td class="num"><span class="%s">%.2f</span></td></tr>' % (
                i, html.escape(r['Name']),
                html.escape(r.get('compound_name', '') or ''),
                html.escape(r.get('linked_viruses', '') or ''),
                cls, sc))

    figs = []
    for name, title, cap in FIGURES:
        p = FIG / name
        if not p.exists():
            continue
        fig_name = name
        if name.endswith('.svg'):
            png = svg_to_png(p)
            if png is not None:
                fig_name = png.name
        inner = '<img src="figures/%s" alt="%s">' % (
            fig_name, html.escape(title))
        figs.append('<div class="fig">%s<div class="cap"><b>%s</b><br>%s</div></div>'
                    % (inner, html.escape(title), html.escape(cap)))

    page = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Docking · Compound–Viral Protein | 化合物–病毒蛋白对接 — Plant Virus DB</title>
<style>%s</style>
</head>
<body>
<script src="/lib/site-nav.js?v=8"></script>
<div class="hero"><div class="hero-in">
  <h1>分子对接 · Compound–Viral Protein Docking</h1>
  <p>把抗病毒化合物库与植物病毒蛋白结构对接，给出结合姿势、亲和力排名与相互作用图谱，
     作为「化合物 ↔ 病毒蛋白」关联的计算证据。</p>
  <p style="margin-top:14px"><a href="/docking/run/" style="display:inline-block;background:#fff;color:#1a5276;font-weight:600;padding:10px 22px;border-radius:9px;font-size:14px">→ 在线对接：上传 PDB + SDF 立即跑</a></p>
  <div class="meta">数据批次 %s · 引擎 AutoDock Vina 1.2.7 · 受体 %s · 生成于 %s</div>
</div></div>

<div class="wrap">
  <div class="kpis">
    <div class="kpi"><b>%d</b><span>已对接化合物</span></div>
    <div class="kpi"><b>%d</b><span>受体批次</span></div>
    <div class="kpi"><b>%.2f</b><span>最佳亲和力 (kcal/mol)</span></div>
    <div class="kpi"><b>%s</b><span>榜首化合物</span></div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>亲和力排名</h2>
      <span class="hint">Vina 打分，越负越有利于结合；≤ −6 kcal/mol 标绿</span></div>
    <table>
      <thead><tr><th>#</th><th>化合物 ID (PubChem)</th><th>化合物名称</th><th>文献关联病毒</th><th style="text-align:right">Vina (kcal/mol)</th></tr></thead>
      <tbody>%s</tbody>
    </table>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>结合姿势与相互作用</h2>
      <span class="hint">点击图片看大图；下方为可旋转的交互式 3D 查看器</span></div>
    <div class="gal">%s</div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>交互式 3D 查看器</h2>
      <span class="hint">拖拽旋转 · 滚轮缩放 · 右键平移 · Pose 下拉切换 10 个构象</span></div>
    <iframe class="viewer" src="viewer.html" title="Docking pose viewer" loading="lazy"></iframe>
    <div class="note" style="margin-top:10px">
      单独打开：<a href="viewer.html" target="_blank">viewer.html</a>（单文件，含受体与 10 个配体构象）
    </div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>对接之后 · AI 对话绘图</h2>
      <span class="hint">下游环节：不用记命令，用一句话出图</span></div>
    <div class="pipe">
      <div class="step"><b>1 对接</b><span>AutoDock Vina 盲对接，产出 pose + 打分</span></div>
      <div class="step"><b>2 结果</b><span>排名表 / 2D 相互作用 / 3D 姿势（本页上半部分）</span></div>
      <div class="step"><b>3 对话</b><span>说“给 7XCD 前 3 名各画一张 style2 组合图”</span></div>
      <div class="step"><b>4 出图</b><span>LLM 调工具 → 本地渲染 → 图片直接回到对话</span></div>
    </div>
    <div class="tools">
      <span class="tool">list_available_data</span>
      <span class="tool">get_top_scores</span>
      <span class="tool">draw_affinity_ranking</span>
      <span class="tool">draw_2d_diagram</span>
      <span class="tool">render_3d_figure</span>
      <span class="tool">compose_publication_figure</span>
      <span class="tool">run_docking_batch</span>
    </div>
    <div class="note" style="margin-top:10px">
      <b>运行方式</b>：本地服务 <code>30.docking/webapp</code>（FastAPI + LLM function calling），
      启动 <code>uvicorn server:app --port 8600</code>，浏览器打开 <code>127.0.0.1:8600</code>。
      所有分析工具经<b>全局任务队列</b>串行执行（子进程隔离、独立超时、排队可取消），
      多人同时用不会把机器压垮。配置 <code>config.json</code> 填入任一 OpenAI 兼容端点的 API key 即可。
      <br><b>说明</b>：本站只发布静态结果；对话绘图需在装有 PyMOL/RDKit/ACD 的机器上本地运行。
    </div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>方法与局限</h2></div>
    <div class="note">
      <b>流程</b>：化合物 SMILES（29.chemistry 库，346 个 MW≤650 且可旋转键≤15 的子集）→ pKaNET 质子化 →
      RDKit 3D 构象 → AutoDock Vina 1.2.7 盲对接（全蛋白 + 4 Å 盒子）→ 姿势聚类与打分。<br>
      <b>局限</b>：Vina 亲和力是打分函数估计值，<b>不等于实验结合力</b>；盲对接覆盖全蛋白，
      老结构缺失环区会引入误差；不同引擎与制备协议的分数不可直接互比。
      排名靠前的化合物-蛋白对应进一步做口袋对接、MD 或实验验证。<br>
      <b>引用</b>：Anyone Can Dock (J. Cheminformatics 2026, DOI:10.1186/s13321-026-01306-2)；
      AutoDock Vina 1.2.0 (JCIM 2021, DOI:10.1021/acs.jcim.1c00203)。
    </div>
  </div>
</div>
<footer>数据文件：%s · 图与结构由 30.docking 管线下本地生成 · 站点仅展示静态结果，不提供在线提交</footer>
</body>
</html>
""" % (CSS, html.escape(src_name), html.escape(', '.join(receptors) or '-'),
       __import__('time').strftime('%Y-%m-%d'),
       n_lig, len(receptors),
       float(best['Top Score']) if best else 0.0,
       html.escape((best.get('compound_name') or best['Name']) if best else '-'),
       '\n'.join(trs), '\n'.join(figs), html.escape(src_name))

    (OUT / 'index.html').write_text(page, encoding='utf-8')
    print('wrote', OUT / 'index.html', '| rows', len(rows), '| figs', len(figs))

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--sync', action='store_true')
    a = ap.parse_args()
    build()
    if a.sync:
        print('sync: scp -r docs/docking root@39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline/docs/')
