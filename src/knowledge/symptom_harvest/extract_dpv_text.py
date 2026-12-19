# -*- coding: utf-8 -*-
"""DPV 说明书 PDF（358 个）→ 结构化症状描述。

DPV datasheet 结构（每份 8 页左右）：
  首页 = TOC(Contents 列表) + 元信息(DPV NO / Family / Genus / Species / Acronym / 作者)
  正文 = Introduction / Main Diseases / Geographical Distribution / Host Range and Symptomatology /
         Strains / Transmission ... / Figures / References
注意：TOC 里也会出现同名标题，所以取"最后一次出现"的位置当正文小节起点。
Figures 小节里逐条列出图注文本（"Fig. 1: Symptoms on leaves ..."），是纯文本症状描述，
即使 PDF 没内嵌图片也可直接用。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import append_jsonl  # noqa: E402

ROOT = Path(r'D:\桌面\C-host_classify\plant_virus_db_pipeline')
PDF_DIR = ROOT / 'src/knowledge/rag/pv_rag/rag-db/dpv_database/pdf'
OUT = Path(__file__).resolve().parent / 'out'

SECTIONS = [
    'Introduction', 'Main Diseases', 'Geographical Distribution',
    'Host Range and Symptomatology', 'Strains', 'Transmission by Vectors',
    'Transmission through Seed', 'Transmission by Grafting', 'Transmission by Dodder',
    'Serology', 'Nucleic Acid Hybridization', 'Relationships', 'Stability in Sap',
    'Purification', 'Properties of Particles', 'Particle Structure', 'Particle Composition',
    'Properties of Infective Nucleic Acid', 'Molecular Structure', 'Genome Properties',
    'Satellite', 'Relations with Cells and Tissues', 'Ecology and Control', 'Notes',
    'Acknowledgements', 'Figures', 'References',
]
# 症状描述最相关的小节（按重要性排序）
SYM_SECTIONS = ['Host Range and Symptomatology', 'Main Diseases', 'Figures', 'Notes',
                'Strains', 'Ecology and Control']


def clean(t: str) -> str:
    t = t.replace('\u00ad', '')
    t = re.sub(r'[ \t]+', ' ', t)
    t = re.sub(r'\n{3,}', '\n\n', t)
    return t.strip()


def parse_dpv(pdf: Path) -> dict:
    d = fitz.open(pdf)
    raw = '\n'.join(p.get_text() for p in d)
    npages = d.page_count
    d.close()
    txt = clean(raw)
    flat = re.sub(r'\s+', ' ', txt)

    meta = {}
    m = re.search(r'DPV NO[:\s]*([0-9]+)', flat)
    if m:
        meta['dpv_no'] = m.group(1)
    for key in ('Family', 'Genus', 'Species', 'Acronym'):
        mm = re.search(r'%s[:\s]*([A-Za-z0-9 .\-/]{2,60}?)(?=\s+[A-Z][a-z]+:|$)' % key, flat)
        if mm:
            meta[key.lower()] = mm.group(1).strip()

    # 每个标题取最后一次出现（TOC 在前）
    pos = {}
    for s in SECTIONS:
        idx = flat.rfind(s)
        if idx >= 0:
            pos[s] = idx
    ordered = sorted(pos.items(), key=lambda kv: kv[1])
    sections = {}
    for i, (name, start) in enumerate(ordered):
        end = ordered[i + 1][1] if i + 1 < len(ordered) else len(flat)
        body = flat[start + len(name):end].strip(' .:•|')
        if len(body) > 20:
            sections[name] = body[:6000]

    # Figures 小节里逐条图注
    figs = []
    for fsec in (sections.get('Figures') or '',):
        for mm in re.finditer(r'Fig(?:ure)?\.?\s*(\d+)\s*[:.]\s*(.{25,400}?)(?=\s*Fig(?:ure)?\.?\s*\d+\s*[:.]|$)',
                              fsec):
            figs.append({'n': int(mm.group(1)), 'caption': mm.group(2).strip()})

    virus = meta.get('species') or pdf.stem.replace('_', ' ')
    return {
        'file': pdf.name, 'virus': virus, 'pages': npages,
        **{k: v for k, v in meta.items() if k != 'species'},
        'sections': {k: v for k, v in sections.items() if k in SYM_SECTIONS},
        'section_names': list(sections.keys()),
        'figures': figs,
        'symptom_text': ' '.join(filter(None, [sections.get(s) for s in
                                               ('Host Range and Symptomatology', 'Main Diseases')]))[:4000],
    }


def run(limit: int = 0) -> dict:
    out = OUT / 'dpv_text'
    out.mkdir(parents=True, exist_ok=True)
    man = out / 'dpv_symptoms.jsonl'
    if man.exists():
        man.unlink()
    pdfs = sorted(PDF_DIR.glob('*.pdf'))
    if limit:
        pdfs = pdfs[:limit]
    ok = nfig = nsym = 0
    for p in pdfs:
        try:
            rec = parse_dpv(p)
        except Exception as e:  # noqa: BLE001
            append_jsonl(man, {'file': p.name, 'error': str(e)[:150]})
            continue
        rec['has_figures'] = bool(rec['figures'])
        rec['has_symptom_text'] = len(rec['symptom_text']) > 80
        append_jsonl(man, rec)
        ok += 1
        nfig += bool(rec['figures'])
        nsym += rec['has_symptom_text']
    summary = {'pdfs': len(pdfs), 'parsed': ok, 'with_figure_captions': nfig,
               'with_symptom_text': nsym}
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                      encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return summary


if __name__ == '__main__':
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    run(n)
