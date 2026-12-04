# -*- coding: utf-8 -*-
"""收尾：清洗症状句 → 出最终并库补丁 + 报告。

用法：python finalize.py [--apply]
  out/sym_merged/symptoms_final.jsonl      清洗后的每病毒记录（含 evidence 来源链）
  out/sym_merged/symptom_table_patch.json   与 docs/data/symptom_table.json 同 schema（补 symptoms/symptoms_std）
  out/sym_merged/report.md                  交付报告
  --apply 时会把这批记录追加进 docs/data/symptom_table.json（先备份 .bak）
"""
from __future__ import annotations

import json
import random
import re
import shutil
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import append_jsonl, load_jsonl  # noqa: E402
import make_db_patch as mdp  # noqa: E402

ROOT = mdp.ROOT
OUT = mdp.OUT
MERGED = OUT / 'sym_merged'
DOCS_TABLE = ROOT / 'docs/data/symptom_table.json'

# 垃圾句：表单/问答/目录/断片（作用在归一化文本上）
JUNK = re.compile(
    r'(➢|→|•|\bUse:\s|\bStep \d|What exactly|\?\s*–|'
    r'\bdoi:|\bhttp|www\.|\bTable \d|'
    r'^(?:Fig(?:ure)?\.?\s*\d+[.:)]|Lcr|Lmal|SPLCG|CPs?|ORF|aa|nt)\b|'
    r'=\s*[A-Z][a-z]+ [a-z]+ virus)', re.I)
TRUNC = re.compile(r'(\.\.\.\s*$|^\s*\.\.\.)')
MIN_LEN, MAX_KEEP = 45, 8
MD = re.compile(r'[*_`#]+')
WS = re.compile(r'\s+')
STOP = set(('virus viroid satellite associated like putative mild latent leaf leaves mosaic '
            'spot spots ring rings necrosis yellow vein veins curl curling common severe '
            'pathogen unknown uncultured partial isolate strain genome dna beta alpha spp '
            'plant disease cryptic').split())


def toks(name: str) -> list:
    """病毒名里可用于溯源的实词（去掉 virus/leaf/mosaic 这类通用词）。"""
    return [x for x in re.split(r'[^a-z0-9]+', name.lower())
            if len(x) >= 4 and x not in STOP][:4]


def keyphrase(name: str) -> str:
    """整名（去 virus/viroid 尾缀、去 associated/like 等虚词），用于严格溯源。"""
    s = re.sub(r'[^a-z0-9]+', ' ', name.lower()).strip()
    s = re.sub(r'\b(?:virus|viroid|satellite)$', '', s).strip()
    return ' '.join(p for p in s.split() if p not in ('associated', 'like', 'putative'))


def haystack(e: dict) -> str:
    t = ' '.join(((e.get('title') or ''), (e.get('url') or ''), (e.get('sentence') or '')))
    return ' ' + re.sub(r'[^a-z0-9]+', ' ', t.lower()) + ' '


def name_hit(e: dict, ts: list, kp: str = '') -> bool:
    """严格：整名命中；宽松：任一实词命中。"""
    hay = haystack(e)
    if kp and (' ' + kp + ' ') in hay:
        return True
    return any(t in hay for t in ts)


def tier(e: dict, ts: list, kp: str) -> str:
    hay = haystack(e)
    if kp and (' ' + kp + ' ') in hay:
        return 'high'
    return 'medium' if any(t in hay for t in ts) else 'low'


LIG = str.maketrans({'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬀ': 'ff', 'ﬃ': 'ffi',
                      'ﬄ': 'ffl', 'ﬅ': 'ft', 'ﬆ': 'st', '­': '',
                      '‐': '-', '‑': '-', '–': '-', '—': '-'})


def normalize(s: str) -> str:
    """修连字/断词、去 markdown 记号、压空白。"""
    s = (s or '').translate(LIG)
    s = re.sub(r'(?<=[A-Za-z])-\s+(?=[a-z])', '-', s)     # 版式断词：light- or -> light-or
    s = WS.sub(' ', MD.sub('', s)).strip()
    return re.sub(r'\s+([,.;:!?])', r'\1', s)


def clean_sents(ev: list, ts: list, kp: str = '') -> list:
    """去垃圾、去近似重复，整名命中的句子优先，最多留 MAX_KEEP 条。"""
    seen, out = set(), []
    for e in sorted(ev, key=lambda x: ({'high': 0, 'medium': 1, 'low': 2}[tier(x, ts, kp)],)):
        raw = (e.get('sentence') or '')
        s = normalize(raw)
        if len(s) < MIN_LEN or len(s) > 420:
            continue
        if JUNK.search(s) or TRUNC.search(s):
            continue
        if '|' in s or '\t' in s:
            continue
        key = re.sub(r'\W+', ' ', s.lower())[:90]
        if key in seen:
            continue
        seen.add(key)
        out.append({**e, 'sentence': s, 'tier': tier(e, ts, kp)})
        if len(out) >= MAX_KEEP:
            break
    return out


