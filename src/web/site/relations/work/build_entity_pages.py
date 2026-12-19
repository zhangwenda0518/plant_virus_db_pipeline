# -*- coding: utf-8 -*-
"""Generate static entity pages for the relations module.

Outputs:
  src/web/site/relations/host/<slug>/index.html
  src/web/site/relations/vector/<slug>/index.html
  src/web/site/relations/host/index.html          (directory)
  src/web/site/relations/vector/index.html        (directory)
  src/web/site/relations/entity_index.json        (name -> slug map, also served in /vector/api/meta)

Data source: src/tools/plant_insect/virus_vector_merged.json (VH+WUR+LIT cards).
Host names are canonicalised through data/site/host_analysis/host_name_bridge.tsv
(the same map the query API uses), so tomato and Solanum lycopersicum share one page.
Transmission labels use query_api.classification_labels.
"""
from __future__ import annotations

import datetime
import html
import json
import re
import shutil
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rel_i18n import LBL, LBLA, LBLK, LBLAH, ATTRV, _attr

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rel_i18n import LBL, LBLA, LBLK, LBLAH, ATTRV, _attr



sys.path.insert(0, str(Path(__file__).resolve().parent))

from rel_i18n import LBL, LBLA, LBLK, _attr

ROOT = Path(__file__).resolve().parents[3].parent.parent
sys.path.insert(0, str(ROOT / "src/tools/plant_insect"))

from query_api import (  # noqa: E402
    QueryEngine,
    TX_MECHANISM,
    TX_PERSISTENCE,
    TX_ROUTE,
    classification_labels,
    norm_text,
)

MERGED = ROOT / "src/tools/plant_insect" / "virus_vector_merged.json"
HOST_BRIDGE = ROOT / "data" / "site" / "host_analysis" / "host_name_bridge.tsv"
ALIASES = ROOT / "data" / "site" / "virus_aliases.json"
HOST_TREE = ROOT / "data" / "site" / "host_tree.json"
REL_ASSERTIONS = ROOT / "src/web/site" / "relations" / "data" / "relations_assertions.json"
LITAUDIT = ROOT / "data" / "site" / "litmin_supplement_vector.json"
OUT = ROOT / "src/web/site" / "relations"
SITE = "http://39.106.101.94"
VECTOR_CANON = {}
AUDIT_PAIRS = {}
DATA_VERSION = ""

# Entity pages are for real hosts/vectors.  The merged cards also contain
# extraction artefacts ("40 different plant species", "Aedes aegypti" as a
# "host", "no vector(s) reported").  Hosts must be present in the curated
# host tree; vectors are filtered by a short stop list.
VECTOR_STOP = re.compile(
    r"no vector|unknown|unidentified|bats?\b|mammalia|homo sapiens|"
    r"plant species|host species|different host|not reported|none",
    re.I,
)


def load_tree_hosts():
    if not HOST_TREE.exists():
        return set()
    doc = json.loads(HOST_TREE.read_text(encoding="utf-8"))
    out = set()

    def walk(node):
        if isinstance(node, dict):
            for h in node.get("hosts") or []:
                if h.get("name"):
                    out.add(h["name"])
            for child in node.get("children") or []:
                walk(child)

    for group in doc.get("groups") or []:
        walk(group)
    return out

TIER_LABEL = [
    "VH+WUR+LIT — 三源交叉验证",
    "VH+WUR — 双源 curated",
    "VH+LIT — curated + 文献挖掘",
    "VH — curated 三元组",
    "WUR+LIT — 文献抓取 + AI 挖掘",
    "WUR — 文献抓取条目",
    "LIT only — AI 文献挖掘（未经 curated 复核）",
]


def esc(value) -> str:
    return html.escape(str(value or ""), quote=True)


def slugify(value: str) -> str:
    text = unicodedata.normalize("NFKD", value)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if not text:
        text = "entity"
    return text[:90]


def top(counter: Counter, n=6):
    return counter.most_common(n)


DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)
HOST_BAD = re.compile(
    r"^(?:na|n/?a|unknown|unidentified|none|no host|not reported|not known|"
    r"host species|plant species|plants?)$",
    re.I,
)
PERSISTENCE = [x[0] for x in TX_PERSISTENCE]
MECHANISM = [x[0] for x in TX_MECHANISM]
ROUTE = [x[0] for x in TX_ROUTE]


def doi_list(card) -> list:
    """Unique DOIs for one virus card, from VH + WUR + LIT evidence."""
    out = []

    def add(value):
        match = DOI_RE.search(str(value or ""))
        if not match:
            return
        doi = match.group(0).rstrip(".,;)]}").lower()
        if doi and doi not in out:
            out.append(doi)

    for rel in card.get("relationships") or []:
        for d in (rel.get("doi_insect_all") or []) + (rel.get("doi_transmission_all") or []):
            add(d)
    for ref in ((card.get("wur") or {}).get("refs") or []):
        add(ref.get("doi"))
    for edge in ((card.get("lit") or {}).get("edges") or []):
        add(edge.get("doi"))
    return out


def tx_groups(card):
    """Split the normalised labels into the three orthogonal layers."""
    labels = set(card.get("_tx") or [])
    return (
        [x for x in PERSISTENCE if x in labels],
        [x for x in MECHANISM if x in labels],
        [x for x in ROUTE if x in labels],
    )


def _entity_rel(kind, name, rel, engine):
    if kind == "vector":
        return norm_text(canon_vector_name(rel.get("vector"))) == norm_text(name)
    return norm_text(engine.canon_host(rel.get("host"))) == norm_text(name)


def _entity_edge(kind, name, edge, engine):
    relation = (edge.get("relation") or "").strip()
    target = (edge.get("target") or "").strip()
    if kind == "vector" and relation == "transmitted_by":
        return norm_text(canon_vector_name(target)) == norm_text(name)
    if kind == "host" and relation == "infects_host":
        return norm_text(engine.canon_host(target)) == norm_text(name)
    return False


def canon_vector_name(value):
    """Fold LIT free-text vector strings through the assertion builder aliases."""
    key = norm_text(value)
    return VECTOR_CANON.get(key, value)


def load_vector_canon():
    if not REL_ASSERTIONS.exists():
        return {}
    data = json.loads(REL_ASSERTIONS.read_text(encoding="utf-8"))
    out = {}
    for name, meta in (data.get("vector_meta") or {}).items():
        out[norm_text(name)] = name
        for alias in (meta or {}).get("aliases") or []:
            out[norm_text(alias)] = name
    return out


def entity_evidence(kind, name, cards, engine):
    """Entity-specific VH relationships, LIT edges and DOI set.

    The previous page counted *all* relationships of every card linked to the
    entity (e.g. Bemisia tabaci showed 493 VH triplets while only 442 actually
    involved Bemisia).  Keep the card list for browsing, but make the KPIs and
    the evidence column entity-specific so they reconcile with the Explorer.
    Exact duplicate raw records are folded, matching the assertion builder.
    """
    rels, edges, dois = [], [], []
    seen_rel, seen_edge = set(), set()
    for card in cards:
        for rel in card.get("relationships") or []:
            if not _entity_rel(kind, name, rel, engine):
                continue
            labels = classification_labels(
                [rel.get("transmission_mode") or "", rel.get("transmission_category") or ""]
            )
            p = next((x for x in PERSISTENCE if x in labels), "")
            m = [x for x in MECHANISM if x in labels]
            r = [x for x in ROUTE if x in labels]
            rel_dois = []
            for value in (rel.get("doi_insect_all") or []) + (rel.get("doi_transmission_all") or []):
                match = DOI_RE.search(str(value or ""))
                if match:
                    doi = match.group(0).rstrip(".,;)]}").lower()
                    if doi and doi not in rel_dois:
                        rel_dois.append(doi)
            key = (
                card.get("canonical_name") or "",
                norm_text(rel.get("vector")),
                norm_text(engine.canon_host(rel.get("host"))) if (rel.get("host") or "").strip() else "",
                p, tuple(m), tuple(r), tuple(sorted(rel_dois)),
            )
            if key in seen_rel:
                continue
            seen_rel.add(key)
            rels.append((card, rel))
            for doi in rel_dois:
                if doi not in dois:
                    dois.append(doi)
    if kind == "vector":
        # Audited pair-level claims replace the old AI-mined LIT edges in the
        # user-facing entity pages, so the page and the Explorer use the same
        # unified evidence pool.
        for pair in AUDIT_PAIRS.values():
            if canon_vector_name(pair.get("vector")) != name:
                continue
            for ev in pair.get("evidence") or []:
                key = (
                    (pair.get("virus") or "").strip(),
                    (ev.get("doi") or "").strip(),
                    (ev.get("sentence") or "").strip(),
                )
                if key in seen_edge:
                    continue
                seen_edge.add(key)
                edges.append((pair, ev))
                match = DOI_RE.search(str(ev.get("doi") or ""))
                if match:
                    doi = match.group(0).rstrip(".,;)]}").lower()
                    if doi and doi not in dois:
                        dois.append(doi)
    return rels, edges, dois


