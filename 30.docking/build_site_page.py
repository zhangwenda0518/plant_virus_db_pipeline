#!/usr/bin/env python3
"""生成站内 /docking/ 单页 = 在线对接工具(run_page.html) + 工作流/示例/图库/后处理说明.

/run/ 旧地址输出 meta-refresh 重定向页, 兼容已收藏链接.
用法: venv/Scripts/python.exe build_site_page.py
"""
import csv
import html
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
OUT = REPO / 'docs' / 'docking'
RUN_DIR = OUT / 'run'
FIG = OUT / 'figures'
RUN_SRC = HERE / 'run_page.html'

FIGURES = [
    ('affinity_ranking.png', '排名条形图', '多化合物横向比较（示例：7XCD × 10 化合物）'),
    ('style1_F27_combo.png', '出版图 style 1', '全景（黑框口袋）+ 口袋放大，虚线引出'),
    ('style2_multi.png', '出版图 style 2', 'A/B/C 多面板：全景 | 放大 | 2D 图 + BE 字幕'),
    ('ds2d_F27_7XCD.png', '2D 相互作用图（DS 风格）', '残基气泡按氢键/疏水/π/离子分色'),
    ('ai_chat_ui.png', 'AI 对话绘图界面', '自然语言 → 工具调用 → 出图；底部任务队列'),
]

