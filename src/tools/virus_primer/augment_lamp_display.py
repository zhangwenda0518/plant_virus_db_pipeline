#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为 LAMP 展示补 3'DG 与序列上下文（uni-shine 风格卡片/详情页）。

- 3'DG：primer3 calc_end_stability(seq, seq).dg / 1000（kcal/mol）。
- context_seq：代表登录号上引物跨度 ±200bp 的序列，供 Sequence View
  双链着色；多分离物共识坐标下仅作参考，页面会标注。

用法:
  python augment_lamp_display.py \
    --sets designed_lamp/lamp_sets_merged.tsv \
    --ref-fasta .../Plant_Virus_Ref.fasta.bak \
    --ref-info .../Plant_Virus_Ref.Info.tsv.bak \
    --full-fasta C:/.../missing.fasta \
    --full-info C:/.../missing.info.tsv \
    --fetch-fasta C:/.../fetched.fasta \
    --fetch-info C:/.../fetched.info2.tsv \
    --out designed_lamp/lamp_sets_display.tsv
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lamp_core as lc  # noqa: E402
import step2b_design_lamp as s2  # noqa: E402

try:
    import primer3 as _p3
except ImportError:
    _p3 = None


def read_fasta_seq(path):
    out = {}
    if not path or not Path(path).exists():
        return out
    cur, buf = None, []
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith('>'):
                if cur:
                    out[cur] = ''.join(buf).upper()
                cur = line[1:].split()[0]
                buf = []
            else:
                buf.append(line)
        if cur:
            out[cur] = ''.join(buf).upper()
    return out


def dg(seq):
    if _p3 is None or not seq:
        return 0.0
    try:
        return round(float(_p3.bindings.calc_end_stability(
            seq, seq).dg) / 1000.0, 2)
    except Exception:
        return 0.0


ROLES = ('f3', 'f2', 'f1', 'b1', 'b2', 'b3', 'lf', 'lb')
COLS = ['species', 'segment', 'accession', 'family', 'genus',
        'n_isolates', 'consensus_len', 'method', 'rank', 'score',
        'recommendation', 'product_bp',
        'f3_seq', 'f3_pos', 'f3_tm', 'f3_gc', 'f3_cov', 'f3_dg',
        'f2_seq', 'f2_pos', 'f2_tm', 'f2_gc', 'f2_cov', 'f2_dg',
        'f1_seq', 'f1_pos', 'f1_tm', 'f1_gc', 'f1_cov', 'f1_dg',
        'b1_seq', 'b1_pos', 'b1_tm', 'b1_gc', 'b1_cov', 'b1_dg',
        'b2_seq', 'b2_pos', 'b2_tm', 'b2_gc', 'b2_cov', 'b2_dg',
        'b3_seq', 'b3_pos', 'b3_tm', 'b3_gc', 'b3_cov', 'b3_dg',
        'fip_seq', 'fip_tm', 'bip_seq', 'bip_tm',
        'lf_seq', 'lf_pos', 'lf_tm', 'lf_cov', 'lf_dg',
        'lb_seq', 'lb_pos', 'lb_tm', 'lb_cov', 'lb_dg',
        'cov_min', 'cov_mean', 'max_cross_pct', 'max_self_pct',
        'context_start', 'context_seq', 'notes']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sets', default='designed_lamp/lamp_sets_merged.tsv')
    ap.add_argument('--ref-fasta', default=None)
    ap.add_argument('--ref-info', default=None)
    ap.add_argument('--full-fasta', default=None)
    ap.add_argument('--full-info', default=None)
    ap.add_argument('--fetch-fasta', default=None)
    ap.add_argument('--fetch-info', default=None)
    ap.add_argument('--pad', type=int, default=200)
    ap.add_argument('--out', default='designed_lamp/lamp_sets_display.tsv')
    args = ap.parse_args()

    seqs = {}
    for fa in (args.ref_fasta, args.full_fasta, args.fetch_fasta):
        seqs.update(read_fasta_seq(fa))
    print('sequence accessions', len(seqs))

    rows = []
    with open(args.sets, encoding='utf-8', errors='replace',
              newline='') as f:
        rows = list(csv.DictReader(f, delimiter='\t'))
    out = []
    n_ctx = 0
    for i, r in enumerate(rows):
        d = dict(r)
        for role in ROLES:
            d[role + '_dg'] = dg((r.get(role + '_seq') or '').strip())
        # 基因组跨度（正链坐标）
        starts, ends = [], []
        for role in ROLES:
            try:
                p = int(float(r.get(role + '_pos') or 0))
            except (TypeError, ValueError):
                p = 0
            ln = len((r.get(role + '_seq') or '').strip())
            if p > 0 and ln:
                starts.append(p)
                ends.append(p + ln - 1)
        span_s = min(starts) if starts else 0
        span_e = max(ends) if ends else 0
        acc = (r.get('accession') or '').strip()
        seq = seqs.get(acc) or ''
        if seq and span_s:
            cs = max(1, span_s - args.pad)
            ce = min(len(seq), span_e + args.pad)
            d['context_start'] = cs
            d['context_seq'] = seq[cs - 1:ce]
            n_ctx += 1
        else:
            d['context_start'] = 0
            d['context_seq'] = ''
        out.append(d)
        if (i + 1) % 2000 == 0:
            print('  processed', i + 1)
    with open(args.out, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=COLS, delimiter='\t',
                           extrasaction='ignore')
        w.writeheader()
        w.writerows(out)
    print('rows', len(out), 'with_context', n_ctx, '->', args.out)


if __name__ == '__main__':
    main()
