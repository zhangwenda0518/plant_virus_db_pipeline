# -*- coding: utf-8 -*-
"""本地 PDF 语料 → 症状照片 + 症状描述。

策略：
1. 每页取内嵌位图（xref + bbox），剔除过小/极端长宽比/重复（sha1）。
2. 每张图配"最近的 Fig/Figure N 图注块"（优先取图片下方，其次上方）。
3. 图注过 is_symptom_caption → 强候选；否则归入 unsorted（人工验收用）。
4. 从首页/前两页文本匹配病毒名（data/site/name_mapping.tsv 的 Common_Name 全表），
   记录论文级物种归属。
"""
from __future__ import annotations

import hashlib
import io
import json
import random
import re
import sys
from pathlib import Path

import fitz
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (append_jsonl, img_stats, is_symptom_caption, looks_like_photo,  # noqa: E402
                    score_caption, slug)

ROOT = Path(r'D:\桌面\C-host_classify\plant_virus_db_pipeline')
OUT = Path(__file__).resolve().parent / 'out'
MIN_W, MIN_H = 420, 300
CAP_RE = re.compile(r'^\s*(fig(?:ure)?\.?\s*\d+[a-z]?)\b', re.I)


def load_virus_names(limit: int = 0) -> dict:
    """name_mapping.tsv: Lookup_Key, ICTV_Name, Common_Name, Abbreviation → {小写俗名: (ictv, 显示名)}"""
    p = ROOT / 'data/site/name_mapping.tsv'
    m = {}
    if not p.exists():
        return m
    with p.open(encoding='utf-8', errors='replace') as f:
        head = f.readline()
        for line in f:
            c = line.rstrip('\n').split('\t')
            if len(c) < 3:
                continue
            common = c[2].strip()
            ictv = c[1].strip()
            if len(common) < 8 or not common.lower().endswith(('virus', 'viroid')):
                continue
            m[common.lower()] = (ictv or common, common)
    return m


def guess_virus(text: str, names: dict) -> tuple:
    """前 3 页文本里出现次数最多的病毒名（越长越优先，避免 'mosaic virus' 误配）。"""
    low = text.lower()
    best = (0, '', '')
    for name, (ictv, disp) in names.items():
        if len(name) < 12:
            continue
        c = low.count(name)
        if c and (c * len(name), name) > (best[0] * len(best[1]), best[1] if best[1] else ''):
            best = (c, name, (ictv, disp))
    if not best[1]:
        return ('', '')
    return best[2]


def caption_blocks(page):
    """返回 [(bbox, text)]：以 Fig/Figure N 开头的文本块（含紧随其后的正文块）。"""
    blocks = page.get_text('blocks')
    caps = []
    for i, b in enumerate(blocks):
        t = re.sub(r'\s+', ' ', b[4]).strip()
        if not CAP_RE.match(t):
            continue
        txt = t
        # 图注经常断成 2–3 个块，把后面不是新 Fig 的块并进来
        for j in range(i + 1, min(i + 3, len(blocks))):
            nt = re.sub(r'\s+', ' ', blocks[j][4]).strip()
            if not nt or CAP_RE.match(nt):
                break
            txt = txt + ' ' + nt
            if len(txt) > 700:
                break
        caps.append((fitz.Rect(b[:4]), txt[:700]))
    return caps


def nearest_caption(bbox, caps, page_rect):
    """图片 bbox → 图注：距离最近，且优先图片下方 220pt 内 / 上方 90pt 内。"""
    best, bestd = None, 1e9
    for cb, txt in caps:
        if cb.x0 > bbox.x1 or cb.x1 < bbox.x0:      # 水平不重叠则不可能是本图图注
            continue
        if cb.y0 >= bbox.y1 - 10:                    # 下方
            d = cb.y0 - bbox.y1
        elif cb.y1 <= bbox.y0 + 10:                  # 上方
            d = (bbox.y0 - cb.y1) + 120              # 上方稍微惩罚
        else:
            d = 0
        if d < bestd:
            best, bestd = txt, d
    if best is not None and bestd > 300:
        return ''
    return best or ''


