# -*- coding: utf-8 -*-
"""LAMP 引物组设计内核（平台 lamp_design.py 的批量修正版）。

来源与边界
----------
几何/约束沿用 D:\\桌面\\植物病毒分析平台\\Virus_Platform_Core\\lamp_design.py
（净室实现；Notomi 2000 以来的公共约束），本文件只做三件事：

1. **修正引物方向**（平台 1.0.0 的真实缺陷）：
   - B3 必须是正链 B3 区的反向互补（平台输出成了正链）；
   - LF 必须是与正链 F2-F1 环区反向互补（平台输出成了正链）；
   - B2/F1 在平台里是“区域序列”，作为可订购引物时应分别取
     反向互补（B2c/F1c）；本文件统一输出**可订购的引物序列**。
   - FIP/BIP 的平台拼接本身正确，这里保持一致：
     FIP = F1c + TTTT + F2；BIP = B1 + TTTT + B2c。
2. **把 Tm 口径显式化**：`tm_profile='lamp'` 用 LAMP 反应盐条件
   （50 mM K+ / 8 mM Mg2+ / 0.8 mM dNTP / 200 nM primer）与
   60/62/64°C 目标；`tm_profile='platform'` 保留平台的 50/1.5/0.8/50
   口径与 52/56/58 目标，便于与平台结果对照。
3. **批量友好**：只在保守窗口内枚举（默认 3 个 400bp 窗），
   返回可订购引物 + 位置/Tm/GC/二聚体，供 step2b 批量落表。

证据边界：计算设计只做候选优先级排序，不构成扩增效率/基质性能证据；
订购前须按 L1-L5 自验（65°C Bst 体系、内外引物浓度比、环引物增益）。
"""
import bisect
import math
import os
import re

try:
    import primer3 as _p3
except ImportError:                     # pragma: no cover
    _p3 = None

ENGINE_VERSION = '1.1.0'

# ---------------------------------------------------------------
# 参数
# ---------------------------------------------------------------
# 每段长度：外 F3/B3、内 F2/B2、中 F1/B1、环 LF/LB
SEG_LEN = {
    'F3': (18, 22, 20), 'B3': (18, 22, 20),
    'F2': (18, 22, 20), 'B2': (18, 22, 20),
    'F1': (20, 24, 22), 'B1': (20, 24, 22),
    'LF': (18, 22, 20), 'LB': (18, 22, 20),
}

# 间距（正链，gap = 相邻区碱基数）
GAP_F3F2 = (0, 20)       # F3 3' 端到 F2 5' 端
GAP_F2F1 = (10, 60)      # F2 3' 端到 F1 5' 端
GAP_CORE = (20, 120)     # F1 3' 端到 B1 5' 端（短基因组/卫星可到 20）
GAP_B1B2 = (10, 60)      # B1 3' 端到 B2 5' 端
GAP_B2B3 = (0, 20)       # B2 3' 端到 B3 5' 端
PRODUCT = (120, 220, 160)  # F2 5' 到 B2 3'（含两端引物）min/max/opt
LINKER = 'TTTT'

GC_LO, GC_HI = 40.0, 65.0
CONS_MIN = 0.85
TOPK_SEG = 4
TOPK_SKEL = 60

# Tm 口径：seg -> (min, max, opt)
TM_PROFILES = {
    'lamp': {
        'salt': dict(mv_conc=50.0, dv_conc=8.0, dntp_conc=0.8,
                     dna_conc=200.0),
        'seg': {
            'F3': (58.0, 64.0, 60.0), 'B3': (58.0, 64.0, 60.0),
            'F2': (60.0, 66.0, 62.0), 'B2': (60.0, 66.0, 62.0),
            'F1': (62.0, 68.0, 64.0), 'B1': (62.0, 68.0, 64.0),
            'LF': (60.0, 66.0, 62.0), 'LB': (60.0, 66.0, 62.0),
        },
    },
    'platform': {
        'salt': dict(mv_conc=50.0, dv_conc=1.5, dntp_conc=0.8,
                     dna_conc=50.0),
        'seg': {
            'F3': (53.0, 62.5, 52.0), 'B3': (53.0, 62.5, 52.0),
            'F2': (56.0, 66.0, 56.0), 'B2': (56.0, 66.0, 56.0),
            'F1': (59.0, 68.0, 58.0), 'B1': (59.0, 68.0, 58.0),
            'LF': (56.0, 66.0, 56.0), 'LB': (56.0, 66.0, 56.0),
        },
    },
}

