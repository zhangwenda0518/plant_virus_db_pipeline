#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/epmc_index.py

为植物病毒物种建立独立的 Europe PMC 文献索引（只写新文件，不改主库）。

背景：页面 has_literature 只统计 6,525 篇 AI 结构化文献，导致大量植物口径物种
显示“缺文献”。本脚本用 Europe PMC REST 逐物种查询命中总数，产出独立的 n_epmc /
top 命中字段，供后续展示层合并，不覆盖原 has_literature 字段。

输入：
  data/site/species_crosswalk.tsv                          ictv_name / ncbi_names
  src/tools/coverage_audit/out/audit_20261118/coverage_matrix.tsv  family / gap_literature /
                                                            plant_scope / ref_records
  src/tools/coverage_audit/out/audit_20261118/gap_fill/high_value_queue.tsv

输出（默认 <out>/external/epmc/）：
  epmc_index.tsv     species, ictv_name, query_used, query_kind, hit_count, top_pmid,
                     top_doi, top_title, top_year, top_journal, status, fetched_at
  epmc_summary.json  总物种 / 有命中 / 0 命中 / 按 family / 按 gap_literature /
                     high_value 覆盖 / 0 命中清单前 100
  epmc_gap_report.md gap 物种命中率、真实 0 命中、top20 高价值物种命中数
  cache/<sha1>.json  逐查询原始响应缓存（--resume 时直接复用）

查询策略（每物种最多 3 次网络查询，命中即停）：
  1) "ICTV 名"
  2) "ncbi_names 第 1 个（去 strain 后缀）"；无别名时退化为 TITLE:"ICTV 名"
  3) "ncbi_names 第 2 个"；不足时退化为 "ICTV 名" 去引号，再退化为去 virus 尾缀关键词
  全部为 0 记 status=zero，不做第 4 次重试。

用法：
  python src/tools/coverage_audit/supplement/epmc_index.py --limit 100
  python src/tools/coverage_audit/supplement/epmc_index.py --resume
  python src/tools/coverage_audit/supplement/epmc_index.py --species-file my_species.txt
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parents[2].parent.parent
DATA = ROOT / "data" / "site"
DEFAULT_AUDIT = ROOT / "src/tools/coverage_audit" / "out" / "audit_20261118"
DEFAULT_OUT = ROOT / "src/tools/coverage_audit" / "out" / "external" / "epmc"

EPMC_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
USER_AGENT = "plant-virus-db/1.0 (coverage-audit; contact: local)"

COLS = [
    "species", "ictv_name", "query_used", "query_kind", "hit_count",
    "top_pmid", "top_doi", "top_title", "top_year", "top_journal",
    "status", "fetched_at",
]

TAG_RE = re.compile(r"<[^>]+>")
BRACKET_RE = re.compile(r"\s*[\[(][^\]\)]*[\]\)]\s*$")
STRAIN_RE = re.compile(
    r"\s+(?:isolate|strain|clone|variant|genotype|pathotype|segment|mRNA|DNA-[A-Z])\b.*$",
    re.I,
)
WS_RE = re.compile(r"\s+")


