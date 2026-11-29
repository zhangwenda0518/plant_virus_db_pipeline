# -*- coding: utf-8 -*-
"""Patcher v2: line-array based replacements."""
import sys
sys.stdout.reconfigure(encoding='utf-8')

def load(name):
    return open(name, encoding='utf-8').read()

def save(name, t):
    open(name, 'w', encoding='utf-8', newline='\n').write(t)

def rep(t, old, new):
    if t.count(old) != 1:
        print('MISS[' + str(t.count(old)) + ']:', old[:70].replace('\n', ' | '))
        return t, False
    return t.replace(old, new), True

t = load('build_entity_pages.py')
t, a1 = rep(t, '    label = "Host 宿主" if kind == "host" else "Vector 媒介"',
    '    label = "Host" if kind == "host" else "Vector"\n    label_zh = "宿主" if kind == "host" else "媒介"')
t, a2 = rep(t, 'from urllib.parse import quote',
    'from urllib.parse import quote\n\nsys.path.insert(0, str(Path(__file__).resolve().parent))\nfrom rel_i18n import LBL, LBLA, LBLK, LBLAH, _attr')
save('build_entity_pages.py', t)
print('A:', a1, a2)

t = load('build_entity_pages.py')
old_acts_h = ("        acts = (f'<a href=\"{esc(explorer)}\">四维 Explorer（表格）→</a>'\n"
              "                f'<a href=\"{esc(explorer_net)}\">网络 Network →</a>'\n"
              "                f'<a href=\"{esc(explorer_sankey)}\">桑基 Sankey →</a>'\n"
              "                f'<a href=\"/relations/hosts/?q={qname}\">宿主树 →</a>'\n"
              "                f'<a href=\"/photos/?host={qname}\">症状照片 →</a>')")
new_acts_h = ("        acts = (f'<a href=\"{esc(explorer)}\">{LBLK(\"explorer_table\")}</a>'\n"
              "                f'<a href=\"{esc(explorer_net)}\">{LBLK(\"explorer_net\")}</a>'\n"
              "                f'<a href=\"{esc(explorer_sankey)}\">{LBLK(\"explorer_sankey\")}</a>'\n"
              "                f'<a href=\"/relations/hosts/?q={qname}\">{LBLK(\"host_tree\")}</a>'\n"
              "                f'<a href=\"/photos/?host={qname}\">{LBLK(\"symptom_photos\")}</a>')")
t, b1 = rep(t, old_acts_h, new_acts_h)
save('build_entity_pages.py', t)
print('B:', b1)

t = load('build_entity_pages.py')
old_acts_v = ("        acts = (f'<a href=\"{esc(explorer)}\">四维 Explorer（表格）→</a>'\n"
              "                f'<a href=\"{esc(explorer_net)}\">网络 Network →</a>'\n"
              "                f'<a href=\"{esc(explorer_sankey)}\">桑基 Sankey →</a>'\n"
              "                f'<a href=\"/network/?vector={qname}#tvh\">三元组网络 →</a>'\n"
              "                )")
new_acts_v = ("        acts = (f'<a href=\"{esc(explorer)}\">{LBLK(\"explorer_table\")}</a>'\n"
              "                f'<a href=\"{esc(explorer_net)}\">{LBLK(\"explorer_net\")}</a>'\n"
              "                f'<a href=\"{esc(explorer_sankey)}\">{LBLK(\"explorer_sankey\")}</a>'\n"
              "                f'<a href=\"/network/?vector=:{qname}#tvh\">{LBLK(\"triplet_network\")}</a>'\n"
              "                )")
new_acts_v = new_acts_v.replace('/network/?vector=:', '/network/?vector=')
t, b2 = rep(t, old_acts_v, new_acts_v)
save('build_entity_pages.py', t)
print('B2:', b2)

t = load('build_entity_pages.py')
t, c1 = rep(t,
    "        top_line = f'<b>主要媒介 Vectors:</b> {tags([k for k, _ in top(entity_vectors, 8)], \"vec\", 8)}'",
    "        top_line = f'<b>{LBLK(\"main_vectors\")}</b> {tags([k for k, _ in top(entity_vectors, 8)], \"vec\", 8)}'")
t, c2 = rep(t,
    "        top_line = f'<b>主要宿主 Hosts:</b> {tags([k for k, _ in top(entity_hosts, 8)], \"host\", 8)}'",
    "        top_line = f'<b>{LBLK(\"main_hosts\")}</b> {tags([k for k, _ in top(entity_hosts, 8)], \"host\", 8)}'")
save('build_entity_pages.py', t)
print('C:', c1, c2)

t = load('build_entity_pages.py')

