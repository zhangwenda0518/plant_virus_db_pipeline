# -*- coding: utf-8 -*-
"""patch2：把所有 margin 简写改为长写，避免转换引擎把首个值当作左右缩进。"""
import io

p = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\output\pvdb-report-20261030-1793349587\working\md2html.py"
s = io.open(p, encoding="utf-8").read()

start = s.index("FF_BODY = ")
end = s.index("def esc(t):")

new = '''FF_BODY = "font-family:var(--ff-body);"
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


'''
s = s[:start] + new + s[end:]

s = s.replace("    --spacing-p: 0 0 8pt 0;", "    --spacing-none: 0;\n    --spacing-p-after: 6pt;")
s = s.replace("    --spacing-h1: 20pt 0 10pt 0;", "    --spacing-h1-top: 20pt;\n    --spacing-h1-bottom: 10pt;")
s = s.replace("    --spacing-h2: 14pt 0 7pt 0;", "    --spacing-h2-top: 14pt;\n    --spacing-h2-bottom: 7pt;")
s = s.replace(
    "    --spacing-tabcap: 10pt 0 4pt 0;",
    "    --spacing-tabcap-top: 10pt;\n    --spacing-tabcap-bottom: 4pt;\n"
    "    --spacing-figcap-top: 10pt;\n    --spacing-figcap-bottom: 12pt;\n"
    "    --spacing-list-after: 8pt;\n    --spacing-fig-top: 12pt;",
)

LM = "margin-left:var(--spacing-none);margin-right:var(--spacing-none);"

s = s.replace(
    '\'<ul style="margin:var(--spacing-p);padding-left:var(--spacing-list-indent);">\'',
    '\'<ul style="margin-top:var(--spacing-none);margin-bottom:var(--spacing-list-after);' + LM + 'padding-left:var(--spacing-list-indent);">\'',
)
s = s.replace(
    '\'<ol style="margin:var(--spacing-p);padding-left:var(--spacing-list-indent);">\'',
    '\'<ol style="margin-top:var(--spacing-none);margin-bottom:var(--spacing-list-after);' + LM + 'padding-left:var(--spacing-list-indent);">\'',
)
s = s.replace(
    '\'<hr style="border:0;border-top:1pt solid var(--color-border);margin:var(--spacing-h2);">\'',
    '\'<hr style="border:0;border-top:1pt solid var(--color-border);margin-top:var(--spacing-h2-top);margin-bottom:var(--spacing-h2-top);' + LM + '">\'',
)
s = s.replace(
    '\'<p style="text-indent:0;text-align:center;margin:var(--spacing-tabcap);">\'',
    '\'<p style="text-indent:0;text-align:center;margin-top:var(--spacing-fig-top);margin-bottom:var(--spacing-none);' + LM + '">\'',
)
s = s.replace(
    '\'padding:var(--spacing-cellhead);margin:var(--spacing-h2);">&nbsp;&nbsp;%s</p>\'',
    '\'padding:var(--spacing-cellhead);margin-top:var(--spacing-h2-top);margin-bottom:var(--spacing-none);' + LM + '">&nbsp;&nbsp;%s</p>\'',
)
s = s.replace(
    '\'<table style="width:100%;border-collapse:collapse;margin:var(--spacing-p);">\'',
    '\'<table style="width:100%;border-collapse:collapse;margin-top:var(--spacing-none);margin-bottom:var(--spacing-list-after);' + LM + '">\'',
)

s = s.replace(
    'margin:var(--spacing-cover-top) 0 var(--spacing-tabcap);">项目汇报',
    'margin-top:var(--spacing-cover-top);margin-bottom:var(--spacing-tabcap-bottom);' + LM + '">项目汇报',
)
s = s.replace(
    'line-height:1.4;margin:0 0 var(--spacing-h2);">植物病毒分析平台建设汇报',
    'line-height:1.4;margin-top:var(--spacing-none);margin-bottom:var(--spacing-h2-top);' + LM + '">植物病毒分析平台建设汇报',
)
s = s.replace(
    'line-height:1.7;margin:0 0 var(--spacing-li);">网页平台',
    'line-height:1.7;margin-top:var(--spacing-none);margin-bottom:var(--spacing-li);' + LM + '">网页平台',
)
s = s.replace(
    'line-height:1.7;margin:0 0 var(--spacing-cover-gap);">与本地全流程分析工具',
    'line-height:1.7;margin-top:var(--spacing-none);margin-bottom:var(--spacing-cover-gap);' + LM + '">与本地全流程分析工具',
)
s = s.replace(
    'text-indent:0;line-height:2.0;margin:0;">',
    'text-indent:0;line-height:2.0;margin-top:var(--spacing-none);margin-bottom:var(--spacing-none);' + LM + '">',
)
s = s.replace(
    ".toc-l2 { padding-left: var(--spacing-toc-indent); margin: var(--spacing-tabcap); }",
    ".toc-l2 { padding-left: var(--spacing-toc-indent); margin-top:var(--spacing-tabcap-top); margin-bottom:var(--spacing-tabcap-bottom); margin-left:var(--spacing-none); margin-right:var(--spacing-none); }",
)
s = s.replace(
    ".toc-title { font-family: var(--ff-head); font-size: var(--fs-h2); font-weight: 700; color: var(--color-heading); text-align: center; text-indent: 0; margin: var(--spacing-h2); }",
    ".toc-title { font-family: var(--ff-head); font-size: var(--fs-h2); font-weight: 700; color: var(--color-heading); text-align: center; text-indent: 0; margin-top:var(--spacing-none); margin-bottom:var(--spacing-h2-top); margin-left:var(--spacing-none); margin-right:var(--spacing-none); }",
)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("patch2 done")
