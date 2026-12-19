#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
scripts/reconcile_species_references.py

处理上一轮基表清洗留下的两类尾巴：

1. **基表里非双名、但有唯一正式双名归属的条目**
   这些条目自己不是 ICTV 双名（如 `Dahlia common mosaic virus`），但作为 ncbi_name
   挂在某个正式物种（`Caulimovirus tessellodahliae`）上，等于同一个病毒占了两个物种位。
   上一轮 `normalize_species_basename.py` 的规则是「候选唯一才归并」，这里候选有两个
   （自身 + 双名），于是被降级成 rename，没收干净。

2. **序列表里 Species_ICTV 不在基表的孤儿记录**
   例如 `East African cassava mosaic virus-[Uganda1]`（3 条，host=cassava），
   剥标签后是 `East African cassava mosaic virus`，可归并到 `Begomovirus manihotisafricaense`。

另有一类必须剔除而不是归并：
   `Brevicoryne brassicae virus - UK`（QP747006.1, taxid 436447）
   它的 GenBank_Title 是 "CIRCULAR RNA ENCODING CHIMERIC ANTIGEN RECEPTORS TARGETING
   BCMA"，一条专利 CAR-T 序列，Accession 是专利号格式，Host 为空。
   这类只能进 EXCLUDE 显式清单，靠规则判断不可靠。

用法
----
    python scripts/reconcile_species_references.py            # dry-run
    python scripts/reconcile_species_references.py --apply    # 写回（自动备份）
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "site"
CROSSWALK = DATA / "species_crosswalk.tsv"
NAME_MAPPING = DATA / "name_mapping.tsv"
FULL_INFO = DATA / "Plant_Virus_Full.Info.tsv"
REF_INFO = DATA / "Plant_Virus_Ref.Info.tsv"
OUT_DIR = ROOT / "analysis" / "basename_normalize"

# ICTV 双名：属词以 virus/viroid/satellite 结尾，种加词全小写
BINOMIAL = re.compile(r"^[A-Z][A-Za-z]*(?:virus|viroid|satellite)\s+[a-z][a-z0-9\-]*$")
TAG_RE = re.compile(r"[\[\]]|\s+[-\u2013\u2014]\s+")
DASH_TAIL_RE = re.compile(r"\s+[-\u2013\u2014]\s+\S.*$")
BRACKET_RE = re.compile(r"\[[^\]]*\]")
DANGLING_HYPHEN_RE = re.compile(r"-(?=\s)")
TRAIL_DASH_RE = re.compile(r"\s*[-\u2013\u2014]\s*$")
WS_RE = re.compile(r"\s+")

# 历史归并映射（幂等）：旧非双名 -> 正式双名。
# 基表里已经删掉了这 5 个条目，所以重跑脚本时 merge_base 是空的，
# 但序列表里可能仍有旧名，必须靠这张常量表同步。
HISTORICAL_MERGES = {
    "Chilli leaf curl Multan virus": "Begomovirus chillicapsici",
    "Dahlia common mosaic virus": "Caulimovirus tessellodahliae",
    "Desert rose mottle virus": "Potexvirus ecsadenii",
    "Mercurialis secovirus 1": "Mersevirus mercurialis",
    "Tomato leaf curl Karnataka virus": "Begomovirus solanumkarnatakaense",
}

# 显式剔除：序列表里不属于植物病毒库的记录（专利 / 非病毒 / 明显污染）
EXCLUDE = {
    "Brevicoryne brassicae virus - UK": (
        "QP747006.1 的 GenBank_Title 是 'CIRCULAR RNA ENCODING CHIMERIC ANTIGEN "
        "RECEPTORS TARGETING BCMA'，专利 CAR-T 序列，Host 为空"
    ),
}


def strip_tags(name: str) -> str:
    b = DASH_TAIL_RE.sub("", name or "")
    b = BRACKET_RE.sub("", b)
    b = DANGLING_HYPHEN_RE.sub("", b)
    b = TRAIL_DASH_RE.sub("", b)
    return WS_RE.sub(" ", b).strip(" -")


def split_names(blob: str) -> list[str]:
    return [p.strip() for p in re.split(r"[;\uff1b,\uff0c\u3001/|]", blob or "")
            if p.strip()]


