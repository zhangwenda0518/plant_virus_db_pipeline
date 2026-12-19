#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
scripts/normalize_species_basename.py

把物种基表里「分离株/地名/宿主标签冒充物种」的 ictv_name 归并或改名，
并同步序列表里指向这些旧名的 Species_ICTV / Species_Canonical 字段。

背景
----
data/site/species_crosswalk.tsv 的 ictv_name 里混进了一批 GenBank 分离株级记录，
它们把分离株、采样地、甚至宿主植物写进了名字：

    Ageratum Yellow vein China virus - OX1
    Chilli leaf curl Ahmedabad virus-India [India/Ahmedabad/2014]
    Gossypium mustelinum symptomless alphasatellite [Gossypium lobatum]
    Gossypium mustelinum symptomless alphasatellite [Gossypium gossypioides]
    Gossypium mustelinum symptomless alphasatellite [Gossypium latifolium]

最后三条是同一株 alphasatellite 在三种棉花上的记录，被记成了三个物种。

为什么必须在基表层修
--------------------
audit_coverage.py 的 add_alias() 会把每个 ictv_name 注册成自己的别名，
所以查询旧名时永远先命中旧名本身，在 alias 层加映射无法覆盖。归并只能发生在基表。

三类处理
--------
1. **merge**：剥掉标签后的名字已是基表里的另一个物种 → 把 taxid / ncbi_names /
   标记并过去，删除旧条目。
2. **rename**：剥标签后是基表里不存在的名字（ICTV 尚未正式命名的暂定种，
   形如 "Cucurbita pepo begomovirus"）→ 只改名，**仍然留在物种分母里**。
   是否把它们移出分母是口径决定，不在本脚本范围。
3. **merge_after_rename**：改名后与另一条撞成同名 → 合并成一条。

链式解析
--------
第一版实测撞到过 A -> B 而 B 自己又要改成 C 的情形
（"Chilli leaf curl Ahmedabad virus-India [India:Ahmadabad:2014]" 指向的中间名
本身会被剥成 Begomovirus capsiahmedbadense）。若不解析到底，A 就会指向一个
在最终基表里已不存在的名字。resolve_chain() 沿转换关系走到不动点，并把
A 直接归到 C。

匹配规则的教训
--------------
第一版想用 ``(?i)`` 加 ``virus-`` 接大写字母一并把 ``virus-India`` 这种紧连地名也
拓进来。错的：``re.I`` 会把字符类 ``[A-Z]`` 变成任意大小写，于是
``virus-like`` / ``virus-associated`` / ``viroid-like`` / ``Begomovirus-associated``
全部命中，85 条合法名被当成脏名，其中包括 ``Barley yellow dwarf virus-BEL``
这种有意义的株系后缀。紧连地名改为显式清单 COMPACT_TAGGED，宁可漏不可错。

用法
----
    python scripts/normalize_species_basename.py                 # dry-run，只出报告
    python scripts/normalize_species_basename.py --apply         # 写回（自动备份）
    python scripts/normalize_species_basename.py --apply --sync-tables

输出
----
    analysis/basename_normalize/plan.tsv     每条改动的 old -> new / action
    analysis/basename_normalize/report.json  三类计数、物种数变化、序列表影响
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

# 带方括号，或被 " - " 分隔的尾注，说明名字里混了分离株/地名/宿主
TAG_RE = re.compile(r"[\[\]]|\s+[-\u2013\u2014]\s+")

# 紧连地名后缀的显式清单。只放实测确认过的条目，不做通配。
COMPACT_TAGGED = {
    "Chilli leaf curl Ahmedabad virus-India",
    "Chilli leaf curl Bijnour virus-India",
    "Chilli leaf curl Multan virus-India",
    "Croton yellow vein mosaic virus-India",
    "Pepper leaf curl Bangladesh virus-India",
    "Tomato leaf curl Joydebpur virus-India",
    "Tomato leaf curl Karnataka virus-India",
}

DASH_TAIL_RE = re.compile(r"\s+[-\u2013\u2014]\s+\S.*$")
BRACKET_RE = re.compile(r"\[[^\]]*\]")
TRAIL_DASH_RE = re.compile(r"\s*[-\u2013\u2014]\s*$")
DANGLING_HYPHEN_RE = re.compile(r"-(?=\s)")
COMPACT_SUFFIX_RE = re.compile(r"-(?:India|China|Pakistan|Bangladesh)$", re.I)
WS_RE = re.compile(r"\s+")


def is_tagged(name: str) -> bool:
    return bool(TAG_RE.search(name or "")) or (name or "") in COMPACT_TAGGED