t, e1 = rep(t,
    "        f'<div class=\"legend\" style=\"margin-top:6px\"><b>持久性 Persistence:</b> '",
    "        f'<div class=\"legend\" style=\"margin-top:6px\"><b>{LBLK(\"persistence\")}</b> '")
t, e2 = rep(t,
    "        f'<div class=\"legend\" style=\"margin-top:4px\"><b>机制 Mechanism:</b> '",
    "        f'<div class=\"legend\" style=\"margin-top:4px\"><b>{LBLK(\"mechanism\")}</b> '")
t, e3 = rep(t,
    "        f'<div class=\"legend\" style=\"margin-top:4px\"><b>途径 Route:</b> '",
    "        f'<div class=\"legend\" style=\"margin-top:4px\"><b>{LBLK(\"route\")}</b> '")
save('build_entity_pages.py', t)
print('E:', e1, e2, e3)

t = load('build_entity_pages.py')
t, f1 = rep(t,
    "        '<th>Virus 病毒</th><th>Family 科</th><th>Vectors 媒介</th><th>Hosts 宿主</th>'",
    "        '<th ' + LBLA(\"virus\") + '>Virus</th>'\n"
    "        '<th ' + LBLA(\"family\") + '>Family</th>'\n"
    "        '<th ' + LBLA(\"vectors_col\") + '>Vectors</th>'\n"
    "        '<th ' + LBLA(\"hosts_col\") + '>Hosts</th>'")
t, f2 = rep(t,
    "        '<th>持久性 Persistence</th><th>机制 Mechanism</th><th>途径 Route</th>'",
    "        '<th ' + LBLA(\"persistence\") + '>Persistence</th>'\n"
    "        '<th ' + LBLA(\"mechanism\") + '>Mechanism</th>'\n"
    "        '<th ' + LBLA(\"route\") + '>Route</th>'")
t, f3 = rep(t,
    "        '<th>Evidence 证据</th>'",
    "        '<th ' + LBLA(\"evidence_col\") + '>Evidence</th>'")
t, f4 = rep(t,
    "'<tr><td colspan=\"8\" class=\"muted\">No virus cards.</td></tr>') +",
    "'<tr><td colspan=\"8\" class=\"muted\" ' + LBLA(\"no_virus_cards\") + '>No virus cards.</td></tr>') +")
save('build_entity_pages.py', t)
print('F:', f1, f2, f3, f4)

t = load('build_entity_pages.py')
t, g1 = rep(t,
    "            '<section class=\"panel\"><h2>Additional literature evidence (' + f\"{len(edges):,}\" + ')</h2>'",
    "            '<section class=\"panel\"><h2 data-i18n=\"Additional literature evidence (' + f\"{len(edges):,}\" + ')|其他文献证据（' + f\"{len(edges):,}\" + '）\">Additional literature evidence (' + f\"{len(edges):,}\" + ')</h2>'")
t, g2 = rep(t,
    "            '<div class=\"table-wrap\"><table><thead><tr><th>Virus 病毒</th><th>Vector 媒介</th><th>DOI</th><th>Evidence sentence</th></tr></thead>'",
    "            '<div class=\"table-wrap\"><table><thead><tr>'\n"
    "            '<th ' + LBLA(\"virus\") + '>Virus</th>'\n"
    "            '<th ' + LBLA(\"vector_col\") + '>Vector</th>'\n"
    "            '<th>DOI</th>'\n"
    "            '<th ' + LBLA(\"evidence_sentence\") + '>Evidence sentence</th>'\n"
    "            '</tr></thead>'")
t, g3 = rep(t,
    "            '<p class=\"legend\" style=\"margin-top:6px\">These records are included in the evidence-record and DOI KPIs above; they are shown separately because they are pair-level claims without a host.</p>'",
    "            '<p class=\"legend\" style=\"margin-top:6px\" ' + LBLAH(\"audit_p\") + '>' + LBL[\"audit_p\"][0] + '</p>'")
save('build_entity_pages.py', t)
print('G:', g1, g2, g3)

t = load('build_entity_pages.py')
t, h1 = rep(t,
    '  <div class="crumb"><a href="/">Plant Virus DB</a> › <a href="/relations/">Relations</a> › <a href="/relations/{kind}/">{label}</a></div>',
    '  <div class="crumb"><a href="/">Plant Virus DB</a> › <a href="/relations/">Relations</a> › <a href="/relations/{kind}/"><span data-i18n="{label}|{label_zh}">{label}</span></a></div>')
t, h2 = rep(t,
    '  <span class="kind">{icon} {label}</span>',
    '  <span class="kind">{icon} <span data-i18n="{label}|{label_zh}">{label}</span></span>')
