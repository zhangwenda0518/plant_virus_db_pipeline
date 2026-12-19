# -*- coding: utf-8 -*-
"""Generate the transmission-mode hub pages for the Relations Explorer.

One page per canonical persistence / mechanism / route label, plus a directory.
The pages are projections of src/web/site/relations/data/relations_assertions.json, the
same table the explorer uses, so their counts and evidence match the interactive
view.  Transmission is kept as three separate layers; a mode page never merges
persistence, mechanism and route into one undifferentiated "transmission" list.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import html
import json
import sys
import re
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rel_i18n import LBL, LBLA, LBLK, LBLAH, ATTRV, _attr

ROOT = Path(__file__).resolve().parents[3].parent.parent
OUT = ROOT / "src/web/site" / "relations" / "mode"
DATA = ROOT / "src/web/site" / "relations" / "data" / "relations_assertions.json"
ENTITY_INDEX = ROOT / "src/web/site" / "relations" / "entity_index.json"
SITE = "http://39.106.101.94"

LAYER_LABEL = {"persistence": "Persistence", "mechanism": "Mechanism", "route": "Route"}
LAYER_ZH = {"persistence": "持久性", "mechanism": "机制", "route": "途径"}
LAYER_ATTR = {"persistence": 'data-i18n="Persistence|持久性"', "mechanism": 'data-i18n="Mechanism|机制"', "route": 'data-i18n="Route|途径"'}
LAYER_SHORT = {"persistence": "Persistence", "mechanism": "Mechanism", "route": "Route"}
LAYER_ICON = {"persistence": "◐", "mechanism": "⚙", "route": "↗"}


def esc(value) -> str:
    return html.escape(str(value or ""), quote=True)


def slugify(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:80] or "mode"


def fmt(n) -> str:
    return f"{int(n or 0):,}"


def top(counter: Counter, n=8):
    return counter.most_common(n)


def why_note(n_rows, desc_en, desc_zh) -> str:
    en = ("Not recorded · None of these " + fmt(n_rows) + " assertions carries " + desc_en
          + '; blank means "not recorded in the literature", not "absent".')
    zh = ("未记录 · 这 " + fmt(n_rows) + " 条断言均未携带" + desc_zh
          + "；空白表示「文献未记录」，不是「不存在」。")
    return '<div class="why" ' + _attr(en, zh) + '>' + esc(en) + '</div>' 


def tags(counter: Counter, cls: str, n=8, slug_map=None, kind=""):
    out = []
    for name, count in top(counter, n):
        label = esc(name)
        href = ""
        if slug_map is not None and name in slug_map:
            href = f"/relations/{kind}/{slug_map[name]}/"
        if href:
            label = f'<a href="{esc(href)}">{label}</a>'
        out.append(f'<span class="tag {cls}">{label} <b>{fmt(count)}</b></span>')
    if len(counter) > n:
        out.append(f'<span class="tag">+{len(counter) - n}</span>')
    return "".join(out) or '<span class="muted">—</span>'


def virus_tags(counter: Counter, n=10):
    out = []
    for name, count in top(counter, n):
        out.append(
            f'<a class="tag" href="/virus/{quote(str(name), safe="")}">{esc(name)} <b>{fmt(count)}</b></a>'
        )
    if len(counter) > n:
        out.append(f'<span class="tag">+{len(counter) - n}</span>')
    return "".join(out) or '<span class="muted">—</span>'


def page_shell(title, description, canonical, body, extra_head=""):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="robots" content="index,follow">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:site_name" content="Plant Virus Database Platform">
<meta property="og:type" content="article">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(canonical)}">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
{extra_head}
<style>
*{{box-sizing:border-box}}
body{{margin:0;background:#f4f6f8;color:#2c3e50;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.6}}
a{{color:#1f6fa9;text-decoration:none}}a:hover{{text-decoration:underline}}
.hero{{background:linear-gradient(135deg,#134e6f,#1a5276 55%,#2c6e49);color:#fff;padding:28px 24px 24px}}
.hero-in{{max-width:1560px;margin:0 auto}}
.crumb{{font-size:12px;opacity:.85;margin-bottom:6px}}
.crumb a{{color:#d6ecfa}}
.hero h1{{margin:0 0 4px;font-size:30px;word-break:break-word}}
.hero .kind{{display:inline-block;font-size:11px;font-weight:700;letter-spacing:.4px;text-transform:uppercase;background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.25);border-radius:12px;padding:2px 10px;margin-bottom:10px}}
.hero p{{margin:0;font-size:14px;opacity:.94;max-width:1400px}}
.wrap{{max-width:1560px;margin:0 auto;padding:18px 18px 38px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:9px;margin-bottom:14px}}
.kpi{{background:#fff;border:1px solid #e3e8ee;border-radius:9px;padding:10px;text-align:center}}
.kpi b{{display:block;font-size:22px;color:#1a5276;font-variant-numeric:tabular-nums}}
.kpi span{{display:block;font-size:11.5px;color:#5d6b7a;margin-top:1px}}
.panel{{background:#fff;border:1px solid #e3e8ee;border-radius:12px;padding:14px 16px;margin-bottom:14px;box-shadow:0 1px 3px rgba(20,60,90,.04)}}
.panel h2{{margin:0 0 10px;font-size:15px;color:#1a5276}}
.panel h3{{margin:12px 0 6px;font-size:12px;color:#5d6b7a;text-transform:uppercase;letter-spacing:.3px}}
.acts{{display:flex;gap:8px;flex-wrap:wrap}}
.acts a{{border:1px solid #cfdae4;border-radius:8px;padding:6px 11px;font-size:12px;background:#fff;color:#2c3e50}}
.acts a:hover{{border-color:#2e86c1;color:#1a5276;text-decoration:none}}
.def{{background:#f8fbfd;border:1px solid #e3e8ee;border-radius:10px;padding:12px 14px;font-size:13px;color:#2c3e50}}
.def .zh{{color:#5d6b7a;font-size:12.5px;margin-top:4px}}
.def .meta{{font-size:11px;color:#8a99a8;margin-top:8px}}
.grid3{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}}
.grid3 .box{{border:1px solid #edf2f6;border-radius:10px;padding:10px 12px;background:#fcfdff}}
.grid3 .box h3{{margin:0 0 7px}}
.tag{{display:inline-block;background:#eef5fa;color:#1a5276;border-radius:10px;padding:2px 9px;font-size:11.5px;margin:2px 3px 2px 0;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:top}}
.tag b{{font-weight:700}}
.tag.host{{background:#e8f5e9;color:#2e7d32}}
.tag.vec{{background:#fce4ec;color:#c62828}}
.tag.p{{background:#e8f1fb;color:#1565c0}}
.tag.m{{background:#f2e9fa;color:#6a1b9a}}
.tag.r{{background:#e8f5e9;color:#2e7d32}}
.tag.src{{background:#f1f4f7;color:#5d6b7a;font-size:9.5px}}
.tag.other{{background:#fff7e6;color:#8a5a00}}
.muted{{color:#8a99a8;font-size:12px}}
.why{{margin-top:6px;font-size:11.5px;color:#8a99a8;line-height:1.55}}
.table-wrap{{overflow-x:auto;border:1px solid #e3e8ee;border-radius:10px;background:#fff}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
thead th{{position:sticky;top:0;background:#f7fafc;color:#5d6b7a;font-size:11.5px;letter-spacing:.3px;text-align:left;padding:8px 9px;border-bottom:1px solid #e3e8ee;white-space:nowrap}}
tbody td{{padding:6px 9px;border-bottom:1px solid #f1f5f8;vertical-align:top}}
tbody tr:hover{{background:#eef5fa}}
td.num{{text-align:right;font-variant-numeric:tabular-nums;color:#1e6b45;font-weight:700;white-space:nowrap}}
.doi{{font-size:10.5px;word-break:break-all}}
.quote{{color:#8a99a8;font-size:10.5px;max-width:420px}}
.legend{{font-size:11.5px;color:#5d6b7a;line-height:1.8}}
footer{{max-width:1560px;margin:0 auto;padding:0 18px 30px;font-size:11.5px;color:#8a99a8;text-align:center}}
@media(max-width:760px){{.grid3{{grid-template-columns:1fr}}.hero{{padding:18px 14px}}.wrap{{padding:12px}}.hero h1{{font-size:22px}}}}
</style>
</head>
<body>
<script src="/lib/site-nav.js?v=14"></script>
<script src="/i18n.js?v=9"></script>
{body}
<footer>Generated from the same assertion table as the Relations Explorer. Counts are evidence records, not GenBank accessions. · <a href="/relations/">Relations hub</a> · <a href="/relations/explorer/">Four-axis Explorer</a> · <a href="/help/#methods">Methods &amp; limits</a></footer>
</body>
</html>
"""


