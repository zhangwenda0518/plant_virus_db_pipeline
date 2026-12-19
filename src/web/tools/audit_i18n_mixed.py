"""Audit visible English/Chinese side-by-side text across src/web/site/.

Usage:
    python tools/audit_i18n_mixed.py            # summary + samples
    python tools/audit_i18n_mixed.py --json out.json

Patterns detected in visible text and title/placeholder/aria-label:
  pipe    English｜中文 / English | 中文   (i18n.js v6 auto-handles)
  dot     English · 中文                  (label-value, not auto-split)
  slash   English / 中文                  (not auto-split)
  paren   English（中文） / 中文 (English) (not auto-split)
  adj     adjacent Latin-only / CJK-only inline elements (not auto-split)
"""
import os
import re
import sys
import json
import argparse

DOCS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'src/web/site')
CJK = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]')
LATIN = re.compile(r'[A-Za-z]')
TAG = re.compile(r'<[^>]+>')
SCRIPT = re.compile(r'<script\b.*?</script>', re.S | re.I)
STYLE = re.compile(r'<style\b.*?</style>', re.S | re.I)
COMMENT = re.compile(r'<!--.*?-->', re.S)
ATTR_PAIR = re.compile(r'\b(?:title|placeholder|aria-label)\s*=\s*"([^"]*)"', re.I)
INLINE_PAIR = re.compile(
    r'<(?P<t>[a-zA-Z][\w-]*)\b[^>]*>(?P<a>[^<]{1,80})</(?P=t)>\s*'
    r'<(?P=t)\b[^>]*>(?P<b>[^<]{1,80})</(?P=t)>'
)


def latin_only(s):
    s = s.strip()
    return bool(s) and bool(LATIN.search(s)) and not CJK.search(s)


def cjk_only(s):
    s = s.strip()
    return bool(s) and bool(CJK.search(s)) and not LATIN.search(s)


def has_cjk(s):
    return bool(CJK.search(s or ''))


def side_pair(s, sep, strict=False):
    if s.count(sep) != 1:
        return None
    a, b = s.split(sep)
    a, b = a.strip(), b.strip()
    if not a or not b:
        return None
    if strict:
        # " / " only when the two sides are pure Latin / pure CJK
        if not ((latin_only(a) and cjk_only(b)) or (cjk_only(a) and latin_only(b))):
            return None
    if latin_only(a) and has_cjk(b):
        return ('en', a, 'zh', b)
    if cjk_only(a) and latin_only(b):
        return ('zh', a, 'en', b)
    if has_cjk(a) and latin_only(b):
        return ('zh', a, 'en', b)
    if has_cjk(b) and latin_only(a):
        return ('en', a, 'zh', b)
    return None


PAREN = re.compile(r'^(.*?)[（(]([^（）()]{1,60})[）)]\s*$')


def classify(text):
    """Return list of (kind, snippet) for one visible string."""
    hits = []
    t = ' '.join(text.split())
    if not t:
        return hits
    if len(t) > 400:
        t = t[:400]

    for sep, kind in (('｜', 'pipe'), (' | ', 'pipe')):
        p = side_pair(t, sep)
        if p:
            hits.append((kind, t))

    p = side_pair(t, ' · ')
    if p:
        hits.append(('dot', t))

    p = side_pair(t, ' / ', strict=True)
    if p:
        hits.append(('slash', t))

    m = PAREN.match(t)
    if m:
        outside, inside = m.group(1).strip(), m.group(2).strip()
        if has_cjk(outside) and latin_only(inside):
            hits.append(('paren', t))
        elif latin_only(outside) and has_cjk(inside):
            hits.append(('paren', t))

    return hits


def strip_visible(html):
    body = html.split('</head>', 1)[-1]
    body = COMMENT.sub(' ', body)
    body = SCRIPT.sub(' ', body)
    body = STYLE.sub(' ', body)
    # drop tags but keep a separator so adjacent cells don't merge
    text = TAG.sub('|', body)
    text = re.sub(r'&nbsp;?', ' ', text)
    return text


def scan_file(path, html):
    hits = []
    text = strip_visible(html)
    for chunk in text.split('|'):
        for kind, snippet in classify(chunk):
            hits.append({'kind': kind, 'where': 'text', 'snippet': snippet})
    for m in ATTR_PAIR.finditer(html):
        for kind, snippet in classify(m.group(1)):
            hits.append({'kind': kind, 'where': 'attr', 'snippet': snippet})
    for m in INLINE_PAIR.finditer(html):
        a, b = m.group('a').strip(), m.group('b').strip()
        if (latin_only(a) and cjk_only(b)) or (cjk_only(a) and latin_only(b)):
            hits.append({'kind': 'adj', 'where': 'text', 'snippet': a + ' | ' + b})
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default='')
    ap.add_argument('--limit', type=int, default=40)
    args = ap.parse_args()

    files = []
    for root, dirs, names in os.walk(DOCS):
        dirs[:] = [d for d in dirs if d not in ('node_modules', '.git', 'vendor')]
        for fn in names:
            if not fn.endswith('.html') or '.bak' in fn:
                continue
            p = os.path.join(root, fn)
            try:
                html = open(p, encoding='utf-8', errors='replace').read()
            except OSError:
                continue
            rel = os.path.relpath(p, DOCS).replace(os.sep, '/')
            hits = scan_file(p, html)
            files.append({
                'file': rel,
                'has_i18n': ('i18n.js' in html or 'site-nav.js' in html),
                'hits': hits,
            })

    kinds = {}
    for f in files:
        for h in f['hits']:
            kinds[h['kind']] = kinds.get(h['kind'], 0) + 1

    no_i18n = [f for f in files if not f['has_i18n']]
    with_hits = [f for f in files if f['hits']]
    print('files scanned     :', len(files))
    print('with i18n/site-nav:', sum(1 for f in files if f['has_i18n']))
    print('without i18n      :', len(no_i18n))
    print('files with hits   :', len(with_hits))
    print('hits by kind      :', dict(sorted(kinds.items(), key=lambda x: -x[1])))

    print('\n-- pages WITHOUT i18n/site-nav --')
    for f in no_i18n:
        print('  %-64s hits=%d' % (f['file'], len(f['hits'])))
        for h in f['hits'][:6]:
            print('      [%s/%s] %s' % (h['kind'], h['where'], h['snippet'][:160]))

    for kind in ('dot', 'slash', 'paren', 'adj'):
        rows = []
        for f in files:
            ks = [h for h in f['hits'] if h['kind'] == kind]
            if ks:
                rows.append((len(ks), f, ks))
        rows.sort(key=lambda x: -x[0])
        print('\n-- %s : %d files --' % (kind, len(rows)))
        for n, f, ks in rows[:args.limit]:
            print('  %-62s %4d  i18n=%s' % (f['file'], n, 'Y' if f['has_i18n'] else 'N'))
            for h in ks[:4]:
                print('      %s' % h['snippet'][:170])

    if args.json:
        with open(args.json, 'w', encoding='utf-8') as fh:
            json.dump(files, fh, ensure_ascii=False, indent=1)
        print('\nwrote', args.json)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
