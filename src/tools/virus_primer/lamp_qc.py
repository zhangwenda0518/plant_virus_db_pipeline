#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LAMP 批量设计 QC：方向 / 拼接 / 区间 / 覆盖度 / 重复。

用法:
  python lamp_qc.py --sets designed_lamp/lamp_sets.tsv \
      [--fasta ref.fasta --info ref.Info.tsv] [--sample 200]

不依赖网络。`--fasta/--info` 给出时，对单分离株物种抽样回取原序列，
逐条验证 F3/B3/F1c/B2c/LF/LB 方向与 FIP/BIP 拼接（--sample 控制抽样数）。
"""
import argparse
import csv
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lamp_core as lc  # noqa: E402


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def load_rows(path):
    with open(path, encoding='utf-8', errors='replace', newline='') as f:
        return list(csv.DictReader(f, delimiter='\t'))


def check_row(r, errors, warnings):
    tag = '%s/%s/L%s' % (r.get('species'), r.get('segment') or '-',
                          r.get('rank'))
    seqs = {}
    for role in ('f3', 'f2', 'f1', 'b1', 'b2', 'b3'):
        s = (r.get('%s_seq' % role) or '').upper()
        seqs[role] = s
        if not s:
            errors.append('%s: 缺 %s' % (tag, role))
        elif set(s) - set('ACGT'):
            errors.append('%s: %s 含非 ACGT' % (tag, role))
    fip = (r.get('fip_seq') or '').upper()
    bip = (r.get('bip_seq') or '').upper()
    if fip != seqs['f1'] + lc.LINKER + seqs['f2']:
        errors.append('%s: FIP 拼接不符' % tag)
    if bip != seqs['b1'] + lc.LINKER + seqs['b2']:
        errors.append('%s: BIP 拼接不符' % tag)
    prod = _f(r.get('product_bp'))
    if not (100 <= prod <= 250):
        warnings.append('%s: 产物 %.0f bp 超出常见 120-220' % (tag, prod))
    cov = _f(r.get('cov_min'))
    if cov < 0.8:
        warnings.append('%s: cov_min=%.2f < 0.8' % (tag, cov))
    cross = _f(r.get('max_cross_pct'))
    selfp = _f(r.get('max_self_pct'))
    if cross >= 70 or selfp >= 70:
        warnings.append('%s: 二聚体 cross=%.0f self=%.0f' % (tag, cross, selfp))
    # 段长/GC 粗查
    for role, lo, hi in (('f3', 18, 22), ('b3', 18, 22),
                         ('f2', 18, 22), ('b2', 18, 22),
                         ('f1', 20, 24), ('b1', 20, 24)):
        s = seqs[role]
        if s and not (lo <= len(s) <= hi):
            warnings.append('%s: %s 长度 %d 不在 %d-%d'
                            % (tag, role, len(s), lo, hi))
        if s:
            gc = lc.gc_frac(s) * 100
            if not (20 <= gc <= 80):
                warnings.append('%s: %s GC %.0f%% 超出 20-80'
                                % (tag, role, gc))


def main():
    ap = argparse.ArgumentParser(description='LAMP 批量设计 QC')
    ap.add_argument('--sets', default='designed_lamp/lamp_sets.tsv')
    ap.add_argument('--fasta', default=None)
    ap.add_argument('--info', default=None)
    ap.add_argument('--sample', type=int, default=200)
    ap.add_argument('--out', default=None)
    args = ap.parse_args()

    rows = load_rows(args.sets)
    errors, warnings = [], []
    for r in rows:
        check_row(r, errors, warnings)

    # 重复 set（同物种/片段/rank）
    keys = Counter((r.get('species'), r.get('segment'), r.get('rank'))
                   for r in rows)
    dups = [k for k, n in keys.items() if n > 1]

    by_sp = defaultdict(int)
    rec = Counter()
    methods = Counter()
    for r in rows:
        by_sp[r.get('species')] += 1
        methods[r.get('method') or ''] += 1
        sc = _f(r.get('score'))
        cov = _f(r.get('cov_min'))
        cross = _f(r.get('max_cross_pct'))
        selfp = _f(r.get('max_self_pct'))
        if sc >= 80 and cov >= 0.9 and cross < 60 and selfp < 60:
            rec['RECOMMENDED'] += 1
        elif sc >= 60 and cov >= 0.8:
            rec['USABLE'] += 1
        else:
            rec['NOT_RECOMMENDED'] += 1

    orient = {'checked': 0, 'bad': 0, 'details': []}
    if args.fasta and args.info:
        import step2b_design_lamp as s2
        info = s2.load_info(args.info)
        seqs = s2.read_fasta(args.fasta)
        acc_by_sp = defaultdict(list)
        for a, m in info.items():
            acc_by_sp[m['species']].append(a)
        cand = [r for r in rows
                if r.get('method') == 'single'
                and len(acc_by_sp.get(r.get('species'), [])) == 1]
        random.seed(42)
        for r in random.sample(cand, min(args.sample, len(cand))):
            acc = acc_by_sp[r['species']][0]
            seq = seqs.get(acc)
            if not seq:
                continue
            orient['checked'] += 1
            ok = True
            for role, plus in (('f3', True), ('f2', True), ('f1', False),
                               ('b1', True), ('b2', False), ('b3', False),
                               ('lf', False), ('lb', True)):
                p = (r.get(role + '_seq') or '').upper()
                if not p:
                    continue
                pos = int(_f(r.get(role + '_pos')))
                reg = seq[pos - 1:pos - 1 + len(p)] if pos > 0 else ''
                exp = p if plus else lc.revcomp(p)
                if reg != exp:
                    ok = False
                    orient['details'].append('%s/%s: %s 方向不符'
                                             % (r['species'], r.get('rank'),
                                                role))
                    break
            if not ok:
                orient['bad'] += 1

    # 警告分类（用于快速定位是产物长度、覆盖度还是二聚体）
    wtypes = Counter()
    for w in warnings:
        if '二聚体' in w:
            wtypes['dimer'] += 1
        elif '产物' in w:
            wtypes['product'] += 1
        elif 'cov_min' in w:
            wtypes['coverage'] += 1
        elif 'GC' in w:
            wtypes['gc'] += 1
        elif '长度' in w:
            wtypes['length'] += 1
        else:
            wtypes['other'] += 1

    summary = {
        'n_sets': len(rows),
        'n_species': len(by_sp),
        'n_pairs': len(keys),
        'duplicate_keys': len(dups),
        'by_method': dict(methods),
        'recommendation': dict(rec),
        'n_errors': len(errors),
        'n_warnings': len(warnings),
        'warning_types': dict(wtypes),
        'orientation': orient,
        'errors_top': errors[:20],
        'warnings_top': warnings[:20],
    }
    out = args.out or str(Path(args.sets).with_name('lamp_qc.json'))
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: summary[k] for k in
                      ('n_sets', 'n_species', 'n_pairs', 'duplicate_keys',
                       'recommendation', 'n_errors', 'n_warnings',
                       'orientation')}, ensure_ascii=False, indent=1))
    print('QC ->', out)
    return 0 if not errors and not orient['bad'] else 1


if __name__ == '__main__':
    sys.exit(main())