def read_tsv(path: Path):
    with open(path, encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        rows = list(rd)
        return list(rd.fieldnames or []), rows


def write_tsv_atomic(path: Path, fieldnames: list[str], rows: list[dict]):
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, delimiter="\t",
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    args = ap.parse_args()

    cw_fields, cw_rows = read_tsv(CROSSWALK)
    by_name = {(r.get("ictv_name") or "").strip(): r for r in cw_rows}

    # 别名归属表：只让正式双名物种当归属方。
    # 必须同时吃 crosswalk 的 ncbi_names 与 name_mapping 的 Lookup_Key/Common_Name/
    # Abbreviation——只读 crosswalk 会漏掉 Dahlia common mosaic virus 这类
    # 只在 name_mapping 里挂到 Caulimovirus tessellodahliae 的名字。
    alias_owner: dict[str, set[str]] = defaultdict(set)
    for r in cw_rows:
        sp = (r.get("ictv_name") or "").strip()
        if not sp or not BINOMIAL.match(sp):
            continue
        alias_owner[sp.lower()].add(sp)
        for nm in split_names(r.get("ncbi_names") or ""):
            alias_owner[nm.lower()].add(sp)
    if NAME_MAPPING.exists():
        for r in csv.DictReader(open(NAME_MAPPING, encoding="utf-8"), delimiter="\t"):
            sp = (r.get("ICTV_Name") or "").strip()
            if sp not in by_name or not BINOMIAL.match(sp):
                continue
            for k in ("Lookup_Key", "Common_Name", "Abbreviation"):
                v = (r.get(k) or "").strip()
                if v:
                    alias_owner[v.lower()].add(sp)

    # ---- 1. 基表：非双名且能归到唯一双名 ----
    merge_base = []
    for sp in list(by_name):
        if not sp or BINOMIAL.match(sp):
            continue
        cands = {s for s in alias_owner.get(sp.lower(), ()) if s != sp}
        if len(cands) == 1:
            merge_base.append((sp, cands.pop()))
    print(f"=== 基表可归并（非双名 -> 正式双名）：{len(merge_base)} ===")
    for old, new in merge_base:
        print(f"  {old[:52]:54s} -> {new}")

    # ---- 2. 序列表孤儿 ----
    base_names = set(by_name)
    plans = {FULL_INFO: [], REF_INFO: []}
    for path in (FULL_INFO, REF_INFO):
        if not path.exists():
            continue
        _, rows = read_tsv(path)
        for i, r in enumerate(rows):
            v = (r.get("Species_ICTV") or "").strip()
            if not v or v in base_names:
                continue
            if v in EXCLUDE:
                plans[path].append((i, v, "", "exclude"))
                continue
            if not TAG_RE.search(v):
                continue
            base = strip_tags(v)
            cands = {s for p in (v, base) for s in alias_owner.get(p.lower(), ())}
            if len(cands) == 1:
                plans[path].append((i, v, cands.pop(), "merge"))
            elif base in base_names:
                plans[path].append((i, v, base, "merge"))
            else:
                plans[path].append((i, v, "", "unresolved"))

    print("\n=== 序列表孤儿 ===")
    for path, items in plans.items():
        if not items:
            continue
        tag = "Full" if path is FULL_INFO else "Ref"
        from collections import Counter
        c = Counter(a for _, _, _, a in items)
        print(f"  {tag}: {dict(c)}")
        seen = set()
        for _, v, new, action in items:
            key = (v, action, new)
            if key in seen:
                continue
            seen.add(key)
            print(f"    [{action:10s}] {v[:52]:54s} -> {new or '(剔除)'}")

    if not args.apply:
        print("\n[dry-run] 未改动文件")
        return 0

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    for path in (CROSSWALK, FULL_INFO, REF_INFO):
        if path.exists():
            shutil.copy2(path, path.with_name(f"{path.name}.bak_recon_{stamp}"))
    print(f"\n[backup] *.bak_recon_{stamp}")

    # 基表归并
    for old, new in merge_base:
        src, dst = by_name.get(old), by_name.get(new)
        if src is None or dst is None:
            continue
        dst_tax = set(split_names(dst.get("taxids") or "")) | set(split_names(src.get("taxids") or ""))
        dst["taxids"] = ";".join(sorted(dst_tax))
        names = split_names(dst.get("ncbi_names") or "")
        for e in split_names(src.get("ncbi_names") or "") + [old]:
            if e and e not in names:
                names.append(e)
        dst["ncbi_names"] = ";".join(names)
        for col in ("ref_records", "ref_complete"):
            try:
                dst[col] = str(int(float(dst.get(col) or 0)) + int(float(src.get(col) or 0)))
            except (TypeError, ValueError):
                pass
        for col in ("in_primer_taxonomy", "in_vector_db", "in_photo_db",
                    "in_symptom_db", "primers_count"):
            try:
                dst[col] = str(max(int(float(dst.get(col) or 0)), int(float(src.get(col) or 0))))
            except (TypeError, ValueError):
                pass
        prev = dst.get("merged_from") or ""
        dst["merged_from"] = ";".join(x for x in (prev, old) if x)

    drop = {old for old, _ in merge_base}
    out_rows = [r for r in cw_rows if (r.get("ictv_name") or "").strip() not in drop]
    write_tsv_atomic(CROSSWALK, cw_fields, out_rows)
    print(f"[write] {CROSSWALK.relative_to(ROOT)} ({len(out_rows)} 行)")

    # 序列表
    for path in (FULL_INFO, REF_INFO):
        if not path.exists():
            continue
        items = plans.get(path, [])
        fields, rows = read_tsv(path)
        drop_idx = set()
        changed = 0
        for i, v, new, action in items:
            if action == "exclude":
                drop_idx.add(i)
            elif action == "merge" and new:
                rows[i]["Species_ICTV"] = new
                changed += 1
        # 基表归并的那几条也要同步：它们原本在基表，所以没被当成孤儿，
        # 但归并后旧名已不存在，序列表必须跟着改（Dahlia common mosaic virus 有 29 条）。
        # 这一段不受 items 是否为空影响，否则第二次跑时就漏掉了。
        base_map = {**HISTORICAL_MERGES, **dict(merge_base)}
        for r in rows:
            v = (r.get("Species_ICTV") or "").strip()
            if v in base_map:
                r["Species_ICTV"] = base_map[v]
                changed += 1
        if not (changed or drop_idx):
            print(f"[skip] {path.relative_to(ROOT)} 无改动")
            continue
        kept = [r for i, r in enumerate(rows) if i not in drop_idx]
        write_tsv_atomic(path, fields, kept)
        print(f"[write] {path.relative_to(ROOT)} 改 {changed} 条，剔除 {len(drop_idx)} 条，"
              f"剩 {len(kept)} 行")

    print("\n完成。请重跑审计核对：")
    print("  python src/tools/coverage_audit/audit_coverage.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
