#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gff3_from_annot.py -- 把 orfann 注释表转成 GFF3，供 gbdraw 出基因组图。

输入是 annotate_engine / lite_annotate 产出的 orfs_annotated.tsv
（列：orf_id genome strand start end length verbatim canonical_function ...），
输出是 gbdraw 可直接读取的 GFF3。

坐标约定
--------
orf_finder 的 start/end 是 1-based inclusive，且**不含终止密码子**。
GFF3 也是 1-based inclusive，所以坐标原样写入；另加 `partial` 属性标记
没有终止密码子的 ORF（orf_finder 的 complete=0），gbdraw 会画成虚线端。

用法
----
  python -I gff3_from_annot.py --tsv out/orfs_annotated.tsv --out out/orfs.gff3
  gbdraw linear --fasta genomes.fna --gff out/orfs.gff3 --output plot --format svg
"""
import argparse
import csv
import os
import sys


def sanitize(s):
    """GFF3 属性值里不能出现 ; = & , 换行"""
    s = (s or "").strip()
    for a, b in ((";", ","), ("=", ":"), ("&", "+"), ("\t", " "), ("\n", " ")):
        s = s.replace(a, b)
    return s


def main(argv=None):
    ap = argparse.ArgumentParser(description="annotation TSV -> GFF3")
    ap.add_argument("--tsv", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--source", default="orfann")
    ap.add_argument("--only-gene-calls", action="store_true",
                    help="只输出 is_gene_call=1 的 ORF")
    args = ap.parse_args(argv)

    rows = list(csv.DictReader(open(args.tsv, encoding="utf-8",
                                   errors="replace"), delimiter="\t"))
    if not rows:
        sys.stderr.write("空表\n")
        return 1

    have_gene_call = "is_gene_call" in rows[0]
    n = 0
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write("##gff-version 3\n")
        for r in rows:
            if args.only_gene_calls and have_gene_call:
                if str(r.get("is_gene_call", "")).strip() not in ("1", "true", "True"):
                    continue
            try:
                start = int(r["start"]); end = int(r["end"])
            except (KeyError, ValueError):
                continue
            if start > end:
                start, end = end, start
            strand = r.get("strand", "+")
            strand = "-" if strand.strip() == "-" else "+"
            name = r.get("canonical_function") or r.get("verbatim") or "hypothetical protein"
            attrs = ["ID=" + sanitize(r.get("orf_id", "orf%d" % n))]
            attrs.append("Name=" + sanitize(name))
            attrs.append("product=" + sanitize(name))
            if r.get("function_confidence"):
                attrs.append("confidence=" + sanitize(r["function_confidence"]))
            if r.get("function_source"):
                attrs.append("evidence=" + sanitize(r["function_source"]))
            if have_gene_call and str(r.get("is_gene_call", "")).strip() in ("0", "false", "False"):
                attrs.append("partial=true")
            f.write("\t".join([
                sanitize(r.get("genome", "genome")), args.source, "CDS",
                str(start), str(end), ".", strand, "0", ";".join(attrs)]) + "\n")
            n += 1
    sys.stderr.write("写出 %d 条 CDS -> %s\n" % (n, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