def site_of(e: dict) -> str:
    s = (e.get('site') or '').strip()
    if s and s not in ('?', 'unknown'):
        return s
    try:
        return (urlsplit(e.get('url') or '').hostname or '?').replace('www.', '')
    except Exception:
        return '?'


def main(apply: bool = False) -> dict:
    rows = [r for r in load_jsonl(MERGED / 'symptoms_merged.jsonl') if isinstance(r, dict)]
    final, patch = [], []
    n_before = n_after = 0
    for r in sorted(rows, key=lambda x: (x.get('rank') or 10 ** 9)):
        ts = toks(r['common'])
        kp = keyphrase(r['common'])
        ev = clean_sents(r.get('evidence') or [], ts, kp)
        sents = [e['sentence'] for e in ev]
        n_before += len(r.get('symptom_sentences') or [])
        n_after += len(sents)
        tiers = [e.get('tier') for e in ev]
        n_high = tiers.count('high')
        conf = ('high' if n_high else ('medium' if 'medium' in tiers else
                ('low' if sents else 'none')))
        rec = {**r, 'symptom_sentences': sents,
               'n_name_hit': n_high,
               'confidence': conf,
               'evidence': [{**e, 'site': site_of(e)} for e in ev]}
        final.append(rec)

    fin = MERGED / 'symptoms_final.jsonl'
    if fin.exists():
        fin.unlink()
    for r in final:
        append_jsonl(fin, r)

    # 并库补丁：补 symptoms / symptoms_std / parts_std
    for i, r in enumerate(final, 1):
        ev = r['evidence']
        text = ' ; '.join(r['symptom_sentences'])
        syms = mdp.tags(text, mdp.SYM)
        parts = mdp.tags(text, mdp.PART)
        patch.append({
            'source': 'deepseek_search',
            'entry': str(i),
            'virus': r['common'],
            'host_cn': '', 'host_latin': '', 'family': '',
            'symptoms': '; '.join(s[1] for s in syms),
            'parts': '; '.join(p[1] for p in parts),
            'symptoms_std': mdp.symptom_std(syms),
            'parts_std': mdp.part_std(parts),
            'ictv': r.get('ictv') or '',
            'ref_records': r.get('ref_records'),
            'n_sentences': len(r['symptom_sentences']),
            'confidence': r.get('confidence'),
            'evidence': [{'sentence': e['sentence'], 'url': e.get('url'),
                          'site': e.get('site'), 'title': e.get('title'),
                          'via': e.get('via')} for e in ev],
            'queries': r.get('queries') or [],
            'harvested_at': r.get('harvested_at') or '',
        })
    (MERGED / 'symptom_table_patch.json').write_text(
        json.dumps(patch, ensure_ascii=False, indent=1), encoding='utf-8')

    with_sent = [r for r in final if r['symptom_sentences']]
    lens = sorted(len(r['symptom_sentences']) for r in with_sent)
    sites = Counter(site_of(e) for r in final for e in r['evidence'])
    sites_all = [s for s in sites.most_common() if s[0] != '?']
    stats = {
        'viruses': len(final),
        'with_sentences': len(with_sent),
        'coverage_pct': round(100.0 * len(with_sent) / max(len(final), 1), 1),
        'sentences_raw': n_before,
        'sentences_final': n_after,
        'dropped_pct': round(100.0 * (n_before - n_after) / max(n_before, 1), 1),
        'sentences_per_virus_median': lens[len(lens) // 2] if lens else 0,
        'symptoms_tagged': sum(1 for p in patch if p['symptoms_std']),
        'confidence_high': sum(1 for r in final if r.get('confidence') == 'high'),
        'confidence_medium': sum(1 for r in final if r.get('confidence') == 'medium'),
        'confidence_low': sum(1 for r in final if r.get('confidence') == 'low'),
        'n_sites': len(sites_all),
        'top_sites': sites_all[:20],
        'updated': datetime.now().isoformat(timespec='seconds'),
    }
    (MERGED / 'stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=1),
                                      encoding='utf-8')

    # 抽检
    random.seed(11)
    pool = [r for r in with_sent if len(r['symptom_sentences']) >= 3]
    pick = random.sample(pool, min(24, len(pool)))
    lines = ['# 症状描述抽检（随机 24 个病毒 × 前 3 句）', '']
    for r in pick:
        lines.append('## %s  (%d 句)' % (r['common'], len(r['symptom_sentences'])))
        for e in r['evidence'][:3]:
            lines.append('- %s' % e['sentence'][:240])
            lines.append('  - 来源：%s | %s' % (e.get('site'), (e.get('url') or '')[:110]))
        lines.append('')
    (MERGED / 'sample_review.md').write_text('\n'.join(lines), encoding='utf-8')

    applied = 0
    if apply and DOCS_TABLE.exists():
        bak = DOCS_TABLE.with_suffix('.json.bak')
        if not bak.exists():          # 只备份一次，保留最初的原始表
            shutil.copy2(DOCS_TABLE, bak)
        old = json.loads(DOCS_TABLE.read_text(encoding='utf-8'))
        base = [x for x in old if x.get('source') != 'deepseek_search']
        # 只入库 高/中 置信度且能抽到症状标签的：其余留在 jsonl，避免污染分类库
        add = [p for p in patch if p['n_sentences'] > 0 and p['symptoms_std']
               and p.get('confidence') in ('high', 'medium')]
        base.extend(add)
        DOCS_TABLE.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding='utf-8')
        applied = len(add)
        stats['applied_rows'] = applied
        stats['table_rows_after'] = len(base)
        stats['in_table'] = sum(1 for x in base if x.get('source') == 'deepseek_search')

    report = build_report(stats, final, patch, applied)
    (MERGED / 'report.md').write_text(report, encoding='utf-8')
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    return stats


