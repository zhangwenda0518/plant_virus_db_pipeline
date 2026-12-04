# -*- coding: utf-8 -*-
import ast, io
P = '3.virus_explorer/app.py'
s = io.open(P, encoding='utf-8').read()

# 1) bump cache version
s = s.replace('_AI_SUMMARY_CACHE_VER = 4', '_AI_SUMMARY_CACHE_VER = 5', 1)

# 2) numeric discipline rules
EN_OLD = 'Do not invent facts.%s"\n        ) % (sp, fact_block)'
EN_NEW = ('Do not invent facts. NUMERIC RULE: never generate any count yourself; any number of '
          'sequences/hosts/countries/primers/papers must be copied verbatim from DATABASE FACTS, '
          'and if a count is absent from the facts omit the number entirely.%s"\n        ) % (sp, fact_block)')
assert EN_OLD in s
s = s.replace(EN_OLD, EN_NEW, 1)
ZH_OLD = '只使用知识库片段、库内数据和下方事实，来自知识库的关键结论一律用 [n] 标注；不要编造。%s"'
ZH_NEW = ('只使用知识库片段、库内数据和下方事实，来自知识库的关键结论一律用 [n] 标注；不要编造。'
          '数字纪律：不要自行生成任何计数，序列/寄主/国家/引物/文献等数量必须逐字采用下方「平台数据库权威事实」，'
          '事实中没有的计数一律不写数字。%s"')
assert ZH_OLD in s
s = s.replace(ZH_OLD, ZH_NEW, 1)

# 3) db_counts + number qc in cache payload
OLD3 = '''        payload = {
            "schema": _AI_SUMMARY_SCHEMA,
            "slug": slug,'''
NEW3 = '''        db_counts = _ai_db_counts(slug)
        answer = data.get("answer") or ""
        ai_nums = sorted({int(x.replace(",", "")) for x in
                          re.findall(r"(\d[\d,]{2,})\s*(?:条序列|条 accession|sequence records|sequences)", answer)})
        mism = [n for n in ai_nums if db_counts and n not in
                {db_counts.get("sequences"), db_counts.get("hosts"), db_counts.get("countries")}]
        payload = {
            "schema": _AI_SUMMARY_SCHEMA,
            "db_counts": db_counts,
            "number_qc": ("numbers_in_text_differ_from_db" if mism else "ok"),
            "ai_numbers_seen": ai_nums,
            "slug": slug,'''
assert OLD3 in s
s = s.replace(OLD3, NEW3, 1)

# 4) helper function before _ai_write_cache
HELPER = '''def _ai_db_counts(slug):
    """Authoritative counts for the payload (sequences/hosts/countries/hosts_curated)."""
    out = {}
    try:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        seq_p = os.path.join(base, "docs", "data", "virus_omics", slug + ".sequences.json")
        if os.path.exists(seq_p):
            with open(seq_p, encoding="utf-8") as fh:
                out["sequences"] = int(json.load(fh).get("total") or 0)
        prof_p = os.path.join(base, "docs", "data", "virus_pages", slug + ".json")
        if os.path.exists(prof_p):
            with open(prof_p, encoding="utf-8") as fh:
                c = (json.load(fh).get("counts") or {})
            out["hosts"] = int(c.get("hosts") or 0)
            out["countries"] = int(c.get("countries") or 0)
            out["primers"] = int(c.get("primers") or 0)
    except Exception:
        pass
    return out


def _ai_write_cache(slug, lang, name, ictv, data):'''
OLD4 = 'def _ai_write_cache(slug, lang, name, ictv, data):'
assert OLD4 in s
s = s.replace(OLD4, HELPER, 1)

for bad in ('\u7b56', '????', 'NPCISUB'):
    assert bad not in s, 'corrupt %r' % bad
io.open(P, 'w', encoding='utf-8', newline='\n').write(s)
ast.parse(io.open(P, encoding='utf-8').read())
print('AI numbers patch OK, ast clean')
