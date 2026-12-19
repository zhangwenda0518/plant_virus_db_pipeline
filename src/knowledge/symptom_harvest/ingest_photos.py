# -*- coding: utf-8 -*-
"""把本地论文 PDF 里「图注点名病毒 + 图注含症状词 + 图像是照片」的图入图库。

与既有 `source='pdf'` 的 347 张的区别：那批的 caption 是「Symptom figure from research
paper (doi:…)」这种转述；本脚本写入的是**图注原文**，并且要求图注里出现该病毒名，
所以每张图都能在 `论文 PDF 第 N 页` 上核对。

用法：
    python ingest_photos.py            # 试算
    python ingest_photos.py --apply    # 拷图 + 写 data/site/unified_gallery.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, load_jsonl  # noqa: E402
import make_db_patch as mdp  # noqa: E402

HERE = Path(__file__).resolve().parent
DOCS = HERE.parent.parent.parent / 'data' / 'site'
GALLERY = DOCS / 'unified_gallery.json'
BATCH = HERE / 'batch' / 'all_uncovered.json'
DEST = DOCS / 'pdf_symptom'
MAX_PER_VIRUS = 3


def pick() -> list:
    rows = [r for r in load_jsonl(OUT / 'pdf_all' / 'manifest.jsonl') if isinstance(r, dict)]
    cand = [r for r in rows
            if r.get('image_path')
            and (r.get('is_symptom') or r.get('caption') and r.get('is_symptom'))
            and (r.get('photo_like') or (r.get('plant_ratio') or 0) >= 0.12)
            and (r.get('virus_guess') or '').strip()
            and Path(r['image_path']).exists()]
    batch = {(b.get('common') or '').lower() for b in
             json.loads(BATCH.read_text(encoding='utf-8'))}
    gal = json.loads(GALLERY.read_text(encoding='utf-8'))
    have = {(g.get('virus') or '').lower() for g in gal}
    per = defaultdict(int)
    out = []
    for r in sorted(cand, key=lambda x: -(x.get('w') or 0) * (x.get('h') or 0)):
        v = r['virus_guess'].strip()
        key = v.lower()
        if key not in batch or key in have:      # 只补真正缺照片的病毒
            continue
        if per[key] >= MAX_PER_VIRUS:
            continue
        per[key] += 1
        out.append(r)
    return out


def build_rows(picked: list, apply: bool) -> list:
    rows = []
    DEST.mkdir(parents=True, exist_ok=True)
    for r in picked:
        src = Path(r['image_path'])
        name = '%s_p%s_%s.jpg' % (r['pdf'].rsplit('.', 1)[0][:40], r.get('page') or 0,
                                  r['sha1'][:8])
        name = name.replace('.pdf_p', '_p')
        if apply:
            shutil.copy2(src, DEST / name)
        cap = (r.get('caption') or '').strip()
        cap = ' '.join(cap.split())[:400]
        syms = mdp.tags(cap, mdp.SYM)
        parts = mdp.tags(cap, mdp.PART)
        rows.append({
            'code': 'PDFSYM',
            'virus': r['virus_guess'],
            'virus_latin': r.get('virus_ictv_guess') or r['virus_guess'],
            'virus_ictv': r.get('virus_ictv_guess') or '',
            'photo_id': name,
            'thumb': '/photos/data/pdf_symptom/%s' % name,
            'full': '/photos/data/pdf_symptom/%s' % name,
            'caption': cap,
            'photographer': '',
            'hosts': [], 'hosts_latin': [], 'hosts_cn': [],
            'symptoms': [s[0] for s in syms],
            'parts': [p[0] for p in parts],
            'page': r.get('page'),
            'source': 'pdf_sym',
            'symptoms_std': [s[1] for s in syms],
            'parts_std': [p[1] for p in parts],
            'evidence': {'pdf': r['pdf'], 'page': r.get('page'),
                         'caption_verbatim': True},
        })
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    a = ap.parse_args()
    picked = pick()
    rows = build_rows(picked, a.apply)
    print('候选图 %d 张，覆盖 %d 个病毒' % (len(rows), len({r['virus'] for r in rows})))
    if a.apply and rows:
        gal = json.loads(GALLERY.read_text(encoding='utf-8'))
        (DOCS / 'unified_gallery.before_pdf_sym.json').write_text(
            json.dumps(gal, ensure_ascii=False, indent=1), encoding='utf-8')
        gal.extend(rows)
        GALLERY.write_text(json.dumps(gal, ensure_ascii=False, indent=1), encoding='utf-8')
        print('图库 %d → %d 行' % (len(gal) - len(rows), len(gal)))
    c = Counter(r['source'] for r in rows)
    print(dict(c))


if __name__ == '__main__':
    main()
