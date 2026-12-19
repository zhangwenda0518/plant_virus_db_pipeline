# -*- coding: utf-8 -*-
"""小样跑批：给定病毒清单，跑 PLOS + Frontiers 两条 OA 通道，写 manifest。

用法:
  python run_pilot.py --auto 20 --tag pilot20
  python run_pilot.py --viruses "Tobacco mosaic virus|Tomato spotted wilt virus" --tag smoke
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, append_jsonl, load_jsonl, session  # noqa: E402
from harvest_oa import harvest_frontiers, harvest_plos  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent.parent
UNCOVERED = ROOT / '_probe' / 'uncovered_with_names.json'


def auto_pick(n: int) -> list:
    """从"既无照片又无症状描述"的物种里挑，优先研究热度高、名字干净的。"""
    rows = json.loads(UNCOVERED.read_text(encoding='utf-8'))
    picked, seen = [], set()
    for score, ictv, common in rows:
        name = (common or ictv).strip()
        if not name or '[' in name or 'isolate' in name.lower():
            continue
        if not re.search(r'virus', name, re.I):
            continue
        key = re.sub(r'[^a-z]', '', name.lower())[:28]
        if key in seen:
            continue
        seen.add(key)
        picked.append((name, ictv))
        if len(picked) >= n:
            break
    return picked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--auto', type=int, default=0)
    ap.add_argument('--viruses', default='')
    ap.add_argument('--tag', default='pilot')
    ap.add_argument('--per-source-images', type=int, default=8)
    args = ap.parse_args()

    if args.viruses:
        targets = []
        for part in args.viruses.split('|'):
            part = part.strip()
            if part:
                targets.append((part, ''))
    else:
        targets = auto_pick(args.auto or 20)

    out_dir = OUT / args.tag
    img_dir = out_dir / 'img'
    img_dir.mkdir(parents=True, exist_ok=True)
    manifest = out_dir / 'manifest.jsonl'
    manifest.write_text('', encoding='utf-8')

    sess = session()
    t0 = time.time()
    total_rows, total_img = 0, 0
    per_virus = {}

    for i, (virus, ictv) in enumerate(targets, 1):
        print('\n[%d/%d] %s' % (i, len(targets), virus))
        before = total_img
        rows = []
        for fn, tag in ((harvest_plos, 'plos'), (harvest_frontiers, 'frontiers')):
            try:
                r = fn(virus, ictv, img_dir, max_images=args.per_source_images, sess=sess)
                got = sum(1 for x in r if x['image_path'])
                print('   %-9s figs=%d imgs=%d' % (tag, len(r), got))
                rows.extend(r)
            except Exception as e:  # noqa: BLE001
                print('   %-9s EXC %s' % (tag, str(e)[:120]))
                traceback.print_exc(limit=2)
        append_jsonl(manifest, rows)
        total_rows += len(rows)
        total_img += sum(1 for x in rows if x['image_path'])
        per_virus[virus] = len([x for x in rows if x['image_path']])
        print('   -> +%d images (累计 %d)' % (total_img - before, total_img))

    dt = time.time() - t0
    summary = {
        'tag': args.tag, 'viruses': len(targets), 'rows': total_rows,
        'images': total_img, 'seconds': round(dt, 1),
        'per_virus': per_virus,
        'captions_with_symptom_words': sum(1 for r in load_jsonl(manifest) if r['caption_pos'] >= 2),
        'plant_like': sum(1 for r in load_jsonl(manifest) if r['plant_ratio'] >= 0.08),
    }
    (out_dir / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                          encoding='utf-8')
    print('\n=== %s: %d viruses, %d images, %d rows, %.1fs'
          % (args.tag, len(targets), total_img, total_rows, dt))
    print(json.dumps({k: v for k, v in summary.items() if k != 'per_virus'},
                     ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
