#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""global_align.py -- 蛋白全局比对与参考切点映射（纯标准库）。

用途
----
给 ``pvdb_annotate.py`` 的“参考切点投影”提供**全局比对列映射**，替代
``project_cuts`` 里按 HSP 坐标的线性缩放：

    ref 残基 p  --(全局比对列)-->  query 残基 q

接口（供其它模块按契约调用）
--------------------------
``align_proteins(ref_seq, qry_seq, open_gap=-11.0, extend_gap=-1.0) -> AlignResult``

``AlignResult`` 字段：

    ref_to_qry  : dict[int, int]  1-based ref  -> 1-based qry；ref 对齐到 gap 的
                                   位置不出现在键里
    qry_to_ref  : dict[int, int]  反向映射，规则相同
    identity    : float           对齐列中相同残基 / 双方均非 gap 的列数
                                  （X 与 X 字面相同也计入）；没有双方非 gap
                                  列时为 0.0
    score       : float           最终全局比对得分
    ref_len     : int             清洗后参考序列长度
    qry_len     : int             清洗后 query 序列长度
    n_aligned_ref: int            ref 中被映射的残基数（== len(ref_to_qry)）

``project_positions(ref_to_qry, positions, tol=0) -> list[int]``
    参考切点（1-based，可迭代）-> query 位置。``tol`` 允许在 ±tol 范围内找
    最近的、有映射的参考位置；找不到的切点被省略。输出顺序与输入一致，
    不做排序/去重。

算法
----
Needleman-Wunsch 全局比对，仿射 gap（Gotoh 三状态：M / Ix / Iy）：

    M[i][j]  = max(M[i-1][j-1], Ix[i-1][j-1], Iy[i-1][j-1]) + s(a_i, b_j)
    Ix[i][j] = max(M[i-1][j] + open, Ix[i-1][j] + extend)   # ref 有、qry 为 gap
    Iy[i][j] = max(M[i][j-1] + open, Iy[i][j-1] + extend)   # qry 有、ref 为 gap

长度为 k 的 gap 代价为 ``open_gap + (k - 1) * extend_gap``（k >= 1）。
默认 ``-11 / -1`` 即 BLAST/EMBOSS 常见的开放-延伸语义。

打分矩阵为内置 BLOSUM62（20 种标准氨基酸 + X；X 对任意残基含自身均为 -1），
矩阵对称。非法字符（含 ``*``、``-``、数字等）一律按 X 处理；空白字符被忽略；
小写自动转大写。不做任何外部依赖。

复杂度
------
设 n = len(ref)，m = len(qry)：

* 时间：O(n*m)（DP 与回溯；回溯本身 O(n+m)）。
* 空间：回溯指针 ``(n+1)*(m+1)`` 字节 + 两行得分数组 O(m)。
  3000 x 3000 的回溯表为 9,006,001 字节（约 8.6 MiB），远小于
  数值 DP 矩阵；不需要 numpy。
* 本机实测（Python 3.12，3000 aa x 3000 aa，20% 替换）：约 2.3 s，
  进程峰值 RSS 增量约 10 MiB（回溯表 8.6 MiB + 得分行）。

快速路径
--------
* 两条序列完全相同：直接返回 identity=1.0 与恒等映射，O(n)。
* 一条为空：返回空映射，得分按纯 gap 计算。
* 长度比 >= 10 倍：不做 DP，直接返回 identity=0.0、score=0.0、空映射
  （调用方通常只需知道“不可信”）。这是本模块对“长度差 10 倍以上”的
  约定行为。

本模块只依赖 Python 标准库；不使用 pytorch / biopython / numpy。
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Dict, Iterable, List

__all__ = ["AlignResult", "align_proteins", "project_positions"]

# ---------------------------------------------------------------- BLOSUM62
#: 20 种标准氨基酸顺序（BLOSUM62 的经典顺序）
_BLOSUM_ORDER = "ARNDCQEGHILKMFPSTWYV"