def extract_pdf(pdf: Path, out_dir: Path, names: dict, max_images=40, sess_text=None) -> list:
    rows = []
    try:
        doc = fitz.open(pdf)
    except Exception as e:  # noqa: BLE001
        return [{'pdf': str(pdf), 'error': str(e)[:120]}]
    head = ''
    for i in range(min(3, doc.page_count)):
        head += doc[i].get_text()
    ictv, vname = guess_virus(head, names)
    seen = set()
    for pno in range(doc.page_count):
        page = doc[pno]
        caps = caption_blocks(page)
        infos = page.get_image_info(xrefs=True)
        for info in infos:
            xref = info.get('xref') or 0
            if not xref:
                continue
            w, h = info.get('width', 0), info.get('height', 0)
            if w < MIN_W or h < MIN_H or w * h < 180_000:
                continue
            if w / max(h, 1) > 4.2 or h / max(w, 1) > 4.2:
                continue
            try:
                im = doc.extract_image(xref)
            except Exception:
                continue
            raw = im.get('image') or b''
            if len(raw) < 12000:
                continue
            sha = hashlib.sha1(raw).hexdigest()
            if sha in seen:
                continue
            seen.add(sha)
            ext = (im.get('ext') or 'png').lower()
            if ext not in ('png', 'jpg', 'jpeg', 'webp', 'tiff', 'bmp'):
                ext = 'png'
            bbox = fitz.Rect(info['bbox'])
            cap = nearest_caption(bbox, caps, page.rect)
            dest = out_dir / ('%s_p%d_%s.%s' % (slug(pdf.stem, 26), pno + 1, sha[:10],
                                                 'jpg' if ext in ('jpeg', 'tiff', 'bmp') else ext))
            try:
                if dest.suffix == '.jpg' and ext != 'jpg':
                    Image.open(io.BytesIO(raw)).convert('RGB').save(dest, quality=92)
                else:
                    dest.write_bytes(raw)
            except Exception:
                continue
            st = img_stats(dest)
            sc = score_caption(cap)
            rows.append({
                'pdf': pdf.name, 'virus_guess': vname, 'virus_ictv_guess': ictv,
                'page': pno + 1, 'image_path': str(dest), 'bytes': len(raw),
                'w': w, 'h': h, 'sha1': sha, 'caption': cap,
                'caption_pos': sc['pos'], 'caption_part': sc['part'],
                'hard_neg': sc['hard_neg'], 'soft_neg': sc['soft_neg'],
                'symptom_hits': sc['pos_hits'],
                'is_symptom': is_symptom_caption(cap),
                'plant_ratio': st['plant_ratio'], 'white_ratio': st['white_ratio'],
                'colors': st['colors'], 'photo_like': bool(looks_like_photo(st)),
            })
            if len([r for r in rows if r.get('image_path')]) >= max_images:
                break
        if len([r for r in rows if r.get('image_path')]) >= max_images:
            break
    doc.close()
    return rows


def _worker(args):
    pdf, out_dir, max_images = args
    names = load_virus_names()
    try:
        rows = extract_pdf(Path(pdf), Path(out_dir), names, max_images=max_images)
    except Exception as e:  # noqa: BLE001
        rows = [{'pdf': Path(pdf).name, 'error': str(e)[:150]}]
    return rows


def run(pdf_dir: Path, tag: str, limit: int = 0, per_pdf: int = 25, seed: int = 0,
        workers: int = 1, resume: bool = False) -> dict:
    import multiprocessing as mp
    import time as _t

    out_dir = OUT / tag
    (out_dir / 'img').mkdir(parents=True, exist_ok=True)
    man = out_dir / 'manifest.jsonl'
    done = set()
    if resume and man.exists():
        with open(man, encoding='utf-8') as f:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if isinstance(r, dict) and r.get('pdf'):
                    done.add(r['pdf'])
        print('  resume: 已完成 %d 份' % len(done), flush=True)
    else:
        if man.exists():
            man.unlink()
    names = load_virus_names()
    pdfs = sorted(pdf_dir.glob('*.pdf'))
    if limit and limit < len(pdfs):
        random.seed(seed)
        pdfs = random.sample(pdfs, limit)
    pdfs = [p for p in pdfs if p.name not in done]
    print(' 待处理 %d 份 PDF，workers=%d' % (len(pdfs), workers), flush=True)
    n_img = n_sym = n_photo = 0
    t0 = _t.time()
    jobs = [(str(p), str(out_dir / 'img'), per_pdf) for p in pdfs]
    if workers <= 1:
        it = ((_worker(j), j) for j in jobs)
    else:
        pool = mp.Pool(workers, initializer=_init_worker)
        it = zip(pool.imap(_worker, jobs, chunksize=4), jobs)
    for k, (rows, _j) in enumerate(it, 1):
        for r in rows:
            append_jsonl(man, r)
            if r.get('image_path'):
                n_img += 1
                n_sym += bool(r.get('is_symptom'))
                n_photo += bool(r.get('photo_like'))
        if k % 50 == 0:
            el = _t.time() - t0
            print('  [%d/%d] imgs=%d sym=%d photo=%d %.0fs (%.1fs/篇)'
                  % (k, len(pdfs), n_img, n_sym, n_photo, el, el / k), flush=True)
    if workers > 1:
        pool.close()
        pool.join()
    summary = {'tag': tag, 'pdfs': len(pdfs), 'images': n_img, 'symptom_captions': n_sym,
               'photo_like': n_photo, 'seconds': round(_t.time() - t0, 1)}
    (out_dir / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                          encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return summary


def _init_worker():
    pass


if __name__ == '__main__':
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', default=str(ROOT / 'src/knowledge/literature_tracker/pubmed_records/scihub_pdfs'))
    ap.add_argument('--tag', default='pdf_scihub')
    ap.add_argument('--limit', type=int, default=30)
    ap.add_argument('--per-pdf', type=int, default=25)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--workers', type=int, default=1)
    ap.add_argument('--resume', action='store_true')
    a = ap.parse_args()
    run(Path(a.dir), a.tag, limit=a.limit, per_pdf=a.per_pdf, seed=a.seed,
        workers=a.workers, resume=a.resume)
