#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S1 物种级代表记录选择与蛋白冗余 QC。

背景：F3/G 阶段按 TaxID 瀑布流去冗余（分离株节点 100% 保留），这对基因组库正确；
但下游结构预测等任务若直接取全记录蛋白集，会把"同一物种几十个分离株的近重复蛋白"
当作独立目标（实测 29,059 条中约 12,190 条属物种内冗余）。本阶段为下游任务提供
物种级视图与推荐目标集。

输入
----
--info    Plant_Virus_Ref.Info.tsv（必需）
--faa     Plant_Virus_proteins.faa（必需）
--nodes   taxonomy/nodes.dmp（可选：补 taxid rank 列）
--cluster MMseqs 蛋白聚类 cluster tsv（可选：两列 rep member；补蛋白簇数列）

输出（写入 --outdir）
----
species_rep_map.tsv            物种 → 代表记录（RefSeq > complete > 最长）
species_protein_redundancy.tsv QC：每物种 records/taxids/proteins/clusters/冗余标记
Plant_Virus_proteins_rep.faa   仅代表记录的蛋白 FASTA（下游结构预测推荐目标集）
"""
from __future__ import annotations

import argparse
import csv
import gzip
import os
import re
import statistics
import sys
from collections import defaultdict

REP_PRIORITY_NOTE = "RefSeq > complete > longest"


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="物种级代表记录选择与蛋白冗余 QC")
    ap.add_argument("--info", required=True, help="Plant_Virus_Ref.Info.tsv")
    ap.add_argument("--faa", required=True, help="Plant_Virus_proteins.faa")
    ap.add_argument("--nodes", default="", help="taxonomy nodes.dmp（可选）")
    ap.add_argument("--cluster", default="", help="MMseqs cluster tsv（可选，两列 rep member）")
    ap.add_argument("--outdir", default="docs/data", help="输出目录")
    ap.add_argument("--flag-threshold", type=int, default=20,
                    help="单物种蛋白数超过该值时打冗余标记（默认 20）")
    return ap.parse_args()


def load_info(path: str) -> dict:
    recs = {}
    with open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            sp = (r.get("Species_Canonical") or r.get("Species_NCBI") or "").strip()
            acc = r["Accession"]
            recs[acc] = {
                "species": sp,
                "family": (r.get("VMR_Family") or "").strip(),
                "taxid": r.get("Taxid", ""),
                "is_refseq": acc.startswith("NC_"),
                "complete": "complete" in (r.get("Nuc_Completeness") or ""),
                "length": int(r["Length"] or 0),
            }
    return recs


def load_faa(path: str):
    prot2rec = {}
    prot2seq = defaultdict(list)
    cur = None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith(">"):
                pid = line[1:].split()[0].replace("lcl|", "")
                cur = pid
                m = re.match(r"(\S+?)_prot_", pid)
                prot2rec[pid] = m.group(1) if m else ""
            elif cur:
                prot2seq[cur].append(line.strip())
    return prot2rec, {k: "".join(v) for k, v in prot2seq.items()}


def load_ranks(path: str) -> dict:
    opener = gzip.open if path.endswith(".gz") else open
    ranks = {}
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            p = [x.strip() for x in line.split("|")]
            if len(p) >= 3:
                ranks[p[0]] = p[2]
    return ranks


def pick_rep(accs: list, recs: dict) -> str:
    def key(a: str):
        d = recs[a]
        return (not d["is_refseq"], not d["complete"], -d["length"], a)
    return sorted(accs, key=key)[0]


def safe_print(msg: str) -> None:
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode())


def main() -> None:
    a = parse_args()
    os.makedirs(a.outdir, exist_ok=True)

    recs = load_info(a.info)
    prot2rec, seqs = load_faa(a.faa)
    ranks = load_ranks(a.nodes) if a.nodes else {}
    clusters = {}
    if a.cluster and os.path.exists(a.cluster):
        for line in open(a.cluster, encoding="utf-8"):
            p = line.split()
            if len(p) == 2:
                clusters[p[1]] = p[0]

    rec_prots = defaultdict(list)
    for p, rec in prot2rec.items():
        if rec in recs:
            rec_prots[rec].append(p)

    sp_recs = defaultdict(list)
    for acc, d in recs.items():
        if d["species"]:
            sp_recs[d["species"]].append(acc)

    rep_of = {}
    for sp, accs in sp_recs.items():
        rep_of[sp] = pick_rep(accs, recs)
    rep_accs = set(rep_of.values())

    prot_rank = {}
    prot_cluster = {}
    for p, rec in prot2rec.items():
        t = recs.get(rec, {}).get("taxid", "")
        prot_rank[p] = ranks.get(t, "")
        if p in clusters:
            prot_cluster[p] = clusters[p]

    # ---- species_rep_map.tsv ----
    p_map = os.path.join(a.outdir, "species_rep_map.tsv")
    with open(p_map, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["species", "family", "rep_accession", "rep_reason",
                    "n_records", "n_taxids", "n_proteins_rep", "member_accessions"])
        for sp in sorted(sp_recs):
            accs = sp_recs[sp]
            rep = rep_of[sp]
            w.writerow([sp, recs[rep]["family"], rep, REP_PRIORITY_NOTE,
                        len(accs), len({recs[x]["taxid"] for x in accs}),
                        len(rec_prots.get(rep, [])),
                        ";".join(sorted(accs))])

    # ---- species_protein_redundancy.tsv ----
    p_qc = os.path.join(a.outdir, "species_protein_redundancy.tsv")
    flagged = 0
    with open(p_qc, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["species", "n_records", "n_taxids", "n_proteins_all",
                    "n_proteins_rep", "n_protein_clusters", "redundancy_flag"])
        for sp in sorted(sp_recs):
            accs = sp_recs[sp]
            rep = rep_of[sp]
            n_all = len(rec_prots.get(rep, []))
            n_all += sum(len(rec_prots.get(x, [])) for x in accs if x != rep)
            n_rep = len(rec_prots.get(rep, []))
            clu = ""
            if clusters:
                clu = len({prot_cluster[p] for p in rec_prots.get(rep, [])
                           if p in prot_cluster})
            flag = "YES" if n_all > a.flag_threshold else ""
            if flag:
                flagged += 1
            w.writerow([sp, len(accs), len({recs[x]["taxid"] for x in accs}),
                        n_all, n_rep, clu, flag])

    # ---- Plant_Virus_proteins_rep.faa ----
    p_faa = os.path.join(a.outdir, "Plant_Virus_proteins_rep.faa")
    n_kept = 0
    with open(p_faa, "w", encoding="utf-8", newline="\n") as fh:
        for p, rec in sorted(prot2rec.items()):
            if rec in rep_accs:
                n_kept += 1
                fh.write(">%s\n%s\n" % (p, seqs.get(p, "")))

    med = statistics.median(len(v) for v in sp_recs.values()) if sp_recs else 0
    safe_print("═" * 60)
    safe_print("S1 物种级代表与冗余 QC 完成")
    safe_print("═" * 60)
    safe_print("   记录:            %d" % len(recs))
    safe_print("   物种:            %d" % len(sp_recs))
    safe_print("   代表记录:         %d" % len(rep_accs))
    safe_print("   蛋白（全记录）:    %d" % len(prot2rec))
    safe_print("   蛋白（仅代表记录）: %d  -> %s" % (n_kept, p_faa))
    safe_print("   物种内冗余蛋白:    %d（已从 rep FASTA 剔除）" % (len(prot2rec) - n_kept))
    safe_print("   每物种记录数:      median %s" % med)
    safe_print("   冗余标记物种(>%d 蛋白): %d 个 -> %s" % (a.flag_threshold, flagged, p_qc))
    safe_print("   物种映射:          %s" % p_map)
    safe_print("TIP: 下游结构预测请使用 Plant_Virus_proteins_rep.faa 作为目标集；"
               "全量蛋白 FASTA 仍可用于基因组库比对。")


if __name__ == "__main__":
    sys.exit(main())
