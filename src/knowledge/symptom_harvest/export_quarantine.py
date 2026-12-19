# -*- coding: utf-8 -*-
"""把「不可核对」的旧症状记录导出成隔离清单（不进库，但留档可查）。

这些记录来自 2026-10 的 harvest_symptoms.py：句子取自 DeepSeek Search 返回的
`snippet` 与 `summary`，其中约 27% 来自搜索侧生成的摘要（改写/概括），
无法逐字回到原文核对，因此整批从 data/site/symptom_table.json 中移除。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

WORK = Path(__file__).resolve().parent
ROOT = WORK.parent.parent.parent
TABLE = ROOT / 'data' / 'site' / 'symptom_table.json'
OUT = WORK / 'out' / 'verified'


def main() -> None:
    rows = json.loads(TABLE.read_text(encoding='utf-8'))
    rows = rows if isinstance(rows, list) else rows.get('rows') or []
    keep = [r for r in rows if r.get('source') == 'deepseek_search']
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / 'quarantine_deepseek.jsonl'
    with p.open('w', encoding='utf-8') as f:
        for r in keep:
            f.write(json.dumps({
                'virus': r.get('virus') or r.get('name'),
                'symptom_text': r.get('symptom_text') or r.get('symptoms_std'),
                'symptoms_zh': r.get('symptoms_zh'),
                'n_sentences': r.get('n_sentences'),
                'reason': '句子来自搜索摘要（snippet/summary），无法逐字回源核对',
            }, ensure_ascii=False) + '\n')
    print('quarantined', len(keep), 'rows ->', p)
    print('table rows now', len(rows))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
