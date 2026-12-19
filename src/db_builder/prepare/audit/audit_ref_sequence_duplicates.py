#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_ref_sequence_duplicates.py — Ref 参考库「完全同序列」冗余审计（只读）

背景（2026-11-24）
------------------
用户质疑 Ref 中「同一病毒出现不同株系」。核查后分两类：

  1. 真实株系/分离株/节段多样性（合法）：例如 TYLCV 55 条分离株、
     RBSDV 2 个 isolate × 10 个 segment、begomovirus DNA-A/DNA-B。
  2. 完全相同的序列被保留了两份（缺陷）：RefSeq (NC_) 与 GenBank 原条目
     同序列双份；以及 NCBI 新旧 taxonomy 下同一序列挂两个 TaxID。

`audit/dedup_ref_redundancy.py` 只在「同一 Taxid + 同一 Species_ICTV +
同一 Segment_std」内去重，抓不到跨 Taxid 的完全重复；本脚本把这类存量
全部列出来，供决定是否做序列级去重。

判定
----
  · 序列指纹 = md5(uppercase(去空白序列))，完全一致才算重复（不做 ANI 近似）。
  · 保留建议优先级（仅建议，不写数据）：
      Release_Date 新 > RefSeq > Complete > 长 > Accession
    说明：不能无脑优先 RefSeq——实测 168 个重复组横跨新旧 TaxID，
    若保留旧名 RefSeq 会丢掉 48 个较新的 Species_ICTV 标签。

用法
----
  python3 audit_ref_sequence_duplicates.py \
      --info Plant_Virus_Ref.Info.tsv --fasta Plant_Virus_Ref.fasta \
      --out-dir /tmp/ref_dup_audit

输出
----
  ref_sequence_duplicates.tsv   每组一行（keeper + 被重复的 accession/taxid/species）
  ref_sequence_duplicates.md    汇总与 Top 示例
  控制台                         记录数 / 去重后记录数 / TaxID / 标签