def strip_tags(name: str) -> str:
    raw = name or ""
    b = DASH_TAIL_RE.sub("", raw)
    b = BRACKET_RE.sub("", b)
    b = DANGLING_HYPHEN_RE.sub("", b)
    b = TRAIL_DASH_RE.sub("", b)
    b = WS_RE.sub(" ", b).strip(" -")
    if raw in COMPACT_TAGGED:
        b = COMPACT_SUFFIX_RE.sub("", b).strip()
    return b


def split_names(blob: str) -> list[str]:
    out = []
    for part in re.split(r"[;\uff1b,\uff0c\u3001/|]", blob or ""):
        p = part.strip()
        if p:
            out.append(p)
    return out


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


def backup(path: Path, stamp: str) -> Path:
    dst = path.with_name(f"{path.name}.bak_basename_{stamp}")
    shutil.copy2(path, dst)
    return dst


def strip_to_fixpoint(name: str) -> str:
    """反复剥到不再变。应对二次脏名：
    "Chilli leaf curl Multan virus-India [India:Guntur:2009]" 一次剥完得到
    "Chilli leaf curl Multan virus-India"，仍带 -India，需要再剥一次。
    合法物种名 is_tagged 为 False，不会被影响。
    """
    seen = set()
    while is_tagged(name) and name not in seen:
        seen.add(name)
        nxt = strip_tags(name)
        if nxt == name:
            break
        name = nxt
    return name


