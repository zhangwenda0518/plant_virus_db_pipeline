#!/usr/bin/env python3
"""Prodigal 兼容层（pyrodigal 实现），供 ACVirus 在 Windows 上调用。

ACVirus 只用到这些参数：
  -i <fna>   输入核酸 FASTA
  -a <faa>   蛋白输出
  -f gff     输出格式（固定 gff）
  -p meta    运行模式（meta 或 single）
  -o <file>  GFF 输出（缺省写 stdout）
  -q         静默

蛋白 ID 必须与 ACVirus 的 GFF 解析一致：<seqid>_<n>（每个 contig 从 1 开始）。
"""
import os
import sys
from pathlib import Path

import pyrodigal
from Bio import SeqIO


def parse_args(argv):
    opts = {"-i": None, "-a": None, "-d": None, "-f": "gff", "-o": None, "-p": "meta"}
    quiet = False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in opts:
            opts[a] = argv[i + 1]
            i += 2
        elif a == "-q":
            quiet = True
            i += 1
        else:
            i += 1
    return opts, quiet


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    opts, quiet = parse_args(argv)
    if not opts["-i"] or not opts["-a"]:
        print("usage: prodigal -i <fna> -a <faa> [-d <fna>] [-f gff] [-o <gff>] [-p meta] [-q]",
              file=sys.stderr)
        return 2

    inp = Path(opts["-i"])
    faa_path = Path(opts["-a"])
    cds_path = Path(opts["-d"]) if opts["-d"] else None
    gff_path = Path(opts["-o"]) if opts["-o"] else None

    meta = str(opts["-p"]).lower() != "single"
    # 优先用 pyrodigal-rv 的病毒模型（RNA 病毒翻译表/模型自动选择）；不可用时回退 pyrodigal
    mode = os.environ.get("ACVIRUS_PRODIGAL_MODE", "rv").lower()
    finder = None
    if mode != "pyrodigal":
        try:
            import pyrodigal_rv
            finder = pyrodigal_rv.ViralGeneFinder(meta=meta)
        except Exception:
            finder = None
    if finder is None:
        finder = pyrodigal.GeneFinder(meta=meta)
    fallback = pyrodigal.GeneFinder(meta=meta) if finder is not None and mode != "pyrodigal" else None

    faa_lines = []
    cds_lines = []
    gff_lines = []
    for record in SeqIO.parse(str(inp), "fasta"):
        seq_id = record.id
        seq_u = str(record.seq).upper()
        genes = finder.find_genes(seq_u)
        # pyrodigal-rv 的模型 GC 上界约 0.613；高 GC 序列可能 0 基因，回退 pyrodigal
        if len(genes) == 0 and fallback is not None:
            genes = fallback.find_genes(seq_u)
        for n, gene in enumerate(genes, 1):
            pid = f"{seq_id}_{n}"
            prot = gene.translate()
            faa_lines.append(f">{pid}\n{prot}\n")
            if cds_path is not None:
                cds_lines.append(f">{pid}\n{gene.sequence(record.seq)}\n")
            gff_lines.append(
                "\t".join([
                    seq_id, "prodigal", "CDS", str(gene.begin), str(gene.end),
                    ".", gene.strand if isinstance(gene.strand, str) else ("+" if gene.strand == 1 else "-"),
                    "0", f"ID={pid};partial=00;",
                ]) + "\n"
            )

    faa_path.parent.mkdir(parents=True, exist_ok=True)
    faa_path.write_text("".join(faa_lines), encoding="utf-8")
    if cds_path is not None:
        cds_path.write_text("".join(cds_lines), encoding="utf-8")
    gff_text = "##gff-version 3\n" + "".join(gff_lines)
    if gff_path is not None:
        gff_path.parent.mkdir(parents=True, exist_ok=True)
        gff_path.write_text(gff_text, encoding="utf-8")
    else:
        sys.stdout.write(gff_text)
    if not quiet:
        print(f"[prodigal-shim] {inp.name}: {sum(1 for l in faa_lines if l.startswith('>'))} proteins",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