t, h3 = rep(t,
    '  <p>Virus evidence records linked to this {kind}. Persistence, mechanism and route are shown in separate columns; open the four-axis Explorer for network, Sankey and matrix views.</p>',
    '  <p data-i18n-html="{hero_attr}">{hero_en}</p>')
save('build_entity_pages.py', t)
print('H:', h1, h2, h3)

t = load('build_entity_pages.py')
t, h4 = rep(t,
    '    <div class="kpi"><b>{len(cards):,}</b><span>virus records</span></div>',
    '    <div class="kpi"><b>{len(cards):,}</b><span {LBLA("virus_records")}>virus records</span></div>')
t, h5 = rep(t,
    '    <div class="kpi"><b>{triplets + pairs + lit_edges:,}</b><span>evidence records</span></div>',
    '    <div class="kpi"><b>{triplets + pairs + lit_edges:,}</b><span {LBLA("evidence_records")}>evidence records</span></div>')
save('build_entity_pages.py', t)
print('H2:', h4, h5)

t = load('build_entity_pages.py')
t, h6 = rep(t,
    '    <div class="kpi"><b>{len(papers):,}</b><span>DOIs</span></div>',
    '    <div class="kpi"><b>{len(papers):,}</b><span {LBLA("dois")}>DOIs</span></div>')
save('build_entity_pages.py', t)
print('H3a:', h6)

t = load('build_entity_pages.py')
t, h7 = rep(t,
    '    <div class="kpi"><b>{len(fams):,}</b><span>virus families</span></div>',
    '    <div class="kpi"><b>{len(fams):,}</b><span {LBLA("virus_families")}>virus families</span></div>')
save('build_entity_pages.py', t)
print('H3b:', h7)

t = load('build_entity_pages.py')
t, h8 = rep(t,
    '    <div class="kpi"><b>{len(entity_vectors) if kind == "host" else len(entity_hosts):,}</b><span>{"vectors" if kind == "host" else "hosts"}</span></div>',
    '    <div class="kpi"><b>{len(entity_vectors) if kind == "host" else len(entity_hosts):,}</b><span {LBLA("vectors_kpi") if kind == "host" else LBLA("hosts_kpi")}>{"vectors" if kind == "host" else "hosts"}</span></div>')
save('build_entity_pages.py', t)
print('H3c:', h8)

t = load('build_entity_pages.py')
t, h9 = rep(t,
    '    <div class="legend" style="margin-top:6px"><a href="/relations/mode/">传播方式目录 · Transmission modes →</a></div>',
    '    <div class="legend" style="margin-top:6px"><a href="/relations/mode/">{LBLK("transmission_dir")}</a></div>')
t, h10 = rep(t,
    '  <section class="panel"><h2>Virus records ({len(cards):,})</h2>{table}</section>',
    '  <section class="panel"><h2 data-i18n="Virus records ({len(cards):,})|病毒记录（{len(cards):,}）">Virus records ({len(cards):,})</h2>{table}</section>')
save('build_entity_pages.py', t)
print('H4:', h9, h10)

t = load('build_entity_pages.py')
t, h11 = rep(t,
    '    <b>How to read.</b> Each row is one virus record linked to this {kind}. The three transmission columns are orthogonal: <b>persistence</b> (how long), <b>mechanism</b> (how the virus interacts with the vector) and <b>route</b> (how it moves between plants). A record can carry labels in more than one column; they are not synonyms. The hosts/vectors KPI counts partners on records that actually involve this entity. Evidence DOIs are de-duplicated. Use the <a href="{esc(explorer)}">Explorer</a> for live filtering, network/Sankey/matrix views and TSV export.',
    '    <span data-i18n-html="{how_attr}">{how_en}</span>')
save('build_entity_pages.py', t)
print('H5:', h11)

t = load('build_entity_pages.py')
# inject hero/how pair computation before the entity_body return f-string
t, i1 = rep(t,
    '    qname = quote(str(name or ""), safe="")',
    '    hero_en, hero_zh = LBL["hero_p_host"] if kind == "host" else LBL["hero_p_vector"]\n'
    '    how_en, how_zh = LBL["how_to_read_entity"]\n'
    '    how_en = how_en.format(kind=kind, kind_zh=label_zh, explorer=esc(explorer))\n'
    '    how_zh = how_zh.format(kind=kind, kind_zh=label_zh, explorer=esc(explorer))\n'
    '    hero_attr = _attr(hero_en, hero_zh)\n'
    '    how_attr = _attr(how_en, how_zh)\n'
    '    qname = quote(str(name or ""), safe="")')
save('build_entity_pages.py', t)
print('I:', i1)

