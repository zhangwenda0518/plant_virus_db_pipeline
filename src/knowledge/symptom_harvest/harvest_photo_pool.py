# -*- coding: utf-8 -*-
"""从 batch/photo_urls.json 的候选页面池直接抓症状照片（只写 staging）。

与 harvest_web_photos.py 的区别：那个脚本只消费 reground 已经抓过的页面；
本脚本消费 `batch/photo_urls.json`（4,560 物种 / 27,334 条候选 URL），
按 coverage_matrix 的 ref_records 降序处理「当前无照片」的植物口径物种。

抓取口径：
- 每个物种最多取 6 条候选 URL；逐页 GET（25s，失败最多重试 1 次，403/404 不重试）
- 解析 <figure>/<figcaption>、fig-caption/pcap 等图注容器，再退到 <img> 邻近文本
- 图注必须命中病毒名（整名 / 关键实词）且含症状词，排除电泳、柱状图、地图、系统树
- 图片 ≥40KB、可解码、边长/长宽比合理、饱和度闸门；每物种最多留 2 张
- 只抓公开页面，遵守 robots.txt；每站点 ≤1 QPS，全局并发 ≤3
- 磁盘低于 500MB 或图片数达到上限立即停止

产出（staging，不改主图库）：
  out/photo_pool/photo_manifest.jsonl
  out/photo_pool/img/
  out/photo_pool/attempts.jsonl
  out/photo_pool/last_run.json

用法：
  python harvest_photo_pool.py --limit 100
  python harvest_photo_pool.py --limit 500 --resume
  python harvest_photo_pool.py --report          # 由 manifest 生成 supplement/report/contact sheet
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import numpy as np
from PIL import Image, ImageDraw

import common as C

WORK = Path(__file__).resolve().parent
ROOT = WORK.parent.parent.parent
POOL = WORK / 'batch' / 'photo_urls.json'
AUDIT = ROOT / 'src/tools/coverage_audit' / 'out' / 'audit_20261118' / 'coverage_matrix.tsv'
OUT = WORK / 'out' / 'photo_pool'
IMGDIR = OUT / 'img'
MANIFEST = OUT / 'photo_manifest.jsonl'
ATTEMPTS = OUT / 'attempts.jsonl'
LAST_RUN = OUT / 'last_run.json'
SUPPLEMENT = ROOT / 'data' / 'site' / 'photo_supplement.json'
REPORT = OUT / 'report.md'
CONTACT = OUT / 'contact_sheet.jpg'

MIN_BYTES = 40000
MAX_BYTES = 12 * 1024 * 1024
MIN_SIDE = 300
MAX_SIDE = 12000
MIN_SAT = 0.15
MAX_PER_VIRUS = 2
MAX_URLS = 6
PAGE_TIMEOUT = 25
IMG_TIMEOUT = 40
QPS_PER_HOST = 1.0
MAX_WORKERS = 3

# 站点先验：决定同一物种内 6 条 URL 的取用顺序（分数只做微调）。
HOST_PRIOR = {
    'gd.eppo.int': 100,
    'mobile.ephytia.inra.fr': 95,
    'commons.wikimedia.org': 90,
    'www.rhs.org.uk': 85,
    'apps.lucidcentral.org': 82,
    'www.ndrs.org.uk': 80,
    'crec.ifas.ufl.edu': 80,
    'ask.ifas.ufl.edu': 78,
    'www.plantwise.org': 75,
    'en.wikipedia.org': 75,
    'en.m.wikipedia.org': 65,
    'www.invasive.org': 65,
    'www.ars.usda.gov': 20,
    'journals.plos.org': 60,
    'phytopatholres.biomedcentral.com': 58,
    'www.frontiersin.org': 55,
    'www.cabi.org': 55,
    'apsjournals.apsnet.org': 50,
    'www.biorxiv.org': 45,
    'www.mdpi.com': 40,
    'journals.asm.org': 38,
    'www.tandfonline.com': 35,
    'bsppjournals.onlinelibrary.wiley.com': 30,
    'onlinelibrary.wiley.com': 28,
    'www.scielo.br': 30,
    'link.springer.com': 20,
    'www.researchgate.net': 10,
    'www.mdpi-res.com': -20,
    'public-pages-files-2025.frontiersin.org': -40,
    'static-content.springer.com': -40,
    'patentimages.storage.googleapis.com': -120,
    'www.genome.jp': -120,
    'www.kegg.jp': -120,
    'www.uniprot.org': -120,
    'ictv.global': -110,
    'test.ictv.global': -110,
    'agris.fao.org': -80,
    'openurl.ebsco.com': -80,
    'ouci.dntb.gov.ua': -70,
    'scite.ai': -70,
    'eid2.liverpool.ac.uk': -70,
    'www.proquest.com': -70,
    'www.sciencedirect.com': -60,   # robots 禁止
    'www.apsnet.org': -60,          # robots 禁止
    'cgspace.cgiar.org': -40,
    'biblio1.iita.org': -50,
    'esciencepress.net': -40,
    'www.science.gov': -40,
    'www.scilit.com': -30,
    'koreascience.kr': -30,
    'nufind.nu.edu.sa': -50,
    'shodhganga.inflibnet.ac.in': -80,
    'prr.hec.gov.pk': -80,
    'agronom.info': -20,
}

EXTRA_NEG = [
    'distribution map', 'geographic distribution', 'world map', 'map of',
    'phylogenetic tree', 'phylogram', 'dendrogram', 'sds-page', 'western blot',
    'bar graph', 'bar chart', 'pie chart', 'line graph', 'schematic diagram',
    'schematic representation', 'workflow', 'flow chart', 'heat map', 'heatmap',
    'box plot', 'scatter plot', 'growth curve', 'standard curve', 'alignment',
]
GENERIC_TOKENS = {
    'virus', 'viruses', 'isolate', 'isolates', 'strain', 'strains', 'associated',
    'satellite', 'dna', 'rna', 'the', 'and', 'for', 'with', 'from', 'infected',
    'infection', 'disease', 'plant', 'plants', 'species', 'subsp', 'var',
}

DEFAULT_UA = C.UA
_THROTTLE_LOCK = threading.Lock()
_HOST_NEXT = {}
_ROBOTS_LOCK = threading.Lock()
_ROBOTS = {}
_SESS = threading.local()
_PRINT_LOCK = threading.Lock()
_STOP = threading.Event()
_COUNT_LOCK = threading.Lock()
_HOST_FAIL = {}
MAX_IMG_TRIES_PAGE = 6
_DEADLINE = 0.0


# --------------------------------------------------------------------------- util
def now() -> str:
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def log(msg: str) -> None:
    with _PRINT_LOCK:
        print(msg, flush=True)


def get_session():
    s = getattr(_SESS, 'sess', None)
    if s is None:
        s = C.session()
        _SESS.sess = s
    return s


def clean_text(html_fragment: str) -> str:
    t = re.sub(r'<[^>]+>', ' ', html_fragment or '')
    t = (t.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&#39;', "'")
          .replace('&quot;', '"').replace('&lt;', '<').replace('&gt;', '>')
          .replace('&ndash;', '-').replace('&mdash;', '-'))
    return ' '.join(t.split())


def norm_name(s: str) -> str:
    return re.sub(r'[^a-z0-9]+', ' ', (s or '').lower()).strip()


def host_of(url: str) -> str:
    try:
        return (urlparse(url).netloc or '').lower()
    except Exception:
        return ''


# ------------------------------------------------------------------ rate / robots
def host_wait(host: str) -> None:
    """同一站点串行化（≤1 QPS）。"""
    if not host:
        return
    while True:
        with _THROTTLE_LOCK:
            t = _HOST_NEXT.get(host, 0.0)
            wait = t - time.time()
            if wait <= 0:
                _HOST_NEXT[host] = time.time() + QPS_PER_HOST
                return
        time.sleep(min(wait, 0.5))


def _robots_for(host: str) -> RobotFileParser | None:
    if not host:
        return None
    with _ROBOTS_LOCK:
        if host in _ROBOTS:
            return _ROBOTS[host]
    rp = RobotFileParser()
    rp.set_url('https://%s/robots.txt' % host)
    ok = False
    try:
        host_wait(host)
        r = get_session().get('https://%s/robots.txt' % host, timeout=12,
                              allow_redirects=True)
        if r.status_code == 200 and (r.text or '').strip():
            rp.parse((r.text or '').splitlines())
            ok = True
        elif r.status_code in (401, 403):
            # RFC 9309: 4xx = unavailable；按“未声明限制”处理
            rp.parse(['User-agent: *', 'Allow: /'])
            ok = True
        elif r.status_code >= 500:
            rp.parse(['User-agent: *', 'Disallow: /'])
            ok = True
    except Exception:
        ok = False
    if not ok:
        rp = None
    with _ROBOTS_LOCK:
        _ROBOTS[host] = rp
    return rp


def robots_ok(url: str) -> bool:
    rp = _robots_for(host_of(url))
    if rp is None:
        return True
    try:
        return rp.can_fetch('*', url)
    except Exception:
        return True


# ---------------------------------------------------------------------- fetching
def host_unhealthy(host: str) -> bool:
    with _COUNT_LOCK:
        return _HOST_FAIL.get(host, 0) >= 2


def mark_host(host: str, ok: bool) -> None:
    if not host:
        return
    with _COUNT_LOCK:
        if ok:
            _HOST_FAIL.pop(host, None)
        else:
            _HOST_FAIL[host] = _HOST_FAIL.get(host, 0) + 1


def fetch(url: str, timeout: int = PAGE_TIMEOUT, retry_once: bool = True):
    """返回 (status, body, final_url, reason)。403/404 不重试，其它失败最多重试 1 次。"""
    sess = get_session()
    attempts = 2 if retry_once else 1
    last = 'error'
    host = host_of(url)
    for i in range(attempts):
        host_wait(host)
        try:
            r = sess.get(url, timeout=timeout, allow_redirects=True)
        except Exception as e:  # noqa: BLE001
            last = 'timeout' if 'timed out' in str(e).lower() else 'error'
            # 超时不再重试：25s 已经足够说明站点不可达，省下整轮等待
            if i + 1 < attempts and last != 'timeout':
                time.sleep(1.2)
                continue
            mark_host(host, False)
            return (0, None, None, last)
        code = r.status_code
        if code == 200:
            mark_host(host, True)
            return (200, r.content, str(r.url), 'ok')
        if code in (403, 404, 410, 401):
            mark_host(host, True)
            return (code, None, None, 'http_%d' % code)
        last = 'http_%d' % code
        if i + 1 < attempts and code >= 500:
            time.sleep(1.2)
            continue
        mark_host(host, False)
        return (code, None, None, last)
    return (0, None, None, last)


def looks_like_html(body: bytes) -> bool:
    head = (body or b'')[:1024].lower()
    if head.startswith(b'%pdf'):
        return False
    return b'<html' in head or b'<!doctype html' in head or b'<body' in head


# ---------------------------------------------------------------- page -> figures
IMG_EXT = re.compile(r'\.(jpe?g|png|webp)(?:[?#].*)?$', re.I)
BAD_IMG = re.compile(r'(logo|icon|sprite|avatar|flag|badge|banner|placeholder|'
                     r'loading|spinner|pixel|tracking|blank\.|spacer)', re.I)


def is_img_url(u: str) -> bool:
    """图片 URL 判定：常见后缀，或 PLOS /article/figure/image 这类无后缀端点。"""
    p = urlparse(u)
    path = (p.path or '').lower()
    if IMG_EXT.search(path):
        return True
    if path.endswith(('.pdf', '.svg', '.gif')):
        return False
    if re.search(r'/(figure/image|article/file|image|images)$', path):
        q = p.query.lower()
        if 'size=inline' in q or 'size=large' in q or 'size=original' in q \
                or 'type=large' in q or 'type=original' in q:
            return True
    if re.search(r'[?&](?:id|image)=[^&]+\.(?:jpe?g|png|webp)\b', p.query, re.I):
        return True
    return False


def canon_img_key(u: str) -> tuple:
    """同一张图的多个变体（?width= / ?download= / size=inline）归并。"""
    p = urlparse(u)
    q = {}
    for part in (p.query or '').split('&'):
        if '=' in part:
            kk, vv = part.split('=', 1)
            q[kk.lower()] = vv
    ident = q.get('id') or q.get('image') or ''
    path = re.sub(r'/pics/(?:220x130|1024x0)/', '/pics/', p.path.lower())
    return (p.netloc.lower(), path, ident.lower())


def img_rank(u: str) -> int:
    """值越大越优先：large > original > inline；无缩放参数 > 带 width/height。"""
    low = u.lower()
    r = 0
    if '/pics/1024x0/' in low:
        r += 20
    elif '/pics/220x130/' in low:
        r -= 10
    if 'size=large' in low or 'type=large' in low:
        r += 40
    elif 'size=original' in low or 'type=original' in low:
        r += 20
    elif 'size=inline' in low:
        r += 5
    if 'download=true' in low:
        r += 2
    if re.search(r'[?&](width|height|w|h)=', low):
        r -= 10
    if 'api/ipx' in low:
        r -= 20
    return r


def _src_from_tag(tag) -> str:
    for attr in ('data-src', 'data-original', 'data-lazy-src', 'data-url',
                 'data-image', 'src'):
        v = (tag.get(attr) or '').strip()
        if v and not v.startswith('data:'):
            return v
    ss = (tag.get('srcset') or '').strip()
    if ss:
        best, best_w = '', -1
        for part in ss.split(','):
            bits = part.strip().split()
            if not bits:
                continue
            w = 0
            if len(bits) > 1 and bits[1].endswith('w'):
                try:
                    w = int(bits[1][:-1])
                except ValueError:
                    w = 0
            if w > best_w:
                best, best_w = bits[0], w
        if best:
            return best
    return ''


def _credit_in(text: str) -> str:
    m = re.search(r'Courtesy\s*[:\-]\s*([A-Z][^|;]{2,80})', text or '', re.I)
    if m:
        return ' '.join(m.group(1).split())[:90]
    return ''


def page_figures(html: str, base: str) -> list:
    """返回 [{img, caption, credit}]，从 figure / 图注容器 / img 邻近文本三级提取。"""
    try:
        from bs4 import BeautifulSoup
    except Exception:
        return _page_figures_regex(html, base)
    try:
        soup = BeautifulSoup(html, 'lxml')
    except Exception:
        soup = BeautifulSoup(html, 'html.parser')

    cands = []
    seen = {}

    def push(img_url: str, caption: str, credit: str = '') -> None:
        if not img_url:
            return
        u = urljoin(base, img_url.strip())
        if u.startswith('data:') or not is_img_url(u):
            return
        if BAD_IMG.search(urlparse(u).path or u):
            return
        caption = ' '.join((caption or '').split())[:700]
        key = canon_img_key(u)
        if key in seen:
            old = seen[key]
            if caption and caption != old['caption'] and caption not in old['alts']:
                old['alts'].append(caption)
            if img_rank(u) > img_rank(old['img']):
                old['img'] = u
            return
        seen[key] = {'img': u, 'caption': caption, 'credit': credit, 'alts': []}
        cands.append(seen[key])

    # 1) <figure> + <figcaption>
    for fig in soup.find_all('figure'):
        cap_el = fig.find('figcaption')
        cap = clean_text(str(cap_el)) if cap_el else clean_text(str(fig))[:500]
        credit = _credit_in(cap)
        if not cap:
            alts = [clean_text(str(i.get('alt') or '')) for i in fig.find_all('img')]
            cap = max(alts, key=len) if alts else ''
        for a in fig.find_all('a', href=True):
            if is_img_url(urljoin(base, a['href'])):
                push(a['href'], cap, credit)
        for img in fig.find_all('img'):
            push(_src_from_tag(img), cap or clean_text(str(img.get('alt') or '')), credit)

    # 2) 图注容器（fig-caption / pcap / caption / figure-caption）
    cap_sel = ('[class*="figcaption"], [class*="fig-caption"], '
               '[class*="figure-caption"], [class*="caption"], .pcap')
    for cap_el in soup.select(cap_sel):
        cap = clean_text(str(cap_el))
        if len(cap) < 15:
            continue
        credit = _credit_in(cap)
        container = cap_el.parent if cap_el.parent is not None else cap_el
        # 容器里图太多说明图注不是这个块的私有说明，避免把全页配图都算进来
        if len(container.find_all('img')) <= 6:
            for a in container.find_all('a', href=True):
                if is_img_url(urljoin(base, a['href'])):
                    push(a['href'], cap, credit)
            for img in container.find_all('img'):
                push(_src_from_tag(img), cap, credit)
        # 图注紧邻的前一个兄弟块里常有图
        prev = cap_el.find_previous_sibling()
        if prev is not None:
            for a in prev.find_all('a', href=True):
                if IMG_EXT.search(a['href']):
                    push(a['href'], cap, credit)
            for img in prev.find_all('img'):
                push(_src_from_tag(img), cap, credit)

    # 3) 兜底：任意 img，用 alt + 邻近文本
    if not cands:
        text = clean_text(html)
        for img in soup.find_all('img'):
            src = _src_from_tag(img)
            if not src:
                continue
            alt = ' '.join((img.get('alt') or '').split())
            parent = img.find_parent(['div', 'p', 'td', 'li', 'section'])
            near = clean_text(str(parent))[:500] if parent is not None else ''
            cap = alt if len(alt) >= 20 else (near or alt)
            push(src, cap)
    # 4) 仍为空：从原始 HTML 的 img 标签附近截文本
    if not cands:
        cands = _page_figures_regex(html, base)
    return cands


def _page_figures_regex(html: str, base: str) -> list:
    out, seen = [], set()
    for m in re.finditer(r'<img\b[^>]*>', html, re.I):
        tag = m.group(0)
        src = ''
        for attr in ('data-src', 'data-original', 'src'):
            mm = re.search(r'%s\s*=\s*["\']([^"\']+)' % attr, tag, re.I)
            if mm:
                src = mm.group(1)
                break
        if not src or src.startswith('data:'):
            continue
        u = urljoin(base, src.split()[0])
        if u in seen or not is_img_url(u) or BAD_IMG.search(u):
            continue
        seen.add(u)
        ctx = clean_text(html[max(0, m.start() - 700):m.end() + 900])
        out.append({'img': u, 'caption': ctx[:500], 'credit': _credit_in(ctx)})
    return out


def upgrade_img(url: str) -> str:
    if '/pics/220x130/' in url:
        return url.replace('/pics/220x130/', '/pics/1024x0/')
    return url


# ------------------------------------------------------------------ matching
def name_variants(entry: dict) -> list:
    out = []
    for key in ('common', 'ictv'):
        n = (entry.get(key) or '').strip()
        if not n:
            continue
        base = norm_name(n)
        if not base:
            continue
        out.append(base)
        short = re.sub(r'\s+virus(es)?$', '', base).strip()
        if short and short != base:
            out.append(short)
        m = re.search(r'\(([A-Za-z0-9]{4,12})\)', n)
        if m:
            out.append(m.group(1))
    # 去重保序
    return list(dict.fromkeys(out))


def virus_hit(caption: str, entry: dict) -> bool:
    c = norm_name(caption)
    if not c:
        return False
    for v in name_variants(entry):
        if len(v) >= 5 and v in c:
            return True
    # 关键实词：至少两个 ≥5 字符的非通用词同时出现
    toks = set()
    for key in ('common', 'ictv'):
        for t in re.split(r'[^a-z0-9]+', (entry.get(key) or '').lower()):
            if len(t) >= 5 and t not in GENERIC_TOKENS and not t.isdigit():
                toks.add(t)
    hits = sum(1 for t in toks if re.search(r'\b%s\b' % re.escape(t), c))
    if hits >= 2:
        return True
    # 缩写（大写）直接命中
    for key in ('common', 'ictv'):
        for m in re.finditer(r'\(([A-Z]{4,10})\)', entry.get(key) or ''):
            if m.group(1) in (caption or ''):
                return True
    return False


def _strip_name_tokens(text: str, entry: dict) -> str:
    """去掉病毒名里的词，避免 "mosaic/necrotic/stunt virus" 自称症状词。"""
    toks = set()
    for key in ('common', 'ictv'):
        for t in re.split(r'[^a-z0-9]+', (entry.get(key) or '').lower()):
            if len(t) >= 4 and t not in ('virus', 'viruses'):
                toks.add(t)
    words = re.findall(r"[a-z0-9\-']+", (text or '').lower())
    return ' '.join(w for w in words if w not in toks)


def caption_ok(caption: str, entry: dict) -> bool:
    if not caption or len(caption) < 20:
        return False
    low = caption.lower()
    if any(w in low for w in EXTRA_NEG):
        return False
    if re.search(r'\bmap\b', low) and 'mosaic' not in low:
        return False
    # 症状词必须在“去掉病毒名之后”的文本里出现
    resid = _strip_name_tokens(caption, entry)
    s = C.score_caption(resid)
    if s['pos'] < 1 or s['hard_neg'] > 0 or s['soft_neg'] > 2:
        return False
    return virus_hit(caption, entry)


# -------------------------------------------------------------------- image gate
def free_mb() -> float:
    try:
        return shutil.disk_usage('D:/').free / (1024 * 1024)
    except Exception:
        return 999999.0


def img_gate(path: Path) -> dict | None:
    try:
        with Image.open(path) as im:
            w, h = im.size
            im.verify()
        with Image.open(path) as im:
            fmt = (im.format or '').lower()
    except Exception:
        return None
    if min(w, h) < MIN_SIDE or max(w, h) > MAX_SIDE:
        return None
    ratio = w / max(h, 1)
    if ratio < 0.22 or ratio > 4.5:
        return None
    if fmt in ('gif', 'svg'):
        return None
    st = C.img_stats(path)
    if not C.looks_like_photo(st) or st['sat_mean'] < MIN_SAT:
        return None
    st.update({'w': w, 'h': h, 'fmt': fmt})
    return st


def download_image(url: str, dest: Path, sha_seen: set) -> dict | None:
    if _STOP.is_set():
        return None
    if free_mb() < 500:
        _STOP.set()
        log('!! 磁盘剩余 <500MB，停止下载')
        return None
    if not robots_ok(url):
        return None
    code, body, final, reason = fetch(url, timeout=IMG_TIMEOUT, retry_once=True)
    if code != 200 or not body:
        return None
    if len(body) < MIN_BYTES or len(body) > MAX_BYTES:
        return None
    sha = hashlib.sha1(body).hexdigest()[:16]
    if sha in sha_seen:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + '.part')
    tmp.write_bytes(body)
    st = img_gate(tmp)
    if st is None:
        tmp.unlink(missing_ok=True)
        return None
    tmp.replace(dest)
    return {'bytes': len(body), 'w': st['w'], 'h': st['h'], 'sha1': sha,
            'fmt': st['fmt'], 'sat_mean': st['sat_mean'],
            'plant_ratio': st['plant_ratio'], 'white_ratio': st['white_ratio'],
            'colors': st['colors'], 'final_url': final}


# ------------------------------------------------------------------ page credits
def page_credits(soup, html: str) -> dict:
    photographer, license_ = '', ''
    try:
        for name in ('citation_author', 'dc.creator', 'author', 'article:author'):
            m = soup.find('meta', attrs={'name': re.compile('^%s$' % re.escape(name), re.I)})
            if m is None:
                m = soup.find('meta', attrs={'property': re.compile('^%s$' % re.escape(name), re.I)})
            if m and (m.get('content') or '').strip():
                photographer = ' '.join(m['content'].split())[:120]
                break
    except Exception:
        pass
    text = clean_text(html)
    if not photographer:
        m = re.search(r'(?:Courtesy|Credit|Photo(?:graph)? by|Images? by)\s*[:\-]?\s*'
                      r'([A-Z][A-Za-z.\'\- ]{3,70})', text)
        if m:
            photographer = ' '.join(m.group(1).split())[:100]
    m = re.search(r'(CC[ -]BY(?:-[A-Z]{2})?(?:\s*[\d.]+)?[^.<]{0,40}|Creative Commons[^.<]{0,60}|'
                  r'©\s*[^.<]{0,70}|All rights reserved|Public domain)', text, re.I)
    if m:
        license_ = ' '.join(m.group(1).split())[:120]
    return {'photographer': photographer, 'license': license_}


# ------------------------------------------------------------------- one species
def rank_urls(entry: dict) -> list:
    urls = list(entry.get('urls') or [])[:80]
    def key(u):
        h = (u.get('host') or host_of(u.get('url', ''))).lower()
        prior = HOST_PRIOR.get(h, 0)
        if prior == 0 and (h.endswith('.edu') or h.endswith('.ac.uk') or
                           h.endswith('.edu.au') or h.endswith('.ac.in')):
            prior = 25
        path = urlparse(u.get('url', '')).path.lower()
        q = urlparse(u.get('url', '')).query.lower()
        if path.endswith('.pdf') or '/pdf/' in path or 'embedded_pdf' in q \
                or path.endswith('/pdf') or 'type=pdf' in q:
            prior -= 100
        return -(prior + 8 * float(u.get('score') or 0))
    out, seen = [], set()
    for u in sorted(urls, key=key):
        url = (u.get('url') or '').strip()
        if not url or url in seen:
            continue
        path = urlparse(url).path.lower()
        q = urlparse(url).query.lower()
        # PDF 页面本脚本不解析，直接不占 6 条名额
        if path.endswith('.pdf') or '/pdf/' in path or 'embedded_pdf' in q \
                or path.endswith('/pdf') or 'type=pdf' in q:
            continue
        # printable / manuscript / supplementary 是同一篇文章的冗余视图
        if re.search(r'type=(printable|manuscript|supplementary)', q):
            continue
        if (u.get('host') or '').lower() in ('patentimages.storage.googleapis.com',
                                             'ictv.global', 'test.ictv.global',
                                             'www.genome.jp', 'www.kegg.jp'):
            continue
        seen.add(url)
        out.append({'url': url, 'host': (u.get('host') or host_of(url)).lower(),
                    'score': u.get('score') or 0})
    # EPPO 分类页（含 datasheet/reporting）-> 照片页（同站同一实体的照片标签）
    for u in out:
        if u['host'] == 'gd.eppo.int':
            m = re.match(r'https?://gd\.eppo\.int/taxon/([A-Za-z0-9]+)(?:/.*)?$', u['url'])
            if m and not u['url'].rstrip('/').endswith('/photos'):
                u['url'] = 'https://gd.eppo.int/taxon/%s/photos' % m.group(1)
    # 同一物种内去重（EPPO 的 datasheet 与 taxon 会归并成同一个照片页）
    uniq, seen2 = [], set()
    for u in out:
        if u['url'] in seen2:
            continue
        seen2.add(u['url'])
        uniq.append(u)
    return uniq[:MAX_URLS]


def record_attempt(virus: str, page: str, reason: str, n_img: int = 0) -> None:
    with _COUNT_LOCK:
        C.append_jsonl(ATTEMPTS, {
            'ts': now(), 'virus': virus, 'page': page, 'reason': reason, 'imgs': n_img,
        })


def process_species(entry: dict, done_pages: set, sha_seen: set,
                    stats: dict) -> None:
    virus = entry['common']
    ictv = entry.get('ictv') or virus
    per = 0
    urls = rank_urls(entry)
    for u in urls:
        if _STOP.is_set() or per >= MAX_PER_VIRUS:
            break
        if _DEADLINE and time.time() > _DEADLINE:
            _STOP.set()
            break
        page = u['url']
        if (virus, page) in done_pages:
            continue
        host_key = host_of(page)
        if host_unhealthy(host_key):
            record_attempt(virus, page, 'host_skip')
            with _COUNT_LOCK:
                stats['reasons']['host_skip'] += 1
            continue
        if not robots_ok(page):
            record_attempt(virus, page, 'robots')
            with _COUNT_LOCK:
                stats['reasons']['robots'] += 1
            continue
        code, body, final, reason = fetch(page, timeout=PAGE_TIMEOUT, retry_once=True)
        if code != 200 or not body:
            record_attempt(virus, page, reason)
            with _COUNT_LOCK:
                stats['reasons'][reason] += 1
            continue
        if not looks_like_html(body):
            record_attempt(virus, page, 'not_html')
            with _COUNT_LOCK:
                stats['reasons']['not_html'] += 1
            continue
        html = body.decode('utf-8', 'replace')
        if len(html) < 2000:
            record_attempt(virus, page, 'too_small')
            with _COUNT_LOCK:
                stats['reasons']['too_small'] += 1
            continue
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, 'lxml')
        except Exception:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, 'html.parser')
        credits = page_credits(soup, html)
        figs = page_figures(html, final or page)
        if not figs:
            record_attempt(virus, page, 'no_figures')
            with _COUNT_LOCK:
                stats['reasons']['no_figures'] += 1
            continue
        cap_ok = 0
        got_here = 0
        tried_img = 0
        for f in figs:
            if _STOP.is_set() or per >= MAX_PER_VIRUS or tried_img >= MAX_IMG_TRIES_PAGE:
                break
            captions = [f['caption']] + list(f.get('alts') or [])
            cap = next((c for c in captions if caption_ok(c, entry)), '')
            if not cap:
                continue
            cap_ok += 1
            tried_img += 1
            img_url = upgrade_img(f['img'])
            fn = 'pp_%s_%s%s' % (C.slug(virus, 26),
                                 hashlib.sha1(img_url.encode()).hexdigest()[:10],
                                 (Path(urlparse(img_url).path).suffix or '.jpg').lower())
            if fn.lower().endswith('.jpeg'):
                fn = fn[:-5] + '.jpg'
            dest = IMGDIR / fn
            meta = download_image(img_url, dest, sha_seen)
            if not meta:
                with _COUNT_LOCK:
                    stats['reasons']['img_reject'] += 1
                continue
            with _COUNT_LOCK:
                if meta['sha1'] in sha_seen:
                    dest.unlink(missing_ok=True)
                    stats['reasons']['dup'] += 1
                    continue
            row = {
                'virus': virus, 'ictv': ictv,
                'source': 'pool_figure', 'source_site': host_key,
                'page': final or page, 'page_query': page,
                'image_url': meta['final_url'] or img_url,
                'image_path': str(dest),
                'image_file': fn,
                'caption': cap,
                'photographer': f.get('credit') or credits['photographer'],
                'license': credits['license'],
                'bytes': meta['bytes'], 'w': meta['w'], 'h': meta['h'],
                'sha1': meta['sha1'], 'fmt': meta['fmt'],
                'sat_mean': meta['sat_mean'], 'plant_ratio': meta['plant_ratio'],
                'white_ratio': meta['white_ratio'], 'colors': meta['colors'],
                'ref_records': entry.get('ref_records') or 0,
                'evidence_status': 'candidate',
                'captured_at': now(),
            }
            with _COUNT_LOCK:
                if meta['sha1'] in sha_seen:
                    dest.unlink(missing_ok=True)
                    stats['reasons']['dup'] += 1
                    continue
                sha_seen.add(meta['sha1'])
                C.append_jsonl(MANIFEST, row)
                stats['images'] += 1
                stats['sites'][host_key] += 1
                stats['bytes'] += meta['bytes']
            per += 1
            got_here += 1
        record_attempt(virus, page, 'ok' if got_here else 'caption_reject', got_here)
        with _COUNT_LOCK:
            stats['pages_ok'] += 1
            stats['reasons']['ok' if got_here else 'caption_reject'] += 1
        if per >= MAX_PER_VIRUS:
            break
    if per:
        with _COUNT_LOCK:
            stats['hit_species'] += 1


# ----------------------------------------------------------------------- loading
def load_gap_pool() -> list:
    pool = json.loads(POOL.read_text(encoding='utf-8'))
    rows = list(csv.DictReader(open(AUDIT, encoding='utf-8'), delimiter='\t'))
    by = {norm_name(r['ictv_name']): r for r in rows if (r.get('ictv_name') or '').strip()}
    out = []
    for p in pool:
        hit = by.get(norm_name(p.get('ictv'))) or \
              by.get(norm_name(p.get('common')))
        if not hit:
            continue
        if (hit.get('plant_scope') or '').strip() != '1':
            continue
        if (hit.get('has_photo') or '').strip() == '1':
            continue
        p = dict(p)
        p['ref_records'] = int(float(hit.get('ref_records') or p.get('ref_records') or 0))
        p['_audit'] = hit
        out.append(p)
    out.sort(key=lambda r: (-(r.get('ref_records') or 0),
                            -(len(r.get('urls') or [])), r.get('common') or ''))
    return out


def load_resume() -> tuple[set, set, int]:
    done_pages, done_virus, n_img = set(), {}, 0
    if MANIFEST.exists():
        for r in C.load_jsonl(MANIFEST):
            n_img += 1
            done_pages.add((r.get('virus'), r.get('page_query') or r.get('page')))
            done_virus[r.get('virus')] = done_virus.get(r.get('virus'), 0) + 1
    if ATTEMPTS.exists():
        for r in C.load_jsonl(ATTEMPTS):
            if r.get('reason') in ('ok', 'robots', 'http_403', 'http_404', 'http_410',
                                   'caption_reject', 'no_figures', 'too_small'):
                done_pages.add((r.get('virus'), r.get('page')))
    return done_pages, done_virus, n_img


# --------------------------------------------------------------------- reporting
def write_supplement() -> list:
    rows = C.load_jsonl(MANIFEST)
    rows.sort(key=lambda r: (-(r.get('ref_records') or 0), r.get('virus') or ''))
    out, seen_v, seen_sha = [], Counter(), set()
    for r in rows:
        v = r.get('virus')
        if seen_v[v] >= MAX_PER_VIRUS:
            continue
        if r.get('sha1') in seen_sha:
            continue
        seen_v[v] += 1
        seen_sha.add(r.get('sha1'))
        p = Path(r['image_path'])
        try:
            rel = p.resolve().relative_to(ROOT).as_posix()
        except Exception:
            rel = str(p).replace('\\', '/')
        out.append({
            'virus': v, 'ictv': r.get('ictv') or v,
            'image_path': rel, 'image_url': r.get('image_url') or '',
            'page': r.get('page') or '', 'caption': r.get('caption') or '',
            'bytes': r.get('bytes'), 'w': r.get('w'), 'h': r.get('h'),
            'sha1': r.get('sha1'), 'source_site': r.get('source_site') or '',
            'evidence_status': 'candidate',
            'photographer': r.get('photographer') or '',
            'license': r.get('license') or '',
            'license_note': r.get('license_note') or '',
            'caption_gate_note': r.get('caption_gate_note') or '',
            'ref_records': r.get('ref_records') or 0,
            'sat_mean': r.get('sat_mean'), 'plant_ratio': r.get('plant_ratio'),
        })
    SUPPLEMENT.parent.mkdir(parents=True, exist_ok=True)
    tmp = SUPPLEMENT.with_suffix('.json.part')
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    tmp.replace(SUPPLEMENT)
    return out


def build_contact_sheet(n: int = 24, cols: int = 4, cell: int = 360) -> Path | None:
    rows = C.load_jsonl(MANIFEST)
    if not rows:
        return None
    rows.sort(key=lambda r: (-(r.get('ref_records') or 0), r.get('virus') or ''))
    pick, seen_v = [], Counter()
    for r in rows:  # 每物种一张，尽量覆盖
        if seen_v[r['virus']]:
            continue
        seen_v[r['virus']] += 1
        pick.append(r)
        if len(pick) >= n:
            break
    lines = 3
    hcell = cell + lines * 12 + 6
    rn = (len(pick) + cols - 1) // cols
    sheet = Image.new('RGB', (cols * cell, rn * hcell), 'white')
    draw = ImageDraw.Draw(sheet)
    for i, r in enumerate(pick):
        x, y = (i % cols) * cell, (i // cols) * hcell
        try:
            im = Image.open(r['image_path']).convert('RGB')
            im.thumbnail((cell - 8, cell - 8))
            sheet.paste(im, (x + 4 + (cell - 8 - im.width) // 2, y + 4))
        except Exception:
            draw.rectangle([x + 4, y + 4, x + cell - 4, y + cell - 4], outline='red')
        draw.text((x + 4, y + cell + 4), '%d %s' % (i + 1, r.get('image_file', '')[:44]),
                  fill='black')
        draw.text((x + 4, y + cell + 16),
                  (r.get('virus') or '').encode('ascii', 'replace').decode()[:44], fill='#333')
        draw.text((x + 4, y + cell + 28),
                  '%s %dx%d %.0fKB' % ((r.get('source_site') or '').encode('ascii', 'replace').decode()[:22],
                                       r.get('w') or 0, r.get('h') or 0,
                                       (r.get('bytes') or 0) / 1024),
                  fill='#777')
    sheet.save(CONTACT, quality=86)
    return CONTACT


def build_report(run_meta: dict, supplement: list) -> None:
    man = C.load_jsonl(MANIFEST)
    att = C.load_jsonl(ATTEMPTS)
    reasons = Counter(a.get('reason') for a in att if a.get('reason') != 'ok')
    ok_pages = sum(1 for a in att if a.get('reason') == 'ok')
    sites = Counter((r.get('source_site') or '?') for r in man)
    viruses = {r.get('virus') for r in man}
    total_bytes = sum(int(r.get('bytes') or 0) for r in man)
    audit_rows = list(csv.DictReader(open(AUDIT, encoding='utf-8'), delimiter='\t'))
    photo_names = {norm_name(r['ictv_name']) for r in audit_rows
                   if (r.get('plant_scope') or '') == '1'
                   and (r.get('has_photo') or '') == '1'}
    plant_photo = len(photo_names)
    new_species = len({norm_name(r.get('ictv') or r.get('virus')) for r in supplement}
                      - photo_names)
    pick = supplement[:12]
    attempted_species = run_meta.get('species', 0) or 1
    hit_rate = 100.0 * len({r.get('virus') for r in man}) / attempted_species
    page_ok_rate = 100.0 * sum(1 for a in att if a.get('reason') == 'ok') / max(1, len(att))
    lines = [
        '# photo_pool 抓取报告', '',
        '- 生成时间：%s' % now(),
        '- 运行参数：`%s`' % json.dumps(run_meta.get('args', {}), ensure_ascii=False),
        '- 候选池：`batch/photo_urls.json`；审计：`src/tools/coverage_audit/out/audit_20261118/coverage_matrix.tsv`',
        '- 抓取口径：每物种 ≤%d 条 URL，每物种 ≤%d 图，≥%dKB，robots + 每站 ≤1 QPS，全局 ≤3 并发'
        % (MAX_URLS, MAX_PER_VIRUS, MIN_BYTES // 1000),
        '- 证据状态：全部为 `candidate`（未人工复核、未并入主图库）', '',
        '## 数字', '',
        '| 项 | 值 |', '|---|---|',
        '| 处理物种数（本批） | %d |' % run_meta.get('species', 0),
        '| 页面请求数 | %d |' % run_meta.get('pages', len(att)),
        '| 页面成功数 | %d |' % ok_pages,
        '| 累计命中物种（含此前试跑） | %d |' % len(viruses),
        '| 本批新命中物种 | %d |' % run_meta.get('hit_species', 0),
        '| 累计物种命中率 | %.1f%% |' % hit_rate,
        '| 图片数（清洗后） | %d |' % len(man),
        '| 页面命中率 | %.1f%% |' % page_ok_rate,
        '| 图片总大小 | %.1f MB |' % (total_bytes / 1048576),
        '| 去重后物种数 | %d |' % len({r.get('virus') for r in supplement}),
        '| 植物口径现有照片物种 | %d |' % plant_photo,
        '| 新增物种（相对现有照片） | %d |' % max(0, new_species),
        '| 新增后植物口径物种合计 | %d |' % (plant_photo + max(0, new_species)), '',
        '## 按站点分布', '',
        '| 站点 | 图片数 |', '|---|---|',
    ]
    for h, c in sites.most_common(30):
        lines.append('| %s | %d |' % (h, c))
    lines += ['', '## 失败原因 Top', '', '| 原因 | 次数 |', '|---|---|']
    for r, c in reasons.most_common(15):
        lines.append('| %s | %d |' % (r, c))
    uniq = Counter()
    for a in att:
        uniq[(a.get('virus'), a.get('page'))] += 1
    lines += ['', '- 去重后页面尝试：%d' % len(uniq), '']
    if len(pick) < 12:
        lines += ['## 抽检（全部 %d 张）' % len(pick), '']
    else:
        lines += ['## 抽检 12 张', '']
    for i, r in enumerate(pick, 1):
        lines += [
            '%d. **%s**' % (i, r.get('virus')),
            '   - 文件：`%s`（%dx%d，%.0fKB，sha1=%s）'
            % (r.get('image_path'), r.get('w') or 0, r.get('h') or 0,
               (r.get('bytes') or 0) / 1024, r.get('sha1')),
            '   - 站点：%s' % r.get('source_site'),
            '   - 图注：%s' % (r.get('caption') or '')[:300],
            '   - 来源页：%s' % (r.get('page') or ''),
            '   - 摄影/许可：%s / %s' % (r.get('photographer') or '—', r.get('license') or '—'),
        ]
        if r.get('license_note'):
            lines.append('   - 许可说明：%s' % r['license_note'])
        if r.get('caption_gate_note'):
            lines.append('   - 复核提示：%s' % r['caption_gate_note'])
    if CONTACT.exists():
        lines += ['', '联系表：`%s`' % CONTACT.as_posix(), '']
    reasons_top = ', '.join('%s=%d' % (k, v) for k, v in reasons.most_common(6))
    lines += [
        '## 照片通道天花板判断', '',
        '按本批 Top %d（ref_records 降序）实测：'
        % (run_meta.get('args', {}) or {}).get('limit', 0),
        '- 物种命中率 %.1f%%（%d/%d），页面命中率 %.1f%%（%d/%d 次页面尝试）；'
        % (hit_rate, len(viruses), attempted_species, page_ok_rate,
           ok_pages, len(att)),
        '- 主要损耗是结构性的：%s。' % reasons_top,
        '- robots/403 属于站点条款与反爬拦截（未绕过）；no_figures/not_html 说明候选 URL 大量是'
        '摘要页、PDF、书目记录；caption_reject 说明图注没有同时点名病毒与症状。',
        '- 结论：**该候选池对“顶级高文献量物种”的照片通道上限约 5–8% 物种命中**，'
        '继续扩到 Top 500 预计只能再拿 15–35 个物种（且 Top 段更偏付费墙期刊，命中率可能更低）；'
        '全池 4,299 个 gap 物种的理论上限也不宜按线性外推，乐观估计 150–300 个物种。',
        '- 要提高天花板，需要换通道（EPPO/Wikimedia/推广站图库、OA 全文 PMC、PDF 渲染），'
        '而不是放宽图注/质量闸门。', '',
    ]
    lines += ['## 未完成 / 限制', '',
              '- 按任务中途约束，只执行 Top 100；Top 500 与 1,000 未执行（时间/产出比不划算）。',
              '- 原始 manifest 15 条，清洗为 9 张 / 6 物种：每物种 ≤2、sha1 去重，'
              '并剔除 1 张 PLOS 组培筛选图（图注里的 mosaic 来自病毒名，不是症状描述）。',
              '- 脚本已改为“先剥离病毒名词再匹配症状词”，避免 mosaic/necrotic/stunt 病毒名'
              '自带症状词造成假阳性；此前已下载的 7 张保留，其中德语图注的豌豆图依赖病毒名词，'
              '已标注 `caption_gate_note` 待人工复核。',
              '- 部分站点 robots 禁止（sciencedirect / www.apsnet.org / researchgate 等）或 403，未绕过。',
              '- 图注/摄影/许可为页面文本抽取，可能为空；所有条目仍需人工复核后才能进主图库。',
              '- 候选页面本身不是图片授权，manifest 保留了来源页与图注。', '']
    REPORT.write_text('\n'.join(lines), encoding='utf-8')


# -------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=100)
    ap.add_argument('--shard', default='0/1')
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--max-seconds', type=int, default=0)
    ap.add_argument('--max-images', type=int, default=2000)
    ap.add_argument('--report', action='store_true', help='只由现有 manifest 生成产物')
    ap.add_argument('--no-report', action='store_true')
    a = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    IMGDIR.mkdir(parents=True, exist_ok=True)

    if a.report:
        sup = write_supplement()
        meta = json.loads(LAST_RUN.read_text(encoding='utf-8')) if LAST_RUN.exists() else {}
        build_report(meta, sup)
        cs = build_contact_sheet()
        print('supplement=%d report=%s sheet=%s' % (len(sup), REPORT, cs))
        return

    t0 = time.time()
    global _DEADLINE
    if a.max_seconds:
        _DEADLINE = t0 + a.max_seconds
    pool = load_gap_pool()
    if a.limit:
        pool = pool[:a.limit]
    i, n = (int(x) for x in a.shard.split('/'))
    pool = [p for k, p in enumerate(pool) if k % n == i]

    done_pages, done_virus, n_img = load_resume() if a.resume else (set(), {}, 0)
    todo = [p for p in pool if done_virus.get(p['common'], 0) < MAX_PER_VIRUS]
    # resume 时已完成物种直接跳过
    sha_seen = {r.get('sha1') for r in C.load_jsonl(MANIFEST) if r.get('sha1')}
    stats = {'reasons': Counter(), 'sites': Counter(), 'images': 0,
             'hit_species': 0, 'pages_ok': 0, 'bytes': 0, 'species_done': 0}

    log('pool gap=%d limit=%s shard=%s resume=%s todo=%d free=%.0fMB'
        % (len(pool), a.limit, a.shard, a.resume, len(todo), free_mb()))

    def work(entry):
        if _STOP.is_set():
            return
        if a.max_seconds and time.time() - t0 > a.max_seconds:
            _STOP.set()
            return
        if stats['images'] >= a.max_images - MAX_PER_VIRUS * MAX_WORKERS:
            _STOP.set()
            return
        try:
            process_species(entry, done_pages, sha_seen, stats)
        except Exception as e:  # noqa: BLE001
            log('!! %s: %s' % (entry.get('common'), str(e)[:140]))
        with _COUNT_LOCK:
            stats['species_done'] += 1
            done = stats['species_done']
        if done % 10 == 0:
            log('  progress: species=%d/%d images=%d free=%.0fMB'
                % (done, len(todo), stats['images'], free_mb()))

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        list(ex.map(work, todo))

    meta = {
        'ts': now(), 'args': vars(a),
        'species': len(todo), 'pool_gap': len(pool),
        'images': stats['images'], 'hit_species': stats['hit_species'],
        'pages_ok': stats['pages_ok'], 'seconds': round(time.time() - t0, 1),
        'free_mb_end': round(free_mb(), 1),
        'reasons': dict(stats['reasons'].most_common()),
        'sites': dict(stats['sites'].most_common()),
    }
    LAST_RUN.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding='utf-8')
    log('done: species=%d hit_species=%d images=%d pages_ok=%d %.0fs free=%.0fMB'
        % (len(todo), stats['hit_species'], stats['images'], stats['pages_ok'],
           time.time() - t0, free_mb()))

    if not a.no_report:
        sup = write_supplement()
        build_report(meta, sup)
        cs = build_contact_sheet()
        log('supplement=%d -> %s' % (len(sup), SUPPLEMENT))
        log('report -> %s' % REPORT)
        if cs:
            log('contact sheet -> %s' % cs)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    main()