#: 20x20 BLOSUM62（对称；数值来自 NCBI BLOSUM62）
_BLOSUM20 = [
    # A   R   N   D   C   Q   E   G   H   I   L   K   M   F   P   S   T   W   Y   V
    [4, -1, -2, -2, 0, -1, -1, 0, -2, -4, -1, -1, -1, -2, -1, 1, 0, -3, -2, 0],   # A
    [-1, 5, 0, -2, -3, 1, 0, -2, 0, -3, -2, 2, -1, -3, -2, -1, -1, -3, -2, -3],  # R
    [-2, 0, 6, 1, -3, 0, 0, 0, 1, -3, -3, 0, -2, -3, -2, 1, 0, -4, -2, -3],      # N
    [-2, -2, 1, 6, -3, 0, 2, -1, -1, -3, -4, -1, -3, -3, -1, 0, -1, -4, -3, -3], # D
    [0, -3, -3, -3, 9, -3, -4, -3, -3, -1, -1, -3, -1, -2, -3, -1, -1, -2, -2, -1],  # C
    [-1, 1, 0, 0, -3, 5, 2, -2, 0, -3, -2, 1, 0, -3, -1, 0, -1, -2, -1, -2],     # Q
    [-1, 0, 0, 2, -4, 2, 5, -2, 0, -3, -3, 1, -2, -3, -1, 0, -1, -3, -2, -2],    # E
    [0, -2, 0, -1, -3, -2, -2, 6, -2, -4, -4, -2, -3, -3, -2, 0, -2, -2, -3, -3],  # G
    [-2, 0, 1, -1, -3, 0, 0, -2, 8, -3, -3, -1, -2, -1, -2, -1, -2, -2, 2, -3],  # H
    [-4, -3, -3, -3, -1, -3, -3, -4, -3, 4, 2, -3, 1, 0, -3, -2, -1, -3, -1, 3], # I
    [-1, -2, -3, -4, -1, -2, -3, -4, -3, 2, 4, -2, 2, 0, -3, -2, -1, -2, -1, 1], # L
    [-1, 2, 0, -1, -3, 1, 1, -2, -1, -3, -2, 5, -1, -3, -1, 0, -1, -3, -2, -2],  # K
    [-1, -1, -2, -3, -1, 0, -2, -3, -2, 1, 2, -1, 5, 0, -2, -1, -1, -1, -1, 1],  # M
    [-2, -3, -3, -3, -2, -3, -3, -3, -1, 0, 0, -3, 0, 6, -4, -2, -2, 1, 3, -1],  # F
    [-1, -2, -2, -1, -3, -1, -1, -2, -2, -3, -3, -1, -2, -4, 7, -1, -1, -4, -3, -2],  # P
    [1, -1, 1, 0, -1, 0, 0, 0, -1, -2, -2, 0, -1, -2, -1, 4, 1, -3, -2, -2],     # S
    [0, -1, 0, -1, -1, -1, -1, -2, -2, -1, -1, -1, -1, -2, -1, 1, 5, -2, -2, 0], # T
    [-3, -3, -4, -4, -2, -2, -3, -2, -2, -3, -2, -3, -1, 1, -4, -3, -2, 11, 2, -3],  # W
    [-2, -2, -2, -3, -2, -1, -2, -3, 2, -1, -1, -2, -1, 3, -3, -2, -2, 2, 7, -1],    # Y
    [0, -3, -3, -3, -1, -2, -2, -3, -3, 3, 1, -2, 1, -1, -2, -2, 0, -3, -1, 4],  # V
]

_ALPHABET = _BLOSUM_ORDER + "X"          # 21 个符号：20 标准 + X
_CODEX = {ch: i for i, ch in enumerate(_ALPHABET)}

#: 21x21 打分矩阵：标准 20 种取 BLOSUM62，X 行/列统一 -1（X-X 也是 -1）
_BLOSUM = [[-1] * 21 for _ in range(21)]
for _i in range(20):
    for _j in range(20):
        _BLOSUM[_i][_j] = _BLOSUM20[_i][_j]

