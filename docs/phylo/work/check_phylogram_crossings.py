#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
诊断 /phylo/molecular/ 的枝长树（phylogram）为什么会出现「边交叉」。

【背景】
页面 index.html 的 drawPhylogram() 画一条边用的折点是：
    [[px, py], [cx, py], [cx, cy]]          ← 记作「风格 A」
即「先在**父节点**的 y 上水平走到子节点的 x，再垂直落到子节点」。
横线画在父节点的 y 上。

这在**等距 cladogram**（所有枝长相同）里完全没问题 —— 横线都很短。
但本页默认按**真实枝长**定 x（`state.useBL = true`，复选框默认勾选），
于是一条长枝的横线会从父节点一路横扫到很右边，**穿过**它左右两侧
其它枝条的竖线 —— 这就是画面上看到的「交叉」。

枝长树的正确写法是：
    [[px, py], [px, cy], [cx, cy]]          ← 记作「风格 B」
即「先在**父节点**的 x 上垂直走到子节点的 y，再水平走到子节点」。
横线画在子节点的 y 上，长度正好等于枝长，且不会跨越其它分支。

【本脚本做什么】
不依赖浏览器：把 drawPhylogram() 的布局算法（setD / setY / setX）
用 Python 原样复刻一遍，然后
  ① 按风格 A 建边、② 按风格 B 建边，
分别数「横线段 × 竖线段」的**严格相交**数（端点相接不算），
对全部 38 棵树做对比。

注意：交叉数是**仿射不变量** —— 画布宽高、gap、padL 只做单调缩放，
不改变交点的有无。所以这里用固定的 W=1200 即可，不必知道真实视口宽。

用法：
    python check_phylogram_crossings.py            # 全部树
    python check_phylogram_crossings.py --tree Alphaflexiviridae|Fig3
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.normpath(os.path.join(HERE, '..', 'molecular_trees.json'))

EPS = 1e-9


def leaf_gap(n):
    """复刻 index.html 的 leafGap()。"""
    return 11 if n > 400 else (12 if n > 220 else (13 if n > 120 else 15))


def iter_leaves(n):
    if not n.get('ch'):
        yield n
    else:
        for c in n['ch']:
            yield from iter_leaves(c)


def layout(root, W=1200, use_bl=True):
    """复刻 drawPhylogram() 的坐标计算，就地写入 _d / _x / _y。"""
    leaf_n = sum(1 for _ in iter_leaves(root))
    gap = leaf_gap(leaf_n)
    padT, padL = 26, 14
    label_w = min(300, max(150, round(W * 0.26)))
    plot_w = max(160, W - padL - label_w)

    def set_d(n, cum, depth):
        n['_d'] = cum if use_bl else depth
        for c in n.get('ch', []):
            set_d(c, cum + (c.get('bl') or 0), depth + 1)
    set_d(root, 0, 0)

    yi = [0]
    max_d = [0.0]

    def set_y(n):
        ch = n.get('ch', [])
        if not ch:
            n['_y'] = padT + yi[0] * gap
            yi[0] += 1
            if n['_d'] > max_d[0]:
                max_d[0] = n['_d']
            return n['_y']
        ys = [set_y(c) for c in ch]
        n['_y'] = (ys[0] + ys[-1]) / 2.0
        return n['_y']
    set_y(root)

    scale = plot_w / max_d[0] if max_d[0] > 0 else 0.0

    def set_x(n):
        n['_x'] = padL + n['_d'] * scale
        for c in n.get('ch', []):
            set_x(c)
    set_x(root)

    return leaf_n, plot_w


def edges(root, style):
    """返回 [(h_seg, v_seg), ...]；h_seg=(y, x1, x2)，v_seg=(x, y1, y2)。"""
    out = []

    def walk(n):
        for c in n.get('ch', []):
            px, py, cx, cy = n['_x'], n['_y'], c['_x'], c['_y']
            if style == 'A':                       # 现行：横线在父节点的 y 上
                h = (py, min(px, cx), max(px, cx))
                v = (cx, min(py, cy), max(py, cy))
            else:                                  # 候选修复：竖线在父节点的 x 上
                v = (px, min(py, cy), max(py, cy))
                h = (cy, min(px, cx), max(px, cx))
            out.append((h, v))
            walk(c)
    walk(root)
    return out