_PURE_ACGT = set('ACGT')
_COMP = str.maketrans('ACGTRYKMSWBDHVN', 'TGCAYRMKSWVHDBN')


def revcomp(seq):
    return str(seq or '').upper().translate(_COMP)[::-1]


def gc_frac(seq):
    s = str(seq or '').upper()
    return (s.count('G') + s.count('C')) / float(len(s)) if s else 0.0


def max_homo_run(seq):
    best = run = 1
    s = str(seq or '').upper()
    for i in range(1, len(s)):
        if s[i] == s[i - 1]:
            run += 1
            best = max(best, run)
        else:
            run = 1
    return best if s else 0


def three_prime_gc(seq, max_gc=3):
    """3' 端最后 5nt 的 GC 数：默认允许 1-3 个（高GC靶标可放到 5）。"""
    tail = str(seq or '')[-5:].upper()
    n = tail.count('G') + tail.count('C')
    return not (1 <= n <= max_gc)


def complementarity_pct(a, b):
    """两序列最大互补匹配占比（0-100，滑窗错位）。"""
    a = str(a or '').upper()
    b = str(b or '').upper()
    if not a or not b:
        return 0.0
    rb = revcomp(b)
    best = 0
    for shift in range(-len(a) + 1, len(rb)):
        matches = 0
        for i, ca in enumerate(a):
            j = i - shift
            if 0 <= j < len(rb) and ca == rb[j]:
                matches += 1
        best = max(best, matches)
    return 100.0 * best / max(len(a), len(b))


def _tm(seq, profile):
    salt = TM_PROFILES[profile]['salt']
    if _p3 is not None:
        try:
            return float(_p3.bindings.calc_tm(seq, **salt))
        except Exception:
            pass
    s = str(seq or '').upper()
    return 2.0 * (s.count('A') + s.count('T')) + 4.0 * (s.count('G')
                                                       + s.count('C'))


def _hairpin_dg(seq):
    if _p3 is None:
        return 0.0
    try:
        return float(_p3.bindings.calc_hairpin(seq).dg) / 1000.0
    except Exception:
        return 0.0


# ---------------------------------------------------------------
# 候选枚举
# ---------------------------------------------------------------
def _seg_candidates(seq, key, cons=None, cons_min=CONS_MIN,
                    gc_lo=GC_LO, gc_hi=GC_HI, profile='lamp',
                    tm_offset=0.0, three_prime_max=3, homo_max=4):
    """单段候选：位置×长度 -> Tm/GC/纯度/保守过滤，按 |Tm-opt| 升序。

    tm_offset 只放宽对应侧（负值降下限/正值抬上限），opt 不变——
    高GC靶标 +6、高AT靶标 -4 时不会改变已通过候选的排序目标。
    """
    lo, hi, opt = SEG_LEN[key]
    tm_lo, tm_hi, _ = TM_PROFILES[profile]['seg'][key]
    if tm_offset < 0:
        tm_lo += tm_offset
    elif tm_offset > 0:
        tm_hi += tm_offset
    out = []
    L = len(seq)
    for ln in range(lo, hi + 1):
        for st in range(0, L - ln + 1):
            s = seq[st:st + ln]
            if set(s) - _PURE_ACGT:
                continue
            gc = gc_frac(s) * 100.0
            if not (gc_lo <= gc <= gc_hi):
                continue
            if max_homo_run(s) > homo_max or three_prime_gc(
                    s, three_prime_max):
                continue
            tm = _tm(s, profile)
            if not (tm_lo <= tm <= tm_hi):
                continue
            if cons is not None:
                w = cons[st:st + ln]
                if w and min(w) < cons_min:
                    continue
            out.append({'start': st, 'len': ln, 'end': st + ln,
                        'seq': s, 'tm': round(tm, 2), 'gc': round(gc, 1),
                        'dev': abs(tm - opt)})
    out.sort(key=lambda d: d['dev'])
    return out


