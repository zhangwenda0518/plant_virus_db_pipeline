# -*- coding: utf-8 -*-
"""把回源重建（reground）的产出收尾成可入库的症状表 + 报告。

只收 `verified=True` 的句子（=从我们真正下载的页面/PDF 正文里逐字切出来的）：
  grade A：句子里点名该病毒（tier=high/medium）
  grade B：句子本身没点名，但前后 500 字上下文点名（tier=low）

用法：python finalize_rg.py [--apply]
产出 out/rg_merged/：
  symptoms_verified.jsonl   每病毒一条（含逐句 url/site/tier/verified）
  symptom_table_patch.json  与 docs/data/symptom_table.json 同 schema
  stats.json / report.md / sample_review.md
--apply 会先删掉旧的两类记录（deepseek_search / deepseek_verified）再写入本批。
"""
from __future__ import annotations

import json
import random
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, append_jsonl, load_jsonl  # noqa: E402
import make_db_patch as mdp  # noqa: E402

MERGED = OUT / 'rg_merged'
DOCS_TABLE = mdp.ROOT / 'docs/data/symptom_table.json'
MAX_KEEP = 8


def site_of(u: str) -> str:
    try:
        return (urlsplit(u or '').hostname or '').replace('www.', '')
    except Exception:
        return ''


def collect(prefixes=('rg_rg', 'rg_smoke3', 'rg_smoke2')) -> dict:
    by = {}
    files = []
    for pr in prefixes:
        for p in sorted(OUT.glob('%s*/regrounded.jsonl' % pr)):
            files.append(p)
            for r in load_jsonl(p):
                if not isinstance(r, dict) or not r.get('common'):
                    continue
                k = r['common'].lower().strip()
                cur = by.get(k)
                if cur is None or (r.get('n_verified') or 0) > (cur.get('n_verified') or 0):
                    by[k] = r
    return by, files


def main(apply: bool = False) -> dict:
    MERGED.mkdir(parents=True, exist_ok=True)
    by, files = collect()
    rows = sorted(by.values(), key=lambda r: (r.get('ref_records') or 0) * -1)
    out_rows, patch = [], []
    n_sent_a = n_sent_b = 0
    for r in rows:
        sents = [s for s in (r.get('sentences') or []) if s.get('verified')][:MAX_KEEP]
        a = [s for s in sents if (s.get('tier') or 'low') in ('high', 'medium')]
        b = [s for s in sents if (s.get('tier') or 'low') == 'low']
        n_sent_a += len(a)
        n_sent_b += len(b)
        rec = {'virus': r['common'], 'ictv': r.get('ictv') or '',
               'rank': r.get('rank'), 'ref_records': r.get('ref_records'),
               'n_verified': len(sents), 'n_grade_a': len(a), 'n_grade_b': len(b),
               'grade': 'A' if a else ('B' if b else 'none'),
               'sentences': sents, 'pages': r.get('pages') or [],
               'queries': r.get('queries') or [],
               'harvested_at': r.get('harvested_at') or ''}
        out_rows.append(rec)

    fin = MERGED / 'symptoms_verified.jsonl'
    if fin.exists():
        fin.unlink()
    for r in out_rows:
        append_jsonl(fin, r)

    for i, r in enumerate(out_rows, 1):
        if not r['n_verified']:
            continue
        text = ' ; '.join(s['sentence'] for s in r['sentences'])
        syms = mdp.tags(text, mdp.SYM)
        parts = mdp.tags(text, mdp.PART)
        patch.append({
            'source': 'deepseek_verified',
            'entry': str(i),
            'virus': r['virus'],
            'host_cn': '', 'host_latin': '', 'family': '',
            'symptoms': '; '.join(s[1] for s in syms),
            'parts': '; '.join(p[1] for p in parts),
            'symptoms_std': mdp.symptom_std(syms),
            'parts_std': mdp.part_std(parts),
            'ictv': r['ictv'], 'ref_records': r['ref_records'],
            'n_sentences': r['n_verified'], 'grade': r['grade'],
            'verified': True,
            'evidence': [{'sentence': s['sentence'], 'url': s.get('url'),
                          'site': s.get('site') or site_of(s.get('url')),
                          'title': s.get('title'), 'tier': s.get('tier'),
                          'via': 'page_fetch', 'verified': True} for s in r['sentences']],
            'harvested_at': r['harvested_at'],
        })
    (MERGED / 'symptom_table_patch.json').write_text(
        json.dumps(patch, ensure_ascii=False, indent=1), encoding='utf-8')

    withs = [r for r in out_rows if r['n_verified']]
    lens = sorted(r['n_verified'] for r in withs)
    sites = Counter(s.get('site') or site_of(s.get('url')) for r in out_rows for s in r['sentences'])
    fetched = Counter(p.get('fetch') for r in out_rows for p in (r.get('pages') or []))
    stats = {
        'viruses_scanned': len(out_rows),
        'with_verified': len(withs),
        'pct_verified': round(100.0 * len(withs) / max(len(out_rows), 1), 1),
        'grade_a': sum(1 for r in out_rows if r['grade'] == 'A'),
        'grade_b': sum(1 for r in out_rows if r['grade'] == 'B'),
        'sentences': sum(len(r['sentences']) for r in out_rows),
        'sentences_grade_a': n_sent_a, 'sentences_grade_b': n_sent_b,
        'sentences_per_virus_median': lens[len(lens) // 2] if lens else 0,
        'pages_fetched': sum(len(r.get('pages') or []) for r in out_rows),
        'fetch_ok': fetched.get('html', 0) + fetched.get('pdf', 0),
        'fetch_by_type': dict(fetched),
        'sites': len([s for s in sites if s]),
        'top_sites': [x for x in sites.most_common(15) if x[0]],
        'updated': datetime.now().isoformat(timespec='seconds'),
    }

    applied = in_table = 0
    if apply and DOCS_TABLE.exists():
        base = [x for x in json.loads(DOCS_TABLE.read_text(encoding='utf-8'))
                if x.get('source') not in ('deepseek_search', 'deepseek_verified')]
        base.extend(patch)
        DOCS_TABLE.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding='utf-8')
        applied = len(patch)
        in_table = sum(1 for x in base if x.get('source') == 'deepseek_verified')
        stats['applied_rows'] = applied
        stats['table_rows_after'] = len(base)
        stats['in_table'] = in_table
    (MERGED / 'stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=1),
                                      encoding='utf-8')

    random.seed(7)
    pick = random.sample(withs, min(24, len(withs)))
    L = ['# 回源重建后的症状抽检（随机 24 个病毒）', '',
         '每句都是抓下来的页面/PDF 原文，`url` 可点开核对；grade A=句内点名病毒，B=仅上下文点名。', '']
    for r in pick:
        L.append('## %s（%s）grade=%s，%d 句' % (r['virus'], r['ictv'], r['grade'], r['n_verified']))
        for s in r['sentences'][:3]:
            L.append('- [%s] %s' % (s.get('tier'), s['sentence'][:240]))
            L.append('  - %s | %s' % (s.get('site') or site_of(s.get('url')), (s.get('url') or '')[:110]))
        L.append('')
    (MERGED / 'sample_review.md').write_text('\n'.join(L), encoding='utf-8')

    report = build_report(stats)
    (MERGED / 'report.md').write_text(report, encoding='utf-8')
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    return stats


