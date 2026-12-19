#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_pvdb.py -- pvdb 数据库统一构建入口（seq / hmm / cdd / bfvd / meta 一站式）

产出的库目录布局与 src/db_builder/orf_annotation/pvdb_annotate.py 的 paths() 一一对应：

    <db>/seq/pvdb-<V>.prot.faa            参考蛋白集（seq 层探针 + 序列同源层）
    <db>/seq/pvdb-<V>.prot.dmnd           DIAMOND 索引（可选，有 exe 才建）
    <db>/seq/pvdb_blast.*                 BLAST+ 索引（可选，线上无 diamond 的兜底）
    <db>/hmm/pvdb-<V>.<layer>.hmm         pfam/vog/vfam/virbot/rdrpcatch/rvdbp 探针裁剪子集
    <db>/meta/pvdb-<V>.proteins.tsv       id, canonical_function, source
    <db>/meta/pvdb-<V>.model_support.tsv  model, acc, layer, n_proteins, best_ie（合并表）
    <db>/meta/pvdb-<V>.hmm_refz.tsv       layer, full_models, kept_models（每源 E 值校准）
    <db>/meta/pvdb-<V>.virbot_taxa.tsv    model, taxon（--taxa 时）
    <b db>/meta/pvdb-<V>.<layer>_support.tsv  每源支撑明细
    <db>/meta/pvdb-<V>.manifest.json      构建清单（版本/参数/模型数/文件清单）
    <db>/cdd/pvdb-<V>.cdd                 mmseqs 库（--cdd-faa 时）
    <db>/bfvd/pvdb-<V>.bfvd               mmseqs库（--bfvd-faa 时）

上游
    蛋白集: oneoff_scripts/pv_proteome/fetch_all_proteins.py -> data/site/Plant_Virus_proteins.faa
    HMM 源: 服务器 ~/database/pfam-v35/Pfam-A.hmm 等（全量库，构建时探针裁剪）
    详见同目录 README.md
