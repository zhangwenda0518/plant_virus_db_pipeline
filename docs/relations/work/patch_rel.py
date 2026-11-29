# -*- coding: utf-8 -*-

# -*- coding: utf-8 -*-

"""One-shot patcher for build_entity_pages.py / build_mode_pages.py."""

import io, sys

sys.stdout.reconfigure(encoding='utf-8')



def load(name):

    return open(name, encoding='utf-8').read()



def save(name, t):

    open(name, 'w', encoding='utf-8', newline='\n').write(t)



def rep(t, old, new, n=1):

    if t.count(old) != n:

        print('MISS:', old[:60].replace('\n', ' '), '-> found', t.count(old))

        return t, False

    return t.replace(old, new), True



t = load('build_entity_pages.py')

t, ok = rep(t,

'''    label = "Host 宿主" if kind == "host" else "Vector 媒介"

''',

'''    label = "Host" if kind == "host" else "Vector"

    label_zh = "宿主" if kind == "host" else "媒介"

''')

t, ok2 = rep(t,

'''from urllib.parse import quote

''',

'''from urllib.parse import quote



sys.path.insert(0, str(Path(__file__).resolve().parent))

from rel_i18n import LBL, LBLA, LBLK, _attr

''')

save('build_entity_pages.py', t)

print('entity pass 1 done', ok, ok2)



t = load('build_entity_pages.py')

t, a = rep(t,

'''        acts = (f'<a href="{esc(explorer)}">四维 Explorer（表格）→</a>'

                f'<a href="{esc(explorer_net)}">网络 Network →</a>'

                f'<a href="{esc(explorer_sankey)}">桑基 Sankey →</a>'

                f'<a href="/relations/hosts/?q={qname}">宿主树 →</a>'

                f'<a href="/photos/?host={qname}">症状照片 →</a>')''',

'''        acts = (f'<a href="{esc(explorer)}">{LBLK("explorer_table")}</a>'

                f'<a href="{esc(explorer_net)}">{LBLK("explorer_net")}</a>'

                f'<a href="{esc(explorer_sankey)}">{LBLK("explorer_sankey")}</a>'

                f'<a href="/relations/hosts/?q={qname}">{LBLK("host_tree")}</a>'

                f'<a href="/photos/?host={qname}">{LBLK("symptom_photos")}</a>')''')

t, b = rep(t,

'''        acts = (f'<a href="{esc(explorer)}">四维 Explorer（表格）→</a>'

                f'<a href="{esc(explorer_net)}">网络 Network →</a>'

                f'<a href="{esc(explorer_sankey)}">桑基 Sankey →</a>'

                f'<a href="/network/?vector={qname}#tvh">三元组网络 →</a>'

                )''',

'''        acts = (f'<a href="{esc(explorer)}">{LBLK("explorer_table")}</a>'

                f'<a href="{esc(explorer_net)}">{LBLK("explorer_net")}</a>'

                f'<a href="{esc(explorer_sankey)}">{LBLK("explorer_sankey")}</a>'

                f'<a href="/network/?vector={qname}#tvh">{LBLK("triplet_network")}</a>'

                )''')

save('build_entity_pages.py', t)

print('entity pass 2', a, b)



t = load('build_entity_pages.py')

t, c = rep(t,

'''        top_line = f'<b>主要媒介 Vectors:</b> {tags([k for k, _ in top(entity_vectors, 8)], "vec", 8)}'

''',

'''        top_line = f'<b>{LBLK("main_vectors")}</b> {tags([k for k, _ in top(entity_vectors, 8)], "vec", 8)}'

''')

t, d = rep(t,

'''        top_line = f'<b>主要宿主 Hosts:</b> {tags([k for k, _ in top(entity_hosts, 8)], "host", 8)}'

''',

'''        top_line = f'<b>{LBLK("main_hosts")}</b> {tags([k for k, _ in top(entity_hosts, 8)], "host", 8)}'

''')

save('build_entity_pages.py', t)

print('entity pass 3', c, d)



t = load('build_entity_pages.py')

