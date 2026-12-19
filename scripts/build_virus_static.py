#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2026-11-29: generate static entity pages /virus/<slug>/index.html.

Why: /viruspage/?name=<x> is a single URL with one hard-coded canonical, so the
core entity layer was not indexable (frontend/DB review P0). These static
stubs carry unique title/description/canonical/JSON-LD plus the key facts and
deep links into the interactive modules. Regenerate after every profile build:

    python scripts/build_virus_static.py
"""
from __future__ import annotations

import html
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "site")
OUT = os.path.join(ROOT, "src/web/site", "virus")
BASE = "https://plantvirusdb.top"


def read_version():
    p = os.path.join(DATA, "DATA_VERSION")
    try:
        for line in io.open(p, encoding="utf-8"):
            if line.startswith("VERSION="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def esc(x):
    return html.escape(str(x or ""), quote=True)


def fmt(n):
    try:
        return "{:,}".format(int(n))
    except (TypeError, ValueError):
        return ""


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name}{ictv_suffix} — Plant Virus Database Platform</title>
<meta name="description" content="{name}{ictv_suffix}{zh_part}: family {family}, genus {genus_label}. Snapshot {ver} facts and links to genome, primers, structures, coverage and sequences.">
<link rel="canonical" href="{base}/virus/{slug}/">
<meta property="og:type" content="article">
<meta property="og:title" content="{name}{ictv_suffix}">
<meta property="og:description" content="Plant Virus Database entity page: {family} / {genus}; snapshot {ver}.">
<meta property="og:url" content="{base}/virus/{slug}/">
<style>
body{{font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans SC",sans-serif;margin:0;background:#f7fafc;color:#1c2b36;line-height:1.6}}
main{{max-width:860px;margin:0 auto;padding:2rem 1.25rem}}
h1{{font-size:1.5rem;margin:.2rem 0 .3rem;color:#12324a}}
.sub{{color:#4a5b68;font-size:.95rem;margin-bottom:1.2rem}}
.cta a{{display:inline-block;margin:.2rem .5rem .2rem 0;padding:.45rem .9rem;background:#1a5276;color:#fff;border-radius:6px;text-decoration:none;font-size:.92rem}}
.cta a.alt{{background:#2c6e49}}
.cta2{{font-size:.9rem;margin:.4rem 0 1rem;color:#4a5b68}}
.cta2 a{{color:#1a5276}}
table{{border-collapse:collapse;width:100%;margin:1.2rem 0;font-size:.92rem}}
th,td{{border:1px solid #c9d6de;padding:.45rem .6rem;text-align:left}}
th{{background:#eef4f7}}
.note{{background:#fff8e1;border-left:4px solid #f0b429;padding:.6rem .9rem;font-size:.88rem}}
footer{{color:#5d6b7a;font-size:.82rem;margin-top:2.5rem}}
html[lang="en"] .zh{{display:none}}
</style>
<script type="application/ld+json">{jsonld}</script>
</head>
<body>
<main>
<h1>{name}<span class="zh">{zh}</span></h1>
<p class="sub" data-i18n-html="{family_line} &amp;middot; snapshot data <b>{ver}</b>|{family_line} &amp;middot; 数据快照 <b>{ver}</b>">{family_line} &middot; snapshot data <b>{ver}</b></p>
<div class="cta">
<a href="/viruspage/?name={urlname}"><span data-i18n="Open interactive profile →|打开交互档案 →">Open interactive profile →</span></a>
<a class="alt" href="/primers/search?q={urlname}"><span data-i18n="Primers|引物">Primers</span></a>
<a class="alt" href="/statistics/coverage/"><span data-i18n="Coverage|覆盖矩阵">Coverage</span></a>
<a class="alt" href="/explore/"><span data-i18n="Explore by dimension|按维度探索">Explore by dimension</span></a>
<a class="alt" href="/structures3d/rvpsd.html?species={urlname}"><span data-i18n="Structures|结构">Structures</span></a>
<a class="alt" href="/phylo/?q={urlname}"><span data-i18n="Phylogeny|进化树">Phylogeny</span></a>
<a class="alt" href="/control/?virus={urlname}"><span data-i18n="Control|防控">Control</span></a>
<a class="alt" href="/taxa/#species/{slug}"><span data-i18n="Taxonomy|分类">Taxonomy</span></a>
</div>
<div class="cta2"><span data-i18n="More:|更多：">More:</span>
<a href="/genes/">Genes &amp; sRNAs</a> &middot;
<a href="/eve/">EVE</a> &middot;
<a href="/sra/">SRA surveillance</a> &middot;
<a href="/reference/?q={urlname}">Reference genomes</a> &middot;
<a href="/literature/">Literature</a> &middot;
<a href="/diseases/?virus={urlname}">Diseases</a> &middot;
<a href="/photos/?q={urlname}">Photos</a> &middot;
<a href="/knowledge/?aq={urlname}">Ask KB</a> &middot;
<a href="/api/v1/viruses/directory?q={urlname}">API</a></div>
<table>
<tr><th data-i18n="Fact|项目">Fact</th><th data-i18n="Value|值">Value</th></tr>
<tr><td>Taxonomy</td><td>{family_line} / {ictv}</td></tr>
<tr><td>Host source</td><td>{host_source}</td></tr>
<tr><td>Reference/structure counts</td><td>{counts}</td></tr>
<tr><td>Synonyms / acronyms</td><td>{aliases}</td></tr>
</table>
<p class="note" data-i18n-html="This is the static entity page (stable URL, citable). The interactive dossier with genome viewer, sequences, photos and AI summary opens from the first button. Counts come from the {ver} snapshot; see &lt;a href=&quot;/numbers.html&quot;&gt;/numbers.html&lt;/a&gt; for definitions.|本页为静态实体页（稳定 URL，可引用）。交互式档案（基因组浏览器、序列、照片与 AI 摘要）从第一个按钮进入。计数来自 {ver} 快照；口径定义见 &lt;a href=&quot;/numbers.html&quot;&gt;/numbers.html&lt;/a&gt;。">This is the static entity page (stable URL, citable). The interactive dossier with genome viewer, sequences, photos and AI summary opens from the first button. Counts come from the {ver} snapshot; see <a href="/numbers.html">/numbers.html</a> for definitions.</p>
<p>API: <a href="/api/v1/viruses/directory?q={urlname}">/api/v1/viruses/directory?q=</a> &middot; Dataset entity: <a href="{base}/data/virus_pages/{slug}.json">{base}/data/virus_pages/{slug}.json</a></p>
<footer data-i18n-html="Plant Virus Database Platform (IMPLAD, CAMS) &amp;middot; snapshot {ver} &amp;middot; &lt;a href=&quot;/license.html&quot;&gt;License&lt;/a&gt; &amp;middot; &lt;a href=&quot;/&quot;&gt;Home&lt;/a&gt;|Plant Virus Database Platform（中国医学科学院药用植物研究所）&amp;middot; 快照 {ver} &amp;middot; &lt;a href=&quot;/license.html&quot;&gt;许可&lt;/a&gt; &amp;middot; &lt;a href=&quot;/&quot;&gt;首页&lt;/a&gt;">Plant Virus Database Platform (IMPLAD, CAMS) &middot; snapshot {ver} &middot; <a href="/about.html">About</a> &middot; <a href="/numbers.html">Numbers</a> &middot; <a href="/compare/databases.html">Comparison</a> &middot; <a href="/license.html">License</a> &middot; <a href="/">Home</a> &middot; <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener">京ICP备2023015306号-6</a></footer>
</main>
<script src="/lib/site-nav.js?v=14"></script>
<script src="/i18n.js?v=9"></script>
<script src="/lib/ai-assistant.js?v=16" data-context="viruspage" defer></script>
</body>
</html>
"""


