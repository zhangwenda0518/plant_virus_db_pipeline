#!/usr/bin/env python3
"""Build vector_host_lit.json — the Literature tab of /vector/.

这个文件此前不在仓库里
----------------------
`api_server.py:40` 读它，`vector_page.html` 的 Literature 标签按
`{virus, relation, target, evidence, year, doi|pmid, n_papers}` 渲染（见 renderLit()），
但生成脚本从未入库 —— 所以从仓库重建出来的站，该标签恒为 0。

线上 39.106.101.94 跑的是另一份产物：10,187 条边 / 6,205 篇文献 / `generated: 2026-09-13`，
关系分 `transmitted_by`(1,605) 与 `infects_host`(8,582)，对说不清的媒介显式写
`Aphids (unspecified)` 而不是硬猜。那份产物的快照已留档在 `_live_lit_ref.json`
（本脚本的默认基线），本脚本以它为**行为基准**，不另造一套口径。

为什么以它作基线而不是自己重抽
------------------------------
本地可用的语料是 `src/knowledge/literature_tracker/data/papers.json`（33,325 篇带摘要）。
实测其中每 3,000 篇仅约 40 篇出现 `transmitted by` 句式，全量也就能抽出数百条，
与线上 10,187 条不在同一量级 —— 线上显然用了更大的语料与不同的抽取器。
用弱实现覆盖强数据是倒退，所以：**基线 = 线上产物，增强 = 本脚本**。

本脚本做的增强（都可单独关闭）
------------------------------
1. **病毒名归一**：`ToCV`、`potato virus Y (PVY)` 这类经 `name_mapping.tsv` 归一到 ICTV 名，
   原文保留在 `virus_raw`。这样 `Explorer` 深链和 curated 名录对得上。
2. **已知名录标记**：`known` 表示 target 是否落在 VH 的 100 媒介种 / 380 宿主名录内。
   `false` 不代表错（真菌/线虫介体、作物俗名都不在名录），只用于前端筛选与人工抽查。
3. **可选增量**：`--with-papers` 从本地摘要补抽；`--with-wur` 从 WUR refs 的 `means` 补抽。
   两者都只**新增**边，绝不删除或改写基线已有边的证据句。

用法
----
    python build_lit_edges.py                      # 线上基线 + 名称归一（推荐）
    python build_lit_edges.py --with-wur           # 再并入 WUR refs 证据
    python build_lit_edges.py --with-papers        # 再并入本地摘要抽出的边
    python build_lit_edges.py --from-scratch       # 完全不用基线，只用本地语料（会少很多）
    python build_lit_edges.py --fetch              # 先从线上重新拉一份基线快照
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import urllib.request
from collections import Counter
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
OUT_JSON = HERE / "vector_host_lit.json"
LIVE_SNAPSHOT = HERE / "_live_lit_ref.json"      # 线上产物快照（基线）
LIVE_URL = "http://39.106.101.94/vector/?full=1"
NAME_MAP = ROOT / "data" / "site" / "name_mapping.tsv"
VH_TSV = HERE / "virus_vector_host.tsv"
WUR_TSV = HERE / "wur_virus_full.tsv"
PAPERS_JSON = ROOT / "src/knowledge/literature_tracker" / "data" / "papers.json"

# ── WUR refs 用的受控途径词表（与 build_vector_db.py 同口径）────────────────
ROUTE_PATTERNS = [
    ("seed", r"\bseed[- ]?(borne|transmitted|transmissible)?\b"),
    ("pollen", r"\bpollen\b"),
    ("sap", r"\bsap\b"),
    ("graft", r"\bgraft(ing|ed)?\b"),
    ("mechanical", r"\bmechanical(ly)?\b|\bcontact\b"),
    ("dodder", r"\bdodder\b|\bcuscuta\b"),
    ("vegetative", r"\bvegetative\b|\btuber\b|\bbulb\b|\bcutting\b|\bsucker\b"),
    ("soil", r"\bsoil\b"),
    ("water", r"\bwater\b"),
]
NEGATIVE_PAT = re.compile(
    r"\b(not|no|non|un|in|without|unknown|unclear|undetermined|suspected|possible|"
    r"probably|presumably|questionable)\b", re.I)
_INOCULATION_PAT = re.compile(
    r"\b(inoculat\w*|infect\w*\s+(?:of|to)|host[s]?\b|susceptib\w*|"
    r"propagat\w*|grown\s+(?:in|on)|assay|clone[sd]?)\b", re.I)
_VECTOR_VERB = re.compile(
    r"\b(transmitted\s+by|vectored\s+by|vector(?:s)?\s+(?:is|are)|by\s+the\s+\w+)\b", re.I)
_BINOMIAL = re.compile(r"\b([A-Z][a-z]{2,})\s+([a-z][a-z\-]{2,})\b(?:\s*(?:\([^)]{0,60}\)))?")
NOT_GENUS = {
    "seed", "sap", "soil", "water", "pollen", "graft", "grafting", "mechanical",
    "vegetative", "dodder", "tuber", "vector", "vectors", "transmission", "virus",
    "viruses", "plant", "plants", "unknown", "both", "insect", "insects", "aphid",
    "aphids", "whitefly", "whiteflies", "thrips", "leafhopper", "leafhoppers",
    "mite", "mites", "beetle", "however", "therefore", "these", "those", "this",
    "the", "and", "with", "from", "that", "which", "such", "other",
}
SPELLING_FIX = {
    "aphis gossipii": "Aphis gossypii",
    "acyrthosiphum pisum": "Acyrthosiphon pisum",
    "bemisia tabacci": "Bemisia tabaci",
    "bemisia tabacia": "Bemisia tabaci",
    "schizaphis graminium": "Schizaphis graminum",
    "macrosiphum avenae": "Sitobion avenae",
    "acerias tulipae": "Aceria tulipae",
}
UNSPECIFIED = [
    ("aphid", r"\baphids?\b"), ("whitefly", r"\bwhitefl(?:y|ies)\b|\bbemisia\b"),
    ("thrips", r"\bthrips\b|\bfrankliniella\b"), ("leafhopper", r"\bleafhoppers?\b|\bcicadell\w*\b"),
    ("planthopper", r"\bplanthoppers?\b|\bdelphacid\w*\b"), ("mealybug", r"\bmealybugs?\b"),
    ("beetle", r"\bbeetles?\b|\bcoleopter\w*\b"), ("mite", r"\bmites?\b|\bacari\w*\b"),
    ("nematode", r"\bnematodes?\b"), ("fungus", r"\bfung(?:us|al)\b|\bolpidium\b|\bpolymyxa\b"),
]


def _clean(s) -> str:
    """字段可能是 int（year）或 None，统一成去空白的字符串。"""
    return re.sub(r"\s+", " ", str(s if s is not None else "").strip())


def year_of(citation: str) -> str:
    if not citation:
        return ""
    m = re.search(r"\((\d{4})[a-z]?\)", citation) or re.search(r"\b(19\d{2}|20\d{2})\b", citation)
    return m.group(1) if m else ""


# ── 名录 / 归一表 ───────────────────────────────────────────────────────────
def load_names() -> tuple[set[str], set[str]]:
    """(媒介名录, 宿主名录)，均小写。来源是已发布的 VH 表。"""
    vectors: set[str] = set()
    hosts: set[str] = set()
    if VH_TSV.exists():
        for r in csv.DictReader(open(VH_TSV, encoding="utf-8"), delimiter="\t"):
            v, h = _clean(r.get("Vector")), _clean(r.get("Virus Host"))
            if v and v.upper() != "NA":
                vectors.add(v.lower())
            if h and h.upper() != "NA":
                hosts.add(h.lower())
    if WUR_TSV.exists():
        for r in csv.DictReader(open(WUR_TSV, encoding="utf-8"), delimiter="\t"):
            for g, e in _BINOMIAL.findall(_clean(r.get("vector_org"))):
                vectors.add(f"{g} {e}".lower())
    return vectors, hosts


def load_virus_lookup() -> dict[str, str]:
    """别名(小写) → 规范名（优先 ICTV 名）。用于把缩写/俗名归一。"""
    lookup: dict[str, str] = {}
    if NAME_MAP.exists():
        with open(NAME_MAP, encoding="utf-8", errors="replace") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                canon = _clean(row.get("ICTV_Name"))
                if not canon:
                    continue
                for k in ("Lookup_Key", "ICTV_Name", "Common_Name", "Abbreviation"):
                    val = _clean(row.get(k))
                    if val:
                        lookup.setdefault(val.lower(), canon)
    if VH_TSV.exists():
        for r in csv.DictReader(open(VH_TSV, encoding="utf-8"), delimiter="\t"):
            nm = _clean(r.get("Virus Name"))
            if nm:
                lookup.setdefault(nm.lower(), nm)
    return lookup


def canon_virus(raw: str, lookup: dict[str, str]) -> tuple[str, str]:
    """返回 (规范名, 原文)。归不上就原样返回。"""
    raw = _clean(raw)
    key = raw.lower()
    hit = lookup.get(key)
    if hit:
        return hit, ""
    # "potato virus Y (PVY)" → 去括号再试一次
    bare = re.sub(r"\s*\([^)]*\)\s*$", "", raw)
    hit = lookup.get(bare.lower())
    if hit:
        return hit, raw
    return raw, ""


# ── 基线：线上产物快照 ──────────────────────────────────────────────────────
def fetch_snapshot(url: str = LIVE_URL, dest: Path = LIVE_SNAPSHOT) -> dict:
    """从线上页面里把内联的 `LIT={...}` 抠出来（JSON 括号配平扫描）。"""
    html = urllib.request.urlopen(url, timeout=120).read().decode("utf-8")
    i = html.find("LIT={")
    if i < 0:
        raise SystemExit("线上页面里没有找到 LIT= 载荷")
    start = i + len("LIT=")
    depth, end, instr, esc = 0, None, False, False
    for j in range(start, len(html)):
        c = html[j]
        if instr:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                instr = False
            continue
        if c == '"':
            instr = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                end = j + 1
                break
    payload = json.loads(html[start:end])
    dest.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


def load_baseline() -> dict | None:
    if not LIVE_SNAPSHOT.exists():
        return None
    try:
        return json.loads(LIVE_SNAPSHOT.read_text(encoding="utf-8"))
    except ValueError:
        return None


# ── 增量 A：WUR refs ────────────────────────────────────────────────────────
def parse_means(raw: str) -> list[tuple[str, str]]:
    if not raw:
        return []
    out: list[tuple[str, str]] = []
    for chunk in re.split(r"[;,]|(?:\band\b)|(?:\bor\b)", raw):
        chunk = chunk.strip(" .()")
        if len(chunk) < 3 or NEGATIVE_PAT.search(chunk):
            continue
        if _INOCULATION_PAT.search(chunk) and not _VECTOR_VERB.search(chunk):
            continue
        hit = False
        for g, e in _BINOMIAL.findall(chunk):
            if g.lower() in NOT_GENUS:
                continue
            name = f"{g} {e}"
            out.append(("transmitted_by", SPELLING_FIX.get(name.lower(), name)))
            hit = True
        if hit:
            continue
        for name, pat in ROUTE_PATTERNS:
            if re.search(pat, chunk, re.I):
                out.append(("transmitted_via", name))
                break
    seen, uniq = set(), []
    for rel, tgt in out:
        if (rel, tgt) not in seen:
            seen.add((rel, tgt))
            uniq.append((rel, tgt))
    return uniq


def edges_from_wur(known_hosts: set[str], known_vectors: set[str]) -> tuple[list[dict], Counter]:
    stat = Counter()
    edges: list[dict] = []
    if not WUR_TSV.exists():
        return edges, stat
    for row in csv.DictReader(open(WUR_TSV, encoding="utf-8"), delimiter="\t"):
        virus = _clean(row.get("name"))
        if not virus:
            continue
        try:
            refs = json.loads(row.get("refs") or "[]")
        except ValueError:
            continue
        for ref in refs:
            if not isinstance(ref, dict):
                continue
            for rel, tgt in parse_means(ref.get("means") or ""):
                if (rel == "transmitted_by" and tgt.lower() in known_hosts
                        and tgt.lower() not in known_vectors):
                    stat["skipped_as_host"] += 1
                    continue
                edges.append({
                    "virus": virus, "relation": rel, "target": tgt,
                    "evidence": _clean(ref.get("means"))[:320],
                    "title": _clean(ref.get("title")), "doi": _clean(ref.get("doi")),
                    "year": year_of(ref.get("citation") or ""), "_src": "WUR",
                })
                stat["wur_edges"] += 1
    return edges, stat


# ── 增量 B：本地摘要 ────────────────────────────────────────────────────────
_TRANS_SENT = re.compile(
    r"(?:transmitted|vectored)\s+by\s+(?P<obj>[^.;]{2,120})", re.I)
_INFECT_SENT = re.compile(
    r"(?P<subj>[A-Z][A-Za-z0-9\-]{3,60}(?:\s+[a-z]{2,}){0,4})\s+"
    r"(?:infects|infect|infected)\s+(?P<obj>[^.;]{3,80})")


def _pick_vector(obj: str, known_vectors: set[str]) -> str | None:
    obj = _clean(obj)
    for g, e in _BINOMIAL.findall(obj):
        cand = f"{g} {e}"
        if cand.lower() in known_vectors:
            return cand
    for g, e in _BINOMIAL.findall(obj):
        if g.lower() not in NOT_GENUS:
            return f"{g} {e}"
    for label, pat in UNSPECIFIED:
        if re.search(pat, obj, re.I):
            return f"{label.capitalize()}s (unspecified)"
    return None


def _pick_host(obj: str, known_hosts: set[str]) -> str | None:
    obj = _clean(obj)
    for g, e in _BINOMIAL.findall(obj):
        cand = f"{g} {e}"
        return cand if cand.lower() in known_hosts else cand
    m = re.search(r"\b([A-Z])\.\s*([a-z][a-z\-]{2,})", obj)
    if m:
        ini, epi = m.group(1).lower(), m.group(2).lower()
        for h in known_hosts:
            if h.startswith(ini + " ") and h.endswith(" " + epi):
                return h
    word = re.match(r"([a-z][a-z\s\-]{2,30})", obj.lower())
    if word:
        w = re.sub(r"\s*(plants?|leaves|cultivars?)$", "", _clean(word.group(1)))
        if w and len(w) > 2:
            return w
    return None


def edges_from_papers(known_vectors: set[str], known_hosts: set[str],
                      limit: int | None = None) -> tuple[list[dict], Counter]:
    stat = Counter()
    edges: list[dict] = []
    if not PAPERS_JSON.exists():
        print(f"[warn] 缺 {PAPERS_JSON} —— 跳过摘要抽取", file=sys.stderr)
        return edges, stat
    with open(PAPERS_JSON, encoding="utf-8") as f:
        papers = json.load(f).get("papers", [])
    stat["papers_scanned"] = len(papers)
    for p in (papers[:limit] if limit else papers):
        abstract = p.get("abstract") or ""
        if not abstract:
            continue
        doi, pmid, year = _clean(p.get("doi")), _clean(p.get("pmid")), _clean(p.get("year"))
        for sent in re.split(r"(?<=[.!?])\s+", abstract):
            if len(sent) > 400:
                continue
            mt = _TRANS_SENT.search(sent)
            if mt:
                # 主语取该句第一个大写开头的短语做病毒名（不追求句法完美，只求可溯源）
                subj = re.split(r"\s+(?:is|are|was|were|has|have)\s+", sent)[0]
                vec = _pick_vector(mt.group("obj"), known_vectors)
                if vec and 3 < len(subj) < 120:
                    edges.append({"virus": _clean(subj), "relation": "transmitted_by",
                                  "target": vec, "evidence": _clean(sent)[:320],
                                  "doi": doi, "pmid": pmid, "year": year, "_src": "ABS"})
                    stat["abs_transmission"] += 1
            mi = _INFECT_SENT.search(sent)
            if mi:
                host = _pick_host(mi.group("obj"), known_hosts)
                if host:
                    edges.append({"virus": _clean(mi.group("subj")), "relation": "infects_host",
                                  "target": host, "evidence": _clean(sent)[:320],
                                  "doi": doi, "pmid": pmid, "year": year, "_src": "ABS"})
                    stat["abs_host"] += 1
    return edges, stat


# ── 合并 ────────────────────────────────────────────────────────────────────
def load_curated_viruses() -> set[str]:
    """curated 名录里的病毒名集合（小写），用于衡量边的病毒端能否 join 上。

    注意口径：基线的 `matched_to_curated` 统计的是**病毒端**能否对上 curated，
    不是 target(媒介/寄主) 能否对上 —— 两者差异极大（target 命中率仅 ~20%，
    因为 `tomato`、`Aphids (unspecified)` 这类粗粒度词本就不在名录里）。
    """
    names: set[str] = set()
    mj = HERE / "virus_vector_merged.json"
    if mj.exists():
        try:
            data = json.loads(mj.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
        for v in data.get("viruses", []):
            for k in ("canonical_name", "ictv_name"):
                val = _clean(v.get(k))
                if val:
                    names.add(val.lower())
            for nm in v.get("matched_names") or []:
                names.add(_clean(nm).lower())
    if VH_TSV.exists():
        for r in csv.DictReader(open(VH_TSV, encoding="utf-8"), delimiter="\t"):
            nm = _clean(r.get("Virus Name"))
            if nm:
                names.add(nm.lower())
    names.discard("")
    return names


def merge(base_edges: list[dict], extra: list[dict], lookup: dict[str, str],
          known_vectors: set[str], known_hosts: set[str],
          curated_viruses: set[str]) -> tuple[list[dict], Counter]:
    """合并基线边与增量边。

    合并键用 **原始病毒名/原始 target**，不用规范名 —— 这一点很关键:
    基线里 `Tomato yellow leaf curl virus` 与 `Tomato yellow leaf curl virus (TYLCV)`
    是两条各自带独立证据句的记录，规范化后都成为 `Begomovirus coheni`；
    若拿规范名当键，两条会塌成一条、丢掉一半证据（实测 10,187 掉到 9,232）。
    所以规范名只写成 `virus_ictv` 字段供下游 join，不参与去重。
    """
    stat = Counter()
    agg: dict[tuple[str, str, str], dict] = {}

    def _add(ed: dict, is_base: bool) -> None:
        rawv = _clean(ed.get("virus", ""))
        key = (rawv.lower(), ed["relation"], ed["target"].lower())
        ent = agg.get(key)
        if ent is None:
            ent = agg[key] = {
                "virus": rawv, "relation": ed["relation"], "target": _clean(ed["target"]),
                "evidence": _clean(ed.get("evidence"))[:320],
                "year": _clean(ed.get("year")), "doi": _clean(ed.get("doi")),
                "pmid": _clean(ed.get("pmid")), "_papers": set(),
            }
            ictv, _ = canon_virus(rawv, lookup)
            if ictv and ictv.lower() != rawv.lower():
                ent["virus_ictv"] = ictv
            stat["new_edges"] += 1
        else:
            stat["merged_edges"] += 1
            # 同一 (virus, relation, target) 在基线里可能有多条不同证据句/不同 DOI
            # （实测 229 组）。它们的证据不能丢 —— 收进 evidence_all，主句仍取第一条。
            ev = _clean(ed.get("evidence"))[:320]
            if ev and ev != ent.get("evidence"):
                lst = ent.setdefault("evidence_all", [ent["evidence"]])
                if ev not in lst:
                    lst.append(ev)
                    stat["extra_evidence_kept"] += 1
            d = _clean(ed.get("doi"))
            if d and d != ent.get("doi"):
                dois = ent.setdefault("doi_all", [ent["doi"]] if ent.get("doi") else [])
                if d not in dois:
                    dois.append(d)
            for f in ("doi", "pmid", "year"):
                if not ent.get(f) and _clean(ed.get(f)):
                    ent[f] = _clean(ed.get(f))
        pid = _clean(ed.get("pmid") or ed.get("doi") or ed.get("title")).lower()
        if pid:
            ent["_papers"].add(pid)

    for ed in base_edges:
        _add(ed, True)
    for ed in extra:
        _add(ed, False)

    out = []
    for ent in agg.values():
        papers = ent.pop("_papers")
        ent["n_papers"] = max(1, len(papers))
        tgt = ent["target"].lower()
        ent["known"] = (tgt in known_vectors) if ent["relation"] == "transmitted_by" else (tgt in known_hosts)
        # 病毒端能否 join 上 curated（与基线 matched_to_curated 同口径：raw 名或 ICTV 名任一命中）
        ent["virus_known"] = (ent["virus"].lower() in curated_viruses
                              or ent.get("virus_ictv", "").lower() in curated_viruses)
        out.append(ent)
    out.sort(key=lambda e: (-e["n_papers"], e["virus"].lower(), e["relation"], e["target"]))
    return out, stat


def main() -> None:
    ap = argparse.ArgumentParser(description="生成 /vector/ 的文献证据边")
    ap.add_argument("--fetch", action="store_true", help="先从线上重新拉基线快照")
    ap.add_argument("--from-scratch", action="store_true", help="不用基线，仅本地语料")
    ap.add_argument("--with-wur", action="store_true", help="并入 WUR refs 证据")
    ap.add_argument("--with-papers", action="store_true", help="并入本地摘要抽出的边")
    ap.add_argument("--limit", type=int, default=None, help="摘要只扫前 N 篇（调试）")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if args.fetch:
        fetch_snapshot()
        print(f"已刷新基线快照 {LIVE_SNAPSHOT.name}")

    base = None if args.from_scratch else load_baseline()
    if not args.from_scratch and base is None:
        print(f"[warn] 没有基线快照 {LIVE_SNAPSHOT.name}；用 --fetch 拉一份，"
              f"否则输出只含本地语料（会少很多）。", file=sys.stderr)

    known_vectors, known_hosts = load_names()
    lookup = load_virus_lookup()
    curated_viruses = load_curated_viruses()

    extra: list[dict] = []
    stat = Counter()
    if args.with_wur:
        e, s = edges_from_wur(known_hosts, known_vectors)
        extra += e
        stat.update(s)
    if args.with_papers:
        e, s = edges_from_papers(known_vectors, known_hosts, args.limit)
        extra += e
        stat.update(s)

    base_edges = (base or {}).get("edges", [])
    edges, mstat = merge(base_edges, extra, lookup, known_vectors, known_hosts, curated_viruses)
    rel = Counter(e["relation"] for e in edges)
    stats = {
        "generated": date.today().isoformat(),
        "total_edges": len(edges),
        "transmission_edges": rel.get("transmitted_by", 0),
        "host_edges": rel.get("infects_host", 0),
        "other_edges": sum(v for k, v in rel.items() if k not in ("transmitted_by", "infects_host")),
        "viruses": len({e["virus"] for e in edges}),
        "targets": len({e["target"] for e in edges}),
        "papers": len({(e.get("doi") or e.get("pmid") or e["virus"] + e["target"]).lower()
                       for e in edges}),
        "matched_to_curated": sum(1 for e in edges if e.get("virus_known")),
        "target_in_name_list": sum(1 for e in edges if e.get("known")),
        "with_ictv_name": sum(1 for e in edges if e.get("virus_ictv")),
        "baseline": None if args.from_scratch else {
            "edges": len(base_edges),
            "generated": (base or {}).get("stats", {}).get("generated", ""),
        },
        "enhancements": {
            "virus_names_canonicalized": sum(1 for e in edges if e.get("virus_ictv")),
            "wur_edges_added": stat.get("wur_edges", 0),
            "abs_edges_added": stat.get("abs_transmission", 0) + stat.get("abs_host", 0),
            "skipped_as_host": stat.get("skipped_as_host", 0),
        },
        "by_relation": dict(rel),
    }
    OUT_JSON.write_text(json.dumps({"stats": stats, "edges": edges}, ensure_ascii=False),
                        encoding="utf-8")
    if args.verbose or True:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    print(f"wrote {OUT_JSON.name} ({OUT_JSON.stat().st_size / 1024:.0f} KB): "
          f"{stats['total_edges']} edges")


if __name__ == "__main__":
    main()

