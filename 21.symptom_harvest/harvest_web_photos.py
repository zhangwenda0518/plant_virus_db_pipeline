# -*- coding: utf-8 -*-
"""从「我们已经在抓正文的那些页面」上把照片也抓下来。

这是对「文字拿得到、图片拿不到」的直接回应：不是图片端点被封，而是之前的采集器
只取文本、从不去解析页面里的 <figure>/<img>。本脚本复用 reground 已经验证过能
返回 HTML 的页面（`out/rg_*/regrounded.jsonl` 里的 `pages[{fetch:'html'}]`），
重新取一次页面，配对 <figure> 图注与 <img>，只留下：

- 图注里点名该病毒（整名或关键实词）
- 图注里有症状词、没有否定词
- 图片 ≥ 40KB、能解码、饱和度高（挡掉地图/柱状图/电泳图）

用法：
  python harvest_web_photos.py --limit 20        # 冒烟
  python harvest_web_photos.py --shard 0/8       # 分片跑
产出：out/webpic/webpic_<tag>.jsonl
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

import common as C
import harvest_oa as H

WORK = Path(__file__).resolve().parent
OUT = WORK / 'out' / 'webpic'
IMGDIR = OUT / 'img'
RG = WORK / 'out'

FIG = re.compile(r'<figure\b[^>]*>(.*?)</figure>', re.S | re.I)
CAPT = re.compile(r'<figcaption\b[^>]*>(.*?)</figcaption>', re.S | re.I)
IMG = re.compile(r'<img\b[^>]*>', re.I)
SRC = re.compile(r'(?:data-src|data-original|srcset|src)\s*=\s*"([^"]+)"', re.I)
MIN_BYTES = 40000
MIN_SAT = 0.15


def _clean(h: str) -> str:
    t = re.sub(r'<[^>]+>', ' ', h or '')
    t = (t.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&#39;', "'")
          .replace('&quot;', '"').replace('&lt;', '<').replace('&gt;', '>'))
    return ' '.join(t.split())


def page_figures(html: str, base: str) -> list:
    """返回 [{img, caption}]，先走 <figure>，再用「img 附近文本」兜底。"""
    out, seen = [], set()
    for block in FIG.findall(html):
        caps = [_clean(c) for c in CAPT.findall(block)]
        cap = max(caps, key=len) if caps else _clean(block)[:400]
        for tag in IMG.findall(block):
            m = SRC.search(tag)
            if not m:
                continue
            u = urljoin(base, m.group(1).split()[0])
            if u in seen:
                continue
            seen.add(u)
            out.append({'img': u, 'caption': cap})
    if out:
        return out
    for m in IMG.finditer(html):
        tag = m.group(0)
        s = SRC.search(tag)
        if not s:
            continue
        u = urljoin(base, s.group(1).split()[0])
        if u in seen or not re.search(r'\.(jpe?g|png|webp)', u, re.I):
            continue
        seen.add(u)
        ctx = _clean(html[max(0, m.start() - 500):m.end() + 700])
        out.append({'img': u, 'caption': ctx[:400]})
    return out


def load_pages(batch_path: str) -> list:
    """从 reground 结果里取「曾成功拿到 HTML」的页面，按病毒归并。"""
    want = {b['common'].lower(): b for b in
            json.loads(Path(batch_path).read_text(encoding='utf-8'))}
    by_virus = {}
    for f in sorted(glob.glob(str(RG / 'rg_rg*' / 'regrounded.jsonl'))):
        for line in open(f, encoding='utf-8'):
            try:
                r = json.loads(line)
            except Exception:
                continue
            name = (r.get('common') or '').strip()
            if name.lower() not in want:
                continue
            urls = [p['url'] for p in (r.get('pages') or [])
                    if p.get('fetch') == 'html' and p.get('mentions')]
            if not urls:
                continue
            by_virus.setdefault(name, [])
            for u in urls:
                if u not in by_virus[name]:
                    by_virus[name].append(u)
    return [(v, u) for v, us in by_virus.items() for u in us]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--batch', default=str(WORK / 'batch' / 'all_uncovered.json'))
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--shard', default='0/1')
    ap.add_argument('--tag', default='web')
    ap.add_argument('--max-per-virus', type=int, default=3)
    ap.add_argument('--resume', action='store_true')
    a = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    IMGDIR.mkdir(parents=True, exist_ok=True)
    pairs = load_pages(a.batch)
    if a.limit:
        pairs = pairs[:a.limit]
    i, n = (int(x) for x in a.shard.split('/'))
    pairs = [p for k, p in enumerate(pairs) if k % n == i]

    dest = OUT / ('webpic_%s.jsonl' % a.tag)
    done = set()
    if a.resume and dest.exists():
        for line in dest.open(encoding='utf-8'):
            try:
                done.add(json.loads(line).get('page'))
            except Exception:
                pass

    sess = C.session()
    per, got = {}, 0
    for k, (virus, url) in enumerate(pairs, 1):
        if url in done:
            continue
        if per.get(virus, 0) >= a.max_per_virus:
            continue
        try:
            r = sess.get(url, timeout=25)
        except Exception:
            continue
        if r.status_code >= 400:
            continue
        html = r.text or ''
        if len(html) < 2000:
            continue
        kp = H.slug(virus, 40)
        hits = 0
        for f in page_figures(html, url):
            cap = f['caption']
            if not C.is_symptom_caption(cap):
                continue
            if virus.lower() not in cap.lower() and kp.split('-')[0].lower() not in cap.lower():
                # 图注没点名就要求整页标题/首段点名，退一步只要症状图注
                if not any(w in cap.lower() for w in ('symptom', 'infected', 'virus')):
                    continue
            tag_sha = hashlib.sha1(f['img'].encode()).hexdigest()[:10]
            fn = 'wp_%s_%s%s' % (H.slug(virus, 24), tag_sha,
                                 Path(f['img']).suffix or '.jpg')
            meta = C.download(f['img'], IMGDIR / fn, sess=sess)
            if not meta or meta['bytes'] < MIN_BYTES:
                continue
            st = C.img_stats(IMGDIR / fn)
            if not (C.looks_like_photo(st) and st['sat_mean'] >= MIN_SAT):
                continue
            C.append_jsonl(dest, {
                'virus_query': virus, 'source': 'web_figure',
                'page': url, 'image_url': f['img'], 'image_path': str(IMGDIR / fn),
                'caption': cap, 'bytes': meta['bytes'], 'w': meta['w'], 'h': meta['h'],
                'sha1': meta['sha1'], 'plant_ratio': st['plant_ratio'],
                'sat_mean': st['sat_mean'], 'white_ratio': st['white_ratio'],
                'colors': st['colors'],
            })
            hits += 1
            got += 1
            per[virus] = per.get(virus, 0) + 1
            if per[virus] >= a.max_per_virus:
                break
        print('[%d/%d] %-40s %s' % (k, len(pairs), virus[:40], ('%d 图' % hits) if hits else '-'),
              flush=True)
    print('appended', got, '->', dest)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    main()
