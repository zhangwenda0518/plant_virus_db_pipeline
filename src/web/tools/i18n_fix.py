# -*- coding: utf-8 -*-
"""Site-wide i18n fixer for src/web/site/.

Per HTML file (skip *.bak*):
  1. inject <script src="/i18n.js?v=9"></script> if missing
  2. <html lang="zh"> -> <html lang="en">   (i18n.js re-syncs at runtime)
  3. split bilingual text nodes ("En 中文" / "中文 En" / "En / 中文" / "中文 · En")
     into <tag data-i18n="En|中文">En</tag> on the containing tag
  4. apply VOCAB exact-match translations (en/zh pairs) on text nodes
"""
import re, os, sys
sys.stdout.reconfigure(encoding='utf-8')
DOCS = r'D:\桌面\C-host_classify\plant_virus_db_pipeline\docs'
TAG = re.compile(r'<([a-zA-Z][^\s>/]*)((?:[^>"\']|"[^"]*"|\'[^\']*\')*)>([^<>]{1,500})(?=<)')
CJK = re.compile(r'[\u4e00-\u9fff]')
ASCIIRUN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 ()&%+.,\'"\u201c\u201d\u2018\u2019:/\-\u2192\u00b7\u00d7\u2248\u00b1\.\?\!\u2265\u2264\u2260\u2192\u2190]*$')
PROT = re.compile(r'(<script\b.*?</script>|<style\b.*?</style>|<textarea\b.*?</textarea>|<!--.*?-->)', re.S)

def split_label(s):
    """Return (en, zh) if node is an unambiguous bilingual label, else None."""
    s = s.strip()
    if not s or len(s) > 120:
        return None
    if re.search(r'[ぁ-ヿ]', s):
        return None
    if not CJK.search(s):
        return None
    HAS = re.compile(r'[A-Za-z]')
    def pure_cjk(x):
        return bool(CJK.search(x)) and not re.search(r'[A-Za-z0-9]', x)
    m = re.match(r'^(.+?)\s*/\s*(.+)$', s)
    if m:
        a, b = m.group(1).strip(), m.group(2).strip()
        if pure_cjk(a) and not CJK.search(b) and HAS.search(b):
            return (b, a)
        if pure_cjk(b) and not CJK.search(a) and HAS.search(a):
            return (a, b)
    m = re.match(r'^(.+?)\s*·\s*(.+)$', s)
    if m:
        a, b = m.group(1).strip(' ·'), m.group(2).strip(' ·')
        if pure_cjk(z) if False else True:
            pass
        if pure_cjk(a) and not CJK.search(b) and HAS.search(b):
            return (b, a)
        if pure_cjk(b) and not CJK.search(a) and HAS.search(a):
            return (a, b)
    m = re.match(r'^(.{1,60}?)\s+(.+)$', s)
    if m:
        a, b = m.group(1).strip(), m.group(2).strip()
        if (not '://' in a) and pure_cjk(a) and (not CJK.search(b)) and HAS.search(b):
            return (b, a)
        if (not '://' in b) and pure_cjk(b) and (not CJK.search(a)) and HAS.search(a):
            return (a, b)
    return None
def process_file(path):
    raw = open(path, 'rb').read()
    crlf = b'\r\n' in raw
    bom = raw.startswith(b'\xef\xbb\xbf')
    t = raw.decode('utf-8-sig', errors='replace')
    orig = t
    if '.bak' in os.path.basename(path):
        return False
    if '<html' not in t.lower():
        return False
    changed = False
    # 2. html lang
    if '<html lang="zh">' in t or 'lang="zh-CN"' in t:
        t = t.replace('<html lang="zh">', '<html lang="en">')
        t = t.replace('lang="zh-CN"', 'lang="en"')
        changed = True
    # 1. inject i18n.js
    if 'i18n.js' not in t:
        sn = t.find('site-nav.js')
        if sn != -1:
            cs = t.find('</script>', sn)
            eol = (cs + 9) if cs != -1 else (t.find('>', sn) + 1)
            inject = '\n<script src="/i18n.js?v=9"></script>'
            t = t[:eol] + inject + t[eol:]
        elif '</body>' in t:
            t = t.replace('</body>', '<script src="/i18n.js?v=9"></script>\n</body>', 1)
        changed = True

    # split protected segments
    parts = PROT.split(t)
    out = []
    for k, seg in enumerate(parts):
        if k % 2 == 1:
            out.append(seg)
            continue
        if '<html' in seg[:200] or not seg:
            out.append(seg)
            continue
        def fixseg(m):
            tagname, attrs, node = m.group(1), m.group(2), m.group(3)
            low = tagname.lower()
            if low in ('pre', 'code', 'kbd') or 'data-i18n' in attrs:
                return m.group(0)
            pair = VOCAB.get(norm(node)) or VOCAB_RE.get(node.strip()) if False else VOCAB.get(norm(node))
            if not pair:
                pair = split_label(node)
            if not pair:
                return m.group(0)
            en, zh = pair
            en_attr = en.replace('"', '&quot;')
            zh_attr = zh.replace('"', '&quot;')
            newtag = '<' + tagname + attrs + ' data-i18n="' + en_attr + '|' + zh_attr + '">' + en
            return newtag
        out.append(TAG.sub(fixseg, seg))

    t2 = ''.join(out)
    if t2 != orig:
        tmp = path + '.i18nfix.tmp'
        data = t2.replace(chr(13)+chr(10), chr(10))
        if crlf:
            data = data.replace(chr(10), chr(13)+chr(10))
        data = data.encode('utf-8')
        if bom:
            data = bytes([239, 187, 191]) + data
        with open(tmp, 'wb') as fh:
            fh.write(data)
        os.replace(tmp, path)
        return True
    return False

def norm(s):
    return ' '.join(s.split())

def build_vocab_variants(vocab):
    """vocab: list of (en, zh). Build lookup: all display variants -> (en, zh)."""
    lookup = {}
    regex_entries = []
    for en, zh in vocab:
        vs = [en, zh, en + ' ' + zh, zh + ' ' + en,
              en + ' / ' + zh, zh + ' / ' + en,
              en + ' · ' + zh, zh + ' · ' + en,
              en + '/' + zh, zh + '/' + en]
        for v in vs:
            lookup.setdefault(norm(v), (en, zh))
    return lookup, regex_entries


def main():
    global VOCAB
    VOCAB = {}
    _load_vocab_modules()
    fixed = 0
    for root, dirs, files in os.walk(DOCS):
        dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules')]
        for fn in files:
            if not fn.endswith('.html') or '.bak' in fn:
                continue
            p = os.path.join(root, fn)
            try:
                if process_file(p):
                    fixed += 1
            except Exception as e:
                print('ERR', p, e)
    print('fixed', fixed, 'files')


def _load_vocab_modules():
    """Load tools/i18n_vocab.py plus any tools/i18n_vocab_*.py modules."""
    global VOCAB
    here = os.path.dirname(os.path.abspath(__file__))
    mods = ['i18n_vocab']
    try:
        mods += [fn[:-3] for fn in sorted(os.listdir(here))
                 if fn.startswith('i18n_vocab_') and fn.endswith('.py')]
    except OSError:
        pass
    for m in mods:
        try:
            mod = __import__(m)
            v = getattr(mod, 'VOCAB', None)
            if v:
                lookup, _ = build_vocab_variants(v)
                for k, val in lookup.items():
                    VOCAB.setdefault(k, val)
        except Exception as e:
            print('vocab module error', m, e)


if __name__ == '__main__':
    main()