def build_report(st: dict) -> str:
    L = ['# 症状描述「回源可核对」重建报告', '',
         '生成时间：%s' % st['updated'], '',
         '## 一、为什么重做', '',
         '上一版把 DeepSeek Search 返回的 `snippet` 和 `summary` 都当成了原文。回源审计（60 条抽样）显示：',
         '可达页面里只有 40% 能逐字找到该句，27% 的句子其实来自 search 的 `summary`（搜索侧生成的摘要，非原文）。',
         '因此本版改成「先下载页面/PDF，再从正文里逐字切句」，并把「句子/上下文必须点名病毒」作为硬门槛。', '',
         '## 二、结果', '',
         '| 指标 | 数值 |', '| --- | --- |',
         '| 扫描病毒 | %d |' % st['viruses_scanned'],
         '| 有可核对症状 | **%d（%.1f%%）** |' % (st['with_verified'], st['pct_verified']),
         '| grade A（句内点名病毒） | %d |' % st['grade_a'],
         '| grade B（仅上下文点名） | %d |' % st['grade_b'],
         '| 症状句总数 | %d（A %d / B %d） |'
         % (st['sentences'], st['sentences_grade_a'], st['sentences_grade_b']),
         '| 每病毒句数中位数 | %d |' % st['sentences_per_virus_median'],
         '| 抓取页面数（成功 html/pdf） | %d / %d |'
         % (st['fetch_ok'], st['pages_fetched']),
         '| 来源站点 | %d |' % st['sites'],
         '| 写入 docs/data/symptom_table.json | %d 条 |' % st.get('in_table', 0), '',
         '## 三、抓取结果分布', '', '| 方式 | 页面数 |', '| --- | --- |']
    for k, v in sorted(st['fetch_by_type'].items(), key=lambda x: -x[1]):
        L.append('| %s | %d |' % (str(k).replace('|', '\\|'), v))
    L += ['', '## 四、来源站点 Top 15', '', '| 站点 | 句数 |', '| --- | --- |']
    for sd, n in st['top_sites']:
        L.append('| %s | %d |' % (sd.replace('|', '\\|'), n))
    L += ['', '## 五、口径', '',
          '- 只用 `verified=True` 的句子：它们是从我们实际下载下来的 HTML/PDF 正文中按句切分得到的，'
          '链接可回原文核对。',
          '- 句子必须同时含「具体症状词」（只出现 symptom 不算）+「器官/部位词」，且不含电泳/系统树/引物等噪声。',
          '- 句子前后 500 字上下文必须点名该病毒，否则丢弃（避免同页其他病毒的症状被算进来）。',
          '- gate：`sentence mentions virus` → grade A；仅上下文点名 → grade B。', '',
          '## 六、已知限制', '',
          '- 页面下载失败（403/超时/需登录）的病毒拿不到可核对症状，宁可空缺也不回填搜索摘要。',
          '- 部分站点为 JS 渲染，正文抽取不到，同样计入空缺。',
          '- grade B 的句子本身没有病毒名，若同页混排多病毒仍有混入风险，下游可按 grade 过滤。', '']
    return '\n'.join(L)


if __name__ == '__main__':
    main('--apply' in sys.argv)