#: 长度比门槛：max/min >= 10 时不做 DP，直接判低相似
_MAX_LEN_RATIO = 10

#: 负无穷哨兵（有限值，避免 inf 传播/比较的边界问题）
_NEG = -1.0e18


# ---------------------------------------------------------------- 结果对象
@dataclass
class AlignResult:
    """全局比对结果（字段含义见模块 docstring）。"""

    ref_to_qry: Dict[int, int]
    qry_to_ref: Dict[int, int]
    identity: float
    score: float
    ref_len: int
    qry_len: int
    n_aligned_ref: int

    def __repr__(self) -> str:  # 避免大字典刷屏
        return (
            "AlignResult(identity=%.4f, score=%.1f, ref_len=%d, qry_len=%d, "
            "n_aligned_ref=%d, mapped=%d/%d)"
            % (self.identity, self.score, self.ref_len, self.qry_len,
               self.n_aligned_ref, len(self.ref_to_qry), self.ref_len)
        )


# ---------------------------------------------------------------- 输入清洗
def _sanitize(seq: str) -> str:
    """转大写、去空白、非法字符 -> X；返回只含 20 标准氨基酸与 X 的串。"""
    if not seq:
        return ""
    out = []
    for ch in str(seq).upper():
        if ch in _CODEX:
            out.append(ch)
        elif ch.isspace():
            continue                    # 换行/空格/制表符：格式字符，直接丢掉
        else:
            out.append("X")             # '*', '-', 数字, B/Z/J/U/O ... -> X
    return "".join(out)


def _encode(seq: str) -> List[int]:
    """清洗后的序列 -> 0..20 的索引列表。"""
    return [_CODEX[ch] for ch in seq]


# ---------------------------------------------------------------- DP 核心
def _gotoh_traceback(a_idx: List[int], b_idx: List[int],
                     open_gap: float, extend_gap: float):
    """仿射 gap 的 NW DP + 单字节/格回溯表。

    返回 ``(trace, width, final_state, score)``。trace 每字节：
      bit 0-1: M  的前驱（0=M, 1=Ix, 2=Iy）
      bit 2  : Ix 的前驱（0=M, 1=Ix）
      bit 3  : Iy 的前驱（0=M, 1=Iy）
    等分时优先 M，其次 Ix / Iy，保证结果确定。
    """
    n = len(a_idx)
    m = len(b_idx)
    width = m + 1

    trace = bytearray((n + 1) * width)
    # 第 0 行边界：只能走 Iy（query 有、ref 为 gap）
    trace[0] = 0
    for j in range(1, width):
        trace[j] = 0 if j == 1 else 8

    # 第 0 行得分
    m_prev = [0.0] + [_NEG] * m
    ix_prev = [_NEG] * width
    iy_prev = [_NEG] * width
    for j in range(1, width):
        iy_prev[j] = open_gap + (j - 1) * extend_gap

    # 同一条 ref 残基的打分行只需算一次：序列字母表最多 21 种
    score_rows = {}
    for ai in set(a_idx):
        score_rows[ai] = [_BLOSUM[ai][bi] for bi in b_idx]

    o = open_gap
    e = extend_gap

    for i in range(1, n + 1):
        srow = score_rows[a_idx[i - 1]]
        m_cur = [_NEG] * width
        ix_cur = [_NEG] * width
        iy_cur = [_NEG] * width
        rowbits = bytearray(width)

        # j = 0：只有 Ix 合法（ref 前缀全部对 gap）
        ix_cur[0] = o + (i - 1) * e
        rowbits[0] = 0 if i == 1 else 4

        for j in range(1, width):
            # ---- M：斜向，来自上一行左一列
            a = m_prev[j - 1]
            b = ix_prev[j - 1]
            c = iy_prev[j - 1]
            if a >= b:
                if a >= c:
                    mv = a
                    code = 0
                else:
                    mv = c
                    code = 2
            else:
                if b >= c:
                    mv = b
                    code = 1
                else:
                    mv = c
                    code = 2
            m_cur[j] = mv + srow[j - 1]

            # ---- Ix：gap in query，消耗 ref
            xv1 = m_prev[j] + o
            xv2 = ix_prev[j] + e
            if xv1 >= xv2:
                ix_cur[j] = xv1
            else:
                ix_cur[j] = xv2
                code |= 4

            # ---- Iy：gap in ref，消耗 query（依赖本行左侧 M[i][j-1]）
            yv1 = m_cur[j - 1] + o
            yv2 = iy_cur[j - 1] + e
            if yv1 >= yv2:
                iy_cur[j] = yv1
            else:
                iy_cur[j] = yv2
                code |= 8

            rowbits[j] = code

        trace[i * width:(i + 1) * width] = rowbits
        m_prev, ix_prev, iy_prev = m_cur, ix_cur, iy_cur

    # ---- 终点：三状态取最大（等分优先 M > Ix > Iy）
    mm = m_prev[m]
    xx = ix_prev[m]
    yy = iy_prev[m]
    if mm >= xx and mm >= yy:
        state = 0
        score = mm
    elif xx >= yy:
        state = 1
        score = xx
    else:
        state = 2
        score = yy

    return trace, width, state, score