"""

import argparse
import collections
import csv
import datetime
import hashlib
import os
import re

REFSEQ_RE = re.compile(r"^(NC_|NZ_|AC_)")
MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
     "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}


def s(v):
    return (v or "").strip() if isinstance(v, str) else ("" if v is None else str(v).strip())


def parse_date(v):
    v = s(v)
    if not v:
        return datetime.date.min
    try:
        if len(v) >= 10 and v[4:5] == "-" and v[:4].isdigit():
            return datetime.date.fromisoformat(v[:10])
        d, mon, y = v.split("-")[:3]
        y = int(y)
        y = 2000 + y if y < 100 else y
        return datetime.date(y, MONTHS[mon.upper()], int(d))
    except Exception:
        return datetime.date.min


def read_fasta(path):
    seqs, name, buf = {}, None, []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line.startswith(">"):
                if name:
                    seqs[name] = "".join(buf).upper()
                name = line[1:].split()[0]
                buf = []
            elif line:
                buf.append(line)
    if name:
        seqs[name] = "".join(buf).upper()
    return seqs


def read_rows(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def main():
    ap = argparse.ArgumentParser(description="Ref 完全同序列冗余审计（只读）")
    ap.add_argument("--info", required=True)
    ap.add_argument("--fasta", required=True)
    ap.add_argument("--out-dir", default="/tmp/ref_dup_audit")
    args = ap.parse_args()

    rows = read_rows(args.info)
    seqs = read_fasta(args.fasta)
    by_acc = {s(r.get("Accession")): r for r in rows}

    groups = collections.defaultdict(list)
    for acc in seqs:
        groups[hashlib.md5(seqs[acc].encode()).hexdigest()].append(acc)
    dups = [sorted(v) for v in groups.values() if len(v) > 1]

    def rank(acc):
        r = by_acc.get(acc, {})
        refseq = 0 if REFSEQ_RE.match(acc) else 1
        complete = 0 if s(r.get("Category")).endswith("Complete") else 1
        return (-parse_date(r.get("Release_Date")).toordinal(),
                refseq, complete, -len(seqs.get(acc, "")), acc)

    detail = []
    removed = set()
    taxids_before = {s(r.get("Taxid")) for r in rows if s(r.get("Taxid"))}
    labels_before = {s(r.get("Species_ICTV")) for r in rows if s(r.get("Species_ICTV"))}

    for i, g in enumerate(dups, 1):
        keeper = sorted(g, key=rank)[0]
        drop = [a for a in g if a != keeper]
        removed.update(drop)
        kr = by_acc.get(keeper, {})
        detail.append({
            "group": i,
            "n": len(g),
            "seq_len": len(seqs.get(keeper, "")),
            "keeper": keeper,
            "keeper_taxid": s(kr.get("Taxid")),
            "keeper_species": s(kr.get("Species_ICTV")),
            "keeper_type": s(kr.get("Sequence_Type")),
            "keeper_release": s(kr.get("Release_Date")),
            "dropped": ",".join(drop),
            "dropped_taxids": ",".join(sorted({s(by_acc.get(a, {}).get("Taxid")) for a in drop})),
            "dropped_species": ",".join(sorted({s(by_acc.get(a, {}).get("Species_ICTV")) for a in drop})),
        })

    kept = [r for r in rows if s(r.get("Accession")) not in removed]
    taxids_after = {s(r.get("Taxid")) for r in kept if s(r.get("Taxid"))}
    labels_after = {s(r.get("Species_ICTV")) for r in kept if s(r.get("Species_ICTV"))}

    os.makedirs(args.out_dir, exist_ok=True)
    tsv = os.path.join(args.out_dir, "ref_sequence_duplicates.tsv")
    with open(tsv, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, delimiter="\t", fieldnames=list(detail[0].keys()) if detail else ["group"])
        w.writeheader()
        w.writerows(detail)

    refseq_pairs = sum(1 for d in detail
                       if REFSEQ_RE.match(d["keeper"])
                       and any(not REFSEQ_RE.match(a) for a in d["dropped"].split(",")))
    cross_tax = sum(1 for d in detail if d["dropped_taxids"] and d["keeper_taxid"] not in d["dropped_taxids"].split(","))
    md = os.path.join(args.out_dir, "ref_sequence_duplicates.md")
    with open(md, "w", encoding="utf-8") as f:
        f.write("# Ref 完全同序列冗余审计\n\n")
        f.write(f"- 输入：`{os.path.basename(args.info)}` / `{os.path.basename(args.fasta)}`\n")
        f.write(f"- 记录数：{len(rows):,}\n")
        f.write(f"- 完全重复组：{len(detail):,}；冗余记录：{len(removed):,}\n")
        f.write(f"- 去重后记录数：{len(kept):,}\n")
        f.write(f"- TaxID：{len(taxids_before):,} → {len(taxids_after):,}（跨 TaxID 重复组 {cross_tax}）\n")
        f.write(f"- Species_ICTV 标签：{len(labels_before):,} → {len(labels_after):,}\n")
        f.write(f"- RefSeq+GenBank 双份组：{refseq_pairs:,}\n\n")
        f.write("## 冗余量最大的物种\n\n")
        cnt = collections.Counter()
        for d in detail:
            for sp in (d["keeper_species"] + "," + d["dropped_species"]).split(","):
                if sp:
                    cnt[sp] += 1
        for sp, n in cnt.most_common(12):
            f.write(f"- {sp}: {n} 组\n")
        f.write("\n## 前 15 组明细\n\n")
        f.write("| 组 | n | 保留 | 丢弃 | TaxID | 物种 |\n|---:|---:|---|---|---|---|\n")
        for d in detail[:15]:
            f.write(f"| {d['group']} | {d['n']} | {d['keeper']} | {d['dropped']} | "
                    f"{d['keeper_taxid']} / {d['dropped_taxids']} | "
                    f"{d['keeper_species']} / {d['dropped_species']} |\n")

    print(f"records {len(rows):,}")
    print(f"exact duplicate groups {len(detail):,}; redundant records {len(removed):,}")
    print(f"records after exact dedup {len(kept):,}")
    print(f"taxids {len(taxids_before):,} -> {len(taxids_after):,} (cross-taxid groups {cross_tax})")
    print(f"species labels {len(labels_before):,} -> {len(labels_after):,}")
    print(f"report {md}")
    print(f"detail {tsv}")


if __name__ == "__main__":
    main()
