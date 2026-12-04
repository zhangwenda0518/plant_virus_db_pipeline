# -*- coding: utf-8 -*-
import ast, io, json
P = 'scripts/site_pages.py'
s = io.open(P, encoding='utf-8').read()
OLD = '''def sitemap_entries():
    """sitemap 全量条目 = 有 canonical url 的注册页面 + sitemap-only 动态入口。"""
    entries = [dict(p) for p in PAGES if p["url"]]
    entries += [dict(p) for p in SITEMAP_ONLY_PAGES]
    return entries'''
NEW = '''def sitemap_entries():
    """sitemap 全量条目 = 有 canonical url 的注册页面 + sitemap-only 动态入口
    + 每病毒静态实体页 /virus/<slug>/（2026-11-29 可发现性修复）。"""
    entries = [dict(p) for p in PAGES if p["url"]]
    entries += [dict(p) for p in SITEMAP_ONLY_PAGES]
    try:
        import json as _json, os as _os
        idx = _os.path.join(DOCS_ROOT, "data", "virus_pages", "index.json")
        with io.open(idx, encoding="utf-8") as _fh:
            _ents = _json.load(_fh).get("entities") or []
        for _e in _ents:
            _slug = _e.get("s") or ""
            if _slug:
                entries.append({"url": "/virus/%s/" % _slug, "priority": "0.6",
                                "changefreq": "monthly", "sitemap_only": True})
    except Exception:
        pass
    return entries'''
assert OLD in s
s = s.replace(OLD, NEW, 1)
if 'import io' not in s.split('\n\n')[0] and 'import io\n' not in s:
    s = s.replace('import json\n', 'import io\nimport json\n', 1)
io.open(P, 'w', encoding='utf-8', newline='\n').write(s)
ast.parse(io.open(P, encoding='utf-8').read())
print('sitemap patch OK')