def build_report(stats: dict, final: list, patch: list, applied: int) -> str:
    top = [r for r in final if r['symptom_sentences']][:15]
    L = ['# 植物病毒症状描述全量补库报告', '',
         '生成时间：%s' % stats['updated'], '',
         '## 一、规模', '',
         '| 指标 | 数值 |', '| --- | --- |',
         '| 目标病毒（crosswalk 未覆盖） | %d |' % stats['viruses'],
         '| 抓到症状描述的病毒 | %d（%.1f%%）|' % (stats['with_sentences'], stats['coverage_pct']),
         '| 症状句总数（清洗前 → 后） | %d → %d（丢弃 %.1f%%）|'
         % (stats['sentences_raw'], stats['sentences_final'], stats['dropped_pct']),
         '| 每病毒句数中位数 | %d |' % stats['sentences_per_virus_median'],
         '| 自动归类出症状标签的病毒 | %d |' % stats['symptoms_tagged'],
         '| 溯源置信度 高/中/低 | %d / %d / %d |'
         % (stats['confidence_high'], stats['confidence_medium'], stats['confidence_low']),
         '| 来源站点数 | %d |' % stats['n_sites'],
         '| docs/data/symptom_table.json 内本次记录 | %d 条（表内总行数 %s）|'
         % (stats.get('in_table', applied), stats.get('table_rows_after', '—')), '',
         '## 二、来源站点 Top 20', '', '| 站点 | 引用句数 |', '| --- | --- |']
    for s, n in stats['top_sites']:
        L.append('| %s | %d |' % (s.replace('|', '\\|'), n))
    L += ['', '## 三、头部病毒示例（按参考文献数排序）', '']
    for r in top:
        L.append('### %s（%s）— %d 句' % (r['common'], r.get('ictv') or '', len(r['symptom_sentences'])))
        p = next((x for x in patch if x['virus'] == r['common']), None)
        if p and p['symptoms_std']:
            L.append('中文症状标签：%s' % p['symptoms_std'])
        for e in r['evidence'][:3]:
            L.append('- %s' % e['sentence'][:230])
            L.append('  - %s | %s' % (e.get('site'), (e.get('url') or '')[:100]))
        L.append('')
    L += ['## 四、文件', '',
          '- `out/sym_merged/symptoms_final.jsonl` 每病毒一条，`evidence[]` 保留逐句来源（url/site/title/via）',
          '- `out/sym_merged/symptom_table_patch.json` 与线上 `docs/data/symptom_table.json` 同 schema 的补丁表',
          '- `out/sym_merged/sample_review.md` 随机抽检 24 条',
          '- `out/sym_merged/stats.json` 统计', '',
          '## 五、方法', '',
          '1. 缺口表：`docs/data/species_crosswalk.tsv` 中 `in_photo_db=0 且 in_symptom_db=0` 的 4,732 行，'
          '经 `name_mapping.tsv` 换回俗名、清洗地名/分离物标记后得 4,688 个病毒，按 `ref_records` 降序。',
          '2. DeepSeek Search（`/v1/tools/search`，每病毒 2 条查询、20 条结果）取摘要句；'
          '对有潜力但摘要不足的病毒再用 `/v1/tools/fetch` 抓全文（第二轮 654 个）。',
          '3. 句子过滤：必含症状词 + 器官词；剔除其他病毒名（正则删「…… virus」组合名）、序列/系统树/引物/田间试验等噪声、'
          '数字占比过高的表格行。',
          '4. 收尾清洗：去表单/问答/目录/断句式垃圾、去近似重复，每病毒最多 8 句；症状词归一到「中文 英文」双语标签。', '']
    return '\n'.join(L)


if __name__ == '__main__':
    main('--apply' in sys.argv)
