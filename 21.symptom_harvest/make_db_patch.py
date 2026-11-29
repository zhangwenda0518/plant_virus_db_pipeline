# -*- coding: utf-8 -*-
"""把小样包转成可以直接并进 docs/data 的两张表（schema 与线上一致）。

输出 out/pilot/patch/：
  unified_gallery_patch.json   图片记录（额外带 local_file 指向拷贝进 docs/data 的图）
  symptom_table_patch.json     症状描述记录
  merge_report.json            条数统计
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_jsonl  # noqa: E402

ROOT = Path(r'D:\桌面\C-host_classify\plant_virus_db_pipeline')
OUT = Path(__file__).resolve().parent / 'out'
DEST_DIR = ROOT / 'docs/data/pdf_symptom'
REL_DIR = 'data/pdf_symptom'

# (英文词干, 标准英文名, 中文)
SYM = [
    ('mosaic', 'mosaic', '花叶'), ('mottl', 'mottle', '斑驳'), ('chloros', 'chlorosis', '褪绿'),
    ('yellow', 'yellowing', '黄化'), ('necro', 'necrosis', '坏死'), ('stunt', 'stunting', '矮缩'),
    ('curl', 'leaf curl', '卷叶'), ('ring spot', 'ringspot', '环斑'), ('ringspot', 'ringspot', '环斑'),
    ('vein clearing', 'vein clearing', '脉明'), ('vein banding', 'vein banding', '脉带'),
    ('distort', 'distortion', '畸形'), ('wrinkl', 'wrinkling', '皱缩'), ('blister', 'blistering', '疱斑'),
    ('streak', 'streak', '条纹'), ('wilt', 'wilt', '萎蔫'), ('bronz', 'bronzing', '古铜化'),
    ('enation', 'enation', '耳突'), ('bunchy', 'bunchy top', '束顶'), ('shoestring', 'shoestring', '线叶'),
    ('fern leaf', 'fern leaf', '蕨叶'), ('oak leaf', 'oak leaf', '栎叶'), ('gall', 'gall', '虫瘿'),
    ('pucker', 'puckering', '皱叶'), ('rugos', 'rugose', '粗糙'), ('malformation', 'malformation', '畸形'),
    ('decline', 'decline', '衰退'), ('dieback', 'dieback', '回枯'), ('lesion', 'lesion', '病斑'),
    ('spot', 'spot', '斑点'),
]
PART = [
    ('leaf', 'leaf', '叶'), ('fruit', 'fruit', '果'), ('tuber', 'tuber', '块茎'),
    ('shoot', 'shoot', '新梢'), ('stem', 'stem', '茎'), ('root', 'root', '根'),
    ('pod', 'pod', '荚'), ('seed', 'seed', '种子'), ('seedling', 'seedling', '苗'),
    ('vine', 'vine', '藤'), ('tree', 'tree', '树'), ('canopy', 'canopy', '冠层'),
    ('field', 'field', '田间'), ('bulb', 'bulb', '鳞茎'), ('petiole', 'petiole', '叶柄'),
    ('berry', 'berry', '浆果'), ('flower', 'flower', '花'), ('panicle', 'panicle', '穗'),
    ('cob', 'cob', '穗'),
]


def tags(text: str, table):
    low = (text or '').lower()
    done, done_cn, out = set(), set(), []
    for stem, en, cn in table:
        if stem in low and en not in done and cn not in done_cn:
            done.add(en)
            done_cn.add(cn)
            out.append((en, cn))
    return out


def symptom_std(syms) -> str:
    return '; '.join('%s %s' % (cn, en) for en, cn in syms)


def part_std(parts) -> str:
    return '; '.join('%s %s' % (cn, en) for en, cn in parts)


def slug(s: str) -> str:
    return re.sub(r'[^a-z0-9]+', '_', (s or '').lower()).strip('_')


def main(tag='pilot'):
    d = OUT / tag
    photos = load_jsonl(d / 'photo_manifest.jsonl')
    syms = load_jsonl(d / 'symptoms.jsonl')
    patch_dir = d / 'patch'
    patch_dir.mkdir(parents=True, exist_ok=True)
    DEST_DIR.mkdir(parents=True, exist_ok=True)

    gal = []
    for i, r in enumerate(photos):
        src = Path(r['image_path'])
        if not src.exists():
            continue
        name = '%s_%02d%s' % (slug(r.get('virus') or 'virus'), i, src.suffix)
        dst = DEST_DIR / name
        if not dst.exists():
            shutil.copy2(src, dst)
        cap = r.get('caption') or ''
        sy = tags(cap, SYM)
        pa = tags(cap, PART)
        gal.append({
            'code': '',
            'virus': r.get('virus') or '',
            'virus_latin': r.get('virus') or '',
            'virus_ictv': r.get('virus_ictv') or '',
            'photo_id': name.rsplit('.', 1)[0],
            'thumb': '%s/%s' % (REL_DIR, name),
            'full': '%s/%s' % (REL_DIR, name),
            'caption': cap,
            'photographer': '',
            'hosts': [], 'hosts_latin': [], 'hosts_cn': [],
            'symptoms': [en for en, _ in sy],
            'parts': [en for en, _ in pa],
            'page': '',
            'source': 'PDF-lit',
            'symptoms_std': symptom_std(sy),
            'parts_std': part_std(pa),
            'pdf': r.get('pdf') or '',
        })

    stab = []
    for i, r in enumerate(syms):
        text = ' '.join(r.get('symptom_sentences') or [])
        sy = tags(text, SYM)
        pa = tags(text, PART)
        src = 'deepseek' if r.get('n_sentences') else ''
        if r.get('dpv_no'):
            src = (src + '+dpv').strip('+')
        stab.append({
            'source': src or 'deepseek',
            'entry': str(i + 1),
            'virus': r.get('virus') or '',
            'host_cn': '', 'host_latin': '',
            'family': r.get('dpv_family') or '',
            'symptoms': symptom_std(sy),
            'parts': part_std(pa),
            'symptoms_std': symptom_std(sy),
            'parts_std': part_std(pa),
            'n_sentences': r.get('n_sentences') or 0,
            'n_photos': r.get('n_photos') or 0,
            'evidence': (r.get('symptom_sentences') or [])[:6],
        })

    (patch_dir / 'unified_gallery_patch.json').write_text(
        json.dumps(gal, ensure_ascii=False, indent=1), encoding='utf-8')
    (patch_dir / 'symptom_table_patch.json').write_text(
        json.dumps(stab, ensure_ascii=False, indent=1), encoding='utf-8')
    rep = {'photos': len(gal), 'viruses_with_photo': len({g['virus'] for g in gal}),
           'symptom_rows': len(stab),
           'viruses_with_symptom': len({s['virus'] for s in stab if s['n_sentences']}),
           'image_dir': str(DEST_DIR)}
    (patch_dir / 'merge_report.json').write_text(
        json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(rep, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main(*(sys.argv[1:2] or ['pilot']))
