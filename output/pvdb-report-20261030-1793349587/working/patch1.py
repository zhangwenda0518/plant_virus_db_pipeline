# -*- coding: utf-8 -*-
"""对 md2html.py 做定向修正：补齐间距 token、执行摘要容器、说明/图题类名。"""
import io
import re

p = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\output\pvdb-report-20261030-1793349587\working\md2html.py"
s = io.open(p, encoding="utf-8").read()

# ---- 1. 新增间距 token ----
s = s.replace(
    "    --fig-width: 15.2cm;\n",
    "    --fig-width: 15.2cm;\n"
    "    --spacing-list-indent: 2em;\n"
    "    --spacing-toc-indent: 1.6em;\n"
    "    --spacing-li: 4pt;\n"
    "    --spacing-cover-top: 150pt;\n"
    "    --spacing-cover-gap: 60pt;\n",
)

# ---- 2. 列表缩进用变量 ----
s = s.replace('padding-left:2em;">', 'padding-left:var(--spacing-list-indent);">')
s = s.replace('padding-left:2.2em;">', 'padding-left:var(--spacing-list-indent);">')

# ---- 3. 目录样式变量化 ----
s = s.replace("  .toc-l2 { padding-left: 1.6em; margin: var(--spacing-tabcap); }",
              "  .toc-l2 { padding-left: var(--spacing-toc-indent); margin: var(--spacing-tabcap); }")
s = s.replace("  .toc-list li { margin-bottom: 4pt; text-indent: 0; }",
              "  .toc-list li { margin-bottom: var(--spacing-li); text-indent: 0; }")

# ---- 4. 封面段落变量化 + note 类 ----
s = s.replace('margin:150pt 0 10pt 0;">项目汇报',
              'margin:var(--spacing-cover-top) 0 var(--spacing-tabcap);">项目汇报')
s = s.replace('line-height:1.4;margin:0 0 14pt 0;">植物病毒分析平台建设汇报',
              'line-height:1.4;margin:0 0 var(--spacing-h2);">植物病毒分析平台建设汇报')
s = s.replace('line-height:1.7;margin:0 0 6pt 0;">网页平台',
              'line-height:1.7;margin:0 0 var(--spacing-li);">网页平台')
s = s.replace('line-height:1.7;margin:0 0 60pt 0;">与本地全流程分析工具',
              'line-height:1.7;margin:0 0 var(--spacing-cover-gap);">与本地全流程分析工具')

# 封面 6 个 p 加 class="note"
s = s.replace('<p style="font-family:var(--ff-head);font-size:var(--fs-small)',
              '<p class="note" style="font-family:var(--ff-head);font-size:var(--fs-small)')
s = s.replace('<p style="font-family:var(--ff-head);font-size:var(--fs-cover);',
              '<p class="note" style="font-family:var(--ff-head);font-size:var(--fs-cover);')
s = s.replace('<p style="font-family:var(--ff-head);font-size:var(--fs-cover-sub);',
              '<p class="note" style="font-family:var(--ff-head);font-size:var(--fs-cover-sub);')

# ---- 5. 图题/表题加 caption 类 ----
s = s.replace("""body.append('<p style="%s">%s</p>' % (TAB_CAP, inline(s)))""",
              """body.append('<p class="caption" style="%s">%s</p>' % (TAB_CAP, inline(s)))""")
s = s.replace("""body.append('<p style="%s">%s</p>' % (FIG_CAP, inline(s)))""",
              """body.append('<p class="caption" style="%s">%s</p>' % (FIG_CAP, inline(s)))""")

# ---- 6. 结尾说明段加 note 类 ----
s = s.replace("""'<p style="%sfont-size:var(--fs-table);color:var(--color-text);text-indent:0;'""",
              """'<p class="note" style="%sfont-size:var(--fs-table);color:var(--color-text);text-indent:0;'""")

# ---- 7. 执行摘要容器：核心结论章节包一层 div.executive-summary ----
s = s.replace(
    """        if lvl == 2:
            body.append('<h1 class="section-header" id="%s" style="%s">%s</h1>' % (hid, H1_STYLE, inline(txt)))""",
    """        if lvl == 2:
            if EXEC["open"]:
                body.append("</div>")
                EXEC["open"] = False
            body.append('<h1 class="section-header" id="%s" style="%s">%s</h1>' % (hid, H1_STYLE, inline(txt)))
            if txt.strip() == "核心结论":
                body.append('<div class="executive-summary">')
                EXEC["open"] = True""",
)
s = s.replace("body = []\ni = 0\nn = len(lines)", "body = []\nEXEC = {\"open\": False}\ni = 0\nn = len(lines)")
s = s.replace("""close_list()

toc_html""", """close_list()
if EXEC["open"]:
    body.append("</div>")
    EXEC["open"] = False

toc_html""")

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("patched ok")