EXTRA_CSS = """
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:16px}
.kpi{background:#fff;border:1px solid var(--line);border-radius:10px;padding:12px 10px;text-align:center}
.kpi b{display:block;font-size:19px;color:var(--ink);font-variant-numeric:tabular-nums}
.kpi span{display:block;font-size:11px;color:var(--muted);margin-top:2px}
.flow{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;margin-bottom:10px}
.step{background:#f7fafc;border:1px solid var(--line);border-radius:10px;padding:12px;font-size:11.5px;color:var(--muted);line-height:1.55}
.step b{display:block;color:var(--ink);font-size:12.5px;margin-bottom:3px}
.step .n{display:inline-block;width:18px;height:18px;border-radius:50%;background:var(--ink);color:#fff;text-align:center;font-size:11px;line-height:18px;margin-right:6px}
.tag{display:inline-block;font-size:10px;padding:1px 6px;border-radius:999px;background:#fff6e5;color:#8a6d1a;border:1px solid #f0dfae;margin-left:6px;vertical-align:middle}
.gal{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;align-items:start}
@media(max-width:900px){.gal{grid-template-columns:1fr}}
.fig{background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px;display:flex;flex-direction:column;gap:6px}
.fig img{width:100%;height:auto;border-radius:6px;border:1px solid #f0f3f6;background:#fff}
.fig .cap{font-size:11.5px;color:var(--muted);line-height:1.45}
.fig .cap b{color:#34495e;font-size:12px}
.viewer{position:relative;width:100%;height:560px;border:1px solid var(--line);border-radius:10px;background:#fff;overflow:hidden}
.tools{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
.tools .tool{font-family:ui-monospace,Consolas,monospace;font-size:11px;background:#eef6f0;color:#2c6e49;border:1px solid #d3e8da;border-radius:999px;padding:2px 8px}
code{font-family:ui-monospace,Consolas,monospace;font-size:11.5px;background:#f2f5f8;padding:1px 5px;border-radius:4px}
.hero .meta{margin-top:10px;font-size:12px;opacity:.8;font-variant-numeric:tabular-nums}
details.ovfold{background:#fff;border:1px solid var(--line);border-radius:12px;margin-bottom:16px;padding:0;overflow:hidden}
details.ovfold>summary{cursor:pointer;list-style:none;padding:14px 20px;font-size:15px;font-weight:600;color:var(--ink);display:flex;justify-content:space-between;align-items:baseline;gap:10px}
details.ovfold>summary::-webkit-details-marker{display:none}
details.ovfold>summary::after{content:'展开 ▾';font-size:11.5px;color:var(--muted);font-weight:normal;white-space:nowrap}
details.ovfold[open]>summary::after{content:'收起 ▴'}
details.ovfold>summary:hover{background:#f7fafc}
details.ovfold>.body{padding:2px 20px 16px}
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
    OUT.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)
    for name, _t, _c in FIGURES:
        s = HERE / 'results' / 'figures' / name
        if s.exists():
            shutil.copy2(s, FIG / name)
    viewer = HERE / 'results' / 'figures' / 'viewer.html'
    if viewer.exists():
        shutil.copy2(viewer, OUT / 'viewer.html')

    rows, src_name = load_examples(5)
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
    return trs, figs, src_name

OVERVIEW_PANELS = """
  <div class="panel" id="workflow">
    <div class="panel-head"><h2>工作流：从结构到成图</h2>
      <span class="hint">在线工具负责计算，后处理负责出图</span></div>
    <div class="flow">
      <div class="step"><b><span class="n">1</span>上传结构</b>蛋白质 PDB + 配体 SDF（支持拖放与多选，单文件 ≤20 MB、最多 10 个；选择后即时预览受体 3D 与配体 2D/3D 结构；2D 配体直接粘贴 SMILES 或用分子编辑器绘制）</div>
      <div class="step"><b><span class="n">2</span>在线对接</b>自动加氢、转 PDBQT、按配体定盒（配体在受体外时自动盲盒），Vina exhaustiveness=8 / 9 poses</div>
      <div class="step"><b><span class="n">3</span>结果解读</b>9 个构象打分表 + 3D 互作视图（氢键/疏水/π/离子虚线 + 残基标签）与残基互作表；下载 poses.sdf / complex.pdb / vina.log</div>
      <div class="step"><b><span class="n">4</span>后处理绘图</b>一键生成 2D 相互作用图；批量结果有汇总表，逐条可查看；出版组合图与 AI 对话在本地管线完成</div>
    </div>
  </div>

  <details class="ovfold">
    <summary>示例结果 <small style="font-size:11px;color:#8b98a5;font-weight:normal">7XCD 现场对接 · 仅说明输出形态</small></summary>
    <div class="body">
      <table>
        <thead><tr><th>#</th><th>化合物 ID (PubChem)</th><th>名称</th><th>文献关联病毒</th><th style="text-align:right">Vina (kcal/mol)</th></tr></thead>
        <tbody>%TRS%</tbody>
      </table>
    </div>
  </details>

  <details class="ovfold">
    <summary>示例图表 <small style="font-size:11px;color:#8b98a5;font-weight:normal">对接口径与样式示例；你的任务产出同规格结果</small></summary>
    <div class="body"><div class="gal">%FIGS%</div></div>
  </details>

  <details class="ovfold">
    <summary>交互式 3D 查看器 <small style="font-size:11px;color:#8b98a5;font-weight:normal">拖拽旋转 · 滚轮缩放 · Pose 切换</small></summary>
    <div class="body"><iframe class="viewer" src="viewer.html" title="Docking pose viewer" loading="lazy"></iframe></div>
  </details>

  <details class="ovfold">
    <summary>后处理 · AI 对话绘图 <small style="font-size:11px;color:#8b98a5;font-weight:normal">本地管线，一句话出图</small></summary>
    <div class="body">
      <div class="flow" style="margin-bottom:8px">
        <div class="step"><b>本地服务</b>FastAPI + LLM function calling；<code>uvicorn server:app --port 8600</code></div>
        <div class="step"><b>能力</b>查排名、画排名图、2D 图、3D 出版图、拼组合图、提交批量对接</div>
        <div class="step"><b>稳定性</b>全局任务队列：子进程隔离、独立超时、排队可取消</div>
        <div class="step"><b>边界</b>需装有 PyMOL/RDKit/ACD 的机器本地运行；本站仅提供说明与入口</div>
      </div>
      <div class="tools">
        <span class="tool">list_available_data</span><span class="tool">get_top_scores</span>
        <span class="tool">draw_affinity_ranking</span><span class="tool">draw_2d_diagram</span>
        <span class="tool">render_3d_figure</span><span class="tool">compose_publication_figure</span>
        <span class="tool">run_docking_batch</span>
      </div>
      <div class="note">示例问法：「给 7XCD 上方的示例再画一张 2D 相互作用图」「给 7XCD 前 3 名各画一张 style2 组合图」</div>
    </div>
  </details>

  <div class="panel">
    <div class="panel-head"><h2>方法与局限</h2></div>
    <div class="note">
      <b>流程</b>：PDB/SDF/SMILES → Open Babel 加氢与 PDBQT 转换 → 盒子按配体坐标生成（最小 22 Å，配体在受体外时改用受体盲盒）
      → AutoDock Vina 1.2.7（exhaustiveness 8，9 poses，固定 seed）→ 打分与姿势。
      受体没有现成结构时，可用「序列同源建模」：RCSB 找模板 → MODELLER 建模 → DOPE 评估 → 直接作为受体对接。<br>
      <b>局限</b>：Vina 打分是经验函数估计，<b>不等于实验结合力</b>；预测结构（AF2/自折叠/同源模型）缺少配体结合态信息，盲对接噪声更大；
      不同引擎与制备协议不可直接互比。<br>
      <b>引用</b>：Anyone Can Dock (J. Cheminformatics 2026, DOI:10.1186/s13321-026-01306-2)；
      AutoDock Vina 1.2.0 (JCIM 2021, DOI:10.1021/acs.jcim.1c00203)；MODELLER 10.8 (10.1002/prot.34065)。
    </div>
    <div class="note warn" style="margin-top:10px;border-left-color:#e8c07a;background:#fffdf7">
      <b>数据边界</b>：在线任务上传的结构仅用于本次计算，服务端保留最近 30 个任务；不对外提供预计算数据集。
      示例表格取自 %SRC%（前 5 行）。
    </div>
  </div>
