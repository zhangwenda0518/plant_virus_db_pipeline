# -*- coding: utf-8 -*-
"""实测「同一篇文章：正文能抓、图片抓不到」，为报告留下当次证据。

对每个目标做两件事：
  1. 抓正文（HTML 或 PDF）—— 记录成败与字符数
  2. 抓图片二进制 —— 记录状态码 / 错误
用法：python probe_images.py   → out/probe_images.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import common as C

TARGETS = [
    # (说明, 正文 URL, 图片 URL)
    ('PMC 文章正文 vs bin 图', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC7000000/',
     'https://pmc.ncbi.nlm.nih.gov/articles/PMC7000000/bin/gr1.jpg'),
    ('EuropePMC 全文 vs 图片', 'https://www.ebi.ac.uk/europepmc/webservices/rest/PMC7000000/fullTextXML',
     'https://europepmc.org/articles/PMC7000000/bin/gr1.jpg'),
    ('APS Plant Disease 页面 vs 图', 'https://www.apsnet.org/publications/plantdisease/2013/November/Pages/97_11_1516.2.aspx',
     'https://www.apsnet.org/publications/plantdisease/2013/November/PublishingImages/97_11_1516f1.jpg'),
    ('ScienceDirect 主题页 vs 图', 'https://www.sciencedirect.com/topics/agricultural-and-biological-sciences/cassava-mosaic-virus',
     'https://ars.els-cdn.com/content/image/1-s2.0-S0042683508001234-gr1.jpg'),
    ('Wiley PDF vs 图', 'https://onlinelibrary.wiley.com/doi/pdfdirect/10.1111/j.1365-3059.2000.00466.x',
     'https://onlinelibrary.wiley.com/cms/asset/1.jpg'),
    ('PLOS 正文 vs 图（对照组）', 'https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0227669',
     'https://journals.plos.org/plosone/article/figure/image?size=inline&id=10.1371/journal.pone.0227669.g001'),
    ('Frontiers 正文 vs 图（对照组）', 'https://www.frontiersin.org/articles/10.3389/fpls.2018.01098/full',
     'https://www.frontiersin.org/files/Articles/382267/fpls-09-01098-HTML/image_m/fpls-09-01098-g001.jpg'),
]


def one(sess, text_url: str, img_url: str) -> dict:
    out = {'text': {}, 'image': {}}
    try:
        r = sess.get(text_url, timeout=30)
        out['text'] = {'status': r.status_code, 'chars': len(r.content or b'')}
    except Exception as e:
        out['text'] = {'status': 0, 'error': str(e)[:80]}
    try:
        r = sess.get(img_url, timeout=30)
        body = r.content or b''
        out['image'] = {'status': r.status_code, 'bytes': len(body),
                        'ctype': (r.headers.get('content-type') or '')[:40]}
    except Exception as e:
        out['image'] = {'status': 0, 'error': str(e)[:80]}
    return out


def main() -> None:
    sess = C.session()
    rows = []
    for label, tu, iu in TARGETS:
        r = one(sess, tu, iu)
        r.update({'label': label, 'text_url': tu, 'image_url': iu})
        rows.append(r)
        print('%-34s text=%s/%s  image=%s/%s' % (
            label, r['text'].get('status'), r['text'].get('chars'),
            r['image'].get('status'), r['image'].get('bytes')), flush=True)
    p = Path(__file__).resolve().parent / 'out' / 'probe_images.json'
    p.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    print('->', p)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    main()
