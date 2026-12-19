#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/parse_dpv_sections.py

把 DPV 条目的 Host Range / Transmission 章节解析成结构化候选断言（只出新文件，不改主库、
不改 coverage_matrix.tsv）。

背景：DPV 的 421 个 markdown 一直只被当成「有这个物种的条目」一个布尔值使用
（has_dpv / dpv_file），正文里的宿主名单和传播方式从未被读取。而这两块恰好对应审计里
最难看的两个缺口：

  - gap_host / 宿主深度：3,338 个物种只有 1 个宿主，EPPO 与文献抽取之外 DPV 是最硬的一手源
  - vector_domain unknown 4,466、none 仅 36：DPV 的 "No natural specific vector known"、
    "Not known to occur" 这类**明确否定**正好是把 unknown 拆成「真无介体」与「我们没录」的证据

DPV 条目是描述该病毒本人的手册条目，所以本章节内的表述按 direct 处理（主语就是本病毒），
这一点比文献抽取可靠得多。但保留 evidence 原文，逐条可回溯。

输入：
  src/knowledge/rag/databases/dpv_md/*.md                  DPV 正文
  src/tools/coverage_audit/out/coverage_matrix.tsv              取 ictv_name + dpv_file 映射

输出（默认 <out>/supplement/dpv_sections/）：
  host_candidates.tsv          宿主候选：物种 x 宿主 x 类型 x 原文
  transmission_candidates.tsv  传播候选：物种 x 主题 x 极性 x 值 x 类型 x 原文
  dpv_section_summary.json     覆盖率、极性分布、类群分布、可解缺口估算

用法：
  python src/tools/coverage_audit/supplement/parse_dpv_sections.py
  python src/tools/coverage_audit/supplement/parse_dpv_sections.py --limit 20
  python src/tools/coverage_audit/supplement/parse_dpv_sections.py --species "Cucumber mosaic virus"

设计取舍：
  - 段落级而不是句子级取证。DPV 正文用换行断句（一段一句很常见），按段落取整既不会
    截断 "No natural specific vector known, although grasshoppers transmitted experimentally"
    这样的半句，也省掉一层易错的句子切分。证据原文完整写入 evidence 列。
  - 不做「配物种」的字符串清洗：从矩阵 dpv_file 直接拿到 ICTV 物种名，不重建 alias。
  - 明确否定与肯定分开记 polarity，不合并成「有/无」：否定语句本身就是成果
    （它把 not_curated 变成 not_characterised / not_applicable）。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
DPV_DIR = ROOT / "src/knowledge/rag" / "databases" / "dpv_md"
MATRIX = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
OUT_DIR = ROOT / "src/tools/coverage_audit" / "out" / "supplement" / "dpv_sections"

# ---------------------------------------------------------------------------
# 章节
# ---------------------------------------------------------------------------
HEAD_RE = re.compile(r"^(#{2,4})\s+(.+?)\s*$", re.M)

# 章节标题 -> 主题。标题在不同条目里措辞略有出入（vectors / vector）。
SECTION_TOPIC = {
    "host range and symptomatology": "host",
    "host range and symptoms": "host",
    "host range": "host",
    "transmission by vectors": "vector",
    "transmission by vector": "vector",
    "transmission through seed": "seed",
    "transmission by seed": "seed",
    "transmission by dodder": "dodder",
    "transmission by grafting": "grafting",
}

# ---------------------------------------------------------------------------
# 取证模式
# ---------------------------------------------------------------------------
# Markdown 引用链接：([Douine et al., 1979](#ref33)) —— 先整体删掉，避免作者名混进候选。
REF_LINK_RE = re.compile(r"\(\[[^\]]*\]\(#[^)]*\)\)|\[[^\]]*\]\(#[^)]*\)")
WS_RE = re.compile(r"[ \t\u00a0]+")

# 斜体双名：*Beta vulgaris.* / *Chenopodium amaranticolor* / *M. persicae*
ITALIC_BINOMIAL = re.compile(
    r"\*\s*\*?([A-Z][a-z]{2,})\s+([a-z][a-z\-]{2,})\.?\s*\*?", re.U)
# 单星号包裹但内部无末尾星号的形式：*Beta vulgaris*
ITALIC_OPEN_BINOMIAL = re.compile(r"\*([A-Z][a-z]{2,})\s+([a-z][a-z\-]{2,})\*")
# 属级：*Cucurbita* spp. / *Nicotiana* spp / *Chenopodium* sp.
ITALIC_GENUS_SPP = re.compile(r"\*([A-Z][a-z]{2,})\*+\s*(?:spp|sp)\b\.?")
# 科名：families Aizoaceae, Amaranthaceae
FAMILY_NAME = re.compile(r"\bfamil(?:y|ies)\s+([A-Z][a-z]+aceae)\b")
# 宿主规模：more than 1200 species / about 14 spp.
HOST_COUNT = re.compile(
    r"\b(?:more than|over|about|at least|some|ca\.?|c\.)?\s*(\d{2,5})\s+"
    r"(?:plant\s+|species|spp)", re.I)

# 拉丁名排除词：不是宿主，是排版缩写或分类学占位。
# "species" 也在列是因为 DPV 正文用 *Diagnostic species* / *Propagation species* /
# *Assay species* 这类斜体小标题分段，它们满足「大写词 + 小写词」的双名形状。
NOT_A_NAME = {"c", "cv", "cvs", "spp", "sp", "var", "subsp", "aff", "cf",
              "al", "et", "species", "variety", "cultivar", "isolate", "strain"}
# 同上：这些词作首词时是小标题，不是属名。
HEADING_GENUS = {"diagnostic", "propagation", "assay", "test", "indicator",
                 "host", "indexing", "main", "type", "selected", "additional",
                 "susceptible", "non", "other"}


# 介体类群词（非斜体时按类群记录，不冒充物种）
VECTOR_GROUP_RE = re.compile(
    r"\b(aphids?|whitefl(?:y|ies)|thrips|leafhoppers?|planthoppers?|treehoppers?|"
    r"psyllids?|mealybugs?|scales?|mites?|eriophyid\w*|beetles?|weevils?|"
    r"nematodes?|fung(?:us|i)|zoospor\w+|dodders?|grasshoppers?|pollen)\b", re.I)

# 持久性
MODE_RE = re.compile(
    r"\b(non-?persistent|semi-?persistent|persistent(?:ly)?(?:\s*\(circulative\)|"
    r"\s*\(propagative\))?|circulative|propagative|non-circulative)\b", re.I)

# 明确否定：介体。分两层，不能混：
#   全局否定：No vector is known / No vectors have been described / No evidence for
#             transmission by a vector —— 这是「本病毒无介体」，可以直接支撑
#             vector_domain=none。
#   特定否定：was not transmitted by *Myzus persicae* —— 只是该介体不传，同段常常接着
#             说「A nematode vector is suspected」。把它当全局否定会把 11 个物种错判成无介体。
NEG_VECTOR_GLOBAL_RE = re.compile(
    r"\bno\b[^.\n]{0,50}?\b(?:vectors?|vector\s+species)\b"
    r"|\bno\s+evidence\s+(?:for|of)\s+transmission\s+by\s+a?\s*\n?\s*vector"
    r"|\bno\s+vectors?\s+(?:is|are)\s+(?:known|described|reported|recorded|found)"
    r"|\bnot\s+transmitted\s+by\s+(?:any\s+)?vector", re.I)
NEG_VECTOR_SPECIFIC_RE = re.compile(
    r"\b(?:was|were|is|are)\s+not\s+transmitted\s+by\s+\*\s*([A-Z][a-z]{2,})\s+([a-z][a-z\-]{2,})",
    re.I)
# 推测语：DPV 常在否定后紧跟推测（"No vector has been identified ... suggesting that the
# virus has a soil-inhabiting fungal vector"）。这种段落不能平坦地标成「无介体」，
# 否则会把一个真菌介体线索读成零介体。
VECTOR_HINT_RE = re.compile(
    r"\b(?:suggest\w*|possibly|probably|suspected|likely|presumed|may\s+be|might\s+be|"
    r"candidate\s+vector|putative\s+vector|fungal\s+vector|soil-inhabiting)", re.I)

# 无信息：src 里写着 “No information.” 并不是阳性证据。
NO_INFO_RE = re.compile(
    r"^\s*(?:no\s+information|no\s+data|not\s+investigated|unknown)\s*[.:]?\s*$", re.I)
# 明确否定：种子
NEG_SEED_RE = re.compile(
    r"\b(?:not\s+known\s+to\s+occur|not\s+transmitted|no\s+(?:evidence|report)"
    r"(?:\s+of)?\s+(?:seed|transmission)|not\s+seed[- ]?transmitted|"
    r"seed\s+transmission\s+(?:has\s+not|was\s+not|is\s+not|not))\b", re.I)
# 机械传播线索
MECH_RE = re.compile(
    r"\b(?:mechanical(?:ly)?|sap[- ]transmi\w*|by\s+sap|contact|rubbing|"
    r"leaf\s+contact|cultural\s+operations|injurious|abrasion)\b", re.I)
# 属级表述（不是本病毒的实测）——只作线索标记
GENUS_HINT_RE = re.compile(
    r"\b(?:as\s+with\s+other|like\s+other|other\s+\w+viruses|"
    r"characteristic\s+of\s+the\s+genus|typical\s+of\s+the\s+genus|"
    r"in\s+common\s+with\s+other)\b", re.I)


def clean_body(text: str) -> str:
    text = REF_LINK_RE.sub(" ", text or "")
    return WS_RE.sub(" ", text).strip()


def split_sections(text: str) -> dict[str, list[str]]:
    """heading -> [body, ...]。同名章节（极少见）合并保留。"""
    marks = list(HEAD_RE.finditer(text))
    out: dict[str, list[str]] = defaultdict(list)
    for i, m in enumerate(marks):
        start = m.end()
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out[m.group(2).strip().lower()].append(text[start:end])
    return out


def paragraphs(body: str) -> list[str]:
    """按空行/单换行切段，保留完整句。"""
    out = []
    for chunk in re.split(r"\n\s*\n|\n(?=[*A-Z(])", body or ""):
        c = clean_body(chunk)
        if len(c) >= 15:
            out.append(c)
    return out


def _valid_binomial(genus: str, epithet: str) -> bool:
    """Reject layout artefacts that have the shape of a binomial."""
    g, e = genus.strip().lower(), epithet.strip().lower().rstrip(".")
    if g in NOT_A_NAME or e in NOT_A_NAME:
        return False
    if g in HEADING_GENUS:
        return False
    if len(g) < 3 or len(e) < 3:
        return False
    return True


def hosts_from(body: str):
    """产出 (raw_name, kind, evidence)。kind ∈ binomial / genus / family / count。"""
    found = []
    seen = set()
    for para in paragraphs(body):
        for m in list(ITALIC_BINOMIAL.finditer(para)) + list(ITALIC_OPEN_BINOMIAL.finditer(para)):
            genus, epithet = m.group(1), m.group(2)
            if not _valid_binomial(genus, epithet):
                continue
            name = f"{genus} {epithet}"
            key = ("binomial", name.lower())
            if key in seen:
                continue
            seen.add(key)
            found.append((name, "binomial", para[:400]))
        for m in ITALIC_GENUS_SPP.finditer(para):
            genus = m.group(1)
            if not _valid_binomial(genus, "spp"):
                continue
            key = ("genus", genus.lower())
            if key in seen:
                continue
            seen.add(key)
            found.append((f"{genus} spp.", "genus", para[:400]))
        for m in FAMILY_NAME.finditer(para):
            fam = m.group(1)
            key = ("family", fam.lower())
            if key in seen:
                continue
            seen.add(key)
            found.append((fam, "family", para[:400]))
        for m in HOST_COUNT.finditer(para):
            key = ("count", m.group(1))
            if key in seen:
                continue
            seen.add(key)
            found.append((m.group(1), "count", para[:400]))
    return found


def transmission_from(body: str, topic: str):
    """产出 (topic, polarity, value, value_kind, evidence)。"""
    out = []
    seen = set()

    def push(polarity, value, kind, ev):
        key = (topic, polarity, value.lower(), kind)
        if key in seen:
            return
        seen.add(key)
        out.append((topic, polarity, value, kind, ev))

    joiner = " ".join(paragraphs(body)) if body else ""
    if not joiner:
        return out

    if topic == "vector":
        for para in paragraphs(body):
            has_global = bool(NEG_VECTOR_GLOBAL_RE.search(para))
            if has_global:
                # 否定 + 推测 → 降为 negative_with_hint：仍然没有已知介体，
                # 但同段给出了候选方向，不能当零介体用。
                pol = "negative_with_hint" if VECTOR_HINT_RE.search(para) else "negative"
                push(pol, "no vector known", "negation", para[:400])
            # 特定否定只否定紧跟着的那个介体，不否定整段：
            # “was not transmitted by *Myzus persicae*. A nematode vector is suspected”
            # 里真正被否定的是蚜虫，线虫介体反而是正向线索。
            spec_names = set()
            for m in NEG_VECTOR_SPECIFIC_RE.finditer(para):
                g, e = m.group(1), m.group(2)
                if _valid_binomial(g, e):
                    spec_names.add(f"{g} {e}".lower())
                    push("negative_specific", f"{g} {e}", "binomial", para[:400])
            for m in list(ITALIC_BINOMIAL.finditer(para)) + list(ITALIC_OPEN_BINOMIAL.finditer(para)):
                g, e = m.group(1), m.group(2)
                if not _valid_binomial(g, e):
                    continue
                name = f"{g} {e}"
                if name.lower() in spec_names:
                    continue
                # 同段有全局否定时，名字共现不等于传播途径：
                # “No natural specific vector known, although grasshoppers transmitted
                # experimentally” 里的 grasshoppers 不能算正介体。
                push("experimental" if has_global else "positive",
                     name, "binomial", para[:400])
            for m in VECTOR_GROUP_RE.finditer(para):
                push("experimental" if has_global else "positive",
                     m.group(1).lower(), "group", para[:400])
                break
            for m in MODE_RE.finditer(para):
                push("positive", m.group(1).lower(), "mode", para[:400])
            if MECH_RE.search(para):
                push("positive", "mechanical", "mode", para[:400])

    elif topic == "seed":
        if NO_INFO_RE.match(clean_body(joiner)):
            # "No information." 不是阳性证据，也不是否定结论，是未表征。
            push("unknown", "seed transmission", "no_information", clean_body(joiner[:400]))
        elif NEG_SEED_RE.search(joiner):
            m = NEG_SEED_RE.search(joiner)
            push("negative", "seed transmission", "negation",
                 clean_body(joiner[max(0, m.start() - 60):m.end() + 80]))
        else:
            push("positive", "seed transmission", "assertion", clean_body(joiner[:400]))

    elif topic in ("dodder", "grafting"):
        if NEG_SEED_RE.search(joiner) or NEG_VECTOR_GLOBAL_RE.search(joiner):
            push("negative", topic, "negation", clean_body(joiner[:400]))
        else:
            push("positive", topic, "assertion", clean_body(joiner[:400]))

    if GENUS_HINT_RE.search(joiner):
        m = GENUS_HINT_RE.search(joiner)
        push("hint", "genus-level statement", "genus_hint",
             clean_body(joiner[max(0, m.start() - 100):m.end() + 160]))

    return out


def load_matrix_map(matrix: Path) -> dict[str, str]:
    """dpv_file -> ictv_name。"""
    if not matrix.exists():
        sys.exit(f"[fatal] 找不到审计矩阵：{matrix}（先跑 audit_coverage.py）")
    out = {}
    with open(matrix, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            f = (row.get("dpv_file") or "").strip()
            sp = (row.get("ictv_name") or "").strip()
            if f and sp:
                out[f] = sp
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 个文件（调试）")
    ap.add_argument("--species", nargs="*", default=None,
                    help="只处理这些 ICTV 物种（调试）")
    args = ap.parse_args()

    out_dir = args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    file_to_species = load_matrix_map(MATRIX)
    files = sorted(DPV_DIR.glob("*.md"))
    if args.limit:
        files = files[:args.limit]

    host_rows = []
    trans_rows = []
    unresolved = []
    section_hits = Counter()
    topic_counts = Counter()

    for path in files:
        sp = file_to_species.get(path.name, "")
        if args.species and sp not in args.species:
            continue
        if not sp:
            unresolved.append(path.name)
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        secs = split_sections(text)
        for title, bodies in secs.items():
            topic = SECTION_TOPIC.get(title)
            if not topic:
                continue
            section_hits[topic] += 1
            body = "\n".join(bodies)
            if topic == "host":
                for name, kind, ev in hosts_from(body):
                    host_rows.append([sp, path.name, name, kind, ev])
                    topic_counts[f"host:{kind}"] += 1
            else:
                for t, polarity, value, kind, ev in transmission_from(body, topic):
                    trans_rows.append([sp, path.name, t, polarity, value, kind, ev])
                    topic_counts[f"{t}:{polarity}:{kind}"] += 1

    host_path = out_dir / "host_candidates.tsv"
    with open(host_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["ictv_species", "dpv_file", "host_raw", "host_kind", "evidence"])
        w.writerows(host_rows)

    trans_path = out_dir / "transmission_candidates.tsv"
    with open(trans_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["ictv_species", "dpv_file", "topic", "polarity", "value",
                    "value_kind", "evidence"])
        w.writerows(trans_rows)

    sp_with_hosts = {r[0] for r in host_rows}
    binom_species = {r[0] for r in host_rows if r[3] == "binomial"}
    neg_vector_species = {r[0] for r in trans_rows
                          if r[2] == "vector" and r[3] == "negative"}
    neg_hint_species = {r[0] for r in trans_rows
                        if r[2] == "vector" and r[3] == "negative_with_hint"}
    neg_spec_species = {r[0] for r in trans_rows
                        if r[2] == "vector" and r[3] == "negative_specific"}
    pos_vector_species = {r[0] for r in trans_rows
                          if r[2] == "vector" and r[3] == "positive"}
    seed_neg_species = {r[0] for r in trans_rows
                        if r[2] == "seed" and r[3] == "negative"}
    seed_unknown_species = {r[0] for r in trans_rows
                            if r[2] == "seed" and r[3] == "unknown"}
    mech_species = {r[0] for r in trans_rows
                    if r[4] == "mechanical" and r[5] == "mode"}
    polarity_counts = Counter((r[2], r[3]) for r in trans_rows)

    summary = {
        "generated_from": str(MATRIX.relative_to(ROOT)),
        "dpv_files_seen": len(files),
        "dpv_files_mapped_to_species": len(files) - len(unresolved),
        "dpv_files_unresolved": len(unresolved),
        "unresolved_files": unresolved,
        "sections_found": dict(section_hits),
        "rows": {
            "host_candidates": len(host_rows),
            "transmission_candidates": len(trans_rows),
        },
        "host": {
            "species_with_any_host": len(sp_with_hosts),
            "species_with_binomial_host": len(binom_species),
            "by_kind": {k: v for k, v in topic_counts.items() if k.startswith("host:")},
            "note": ("binomial 可直接当宿主候选；genus/family 只能当粗粒度线索；"
                     "count 是原文声明的宿主数量，用于校验 curated 数量是否低估。"),
        },
        "transmission": {
            "species_with_vector_statement": len(pos_vector_species | neg_vector_species),
            "species_positive_vector": len(pos_vector_species),
            "species_negative_vector": len(neg_vector_species),
            "species_negative_with_hint": len(neg_hint_species),
            "species_negative_specific": len(neg_spec_species),
            "species_seed_negative": len(seed_neg_species),
            "species_seed_unknown": len(seed_unknown_species),
            "species_mechanical": len(mech_species),
            "polarity_counts": {f"{t}/{p}": c for (t, p), c in polarity_counts.most_common()},
            "by_key": dict(topic_counts.most_common(40)),
            "note": ("negative_vector = 全局否定（No vector is known），可直接支撑"
                     "vector_domain=none；negative_with_hint = 否定但同段有推测"
                     "（suggesting a fungal vector），不能当零介体；"
                     "negative_specific = 只否定某个介体"
                     "（was not transmitted by Myzus persicae），不能当无介体；"
                     "experimental = 同段有否定语境或人工接种，不作为自然介体；"
                     "mechanical 单独记，机械传播的病毒本来就不该有介体记录。"),
        },
        "usage_note": ("本脚本只产出候选，不写主库、不改 coverage_matrix.tsv。"
                       "入向量库前需人工核对 evidence 原文，宿主候选不得混入 curated 列。"),
    }
    (out_dir / "dpv_section_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[write] {host_path.relative_to(ROOT)}  ({len(host_rows)} 行)")
    print(f"[write] {trans_path.relative_to(ROOT)}  ({len(trans_rows)} 行)")
    print(f"[write] {(out_dir / 'dpv_section_summary.json').relative_to(ROOT)}")
    print()
    print(f"章节命中        {dict(section_hits)}")
    print(f"宿主物种        {len(sp_with_hosts)}（双名级 {len(binom_species)}）")
    print(f"介体肯定/全局否定/带推测否定/特定否定  {len(pos_vector_species)} / "
          f"{len(neg_vector_species)} / {len(neg_hint_species)} / {len(neg_spec_species)}")
    print(f"种子传播否定/无信息  {len(seed_neg_species)} / {len(seed_unknown_species)}")
    print(f"机械传播线索    {len(mech_species)}")
    if unresolved:
        print(f"未映射文件      {len(unresolved)}（属/科级条目或未匹配物种）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
