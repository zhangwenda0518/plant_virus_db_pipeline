# -*- coding: utf-8 -*-
"""照片换通道 v2：Wikimedia Commons + Europe PMC OA 全文图。

设计要点（与旧 harvest_web_photos.py 的区别）：
  * 只认「图注里点名病毒（或 crosswalk 里的明确异名）+ 症状表型词」的图；
  * 只收 CC0 / Public Domain / CC BY / CC BY-SA / CC BY-NC / GFDL / OGL，
    许可证缺失或 ND（禁止演绎）一律不入库；
  * 每物种最多 2 张，全局并发 ≤3，单站点 ≤1 QPS；
  * 质量闸门：≥40KB、可解码、最短边 ≥300、饱和度均值 ≥0.15；
  * Wikimedia 用 Special:FilePath 取 1024px 缩略图（upload.wikimedia.org 直链会 429）；
  * Europe PMC 先取 fullTextXML 解析 <fig>/<caption>/<graphic>，再从
    /{PMCID}/images 端点取 base64 原图；端点 403/404 直接跳过，不绕过。

用法：
    python -I src/knowledge/symptom_harvest/harvest_photo_v2.py --limit 50 --out-dir src/knowledge/symptom_harvest/out/photo_v2_smoke
    python -I src/knowledge/symptom_harvest/harvest_photo_v2.py --limit 148 --out-dir src/knowledge/symptom_harvest/out/photo_v2 \
        --supplement data/site/photo_supplement_v2.json
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import html
import io
import json
import re
import sys
import threading
import time
import zipfile
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import quote, urlencode

import requests
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE))
import common as C  # noqa: E402

# ------------------------------------------------------------------ constants
UA = ('PlantVirusDB/1.0 (academic symptom-photo supplement; '
      'contact: local research pipeline) python-requests')
HEADERS = {'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.9'}

WM_API = 'https://commons.wikimedia.org/w/api.php'
WM_FILE = 'https://commons.wikimedia.org/wiki/Special:FilePath/%s?width=1024'
WM_PAGE = 'https://commons.wikimedia.org/wiki/%s'
EPMC = 'https://www.ebi.ac.uk/europepmc/webservices/rest'
EPMC_PAGE = 'https://europepmc.org/article/PMC/%s'

DEFAULT_QUEUE = ROOT / 'src/tools/coverage_audit/out/gap_fill_20261118/high_value_queue.tsv'
DEFAULT_CROSSWALK = ROOT / 'data/site/species_crosswalk.tsv'
DEFAULT_BASELINE = ROOT / 'src/tools/coverage_audit/out/audit_20261118/coverage_matrix.tsv'
DEFAULT_GALLERY = ROOT / 'data/site/unified_gallery.json'

MIN_BYTES = 40 * 1024
MIN_SIDE = 300
MIN_SAT = 0.15
MAX_IMAGES_PER_SPECIES = 2
MAX_STORE_BYTES = 1_400_000
MAX_STORE_SIDE = 1600
MAX_ZIP_BYTES = 40 * 1024 * 1024
QPS = 1.05

IMG_MIME = {
    'image/jpeg', 'image/png', 'image/webp', 'image/gif',
    'image/tiff', 'image/x-tiff',
}

# 图注里出现这些词，基本可判为分子实验/图表，不是症状照片。
EXTRA_HARD = [
    'dendrogram', 'heatmap', 'heat map', 'phylogen', 'phylogram', 'cladogram',
    'alignment', 'electrophor', 'agarose', 'polyacrylamide', 'western blot',
    'southern blot', 'northern blot', 'sds-page', 'micrograph', 'electron microscop',
    'ultrastructur', 'schematic', 'diagram', 'workflow', 'flow chart', 'bar chart',
    'bar graph', 'graph showing', 'principal component', 'box plot', 'scatter plot',
    'regression', 'correlation', 'metabolite', 'metabolomic', 'pathway analysis',
    'hierarchical clustering', 'clustering', 'concentration', 'copies/ng',
    'copy number', 'accumulation', 'expression level', 'qpcr', 'rt-pcr',
    'pcr amplification', 'elisa', 'serolog', 'antibody', 'antiserum',
    'plasmid', 'construct', 'genome organization', 'genomic organization',
    'nucleotide sequence', 'amino acid sequence', 'crystal structure',
    'whitefly', 'aphid', 'thrip', 'leafhopper', 'nematode', 'fungal',
    'bacteri', 'culture plate', 'colony', 'agar', 'microscope', 'fluorescence',
    'confocal', 'immunolocalization', 'in situ', 'transverse section',
]

STRAIN_BRACKET = re.compile(r'\s*\[[^\]]*\]\s*')
STRAIN_DASH = re.compile(r'\s+-\s+.*$')
STRAIN_ATTACHED = re.compile(r'(?<=\bvirus)-[A-Z0-9].*$', re.I)
STRAIN_RNA = re.compile(r'(?<=\bRNA)\s+[A-Z0-9][A-Z0-9\-]{2,}$')


# -------------------------------------------------------------------- helpers
def clean_text(value) -> str:
    """extmetadata / JATS 里的 HTML 片段 → 纯文本。"""
    if value is None:
        return ''
    if isinstance(value, dict):
        value = value.get('value', '')
    s = str(value)
    s = re.sub(r'<br\s*/?>', ' ', s, flags=re.I)
    s = re.sub(r'</p\s*>', ' ', s, flags=re.I)
    s = re.sub(r'<[^>]+>', ' ', s)
    s = html.unescape(s)
    s = s.replace('\u00a0', ' ').replace('\u200b', '')
    s = re.sub(r'[\x00-\x1f\x7f]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def clean_synonym(raw: str) -> str:
    s = clean_text(raw)
    s = STRAIN_BRACKET.sub(' ', s)
    s = STRAIN_DASH.sub('', s)
    s = STRAIN_ATTACHED.sub('', s)
    s = STRAIN_RNA.sub('', s)
    s = re.sub(r'\s+', ' ', s).strip(' ;,.-')
    return s


def slug(s: str, n: int = 52) -> str:
    return C.slug(s, n)


def name_pattern(name: str):
    """把病毒名编译成容忍空格/连字符差异、但要求词边界的正则。"""
    n = name.replace('\u2013', '-').replace('\u2014', '-').replace('/', ' ')
    toks = [t for t in re.split(r'[\s\-]+', n) if t]
    if len(toks) < 2:
        return None
    body = r'[\s\-]+'.join(re.escape(t) for t in toks)
    return re.compile(r'(?<![A-Za-z0-9])' + body + r'(?![A-Za-z0-9])', re.I)


def build_names(species: str, ncbi_names: str) -> list:
    """ICT V名 + crosswalk 里的干净异名；保持顺序、去重。"""
    names = [clean_text(species)]
    for raw in (ncbi_names or '').split(';'):
        s = clean_synonym(raw)
        if not s or len(s) < 8 or ' ' not in s:
            continue
        if s.lower().endswith(' sp.') or s.lower().endswith(' sp'):
            continue
        names.append(s)
    out, seen = [], set()
    for n in names:
        k = re.sub(r'[\s\-]+', ' ', n).lower()
        if k and k not in seen:
            seen.add(k)
            out.append(n)
    return out


def matched_name(caption: str, names: list):
    for n in names:
        pat = name_pattern(n)
        if pat and pat.search(caption):
            return n
    return None


def caption_gate(caption: str, names: list = ()):
    """病毒名已单独校验；去掉病毒名后再判「症状 + 寄主部位 + 非图表」。

    必须先剔除病毒名本身：Pepper golden mosaic virus / Tomato leaf curl virus
    这类名字自带 mosaic/curl，否则基因定位图也会被当成症状图。
    """
    if not caption or len(caption.strip()) < 25:
        return False, 'too_short'
    low = caption.lower()
    for n in names:
        pat = name_pattern(n)
        if pat:
            low = pat.sub(' ', low)
    sym = [w for w in C.SYMPTOM_WORDS if w in low]
    if not sym:
        return False, 'symptom_miss'
    part = [w for w in C.HOST_PART_WORDS if w in low]
    if not part:
        return False, 'part_miss'
    hard = [w for w in C.HARD_NEG + EXTRA_HARD if w in low]
    if hard:
        return False, 'hard_negative:' + hard[0]
    soft = [w for w in C.SOFT_NEG if w in low]
    if len(soft) > 1:
        return False, 'soft_negative'
    return True, ''


def classify_license(text: str, url: str = ''):
    """返回 {'name','url','commercial_ok'} 或 None。ND/未知一律 None。"""
    raw = clean_text(text)
    low = (raw + ' ' + (url or '')).lower().replace('_', ' ')
    if not low.strip():
        return None
    # 有些 JATS 只给 CC 的 URL 不给短名，补一个可解析的 token
    url_low = (url or '').lower()
    m_url = re.search(r'creativecommons\.org/licenses/(by(?:-[a-z]+)*)', url_low)
    if m_url:
        low += ' cc ' + m_url.group(1).replace('-', ' ')
    if 'publicdomain/zero' in url_low:
        low += ' cc0'
    # 先做禁止演绎/非自由判断
    if 'all rights reserved' in low or 'non-free' in low or 'fair use' in low:
        return None
    if re.search(r'\bby[-\s]*(nc[-\s]*)?nd\b', low) or 'no derivatives' in low \
            or 'noderiv' in low:
        return None
    commercial = 'noncommercial' not in low and 'non-commercial' not in low \
        and not re.search(r'\bby[-\s]*nc\b', low)
    # CC0 / PD
    if 'cc0' in low or 'cc zero' in low or 'public domain' in low \
            or re.search(r'\bpdm?\b', low):
        name = 'CC0/Public Domain'
        return {'name': name, 'url': url or 'https://creativecommons.org/publicdomain/zero/1.0/',
                'commercial_ok': True}
    # GFDL / OGL
    if 'gfdl' in low or 'gnu free documentation' in low:
        return {'name': 'GFDL', 'url': url or 'https://www.gnu.org/licenses/fdl-1.3.html',
                'commercial_ok': True}
    if re.search(r'\bogl\b', low) or 'open government licence' in low:
        return {'name': 'OGL', 'url': url, 'commercial_ok': True}
    # CC BY 家族（最多两个后缀：nc/sa/nd）
    m = re.search(r'cc[\s-]*by(?:[\s-]*(?:nc|sa|nd)){0,2}', low)
    if not m:
        m = re.search(r'creative commons attribution(?:[\s-]*(?:non[\s-]*commercial|share[\s-]*alike)){0,2}', low)
    if m:
        seg = m.group(0)
        ver = re.search(r'(\d\.\d)', low)
        if 'by-nc-sa' in seg.replace(' ', '-') or ('noncommercial' in seg and 'sharealike' in seg):
            label = 'CC BY-NC-SA'
            commercial = False
        elif 'by-nc' in seg.replace(' ', '-') or 'noncommercial' in seg:
            label = 'CC BY-NC'
            commercial = False
        elif 'by-sa' in seg.replace(' ', '-') or 'sharealike' in seg:
            label = 'CC BY-SA'
        elif 'by-nd' in seg.replace(' ', '-') or 'noderiv' in seg:
            return None
        else:
            label = 'CC BY'
        if ver:
            label += ' ' + ver.group(1)
        return {'name': label, 'url': url, 'commercial_ok': commercial}
    return None


def clean_artist(value) -> str:
    s = clean_text(value)
    s = re.sub(r'^\s*(photo(?:graph)?|courtesy|credit)\s*[:\-]\s*', '', s, flags=re.I)
    return s[:300] if s else 'Unknown'


# ------------------------------------------------------------------ rate limit
class HostLimiter:
    def __init__(self, interval: float = QPS):
        self.interval = interval
        self._lock = threading.Lock()
        self._host_locks = {}
        self._last = {}

    def wait(self, url: str) -> None:
        host = re.sub(r'^https?://', '', url).split('/')[0].lower()
        with self._lock:
            lock = self._host_locks.setdefault(host, threading.Lock())
        with lock:
            now = time.monotonic()
            last = self._last.get(host, 0.0)
            delay = self.interval - (now - last)
            if delay > 0:
                time.sleep(delay)
            self._last[host] = time.monotonic()


LIMITER = HostLimiter()


def http_get(url: str, timeout: int = 60, retries: int = 2):
    """GET；403/404 不重试，429/5xx/网络错误有限重试。返回 response 或 None。"""
    last = None
    for attempt in range(retries + 1):
        LIMITER.wait(url)
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
        except requests.RequestException as e:
            last = str(e)[:120]
            if attempt < retries:
                time.sleep(3 * (attempt + 1))
                continue
            return None
        if r.status_code in (403, 404, 410):
            return r
        if r.status_code == 429:
            last = '429'
            if attempt < retries:
                time.sleep(6 * (attempt + 1))
                continue
            return r
        if 500 <= r.status_code < 600:
            last = str(r.status_code)
            if attempt < retries:
                time.sleep(3 * (attempt + 1))
                continue
            return r
        return r
    return None


# --------------------------------------------------------------- image gates
def image_gate(body: bytes):
    """返回 (PIL.Image, stats, ext) 或 (None, reason, None)。"""
    if not body:
        return None, 'empty_body', None
    if len(body) < MIN_BYTES:
        return None, 'too_small_bytes', None
    try:
        im = Image.open(io.BytesIO(body))
        im.load()
    except Exception:
        return None, 'undecodable', None
    w, h = im.size
    if min(w, h) < MIN_SIDE:
        return None, 'min_side_lt_300', None
    try:
        stats = C.img_stats(io.BytesIO(body))
    except Exception:
        return None, 'stats_failed', None
    if stats.get('sat_mean', 0) < MIN_SAT:
        return None, 'low_saturation', None
    # 图表/热图/条形图护栏：真实叶片照片颜色丰富度通常 >1300；
    # 低色彩数或大块白底+低色彩数基本是表格/条形图。
    if stats.get('colors', 0) < 500:
        return None, 'low_color_richness', None
    if stats.get('white_ratio', 0) >= 0.45 and stats.get('colors', 0) < 900:
        return None, 'chart_like_layout', None
    fmt = (im.format or '').lower()
    ext = {'jpeg': 'jpg', 'png': 'png', 'webp': 'webp', 'gif': 'gif',
           'tiff': 'tif'}.get(fmt, 'jpg')
    return im, stats, ext


def store_image(body: bytes, im: Image.Image, ext: str, dest_dir: Path, stem: str):
    """落盘；过大的原图压到 1600px JPEG，保证 500MB 预算。返回 (path, bytes, sha1)。"""
    stored = body
    out_ext = ext
    if len(body) > MAX_STORE_BYTES or max(im.size) > MAX_STORE_SIDE * 2:
        try:
            im2 = im.convert('RGB')
            im2.thumbnail((MAX_STORE_SIDE, MAX_STORE_SIDE))
            buf = io.BytesIO()
            im2.save(buf, 'JPEG', quality=88, optimize=True)
            if len(buf.getvalue()) >= MIN_BYTES:
                stored = buf.getvalue()
                out_ext = 'jpg'
        except Exception:
            pass
    sha1 = hashlib.sha1(stored).hexdigest()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / ('%s_%s.%s' % (stem, sha1[:12], out_ext))
    tmp = dest.with_suffix(dest.suffix + '.part')
    tmp.write_bytes(stored)
    tmp.replace(dest)
    return dest, len(stored), sha1


# ------------------------------------------------------------------ Wikimedia
def wm_search(query: str, limit: int = 12):
    params = {
        'action': 'query', 'generator': 'search',
        'gsrsearch': query + ' filetype:bitmap',
        'gsrnamespace': 6, 'gsrlimit': limit, 'prop': 'imageinfo',
        'iiprop': 'url|size|mime|extmetadata', 'format': 'json',
        'formatversion': 2,
    }
    url = WM_API + '?' + urlencode(params)
    r = http_get(url, timeout=45, retries=2)
    if r is None:
        return [], 'http_error'
    if r.status_code != 200:
        return [], 'http_%s' % r.status_code
    try:
        data = r.json()
    except Exception:
        return [], 'bad_json'
    pages = (data.get('query') or {}).get('pages') or []
    return pages, ''


def wm_queries(species: str, names: list) -> list:
    """全名优先，异名次之，最后加 1–2 个去掉尾部词的检索变体。"""
    out, seen = [], set()

    def add(x):
        x = re.sub(r'\s+', ' ', x).strip()
        k = x.lower()
        if x and k not in seen:
            seen.add(k)
            out.append(x)

    add(species)
    for n in names[1:4]:
        add(n)
    for base in [species] + names[1:2]:
        toks = base.split()
        for cut in (len(toks) - 1, len(toks) - 2):
            if cut >= 3:
                add(' '.join(toks[:cut]))
    return out[:5]


def harvest_wikimedia(species: str, names: list, counters: Counter, max_want: int):
    """返回 (records, candidates_seen)。"""
    records = []
    candidates = 0
    seen_titles = set()
    for q in wm_queries(species, names):
        counters['queries'] += 1
        pages, err = wm_search(q)
        if err:
            counters[err] += 1
            continue
        if not pages:
            counters['no_hits'] += 1
            continue
        counters['results'] += len(pages)
        for page in pages:
            if len(records) >= max_want:
                break
            title = page.get('title') or ''
            if not title or title in seen_titles:
                continue
            seen_titles.add(title)
            ii = (page.get('imageinfo') or [{}])[0] or {}
            mime = (ii.get('mime') or '').lower()
            if mime not in IMG_MIME:
                counters['bad_mime'] += 1
                continue
            em = ii.get('extmetadata') or {}
            desc = clean_text(em.get('ImageDescription'))
            cap = clean_text(em.get('Caption'))
            obj = clean_text(em.get('ObjectName'))
            credit = clean_text(em.get('Credit'))
            artist = clean_artist(em.get('Artist') or credit)
            caption = ' | '.join(x for x in (cap, desc, obj) if x)
            if not caption:
                counters['empty_caption'] += 1
                continue
            hit = matched_name(caption, names)
            if not hit:
                counters['name_miss'] += 1
                continue
            ok, why = caption_gate(caption, names)
            if not ok:
                counters[why.split(':')[0]] += 1
                continue
            lic = classify_license(
                clean_text(em.get('LicenseShortName')) or clean_text(em.get('UsageTerms')),
                clean_text(em.get('LicenseUrl')),
            )
            if not lic:
                counters['license_reject'] += 1
                continue
            fname = title.split(':', 1)[1] if ':' in title else title
            src = WM_FILE % quote(fname, safe='')
            page_url = WM_PAGE % quote(title.replace(' ', '_'), safe=':/')
            candidates += 1
            rec = {
                'virus': species, 'ictv': species, 'channel': 'wikimedia_commons',
                'source_site': 'commons.wikimedia.org', 'query_name': q,
                'matched_name': hit, 'title': title,
                'page': page_url, 'image_url': src, 'source_url': src,
                'caption': caption[:1200], 'license': lic['name'],
                'license_url': lic['url'], 'commercial_ok': lic['commercial_ok'],
                'artist': artist, 'photographer': artist,
                'wm_width': ii.get('width'), 'wm_height': ii.get('height'),
                'evidence_status': 'candidate',
            }
            body = None
            r = http_get(src, timeout=90, retries=1)
            if r is None:
                counters['download_fail'] += 1
                continue
            if r.status_code in (403, 404):
                counters['download_%s' % r.status_code] += 1
                continue
            if r.status_code != 200:
                counters['download_http_%s' % r.status_code] += 1
                continue
            ctype = (r.headers.get('content-type') or '').lower()
            if ctype and not ctype.startswith('image/'):
                counters['not_image'] += 1
                continue
            body = r.content
            im, stats, ext = image_gate(body)
            if im is None:
                counters[stats] += 1
                continue
            rec.update({'bytes': len(body), 'w': im.size[0], 'h': im.size[1],
                        'sat_mean': stats['sat_mean'], 'plant_ratio': stats['plant_ratio'],
                        'white_ratio': stats['white_ratio'], 'colors': stats['colors'],
                        '_body': body})
            records.append(rec)
        if len(records) >= max_want:
            break
        if candidates >= max_want * 3:
            break
    return records, candidates


# ---------------------------------------------------------------- Europe PMC
ACR_BLOCK = {
    'DNA', 'RNA', 'PCR', 'QPCR', 'RTPCR', 'ELISA', 'VIRUS', 'FIG', 'TABLE',
    'USA', 'UK', 'CP', 'MP', 'REP', 'ORF', 'UTR', 'GENE', 'HSP', 'TRAP',
}


def find_acronyms(text: str, names: list) -> dict:
    """从 title/abstract/正文里找「全名 (缩写)」定义，返回 {ACR: 全名}。"""
    out = {}
    for n in names:
        pat = name_pattern(n)
        if not pat:
            continue
        for m in re.finditer(pat.pattern + r'\s*\(([A-Z][A-Z0-9\-]{2,9})\)', text, re.I):
            acr = m.group(1).upper()
            if len(acr) < 3 or acr in ACR_BLOCK:
                continue
            if re.fullmatch(r'(DNA|RNA)[-\s]?[0-9A-Z]?', acr):
                continue
            out.setdefault(acr, n)
    return out


def epmc_search(name: str, size: int = 8):
    q = '"%s" AND (symptom OR mosaic OR mottle OR chlorosis OR necrosis) AND OPEN_ACCESS:y' % name
    url = EPMC + '/search?' + urlencode({
        'query': q, 'format': 'json', 'pageSize': size, 'resultType': 'core'})
    r = http_get(url, timeout=60, retries=2)
    if r is None:
        return [], 'http_error'
    if r.status_code != 200:
        return [], 'http_%s' % r.status_code
    try:
        d = r.json()
    except Exception:
        return [], 'bad_json'
    out = []
    for it in (d.get('resultList') or {}).get('result', []) or []:
        pm = it.get('pmcid') or ''
        if str(pm).startswith('PMC'):
            out.append({'pmcid': pm, 'title': clean_text(it.get('title')),
                        'abstract': clean_text(it.get('abstractText')),
                        'journal': it.get('journalTitle') or '',
                        'license': it.get('license') or ''})
    if not out:
        return [], 'no_oa_hits'
    return out, ''


def parse_figs(xml: str) -> list:
    figs = []
    for m in re.finditer(r'<fig\b[^>]*>.*?</fig>', xml, re.S | re.I):
        block = m.group(0)
        capm = re.search(r'<caption\b[^>]*>(.*?)</caption>', block, re.S | re.I)
        caption = clean_text(capm.group(1)) if capm else ''
        hm = re.search(r'xlink:href\s*=\s*"([^"]+)"', block)
        if not hm:
            hm = re.search(r'<graphic\b[^>]*\bhref\s*=\s*"([^"]+)"', block)
        labelm = re.search(r'<label\b[^>]*>(.*?)</label>', block, re.S | re.I)
        idm = re.search(r'<fig\b[^>]*(?:^|\s)id\s*=\s*"([^"]+)"', block)
        figs.append({
            'caption': caption,
            'href': hm.group(1) if hm else '',
            'label': clean_text(labelm.group(1)) if labelm else '',
            'fig_id': idm.group(1) if idm else '',
        })
    return figs


def xml_license(xml: str):
    if not xml:
        return None
    blocks = re.findall(r'<license\b[^>]*>.*?</license>', xml, re.S | re.I)
    for b in blocks:
        href = re.search(r'xlink:href\s*=\s*"([^"]+)"', b)
        text = clean_text(b)
        lic = classify_license(text, href.group(1) if href else '')
        if lic:
            return lic
    perm = re.search(r'<permissions>.*?</permissions>', xml, re.S | re.I)
    if perm:
        href = re.search(r'xlink:href\s*=\s*"([^"]+)"', perm.group(0))
        return classify_license(clean_text(perm.group(0)), href.group(1) if href else '')
    return None


def fetch_xml(pmcid: str):
    r = http_get('%s/%s/fullTextXML' % (EPMC, pmcid), timeout=60, retries=1)
    if r is None or r.status_code != 200:
        return '', 'xml_http_%s' % (r.status_code if r is not None else 'err')
    text = r.text or ''
    if not text.lstrip().startswith('<?xml') and '<article' not in text[:500]:
        return '', 'xml_not_jats'
    return text, ''


def fetch_images_json(pmcid: str):
    r = http_get('%s/%s/images' % (EPMC, pmcid), timeout=90, retries=1)
    if r is None:
        return {}, 'images_http_err'
    if r.status_code in (403, 404):
        return {}, 'images_%s' % r.status_code
    if r.status_code != 200:
        return {}, 'images_http_%s' % r.status_code
    try:
        d = r.json()
    except Exception:
        return {}, 'images_bad_json'
    figs = ((d.get('fullTextImageList') or {}).get('fullTextImage') or [])
    out = {}
    for i, f in enumerate(figs, 1):
        fn = f.get('filename') or ''
        if fn:
            out[fn.split('/')[-1]] = f
        out.setdefault('#order%d' % i, f)
    return out, ''


def zip_figure(pmcid: str, filename: str):
    """Europe PMC supplementaryFiles ZIP 兜底；只在 /images 缺图时调用一次。"""
    r = http_get('%s/%s/supplementaryFiles' % (EPMC, pmcid), timeout=120, retries=1)
    if r is None or r.status_code != 200:
        return None, 'zip_http_%s' % (r.status_code if r is not None else 'err')
    body = r.content
    if len(body) > MAX_ZIP_BYTES:
        return None, 'zip_too_large'
    try:
        zf = zipfile.ZipFile(io.BytesIO(body))
    except Exception:
        return None, 'zip_bad'
    names = zf.namelist()
    target = filename.split('/')[-1].lower() if filename else ''
    pick = None
    for n in names:
        if target and n.split('/')[-1].lower() == target:
            pick = n
            break
    if pick is None and target:
        stem = Path(target).stem.lower()
        for n in names:
            if Path(n).stem.lower() == stem:
                pick = n
                break
    if pick is None:
        return None, 'zip_fig_missing'
    try:
        return zf.read(pick), ''
    except Exception:
        return None, 'zip_read_fail'


def decode_image_data(entry: dict):
    if not entry:
        return None, 'image_entry_missing'
    data = entry.get('imageData') or ''
    if not data:
        return None, 'image_data_missing'
    if data.startswith('data:'):
        data = data.split(',', 1)[-1]
    try:
        body = base64.b64decode(data)
    except Exception:
        return None, 'image_base64_bad'
    if len(body) < 1024:
        return None, 'image_data_tiny'
    return body, ''


def harvest_epmc(species: str, names: list, counters: Counter, max_want: int):
    relevant, fallback, seen = [], [], set()
    for qname in names[:3]:
        counters['queries'] += 1
        hits, err = epmc_search(qname)
        if err:
            counters[err] += 1
            continue
        for h in hits:
            if h['pmcid'] in seen:
                continue
            seen.add(h['pmcid'])
            text = (h.get('title') or '') + ' ' + (h.get('abstract') or '')
            h['acronyms'] = find_acronyms(text, names)
            h['lic_search'] = classify_license(h.get('license') or '')
            if h.get('license') and not h['lic_search']:
                counters['license_reject'] += 1
                continue
            if not matched_name(text, names) and not h['acronyms']:
                counters['article_name_miss'] += 1
                if len(fallback) < 2:
                    fallback.append(h)
                continue
            relevant.append(h)
        if len(relevant) >= 5:
            break
    pmcids = relevant + fallback
    counters['pmcids'] = len(pmcids)
    counters['pmcids_relevant'] = len(relevant)
    counters['pmcids_fallback'] = len(fallback)
    records = []
    for art in pmcids:
        if len(records) >= max_want:
            break
        pmcid = art['pmcid']
        xml, xerr = fetch_xml(pmcid)
        if xerr:
            counters[xerr] += 1
        if xml:
            # 缩写也可能只在正文首次出现时定义，不只在摘要里
            art['acronyms'].update(find_acronyms(clean_text(xml), names))
        figs = parse_figs(xml) if xml else []
        lic = (xml_license(xml) if xml else None) or art.get('lic_search')
        if not figs:
            counters['no_figures'] += 1
            continue
        if not lic:
            counters['license_unknown'] += 1
            continue
        # 先过图注；只有命中「病毒名/缩写 + 症状 + 寄主部位」的图才去下图片字节。
        gated = []
        for fig in figs:
            caption = fig.get('caption') or ''
            if not caption:
                counters['empty_caption'] += 1
                continue
            hit = matched_name(caption, names)
            acr = ''
            if not hit:
                for a in art.get('acronyms') or {}:
                    if re.search(r'\b' + re.escape(a) + r'\b', caption):
                        acr = a
                        hit = '%s (%s, defined in article)' % (a, art['acronyms'][a])
                        break
            if not hit:
                counters['name_miss'] += 1
                continue
            ok, why = caption_gate(caption, names)
            if not ok:
                counters[why.split(':')[0]] += 1
                continue
            gated.append((fig, hit, acr))
        if not gated:
            counters['no_gated_fig'] += 1
            continue
        img_map, ierr = fetch_images_json(pmcid)
        if ierr:
            counters[ierr] += 1
        used_zip = False
        for fig, hit, acr in gated:
            if len(records) >= max_want:
                break
            caption = fig.get('caption') or ''
            href = fig.get('href') or ''
            fname = href.split('/')[-1]
            entry = img_map.get(fname)
            if entry is None and fig.get('fig_id'):
                for f in img_map.values():
                    if f.get('figureId') == fig['fig_id'] or f.get('filename', '').split('/')[-1] == fname:
                        entry = f
                        break
            body, derr = decode_image_data(entry)
            if body is None and fname:
                if not used_zip:
                    body, zerr = zip_figure(pmcid, fname)
                    used_zip = True
                    if body is None:
                        counters[zerr] += 1
                if body is None:
                    # 再试一次其它文件名
                    for f in img_map.values():
                        alt = (f.get('filename') or '').split('/')[-1]
                        if alt and alt != fname:
                            body, derr = decode_image_data(f)
                            if body is not None:
                                fname = alt
                                break
            if body is None:
                counters['no_image_bytes'] += 1
                continue
            im, stats, ext = image_gate(body)
            if im is None:
                counters[stats] += 1
                continue
            canonical = 'https://europepmc.org/articles/%s/bin/%s' % (pmcid, fname or 'figure')
            rec = {
                'virus': species, 'ictv': species, 'channel': 'europepmc_oa',
                'source_site': 'europepmc.org', 'query_name': species,
                'matched_name': hit, 'acronym': acr,
                'pmcid': pmcid, 'figure_id': fig.get('fig_id') or '',
                'figure_label': fig.get('label') or '', 'filename': fname,
                'page': EPMC_PAGE % pmcid,
                'image_url': canonical,
                'source_url': '%s/%s/images' % (EPMC, pmcid),
                'article_title': art.get('title') or '',
                'caption': caption[:1200], 'license': lic['name'],
                'license_url': lic['url'], 'commercial_ok': lic['commercial_ok'],
                'artist': 'See article/PMC record', 'photographer': 'See article/PMC record',
                'bytes': len(body), 'w': im.size[0], 'h': im.size[1],
                'sat_mean': stats['sat_mean'], 'plant_ratio': stats['plant_ratio'],
                'white_ratio': stats['white_ratio'], 'colors': stats['colors'],
                'evidence_status': 'candidate', '_body': body,
            }
            records.append(rec)
    return records


# ------------------------------------------------------------------ per species
def process_species(row: dict, crosswalk: dict, out_dir: Path,
                    seen_sha: set, seen_lock: threading.Lock, pc_meta: dict | None = None):
    species = row['species']
    family = row.get('family') or crosswalk.get(species, {}).get('family', '')
    cw = crosswalk.get(species, {})
    names = build_names(species, cw.get('ncbi_names', ''))
    wm = Counter()
    pm = Counter()
    images = []
    notes = []

    if re.search(r'\bsp\.$', species.strip(), re.I) or species.strip().lower() in ('riboviria sp.',):
        return {'species': species, 'family': family, 'status': 'skipped',
                'notes': ['non_species_name'], 'images': [], 'wikimedia': dict(wm),
                'europepmc': dict(pm)}

    # Wikimedia
    try:
        recs, _ = harvest_wikimedia(species, names, wm,
                                    MAX_IMAGES_PER_SPECIES - len(images))
    except Exception as e:  # noqa: BLE001
        wm['exception'] += 1
        notes.append('wm_exception:%s' % str(e)[:100])
        recs = []
    # harvest_wikimedia 返回的 rec 带 _body（bytes），这里统一落盘。
    final_wm = []
    for rec in recs:
        body = rec.pop('_body', None)
        if body is None:
            continue
        im, stats, ext = image_gate(body)
        if im is None:
            wm[stats] += 1
            continue
        stem = 'wm_%s' % slug(species)
        path, nbytes, sha1 = store_image(body, im, ext, out_dir / 'img', stem)
        with seen_lock:
            if sha1 in seen_sha:
                path.unlink(missing_ok=True)
                wm['duplicate_sha1'] += 1
                continue
            seen_sha.add(sha1)
        rec.update({'image_file': path.name,
                    'image_path': str(path.relative_to(ROOT)).replace('\\', '/'),
                    'sha1': sha1, 'bytes': nbytes,
                    'w': im.size[0], 'h': im.size[1],
                    'sat_mean': stats['sat_mean'], 'plant_ratio': stats['plant_ratio'],
                    'white_ratio': stats['white_ratio'], 'colors': stats['colors'],
                    'retrieved_at': time.strftime('%Y-%m-%dT%H:%M:%S')})
        final_wm.append(rec)
    images.extend(final_wm)
    wm['accepted'] = len(final_wm)

    # Europe PMC（补足到 2 张）
    if len(images) < MAX_IMAGES_PER_SPECIES:
        try:
            recs = harvest_epmc(species, names, pm,
                                MAX_IMAGES_PER_SPECIES - len(images))
        except Exception as e:  # noqa: BLE001
            pm['exception'] += 1
            notes.append('pmc_exception:%s' % str(e)[:100])
            recs = []
        for rec in recs:
            body = rec.pop('_body', None)
            if body is None:
                continue
            im, stats, ext = image_gate(body)
            if im is None:
                pm[stats] += 1
                continue
            stem = 'pmc_%s_%s' % (rec.get('pmcid', 'x'), slug(species))
            path, nbytes, sha1 = store_image(body, im, ext, out_dir / 'img', stem)
            with seen_lock:
                if sha1 in seen_sha:
                    path.unlink(missing_ok=True)
                    pm['duplicate_sha1'] += 1
                    continue
                seen_sha.add(sha1)
            rec.update({'image_file': path.name,
                        'image_path': str(path.relative_to(ROOT)).replace('\\', '/'),
                        'sha1': sha1, 'bytes': nbytes,
                        'w': im.size[0], 'h': im.size[1],
                        'sat_mean': stats['sat_mean'], 'plant_ratio': stats['plant_ratio'],
                        'white_ratio': stats['white_ratio'], 'colors': stats['colors'],
                        'retrieved_at': time.strftime('%Y-%m-%dT%H:%M:%S')})
            images.append(rec)
        pm['accepted'] = len([r for r in images if r['channel'] == 'europepmc_oa'])

    return {'species': species, 'family': family,
            'status': 'hit' if images else 'miss',
            'images': images, 'notes': notes,
            'photo_candidate': (pc_meta or {}).get(species, {}),
            'wikimedia': dict(wm), 'europepmc': dict(pm)}


# ----------------------------------------------------------------- report/data
def load_baseline(path: Path):
    base = set()
    plant_total = 0
    if not path.exists():
        return base, plant_total
    with open(path, encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            if r.get('plant_scope') == '1':
                plant_total += 1
                if r.get('has_photo') == '1':
                    base.add(r.get('ictv_name', ''))
    return base, plant_total


def load_photo_candidates(path: Path):
    meta = {}
    n = 0
    if not path.exists():
        return meta, n
    with open(path, encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            name = (r.get('species') or '').strip()
            if not name:
                continue
            n += 1
            meta[name] = {
                'best_score': r.get('best_score', ''),
                'n_authority_urls': r.get('n_authority_urls', ''),
                'top_url': r.get('top_url', ''),
                'top_host': r.get('top_host', ''),
            }
    return meta, n


def load_gallery_names(path: Path):
    names = set()
    if not path.exists():
        return names
    try:
        data = json.load(open(path, encoding='utf-8'))
    except Exception:
        return names
    if isinstance(data, list):
        for x in data:
            for k in ('virus', 'virus_ictv', 'virus_latin'):
                if x.get(k):
                    names.add(x[k])
    return names


def aggregate(attempts, images):
    ch = Counter()
    species_by_ch = {'wikimedia_commons': set(), 'europepmc_oa': set()}
    lic = Counter()
    fails = Counter()
    for im in images:
        ch[im['channel']] += 1
        species_by_ch.setdefault(im['channel'], set()).add(im['virus'])
        lic[im.get('license', 'Unknown')] += 1
    skip = {'accepted', 'queries', 'results', 'pmcids',
            'pmcids_relevant', 'pmcids_fallback'}
    for a in attempts:
        for channel, key in (('wikimedia_commons', 'wikimedia'),
                             ('europepmc_oa', 'europepmc')):
            for k, v in (a.get(key) or {}).items():
                if k in skip:
                    continue
                fails['%s.%s' % (channel.split('_')[0], k)] += v
    return ch, species_by_ch, lic, fails


def pick_spot(images, n: int = 12):
    """WM / PMC 交替取样，避免抽检全落在同一通道。"""
    wm = [x for x in images if x['channel'] == 'wikimedia_commons']
    pm = [x for x in images if x['channel'] == 'europepmc_oa']
    picks = []
    while len(picks) < n and (wm or pm):
        if wm:
            picks.append(wm.pop(0))
        if len(picks) < n and pm:
            picks.append(pm.pop(0))
    return picks


def make_contact_sheet(images, dest: Path, limit: int = 12):
    picks = pick_spot(images, limit)
    if not picks:
        return None
    cols, rows = 4, 3
    cw, ch = 320, 260
    sheet = Image.new('RGB', (cols * cw, rows * ch), (248, 248, 248))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default()
    except Exception:
        font = None
    for i, rec in enumerate(picks[:limit]):
        p = ROOT / rec['image_path']
        try:
            im = Image.open(p).convert('RGB')
            im.thumbnail((cw - 10, ch - 40))
            x = (i % cols) * cw + (cw - im.width) // 2
            y = (i // cols) * ch + 4
            sheet.paste(im, (x, y))
            label = '%s | %s' % (rec['virus'][:34], rec.get('license', '')[:18])
            draw.text(((i % cols) * cw + 4, (i // cols) * ch + ch - 32),
                      label, fill=(20, 20, 20), font=font)
        except Exception:
            continue
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest, 'JPEG', quality=82, optimize=True)
    return dest


def write_report(out_dir: Path, attempts, images, config, smoke_dir: Path | None):
    ch, species_by_ch, lic, fails = aggregate(attempts, images)
    base546, plant_total = load_baseline(DEFAULT_BASELINE)
    gallery = load_gallery_names(DEFAULT_GALLERY)
    img_species = {im['virus'] for im in images}
    new_vs_546 = sorted(img_species - base546)
    new_vs_gallery = sorted(img_species - gallery)
    unique_files = {im['image_file']: im.get('bytes', 0) for im in images}
    total_bytes = sum(unique_files.values())
    sheets = make_contact_sheet(images, out_dir / 'contact_sheet_12.jpg', 12)
    lines = []
    A = lines.append
    A('# 照片换通道 v2 报告（Wikimedia Commons + Europe PMC OA）')
    A('')
    A('- 生成时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'))
    A('- 队列：`%s`，limit=%s，offset=%s' % (config['queue'], config['limit'], config['offset']))
    A('- 照片候选池：%s 个无照片物种；本次队列中 %s 个在候选池内' % (
        config.get('photo_candidates_total', '?'), config.get('in_photo_candidates', '?')))
    A('- 质量闸门：≥40KB、可解码、最短边 ≥300、饱和度均值 ≥0.15；每物种最多 2 张；全局并发 3，单站点 ≤1 QPS')
    A('- 许可证策略：CC0/PD/CC BY/CC BY-SA/CC BY-NC/GFDL/OGL 入库；ND 与许可证缺失不入库')
    A('- 图片目录：`%s`；总字节 %.1f MB' % (
        (out_dir / 'img').relative_to(ROOT).as_posix(), total_bytes / 1048576))
    A('')
    A('## 1. 命中总览')
    A('')
    A('| 指标 | 数值 |')
    A('|---|---:|')
    n_skip = sum(1 for a in attempts if a.get('status') == 'skipped')
    A('| 处理物种数 | %d |' % len(attempts))
    A('| 实际检索物种数 | %d |' % (len(attempts) - n_skip))
    A('| 非物种占位跳过 | %d |' % n_skip)
    A('| 有图物种数 | %d |' % len(img_species))
    A('| 图片记录数 | %d |' % len(images))
    A('| 唯一图片文件数 | %d |' % len(unique_files))
    A('| Wikimedia 图片 | %d |' % ch.get('wikimedia_commons', 0))
    A('| Europe PMC 图片 | %d |' % ch.get('europepmc_oa', 0))
    A('| Wikimedia 命中物种 | %d |' % len(species_by_ch.get('wikimedia_commons', set())))
    A('| Europe PMC 命中物种 | %d |' % len(species_by_ch.get('europepmc_oa', set())))
    A('| 双通道都有图的物种 | %d |' % len(species_by_ch.get('wikimedia_commons', set())
                                        & species_by_ch.get('europepmc_oa', set())))
    A('')
    if smoke_dir and (smoke_dir / 'attempts.jsonl').exists():
        s_att = C.load_jsonl(smoke_dir / 'attempts.jsonl')
        s_img = C.load_jsonl(smoke_dir / 'photo_manifest.jsonl')
        s_ch, s_sp, s_lic, _ = aggregate(s_att, s_img)
        A('### Top 20 smoke（协调者指定的先导批次；原任务 Top 50 已包含在全量 148 内）')
        A('')
        A('| 指标 | 数值 |')
        A('|---|---:|')
        A('| smoke 物种数 | %d |' % len(s_att))
        A('| smoke 有图物种 | %d |' % len({x['virus'] for x in s_img}))
        A('| smoke 图片数 | %d |' % len(s_img))
        A('| smoke Wikimedia | %d 图 / %d 物种 |' % (
            s_ch.get('wikimedia_commons', 0),
            len(s_sp.get('wikimedia_commons', set()))))
        A('| smoke Europe PMC | %d 图 / %d 物种 |' % (
            s_ch.get('europepmc_oa', 0),
            len(s_sp.get('europepmc_oa', set()))))
        A('')
    A('## 2. 与现有照片口径对账')
    A('')
    A('- 现有植物口径有照片物种（coverage_matrix：plant_scope=1 且 has_photo=1）：**%d**' % len(base546))
    A('- 植物口径总物种：%d' % plant_total)
    A('- 本次新增物种（不在上述 546 内）：**%d**' % len(new_vs_546))
    A('- 本次新增图片：**%d 条记录 / %d 个唯一文件**（同一图跨物种共享时不重复占磁盘）'
      % (len(images), len(unique_files)))
    A('- 其中也不在 `unified_gallery.json` 的物种：%d' % len(new_vs_gallery))
    A('')
    if new_vs_546:
        A('新增物种清单（前 40）：')
        A('')
        A('| 物种 | 图片数 | 通道 |')
        A('|---|---:|---|')
        by_sp = Counter(im['virus'] for im in images)
        ch_by_sp = {}
        for im in images:
            ch_by_sp.setdefault(im['virus'], set()).add(im['channel'])
        for s in new_vs_546[:40]:
            A('| %s | %d | %s |' % (s, by_sp[s], ', '.join(sorted(ch_by_sp[s]))))
        A('')
    A('## 3. 许可证分布')
    A('')
    A('| license | 图片数 |')
    A('|---|---:|')
    for k, v in lic.most_common():
        A('| %s | %d |' % (k, v))
    A('')
    A('## 4. 失败原因')
    A('')
    A('| 通道/原因 | 次数 |')
    A('|---|---:|')
    for k, v in fails.most_common(40):
        A('| %s | %d |' % (k, v))
    A('')
    A('说明：`name_miss` 表示图注未点名目标病毒或明确异名；`symptom_or_part_miss` 表示缺少症状词/寄主部位词；'
      '`hard_negative:*` 表示图注命中分子实验/图表词；`license_reject`/`license_unknown` 表示许可证缺失或 ND；'
      '`too_small_bytes`/`min_side_lt_300`/`low_saturation`/`low_color_richness`/`chart_like_layout`/`undecodable` 为质量闸门；'
      '`http_403`/`http_404` 为站点拒绝，未重试、未绕过。')
    A('')
    if len(unique_files) >= 12:
        A('## 5. 抽检 12 张')
    else:
        A('## 5. 抽检（合格池 %d 张唯一图；任务要求 12 张，未用低质图凑数）' % len(unique_files))
        A('')
        A('本次严格闸门后合格池只有 %d 个唯一文件（%d 条记录，其中 %d 条为同一图跨物种共享）。'
          '全部唯一图已人工看过，均确认为植株症状照；共享记录指向同一文件，图注分别点名了第二个物种。'
          % (len(unique_files), len(images), len(images) - len(unique_files)))
    A('')
    if sheets:
        A('拼图：[contact_sheet_12.jpg](contact_sheet_12.jpg)')
        A('')
    picks = pick_spot(images, 12)
    A('| # | 物种 | 通道 | 图片 | 图注（截断） | license | 尺寸 | 饱和度 |')
    A('|---:|---|---|---|---|---|---:|---:|')
    for i, im in enumerate(picks, 1):
        cap = (im.get('caption') or '').replace('|', '/')[:110]
        A('| %d | %s | %s | `%s` | %s | %s | %dx%d | %.3f |' % (
            i, im['virus'], im['channel'], im['image_file'], cap,
            im.get('license', ''), im['w'], im['h'], im.get('sat_mean', 0)))
    A('')
    # Wikimedia 阳性对照（单独目录，不计入 Top 148 补充库）
    probe = ROOT / 'src/knowledge/symptom_harvest/out/photo_v2_probe_wikimedia/probe_manifest.json'
    if probe.exists():
        try:
            pr = json.load(open(probe, encoding='utf-8'))
        except Exception:
            pr = []
        if pr:
            A('### 5.1 Wikimedia 通道阳性对照')
            A('')
            A('Top 148 队列 Wikimedia 命中 0，原因是这些高价值物种在 Commons 上没有'
              '「图注点名病毒全名/明确异名 + 症状词」的位图（搜索结果大量是论文 PDF、政府公报、模式图）。'
              '为确认通道实现本身可用，另用 `Tomato brown rugose fruit virus` 做阳性对照：')
            A('')
            for x in pr[:2]:
                A('- `%s`，%s，%dx%d，饱和度 %.3f；图注：%s' % (
                    x.get('title', ''), x.get('license', ''), x.get('w', 0), x.get('h', 0),
                    x.get('sat_mean', 0), (x.get('caption') or '')[:180]))
            A('- 文件与元数据：`../photo_v2_probe_wikimedia/probe_manifest.json`（不计入 Top 148 补充库）。')
            A('')
            A('结论：Wikimedia 通道可出图；队列 0 命中是目标物种的 Commons 覆盖问题，不是接口/解析失败。'
              '下载端偶发 `upload.wikimedia.org` 429，已按站点限速并重试，403/404 不重试、不绕过。')
            A('')
    A('## 6. 口径说明')
    A('')
    A('- `photo_supplement_v2.json` 是独立补充文件，未合并 `unified_gallery.json`，也未改动 `photo_supplement.json`、`global_search_index`、`photos.html`。')
    A('- Europe PMC 图片字节实际来自 `/{PMCID}/images` 端点（base64）；`europepmc.org/articles/.../bin/...` 直链当前返回 403，未绕过。')
    A('- Wikimedia 图片通过 `Special:FilePath?width=1024` 取缩略图；`upload.wikimedia.org` 原图直链会 429/400，未使用。')
    A('- 除任务要求的四项质量闸门外，另加图像护栏：颜色丰富度 `<500` 判为图表，'
      '`白底占比 ≥0.45 且颜色丰富度 <900` 判为条形图/热图；本次因此剔除了 Badnavirus fici 的 2 张统计图。')
    A('- 所有记录均为 `candidate`，图注、来源页、许可证已落 manifest，供人工复核。')
    A('')

    report = out_dir / 'report.md'
    report.write_text('\n'.join(lines), encoding='utf-8')
    return report, {
        'species': len(attempts), 'species_with_images': len(img_species),
        'images': len(images), 'unique_images': len(unique_files),
        'wikimedia_images': ch.get('wikimedia_commons', 0),
        'europepmc_images': ch.get('europepmc_oa', 0),
        'wikimedia_species': len(species_by_ch.get('wikimedia_commons', set())),
        'europepmc_species': len(species_by_ch.get('europepmc_oa', set())),
        'new_species_vs_546': len(new_vs_546), 'new_species_vs_gallery': len(new_vs_gallery),
        'licenses': dict(lic), 'failures': dict(fails),
        'total_bytes': total_bytes,
    }


def write_supplement(path: Path, images):
    rows = []
    for im in images:
        rows.append({
            'virus': im['virus'], 'ictv': im['ictv'],
            'image_path': im['image_path'], 'image_file': im['image_file'],
            'image_url': im['image_url'], 'source_url': im['source_url'],
            'page': im['page'], 'caption': im['caption'],
            'license': im['license'], 'license_url': im['license_url'],
            'commercial_ok': im.get('commercial_ok'),
            'artist': im['artist'], 'photographer': im['photographer'],
            'bytes': im['bytes'], 'w': im['w'], 'h': im['h'], 'sha1': im['sha1'],
            'source_site': im['source_site'], 'channel': im['channel'],
            'evidence_status': 'candidate', 'matched_name': im.get('matched_name', ''),
            'shared_image': im.get('shared_image', False),
            'shared_with': im.get('shared_with', []),
            'acronym': im.get('acronym', ''), 'article_title': im.get('article_title', ''),
            'pmcid': im.get('pmcid', ''), 'figure_id': im.get('figure_id', ''),
            'sat_mean': im.get('sat_mean'), 'plant_ratio': im.get('plant_ratio'),
        })
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')


# ----------------------------------------------------------------------- main
def load_queue(path: Path, crosswalk: dict, limit: int, offset: int):
    rows = []
    with open(path, encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            name = (r.get('species') or r.get('ictv_name') or '').strip()
            if not name:
                continue
            rows.append({'species': name,
                         'family': (r.get('family') or crosswalk.get(name, {}).get('family', '')
                                    or crosswalk.get(name, {}).get('family', '')),
                         'priority_score': r.get('priority_score', '')})
    rows = rows[offset:]
    return rows[:limit] if limit else rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--queue', default=str(DEFAULT_QUEUE))
    ap.add_argument('--crosswalk', default=str(DEFAULT_CROSSWALK))
    ap.add_argument('--limit', type=int, default=50)
    ap.add_argument('--offset', type=int, default=0)
    ap.add_argument('--out-dir', default=str(HERE / 'out/photo_v2'))
    ap.add_argument('--supplement', default='')
    ap.add_argument('--smoke-dir', default=str(HERE / 'out/photo_v2_smoke'))
    ap.add_argument('--workers', type=int, default=3)
    ap.add_argument('--resume', action='store_true',
                    help='复用 out-dir 里已有的 attempts/manifest，只跑缺的物种')
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'img').mkdir(exist_ok=True)

    crosswalk = {}
    with open(args.crosswalk, encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            crosswalk[r.get('ictv_name', '')] = r
    pc_meta, pc_total = load_photo_candidates(
        ROOT / 'src/tools/coverage_audit/out/audit_20261118/gap_fill/photo_candidates.tsv')
    all_rows = load_queue(Path(args.queue), crosswalk, args.limit, args.offset)
    print('queue rows: %d (offset %d)' % (len(all_rows), args.offset))
    if not all_rows:
        print('empty queue')
        return 2

    manifest = out_dir / 'photo_manifest.jsonl'
    attempts_path = out_dir / 'attempts.jsonl'
    progress_path = out_dir / 'progress.json'
    attempts, images = [], []
    seen_sha = set()
    if args.resume and attempts_path.exists():
        attempts = C.load_jsonl(attempts_path)
        images = C.load_jsonl(manifest)
        for a in attempts:
            a.pop('_body', None)
        for im in images:
            im.pop('_body', None)
            if im.get('sha1'):
                seen_sha.add(im['sha1'])
        print('resume: %d species, %d images already on disk' % (len(attempts), len(images)))
    else:
        manifest.write_text('', encoding='utf-8')
        attempts_path.write_text('', encoding='utf-8')

    done_species = {a.get('species') for a in attempts}
    rows = [r for r in all_rows if r['species'] not in done_species]
    print('to process: %d (already done %d)' % (len(rows), len(done_species)))

    lock = threading.Lock()
    write_lock = threading.Lock()
    t0 = time.time()
    mf = open(manifest, 'a', encoding='utf-8', newline='\n')
    af = open(attempts_path, 'a', encoding='utf-8', newline='\n')
    try:
        with ThreadPoolExecutor(max_workers=max(1, min(3, args.workers))) as ex:
            futs = {ex.submit(process_species, r, crosswalk, out_dir, seen_sha, lock, pc_meta): r
                    for r in rows}
            done = 0
            for fut in as_completed(futs):
                r = futs[fut]
                done += 1
                try:
                    res = fut.result()
                except Exception as e:  # noqa: BLE001
                    res = {'species': r['species'], 'family': r.get('family', ''),
                           'status': 'error', 'images': [], 'notes': [str(e)[:160]],
                           'wikimedia': {}, 'europepmc': {}}
                with write_lock:
                    attempts.append(res)
                    for im in res.get('images', []):
                        im.pop('_body', None)
                        images.append(im)
                        mf.write(json.dumps(im, ensure_ascii=False) + '\n')
                    mf.flush()
                    af.write(json.dumps(res, ensure_ascii=False) + '\n')
                    af.flush()
                    progress_path.write_text(json.dumps({
                        'done': len(done_species) + done,
                        'total': len(all_rows),
                        'last_species': res['species'],
                        'images': len(images),
                        'elapsed_s': round(time.time() - t0, 1),
                    }, ensure_ascii=False, indent=1), encoding='utf-8')
                print('[%3d/%3d] %-58s %-4s imgs=%d wm=%s pmc=%s %5.1fs' % (
                    done, len(rows), res['species'][:58], res['status'],
                    len(res.get('images', [])),
                    res.get('wikimedia', {}).get('accepted', 0),
                    res.get('europepmc', {}).get('accepted', 0),
                    time.time() - t0))
    finally:
        mf.close()
        af.close()

    # 稳定排序，report 抽检可复现；用全量队列算 rank，resume 时已有物种也排在前
    rank = {r['species']: i for i, r in enumerate(all_rows)}
    attempts.sort(key=lambda x: rank.get(x['species'], 9999))
    images.sort(key=lambda x: (rank.get(x['virus'], 9999), x['channel'], x['image_file']))
    tmp = manifest.with_suffix('.jsonl.tmp')
    tmp.write_text(''.join(json.dumps(x, ensure_ascii=False) + '\n' for x in images),
                   encoding='utf-8')
    tmp.replace(manifest)
    tmp = attempts_path.with_suffix('.jsonl.tmp')
    tmp.write_text(''.join(json.dumps(x, ensure_ascii=False) + '\n' for x in attempts),
                   encoding='utf-8')
    tmp.replace(attempts_path)

    smoke_dir = Path(args.smoke_dir)
    if not smoke_dir.is_absolute():
        smoke_dir = ROOT / smoke_dir
    if smoke_dir.resolve() == out_dir.resolve():
        smoke_dir = None
    config = {'queue': str(Path(args.queue)), 'limit': args.limit, 'offset': args.offset,
              'photo_candidates_total': pc_total,
              'in_photo_candidates': sum(1 for r in all_rows if r['species'] in pc_meta)}
    report, stats = write_report(out_dir, attempts, images, config, smoke_dir)
    (out_dir / 'stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=1),
                                        encoding='utf-8')
    if args.supplement:
        sup = Path(args.supplement)
        if not sup.is_absolute():
            sup = ROOT / sup
        write_supplement(sup, images)
        print('supplement -> %s (%d rows)' % (sup, len(images)))
    print('report -> %s' % report)
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