t = load('build_entity_pages.py')
# directory page (build_directory): crumb acts, h2, th
t, j1 = rep(t,
    '    <a href="/relations/explorer/?anchor={kind}">四维 Explorer（按 {kind}）→</a>',
    '    <a href="/relations/explorer/?anchor={kind}">{LBLK("explorer_by_kind")}</a>')
t, j2 = rep(t,
    '    <a href="/relations/mode/">传播方式目录 →</a>',
    '    <a href="/relations/mode/">{LBLK("transmission_dir")}</a>')
t, j3 = rep(t,
    '    <a href="/relations/#vector">关系主表 →</a>',
    '    <a href="/relations/#vector">{LBLK("relations_table")}</a>')
t, j4 = rep(t,
    '    <a href="/relations/hosts/">宿主树 →</a>',
    '    <a href="/relations/hosts/">{LBLK("host_tree")}</a>')
t, j5 = rep(t,
    '    <a href="/network/#tvh">三元组网络 →</a>',
    '    <a href="/network/#tvh">{LBLK("triplet_network")}</a>')
save('build_entity_pages.py', t)
print('J:', j1, j2, j3, j4, j5)

t = load('build_entity_pages.py')
t, k1 = rep(t,
    '  <section class="panel"><h2>{len(entities):,} {label}</h2>',
    '  <section class="panel"><h2 data-i18n="{len(entities):,} {label}|{len(entities):,} 个{label_zh_dir}">{len(entities):,} {label}</h2>')
save('build_entity_pages.py', t)
print('K:', k1)

t = load('build_entity_pages.py')
t, k2 = rep(t, 'def build_directory(kind, entities, label):',
    'def build_directory(kind, entities, label, label_zh):')
t, k3 = rep(t, '    build_directory("host", [(e["name"], e["n"]) for e in host_agg], "Host 宿主")',
    '    build_directory("host", [(e["name"], e["n"]) for e in host_agg], "Host", "宿主")')
t, k4 = rep(t, '    build_directory("vector", [(e["name"], e["n"]) for e in vector_agg], "Vector 媒介")',
    '    build_directory("vector", [(e["name"], e["n"]) for e in vector_agg], "Vector", "媒介")')
t, k5 = rep(t,
    '  <span class="kind">{label}</span>',
    '  <span class="kind"><span data-i18n="{label}|{label_zh}">{label}</span></span>')
t, k6 = rep(t,
    '  <h1>{label} entity pages</h1>',
    '  <h1 data-i18n="{label} entity pages|{label_zh}实体页">{label} entity pages</h1>')
t, k7 = rep(t,
    "    <a href=\"/relations/explorer/?anchor={kind}\">{LBLK(\"explorer_by_kind\")}</a>\n    <a href=\"/relations/mode/\">{LBLK(\"transmission_dir\")}</a>",
    "    <a href=\"/relations/explorer/?anchor={kind}\">{LBLK(\"explorer_by_kind\")}</a>\n    <a href=\"/relations/mode/\">{LBLK(\"transmission_dir\")}</a>")
save('build_entity_pages.py', t)
print('K2:', k2, k3, k4, k5, k6, k7)

t = load('build_entity_pages.py')
t, l1 = rep(t,
    "  <p>Entity pages for the {kind} layer, with virus evidence records, partner axes and separated persistence / mechanism / route labels. Type-level vector labels (aphid, whitefly, …) and hosts absent from the host tree remain Explorer-only; this directory does not claim to cover every free-text label.</p>",
    "  <p data-i18n-html=\"{dir_attr}\">{dir_en}</p>")
save('build_entity_pages.py', t)
print('L:', l1)

t = load('build_entity_pages.py')

t = load('build_entity_pages.py')
t, m1 = rep(t,
    "  <div class=\"table-wrap\"><table><thead><tr><th>Name</th><th>Virus cards</th></tr></thead>",
    "  <div class=\"table-wrap\"><table><thead><tr><th ' + LBLA(\"dir_name_col\") + '>Name</th><th ' + LBLA(\"dir_virus_cards\") + '>Virus cards</th></tr></thead>")
save('build_entity_pages.py', t)

t = load('build_entity_pages.py')
# directory hero pair computation: inject before body f-string in build_directory
t, n1 = rep(t,
    'def build_directory(kind, entities, label, label_zh):',
    'def build_directory(kind, entities, label, label_zh):\n'
    '    dir_en, dir_zh = LBL["dir_p_host"] if kind == "host" else LBL["dir_p_vector"]\n'
    '    dir_attr = _attr(dir_en, dir_zh)')
save('build_entity_pages.py', t)
print('N:', n1)

