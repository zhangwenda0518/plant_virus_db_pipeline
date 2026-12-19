#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Step 2b: 逐物种 LAMP 引物组批量设计。

输入
----
- `--fasta` + `--info`：参考序列与元数据（默认用
  `data_backups/docs_data_20261017/Plant_Virus_Ref.fasta.bak` +
  `Plant_Virus_Ref.Info.tsv.bak`，即站点 PCR 引物同一套 RefSeq 参考）。
- 或 `--species-index` + `--species-dir`：step1 的拆分产物。

流程
----
1. 按 `(Species_ICTV, Segment_std/Segment)` 分组；每组最多取
   `--max-isolates` 条（优先 Nuc_Completeness=complete，按长度均匀取样）。
2. ≥2 条且有 MAFFT 时做比对 → 共识 + 逐列保守分；否则用最长序列。
3. 在保守窗口（默认 3×400bp）内跑 `lamp_core.design_lamp_sets`
   （已修正 B3/LF 方向），每组保留 `--top-n` 套。
4. 对每套引物在全部分离株上做位点覆盖统计（0/1 错配）。
5. 增量写 `lamp_sets.tsv`；`--resume` 跳过已完成的 (species, segment)。

产物
----
```
designed_lamp/
├── lamp_sets.tsv            每套一组（六引物 + FIP/BIP + 环引物 + 覆盖度）
├── lamp_species_summary.tsv 每物种/片段一行
├── lamp_failures.tsv        未出组的原因
└── lamp_summary.json        参数 / 计数 / 耗时
```

