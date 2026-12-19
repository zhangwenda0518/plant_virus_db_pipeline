# -*- coding: utf-8 -*-
"""调试本地 PDF 的病毒名识别与句子抽取。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT  # noqa: E402
import index_local_symptoms as L  # noqa: E402
import fitz

ROOT = Path(r'D:\桌面\C-host_classify\plant_virus_db_pipeline')
PDF = ROOT / 'src/knowledge/literature_tracker/pubmed_records/scihub_pdfs'
names = json.loads((OUT / 'local_sym' / 'name_dict.json').read_text(encoding='utf-8'))


def show(fname, target=None):
    p = PDF / fname
    doc = fitz.open(p)
    print('==', fname, 'pages', doc.page_count)
    for pno in range(min(doc.page_count, 12)):
        txt = doc[pno].get_text()
        if len(txt) < 400:
            continue
        cites = len(L.CITE_YEAR.findall(txt))
        hits = [h for h, c in
                sorted({k: v for k, v in {}}.items())] if False else L.candidates(txt, names)
        raw = {}
        for m in L.NAME_CTX.finditer(txt):
            raw[m.group(0)[:60]] = raw.get(m.group(0)[:60], 0) + 1
        print('  p%d chars=%d cites=%d hits=%s' % (pno + 1, len(txt), cites, hits[:4]))
        if target and pno < 3:
            for k, v in list(raw.items())[:6]:
                print('      phrase:', k, 'x', v)
        if target and target in hits:
            for s in L.page_sentences(txt, [target], cap=3):
                print('      SENT:', s[:140])
    doc.close()


if __name__ == '__main__':
    show(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
