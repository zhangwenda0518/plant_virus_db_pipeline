# -*- coding: utf-8 -*-
"""把 DPV datasheet 里已有症状正文、但症状表里没有任何记录的病毒补进线上表。

背景：`out/dpv_text/dpv_symptoms.jsonl` 已解析 358 份 DPV 说明书（342 份有正文），
但 `data/site/symptom_table.json` 只收了其中一部分——PVY、GLRaV-3、Hop stunt viroid
等常见病毒在表里是 0 行，Explorer 的物种页因此看不到任何症状。

本脚本只补「按别名索引判定为完全无记录」的病毒，不覆盖、不改写既有行；写入前先备份，
写入用临时文件 + os.replace 原子替换。

用法：
  python apply_dpv_gap.py            # 只打印将新增的行数与样例
  python apply_dpv_gap.py --apply    # 实际写入 data/site/symptom_table.json
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import make_db_patch as mdp  # noqa: E402  (SYM / PART / tags / symptom_std / part_std)

DPV_JSONL = HERE / 'out' / 'dpv_text' / 'dpv_symptoms.jsonl'
TABLE = ROOT / 'data' / 'site' / 'symptom_table.json'

WS = re.compile(r'\s+')


def clean(text: str) -> str:
    return WS.sub(' ', (text or '')).strip()


def load_names():
    """共享别名索引；不可用时退化为小写字符串匹配。"""
    try:
        import virus_names as vn
        vn.names.load()
        if vn.names.ready:
            return vn.norm, vn.names
    except Exception as exc:  # pragma: no cover
        print('virus_names unavailable, falling back to lower():', exc)
    return (lambda s: (s or '').strip().lower()), None


def refill_empty_tags(table: list, dpv: list) -> int:
    """已入库但症状标签为空的行：用 Host Range 段落补标签（只补空行，不改已有标签）。

    Main Diseases 段落有时只写病害名（如 GLRaV-3 的 leafroll），真正的叶部症状
    （reddening / yellowing）写在 Host Range and Symptomatology 里。
    """
    by_entry = {'DPV%s' % (r.get('dpv_no') or '').strip(): r for r in dpv}
    fixed = 0
    for row in table:
        # 只补本脚本写入的行（verify_status=dpv_datasheet），不动历史 DPV 行
        if (row.get('source') != 'DPV' or row.get('symptoms_std')
                or row.get('verify_status') != 'dpv_datasheet'):
            continue
        rec = by_entry.get(row.get('entry') or '')
        if not rec:
            continue
        text = clean(rec.get('symptom_text') or '')
        if not text:
            continue
        syms = mdp.tags(text, mdp.SYM)
        parts = mdp.tags(text, mdp.PART)
        if not syms:
            continue
        row['symptoms'] = '; '.join(cn for _, cn in syms)
        row['symptoms_std'] = mdp.symptom_std(syms)
        if parts and not row.get('parts_std'):
            row['parts'] = '; '.join(cn for _, cn in parts)
            row['parts_std'] = mdp.part_std(parts)
        fixed += 1
    return fixed


def main(apply: bool = False) -> dict:
    norm, names = load_names()
    table = json.loads(TABLE.read_text(encoding='utf-8'))
    print('table rows: %d' % len(table))

    covered_ids, covered_norm = set(), set()
    for row in table:
        for fld in ('virus', 'ictv'):
            val = (row.get(fld) or '').strip()
            if not val:
                continue
            covered_norm.add(norm(val))
            if names is not None:
                covered_ids.update(names.ids(val))

    dpv = [json.loads(line) for line in DPV_JSONL.read_text(encoding='utf-8').splitlines()
           if line.strip()]

    new_rows, skipped_covered, skipped_empty = [], 0, 0
    for rec in dpv:
        name = (rec.get('virus') or '').strip()
        if not name:
            continue
        sections = rec.get('sections') or {}
        text = clean(sections.get('Main Diseases') or rec.get('symptom_text') or '')
        if not text:
            skipped_empty += 1
            continue
        ids = set(names.ids(name)) if names is not None else set()
        if (ids and ids & covered_ids) or norm(name) in covered_norm:
            skipped_covered += 1
            continue

        # 症状/部位词表（与既有 DPV 行同一套中文标签）
        syms = mdp.tags(text, mdp.SYM)
        parts = mdp.tags(text, mdp.PART)
        ictv = ''
        if names is not None and ids:
            first = sorted(ids)[0]
            if 0 <= first < len(names.canon):
                ictv = names.canon[first]

        caption = text[:600].rstrip()
        new_rows.append({
            'source': 'DPV',
            'entry': 'DPV%s' % (rec.get('dpv_no') or '').strip(),
            'virus': name,
            'host_cn': '',
            'host_latin': '',
            'family': (rec.get('family') or '').strip(),
            'genus': (rec.get('genus') or '').strip(),
            'symptoms': '; '.join(cn for _, cn in syms),
            'parts': '; '.join(cn for _, cn in parts),
            'caption': caption,
            'symptoms_std': mdp.symptom_std(syms),
            'parts_std': mdp.part_std(parts),
            'ictv': ictv,
            'n_sentences': 1,
            'evidence_grade': 'A',
            'verify_status': 'dpv_datasheet',
            'evidence': [{
                'sentence': caption,
                'source': 'DPV datasheet',
                'dpv_no': rec.get('dpv_no') or '',
                'pdf': rec.get('file') or '',
            }],
        })
        covered_norm.add(norm(name))
        covered_ids.update(ids)

    refilled = refill_empty_tags(table, dpv)

    stats = {
        'dpv_records': len(dpv),
        'already_covered': skipped_covered,
        'no_text': skipped_empty,
        'new_rows': len(new_rows),
        'with_symptom_tags': sum(1 for r in new_rows if r['symptoms_std']),
        'refilled_tags': refilled,
    }
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    for r in new_rows[:10]:
        print('  + %-45s %-28s %s' % (r['virus'], r['symptoms_std'][:28], r['entry']))

    if apply and (new_rows or refilled):
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup = TABLE.with_name('symptom_table.json.bak_dpvgap_%s' % stamp)
        shutil.copy2(TABLE, backup)
        merged = table + new_rows
        tmp = TABLE.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, TABLE)
        print('applied %d new rows, refilled %d tag sets -> %s (backup: %s)'
              % (len(new_rows), refilled, TABLE, backup.name))
    elif new_rows or refilled:
        print('dry run only; pass --apply to write')
    return stats


if __name__ == '__main__':
    main('--apply' in sys.argv[1:])
