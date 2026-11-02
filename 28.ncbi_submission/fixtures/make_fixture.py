#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_fixture.py -- 合成 28.ncbi_submission 的测试数据（无需外部依赖）。

产出（全部写在本目录）::

    fixture_genomes.fna          2 条 ~3 kb 合成病毒基因组（每条 3 个 CDS，
                                 其中 1 条负链）
    fixture_orfs.tsv             与 annotate_engine 19 列契约同表头的 ORF 表
    fixture_metadata.tsv         metadata TSV（必需 + 可选列）
    fixture_orfann_export.zip    模拟 orfann /ncbi_export/<job> 的 zip
                                 （submit.fsa + submit.tbl + 两个附加成员）
    fixture_metabuli_export.json 模拟 metabuli /submission_export/<job> 的 JSON

19 列契约以 `24.orf_annotation/annotate_engine.py` 的 ``OUT_COLS[:19]`` 为准：
orf_id genome strand start end length verbatim canonical_function
function_source function_confidence domains diamond_ref diamond_pid diamond_eval
tier diamond_desc naming_ref is_gene_call call_reason

用法::

    python -I make_fixture.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import random
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_DIR = os.path.dirname(HERE)
REPO_ROOT = os.path.dirname(MODULE_DIR)

# Windows 管道默认 cp936；统一 UTF-8，避免测试日志里中文路径乱码。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # pragma: no cover
    pass

if MODULE_DIR not in sys.path:
    sys.path.insert(0, MODULE_DIR)

import build_submission as bs  # noqa: E402

# annotate_engine.OUT_COLS[:19]（2026-11 实测表头）
ORF_COLS = [
    "orf_id", "genome", "strand", "start", "end", "length", "verbatim",
    "canonical_function", "function_source", "function_confidence", "domains",
    "diamond_ref", "diamond_pid", "diamond_eval", "tier", "diamond_desc",
    "naming_ref", "is_gene_call", "call_reason",
]

META_COLS = ["sequence_name", "organism", "isolate", "strain", "mol_type",
             "host", "collection_date", "country", "geo_loc_name", "lat_lon",
             "bio_project", "bio_sample", "sra", "isolation_source",
             "topology", "note"]

# 不含终止密码子、也不含 ATG（避免在合成 CDS 内部制造额外起始位点）
SENSE_CODONS = [
    "GCT", "GCC", "GCA", "GCG", "AAG", "GAA", "CTG", "CTA", "ATT", "ATC",
    "GTT", "GTC", "ACT", "ACC", "TCT", "TCC", "CCT", "CCC", "CGT", "CGC",
    "GGT", "GGC", "GAT", "GAC", "TAT", "TAC", "CAT", "CAC", "AAT", "AAC",
    "AAA", "CAA", "CAG", "GAG", "TGG", "TGT", "TGC", "TTC", "TTT", "AGA",
]

COMP = str.maketrans("ACGT", "TGCA")


def revcomp(seq: str) -> str:
    return seq.translate(COMP)[::-1]


def make_cds(n_aa: int, seed: int) -> str:
    """ATG + (n_aa-1) 个 sense codon + TAA；长度 = 3*(n_aa+1) nt。"""
    rng = random.Random(seed)
    body = [rng.choice(SENSE_CODONS) for _ in range(max(1, n_aa - 1))]
    return "ATG" + "".join(body) + "TAA"


def build_genome(specs, seed: int, target_len: int = 3000):
    """specs: [{'aa': int, 'strand': '+'/'-', 'product': str, ...}]

    返回 (sequence, features)。features 为 1-based inclusive 坐标。
    """
    rng = random.Random(seed)
    seq = "".join(rng.choice("ACGT") for _ in range(140))
    feats = []
    for i, spec in enumerate(specs):
        cds = make_cds(spec["aa"], seed * 100 + i)
        start = len(seq) + 1
        seq += cds if spec["strand"] == "+" else revcomp(cds)
        end = len(seq)
        feats.append({
            "genome": spec["genome"],
            "orf_id": spec.get("orf_id") or "%s_orf%02d" % (spec["genome"], i + 1),
            "strand": spec["strand"],
            "start": start,
            "end": end,
            "aa_len": spec["aa"],
            "product": spec["product"],
        })
        seq += "".join(rng.choice("ACGT")
                       for _ in range(spec.get("gap", 120)))
    if len(seq) < target_len:
        seq += "".join(rng.choice("ACGT") for _ in range(target_len - len(seq)))
    return seq, feats


def orf_row(feat):
    return [
        feat["orf_id"], feat["genome"], feat["strand"],
        str(feat["start"]), str(feat["end"]), str(feat["aa_len"]),
        feat["product"], feat["product"], "homology", "high", "PF00000",
        "ref|NP_000000.1|", "52.3", "1e-30", "E3_swissprot_homology",
        feat["product"], "ref", "1", "diamond",
    ]


def write_plain_fsa(path, records):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for name, seq in records:
            fh.write(">%s\n" % name)
            for i in range(0, len(seq), 70):
                fh.write(seq[i:i + 70] + "\n")


def write_tbl_fallback(path, feats):
    text, _w = bs.write_tbl([{
        "seqid": f["genome"], "start": f["start"], "end": f["end"],
        "strand": f["strand"], "product": f["product"],
        "protein_id": f["orf_id"],
    } for f in feats])
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def build_orfann_zip(zip_path, fsa_path, tbl_path):
    check = ("orf_id\tgenome\tproduct\twarning_codes\twarning_messages\n"
             "fixture\tfixture\tfixture\t\tno warnings\n")
    readme = ("Fixture ORFANN NCBI export: submit.fsa + submit.tbl; "
              "generated by 28.ncbi_submission/fixtures/make_fixture.py\n")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(fsa_path, "submit.fsa")
        zf.write(tbl_path, "submit.tbl")
        zf.writestr("ncbi_product_check.tsv", check)
        zf.writestr("README.txt", readme)


