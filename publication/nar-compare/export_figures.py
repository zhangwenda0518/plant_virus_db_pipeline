# -*- coding: utf-8 -*-
"""Export Fig.1–Fig.5 as standalone figures (vector PDF + 300 dpi PNG).

Run:  python -I publication/nar-compare/export_figures.py [--lang en|zh] [--dpi 300] [--out DIR]
Out:  default: publication/nar-compare/figures/figures_<lang>_20261129/
      --out:   the given directory (created if absent)
        fig1_overview.pdf / .png
        fig2_five_layers.pdf / .png
        ...
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_framework_ppt as B  # noqa: E402

NAMES = [
    ("fig1_overview", "s_overview"),
    ("fig2_five_layers", "s_layers"),
    ("fig3_data_planes", "s_quadrants"),
    ("fig4_architecture", "s_arch"),
    ("fig5_evidence", "s_evidence"),
]
SOFFICE = r"C:\Program Files\LibreOffice\program\soffice.exe"


def patch_footer(mod):
    """Drop the page number so the exported figure has no deck chrome."""
    mod.footer = lambda slide, note, page: None


def build(lang: str) -> Path:
    if lang == "zh":
        import build_framework_ppt_zh as Z
        mod = Z
        out = HERE / "figures" / "_figures_only_zh.pptx"
    else:
        mod = B
        out = HERE / "figures" / "_figures_only_en.pptx"
    patch_footer(mod)
    prs = mod.B.new_deck() if lang == "zh" else mod.new_deck()
    for i, (_, fn) in enumerate(NAMES, 1):
        getattr(mod, fn)(prs, i)
    prs.save(str(out))
    return out


def convert(pptx: Path, outdir: Path, dpi: int) -> list[Path]:
    subprocess.run([SOFFICE, "--headless", "--convert-to", "pdf",
                    "--outdir", str(outdir), str(pptx)],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    pdf = outdir / (pptx.stem + ".pdf")
    import fitz
    from PIL import Image
    src = fitz.open(str(pdf))
    made = []
    for i, (name, _) in enumerate(NAMES):
        page = src[i]
        png = outdir / (name + ".png")
        page.get_pixmap(dpi=dpi).save(str(png))
        # trim white margins (pad 0.10 in) from PNG
        im = Image.open(png).convert("RGB")
        import numpy as np
        g = np.asarray(im.convert("L"))
        mask = g < 250
        rows, cols = mask.sum(1), mask.sum(0)
        ys, xs = np.where(rows > 3)[0], np.where(cols > 3)[0]
        bbox = (int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1) if len(xs) and len(ys) else None
        if bbox:
            pad = int(dpi * 0.10)
            box = (max(0, bbox[0] - pad), max(0, bbox[1] - pad),
                   min(im.width, bbox[2] + pad), min(im.height, bbox[3] + pad))
            im.crop(box).save(png)
            # same crop for the single-page PDF (points = px * 72 / dpi)
            k = 72.0 / dpi
            one = fitz.open()
            one.insert_pdf(src, from_page=i, to_page=i)
            rect = fitz.Rect(box[0] * k, box[1] * k, box[2] * k, box[3] * k) & one[0].rect
            if rect.width > 10 and rect.height > 10:
                one[0].set_cropbox(rect)
        else:
            one = fitz.open()
            one.insert_pdf(src, from_page=i, to_page=i)
        single = outdir / (name + ".pdf")
        one.save(str(single))
        one.close()
        made.append(png)
        made.append(single)
    src.close()
    pdf.unlink(missing_ok=True)
    return made


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", choices=["en", "zh"], default="en")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--out", type=Path, default=None,
                    help="output directory (default: publication/nar-compare/figures/figures_<lang>_20261129)")
    args = ap.parse_args()

    outdir = (args.out.resolve() if args.out is not None
              else HERE / "figures" / ("figures_%s_20261129" % args.lang))
    outdir.mkdir(parents=True, exist_ok=True)
    pptx = build(args.lang)
    target = outdir / "_tmp.pptx"
    os.replace(pptx, target)
    made = convert(target, outdir, args.dpi)
    target.unlink(missing_ok=True)
    for p in made:
        print(p.name, os.path.getsize(p))
    print("out:", outdir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