"""
from __future__ import annotations

import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", "src/db_builder/orf_annotation")))

import prune_extra_hmm as pe  # noqa: E402  (probe/extract/support/refz 复用)
import pvdb_annotate as pa    # noqa: E221  (F() 命名与 load_refz 校验复用)


NAME = "pvdb"
VERSION = os.environ.get("PVDB_VERSION", "v1.0")
IE_KEEP = pe.IE_KEEP


# ---------------------------------------------------------------- refset / seq
def parse_faa(path):
    """faa -> {id: description}; id = header 第一个词。"""
    out, cur, desc = {}, None, ""
    for line in io.open(path, encoding="utf-8", errors="replace"):
        if line.startswith(">"):
            if cur is not None:
                out[cur] = desc
            f = line[1:].rstrip()
            cur = f.split()[0] if f.split() else ""
            desc = f.split(None, 1)[1] if len(f.split(None, 1)) > 1 else ""
        else:
            desc = desc  # 序列行忽略；faa 里描述只在 header
    if cur is not None:
        out[cur] = desc
    return out


def write_refset(src, db):
    """seq/pvdb-<V>.prot.faa（原子拷贝）+ meta/pvdb-<V>.proteins.tsv。返回 (n, tsv)。"""
    prot_faa = os.path.join(db, "seq", pa.F("prot", "faa"))
    shutil.copyfile(src, prot_faa + ".tmp")
    os.replace(prot_faa + ".tmp", prot_faa)
    rows = parse_faa(src)
    lines = ["id\tcanonical_function\tsource"]
    for k in rows:
        d = (rows[k] or "").strip()
        lines.append("%s\t%s\tref" % (k, d))
    tsv = os.path.join(db, "meta", pa.F("proteins", "tsv"))
    pe.atomic_write_text("\n".join(lines) + "\n", tsv)
    return len(rows), tsv


def build_seq_indexes(db, threads):
    """makeblastdb + diamond makedb；exe 缺失就跳过并记录。返回状态 dict。"""
    st = {"blast": "missing-exe", "diamond": "missing-exe"}
    prot_faa = os.path.join(db, "seq", pa.F("prot", "faa"))
    blastdb = shutil.which("makeblastdb")
    if blastdb:
        prefix = os.path.join(db, "seq", "pvdb_blast")
        r = subprocess.run([blastdb, "-in", prot_faa, "-dbtype", "prot", "-title", "pvdb", "-out", prefix], capture_output=True, text=True)
        st["blast"] = "ok" if r.returncode == 0 else "failed"
    diamond = shutil.which("diamond") or os.path.expanduser("~/biosoft/binary/diamond")
    if diamond and os.path.isfile(diamond) and os.access(diamond, os.X_OK):
        dmnd = os.path.join(db, "seq", pa.F("prot", "dmnd"))
        r = subprocess.run([diamond, "makedb", "--in", prot_faa, "--db", dmnd], capture_output=True, text=True)
        st["diamond"] = "ok" if r.returncode == 0 else "failed"
    return st


def build_hmm_layers(db, hmm_args, taxa_args, args):
    """逐层探针裁剪：--hmm layer=path（--taxa layer=path 仅 virbot/rvdbp 有意义）。"""
    hmm_dir = os.path.join(db, "hmm")
    for d in (hmm_dir, os.path.join(db, "meta")):
        os.makedirs(d, exist_ok=True)
    refset = os.path.join(db, "seq", pa.F("prot", "faa"))
    out = {}
    for spec in hmm_args:
        layer, path = spec.split("=", 1)
        layer = layer.strip().lower()
        if not os.path.isfile(path):
            raise SystemExit("hmm source not found: %s (%s)" % (path, spec))
        taxa = ""
        for t in (taxa_args or []):
            tl, tp = t.split("=", 1)
            if tl.strip().lower() == layer:
                taxa = tp
        class _A: pass
        a = _A()
        a.threads = args.threads
        a.ie = args.ie
        a.min_cov = args.min_cov
        a.backend = args.backend
        a.taxa = taxa
        a.info = ""
        a.report = ""
        rep = pe.run_one(layer, path, db, a)
        out[layer] = rep
    return out


# ---------------------------------------------------------------- cdd / bfvd
def build_mmseqs_db(src_faa, out_path, threads):
    """mmseqs createdb：源 faa -> mmseqs target 库（pvdb_annotate 的 cdd/bfvd 层格式）。"""
    mm = shutil.which("mmseqs") or os.path.expanduser("~/biosoft/binary/mmseqs")
    if not (mm and (os.path.isfile(mm) or shutil.which(mm))):
        return "missing-exe"
    exe = mm if os.path.isabs(mm) else mm
    r = subprocess.run([exe, "createdb", src_faa, out_path, "-v", "0"], capture_output=True, text=True)
    return "ok" if r.returncode == 0 else "failed"


def merge_model_support(db, layers):
    """Merge per-layer <layer>_support.tsv into meta/pvdb-<V>.model_support.tsv."""
    meta = os.path.join(db, "meta")
    rows = []
    for layer in layers:
        fp = os.path.join(meta, pa.F(layer + "_support", "tsv"))
        if not os.path.isfile(fp):
            continue
        with io.open(fp, encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                if not r.get("model"):
                    continue
                rows.append({"model": r.get("model", ""),
                             "acc": r.get("acc", ""),
                             "layer": layer,
                             "n_proteins": r.get("n_proteins", ""),
                             "best_ie": r.get("best_ie", "")})
    rows.sort(key=lambda x: -int(x["n_proteins"] or 0))
    path = os.path.join(meta, pa.F("model_support", "tsv"))
    cols = ["model", "acc", "layer", "n_proteins", "best_ie"]
    lines = ["\t".join(cols)]
    for row in rows:
        lines.append("\t".join(str(row[c]) for c in cols))
    pe.atomic_write_text("\n".join(lines) + "\n", path)
    return path, len(rows)


def write_manifest(db, args, stats):
    """meta/pvdb-<V>.manifest.json：版本/参数/各层模型数/文件清单（原子写）。"""
    meta = os.path.join(db, "meta")
    prefix = "%s-%s" % (NAME, VERSION)
    files = {}
    for root, _dirs, names in os.walk(db):
        for n in names:
            if n.endswith((".tmp", ".h3f", ".h3i", ".h3m", ".h3p")):
                continue
            fp = os.path.join(root, n)
            rel = os.path.relpath(fp, db).replace("\\", "/")
            files[rel] = os.path.getsize(fp)
    man = {
        "name": NAME, "version": VERSION,
        "built_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "ie_keep": args.ie, "min_cov": args.min_cov, "threads": args.threads,
        "backend": args.backend,
        "refset": stats.get("refset", {}),
        "seq_indexes": stats.get("seq_indexes", {}),
        "hmm_layers": {k: {kk: vv for kk, vv in v.items() if kk != "src"}
                       for k, v in stats.get("hmm", {}).items()},
        "cdd": stats.get("cdd", ""), "bfvd": stats.get("bfvd", ""),
        "model_support_rows": stats.get("support_rows", 0),
        "files": files,
        "annotate_tool": "src/db_builder/orf_annotation/pvdb_annotate.py (paths()/F() 布局一致)",
    }
    path = os.path.join(meta, pa.F("manifest", "json"))
    pe.atomic_write_text(json.dumps(man, ensure_ascii=False, indent=2), path)
    return path


# ---------------------------------------------------------------- main
def main():
    import argparse
    ap = argparse.ArgumentParser(
        description="pvdb builder: refset + probe-pruned HMM layers + cdd/bfvd + meta")
    sub = ap.add_subparsers(dest="cmd")
    ball = sub.add_parser("all", help="full build (seq/hmm/cdd/bfvd/meta/manifest)")
    ball.add_argument("--db", required=True, help="output pvdb dir")
    ball.add_argument("--refset", required=True, help="prepared proteins faa")
    ball.add_argument("--hmm", action="append", default=[],
                      help="layer=path (repeatable; layer in pfam/vog/vfam/virbot/rdrpcatch/rvdbp)")
    ball.add_argument("--taxa", action="append", default=[],
                      help="layer=path (model->taxon table for virbot/rvdbp)")
    ball.add_argument("--cdd-faa", dest="cdd_faa", default="", help="CDD profiles fasta")
    ball.add_argument("--bfvd-faa", dest="bfvd_faa", default="", help="BFVD proteins fasta")
    ball.add_argument("--ie", type=float, default=pe.IE_KEEP)
    ball.add_argument("--min-cov", dest="min_cov", type=float, default=0.0)
    ball.add_argument("--backend", choices=("pyhmmer", "hmmsearch"), default="pyhmmer")
    ball.add_argument("--threads", type=int, default=16)
    ball.add_argument("--report", default="")
    args = ap.parse_args()
    if not args.cmd:
        ap.error("need a subcommand (all)")
    db = args.db
    for d in ("seq", "hmm", "meta", "cdd", "bfvd"):
        os.makedirs(os.path.join(db, d), exist_ok=True)
    stats = {}
    n, tsv = write_refset(args.refset, db)
    stats["refset"] = {"src": os.path.abspath(args.refset), "proteins": n, "tsv": tsv}
    stats["seq_indexes"] = build_seq_indexes(db, args.threads)
    hmm_stats = build_hmm_layers(db, args.hmm, args.taxa, args)
    stats["hmm"] = hmm_stats
    stats["cdd"] = build_mmseqs_db(args.cdd_faa, os.path.join(db, "cdd", pa.F("cdd", "cdd")), args.threads) if args.cdd_faa else "skipped(no --cdd-faa)"
    stats["bfvd"] = build_mmseqs_db(args.bfvd_faa, os.path.join(db, "bfvd", pa.F("bfvd", "bfvd")), args.threads) if args.bfvd_faa else "skipped(no --bfvd-faa)"
    supp_path, supp_n = merge_model_support(db, list(hmm_stats))
    stats["support_rows"] = supp_n
    man_path = write_manifest(db, args, stats)
    print("BUILD OK:", db)
    print("  refset proteins:", n)
    print("  hmm layers:", {k: (v.get("full_models"), v.get("kept_models")) for k, v in hmm_stats.items()})
    print("  model_support rows:", supp_n)
    print("  seq_indexes:", stats["seq_indexes"])
    print("  cdd:", stats["cdd"])
    print("  bfvd:", stats["bfvd"])
    print("  manifest:", man_path)
    if args.report:
        pe.atomic_write_text(json.dumps(stats, ensure_ascii=False, indent=2), args.report)


if __name__ == "__main__":
    main()
