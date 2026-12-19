#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R3_repair_geo_country.py — Geo_Location → 国家/属地/州省归一（只增列）

背景
----
`Plant_Virus_Full.Info.tsv` 只有 NCBI 原始 `Geo_Location`，下游多处直接
`split(":")[0]` 当国家，导致：
  - `USA: California` 被当成 USA（可接受），但 `California`/`Yunnan` 单独出现时
    会被当成国家；
  - Turkey / South Korea / Iran / Russia / Cote d'Ivoire 等别名没有归一；
  - Reunion / Puerto Rico / West Bank 等属地被当成主权国家；
  - `USA` 列实际是州缩写（CA/FL/…），不是国家；
  - 30,015 条 Geo_Location 为空（NCBI 原始记录无 /country），无法凭空补。

本脚本在 `Geo_Location` 右侧新增 5 列（原列一律不动）：
  Country              标准国家显示名（属地映射到主权国）
  Country_ISO3         ISO 3166-1 alpha-3
  Country_Subdivision  州/省/属地/历史名（country-only 为空）
  Country_Source       geo / geo_alias / geo_comma / subdivision / territory /
                       historical / usa_state / missing / non_country / unresolved
  Geo_Level            country / country_subdivision / subdivision / territory /
                       historical / missing / non_country / unresolved

空 Geo_Location 记为 `Country_Source=missing`，不伪造国家；同时输出
`reports/geo_country_missing_*.tsv` 供人工补录。

用法
----
  python R3_repair_geo_country.py                 # 干跑（默认 Full 层）
  python R3_repair_geo_country.py --apply         # 备份后写盘
  python R3_repair_geo_country.py --files Plant_Virus_Ref.Info.tsv --apply
  python R3_repair_geo_country.py --all-layers --apply
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from datetime import datetime

import polars as pl

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))
from country_normalize import CountryNormalizer, DEFAULT_ALIASES  # noqa: E402

DEFAULT_DATA_DIR = os.path.join(HERE, "..", "..", "..", "data", "site")
DEFAULT_FILES = ["Plant_Virus_Full.Info.tsv"]
ALL_LAYERS = [
    "Plant_Virus_Full.Info.tsv",
    "Plant_Virus_Ref.Info.tsv",
    "Plant_Virus_Ref.nr.Info.tsv",
    "Plant_Virus_Ref.species_rep.Info.tsv",
    "Plant_Virus.complete_ref_info.tsv",
]

NEW_COLUMNS = [
    "Country",
    "Country_ISO3",
    "Country_Subdivision",
    "Country_Source",
    "Geo_Level",
]


