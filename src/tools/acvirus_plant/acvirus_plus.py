#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ACVirus 植物病毒增强版（acvirus_plus）

相对上游 v1.4 的改动（都已实测，见 analysis/acvirus_plant/ACVIRUS_CHANGES.md）：
  1. classify 支持 --top-k（k-NN 覆盖度加权投票）；默认 1 = 上游行为，逐行一致。
     k=3 只在库内近缘密集时有收益，真新病毒上 -1.2pp，故不设默认。
  2. identify 新增 Supported_Rank / Rank_Aware_Prediction 两列：
     按"该基因组自己的分类 + 各 rank 阈值"给出最小新层级，
     修掉"锚点被 LCA_ALLOWED_RANKS 锁死在 Family、一律输出新属"的问题。
     生产库（7,309 条）上判对层级 41.8% -> 44.1%。
  3. upgrade-db：重算/补建 taxon_min_coverage.csv（上游算法，未改语义），
     用于自定义库或阈值表缺失的场景。

用法
----
  # 0) 只升级现有库的阈值表（不重建库，秒级，自动备份）
  python src/tools/acvirus_plant/acvirus_plus.py upgrade-db --db <db_dir>
  python src/tools/acvirus_plant/acvirus_plus.py upgrade-db --db <db_dir> --dry-run

  # 1) 分类（默认 1-NN；库内近缘密集时可用 --top-k 3）
  python src/tools/acvirus_plant/acvirus_plus.py classify \
      --contigs test.fna --db <db_dir> --out result -t 16

  # 2) 新病毒判断（需先跑 classify）
  python src/tools/acvirus_plant/acvirus_plus.py identify \
      --classify-out result --db <db_dir> --out result/identification.csv

  # 一步到位
  python src/tools/acvirus_plant/acvirus_plus.py run \
      --contigs test.fna --db <db_dir> --out result -t 16