def resolve_chain(transition: dict[str, str]) -> dict[str, str]:
    """沿转换关系走到不动点，避免 A->B 而 B->C 时留下悬空目标。"""
    def walk(name: str) -> str:
        seen = set()
        while name in transition and name not in seen:
            seen.add(name)
            name = transition[name]
        return name
    return {k: walk(k) for k in transition}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="写回（默认只 dry-run）")
    ap.add_argument("--sync-tables", action="store_true",
                    help="同时改 Plant_Virus_Full/Ref.Info.tsv 的物种字段")
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    cw_fields, cw_rows = read_tsv(CROSSWALK)
    for col in ("merged_from", "name_note"):
        if col not in cw_fields:
            cw_fields.append(col)

    by_name = {(r.get("ictv_name") or "").strip(): r for r in cw_rows}
    names = set(by_name)

    owner: dict[str, set[str]] = defaultdict(set)
    for r in cw_rows:
        sp = (r.get("ictv_name") or "").strip()
        if not sp:
            continue
        owner[sp.lower()].add(sp)
        for nm in split_names(r.get("ncbi_names") or ""):
            owner[nm.lower()].add(sp)
    if NAME_MAPPING.exists():
        for r in csv.DictReader(open(NAME_MAPPING, encoding="utf-8"), delimiter="\t"):
            sp = (r.get("ICTV_Name") or "").strip()
            if sp not in names:
                continue
            for k in ("Lookup_Key", "Common_Name", "Abbreviation"):
                v = (r.get(k) or "").strip()
                if v:
                    owner[v.lower()].add(sp)

    dirty = sorted(n for n in names if is_tagged(n))

    # 第一轮：每条脏名的直接去向
    raw_target: dict[str, str] = {}
    for old in dirty:
        base = strip_tags(old)
        cands = {s for probe in (old, base)
                 for s in owner.get(probe.lower(), ()) if s != old}
        raw_target[old] = cands.pop() if len(cands) == 1 else base

    # 第二轮：解析链式（A->B 而 B->C 时 A 直接到 C），并剥到不动点
    resolved = {k: strip_to_fixpoint(v) for k, v in resolve_chain(raw_target).items()}

    # 第三轮：确定 action，并对同目标去重
    survivors = names - set(dirty)
    plan = []
    claimed: dict[str, str] = {}
    for old in sorted(resolved):
        target = resolved[old]
        if target in survivors:
            action = "merge"
        elif target in claimed:
            # 两个暂定种改名后撞成同名
            action = "merge_after_rename"
            target = claimed[target]
        else:
            action = "rename"
            claimed.setdefault(target, target)
        plan.append({"old": old, "new": target, "action": action,
                     "base": strip_tags(old)})

    final_names = survivors | {p["new"] for p in plan if p["action"] == "rename"}
    dangling = [p for p in plan if p["new"] not in final_names]
    if dangling:
        print(f"[warn] {len(dangling)} 条目标仍不在最终基表里：")
        for p in dangling[:10]:
            print("   ", p["old"], "->", p["new"])

    print(f"待处理 {len(plan)} 条；基表 {len(names)} -> {len(final_names)} 个物种 "
          f"（{len(final_names) - len(names):+d}）")
    for action in ("merge", "merge_after_rename", "rename"):
        sub = [p for p in plan if p["action"] == action]
        print(f"\n=== {action} ({len(sub)}) ===")
        for p in sub:
            print(f"  {p['old'][:62]:64s} -> {p['new'][:44]}")

    table_hits = {}
    old_set = set(dirty)
    for label, path in (("full", FULL_INFO), ("ref", REF_INFO)):
        if not path.exists():
            continue
        _, rows = read_tsv(path)
        hits = defaultdict(int)
        for r in rows:
            for col in ("Species_ICTV", "Species_Canonical"):
                v = (r.get(col) or "").strip()
                if v in old_set:
                    hits[f"{col}:{v}"] += 1
        table_hits[label] = {"rows": len(rows), "hit_fields": len(hits),
                             "hit_rows": sum(hits.values())}
    print("\n=== 序列表影响 ===")
    for k, v in table_hits.items():
        print(f"  {k}: {v['rows']} 行，命中字段 {v['hit_fields']} 个，"
              f"需改记录 {v['hit_rows']} 条")

    plan_path = args.out / "plan.tsv"
    with open(plan_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["old", "new", "action", "base"],
                           delimiter="\t")
        w.writeheader()
        w.writerows(plan)

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "species_before": len(names),
        "species_after": len(final_names),
        "species_delta": len(final_names) - len(names),
        "counts": {a: sum(1 for p in plan if p["action"] == a)
                   for a in ("merge", "merge_after_rename", "rename")},
        "tables": table_hits,
        "note": ("rename 的条目仍留在物种基表与分母里；暂定种是否计入覆盖率分母"
                 "是口径决定，不在本脚本处理范围。"),
    }
    (args.out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[write] {plan_path.relative_to(ROOT)}")

    if not args.apply:
        print("\n[dry-run] 未改动任何文件；加 --apply 写回（自动备份）")
        return 0

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    print("\n[backup]")
    for path in (CROSSWALK, FULL_INFO, REF_INFO):
        if path.exists():
            print("   ", backup(path, stamp).relative_to(ROOT))

    merge_into = {p["old"]: p["new"] for p in plan
                  if p["action"] in ("merge", "merge_after_rename")}
    rename_map = {p["old"]: p["new"] for p in plan if p["action"] == "rename"}

    for old, new in merge_into.items():
        src = by_name.get(old)
        dst = by_name.get(new)
        if src is None or dst is None:
            continue
        dst_tax = set(split_names(dst.get("taxids") or ""))
        dst_tax |= set(split_names(src.get("taxids") or ""))
        dst["taxids"] = ";".join(sorted(dst_tax))
        dst_names = split_names(dst.get("ncbi_names") or "")
        for e in split_names(src.get("ncbi_names") or "") + [old]:
            if e and e not in dst_names:
                dst_names.append(e)
        dst["ncbi_names"] = ";".join(dst_names)
        for col in ("ref_records", "ref_complete"):
            try:
                dst[col] = str(int(float(dst.get(col) or 0))
                               + int(float(src.get(col) or 0)))
            except (TypeError, ValueError):
                pass
        for col in ("in_primer_taxonomy", "in_vector_db", "in_photo_db",
                    "in_symptom_db", "primers_count"):
            try:
                dst[col] = str(max(int(float(dst.get(col) or 0)),
                                   int(float(src.get(col) or 0))))
            except (TypeError, ValueError):
                pass
        prev = dst.get("merged_from") or ""
        dst["merged_from"] = ";".join(x for x in (prev, old) if x)

    for old, new in rename_map.items():
        row = by_name.get(old)
        if row is None:
            continue
        row["ictv_name"] = new
        row["name_note"] = f"stripped tags from: {old}"

    out_rows = [r for r in cw_rows
                if (r.get("ictv_name") or "").strip() not in merge_into]
    write_tsv_atomic(CROSSWALK, cw_fields, out_rows)
    print(f"[write] {CROSSWALK.relative_to(ROOT)} ({len(out_rows)} 行)")

    if args.sync_tables:
        rename_all = {**merge_into, **rename_map}
        for path in (FULL_INFO, REF_INFO):
            if not path.exists():
                continue
            fields, rows = read_tsv(path)
            n = 0
            for r in rows:
                for col in ("Species_ICTV", "Species_Canonical"):
                    v = (r.get(col) or "").strip()
                    if v in rename_all:
                        r[col] = rename_all[v]
                        n += 1
            write_tsv_atomic(path, fields, rows)
            print(f"[write] {path.relative_to(ROOT)} 改了 {n} 个字段")

    print("\n完成。请重跑审计核对：")
    print("  python src/tools/coverage_audit/audit_coverage.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