证据边界：计算设计仅做候选排序，不构成扩增效率/基质性能证据；
订购前须按 L1-L5 自验（65°C Bst、内外引物浓度比、环引物增益）。
"""
import argparse
import csv
import json
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lamp_core as lc  # noqa: E402

DEFAULT_FASTA = str(Path(__file__).resolve().parent.parent.parent.parent / 'data_backups' /
                    'docs_data_20261017' / 'Plant_Virus_Ref.fasta.bak')
DEFAULT_INFO = str(Path(__file__).resolve().parent.parent.parent.parent / 'data_backups' /
                   'docs_data_20261017' / 'Plant_Virus_Ref.Info.tsv.bak')

COLS = [
    'species', 'segment', 'accession', 'family', 'genus', 'n_isolates',
    'consensus_len',
    'method', 'rank', 'score', 'product_bp',
    'f3_seq', 'f3_pos', 'f3_tm', 'f3_gc', 'f3_cov',
    'f2_seq', 'f2_pos', 'f2_tm', 'f2_gc', 'f2_cov',
    'f1_seq', 'f1_pos', 'f1_tm', 'f1_gc', 'f1_cov',
    'b1_seq', 'b1_pos', 'b1_tm', 'b1_gc', 'b1_cov',
    'b2_seq', 'b2_pos', 'b2_tm', 'b2_gc', 'b2_cov',
    'b3_seq', 'b3_pos', 'b3_tm', 'b3_gc', 'b3_cov',
    'fip_seq', 'fip_tm', 'bip_seq', 'bip_tm',
    'lf_seq', 'lf_pos', 'lf_tm', 'lf_cov',
    'lb_seq', 'lb_pos', 'lb_tm', 'lb_cov',
    'cov_min', 'cov_mean', 'max_cross_pct', 'max_self_pct', 'notes',
]


# ---------------------------------------------------------------
# 输入
# ---------------------------------------------------------------
def _clean(v):
    v = (v or '').strip()
    return '' if v.lower() in ('nan', 'none', 'na', '-') else v


def load_info(path):
    """Accession -> 元数据 dict。兼容 Ref 与 Full 两种列集。"""
    out = {}
    with open(path, encoding='utf-8', errors='replace', newline='') as f:
        rd = csv.DictReader(f, delimiter='\t')
        for row in rd:
            acc = _clean(row.get('Accession'))
            if not acc:
                continue
            sp = _clean(row.get('Species_ICTV')) or \
                _clean(row.get('Species_NCBI'))
            if not sp:
                continue
            seg = _clean(row.get('Segment_std')) or \
                _clean(row.get('Segment'))
            out[acc] = {
                'species': sp, 'segment': seg,
                'family': _clean(row.get('Family')) or
                _clean(row.get('VMR_Family')),
                'genus': _clean(row.get('Genus')) or
                _clean(row.get('VMR_Genus')),
                'length': int(float(row.get('Length') or 0) or 0),
                'complete': 'complete' in (row.get('Nuc_Completeness')
                                           or '').lower(),
            }
    return out


def read_fasta(path):
    seqs, cur, buf = {}, None, []
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith('>'):
                if cur:
                    seqs[cur] = ''.join(buf).upper()
                cur = line[1:].split()[0]
                buf = []
            else:
                buf.append(line.replace(' ', ''))
        if cur:
            seqs[cur] = ''.join(buf).upper()
    return seqs


def group_sequences(fasta, info, max_isolates=30, min_len=120):
    seqs = read_fasta(fasta)
    groups = defaultdict(list)
    meta = {}
    for acc, md in info.items():
        s = seqs.get(acc)
        if not s or len(s) < min_len:
            continue
        key = (md['species'], md['segment'])
        groups[key].append((acc, s, md))
        meta[key] = (md['family'], md['genus'])
    out = []
    for key, recs in sorted(groups.items()):
        complete = [r for r in recs if r[2]['complete']]
        pool = complete or recs
        pool.sort(key=lambda r: len(r[1]), reverse=True)
        if len(pool) > max_isolates:
            # 长度分层均匀取样，避免只取超长/超短
            idx = [round(i * (len(pool) - 1) / (max_isolates - 1))
                   for i in range(max_isolates)] if max_isolates > 1 else [0]
            pool = [pool[i] for i in sorted(set(idx))]
        fam, gen = meta.get(key, ('', ''))
        out.append({'species': key[0], 'segment': key[1],
                    'family': fam, 'genus': gen,
                    'seqs': [r[1] for r in pool],
                    'accessions': [r[0] for r in pool]})
    return out


def load_species_index(index_path, species_dir):
    """step1 species_index.tsv -> 分组（FASTA 路径）。"""
    out = []
    with open(index_path, encoding='utf-8', errors='replace',
              newline='') as f:
        for row in csv.DictReader(f, delimiter='\t'):
            fa = row.get('FASTA') or ''
            if not fa:
                sp = row.get('Species') or ''
                safe = sp.replace('/', '_').replace(' ', '_')[:80]
                fa = os.path.join(species_dir, safe + '.fasta')
            if not os.path.isfile(fa):
                continue
            seqs = list(read_fasta(fa).values())
            seg = ''
            base = os.path.basename(fa)
            if '_' in base:
                # 文件名形如 <species>_<segment>.fasta；仅作展示用
                seg = base.rsplit('_', 1)[-1].replace('.fasta', '')
                if seg.lower() in ('fasta', 'unknown'):
                    seg = ''
            out.append({'species': row.get('Species') or '',
                        'segment': seg,
                        'family': row.get('Family') or '',
                        'genus': row.get('Genus') or '',
                        'seqs': seqs, 'accessions': []})
    return out


# ---------------------------------------------------------------
# 覆盖度
# ---------------------------------------------------------------
_COMP = str.maketrans('ACGT', 'TGCA')


def _rc(s):
    return s.translate(_COMP)[::-1]


def _site_hit(seq, target, max_mm=1, seed=10):
    """target 在 seq 中的位点（0/1 错配，5' 端 10nt 精确种子）。"""
    if len(target) < seed:
        return False
    head = target[:seed]
    pos = seq.find(head)
    while pos >= 0:
        mm = 0
        for a, b in zip(target, seq[pos:pos + len(target)]):
            if a != b:
                mm += 1
                if mm > max_mm:
                    break
        if mm <= max_mm:
            return True
        pos = seq.find(head, pos + 1)
    return False


def coverage_of(primer, plus_orient, sequences, max_mm=1):
    """引物在全部分离株上的位点覆盖率（0-1）。"""
    if not sequences:
        return 0.0
    target = primer if plus_orient else _rc(primer)
    n = sum(1 for s in sequences if _site_hit(s, target, max_mm))
    return round(n / len(sequences), 3)


ROLE_ORIENT = {'f3': True, 'f2': True, 'f1': False, 'b1': True,
               'b2': False, 'b3': False, 'lf': False, 'lb': True}


