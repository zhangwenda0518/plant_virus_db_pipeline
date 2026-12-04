# -*- coding: utf-8 -*-
"""14_gene_score_feasibility.py -- 基因相似度打分层的可行性验证

问题：只靠序列本身（长度先验 + 起始上下文 + 密码子偏好 + GC 框架），
能不能把真基因和"随机 ATG 到终止"分开？

设计
----
正样本  60 个基因组里的 188 条 GenBank 注释 CDS（核苷酸从坐标还原）
负样本  同一批基因组里、与任何正样本重叠 <50% 的 ORF

切分    按基因组 80/20 分（48 训练 / 12 测试），避免同基因组泄漏

特征    log 长度、起始密码子种类、-3 位碱基、GC 框架偏差、密码子对数几率

输出    AUC、各阈值下的召回/ORF 数/精确率

用法: python -I validation/14_gene_score_feasibility.py
"""
import csv
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
sys.path.insert(0, MOD)
sys.path.insert(0, HERE)

import orf_finder  # noqa: E402
import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location(
    "cmp", os.path.join(HERE, "13_orf_method_compare.py"))
cmp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cmp)


# ------------------------------------------------------------------ 特征
def codons_of(seq):
    return [seq[i:i + 3] for i in range(0, len(seq) - 2, 3)]


def gc_frame(seq):
    """GC 框架偏差: GC3 - (GC1+GC2)/2，真编码序列通常为正"""
    if len(seq) < 30:
        return 0.0
    g = [[0, 0] for _ in range(3)]
    for i, ch in enumerate(seq):
        if ch in "GC":
            g[i % 3][0] += 1
        g[i % 3][1] += 1
    f = [g[i][0] / g[i][1] if g[i][1] else 0.0 for i in range(3)]
    return f[2] - (f[0] + f[1]) / 2.0


def start_context(seq, strand):
    """起始密码子 + 相对 -3 位是否嘌呤 (A/G)"""
    s = seq if strand == "+" else orf_finder.revcomp(seq)
    codon = s[:3]
    minus3 = s[3] if len(s) > 3 else "N"   # 这里是占位；真实 -3 在调用处补
    return codon, minus3


class Model:
    def __init__(self):
        self.codon = {}
        self.len_hist = {}
        self.n = 0

    def fit(self, positives):
        """positives: [(nt_seq, aa_len)]"""
        cnt = {}
        for seq, _ in positives:
            for c in codons_of(seq):
                cnt[c] = cnt.get(c, 0) + 1
        tot = sum(cnt.values()) or 1
        bg = 1.0 / 64.0
        self.codon = {c: math.log((v / tot) / bg) for c, v in cnt.items()}
        for _, L in positives:
            b = int(math.log2(max(L, 1)) * 4)
            self.len_hist[b] = self.len_hist.get(b, 0) + 1
        self.n = len(positives)

    def len_llr(self, L):
        """长度对数几率: 真基因分布 vs 均匀(每 3nt 一个终止 ≈ 几何分布)"""
        b = int(math.log2(max(L, 1)) * 4)
        p = (self.len_hist.get(b, 0) + 0.5) / (self.n + 0.5 * len(self.len_hist))
        # 零模型: 终止密码子概率 3/64, 期望长度 ~21 aa
        q = (3.0 / 64.0) * ((61.0 / 64.0) ** max(L - 1, 0))
        return math.log(p / max(q, 1e-12))

    def codon_llr(self, seq):
        cs = codons_of(seq)
        if not cs:
            return 0.0
        vals = [self.codon.get(c, -math.log(64)) for c in cs]
        return sum(vals) / len(vals)

    def score(self, nt_seq):
        L = len(nt_seq) // 3
        return (1.0 * self.len_llr(L)
                + 1.0 * self.codon_llr(nt_seq)
                + 2.0 * gc_frame(nt_seq))


# ------------------------------------------------------------------ 数据
def main():
    gold = cmp.load_gold()
    genomes = {n: s for n, s in cmp.read_fasta(os.path.join(HERE, "gold_genomes.fna"))
               if n in gold}
    names = sorted(genomes)
    train = set(names[:48])
    test = set(names[48:])

    # 每个基因组: 正样本(金标准 CDS) + 负样本(orphan ORF)
    def build(sel):
        pos, neg = [], []
        for name in sel:
            seq = genomes[name]
            rc = orf_finder.revcomp(seq)
            for gs, ge, gst, glen in gold[name]:
                nt = (seq[gs - 1:ge] if gst == "+" else rc[gs - 1:ge])
                pos.append((nt, glen // 3, name, gs, ge))
            for s, e, st in cmp.run_ours(seq, 11, ["ATG"], min_aa=30, collapse=True):
                if any(cmp.overlaps((s, e), (gs, ge), 0.5) and st == gst
                       for gs, ge, gst, _ in gold[name]):
                    continue
                nt = (seq[s - 1:e] if st == "+" else rc[s - 1:e])
                neg.append((nt, (e - s + 1) // 3, name, s, e))
        return pos, neg

    tr_pos, tr_neg = build(train)
    te_pos, te_neg = build(test)
    print(f"训练集 {len(train)} 基因组: 正 {len(tr_pos)}  负 {len(tr_neg)}")
    print(f"测试集 {len(test)} 基因组: 正 {len(te_pos)}  负 {len(te_neg)}")
    print()

    m = Model()
    m.fit([(s, L) for s, L, *_ in tr_pos])

    sp = sorted(m.score(s) for s, *_ in te_pos)
    sn = sorted(m.score(s) for s, *_ in te_neg)
    print("=== 测试集分数分布 ===")
    print("  真基因  中位 %.2f  P10 %.2f  P90 %.2f" % (
        sp[len(sp) // 2], sp[len(sp) // 10], sp[9 * len(sp) // 10]))
    if sn:
        print("  假 ORF  中位 %.2f  P10 %.2f  P90 %.2f" % (
            sn[len(sn) // 2], sn[len(sn) // 10], sn[9 * len(sn) // 10]))

    # AUC (Mann-Whitney)
    allv = [(v, 1) for v in sp] + [(v, 0) for v in sn]
    allv.sort()
    rank = {}
    i = 0
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1][0] == allv[i][0]:
            j += 1
        for k in range(i, j + 1):
            rank[k] = (i + j) / 2.0 + 1
        i = j + 1
    rsum = sum(rank[k] for k, (v, y) in enumerate(allv) if y == 1)
    n1, n0 = len(sp), len(sn)
    auc = (rsum - n1 * (n1 + 1) / 2.0) / (n1 * n0) if n1 and n0 else 0
    print()
    print("=== 判别力 ===")
    print("  AUC = %.3f" % auc)

    print()
    print("=== 阈值扫描 (测试集) ===")
    print("  %8s %8s %8s %10s" % ("阈值", "召回", "假ORF保留", "精确率"))
    for t in [-6, -4, -2, 0, 2, 4, 6, 8]:
        keep_p = sum(1 for s in sp if s >= t)
        keep_n = sum(1 for s in sn if s >= t)
        prec = keep_p / (keep_p + keep_n) if (keep_p + keep_n) else 0
        print("  %8.1f %7.1f%% %8d/%-3d %9.1f%%" % (
            t, keep_p / n1 * 100, keep_n, n0, prec * 100))


if __name__ == "__main__":
    main()
