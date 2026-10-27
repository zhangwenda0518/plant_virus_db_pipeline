# -*- coding: utf-8 -*-
"""把 COVERAGE_REPORT.md 的两张表（§3 科级、§4 Top25）替换成 2026-10-27 重算值。

幂等：每次从 coverage_matrix.tsv / gap_priority.tsv 现算，按小节标题定位。
"""
from __future__ import annotations

import collections
import csv
import pathlib
import sys

REPORT = pathlib.Path("20.coverage_audit/out/COVERAGE_REPORT.md")
MATRIX = "20.coverage_audit/out/coverage_matrix.tsv"
GAP = "20.coverage_audit/out/gap_priority.tsv"

BOOL_COLS = ("has_vector", "has_dpv", "has_photo", "has_symptom")
COUNT_COLS = ("primers_count", "structure_proteins", "n_papers")

FAMILIES = [
    "Geminiviridae", "Potyviridae", "Betaflexiviridae", "Secoviridae",
    "Tolecusatellitidae", "Rhabdoviridae", "Solemoviridae", "Tombusviridae",
    "Caulimoviridae", "Partitiviridae", "Alphasatellitidae", "Closteroviridae",
    "Alphaflexiviridae", "Virgaviridae",
]


def yes(row: dict, col: str) -> bool:
    if col in COUNT_COLS:
        try:
            return int(float(row.get(col) or 0)) > 0
        except ValueError:
            return False
    return str(row.get(col, "")).strip() in ("1", "True", "true")


def family_table() -> list[str]:
    rows = list(csv.DictReader(open(MATRIX, encoding="utf-8"), delimiter="\t"))
    fam: dict[str, list[dict]] = collections.defaultdict(list)
    for r in rows:
        fam[(r.get("family") or "").strip() or "Unassigned"].append(r)

    def pct(rs: list[dict], col: str) -> str:
        return f"{round(100 * sum(1 for r in rs if yes(r, col)) / len(rs))}%"

    out = [
        "| Family | Species | Vector | Primer | Structure | DPV | Literature | Photo |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for f in FAMILIES + ["Unassigned"]:
        rs = fam.get(f) or []
        if not rs:
            out.append(f"| {f} | 0 | - | - | - | - | - | - |")
            continue
        cells = [pct(rs, c) for c in
                 ("has_vector", "primers_count", "structure_proteins", "has_dpv", "n_papers", "has_photo")]
        out.append(f"| {f} | {len(rs)} | " + " | ".join(cells) + " |")
    return out


def top_table() -> list[str]:
    gaps = list(csv.DictReader(open(GAP, encoding="utf-8"), delimiter="\t"))
    gaps.sort(key=lambda r: -float(r.get("priority_score") or 0))
    out = [
        "| Species | Full seqs | Hosts | Vector | Primers | Structures | DPV | Papers | Missing dims |",
        "|---|---:|---:|:--:|---:|---:|:--:|---:|---:|",
    ]
    for r in gaps[:25]:
        out.append("| {s} | {full} | {host} | {vec} | {pri} | {st} | {dpv} | {lit} | {miss} |".format(
            s=r["ictv_name"], full=r["n_full"], host=r["n_hosts_metadata"],
            vec=r["has_vector"], pri=r["primers_count"], st=r["structure_proteins"],
            dpv=r["has_dpv"], lit=r["n_papers"], miss=r["missing_dims"]))
    return out


def replace_section(lines: list[str], heading: str, new_body: list[str]) -> list[str]:
    """替换 heading 之后、下一个 '## ' 之前的内容为新表（保留原小节末的说明段）。"""
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith(heading))
    except StopIteration:
        print(f"[skip] heading not found: {heading}")
        return lines
    end = start + 1
    while end < len(lines) and not lines[end].startswith("## "):
        end += 1
    # 保留小节末尾的解释性段落（从最后一个非表格、非空行往后的说明）
    tail: list[str] = []
    j = end - 1
    while j > start and (not lines[j].strip() or lines[j].lstrip().startswith((">", "-", "读法", "完整"))):
        tail.insert(0, lines[j])
        j -= 1
    # 去掉 tail 开头的空行，保证「表 + 空行 + 说明」格式
    while tail and not tail[0].strip():
        tail.pop(0)
    body = [""] + new_body + [""]
    if tail:
        body += tail + [""]
    return lines[:start + 1] + body + lines[end:]


def main() -> int:
    text = REPORT.read_text(encoding="utf-8")
    lines = text.split("\n")
    lines = replace_section(lines, "## 3. 科级覆盖", family_table())
    lines = replace_section(lines, "## 4. Top 25", top_table())
    new = "\n".join(lines)
    if new == text:
        print("no change")
        return 0
    bak = REPORT.with_suffix(".md.bak_before_tables")
    if not bak.exists():
        bak.write_text(text, encoding="utf-8")
    REPORT.write_text(new, encoding="utf-8")
    print("rewrote", REPORT, len(text), "->", len(new))
    return 0


if __name__ == "__main__":
    sys.exit(main())
