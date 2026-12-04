# -*- coding: utf-8 -*-
"""md2html：把 final_draft.md 按 business-modern 设计令牌转为单文件 HTML。
遵循 doc-formatter 2.5：正文宋体小四首行缩进、h1~h3 语义标题、@page 页码、封面独立节、目录独立节。
"""
import io
import os
import re

BASE = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\output\pvdb-report-20261030-1793349587"
MD = os.path.join(BASE, "stage1", "final_draft.md")
OUT = os.path.join(BASE, "stage2", "formatted-植物病毒分析平台建设汇报.html")
IMG_DIR = r"C:/Users/17711/.workbuddy-ai/tmp/pvdb_report_images"

FF_BODY = "font-family:var(--ff-body);"
FF_HEAD = "font-family:var(--ff-head);"
ZERO = "margin-left:var(--spacing-none);margin-right:var(--spacing-none);"

P_STYLE = FF_BODY + "font-size:var(--fs-body);line-height:var(--lh-body);color:var(--color-text);text-indent:2em;margin-top:var(--spacing-none);margin-bottom:var(--spacing-p-after);" + ZERO + "text-align:justify;"
H1_STYLE = FF_HEAD + "font-size:var(--fs-h1);font-weight:700;color:var(--color-heading);text-indent:0;margin-top:var(--spacing-h1-top);margin-bottom:var(--spacing-h1-bottom);" + ZERO + "border-bottom:1.5pt solid var(--color-primary);padding-bottom:var(--spacing-h1-pad);"
H2_STYLE = FF_HEAD + "font-size:var(--fs-h2);font-weight:700;color:var(--color-primary);text-indent:0;margin-top:var(--spacing-h2-top);margin-bottom:var(--spacing-h2-bottom);" + ZERO
LI_STYLE = FF_BODY + "font-size:var(--fs-body);line-height:var(--lh-body);color:var(--color-text);text-indent:0;margin-top:var(--spacing-none);margin-bottom:var(--spacing-li);" + ZERO + "text-align:justify;"

TD_STYLE = FF_BODY + "font-size:var(--fs-table);line-height:var(--lh-table);color:var(--color-text);text-indent:0;border:0.5pt solid var(--color-border);padding:var(--spacing-cell);vertical-align:top;"
TH_STYLE = FF_HEAD + "font-size:var(--fs-table);line-height:var(--lh-table);font-weight:700;color:var(--color-heading);text-indent:0;background:var(--color-tablehead);border:0.5pt solid var(--color-border);padding:var(--spacing-cellhead);vertical-align:middle;"

TAB_CAP = FF_HEAD + "font-size:var(--fs-table);font-weight:700;color:var(--color-heading);text-indent:0;text-align:center;margin-top:var(--spacing-tabcap-top);margin-bottom:var(--spacing-tabcap-bottom);" + ZERO
FIG_CAP = FF_BODY + "font-size:var(--fs-caption);color:var(--color-muted);text-indent:0;text-align:center;line-height:var(--lh-table);margin-top:var(--spacing-figcap-top);margin-bottom:var(--spacing-figcap-bottom);" + ZERO


def esc(t):
    return t.replace("<", "&lt;").replace(">", "&gt;")


def inline(t):
    t = esc(t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<!\*)\*([^*\n]+?)\*(?!\*)", r"<em>\1</em>", t)
    return t


lines = io.open(MD, encoding="utf-8").read().split("\n")

heads = []
for ln in lines:
    m = re.match(r"^(#{1,3})\s+(.*)$", ln.strip())
    if m:
        heads.append((len(m.group(1)), m.group(2).strip()))

toc = []
sec_no = 0
mapping = {}
for lvl, txt in heads:
    if lvl == 2:
        sec_no += 1
        hid = "section-%d" % sec_no
        toc.append((1, hid, txt))
        mapping[(2, txt)] = hid
    elif lvl == 3:
        sec_no += 1
        hid = "section-%d" % sec_no
        toc.append((2, hid, txt))
        mapping[(3, txt)] = hid

body = []
EXEC = {"open": False}
i = 0
n = len(lines)
in_list = None