"""
from __future__ import annotations

import argparse
import csv
import os
import shutil
import statistics
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "upstream"))

import cli  # noqa: E402


def _csv_stats(path: Path, rank: str):
    col = f"{rank}(Min_Coverage(%))"
    vals = []
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                v = row.get(col)
                if row.get(rank) and v not in (None, "", "nan"):
                    try:
                        vals.append(float(v))
                    except ValueError:
                        pass
    if not vals:
        return None
    return {
        "n": len(vals),
        "median": statistics.median(vals),
        "at100": 100.0 * sum(1 for x in vals if x >= 99.999) / len(vals),
    }


def upgrade_db(db: Path, dry_run: bool = False, taxa_name: str = "taxa.txt",
               network_name: str = "database_network.tsv") -> int:
    db = Path(db)
    taxa = db / taxa_name
    network = db / network_name
    target = db / "taxon_min_coverage.csv"

    for p in (taxa, network):
        if not p.exists():
            print(f"[error] missing {p}")
            return 2

    print(f"[db] {db}")
    for rank in ("Family", "Genus", "Species"):
        before = _csv_stats(target, rank)
        if before:
            print("  before %-8s n=%-5d median=%6.1f  %%==100: %5.1f%%"
                  % (rank, before["n"], before["median"], before["at100"]))

    if dry_run:
        tmp = str(Path(os.environ.get("TEMP", ".")) / "acvirus_min_cov_preview.csv")
    else:
        tmp = str(target) + ".new"
    cli.calculate_min_coverage_final_robust(str(taxa), str(network), tmp)

    for rank in ("Family", "Genus", "Species"):
        after = _csv_stats(Path(tmp), rank)
        if after:
            print("  after  %-8s n=%-5d median=%6.1f  %%==100: %5.1f%%"
                  % (rank, after["n"], after["median"], after["at100"]))

    if dry_run:
        print(f"[dry-run] preview written to {tmp}; nothing changed")
        return 0

    if target.exists():
        backup = target.with_suffix(".csv.bak-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(target, backup)
        print(f"[backup] {backup.name}")
    os.replace(tmp, target)
    print(f"[done] {target}")
    print("[note] 重跑 classify 后置信度/identify 才会用上新阈值")
    return 0


def run_classify(contigs: Path, db: Path, out: Path, threads: int, top_k: int) -> int:
    cli.run_classification(
        Path(contigs).expanduser().resolve(),
        Path(db).expanduser().resolve(),
        Path(out).expanduser().resolve(),
        threads=max(1, threads),
        top_k=max(1, top_k),
    )
    return 0


def run_identify(classify_out: Path, db: Path, out: Path, threads: int) -> int:
    classify_out = Path(classify_out).expanduser().resolve()
    db = Path(db).expanduser().resolve()
    out = Path(out).expanduser()
    if not out.is_absolute():
        out = classify_out / out
    out.parent.mkdir(parents=True, exist_ok=True)

    network_file = classify_out / "final_network.csv"
    node_file = classify_out / "final_node.csv"
    min_cov = db / "taxon_min_coverage.csv"
    db_taxa = db / "taxa.txt"
    confidence = classify_out / "final_result_with_confidence.tsv"

    for p in (network_file, node_file, min_cov, db_taxa, confidence):
        if not p.exists():
            print(f"[error] missing {p}")
            return 2

    cli.run_identification_v3_final(
        network_file=str(network_file),
        node_file=str(node_file),
        min_cov_file=str(min_cov),
        db_taxa_file=str(db_taxa),
        confidence_file=str(confidence),
        output_file=str(out),
        min_cluster_size=3,
    )

    # identify 的输出包含 cluster 内的库节点；summary 只统计 test 节点。
    test_ids = set()
    with open(node_file, encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if str(row.get("Attribute", "")).strip() != "database":
                test_ids.add(str(row.get("seqid", "")).strip())

    counts = {}
    n_test = 0
    with open(out, encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("seqid") not in test_ids:
                continue
            n_test += 1
            key = row.get("Rank_Aware_Prediction", "?").split("_(")[0]
            counts[key] = counts.get(key, 0) + 1
    print(f"[summary] test 节点 {n_test} 条，Rank_Aware_Prediction:")
    for k, v in sorted(counts.items(), key=lambda kv: -kv[1]):
        print("  %-28s %d" % (k, v))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="acvirus_plus", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("upgrade-db", help="重算/补建 taxon_min_coverage.csv（上游算法）")
    p.add_argument("--db", required=True, type=Path)
    p.add_argument("--taxa", default="taxa.txt", help="分类表文件名（默认 taxa.txt）")
    p.add_argument("--network", default="database_network.tsv", help="参考网络文件名")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("classify", help="分类（默认 1-NN）")
    p.add_argument("--contigs", required=True, type=Path)
    p.add_argument("--db", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("-t", "--threads", type=int, default=16)
    p.add_argument("--top-k", type=int, default=1)

    p = sub.add_parser("identify", help="新病毒判断（需先 classify）")
    p.add_argument("--classify-out", required=True, type=Path)
    p.add_argument("--db", required=True, type=Path)
    p.add_argument("--out", default="identification_result.csv")
    p.add_argument("-t", "--threads", type=int, default=16)

    p = sub.add_parser("run", help="classify + identify 一步到位")
    p.add_argument("--contigs", required=True, type=Path)
    p.add_argument("--db", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("-t", "--threads", type=int, default=16)
    p.add_argument("--top-k", type=int, default=1)

    args = ap.parse_args(argv)

    if args.cmd == "upgrade-db":
        return upgrade_db(args.db, args.dry_run, args.taxa, args.network)
    if args.cmd == "classify":
        return run_classify(args.contigs, args.db, args.out, args.threads, args.top_k)
    if args.cmd == "identify":
        return run_identify(args.classify_out, args.db, args.out, args.threads)
    if args.cmd == "run":
        rc = run_classify(args.contigs, args.db, args.out, args.threads, args.top_k)
        if rc:
            return rc
        return run_identify(args.out, args.db, args.out / "identification_result.csv", args.threads)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
