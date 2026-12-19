# -*- coding: utf-8 -*-
"""把一次 harvest 的图拼成带编号的联系表，便于人工快速验收质量。"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_jsonl  # noqa: E402


def build(tag: str, cols: int = 4, cell: int = 360, only_photo_like: bool = False) -> Path:
    d = Path(__file__).resolve().parent / 'out' / tag
    rows = [r for r in load_jsonl(d / 'manifest.jsonl') if r.get('image_path')]
    if only_photo_like:
        rows = [r for r in rows if r.get('photo_like')]
    rows.sort(key=lambda r: (r['virus_query'], r['source'], r['fig_id']))
    if not rows:
        raise SystemExit('no images in %s' % d)
    n = len(rows)
    lines = max(2, cell // 8)
    hcell = cell + lines * 3 + 6
    rowsn = (n + cols - 1) // cols
    sheet = Image.new('RGB', (cols * cell, rowsn * hcell), 'white')
    draw = ImageDraw.Draw(sheet)
    for i, r in enumerate(rows):
        x, y = (i % cols) * cell, (i // cols) * hcell
        try:
            im = Image.open(r['image_path']).convert('RGB')
            im.thumbnail((cell - 8, cell - 8))
            sheet.paste(im, (x + 4 + (cell - 8 - im.width) // 2, y + 4))
        except Exception:
            draw.rectangle([x + 4, y + 4, x + cell - 4, y + cell - 4], outline='red')
        tag_txt = '%d %s %s p=%.2f' % (i + 1, r['source'][:4], r['fig_label'][:8],
                                       r.get('plant_ratio') or 0)
        draw.text((x + 4, y + cell + 2), tag_txt, fill='black')
        draw.text((x + 4, y + cell + 14), r['virus_query'][:40], fill='#444')
        draw.text((x + 4, y + cell + 26), r['caption'][:60], fill='#888')
    out = d / ('contact_%s.png' % ('photo' if only_photo_like else 'all'))
    sheet.save(out)
    print(out, sheet.size, 'images=%d' % n)
    return out


if __name__ == '__main__':
    tag = sys.argv[1] if len(sys.argv) > 1 else 'pilot'
    build(tag)
