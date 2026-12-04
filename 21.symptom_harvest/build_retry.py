# -*- coding: utf-8 -*-
"""构建第二轮补跑批次：第一轮（fetches=0）没抓到句子、或压根没跑到的病毒。

用法：python build_retry.py [max_sents]
  max_sents 默认 2 —— 句数 <= 2 的也一并重跑（换用 fetches=2 全文抓取）
产出：batch/retry.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, load_jsonl  # noqa: E402

ROOT = Path(__file__).resolve().parent
BATCH = ROOT / 'batch' / 'all_uncovered.json'
MERGED = OUT / 'sym_merged' / 'symptoms_merged.jsonl'
RETRY = ROOT / 'batch' / 'retry.json'


def main(max_sents: int = 2) -> list:
    batch = json.loads(BATCH.read_text(encoding='utf-8'))
    done = {r['common'].lower().strip(): r for r in load_jsonl(MERGED)
            if isinstance(r, dict) and r.get('common')}
    out, seen = [], set()
    for r in batch:
        name = (r.get('common') or '').strip()
        k = name.lower()
        if not name or k in seen:
            continue
        seen.add(k)
        got = done.get(k)
        n = len(got.get('symptom_sentences') or []) if got else 0
        if n <= max_sents:
            out.append({'rank': r.get('rank'), 'score': r.get('score', 0),
                        'ictv': r.get('ictv') or '', 'common': name, 'had': n})
    RETRY.parent.mkdir(parents=True, exist_ok=True)
    RETRY.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('重跑批次 %d 个（其中 0 句 %d、1-%d 句 %d），已处理 %d / 批次 %d'
          % (len(out), sum(1 for x in out if x['had'] == 0),
             max_sents, sum(1 for x in out if x['had'] > 0), len(done), len(seen)))
    return out


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 2)
