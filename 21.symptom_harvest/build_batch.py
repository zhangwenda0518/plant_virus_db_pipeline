# -*- coding: utf-8 -*-
"""从 species_crosswalk 生成"待补症状描述"的全量批次表（按 ref_records 降序）。

crosswalk 的 in_photo_db / in_symptom_db 都是 0 → 该病毒在库里既没照片也没症状描述。
名字映射：crosswalk 用 ICTV 双名法，症状/图片库用俗名，靠 name_mapping.tsv 转换。

输出 batch/all_uncovered.json：[{rank, ictv, common, score}]
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(r'D:\桌面\C-host_classify\plant_virus_db_pipeline')
DATA = ROOT / 'docs/data'
OUT = Path(__file__).resolve().parent / 'batch'


def load_mapping() -> dict:
    """ICTV 双名法 → 俗名。name_mapping.tsv: Lookup_Key, ICTV_Name, Common_Name, Abbreviation"""
    m = {}
    with open(DATA / 'name_mapping.tsv', encoding='utf-8', errors='replace', newline='') as f:
        rd = csv.DictReader(f, delimiter='\t')
        for r in rd:
            ictv = (r.get('ICTV_Name') or '').strip()
            common = (r.get('Common_Name') or '').strip()
            if not ictv:
                continue
            if common and common.lower().endswith(('virus', 'viroid')):
                m.setdefault(ictv.lower(), common)
            m.setdefault(ictv.lower(), common or ictv)
    return m


def main(min_score: int = 0) -> list:
    mapping = load_mapping()
    rows = []
    with open(DATA / 'species_crosswalk.tsv', encoding='utf-8', errors='replace', newline='') as f:
        rd = csv.DictReader(f, delimiter='\t')
        for r in rd:
            ictv = (r.get('ictv_name') or '').strip()
            if not ictv:
                continue
            try:
                in_p = int(r.get('in_photo_db') or 0)
                in_s = int(r.get('in_symptom_db') or 0)
                score = int(float(r.get('ref_records') or 0))
            except ValueError:
                in_p = in_s = score = 0
            if in_p or in_s:
                continue
            common = mapping.get(ictv.lower()) or ''
            name = common if common else ictv
            # 去掉 "-India"/"-Brazil" 这类地名后缀（回到病毒本体名）
            name = re.sub(r'\b(virus|viroid)-[\w ]+$', r'\1', name.strip(), flags=re.I).strip()
            # 去掉 "[In:Abohar:2003]"、"[India:Phalaghat:OY01:2005]" 这类分离物标记
            name = re.sub(r'\s*[-–]?\s*\[[^\]]*\]\s*$', '', name).strip()
            name = re.sub(r'\s+', ' ', name)
            if 'virus' not in name.lower() and 'viroid' not in name.lower():
                name = name + ' virus'
            rows.append({'ictv': ictv, 'common': name, 'score': score})
    rows.sort(key=lambda x: -x['score'])
    # 去重（按俗名小写），保留高分那条
    seen, uniq = set(), []
    for r in rows:
        k = r['common'].lower().strip()
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    for i, r in enumerate(uniq, 1):
        r['rank'] = i
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'all_uncovered.json').write_text(
        json.dumps(uniq, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({'rows': len(rows), 'unique': len(uniq),
                      'top': [r['common'] for r in uniq[:5]],
                      'min_score': uniq[-1]['score'] if uniq else 0},
                     ensure_ascii=False, indent=1))
    return uniq


if __name__ == '__main__':
    main(*(int(x) for x in sys.argv[1:2]))
