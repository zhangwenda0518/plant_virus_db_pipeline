# -*- coding: utf-8 -*-
"""共用地基：带 TLS 伪装的 HTTP、图片下载与校验、植物图判别、症状关键词打分。

背景：本机 requests/urllib3 的 TLS 指纹会被部分站点直接重置(10054)，
换 curl_cffi impersonate="chrome" 后同一 URL 稳定 200。所有抓取都走这里。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

try:
    from curl_cffi import requests as _creq
except Exception:  # pragma: no cover
    _creq = None

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36')

# 症状表型词：图注里必须出现至少一个，否则不可能是"症状照片"
SYMPTOM_WORDS = [
    'symptom', 'mosaic', 'mottle', 'mottling', 'chloros', 'chlorotic', 'yellowing',
    'necrotic', 'necrosis', 'stunt', 'curl', 'curling', 'ringspot', 'ring spot',
    'vein clearing', 'vein banding', 'vein yellowing', 'vein necrosis', 'distort',
    'wrinkl', 'blister', 'streak', 'wilt', 'bronz', 'enation', 'bunchy', 'bunch top',
    'shoestring', 'fern leaf', 'oak leaf', 'gall', 'puckering', 'rugos', 'malformation',
    'decline', 'dieback', 'spots', 'lesion',
]
# 寄主/部位词：证明这张图讲的是"植株上的表现"，不是分子实验
HOST_PART_WORDS = [
    'leaf', 'leaves', 'leaflet', 'plant', 'fruit', 'tuber', 'shoot', 'stem', 'root',
    'pod', 'seed', 'seedling', 'vine', 'tree', 'canopy', 'field', 'host', 'bulb',
    'petiole', 'truss', 'berry', 'head', 'cob', 'panicle', 'flower',
]
# 分子实验/图表信号：命中硬负词 → 直接判负；软负词命中过多也判负
HARD_NEG = [
    'blot', 'electrophores', 'agarose', 'sds-page', 'polyacrylamide',
    'alignment', 'phylogram', 'phylogen', 'neighbor-joining', 'unrooted',
    'schematic', 'model representing', 'diagram', 'workflow', 'flow chart',
    'ultrastructure', 'table', 'bar chart', 'graph showing', 'heat map', 'heatmap',
    'curve', 'fold change', 'principal component', 'box plot', 'scatter',
    'electron micrograph', 'electron microscop', 'particle morphology',
    'crystal structure', 'karyotype', 'survival',
]
SOFT_NEG = [
    'diversity', 'rt-pcr', 'qpcr', 'pcr', 'elisa', 'serolog', 'antiserum',
    'expression', 'accumulation', 'levels of', 'content', 'concentration',
    'transcript', 'protein', 'gene', 'genome', 'nucleotide', 'sequence',
    'quantification', 'primer', 'plasmid', 'construct', 'vector', 'inoculum',
    'axis', 'correlation', 'regression', 'tissue', 'cell',
]


# --------------------------------------------------------------------------- HTTP
def session():
    if _creq is None:
        raise RuntimeError('curl_cffi missing: pip install curl_cffi')
    return _creq.Session(impersonate='chrome')


def get(url: str, tries: int = 3, timeout: int = 60, sess=None, allow_404: bool = True):
    """GET with Chrome TLS fingerprint + exponential backoff. Returns response or None."""
    own = sess is None
    s = sess or session()
    last = None
    for i in range(tries):
        try:
            r = s.get(url, timeout=timeout, allow_redirects=True)
            if r.status_code == 200:
                return r
            if r.status_code == 404 and allow_404:
                return r
            last = r.status_code
        except Exception as e:  # noqa: BLE001
            last = str(e)[:120]
        time.sleep(0.6 * (i + 1))
    if own:
        try:
            s.close()
        except Exception:
            pass
    print('    ! GET fail %s (%s)' % (url[:90], last))
    return None


# ------------------------------------------------------------------ image utils
def img_stats(path) -> dict:
    """绿色占比 + 饱和度 + 白底占比 + 颜色丰富度，用来判断"照片"还是"图表/胶图"。"""
    try:
        im = Image.open(path).convert('RGB')
    except Exception:
        return {'plant_ratio': 0.0, 'sat_mean': 0.0, 'white_ratio': 1.0, 'colors': 0}
    im.thumbnail((240, 240))
    a = np.asarray(im).astype(np.float32) / 255.0
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    d = mx - mn
    s = np.where(mx > 0, d / np.maximum(mx, 1e-6), 0.0)
    h = np.zeros_like(mx)
    m = (mx == r) & (d > 0)
    h[m] = (60 * ((g - b) / np.maximum(d, 1e-6)))[m] % 360
    m = (mx == g) & (d > 0)
    h[m] = (60 * (2 + (b - r) / np.maximum(d, 1e-6)))[m] % 360
    m = (mx == b) & (d > 0)
    h[m] = (60 * (4 + (r - g) / np.maximum(d, 1e-6)))[m] % 360
    green = (h >= 50) & (h <= 170) & (s >= 0.20) & (mx >= 0.20)
    white = (a > 0.94).all(axis=2)
    # 颜色丰富度：把 8bit 量化到 5bit 后数唯一色
    q = (np.asarray(im).reshape(-1, 3) // 8)
    colors = len(np.unique(q[:, 0].astype(np.int32) * 1024 + q[:, 1] * 32 + q[:, 2]))
    return {'plant_ratio': round(float(green.mean()), 3),
            'sat_mean': round(float(s.mean()), 3),
            'white_ratio': round(float(white.mean()), 3),
            'colors': int(colors)}


def plant_ratio(path) -> float:
    return img_stats(path)['plant_ratio']


def looks_like_photo(stats: dict) -> bool:
    """照片判据：有绿色植物质感，或颜色够丰富且不是白底图表。"""
    return stats['plant_ratio'] >= 0.06 or (stats['colors'] >= 900 and stats['white_ratio'] < 0.80)


# ------------------------------------------------------------------ text scoring
def score_caption(caption: str) -> dict:
    t = (caption or '').lower()
    sym = [w for w in SYMPTOM_WORDS if w in t]
    part = [w for w in HOST_PART_WORDS if w in t]
    hard = [w for w in HARD_NEG if w in t]
    soft = [w for w in SOFT_NEG if w in t]
    return {'pos': len(sym), 'part': len(part), 'hard_neg': len(hard), 'soft_neg': len(soft),
            'neg': len(hard) + len(soft), 'neg_hits': hard + soft,
            'pos_hits': sorted(set(sym))[:8], 'part_hits': sorted(set(part))[:6]}


def is_symptom_caption(caption: str) -> bool:
    """四段式判据：有症状表型词 + 有寄主部位词 + 无硬负词 + 软负词≤1。"""
    if not caption or len(caption) < 25:
        return False
    s = score_caption(caption)
    return s['pos'] >= 1 and s['part'] >= 1 and s['hard_neg'] == 0 and s['soft_neg'] <= 1


def slug(s: str, n: int = 60) -> str:
    s = re.sub(r'[^A-Za-z0-9]+', '_', s or '').strip('_').lower()
    return s[:n] or 'x'


def download(url: str, dest: Path, sess=None, min_bytes: int = 8000,
             min_side: int = 300, tries: int = 3, timeout: int = 120) -> dict | None:
    """下图片并校验：必须是能解码的位图、尺寸够大。返回元信息 dict 或 None。"""
    r = get(url, tries=tries, timeout=timeout, sess=sess, allow_404=False)
    if r is None or r.status_code != 200:
        return None
    body = r.content
    if len(body) < min_bytes:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + '.part')
    tmp.write_bytes(body)
    try:
        with Image.open(tmp) as im:
            w, h = im.size
            fmt = (im.format or '').lower()
            im.verify()
    except Exception:
        tmp.unlink(missing_ok=True)
        return None
    if min(w, h) < min_side:
        tmp.unlink(missing_ok=True)
        return None
    tmp.replace(dest)
    return {'bytes': len(body), 'w': w, 'h': h, 'fmt': fmt,
            'sha1': hashlib.sha1(body).hexdigest()[:16]}


# --------------------------------------------------------------------- manifest
def append_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(rows, dict):          # 容错：单条 dict 也接受
        rows = [rows]
    with open(path, 'a', encoding='utf-8', newline='\n') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')


def load_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    out = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def seen_keys(path: Path, key: str = 'url') -> set:
    return {r.get(key) for r in load_jsonl(path) if r.get(key)}


WORK = Path(__file__).resolve().parent
OUT = WORK / 'out'
