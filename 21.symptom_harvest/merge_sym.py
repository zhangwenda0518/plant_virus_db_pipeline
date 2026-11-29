# -*- coding: utf-8 -*-
"""合并所有 sym_* 分片产出 → 总表 + 质量抽检 + 并库补丁。

产出（out/sym_merged/）：
  symptoms_merged.jsonl   每病毒一条（合并去重，保留证据链）
  stats.json              覆盖率、句数分布、来源域名分布
  symptom_table_patch.json  与 docs/data/symptom_table.json 同 schema
  sample_review.md        随机抽样 30 条症状句 + 来源，供人工过目
"""
from __future__ import annotations

import json
import random
import sys
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import append_jsonl, load_jsonl  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / 'out'
MERGED = OUT / 'sym_merged'


def site_of(ev: dict) -> str:
    """来源站点名兜底：site 为空时从 url 取 hostname。"""
    s = (ev.get('site') or '').strip()
    if s and s not in ('?', 'unknown'):
        return s
    try:
        return (urlsplit(ev.get('url') or '').hostname or '?').replace('www.', '')
    except Exception:
        return '?'


def collect(prefix='full') -> dict:
    """把 sym_<prefix>N 的产出按病毒名合并；同一病毒多个分片时取句数多的。"""
    by = {}
    prefs = [prefix] if isinstance(prefix, str) else list(prefix)
    files = [f for pr in prefs for f in sorted(OUT.glob('sym_%s*/symptoms.jsonl' % pr))]
    for p in files:
        for r in load_jsonl(p):
            if not isinstance(r, dict) or not r.get('common'):
                continue
            k = r['common'].lower().strip()
            cur = by.get(k)
            if cur is None or len(r.get('symptom_sentences') or []) > len(
                    cur.get('symptom_sentences') or []):
                by[k] = r
    return by, files


def main(prefix='full') -> dict:
    MERGED.mkdir(parents=True, exist_ok=True)
    by, files = collect(prefix)
    rows = sorted(by.values(), key=lambda r: (r.get('rank') or 10 ** 9))
    man = MERGED / 'symptoms_merged.jsonl'
    if man.exists():
        man.unlink()
    for r in rows:
        append_jsonl(man, r)

    with_sent = [r for r in rows if r.get('symptom_sentences')]
    n_sent = sum(len(r['symptom_sentences']) for r in rows)
    lens = sorted(len(r['symptom_sentences']) for r in with_sent)
    sites = Counter()
    via = Counter()
    for r in rows:
        for e in r.get('evidence') or []:
            sites[site_of(e)] += 1
            via[e.get('via') or '?'] += 1
    stats = {
        'files': [p.parent.name for p in files],
        'viruses': len(rows),
        'with_sentences': len(with_sent),
        'coverage_pct': round(100.0 * len(with_sent) / max(len(rows), 1), 1),
        'sentences_total': n_sent,
        'sentences_per_virus_median': lens[len(lens) // 2] if lens else 0,
        'sentences_per_virus_min': lens[0] if lens else 0,
        'sentences_per_virus_max': lens[-1] if lens else 0,
        'errors': sum(1 for r in rows if r.get('error')),
        'top_sites': sites.most_common(15),
        'via': dict(via),
        'updated': datetime.now().isoformat(timespec='seconds'),
    }
    (MERGED / 'stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=1),
                                       encoding='utf-8')

    # 并库补丁（schema 与 docs/data/symptom_table.json 一致，另加来源字段）
    patch = []
    for i, r in enumerate(rows, 1):
        ev = r.get('evidence') or []
        patch.append({
            'source': 'deepseek_search',
            'entry': str(i),
            'virus': r['common'],
            'host_cn': '',
            'host_latin': '',
            'family': '',
            'symptoms': '',
            'parts': '',
            'symptoms_std': '',
            'parts_std': '',
            'ictv': r.get('ictv') or '',
            'ref_records': r.get('ref_records'),
            'n_sentences': len(r.get('symptom_sentences') or []),
            'evidence': [{'sentence': e['sentence'], 'url': e.get('url'),
                          'site': site_of(e), 'title': e.get('title'),
                          'via': e.get('via')} for e in ev],
            'queries': r.get('queries') or [],
            'harvested_at': r.get('harvested_at') or '',
            'error': r.get('error') or '',
        })
    (MERGED / 'symptom_table_patch.json').write_text(
        json.dumps(patch, ensure_ascii=False, indent=1), encoding='utf-8')

    # 质量抽检
    random.seed(11)
    pool = [r for r in with_sent if len(r['symptom_sentences']) >= 3]
    pick = random.sample(pool, min(30, len(pool)))
    lines = ['# 症状句质量抽检（随机 30 个病毒 × 前 3 句）', '']
    for r in pick:
        lines.append('## %s  (%d 句)' % (r['common'], len(r['symptom_sentences'])))
        for e in (r.get('evidence') or [])[:3]:
            lines.append('- %s' % e['sentence'][:260])
            lines.append('  - 来源：%s | %s' % (site_of(e), (e.get('url') or '')[:110]))
        lines.append('')
    (MERGED / 'sample_review.md').write_text('\n'.join(lines), encoding='utf-8')
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    return stats


if __name__ == '__main__':
    main(*(sys.argv[1:2] or ['full']))
