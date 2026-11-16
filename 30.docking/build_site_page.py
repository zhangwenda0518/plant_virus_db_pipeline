#!/usr/bin/env python3
"""生成站内 /docking/ 概览页: 在线对接工具 + 后处理绘图 + 少量示例.

设计口径(2026-11-17): 不预置结果数据集(存储成本高), 页面只介绍工具与流程,
示例结果现场跑出并明确标注"示例", 数值来自 results/docking_results_*.tsv 前 5 行.

用法: venv/Scripts/python.exe build_site_page.py
输出: ../docs/docking/index.html + ../docs/docking/figures/
"""
import csv
import html
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
OUT = REPO / 'docs' / 'docking'
FIG = OUT / 'figures'

FIGURES = [
    ('affinity_ranking.png', '排名条形图', '多化合物横向比较（示例：7XCD × 10 化合物）'),
    ('style1_F27_combo.png', '出版图 style 1', '全景（黑框口袋）+ 口袋放大，虚线引出'),
    ('style2_multi.png', '出版图 style 2', 'A/B/C 多面板：全景 | 放大 | 2D 图 + BE 字幕'),
    ('ds2d_F27_7XCD.png', '2D 相互作用图（DS 风格）', '残基气泡按氢键/疏水/π/离子分色'),
    ('diagram_F27_7XCD.svg', '2D 相互作用图（ACD 引擎）', '几何法判定 8 类相互作用'),
    ('ai_chat_ui.png', 'AI 对话绘图界面', '自然语言 → 工具调用 → 出图；底部任务队列'),
]

CSS = """
:root{--ink:#1a5276;--ink2:#1f6fa9;--green:#2c6e49;--muted:#5d6b7a;--line:#e3e8ee;--bg:#f4f6f8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:#2c3e50;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.6}
a{color:var(--ink2);text-decoration:none}a:hover{text-decoration:underline}
.hero{background:linear-gradient(135deg,#134e6f 0%,#1a5276 45%,#2c6e49 100%);color:#fff;padding:34px 24px 30px}
.hero-in{max-width:1280px;margin:0 auto}
.hero h1{margin:0 0 8px;font-size:26px;letter-spacing:.3px}
.hero p{margin:0;max-width:880px;font-size:13.5px;opacity:.92}
.cta{margin-top:18px;display:flex;gap:10px;flex-wrap:wrap}
.cta a{padding:11px 24px;border-radius:10px;font-size:14px;font-weight:600}
.cta a.p{background:#fff;color:#1a5276}
.cta a.s{background:rgba(255,255,255,.14);color:#fff;border:1px solid rgba(255,255,255,.45)}
.wrap{max-width:1280px;margin:0 auto;padding:22px 20px 44px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:18px}
.kpi{background:#fff;border:1px solid var(--line);border-radius:10px;padding:12px 10px;text-align:center}
.kpi b{display:block;font-size:19px;color:var(--ink);font-variant-numeric:tabular-nums}
.kpi span{display:block;font-size:11px;color:var(--muted);margin-top:2px}
.panel{background:#fff;border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:16px;box-shadow:0 1px 3px rgba(20,60,90,.04)}
.panel h2{margin:0;font-size:15px;color:var(--ink)}
.panel-head{display:flex;align-items:baseline;gap:12px;justify-content:space-between;flex-wrap:wrap;margin-bottom:10px}
.panel-head .hint{font-size:11.5px;color:var(--muted)}
.flow{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px}
.step{background:#f7fafc;border:1px solid var(--line);border-radius:10px;padding:12px;font-size:11.5px;color:var(--muted);line-height:1.55}
.step b{display:block;color:var(--ink);font-size:12.5px;margin-bottom:3px}
.step .n{display:inline-block;width:18px;height:18px;border-radius:50%;background:var(--ink);color:#fff;text-align:center;font-size:11px;line-height:18px;margin-right:6px}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{padding:7px 9px;border-bottom:1px solid var(--line);text-align:left}
th{background:#f7fafc;font-size:11.5px;color:var(--muted);white-space:nowrap}
td.num{text-align:right;font-variant-numeric:tabular-nums;font-weight:600}
.tag{display:inline-block;font-size:10px;padding:1px 6px;border-radius:999px;background:#fff6e5;color:#8a6d1a;border:1px solid #f0dfae;margin-left:6px}
.gal{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:14px}
.fig{background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px;display:flex;flex-direction:column;gap:6px}
.fig img{width:100%;height:auto;border-radius:6px;border:1px solid #f0f3f6;background:#fff}
.fig .cap{font-size:11.5px;color:var(--muted);line-height:1.45}
.fig .cap b{color:#34495e;font-size:12px}
.viewer{position:relative;width:100%;height:560px;border:1px solid var(--line);border-radius:10px;background:#fff;overflow:hidden}
.note{font-size:12px;color:#41576b;background:#fbfcfd;border-left:3px solid #b9d3e4;padding:10px 12px;border-radius:0 8px 8px 0}
.note.warn{border-left-color:#e8c07a;background:#fffdf7}
code{font-family:ui-monospace,Consolas,monospace;font-size:11.5px;background:#f2f5f8;padding:1px 5px;border-radius:4px}
.tools{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}
.tools .tool{font-family:ui-monospace,Consolas,monospace;font-size:11px;background:#eef6f0;color:#2c6e49;border:1px solid #d3e8da;border-radius:999px;padding:2px 8px}
footer{max-width:1280px;margin:0 auto;padding:0 20px 30px;font-size:11.5px;color:var(--muted)}
"""