t = load('build_entity_pages.py')
# page_shell: html lang + i18n.js include
t, o1 = rep(t, '<html lang="zh">', '<html lang="en">')
t, o2 = rep(t,
    '<script src="/lib/site-nav.js?v=10"></script>',
    '<script src="/lib/site-nav.js?v=10"></script>\n<script src="/i18n.js?v=6"></script>')
save('build_entity_pages.py', t)
print('O:', o1, o2)

u = load('build_mode_pages.py')
u, p1 = rep(u,
    'LAYER_LABEL = {"persistence": "持久性 Persistence", "mechanism": "机制 Mechanism", "route": "途径 Route"}',
    'LAYER_LABEL = {"persistence": "Persistence", "mechanism": "Mechanism", "route": "Route"}\n'
    'LAYER_ZH = {"persistence": "持久性", "mechanism": "机制", "route": "途径"}\n'
    'LAYER_ATTR = {"persistence": \'data-i18n="Persistence|持久性"\', "mechanism": \'data-i18n="Mechanism|机制"\', "route": \'data-i18n="Route|途径"\'}')
u, p2 = rep(u,
    '''def why_note(n_rows, desc: str) -> str:
    return (
        f'<div class="why">未记录 · 这 {fmt(n_rows)} 条断言均未携带{esc(desc)}；'
        "空白表示「文献未记录」，不是「不存在」。</div>"
    )''',
    '''def why_note(n_rows, desc_en, desc_zh) -> str:
    en = ("Not recorded · None of these " + fmt(n_rows) + " assertions carries " + desc_en
          + '; blank means "not recorded in the literature", not "absent".')
    zh = ("未记录 · 这 " + fmt(n_rows) + " 条断言均未携带" + desc_zh
          + "；空白表示「文献未记录」，不是「不存在」。")
    return '<div class="why" ' + _attr(en, zh) + '>' + esc(en) + '</div>' ''')
save('build_mode_pages.py', u)
print('P:', p1, p2)

u = load('build_mode_pages.py')
u, q1 = rep(u,
    'from urllib.parse import quote',
    'from urllib.parse import quote\n\nsys.path.insert(0, str(Path(__file__).resolve().parent))\nfrom rel_i18n import LBL, LBLA, LBLK, LBLAH, _attr')
u, q2 = rep(u,
    '        vec_box += why_note(len(rows), "媒介信息（含 Aphid/Mite 类媒介群组粗标签）")',
    '        vec_box += why_note(len(rows), "vector information (incl. Aphid/Mite coarse vector-group tags)", "媒介信息（含 Aphid/Mite 类媒介群组粗标签）")')
u, q3 = rep(u,
    '        host_box += why_note(len(rows), "宿主")',
    '        host_box += why_note(len(rows), "hosts", "宿主")')
save('build_mode_pages.py', u)
print('Q:', q1, q2, q3)

u = load('build_mode_pages.py')
u, r1 = rep(u,
    "                f'<div class=\"box\"><h3>{esc(LAYER_LABEL[lyr])}</h3>'",
    "                f'<div class=\"box\"><h3 {LAYER_ATTR[lyr]}>{esc(LAYER_LABEL[lyr])}</h3>'")
u, r2 = rep(u,
    "                f'<div class=\"box\"><h3>{esc(LAYER_LABEL[lyr])}</h3><span class=\"muted\">—</span>'",
    "                f'<div class=\"box\"><h3 {LAYER_ATTR[lyr]}>{esc(LAYER_LABEL[lyr])}</h3><span class=\"muted\">—</span>'")
u, r3 = rep(u,
    '                + why_note(len(rows), LAYER_LABEL[lyr]) + "</div>"',
    '                + why_note(len(rows), LAYER_LABEL[lyr], LAYER_ZH[lyr]) + "</div>"')
u, r4 = rep(u,
    '  <span class="kind">{LAYER_ICON.get(layer, "↗")} {esc(LAYER_LABEL[layer])}</span>',
    '  <span class="kind">{LAYER_ICON.get(layer, "↗")} <span {LAYER_ATTR[layer]}>{esc(LAYER_LABEL[layer])}</span></span>')
save('build_mode_pages.py', u)
print('R:', r1, r2, r3, r4)

u = load('build_mode_pages.py')
u, s1 = rep(u,
    '  <p>{esc(definition.get("en") or "Normalised label from the relations layer.")}</p>',
    '  <p data-i18n-html="{def_attr}">{esc(def_en)}</p>')
