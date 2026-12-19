# -*- coding: utf-8 -*-
"""Repair site-nav script tags where the i18n.js include was injected
inside the site-nav <script> element (open-tag injection bug).
Pattern: <script src="...site-nav..."> <script src="/i18n.js?v=9"></script> </script>
Fix: close site-nav before the i18n include.
Also handles pages where an extra stray </script> got left behind.
"""
import re, os, sys
sys.stdout.reconfigure(encoding='utf-8')
DOCS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'src/web/site')
PAT = re.compile(
    r'(<script src="/lib/site-nav\.js[^"]*">)\s*'
    r'(<script src="/i18n\.js\?v=6"></script>)\s*'
    r'</script>',
    re.I)

fixed = 0
files = []
for root, dirs, files_ in os.walk(DOCS):
    dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules')]
    for fn in files_:
        if not fn.endswith('.html') or '.bak' in fn:
            continue
        p = os.path.join(root, fn)
        t = open(p, encoding='utf-8', errors='replace').read()
        t2 = PAT.sub(r'\1</script>\n\2', t)
        t2 = re.sub(r'</script>\s*</script>\s*(<script src="/i18n\.js)', r'</script>\n\1', t2)
        if t2 != t:
            open(p, 'w', encoding='utf-8', newline='\n').write(t2)
            fixed += 1
            files.append(os.path.relpath(p, DOCS).replace(os.sep, '/'))
print('script-repair files:', fixed)
for f in files:
    print('  ', f)
