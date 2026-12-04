# -*- coding: utf-8 -*-
"""从开放获取期刊（PLOS / Frontiers）抓「症状照片」。

为什么单独一条通道：这两家的图片二进制端点是通的（`journals.plos.org/.../image?id=`
与 `frontiersin.org/.../xml-images/*.webp` 都返回 200），而 PMC / ScienceDirect /
Wiley / APS 的图片端点普遍 403/404——这正是「文本拿得到、图片拿不到」的根源。
两家都是 CC BY，图片可直接复用。

用法：
  python run_oa.py --limit 12            # 冒烟
  python run_oa.py --shard 0/8           # 八分片跑全量
产出：out/oa/oa_<tag>.jsonl（每图一行，schema 与 run_pilot 一致）
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import common as C
import harvest_oa as H

WORK = Path(__file__).resolve().parent
OUT = WORK / 'out' / 'oa'
IMGDIR = OUT / 'img'


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--batch', default=str(WORK / 'batch' / 'all_uncovered.json'))
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--shard', default='0/1')
    ap.add_argument('--tag', default='oa')
    ap.add_argument('--max-figs', type=int, default=4)
    ap.add_argument('--resume', action='store_true')
    a = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    IMGDIR.mkdir(parents=True, exist_ok=True)
    rows = json.loads(Path(a.batch).read_text(encoding='utf-8'))
    if a.limit:
        rows = rows[:a.limit]
    i, n = (int(x) for x in a.shard.split('/'))
    rows = [r for k, r in enumerate(rows) if k % n == i]

    dest = OUT / ('oa_%s.jsonl' % a.tag)
    done = set()
    if a.resume and dest.exists():
        for line in dest.open(encoding='utf-8'):
            try:
                done.add((json.loads(line).get('virus_query') or '').lower())
            except Exception:
                pass
    sess = C.session()
    got = 0
    for k, r in enumerate(rows, 1):
        name = (r.get('common') or '').strip()
        ictv = (r.get('ictv') or '').strip()
        if not name or name.lower() in done:
            continue
        parts = (('plos', H.harvest_plos(name, ictv, IMGDIR, a.max_figs, a.max_figs,
                                        sess=sess)),
                 ('frontiers', H.harvest_frontiers(name, ictv, IMGDIR, a.max_figs,
                                                   a.max_figs, sess=sess)))
        hit = 0
        for src, out in parts:
            for row in (out or []):
                if not row.get('image_path'):
                    continue
                C.append_jsonl(dest, row)
                hit += 1
        got += hit
        print('[%d/%d] %-46s %s' % (k, len(rows), name[:46],
                                    ('%d 图' % hit) if hit else '无'), flush=True)
    print('rows appended', got, '->', dest)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    main()