def _traceback(trace: bytes, width: int, state: int,
               a_idx: List[int], b_idx: List[int]):
    """沿压缩回溯表走完整条路径，返回 (ref_to_qry, qry_to_ref, matches)。"""
    n = len(a_idx)
    m = len(b_idx)
    i, j = n, m
    matches = 0
    ref_to_qry: Dict[int, int] = {}
    qry_to_ref: Dict[int, int] = {}

    while i > 0 or j > 0:
        code = trace[i * width + j]

        if state == 0:                      # M：ref i <-> qry j
            if i == 0 or j == 0:            # 防御性终止（正常到不了）
                break
            ref_to_qry[i] = j
            qry_to_ref[j] = i
            if a_idx[i - 1] == b_idx[j - 1]:
                matches += 1
            state = code & 3
            i -= 1
            j -= 1
        elif state == 1:                    # Ix：ref i 对 gap
            if i == 0:
                break
            state = 0 if ((code >> 2) & 1) == 0 else 1
            i -= 1
        else:                               # Iy：qry j 对 gap
            if j == 0:
                break
            state = 0 if ((code >> 3) & 1) == 0 else 2
            j -= 1

    return ref_to_qry, qry_to_ref, matches


# ---------------------------------------------------------------- 对外接口
def align_proteins(ref_seq: str, qry_seq: str,
                   open_gap: float = -11.0,
                   extend_gap: float = -1.0) -> AlignResult:
    """Needleman-Wunsch 全局比对（仿射 gap，BLOSUM62），返回列映射。

    参数
    ----
    ref_seq, qry_seq : 蛋白序列（1-letter）。非法字符按 X；空白被忽略。
    open_gap         : 打开一个 gap 的得分（默认 -11）。
    extend_gap       : 每延伸一个残基的得分（默认 -1）；长度 k 的 gap 代价
                       为 open_gap + (k - 1) * extend_gap。

    返回
    ----
    AlignResult（字段见模块 docstring）。

    复杂度
    ------
    O(n*m) 时间；O(n*m) 字节回溯表 + O(m) 得分行。3000x3000 约 9 MB。
    """
    ref = _sanitize(ref_seq)
    qry = _sanitize(qry_seq)
    n = len(ref)
    m = len(qry)

    # ---- 空序列
    if n == 0 and m == 0:
        return AlignResult({}, {}, 0.0, 0.0, 0, 0, 0)
    if n == 0:
        score = float(open_gap + (m - 1) * extend_gap)
        return AlignResult({}, {}, 0.0, score, 0, m, 0)
    if m == 0:
        score = float(open_gap + (n - 1) * extend_gap)
        return AlignResult({}, {}, 0.0, score, n, 0, 0)

    # ---- 完全相同：O(n) 快速路径
    if ref == qry:
        a_idx = _encode(ref)
        score = float(sum(_BLOSUM[i][i] for i in a_idx))
        ident = {i: i for i in range(1, n + 1)}
        return AlignResult(ident, dict(ident), 1.0, score, n, n, n)

    # ---- 长度差 >= 10 倍：不做 DP，直接判低相似
    short, long_ = (n, m) if n <= m else (m, n)
    if long_ >= _MAX_LEN_RATIO * short:
        return AlignResult({}, {}, 0.0, 0.0, n, m, 0)

    a_idx = _encode(ref)
    b_idx = _encode(qry)
    trace, width, state, score = _gotoh_traceback(
        a_idx, b_idx, float(open_gap), float(extend_gap))
    r2q, q2r, matches = _traceback(trace, width, state, a_idx, b_idx)

    n_aligned = len(r2q)
    identity = (float(matches) / float(n_aligned)) if n_aligned else 0.0
    return AlignResult(r2q, q2r, identity, float(score), n, m, n_aligned)


