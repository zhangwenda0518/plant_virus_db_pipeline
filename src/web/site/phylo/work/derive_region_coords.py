#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""derive_region_coords.py —— 从 ICTV 自己的比对反推"保守区"在库内全长上的坐标（只读）。

解决什么问题
------------
M9/M11 的结论是「要按科取同源编码区建树」，但本地库
`data/site/Plant_Virus_Full.Info.tsv` **只有 Family/Segment/Length，没有 CDS 坐标**，
所以"取哪个区域"一度是卡住的。本脚本给出**不需要任何注释文件**的做法：

    ICTV 官方比对里每条序列 = 该科全长上的某一段
    → 把比对里的序列（去间隙后）在库内对应全长上做**精确子串匹配**
    → 匹配到的区间就是 ICTV 用的那个区域，坐标直接读出来

因为 ICTV 自己就是拿这些全长截出来的，所以匹配是**精确**的，不需要比对、不需要容错。
匹配不上再试反向互补链。

适用范围（重要）
----------------
**只对核苷酸比对有效**。10/19 条 ICTV 比对是氨基酸的（M11），蛋白序列无法直接在
核酸全长里匹配，需要先翻译/做 tblastn —— 那是另一条路，本脚本不覆盖，会明确报错退出。

用法
----
    python derive_region_coords.py --family Caulimoviridae
    python derive_region_coords.py --family Virgaviridae \
        --align ictv_raw/Virgaviridae/OPSR.Virga.Alignment.Fig3.v1.fst --md out.md