def close_list():
    global in_list
    if in_list:
        body.append("</%s>" % in_list)
        in_list = None


while i < n:
    s = lines[i].strip()

    if not s:
        close_list()
        i += 1
        continue

    m = re.match(r"^(#{1,3})\s+(.*)$", s)
    if m:
        close_list()
        lvl = len(m.group(1))
        txt = m.group(2).strip()
        if lvl == 1:
            i += 1
            continue
        hid = mapping[(lvl, txt)]
        if lvl == 2:
            if EXEC["open"]:
                body.append("</div>")
                EXEC["open"] = False
            body.append('<h1 class="section-header" id="%s" style="%s">%s</h1>' % (hid, H1_STYLE, inline(txt)))
            if txt.strip() == "核心结论":
                body.append('<div class="executive-summary">')
                EXEC["open"] = True
        else:
            body.append('<h2 id="%s" style="%s">%s</h2>' % (hid, H2_STYLE, inline(txt)))
        i += 1
        continue

    if re.match(r"^-{3,}$", s):
        close_list()
        body.append('<hr style="border:0;border-top:1pt solid var(--color-border);margin-top:var(--spacing-h2-top);margin-bottom:var(--spacing-h2-top);margin-left:var(--spacing-none);margin-right:var(--spacing-none);">')
        i += 1
        continue

    m = re.match(r"^!\[(.*?)\]\((.*?)\)$", s)
    if m:
        close_list()
        alt = m.group(1)
        fname = os.path.basename(m.group(2))
        abspath = IMG_DIR + "/" + fname
        body.append(
            '<p style="text-indent:0;text-align:center;margin-top:var(--spacing-fig-top);margin-bottom:var(--spacing-none);margin-left:var(--spacing-none);margin-right:var(--spacing-none);">'
            '<img src="%s" alt="%s" style="width:var(--fig-width);"></p>' % (abspath, esc(alt))
        )
        i += 1
        continue

    if s.startswith("|") and i + 1 < n and re.match(r"^\|[\s:\-\|]+\|$", lines[i + 1].strip()):
        close_list()
        rows = []
        j = i
        while j < n and lines[j].strip().startswith("|"):
            rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
            j += 1
        head = rows[0]
        data = rows[2:]
        ncol = len(head)
        out = ['<table style="width:100%;border-collapse:collapse;margin-top:var(--spacing-none);margin-bottom:var(--spacing-list-after);margin-left:var(--spacing-none);margin-right:var(--spacing-none);">']
        out.append("<thead><tr>")
        for c in head:
            out.append('<th style="%s">%s</th>' % (TH_STYLE, inline(c)))
        out.append("</tr></thead><tbody>")
        for r in data:
            out.append("<tr>")
            for k in range(ncol):
                cell = r[k] if k < len(r) else ""
                out.append('<td style="%s">%s</td>' % (TD_STYLE, inline(cell)))
            out.append("</tr>")
        out.append("</tbody></table>")
        body.append("".join(out))
        i = j
        continue

    if re.match(r"^[-*]\s+", s):
        if in_list != "ul":
            close_list()
            body.append('<ul style="margin-top:var(--spacing-none);margin-bottom:var(--spacing-list-after);margin-left:var(--spacing-none);margin-right:var(--spacing-none);padding-left:var(--spacing-list-indent);">')
            in_list = "ul"
        body.append('<li style="%s">%s</li>' % (LI_STYLE, inline(re.sub(r"^[-*]\s+", "", s))))
        i += 1
        continue

    if re.match(r"^\d+\.\s+", s):
        if in_list != "ol":
            close_list()
            body.append('<ol style="margin-top:var(--spacing-none);margin-bottom:var(--spacing-list-after);margin-left:var(--spacing-none);margin-right:var(--spacing-none);padding-left:var(--spacing-list-indent);">')
            in_list = "ol"
        body.append('<li style="%s">%s</li>' % (LI_STYLE, inline(re.sub(r"^\d+\.\s+", "", s))))
        i += 1
        continue

    close_list()

    if re.match(r"^表\s*\d+　", s):
        body.append('<p class="caption" style="%s">%s</p>' % (TAB_CAP, inline(s)))
        i += 1
        continue
    if re.match(r"^图\s*\d+　", s):
        body.append('<p class="caption" style="%s">%s</p>' % (FIG_CAP, inline(s)))
        i += 1
        continue

    if s.startswith("说明："):
        body.append(
            '<p class="note" style="%sfont-size:var(--fs-table);color:var(--color-text);text-indent:0;'
            'border-left:3pt solid var(--color-primary);background:var(--color-surface);'
            'padding:var(--spacing-cellhead);margin-top:var(--spacing-h2-top);margin-bottom:var(--spacing-none);margin-left:var(--spacing-none);margin-right:var(--spacing-none);">&nbsp;&nbsp;%s</p>' % (FF_BODY, inline(s))
        )
        i += 1
        continue

    body.append('<p style="%s">%s</p>' % (P_STYLE, inline(s)))
    i += 1