def project_positions(ref_to_qry: Dict[int, int], positions: Iterable[int],
                      tol: int = 0) -> List[int]:
    """参考切点位置（1-based）-> query 位置（1-based）。

    规则
    ----
    * 位置有精确映射：直接返回对应 query 位置。
    * ``tol > 0`` 且精确位置无映射：在 ``p-tol .. p+tol`` 内按距离由近到远
      找最近的有映射参考位置（同一距离优先较小的 ``p-d``）；仍找不到则省略。
    * 非整数项被跳过；``tol < 0`` 按 0 处理；不排序、不去重。
    """
    if not ref_to_qry:
        return []
    try:
        tol = int(tol)
    except (TypeError, ValueError):
        tol = 0
    if tol < 0:
        tol = 0

    out: List[int] = []
    for raw in positions:
        try:
            p = int(raw)
        except (TypeError, ValueError):
            continue
        q = ref_to_qry.get(p)
        if q is None and tol > 0:
            for d in range(1, tol + 1):
                q = ref_to_qry.get(p - d)
                if q is not None:
                    break
                q = ref_to_qry.get(p + d)
                if q is not None:
                    break
        if q is not None:
            out.append(int(q))
    return out


# ---------------------------------------------------------------- 自测
def _random_protein(n: int, seed: int = 0, alphabet: str = None) -> str:
    alphabet = alphabet or _BLOSUM_ORDER
    rng = random.Random(seed)
    return "".join(rng.choice(alphabet) for _ in range(n))


def _load_potyviridae(paths, limit=800):
    """从 mature_all.json 取前两条 Potyviridae 蛋白并截断；失败返回 []。"""
    import json
    import os

    for path in paths:
        if not path or not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                rows = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(rows, list):
            continue
        picked = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            fam = (r.get("family") or "").lower()
            org = (r.get("organism") or "").lower()
            if "potyviridae" not in fam and "potyvirus" not in org:
                continue
            seq = (r.get("protein") or "").strip()
            if len(seq) < limit:
                continue
            picked.append((r.get("acc") or "?", r.get("organism") or "?",
                           seq[:limit]))
            if len(picked) >= 2:
                break
        if len(picked) >= 2:
            return picked
    return []


