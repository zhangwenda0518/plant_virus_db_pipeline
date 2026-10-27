# -*- coding: utf-8 -*-
"""把 webpic jsonl 里的图片拼成联系表，便于人工/模型抽检。

python _probe/contact_sheet_web.py <jsonl> [--cols 6] [--cell 260] [--out name.png]
"""
from __future__ import annotations

import argparse
import json
import pathlib

from PIL import Image, ImageDraw

ap = argparse.ArgumentParser()
ap.add_argument("jsonl")
ap.add_argument("--cols", type=int, default=6)
ap.add_argument("--cell", type=int, default=260)
ap.add_argument("--out", default="")
ap.add_argument("--max", type=int, default=0)
a = ap.parse_args()

rows = [json.loads(l) for l in open(a.jsonl, encoding="utf-8") if l.strip()]
if a.max:
    rows = rows[: a.max]
cols = a.cols
cell = a.cell
pad = 18
n = len(rows)
r_n = (n + cols - 1) // cols
W, H = cols * cell, r_n * (cell + pad)
sheet = Image.new("RGB", (max(W, 1), max(H, 1)), "white")
d = ImageDraw.Draw(sheet)
for i, r in enumerate(rows):
    p = pathlib.Path(r.get("image_path") or "")
    x, y = (i % cols) * cell, (i // cols) * (cell + pad)
    if p.exists():
        try:
            im = Image.open(p).convert("RGB")
            im.thumbnail((cell - 4, cell - 4))
            sheet.paste(im, (x + 2, y + 2))
        except Exception:
            pass
    d.text((x + 4, y + cell + 2), "%d %s" % (i + 1, (r.get("virus_query") or "")[:30]), fill="black")
out = pathlib.Path(a.out or ("_probe/sheet_%s.png" % pathlib.Path(a.jsonl).stem))
sheet.save(out)
print(out, sheet.size, "n=", n)
