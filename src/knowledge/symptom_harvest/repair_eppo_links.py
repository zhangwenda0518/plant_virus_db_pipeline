# -*- coding: utf-8 -*-
"""修复 symptom_table.json 里 EPPO 行的病毒关联。

问题（2026-11-01 核查）：EPPO 来源的 1,549 行里，
  · 1,190 行 `virus` 为空（只剩 caption / host），任何下游都关联不到物种；
  · 190 行的 `virus` 是缩写或图注碎片（"TSWV"、"Symptoms of Plum pox virus"…）；
  · 部分行 `host_latin` / `symptoms` / `parts` 为空，而 eppo_gallery.json 里有现成字段。

修法：按 `entry`（EPPO taxon code）回连 `data/site/eppo_gallery.json`：
  · 空 virus → 填该 code 的物种名（virus_latin 优先，回退 virus_ictv / virus）；
  · virus 与 code 的物种不一致（别名索引判定）→ 改成 code 的物种名，原值留 `virus_raw`；
  · host_latin 为空时按 host 词元匹配图库记录的 hosts_latin；
  · symptoms / parts 为空时用该 code 下图库记录的标签并集补中文 + 双语标准词。

不新增行、不改 caption/entry，写库前备份，临时文件 + os.replace 原子替换。

用法：
  python repair_eppo_links.py            # 只统计
  python repair_eppo_links.py --apply    # 写入 data/site/symptom_table.json
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import make_db_patch as mdp  # noqa: E402  (SYM / PART / tags / symptom_std / part_std)

TABLE = ROOT / 'data' / 'site' / 'symptom_table.json'
GALLERY = ROOT / 'data' / 'site' / 'eppo_gallery.json'


def load_names():
    try:
        import virus_names as vn
        vn.names.load()
        if vn.names.ready:
            return vn.names
    except Exception as exc:  # pragma: no cover
        print('virus_names unavailable:', exc)
    return None


def canon_name(records: list) -> str:
    """EPPO code → 物种名。优先常见名（virus_latin 与 ICTV 不同的那个）。"""
    names = []
    for rec in records:
        latin = (rec.get('virus_latin') or '').strip()
        ictv = (rec.get('virus_ictv') or '').strip()
        raw = (rec.get('virus') or '').strip()
        for cand in (latin, ictv, raw):
            if cand:
                names.append(cand)
    if not names:
        return ''
    # 多数派优先；同票时优先非 ICTV 形式
    counts = Counter(names)
    top = max(counts.values())
    cands = [n for n, c in counts.items() if c == top]
    non_ictv = [n for n in cands
                if n not in {(r.get('virus_ictv') or '').strip() for r in records}]
    return (non_ictv or cands)[0]


def same_species(names_idx, a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a.strip().lower() == b.strip().lower():
        return True
    if names_idx is None:
        return False
    return bool(set(names_idx.ids(a)) & set(names_idx.ids(b)))


def host_latin_for(row: dict, records: list) -> str:
    """按 host 词元匹配图库记录的 hosts / hosts_latin。

    两轮：先精确匹配，避免 "tomato" 把 "solanum jasminoides" 那行也写成番茄；
    精确匹配不到时才用包含匹配（长度≥5，防止 pod/plum 这类短词误撞）。
    """
    row_hosts = [h.strip().lower() for h in
                 (row.get('host_cn') or '').split(';') + (row.get('host_latin') or '').split(';')
                 if h.strip()]
    if not row_hosts:
        return ''

    def collect(tokens: list, loose: bool):
        found, matched = [], set()
        for token in tokens:
            for rec in records:
                hosts = [h.strip().lower() for h in (rec.get('hosts') or [])]
                latin = [h.strip() for h in (rec.get('hosts_latin') or [])]
                for i, host in enumerate(hosts):
                    if not host or i >= len(latin) or not latin[i]:
                        continue
                    if loose:
                        ok = len(host) >= 5 and len(token) >= 5 and (
                            token in host or host in token)
                    else:
                        ok = host == token
                    if ok:
                        matched.add(token)
                        if latin[i] not in found:
                            found.append(latin[i])
        return found, matched

    exact, matched = collect(row_hosts, False)
    # 精确匹配不到的宿主词元再走包含匹配（如 "prunus cerasifera" ↔ "plum" 之外的写法）
    rest = [t for t in row_hosts if t not in matched]
    loose, _ = collect(rest, True) if rest else ([], set())
    out = exact + [x for x in loose if x not in exact]
    return '; '.join(out)


def tag_fields(records: list) -> dict:
    sym_tokens = [t for rec in records for t in (rec.get('symptoms') or []) if t]
    part_tokens = [t for rec in records for t in (rec.get('parts') or []) if t]
    syms = mdp.tags(' '.join(sym_tokens), mdp.SYM) if sym_tokens else []
    parts = mdp.tags(' '.join(part_tokens), mdp.PART) if part_tokens else []
    return {
        'symptoms': '; '.join(cn for _, cn in syms),
        'symptoms_std': mdp.symptom_std(syms),
        'parts': '; '.join(cn for _, cn in parts),
        'parts_std': mdp.part_std(parts),
    }


def main(apply: bool = False) -> dict:
    names_idx = load_names()
    table = json.loads(TABLE.read_text(encoding='utf-8'))
    gallery = json.loads(GALLERY.read_text(encoding='utf-8'))
    by_code = defaultdict(list)
    for rec in gallery:
        by_code[rec.get('code')].append(rec)

    stats = Counter()
    for row in table:
        if row.get('source') != 'EPPO':
            continue
        code = row.get('entry')
        recs = by_code.get(code) or []
        if not recs:
            stats['code_not_in_gallery'] += 1
            continue
        canonical = canon_name(recs)
        if not canonical:
            stats['no_canonical'] += 1
            continue

        cur = (row.get('virus') or '').strip()
        if not cur:
            row['virus'] = canonical
            stats['virus_filled'] += 1
        elif not same_species(names_idx, cur, canonical):
            row['virus_raw'] = cur
            row['virus'] = canonical
            stats['virus_corrected'] += 1

        if not (row.get('host_latin') or '').strip():
            hl = host_latin_for(row, recs)
            if hl:
                row['host_latin'] = hl
                stats['host_latin_filled'] += 1

        if not (row.get('symptoms') or row.get('symptoms_std') or '').strip():
            fields = tag_fields(recs)
            if fields['symptoms'] or fields['symptoms_std']:
                row.update(fields)
                stats['symptoms_filled'] += 1
        if not (row.get('parts') or row.get('parts_std') or '').strip():
            fields = tag_fields(recs)
            if fields['parts'] or fields['parts_std']:
                row['parts'] = fields['parts'] or row.get('parts', '')
                row['parts_std'] = fields['parts_std'] or row.get('parts_std', '')
                stats['parts_filled'] += 1

    print(json.dumps(dict(stats), ensure_ascii=False, indent=1))
    if apply and sum(stats.values()):
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup = TABLE.with_name('symptom_table.json.bak_eppolink_%s' % stamp)
        shutil.copy2(TABLE, backup)
        tmp = TABLE.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(table, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, TABLE)
        print('applied -> %s (backup: %s)' % (TABLE, backup.name))
    elif apply:
        print('nothing to change')
    else:
        print('dry run only; pass --apply to write')
    return dict(stats)


if __name__ == '__main__':
    main('--apply' in sys.argv[1:])
