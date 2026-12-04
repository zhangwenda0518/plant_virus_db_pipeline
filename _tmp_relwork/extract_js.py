import re, sys
html = open(r'D:\桌面\C-host_classify\plant_virus_db_pipeline\8.plant-insect\vector_page.html', encoding='utf-8').read()
# extract inline script blocks (skip src= ones)
blocks = re.findall(r'<script(?![^>]*src=)[^>]*>(.*?)</script>', html, re.S)
js = '\n;\n'.join(b for b in blocks if b.strip())
open(r'D:\桌面\C-host_classify\plant_virus_db_pipeline\_tmp_relwork\page_inline.js', 'w', encoding='utf-8').write(js)
print('blocks:', len(blocks), 'chars:', len(js))