def _cap(cands, per_bucket=12, bucket=100):
    """位置分桶保留（保住位置多样性，防全局 Tm 截断把某段候选打空）。"""
    buckets = {}
    for c in cands:
        buckets.setdefault(c['start'] // bucket, []).append(c)
    out = []
    for lst in buckets.values():
        out.extend(sorted(lst, key=lambda c: c['dev'])[:per_bucket])
    out.sort(key=lambda c: c['dev'])
    return out


def _pick(cands, lo, hi, k=TOPK_SEG):
    """坐标窗内按 |Tm-opt| 取前 k（cands 已按 start 排序的二元组）。"""
    arr, starts = cands
    i0 = bisect.bisect_left(starts, lo)
    i1 = bisect.bisect_right(starts, hi)
    return sorted(arr[i0:i1], key=lambda c: c['dev'])[:k]


def _pick_end(cands, lo, hi, k=TOPK_SEG):
    arr, ends = cands
    i0 = bisect.bisect_left(ends, lo)
    i1 = bisect.bisect_right(ends, hi)
    return sorted(arr[i0:i1], key=lambda c: c['dev'])[:k]


def _has(sorted_vals, lo, hi):
    if not sorted_vals:
        return False
    i = bisect.bisect_left(sorted_vals, lo)
    return i < len(sorted_vals) and sorted_vals[i] <= hi


# ---------------------------------------------------------------
# 组装与评分
# ---------------------------------------------------------------
def _seg(d, seq, primer_seq=None, offset=0):
    """段输出：seq=可订购引物；region_seq=正链靶区；pos=1 基。"""
    return {
        'seq': primer_seq if primer_seq is not None else d['seq'],
        'region_seq': seq[d['start']:d['end']],
        'start': d['start'] + offset + 1,
        'end': d['end'] + offset,
        'len': d['len'], 'tm': d['tm'], 'gc': d['gc'],
    }


def _score_set(primer_seqs, product_bp, tm_devs):
    """组合评分（0-100）：Tm 偏差 / 产物偏差 / 二聚体 / 发夹。"""
    score = 100.0
    for dev in tm_devs:
        score -= min(6.0, 0.8 * dev)
    score -= min(8.0, 0.12 * abs(product_bp - PRODUCT[2]))
    keys = list(primer_seqs)
    worst_cross = worst_self = 0.0
    for i in range(len(keys)):
        worst_self = max(worst_self,
                         complementarity_pct(primer_seqs[keys[i]],
                                             primer_seqs[keys[i]]))
        for j in range(i + 1, len(keys)):
            worst_cross = max(
                worst_cross,
                complementarity_pct(primer_seqs[keys[i]],
                                    primer_seqs[keys[j]]))
    if worst_cross >= 70:
        score -= 30.0
    elif worst_cross >= 60:
        score -= 12.0
    if worst_self >= 70:
        score -= 20.0
    elif worst_self >= 60:
        score -= 8.0
    # 发夹：ΔG < -5 kcal/mol 每个扣 3 分
    for s in primer_seqs.values():
        if _hairpin_dg(s) < -5.0:
            score -= 3.0
    return round(max(0.0, score), 1), worst_cross, worst_self


def design_lamp_sets(seq, cons=None, params=None, offset=0):
    """单窗口 LAMP 引物组设计。返回按 score 降序的组列表。

    seq/cons 为窗口序列/保守分；offset 为窗口在共识序列中的 0 基起点
    （输出坐标加回）。所有引物序列均为可订购方向（5'→3'）。
    """
    params = params or {}
    profile = str(params.get('tm_profile') or 'lamp').lower()
    if profile not in TM_PROFILES:
        profile = 'lamp'
    use_loop = str(params.get('use_loop', '1')).lower() not in (
        '0', 'false', 'no', 'off')
    p_min = int(params.get('product_min') or PRODUCT[0])
    p_max = int(params.get('product_max') or PRODUCT[1])
    gc_lo = float(params.get('gc_min') or GC_LO)
    gc_hi = float(params.get('gc_max') or GC_HI)
    cons_min = float(params.get('cons_min') or CONS_MIN)
    top_n = max(1, int(params.get('top_n') or 5))
    tm_off = max(-8.0, min(8.0, float(params.get('tm_offset') or 0.0)))
    tp_max = max(3, min(5, int(params.get('three_prime_max_gc') or 3)))
    homo_max = max(4, min(8, int(params.get('max_homo') or 4)))

    if len(seq) < p_min + 20:
        return []
    # 短序列（类病毒/卫星）位置少，分桶保留数要放大，否则 B1 等段在
    # b2 邻域内会被 cap 打空（369bp 类病毒 0 组的根因）。
    cap_per = 40 if len(seq) < 1000 else 12
    cands = {k: _cap(_seg_candidates(seq, k, cons, cons_min,
                                     gc_lo, gc_hi, profile, tm_off,
                                     tp_max, homo_max), per_bucket=cap_per)
             for k in ('F3', 'F2', 'F1', 'B1', 'B2', 'B3')}
    loop_cands = _cap(_seg_candidates(seq, 'LF', cons, cons_min,
                                      gc_lo, gc_hi, profile, tm_off,
                                      tp_max, homo_max),
                      per_bucket=cap_per) if use_loop else []
    if not all(cands.values()):
        return []

    idx = {}
    for k, v in cands.items():
        v = sorted(v, key=lambda c: c['start'])
        idx[k] = (v, [c['start'] for c in v])
    f3_by_end = sorted(cands['F3'], key=lambda c: c['end'])
    idx_f3_end = (f3_by_end, [c['end'] for c in f3_by_end])
    lp = sorted(loop_cands, key=lambda c: c['start'])
    idx_loop = (lp, [c['start'] for c in lp])

    f1_lo, f1_hi = GAP_F2F1
    b3_lo, b3_hi = GAP_B2B3
    b1_lo, b1_hi = GAP_B1B2
    core_lo, core_hi = GAP_CORE
    f3_lo, f3_hi = GAP_F3F2

    b2_arr, b2_starts = idx['B2']
    # 存在性预筛用 bisect，列表必须按坐标排序（cands 当前按 dev 排序）
    f1_starts = sorted(c['start'] for c in cands['F1'])
    b3_starts = sorted(c['start'] for c in cands['B3'])
    f3_ends = sorted(c['end'] for c in cands['F3'])

    skeletons = []
    for f2 in cands['F2']:
        if not _has(f1_starts, f2['end'] + f1_lo, f2['end'] + f1_hi):
            continue
        # b2.start 窗放宽一个引物长度：product 用 b2.end 计
        i0 = bisect.bisect_left(b2_starts, f2['start'] + p_min - 24)
        i1 = bisect.bisect_right(b2_starts, f2['start'] + p_max)
        for b2 in b2_arr[i0:i1]:
            prod = b2['end'] - f2['start']
            if not (p_min <= prod <= p_max):
                continue
            if not _has(f3_ends, f2['start'] - f3_hi,
                        f2['start'] - f3_lo):
                continue
            if not _has(b3_starts, b2['end'] + b3_lo,
                        b2['end'] + b3_hi):
                continue
            f1s = _pick(idx['F1'], f2['end'] + f1_lo,
                        f2['end'] + f1_hi)
            if not f1s:
                continue
            b1_pool = [c for c in cands['B1']
                       if b2['start'] - b1_hi <= c['end']
                       <= b2['start'] - b1_lo]
            if not b1_pool:
                continue
            if not any(core_lo <= c['start'] - f1['end'] <= core_hi
                       for f1 in f1s for c in b1_pool):
                continue
            skeletons.append((f2, b2, prod))
    skeletons.sort(key=lambda t: abs(t[2] - PRODUCT[2]))
    skeletons = skeletons[:TOPK_SKEL]

    sets = []
    seen = set()
    for f2, b2, prod in skeletons:
        f3s = _pick_end(idx_f3_end, f2['start'] - f3_hi,
                        f2['start'] - f3_lo)
        f1s = _pick(idx['F1'], f2['end'] + f1_lo, f2['end'] + f1_hi)
        b1_pool = [c for c in cands['B1']
                   if b2['start'] - b1_hi <= c['end']
                   <= b2['start'] - b1_lo]
        b3s = _pick(idx['B3'], b2['end'] + b3_lo, b2['end'] + b3_hi)
        if not (f3s and f1s and b1_pool and b3s):
            continue
        for f3 in f3s:
            for f1 in f1s:
                b1s = [c for c in b1_pool
                       if core_lo <= c['start'] - f1['end'] <= core_hi]
                for b1 in b1s[:TOPK_SEG]:
                    for b3 in b3s:
                        key = (f3['start'], f2['start'], f1['start'],
                               b1['start'], b2['start'], b3['start'])
                        if key in seen:
                            continue
                        seen.add(key)
                        # 间距复核
                        if not (f3_lo <= f2['start'] - f3['end'] <= f3_hi):
                            continue
                        if not (f1_lo <= f1['start'] - f2['end'] <= f1_hi):
                            continue
                        if not (core_lo <= b1['start'] - f1['end']
                                <= core_hi):
                            continue
                        if not (b1_lo <= b2['start'] - b1['end'] <= b1_hi):
                            continue
                        if not (b3_lo <= b3['start'] - b2['end'] <= b3_hi):
                            continue
                        # 可订购引物（5'→3'）
                        p = {
                            'f3': f3['seq'],
                            'b3': revcomp(b3['seq']),
                            'f2': f2['seq'],
                            'f1': revcomp(f1['seq']),
                            'b1': b1['seq'],
                            'b2': revcomp(b2['seq']),
                        }
                        fip = p['f1'] + LINKER + p['f2']
                        bip = p['b1'] + LINKER + p['b2']
                        lf = lb = None
                        lf_d = lb_d = None
                        if use_loop:
                            lf_d = _pick(idx_loop, f2['end'], f1['start'], 1)
                            lb_d = _pick(idx_loop, b1['end'], b2['start'], 1)
                            if lf_d:
                                # LF 与正链 F2-F1 环区反向互补
                                lf = revcomp(lf_d[0]['seq'])
                            if lb_d:
                                # LB 与正链 B1-B2 环区同向
                                lb = lb_d[0]['seq']
                        primer_seqs = dict(p)
                        primer_seqs['fip'] = fip
                        primer_seqs['bip'] = bip
                        if lf:
                            primer_seqs['lf'] = lf
                        if lb:
                            primer_seqs['lb'] = lb
                        devs = [abs(f3['tm'] - TM_PROFILES[profile]['seg']
                                    ['F3'][2]),
                                abs(b3['tm'] - TM_PROFILES[profile]['seg']
                                    ['B3'][2]),
                                abs(f2['tm'] - TM_PROFILES[profile]['seg']
                                    ['F2'][2]),
                                abs(b2['tm'] - TM_PROFILES[profile]['seg']
                                    ['B2'][2]),
                                abs(f1['tm'] - TM_PROFILES[profile]['seg']
                                    ['F1'][2]),
                                abs(b1['tm'] - TM_PROFILES[profile]['seg']
                                    ['B1'][2])]
                        sc, wc, ws = _score_set(primer_seqs, prod, devs)
                        item = {
                            'score': sc,
                            'product_bp': prod,
                            'f2_b2_span': [f2['start'] + offset,
                                           b2['end'] + offset],
                            'f3': _seg(f3, seq, p['f3'], offset),
                            'f2': _seg(f2, seq, p['f2'], offset),
                            'f1': _seg(f1, seq, p['f1'], offset),
                            'b1': _seg(b1, seq, p['b1'], offset),
                            'b2': _seg(b2, seq, p['b2'], offset),
                            'b3': _seg(b3, seq, p['b3'], offset),
                            'fip': fip, 'bip': bip,
                            'fip_tm': round(_tm(fip, profile), 2),
                            'bip_tm': round(_tm(bip, profile), 2),
                            'qc': {'max_cross_pct': round(wc, 1),
                                   'max_self_pct': round(ws, 1)},
                            'notes': [],
                        }
                        if lf_d:
                            item['lf'] = _seg(lf_d[0], seq, lf, offset)
                        if lb_d:
                            item['lb'] = _seg(lb_d[0], seq, lb, offset)
                        if not lf:
                            item['notes'].append('LF_not_found')
                        if not lb:
                            item['notes'].append('LB_not_found')
                        sets.append(item)
        if len(sets) >= top_n * 8:
            break
    sets.sort(key=lambda d: -d['score'])
    return sets[:top_n]


# ---------------------------------------------------------------
# 共识 / 窗口
# ---------------------------------------------------------------
def consensus_and_conservation(aligned):
    """由 MSA（含 gap）生成共识与逐列保守分。

    返回 (consensus, cons)：cons[i] = 该列最常见碱基频率（0-1）。
    全 gap 列 -> 'N'，保守分 0。
    """
    if not aligned:
        return '', []
    L = max(len(s) for s in aligned)
    cons_seq = []
    cons_val = []
    for pos in range(L):
        counts = {}
        for s in aligned:
            if pos < len(s):
                b = s[pos].upper()
                if b in 'ACGT':
                    counts[b] = counts.get(b, 0) + 1
        total = sum(counts.values())
        if not total:
            cons_seq.append('N')
            cons_val.append(0.0)
            continue
        base, n = max(counts.items(), key=lambda kv: kv[1])
        cons_seq.append(base if n / total >= 0.5 else 'N')
        cons_val.append(n / total)
    return ''.join(cons_seq), cons_val


def pick_windows(cons, length, win=400, step=40, min_cons=0.9,
                 top=3):
    """从保守分挑窗口（0 基半开）。单序列 cons 全 1 时按位置均匀取。"""
    if length <= win:
        return [(0, length, 1.0 if not cons else
                 sum(cons) / max(1, len(cons)))]
    scored = []
    for st in range(0, length - win + 1, step):
        w = cons[st:st + win]
        mean = sum(w) / len(w) if w else 0.0
        scored.append((mean, st, st + win))
    scored.sort(reverse=True)
    out = []
    for mean, st, en in scored:
        if mean < min_cons and out:
            break
        if all(en <= a or st >= b for _, a, b in out):
            out.append((st, en, mean))
        if len(out) >= top:
            break
    if not out:                       # 兜底：最高分的重叠窗也收
        out = [(st, en, mean) for mean, st, en in scored[:top]]
    return sorted(out)


# ---------------------------------------------------------------
# MAFFT
# ---------------------------------------------------------------
def find_mafft(explicit=None):
    if explicit:
        return explicit if os.path.exists(explicit) else None
    import shutil
    for name in ('mafft', 'mafft.bat'):
        p = shutil.which(name)
        if p:
            return p
    # 平台内置（Windows 绿色版）
    for p in (r'D:\桌面\植物病毒分析平台\3rd\tools\mafft-win\mafft.bat',
              os.path.join(os.path.dirname(__file__), "..", "..", '..', '3rd', 'tools',
                           'mafft-win', 'mafft.bat')):
        if os.path.exists(p):
            return p
    return None


def run_mafft(seqs, mafft=None, timeout=300):
    """跑 MAFFT 并返回对齐序列；不可用/失败返回 None。"""
    mafft = find_mafft(mafft)
    if not mafft or len(seqs) < 2:
        return None
    import subprocess
    import tempfile
    fd, fa = tempfile.mkstemp(suffix='.fa', text=True)
    os.close(fd)
    try:
        with open(fa, 'w', encoding='utf-8') as f:
            for i, s in enumerate(seqs):
                f.write('>s%d\n%s\n' % (i, s))
        cmd = [mafft, '--quiet', '--auto', '--maxiterate', '0',
               '--retree', '2', fa]
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout)
        if r.returncode != 0 or not r.stdout.strip():
            return None
        out = []
        cur = []
        for line in r.stdout.splitlines():
            if line.startswith('>'):
                if cur:
                    out.append(''.join(cur).upper())
                    cur = []
            else:
                cur.append(line.strip())
        if cur:
            out.append(''.join(cur).upper())
        return out if len(out) == len(seqs) else None
    except Exception:
        return None
    finally:
        try:
            os.remove(fa)
        except OSError:
            pass