def _self_test() -> None:
    import os

    print("=" * 72)
    print("global_align.py 自测")
    print("=" * 72)

    # BLOSUM62 对称性
    for _i in range(20):
        for _j in range(20):
            assert _BLOSUM20[_i][_j] == _BLOSUM20[_j][_i], (_i, _j)
    print("[0] BLOSUM62 20x20 对称性: OK")

    # ---- 1) 完全相同
    base = _random_protein(300, seed=42)
    res = align_proteins(base, base)
    assert res.identity == 1.0, res.identity
    assert res.ref_to_qry == {i: i for i in range(1, 301)}
    assert res.qry_to_ref == {i: i for i in range(1, 301)}
    assert res.n_aligned_ref == 300
    print("[1] 完全相同的 300 aa: identity=%.4f, score=%.1f, 恒等映射 OK"
          % (res.identity, res.score))

    # ---- 2) query 中间插入 3 aa（用 ref 中不存在的 G，保证 gap 位置唯一）
    no_g = "ACDEFHIKLMNPQRSTVWY"
    ref2 = _random_protein(400, seed=7, alphabet=no_g)
    cut = 150
    qry2 = ref2[:cut] + "GGG" + ref2[cut:]
    res2 = align_proteins(ref2, qry2)
    assert res2.identity == 1.0, res2.identity
    assert res2.n_aligned_ref == len(ref2)
    bad = [p for p in range(1, len(ref2) + 1)
           if res2.ref_to_qry.get(p) != (p if p <= cut else p + 3)]
    assert not bad, ("插入映射错误", bad[:10])
    assert res2.ref_to_qry[cut] == cut
    assert res2.ref_to_qry[cut + 1] == cut + 4
    print("[2] 插入 GGG@150: identity=%.4f, 前 150 位恒等, 其后全部 +3 OK "
          "(ref150->%d, ref151->%d)"
          % (res2.identity, res2.ref_to_qry[cut], res2.ref_to_qry[cut + 1]))

    # ---- 3) 截断：query = ref[100:]
    ref3 = _random_protein(350, seed=11)
    qry3 = ref3[100:]
    res3 = align_proteins(ref3, qry3)
    assert res3.qry_to_ref.get(1) == 101, res3.qry_to_ref.get(1)
    assert res3.ref_to_qry.get(101) == 1, res3.ref_to_qry.get(101)
    bad = [i for i in range(1, len(qry3) + 1)
           if res3.qry_to_ref.get(i) != i + 100]
    assert not bad, ("截断映射错误", bad[:10])
    assert res3.identity == 1.0, res3.identity
    print("[3] 截断 query=ref[100:]: identity=%.4f, qry1->ref%d, "
          "ref101->qry%d, 全长偏移 +100 OK"
          % (res3.identity, res3.qry_to_ref[1], res3.ref_to_qry[101]))

    # ---- 4) 边界：空序列 / 非法字符 / 10 倍长度差
    e1 = align_proteins("", "")
    assert (e1.ref_len, e1.qry_len, e1.identity, e1.ref_to_qry) == (0, 0, 0.0, {})
    e2 = align_proteins("ACDE", "")
    assert e2.score == -11.0 - 3 * 1.0, e2.score
    e3 = align_proteins("", "ACDE")
    assert e3.score == -11.0 - 3 * 1.0, e3.score
    dirty = "ac de*1BZ-"
    clean = _sanitize(dirty)
    assert clean == "ACDEXXXXX", clean      # 空白丢弃，其余非法 -> X
    r_fast = align_proteins("A" * 30, "A" * 300)
    assert (r_fast.identity, r_fast.ref_to_qry, r_fast.score) == (0.0, {}, 0.0)
    assert len(r_fast.ref_to_qry) == 0
    print("[4] 空序列/纯 gap 得分/非法字符->X/10 倍长度差快速返回: OK "
          "(sanitize(%r)=%r)" % (dirty, clean))

    # tol 投影
    mapping = {1: 10, 2: 11, 5: 20}
    assert project_positions(mapping, [1, 2, 5]) == [10, 11, 20]
    assert project_positions(mapping, [3], tol=1) == [11]      # 2 最近
    assert project_positions(mapping, [4], tol=1) == [20]      # 5 最近
    assert project_positions(mapping, [7], tol=1) == []
    print("[5] project_positions 精确/tol 近邻/无映射省略: OK")

    # ---- 6) 真实多聚蛋白（/d/tmp/mature_all.json 两条 Potyviridae，截 800 aa）
    candidates = [
        os.environ.get("PVDB_MATURE_JSON"),
        r"D:\tmp\mature_all.json",
        "D:/tmp/mature_all.json",
        "/d/tmp/mature_all.json",
    ]
    seen = set()
    paths = []
    for p in candidates:
        if p and p not in seen:
            seen.add(p)
            paths.append(p)
    real = _load_potyviridae(paths, limit=800)
    if len(real) >= 2:
        (acc1, org1, s1), (acc2, org2, s2) = real[0], real[1]
        t0 = time.perf_counter()
        rr = align_proteins(s1, s2)
        dt = time.perf_counter() - t0
        print("[6] 真实 Potyviridae: %s (%s) vs %s (%s), 各 %d aa"
              % (acc1, org1[:28], acc2, org2[:28], 800))
        print("    identity=%.4f  score=%.1f  n_aligned_ref=%d  time=%.3fs"
              % (rr.identity, rr.score, rr.n_aligned_ref, dt))
        spots = [1, 400, 800]
        print("    抽查 ref->qry: " + ", ".join(
            "%d->%s" % (p, rr.ref_to_qry.get(p, "gap/None")) for p in spots))
        print("    抽查 qry->ref: " + ", ".join(
            "%d->%s" % (p, rr.qry_to_ref.get(p, "gap/None")) for p in spots))
        assert rr.n_aligned_ref > 0
        assert 0.0 <= rr.identity <= 1.0
    else:
        print("[6] 真实多聚蛋白: 跳过（未找到 /d/tmp/mature_all.json 或数据不足）")

    print("=" * 72)
    print("自测全部通过")
    print("=" * 72)


