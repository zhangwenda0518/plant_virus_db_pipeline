# -*- coding: utf-8 -*-
"""把 A8 复核通过的 medium 症状行合并进 data/site/symptom_table.json（默认 dry-run）。

数据源  data/site/symptom_supplement_reviewed.json（review_status=accepted）
目标    data/site/symptom_table.json
备份    symptom_table.json.bak_reviewed_20261118（--apply 且备份不存在时创建）
去重    (virus, ictv) 归一化后不重复；reviewed 内部重复也只取第一条
写入    临时文件 + os.replace 原子替换

用法：
  python src/knowledge/symptom_harvest/apply_reviewed_symptom.py                    # dry-run，报告 would_add
  python src/knowledge/symptom_harvest/apply_reviewed_symptom.py --apply            # 真合并（本次不要执行）
  # temp-copy 测试：把 --table/--backup 指到临时副本，完整走 apply 路径
  python src/knowledge/symptom_harvest/apply_reviewed_symptom.py --apply \
      --table src/knowledge/symptom_harvest/out/symptom_review/tmp_table_test.json \
      --backup src/knowledge/symptom_harvest/out/symptom_review/tmp_table_test.json.bak
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(r'D:\桌面\C-host_classify\plant_virus_db_pipeline')
TABLE = ROOT / 'data/site/symptom_table.json'
REVIEWED = ROOT / 'data/site/symptom_supplement_reviewed.json'
BACKUP_SUFFIX = '.bak_reviewed_20261118'


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def key_of(row: dict) -> tuple[str, str]:
    return (' '.join(str(row.get('virus') or '').split()).strip().lower(),
            ' '.join(str(row.get('ictv') or '').split()).strip().lower())


def merge_plan(table_path: Path, reviewed_path: Path) -> dict:
    table = read_json(table_path)
    reviewed = read_json(reviewed_path)
    if not isinstance(table, list):
        raise SystemExit('main table is not a list: %s' % table_path)
    if not isinstance(reviewed, list):
        raise SystemExit('reviewed file is not a list: %s' % reviewed_path)

    accepted = [r for r in reviewed if (r.get('review_status') or 'accepted') == 'accepted']
    existing = {key_of(r) for r in table}
    seen: set[tuple[str, str]] = set()
    new, dup_within, already = [], 0, 0
    for r in accepted:
        k = key_of(r)
        if k in seen:
            dup_within += 1
            continue
        seen.add(k)
        if k in existing:
            already += 1
            continue
        new.append(r)

    fam = Counter((r.get('family') or '(none)') for r in new)
    return {
        'table': str(table_path),
        'reviewed': str(reviewed_path),
        'main_table_rows_before': len(table),
        'main_table_species_before': len({(r.get('virus') or '').strip() for r in table}),
        'reviewed_rows': len(reviewed),
        'reviewed_accepted': len(accepted),
        'reviewed_non_accepted_skipped': len(reviewed) - len(accepted),
        'duplicate_pairs_within_reviewed': dup_within,
        'skipped_existing_pair': already,
        'would_add': len(new),
        'would_add_plant_scope': sum(1 for r in new if r.get('plant_scope')),
        'would_add_by_family_top': [[k, v] for k, v in fam.most_common(10)],
        'main_table_rows_after': len(table) + len(new),
        'main_table_species_after': len({(r.get('virus') or '').strip() for r in table}
                                        | {(r.get('virus') or '').strip() for r in new}),
        '_new_rows': new,
    }


def apply_merge(plan: dict, table_path: Path, backup_path: Path) -> dict:
    if not plan['_new_rows']:
        return {'backup': None, 'added': 0, 'note': 'nothing to add'}
    if not backup_path.exists():
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(table_path, backup_path)
    table = read_json(table_path)
    merged = table + plan['_new_rows']
    write_atomic(table_path, json.dumps(merged, ensure_ascii=False, indent=1))
    check = read_json(table_path)
    if len(check) != len(merged):
        raise SystemExit('post-write verification failed: %d != %d' % (len(check), len(merged)))
    return {'backup': str(backup_path), 'added': len(plan['_new_rows']),
            'main_table_rows_after': len(check)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Merge reviewed accepted symptom rows into symptom_table.json.')
    ap.add_argument('--apply', action='store_true', help='actually merge (default: dry-run)')
    ap.add_argument('--table', type=Path, default=TABLE)
    ap.add_argument('--reviewed', type=Path, default=REVIEWED)
    ap.add_argument('--backup', type=Path, default=None,
                    help='default: <table>%s' % BACKUP_SUFFIX)
    args = ap.parse_args(argv)

    backup_path = args.backup or Path(str(args.table) + BACKUP_SUFFIX)
    if not args.table.exists():
        print(json.dumps({'status': 'error', 'reason': 'table not found: %s' % args.table},
                         ensure_ascii=False))
        return 1
    if not args.reviewed.exists():
        print(json.dumps({'status': 'error', 'reason': 'reviewed not found: %s' % args.reviewed},
                         ensure_ascii=False))
        return 1

    plan = merge_plan(args.table, args.reviewed)
    result = {
        'status': 'ok',
        'mode': 'apply' if args.apply else 'dry-run',
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'table': plan['table'],
        'reviewed': plan['reviewed'],
        'reviewed_rows': plan['reviewed_rows'],
        'reviewed_accepted': plan['reviewed_accepted'],
        'reviewed_non_accepted_skipped': plan['reviewed_non_accepted_skipped'],
        'main_table_rows_before': plan['main_table_rows_before'],
        'would_add': plan['would_add'],
        'skipped_existing_pair': plan['skipped_existing_pair'],
        'duplicate_pairs_within_reviewed': plan['duplicate_pairs_within_reviewed'],
        'would_add_plant_scope': plan['would_add_plant_scope'],
        'would_add_by_family_top': plan['would_add_by_family_top'],
        'main_table_rows_after': plan['main_table_rows_after'],
        'backup': str(backup_path),
    }
    if args.apply:
        result['apply'] = apply_merge(plan, args.table, backup_path)
        result['main_table_rows_after'] = result['apply'].get('main_table_rows_after',
                                                              plan['main_table_rows_after'])
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