def main():
    idx = json.load(io.open(os.path.join(DATA, "virus_pages", "index.json"), encoding="utf-8"))
    ents = idx.get("entities") or []
    ver = read_version()
    n = 0
    for e in ents:
        slug = e.get("s") or ""
        if not slug:
            continue
        c = e.get("c") or {}
        counts = ", ".join("%s %s" % (fmt(v), k) for k, v in c.items() if v) or "no in-snapshot counts"
        aliases = ", ".join(e.get("a") or []) or "—"
        _hs = str(e.get("hs") or "").lower()
        host_source = {
            "ictv": "ICTV VMR MSL41 Host source",
            "ncbi": "NCBI / GenBank metadata",
            "other": "curated / literature / unknown",
        }.get(_hs, _hs or "—")
        jsonld = json.dumps({
            "@context": "https://schema.org",
            "@type": "Taxon",
            "name": e.get("n") or "",
            "alternateName": e.get("i") or "",
            "taxonRank": "species",
            "parentTaxon": {"@type": "Taxon", "name": e.get("g") or "", "parentTaxon": {"@type": "Taxon", "name": e.get("f") or ""}},
            "url": "%s/virus/%s/" % (BASE, slug),
            "isPartOf": {"@type": "Dataset", "name": "Plant Virus Database Platform", "version": ver},
        }, ensure_ascii=False)
        _name = e.get("n") or e.get("i") or ""
        _ictv = e.get("i") or ""
        _fam = e.get("f") or ""
        _gen = e.get("g") or ""
        page = TEMPLATE.format(
            name=esc(_name), ictv=esc(_ictv), zh=esc(e.get("z")),
            ictv_suffix=(" (%s)" % esc(_ictv)) if _ictv and _ictv != _name else "",
            family_line=esc(" / ".join(x for x in (_fam, _gen) if x) or "taxonomy unassigned"),
            genus_label=esc(_gen or "unassigned"),
            family=esc(_fam), genus=esc(_gen), slug=esc(slug),
            urlname=esc(e.get("n")), counts=esc(counts), aliases=esc(aliases),
            host_source=esc(host_source),
            ver=esc(ver), base=BASE, jsonld=jsonld,
            zh_part=(" / " + e.get("z")) if e.get("z") else "",
        )
        d = os.path.join(OUT, slug)
        os.makedirs(d, exist_ok=True)
        with io.open(os.path.join(d, "index.html"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(page)
        n += 1
    # simple hub
    hub = ("<!DOCTYPE html><html lang=\"en\"><head><link rel=\"icon\" type=\"image/svg+xml\" href=\"/favicon.svg\"><meta charset=\"utf-8\">"
           "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
           "<title>Virus Index — Plant Virus Database Platform</title>"
           "<link rel=\"canonical\" href=\"%s/virus/\"></head><body>"
           "<h1>Virus index (%d species)</h1><p>Static entity pages are at /virus/&lt;slug&gt;/. "
           "Use the <a href=\"/taxa/\">taxonomy browser</a> for family/genus navigation.</p>"
           "<script src=\"/lib/site-nav.js?v=8b56e8ca99da\"></script></body></html>") % (BASE, n)
    with io.open(os.path.join(OUT, "index.html"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(hub)
    print("virus static pages written:", n)


if __name__ == "__main__":
    sys.exit(main())