def _peak_rss_bytes():
    """当前进程峰值 RSS（字节）；不可用时返回 None。

    Windows 走 psapi.GetProcessMemoryInfo（PeakWorkingSetSize），
    其它平台走 resource.getrusage。纯标准库、无侵入式追踪开销。
    """
    try:
        import os
        import sys
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class _PMC(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            pmc = _PMC()
            pmc.cb = ctypes.sizeof(_PMC)
            if psapi.GetProcessMemoryInfo(
                    kernel32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return int(pmc.PeakWorkingSetSize)
            return None
        import resource
        usage = resource.getrusage(resource.RUSAGE_SELF)
        factor = 1 if sys.platform == "darwin" else 1024   # macOS: bytes, Linux: KiB
        return int(usage.ru_maxrss) * factor
    except Exception:
        return None


def _bench_3000() -> None:
    """3000 x 3000 实测（20% 替换，长度不变）。"""
    print("=" * 72)
    print("3000 aa 基准")
    print("=" * 72)
    rng = random.Random(20261102)
    alphabet = _BLOSUM_ORDER
    ref = "".join(rng.choice(alphabet) for _ in range(3000))
    q = list(ref)
    for i in range(0, 3000, 5):
        q[i] = rng.choice(alphabet.replace(q[i], "") or alphabet)
    qry = "".join(q)

    rss0 = _peak_rss_bytes()
    t0 = time.perf_counter()
    res = align_proteins(ref, qry)
    dt = time.perf_counter() - t0
    rss1 = _peak_rss_bytes()

    print("time=%.3fs  identity=%.4f  score=%.1f  n_aligned_ref=%d"
          % (dt, res.identity, res.score, res.n_aligned_ref))
    print("回溯表理论大小: (3001*3001) bytes = %.2f MiB"
          % ((3001 * 3001) / (1024.0 * 1024.0)))
    if rss0 is not None and rss1 is not None:
        print("进程峰值 RSS: baseline=%.2f MiB, peak=%.2f MiB, delta=%.2f MiB"
              % (rss0 / 1048576.0, rss1 / 1048576.0,
                 (rss1 - rss0) / 1048576.0))
    else:
        print("进程峰值 RSS: 不可用")
    print("=" * 72)


if __name__ == "__main__":
    import sys

    _self_test()
    if "--bench" in sys.argv:
        _bench_3000()