def load_data():
    payload = json.loads(DATA.read_text(encoding="utf-8"))
    slugs = {"host": {}, "vector": {}}
    if ENTITY_INDEX.exists():
        slugs.update(json.loads(ENTITY_INDEX.read_text(encoding="utf-8")))
    return payload, slugs


def rows_for(rows, label, layer):
    if layer == "persistence":
        return [r for r in rows if (r.get("persistence") or "") == label]
    key = "mechanisms" if layer == "mechanism" else "routes"
    return [r for r in rows if label in (r.get(key) or [])]


def summarize(rows):
    viruses = Counter(r.get("virus") for r in rows if r.get("virus"))
    # vector_label (Aphid/Mite/...) is the coarse vector-group tag carried by
    # literature-derived assertions; use it as fallback so vector-heavy route
    # pages (e.g. Vegetative propagation) don't render an empty partners box.
    vectors = Counter(
        (r.get("vector") or r.get("vector_label"))
        for r in rows
        if (r.get("vector") or r.get("vector_label"))
    )
    hosts = Counter(r.get("host") for r in rows if r.get("host"))
    dois = set()
    for r in rows:
        dois.update(r.get("dois") or [])
    return viruses, vectors, hosts, dois


def co_occurrence(rows, label, layers):
    out = {}
    for layer, labels in layers.items():
        counter = Counter()
        for r in rows:
            if layer == "persistence":
                vals = [r.get("persistence")] if r.get("persistence") else []
            elif layer == "mechanism":
                vals = r.get("mechanisms") or []
            else:
                vals = r.get("routes") or []
            for v in vals:
                if v and v != label:
                    counter[v] += 1
        out[layer] = counter
    return out