def main():
    g1, f1 = build_genome([
        {"genome": "TSWV_fixture_seg1", "aa": 150, "strand": "+",
         "product": "movement protein"},
        {"genome": "TSWV_fixture_seg1", "aa": 95, "strand": "+",
         "product": "nucleocapsid protein"},
        {"genome": "TSWV_fixture_seg1", "aa": 210, "strand": "-",
         "product": "RNA-dependent RNA polymerase"},
    ], seed=11, target_len=3000)
    g2, f2 = build_genome([
        {"genome": "CMV_fixture_seg2", "aa": 180, "strand": "+",
         "product": "replication-associated protein"},
        {"genome": "CMV_fixture_seg2", "aa": 120, "strand": "-",
         "product": "capsid protein"},
        {"genome": "CMV_fixture_seg2", "aa": 260, "strand": "+",
         "product": "hypothetical protein"},
    ], seed=23, target_len=3000)
    genomes = {"TSWV_fixture_seg1": g1, "CMV_fixture_seg2": g2}
    feats = f1 + f2

    fasta_path = os.path.join(HERE, "fixture_genomes.fna")
    write_plain_fsa(fasta_path, list(genomes.items()))

    orfs_path = os.path.join(HERE, "fixture_orfs.tsv")
    with open(orfs_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\t".join(ORF_COLS) + "\n")
        for feat in feats:
            fh.write("\t".join(orf_row(feat)) + "\n")

    meta_path = os.path.join(HERE, "fixture_metadata.tsv")
    meta_rows = [
        ["TSWV_fixture_seg1", "Tomato spotted wilt virus", "FIX1", "L",
         "genomic RNA", "Solanum lycopersicum", "2026-05-10", "China",
         "China: Beijing", "39.9 N 116.4 E", "PRJNA123456", "SAMN123456",
         "SRR1234567", "leaf", "linear", "synthetic fixture"],
        ["CMV_fixture_seg2", "Cucumber mosaic virus", "FIX2", "",
         "genomic RNA", "Cucumis sativus", "2026-05-12", "China",
         "China: Shandong", "36.7 N 117.0 E", "PRJNA123456", "SAMN123457",
         "", "", "linear", "synthetic fixture"],
    ]
    with open(meta_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\t".join(META_COLS) + "\n")
        for row in meta_rows:
            fh.write("\t".join(row) + "\n")

    # 模拟 orfann 导出：优先用 24.orf_annotation/cds_to_tbl.py 生成 fsa/tbl
    fsa_path = os.path.join(HERE, "fixture_submit.fsa")
    tbl_path = os.path.join(HERE, "fixture_submit.tbl")
    cds_to_tbl = os.path.join(REPO_ROOT, "24.orf_annotation", "cds_to_tbl.py")
    used_ref = False
    if os.path.isfile(cds_to_tbl):
        try:
            spec = importlib.util.spec_from_file_location(
                "_fixture_cds_to_tbl", cds_to_tbl)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.main(["--from", "orfs", "--orfs", orfs_path,
                      "--fasta", fasta_path, "--out-tbl", tbl_path,
                      "--out-fsa", fsa_path])
            used_ref = True
        except Exception as exc:  # pragma: no cover - 参考文件缺失时的回退
            sys.stderr.write("cds_to_tbl 参考实现失败，改用本模块回退: %s\n" % exc)
    if not used_ref:
        write_plain_fsa(fsa_path, list(genomes.items()))
        write_tbl_fallback(tbl_path, feats)

    zip_path = os.path.join(HERE, "fixture_orfann_export.zip")
    build_orfann_zip(zip_path, fsa_path, tbl_path)

    metabuli = {
        "summary": {"total": 2, "genbank_direct": 1, "review_partial": 1,
                    "sra_count": 0, "needs_new_species": 0},
        "contigs": [
            {"contig": "TSWV_fixture_seg1", "taxid": "11613",
             "taxon": "Tomato spotted wilt virus", "genus": "Orthotospovirus",
             "family": "Tospoviridae", "ncbi_name": "Tomato spotted wilt virus",
             "length": len(g1), "score": 0.97, "e_value": 0.0,
             "genus_avg_len": 3000, "organism_proposed":
             "Tomato spotted wilt virus", "completeness_ratio": 0.95,
             "submission_route": "genbank_direct", "needs_new_species": False},
            {"contig": "CMV_fixture_seg2", "taxid": "12305",
             "taxon": "Cucumber mosaic virus", "genus": "Cucumovirus",
             "family": "Bromoviridae", "ncbi_name": "Cucumber mosaic virus",
             "length": len(g2), "score": 0.93, "e_value": 0.0,
             "genus_avg_len": 3000, "organism_proposed":
             "Cucumber mosaic virus", "completeness_ratio": 0.90,
             "submission_route": "review_partial", "needs_new_species": False},
        ],
    }
    metab_path = os.path.join(HERE, "fixture_metabuli_export.json")
    with open(metab_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(metabuli, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    print("fixtures written to %s" % HERE)
    print("  reference cds_to_tbl used: %s" % used_ref)
    for path in (fasta_path, orfs_path, meta_path, fsa_path, tbl_path,
                 zip_path, metab_path):
        print("  %-32s %7d bytes" % (os.path.basename(path),
                                     os.path.getsize(path)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
