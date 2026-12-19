"""Render original styles plus alias headings only, offline; never execute page scripts."""
import csv
from pathlib import Path
from lxml import html
from playwright.sync_api import sync_playwright
L=Path(__file__).resolve().parent
ROOT=L.parents[1]
rows=csv.DictReader((L/'split-inventory.tsv').open(encoding='utf8'),delimiter='\t')
items=[]
for r in rows:
    if not (r['path'].startswith('src/web/site/virus/') and int(r['en_candidates'] or 0)):continue
    doc=html.document_fromstring((ROOT/r['path']).read_text(encoding='utf8'))
    title=doc.xpath('//h1[span[@class="zh"]]')[0]
    items.append((''.join(doc.xpath('//style/text()')),html.tostring(title,encoding='unicode')))
assert items
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome');page=browser.new_page()
    page.route('**/*',lambda route:route.abort())
    for style in set(css for css,_ in items):
        titles=[heading for css,heading in items if css==style]
        page.set_content('<html lang="en"><head><style>'+style+'</style></head><body>'+''.join(titles)+'</body></html>')
        for lang in ['en','zh-CN','en']:
            page.evaluate('l=>document.documentElement.lang=l',lang)
            assert page.locator('h1:visible').count()==len(titles)
            assert page.locator('h1 span.zh:visible').count()==(0 if lang=='en' else len(titles))
    print('Alias headings PASS:',len(items));browser.close()