def mode_body(layer, label, rows, meta, slugs, all_rows):
    definition = (meta.get("definitions") or {}).get(label, {})
    viruses, vectors, hosts, dois = summarize(rows)
    co = co_occurrence(rows, label, meta.get("layers") or {})
    qlabel = quote(label, safe="")
    explorer = f"/relations/explorer/?anchor=transmission&layer={layer}&mode={qlabel}&view=table"
    card = f"/vector/?full=1&transmission={qlabel}"
    slug = slugify(label)

    # Evidence table: DOI-bearing rows first, then by virus name
    # without one.  Cap at 120 to keep the static page light; the explorer and
    # TSV export carry the full set.
    ordered = sorted(
        rows,
        key=lambda r: (
            0 if (r.get("dois") or []) else 1,
            (r.get("virus") or "").lower(),
        ),
    )
    howm_en = LBL["how_to_read_mode"][0].format(layer=LAYER_SHORT.get(layer, layer), layer_zh=LAYER_ZH[layer], gen=esc(meta.get("generated") or "—"), dv=esc(meta.get("data_version") or "—"))
    howm_zh = LBL["how_to_read_mode"][1].format(layer=LAYER_SHORT.get(layer, layer), layer_zh=LAYER_ZH[layer], gen=esc(meta.get("generated") or "—"), dv=esc(meta.get("data_version") or "—"))
    howm_attr = ATTRV(howm_en, howm_zh)
    ev_rows = []
    for r in ordered[:120]:
        dois_html = "<br>".join(
            f'<a class="doi" href="https://doi.org/{esc(d)}" target="_blank" rel="noopener">{esc(d)}</a>'
            for d in (r.get("dois") or [])[:2]
        ) or '<span class="muted">no DOI</span>'
        ev_rows.append(
            "<tr>"
            f'<td><a href="/virus/{quote(str(r.get("virus") or ""), safe="")}">{esc(r.get("virus"))}</a></td>'
            f'<td>{esc(r.get("vector") or r.get("vector_label") or "—")}</td>'
            f'<td>{esc(r.get("host") or "—")}</td>'
            f'<td>{tags(Counter({x: 1 for x in ([r.get("persistence")] if r.get("persistence") else [])}), "p", 2)}</td>'
            f'<td>{tags(Counter({x: 1 for x in (r.get("mechanisms") or [])}), "m", 3)}</td>'
            f'<td>{tags(Counter({x: 1 for x in (r.get("routes") or [])}), "r", 3)}</td>'
            f'<td>{dois_html}</td>'
            "</tr>"
        )

    def_en = definition.get("en") or "Normalised label from the relations layer."
    def_zh = definition.get("zh") or ""
    def_attr = ATTRV(def_en, def_zh)
    meta_en = f"Layer: {LAYER_SHORT.get(layer, layer)} · {fmt(len(rows))} evidence records · {fmt(len(dois))} DOIs"
    meta_zh = f"层：{LAYER_ZH[layer]} · {fmt(len(rows))} 条证据记录 · {fmt(len(dois))} 个 DOI"
    co_en, co_zh = LBL["co_note"]
    co_attr = ATTRV(co_en, co_zh)
    ev_en = LBL["ev_note"][0].format(explorer=esc(explorer), m=min(120, len(rows)))
    ev_zh = LBL["ev_note"][1].format(explorer=esc(explorer), m=min(120, len(rows)))
    ev_attr = ATTRV(ev_en, ev_zh)
    vec_box = tags(vectors, "vec", 10, slugs.get("vector"), "vector")
    if not vectors:
        vec_box += why_note(len(rows), "vector information (incl. Aphid/Mite coarse vector-group tags)", "媒介信息（含 Aphid/Mite 类媒介群组粗标签）")
    host_box = tags(hosts, "host", 10, slugs.get("host"), "host")
    if not hosts:
        host_box += why_note(len(rows), "hosts", "宿主")
    co_html = []
    for lyr in ("persistence", "mechanism", "route"):
        counter = co.get(lyr) or Counter()
        if counter:
            co_html.append(
                f'<div class="box"><h3 {LAYER_ATTR[lyr]}>{esc(LAYER_LABEL[lyr])}</h3>'
                + "".join(
                    f'<a class="tag other" href="/relations/mode/{slugify(name)}/">{esc(name)} {fmt(n)}</a>'
                    for name, n in top(counter, 8)
                )
                + "</div>"
            )
        else:
            co_html.append(
                f'<div class="box"><h3 {LAYER_ATTR[lyr]}>{esc(LAYER_LABEL[lyr])}</h3><span class="muted">—</span>'
                + why_note(len(rows), LAYER_LABEL[lyr], LAYER_ZH[lyr]) + "</div>"
            )

    body = f"""
<header class="hero"><div class="hero-in">
  <div class="crumb"><a href="/">Plant Virus DB</a> › <a href="/relations/">Relations</a> › <a href="/relations/mode/"><span data-i18n="Modes|传播方式">Modes</span></a> › {esc(label)}</div>
  <span class="kind">{LAYER_ICON.get(layer, "↗")} <span {LAYER_ATTR[layer]}>{esc(LAYER_LABEL[layer])}</span></span>
  <h1>{esc(label)}</h1>
  <p data-i18n-html="{def_attr}">{esc(def_en)}</p>
</div></header>
<main class="wrap">
  <section class="kpis">
    <div class="kpi"><b>{fmt(len(rows))}</b><span>evidence records</span></div>
    <div class="kpi"><b>{fmt(len(viruses))}</b><span>viruses</span></div>
    <div class="kpi"><b>{fmt(len(vectors))}</b><span>vectors</span></div>
    <div class="kpi"><b>{fmt(len(hosts))}</b><span>hosts</span></div>
    <div class="kpi"><b>{fmt(len(dois))}</b><span>DOIs</span></div>
  </section>

  <section class="panel">
    <div class="acts">
      <a href="{esc(explorer)}">{LBLK("in_explorer")}</a>
      <a href="/relations/explorer/?anchor=transmission&amp;layer={layer}&amp;view=network&amp;mode={qlabel}">{LBLK("explorer_net")}</a>
      <a href="/relations/explorer/?anchor=transmission&amp;layer={layer}&amp;view=sankey&amp;mode={qlabel}">{LBLK("explorer_sankey")}</a>
      <a href="{esc(card)}">{LBLK("card_table")}</a>
      <a href="/relations/mode/">{LBLK("back_all_modes")}</a>
    </div>
    <div class="def" style="margin-top:10px">
      <b>{esc(label)}</b>
      <div data-i18n-html="{def_attr}">{esc(def_en)}</div>
      <div class="meta" data-i18n="{meta_en}|{meta_zh}">{meta_en}</div>
    </div>
  </section>

  <section class="panel">
    <h2 data-i18n="Partners|相关实体">Partners</h2>
    <div class="grid3">
      <div class="box"><h3 {LBLA("viruses_box")}>Viruses</h3>{virus_tags(viruses, 10)}</div>
      <div class="box"><h3 {LBLA("vectors_box")}>Vectors</h3>{vec_box}</div>
      <div class="box"><h3 {LBLA("hosts_box")}>Hosts</h3>{host_box}</div>
    </div>
  </section>

  <section class="panel">
    <h2 data-i18n="Co-occurring modes|共现标签">Co-occurring modes</h2>
    <div class="grid3">{''.join(co_html)}</div>
    <p class="legend" style="margin-top:8px" data-i18n-html="{co_attr}">{co_en}</p>
  </section>

  <section class="panel">
    <h2 data-i18n="evidence ({fmt(len(rows))} records, first {min(120, len(rows))} shown)|证据（{fmt(len(rows))} 条，显示前 {min(120, len(rows))} 条）">evidence ({fmt(len(rows))} records, first {min(120, len(rows))} shown)</h2>
    <div class="table-wrap"><table>
      <thead><tr><th {LBLA("virus")}>Virus</th><th {LBLA("vector_col")}>Vector</th><th {LBLA("host_col")}>Host</th><th {LBLA("persistence")}>Persistence</th><th {LBLA("mechanism")}>Mechanism</th><th {LBLA("route")}>Route</th><th>DOI</th></tr></thead>
      <tbody>{''.join(ev_rows) or '<tr><td colspan="7" class="muted" ' + LBLA("no_evidence_rows") + '>No evidence rows.</td></tr>'}</tbody>
    </table></div>
    <p class="legend" style="margin-top:8px" data-i18n-html="{ev_attr}">{ev_en}</p>
  </section>

  <section class="panel legend">
    <span data-i18n-html="{howm_attr}">{howm_en}</span>






  </section>
</main>
"""
    title = f"{label} · {LAYER_SHORT.get(layer, layer)} — Plant Virus DB"
    desc = (f"{label} ({LAYER_SHORT.get(layer, layer)}): {len(rows)} evidence records, "
            f"{len(viruses)} viruses, {len(vectors)} vectors, {len(hosts)} hosts.")
    path = OUT / slug / "index.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page_shell(title, desc, f"{SITE}/relations/mode/{slug}/", body), encoding="utf-8")
    return slug, len(rows), len(viruses), len(vectors), len(hosts)


