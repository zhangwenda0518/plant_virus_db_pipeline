# -*- coding: utf-8 -*-
"""独立产物核验 v2：自行解析 docx 与 HTML 对拍（修正 w:t 正则）。"""
import io
import re
import zipfile
import html as htmllib
from collections import Counter

BASE = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\output\pvdb-report-20261030-1793349587"
DOCX = BASE + r"\stage3\植物病毒分析平台建设汇报.docx"
HTML = BASE + r"\stage2\formatted-植物病毒分析平台建设汇报.html"

T = re.compile(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", re.S)
z = zipfile.ZipFile(DOCX)
names = z.namelist()
doc = z.read("word/document.xml").decode("utf-8")

media = [n for n in names if n.startswith("word/media/") and not n.endswith("/")]
print("内嵌图片:", len(media), "| inline 引用:", doc.count("<wp:inline"))
for m in sorted(media):
    print("   ", m, round(z.getinfo(m).file_size / 1024, 1), "KB")
print("图片显示宽度(EMU):", Counter(re.findall(r'<wp:extent cx="(\d+)"', doc)).most_common())

paras = re.findall(r"<w:p\b[^>]*>.*?</w:p>", doc, re.S)
texts = [htmllib.unescape("".join(T.findall(p))) for p in paras]
doctext = "\n".join(texts)
print("\n段落数:", len(paras), "| 字符数:", len(re.sub(r"\s", "", doctext)))

h = io.open(HTML, encoding="utf-8").read()
h_body = h[h.index('<section role="body"'):]
flat_doc = re.sub(r"\s", "", doctext)
exp = []
for ln in htmllib.unescape(re.sub(r"<[^>]+>", "", h_body)).split("\n"):
    ln = re.sub(r"\s", "", ln)
    if ln:
        exp.append(ln)
missing = [e for e in exp if e not in flat_doc]
print("HTML 文本块:", len(exp), "| 缺失:", len(missing))
for m in missing[:5]:
    print("   缺:", m[:50])

print("\n东亚字体:", Counter(re.findall(r'w:eastAsia="([^"]*)"', doc)).most_common())
print("字号(半磅):", Counter(re.findall(r'<w:sz w:val="(\d+)"', doc)).most_common())
print("首行缩进段落:", len(re.findall(r'w:firstLine="480"', doc)))
print("左缩进非零段落:", len(re.findall(r'w:ind [^/]*w:left="(?!0")', doc)))

print("\nsectPr:", doc.count("<w:sectPr"), "| 页码起始:", re.findall(r'<w:pgNumType[^/]*/>', doc))
foot = [n for n in names if "footer" in n]
print("页脚:", foot)
for f in foot:
    fx = z.read(f).decode("utf-8")
    print("   PAGE 域:", "PAGE" in fx, "| 可见文本:", re.sub(r"<[^>]+>", "", fx).strip()[:20])
print("封面节是否引用页脚:", "footerReference" in doc[: doc.find('<w:sectPr', doc.find('<w:sectPr') + 10)])

print("\nTOC 域:", "TOC \\o" in doc, "| PAGEREF:", doc.count("PAGEREF"))
print("表格:", doc.count("<w:tbl>"), "| 行:", len(re.findall(r"<w:tr[ >]", doc)))
print("分页符:", doc.count('w:type w:val="nextPage"'))

for kw in ["植物病毒分析平台建设汇报", "核心结论", "Help & Documentation", "6,393", "YP_009182168.1",
           "NC_028478", "附录 B", "图 8", "表 8", "附表 2"]:
    print("  抽查 %-26s -> %s" % (kw, "OK" if kw in doctext else "MISSING"))
