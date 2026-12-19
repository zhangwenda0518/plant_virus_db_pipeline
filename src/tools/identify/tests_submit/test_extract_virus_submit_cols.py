#!/usr/bin/env python3
"""最小回归测试：_extract_virus 追加的 4 个 NCBI 提交列。

直接 import identify_api（该模块 import 时只加载本地映射表并起一个 daemon
worker 线程，不连数据库），monkeypatch 映射表后调用 _extract_virus。

运行：
    python src/tools/identify/tests_submit/test_extract_virus_submit_cols.py
"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MOD_DIR = HERE.parent                      # src/tools/identify/
sys.path.insert(0, str(MOD_DIR))

import identify_api as m  # noqa: E402

OLD_HEADER = ["contig", "taxid", "taxon"] + m.RANKS + [
    "ncbi_name", "length", "score", "e_value", "genus_avg_len",
]
NEW_COLS = ["organism_proposed", "completeness_ratio", "submission_route", "needs_new_species"]
HOST_COLS = ["host_category", "host_confidence_level", "host_integrated_confidence",
             "host_p_max", "host_determination_level"]


def main():
    # ── 固定映射表，避免依赖服务器上的 taxid_lineage.tsv / 环境 ──
    m.TAXLIN = {
        "111": {"sciname": "Alpha virus", "species": "Alpha virus", "genus": "Alpha"},
        "222": {"sciname": "Beta virus", "species": "Beta virus", "genus": "Alpha"},
        "333": {"sciname": "Gamma virus", "species": "Gamma virus", "genus": "Alpha"},
        "444": {"sciname": "Zero virus", "species": "Zero virus", "genus": "ZeroGenus"},
    }
    m._ICTV2NCBI = {}
    m.TAXID2NCBI = {"111": "Alpha virus", "222": "Beta virus",
                    "333": "Gamma virus", "444": "Zero virus"}
    m.GENUS_LENS = {"Alpha": 10000.0, "ZeroGenus": 0.0}
    m.GENUS_LENS_LOWER = {"alpha": 10000.0, "zerogenus": 0.0}
    # 固定宿主概率表，避免依赖 host_prob/ 与真实分类名
    m._HOST_TABLES = {
        "Order": {}, "Family": {},
        "Genus": {"Alpha": {"host": "Plant", "confidence_level": "High",
                            "integrated_confidence": 0.9, "p_max": 1.0}},
        "Species": {},
    }

    tmp = Path(tempfile.mkdtemp(prefix="identify_submit_test_"))
    cls = tmp / "fake_classifications.tsv"
    fasta = tmp / "fake.fasta"
    lines = [
        "# Classification of sequences",
        "1\tcontigA\t111\t9500\t0.99\t0\tspecies\tlineage-a",   # 0.95 → genbank_direct
        "1\tcontigB\t222\t7000\t0.90\t0\tspecies\tlineage-b",   # 0.70 → review_partial
        "1\tcontigC\t333\t1000\t0.80\t0\tspecies\tlineage-c",   # 0.10 → sra_review
        "1\tcontigD\t0\t5000\t0.70\t0\t\t",                     # 无 taxid/无名称 → sra_review + true
        "1\tcontigE\t444\t9000\t0.90\t0\tspecies\tlineage-e",   # genus_avg=0 → ratio 空 + sra_review
        "1\tcontigF\t111\tabc\t0.90\t0\tspecies\tlineage-f",    # length 非数字 → 容错为空
        "0\tcontigX\t999\t5000\t0.50\t0\t\t",                   # 未分类，应被跳过
    ]
    cls.write_text("\n".join(lines) + "\n", encoding="utf-8")
    fasta.write_text(">contigA desc\nACGTACGT\n>contigB\nTTTT\n", encoding="utf-8")

    vfa, vtsv, n_virus, n_total, rows = m._extract_virus("jobtest", tmp, cls, fasta)

    print(f"TSV: {vtsv}")
    print(f"n_virus={n_virus} n_total={n_total} rows={len(rows)}")
    header = Path(vtsv).read_text(encoding="utf-8").splitlines()[0].split("\t")
    print("HEADER:", "\t".join(header))

    # 1) 旧列名/列序不变；提交 4 列其后；宿主 5 列在尾部
    assert header[:len(OLD_HEADER)] == OLD_HEADER, f"旧列被改动: {header}"
    assert header[len(OLD_HEADER):len(OLD_HEADER) + 4] == NEW_COLS, f"提交列位置错误: {header}"
    assert header[-5:] == HOST_COLS, f"宿主列不在尾部: {header[-5:]}"
    assert len(header) == len(OLD_HEADER) + 4 + 5, f"列数错误: {len(header)}"

    # 2) TSV 行值
    body = Path(vtsv).read_text(encoding="utf-8").splitlines()[1:]
    tsv_rows = {r["contig"]: r for r in (dict(zip(header, ln.split("\t"))) for ln in body)}
    assert n_virus == 6 and n_total == 7, (n_virus, n_total)
    assert len(tsv_rows) == 6, tsv_rows.keys()

    a = tsv_rows["contigA"]
    assert (a["organism_proposed"], a["completeness_ratio"], a["submission_route"],
            a["needs_new_species"]) == ("Alpha virus", "0.95", "genbank_direct", "false"), a
    assert (a["taxid"], a["ncbi_name"], a["length"]) == ("111", "Alpha virus", "9500"), a

    b = tsv_rows["contigB"]
    assert (b["completeness_ratio"], b["submission_route"]) == ("0.70", "review_partial"), b

    c = tsv_rows["contigC"]
    assert (c["completeness_ratio"], c["submission_route"]) == ("0.10", "sra_review"), c

    d = tsv_rows["contigD"]
    assert (d["organism_proposed"], d["completeness_ratio"], d["submission_route"],
            d["needs_new_species"]) == ("", "", "sra_review", "true"), d

    e = tsv_rows["contigE"]
    assert (e["completeness_ratio"], e["submission_route"],
            e["needs_new_species"]) == ("", "sra_review", "false"), e
    assert e["genus_avg_len"] == "0.0", e   # 旧列原样保留

    f = tsv_rows["contigF"]
    assert (f["completeness_ratio"], f["submission_route"]) == ("", "sra_review"), f

    # 2b) 宿主列：Alpha 属 → Plant；ZeroGenus / 无 taxid → Unknown
    assert a["host_category"] == "Plant" and a["host_confidence_level"] == "High", a
    assert a["host_integrated_confidence"] == "0.9000", a
    assert a["host_determination_level"] == "Genus", a
    assert e["host_category"] == "Unknown" and e["host_determination_level"] == "None", e
    assert d["host_category"] == "Unknown", d

    # 3) 返回的 rows（即 job["virus_contigs"]）带同样 4+5 列
    by_name = {r["contig"]: r for r in rows}
    assert len(by_name) == 6
    for name in ("contigA", "contigB", "contigC", "contigD", "contigE", "contigF"):
        for col in NEW_COLS + HOST_COLS:
            assert col in by_name[name], f"{name} 缺列 {col}"
            if col in NEW_COLS:
                assert by_name[name][col] == tsv_rows[name][col], f"{name} TSV/JSON 不一致"
    assert by_name["contigA"]["submission_route"] == "genbank_direct"
    assert by_name["contigA"]["host_category"] == "Plant"

    # 4) FASTA 仅含解析到序列的 contig
    fa_text = Path(vfa).read_text(encoding="utf-8")
    assert fa_text.count(">") == 2 and ">contigA " in fa_text, fa_text

    print("row A:", {k: a[k] for k in NEW_COLS})
    print("row D:", {k: d[k] for k in NEW_COLS})
    print("row E:", {k: e[k] for k in NEW_COLS})
    print("ALL ASSERTIONS PASSED")


if __name__ == "__main__":
    main()