def _backup_path(path: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = f"{path}.bak.{stamp}"
    n = 1
    while os.path.exists(candidate):
        candidate = f"{path}.bak.{stamp}_{n}"
        n += 1
    return candidate


def _read_column(path: str, column: str):
    with open(path, "r", encoding="utf-8", newline="") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        if column not in header:
            return header, None
        idx = header.index(column)
        out = []
        for line in fh:
            fields = line.rstrip("\r\n").split("\t")
            out.append(fields[idx] if idx < len(fields) else "")
    return header, out


def compute(df: pl.DataFrame, normalizer: CountryNormalizer):
    cols = {name: [] for name in NEW_COLUMNS}
    for row in df.iter_rows(named=True):
        r = normalizer.normalize(row.get("Geo_Location") or "", row.get("USA") or "")
        for name in NEW_COLUMNS:
            cols[name].append(r.get(name, ""))
    return cols


def write_with_columns(path: str, values: dict, anchor: str = "Geo_Location") -> None:
    """在 anchor 右侧新增/替换列；其余字节原样保留，原子写盘。"""
    with open(path, "r", encoding="utf-8", newline="") as fh:
        lines = fh.readlines()
    if not lines:
        raise SystemExit(f"空文件: {path}")
    header_line = lines[0]
    header_body = header_line.rstrip("\r\n")
    header_ending = header_line[len(header_body):]
    header = header_body.split("\t")
    if anchor not in header:
        raise SystemExit(f"未找到锚点列 {anchor}: {path}")
    anchor_idx = header.index(anchor)
    data_lines = lines[1:]
    if len(data_lines) != len(next(iter(values.values()))):
        raise SystemExit(f"行数不一致: {path}")

    existing = {name: header.index(name) for name in values if name in header}
    to_insert = [name for name in values if name not in header]
    new_header = list(header)
    insert_at = anchor_idx + 1
    for name in to_insert:
        new_header.insert(insert_at, name)
        insert_at += 1

    fd, tmp = tempfile.mkstemp(prefix=".r3_country_", suffix=".tsv", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as out:
            out.write("\t".join(new_header) + header_ending)
            for i, line in enumerate(data_lines):
                body = line.rstrip("\r\n")
                ending = line[len(body):]
                fields = body.split("\t")
                if len(fields) != len(header):
                    raise SystemExit(
                        f"列数不一致: {path} 期望 {len(header)} 实际 {len(fields)}；"
                        f"行内容前 120 字符: {body[:120]!r}"
                    )
                for name, idx in existing.items():
                    fields[idx] = values[name][i]
                pos = anchor_idx + 1
                for name in to_insert:
                    fields.insert(pos, values[name][i])
                    pos += 1
                out.write("\t".join(fields) + ending)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def repair_file(path: str, apply: bool, report_dir: str, normalizer: CountryNormalizer):
    df = pl.read_csv(path, separator="\t", infer_schema_length=0)
    if "Geo_Location" not in df.columns:
        raise SystemExit(f"{path} 缺少 Geo_Location 列")
    cols = compute(df, normalizer)
    n = df.height

    sources = {}
    levels = {}
    for s in cols["Country_Source"]:
        sources[s] = sources.get(s, 0) + 1
    for s in cols["Geo_Level"]:
        levels[s] = levels.get(s, 0) + 1
    country_counts = {}
    for c in cols["Country"]:
        if c:
            country_counts[c] = country_counts.get(c, 0) + 1
    unresolved = {}
    for raw, c, src in zip(df["Geo_Location"].fill_null("").to_list(), cols["Country"], cols["Country_Source"]):
        if src in ("unresolved", "non_country") and raw:
            unresolved[raw] = unresolved.get(raw, 0) + 1

    print(f"\n== {os.path.basename(path)} ({n:,} 行) ==")
    print(f"   Country 非空: {sum(1 for c in cols['Country'] if c):,} "
          f"({sum(1 for c in cols['Country'] if c)/max(n,1):.1%})")
    print("   按 Source:")
    for k, v in sorted(sources.items(), key=lambda kv: -kv[1]):
        print(f"     {k:14s}: {v:,}")
    print("   按 Geo_Level:")
    for k, v in sorted(levels.items(), key=lambda kv: -kv[1]):
        print(f"     {k:20s}: {v:,}")
    print("   Top 15 国家:")
    for k, v in sorted(country_counts.items(), key=lambda kv: -kv[1])[:15]:
        print(f"     {k:24s}: {v:,}")
    if unresolved:
        print("   unresolved / non_country Top 10:")
        for k, v in sorted(unresolved.items(), key=lambda kv: -kv[1])[:10]:
            print(f"     {v:6d}  {k}")

    # 是否已有完全相同的列
    header, existing = _read_column(path, NEW_COLUMNS[0])
    already = False
    if existing is not None:
        already = all(
            _read_column(path, name)[1] == cols[name] for name in NEW_COLUMNS
        )

    if apply and not already:
        os.makedirs(report_dir, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        miss = []
        for i, row in enumerate(df.iter_rows(named=True)):
            if not cols["Country"][i]:
                miss.append({
                    "Accession": row.get("Accession", ""),
                    "Species_ICTV": row.get("Species_ICTV", ""),
                    "Geo_Location": row.get("Geo_Location", ""),
                    "USA": row.get("USA", ""),
                    "Country_Source": cols["Country_Source"][i],
                    "Geo_Level": cols["Geo_Level"][i],
                    "GenBank_Title": row.get("GenBank_Title", ""),
                })
        if miss:
            miss_path = os.path.join(report_dir, f"geo_country_missing_{os.path.basename(path)}_{stamp}.tsv")
            import csv
            with open(miss_path, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(
                    fh, delimiter="\t", fieldnames=list(miss[0].keys())
                )
                writer.writeheader()
                writer.writerows(miss)
            print(f"   缺失/未解析清单: {miss_path} ({len(miss):,} 行)")

        target = os.path.realpath(path)
        bak = _backup_path(target)
        shutil.copy2(target, bak)
        write_with_columns(target, cols)
        print(f"   备份: {bak}")
        print(f"   已写盘: {target}" + (f" (symlink: {path})" if target != os.path.abspath(path) else ""))
    elif apply:
        print("   国家列已是最新，跳过写盘")
    return sources, levels


def main() -> int:
    ap = argparse.ArgumentParser(description="Geo_Location → 国家/州省归一（只增列，默认干跑）")
    ap.add_argument("--data-dir", default=DEFAULT_DATA_DIR)
    ap.add_argument("--files", nargs="*", default=None)
    ap.add_argument("--all-layers", action="store_true", help="处理 Full + 4 个 Ref/派生层")
    ap.add_argument("--apply", action="store_true", help="写盘（先备份）")
    ap.add_argument("--aliases", default=DEFAULT_ALIASES, help="国家别名字典 TSV")
    ap.add_argument("--report-dir", default=os.path.join(HERE, "reports"))
    args = ap.parse_args()

    if args.files:
        paths = [f if os.path.isabs(f) else os.path.join(args.data_dir, f) for f in args.files]
    else:
        names = ALL_LAYERS if args.all_layers else DEFAULT_FILES
        paths = [os.path.join(args.data_dir, f) for f in names]

    normalizer = CountryNormalizer(args.aliases)
    missing = []
    for path in paths:
        if not os.path.exists(path):
            missing.append(path)
            continue
        repair_file(path, args.apply, args.report_dir, normalizer)
    if missing:
        print("\n-- 跳过（不存在）:")
        for p in missing:
            print(f"   {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