close_list()
if EXEC["open"]:
    body.append("</div>")
    EXEC["open"] = False

toc_html = ['<ol class="toc-list">']
open_l1 = False
open_l2 = False
for lvl, hid, txt in toc:
    if lvl == 1:
        if open_l2:
            toc_html.append("</ol>")
            open_l2 = False
        if open_l1:
            toc_html.append("</li>")
        toc_html.append('<li class="toc-l1"><a href="#%s">%s</a>' % (hid, esc(txt)))
        open_l1 = True
    else:
        if not open_l2:
            toc_html.append('<ol class="toc-l2">')
            open_l2 = True
        toc_html.append('<li class="toc-l2-item"><a href="#%s">%s</a></li>' % (hid, esc(txt)))
if open_l2:
    toc_html.append("</ol>")
if open_l1:
    toc_html.append("</li>")
toc_html.append("</ol>")
TOC = "\n".join(toc_html)

HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="docx-page-size" content="A4">
<title>植物病毒分析平台建设汇报</title>
<style>
  :root {
    --ff-body: "宋体", SimSun, serif;
    --ff-head: "微软雅黑", "Microsoft YaHei", sans-serif;
    --fs-body: 12pt;
    --fs-h1: 18pt;
    --fs-h2: 14pt;
    --fs-table: 10.5pt;
    --fs-caption: 9.5pt;
    --fs-small: 10.5pt;
    --fs-cover: 30pt;
    --fs-cover-sub: 13pt;
    --lh-body: 1.75;
    --lh-table: 1.45;
    --color-text: #212121;
    --color-heading: #0F2C52;
    --color-primary: #1565C0;
    --color-muted: #4A5A70;
    --color-border: #B4C3D6;
    --color-surface: #F4F7FB;
    --color-tablehead: #E7EEF8;
    --spacing-none: 0;
    --spacing-p-after: 6pt;
    --spacing-h1-top: 20pt;
    --spacing-h1-bottom: 10pt;
    --spacing-h2-top: 14pt;
    --spacing-h2-bottom: 7pt;
    --spacing-cell: 4pt 6pt;
    --spacing-cellhead: 5pt 6pt;
    --spacing-tabcap-top: 10pt;
    --spacing-tabcap-bottom: 4pt;
    --spacing-figcap-top: 10pt;
    --spacing-figcap-bottom: 12pt;
    --spacing-list-after: 8pt;
    --spacing-fig-top: 12pt;
    --spacing-figcap: 4pt 0 12pt 0;
    --fig-width: 15.2cm;
    --spacing-list-indent: 2em;
    --spacing-toc-indent: 1.6em;
    --spacing-li: 4pt;
    --spacing-h1-pad: 4pt;
    --spacing-cover-top: 150pt;
    --spacing-cover-gap: 60pt;
  }
  @page { @bottom-center { content: counter(page); } }
  @page cover { @bottom-center { content: none; } }
  section[role="cover"] { page: cover; }
  body { max-width: 16.0cm; margin-left: auto; margin-right: auto; }
  .toc-list, .toc-list ol, .toc-list ul { list-style: none; list-style-type: none; }
  .toc-list { padding-left: 0; margin: 0; }
  .toc-l2 { padding-left: var(--spacing-toc-indent); margin-top:var(--spacing-tabcap-top); margin-bottom:var(--spacing-tabcap-bottom); margin-left:var(--spacing-none); margin-right:var(--spacing-none); }
  .toc-list li { margin-bottom: var(--spacing-li); text-indent: 0; }
  .toc-list a { color: var(--color-primary); text-decoration: none; }
  .toc-title { font-family: var(--ff-head); font-size: var(--fs-h2); font-weight: 700; color: var(--color-heading); text-align: center; text-indent: 0; margin-top:var(--spacing-none); margin-bottom:var(--spacing-h2-top); margin-left:var(--spacing-none); margin-right:var(--spacing-none); }
