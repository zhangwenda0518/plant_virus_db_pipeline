#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate the analysis-tool help pages from data/site/analysis_tools.json.

Outputs (UTF-8, deterministic, no timestamps other than the schema ``generated``):

  src/web/site/help/parameter-wiki.html
  src/web/site/help/output-formats.html
  src/web/site/help/api-tools.html

Run from anywhere:

  python scripts/build_analysis_docs.py
  python scripts/build_analysis_docs.py --check   # exit 1 if files differ
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "data" / "site" / "analysis_tools.json"
SITE = "https://plantvirusdb.top"

OUTPUTS = {
    "parameter-wiki": ROOT / "src/web/site" / "help" / "parameter-wiki.html",
    "output-formats": ROOT / "src/web/site" / "help" / "output-formats.html",
    "api-tools": ROOT / "src/web/site" / "help" / "api-tools.html",
}

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
:root{--green:#1f6b4a;--green-d:#134e6f;--ink:#1c2b36;--muted:#5f7080;--line:#e3e8ee;--bg:#f4f6f8;--code:#f1f5f8}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'PingFang SC','Microsoft YaHei',sans-serif;background:var(--bg);color:#2c3e50;line-height:1.7}
a{color:#1f6b4a;text-decoration:none}
a:hover{text-decoration:underline}
code,.mono{font-family:ui-monospace,SFMono-Regular,Consolas,'Liberation Mono',monospace;font-size:12.5px}
code{background:var(--code);border-radius:4px;padding:1px 5px;color:#1a3d55}
.hero{background:linear-gradient(135deg,#134e6f,#1f6b4a);color:#fff;padding:38px 24px 30px}
.hero-inner{max-width:1120px;margin:0 auto}
.eyebrow{font-size:11px;font-weight:700;letter-spacing:.09em;text-transform:uppercase;color:#c7ecd9;margin-bottom:6px}
.hero h1{font-size:clamp(23px,3vw,32px);line-height:1.2;letter-spacing:-.01em}
.hero p.lead{font-size:14px;line-height:1.75;opacity:.94;max-width:820px;margin-top:8px}
.hero-links{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}
.hero-links a{display:inline-block;border:1px solid rgba(255,255,255,.55);border-radius:999px;padding:5px 13px;color:#fff;font-size:12.5px;background:rgba(255,255,255,.08)}
.hero-links a:hover{background:rgba(255,255,255,.18);text-decoration:none}
.wrap{max-width:1120px;margin:0 auto;padding:22px 20px 12px}
.legend{background:#fff;border:1px solid var(--line);border-left:4px solid var(--green);border-radius:10px;padding:11px 15px;font-size:12.8px;color:#40566a;margin:0 0 18px}
.legend.warn{background:#fff8e8;border-color:#efd9a7;border-left-color:#c98a12;color:#6b5320}
.legend code{background:#fff}
.toc{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 18px;margin:0 0 22px}
.toc h2{font-size:14px;color:var(--green-d);margin:0 0 8px;border:0;padding:0}
.toc ul{list-style:none;display:flex;flex-wrap:wrap;gap:6px 8px;margin:0;padding:0}
.toc li a{display:inline-block;background:#eef5f1;border:1px solid #dbe7e0;border-radius:999px;padding:3px 10px;font-size:12px;color:#1d5c3c}
.toc li a:hover{background:#dcefe4;text-decoration:none}
section{margin:0 0 26px}
h2.sec{font-size:19px;color:var(--green-d);margin:26px 0 10px;padding-left:10px;border-left:4px solid var(--green);scroll-margin-top:70px}
h3{font-size:15px;color:#1a5276;margin:16px 0 6px}
p{font-size:13.8px;color:#3d5164;margin:8px 0}
.zh{color:#6c7f8f;font-size:12.6px;line-height:1.65;margin-top:3px}
.card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin:0 0 18px;box-shadow:0 1px 2px rgba(16,40,60,.04);scroll-margin-top:70px}
.card-head{display:flex;gap:10px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;margin-bottom:4px}
.card h2{font-size:18px;color:var(--green-d);margin:0;line-height:1.3}
.card h2 .zh-name{font-size:12.5px;color:var(--muted);font-weight:400;margin-left:6px}
.badges{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.badge{display:inline-block;font-size:10.5px;font-weight:700;letter-spacing:.03em;border-radius:999px;padding:2px 8px;background:#eef5f1;color:#1d5c3c;border:1px solid #dbe7e0;text-transform:uppercase}
.badge.kind-server{background:#eaf2f8;color:#164a69;border-color:#d3e3ee}
.badge.kind-browser{background:#f2eef8;color:#5b3f84;border-color:#e3daf0}
.badge.kind-workflow{background:#e8f5ec;color:#1f6b4a;border-color:#cfe5d7}
.tagline{font-size:13.2px;color:#4d6373;margin:4px 0 10px}
.meta{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:12px;color:var(--muted);margin:6px 0 12px}
.meta a{color:#1f6fa9}
table{width:100%;border-collapse:collapse;font-size:12.5px;background:#fff;margin:8px 0 12px}
th,td{border:1px solid var(--line);padding:7px 9px;text-align:left;vertical-align:top;word-break:break-word}
th{background:#f2f7fb;color:#34495e;font-size:11.8px;font-weight:600}
td code{white-space:normal}
.param-key{display:block;font-weight:600;color:#1a5276}
.param-label{display:block;color:#40566a;font-size:11.8px}
.yes{color:#7a4d00;font-weight:600}
.no{color:#6c7f8f}
.note{background:#fff;border:1px solid var(--line);border-left:4px solid var(--green);border-radius:8px;padding:10px 14px;font-size:12.6px;color:#3d566b;margin:9px 0}
.note.warn{background:#fff8e8;border-color:#efd9a7;border-left-color:#c98a12;color:#6b5320}
.note b{color:inherit}
pre{background:#f6f9fc;border:1px solid var(--line);border-radius:8px;padding:11px 13px;overflow:auto;font-size:12px;line-height:1.62;color:#233b4d;margin:8px 0 12px;white-space:pre}
pre code{background:none;padding:0;color:inherit}
.tree{background:#f8fbfd}
footer{text-align:center;color:#7c8d9c;font-size:12px;padding:24px 16px 30px}
footer a{color:#1f6fa9}
.empty{font-size:12.8px;color:#4d6373;background:#f8fafb;border:1px dashed #cfdae3;border-radius:8px;padding:10px 12px;margin:8px 0}
@media(max-width:720px){.hero{padding:26px 16px 22px}.wrap{padding:16px 12px 8px}.card{padding:14px 13px}table{display:block;overflow-x:auto;-webkit-overflow-scrolling:touch}}
""".strip()


def esc(value: Any) -> str:
    """Escape text for HTML text and attribute contexts."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def code(value: Any) -> str:
    return "<code>%s</code>" % esc(value)


def language_blocks(page: str) -> str:
    """Keep the two existing translations inline and show only the active one."""
    import re
    def render(match):
        en, zh = match.groups()
        if en.startswith('<b>'):
            zh = '<b>' + zh + '</b>'
        return ('<span data-ui-lang="en" lang="en">' + en + '</span>'
                '<span data-ui-lang="zh" lang="zh-CN">' + zh + '</span>')
    page = re.sub(r'(<b>[^<>]+</b>|[^<>]+)<(?:span|div) class="zh(?:-name)?" lang="zh-CN">([^<>]+)</(?:span|div)>', render, page)
    css = '<style>html:lang(zh) [data-ui-lang="en"],html:not(:lang(zh)) [data-ui-lang="zh"]{display:none!important}</style>'
    # The style is emitted in page() before the generated site-meta block so
    # that build_site_meta.py stays idempotent; keep this as a fallback only.
    if css not in page:
        page = page.replace('</head>', css + '</head>', 1)
    return page


def bilingual(en: str, zh: str | None = None) -> str:
    out = esc(en)
    if zh:
        out += '<div class="zh" lang="zh-CN">%s</div>' % esc(zh)
    return out


def bi(en: str, zh: str | None = None) -> str:
    """Inline English/Chinese pair consumed by ``language_blocks``."""
    return bilingual(en, zh)


def inline_bilingual(en: str, zh: str | None = None) -> str:
    """Render sibling inline language spans without nesting a block in a heading."""
    if not zh or zh == en:
        return esc(en)
    return (
        '<span data-ui-lang="en" lang="en">%s</span>'
        '<span data-ui-lang="zh" lang="zh-CN">%s</span>'
        % (esc(en), esc(zh))
    )


def default_text(param: dict[str, Any]) -> str:
    value = param.get("default")
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "—"
    if value == "":
        return "(empty)"
    return str(value)


def range_or_options(param: dict[str, Any]) -> str:
    ptype = param.get("type")
    if ptype == "select":
        options = param.get("options") or []
        if not options:
            return "—"
        items = []
        for o in options:
            value = str(o.get("value", ""))
            label = str(o.get("label", ""))
            if label.startswith(value + " — ") or label.startswith(value + " - "):
                items.append(label)
            else:
                items.append("%s — %s" % (value, label))
        return "; ".join(items)
    if ptype in ("number", "range"):
        lo = param.get("min")
        hi = param.get("max")
        step = param.get("step")
        unit = param.get("unit") or ""
        bits = []
        if lo is not None and hi is not None:
            bits.append("%s–%s" % (lo, hi))
        if step is not None:
            bits.append("step %s" % step)
        if unit:
            bits.append(unit)
        return " / ".join(bits) if bits else "—"
    if ptype == "checkbox":
        return "true / false"
    return "free text"


def buttons_links(pairs: list[tuple[str, str]]) -> str:
    return "".join('<a href="%s">%s</a>' % (esc(href), esc(label)) for label, href in pairs)


def _site_meta_block(canonical_path: str) -> str | None:
    """Return the canonical site-meta block from scripts/site_pages.py.

    The three generated pages are registered in scripts/site_pages.py and
    scripts/build_site_meta.py injects a generated head block before
    </head>.  Using the same builder here keeps
    ``python scripts/build_analysis_docs.py --check`` and
    ``python scripts/build_site_meta.py --check`` consistent regardless of
    which one is run last.
    """
    try:
        scripts_dir = str(Path(__file__).resolve().parent)
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import site_pages as SP  # type: ignore
        import build_site_meta as B  # type: ignore
        key = canonical_path.lstrip("/")
        p = SP.PAGES_BY_FILE.get(key)
        if not p:
            return None
        return B.build_block(p, SP.data_version())
    except Exception:
        return None


def page(title_en: str, title_zh: str, desc: str, canonical_path: str,
         hero: str, body: str) -> str:
    title = "%s|%s" % (title_en, title_zh)
    canonical = SITE + canonical_path
    block = _site_meta_block(canonical_path)
    head_lines = [
        "<!DOCTYPE html>",
        '<html lang="en" data-i18n-doc="%s">' % esc(title),
        "<head>",
        '<meta charset="UTF-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1.0">',
        '<title data-i18n="%s">%s</title>' % (esc(title), esc(title_en)),
        '<link rel="icon" type="image/svg+xml" href="/favicon.svg">',
        '<script src="/lib/site-nav.js?v=14"></script>',
        '<script src="/i18n.js?v=9"></script>',
        "<style>%s</style>" % CSS,
        '<style>html:lang(zh) [data-ui-lang="en"],html:not(:lang(zh)) [data-ui-lang="zh"]{display:none!important}</style>',
    ]
    if block is not None:
        head = "\n".join(head_lines) + "\n" + block + "\n</head>"
    else:
        # Fallback when scripts/site_pages.py is unavailable (standalone use).
        head = "\n".join(head_lines + [
            '<meta name="description" content="%s">' % esc(desc),
            '<meta property="og:site_name" content="Plant Virus Database Platform">',
            '<meta property="og:type" content="website">',
            '<meta property="og:title" content="%s">' % esc(title_en),
            '<meta property="og:description" content="%s">' % esc(desc),
            '<meta property="og:url" content="%s">' % esc(canonical),
            '<meta name="twitter:card" content="summary">',
            '<meta name="twitter:title" content="%s">' % esc(title_en),
            '<meta name="twitter:description" content="%s">' % esc(desc),
            '<meta name="theme-color" content="#1f6b4a">',
            '<link rel="canonical" href="%s">' % esc(canonical),
            "</head>",
        ])
    head_lines = head.split("\n")
    # head above ends at </head>; append the document body.
    return language_blocks("\n".join(head_lines + [
        "<body>",
        hero,
        '<main class="wrap">',
        body,
        "</main>",
        '<footer><span data-i18n="Plant Virus Database Platform|植物病毒数据库平台">Plant Virus Database Platform</span> · '
        '<a href="/help/index.html">Help</a> · <a href="/help/parameter-wiki.html">Parameter Wiki</a> · '
        '<a href="/help/output-formats.html">Output Formats</a> · <a href="/help/api-tools.html">API &amp; Tools</a></footer>',
        "</body>",
        "</html>",
        "",
    ]))


def hero_block(eyebrow: str, h1_en: str, h1_zh: str, lead_en: str, lead_zh: str,
               links: list[tuple[str, str]]) -> str:
    return (
        '<header class="hero"><div class="hero-inner">'
        '<div class="eyebrow">%s</div>'
        '<h1 data-i18n="%s|%s">%s</h1>'
        '<p class="lead" data-i18n="%s|%s">%s</p>'
        '<div class="hero-links">%s</div>'
        "</div></header>"
    ) % (
        esc(eyebrow),
        esc(h1_en), esc(h1_zh), esc(h1_en),
        esc(lead_en), esc(lead_zh), esc(lead_en),
        buttons_links(links),
    )


def version_badge(schema: dict[str, Any]) -> str:
    return (
        '<div class="legend">%s · <span data-i18n="Schema|架构">Schema</span> %s · '
        '<span data-i18n="Generated|生成日期">Generated</span> %s · '
        '<span data-i18n="Data version|数据版本">Data version</span> %s · '
        '<span data-i18n="Source|来源">Source</span> %s</div>'
    ) % (
        '<b>%s</b>' % inline_bilingual("PVDP · Analysis tools registry", "PVDP · 分析工具注册表"),
        code(schema.get("schema", "")),
        code(schema.get("generated", "")),
        code(schema.get("data_version", "")),
        code("data/site/analysis_tools.json"),
    )


def toc(items: list[tuple[str, str]], translations: dict[str, str] | None = None) -> str:
    rendered = []
    for label, anchor in items:
        translated = (translations or {}).get(anchor)
        if translated:
            rendered.append(
                '<li><a href="#%s" data-i18n="%s|%s">%s</a></li>'
                % (esc(anchor), esc(label), esc(translated), esc(label))
            )
        else:
            rendered.append('<li><a href="#%s">%s</a></li>' % (esc(anchor), esc(label)))
    return '<nav class="toc" aria-label="Page contents"><h2 data-i18n="On this page|本页目录">On this page</h2><ul>%s</ul></nav>' % "".join(rendered)


def tool_badges(tool: dict[str, Any]) -> str:
    kind = str(tool.get("kind", ""))
    kind_label = {"workflow": "workflow", "server": "server job", "browser": "browser-local"}.get(kind, kind)
    return (
        '<div class="badges">'
        '<span class="badge kind-%s">%s</span>'
        '<span class="badge">%s</span>'
        "</div>"
    ) % (esc(kind), esc(kind_label), esc(tool.get("category", "")))


def submit_summary(tool: dict[str, Any]) -> str:
    submit = tool.get("submit") or {}
    mode = submit.get("mode", "")
    if mode == "launch":
        return "launch / %s" % submit.get("launch_url", tool.get("launch_url", ""))
    endpoint = submit.get("endpoint", "")
    return "%s / %s" % (mode, endpoint)


def build_parameter_wiki(schema: dict[str, Any]) -> str:
    general = schema.get("general") or {}
    tools = sorted(schema.get("tools") or [], key=lambda t: (t.get("order", 0), t.get("id", "")))
    hero = hero_block(
        "PVDP · ANALYSIS TOOLS",
        "Parameter Wiki",
        "参数百科",
        "Every tunable job parameter across the PVDP analysis workflow and tool pages: type, default, range or options, and plain-language help.",
        "汇总 PVDP 分析工作流与各工具页的所有可调参数：类型、默认值、范围或选项及通俗说明。",
        [
            ("Output Formats", "/help/output-formats.html"),
            ("API & Tools", "/help/api-tools.html"),
            ("Workbench", "/analyze/"),
            ("Help hub", "/help/index.html"),
        ],
    )

    body_parts: list[str] = [version_badge(schema)]
    toc_items: list[tuple[str, str]] = [("General options", "general")]
    toc_translations: dict[str, str] = {"general": "通用选项"}
    for sec in general.get("sections") or []:
        anchor = "general-%s" % sec.get("id", "")
        label = sec.get("title", sec.get("id", ""))
        toc_items.append((label, anchor))
        toc_translations[anchor] = sec.get("title_zh") or label
    for tool in tools:
        anchor = tool.get("docs_anchor") or tool.get("id", "")
        label = tool.get("name", tool.get("id", ""))
        toc_items.append((label, anchor))
        toc_translations[anchor] = tool.get("name_zh") or label
    body_parts.append(toc(toc_items, toc_translations))

    # General sections
    body_parts.append('<h2 class="sec" id="general" data-i18n="General options|通用选项">General options</h2>')
    for sec in general.get("sections") or []:
        sid = sec.get("id", "")
        body_parts.append('<section class="card" id="general-%s">' % esc(sid))
        body_parts.append(
            '<div class="card-head"><h2>%s</h2></div>' % esc(sec.get("title", ""))
        )
        body_parts.append('<p>%s</p>' % bilingual(sec.get("body", ""), sec.get("body_zh")))
        items = sec.get("items") or []
        if items:
            rows = []
            for item in items:
                rows.append(
                    "<tr><td><b>%s</b>%s</td><td>%s</td></tr>"
                    % (
                        esc(item.get("term", "")),
                        ('<div class="zh" lang="zh-CN">%s</div>' % esc(item.get("term_zh", ""))) if item.get("term_zh") else "",
                        bilingual(item.get("value", ""), item.get("value_zh")),
                    )
                )
            body_parts.append(
                '<table><thead><tr><th>%s</th><th>%s</th></tr></thead><tbody>%s</tbody></table>'
                % (
                    esc("Option / scope"),
                    esc("Value / rule"),
                    "".join(rows),
                )
            )
        body_parts.append("</section>")

    # Tool sections
    for tool in tools:
        tid = tool.get("id", "")
        anchor = tool.get("docs_anchor") or tid
        params = tool.get("params") or []
        body_parts.append('<section class="card" id="%s">' % esc(anchor))
        body_parts.append(
            '<div class="card-head"><h2>%s%s</h2>%s</div>'
            % (
                esc(tool.get("name", tid)),
                ('<span class="zh-name" lang="zh-CN">%s</span>' % esc(tool.get("name_zh", ""))) if tool.get("name_zh") else "",
                tool_badges(tool),
            )
        )
        body_parts.append('<p class="tagline">%s</p>' % bilingual(tool.get("tagline", ""), tool.get("tagline_zh")))
        links = []
        if tool.get("help_url"):
            links.append('<a href="%s">%s</a>' % (esc(tool["help_url"]), esc("Help page")))
        if tool.get("launch_url"):
            links.append('<a href="%s">%s</a>' % (esc(tool["launch_url"]), esc(tool["launch_url"])))
        links.append('<a href="/help/output-formats.html#%s">%s</a>' % (esc(anchor), esc("Output formats")))
        links.append('<a href="/help/api-tools.html#%s">%s</a>' % (esc(anchor), esc("Execution contract")))
        body_parts.append(
            '<div class="meta"><span>%s %s</span><span>%s %s</span><span>%s</span></div>'
            % (
                esc("ID:"), code(tid),
                esc("Submit:"), code(submit_summary(tool)),
                " · ".join(links),
            )
        )
        if params:
            rows = []
            for p in params:
                opts = range_or_options(p)
                rows.append(
                    "<tr>"
                    '<td><span class="param-key">%s</span><span class="param-label">%s</span></td>'
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "</tr>"
                    % (
                        esc(p.get("key", "")),
                        esc(p.get("label", "")),
                        esc(p.get("type", "")),
                        code(default_text(p)),
                        esc(opts),
                        bilingual(p.get("help", ""), p.get("help_zh")),
                        '<span class="yes">%s</span>' % esc("Yes") if p.get("advanced") else '<span class="no">%s</span>' % esc("No"),
                    )
                )
            body_parts.append(
                '<div style="overflow-x:auto"><table><thead><tr>'
                "<th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th>"
                "</tr></thead><tbody>%s</tbody></table></div>"
                % (
                    esc("Parameter"), esc("Type"), esc("Default"),
                    esc("Range / options"), esc("Help"), esc("Advanced?"),
                    "".join(rows),
                )
            )
        else:
            body_parts.append(
                '<div class="empty"><b>%s</b> %s<div class="zh" lang="zh-CN">%s</div></div>'
                % (
                    esc("No tunable job parameters."),
                    esc("This tool runs interactively on its own page; uploads, search fields and run controls are set there."),
                    esc("该工具在自身页面交互运行，上传、检索字段与运行控件都在工具页设置。"),
                )
            )
        body_parts.append(
            '<div class="note"><b>%s</b> %s</div>'
            % (esc("Runtime."), bilingual(tool.get("runtime_note", ""), tool.get("runtime_note_zh")))
        )
        body_parts.append(
            '<div class="note warn"><b>%s</b> %s</div>'
            % (esc("Interpretation boundary."), bilingual(tool.get("evidence_note", ""), tool.get("evidence_note_zh")))
        )
        body_parts.append("</section>")

    body_parts.append(
        '<div class="legend">%s <a href="/help/output-formats.html">Output formats</a> · '
        '<a href="/help/api-tools.html">API &amp; endpoint reference</a> · '
        '<a href="/help/tutorial-zh.html">中文教程</a></div>'
        % esc("See also:")
    )
    return page(
        "Parameter Wiki — PVDP",
        "参数百科 — PVDP",
        "Generated parameter reference for the PVDP analysis workflow and tool pages: type, default, range or options and help text from data/site/analysis_tools.json.",
        "/help/parameter-wiki.html",
        hero,
        "\n".join(body_parts),
    )


def build_output_formats(schema: dict[str, Any]) -> str:
    general = schema.get("general") or {}
    tools = sorted(schema.get("tools") or [], key=lambda t: (t.get("order", 0), t.get("id", "")))
    hero = hero_block(
        "PVDP · ANALYSIS TOOLS",
        "Output Formats & Interpretation",
        "输出格式与解读",
        "What every workflow and tool writes: files, columns, directory trees, provenance conventions and honest downstream notes.",
        "每个工作流与工具写出的文件、列、目录树、溯源约定与诚实的下游使用说明。",
        [
            ("Parameter Wiki", "/help/parameter-wiki.html"),
            ("API & Tools", "/help/api-tools.html"),
            ("Workbench", "/analyze/"),
            ("Help hub", "/help/index.html"),
        ],
    )

    parts: list[str] = [version_badge(schema)]
    toc_items: list[tuple[str, str]] = [("General conventions", "conventions")]
    toc_translations: dict[str, str] = {"conventions": "通用输出约定"}
    for tool in tools:
        label = tool.get("name", tool.get("id", ""))
        anchor = tool.get("docs_anchor") or tool.get("id", "")
        toc_items.append((label, anchor))
        toc_translations[anchor] = tool.get("name_zh") or label
    toc_items.append(("Downstream notes", "downstream"))
    toc_translations["downstream"] = "下游使用说明"
    parts.append(toc(toc_items, toc_translations))

    parts.append('<h2 class="sec" id="conventions" data-i18n="General output conventions|通用输出约定">General output conventions</h2>')
    for conv in general.get("conventions") or []:
        cid = conv.get("id", "")
        parts.append('<section class="card" id="conv-%s">' % esc(cid))
        parts.append('<h3>%s</h3>' % inline_bilingual(conv.get("title", ""), conv.get("title_zh")))
        parts.append('<p>%s</p>' % bilingual(conv.get("body", ""), conv.get("body_zh")))
        parts.append("</section>")

    for tool in tools:
        tid = tool.get("id", "")
        anchor = tool.get("docs_anchor") or tid
        outputs = tool.get("outputs") or []
        parts.append('<section class="card" id="%s">' % esc(anchor))
        parts.append(
            '<div class="card-head"><h2>%s%s</h2>%s</div>'
            % (
                esc(tool.get("name", tid)),
                ('<span class="zh-name" lang="zh-CN">%s</span>' % esc(tool.get("name_zh", ""))) if tool.get("name_zh") else "",
                tool_badges(tool),
            )
        )
        parts.append('<p class="tagline">%s</p>' % bilingual(tool.get("tagline", ""), tool.get("tagline_zh")))
        links = []
        links.append('<a href="/help/parameter-wiki.html#%s">%s</a>' % (esc(anchor), esc("Parameters")))
        links.append('<a href="/help/api-tools.html#%s">%s</a>' % (esc(anchor), esc("API / execution")))
        if tool.get("help_url"):
            links.append('<a href="%s">%s</a>' % (esc(tool["help_url"]), esc("Tool help")))
        if tool.get("launch_url"):
            links.append('<a href="%s">%s</a>' % (esc(tool["launch_url"]), esc(tool["launch_url"])))
        parts.append('<div class="meta"><span>%s %s</span><span>%s %s</span><span>%s</span></div>' % (
            esc("ID:"), code(tid), esc("Kind:"), code(tool.get("kind", "")), " · ".join(links)))

        rows = []
        for out in outputs:
            cols = out.get("columns") or []
            cols_html = ", ".join("<code>%s</code>" % esc(c) for c in cols) if cols else "—"
            rows.append(
                "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                % (
                    code(out.get("file", "")),
                    esc(out.get("kind", "")),
                    cols_html,
                    bilingual(out.get("description", ""), out.get("description_zh")),
                )
            )
        parts.append(
            '<div style="overflow-x:auto"><table><thead><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr></thead><tbody>%s</tbody></table></div>'
            % (esc("File"), esc("Kind"), esc("Columns / keys"), esc("Description"), "".join(rows))
        )
        parts.append('<h3>%s</h3>' % esc("Output tree"))
        parts.append('<pre class="tree"><code>%s</code></pre>' % esc(tool.get("output_tree", "")))
        parts.append(
            '<div class="note"><b>%s</b> %s</div>'
            % (esc("Runtime."), bilingual(tool.get("runtime_note", ""), tool.get("runtime_note_zh")))
        )
        parts.append(
            '<div class="note warn"><b>%s</b> %s</div>'
            % (esc("Interpretation boundary."), bilingual(tool.get("evidence_note", ""), tool.get("evidence_note_zh")))
        )
        if tool.get("downstream_note"):
            parts.append(
                '<div class="note"><b>%s</b> %s</div>'
                % (esc("Downstream / figure use."), bilingual(tool.get("downstream_note", ""), tool.get("downstream_note_zh")))
            )
        parts.append("</section>")

    parts.append('<h2 class="sec" id="downstream" data-i18n="Downstream notes|下游使用说明">Downstream notes</h2>')
    for item in general.get("downstream") or []:
        parts.append('<section class="card">')
        parts.append('<h3>%s</h3>' % inline_bilingual(item.get("title", ""), item.get("title_zh")))
        parts.append('<p>%s</p>' % bilingual(item.get("body", ""), item.get("body_zh")))
        parts.append("</section>")

    legend_links = (
        '<a href="/help/parameter-wiki.html">%s</a> · '
        '<a href="/help/api-tools.html">%s</a> · '
        '<a href="/analyze/">%s</a>'
        % (
            inline_bilingual("Parameter wiki", "参数百科"),
            inline_bilingual("API & endpoint reference", "API 与端点参考"),
            inline_bilingual("Open the workbench", "打开工作台"),
        )
    )
    parts.append(
        '<div class="legend">%s %s</div>'
        % (inline_bilingual("See also:", "另见："), legend_links)
    )
    return page(
        "Output Formats — PVDP",
        "输出格式 — PVDP",
        "Generated reference for analysis-tool output files, manifest and summary conventions, provenance columns, directory trees and downstream notes.",
        "/help/output-formats.html",
        hero,
        "\n".join(parts),
    )


def json_c_body_example(tool: dict[str, Any]) -> str:
    """Small deterministic JSON request body for the tool's code snippet."""
    tid = tool.get("id")
    fasta = ">example\\nATGGCTTACGGCATCGATCGTAGCTAGCTAGCATCGATCGATCGTAGCTAGCTAGC"
    if tid == "end_to_end":
        return (
            '{\n'
            '  "fasta": "%s",\n'
            '  "title": "PVDP analysis",\n'
            '  "params": {"min_len": 50, "max_sequences": 20, "kmer_k": 21, '
            '"min_containment": 0.30, "tree_top_n": 5}\n'
            '}' % fasta
        )
    if tid == "evolution":
        return (
            '{\n'
            '  "fasta": "%s",\n'
            '  "title": "Begomovirus demo",\n'
            '  "treetime": false,\n'
            '  "trait": "region"\n'
            '}' % fasta
        )
    return "{}"


def build_api_tools(schema: dict[str, Any]) -> str:
    tools = sorted(schema.get("tools") or [], key=lambda t: (t.get("order", 0), t.get("id", "")))
    hero = hero_block(
        "PVDP · ANALYSIS TOOLS",
        "API & Tool Endpoints",
        "API 与工具端点",
        "Execution contracts for every analysis tool: launch URLs, submit endpoints or launch-only mode, response fields, and copy-ready curl / JavaScript snippets.",
        "每个分析工具的执行契约：启动地址、提交端点或仅启动模式、响应字段，以及可直接复制的 curl / JavaScript 示例。",
        [
            ("Parameter Wiki", "/help/parameter-wiki.html"),
            ("Output Formats", "/help/output-formats.html"),
            ("Workbench", "/analyze/"),
            ("Help hub", "/help/index.html"),
        ],
    )

    parts: list[str] = [version_badge(schema)]
    parts.append(
        '<div class="legend warn">%s %s <code>python scripts/build_analysis_docs.py</code> %s</div>'
        % (
            bi("Generated file — do not edit by hand.", "自动生成文件——请勿手动修改。"),
            bi("This page and the parameter/output help pages are generated from data/site/analysis_tools.json. Regenerate with", "本页及参数/输出帮助页由 data/site/analysis_tools.json 生成。重新生成命令："),
            bi("; add --check to verify that committed HTML is up to date.", "；添加 --check 可核验已提交 HTML 是否最新。"),
        )
    )
    toc_items: list[tuple[str, str]] = [("Tool overview", "overview")]
    toc_translations: dict[str, str] = {"overview": "工具总览", "launch-only": "仅启动工具"}
    for tool in tools:
        anchor = tool.get("docs_anchor") or tool.get("id", "")
        label = tool.get("name", tool.get("id", ""))
        toc_items.append((label, anchor))
        toc_translations[anchor] = tool.get("name_zh") or label
    toc_items.append(("Launch-only tools", "launch-only"))
    parts.append(toc(toc_items, toc_translations))

    # Overview table
    parts.append('<h2 class="sec" id="overview" data-i18n="Tool overview|工具总览">Tool overview</h2>')
    rows = []
    for tool in tools:
        submit = tool.get("submit") or {}
        mode = submit.get("mode", "")
        endpoint = submit.get("endpoint") or submit.get("launch_url") or tool.get("launch_url", "")
        inputs = ", ".join(tool.get("inputs") or []) or "—"
        rows.append(
            "<tr>"
            "<td><a href=\"#%s\"><b>%s</b></a><br><code>%s</code></td>"
            "<td>%s</td>"
            "<td><code>%s</code></td>"
            "<td><code>%s</code>%s</td>"
            "<td>%s</td>"
            "<td>%s</td>"
            "</tr>"
            % (
                esc(tool.get("docs_anchor") or tool.get("id", "")),
                inline_bilingual(tool.get("name", ""), tool.get("name_zh") or tool.get("name", "")),
                esc(tool.get("id", "")),
                esc(tool.get("kind", "")),
                esc(tool.get("launch_url", "")),
                esc(mode),
                ("<br><code>%s</code>" % esc(endpoint)) if endpoint and endpoint != tool.get("launch_url") else "",
                esc(inputs),
                '<a href="%s">%s</a>' % (esc(tool.get("help_url", "")), esc("help")) if tool.get("help_url") else "—",
            )
        )
    parts.append(
        '<div style="overflow-x:auto"><table><thead><tr>'
        "<th>Tool</th><th>Kind</th><th>Launch URL</th><th>Submit mode / endpoint</th><th>Inputs</th><th>Help</th>"
        "</tr></thead><tbody>%s</tbody></table></div>" % "".join(rows)
    )

    # Per-tool sections
    for tool in tools:
        tid = tool.get("id", "")
        anchor = tool.get("docs_anchor") or tid
        submit = tool.get("submit") or {}
        mode = submit.get("mode", "")
        parts.append('<section class="card" id="%s">' % esc(anchor))
        parts.append(
            '<div class="card-head"><h2>%s%s</h2>%s</div>'
            % (
                esc(tool.get("name", tid)),
                ('<span class="zh-name" lang="zh-CN">%s</span>' % esc(tool.get("name_zh", ""))) if tool.get("name_zh") else "",
                tool_badges(tool),
            )
        )
        parts.append('<p class="tagline">%s</p>' % bilingual(tool.get("tagline", ""), tool.get("tagline_zh")))

        contract_rows = [
            ("ID", code(tid)),
            ("Kind", code(tool.get("kind", ""))),
            ("Launch URL", '<a href="%s"><code>%s</code></a>' % (esc(tool.get("launch_url", "")), esc(tool.get("launch_url", "")))),
            ("Help URL", ('<a href="%s"><code>%s</code></a>' % (esc(tool.get("help_url", "")), esc(tool.get("help_url", "")))) if tool.get("help_url") else "—"),
            ("Submit mode", code(mode)),
        ]
        if mode == "launch":
            contract_rows.append(("Launch URL (submit)", code(submit.get("launch_url", tool.get("launch_url", "")))))
            contract_rows.append(("Clipboard", code("copies FASTA to clipboard (best-effort), then opens launch URL in a new tab" if submit.get("copies_fasta") else "no automatic transfer")))
            note = submit.get("note") or "No unified programmatic job endpoint is confirmed; this tool is opened in its own page."
            contract_rows.append(("Note", esc(note)))
        else:
            contract_rows.append(("Method", code(submit.get("method", "POST"))))
            contract_rows.append(("Endpoint", code(submit.get("endpoint", ""))))
            contract_rows.append(("Content type", code(submit.get("content_type", ""))))
            if submit.get("body"):
                contract_rows.append(("Request JSON body", "<pre><code>%s</code></pre>" % esc(json.dumps(submit["body"], ensure_ascii=False, indent=2))))
            if submit.get("fields"):
                contract_rows.append(("Multipart fields", "<pre><code>%s</code></pre>" % esc(json.dumps(submit["fields"], ensure_ascii=False, indent=2))))
            if submit.get("file_field"):
                contract_rows.append(("File field", code(submit.get("file_field", "")) + (" (filename %s)" % code(submit.get("file_name", "")) if submit.get("file_name") else "")))
            contract_rows.append(("Response ID path", code(submit.get("response_id_path", ""))))
            contract_rows.append(("Success status", code(submit.get("success_status", ""))))
            for key, label in (
                ("status_url", "Status endpoint"),
                ("result_url", "Result endpoint"),
                ("files_url", "Files endpoint"),
                ("download_url", "Download endpoint"),
                ("result_page", "Result page"),
            ):
                if submit.get(key):
                    contract_rows.append((label, code(submit[key])))
        parts.append(
            '<h3>%s</h3><table><tbody>%s</tbody></table>'
            % (
                esc("Execution contract"),
                "".join("<tr><th style=\"width:190px\">%s</th><td>%s</td></tr>" % (esc(k), v) for k, v in contract_rows),
            )
        )

        parts.append('<h3>%s</h3>' % esc("Parameters"))
        tool_params = tool.get("params") or []
        if tool_params:
            prows = []
            for p in tool_params:
                prows.append(
                    "<tr><td><code>%s</code><br>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (
                        esc(p.get("key", "")),
                        esc(p.get("label", "")),
                        esc(p.get("type", "")),
                        code(default_text(p)),
                        esc(range_or_options(p)),
                        esc("Yes") if p.get("advanced") else esc("No"),
                    )
                )
            parts.append(
                '<div style="overflow-x:auto"><table><thead><tr>'
                "<th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th>"
                "</tr></thead><tbody>%s</tbody></table></div>"
                % (
                    esc("Parameter"), esc("Type"), esc("Default"),
                    esc("Range / options"), esc("Advanced?"),
                    "".join(prows),
                )
            )
        else:
            parts.append(
                '<div class="empty">%s</div>'
                % esc("No tunable job parameters in the tool's current interface; uploads and controls are set on the tool page.")
            )

        if tid == "end_to_end" and mode == "json":
            payload = json_c_body_example(tool)
            parts.append('<h3>%s</h3>' % esc("curl example — submit, poll and fetch result"))
            parts.append(
                '<pre><code>%s</code></pre>'
                % esc(
                    "cat > payload.json <<'JSON'\n"
                    + payload + "\n"
                    "JSON\n"
                    'curl -sS -X POST "%s/analyze/api/jobs" \\\n'
                    '  -H "Content-Type: application/json" --data-binary @payload.json\n'
                    "\n# poll status; result page is also /analyze/?jobID=<id>\n"
                    'curl -sS "%s/analyze/api/jobs/<job_id>"\n'
                    'curl -sS "%s/analyze/api/jobs/<job_id>/result"\n'
                    'curl -sS -o result.zip "%s/analyze/api/jobs/<job_id>/download.zip"'
                    % (SITE, SITE, SITE, SITE)
                )
            )
            parts.append(
                '<div class="note"><b>%s</b> HTTP 202 JSON: %s; then navigate to %s. Status responses use %s (queued|running|done|error), %s, %s, %s, %s. The result JSON has %s and %s.</div>'
                % (
                    esc("Response."),
                    code('{"job_id":"...","status_url":"/analyze/api/jobs/<id>","result_url":"/analyze/api/jobs/<id>/result","result_page":"/analyze/?jobID=<id>"}'),
                    code("/analyze/?jobID=<id>"),
                    code("status"), code("progress"), code("stage"), code("message"), code("result_url/download_url/result_page"),
                    code("summary"), code("blocks"),
                )
            )
            parts.append(
                '<pre><code>%s</code></pre>'
                % esc(
                    "const fasta = document.querySelector('#fasta').value;  // validated FASTA text\n"
                    'const res = await fetch("/analyze/api/jobs", {\n'
                    '  method: "POST",\n'
                    '  headers: { "Content-Type": "application/json" },\n'
                    "  body: JSON.stringify({\n"
                    '    fasta,\n'
                    '    title: "PVDP analysis",\n'
                    '    params: { min_len: 200, max_sequences: 20, kmer_k: 21, min_containment: 0.30, tree_top_n: 5 }\n'
                    "  })\n"
                    "});\n"
                    'if (!res.ok) throw new Error("HTTP " + res.status + ": " + await res.text());\n'
                    "const job = await res.json();  // {job_id, status_url, result_url, result_page}\n"
                    'window.location.href = job.result_page || ("/analyze/?jobID=" + encodeURIComponent(job.job_id));'
                )
            )
        elif tid == "taxablast" and mode == "multipart":
            parts.append('<h3>%s</h3>' % esc("curl example — multipart FormData"))
            parts.append(
                '<pre><code>%s</code></pre>'
                % esc(
                    'curl -sS -X POST "%s/taxablast/api/jobs" \\\n'
                    '  -F "files=@query.fasta" \\\n'
                    '  -F "task=blastn" \\\n'
                    '  -F "max_target_seqs=25" \\\n'
                    '  -F "max_hsps=25" \\\n'
                    '  -F "name=PVDP demo"\n'
                    '\n# poll job; result page is /taxablast/?job=<id>\n'
                    'curl -sS "%s/taxablast/api/jobs/<job_id>"\n'
                    'curl -sS -o result.zip "%s/taxablast/api/jobs/<job_id>/download.zip"'
                    % (SITE, SITE, SITE)
                )
            )
            parts.append(
                '<div class="note"><b>%s</b> HTTP 202 JSON: %s. Read the job id at %s and navigate to %s. The status endpoint returns %s with status values queued|running|complete|error; full results are at %s.</div>'
                % (
                    esc("Response."),
                    code('{"job":{"id":"...","status":"queued","task":"blastn",...}}'),
                    code(submit.get("response_id_path", "job.id")),
                    code("/taxablast/?job=<id>"),
                    code("/taxablast/api/jobs/<id>"),
                    code("/taxablast/api/jobs/<id>/result.json"),
                )
            )
            parts.append(
                '<pre><code>%s</code></pre>'
                % esc(
                    "const form = new FormData();\n"
                    'form.append("files", new Blob([fasta], { type: "text/plain" }), "query.fasta");\n'
                    'form.append("task", "blastn");\n'
                    'form.append("max_target_seqs", "25");\n'
                    'form.append("max_hsps", "25");\n'
                    'form.append("name", "PVDP demo");\n'
                    'const res = await fetch("/taxablast/api/jobs", { method: "POST", body: form });\n'
                    'if (!res.ok) throw new Error("HTTP " + res.status + ": " + await res.text());\n'
                    "const data = await res.json();  // {job: {id, status, ...}}\n"
                    'window.location.href = "/taxablast/?job=" + encodeURIComponent(data.job.id);'
                )
            )
        elif tid == "evolution" and mode == "json":
            payload = json_c_body_example(tool)
            parts.append('<h3>%s</h3>' % esc("curl example — JSON submit"))
            parts.append(
                '<pre><code>%s</code></pre>'
                % esc(
                    "cat > payload.json <<'JSON'\n"
                    + payload + "\n"
                    "JSON\n"
                    'curl -sS -X POST "%s/tools/evolution/api/submit" \\\n'
                    '  -H "Content-Type: application/json" --data-binary @payload.json\n'
                    '\n# poll status via /tools/evolution/api/jobs/<job_id>; result page is /tools/evolution/?jobID=<id>\n'
                    'curl -sS "%s/tools/evolution/api/jobs/<job_id>"' % (SITE, SITE)
                )
            )
            parts.append(
                '<div class="note"><b>%s</b> HTTP 202 JSON includes %s (and %s): %s. Navigate to %s. The backend accepts %s, %s, %s and %s; set %s to true to run TreeTime dating/phylogeography (requires dated sequences and at least two trait states).</div>'
                % (
                    esc("Response."),
                    code("job_id"), code("status_url"),
                    code('{"job_id":"vgv_...","status_url":"/tools/vgv/api/jobs/vgv_..."}'),
                    code("/tools/evolution/?jobID=<id>"),
                    code("fasta"), code("title"), code("treetime"), code("trait"),
                    code("treetime"),
                )
            )
            parts.append(
                '<pre><code>%s</code></pre>'
                % esc(
                    'const res = await fetch("/tools/evolution/api/submit", {\n'
                    '  method: "POST",\n'
                    '  headers: { "Content-Type": "application/json" },\n'
                    "  body: JSON.stringify({\n"
                    "    fasta,\n"
                    '    title: "Begomovirus demo",\n'
                    "    treetime: false,\n"
                    '    trait: "region"\n'
                    "  })\n"
                    "});\n"
                    'if (!res.ok) throw new Error("HTTP " + res.status + ": " + await res.text());\n'
                    "const job = await res.json();  // {job_id, status_url}\n"
                    'window.location.href = "/tools/evolution/?jobID=" + encodeURIComponent(job.job_id);'
                )
            )
        else:
            parts.append(
                '<div class="note"><b>%s</b> %s</div>'
                % (
                    esc("Launch-only."),
                    esc(submit.get("note") or "No unified programmatic job endpoint is confirmed for this tool; open the launch URL and set controls on the tool page."),
                )
            )
        parts.append(
            '<div class="meta"><a href="/help/parameter-wiki.html#%s">%s</a> · <a href="/help/output-formats.html#%s">%s</a></div>'
            % (esc(anchor), esc("Parameters"), esc(anchor), esc("Output formats"))
        )
        parts.append("</section>")

    # Launch-only summary
    parts.append('<h2 class="sec" id="launch-only" data-i18n="Launch-only tools|仅启动工具">Launch-only tools</h2>')
    launch_tools = [t for t in tools if (t.get("submit") or {}).get("mode") == "launch"]
    parts.append(
        '<p>%s</p>' % bilingual(
            "These tools have submit.mode = \"launch\": the wizard copies the FASTA to the clipboard (best-effort) and opens the tool's own page in a new tab. There is no unified programmatic job endpoint for them; configure and run them on their page.",
            "以下工具的 submit.mode 为 \"launch\"：向导会尽力把 FASTA 复制到剪贴板，并在新标签页打开工具自身页面。它们没有统一的程序化任务端点，请在各自页面配置并运行。",
        )
    )
    lrows = []
    for tool in launch_tools:
        submit = tool.get("submit") or {}
        lrows.append(
            "<tr><td><a href=\"#%s\"><b>%s</b></a><br><code>%s</code></td><td>%s</td><td><a href=\"%s\"><code>%s</code></a></td><td>%s</td></tr>"
            % (
                esc(tool.get("docs_anchor") or tool.get("id", "")),
                esc(tool.get("name", "")),
                esc(tool.get("id", "")),
                esc(tool.get("kind", "")),
                esc(tool.get("launch_url", "")),
                esc(tool.get("launch_url", "")),
                esc(submit.get("note", "Browser-local or interactive page; no unified job endpoint.")),
            )
        )
    parts.append(
        '<div style="overflow-x:auto"><table><thead><tr><th>Tool</th><th>Kind</th><th>Launch URL</th><th>Note</th></tr></thead><tbody>%s</tbody></table></div>'
        % "".join(lrows)
    )
    parts.append(
        '<div class="legend">%s <a href="/help/parameter-wiki.html">Parameter wiki</a> · '
        '<a href="/help/output-formats.html">Output formats</a> · '
        '<a href="/help/api.html">Read-only REST API v1</a></div>'
        % esc("See also:")
    )
    return page(
        "API & Tool Endpoints — PVDP",
        "API 与工具端点 — PVDP",
        "Generated execution contracts for PVDP analysis tools: launch URLs, submit endpoints, request fields, response fields and curl/JavaScript examples for end_to_end, TaxaBLAST and Evolution.",
        "/help/api-tools.html",
        hero,
        "\n".join(parts),
    )


def render_all() -> dict[Path, str]:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    if schema.get("schema") != "pvdb-analysis-tools/1.0":
        raise SystemExit("unexpected schema id: %r" % schema.get("schema"))
    return {
        OUTPUTS["parameter-wiki"]: build_parameter_wiki(schema),
        OUTPUTS["output-formats"]: build_output_formats(schema),
        OUTPUTS["api-tools"]: build_api_tools(schema),
    }


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="verify generated pages match committed files; exit 1 if stale")
    args = parser.parse_args(argv)

    if not SCHEMA_PATH.is_file():
        print("missing schema: %s" % SCHEMA_PATH, file=sys.stderr)
        return 2
    rendered = render_all()

    if args.check:
        stale = []
        for path, text in rendered.items():
            if not path.is_file():
                stale.append("%s (missing)" % path.relative_to(ROOT))
                continue
            current = path.read_text(encoding="utf-8")
            if current != text:
                stale.append(str(path.relative_to(ROOT)))
        if stale:
            print("generated help pages are out of date:", file=sys.stderr)
            for item in stale:
                print("  - %s" % item, file=sys.stderr)
            print("run: python scripts/build_analysis_docs.py", file=sys.stderr)
            return 1
        print("generated help pages are up to date (%d files)" % len(rendered))
        return 0

    for path, text in rendered.items():
        atomic_write(path, text)
        print("wrote %s (%d bytes)" % (path.relative_to(ROOT).as_posix(), len(text.encode("utf-8"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