def directory_body(entries, meta):
    dir_mode_en, dir_mode_zh = LBL["dir_p_mode"]
    dir_mode_attr = ATTRV(dir_mode_en, dir_mode_zh)
    merged_en, merged_zh = LBL["merged_into_explorer"]
    merged_attr = ATTRV(merged_en, merged_zh)
    click_en, click_zh = LBL["click_mode_entry"]
    click_attr = ATTRV(click_en, click_zh)
    norm_en, norm_zh = LBL["normalisation_note"]
    norm_attr = ATTRV(norm_en, norm_zh)
    groups = {"persistence": [], "mechanism": [], "route": []}
    for e in entries:
        groups[e["layer"]].append(e)
    sections = []
    for layer in ("persistence", "mechanism", "route"):
        rows = []
        for e in sorted(groups[layer], key=lambda x: -x["assertions"]):
            rows.append(
                "<tr>"
                f'<td><a href="/relations/mode/{e["slug"]}/">{esc(e["label"])}</a></td>'
                f'<td class="num">{fmt(e["assertions"])}</td>'
                f'<td class="num">{fmt(e["viruses"])}</td>'
                f'<td class="num">{fmt(e["vectors"])}</td>'
                f'<td class="num">{fmt(e["hosts"])}</td>'
                "</tr>"
            )
        sections.append(f"""
<section class="panel">
  <h2>{LAYER_ICON[layer]} {esc(LAYER_LABEL[layer])}</h2>
  <div class="table-wrap"><table>
    <thead><tr><th {LBLA("mode_th")}>Mode</th><th {LBLA("records")}>Records</th><th {LBLA("viruses_box")}>Viruses</th><th {LBLA("vectors_box")}>Vectors</th><th {LBLA("hosts_box")}>Hosts</th></tr></thead>
    <tbody>{''.join(rows) or '<tr><td colspan="5" class="muted" {LBLA("no_labels")}>No labels.</td></tr>'}</tbody>
  </table></div>
</section>""")
    body = f"""
<header class="hero"><div class="hero-in">
  <div class="crumb"><a href="/">Plant Virus DB</a> › <a href="/relations/">Relations</a></div>
  <span class="kind">↗ <span data-i18n="Transmission modes|传播方式">Transmission modes</span></span>
  <h1 data-i18n="Transmission modes|传播方式目录">Transmission modes</h1>
  <p data-i18n-html="{dir_mode_attr}">{dir_mode_en}</p>
</div></header>
<main class="wrap">
  <section class="panel" style="border-color:#cfe3f2;background:#f5fbff">
    <span data-i18n-html="{merged_attr}">{merged_en}</span>


  </section>
  <section class="panel"><div class="acts">
    <a href="/relations/#explorer">{LBLK("explorer_by_mode")}</a>
    <a href="/relations/#vector">{LBLK("relations_table")}</a>
    <a href="/relations/#tvh">{LBLK("triplet_network")}</a>
  </div>
  <p class="legend" style="margin:10px 0 0" data-i18n-html="{click_attr}">{click_en}</p></section>
  {''.join(sections)}
  <section class="panel legend">
    <span data-i18n-html="{norm_attr}">{norm_en}</span>


  </section>
</main>
"""
    return body


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    payload = json.loads(args.data.read_text(encoding="utf-8"))
    meta = payload.get("meta") or {}
    rows = payload.get("rows") or []
    slugs = {"host": {}, "vector": {}}
    if ENTITY_INDEX.exists():
        slugs.update(json.loads(ENTITY_INDEX.read_text(encoding="utf-8")))

    entries = []
    for layer in ("persistence", "mechanism", "route"):
        for label in (meta.get("layers") or {}).get(layer) or []:
            subset = rows_for(rows, label, layer)
            if not subset:
                continue
            slug, n, nv, ne, nh = mode_body(layer, label, subset, meta, slugs, rows)
            entries.append({
                "layer": layer, "label": label, "slug": slug,
                "assertions": n, "viruses": nv, "vectors": ne, "hosts": nh,
            })

    directory = directory_body(entries, meta)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "index.html").write_text(
        page_shell(
            "Transmission modes — Plant Virus DB",
            "Canonical persistence, mechanism and route labels for plant-virus transmission, with virus/vector/host counts and evidence.",
            f"{SITE}/relations/mode/",
            directory,
        ),
        encoding="utf-8",
    )

    mapping = {
        e["label"]: {"slug": e["slug"], "layer": e["layer"]} for e in entries
    }
    (args.out / "mode_index.json").write_text(
        json.dumps(mapping, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8"
    )

    today = _dt.date.today().isoformat()
    xml = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
           f"  <url><loc>{SITE}/relations/mode/</loc><lastmod>{today}</lastmod>"
           "<changefreq>monthly</changefreq><priority>0.5</priority></url>"]
    for e in entries:
        xml.append(
            f"  <url><loc>{SITE}/relations/mode/{e['slug']}/</loc><lastmod>{today}</lastmod>"
            "<changefreq>monthly</changefreq><priority>0.5</priority></url>"
        )
    xml.append("</urlset>")
    (args.out / "sitemap-modes.xml").write_text("\n".join(xml), encoding="utf-8")

    print(f"mode pages: {len(entries)}")
    for e in entries:
        print(f"  {e['layer']:<12} {e['label']:<28} {e['assertions']:>6} assertions -> /relations/mode/{e['slug']}/")


if __name__ == "__main__":
    main()