def prepare_species(seqs, mafft=None):
    """对齐 + 共识（只做一次；供多套参数回退复用）。"""
    seqs = [''.join(s.split()).upper() for s in seqs if s]
    seqs = [s for s in seqs if len(s) >= 120]
    if not seqs:
        return None
    aligned = run_mafft(seqs, mafft) if len(seqs) >= 2 else None
    if aligned:
        consensus, cons = consensus_and_conservation(aligned)
        method = 'mafft'
    else:
        # 无对齐：取最长序列，保守分全 1（单序列设计）
        consensus = max(seqs, key=len)
        cons = [1.0] * len(consensus)
        method = 'single' if len(seqs) == 1 else 'single_no_msa'
    return {'seqs': seqs, 'consensus': consensus, 'cons': cons,
            'method': method, 'n_isolates': len(seqs)}


def design_prepared(prepared, params=None):
    """在已准备的共识上跑窗口设计（可换参数反复跑）。"""
    params = params or {}
    top_n = max(1, int(params.get('top_n') or 5))
    consensus = prepared['consensus']
    cons = prepared['cons']
    windows = pick_windows(cons, len(consensus),
                           win=int(params.get('window') or 400),
                           min_cons=float(params.get('window_cons') or 0.9),
                           top=int(params.get('windows') or 3))
    all_sets = []
    for w0, w1, _mean in windows:
        sub = consensus[w0:w1]
        sub_cons = cons[w0:w1] if cons else None
        all_sets.extend(design_lamp_sets(sub, sub_cons, params, offset=w0))
    all_sets.sort(key=lambda d: -d['score'])
    # 去重：同一起点组合只留一条
    seen = set()
    uniq = []
    for s in all_sets:
        key = tuple(s[k]['start'] for k in
                    ('f3', 'f2', 'f1', 'b1', 'b2', 'b3'))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(s)
    return uniq[:top_n]


def design_species(seqs, params=None, mafft=None, prepared=None):
    """一个物种/片段的完整设计：对齐 → 共识 → 窗口设计 → 合并排序。

    返回 (sets, meta)。sets 内坐标相对共识序列（1 基）。
    `prepared` 可传入 ``prepare_species()`` 的结果以复用对齐。
    """
    if prepared is None:
        prepared = prepare_species(seqs, mafft)
        if prepared is None:
            return [], {'n_isolates': 0, 'consensus_len': 0,
                        'method': 'none'}
    sets = design_prepared(prepared, params)
    return sets, {'n_isolates': prepared['n_isolates'],
                  'consensus_len': len(prepared['consensus']),
                  'method': prepared['method']}
