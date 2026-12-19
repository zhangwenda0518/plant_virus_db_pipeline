# -*- coding: utf-8 -*-
"""把 PLOS / Frontiers 两家的「图注点名病毒 + 图注含症状词 + 图像是照片」的图入图库。

这两家是 CC BY，且图片端点是通的（PMC/ScienceDirect/Wiley/APS 的图片 403/404），
所以这是「照片拿不到」这个问题的唯一可规模化解法之一。

用法：
    python ingest_oa.py            # 试算
    python ingest_oa.py --apply    # 拷图 + 写 data/site/unified_gallery.json
"""
from __future__ import annotations

import argparse
import re
import json
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import OUT, load_jsonl  # noqa: E402
import make_db_patch as mdp  # noqa: E402

DOCS = HERE.parent.parent.parent / 'data' / 'site'
GALLERY = DOCS / 'unified_gallery.json'
BATCH = HERE / 'batch' / 'all_uncovered.json'
DEST = DOCS / 'oa_symptom'
MAX_PER_VIRUS = 3
MIN_SAT = 0.18      # 卫星图/柱状图/质粒图的饱和度都很低（<=0.08）
# 图注里出现这些词基本是地图/进化树/电泳/流程图，不是症状照片
CAP_NOISE = re.compile(
    r"\b(?:map|maps|distribution|phylogen|cladogram|alignment|electrophor|gel|"
    r"southern|northern|blot|diagram|schematic|pathway|bar chart|graph|heatmap|"
    r"index|score|structure of)\b", re.I)
# 文章主角是别的病原（真菌/细菌/线虫）时，图不能算到这个病毒头上
OTHER_PATH = re.compile(
    r"\b(?:Colletotrichum|Dickeya|Rhizoctonia|Phytophthora|Fusarium|Xanthomonas|"
    r"Pseudomonas|phytoplasma|bacteri|fungal|fungus|nematode|thrips)\b", re.I)


def _name_in_caption(name: str, cap: str) -> bool:
    """图注里是否点名了这个病毒（整名，或去掉 virus/viroid 尾缀后的关键词）。"""
    lo = ' ' + ' '.join(cap.lower().split()) + ' '
    nm = ' '.join(name.lower().split())
    if nm in lo:
        return True
    kp = nm.replace(' viroid', '').replace(' virus', '').strip()
    return len(kp.split()) >= 2 and kp in lo


def pick() -> list:
    rows = []
    for f in sorted((OUT / 'oa').glob('oa_*.jsonl')):
        if 'smoke' in f.name:
            continue
        rows.extend(load_jsonl(f))
    # 一篇文章常被多个查询命中（综述/大论文），图到底属于哪个病毒必须另有证据：
    #   (a) 该文章只有一个待补病毒  → 直接归属
    #   (b) 图注点名其中某个病毒    → 归属被点名的
    #   (c) 标题只点名其中一个      → 归属该病毒（论文主角）
    per_doi = defaultdict(set)
    for r in rows:
        d = (r.get('article_doi') or '').strip()
        v = (r.get('virus_query') or '').strip()
        if d and v:
            per_doi[d].add(v)
    cand = []
    for r in rows:
        if not (r.get('image_path') and Path(r['image_path']).exists()):
            continue
        if not (r.get('photo_like') and (r.get('sat_mean') or 0) >= MIN_SAT):
            continue
        v = (r.get('virus_query') or '').strip()
        if not v:
            continue
        cap, tit = r.get('caption') or '', r.get('article_title') or ''
        if CAP_NOISE.search(cap) or OTHER_PATH.search(cap) or OTHER_PATH.search(tit):
            continue
        vs = per_doi.get((r.get('article_doi') or '').strip(), {v})
        if len(vs) > 1 and not (_name_in_caption(v, cap) or _name_in_caption(v, tit)):
            continue
        r['_how'] = 'single' if len(vs) == 1 else 'named'
        cand.append(r)
    batch = {(b.get('common') or '').lower(): b for b in
             json.loads(BATCH.read_text(encoding='utf-8'))}
    gal = json.loads(GALLERY.read_text(encoding='utf-8'))
    have = {(g.get('virus') or '').lower() for g in gal}
    per = defaultdict(int)
    out = []
    for r in sorted(cand, key=lambda x: -(x.get('plant_ratio') or 0)):
        key = r['virus_query'].strip().lower()
        if key not in batch or key in have:
            continue
        if per[key] >= MAX_PER_VIRUS:
            continue
        per[key] += 1
        out.append(r)
    return out


def build_rows(picked: list, apply: bool) -> list:
    rows = []
    DEST.mkdir(parents=True, exist_ok=True)
    batch = {(b.get('common') or '').lower(): b for b in
             json.loads(BATCH.read_text(encoding='utf-8'))}
    for r in picked:
        src = Path(r['image_path'])
        ext = src.suffix or '.png'
        name = 'oa_%s_%s%s' % (r.get('source') or 'oa', (r.get('sha1') or '')[:10], ext)
        if apply:
            shutil.copy2(src, DEST / name)
        cap = ' '.join((r.get('caption') or '').split())[:400]
        syms = mdp.tags(cap, mdp.SYM)
        parts = mdp.tags(cap, mdp.PART)
        b = batch.get(r['virus_query'].strip().lower()) or {}
        ictv = b.get('ictv') or ''
        rows.append({
            'code': 'OASYMP',
            'virus': r['virus_query'].strip(),
            'virus_latin': ictv or r['virus_query'].strip(),
            'virus_ictv': ictv,
            'photo_id': name,
            'thumb': '/photos/data/oa_symptom/%s' % name,
            'full': '/photos/data/oa_symptom/%s' % name,
            'caption': cap,
            'photographer': '',
            'hosts': [], 'hosts_latin': [], 'hosts_cn': [],
            'symptoms': [s[0] for s in syms],
            'parts': [p[0] for p in parts],
            'page': r.get('source_page') or '',
            'source': 'oa_photo',
            'symptoms_std': [s[1] for s in syms],
            'parts_std': [p[1] for p in parts],
            'license': r.get('license') or '',
            'evidence': {'article': r.get('article_doi') or '',
                         'figure': r.get('fig_id') or '',
                         'image_url': r.get('image_url') or '',
                         'caption_verbatim': True},
        })
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    a = ap.parse_args()
    rows = build_rows(pick(), a.apply)
    print('候选图 %d 张，覆盖 %d 个病毒' % (len(rows), len({r['virus'] for r in rows})))
    if a.apply and rows:
        gal = json.loads(GALLERY.read_text(encoding='utf-8'))
        (DOCS / 'unified_gallery.before_oa.json').write_text(
            json.dumps(gal, ensure_ascii=False, indent=1), encoding='utf-8')
        gal.extend(rows)
        GALLERY.write_text(json.dumps(gal, ensure_ascii=False, indent=1), encoding='utf-8')
        print('图库 %d → %d 行' % (len(gal) - len(rows), len(gal)))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    main()
