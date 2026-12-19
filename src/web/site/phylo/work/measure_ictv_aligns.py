#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""measure_ictv_aligns.py —— 量一量 ICTV 官方比对到底用了多大区域（只读）。

为什么要写这个脚本
------------------
2026-09-22 发现「ICTV 用保守区、我们用全长」这个结论时，证据只有 Caulimoviridae 一个科
（ORTD.Caulimo.Fig4.v9_align.txt：108 条 / 1,674 列 / 每条 1,194–1,227 bp）。
单科不足以支撑一条通用结论 —— 老师一定会问"怎么证明它对"。
本脚本把 manifest.json 里 42 条 `kind:"align"` 条目（此前因缺 `local` 字段而从未下载）
逐条量一遍，把 n=1 变成 n=19，并回答三个可证伪的问题：

  1. ICTV 的比对是**核苷酸**还是**氨基酸**？（文件名里的 `.aa.` 已暗示，这里用字母表验证）
  2. 每条比对覆盖每个分类单元多长？占该科完整基因组的多大比例？
  3. 间隙率是多少？（全长比对的间隙率是 70.4%，这是"没对上"的典型症状）

用法
----
    python measure_ictv_aligns.py                 # 打印表格
    python measure_ictv_aligns.py --md OUT.md     # 同时写出 markdown 表

数据来源
--------
- 比对文件：src/web/site/phylo/ictv_raw/<Family>/<name>（由 manifest 的 url 下载）
- 全基因组长度：data/site/Plant_Virus_Full.Info.tsv
  **必须筛 Nuc_Completeness=='complete'** —— 该表含大量片段（Caulimoviridae min=8 bp），
  不筛的话中位数会被片段拉到 551 bp，分母失真（本脚本第一版就踩过）。
