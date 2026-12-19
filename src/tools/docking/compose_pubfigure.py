#!/usr/bin/env python3
"""拼版: PyMOL 渲染件 + 2D 图 → 参考文献两种风格组合图."""
import math
from PIL import Image, ImageDraw, ImageOps, ImageFont

def dashed_line(d, p1, p2, dash=16, gap=10, width=3, fill='black'):
    x1, y1 = p1; x2, y2 = p2
    L = math.hypot(x2-x1, y2-y1)
    n = max(int(L // (dash+gap)), 1)
    ux, uy = (x2-x1)/L, (y2-y1)/L
    for i in range(n+1):
        s = i*(dash+gap)
        seg = min(dash, L-s)
        if seg <= 0: break
        d.line([x1+ux*s, y1+uy*s, x1+ux*(s+seg), y1+uy*(s+seg)], fill=fill, width=width)

def find_black_box(img, thresh=60):
    g = img.convert('L'); w, h = g.size; px = g.load()
    dark = [(x, y) for y in range(0, h, 2) for x in range(0, w, 2) if px[x, y] < thresh]
    if not dark:
        return None
    xs = [p[0] for p in dark]; ys = [p[1] for p in dark]
    return (min(xs), min(ys), max(xs), max(ys))

def fit(img, box):
    r = min(box[0]/img.width, box[1]/img.height)
    return img.resize((int(img.width*r), int(img.height*r)), Image.LANCZOS)

def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('style', choices=['style1', 'style2'])
    ap.add_argument('--overview', default='')
    ap.add_argument('--zoom', default='')
    ap.add_argument('--out', required=True)
    ap.add_argument('--pairs', nargs='*', default=[])
    ap.add_argument('--receptor-label', default='')
    args = ap.parse_args()

    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 34)

    if args.style == 'style1':
        ov = Image.open(args.overview).convert('RGB')
        m = find_black_box(ov)
        if m is None:
            raise SystemExit('overview 中未检测到黑框')
        bx, by = ov.size
        zoom = Image.open(args.zoom).convert('RGB')
        zoom = fit(zoom, (int(bx*1.1), by))
        zoom_b = ImageOps.expand(zoom, border=3, fill='black')
        W = bx + zoom_b.width + 50
        canvas = Image.new('RGB', (W, by), 'white')
        canvas.paste(ov, (0, 0))
        canvas.paste(zoom_b, (bx+50, 0))
        d = ImageDraw.Draw(canvas)
        x0, y0, x1, y1 = m
        gx = bx + 50
        dashed_line(d, (x1, y0), (gx, 0), width=3)
        dashed_line(d, (x1, y1), (gx, by-3), width=3)
        canvas.save(args.out)
        print('[style1]', args.out, canvas.size)
        return

    # style2: pairs = tag,cid,label,score,diag_png
    rows = []
    for p in args.pairs:
        tag, cid, label, score, diag = p.split(',')
        rows.append((tag, cid, label, score, diag))
    H, cap_h = 900, 80
    W_OV, W_ZM, W_DG = 1150, 1150, 780
    W = 20 + W_OV + 10 + W_ZM + 10 + W_DG + 20
    canvas = Image.new('RGB', (W, 40 + (H+cap_h)*len(rows)), 'white')
    d = ImageDraw.Draw(canvas)
    for i, (tag, cid, label, score, diag) in enumerate(rows):
        y0 = 40 + i*(H+cap_h)
        ov = fit(Image.open('D:/acdrun/figs/style2_%s_overview.png' % tag), (W_OV, H))
        zm = fit(Image.open('D:/acdrun/figs/style2_%s_zoom.png' % tag), (W_ZM, H))
        dg = fit(Image.open(diag), (W_DG, H))
        canvas.paste(ov, (20, y0))
        canvas.paste(zm, (20+W_OV+10, y0))
        canvas.paste(dg, (20+W_OV+10+W_ZM+10, y0))
        cap = '%s. %s (%s) - %s   BE: %s kcal/mol' % (tag, label, cid, args.receptor_label or '7XCD', score)
        d.text((20, y0+H+10), cap, font=font, fill='black')
    canvas.save(args.out)
    print('[style2]', args.out, canvas.size)

if __name__ == '__main__':
    main()