u, s2 = rep(u,
    '''    <div class="def" style="margin-top:10px">
      <b>{esc(label)}</b>
      <div>{esc(definition.get("en") or "")}</div>
      <div class="zh">{esc(definition.get("zh") or "")}</div>
      <div class="meta">Layer: {esc(LAYER_SHORT.get(layer, layer))} · {fmt(len(rows))} evidence records · {fmt(len(dois))} DOIs</div>
    </div>''',
    '''    <div class="def" style="margin-top:10px">
      <b>{esc(label)}</b>
      <div data-i18n-html="{def_attr}">{esc(def_en)}</div>
      <div class="meta" data-i18n="{meta_en}|{meta_zh}">{meta_en}</div>
    </div>''')
u, s3 = rep(u,
    '      <a href="{esc(explorer)}">在 Explorer 中打开（表格）→</a>',
    '      <a href="{esc(explorer)}">{LBLK("in_explorer")}</a>')
u, s4 = rep(u,
    '      <a href="/relations/explorer/?anchor=transmission&amp;layer={layer}&amp;view=network&amp;mode={qlabel}">网络 Network →</a>',
    '      <a href="/relations/explorer/?anchor=transmission&amp;layer={layer}&amp;view=network&amp;mode={qlabel}">{LBLK("explorer_net")}</a>')
u, s5 = rep(u,
    '      <a href="/relations/explorer/?anchor=transmission&amp;layer={layer}&amp;view=sankey&amp;mode={qlabel}">桑基 Sankey →</a>',
    '      <a href="/relations/explorer/?anchor=transmission&amp;layer={layer}&amp;view=sankey&amp;mode={qlabel}">{LBLK("explorer_sankey")}</a>')
u, s6 = rep(u,
    '      <a href="{esc(card)}">卡片表 Card table →</a>',
    '      <a href="{esc(card)}">{LBLK("card_table")}</a>')
u, s7 = rep(u,
    '      <a href="/relations/mode/">← 全部传播方式 All modes</a>',
    '      <a href="/relations/mode/">{LBLK("back_all_modes")}</a>')
save('build_mode_pages.py', u)
print('S:', s1, s2, s3, s4, s5, s6, s7)

u = load('build_mode_pages.py')
u, w1 = rep(u,
    '    <h2>与之相关的实体 · partners</h2>',
    '    <h2 data-i18n="Partners|相关实体">Partners</h2>')
u, w2 = rep(u,
    '      <div class="box"><h3>Viruses 病毒</h3>{virus_tags(viruses, 10)}</div>',
    '      <div class="box"><h3 {LBLA("viruses_box")}>Viruses</h3>{virus_tags(viruses, 10)}</div>')
u, w3 = rep(u,
    '      <div class="box"><h3>Vectors 媒介</h3>{vec_box}</div>',
    '      <div class="box"><h3 {LBLA("vectors_box")}>Vectors</h3>{vec_box}</div>')
u, w4 = rep(u,
    '      <div class="box"><h3>Hosts 宿主</h3>{host_box}</div>',
    '      <div class="box"><h3 {LBLA("hosts_box")}>Hosts</h3>{host_box}</div>')
u, w5 = rep(u,
    '    <h2>共现标签 · co-occurring modes</h2>',
    '    <h2 data-i18n="Co-occurring modes|共现标签">Co-occurring modes</h2>')
u, w6 = rep(u,
    '    <p class="legend" style="margin-top:8px">共现来自同一行断言，不是因果推断。持久性、机制、途径是三层正交标签；本页只把当前标签作为入口。</p>',
    '    <p class="legend" style="margin-top:8px" data-i18n-html="{co_attr}">{co_en}</p>')
save('build_mode_pages.py', u)
print('W:', w1, w2, w3, w4, w5, w6)

u = load('build_mode_pages.py')
u, x1 = rep(u,
    '    <h2>证据 · evidence ({fmt(len(rows))} records, first {min(120, len(rows))} shown)</h2>',
    '    <h2 data-i18n="evidence ({fmt(len(rows))} records, first {min(120, len(rows))} shown)|证据（{fmt(len(rows))} 条，显示前 {min(120, len(rows))} 条）">evidence ({fmt(len(rows))} records, first {min(120, len(rows))} shown)</h2>')
u, x2 = rep(u,
    '      <thead><tr><th>Virus 病毒</th><th>Vector 媒介</th><th>Host 宿主</th><th>Persistence</th><th>Mechanism</th><th>Route</th><th>DOI</th></tr></thead>',
    '      <thead><tr><th {LBLA("virus")}>Virus</th><th {LBLA("vector_col")}>Vector</th><th {LBLA("host_col")}>Host</th><th {LBLA("persistence")}>Persistence</th><th {LBLA("mechanism")}>Mechanism</th><th {LBLA("route")}>Route</th><th>DOI</th></tr></thead>')