def load_examples(n=5):
    cands = sorted((HERE / 'results').glob('docking_results_*.tsv'))
    if not cands:
        return [], ''
    src = cands[-1]
    rows = list(csv.DictReader(open(src, encoding='utf-8'), delimiter='\t'))
    meta = {}
    mp = HERE / 'docking_inputs' / 'compound_metadata.tsv'
    if mp.exists():
        meta = {m['dock_name']: m for m in csv.DictReader(open(mp, encoding='utf-8'), delimiter='\t')}
    for r in rows:
        m = meta.get(r.get('Name', ''), {})
        if not r.get('compound_name'):
            r['compound_name'] = m.get('compound_name', '')
        if not r.get('linked_viruses'):
            r['linked_viruses'] = m.get('viruses', '')
    rows.sort(key=lambda r: float(r['Top Score']))
    return rows[:n], src.name

def svg_to_png(svg_path):
    try:
        from svglib.svglib import svg2rlg
        from reportlab.graphics import renderPM
        d = svg2rlg(str(svg_path))
        d.scale(2.0, 2.0); d.width *= 2.0; d.height *= 2.0
        out = svg_path.with_suffix('.png')
        renderPM.drawToFile(d, str(out), fmt='PNG', dpi=300)
        return out
    except Exception as e:
        print('svg->png skipped:', e)
        return None

def build():
    rows, src_name = load_examples(5)
    OUT.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)
    for name, _t, _c in FIGURES:
        s = HERE / 'results' / 'figures' / name
        if s.exists():
            shutil.copy2(s, FIG / name)
    viewer = HERE / 'results' / 'figures' / 'viewer.html'
    if viewer.exists():
        shutil.copy2(viewer, OUT / 'viewer.html')

    trs = []
    for i, r in enumerate(rows, 1):
        trs.append('<tr><td class="num">%d</td><td>%s</td><td>%s</td><td>%s</td>'
                   '<td class="num">%.2f</td></tr>' % (
                       i, html.escape(r['Name']),
                       html.escape(r.get('compound_name', '') or ''),
                       html.escape(r.get('linked_viruses', '') or ''),
                       float(r['Top Score'])))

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
        figs.append('<div class="fig"><img src="figures/%s" alt="%s">'
                    '<div class="cap"><b>%s</b><br>%s</div></div>' % (
                        fig_name, html.escape(title), html.escape(title), html.escape(cap)))

    page = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>分子对接工作台 · Docking Workbench — Plant Virus DB</title>
<style>%s</style>
</head>
<body>
<script src="/lib/site-nav.js?v=10"></script>
<div class="hero"><div class="hero-in">
  <h1>分子对接工作台 · Docking Workbench</h1>
  <p>上传蛋白质结构（PDB）与配体结构（SDF），在线运行 AutoDock Vina，
     随后一站式完成后处理：3D 结合姿势、2D 相互作用图、出版级组合图。
     <b>本站不预置对接结果数据集</b>——所有结果按需现场计算。</p>
  <div class="cta">
    <a class="p" href="/docking/run/">→ 开始在线对接</a>
    <a class="s" href="#workflow">工作流与示例</a>
  </div>
</div></div>