"""

REDIRECT_HTML = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="0;url=/docking/">
<title>已合并 · Moved</title></head>
<body style="font-family:sans-serif;padding:40px;font-size:14px">
在线对接已合并到 <a href="/docking/">/docking/</a> 主页，正在跳转…
<script>location.replace('/docking/');</script>
</body></html>
"""

def main():
    trs, figs, src_name = build()
    page = RUN_SRC.read_text(encoding='utf-8')

    # 1) hero 改为工作台标题与合并描述, 去掉 CTA(源模板本就没有 CTA)
    old_hero = """  <h1>在线对接 · Online Docking</h1>
  <p>上传蛋白质结构（PDB）与配体结构（SDF），在线运行 AutoDock Vina 盲对接，
     即时查看结合姿势与打分。单任务排队执行，单文件上限 20 MB。</p>"""
    new_hero = """  <h1>分子对接工作台 · Docking Workbench</h1>
  <p>上传蛋白质结构（PDB / mmCIF）与配体结构（SDF / MOL / MOL2 / SMILES），在线运行 AutoDock Vina：
     即时打分、3D 姿势、2D 相互作用图与出版级组合图。批量 ≤10 配体；结果按需现场计算，
     <b>本站不预置对接结果数据集</b>。</p>
  <div class="meta">引擎 AutoDock Vina 1.2.7 · 单文件 ≤20 MB · 每次最多 10 配体 · 单配体实测 17–97 s · 任务排队执行（保留最近 30 个）</div>"""
    assert page.count(old_hero) == 1, 'hero not found'
    page = page.replace(old_hero, new_hero)

    # 2) 追加概览 CSS
    page = page.replace('</style>', EXTRA_CSS + '</style>', 1)

    # 3) 在 footer 前插入概览面板
    marker = '<footer style="max-width:1440px'
    assert marker in page, 'footer marker not found'
    overview = (OVERVIEW_PANELS
                .replace('%TRS%', '\n'.join(trs))
                .replace('%FIGS%', '\n'.join(figs))
                .replace('%SRC%', html.escape(src_name or '-')))
    page = page.replace(marker, overview + marker)

    (OUT / 'index.html').write_text(page, encoding='utf-8')

    # 4) /docking/run/ → 重定向页
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    (RUN_DIR / 'index.html').write_text(REDIRECT_HTML, encoding='utf-8')
    print('wrote', OUT / 'index.html', '| examples', len(trs), '| figs', len(figs), '| redirect run/')

if __name__ == '__main__':
    main()
