# -*- coding: utf-8 -*-
"""OA 期刊图片+图注抓取：PLOS（api.plos.org 检索 → 文章页 → figure id → PNG）
与 Frontiers（EuropePMC 按 ISSN 定位 → NLM XML → xml-images）。

每条记录 = 一张"症状照片"候选 + 英文图注（图注就是症状描述，含寄主/部位/表型）。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup
from lxml import etree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (download, get, img_stats, is_symptom_caption, looks_like_photo,  # noqa: E402
                    plant_ratio, score_caption, session, slug)

# ---------------------------------------------------------------- PLOS
PLOS_JOURNAL = {
    'pone': 'plosone', 'ppat': 'plospathogens', 'pgen': 'plosgenetics',
    'pbio': 'plosbiology', 'pcbi': 'ploscompbiol', 'pntd': 'plosntds',
    'pmed': 'plosmedicine', 'pdig': 'plosdigitalhealth', 'pclm': 'plosclimate',
}


def plos_journal(doi: str) -> str | None:
    m = re.match(r'10\.1371/journal\.([a-z]+)\.\d+', doi or '')
    return PLOS_JOURNAL.get(m.group(1)) if m else None


def plos_search(name: str, rows: int = 12, sess=None) -> list:
    """PLOS 检索：优先标题命中，退化为全文短语。"""
    out, seen = [], set()
    for q in ('title:"%s"' % name, '"%s"' % name):
        u = 'https://api.plos.org/search?q=%s&fl=id,title,publication_date&rows=%d&wt=json' % (
            q.replace('"', '%22').replace(' ', '%20').replace(':', '%3A'), rows)
        r = get(u, tries=2, timeout=60, sess=sess)
        if r is None or r.status_code != 200:
            continue
        try:
            docs = r.json()['response']['src/web/site']
        except Exception:
            continue
        for d in docs:
            if d['id'] in seen:
                continue
            seen.add(d['id'])
            out.append(d)
        if len(out) >= rows:
            break
    return out[:rows]


def plos_figures(doi: str, sess=None) -> list:
    """解析 PLOS 文章页的每个 div.figure：figure id + 完整图注 + 图片地址。"""
    j = plos_journal(doi)
    if not j:
        return []
    r = get('https://journals.plos.org/%s/article?id=%s' % (j, doi), tries=2, timeout=90, sess=sess)
    if r is None or r.status_code != 200:
        return []
    soup = BeautifulSoup(r.text, 'lxml')
    figs = []
    for div in soup.select('div.figure'):
        fid = div.get('data-doi') or ''
        if not fid:
            a = div.find('a', href=re.compile(r'id=(10\.1371/journal\.[a-z]+\.\d+\.g\d+)'))
            if a:
                fid = re.search(r'id=(10\.1371/journal\.[a-z]+\.\d+\.g\d+)', a['href']).group(1)
        if not fid or '.g' not in fid:
            continue          # 跳过表格(t00x)
        # 图注在 div.figcaption + 紧随其后的 <p> 里；下载按钮块要排除
        parts = []
        fc = div.select_one('.figcaption')
        label = ''
        if fc:
            label = fc.find('span').get_text(' ', strip=True) if fc.find('span') else ''
            parts.append(fc.get_text(' ', strip=True))
        for p in div.find_all('p'):
            if p.find_parent(class_='figure-inline-download'):
                continue
            if p.find('a', class_='link-target') and len(p.get_text(strip=True)) < 2:
                continue
            t = p.get_text(' ', strip=True)
            if t and not t.lower().startswith('download'):
                parts.append(t)
        cap = re.sub(r'\s+', ' ', ' '.join(parts)).strip()
        label = label[:40]
        figs.append({'fid': fid, 'label': label, 'caption': cap,
                     'journal': j, 'url': 'https://journals.plos.org/%s/article?id=%s' % (j, doi)})
    return figs


def plos_image_url(fid: str, journal: str) -> str:
    # size=inline 稳定返回 PNG；size=large / file?type=large 会超时
    return 'https://journals.plos.org/%s/article/figure/image?id=%s&size=inline' % (journal, fid)


# ------------------------------------------------------------- Frontiers
# EuropePMC 里按 ISSN 精确定位 Frontiers 各刊
FRONTIERS = {
    'fpls': ('Frontiers in Plant Science', '1664-462X', 'plant-science'),
    'fmicb': ('Frontiers in Microbiology', '1664-302X', 'microbiology'),
    'fviro': ('Frontiers in Virology', '2673-818X', 'virology'),
    'fbioe': ('Frontiers in Bioengineering and Biotechnology', '2296-4185', 'bioengineering-and-biotechnology'),
    'fgene': ('Frontiers in Genetics', '1664-8021', 'genetics'),
}


def frontiers_search(name: str, rows: int = 6, sess=None) -> list:
    """用 EuropePMC 的 ISSN 字段把文章限定在 Frontiers 系列（全部 OA）。"""
    isbns = sorted({v[1] for v in FRONTIERS.values()})
    q = '"%s" AND (ISSN:%s)' % (name, ' OR '.join('"%s"' % i for i in isbns))
    u = ('https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%s'
         '&format=json&pageSize=%d&resultType=core&sort=CITED%%20desc'
         % (q.replace('"', '%22').replace(' ', '%20').replace(':', '%3A'), rows))
    r = get(u, tries=2, timeout=60, sess=sess)
    if r is None or r.status_code != 200:
        return []
    try:
        return (r.json().get('resultList') or {}).get('result', [])[:rows]
    except Exception:
        return []


def frontiers_doi_journal(doi: str):
    m = re.match(r'10\.3389/([a-z]+)\.(\d{4})\.(\d+)', doi or '')
    if not m:
        return None
    code, year, artid = m.group(1), m.group(2), m.group(3)
    if code not in FRONTIERS:
        return None
    return {'code': code, 'year': int(year), 'artid': artid,
            'path': FRONTIERS[code][2]}


def frontiers_figures(doi: str, sess=None) -> list:
    """Frontiers 图片地址里的内部 ID 与 DOI 后缀无关（如 2015.00723 → 153997），
    所以必须从文章页取真实 URL；图注从 NLM XML 取（XML 404 的老文章就只留图）。"""
    j = frontiers_doi_journal(doi)
    if not j:
        return []
    base = 'https://www.frontiersin.org/journals/%s/articles/%s' % (j['path'], doi)
    xml_figs = []
    r = get(base + '/xml/nlm', tries=2, timeout=60, sess=sess)
    if r is not None and r.status_code == 200 and b'<fig' in r.content[:400000]:
        try:
            root = etree.fromstring(r.content)
            for fig in root.iter('fig'):
                label = ''.join(fig.xpath('.//label//text()')).strip()
                cap = re.sub(r'\s+', ' ', ' '.join(fig.xpath('.//caption//text()'))).strip()
                g = fig.xpath('.//graphic/@*[local-name()="href"]')
                if not g:
                    continue
                xml_figs.append({'href': g[0], 'label': label[:40], 'caption': cap})
        except Exception as e:  # noqa: BLE001
            print('    ! xml parse %s (%s)' % (doi, str(e)[:60]))

    h = get(base + '/full', tries=2, timeout=90, sess=sess)
    if h is None or h.status_code != 200:
        return []
    m = re.search(r'/files/Articles/(\d+)/xml-images/', h.text)
    if not m:
        return []
    folder = m.group(1)
    names, seen = [], set()
    for nm in re.findall(r'/files/Articles/%s/xml-images/([^"\'<>\\ ]+?)\.(?:webp|jpg|jpeg|png)'
                         % folder, h.text):
        nm = re.sub(r'\.(?:tif|tiff|eps)$', '', nm, flags=re.I)
        if nm not in seen:
            seen.add(nm)
            names.append(nm)

    figs = []
    for f in xml_figs:
        b = re.sub(r'\.(?:tif|tiff|jpg|jpeg|png|eps|webp)$', '', f['href'], flags=re.I)
        if b not in seen:            # XML 的名字和实际 CDN 名对不上 → 名字表里按序兜底
            b = names[len(figs)] if len(figs) < len(names) else b
        figs.append({'href': b, 'label': f['label'], 'caption': f['caption'],
                     'artid': folder, 'url': base + '/full',
                     'img_url': 'https://www.frontiersin.org/files/Articles/%s/xml-images/%s.webp'
                                % (folder, b)})
    if not figs:                     # 无 XML（老文章）→ 只有图没有注，留给后续补
        for b in names:
            figs.append({'href': b, 'label': '', 'caption': '', 'artid': folder,
                         'url': base + '/full',
                         'img_url': 'https://www.frontiersin.org/files/Articles/%s/xml-images/%s.webp'
                                    % (folder, b)})
    return figs


def frontiers_image_url(fig: dict) -> str:
    return fig['img_url']


# ------------------------------------------------------------------ collect
def _doi_tag(doi: str) -> str:
    return re.sub(r'[^0-9a-z]', '', (doi or '').lower())[-10:]


def harvest_plos(virus: str, ictv: str, out_dir: Path, max_articles=8, max_images=10,
                 sess=None) -> list:
    sess = sess or session()
    rows = []
    for d in plos_search(virus, rows=max_articles, sess=sess):
        doi = d['id']
        for f in plos_figures(doi, sess=sess):
            if not is_symptom_caption(f['caption']):
                continue
            if len([r for r in rows if r['image_path']]) >= max_images:
                return rows
            url = plos_image_url(f['fid'], f['journal'])
            gid = f['fid'].split('.')[-1]
            dest = out_dir / ('plos_%s_%s_%s.png' % (slug(virus, 24), _doi_tag(doi), gid))
            meta = download(url, dest, sess=sess)
            row = _row(virus, ictv, 'plos', f, url, dest if meta else None, meta)
            row['article_title'] = (d.get('title') or '')[:160]
            row['article_doi'] = doi
            row['license'] = 'CC BY 4.0 (PLOS)'
            rows.append(row)
    return rows


def harvest_frontiers(virus: str, ictv: str, out_dir: Path, max_articles=5, max_images=10,
                      sess=None) -> list:
    sess = sess or session()
    rows = []
    for h in frontiers_search(virus, rows=max_articles, sess=sess):
        doi = h.get('doi')
        if not doi:
            continue
        for f in frontiers_figures(doi, sess=sess):
            if not is_symptom_caption(f['caption']):
                continue
            if len([r for r in rows if r['image_path']]) >= max_images:
                return rows
            url = f['img_url']
            dest = out_dir / ('front_%s_%s_%s.webp'
                              % (slug(virus, 24), _doi_tag(doi), slug(f['href'], 32)))
            meta = download(url, dest, sess=sess)
            row = _row(virus, ictv, 'frontiers', f, url, dest if meta else None, meta)
            row['article_title'] = (h.get('title') or '')[:160]
            row['article_doi'] = doi
            row['license'] = 'CC BY 4.0 (Frontiers)'
            rows.append(row)
    return rows


def _row(virus, ictv, source, fig, url, dest, meta) -> dict:
    sc = score_caption(fig.get('caption', ''))
    st = img_stats(dest) if (meta and dest) else {'plant_ratio': 0.0, 'sat_mean': 0.0,
                                                  'white_ratio': 1.0, 'colors': 0}
    row = {
        'virus_query': virus, 'virus_ictv': ictv, 'source': source,
        'fig_id': fig.get('fid') or fig.get('href'),
        'fig_label': fig.get('label', ''),
        'caption': fig.get('caption', ''),
        'caption_pos': sc['pos'], 'caption_part': sc['part'], 'neg_hits': sc['neg_hits'],
        'symptom_hits': sc['pos_hits'], 'part_hits': sc['part_hits'],
        'image_url': url,
        'image_path': str(dest) if (dest and meta) else '',
        'bytes': meta['bytes'] if meta else 0,
        'w': meta['w'] if meta else 0,
        'h': meta['h'] if meta else 0,
        'sha1': meta['sha1'] if meta else '',
        'plant_ratio': st['plant_ratio'], 'sat_mean': st['sat_mean'],
        'white_ratio': st['white_ratio'], 'colors': st['colors'],
        'photo_like': bool(looks_like_photo(st)) if meta else False,
        'source_page': fig.get('url', ''),
    }
    return row