<div class="wrap">
  <div class="kpis">
    <div class="kpi"><b>Vina 1.2.7</b><span>对接引擎</span></div>
    <div class="kpi"><b>20 MB · ≤10</b><span>单文件上限 · 每次配体数</span></div>
    <div class="kpi"><b>17–97 s</b><span>单配体耗时（实测）</span></div>
    <div class="kpi"><b>4 类</b><span>输出：3D / 2D / 复合物 / 出版图</span></div>
  </div>

  <div class="panel" id="workflow">
    <div class="panel-head"><h2>工作流：从结构到成图</h2>
      <span class="hint">在线工具负责计算，后处理负责出图</span></div>
    <div class="flow">
      <div class="step"><b><span class="n">1</span>上传结构</b>蛋白质 PDB + 配体 SDF（支持拖放与多选，单文件 ≤20 MB、最多 10 个；2D 配体会自动生成 3D）</div>
      <div class="step"><b><span class="n">2</span>在线对接</b>自动加氢、转 PDBQT、按配体定盒（配体在受体外时自动盲盒），Vina exhaustiveness=8 / 9 poses</div>
      <div class="step"><b><span class="n">3</span>结果解读</b>9 个构象打分表 + 3D 交互查看器（可选 pose、表面、旋转）；下载 poses.sdf / complex.pdb / vina.log</div>
      <div class="step"><b><span class="n">4</span>后处理绘图</b>一键生成 2D 相互作用图；批量（≤10 配体）结果给汇总表，逐条可查看；出版组合图与 AI 对话在本地管线完成</div>
    </div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>示例结果<span class="tag">示例 · 非预置数据集</span></h2>
      <span class="hint">以下数值为 7XCD（水稻条纹病毒核蛋白）现场对接所得，仅用于说明输出形态</span></div>
    <table>
      <thead><tr><th>#</th><th>化合物 ID (PubChem)</th><th>名称</th><th>文献关联病毒</th><th style="text-align:right">Vina (kcal/mol)</th></tr></thead>
      <tbody>%s</tbody>
    </table>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>示例图表<span class="tag">示例</span></h2>
      <span class="hint">对接口径与样式示例；你的任务会产出同规格结果</span></div>
    <div class="gal">%s</div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>交互式 3D 查看器<span class="tag">示例</span></h2>
      <span class="hint">拖拽旋转 · 滚轮缩放 · 右键平移 · Pose 下拉切换 10 个构象</span></div>
    <iframe class="viewer" src="viewer.html" title="Docking pose viewer" loading="lazy"></iframe>
    <div class="note" style="margin-top:10px">
      单独打开：<a href="viewer.html" target="_blank">viewer.html</a>
    </div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>后处理 · AI 对话绘图<span class="tag">下游环节</span></h2>
      <span class="hint">不用记命令，一句话出图</span></div>
    <div class="flow" style="margin-bottom:10px">
      <div class="step"><b>本地服务</b>FastAPI + LLM function calling；<code>uvicorn server:app --port 8600</code></div>
      <div class="step"><b>能力</b>查排名、画排名图、画 2D 图、渲染 3D 出版图、拼组合图、提交批量对接</div>
      <div class="step"><b>稳定性</b>全局任务队列：子进程隔离、独立超时、排队可取消</div>
      <div class="step"><b>边界</b>需装有 PyMOL/RDKit/ACD 的机器本地运行；本站仅提供说明与入口</div>
    </div>
    <div class="tools">
      <span class="tool">list_available_data</span><span class="tool">get_top_scores</span>
      <span class="tool">draw_affinity_ranking</span><span class="tool">draw_2d_diagram</span>
      <span class="tool">render_3d_figure</span><span class="tool">compose_publication_figure</span>
      <span class="tool">run_docking_batch</span>
    </div>
    <div class="note">示例问法：「给 7XCD 前 3 名各画一张 style2 组合图」「把 7XCD 的对接挂上，先跑 10 个化合物」</div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>方法与局限</h2></div>
    <div class="note">
      <b>流程</b>：PDB/SDF → Open Babel 加氢与 PDBQT 转换 → 盒子按配体坐标生成（最小 22 Å，配体在受体外时改用受体盲盒）
      → AutoDock Vina 1.2.7（exhaustiveness 8，9 poses，固定 seed）→ 打分与姿势。<br>
      <b>局限</b>：Vina 打分是经验函数估计，<b>不等于实验结合力</b>；预测结构（AF2/自折叠）缺少配体结合态信息，盲对接噪声更大；
      不同引擎与制备协议不可直接互比。<br>
      <b>引用</b>：Anyone Can Dock (J. Cheminformatics 2026, DOI:10.1186/s13321-026-01306-2)；
      AutoDock Vina 1.2.0 (JCIM 2021, DOI:10.1021/acs.jcim.1c00203)。
    </div>
    <div class="note warn" style="margin-top:10px">
      <b>数据边界</b>：在线任务上传的结构仅用于本次计算，服务端保留最近 30 个任务用于结果下载；不对外提供预计算数据集。
      示例表格取自 %s（前 5 行），仅作展示。
    </div>
  </div>
</div>
<footer>在线对接服务部署于本机 127.0.0.1:8700（nginx /docking-api/ 反代）· 单任务排队 · 900 秒超时</footer>
</body>
</html>
""" % (CSS, '\n'.join(trs), '\n'.join(figs), html.escape(src_name or '-'))

    (OUT / 'index.html').write_text(page, encoding='utf-8')
    print('wrote', OUT / 'index.html', '| examples', len(rows), '| figs', len(figs))

if __name__ == '__main__':
    build()
