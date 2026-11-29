"""Europe PMC PDF download with proper timeout handling."""
import json, os, time, urllib.request, urllib.parse, socket, pathlib
socket.setdefaulttimeout(15)

MOD_DIR = pathlib.Path(__file__).resolve().parent
OUT_DIR = MOD_DIR / "pubmed_records/europepmc_pdfs"
os.makedirs(OUT_DIR, exist_ok=True)

data = json.load(open(MOD_DIR / 'data/papers.json', 'r', encoding='utf-8'))
papers = [p for p in data['papers'] if p.get('virus_name') and p.get('virus_name') != '未提及' and p.get('doi')]

all_files = set()
for d in ['scihub_pdfs','semantic_pdfs','multi_pdfs','browser_pdfs','vpn_pdfs','scihub_v2','pv_texts','europepmc_pdfs','pmc_fulltext']:
    p = MOD_DIR / f'pubmed_records/{d}'
    if os.path.exists(p):
        for f in os.listdir(p): all_files.add(f.rsplit('.', 1)[0])

remaining = [p for p in papers if p['doi'].replace('/', '_') not in all_files]
print(f'Remaining: {len(remaining)}')

ok = 0
for i, p in enumerate(remaining):
    doi = p['doi']
    fname = doi.replace('/', '_') + '.pdf'
    fpath = os.path.join(OUT_DIR, fname)
    if os.path.exists(fpath): continue
    
    try:
        url = f'https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI:{urllib.parse.quote(doi)}&format=json&resultType=core'
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=8) as r:
            d = json.loads(r.read())
        results = d.get('resultList', {}).get('result', [])
        if results and results[0].get('hasPDF') == 'Y':
            pmcid = results[0]['pmcid']
            pdf_url = f'https://europepmc.org/articles/PMC{pmcid}?pdf=render'
            req2 = urllib.request.Request(pdf_url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req2, timeout=20) as r2:
                body = r2.read()
            if len(body) > 5000 and body[:4] == b'%PDF':
                with open(fpath, 'wb') as f: f.write(body)
                ok += 1
                if ok % 20 == 0: print(f'  [{ok}] {i+1}/{len(remaining)}')
    except: pass
    time.sleep(0.1)

print(f'\nDone: {ok} PDFs -> {OUT_DIR}')
