# -*- coding: utf-8 -*-
"""test_segment_orfs.py -- segment_orfs 的回归测试

全部用真实 DIAMOND 输出做夹具（不是构造数据）：
  - NC_009759.1 长 ORF 的起点纠正（金标准 CDS 7099-8013）
  - YP_013035404.1 融合蛋白的成分分解（P1 + RdRp）

用法: python -I tests/test_segment_orfs.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
sys.path.insert(0, MOD)

import segment_orfs as S  # noqa: E402


def _h(qs, qe, pid, bs, sseqid="", stitle=""):
    return dict(qstart=qs, qend=qe, pident=pid, bitscore=bs,
                sseqid=sseqid, stitle=stitle, evalue=1e-50)


# ---------------------------------------------------------------- 夹具
# NC_009759.1: ORF 6565-8010 (482 aa, 正链)。金标准 coat protein 7099-8013。
# 真实 DIAMOND 输出（E 值换 bitscore：bs = -log10(E)*10）
NC009759_ORF = dict(start=6565, end=8010, strand="+", aa_len=482)
NC009759_HSPS = [
    _h(179, 482, 100.0, 2086, "YP_001429589.1", "coat protein [Potato virus P]"),
    _h(229, 482, 85.8, 1532, "XAO53291.1", ""),
    _h(102, 481, 62.2, 1425, "YP_004901683.1", "coat protein [Mirabilis jalapa mottle virus]"),
    _h(116, 482, 60.6, 1420, "WDS52203.1", ""),
    _h(102, 481, 59.4, 1418, "YP_003075960.1", "5' extended coat protein"),
    _h(215, 481, 75.5, 1404, "YP_013034174.1", "coat protein [Blueberry virus S]"),
    _h(221, 481, 78.6, 1400, "UZP17027.1", ""),
    _h(227, 482, 80.5, 1391, "WZB50030.1", ""),
]

# YP_013035404.1: 1199 aa 融合蛋白。GenBank 名叫 "RNA-dependent RNA polymerase"，
# 但 N 端 577 aa 是同基因组的 P1 protein。
YP013035404_HSPS = [
    _h(1, 1199, 100.0, 2425, "YP_013035404.1", "RNA-dependent RNA polymerase"),
    _h(1, 577, 100.0, 1166, "YP_013035405.1", "P1 protein [Cnidium polerovirus 1]"),
    _h(63, 1195, 49.6, 965, "XDE91201.1", ""),
    _h(142, 1195, 51.3, 950, "YP_013031241.1", "P1-P2 fusion protein"),
    _h(79, 1197, 49.3, 946, "YP_077186.1", "RNA-dependent RNA polymerase"),
    _h(693, 1190, 66.5, 653, "YP_013032255.1", "P2 [Tobacco polerovirus 2]"),
    _h(686, 1196, 64.3, 660, "BDG82425.1", ""),
]


# ---------------------------------------------------------------- 测试
def test_start_correction():
    """长 ORF 的真实起点在 q179；534 nt = 178 aa 偏移 -> 6565+534 = 7099。"""
    res = S.segment_orf(NC009759_ORF, NC009759_HSPS)
    assert len(res["segments"]) == 1, res["segments"]
    s = res["segments"][0]
    assert s["qstart"] == 179, s["qstart"]
    assert s["qend"] == 482, s["qend"]
    assert res["multi"] is False
    # 起点纠正：178 aa 后移，超过 START_MIN_SHIFT_AA(10)
    assert res["corrected_start"] == 7099, res["corrected_start"]
    assert res["corrected_end"] == 8010, res["corrected_end"]
    # 核苷酸区间 = 304 aa * 3 = 912 nt
    assert s["nt_start"] == 7099 and s["nt_end"] == 8010
    assert s["nt_end"] - s["nt_start"] + 1 == 304 * 3
    print("  ok 起点纠正 6565 -> 7099 (金标准 7099-8013)")


def test_fusion_decomposition():
    """1199 aa 融合蛋白拆成 P1(1-577) + 下游段(686-1196)。

    自命中（YP_013035404.1 自己，bs=2425）用 self_id 剔除——我们自己的
    29k CDS 全在 refprot 里，自命中会压住所有成分段。
    """
    res = S.segment_orf(dict(start=100, end=100 + 1199 * 3 - 1, strand="+",
                             aa_len=1199), YP013035404_HSPS,
                        self_id="YP_013035404.1")
    segs = res["segments"]
    assert res["multi"] is True, segs
    assert len(segs) == 2, [(s["qstart"], s["qend"]) for s in segs]
    assert segs[0]["qstart"] == 1 and segs[0]["qend"] == 577
    assert "P1" in segs[0]["product"], segs[0]["product"]
    assert segs[1]["qstart"] == 686 and segs[1]["qend"] == 1196
    assert segs[0]["qend"] < segs[1]["qstart"]
    print("  ok 融合蛋白 1-577 P1 + 686-1196")


def test_negative_strand_mapping():
    """负链坐标映射：aa i -> [end-i*3+1, end-(i-1)*3]。"""
    assert S.to_nucleotide(1, 167, 1000, 1500, "-") == (1000, 1500)
    # aa 10..100 = 91 aa = 273 nt
    ns, ne = S.to_nucleotide(10, 100, 1000, 1500, "-")
    assert ne - ns + 1 == 91 * 3, (ns, ne)
    assert ns == 1500 - 100 * 3 + 1 == 1201
    assert ne == 1500 - 9 * 3 == 1473
    # 正链
    assert S.to_nucleotide(1, 100, 500, 799, "+") == (500, 799)
    assert S.to_nucleotide(10, 100, 500, 799, "+") == (527, 799)
    print("  ok 负链/正链坐标映射")


def test_negative_strand_segmentation():
    """负链多段：段间不重叠、坐标单调。"""
    hsps = [_h(1, 100, 90.0, 500, "a", "A protein"),
            _h(101, 200, 85.0, 480, "b", "B protein")]
    orf = dict(start=1000, end=1000 + 200 * 3 - 1, strand="-", aa_len=200)
    res = S.segment_orf(orf, hsps)
    assert res["multi"] is True
    s1, s2 = res["segments"]
    # 负链：段 1 在基因组上的坐标应比段 2 大
    assert s1["nt_start"] > s2["nt_start"], (s1, s2)
    assert s1["nt_end"] > s2["nt_end"]
    print("  ok 负链多段坐标单调")


def test_no_split_for_normal_protein():
    """普通蛋白：一条全长命中 -> 1 段，不纠正起点。"""
    hsps = [_h(1, 300, 95.0, 900, "x", "Coat protein"),
            _h(1, 120, 60.0, 300, "y", "Partial")]
    orf = dict(start=10, end=10 + 300 * 3 - 1, strand="+", aa_len=300)
    res = S.segment_orf(orf, hsps)
    assert res["multi"] is False
    assert len(res["segments"]) == 1
    assert res["segments"][0]["qstart"] == 1
    assert res["corrected_start"] is None
    print("  ok 普通蛋白不拆分")


def test_min_seg_aa_filter():
    """短于 min_seg_aa 的段被丢弃。"""
    hsps = [_h(1, 50, 90.0, 500, "a", "Big"),
            _h(51, 60, 90.0, 400, "b", "Tiny")]     # 10 aa
    orf = dict(start=1, end=60 * 3, strand="+", aa_len=60)
    res = S.segment_orf(orf, hsps)
    assert len(res["segments"]) == 1, res["segments"]
    assert res["segments"][0]["qend"] == 50
    print("  ok 短段被过滤")


def test_min_pident_filter():
    """低 identity 命中被过滤后覆盖不足 → 返回空（按普通蛋白处理）。

    N 端有真同源(90%)、C 端只有噪声(15%)的蛋白：分段层返回空，
    ORF 级注释仍用它的最佳命中，不在分段层乱拆。
    """
    hsps = [_h(1, 100, 90.0, 500, "a", "Real"),
            _h(101, 200, 15.0, 900, "b", "Noise")]   # 高 bitscore 但低 identity
    orf = dict(start=1, end=200 * 3, strand="+", aa_len=200)
    res = S.segment_orf(orf, hsps)
    assert res["segments"] == [], res["segments"]
    assert res["corrected_start"] is None
    print("  ok 低 identity 命中被过滤，证据不足返回空")


def test_containment_preference():
    """库里同时有"多聚蛋白"和"成熟肽"时，优先拆（总 bitscore 损失小）。"""
    hsps = [_h(1, 300, 95.0, 1000, "poly", "Polyprotein"),   # 全长条目
            _h(1, 150, 95.0, 520, "m1", "Protein 1"),
            _h(151, 300, 95.0, 510, "m2", "Protein 2")]
    orf = dict(start=1, end=300 * 3, strand="+", aa_len=300)
    res = S.segment_orf(orf, hsps)
    assert res["multi"] is True, [(s["qstart"], s["qend"]) for s in res["segments"]]
    assert len(res["segments"]) == 2
    assert res["segments"][0]["product"] == "Protein 1"
    assert res["segments"][1]["product"] == "Protein 2"
    print("  ok 优先拆成成熟肽 (1000 vs 520+510)")


def test_clean_product():
    assert S.clean_product("Coat protein [Grapevine virus J]") == "Coat protein"
    assert S.clean_product("Replicase polyprotein (polyprotein)") == "Replicase polyprotein"
    assert S.clean_product("") == ""
    print("  ok 产物名清洗")


def test_no_hsps():
    orf = dict(start=1, end=300, strand="+", aa_len=100)
    res = S.segment_orf(orf, [])
    assert res["segments"] == [] and res["multi"] is False
    print("  ok 无命中返回空")


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        print(t.__name__)
        try:
            t()
        except AssertionError as e:
            failed += 1
            print("  FAIL:", e)
        except Exception as e:
            failed += 1
            print("  ERROR: %s: %s" % (type(e).__name__, e))
    print()
    print("%d/%d 通过" % (len(tests) - failed, len(tests)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