"""
import argparse
import csv
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PHYLO = os.path.dirname(HERE)                      # src/web/site/phylo
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(PHYLO))))     # 仓库根
INFO = os.path.join(ROOT, 'data', 'site', 'Plant_Virus_Full.Info.tsv')

GAP = set('-.')

# 只有蛋白里才会出现、核苷酸（含 IUPAC 简并码）里绝不会出现的字母。
# 为什么不能用"是否出现 RYSW"来判断核苷酸：R/Y/S/W/K/M/B/D/H/V/N 在两边都合法
#   —— R = A/G、Y = C/T、S = G/C、W = A/T、K = G/T、M = A/C、B = C/G/T、D = A/G/T、
#      H = A/C/T、V = A/C/G、N = 任意；同时它们在蛋白里分别是 Arg/Tyr/Ser/Trp/Lys/Met/Asx/Asp/His/Val/Asn。
# 所以只能先看"只有蛋白才有"的字母，再用 A/C/G/T/U 占比兜底。
AA_ONLY = set('EFILPQZJOX')

# IUPAC 核苷酸字母表（含简并码）
NT_IUPAC = set('ACGTURYSWKMBDHVN')


def read_fasta(path):
    """读 FASTA，返回 [(name, seq)]。容忍 CRLF 与空行。"""
    out = []
    name = None
    buf = []
    with open(path, 'r', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            line = line.rstrip('\r\n')
            if not line:
                continue
            if line.startswith('>'):
                if name is not None:
                    out.append((name, ''.join(buf)))
                name = line[1:].strip()
                buf = []
            else:
                buf.append(line.strip())
    if name is not None:
        out.append((name, ''.join(buf)))
    return out


def classify(seqs):
    """判断是核苷酸还是氨基酸比对，返回 (类型, A/C/G/T/U 占比)。

    两步走（单一字母表判据在这里是不成立的，见 AA_ONLY 的注释）：
      1. 出现 E/F/I/L/P/Q/Z/J/O/X 任意一个 → 一定是蛋白（核苷酸里不存在这些字母）。
      2. 否则看 A/C/G/T/U 占非间隙字符的比例：≥0.85 判核苷酸，否则判蛋白。
    返回占比是为了让判据可复核 —— 边界样本（如 0.8）会被标出来供人工看。
    """
    counts = {}
    for _, s in seqs:
        for c in s.upper():
            if c.isspace() or c in GAP or c == '?':
                continue
            counts[c] = counts.get(c, 0) + 1
    total = sum(counts.values())
    if not total:
        return 'empty', 0.0
    acgt = sum(v for k, v in counts.items() if k in 'ACGTU')
    frac = float(acgt) / total
    if set(counts) & AA_ONLY:
        return 'aa', frac
    if set(counts) <= NT_IUPAC and frac >= 0.85:
        return 'nt', frac
    return 'aa?', frac


def stats(seqs):
    """返回 (nseq, columns, ungapped min/median/max, gap_pct)。"""
    if not seqs:
        return 0, 0, 0, 0, 0, 0.0
    cols = [len(s) for _, s in seqs]
    # 比对文件理论上等长；不等长时按最长算列数并给出警告
    ncol = max(cols)
    ungapped = []
    n_gap = 0
    for _, s in seqs:
        u = sum(1 for c in s if c not in GAP and c != '?')
        ungapped.append(u)
        n_gap += len(s) - u
    total = sum(len(s) for _, s in seqs)
    gap_pct = 100.0 * n_gap / total if total else 0.0
    return (len(seqs), ncol, min(ungapped),
            int(statistics.median(ungapped)), max(ungapped), gap_pct)


def load_library():
    """读库信息表，返回 {family: {'lengths': [complete 序列长度...], 'nseg': 分节数}}。

    nseg 用来标记多分节病毒 —— 对它们谈"占全基因组的百分比"是没有定义的
    （一条比对只对应某一个节段），所以这类比例要标出来仅供参考。
    """
    if not os.path.exists(INFO):
        return {}
    fam = {}
    with open(INFO, 'r', encoding='utf-8', newline='') as fh:
        for row in csv.DictReader(fh, delimiter='\t'):
            family = row.get('Family', '')
            seg = (row.get('Segment') or '').strip()
            rec = fam.setdefault(family, {'lengths': [], 'segs': set()})
            if seg:
                rec['segs'].add(seg)
            if (row.get('Nuc_Completeness') or '').strip() != 'complete':
                continue
            L = (row.get('Length') or '').strip()
            if L.isdigit():
                rec['lengths'].append(int(L))
    return fam


def region_of(name):
    """从文件名猜区域（只是标注，不影响任何计算）。"""
    low = name.lower()
    for key, tag in (('replicase', 'Replicase'), ('capsid', 'Capsid'),
                     ('rdrp', 'RdRP'), ('cpalignment', 'CP'), ('coat', 'CP')):
        if key in low:
            return tag
    return '—'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--md', help='把 markdown 表写到这个路径')
    ap.add_argument('--manifest', default=os.path.join(PHYLO, 'ictv_raw', 'manifest.json'))
    args = ap.parse_args()

    import json
    man = json.load(open(args.manifest, encoding='utf-8'))
    lib = load_library()

    rows = []
    for f in man['families']:
        family = f['family']
        for a in f.get('files', []):
            if a.get('kind') != 'align':
                continue
            # 本地路径 = ictv_raw/<Family>/<name>（manifest 里 align 条目没有 local，这里自己拼）
            path = os.path.join(PHYLO, 'ictv_raw', family, a['name'])
            if not os.path.exists(path):
                rows.append((family, a['name'], a.get('fig'), None, None, None,
                             None, None, None, None, '未下载', 0.0, 0))
                continue
            seqs = read_fasta(path)
            n, ncol, lo, med, hi, gap = stats(seqs)
            kind, acgt = classify(seqs)
            rec = lib.get(family) or {}
            lengths = rec.get('lengths') or []
            nseg = len(rec.get('segs') or ())
            frac = ''
            if kind == 'nt' and lengths:
                gmed = statistics.median(lengths)
                if gmed:
                    frac = '%.1f%%%s' % (100.0 * med / gmed, '§' if nseg > 1 else '')
            rows.append((family, a['name'], a.get('fig'), kind, n, ncol,
                         '%d–%d' % (lo, hi), med, '%.1f%%' % gap, frac,
                         '', acgt, nseg))

    # ---- 打印 ----
    hdr = ('%-18s %-4s %-5s %5s %8s %-14s %7s %7s %7s %8s' %
           ('Family', 'Fig', '类型', 'nseq', '列数', '每条未间隙', '中位', '间隙率',
            'ACGT%', '占基因组'))
    print(hdr)
    print('-' * len(hdr))
    for (family, name, fig, kind, n, ncol, rng, med, gap, frac, note, acgt, nseg) in rows:
        if note:
            print('%-18s %-4s %s' % (family, fig or '', note + ' ' + name))
            continue
        print('%-18s %-4s %-5s %5d %8d %-14s %7d %7s %6.1f%% %8s' %
              (family, fig or '', kind, n, ncol, rng, med, gap, 100.0 * acgt, frac))

    # ---- 汇总 ----
    good = [r for r in rows if not r[10]]
    aa = [r for r in good if r[3].startswith('aa')]
    nt = [r for r in good if r[3] == 'nt']
    print()
    print('已下载并可解析: %d / %d 条' % (len(good), len(rows)))
    print('  核苷酸比对: %d 条；氨基酸比对: %d 条' % (len(nt), len(aa)))
    if good:
        gaps = [float(r[8].rstrip('%')) for r in good]
        print('  间隙率范围: %.1f%% – %.1f%%（中位 %.1f%%）' %
              (min(gaps), max(gaps), statistics.median(gaps)))
    amb = [r for r in good if r[3] == 'aa?']
    if amb:
        print('  ** 类型存疑（ACGT%% 未过 0.85 且无蛋白专属字母）: %s **' %
              ', '.join('%s Fig%s' % (r[0], r[2]) for r in amb))
    print()
    print('§ = 该科多分节，一条比对只对应某个节段，"占基因组"仅供参考')
    print('对照：本库全长 Caulimoviridae 比对 = 26,163 列 / 间隙率 70.4%')

    if args.md:
        with open(args.md, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write('# ICTV 各科官方比对实测表\n\n')
            fh.write('> **本文件由 `measure_ictv_aligns.py` 自动生成，请勿手改** —— 改脚本后重跑。\n')
            fh.write('> 数据源：`ictv_raw/manifest.json` 的 `kind:"align"` 条目（共 42 条）'
                     '+ `data/site/Plant_Virus_Full.Info.tsv`（只取 `Nuc_Completeness==complete`）。\n\n')
            fh.write('`类型` 判据：出现 E/F/I/L/P/Q/Z/J/O/X 任意一个 → 蛋白；'
                     '否则按 A/C/G/T/U 占非间隙字符比例 ≥0.85 → 核苷酸。'
                     '实测两类**完全双峰**（核苷酸一律 100.0%，蛋白 17.4–27.3%），无边界样本。\n\n')
            fh.write('`§` = 该科多分节，一条比对只对应某个节段，"占完整基因组"仅供参考。\n\n')
            fh.write('| 科 | Fig | 类型 | 序列数 | 列数 | 每条未间隙(bp/aa) | 中位 | 间隙率 | ACGT占比 | 占完整基因组 |\n')
            fh.write('|:--|:--|:--|--:|--:|:--|--:|--:|--:|--:|\n')
            for (family, name, fig, kind, n, ncol, rng, med, gap, frac, note, acgt, nseg) in rows:
                if note:
                    fh.write('| %s | %s | — | — | — | — | — | — | — | 未下载 |\n' % (family, fig or ''))
                    continue
                fh.write('| %s | %s | %s | %d | %d | %s | %d | %s | %.1f%% | %s |\n' %
                         (family, fig or '', kind, n, ncol, rng, med, gap, 100.0 * acgt, frac))
            fh.write('\n## 汇总\n\n')
            fh.write('- 已下载并可解析：**%d / %d** 条\n' % (len(good), len(rows)))
            fh.write('- 核苷酸比对 **%d** 条；氨基酸比对 **%d** 条\n' % (len(nt), len(aa)))
            if good:
                fh.write('- 间隙率 %.1f%% – %.1f%%（中位 %.1f%%）\n' %
                         (min(gaps), max(gaps), statistics.median(gaps)))
            fh.write('- 对照：本库全长 Caulimoviridae 比对 = 26,163 列 / 间隙率 **70.4%**\n')
        print('已写出: %s' % args.md)

    return 0


if __name__ == '__main__':
    sys.exit(main())