t, e = rep(t,

'''    mode_lines = (

        f'<div class="legend" style="margin-top:6px"><b>持久性 Persistence:</b> '

        f'{tags([f"{k} ({v})" for k, v in top(p_tx, 6)], "p", 6)}</div>'

        f'<div class="legend" style="margin-top:4px"><b>机制 Mechanism:</b> '

        f'{tags([f"{k} ({v})" for k, v in top(m_tx, 6)], "m", 6)}</div>'

        f'<div class="legend" style="margin-top:4px"><b>途径 Route:</b> '

        f'{tags([f"{k} ({v})" for k, v in top(r_tx, 6)], "r", 6)}</div>'

    )

''',

'''    mode_lines = (

        f'<div class="legend" style="margin-top:6px"><b>{LBLK("persistence")}</b> '

        f'{tags([f"{k} ({v})" for k, v in top(p_tx, 6)], "p", 6)}</div>'

        f'<div class="legend" style="margin-top:4px"><b>{LBLK("mechanism")}</b> '

        f'{tags([f"{k} ({v})" for k, v in top(m_tx, 6)], "m", 6)}</div>'

        f'<div class="legend" style="margin-top:4px"><b>{LBLK("route")}</b> '

        f'{tags([f"{k} ({v})" for k, v in top(r_tx, 6)], "r", 6)}</div>'

    )

''')

save('build_entity_pages.py', t)



t = load('build_entity_pages.py')

t, f = rep(t,

'''        '<th>Virus 病毒</th><th>Family 科</th><th>Vectors 媒介</th><th>Hosts 宿主</th>'

        '<th>持久性 Persistence</th><th>机制 Mechanism</th><th>途径 Route</th>'

        '<th>Evidence 证据</th>'

        '</tr></thead><tbody>' + ("".join(rows) or '<tr><td colspan="8" class="muted">No virus cards.</td></tr>') +

''',

'''        '<th ' + LBLA("virus") + '>Virus</th>'

        '<th ' + LBLA("family") + '>Family</th>'

        '<th ' + LBLA("vectors_col") + '>Vectors</th>'

        '<th ' + LBLA("hosts_col") + '>Hosts</th>'

        '<th ' + LBLA("persistence") + '>Persistence</th>'

        '<th ' + LBLA("mechanism") + '>Mechanism</th>'

        '<th ' + LBLA("route") + '>Route</th>'

        '<th ' + LBLA("evidence_col") + '>Evidence</th>'

        '</tr></thead><tbody>' + ("".join(rows) or '<tr><td colspan="8" class="muted"' + " " + LBLA("no_virus_cards") + '>No virus cards.</td></tr>') +

''')

t, g = rep(t,

'''            '<section class="panel"><h2>Additional literature evidence (' + f"{len(edges):,}" + ')</h2>'

            '<div class="table-wrap"><table><thead><tr><th>Virus 病毒</th><th>Vector 媒介</th><th>DOI</th><th>Evidence sentence</th></tr></thead>'

''',

'''            '<section class="panel"><h2 data-i18n="Additional literature evidence (' + f"{len(edges):,}" + ')|其他文献证据（' + f"{len(edges):,}" + '）">Additional literature evidence (' + f"{len(edges):,}" + ')</h2>'

            '<div class="table-wrap"><table><thead><tr>'

            '<th ' + LBLA("virus") + '>Virus</th>'

            '<th ' + LBLA("vector_col") + '>Vector</th>'

            '<th>DOI</th>'

            '<th ' + LBLA("evidence_sentence") + '>Evidence sentence</th>'

            '</tr></thead>'

''')

save('build_entity_pages.py', t)

print('entity pass 4', f, g)



t = load('build_entity_pages.py')

t, h = rep(t,

'''            '<p class="legend" style="margin-top:6px">These records are included in the evidence-record and DOI KPIs above; they are shown separately because they are pair-level claims without a host.</p>'

''',
'''            '<p class="legend" style="margin-top:6px" ' + LBLAH("audit_p") + '>' + LBL["audit_p"][0] + "</p>"'''

)

save('build_entity_pages.py', t)

print('entity pass 5', h)