u, x3 = rep(u,
    "'<tr><td colspan=\"7\" class=\"muted\">No evidence rows.</td></tr>'}",
    "'<tr><td colspan=\"7\" class=\"muted\" ' + LBLA(\"no_evidence_rows\") + '>No evidence rows.</td></tr>'}")
save('build_mode_pages.py', u)
print('X:', x1, x2, x3)

u = load('build_mode_pages.py')
u, y1 = rep(u,
    '    <p class="legend" style="margin-top:8px">完整证据表与 TSV 导出在 <a href="{esc(explorer)}">Explorer</a>；这里的 120 条只是静态页摘要。「—」表示该条断言未记录该字段（空白 ≠ 为零）；途径类断言多来自文献描述层，常只记到病毒 + 途径 ± 媒介群组（如 Aphid），宿主/持久性/机制可能整列留空。</p>',
    '    <p class="legend" style="margin-top:8px" data-i18n-html="{ev_attr}">{ev_en}</p>')
u, y2 = rep(u,
    '    <b>How to read.</b> This page is one canonical label in the <b>{esc(LAYER_SHORT.get(layer, layer))}</b> layer.',
    '    <span data-i18n-html="{howm_attr}">{howm_en}</span>')
save('build_mode_pages.py', u)
print('Y:', y1, y2)

u = load('build_mode_pages.py')
u, y3 = rep(u,
    '    A single virus–vector record can carry a persistence, a mechanism and a route label at the same time;',
    '')
u, y4 = rep(u,
    '    the three layers are not synonyms and this page does not merge them.',
    '')
u, y5 = rep(u,
    '    Within the mechanism layer, <b>Circulative</b> is a parent of <b>Propagative</b> /',
    '')
u, y6 = rep(u,
    '    <b>Non-propagative</b>; mechanism label counts are therefore not additive.',
    '')
u, y7 = rep(u,
    '    A triplet means the virus was recorded in that vector and host, not that the vector feeds on the host.',
    '')
u, y8 = rep(u,
    '    Counts are evidence records; DOI counts are de-duplicated. Snapshot: {esc(meta.get("generated") or "—")} · {esc(meta.get("data_version") or "—")}.',
    '')
save('build_mode_pages.py', u)
print('Y2:', y3, y4, y5, y6, y7, y8)

u = load('build_mode_pages.py')
u = load('build_mode_pages.py')
u, z1 = rep(u,
    '    vec_box = tags(vectors, "vec", 10, slugs.get("vector"), "vector")',
    '    def_en = definition.get("en") or "Normalised label from the relations layer."\n'
    '    def_zh = definition.get("zh") or ""\n'
    '    def_attr = _attr(def_en, def_zh)\n'
    '    meta_en = f"Layer: {LAYER_SHORT.get(layer, layer)} · {fmt(len(rows))} evidence records · {fmt(len(dois))} DOIs"\n'
    '    meta_zh = f"层：{LAYER_ZH[layer]} · {fmt(len(rows))} 条证据记录 · {fmt(len(dois))} 个 DOI"\n'
    '    co_en, co_zh = LBL["co_note"]\n'
    '    co_attr = _attr(co_en, co_zh)\n'
    '    ev_en = LBL["ev_note"][0].format(explorer=esc(explorer))\n'
    '    ev_zh = LBL["ev_note"][1].format(explorer=esc(explorer))\n'
    '    ev_attr = _attr(ev_en, ev_zh)\n'
    '    vec_box = tags(vectors, "vec", 10, slugs.get("vector"), "vector")')

u = load('build_mode_pages.py')
u, z2 = rep(u,
    '    ev_rows = []',
    '    howm_en = LBL["how_to_read_mode"][0].format(layer=LAYER_SHORT.get(layer, layer), layer_zh=LAYER_ZH[layer], gen=esc(meta.get("generated") or "—"), dv=esc(meta.get("data_version") or "—"))\n'
    '    howm_zh = LBL["how_to_read_mode"][1].format(layer=LAYER_SHORT.get(layer, layer), layer_zh=LAYER_ZH[layer], gen=esc(meta.get("generated") or "—"), dv=esc(meta.get("data_version") or "—"))\n'
    '    howm_attr = _attr(howm_en, howm_zh)\n'
    '    ev_rows = []')
save('build_mode_pages.py', u)
print('Z:', z1, z2)

u = load('build_mode_pages.py')
u, aa1 = rep(u,
    '  <span class="kind">↗ 传播方式 Transmission modes</span>',
    '  <span class="kind">↗ <span data-i18n="Transmission modes|传播方式">Transmission modes</span></span>')
u, aa2 = rep(u,
    '  <h1>传播方式目录 · Transmission modes</h1>',
    '  <h1 data-i18n="Transmission modes|传播方式目录">Transmission modes</h1>')