def card_entity_dois(kind, name, card, engine):
    """DOIs for one card that actually involve the entity."""
    out = []

    def add(value):
        match = DOI_RE.search(str(value or ""))
        if not match:
            return
        doi = match.group(0).rstrip(".,;)]}").lower()
        if doi and doi not in out:
            out.append(doi)

    for rel in card.get("relationships") or []:
        if _entity_rel(kind, name, rel, engine):
            for value in (rel.get("doi_insect_all") or []) + (rel.get("doi_transmission_all") or []):
                add(value)
    return out


def card_entity_modes(kind, name, card, engine):
    """Persistence/mechanism/route labels for the card's entity-specific rows."""
    labels = set()
    for rel in card.get("relationships") or []:
        if _entity_rel(kind, name, rel, engine):
            labels.update(classification_labels(
                [rel.get("transmission_mode") or "", rel.get("transmission_category") or ""]
            ))
    return (
        [x for x in PERSISTENCE if x in labels],
        [x for x in MECHANISM if x in labels],
        [x for x in ROUTE if x in labels],
    )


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
.hero-in{{max-width:1180px;margin:0 auto}}
.crumb{{font-size:12px;opacity:.85;margin-bottom:6px}}
.crumb a{{color:#d6ecfa}}
.hero h1{{margin:0 0 4px;font-size:25px;word-break:break-word}}
.hero .kind{{display:inline-block;font-size:11px;font-weight:700;letter-spacing:.4px;text-transform:uppercase;background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.25);border-radius:12px;padding:2px 10px;margin-bottom:10px}}
.hero p{{margin:0;font-size:13px;opacity:.92;max-width:900px}}
.wrap{{max-width:1180px;margin:0 auto;padding:18px 18px 38px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:9px;margin-bottom:14px}}
.kpi{{background:#fff;border:1px solid #e3e8ee;border-radius:9px;padding:10px;text-align:center}}
.kpi b{{display:block;font-size:20px;color:#1a5276;font-variant-numeric:tabular-nums}}
.kpi span{{display:block;font-size:10.5px;color:#5d6b7a;margin-top:1px}}
.panel{{background:#fff;border:1px solid #e3e8ee;border-radius:12px;padding:14px 16px;margin-bottom:14px;box-shadow:0 1px 3px rgba(20,60,90,.04)}}
.panel h2{{margin:0 0 10px;font-size:14px;color:#1a5276}}
.acts{{display:flex;gap:8px;flex-wrap:wrap}}
.acts a{{border:1px solid #cfdae4;border-radius:8px;padding:6px 11px;font-size:12px;background:#fff;color:#2c3e50}}
.acts a:hover{{border-color:#2e86c1;color:#1a5276;text-decoration:none}}
.table-wrap{{overflow-x:auto;border:1px solid #e3e8ee;border-radius:10px;background:#fff}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}}
thead th{{position:sticky;top:0;background:#f7fafc;color:#5d6b7a;font-size:11px;letter-spacing:.3px;text-align:left;padding:9px 10px;border-bottom:1px solid #e3e8ee;white-space:nowrap}}
tbody td{{padding:7px 10px;border-bottom:1px solid #f1f5f8;vertical-align:top}}
tbody tr:hover{{background:#eef5fa}}
td.num{{text-align:right;font-variant-numeric:tabular-nums;color:#1e6b45;font-weight:700;white-space:nowrap}}
.tag{{display:inline-block;background:#eef5fa;color:#1a5276;border-radius:10px;padding:1px 7px;font-size:10.5px;margin:1px 2px 1px 0}}
.tag.host{{background:#e8f5e9;color:#2e7d32}}
.tag.vec{{background:#fce4ec;color:#c62828}}
.tag.tx{{background:#fff3e0;color:#e65100}}
.tag.p{{background:#e8f1fb;color:#1565c0}}
.tag.m{{background:#f2e9fa;color:#6a1b9a}}
.tag.r{{background:#e8f5e9;color:#2e7d32}}
.tag.src{{background:#f5f5f5;color:#666;font-size:9.5px}}
.muted{{color:#8a99a8;font-size:11.5px}}
.legend{{font-size:11.5px;color:#5d6b7a;line-height:1.8}}
footer{{max-width:1180px;margin:0 auto;padding:0 18px 30px;font-size:11.5px;color:#8a99a8;text-align:center}}
@media(max-width:640px){{.hero{{padding:18px 14px}}.wrap{{padding:12px}}.hero h1{{font-size:21px}}}}
</style>
</head>
<body>
<script src="/lib/site-nav.js?v=14"></script>
<script src="/i18n.js?v=9"></script>
{body}
<footer>Generated from the unified relations evidence layer (snapshot {DATA_VERSION}). Counts are evidence records, not GenBank accession counts. · <a href="/relations/">Relations hub</a> · <a href="/help/#methods">Methods &amp; limits</a></footer>
</body>
</html>
"""


def virus_links(cards, max_n=3):
    return " · ".join(
        f'<a href="/viruspage/?q={esc(v)}">{esc(v)}</a>'
        for v in [c.get("canonical_name") for c in cards[:max_n] if c.get("canonical_name")]
    )


def tags(values, cls, n=6):
    out = [f'<span class="tag {cls}">{esc(x)}</span>' for x in list(values)[:n] if x]
    if len(values) > n:
        out.append(f'<span class="tag">+{len(values) - n}</span>')
    return "".join(out) or '<span class="muted">—</span>'


def entity_card_counts(engine):
    """Distinct cards per entity, using the same selection as the entity page.

    Counts cards where the entity appears in the curated card lists *or* in a
    LIT edge (so LIT-only cards are included, and the directory number matches
    the “virus cards” KPI on the entity page).
    """
    vec = Counter()
    host = Counter()
    for card in engine.cards:
        vset = {norm_text(canon_vector_name(v)) for v in (card.get("vectors") or [])}
        hset = {norm_text(engine.canon_host(h)) for h in (card.get("hosts") or [])}
        for name in vset:
            vec[name] += 1
        for name in hset:
            host[name] += 1
    return {"vector": vec, "host": host}


def entity_body(kind, name, cards, slug, engine):
    label = "Host" if kind == "host" else "Vector"
    label_zh = "宿主" if kind == "host" else "媒介"
    icon = "🌱" if kind == "host" else "🐛"
    rels, edges, entity_dois = entity_evidence(kind, name, cards, engine)
    # "VH triplets" must not include virus–vector pairs without a host.
    def valid_host(value):
        value = (value or "").strip()
        return bool(value) and not HOST_BAD.match(value)

    triplets = sum(1 for _card, rel in rels if valid_host(rel.get("host")))
    pairs = len(rels) - triplets
    lit_edges = len(edges)
    entity_hosts = Counter()
    entity_vectors = Counter()
    fams = Counter()
    papers = set(entity_dois)
    p_tx, m_tx, r_tx = Counter(), Counter(), Counter()
    for c in cards:
        if c.get("family"):
            fams[c["family"]] += 1
    # entity-specific partner axes: hosts of the viruses this vector transmits,
    # or vectors of the viruses recorded on this host.  This is not a union of
    # the host/vector lists of every linked virus card.
    for _card, rel in rels:
        if kind == "vector":
            host = (rel.get("host") or "").strip()
            if valid_host(host) and engine.canon_host(host):
                entity_hosts[engine.canon_host(host)] += 1
        else:
            vector = canon_vector_name(rel.get("vector"))
            if vector:
                entity_vectors[vector] += 1
    # entity-specific mode distribution: only relationships that actually
    # involve this vector/host, not every mode label on the linked cards.
    for _card, rel in rels:
        labels = classification_labels(
            [rel.get("transmission_mode") or "", rel.get("transmission_category") or ""]
        )
        for t in labels:
            if t in PERSISTENCE:
                p_tx[t] += 1
            elif t in MECHANISM:
                m_tx[t] += 1
            elif t in ROUTE:
                r_tx[t] += 1

    qname = quote(str(name or ""), safe="")
    # Quote the Explorer value: free-text filters are substring searches, but
    # this page is one canonical entity, so use the exact-match form.
    qexact = quote('"' + str(name or "") + '"', safe="")
    explorer = f"/relations/explorer/?anchor={kind}&{kind}={qexact}&view=table"
    explorer_net = f"/relations/explorer/?anchor={kind}&{kind}={qexact}&view=network"
    explorer_sankey = f"/relations/explorer/?anchor={kind}&{kind}={qexact}&view=sankey"
    hero_en, hero_zh = LBL["hero_p_host"] if kind == "host" else LBL["hero_p_vector"]
    how_en, how_zh = LBL["how_to_read_entity"]
    how_en = how_en.format(kind=kind, kind_zh=label_zh, explorer=esc(explorer))
    how_zh = how_zh.format(kind=kind, kind_zh=label_zh, explorer=esc(explorer))
    hero_attr = ATTRV(hero_en, hero_zh)
    how_attr = ATTRV(how_en, how_zh)

    if kind == "host":
        acts = (f'<a href="{esc(explorer)}">{LBLK("explorer_table")}</a>'
                f'<a href="{esc(explorer_net)}">{LBLK("explorer_net")}</a>'
                f'<a href="{esc(explorer_sankey)}">{LBLK("explorer_sankey")}</a>'
                f'<a href="/relations/hosts/?q={qname}">{LBLK("host_tree")}</a>'
                f'<a href="/photos/?host={qname}">{LBLK("symptom_photos")}</a>')
        top_line = f'<b>{LBLK("main_vectors")}</b> {tags([k for k, _ in top(entity_vectors, 8)], "vec", 8)}'
    else:
        acts = (f'<a href="{esc(explorer)}">{LBLK("explorer_table")}</a>'
                f'<a href="{esc(explorer_net)}">{LBLK("explorer_net")}</a>'
                f'<a href="{esc(explorer_sankey)}">{LBLK("explorer_sankey")}</a>'
                )
        top_line = f'<b>{LBLK("main_hosts")}</b> {tags([k for k, _ in top(entity_hosts, 8)], "host", 8)}'

    mode_lines = (
        f'<div class="legend" style="margin-top:6px"><b>{LBLK("persistence")}</b> '
        f'{tags([f"{k} ({v})" for k, v in top(p_tx, 6)], "p", 6)}</div>'
        f'<div class="legend" style="margin-top:4px"><b>{LBLK("mechanism")}</b> '
        f'{tags([f"{k} ({v})" for k, v in top(m_tx, 6)], "m", 6)}</div>'
        f'<div class="legend" style="margin-top:4px"><b>{LBLK("route")}</b> '
        f'{tags([f"{k} ({v})" for k, v in top(r_tx, 6)], "r", 6)}</div>'
    )

    rows = []
    for c in cards:
        p, m, r = card_entity_modes(kind, name, c, engine)
        dois = card_entity_dois(kind, name, c, engine)
        if dois:
            ev = (f'<a href="https://doi.org/{esc(dois[0])}" target="_blank" rel="noopener">'
                  f'{esc(dois[0][:34])}</a>'
                  + (f'<br><span class="muted">+{len(dois) - 1} DOI</span>' if len(dois) > 1 else ""))
        else:
            ev = '<span class="muted">no DOI</span>'
        rows.append(
            "<tr>"
            f'<td><a href="/viruspage/?q={quote(str(c.get("canonical_name") or ""), safe="")}">{esc(c.get("canonical_name"))}</a>'
            + (f'<br><span class="muted">{esc(c.get("_ictv_resolved") or c.get("ictv_name"))}</span>'
               if (c.get("_ictv_resolved") or c.get("ictv_name"))
               and (c.get("_ictv_resolved") or c.get("ictv_name")) != c.get("canonical_name") else "")
            + "</td>"
            f'<td>{esc(c.get("family") or "—")}</td>'
            f'<td>{tags(c.get("vectors") or [], "vec", 4)}</td>'
            f'<td>{tags(c.get("hosts") or [], "host", 4)}</td>'
            f'<td>{tags(p, "p", 2)}</td>'
            f'<td>{tags(m, "m", 3)}</td>'
            f'<td>{tags(r, "r", 3)}</td>'
            f'<td>{ev}</td>'
            "</tr>"
        )
    table = (
        '<div class="table-wrap"><table><thead><tr>'
        '<th ' + LBLA("virus") + '>Virus</th>'
        '<th ' + LBLA("family") + '>Family</th>'
        '<th ' + LBLA("vectors_col") + '>Vectors</th>'
        '<th ' + LBLA("hosts_col") + '>Hosts</th>'
        '<th ' + LBLA("persistence") + '>Persistence</th>'
        '<th ' + LBLA("mechanism") + '>Mechanism</th>'
        '<th ' + LBLA("route") + '>Route</th>'
        '<th ' + LBLA("evidence_col") + '>Evidence</th>'
        '</tr></thead><tbody>' + ("".join(rows) or '<tr><td colspan="8" class="muted" ' + LBLA("no_virus_cards") + '>No virus cards.</td></tr>') +
        '</tbody></table></div>'
    )

    audit_rows = []
    if kind == "vector":
        for pair, ev in sorted(edges, key=lambda x: ((x[0].get("virus") or "").lower(), str(x[1].get("doi") or "")))[:80]:
            doi = (ev.get("doi") or "").strip()
            doi_html = (f'<a href="https://doi.org/{esc(doi)}" target="_blank" rel="noopener">{esc(doi)}</a>'
                        if doi else '<span class="muted">no DOI</span>')
            audit_rows.append(
                "<tr>"
                f'<td>{esc(pair.get("virus") or "—")}</td>'
                f'<td>{esc(pair.get("vector") or "—")}</td>'
                f'<td>{doi_html}</td>'
                f'<td><span class="muted">{esc((ev.get("sentence") or "")[:180])}</span></td>'
                "</tr>"
            )
    audit_panel = ""
    if audit_rows:
        audit_panel = (
            '<section class="panel"><h2 data-i18n="Additional literature evidence (' + f"{len(edges):,}" + ')|其他文献证据（' + f"{len(edges):,}" + '）">Additional literature evidence (' + f"{len(edges):,}" + ')</h2>'
            '<div class="table-wrap"><table><thead><tr>'
            '<th ' + LBLA("virus") + '>Virus</th>'
            '<th ' + LBLA("vector_col") + '>Vector</th>'
            '<th>DOI</th>'
            '<th ' + LBLA("evidence_sentence") + '>Evidence sentence</th>'
            '</tr></thead>'
            '<tbody>' + "".join(audit_rows) + '</tbody></table></div>'
            '<p class="legend" style="margin-top:6px" ' + LBLAH("audit_p") + '>' + LBL["audit_p"][0] + '</p>'
            '</section>'
        )

    return f"""
<header class="hero"><div class="hero-in">
  <div class="crumb"><a href="/">Plant Virus DB</a> › <a href="/relations/">Relations</a> › <a href="/relations/{kind}/"><span data-i18n="{label}|{label_zh}">{label}</span></a></div>
  <span class="kind">{icon} <span data-i18n="{label}|{label_zh}">{label}</span></span>
  <h1>{esc(name)}</h1>
  <p data-i18n-html="{hero_attr}">{hero_en}</p>
</div></header>
<main class="wrap">
  <section class="kpis">
    <div class="kpi"><b>{len(cards):,}</b><span {LBLA("virus_records")}>virus records</span></div>
    <div class="kpi"><b>{triplets + pairs + lit_edges:,}</b><span {LBLA("evidence_records")}>evidence records</span></div>
    <div class="kpi"><b>{len(papers):,}</b><span {LBLA("dois")}>DOIs</span></div>
    <div class="kpi"><b>{len(fams):,}</b><span {LBLA("virus_families")}>virus families</span></div>
    <div class="kpi"><b>{len(entity_vectors) if kind == "host" else len(entity_hosts):,}</b><span {LBLA("vectors_kpi") if kind == "host" else LBLA("hosts_kpi")}>{"vectors" if kind == "host" else "hosts"}</span></div>
  </section>
  <section class="panel"><div class="acts">{acts}</div>
    <div class="legend" style="margin-top:10px">{top_line}</div>
    {mode_lines}
    <div class="legend" style="margin-top:6px"><a href="/relations/mode/">{LBLK("transmission_dir")}</a></div>
  </section>
  <section class="panel"><h2 data-i18n="Virus records ({len(cards):,})|病毒记录（{len(cards):,}）">Virus records ({len(cards):,})</h2>{table}</section>
  {audit_panel}
  <section class="panel legend">
    <span data-i18n-html="{how_attr}">{how_en}</span>
  </section>
</main>
"""


def build_directory(kind, entities, label, label_zh):
    dir_en, dir_zh = LBL["dir_p_host"] if kind == "host" else LBL["dir_p_vector"]
    dir_attr = ATTRV(dir_en, dir_zh)
    rows = []
    for name, count in entities:
        slug = SLUGS[kind][name]
        rows.append(f'<tr><td><a href="/relations/{kind}/{slug}/">{esc(name)}</a></td>'
                    f'<td class="num">{count:,}</td></tr>')
    body = f"""
<header class="hero"><div class="hero-in">
  <div class="crumb"><a href="/">Plant Virus DB</a> › <a href="/relations/">Relations</a></div>
  <span class="kind"><span data-i18n="{label}|{label_zh}">{label}</span></span>
  <h1 data-i18n="{label} entity pages|{label_zh}实体页">{label} entity pages</h1>
  <p data-i18n-html="{dir_attr}">{dir_en}</p>
</div></header>
<main class="wrap">
  <section class="panel"><div class="acts">
    <a href="/relations/explorer/?anchor={kind}">{LBLK("explorer_by_kind")}</a>
    <a href="/relations/mode/">{LBLK("transmission_dir")}</a>
    <a href="/relations/#vector">{LBLK("relations_table")}</a>
    <a href="/relations/hosts/">{LBLK("host_tree")}</a>
    <a href="/relations/explorer/?anchor={kind}&view=network">{LBLK("triplet_network")}</a>
  </div></section>
  <section class="panel"><h2 data-i18n="{len(entities):,} {label}|{len(entities):,} 个{label_zh}">{len(entities):,} {label}</h2>
  <div class="table-wrap"><table><thead><tr><th ' + LBLA("dir_name_col") + '>Name</th><th ' + LBLA("dir_virus_cards") + '>Virus cards</th></tr></thead>
  <tbody>{''.join(rows)}</tbody></table></div></section>
</main>
"""
    path = OUT / kind / "index.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page_shell(f"{label} entity directory — Plant Virus DB",
                               f"All {kind} entities in the curated plant-virus relations layer.",
                               f"{SITE}/relations/{kind}/", body), encoding="utf-8")


def main():
    global VECTOR_CANON, AUDIT_PAIRS, DATA_VERSION
    VECTOR_CANON = load_vector_canon()
    if LITAUDIT.exists():
        try:
            AUDIT_PAIRS = json.loads(LITAUDIT.read_text(encoding="utf-8")).get("pairs") or {}
        except (OSError, ValueError):
            AUDIT_PAIRS = {}
    if REL_ASSERTIONS.exists():
        try:
            DATA_VERSION = json.loads(
                REL_ASSERTIONS.read_text(encoding="utf-8")
            ).get("meta", {}).get("data_version", "")
        except (OSError, ValueError):
            DATA_VERSION = ""
    cards = json.loads(MERGED.read_text(encoding="utf-8"))["viruses"]
    engine = QueryEngine(cards, host_bridge_path=HOST_BRIDGE, alias_path=ALIASES,
                         ref_path=ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv")

    global SLUGS
    SLUGS = {"host": {}, "vector": {}}
    used = {"host": set(), "vector": set()}

    tree_hosts = load_tree_hosts()
    host_agg = [e for e in engine.aggregate(engine.cards, "host", limit=100000)["entities"]
                if e["name"] in tree_hosts]
    vector_agg = [e for e in engine.aggregate(engine.cards, "vector", limit=100000)["entities"]
                  if len(e["name"].strip()) >= 3 and not VECTOR_STOP.search(e["name"])]
    # Keep the directory count identical to the entity page's “virus cards”
    # KPI: include cards whose only link is a LIT edge, and de-duplicate cards.
    counts = entity_card_counts(engine)
    host_agg = [{**e, "n": counts["host"].get(norm_text(e["name"]), e["n"])} for e in host_agg]
    vector_agg = [{**e, "n": counts["vector"].get(norm_text(e["name"]), e["n"])} for e in vector_agg]

    for kind, agg in (("host", host_agg), ("vector", vector_agg)):
        target = OUT / kind
        if target.exists():
            for child in target.iterdir():
                if child.is_dir():
                    shutil.rmtree(child)
                elif child.name == "index.html":
                    child.unlink()
        target.mkdir(parents=True, exist_ok=True)
        for e in agg:
            name = e["name"]
            base = slugify(name)
            slug = base
            n = 2
            while slug in used[kind]:
                slug = f"{base}-{n}"
                n += 1
            used[kind].add(slug)
            SLUGS[kind][name] = slug
            # cards for this entity
            if kind == "host":
                key = norm_text(engine.canon_host(name))
                ent_cards = [
                    c for c in engine.cards
                    if any(norm_text(engine.canon_host(h)) == key for h in (c.get("hosts") or []))
                ]
            else:
                ent_cards = [
                    c for c in engine.cards
                    if any(norm_text(canon_vector_name(v)) == norm_text(name) for v in (c.get("vectors") or []))
                ]
            ent_cards.sort(key=lambda c: (c["_tier"], (c.get("canonical_name") or "").lower()))
            body = entity_body(kind, name, ent_cards, slug, engine)
            title = f"{name} — {'Host' if kind == 'host' else 'Vector'} | Plant Virus DB"
            desc = (f"{len(ent_cards)} curated virus records linked to {name}: "
                    f"vectors, hosts and normalised transmission modes.")
            page_dir = OUT / kind / slug
            page_dir.mkdir(parents=True, exist_ok=True)
            (page_dir / "index.html").write_text(
                page_shell(title, desc, f"{SITE}/relations/{kind}/{slug}/", body), encoding="utf-8")

    # directory pages
    build_directory("host", [(e["name"], e["n"]) for e in host_agg], "Host", "宿主")
    build_directory("vector", [(e["name"], e["n"]) for e in vector_agg], "Vector", "媒介")

    (OUT / "entity_index.json").write_text(
        json.dumps(SLUGS, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # A dedicated sitemap keeps the 1,300 entity pages discoverable without
    # touching the hand-generated root sitemap.
    today = datetime.date.today().isoformat()
    urls = [f"{SITE}/relations/host/", f"{SITE}/relations/vector/"]
    urls += [f"{SITE}/relations/host/{SLUGS['host'][n]}/" for n in SLUGS["host"]]
    urls += [f"{SITE}/relations/vector/{SLUGS['vector'][n]}/" for n in SLUGS["vector"]]
    xml = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        xml.append("  <url><loc>%s</loc><lastmod>%s</lastmod>"
                   "<changefreq>monthly</changefreq><priority>0.4</priority></url>" % (u, today))
    xml.append("</urlset>")
    (OUT / "sitemap-entities.xml").write_text("\n".join(xml), encoding="utf-8")

    n_host = len(SLUGS["host"])
    n_vec = len(SLUGS["vector"])
    print(f"entity pages: {n_host} hosts + {n_vec} vectors = {n_host + n_vec}")
    print(f"index: {OUT / 'entity_index.json'}")


if __name__ == "__main__":
    main()