def analyse(es):
    """数严格相交的 横×竖 对数，以及退化（零长）边数。"""
    cross = 0
    hs = [e[0] for e in es]
    vs = [e[1] for e in es]
    for i, (hy, hx1, hx2) in enumerate(hs):
        if hx2 - hx1 < EPS:
            continue
        for j, (vx, vy1, vy2) in enumerate(vs):
            if i == j or vy2 - vy1 < EPS:
                continue
            if hx1 + EPS < vx < hx2 - EPS and vy1 + EPS < hy < vy2 - EPS:
                cross += 1
    degen_h = sum(1 for (_, a, b) in hs if b - a < EPS)
    degen_v = sum(1 for (_, a, b) in vs if b - a < EPS)
    # 共线重叠的横线对（同一 y 上两条横线在 x 上重叠）—— 视觉上糊成一条
    over = 0
    by_y = {}
    for (hy, a, b) in hs:
        if b - a < EPS:
            continue
        by_y.setdefault(round(hy, 6), []).append((a, b))
    for y, segs in by_y.items():
        segs.sort()
        for k in range(len(segs) - 1):
            if segs[k + 1][0] < segs[k][1] - EPS:
                over += 1
    return cross, degen_h, degen_v, over


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tree', default=None, help='只测这一棵，如 Alphaflexiviridae|Fig3')
    args = ap.parse_args()

    d = json.load(open(DATA, encoding='utf-8'))
    rows = []
    for fam in d['families']:
        for t in fam['trees']:
            if args.tree and t['id'] != args.tree:
                continue
            root = t['tree']
            leaf_n, plot_w = layout(root, W=1200, use_bl=True)
            ea = edges(root, 'A')
            ca, dha, dva, ova = analyse(ea)
            # 重置布局后按风格 B 重建（_x/_y 会被覆盖，但结构不变）
            root = t['tree']
            layout(root, W=1200, use_bl=True)
            eb = edges(root, 'B')
            cb, dhb, dvb, ovb = analyse(eb)
            rows.append({
                'id': t['id'], 'leaves': leaf_n, 'edges': len(ea),
                'A_cross': ca, 'B_cross': cb,
                'A_degen': (dha, dva), 'B_degen': (dhb, dvb),
                'A_overlap': ova, 'B_overlap': ovb,
                'hasBL': t['stats'].get('hasBranchLengths'),
                'rttMax': t['stats'].get('rttMax'),
                'rttMed': t['stats'].get('rttMed'),
            })

    print('%-34s %5s %6s | %8s %8s | %7s %7s | %6s %6s'
          % ('tree', 'leaves', 'edges', 'A_交叉', 'B_交叉', 'A_重叠', 'B_重叠', 'A退化', 'B退化'))
    print('-' * 104)
    for r in rows:
        print('%-34s %5d %6d | %8d %8d | %7d %7d | %6d %6d'
              % (r['id'], r['leaves'], r['edges'],
                 r['A_cross'], r['B_cross'], r['A_overlap'], r['B_overlap'],
                 sum(r['A_degen']), sum(r['B_degen'])))
    print('-' * 104)
    nA = sum(r['A_cross'] for r in rows)
    nB = sum(r['B_cross'] for r in rows)
    oA = sum(r['A_overlap'] for r in rows)
    oB = sum(r['B_overlap'] for r in rows)
    print('合计 %d 棵树：风格 A（现行）交叉 %d 处、共线重叠 %d 处；'
          '风格 B（候选）交叉 %d 处、共线重叠 %d 处'
          % (len(rows), nA, oA, nB, oB))
    bad = [r['id'] for r in rows if r['A_cross'] > 0]
    if bad:
        print('\n风格 A 存在交叉的树（%d 棵）：' % len(bad))
        for b in bad:
            print('   ', b)
    return 0


if __name__ == '__main__':
    sys.exit(main())
