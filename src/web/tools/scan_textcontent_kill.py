# -*- coding: utf-8 -*-
"""Flag elements with data-i18n (textContent semantics) that contain child elements.
i18n.js apply() sets textContent -> child elements would be destroyed at runtime.
"""
import re, os, sys
sys.stdout.reconfigure(encoding='utf-8')
from html.parser import HTMLParser
DOCS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'src/web/site')
VOID = {'br','img','input','meta','link','hr','area','base','col','embed','source','track','wbr'}

class Walker(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.stack = []   # (tag, has_data_i18n_text, has_child)
        self.hits = []
    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            # void child inside a flagged ancestor counts as child
            for s in self.stack:
                if s[1]:
                    s[2] = True
            return
        d = dict(attrs)
        has_txt_i18n = 'data-i18n' in d
        self.stack.append([tag, has_txt_i18n, False])
    def handle_startendtag(self, tag, attrs):
        for s in self.stack:
            if s[1]:
                s[2] = True
    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                t, flag, child = self.stack[i]
                if flag and child:
                    self.hits.append(t)
                # closing this element makes it a child of ancestors
                for s in self.stack[:i]:
                    if s[1]:
                        s[2] = True
                del self.stack[i:]
                break
    def handle_data(self, data):
        pass

total = 0
files = 0
for root, dirs, fs in os.walk(DOCS):
    dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules')]
    for fn in fs:
        if not fn.endswith('.html') or '.bak' in fn:
            continue
        p = os.path.join(root, fn)
        t = open(p, encoding='utf-8', errors='replace').read()
        w = Walker()
        try:
            w.feed(t)
        except Exception:
            continue
        if w.hits:
            files += 1
            total += len(w.hits)
            from collections import Counter
            print(os.path.relpath(p, DOCS).replace(os.sep, '/'), dict(Counter(w.hits)))
print('---- files:', files, 'flagged elements:', total)
