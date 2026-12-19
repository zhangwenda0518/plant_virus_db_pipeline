#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合并 Ref 批次与 Full 补缺批次的 LAMP 设计，并回填 accession。

用法:
  python merge_lamp_sets.py \
    --base designed_lamp/lamp_sets.tsv \
    --extra designed_lamp_missing/lamp_sets.tsv \
    --ref-fasta  ../data_backups/.../Plant_Virus_Ref.fasta.bak \
    --ref-info   ../data_backups/.../Plant_Virus_Ref.Info.tsv.bak \
    --full-fasta C:/.../missing.fasta \
    --full-info  C:/.../missing.info.tsv \
    --out designed_lamp/lamp_sets_merged.tsv

规则:
- base 优先；extra 只补 base 里没有的 (species, segment)。
- 同一 (species, segment, rank) 去重。
- accession 取该组设计时用的代表序列（group_sequences 的第一条）；
  多分离物共识只作参考坐标，页面仅在 n_isolates==1 时标 CDS。
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import step2b_design_lamp as s2  # noqa: E402

COLS = ['species', 'segment', 'accession', 'family', 'genus',
        'n_isolates', 'consensus_len', 'method', 'rank', 'score',
        'product_bp',
        'f3_seq', 'f3_pos', 'f3_tm', 'f3_gc', 'f3_cov',
        'f2_seq', 'f2_pos', 'f2_tm', 'f2_gc', 'f2_cov',
        'f1_seq', 'f1_pos', 'f1_tm', 'f1_gc', 'f1_cov',
        'b1_seq', 'b1_pos', 'b1_tm', 'b1_gc', 'b1_cov',
        'b2_seq', 'b2_pos', 'b2_tm', 'b2_gc', 'b2_cov',
        'b3_seq', 'b3_pos', 'b3_tm', 'b3_gc', 'b3_cov',
        'fip_seq', 'fip_tm', 'bip_seq', 'bip_tm',
        'lf_seq', 'lf_pos', 'lf_tm', 'lf_cov',
        'lb_seq', 'lb_pos', 'lb_tm', 'lb_cov',
        'cov_min', 'cov_mean', 'max_cross_pct', 'max_self_pct', 'notes']


def read_rows(path):
    if not path or not Path(path).exists():
        return []
    with open(path, encoding='utf-8', errors='replace', newline='') as f:
        return list(csv.DictReader(f, delimiter='\t'))


def build_acc_map(fasta, info, max_isolates=30, min_len=120):
    if not fasta or not info or not Path(fasta).exists() \
            or not Path(info).exists():
        return {}
    md = s2.load_info(info)
    tasks = s2.group_sequences(fasta, md, max_isolates=max_isolates,
                               min_len=min_len)
    out = {}
    for t in tasks:
        accs = t.get('accessions') or []
        out[(t['species'], t['segment'])] = accs[0] if accs else ''
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='designed_lamp/lamp_sets.tsv')
    ap.add_argument('--extra', action='append',
                    default=['designed_lamp_missing/lamp_sets.tsv',
                             'designed_lamp_fetched/lamp_sets.tsv'])
    ap.add_argument('--ref-fasta', default=None)
    ap.add_argument('--ref-info', default=None)
    ap.add_argument('--full-fasta', default=None)
    ap.add_argument('--full-info', default=None)
    ap.add_argument('--fetch-fasta', default=None)
    ap.add_argument('--fetch-info', default=None)
    ap.add_argument('--out', default='designed_lamp/lamp_sets_merged.tsv')
    args = ap.parse_args()

    base = read_rows(args.base)
    extra = []
    for p in (args.extra or []):
        extra.extend(read_rows(p))
    acc = {}
    acc.update(build_acc_map(args.ref_fasta, args.ref_info))
    acc.update(build_acc_map(args.full_fasta, args.full_info))
    acc.update(build_acc_map(args.fetch_fasta, args.fetch_info))
    print('base', len(base), 'extra', len(extra), 'accessions', len(acc))

    seen_group = {(r.get('species'), r.get('segment')) for r in base}
    seen_key = {(r.get('species'), r.get('segment'), r.get('rank'))
                for r in base}
    merged = []
    for r in base:
        r = dict(r)
        r.setdefault('accession', '')
        if not r['accession']:
            r['accession'] = acc.get((r.get('species'), r.get('segment')), '')
        merged.append(r)
    added = 0
    for r in extra:
        g = (r.get('species'), r.get('segment'))
        k = (r.get('species'), r.get('segment'), r.get('rank'))
        if g in seen_group or k in seen_key:
            continue
        r = dict(r)
        r.setdefault('accession', '')
        if not r['accession']:
            r['accession'] = acc.get(g, '')
        merged.append(r)
        seen_key.add(k)
        added += 1
    # 按物种/片段/rank 排序
    merged.sort(key=lambda r: (r.get('species') or '', r.get('segment') or '',
                               int(r.get('rank') or 0)))
    out = Path(args.out)
    with open(out, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=COLS, delimiter='\t',
                           extrasaction='ignore')
        w.writeheader()
        w.writerows(merged)
    print('merged', len(merged), 'added', added,
          'species', len({r['species'] for r in merged}),
          'with_accession', sum(1 for r in merged if r.get('accession')))
    print('->', out)


if __name__ == '__main__':
    main()
