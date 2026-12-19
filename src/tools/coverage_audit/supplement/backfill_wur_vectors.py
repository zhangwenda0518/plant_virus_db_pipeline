#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/backfill_wur_vectors.py

从 virus_vector_merged.json 的 ``wur`` 块回捞从未被提升的介体证据（只出候选，不改主数据）。

问题：``vectors`` 字段只由两部分填充
    src/tools/plant_insect/build_vector_db.py:414  vectors = curated relationships 的 vector 列
    build_vector_db.py:438               vectors 为空时回退到文献边 target
``wur.vector_label`` 与 ``wur.refs[].means`` 全程没有参与，于是出现下面这种卡片：

    canonical_name: "(Indian) Mesta yellow vein mosaic virus"
    vectors: []                                  <-- 审计看到的就是「空占位」
    wur.vector_label: "Whitefly"                 <-- 类群级
    wur.refs[0].means: "Bemisia tabaci"          <-- 物种级，一直没被用

实测 2,642 张卡片 vectors 与 relationships 双空，其中 1,102 张带 wur 块。

precision 三道闸（第一版实测漏了它们，把寄主当成了介体）：

1. **传播方式黑名单**：means 常是整句实验记录，"Seed borne"、"Sap transmissible"、
   "Vegetative propagation" 都满足「大写词 + 小写词」的双名形状。
2. **已知介体白名单**：以全库 curated vectors 名集合为准。``Nicotiana clevelandii``
   是病毒保存寄主而不是介体，白名单能挡住整类错误。命中白名单记 species，
   未命中的双名降为 species_unverified（可能是新介体或拼写变体）。
3. **近似别名建议**：对 species_unverified 找编辑距离 ≤2 的已知介体名，
   输出 suggested_alias。库里实测存在 "Aphis gossipii" 对 "Aphis gossypii"。

输入：
  src/tools/plant_insect/virus_vector_merged.json
  src/tools/coverage_audit/out/coverage_matrix.tsv      ictv_name 名单

输出（默认 <out>/supplement/wur_backfill/）：
  wur_vector_candidates.tsv   ictv_species, card_name, source_field, candidate, level,
                              polarity, suggested_alias, evidence
  wur_backfill_summary.json   卡片数、可落物种数、按 level/polarity 分布、别名建议数

用法：
  python src/tools/coverage_audit/supplement/backfill_wur_vectors.py
  python src/tools/coverage_audit/supplement/backfill_wur_vectors.py --limit 20
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
MERGED = ROOT / "src/tools/plant_insect" / "virus_vector_merged.json"
MATRIX = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
OUT_DIR = ROOT / "src/tools/coverage_audit" / "out" / "supplement" / "wur_backfill"

BINOMIAL_RE = re.compile(r"\b([A-Z][a-z]{2,})\s+([a-z][a-z\-]{2,})\b")
NEG_RE = re.compile(
    r"\b(?:no|not|neither|never)\b[^.;]{0,60}?"
    r"\b(?:transmitted|transmission|vector|vectors|transmissible)\b", re.I)
NO_INFO_RE = re.compile(r"^\s*(?:no\s+information|no\s+data|unknown)\s*[.:]?\s*$", re.I)

# 闸 1：不是介体，是传播方式或实验用语。第一版实测这些都是高频误报来源。
TRANSMISSION_PHRASE_RE = re.compile(
    r"\b(?:seed\s*[- ]?borne|seed\s+transmi\w*|sap\s+transmi\w*|sap\s+inocul\w*|"
    r"sap\s+transmission|vegetative\s+propagation|vegetatively\s+propagated|"
    r"mechanical\w*|grafting|dodder|pollen|contact|soil\s*borne|"
    r"no\s+transmission|not\s+transmitted)\b", re.I)

NOT_A_NAME = {"c", "cv", "cvs", "spp", "sp", "var", "subsp", "al", "et", "no"}


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def valid_binomial(g: str, e: str) -> bool:
    return (g.lower() not in NOT_A_NAME and e.lower().rstrip(".") not in NOT_A_NAME
            and len(g) >= 3 and len(e) >= 3)


def polarity_of(text: str) -> str:
    t = text or ""
    if NO_INFO_RE.match(t.strip()):
        return "unknown"
    if NEG_RE.search(t):
        return "negative"
    return "positive"


def edit_distance_le2(a: str, b: str) -> bool:
    """Cheap bounded edit distance (True if distance <= 2)."""
    if abs(len(a) - len(b)) > 2:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > 2:
            return False
        prev = cur
    return prev[-1] <= 2