</style>
</head>
<body>

<section role="cover">
  <p class="note" style="font-family:var(--ff-head);font-size:var(--fs-small);color:var(--color-primary);letter-spacing:2pt;text-align:center;text-indent:0;margin-top:var(--spacing-cover-top);margin-bottom:var(--spacing-tabcap-bottom);margin-left:var(--spacing-none);margin-right:var(--spacing-none);">项目汇报　PROJECT REPORT</p>
  <p class="note" style="font-family:var(--ff-head);font-size:var(--fs-cover);font-weight:700;color:var(--color-heading);text-align:center;text-indent:0;line-height:1.4;margin-top:var(--spacing-none);margin-bottom:var(--spacing-h2-top);margin-left:var(--spacing-none);margin-right:var(--spacing-none);">植物病毒分析平台建设汇报</p>
  <p class="note" style="font-family:var(--ff-head);font-size:var(--fs-cover-sub);color:var(--color-muted);text-align:center;text-indent:0;line-height:1.7;margin-top:var(--spacing-none);margin-bottom:var(--spacing-li);margin-left:var(--spacing-none);margin-right:var(--spacing-none);">网页平台（4 大板块 · 20 个功能模块）</p>
  <p class="note" style="font-family:var(--ff-head);font-size:var(--fs-cover-sub);color:var(--color-muted);text-align:center;text-indent:0;line-height:1.7;margin-top:var(--spacing-none);margin-bottom:var(--spacing-cover-gap);margin-left:var(--spacing-none);margin-right:var(--spacing-none);">与本地全流程分析工具</p>
  <p class="note" style="font-family:var(--ff-head);font-size:var(--fs-small);color:var(--color-muted);text-align:center;text-indent:0;line-height:2.0;margin-top:var(--spacing-none);margin-bottom:var(--spacing-none);margin-left:var(--spacing-none);margin-right:var(--spacing-none);">汇报对象　指导教师</p>
  <p class="note" style="font-family:var(--ff-head);font-size:var(--fs-small);color:var(--color-muted);text-align:center;text-indent:0;line-height:2.0;margin-top:var(--spacing-none);margin-bottom:var(--spacing-none);margin-left:var(--spacing-none);margin-right:var(--spacing-none);">汇报日期　2026 年 10 月 30 日　　文档版本　v1.0</p>
  <p class="note" style="font-family:var(--ff-head);font-size:var(--fs-small);color:var(--color-muted);text-align:center;text-indent:0;line-height:2.0;margin-top:var(--spacing-none);margin-bottom:var(--spacing-none);margin-left:var(--spacing-none);margin-right:var(--spacing-none);">数据截止　2026 年 10 月 30 日</p>
</section>

<section role="cover">
<nav class="doc-toc" aria-label="文档目录">
  <p class="toc-title">目　录</p>
  __TOC__
</nav>
</section>

<section role="body" data-page-restart="1">
__BODY__
</section>

</body>
</html>
"""

HTML = HTML.replace("__TOC__", TOC).replace("__BODY__", "\n".join(body))
io.open(OUT, "w", encoding="utf-8", newline="\n").write(HTML)
print("written", OUT, len(HTML), "chars")
print("toc entries", len(toc), "figs", HTML.count("<img"), "tables", HTML.count("<table"))