# ---------------------------------------------------------------
# 单组设计（worker）
# ---------------------------------------------------------------
def design_group(task):
    """一个 (species, segment) 的设计；返回 (rows, meta)。"""
    seqs = task['seqs']
    params = task.get('params') or {}
    try:
        prepared = lc.prepare_species(seqs, task.get('mafft'))
        if prepared is None:
            return [], {'error': 'no_sequence'}
        # 回退链：AT/GC 极端或保守区不足时逐级放宽；记录实际档位
        variants = [
            params,
            dict(params, gc_min=30, gc_max=75),
            dict(params, gc_min=20, gc_max=80),
            dict(params, gc_min=20, gc_max=80,
                 product_min=100, product_max=250,
                 window_cons=0.7, window=500, windows=5),
            dict(params, tm_profile='platform'),
            dict(params, tm_profile='platform', gc_min=30, gc_max=75),
            dict(params, tm_profile='platform', gc_min=20, gc_max=80),
            dict(params, tm_profile='platform', gc_min=20, gc_max=80,
                 product_min=100, product_max=250,
                 window_cons=0.7, window=500, windows=5),
            # 高 GC（类病毒/卫星常 60%+）：抬 Tm 上限 + 放宽 3' GC/同聚物
            dict(params, tm_profile='lamp', tm_offset=6,
                 gc_min=30, gc_max=90, product_min=80, product_max=300,
                 window_cons=0.5, window=500, windows=5,
                 three_prime_max_gc=5, max_homo=5),
            # 高 AT（大面积 AT 富集病毒）：降 Tm 下限
            dict(params, tm_profile='platform', tm_offset=-4,
                 gc_min=10, gc_max=90, product_min=80, product_max=300,
                 window_cons=0.5, window=500, windows=5),
            # 最后兜底：短类病毒 / 极短卫星 / 极端 GC
            dict(params, tm_profile='lamp', tm_offset=8,
                 gc_min=0, gc_max=100, product_min=60, product_max=300,
                 window_cons=0.0, window=500, windows=1, cons_min=0.5,
                 three_prime_max_gc=5, max_homo=6),
            dict(params, tm_profile='platform', tm_offset=-8,
                 gc_min=0, gc_max=100, product_min=60, product_max=300,
                 window_cons=0.0, window=500, windows=1, cons_min=0.5,
                 three_prime_max_gc=5, max_homo=6),
        ]
        sets, meta = [], None
        for i, v in enumerate(variants):
            sets = lc.design_prepared(prepared, v)
            if sets:
                meta = {'n_isolates': prepared['n_isolates'],
                        'consensus_len': len(prepared['consensus']),
                        'method': prepared['method']}
                if i:
                    meta['fallback'] = i
                break
        if not sets and prepared.get('n_isolates', 0) > 1:
            # MSA 共识过度分歧/N 过多时的兜底：退化为最长单序列设计
            single = lc.prepare_species(
                [max(prepared['seqs'], key=len)], None)
            for i, v in enumerate(variants[-2:]):
                sets = lc.design_prepared(single, v)
                if sets:
                    meta = {'n_isolates': single['n_isolates'],
                            'consensus_len': len(single['consensus']),
                            'method': 'single_fallback'}
                    meta['fallback'] = i
                    break
        if meta is None:
            meta = {'n_isolates': prepared['n_isolates'],
                    'consensus_len': len(prepared['consensus']),
                    'method': prepared['method']}
    except Exception as e:                       # 单组失败不拖垮批处理
        return [], {'error': '%s: %s' % (type(e).__name__, e)}
    rows = []
    for rank, s in enumerate(sets, 1):
        covs = {}
        for role in ('f3', 'f2', 'f1', 'b1', 'b2', 'b3', 'lf', 'lb'):
            d = s.get(role)
            if not d:
                covs[role] = None
                continue
            covs[role] = coverage_of(d['seq'], ROLE_ORIENT[role], seqs,
                                     int(params.get('cov_mismatch') or 1))
        core = [covs[k] for k in ('f3', 'f2', 'f1', 'b1', 'b2', 'b3')
                if covs[k] is not None]
        cov_min = round(min(core), 3) if core else 0.0
        cov_mean = round(sum(core) / len(core), 3) if core else 0.0
        # 站点同口径三级推荐（计算候选，不是实验证据）
        if s['score'] >= 80 and cov_min >= 0.9 \
                and s['qc']['max_cross_pct'] < 60 \
                and s['qc']['max_self_pct'] < 60:
            rec = 'RECOMMENDED'
        elif s['score'] >= 60 and cov_min >= 0.8:
            rec = 'USABLE'
        else:
            rec = 'NOT_RECOMMENDED'
        method = meta.get('method', '')
        notes = list(s.get('notes') or [])
        if meta.get('fallback'):
            method += '+fb%d' % meta['fallback']
            notes.append('fallback_%d' % meta['fallback'])
        row = {
            'species': task['species'], 'segment': task['segment'],
            'accession': (task.get('accessions') or [''])[0],
            'family': task['family'], 'genus': task['genus'],
            'n_isolates': meta.get('n_isolates', len(seqs)),
            'consensus_len': meta.get('consensus_len', 0),
            'method': method,
            'rank': rank, 'score': s['score'],
            'recommendation': rec,
            'product_bp': s['product_bp'],
            'fip_seq': s['fip'], 'fip_tm': s['fip_tm'],
            'bip_seq': s['bip'], 'bip_tm': s['bip_tm'],
            'cov_min': cov_min, 'cov_mean': cov_mean,
            'max_cross_pct': s['qc']['max_cross_pct'],
            'max_self_pct': s['qc']['max_self_pct'],
            'notes': ';'.join(notes),
        }
        for role in ('f3', 'f2', 'f1', 'b1', 'b2', 'b3'):
            d = s[role]
            row['%s_seq' % role] = d['seq']
            row['%s_pos' % role] = d['start']
            row['%s_tm' % role] = d['tm']
            row['%s_gc' % role] = d['gc']
            row['%s_cov' % role] = covs[role]
        for role in ('lf', 'lb'):
            d = s.get(role)
            row['%s_seq' % role] = d['seq'] if d else ''
            row['%s_pos' % role] = d['start'] if d else 0
            row['%s_tm' % role] = d['tm'] if d else ''
            row['%s_cov' % role] = covs[role] if d else None
        rows.append(row)
    return rows, meta