def load_species(matrix: Path) -> set[str]:
    if not matrix.exists():
        sys.exit(f"[fatal] 找不到审计矩阵：{matrix}")
    with open(matrix, encoding="utf-8", newline="") as fh:
        return {(r.get("ictv_name") or "").strip()
                for r in csv.DictReader(fh, delimiter="\t")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    species = load_species(MATRIX)
    doc = json.loads(MERGED.read_text(encoding="utf-8"))
    cards = doc.get("viruses", [])
    if args.limit:
        cards = cards[:args.limit]

    # 闸 2：全库已确认介体名集合（curated relationships 与文献边共同给出）
    known_vectors: set[str] = set()
    for v in cards:
        for n in (v.get("vectors") or []):
            n = norm(n)
            if n:
                known_vectors.add(n)

    def classify(cand: str) -> tuple[str, str]:
        """-> (level, suggested_alias)"""
        c = norm(cand)
        if not c or TRANSMISSION_PHRASE_RE.search(cand):
            return "rejected_phrase", ""
        if c in known_vectors:
            return "species", ""
        # 近似别名：库里确实有 Aphis gossipii -> Aphis gossypii 这类拼写变体
        for k in known_vectors:
            if " " in k and edit_distance_le2(c, k):
                # 传播方式的拼写变体（Seed transmssion）也算命中白名单，要拦掉
                if TRANSMISSION_PHRASE_RE.search(k):
                    return "rejected_phrase", ""
                return "species_unverified", k
        return "species_unverified", ""

    rows = []
    n_placeholder = 0
    n_placeholder_with_wur = 0
    for v in cards:
        vn = [x for x in (v.get("vectors") or []) if str(x).strip()]
        if vn or (v.get("relationships") or []):
            continue
        n_placeholder += 1
        w = v.get("wur")
        if not isinstance(w, dict):
            continue
        n_placeholder_with_wur += 1
        name = (v.get("ictv_name") or v.get("canonical_name") or "").strip()
        names = {name.lower()}
        names.update(str(x).strip().lower() for x in (v.get("matched_names") or []))
        sp = next((s for s in species if s.lower() in names), "")

        notes = w.get("transmission_notes") or ""
        label = (w.get("vector_label") or "").strip()

        for ref in (w.get("refs") or []):
            means = (ref.get("means") or "").strip()
            if not means:
                continue
            pol = polarity_of(means)
            for m in BINOMIAL_RE.finditer(means):
                g, e = m.group(1), m.group(2)
                if not valid_binomial(g, e):
                    continue
                cand = f"{g} {e}"
                level, alias = classify(cand)
                if level == "rejected_phrase":
                    continue
                rows.append([sp, name, "refs.means", cand, level, pol, alias, means[:300]])

        for m in BINOMIAL_RE.finditer(notes):
            g, e = m.group(1), m.group(2)
            if not valid_binomial(g, e):
                continue
            cand = f"{g} {e}"
            level, alias = classify(cand)
            if level == "rejected_phrase":
                continue
            rows.append([sp, name, "transmission_notes", cand, level,
                         polarity_of(notes), alias, notes[:300]])

        if label and not NO_INFO_RE.match(label):
            rows.append([sp, name, "vector_label", label, "group", "positive", "", label[:120]])

    seen = set()
    uniq = []
    for r in rows:
        key = (r[0], r[1], r[2], r[3].lower(), r[5])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)

    cand_path = args.out / "wur_vector_candidates.tsv"
    with open(cand_path, "w", encoding="utf-8", newline="") as fh:
        w_ = csv.writer(fh, delimiter="\t")
        w_.writerow(["ictv_species", "card_name", "source_field", "candidate",
                     "level", "polarity", "suggested_alias", "evidence"])
        w_.writerows(uniq)

    verified = [r for r in uniq if r[4] == "species" and r[5] == "positive" and r[0]]
    unverified = [r for r in uniq if r[4] == "species_unverified" and r[0]]
    alias_rows = [r for r in uniq if r[6]]
    summary = {
        "placeholder_cards": n_placeholder,
        "placeholder_with_wur": n_placeholder_with_wur,
        "candidate_rows": len(uniq),
        "known_vector_names": len(known_vectors),
        "species_mapped_any": len({r[0] for r in uniq if r[0]}),
        "species_verified_positive": len({r[0] for r in verified}),
        "species_unverified_positive": len({r[0] for r in unverified if r[5] == "positive"}),
        "alias_suggestions": len({(r[3].lower(), r[6]) for r in alias_rows}),
        "by_level": dict(Counter(r[4] for r in uniq)),
        "by_polarity": dict(Counter(r[5] for r in uniq)),
        "by_source_field": dict(Counter(r[2] for r in uniq)),
        "note": ("回捞的是 build_vector_db.py 从未使用的 wur.vector_label / wur.refs[].means。"
                 "level=species 表示该名已在全库 curated vectors 里出现过，可直接补；"
                 "species_unverified 是双名但库里没见过，需人工判断是新介体还是拼写变体，"
                 "suggested_alias 给出编辑距离 ≤2 的已知名。"
                 "group 级（Whitefly/Aphid）只能当粗线索；negative 必须保留极性。"),
    }
    (args.out / "wur_backfill_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[write] {cand_path.relative_to(ROOT)}  ({len(uniq)} 行)")
    print(f"空占位卡片 {n_placeholder}，带 wur 块 {n_placeholder_with_wur}；已知介体名 {len(known_vectors)}")
    print(f"可落物种 {summary['species_mapped_any']}；"
          f"白名单确认阳性 {summary['species_verified_positive']} 物种；"
          f"待人工 {summary['species_unverified_positive']} 物种；"
          f"别名建议 {summary['alias_suggestions']} 条")
    print(f"按 level {summary['by_level']}")
    print(f"按极性   {summary['by_polarity']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