u, aa3 = rep(u,
    '  <p>Canonical persistence / mechanism / route labels used by the relations layer. The three layers are orthogonal and are never collapsed into one “transmission” field: persistence says how long, mechanism says how the virus interacts with the vector, route says how it moves between plants.</p>',
    '  <p data-i18n-html="{dir_mode_attr}">{dir_mode_en}</p>')
u, aa4 = rep(u,
    '    <thead><tr><th>Mode 传播方式</th><th>Records</th><th>Viruses</th><th>Vectors</th><th>Hosts</th></tr></thead>',
    '    <thead><tr><th {LBLA("mode_th")}>Mode</th><th {LBLA("records")}>Records</th><th {LBLA("viruses_box")}>Viruses</th><th {LBLA("vectors_box")}>Vectors</th><th {LBLA("hosts_box")}>Hosts</th></tr></thead>')
u, aa5 = rep(u,
    "'<tr><td colspan=\"5\" class=\"muted\">No labels.</td></tr>'}",
    "'<tr><td colspan=\"5\" class=\"muted\" {LBLA(\"no_labels\")}>No labels.</td></tr>'}")
save('build_mode_pages.py', u)
print('AA:', aa1, aa2, aa3, aa4, aa5)

u = load('build_mode_pages.py')
u, ab1 = rep(u,
    '    <b>本页已并入四维证据检索。</b> 三层的定义、计数与筛选现在都在',
    '    <span data-i18n-html="{merged_attr}">{merged_en}</span>')
u, ab2 = rep(u,
    '    <a href="/relations/#explorer">四维证据检索（按传播方式）→</a>',
    '    <a href="/relations/#explorer">{LBLK("explorer_by_mode")}</a>')
u, ab3 = rep(u,
    '    <a href="/relations/#vector">关系主表 →</a>',
    '    <a href="/relations/#vector">{LBLK("relations_table")}</a>')
u, ab4 = rep(u,
    '    <a href="/relations/#tvh">三元组网络 →</a>',
    '    <a href="/relations/#tvh">{LBLK("triplet_network")}</a>')
u, ab5 = rep(u,
    '  <p class="legend" style="margin:10px 0 0">点击任一标签进入该传播方式的实体页：定义、病毒/媒介/宿主分布、共现标签与证据 DOI。</p></section>',
    '  <p class="legend" style="margin:10px 0 0" data-i18n-html="{click_attr}">{click_en}</p></section>')
u, ab6 = rep(u,
    '    <b>Normalisation note.</b> Labels come from <code>query_api.classification_labels</code>, which maps raw source strings',
    '    <span data-i18n-html="{norm_attr}">{norm_en}</span>')
save('build_mode_pages.py', u)
print('AB:', ab1, ab2, ab3, ab4, ab5, ab6)

u = load('build_mode_pages.py')
u, ac1 = rep(u,
    '    <a href="/relations/#explorer">Explorer 的「三层传播方式」区块</a>；本页保留为 15 个词条的索引，',
    '')
u, ac2 = rep(u,
    '    每个词条仍可点进实体页看定义、病毒/媒介/宿主分布与证据 DOI。',
    '')
u, ac3 = rep(u,
    '    (“Circulative, Persistent-Propagative Transmission”, “not seed borne; sap transmissible”…) to this fixed vocabulary.',
    '')
u, ac4 = rep(u,
    '    A record can carry several labels; a row with two mechanisms appears under both mechanism pages.',
    '')
u, ac5 = rep(u,
    'def directory_body(entries, meta):',
    'def directory_body(entries, meta):\n'
    '    dir_mode_en, dir_mode_zh = LBL["dir_p_mode"]\n'
    '    dir_mode_attr = _attr(dir_mode_en, dir_mode_zh)\n'
    '    merged_en, merged_zh = LBL["merged_into_explorer"]\n'
    '    merged_attr = _attr(merged_en, merged_zh)\n'
    '    click_en, click_zh = LBL["click_mode_entry"]\n'
    '    click_attr = _attr(click_en, click_zh)\n'
    '    norm_en, norm_zh = LBL["normalisation_note"]\n'
    '    norm_attr = _attr(norm_en, norm_zh)')
save('build_mode_pages.py', u)
print('AC:', ac1, ac2, ac3, ac4, ac5)

u = load('build_mode_pages.py')
u, ad1 = rep(u, '<html lang="zh">', '<html lang="en">')
u, ad2 = rep(u,
    '<script src="/lib/site-nav.js?v=10"></script>',
    '<script src="/lib/site-nav.js?v=10"></script>\n<script src="/i18n.js?v=6"></script>')
save('build_mode_pages.py', u)
print('AD:', ad1, ad2)