# ---------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(
        description='逐物种 LAMP 引物组批量设计（修正 B3/LF 方向）')
    ap.add_argument('--fasta', default=DEFAULT_FASTA)
    ap.add_argument('--info', default=DEFAULT_INFO)
    ap.add_argument('--species-index', default=None,
                    help='step1 的 species_index.tsv（与 --species-dir 二选一）')
    ap.add_argument('--species-dir', default=None)
    ap.add_argument('--out', default='designed_lamp')
    ap.add_argument('--limit', type=int, default=0, help='只处理前 N 组')
    ap.add_argument('--workers', type=int, default=0)
    ap.add_argument('--top-n', type=int, default=5, help='每组保留套数')
    ap.add_argument('--max-isolates', type=int, default=30)
    ap.add_argument('--min-len', type=int, default=120)
    ap.add_argument('--preset', default='standard',
                    choices=['standard', 'strict', 'loose'])
    ap.add_argument('--tm-profile', default='lamp',
                    choices=['lamp', 'platform'])
    ap.add_argument('--window', type=int, default=400)
    ap.add_argument('--windows', type=int, default=3)
    ap.add_argument('--window-cons', type=float, default=0.9)
    ap.add_argument('--product-min', type=int, default=120)
    ap.add_argument('--product-max', type=int, default=220)
    ap.add_argument('--no-loop', action='store_true')
    ap.add_argument('--mafft', default=None)
    ap.add_argument('--resume', action='store_true')
    args = ap.parse_args()

    t0 = time.time()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    tsv_path = out_dir / 'lamp_sets.tsv'
    fail_path = out_dir / 'lamp_failures.tsv'
    sum_path = out_dir / 'lamp_species_summary.tsv'

    # 已完成分组（resume）；同时把已有行读回，供最终汇总使用
    done = set()
    existing_rows = []
    if args.resume and tsv_path.exists():
        with open(tsv_path, encoding='utf-8', newline='') as f:
            for row in csv.DictReader(f, delimiter='\t'):
                if not row.get('species'):
                    continue
                done.add((row.get('species'), row.get('segment')))
                existing_rows.append(row)
        print(f'[resume] 已完成 {len(done)} 组 / {len(existing_rows)} 套')

    # 分组
    if args.species_index:
        tasks = load_species_index(args.species_index,
                                   args.species_dir or '')
    else:
        info = load_info(args.info)
        print(f'[info] {len(info)} 条元数据')
        tasks = group_sequences(args.fasta, info,
                                max_isolates=args.max_isolates,
                                min_len=args.min_len)
    print(f'[group] {len(tasks)} 个 (物种, 片段) 组')
    tasks = [t for t in tasks
             if (t['species'], t['segment']) not in done]
    if args.limit:
        tasks = tasks[:args.limit]
    if not tasks:
        print('无待处理分组')
        return

    p_min, p_max = args.product_min, args.product_max
    w_cons = args.window_cons
    if args.preset == 'strict':
        p_min, p_max = 120, 180
        w_cons = max(w_cons, 0.95)
    elif args.preset == 'loose':
        p_min, p_max = 100, 250
        w_cons = min(w_cons, 0.80)
    params = {
        'tm_profile': args.tm_profile,
        'preset': args.preset,
        'top_n': args.top_n,
        'product_min': p_min,
        'product_max': p_max,
        'use_loop': '0' if args.no_loop else '1',
        'window': args.window,
        'windows': args.windows,
        'window_cons': w_cons,
    }
    mafft = lc.find_mafft(args.mafft)
    print(f'[mafft] {mafft or "未找到（多序列组退化为单序列）"}')

    # 写头（resume 时追加）
    new_file = not tsv_path.exists() or not args.resume
    ftsv = open(tsv_path, 'w' if new_file else 'a', encoding='utf-8',
                newline='')
    wtsv = csv.DictWriter(ftsv, fieldnames=COLS, delimiter='\t',
                          extrasaction='ignore')
    if new_file:
        wtsv.writeheader()
    ffail = open(fail_path, 'w', encoding='utf-8', newline='')
    wfail = csv.writer(ffail, delimiter='\t')
    wfail.writerow(['species', 'segment', 'n_isolates', 'reason'])

    workers = args.workers or max(1, min(8, (os.cpu_count() or 4)))
    # 汇总从已有行起算（resume 不丢前一批统计）
    ok = fail = sets_total = 0
    species_ok = set()
    per_group = {}
    for r in existing_rows:
        key = (r.get('species'), r.get('segment'))
        per_group.setdefault(key, []).append(r)
        species_ok.add(r.get('species'))
        sets_total += 1
    ok = len(per_group)
    n_groups_total = len(done) + len(tasks)
    ex = None
    try:
        if workers == 1:
            it = ((t, design_group(dict(t, params=params, mafft=mafft)))
                  for t in tasks)
        else:
            ex = ProcessPoolExecutor(max_workers=workers)
            futs = {ex.submit(design_group,
                              dict(t, params=params, mafft=mafft)): t
                    for t in tasks}
            it = ((futs[f], f.result()) for f in as_completed(futs))
        for task, (rows, meta) in it:
            sp, seg = task['species'], task['segment']
            if meta.get('error') or not rows:
                fail += 1
                wfail.writerow([sp, seg, len(task['seqs']),
                                meta.get('error') or 'no_set'])
                continue
            ok += 1
            species_ok.add(sp)
            sets_total += len(rows)
            per_group[(sp, seg)] = rows
            for r in rows:
                wtsv.writerow(r)
            ftsv.flush()
            if (ok + fail) % 25 == 0:
                print(f'  [{ok + fail}/{len(tasks)}] ok={ok} fail={fail} '
                      f'sets={sets_total} ({time.time() - t0:.0f}s)')
    finally:
        ftsv.close()
        ffail.close()
        if ex is not None:
            ex.shutdown(wait=True)

    # 物种汇总：片段数 / 套数 / 最优分 / 分离株数 / 共识长 / 方法
    with open(sum_path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['species', 'segments_designed', 'n_sets',
                    'best_score', 'n_isolates', 'consensus_len', 'method'])
        by_sp = defaultdict(list)
        for (sp, seg), rows in per_group.items():
            by_sp[sp].append((seg, rows))
        for sp, items in sorted(by_sp.items()):
            rows_all = [r for _, rows in items for r in rows]
            scores = []
            for r in rows_all:
                try:
                    scores.append(float(r.get('score') or 0))
                except (TypeError, ValueError):
                    pass
            best = round(max(scores), 1) if scores else 0.0
            head = rows_all[0]
            w.writerow([sp, len(items), len(rows_all), best,
                        head.get('n_isolates', ''), head.get('consensus_len', ''),
                        head.get('method', '')])

    summary = {
        'tool': 'lamp_batch', 'engine': lc.ENGINE_VERSION,
        'fasta': args.fasta or args.species_index,
        'n_groups': n_groups_total, 'n_ok': ok, 'n_fail': fail,
        'n_species': len(species_ok), 'n_sets': sets_total,
        'params': params, 'mafft': mafft,
        'elapsed_sec': round(time.time() - t0, 1),
        'evidence_note': ('计算设计仅做候选排序，不构成扩增效率/基质性能'
                          '证据；订购前须按 L1-L5 自验。'),
    }
    with open(out_dir / 'lamp_summary.json', 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print(f'[done] {ok}/{len(tasks)} 组出组，{sets_total} 套；'
          f'物种 {len(species_ok)}；失败 {fail}；'
          f'{time.time() - t0:.0f}s -> {out_dir}')


if __name__ == '__main__':
    main()
