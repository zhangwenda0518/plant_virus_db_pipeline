# -*- coding: utf-8 -*-
"""Detect overrides in data/overrides.json that no longer match the current data.

Three problems are reported:

  orphan     override key no longer resolves to one of the 5,098 plant-virus
             species (ICTV rename / merge), or resolves but has no matrix row.
  non_plant  override key points at a non-plant / out-of-scope name.
  stale      the ``was`` snapshot recorded in the override no longer matches the
             current matrix value for that dimension, i.e. upstream data has
             been repaired or changed since the override was written.

``stale`` is informational by default (exit 0) because it is the normal signal
that a curator should re-check the entry; ``--strict`` turns it into a failure
(the monthly pipeline uses --strict and only warns).

Exit codes: 0 clean, 1 orphan/non_plant (or stale with --strict), 2 file/JSON
or schema error.

Usage::

    python scripts/check_orphans.py
    python scripts/check_orphans.py --strict
    python scripts/check_orphans.py --matrix src/tools/coverage_audit/out/coverage_matrix.tsv \
        --overrides data/overrides.json
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = ROOT / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import apply_overrides as ao  # noqa: E402


def _was_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    return " ".join(str(value).splitlines()).strip()


def _check_stale(
    name: str,
    entry: Dict[str, Any],
    row: Dict[str, str],
    header_set: Set[str],
) -> Tuple[List[Tuple[str, str, str, str]], List[str]]:
    """Compare each dimension's ``was`` snapshot with the current row.

    A dimension that this override already applied (override_fields lists it and
    override_at equals the entry's at) is skipped: differing from ``was`` is the
    expected post-apply state, not staleness.
    """
    stale: List[Tuple[str, str, str, str]] = []
    unchecked: List[str] = []
    applied_dims = set(
        part.strip() for part in (row.get("override_fields") or "").split(",") if part.strip()
    )
    for dim in ao.DIMENSIONS:
        body = entry.get(dim)
        if not isinstance(body, dict):
            continue
        was = body.get("was")
        if not isinstance(was, dict) or not was:
            continue
        if dim in applied_dims and (row.get("override_at") or "") == (body.get("at") or ""):
            continue
        for column, expected in was.items():
            if column not in header_set:
                if column not in unchecked:
                    unchecked.append(str(column))
                continue
            current = (row.get(column) or "").strip()
            want = _was_text(expected)
            if current != want:
                stale.append((dim, str(column), want, current))
    return stale, unchecked


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="检查 data/overrides.json 中失联 / 过期 / 非植物的修正条目"
    )
    parser.add_argument("--matrix", default=str(ao.DEFAULT_MATRIX), help="coverage_matrix.tsv 路径")
    parser.add_argument("--overrides", default=str(ao.DEFAULT_OVERRIDES), help="overrides.json 路径")
    parser.add_argument("--strict", action="store_true", help="stale 也返回 1")
    args = parser.parse_args(argv)

    matrix_path = Path(args.matrix)
    overrides_path = Path(args.overrides)

    print("Overrides orphan check")
    print("  matrix   : %s" % matrix_path)
    print("  overrides: %s" % overrides_path)

    try:
        payload = ao.load_overrides(overrides_path)
    except ao.OverrideFileError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2

    errors = ao.validate_structure(payload)
    if errors:
        for message in errors:
            print("ERROR: %s" % message, file=sys.stderr)
        return 2

    if not matrix_path.exists():
        print("ERROR: matrix 不存在: %s" % matrix_path, file=sys.stderr)
        return 2
    try:
        header, rows = ao.read_matrix(matrix_path)
    except (OSError, csv.Error) as exc:
        print("ERROR: matrix 读取失败: %s (%s)" % (matrix_path, exc), file=sys.stderr)
        return 2
    if "ictv_name" not in header:
        print("ERROR: matrix 缺少 ictv_name 列: %s" % matrix_path, file=sys.stderr)
        return 2

    overrides: Dict[str, Any] = payload.get("overrides") or {}
    print("  matrix rows: %d" % len(rows))
    print("  override keys: %d" % len(overrides))
    if not overrides:
        print("  [ok] 没有 override 条目")
        return 0

    resolved, unresolved = ao.resolve_keys(overrides)
    nonplant = ao.nonplant_keys()
    header_set = set(header)
    exact, canonical_index = ao.build_row_index(rows)

    orphans: List[Tuple[str, str]] = []
    non_plants: List[str] = []
    stale: List[Tuple[str, str, str, str, str]] = []
    unchecked: List[str] = []

    for name in unresolved:
        if isinstance(name, str) and ao._key(name) in nonplant:
            non_plants.append(name)
        else:
            orphans.append(
                (name, "无法解析到当前 5,098 种植物病毒（可能已改名/合并）")
            )

    for name, canonical in resolved.items():
        idx = ao.match_row(name, canonical, exact, canonical_index)
        if idx is None:
            orphans.append(
                (name, "可解析为 %r，但矩阵中没有对应行" % canonical)
            )
            continue
        stale_rows, missing_columns = _check_stale(name, overrides[name], rows[idx], header_set)
        for dim, column, want, current in stale_rows:
            stale.append((name, dim, column, want, current))
        for column in missing_columns:
            if column not in unchecked:
                unchecked.append(column)

    print("  orphan: %d" % len(orphans))
    for name, reason in orphans:
        print("    [orphan] %r: %s" % (name, reason))
        print("             建议: 改成当前 ICTV 名（python scripts/plant_scope.py species 检索），或删除该条目")
    print("  non_plant: %d" % len(non_plants))
    for name in non_plants:
        print("    [non_plant] %r: 属于 nonplant_species.tsv，不在植物病毒 5,098 种范围内" % (name,))
        print("                建议: 删除该条目（植物范围之外不建修正层）")
    print("  stale: %d" % len(stale))
    for name, dim, column, want, current in stale:
        print(
            "    [stale] %r [%s] %s: was=%r now=%r"
            % (name, dim, column, want, current)
        )
        print("            建议: 复核；上游已修复则删除该维度，数据确有变化则更新 was")
    if unchecked:
        print("  unchecked was columns（矩阵中不存在，未比较）: " + ", ".join(sorted(unchecked)))

    if orphans or non_plants:
        print("  result: FAIL（orphan/non_plant 需要人工处理）")
        return 1
    if stale and args.strict:
        print("  result: FAIL（--strict: stale 视为失败）")
        return 1
    if stale:
        print("  result: OK（stale 仅提示；加 --strict 可升级为失败）")
    else:
        print("  result: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
