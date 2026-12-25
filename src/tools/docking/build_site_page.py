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
REPO = HERE.parent.parent.parent
OUT = REPO / 'src/web/site' / 'docking'
RUN_DIR = OUT / 'run'
FIG = OUT / 'figures'
RUN_SRC = HERE / 'run_page.html'

FIGURES = [
    ('affinity_ranking.png', '亲和力排名 · 7XCD × 10 化合物', 'Top 10 化合物按 Vina 分数排序（红 ≤ -6、橙 ≤ -5，灰为更弱）'),
    ('style1_F27_combo.png', 'Style 1 · 7XCD + F27', '全景（黑框口袋）+ 口袋放大，虚线引出'),
    ('style2_multi.png', 'Style 2 · 7XCD × F27 / Berberine / AHK', 'A/B/C 三行：全景、口袋放大与 2D 接触图，带 BE 字幕'),
    ('ds2d_F27_7XCD.png', '2D 相互作用图 · 7XCD + F27（DS 风格）', '残基气泡按氢键 / 疏水 / π 堆积 / 离子分色'),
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
.gal{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;align-items:stretch}
@media(max-width:900px){.gal{grid-template-columns:1fr}}
.fig{background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px;display:flex;flex-direction:column;gap:8px;color:inherit;text-decoration:none;transition:border-color .15s,box-shadow .15s}
.fig:hover{border-color:#b9cfe0;box-shadow:0 3px 12px rgba(20,60,90,.08);text-decoration:none}
.fig .imgbox{height:250px;display:flex;align-items:center;justify-content:center;border:1px solid #f0f3f6;border-radius:6px;background:#fff;overflow:hidden}
.fig .imgbox img{max-width:100%;max-height:100%;width:auto;height:auto;object-fit:contain;display:block;border-radius:0;border:0}
.fig .cap{font-size:11.5px;color:var(--muted);line-height:1.5}
.fig .cap b{color:#34495e;font-size:12.5px}
.fig .cap .full{float:right;color:var(--ink2);font-size:11px;font-weight:normal}
.viewer{position:relative;width:100%;height:580px;border:1px solid var(--line);border-radius:10px;background:#fff;overflow:hidden}
@media(max-width:760px){.viewer{height:720px}}
.tools{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
.tools .tool{font-family:ui-monospace,Consolas,monospace;font-size:11px;background:#eef6f0;color:#2c6e49;border:1px solid #d3e8da;border-radius:999px;padding:2px 8px}
code{font-family:ui-monospace,Consolas,monospace;font-size:11.5px;background:#f2f5f8;padding:1px 5px;border-radius:4px}
.hero .meta{margin-top:10px;font-size:12px;opacity:.8;font-variant-numeric:tabular-nums}
.ov-head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin:26px 0 12px}
.ov-head h2{margin:0;font-size:16px;color:var(--ink)}
.ov-head span{font-size:12px;color:var(--muted)}
details.ovfold{background:#fff;border:1px solid var(--line);border-radius:12px;margin-bottom:16px;padding:0;overflow:hidden;box-shadow:0 1px 3px rgba(20,60,90,.04)}
details.ovfold>summary{cursor:pointer;list-style:none;padding:14px 20px;font-size:15px;font-weight:600;color:var(--ink);display:flex;justify-content:space-between;align-items:baseline;gap:10px}
details.ovfold>summary::-webkit-details-marker{display:none}
details.ovfold>summary::after{content:'▾';font-size:13px;color:var(--muted);font-weight:normal;white-space:nowrap}
details.ovfold[open]>summary::after{content:'▴'}
details.ovfold>summary:hover{background:#f7fafc}
details.ovfold>.body{padding:4px 20px 18px}
details.ovfold .ov-sub{font-size:11.5px;color:#8b98a5;font-weight:normal;text-align:right}
details.ovfold .ov-lead{font-size:12.5px;color:#41576b;line-height:1.55;margin:0 0 10px}
.filline{font-size:11.5px;color:var(--muted);margin-top:8px}
.ai-shot{margin:12px 0 0}
.ai-shot img{width:100%;max-width:980px;border:1px solid var(--line);border-radius:10px;display:block}
.ai-shot figcaption{font-size:11.5px;color:var(--muted);margin-top:6px;max-width:980px}
.tblwrap{overflow-x:auto}
@media(max-width:640px){
  .tblwrap table{min-width:560px}
  details.ovfold>summary{display:grid;grid-template-columns:1fr auto;column-gap:8px;row-gap:2px;align-items:start}
  details.ovfold>summary>.ov-sub{grid-column:1/-1;grid-row:2;text-align:left}
  details.ovfold>summary::after{grid-column:2;grid-row:1}
}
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
        # 同一 CID 可能有别名行(如 Berberine / Ber): 正名取活性证据最多的一行, 病毒取并集
        for m in csv.DictReader(open(mp, encoding='utf-8'), delimiter='\t'):
            key = m['dock_name']
            old = meta.get(key)
            if old is None:
                meta[key] = dict(m)
                continue
            vir = '; '.join(dict.fromkeys(x.strip() for x in
                            ((old.get('viruses', '') or '') + '; ' + (m.get('viruses', '') or '')).split(';') if x.strip()))
            if int(m.get('n_activity_rows') or 0) > int(old.get('n_activity_rows') or 0):
                meta[key] = dict(m, viruses=vir)
            else:
                old['viruses'] = vir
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

def write_site_viewer(raw, dst):
    """给 make_viewer 产出的裸 viewer.html 加上站内 head / 语言切换槽 / data-i18n 对照."""
    s = raw
    s = s.replace('<title>Docking viewer</title>', '<title>Docking viewer · 7XCD + F27</title>')
    s = s.replace('<script src="/lib/3dmol/3Dmol-min.js"></script>',
                  '<script src="/lib/3dmol/3Dmol-min.js?v=77376dd00b1b"></script>')
    old_css = '</style><link rel="stylesheet" href="/lib/pvdp-interior.css?v=d1dc3b9e4a0a">'
    if old_css in s:
        s = s.replace(old_css,
            '</style><script defer src="/i18n.js?v=20261218"></script>'
            '<link rel="stylesheet" href="/lib/pvdp-interior.css?v=fb6b5fed4652">\n'
            '<link rel="icon" type="image/svg+xml" href="/favicon.svg">'
            '<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png?v=08d1">')
    s = s.replace('<div id="panel">\n  <h1>Docking · 7XCD · Rice stripe virus nucleoprotein</h1>',
                  '<div id="panel"><span id="pvdb-lang-slot"></span>\n'
                  '  <h1 data-i18n="Docking · 7XCD · Rice stripe virus nucleoprotein|对接 · 7XCD · 水稻条纹病毒核蛋白">'
                  'Docking · 7XCD · Rice stripe virus nucleoprotein</h1>')
    s = s.replace('<div class="sub"><b>F27 (CID44472893)</b> · Vina score <b>-7.45</b> kcal/mol</div>',
                  '<div class="sub"><b>F27 (CID44472893)</b> · '
                  '<span data-i18n="Vina score|Vina 打分">Vina score</span> <b>-7.45</b> kcal/mol</div>')
    for bid, en, zh in [('b-surf', 'Surface', '表面'), ('b-spin', 'Spin', '旋转'),
                        ('b-pocket', 'Pocket', '口袋'), ('b-reset', 'Reset', '复位')]:
        old = '<button type="button" class="btn" id="%s">%s</button>' % (bid, en)
        new = '<button type="button" class="btn" id="%s" data-i18n="%s|%s">%s</button>' % (bid, en, zh, en)
        s = s.replace(old, new)
    s = s.replace('<div style="margin-top:12px">Pose <select id="pose-sel"></select> <span id="pose-info"></span></div>',
                  '<div style="margin-top:12px"><span data-i18n="Pose|构象">Pose</span> '
                  '<select id="pose-sel"></select> <span id="pose-info"></span></div>')
    old_info = '''  <div class="info">Left-drag to rotate · scroll to zoom · right-drag to pan.<br>
    Surface: molecular surface · Spin: auto-rotate · Pocket: residues within 4.5 Å of the ligand · Pose: switch conformation.</div>'''
    new_info = '''  <div class="info">
    <div data-i18n="Left-drag to rotate · scroll to zoom · right-drag to pan.|左键拖拽旋转 · 滚轮缩放 · 右键拖拽平移。">Left-drag to rotate · scroll to zoom · right-drag to pan.</div>
    <div data-i18n="Surface: molecular surface · Spin: auto-rotate · Pocket: residues within 4.5 Å of the ligand · Pose: switch conformation.|Surface：分子表面 · Spin：自动旋转 · Pocket：距配体 4.5 Å 内的残基 · Pose：切换构象。">Surface: molecular surface · Spin: auto-rotate · Pocket: residues within 4.5 Å of the ligand · Pose: switch conformation.</div>
  </div>'''
    if old_info in s:
        s = s.replace(old_info, new_info)
    dst.write_text(s, encoding='utf-8')

def build():
    OUT.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)
    for name, _t, _c in FIGURES:
        s = HERE / 'results' / 'figures' / name
        if s.exists():
            shutil.copy2(s, FIG / name)
    viewer = HERE / 'results' / 'figures' / 'viewer.html'
    if viewer.exists():
        write_site_viewer(viewer.read_text(encoding='utf-8'), OUT / 'viewer.html')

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
  <div class="ov-head">
    <h2>示例与后处理</h2>
    <span>与在线任务同一管线产出的静态示例</span>
  </div>

  <details class="ovfold" id="example-results">
    <summary><span>示例结果</span><small class="ov-sub">7XCD · 批量对接前 5 名</small></summary>
    <div class="body">
      <p class="ov-lead">受体 7XCD 为水稻条纹病毒（RSV）核蛋白。数值为 AutoDock Vina 打分估计（kcal/mol，越负代表预测结合越强），不等于实验结合力。</p>
      <div class="tblwrap"><table>
        <thead><tr><th>#</th><th>化合物 ID (PubChem)</th><th>名称</th><th>文献关联病毒</th><th style="text-align:right">Vina (kcal/mol)</th></tr></thead>
        <tbody>%TRS%</tbody>
      </table></div>
      <div class="filline">来源：%SRC%（按 Vina 分数排序的前 5 行）。</div>
    </div>
  </details>

  <details class="ovfold" id="example-figures">
    <summary><span>示例图表</span><small class="ov-sub">7XCD + F27 等 · 点击图片看大图</small></summary>
    <div class="body">
      <p class="ov-lead">每个任务产出相同的几类结果：亲和力排名图、2D 相互作用图、3D 全景 + 口袋放大图，以及拼版出版图。</p>
      <div class="gal">%FIGS%</div>
    </div>
  </details>

  <details class="ovfold" id="pose-viewer">
    <summary><span>交互式 3D 查看器</span><small class="ov-sub">7XCD + F27 · 10 个构象 · 拖拽旋转</small></summary>
    <div class="body">
      <p class="ov-lead">榜首示例（7XCD + F27）的构象查看器：可切换 10 个对接构象、开关分子表面、高亮 4.5 Å 口袋残基、复位视角。你自己的任务结果在上方 3D 面板查看。</p>
      <iframe class="viewer" src="viewer.html" title="Docking pose viewer · 7XCD + F27" loading="lazy"></iframe>
    </div>
  </details>

  <details class="ovfold" id="ai-figure-chat">
    <summary><span>后处理 · AI 对话绘图</span><small class="ov-sub">本地工具 · 一句话出图</small></summary>
    <div class="body">
      <p class="ov-lead">一个本地 FastAPI 小服务：一句话经 LLM 工具调用转成排名图、2D 图、3D 出版图、组合图或批量对接，并用和上方示例相同的管线出图。渲染依赖本机的 PyMOL / RDKit / ACD，因此不在本站服务器上运行。</p>
      <div class="flow" style="margin-bottom:10px">
        <div class="step"><b><span class="n">1</span>获取代码</b>仓库内源码目录：<code>src/tools/docking/webapp/</code><br><a href="https://github.com/zhangwenda0518/pvdp/tree/main/src/tools/docking/webapp" target="_blank" rel="noopener">在 GitHub 打开 ↗</a></div>
        <div class="step"><b><span class="n">2</span>配置</b>复制 config.example.json 为 config.json，填入 api_key、base_url 与 model（任意 OpenAI 兼容端点）。</div>
        <div class="step"><b><span class="n">3</span>本地启动</b><code>uvicorn server:app --port 8600</code> → <code>http://127.0.0.1:8600</code><br>环境要求：对接用的 venv，以及 PyMOL、RDKit、ACD（AutoDock Vina）。</div>
      </div>
      <div class="tools">
        <span class="tool">list_available_data</span><span class="tool">get_top_scores</span>
        <span class="tool">draw_affinity_ranking</span><span class="tool">draw_2d_diagram</span>
        <span class="tool">render_3d_figure</span><span class="tool">compose_publication_figure</span>
        <span class="tool">run_docking_batch</span>
      </div>
      <div class="note">示例问法：「给 7XCD 上的 F27 画一张 2D 相互作用图」「给 7XCD 前 3 名各画一张 style2 组合图」</div>
      <figure class="ai-shot">
        <img loading="lazy" src="figures/ai_chat_ui.png" alt="本地 AI 对话绘图界面：排名回答与 style 1 出版图">
        <figcaption>本地对话界面示意：自然语言 → 工具调用 → 出图；底部为任务队列。</figcaption>
      </figure>
    </div>
  </details>

  <div class="panel">
    <div class="panel-head"><h2>方法与局限</h2></div>
    <div class="note">
      <b>流程</b>：PDB/SDF/SMILES → Open Babel 加氢与 PDBQT 转换 → 盒子按配体坐标生成（最小 22 Å，配体在受体外时改用受体盲盒）
      → AutoDock Vina 1.2.7（exhaustiveness 8，9 poses，固定 seed）→ 打分与姿势。
      受体没有现成结构时，先用 <a href="/virus-structure/#protein">Virus Structure · 蛋白同源建模</a> 生成模型
      （RCSB 模板 → MODELLER → DOPE），再回到本页上传或一键带回。<br>
      <b>局限</b>：Vina 打分是经验函数估计，<b>不等于实验结合力</b>；预测结构（AF2/自折叠/同源模型）缺少配体结合态信息，盲对接噪声更大；
      不同引擎与制备协议不可直接互比。<br>
      <b>引用</b>：Anyone Can Dock (J. Cheminform. 2026, DOI:10.1186/s13321-026-01306-2)；
      AutoDock Vina 1.2.0 (JCIM 2021, DOI:10.1021/acs.jcim.1c00203)。
    </div>
    <div class="note warn" style="margin-top:10px;border-left-color:#e8c07a;background:#fffdf7">
      <b>数据边界</b>：在线任务上传的结构仅用于本次计算，服务端保留最近 2 小时（至少 30 个）任务；不对外提供预计算数据集。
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
  <div class="meta">引擎 AutoDock Vina 1.2.7 · 单文件 ≤20 MB · 每次最多 10 配体 · 单配体实测 17–97 s · 任务号 2 小时内有效（至少保留最近 30 个）</div>"""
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