输出
----
每条序列的命中区间、命中链向；汇总给出区间的一致性（是否都落在同一个窗口）、
占全长的比例，以及**未命中清单**（不隐瞒）。
"""
import argparse
import csv
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PHYLO = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(PHYLO))))
INFO = os.path.join(ROOT, 'data', 'site', 'Plant_Virus_Full.Info.tsv')
FASTA = os.path.join(ROOT, 'data', 'site', 'Plant_Virus_Full.fasta')

# ICTV 叶名里的登录号写法很杂，统一用"登录号样式"的 token 抽取：
#   Agapanthus_tungrovirus_(MT501685)   CeLV_MH932227   OMV_AJ306719_AJ306718
#   X15656 Tomato yellow leaf curl virus    AJ012005_CWMV
ACC_RE = re.compile(r'[A-Z]{1,4}_?[0-9]{5,8}')

COMP = str.maketrans('ACGTUNRYSWKMBDHVacgtunryswkmbdhv',
                     'TGCAANYRSWMKVHDBtgcaanyrswmkvhdb')


def revcomp(s):
    return s.translate(COMP)[::-1]


def read_fasta(path):
    seqs = []
    name, buf = None, []
    with open(path, 'r', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            line = line.rstrip('\r\n')
            if not line:
                continue
            if line.startswith('>'):
                if name is not None:
                    seqs.append((name, ''.join(buf)))
                name = line[1:].strip()
                buf = []
            else:
                buf.append(line.strip())
    if name is not None:
        seqs.append((name, ''.join(buf)))
    return seqs


def library_accessions(family):
    """返回该科在库里的 {去版本号登录号: 完整登录号}。"""
    acc = {}
    with open(INFO, 'r', encoding='utf-8', newline='') as fh:
        for row in csv.DictReader(fh, delimiter='\t'):
            if row.get('Family') != family:
                continue
            a = (row.get('Accession') or '').strip()
            if a:
                acc[a.split('.')[0]] = a
    return acc


def load_family_sequences(acc_set, want_full):
    """流式扫全库 FASTA，只留下该科的序列。

    want_full: 去版本号登录号 -> 完整登录号；返回 {完整登录号: 序列}
    """
    out = {}
    name, buf = None, []
    with open(FASTA, 'r', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            line = line.rstrip('\r\n')
            if not line:
                continue
            if line.startswith('>'):
                if name is not None and name.split('.')[0] in acc_set:
                    out[want_full[name.split('.')[0]]] = ''.join(buf).upper()
                name = line[1:].strip()
                buf = []
            else:
                buf.append(line.strip())
        if name is not None and name.split('.')[0] in acc_set:
            out[want_full[name.split('.')[0]]] = ''.join(buf).upper()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--family', required=True)
    ap.add_argument('--align', help='默认取该科目录下第一个 kind:align 的文件')
    ap.add_argument('--md')
    args = ap.parse_args()

    import json
    man = json.load(open(os.path.join(PHYLO, 'ictv_raw', 'manifest.json'), encoding='utf-8'))
    entry = next((f for f in man['families'] if f['family'] == args.family), None)
    if entry is None:
        print('manifest 里没有这个科: %s' % args.family, file=sys.stderr)
        return 2
    aligns = [a for a in entry.get('files', []) if a.get('kind') == 'align']
    if not aligns:
        print('该科没有 align 条目', file=sys.stderr)
        return 2
    path = args.align or os.path.join(PHYLO, 'ictv_raw', args.family, aligns[0]['name'])
    if not os.path.exists(path):
        print('比对文件不存在（需先下载）: %s' % path, file=sys.stderr)
        return 2

    ictv = read_fasta(path)
    # 氨基酸比对无法在核酸全长里精确匹配 —— 明确拒绝，不要给出假结果
    letters = set()
    for _, s in ictv:
        letters.update(c for c in s.upper() if c not in '-.?')
    if letters & set('EFILPQZJOX'):
        print('** 这是氨基酸比对，无法在核酸全长里做精确匹配。**', file=sys.stderr)
        print('   需要先翻译或做 tblastn —— 本脚本不覆盖。', file=sys.stderr)
        return 3

    acc_map = library_accessions(args.family)
    print('库内 %s 登录号: %d 个' % (args.family, len(acc_map)))
    print('ICTV 比对: %s（%d 条）' % (os.path.basename(path), len(ictv)))

    # 先看命中率，再决定要不要把整科序列读进内存。
    # 未命中必须分两类报，否则会误导：
    #   ① 名字里根本没有登录号样式的 token
    #   ② 有登录号，但库里没有这条（最常见的原因：ICTV 用原始 GenBank 号如 X15656，
    #      而本库很多条目是 RefSeq（NC_*），两者对不上）
    # 早期版本把两类合并成"名字里抽不到登录号"，对 `Epiphyllum_..._(MH396440)`
    # 这种明显带登录号的名字是错的（2026-09-22 修正）。
    todo = []
    no_acc = []          # ① 抽不到登录号
    not_in_lib = []      # ② 有登录号但库内没有
    for name, s in ictv:
        all_toks = ACC_RE.findall(name)
        if not all_toks:
            no_acc.append(name)
            continue
        toks = [t for t in all_toks if t in acc_map]
        if not toks:
            not_in_lib.append((name, all_toks))
            continue
        todo.append((name, s.replace('-', '').replace('.', '').upper(), toks))

    seqs = load_family_sequences({t for _, _, ts in todo for t in ts}, acc_map)
    print('已从全库读入该科序列: %d 条' % len(seqs))
    print()

    hits = []
    miss = []
    for name, q, toks in todo:
        got = None
        for t in toks:
            full = acc_map[t]
            seq = seqs.get(full)
            if not seq:
                continue
            i = seq.find(q)
            if i >= 0:
                got = (full, i + 1, i + len(q), '+')
                break
            r = revcomp(seq)
            i = r.find(q)
            if i >= 0:
                # 反向链：换算回正链坐标
                got = (full, len(seq) - (i + len(q)) + 1, len(seq) - i, '-')
                break
        if got:
            hits.append((name,) + got)
        else:
            miss.append(name)

    print('=== 命中 %d / %d 条 ===' % (len(hits), len(ictv)))
    if miss:
        print('登录号在库内、但序列匹配不上 %d 条（序列被裁剪/改版，或含简并码）:' % len(miss))
        for m in miss[:10]:
            print('   ', m)
        if len(miss) > 10:
            print('    ... 其余 %d 条' % (len(miss) - 10))
    # no_acc / not_in_lib 也必须报出来，否则 命中 + 未命中 ≠ 总数，账对不上
    if not_in_lib:
        print('有登录号但库内没有 %d 条（多为 ICTV 用原始 GenBank 号、本库是 RefSeq）:' % len(not_in_lib))
        for m, toks in not_in_lib[:10]:
            print('    %-58s [%s]' % (m[:58], ','.join(toks[:3])))
        if len(not_in_lib) > 10:
            print('    ... 其余 %d 条' % (len(not_in_lib) - 10))
    if no_acc:
        print('名字里根本没有登录号 %d 条:' % len(no_acc))
        for m in no_acc[:10]:
            print('   ', m)
    assert len(hits) + len(miss) + len(not_in_lib) + len(no_acc) == len(ictv), \
        '账不平: %d(命中) + %d(匹配不上) + %d(库内无) + %d(无登录号) != %d' % (
            len(hits), len(miss), len(not_in_lib), len(no_acc), len(ictv))
    print()

    if not hits:
        return 1

    # 区间一致性
    starts = [h[2] for h in hits]
    ends = [h[3] for h in hits]
    pct = [100.0 * (h[3] - h[2] + 1) / len(seqs[h[1]]) for h in hits]
    strand = {}
    for h in hits:
        strand[h[4]] = strand.get(h[4], 0) + 1

    print('起点  中位 %d，范围 %d – %d' % (int(statistics.median(starts)), min(starts), max(starts)))
    print('终点  中位 %d，范围 %d – %d' % (int(statistics.median(ends)), min(ends), max(ends)))
    print('区间长度 中位 %d bp，范围 %d – %d bp' % (
        int(statistics.median([h[3] - h[2] + 1 for h in hits])),
        min(h[3] - h[2] + 1 for h in hits), max(h[3] - h[2] + 1 for h in hits)))
    print('占各序列全长 中位 %.1f%%，范围 %.1f%% – %.1f%%' % (
        statistics.median(pct), min(pct), max(pct)))
    print('链向: %s' % ', '.join('%s×%d' % (k, v) for k, v in sorted(strand.items())))
    print()
    print('判读：起点/终点的**范围很窄**才说明 ICTV 截的是同一个区域；')
    print('      范围很宽则说明只是"逐条匹配上了"，区域并不统一，不能当坐标用。')

    if args.md:
        with open(args.md, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write('# %s：从 ICTV 比对反推的区域坐标\n\n' % args.family)
            fh.write('> 由 `derive_region_coords.py` 生成（`--family %s`），请勿手改。\n\n' % args.family)
            fh.write('- ICTV 比对：`%s`（%d 条）\n' % (os.path.basename(path), len(ictv)))
            fh.write('- 命中：**%d / %d**（%.0f%%）\n' % (len(hits), len(ictv), 100.0 * len(hits) / len(ictv)))
            fh.write('- 起点中位 %d（%d–%d）；终点中位 %d（%d–%d）\n' % (
                int(statistics.median(starts)), min(starts), max(starts),
                int(statistics.median(ends)), min(ends), max(ends)))
            fh.write('- 占全长中位 **%.1f%%**（%.1f–%.1f%%）\n' % (
                statistics.median(pct), min(pct), max(pct)))
            fh.write('- 链向：%s\n\n' % ', '.join('%s×%d' % (k, v) for k, v in sorted(strand.items())))
            fh.write('| ICTV 叶名 | 库登录号 | 起 | 止 | 链 | 全长 | 占比 |\n')
            fh.write('|:--|:--|--:|--:|:-:|--:|--:|\n')
            for h in hits:
                L = len(seqs[h[1]])
                fh.write('| %s | %s | %d | %d | %s | %d | %.1f%% |\n' %
                         (h[0], h[1], h[2], h[3], h[4], L, 100.0 * (h[3] - h[2] + 1) / L))
            if miss:
                fh.write('\n## 匹配上了但未命中 %d 条\n\n' % len(miss))
                for m in miss:
                    fh.write('- %s\n' % m)
            if not_in_lib:
                fh.write('\n## 有登录号但库内没有 %d 条\n\n' % len(not_in_lib))
                for m, toks in not_in_lib:
                    fh.write('- %s `[%s]`\n' % (m, ','.join(toks[:3])))
            if no_acc:
                fh.write('\n## 名字里根本没有登录号 %d 条\n\n' % len(no_acc))
                for m in no_acc:
                    fh.write('- %s\n' % m)
        print('已写出: %s' % args.md)
    return 0


if __name__ == '__main__':
    sys.exit(main())
