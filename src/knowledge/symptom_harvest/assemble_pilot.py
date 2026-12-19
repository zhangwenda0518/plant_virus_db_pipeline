# -*- coding: utf-8 -*-
"""把各通道的产出汇总成一个可人工验收的小样包。

输入：
  out/pdf_all/manifest.jsonl       本地 3,799 篇 PDF 里抽出的图 + 图注
  out/sym_*/symptoms.jsonl         DeepSeek 检索得到的症状句
  out/dpv_text/dpv_symptoms.jsonl  DPV 说明书里的 Host Range and Symptomatology 原文
输出：
  out/pilot/photos/*.jpg           入选图片
  out/pilot/photo_manifest.jsonl   每图一条（virus/caption/来源/pdf）
  out/pilot/symptoms.jsonl         每病毒一条（症状中文标签 + 英文原句 + 来源）
  out/pilot/report.md              统计与说明
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import append_jsonl, load_jsonl  # noqa: E402

OUT = Path(__file__).resolve().parent / 'out'

# 症状英文词 → 中文标准词（与 symptom_table.symptoms_std 风格一致）
CN = {
    'mosaic': '花叶', 'mottl': '斑驳', 'chloros': '褪绿', 'yellow': '黄化',
    'necro': '坏死', 'stunt': '矮缩', 'curl': '卷叶', 'ringspot': '环斑',
    'ring spot': '环斑', 'vein clearing': '脉明', 'vein banding': '脉带',
    'distort': '畸形', 'wrinkl': '皱缩', 'blister': '疱斑', 'streak': '条纹',
    'wilt': '萎蔫', 'bronz': '古铜化', 'enation': '耳突', 'bunchy': '束顶',
    'shoestring': '线叶', 'fern leaf': '蕨叶', 'oak leaf': '栎叶', 'gall': '虫瘿',
    'pucker': '皱叶', 'rugos': '粗糙', 'malformation': '畸形', 'decline': '衰退',
    'dieback': '回枯', 'spot': '斑点', 'lesion': '病斑', 'symptom': '症状',
    'mottle': '斑驳', 'vein': '叶脉',
}


def cn_labels(text: str) -> list:
    low = (text or '').lower()
    out = []
    for k, v in CN.items():
        if k in low and v not in out:
            out.append(v)
    return out[:6]


def g(t, n):
    return (str(t or '')[:n]).strip()


def load_best_symptoms():
    """合并所有 sym_* 产出（后跑覆盖先跑），这样分几批检索也能汇到一起。"""
    merged = {}
    for p in sorted(OUT.glob('sym_*/symptoms.jsonl'), key=lambda x: x.stat().st_mtime):
        for r in load_jsonl(p):
            if isinstance(r, dict) and r.get('common'):
                merged[r['common'].lower().replace('-', ' ').strip()] = r
    return list(merged.values())


def build(tag, viruses: list, per_virus: int = 6, copied=True) -> dict:
    d = OUT / tag
    ph = d / 'photos'
    if d.exists():
        shutil.rmtree(d)
    ph.mkdir(parents=True)
    pdf_rows = [r for r in load_jsonl(OUT / 'pdf_all/manifest.jsonl')
                if isinstance(r, dict) and r.get('image_path')]
    sym_rows = load_best_symptoms()
    dpv_rows = [r for r in load_jsonl(OUT / 'dpv_text/dpv_symptoms.jsonl') if not r.get('error')]

    def norm(s):
        return (s or '').lower().replace('-', ' ').strip()

    by_virus = {}
    for r in pdf_rows:
        v = norm(r.get('virus_guess'))
        if not v:
            continue
        by_virus.setdefault(v, []).append(r)

    sym_idx = {norm(r.get('common')): r for r in sym_rows}
    dpv_idx = {norm(r.get('virus')): r for r in dpv_rows}

    photo_man, sym_out = [], []
    n_photo = 0
    for v in viruses:
        key = norm(v)
        cands = by_virus.get(key, [])
        # 图级质量闸：像照片（绿像素/色彩数）才要，否则会混进电泳图、世界地图、柱状图
        cands = [r for r in cands
                 if r.get('caption') and (r.get('photo_like') or (r.get('plant_ratio') or 0) >= 0.12)]
        # 排序：症状图注 > 照片感强 > 图注长
        cands.sort(key=lambda r: (not r.get('is_symptom'), -(r.get('plant_ratio') or 0),
                                  -len(r.get('caption') or '')))
        picked = cands[:per_virus]
        for j, r in enumerate(picked, 1):
            src = Path(r['image_path'])
            if not src.exists():
                continue
            dest = ph / ('%s_%02d%s' % (key.replace(' ', '_')[:40], j, src.suffix))
            if copied:
                shutil.copy2(src, dest)
            n_photo += 1
            photo_man.append({
                'virus': v, 'image_path': str(dest), 'caption': r.get('caption'),
                'symptoms_cn': cn_labels(r.get('caption') or ''),
                'is_symptom_caption': r.get('is_symptom'), 'photo_like': r.get('photo_like'),
                'plant_ratio': r.get('plant_ratio'), 'page': r.get('page'),
                'pdf': r.get('pdf'), 'source': 'local_pdf', 'license': '论文版权（内部使用）',
            })
        s = sym_idx.get(key) or {}
        dv = dpv_idx.get(key) or {}
        texts = list(s.get('symptom_sentences') or [])
        if dv.get('symptom_text'):
            texts.append('[DPV datasheet] ' + dv['symptom_text'][:1200])
        sym_out.append({
            'virus': v,
            'ictv': s.get('ictv') or dv.get('virus') or '',
            'symptoms_cn': cn_labels(' '.join(texts) or v),
            'symptom_sentences': texts[:12],
            'n_sentences': len(texts),
            'n_photos': len(picked),
            'sources': s.get('sources', [])[:6],
            'dpv_no': dv.get('dpv_no', ''),
            'dpv_family': dv.get('family', ''),
        })
    for r in photo_man:
        append_jsonl(d / 'photo_manifest.jsonl', r)
    for r in sym_out:
        append_jsonl(d / 'symptoms.jsonl', r)
    summary = {'tag': tag, 'viruses': len(viruses), 'photos': n_photo,
               'viruses_with_photos': sum(1 for r in sym_out if r['n_photos']),
               'viruses_with_symptoms': sum(1 for r in sym_out if r['n_sentences'])}
    (d / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                    encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return summary


if __name__ == '__main__':
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', default='pilot')
    ap.add_argument('--viruses', required=True, help='"A|B|C"')
    ap.add_argument('--per-virus', type=int, default=6)
    a = ap.parse_args()
    build(a.tag, [v.strip() for v in a.viruses.split('|') if v.strip()],
          per_virus=a.per_virus)
