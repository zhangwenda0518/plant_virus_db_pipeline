# -*- coding: utf-8 -*-
import ast, io
P = '40.virus_profiles/build_profiles.py'
src = io.open(P, encoding='utf-8').read()
OLD = '''            taxonomy = {
                "realm": lin[0] if full_ranks else "",
                "kingdom": lin[1] if full_ranks else "",
                "phylum": lin[2] if full_ranks else "",
                "class": lin[3] if full_ranks else "",
                "order": order,
                "family": family,
                "genus": genus,
                "species": rec.get("name") or ictv,
                "lineage": lineage,
            }'''
NEW = '''            # 2026-11-29 fix: rank-suffix mapping instead of positional mapping.
            # Positional mapping shifted every rank by one when the lineage carries
            # a subphylum (e.g. Negarnaviricota > Polyploviricotina > Bunyaviricetes):
            # class was filled with the subphylum name (virology review P1).
            _RANK_SUFFIXES = (
                ("viricotina", "subphylum"),
                ("viricetidae", "subclass"),
                ("viricetes", "class"),
                ("viricota", "phylum"),
                ("virineae", "suborder"),
                ("virales", "order"),
                ("virinae", "subfamily"),
                ("viridae", "family"),
                ("viria", "realm"),
                ("virae", "kingdom"),
                ("virus", "genus"),
            )

            def _rank_of(tok):
                if " " in tok:
                    return "species"
                low = tok.lower()
                for _suf, _rk in _RANK_SUFFIXES:
                    if low.endswith(_suf):
                        return _rk
                return ""

            _ranks = {}
            for _tok in lin:
                _rk = _rank_of(_tok)
                if _rk and _rk not in _ranks:
                    _ranks[_rk] = _tok
            taxonomy = {
                "realm": _ranks.get("realm", ""),
                "kingdom": _ranks.get("kingdom", ""),
                "phylum": _ranks.get("phylum", ""),
                "subphylum": _ranks.get("subphylum", ""),
                "class": _ranks.get("class", ""),
                "order": order or _ranks.get("order", ""),
                "family": family or _ranks.get("family", ""),
                "genus": genus or _ranks.get("genus", ""),
                "species": rec.get("name") or ictv,
                "lineage": lineage,
            }'''
assert OLD in src, 'anchor not found'
src = src.replace(OLD, NEW, 1)
for bad in ('????', '->>', '_ranks.get("\u7b56'):
    assert bad not in src, 'corrupt token %r' % bad
io.open(P, 'w', encoding='utf-8', newline='\n').write(src)
ast.parse(io.open(P, encoding='utf-8').read())
print('rank patch OK, ast clean')
