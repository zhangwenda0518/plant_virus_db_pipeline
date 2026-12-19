# -*- coding: utf-8 -*-
"""把小样包渲染成给人工看的验收材料：联系表 + report.md。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_jsonl  # noqa: E402

OUT = Path(__file__).resolve().parent / 'out'
CN_WRAP = 26
FONT_PATH = Path('C:/Windows/Fonts/msyh.ttc')


def _font(size=13):
    try:
        return ImageFont.truetype(str(FONT_PATH), size)
    except Exception:
        return ImageFont.load_default()


def make_sheet(rows, dest: Path, per_row=4, cell=420, title=''):
    rows = [r for r in rows if Path(r['image_path']).exists()]
    if not rows:
        return None
    line_h = 62
    h = cell + line_h
    ncol = per_row
    nrow = (len(rows) + ncol - 1) // ncol
    sheet = Image.new('RGB', (ncol * cell, nrow * h + (30 if title else 0)), 'white')
    dr = ImageDraw.Draw(sheet)
    f13, f11 = _font(13), _font(11)
    y0 = 0
    if title:
        dr.text((8, 8), title, fill='black', font=f13)
        y0 = 30
    for i, r in enumerate(rows):
        x = (i % ncol) * cell
        y = y0 + (i // ncol) * h
        try:
            im = Image.open(r['image_path']).convert('RGB')
            im.thumbnail((cell - 12, cell - 12))
            sheet.paste(im, (x + 6, y + 6))
        except Exception:
            dr.text((x + 6, y + 6), 'READ FAIL', fill='red', font=f13)
        cap = (r.get('caption') or '')
        head = '%d %s | %s' % (i + 1, (r.get('virus') or '?')[:26], ' / '.join(r.get('symptoms_cn') or []))
        dr.text((x + 6, y + cell + 2), head[:62], fill='black', font=f13)
        for j in range(3):
            dr.text((x + 6, y + cell + 16 + j * 13), cap[j * 62:(j + 1) * 62], fill='#666', font=f11)
    sheet.save(dest)
    return dest


def main(tag='pilot', title=''):
    d = OUT / tag
    photos = load_jsonl(d / 'photo_manifest.jsonl')
    syms = load_jsonl(d / 'symptoms.jsonl')
    p1 = make_sheet(photos[:24], d / 'contact_1.png', title='小样 1-24 / %d' % len(photos))
    p2 = make_sheet(photos[24:48], d / 'contact_2.png', title='小样 25-48 / %d' % len(photos))
    lines = ['# 植物病毒症状小样验收（%s）' % tag, '']
    tot_p = sum(r['n_photos'] for r in syms)
    lines += ['- 病毒数：%d' % len(syms),
              '- 入库照片：%d 张' % tot_p,
              '- 有照片的病毒：%d' % sum(1 for r in syms if r['n_photos']),
              '- 有症状描述的病毒：%d' % sum(1 for r in syms if r['n_sentences']),
              '']
    lines += ['| 病毒 | 症状（中） | 图 | 症状句 | DPV |', '|---|---|---:|---:|---|']
    for r in syms:
        lines.append('| %s | %s | %d | %d | %s |' % (
            r['virus'], '、'.join(r.get('symptoms_cn') or []) or '—',
            r['n_photos'], r['n_sentences'], r.get('dpv_no') or '—'))
    lines += ['', '## 症状句样例', '']
    for r in syms[:8]:
        lines.append('### %s' % r['virus'])
        for s in (r['symptom_sentences'] or [])[:3]:
            lines.append('- %s' % s[:220])
        lines.append('')
    if p1:
        lines.append('![contact1](%s)' % p1.name)
    if p2:
        lines.append('![contact2](%s)' % p2.name)
    (d / 'report.md').write_text('\n'.join(lines), encoding='utf-8')
    print('report:', d / 'report.md', '| photos', len(photos), '| viruses', len(syms))


if __name__ == '__main__':
    main(*(sys.argv[1:2] or ['pilot']))