# ---------------------------------------------------------------- io helpers
def read_tsv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def write_tsv(path: Path, cols: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        wr.writeheader()
        for row in rows:
            wr.writerow({c: row.get(c, "") for c in cols})
    os.replace(tmp, path)


def write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def clean_text(value: str) -> str:
    if not value:
        return ""
    return WS_RE.sub(" ", TAG_RE.sub("", html.unescape(value))).strip()


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------- query planning
def clean_alias(name: str) -> str:
    """去掉 NCBI 名称里的 strain/isolate 后缀，得到可检索的物种名。"""
    name = WS_RE.sub(" ", (name or "").strip())
    name = name.replace(" - [", " [").strip()
    for _ in range(3):
        stripped = BRACKET_RE.sub("", name).strip(" -")
        if stripped == name or not stripped:
            break
        name = stripped
    name = STRAIN_RE.sub("", name).strip(" -")
    return name


def alias_candidates(ncbi_names: str, ictv_name: str) -> list[str]:
    out: list[str] = []
    seen = {ictv_name.lower().strip()}
    for raw in (ncbi_names or "").split(";"):
        cand = clean_alias(raw)
        if not cand or len(cand) < 6:
            continue
        key = cand.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(cand)
        if len(out) >= 2:
            break
    return out


def _keyword_ok(variant: str) -> bool:
    """关键词兜底必须仍是一个可辨识的名字，避免退化成 'Alphasatellite'/'Andropogon' 这种泛词。"""
    tokens = variant.split()
    if len(tokens) < 2:
        return False
    if re.search(r"virus|viroid|satellite", variant, re.I):
        return True
    return len(tokens) >= 3


def keyword_variant(ictv_name: str) -> str:
    """去 virus 尾缀 / 序号，得到更宽的关键词形式（过泛时返回空串）。"""
    name = (ictv_name or "").strip()
    for pattern in (r"\s+\d+$", r"\s+virus$"):
        variant = re.sub(pattern, "", name, flags=re.I).strip()
        if variant and variant.lower() != name.lower() and _keyword_ok(variant):
            return variant
    return ""


def apply_keyword_guard(rows: list[dict]) -> int:
    """把“仅靠过泛关键词命中”的行降级为 0 命中，保证新老批次口径一致。"""
    fixed = 0
    for row in rows:
        if row.get("status") != "ok" or row.get("query_kind") != "keyword_title_abs":
            continue
        if _keyword_ok(row.get("query_used") or ""):
            continue
        row.update({"status": "zero", "hit_count": 0, "top_pmid": "", "top_doi": "",
                    "top_title": "", "top_year": "", "top_journal": ""})
        fixed += 1
    return fixed


def build_plan(ictv_name: str, ncbi_names: str, max_attempts: int,
               mode: str = "precise") -> list[dict]:
    """按名称优先级 + 字段梯度返回查询计划，最多 max_attempts 条。

    precise（默认）：TITLE_ABS 优先，且不做裸引号/去引号兜底。Europe PMC 的自由文本引号查询是
        分词级匹配，实测 "Oryza sativa alphaendornavirus" 有 37 条命中但 TITLE_ABS 为 0，
        "Camellia cryptic virus 1" 的 top hit 是一篇 Kaposi 肉瘤论文——直接采用会系统性高估。
        TITLE_ABS 仍是“精确引号名查询”，只是限定在标题+摘要；0 命中就是 0 命中。
    spec：严格按需求文档的梯度 `"<name>"` → TITLE:"<name>" → 去引号（精度较低，仅用于对照）。
    """
    ictv_name = WS_RE.sub(" ", (ictv_name or "").strip())
    aliases = alias_candidates(ncbi_names, ictv_name)
    keyword = keyword_variant(ictv_name)

    entries: list[tuple[str, str, str]] = []  # (query_kind, display_term, api_query)
    if mode == "spec":
        entries.append(("ictv_exact", ictv_name, f'"{ictv_name}"'))
        for i, alias in enumerate(aliases, 1):
            entries.append((f"ncbi_name_{i}", alias, f'"{alias}"'))
        entries.append(("ictv_title", ictv_name, f'TITLE:"{ictv_name}"'))
        entries.append(("ictv_unquoted", ictv_name, ictv_name))
        if keyword:
            entries.append(("keyword_no_virus", keyword, f'"{keyword}"'))
    else:
        entries.append(("ictv_title_abs", ictv_name, f'TITLE_ABS:"{ictv_name}"'))
        for i, alias in enumerate(aliases, 1):
            entries.append((f"ncbi_name_{i}_title_abs", alias, f'TITLE_ABS:"{alias}"'))
        entries.append(("ictv_title", ictv_name, f'TITLE:"{ictv_name}"'))
        if keyword:
            entries.append(("keyword_title_abs", keyword, f'TITLE_ABS:"{keyword}"'))

    # 去重且保持顺序
    plan: list[dict] = []
    seen: set[str] = set()
    for kind, term, query in entries:
        if query in seen:
            continue
        seen.add(query)
        plan.append({"kind": kind, "term": term, "query": query})
        if len(plan) >= max_attempts:
            break
    return plan


# ------------------------------------------------------------------ transport
class RateLimiter:
    """全局匀速放行，保证总 QPS 不超过上限（跨线程共享）。"""

    def __init__(self, qps: float) -> None:
        self.interval = 1.0 / max(qps, 0.01)
        self.lock = threading.Lock()
        self.next_slot = time.monotonic()

    def acquire(self) -> None:
        with self.lock:
            now = time.monotonic()
            wait = self.next_slot - now
            if wait > 0:
                time.sleep(wait)
                self.next_slot += self.interval
            else:
                self.next_slot = now + self.interval


class EpMcClient:
    def __init__(self, cache_dir: Path, limiter: RateLimiter, timeout: float,
                 retries: int, resume: bool) -> None:
        self.cache_dir = cache_dir
        self.limiter = limiter
        self.timeout = timeout
        self.retries = retries
        self.resume = resume
        self.local = threading.local()
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    @property
    def session(self) -> requests.Session:
        sess = getattr(self.local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
            self.local.session = sess
        return sess

    def cache_path(self, query: str) -> Path:
        key = hashlib.sha1(query.encode("utf-8")).hexdigest()[:20]
        return self.cache_dir / f"{key}.json"

    def query(self, query: str) -> dict:
        """返回 {'hitCount': int, 'results': [...]}，失败抛 RuntimeError。"""
        path = self.cache_path(query)
        if self.resume and path.exists():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                if payload.get("query") == query and isinstance(payload.get("data"), dict):
                    return payload["data"]
            except (OSError, ValueError):
                pass

        params = {
            "query": query,
            "format": "json",
            "pageSize": 3,
            "resultType": "lite",
        }
        last_err = ""
        for attempt in range(self.retries):
            self.limiter.acquire()
            try:
                resp = self.session.get(EPMC_URL, params=params, timeout=self.timeout)
                if resp.status_code == 429 or resp.status_code >= 500:
                    last_err = f"HTTP{resp.status_code}"
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    raise RuntimeError(f"HTTP{resp.status_code}")
                body = resp.json()
                data = {
                    "hitCount": int(body.get("hitCount") or 0),
                    "results": body.get("resultList", {}).get("result", []) or [],
                }
                tmp = path.with_suffix(".json.tmp")
                tmp.write_text(
                    json.dumps({"query": query, "fetched_at": utc_now(), "data": data},
                               ensure_ascii=False),
                    encoding="utf-8",
                )
                os.replace(tmp, path)
                return data
            except (requests.RequestException, ValueError) as exc:
                last_err = type(exc).__name__ + (f":{exc}" if str(exc) else "")
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(last_err or "request_failed")


# ------------------------------------------------------------- species loading
def load_context(audit: Path) -> tuple[dict[str, dict], dict[str, dict]]:
    matrix_path = audit / "coverage_matrix.tsv"
    cross_path = DATA / "species_crosswalk.tsv"
    matrix = {r["ictv_name"]: r for r in read_tsv(matrix_path)}
    cross = {r["ictv_name"]: r for r in read_tsv(cross_path)} if cross_path.exists() else {}
    return matrix, cross


def build_species(matrix: dict[str, dict], cross: dict[str, dict],
                  species_file: Path | None) -> list[dict]:
    allowed: set[str] | None = None
    if species_file and species_file.exists():
        lines = [ln.strip() for ln in species_file.read_text(encoding="utf-8").splitlines()]
        names = set()
        for ln in lines:
            if not ln or ln.startswith("#"):
                continue
            if "\t" in ln:
                parts = ln.split("\t")
                names.add((parts[1] if parts[0] == "ictv_name" and len(parts) > 1 else parts[0]).strip())
            else:
                names.add(ln)
        allowed = names

    out = []
    for name, row in matrix.items():
        if allowed is not None and name not in allowed:
            continue
        ncbi = (cross.get(name, {}).get("ncbi_names") or row.get("ncbi_names") or "").strip()
        out.append({
            "ictv_name": name,
            "ncbi_names": ncbi,
            "family": (row.get("family") or "").strip() or "Unassigned",
            "gap_literature": (row.get("gap_literature") or "").strip(),
            "plant_scope": (row.get("plant_scope") or "").strip(),
            "ref_records": (row.get("ref_records") or "").strip(),
            "priority_score": float(row.get("priority_score") or 0) if (row.get("priority_score") or "").strip() else 0.0,
        })

    # 高价值优先：植物口径 -> 文献缺口 -> 优先分，保证分批 resume 时先覆盖重点
    out.sort(key=lambda r: (
        r["plant_scope"] != "1",
        r["gap_literature"] != "1",
        -r["priority_score"],
        r["ictv_name"],
    ))
    return out


# ------------------------------------------------------------------- per-species
def _row_from_choice(sp: dict, kind: str, term: str, data: dict, status: str,
                     fetched_at: str | None = None) -> dict:
    top = (data.get("results") or [{}])[0] if data.get("results") else {}
    pmid = (top.get("pmid") or "").strip()
    if not pmid and top.get("source") and top.get("id"):
        pmid = f"{top['source']}:{top['id']}"
    return {
        "species": sp["ictv_name"],
        "ictv_name": sp["ictv_name"],
        "query_used": term,
        "query_kind": kind,
        "hit_count": data.get("hitCount", 0),
        "top_pmid": pmid,
        "top_doi": (top.get("doi") or "").strip(),
        "top_title": clean_text(top.get("title") or ""),
        "top_year": (str(top.get("pubYear") or "").strip()),
        "top_journal": clean_text(top.get("journalTitle") or ""),
        "status": status,
        "fetched_at": fetched_at or utc_now(),
    }


def resolve_from_cache(client: EpMcClient, sp: dict, max_attempts: int,
                       mode: str = "precise") -> dict | None:
    """只用磁盘缓存重建一行；该物种尚未查完（缺任一必要缓存）时返回 None。"""
    plan = build_plan(sp["ictv_name"], sp["ncbi_names"], max_attempts, mode)
    chosen = None
    for entry in plan:
        path = client.cache_path(entry["query"])
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if payload.get("query") != entry["query"] or not isinstance(payload.get("data"), dict):
            return None
        data = payload["data"]
        chosen = (entry, data, payload.get("fetched_at") or utc_now())
        if int(data.get("hitCount") or 0) > 0:
            entry, data, fetched = chosen
            return _row_from_choice(sp, entry["kind"], entry["term"], data, "ok", fetched)
    if chosen is None:
        return None
    entry, data, fetched = chosen
    return _row_from_choice(sp, entry["kind"], entry["term"], data, "zero", fetched)


def index_species(client: EpMcClient, sp: dict, max_attempts: int, mode: str = "precise") -> dict:
    plan = build_plan(sp["ictv_name"], sp["ncbi_names"], max_attempts, mode)
    results: list[dict] = []
    status = "zero"
    error_detail = ""

    for entry in plan:
        try:
            data = client.query(entry["query"])
        except RuntimeError as exc:
            status = "error"
            error_detail = str(exc)[:120]
            break
        results.append({**entry, "hitCount": data["hitCount"], "data": data})
        if data["hitCount"] > 0:
            status = "ok"
            break

    if status == "zero" and not results:
        status = "error"
        error_detail = error_detail or "no_attempts"

    hit = next((r for r in results if r["hitCount"] > 0), None)
    chosen = hit if hit is not None else (results[-1] if results else None)
    kind = chosen["kind"] if chosen else "none"
    term = chosen["term"] if chosen else ""
    data = chosen["data"] if chosen else {"hitCount": 0, "results": []}

    status_value = status if status != "error" else f"error:{error_detail or 'unknown'}"
    return _row_from_choice(sp, kind, term, data, status_value)


# ------------------------------------------------------------------- reporting
def build_outputs(rows: list[dict], species_meta: dict[str, dict], audit: Path,
                  out_dir: Path, audit_label: str, query_mode: str = "precise",
                  coverage: dict | None = None) -> dict:
    by_name = {r["species"]: r for r in rows}
    total = len(rows)
    ok = [r for r in rows if r["status"] == "ok"]
    zero = [r for r in rows if r["status"] == "zero"]
    errors = [r for r in rows if r["status"].startswith("error")]

    def meta(name: str, key: str, default: str = "") -> str:
        return (species_meta.get(name) or {}).get(key, default)

    by_family: dict[str, dict[str, int]] = {}
    for r in rows:
        fam = meta(r["species"], "family") or "Unassigned"
        bucket = by_family.setdefault(fam, {"total": 0, "with_hits": 0, "zero_hits": 0, "errors": 0})
        bucket["total"] += 1
        if r["status"] == "ok":
            bucket["with_hits"] += 1
        elif r["status"] == "zero":
            bucket["zero_hits"] += 1
        else:
            bucket["errors"] += 1
    by_family = dict(sorted(by_family.items(), key=lambda kv: (-kv[1]["total"], kv[0])))

    by_gap: dict[str, dict[str, int]] = {}
    for r in rows:
        g = meta(r["species"], "gap_literature") or "unknown"
        bucket = by_gap.setdefault(g, {"total": 0, "with_hits": 0, "zero_hits": 0})
        bucket["total"] += 1
        bucket["with_hits" if r["status"] == "ok" else "zero_hits"] += 1

    hv_rows = read_tsv(audit / "gap_fill" / "high_value_queue.tsv")
    hv_total = 0
    hv_hits = 0
    hv_zero = 0
    hv_detail = []
    for h in hv_rows:
        name = h["species"]
        rec = by_name.get(name)
        if rec is None:
            continue
        hv_total += 1
        if rec["status"] == "ok":
            hv_hits += 1
        else:
            hv_zero += 1
        hv_detail.append({
            "species": name,
            "family": (h.get("family") or "").strip() or meta(name, "family") or "Unassigned",
            "priority_score": h.get("priority_score", ""),
            "gaps": h.get("gaps", ""),
            "hit_count": rec["hit_count"],
            "status": rec["status"],
            "query_used": rec["query_used"],
            "top_pmid": rec["top_pmid"],
        })
    hv_detail.sort(key=lambda d: (-int(d["hit_count"] or 0), d["species"]))

    gap_pop = [r for r in rows if meta(r["species"], "gap_literature") == "1"]
    gap_with_hits = [r for r in gap_pop if r["status"] == "ok"]
    plant_gap = [r for r in rows
                 if meta(r["species"], "plant_scope") == "1"
                 and meta(r["species"], "gap_literature") == "1"]
    plant_gap_hits = [r for r in plant_gap if r["status"] == "ok"]

    summary = {
        "generated_at": utc_now(),
        "audit": audit_label,
        "source": "Europe PMC REST /search (resultType=lite, pageSize=3)",
        "query_mode": query_mode,
        "coverage": coverage or {"partial": False, "completed": total, "total": total, "pending": 0},
        "note": "n_epmc 为独立字段，不写入 has_literature；hit_count 为该查询式在 Europe PMC 的 totalResults。",
        "total_species": total,
        "with_hits": len(ok),
        "zero_hits": len(zero),
        "errors": len(errors),
        "hit_rate": round(len(ok) / total, 4) if total else 0.0,
        "gap_literature_population": len(gap_pop),
        "gap_with_hits": len(gap_with_hits),
        "gap_true_zero": len(gap_pop) - len(gap_with_hits),
        "plant_scope_gap_population": len(plant_gap),
        "plant_scope_gap_with_hits": len(plant_gap_hits),
        "high_value": {
            "total": hv_total,
            "with_hits": hv_hits,
            "zero_hits": hv_zero,
            "hit_rate": round(hv_hits / hv_total, 4) if hv_total else 0.0,
        },
        "by_family": by_family,
        "by_gap_literature": by_gap,
        "query_kind_counts": _counter(r["query_kind"] for r in rows),
        "query_kind_hits": _counter(r["query_kind"] for r in rows if r["status"] == "ok"),
        "query_kind_zero_last": _counter(r["query_kind"] for r in rows if r["status"] == "zero"),
        "hit_count_buckets": _buckets(rows),
        "zero_hit_species_top100": [
            {"species": r["species"], "family": meta(r["species"], "family"),
             "plant_scope": meta(r["species"], "plant_scope"),
             "gap_literature": meta(r["species"], "gap_literature"),
             "priority_score": meta(r["species"], "priority_score", 0),
             "query_used": r["query_used"]}
            for r in sorted(zero, key=lambda r: (
                -float(meta(r["species"], "priority_score", 0) or 0), r["species"]))[:100]
        ],
        "error_species": [
            {"species": r["species"], "status": r["status"]} for r in errors
        ][:100],
        "high_value_detail": hv_detail,
    }
    write_json(out_dir / "epmc_summary.json", summary)
    return summary


def _counter(values) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


def _buckets(rows: list[dict]) -> dict[str, int]:
    edges = [(0, 0), (1, 1), (2, 5), (6, 20), (21, 100), (101, 10 ** 9)]
    labels = ["0", "1", "2-5", "6-20", "21-100", "101+"]
    out = {lab: 0 for lab in labels}
    for r in rows:
        n = int(r["hit_count"] or 0)
        for lab, (lo, hi) in zip(labels, edges):
            if lo <= n <= hi:
                out[lab] += 1
                break
    return out


def write_gap_report(summary: dict, rows: list[dict], species_meta: dict[str, dict],
                     out_dir: Path) -> None:
    total = summary["total_species"]
    gap_pop = summary["gap_literature_population"]
    gap_hits = summary["gap_with_hits"]
    gap_zero = summary["gap_true_zero"]
    hv = summary["high_value"]
    pct = (100.0 * gap_hits / gap_pop) if gap_pop else 0.0
    hpct = (100.0 * hv["with_hits"] / hv["total"]) if hv["total"] else 0.0

    lines = [
        "# Europe PMC 文献缺口核查报告",
        "",
        f"- 生成时间：{summary['generated_at']}",
        f"- 数据源：{summary['source']}",
        f"- 口径：`n_epmc` 为独立索引字段，**未**写入 `has_literature`；`hit_count` 是查询式的 "
        "Europe PMC `hitCount`（题录检索，非全文精读）。",
        f"- 覆盖物种：{total}",
    ]
    cov = summary.get("coverage") or {}
    if cov.get("partial"):
        lines += [
            "",
            f"> **部分结果快照**：已完成 **{cov.get('completed')} / {cov.get('total')}**，"
            f"尚余 {cov.get('pending')} 个物种未查询。下列比例仅按已完成物种计算，"
            "补跑请用 `--resume`。",
        ]
    lines += [
        "",
        "## 1. 总体命中",
        "",
        "| 指标 | 数值 |",
        "| --- | --- |",
        f"| 纳入统计物种 | {total} |",
        f"| 有命中 | {summary['with_hits']}（{summary['hit_rate']*100:.1f}%） |",
        f"| 真实 0 命中 | {summary['zero_hits']} |",
        f"| 查询失败 | {summary['errors']} |",
        "",
        "## 2. 文献缺口（gap_literature=1）核查",
        "",
        f"审计标记为缺文献的物种共 **{gap_pop}** 个，其中 **{gap_hits}** 个"
        f"（{pct:.1f}%）在 Europe PMC 实际有命中，**{gap_zero}** 个确实 0 命中。",
        "",
        f"- 植物口径（plant_scope=1 且 gap_literature=1）：{summary['plant_scope_gap_population']} 个，"
        f"有命中 {summary['plant_scope_gap_with_hits']} 个。",
        f"- 高价值队列：{hv['total']} 个，有命中 {hv['with_hits']} 个（{hpct:.1f}%），"
        f"0 命中 {hv['zero_hits']} 个。",
    ]
    g0 = (summary.get("by_gap_literature") or {}).get("0") or {}
    if g0.get("total"):
        gpct = 100.0 * g0.get("with_hits", 0) / g0["total"]
        lines.append(
            f"- 交叉校验：审计中 `gap_literature=0` 的 {g0['total']} 个物种里，"
            f"{g0.get('with_hits', 0)} 个（{gpct:.1f}%）在 Europe PMC 有命中——说明查询链路有效，"
            "0 命中集中在本来就冷门的物种。"
        )
    lines += [
        "",
        "## 3. 高价值物种 Top 20（按命中数排序）",
        "",
        "| # | 物种 | Family | 优先级 | hit_count | 查询式 | top PMID |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for i, d in enumerate(summary["high_value_detail"][:20], 1):
        title_q = (d["query_used"] or "").replace("|", "\\|")[:60]
        lines.append(
            f"| {i} | {d['species']} | {d['family']} | {d['priority_score']} | "
            f"{d['hit_count']} | `{title_q}` | {d['top_pmid']} |"
        )

    lines += [
        "",
        "## 4. 命中查询式分布（仅 status=ok）",
        "",
        "| query_kind | 物种数 |",
        "| --- | --- |",
    ]
    for k, v in summary["query_kind_hits"].items():
        lines.append(f"| {k} | {v} |")
    lines += [
        "",
        f"> 0 命中行的 `query_kind` 记录的是最后一个尝试式（共 "
        f"{sum(summary['query_kind_zero_last'].values())} 行），不代表命中。",
    ]

    lines += [
        "",
        "## 5. 命中数分布",
        "",
        "| hit_count | 物种数 |",
        "| --- | --- |",
    ]
    for k, v in summary["hit_count_buckets"].items():
        lines.append(f"| {k} | {v} |")

    lines += [
        "",
        "## 6. 真实 0 命中示例（前 30）",
        "",
        "| 物种 | Family | plant_scope | 最后查询式 |",
        "| --- | --- | --- | --- |",
    ]
    for d in summary["zero_hit_species_top100"][:30]:
        q = (d["query_used"] or "").replace("|", "\\|")[:60]
        lines.append(f"| {d['species']} | {d['family']} | {d['plant_scope']} | `{q}` |")

    lines += [
        "",
        "## 7. 方法",
        "",
        "1. 名称优先级：ICTV 名 → `ncbi_names` 前 2 个（去 strain/isolate 方括号后缀）→ 去 `virus` 尾缀关键词。",
        "2. 字段梯度（默认 `--query-mode precise`）：`TITLE_ABS:\"<name>\"` → 别名 `TITLE_ABS` → "
        "`TITLE:\"<name>\"` → 关键词 `TITLE_ABS`；每物种最多 3 次查询，命中即停，0 命中不兜底裸引号。",
        "3. 全局 ≤5 QPS、10 worker、30 s 超时、HTTP 429/5xx 最多重试 3 次（不针对 0 命中重试）。",
        "4. 原始响应落盘 `cache/<sha1>.json`，`--resume` 直接复用。",
        "",
        "> **为什么默认用 TITLE_ABS 而不是裸引号查询**：Europe PMC 自由文本的引号查询是分词级匹配。"
        "实测 `\"Oryza sativa alphaendornavirus\"` 返回 37 条但 `TITLE_ABS` 为 0；"
        "`\"Camellia cryptic virus 1\"` 返回 19 条，top hit 是一篇 Kaposi 肉瘤论文。"
        "裸引号会系统性高估命中，故默认先用标题+摘要的精确名查询；如需严格复现文档梯度，"
        "用 `--query-mode spec`。",
        "",
        "> 注意：`hit_count` 仍是题录级计数，未做物种名消歧；下游展示建议同时给出 `top_title` 供人工判断。",
    ]
    path = out_dir / "epmc_gap_report.md"
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------------ main
def load_existing(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    return {r["species"]: r for r in read_tsv(path) if r.get("species")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Europe PMC 物种文献索引（独立于 has_literature）")
    ap.add_argument("--audit", default=str(DEFAULT_AUDIT), help="审计产物目录")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT), help="输出目录")
    ap.add_argument("--species-file", default=None, help="仅处理给定物种清单（每行一个名）")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 个物种（0=全部）")
    ap.add_argument("--resume", action="store_true", help="跳过已 ok/zero 的物种并复用缓存")
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--qps", type=float, default=5.0)
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--max-attempts", type=int, default=3, help="每物种最多查询次数")
    ap.add_argument("--query-mode", choices=("precise", "spec"), default="precise",
                    help="precise=先用 TITLE_ABS 精确名（默认，避免自由文本假阳性）；"
                         "spec=严格按文档梯度 引号名→TITLE→去引号")
    ap.add_argument("--render-only", action="store_true",
                    help="不查询，只按现有 epmc_index.tsv 重新生成 summary/report")
    ap.add_argument("--from-cache", action="store_true",
                    help="不查询，只用磁盘缓存重建已完成物种的索引（可生成部分快照）")
    args = ap.parse_args(argv)

    audit = Path(args.audit).resolve()
    out_dir = Path(args.out_dir).resolve()
    cache_dir = out_dir / "cache"
    index_path = out_dir / "epmc_index.tsv"

    matrix, cross = load_context(audit)
    if args.render_only:
        rows = list(load_existing(index_path).values())
        if not rows:
            print(f"no index to render: {index_path}", file=sys.stderr)
            return 2
        print(f"[epmc] keyword_guard downgraded={apply_keyword_guard(rows)}", file=sys.stderr)
        meta_map = {name: {"family": (r.get("family") or "").strip() or "Unassigned",
                           "gap_literature": r.get("gap_literature", ""),
                           "plant_scope": r.get("plant_scope", ""),
                           "priority_score": float(r.get("priority_score") or 0)
                           if (r.get("priority_score") or "").strip() else 0.0}
                    for name, r in matrix.items()}
        summary = build_outputs(rows, meta_map, audit, out_dir, audit.name, args.query_mode)
        write_gap_report(summary, rows, meta_map, out_dir)
        print(json.dumps({"status": "rendered", "species": summary["total_species"],
                          "with_hits": summary["with_hits"], "zero_hits": summary["zero_hits"],
                          "summary": str(out_dir / "epmc_summary.json")},
                         ensure_ascii=False, indent=2))
        return 0

    species = build_species(matrix, cross, Path(args.species_file) if args.species_file else None)
    target_total = len(species)
    if args.limit:
        species = species[: args.limit]

    if args.from_cache:
        client = EpMcClient(cache_dir, RateLimiter(1.0), 1.0, 1, True)
        rows = []
        unresolved = 0
        for sp in species:
            row = resolve_from_cache(client, sp, args.max_attempts, args.query_mode)
            if row is None:
                unresolved += 1
            else:
                rows.append(row)
        rows.sort(key=lambda r: r["species"])
        print(f"[epmc] keyword_guard downgraded={apply_keyword_guard(rows)}", file=sys.stderr)
        write_tsv(index_path, COLS, rows)
        meta_map = {name: {"family": (r.get("family") or "").strip() or "Unassigned",
                           "gap_literature": r.get("gap_literature", ""),
                           "plant_scope": r.get("plant_scope", ""),
                           "priority_score": float(r.get("priority_score") or 0)
                           if (r.get("priority_score") or "").strip() else 0.0}
                    for name, r in matrix.items()}
        coverage = {
            "partial": unresolved > 0,
            "completed": len(rows),
            "total": len(species),
            "pending": unresolved,
        }
        summary = build_outputs(rows, meta_map, audit, out_dir, audit.name,
                                args.query_mode, coverage)
        write_gap_report(summary, rows, meta_map, out_dir)
        print(json.dumps({
            "status": "partial" if unresolved else "complete",
            "processed_species": len(rows),
            "pending_species": unresolved,
            "with_hits": summary["with_hits"],
            "zero_hits": summary["zero_hits"],
            "gap_with_hits": summary["gap_with_hits"],
            "high_value_with_hits": summary["high_value"]["with_hits"],
            "index": str(index_path),
            "summary": str(out_dir / "epmc_summary.json"),
            "report": str(out_dir / "epmc_gap_report.md"),
        }, ensure_ascii=False, indent=2))
        return 0

    if not species:
        print("no species selected", file=sys.stderr)
        return 2

    done = load_existing(index_path) if args.resume else {}
    pending = [s for s in species if not (args.resume and done.get(s["ictv_name"], {}).get("status", "").startswith(("ok", "zero")))]
    skipped = len(species) - len(pending)

    client = EpMcClient(cache_dir, RateLimiter(args.qps), args.timeout, args.retries, args.resume)
    rows: list[dict] = []
    if args.resume:
        # 只保留本次选择范围内的历史行，避免旧范围串味
        scope = {s["ictv_name"] for s in species}
        rows = [r for r in done.values() if r["species"] in scope]

    print(f"[epmc] species selected={len(species)} pending={len(pending)} "
          f"cached_skip={skipped} out={out_dir}", file=sys.stderr)

    t0 = time.monotonic()
    failures = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(index_species, client, sp, args.max_attempts, args.query_mode): sp
                   for sp in pending}
        processed = 0
        for fut in as_completed(futures):
            processed += 1
            try:
                row = fut.result()
            except Exception as exc:  # noqa: BLE001 - 单物种失败不拖垮全局
                sp = futures[fut]
                failures += 1
                row = {c: "" for c in COLS}
                row.update({
                    "species": sp["ictv_name"], "ictv_name": sp["ictv_name"],
                    "hit_count": 0, "query_used": "", "query_kind": "none",
                    "status": f"error:{type(exc).__name__}", "fetched_at": utc_now(),
                })
            rows.append(row)
            if processed % 100 == 0 or processed == len(pending):
                elapsed = time.monotonic() - t0
                rate = processed / elapsed if elapsed else 0
                eta = (len(pending) - processed) / rate if rate else 0
                print(f"[epmc] {processed}/{len(pending)} rate={rate:.1f}/s "
                      f"eta={eta/60:.1f}min failures={failures}", file=sys.stderr)

    rows.sort(key=lambda r: r["species"])
    print(f"[epmc] keyword_guard downgraded={apply_keyword_guard(rows)}", file=sys.stderr)
    write_tsv(index_path, COLS, rows)
    meta_map = {name: {"family": (r.get("family") or "").strip() or "Unassigned",
                       "gap_literature": r.get("gap_literature", ""),
                       "plant_scope": r.get("plant_scope", ""),
                       "priority_score": float(r.get("priority_score") or 0)
                       if (r.get("priority_score") or "").strip() else 0.0}
                for name, r in matrix.items()}
    coverage = {
        "partial": len(rows) < target_total,
        "completed": len(rows),
        "total": target_total,
        "pending": max(target_total - len(rows), 0),
    }
    summary = build_outputs(rows, meta_map, audit, out_dir, audit.name,
                            args.query_mode, coverage)
    write_gap_report(summary, rows, meta_map, out_dir)

    elapsed = time.monotonic() - t0
    print(json.dumps({
        "status": "ok" if summary["errors"] == 0 else "partial",
        "processed_species": summary["total_species"],
        "with_hits": summary["with_hits"],
        "zero_hits": summary["zero_hits"],
        "errors": summary["errors"],
        "gap_with_hits": summary["gap_with_hits"],
        "high_value_with_hits": summary["high_value"]["with_hits"],
        "elapsed_s": round(elapsed, 1),
        "index": str(index_path),
        "summary": str(out_dir / "epmc_summary.json"),
        "report": str(out_dir / "epmc_gap_report.md"),
    }, ensure_ascii=False, indent=2))
    return 0 if summary["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
